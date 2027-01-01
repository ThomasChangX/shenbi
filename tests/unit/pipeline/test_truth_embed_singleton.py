"""T1603/F328 (C28 R2b): shared model singleton + TTL negative cache.

Construction points today (both sequential): context_assemble._route_b and
truth_embed.embed_and_store (genesis re-instantiates per entry). The lock is
defensive — no concurrent construction path exists, but the singleton must
still be correct by construction.

Also pins the third test-environment guard and the offline-first
construction policy (shenbi-core-optimization-followups/14): the session
latches ``HF_HUB_OFFLINE`` / ``TRANSFORMERS_OFFLINE`` before any Hub import,
``get_shared_model()`` reads the local HF cache only by default, and
downloading is opt-in via ``SHENBI_EMBED_ALLOW_DOWNLOAD``, gated by a short
hub probe that asks about exactly the repo id the constructor fetches. The
fix round of r-20270102-01 additionally pins the shared repo id (review I1),
the probe's reason-string contract, the production-shape probe against the
real ``huggingface_hub``, and the failure warning's stage / reason / remedy
fields (review M2).
"""

from __future__ import annotations

import importlib
import os
import threading
import time
from types import SimpleNamespace
from typing import Any, ClassVar, cast

import pytest
from huggingface_hub import constants as hf_constants
from structlog.testing import capture_logs

import shenbi.pipeline.truth_embed as te


@pytest.fixture
def te_reset_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(te, "_model_state", {"model": None, "neg_until": 0.0})


def _patch_st(monkeypatch: pytest.MonkeyPatch, ctor: Any) -> None:
    import importlib

    monkeypatch.setattr(te, "is_embed_available", lambda: True)
    fake_mod = SimpleNamespace(SentenceTransformer=ctor)
    monkeypatch.setattr(importlib, "import_module", lambda name: fake_mod)


def _make_fake_st() -> Any:
    """Fresh recording class per test (a class-level counter would leak across
    tests under pytest's alphabetical execution order).
    """

    class FakeST:
        instances = 0
        kwargs_history: ClassVar[list[dict[str, Any]]] = []

        def __init__(self, name: str, *, local_files_only: bool) -> None:
            FakeST.instances += 1
            FakeST.kwargs_history.append({"name": name, "local_files_only": local_files_only})

    return FakeST


# ---------------------------------------------------------------------------
# Third test-environment guard (followups/14): the session runs HF-offline.
# ---------------------------------------------------------------------------


def test_conftest_latches_hf_offline_env() -> None:
    """The whole test session runs with the Hub env vars latched to offline."""
    assert os.environ["HF_HUB_OFFLINE"] == "1"
    assert os.environ["TRANSFORMERS_OFFLINE"] == "1"


def test_conftest_guard_precedes_hub_import() -> None:
    """``hf_constants`` is imported at this module's collection time — after
    conftest already set the offline vars — so its import-time constant must
    read True. Guards against reordering conftest so the vars land after an
    import that latches them (they are read exactly once, at Hub import).
    """
    assert hf_constants.HF_HUB_OFFLINE is True


def test_hf_online_permitted_flips_guard(hf_online_permitted: None) -> None:
    """Opt-out fixture flips both env vars and the latched Hub constant for
    this test only (monkeypatch teardown restores the session guard).
    """
    assert os.environ["HF_HUB_OFFLINE"] == "0"
    assert os.environ["TRANSFORMERS_OFFLINE"] == "0"
    assert hf_constants.HF_HUB_OFFLINE is False


# ---------------------------------------------------------------------------
# Offline-first construction policy (followups/14).
# ---------------------------------------------------------------------------


def test_probe_and_construction_share_repo_id() -> None:
    """Review I1 (r-20270102-01): the hub probe must ask about exactly the
    repo id the constructor fetches — one shared constant, not two literals
    that can drift (the probe previously duplicated the bare name, which the
    hub does not serve, so the opt-in download branch was dead). The model
    name itself stays pinned by the ticket; configurability is followups/17.
    """
    assert te._MODEL_REPO_ID == "bge-large-zh"


