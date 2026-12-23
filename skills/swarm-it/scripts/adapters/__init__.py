"""Multi-harness backend adapter registry for Swarm It! (`codex`, `agy`/`gemini`, `claude`, `gateway`, `script`)."""

from __future__ import annotations

from typing import Any

from .agy_gemini_adapter import AgyGeminiAdapter, find_agy_or_gemini_launcher
from .base import (
    BaseAdapter,
    build_worker_env,
    build_worker_prompt,
    detect_quota_exhausted,
    make_turn_result,
    resolve_state_dir,
    resolve_swarm_root,
)
from .claude_adapter import ClaudeAdapter, find_claude_launcher
from .codex_adapter import CodexAdapter, discover_codex_models, find_codex_launcher
from .gateway_adapter import GatewayAdapter
from .script_adapter import (
    ScriptAdapter,
    clear_script_handlers,
    register_script_handler,
    unregister_script_handler,
)

SUPPORTED_BACKENDS: tuple[str, ...] = (
    "codex",
    "agy",
    "gemini",
    "claude",
    "gateway",
    "script",
    "mock",
)


def get_adapter(backend: str | BaseAdapter | None = "codex") -> BaseAdapter:
    """
    Resolve and instantiate a backend turn adapter for `swarm_core/dispatcher.py`.

    """
    if isinstance(backend, BaseAdapter):
        return backend
    if backend is not None and hasattr(backend, "run_turn") and callable(getattr(backend, "run_turn")):
        return backend  # type: ignore[return-value]

    key = str(backend or "codex").strip().lower()
    if key == "codex":
        return CodexAdapter()
    if key in ("agy", "gemini"):
        return AgyGeminiAdapter(variant=key)
    if key == "claude":
        return ClaudeAdapter()
    if key == "gateway":
        return GatewayAdapter()
    if key in ("script", "mock"):
        return ScriptAdapter(variant=key)

    raise ValueError(
        f"Unknown swarm adapter backend {backend!r}. "
        f"Supported backends: {', '.join(SUPPORTED_BACKENDS)}."
    )


def discover_adapter_models() -> list[dict[str, Any]]:
    """Return discovered model metadata across all supported local adapters."""
    from swarm_core.model_registry import discover
    return discover()


__all__ = [
    "SUPPORTED_BACKENDS",
    "AgyGeminiAdapter",
    "BaseAdapter",
    "ClaudeAdapter",
    "CodexAdapter",
    "GatewayAdapter",
    "ScriptAdapter",
    "build_worker_env",
    "build_worker_prompt",
    "clear_script_handlers",
    "detect_quota_exhausted",
    "discover_adapter_models",
    "discover_codex_models",
    "find_agy_or_gemini_launcher",
    "find_claude_launcher",
    "find_codex_launcher",
    "get_adapter",
    "make_turn_result",
    "register_script_handler",
    "resolve_state_dir",
    "resolve_swarm_root",
    "unregister_script_handler",
]
