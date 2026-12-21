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


def resolve_swarm_root(workspace_path: str | None, state_dir: str | None = None) -> str:
    """Resolve the root workspace directory that owns `.swarm-it/` even from inside worktrees/clones."""
    if state_dir:
        sd = Path(state_dir).resolve()
        if sd.name == ".swarm-it":
            return str(sd.parent)
        for parent in (sd, *sd.parents):
            if parent.name == ".swarm-it":
                return str(parent.parent)
            if (parent / ".swarm-it").is_dir():
                return str(parent)
        return str(sd.parent)

    start = Path(workspace_path or os.getcwd()).resolve()
    for candidate in (start, *start.parents):
        if candidate.name == ".swarm-it":
            return str(candidate.parent)
    for candidate in (start, *start.parents):
        if (candidate / ".swarm-it").is_dir():
            return str(candidate)
    return str(start)


def resolve_state_dir(workspace_path: str | None, state_dir: str | None = None) -> str:
    """Resolve the `.swarm-it` state directory path."""
    if state_dir:
        return str(Path(state_dir).resolve())
    root = resolve_swarm_root(workspace_path, None)
    return str(Path(root) / ".swarm-it")


def build_worker_env(
    req: dict[str, Any],
    extra_env: dict[str, str] | None = None,
) -> dict[str, str]:
    """Construct environment variables for child CLI worker processes."""
    member = req.get("member") or {}
    member_name = str(member.get("name") or "worker")
    member_role = str(member.get("role") or "worker")
    workspace_path = str(req.get("workspace_path") or os.getcwd())
    state_dir_raw = req.get("state_dir")
    swarm_root = req.get("workspace_dir") or resolve_swarm_root(workspace_path, state_dir_raw)
    state_dir = resolve_state_dir(workspace_path, state_dir_raw)

    env = dict(os.environ)
    env["SWARM_IT_WORKSPACE"] = str(swarm_root)
    env["SWARM_IT_STATE_DIR"] = state_dir
    env["SWARM_IT_WORKER_CWD"] = str(Path(workspace_path).resolve())
    env["SWARM_IT_MEMBER"] = member_name
    env["SWARM_IT_ROLE"] = member_role
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"

    if extra_env:
        env.update(extra_env)
    return env


def build_cli_prefix(req: dict[str, Any]) -> str:
    """Build a reliable CLI command prefix for invoking `swarm_core` from any directory."""
    workspace_path = str(req.get("workspace_path") or os.getcwd())
    swarm_root = req.get("workspace_dir") or resolve_swarm_root(workspace_path, req.get("state_dir"))
    engine_cli = str(req.get("engine_cli") or "").strip()
    if engine_cli:
        if "--workspace" in engine_cli:
            return engine_cli
        return f'{engine_cli} --workspace "{swarm_root}"'
    return f'"{DEFAULT_PYTHON_EXE}" "{Path(__file__).resolve().parents[1] / "swarm.py"}" --workspace "{swarm_root}"'


def build_worker_prompt(req: dict[str, Any]) -> str:
    """Inject Swarm It! worker identity, CLI comms access, and addressing rules."""
    raw_prompt = str(req.get("prompt") or "").strip()
    if raw_prompt.startswith(("<swarm_worker_context>", "<swarm_wakeup>")):
        return raw_prompt

    member = req.get("member") or {}
    name = str(member.get("name") or "worker")
    role = str(member.get("role") or "worker")
    workspace_mode = str(member.get("workspace_mode") or "inherit")
    workspace_path = str(Path(req.get("workspace_path") or os.getcwd()).resolve())
    sectors = list(member.get("sectors") or ["main"])
    non_main = [c for c in sectors if c != "main"]
    default_sector = non_main[0] if non_main else "main"
    cli_prefix = build_cli_prefix(req)
    is_resume = bool(req.get("is_resume"))

    if os.name == "nt":
        cli_prefix = "& " + cli_prefix
    tag = "swarm_wakeup" if is_resume else "swarm_worker_context"
    post = f"{cli_prefix} post --sender {name} --sector {default_sector} --text"
    if role == "monitor":
        report = (f'Only for a real stall, send one targeted alert: {post} "@coordinator [blocked] #seq reason". '
                  'Otherwise remain silent.')
    else:
        report = (f'Report once before ending: {post} "@coordinator [done] summary and checks". '
                  'Mention the assigned recipient first. Use [ready] for a handoff to a reviewer, '
                  '[done] for completed work, and [blocked] for blockers. Cite #seq.')
    return (
        f"<{tag}>\nYou are @{name}, {role}, tier {member.get('tier')}. Work only in {workspace_path} ({workspace_mode}).\n"
        f"Use PowerShell on Windows. Read comms: {cli_prefix} read --viewer {name} --no-advance\n"
        f"{report} Do not wait after posting.\n"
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
    """Build a normalized adapter turn response dictionary matching `swarm_core/dispatcher.py`."""
    return {
        "ok": bool(ok),
        "session_id": str(session_id) if session_id else None,
        "output": str(output or ""),
        "events": list(events or []),
        "error": str(error) if error else None,
        "quota_exhausted": bool(quota_exhausted),
    }


class BaseAdapter(ABC):
    """Abstract base adapter for executing single worker turns across coding harnesses."""

    backend_name: str = "base"

    @abstractmethod
    def run_turn(self, req: dict[str, Any]) -> dict[str, Any]:
        """Execute one worker turn and return normalized turn result dict."""
        raise NotImplementedError
