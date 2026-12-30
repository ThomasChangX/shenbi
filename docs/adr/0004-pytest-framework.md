# ADR 0004: Use pytest with 7 plugins

- Status: accepted
- Date: 2026-06-14

## Context

Need test framework supporting unit, integration, property-based, and benchmark tests.

## Decision

Use pytest with pytest-cov, pytest-xdist, pytest-asyncio, pytest-timeout, pytest-benchmark, hypothesis, pytest-ordering.

> **状态更新（2026-12）**: 实测当前安装并在 pytest 注册的插件是 pytest-cov 7.1.0、pytest-xdist 3.8.0、pytest-timeout 2.4.0、pytest-benchmark 5.3.1、pytest-randomly 4.1.0，加 hypothesis 6.168.0（`uv run pip list`；`uv run pytest -VV` 列出注册插件，`--version` 只报 pytest 9.1.1 一行），与 `pyproject.toml` dev 组的声明（pytest、pytest-cov、pytest-xdist、pytest-timeout、pytest-benchmark、pytest-randomly、hypothesis）逐项对得上；anyio 4.14.2 的 pytest 插件随传递依赖一并注册，不是直接声明。上文列的 pytest-asyncio、pytest-ordering 现在没装也没声明，原文未列的 pytest-randomly 现为声明依赖；本 ADR 决策记录保留原文。

## Consequences

Positive: Comprehensive test pyramid, parallel execution, coverage enforcement, property-based testing.
Negative: Many plugins = more config surface.
Neutral: pytest is Python ecosystem standard.

## Alternatives Considered

- unittest only: Standard library but limited (no fixtures, no parametrization, no coverage).
- nose2: Unmaintained.
