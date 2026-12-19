"""Shared adapter base class, prompt framing, environment setup, and quota detection."""

from __future__ import annotations

import os
import re
import sys
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

DEFAULT_PYTHON_EXE = sys.executable or "python"

QUOTA_ERROR_REGEXES: tuple[re.Pattern[str], ...] = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"\binsufficient_quota\b",
        r"\bquota[_\s-]+exceeded\b",
        r"\bquota[_\s-]+exhausted\b",
        r"\bout\s+of\s+quota\b",
        r"\busage[_\s-]+limit(?:[_\s-]+reached|[_\s-]+exceeded)?\b",
        r"\brate[_\s-]+limit(?:[_\s-]+exceeded|[_\s-]+reached)?\b",
        r"\btoo\s+many\s+requests\b",
        r"\bresource_exhausted\b",
        r"(?:http|status(?:\s+code)?)[:\s]+429\b",
        r"\berror\s+429\b",
        r"\b429\s+too\s+many\s+requests\b",
        r"\bcredit\s+balance\s+is\s+too\s+low\b",
        r"\bbilling\s+hard\s+limit\b",
        r"\bplan\s+limit\s+reached\b",
        r"\bmonthly\s+limit\s+reached\b",
        r"\bmodel\s+capacity\s+exhausted\b",
        r"\bcapacity\s+exhausted\b",
        r"\boverloaded_error\b",
    )
)


def detect_quota_exhausted(
    *texts: str | None,
    events: list[dict[str, Any]] | None = None,
) -> bool:
    """Return True when output, error text, or structured turn events show quota/rate exhaustion."""
    candidates: list[str] = [t for t in texts if t]
    if events:
        for ev in events:
            if not isinstance(ev, dict):
                continue
            ev_type = str(ev.get("type") or "").lower()
            if "error" in ev_type or "fail" in ev_type or ev.get("is_error"):
                candidates.append(str(ev.get("message") or ""))
                candidates.append(str(ev.get("error") or ""))
                candidates.append(str(ev.get("code") or ""))
            err_obj = ev.get("error")
            if isinstance(err_obj, dict):
                candidates.append(str(err_obj.get("code") or ""))
                candidates.append(str(err_obj.get("type") or ""))
                candidates.append(str(err_obj.get("message") or ""))

    combined = "\n".join(c for c in candidates if c)
    if not combined:
        return False
    return any(rx.search(combined) is not None for rx in QUOTA_ERROR_REGEXES)


def resolve_colonize_root(workspace_path: str | None, state_dir: str | None = None) -> str:
    """Resolve the root workspace directory that owns `.colonize/` even from inside worktrees/clones."""
    if state_dir:
        sd = Path(state_dir).resolve()
        if sd.name == ".colonize":
            return str(sd.parent)
        for parent in (sd, *sd.parents):
            if parent.name == ".colonize":
                return str(parent.parent)
            if (parent / ".colonize").is_dir():
                return str(parent)
        return str(sd.parent)

    start = Path(workspace_path or os.getcwd()).resolve()
    for candidate in (start, *start.parents):
        if candidate.name == ".colonize":
            return str(candidate.parent)
    for candidate in (start, *start.parents):
        if (candidate / ".colonize").is_dir():
            return str(candidate)
    return str(start)


def resolve_state_dir(workspace_path: str | None, state_dir: str | None = None) -> str:
    """Resolve the `.colonize` state directory path."""
    if state_dir:
        return str(Path(state_dir).resolve())
    root = resolve_colonize_root(workspace_path, None)
    return str(Path(root) / ".colonize")


