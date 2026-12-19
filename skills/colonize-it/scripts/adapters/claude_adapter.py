"""Claude Code CLI (`claude -p --output-format json`) backend adapter."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from .base import (
    BaseAdapter,
    build_worker_env,
    build_worker_prompt,
    detect_quota_exhausted,
    make_turn_result,
)

CLAUDE_PLACEHOLDER_MODELS = frozenset(
    {"", "default", "auto", "inherit", "claude", "claude-default", "anthropic", "none"}
)


def find_claude_launcher() -> list[str] | None:
    """Locate the `claude` CLI binary on Windows or POSIX."""
    explicit = os.environ.get("COLONIZE_CLAUDE_BIN", "").strip()
    if explicit:
        p = Path(explicit).expanduser()
        if p.exists():
            if p.suffix.lower() == ".ps1":
                return [
                    "powershell.exe",
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(p),
                ]
            return [str(p)]
        hit = shutil.which(explicit)
        if hit:
            return [hit]

    if os.name == "nt":
        for name in ("claude.cmd", "claude.exe", "claude.bat", "claude"):
            hit = shutil.which(name)
            if hit:
                if hit.lower().endswith(".ps1"):
                    return [
                        "powershell.exe",
                        "-NoProfile",
                        "-ExecutionPolicy",
                        "Bypass",
                        "-File",
                        hit,
                    ]
                return [hit]
        local_candidates = [
            Path(os.environ.get("APPDATA", "")) / "npm" / "claude.cmd",
            Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "claude" / "claude.exe",
            Path.home() / ".claude" / "local" / "claude.exe",
        ]
        for cand in local_candidates:
            if str(cand) and cand.is_file():
                return [str(cand)]
        return None

    hit_posix = shutil.which("claude")
    return [hit_posix] if hit_posix else None


def parse_claude_json(stdout_text: str) -> tuple[str | None, str, list[dict[str, Any]], list[str]]:
    """Parse `claude -p --output-format json` single JSON object or JSONL stream."""
    session_id: str | None = None
    outputs: list[str] = []
    events: list[dict[str, Any]] = []
    errors: list[str] = []

    stripped = (stdout_text or "").strip()
    if not stripped:
        return None, "", [], []

    parsed_items: list[Any] = []
    try:
        whole = json.loads(stripped)
        if isinstance(whole, list):
            parsed_items.extend(whole)
        else:
            parsed_items.append(whole)
    except json.JSONDecodeError:
        for line in stripped.splitlines():
            ln = line.strip()
            if not ln:
                continue
            if ln.startswith("{"):
                try:
                    parsed_items.append(json.loads(ln))
                    continue
                except json.JSONDecodeError:
                    pass
            outputs.append(line)

    for obj in parsed_items:
        if not isinstance(obj, dict):
            continue
        events.append(obj)
        sid = obj.get("session_id") or obj.get("conversation_id")
        if sid:
            session_id = str(sid)

        if obj.get("is_error") or obj.get("subtype") == "error" or obj.get("type") == "error":
            err_msg = obj.get("result") or obj.get("error") or obj.get("message")
            if isinstance(err_msg, dict):
                err_msg = err_msg.get("message") or json.dumps(err_msg)
            if err_msg:
                errors.append(str(err_msg))
            continue

        if isinstance(obj.get("result"), str) and obj["result"].strip():
            outputs.append(obj["result"].strip())
        elif obj.get("type") == "assistant" and isinstance(obj.get("message"), dict):
            content = obj["message"].get("content", [])
            if isinstance(content, list):
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "text" and block.get("text"):
                        outputs.append(str(block["text"]).strip())

    return session_id, "\n\n".join(outputs).strip(), events, errors


class ClaudeAdapter(BaseAdapter):
    """Adapter for executing colonize soldier turns via Anthropic Claude Code CLI."""

    backend_name = "claude"

    def __init__(self, default_timeout_sec: float = 600.0) -> None:
        self.default_timeout_sec = default_timeout_sec

    def build_command(
        self,
        req: dict[str, Any],
        *,
        launcher: list[str] | None = None,
    ) -> list[str]:
        """Construct the `claude -p --output-format json` CLI invocation."""
        exe_prefix = launcher or find_claude_launcher() or ["claude"]
        member = req.get("member") or {}
        model = str(member.get("model") or req.get("model") or "").strip()
        session_id = req.get("session_id") or member.get("session_id")
        is_resume = bool(req.get("is_resume")) and bool(session_id)

        cmd = [
            *exe_prefix,
            "-p",
            "--output-format",
            "json",
        ]
        if is_resume and not str(session_id).startswith(("fork-", "script-", "mock-")):
            cmd.extend(["--resume", str(session_id)])
        if model and model.lower() not in CLAUDE_PLACEHOLDER_MODELS:
            cmd.extend(["--model", model])
        return cmd

    def run_turn(self, req: dict[str, Any]) -> dict[str, Any]:
        launcher = find_claude_launcher()
        if not launcher:
            return make_turn_result(
                ok=False,
                session_id=req.get("session_id"),
                error=(
                    "Claude Code CLI binary ('claude') was not found on PATH. "
                    "Install `@anthropic-ai/claude-code` or set COLONIZE_CLAUDE_BIN."
                ),
            )

        workspace_raw = str(req.get("workspace_path") or os.getcwd())
        workspace_dir = Path(workspace_raw).resolve()
        if not workspace_dir.is_dir():
            return make_turn_result(ok=False, session_id=req.get("session_id"),
                                    error=f"Missing workspace: {workspace_dir}")

        timeout_sec = float(
            req.get("timeout")
            or os.environ.get("COLONIZE_TURN_TIMEOUT_SEC")
            or self.default_timeout_sec
        )
        cmd = self.build_command(req, launcher=launcher)
        env = build_worker_env(req)
        framed_prompt = build_worker_prompt(req)
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0

        try:
            proc = subprocess.run(
                cmd,
                input=framed_prompt,
                text=True,
                encoding="utf-8",
                errors="replace",
                capture_output=True,
                cwd=str(workspace_dir),
                env=env,
                timeout=timeout_sec,
                creationflags=creationflags,
            )
        except subprocess.TimeoutExpired:
            return make_turn_result(
                ok=False,
                session_id=req.get("session_id"),
                error=f"Claude CLI turn timed out after {timeout_sec:.0f}s.",
            )
        except OSError as exc:
            return make_turn_result(
                ok=False,
                session_id=req.get("session_id"),
                error=f"Failed to launch Claude CLI: {exc}",
            )

        sid, output, events, errors = parse_claude_json(proc.stdout)
        effective_sid = sid or req.get("session_id")
        quota_hit = detect_quota_exhausted(proc.stderr, proc.stdout if proc.returncode else "", *errors, events=events)
        ok = proc.returncode == 0 and not errors and not quota_hit

        error_msg: str | None = None
        if not ok:
            if errors:
                error_msg = "; ".join(errors)
            else:
                tail = (proc.stderr or proc.stdout or "").strip()[-500:]
                error_msg = (
                    f"Claude CLI exited with code {proc.returncode}"
                    + (f": {tail}" if tail else "")
                )

        return make_turn_result(
            ok=ok,
            session_id=effective_sid,
            output=output,
            events=events,
            error=error_msg,
            quota_exhausted=quota_hit,
        )


def discover_claude_models():
    available = bool(find_claude_launcher())
    return [dict(id=name, backend="claude", available=available, default=name=="sonnet")
            for name in ("opus", "sonnet", "haiku")]
