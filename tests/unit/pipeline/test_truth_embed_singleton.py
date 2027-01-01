"""T1603/F328 (C28 R2b): shared model singleton + TTL negative cache.

Construction points today (both sequential): context_assemble._route_b and
truth_embed.embed_and_store (genesis re-instantiates per entry). The lock is
defensive — no concurrent construction path exists, but the singleton must
still be correct by construction.

Also pins the third test-environment guard and the offline-first
construction policy (shenbi-core-optimization-followups/14): the session
latches ``HF_HUB_OFFLINE`` / ``TRANSFORMERS_OFFLINE`` before any Hub import,
``get_shared_model()`` reads the local HF cache only by default, and
downloading is opt-in via ``SHENBI_EMBED_ALLOW_DOWNLOAD`` with a short hub
probe bounding the unreachable-hub case.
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
            FakeST.kwargs_history.append({"local_files_only": local_files_only})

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


def test_default_construction_local_hit_returns_singleton(
    te_reset_cache: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Default path reads the local HF cache only (``local_files_only=True``)
    and still yields the process singleton.
    """
    fake = _make_fake_st()
    _patch_st(monkeypatch, fake)
    model = te.get_shared_model()
    assert isinstance(model, fake)
    assert fake.kwargs_history == [{"local_files_only": True}]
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
            calls.append({"local_files_only": local_files_only})
            raise OSError("offline miss: no local cache for bge-large-zh")

    _patch_st(monkeypatch, _OfflineMiss)
    assert te.get_shared_model() is None
    assert calls == [{"local_files_only": True}]
    assert time.monotonic() < te._model_state["neg_until"]  # negative cache latched
    assert te.get_shared_model() is None  # within TTL: no retry
    assert calls == [{"local_files_only": True}]


def test_download_flag_parsing(monkeypatch: pytest.MonkeyPatch) -> None:
    """``SHENBI_EMBED_ALLOW_DOWNLOAD`` truthiness: unset/0 → offline-only."""
    monkeypatch.delenv(te._ALLOW_DOWNLOAD_ENV, raising=False)
    assert te._download_allowed() is False
    for value in ("1", "true", "YES"):
        monkeypatch.setenv(te._ALLOW_DOWNLOAD_ENV, value)
        assert te._download_allowed() is True
    monkeypatch.setenv(te._ALLOW_DOWNLOAD_ENV, "0")
    assert te._download_allowed() is False


def test_probe_hf_hub_passes_short_timeout_and_swallows_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The probe passes ``_PROBE_TIMEOUT_S`` to the Hub and maps every
    failure (timeout, offline env, import error) to ``False``.
    """
    recorded: list[tuple[str, float]] = []

    class _FakeHfApi:
        def model_info(self, repo_id: str, timeout: float) -> None:
            recorded.append((repo_id, timeout))
            raise TimeoutError("probe timeout")

    fake_hub = SimpleNamespace(HfApi=_FakeHfApi)
    monkeypatch.setattr(importlib, "import_module", lambda name: fake_hub)
    assert te._probe_hf_hub("bge-large-zh") is False
    assert recorded == [("bge-large-zh", te._PROBE_TIMEOUT_S)]


def test_probe_hf_hub_true_when_hub_answers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorded: list[tuple[str, float]] = []

    class _FakeHfApi:
        def model_info(self, repo_id: str, timeout: float) -> None:
            recorded.append((repo_id, timeout))

    fake_hub = SimpleNamespace(HfApi=_FakeHfApi)
    monkeypatch.setattr(importlib, "import_module", lambda name: fake_hub)
    assert te._probe_hf_hub("bge-large-zh") is True
    assert recorded == [("bge-large-zh", te._PROBE_TIMEOUT_S)]


def test_allow_download_env_falls_through_to_online(
    te_reset_cache: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``SHENBI_EMBED_ALLOW_DOWNLOAD=1`` opts into downloading: the local
    cache is still tried first; on miss, a passing hub probe unblocks one
    online construction (``local_files_only=False``).
    """
    calls: list[dict[str, Any]] = []

    class _LocalMissOnlineOk:
        def __init__(self, name: str, *, local_files_only: bool) -> None:
            calls.append({"local_files_only": local_files_only})
            if local_files_only:
                raise OSError("no local cache")

    monkeypatch.setenv(te._ALLOW_DOWNLOAD_ENV, "1")
    _patch_st(monkeypatch, _LocalMissOnlineOk)
    monkeypatch.setattr(te, "_probe_hf_hub", lambda repo_id: True)
    model = te.get_shared_model()
    assert isinstance(model, _LocalMissOnlineOk)
    assert calls == [{"local_files_only": True}, {"local_files_only": False}]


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
            calls.append({"local_files_only": local_files_only})
            raise OSError("no local cache")

    monkeypatch.setenv(te._ALLOW_DOWNLOAD_ENV, "1")
    _patch_st(monkeypatch, _AlwaysMiss)
    monkeypatch.setattr(te, "_probe_hf_hub", lambda repo_id: False)
    assert te.get_shared_model() is None
    assert calls == [{"local_files_only": True}]  # online attempt never made
    assert time.monotonic() < te._model_state["neg_until"]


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