def build_worker_env(
    req: dict[str, Any],
    extra_env: dict[str, str] | None = None,
) -> dict[str, str]:
    """Construct environment variables for child CLI soldier processes."""
    member = req.get("member") or {}
    member_name = str(member.get("name") or "soldier")
    member_role = str(member.get("role") or "soldier")
    workspace_path = str(req.get("workspace_path") or os.getcwd())
    state_dir_raw = req.get("state_dir")
    colonize_root = req.get("workspace_dir") or resolve_colonize_root(workspace_path, state_dir_raw)
    state_dir = resolve_state_dir(workspace_path, state_dir_raw)

    env = dict(os.environ)
    env["COLONIZE_WORKSPACE"] = str(colonize_root)
    env["COLONIZE_STATE_DIR"] = state_dir
    env["COLONIZE_SOLDIER_CWD"] = str(Path(workspace_path).resolve())
    env["COLONIZE_MEMBER"] = member_name
    env["COLONIZE_ROLE"] = member_role
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"

    if extra_env:
        env.update(extra_env)
    return env


def build_cli_prefix(req: dict[str, Any]) -> str:
    """Build a reliable CLI command prefix for invoking `colonize_core` from any directory."""
    workspace_path = str(req.get("workspace_path") or os.getcwd())
    colonize_root = req.get("workspace_dir") or resolve_colonize_root(workspace_path, req.get("state_dir"))
    engine_cli = str(req.get("engine_cli") or "").strip()
    if engine_cli:
        if "--workspace" in engine_cli:
            return engine_cli
        return f'{engine_cli} --workspace "{colonize_root}"'
    return f'"{DEFAULT_PYTHON_EXE}" "{Path(__file__).resolve().parents[1] / "colonize.py"}" --workspace "{colonize_root}"'


def build_worker_prompt(req: dict[str, Any]) -> str:
    """Inject Colonize It! soldier identity, CLI comms access, and addressing rules."""
    raw_prompt = str(req.get("prompt") or "").strip()
    if raw_prompt.startswith(("<colonize_unit_context>", "<colonize_wakeup>")):
        return raw_prompt

    member = req.get("member") or {}
    name = str(member.get("name") or "soldier")
    role = str(member.get("role") or "soldier")
    workspace_mode = str(member.get("workspace_mode") or "inherit")
    workspace_path = str(Path(req.get("workspace_path") or os.getcwd()).resolve())
    sectors = list(member.get("sectors") or ["main"])
    non_main = [c for c in sectors if c != "main"]
    default_sector = non_main[0] if non_main else "main"
    cli_prefix = build_cli_prefix(req)
    is_resume = bool(req.get("is_resume"))

    if os.name == "nt":
        cli_prefix = "& " + cli_prefix
    tag = "colonize_wakeup" if is_resume else "colonize_unit_context"
    return (
        f"<{tag}>\nYou are @{name}, {role}, tier {member.get('tier')}. Work only in {workspace_path} ({workspace_mode}).\n"
        f"Use PowerShell on Windows. Read comms: {cli_prefix} read --viewer {name} --no-advance\n"
        f"Report once before ending: {cli_prefix} post --sender {name} --sector {default_sector} --text \"@general [captured] summary and checks\"\n"
        "Mention the assigned recipient first, default @general. Use [stalled] for blockers, cite #seq. "
        "Do not wait after posting.\n"
        f"</{tag}>\n\n{raw_prompt}"
    )



def make_turn_result(
    *,
    ok: bool,
    session_id: str | None = None,
    output: str = "",
    events: list[dict[str, Any]] | None = None,
    error: str | None = None,
    quota_exhausted: bool = False,
) -> dict[str, Any]:
    """Build a normalized adapter turn response dictionary matching `colonize_core/dispatcher.py`."""
    return {
        "ok": bool(ok),
        "session_id": str(session_id) if session_id else None,
        "output": str(output or ""),
        "events": list(events or []),
        "error": str(error) if error else None,
        "quota_exhausted": bool(quota_exhausted),
    }


class BaseAdapter(ABC):
    """Abstract base adapter for executing single soldier turns across coding harnesses."""

    backend_name: str = "base"

    @abstractmethod
    def run_turn(self, req: dict[str, Any]) -> dict[str, Any]:
        """Execute one soldier turn and return normalized turn result dict."""
        raise NotImplementedError