def test_default_construction_local_hit_returns_singleton(
    te_reset_cache: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Default path reads the local HF cache only (``local_files_only=True``)
    and still yields the process singleton. The recorded ``name`` is compared
    against the shared constant, not a literal — that pins both construction
    call sites to it (drift guard for review I1).
    """
    fake = _make_fake_st()
    _patch_st(monkeypatch, fake)
    model = te.get_shared_model()
    assert isinstance(model, fake)
    assert fake.kwargs_history == [{"name": te._MODEL_REPO_ID, "local_files_only": True}]
    assert fake.instances == 1
    assert te.get_shared_model() is model  # singleton preserved


def test_default_construction_cache_miss_degrades_fast(
    te_reset_cache: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """followups/14: a local-cache miss must NOT touch the network — the
    constructor is called with ``local_files_only=True`` only, the failure
    lands in the negative cache, and the TTL suppresses any retry (Route B
    §7.3 degradation).
    """
    calls: list[dict[str, Any]] = []

    class _OfflineMiss:
        def __init__(self, name: str, *, local_files_only: bool) -> None:
            calls.append({"name": name, "local_files_only": local_files_only})
            raise OSError("offline miss: no local cache for bge-large-zh")

    _patch_st(monkeypatch, _OfflineMiss)
    assert te.get_shared_model() is None
    assert calls == [{"name": te._MODEL_REPO_ID, "local_files_only": True}]
    assert time.monotonic() < te._model_state["neg_until"]  # negative cache latched
    assert te.get_shared_model() is None  # within TTL: no retry
    assert calls == [{"name": te._MODEL_REPO_ID, "local_files_only": True}]


def test_download_flag_parsing(monkeypatch: pytest.MonkeyPatch) -> None:
    """``SHENBI_EMBED_ALLOW_DOWNLOAD`` truthiness: unset/0 → offline-only."""
    monkeypatch.delenv(te._ALLOW_DOWNLOAD_ENV, raising=False)
    assert te._download_allowed() is False
    for value in ("1", "true", "YES"):
        monkeypatch.setenv(te._ALLOW_DOWNLOAD_ENV, value)
        assert te._download_allowed() is True
    monkeypatch.setenv(te._ALLOW_DOWNLOAD_ENV, "0")
    assert te._download_allowed() is False


def test_probe_hf_hub_passes_short_timeout_and_returns_reason(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The probe passes ``_PROBE_TIMEOUT_S`` to the Hub and maps every
    failure (timeout, offline env, import error) to a reason string naming
    the exception — the reason feeds the operator-facing warning (review M2)
    instead of being swallowed.
    """
    recorded: list[tuple[str, float]] = []

    class _FakeHfApi:
        def model_info(self, repo_id: str, timeout: float) -> None:
            recorded.append((repo_id, timeout))
            raise TimeoutError("probe timeout")

    fake_hub = SimpleNamespace(HfApi=_FakeHfApi)
    monkeypatch.setattr(importlib, "import_module", lambda name: fake_hub)
    reason = te._probe_hf_hub(te._MODEL_REPO_ID)
    assert reason is not None
    assert "TimeoutError" in reason
    assert recorded == [(te._MODEL_REPO_ID, te._PROBE_TIMEOUT_S)]


def test_probe_hf_hub_returns_none_when_hub_answers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorded: list[tuple[str, float]] = []

    class _FakeHfApi:
        def model_info(self, repo_id: str, timeout: float) -> None:
            recorded.append((repo_id, timeout))

    fake_hub = SimpleNamespace(HfApi=_FakeHfApi)
    monkeypatch.setattr(importlib, "import_module", lambda name: fake_hub)
    assert te._probe_hf_hub(te._MODEL_REPO_ID) is None
    assert recorded == [(te._MODEL_REPO_ID, te._PROBE_TIMEOUT_S)]


def test_probe_real_hub_production_shape_returns_reason() -> None:
    """Review I1 (r-20270102-01): production shape — nothing stubbed, the
    real ``huggingface_hub`` answers the probe. Under the session's offline
    guard ``model_info`` raises the hub's own ``OfflineModeIsEnabled``
    (read-only, no network); the probe must map that into a reason string
    rather than leaking the exception or pretending the hub answered.
    """
    reason = te._probe_hf_hub(te._MODEL_REPO_ID)
    assert reason is not None
    assert "OfflineModeIsEnabled" in reason


def test_allow_download_env_falls_through_to_online(
    te_reset_cache: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``SHENBI_EMBED_ALLOW_DOWNLOAD=1`` opts into downloading: the local
    cache is still tried first; on miss, a passing hub probe unblocks one
    online construction (``local_files_only=False``). The probe is recorded
    and compared against the shared constant — the probe may never ask about
    a different repo id than the constructor fetches (review I1).
    """
    calls: list[dict[str, Any]] = []
    probe_calls: list[str] = []

    def _fake_probe(repo_id: str) -> None:
        probe_calls.append(repo_id)

    class _LocalMissOnlineOk:
        def __init__(self, name: str, *, local_files_only: bool) -> None:
            calls.append({"name": name, "local_files_only": local_files_only})
            if local_files_only:
                raise OSError("no local cache")

    monkeypatch.setenv(te._ALLOW_DOWNLOAD_ENV, "1")
    _patch_st(monkeypatch, _LocalMissOnlineOk)
    monkeypatch.setattr(te, "_probe_hf_hub", _fake_probe)
    model = te.get_shared_model()
    assert isinstance(model, _LocalMissOnlineOk)
    assert calls == [
        {"name": te._MODEL_REPO_ID, "local_files_only": True},
        {"name": te._MODEL_REPO_ID, "local_files_only": False},
    ]
    assert probe_calls == [te._MODEL_REPO_ID]


def test_allow_download_with_failed_probe_degrades_fast(
    te_reset_cache: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Unreachable hub + explicit download opt-in must still degrade fast:
    the short probe fails, the online constructor never runs, and the
    negative cache latches (a bounded wait instead of hub-side retry storms
    past the pytest-timeout ceiling).
    """
    calls: list[dict[str, Any]] = []

    class _AlwaysMiss:
        def __init__(self, name: str, *, local_files_only: bool) -> None:
            calls.append({"name": name, "local_files_only": local_files_only})
            raise OSError("no local cache")

    monkeypatch.setenv(te._ALLOW_DOWNLOAD_ENV, "1")
    _patch_st(monkeypatch, _AlwaysMiss)
    monkeypatch.setattr(te, "_probe_hf_hub", lambda repo_id: "TimeoutError: probe timeout")
    assert te.get_shared_model() is None
    assert calls == [{"name": te._MODEL_REPO_ID, "local_files_only": True}]
    assert time.monotonic() < te._model_state["neg_until"]


def test_negative_cache_warning_names_reason_and_remedy(
    te_reset_cache: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review M2 (r-20270102-01): the ``embed_model_unavailable_cached``
    warning tells the operator which stage failed, the probe's failure reason
    (when the opt-in path got that far) and a remedy — instead of only the
    constructor's error string. One warning per TTL window, one per stage.
    """

    class _AlwaysMiss:
        def __init__(self, name: str, *, local_files_only: bool) -> None:
            raise OSError("no local cache")

    _patch_st(monkeypatch, _AlwaysMiss)

    # Not opted in: the local-cache miss is the story; the remedy names the
    # opt-in env var.
    with capture_logs() as events:
        assert te.get_shared_model() is None
    warning = next(e for e in events if e["event"] == "embed_model_unavailable_cached")
    assert warning["stage"] == "local_construct"
    assert warning["probe_reason"] is None
    assert te._ALLOW_DOWNLOAD_ENV in warning["hint"]
    assert "no local cache" in warning["error"]

    # Opted in but the hub probe fails: the probe's reason reaches the
    # warning next to the original local error.
    monkeypatch.setenv(te._ALLOW_DOWNLOAD_ENV, "1")
    monkeypatch.setattr(te, "_probe_hf_hub", lambda repo_id: "TimeoutError: probe timeout")
    monkeypatch.setitem(te._model_state, "neg_until", 0.0)  # expire the TTL
    with capture_logs() as events:
        assert te.get_shared_model() is None
    warning = next(e for e in events if e["event"] == "embed_model_unavailable_cached")
    assert warning["stage"] == "probe"
    assert warning["probe_reason"] == "TimeoutError: probe timeout"
    assert "no local cache" in warning["error"]

    # Opted in, hub answers, but the online construction itself fails.
    monkeypatch.setattr(te, "_probe_hf_hub", lambda repo_id: None)
    monkeypatch.setitem(te._model_state, "neg_until", 0.0)
    with capture_logs() as events:
        assert te.get_shared_model() is None
    warning = next(e for e in events if e["event"] == "embed_model_unavailable_cached")
    assert warning["stage"] == "online_construct"
    assert warning["probe_reason"] is None
    assert "no local cache" in warning["error"]


# ---------------------------------------------------------------------------
# Singleton + negative-cache behavior (T1603/F328, C28 R2b).
# ---------------------------------------------------------------------------


def test_singleton_constructs_once(te_reset_cache: None, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _make_fake_st()
    _patch_st(monkeypatch, fake)
    assert te.get_shared_model() is not None
    assert te.get_shared_model() is not None
    assert fake.instances == 1


def test_concurrent_init_constructs_once(
    te_reset_cache: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = _make_fake_st()
    _patch_st(monkeypatch, fake)
    threads = [threading.Thread(target=te.get_shared_model) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert fake.instances == 1  # defensive: no concurrent path today


def test_negative_cache_suppresses_retry(
    te_reset_cache: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    constructed = {"n": 0}

    class _Boom:
        def __init__(self, name: str, *, local_files_only: bool) -> None:
            constructed["n"] += 1
            raise RuntimeError("HF 401")

    _patch_st(monkeypatch, _Boom)
    assert te.get_shared_model() is None  # failure cached (constructed 1)
    assert te.get_shared_model() is None  # within TTL: suppressed
    assert te.get_shared_model() is None
    assert constructed["n"] == 1  # no retry within TTL
    monkeypatch.setitem(te._model_state, "neg_until", 0.0)  # expire
    assert te.get_shared_model() is None  # retries once, fails again
    assert constructed["n"] == 2


def test_embed_and_store_uses_singleton(
    te_reset_cache: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """embed_and_store must not re-instantiate the model (F328: genesis
    re-loaded bge-large-zh per hook/rule entry).
    """
    calls = {"encode": 0}

    class _FakeModel:
        def encode(self, text: str) -> Any:
            calls["encode"] += 1
            import numpy as np

            return np.zeros(4)

    class _FakeStore:
        def upsert(self, *a: Any, **k: Any) -> None:
            pass

    fake = _make_fake_st()
    _patch_st(monkeypatch, fake)
    model = te.get_shared_model()
    assert isinstance(model, fake)
    # swap the singleton for an encode-capable fake, then call twice:
    # construction count must stay at 1
    monkeypatch.setitem(te._model_state, "model", _FakeModel())
    ok1 = te.embed_and_store(cast(Any, _FakeStore()), "text", "c1", "f.md", "hook")
    ok2 = te.embed_and_store(cast(Any, _FakeStore()), "text2", "c2", "f.md", "rule")
    assert ok1 and ok2
    assert calls["encode"] == 2
    assert fake.instances == 1  # no re-construction in embed_and_store
