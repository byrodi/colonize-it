"""Real OpenAI Codex CLI (`codex exec` / `codex exec resume`) backend adapter."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tomllib
from pathlib import Path
from typing import Any

from .base import (
    BaseAdapter,
    build_worker_env,
    build_worker_prompt,
    detect_quota_exhausted,
    make_turn_result,
)

PLACEHOLDER_MODELS = frozenset(
    {"", "default", "auto", "inherit", "codex", "codex-default", "openai", "none"}
)


def get_codex_home() -> Path:
    """Return `$CODEX_HOME` or `~/.codex`."""
    override = os.environ.get("CODEX_HOME", "").strip()
    if override:
        return Path(override).expanduser()
    return Path.home() / ".codex"


def find_codex_launcher() -> list[str] | None:
    """Locate the Codex CLI executable on Windows or POSIX and return argv prefix."""
    explicit = os.environ.get("COLONIZE_CODEX_BIN", "").strip()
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
        found_explicit = shutil.which(explicit)
        if found_explicit:
            if found_explicit.lower().endswith(".ps1"):
                return [
                    "powershell.exe",
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    found_explicit,
                ]
            return [found_explicit]

    if os.name == "nt":
        for name in ("codex.cmd", "codex.exe", "codex.bat"):
            hit = shutil.which(name)
            if hit:
                return [hit]

        appdata = os.environ.get("APPDATA", "")
        candidate_dirs = [
            Path(appdata) / "npm" if appdata else None,
            Path.home() / "AppData" / "Roaming" / "npm",
        ]
        for d in candidate_dirs:
            if not d:
                continue
            cmd_file = d / "codex.cmd"
            if cmd_file.is_file():
                return [str(cmd_file)]
            exe_file = d / "codex.exe"
            if exe_file.is_file():
                return [str(exe_file)]
            ps1_file = d / "codex.ps1"
            if ps1_file.is_file():
                return [
                    "powershell.exe",
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(ps1_file),
                ]

        ps1_hit = shutil.which("codex.ps1") or shutil.which("codex")
        if ps1_hit:
            if ps1_hit.lower().endswith(".ps1"):
                return [
                    "powershell.exe",
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    ps1_hit,
                ]
            return [ps1_hit]
        return None

    hit_posix = shutil.which("codex")
    return [hit_posix] if hit_posix else None


def read_codex_configured_model() -> str | None:
    """Read the user's configured default model from `~/.codex/config.toml` if present."""
    cfg_path = get_codex_home() / "config.toml"
    if not cfg_path.is_file():
        return None
    try:
        data = tomllib.loads(cfg_path.read_text(encoding="utf-8"))
        val = data.get("model")
        return str(val).strip() if isinstance(val, str) and val.strip() else None
    except Exception:
        return None


def discover_codex_models() -> list[dict[str, Any]]:
    """Inspect `~/.codex/models_cache.json` and `config.toml` to list available Codex models."""
    configured = read_codex_configured_model()
    cache_path = get_codex_home() / "models_cache.json"
    results: list[dict[str, Any]] = []
    seen: set[str] = set()

    if cache_path.is_file():
        try:
            payload = json.loads(cache_path.read_text(encoding="utf-8"))
            models_raw = payload.get("models", []) if isinstance(payload, dict) else []
            for item in models_raw:
                if not isinstance(item, dict):
                    continue
                slug = str(item.get("slug") or item.get("id") or "").strip()
                if not slug or slug in seen:
                    continue
                seen.add(slug)
                display = str(item.get("display_name") or item.get("title") or slug).strip()
                results.append(
                    {
                        **{k: item[k] for k in (
                            "slug", "display_name", "description", "priority", "visibility",
                            "default_reasoning_level", "supported_reasoning_levels",
                            "additional_speed_tiers", "service_tiers"
                        ) if k in item},
                        "id": slug,
                        "name": display,
                        "backend": "codex",
                        "default": slug == configured if configured else (len(results) == 0),
                        "quota_remaining": None,
                        "quota_resets": None,
                    }
                )
        except Exception:
            pass

    if configured and configured not in seen:
        results.insert(
            0,
            {
                "id": configured,
                "name": configured,
                "backend": "codex",
                "default": True,
                "quota_remaining": None,
                "quota_resets": None,
            },
        )

    if not results:
        results.append(
            {
                "id": "codex-default",
                "name": "Codex Configured Default",
                "backend": "codex",
                "default": True,
                "quota_remaining": None,
                "quota_resets": None,
            }
        )
    return results


def resolve_codex_model(
    requested_model: str | None,
    *,
    strict: bool = False,
) -> tuple[str | None, dict[str, Any] | None]:
    """
    Determine the `-m` flag value to pass to `codex exec`.

    Returns `(cli_model_arg, fallback_event_or_none)`.
    When `cli_model_arg` is None, `-m` is omitted so Codex uses its `config.toml` default.
    """
    raw = str(requested_model or "").strip()
    if raw.lower() in PLACEHOLDER_MODELS:
        return None, None

    if strict or os.environ.get("COLONIZE_CODEX_STRICT_MODEL", "").strip() == "1":
        return raw, None

    cache_path = get_codex_home() / "models_cache.json"
    if cache_path.is_file():
        try:
            payload = json.loads(cache_path.read_text(encoding="utf-8"))
            models_raw = payload.get("models", []) if isinstance(payload, dict) else []
            valid_slugs = {
                str(m.get("slug") or m.get("id") or "").strip()
                for m in models_raw
                if isinstance(m, dict)
            }
            valid_slugs.discard("")
            configured = read_codex_configured_model()
            if configured:
                valid_slugs.add(configured)
            if valid_slugs and raw not in valid_slugs:
                return None, {
                    "type": "adapter.model_fallback",
                    "requested_model": raw,
                    "effective_model": configured or "codex-config-default",
                    "reason": "Requested model slug is not in local Codex models_cache.json; using configured Codex default.",
                }
        except Exception:
            pass

    return raw, None


def _is_resumable_codex_session(session_id: str | None) -> bool:
    """Return True if `session_id` looks like a real Codex session rather than a synthetic seed id."""
    if not session_id:
        return False
    s = str(session_id).strip()
    if not s:
        return False
    lowered = s.lower()
    if lowered.startswith(("fork-", "script-", "mock-", "builtin-", "agy-", "gemini-", "claude-")):
        return False
    return True


def _is_feature_warning(message: str) -> bool:
    # Codex can emit this startup warning as an error item even on success.
    return message.strip().startswith("Under-development features enabled:")


def parse_codex_jsonl(stdout_text: str) -> tuple[str | None, str, list[dict[str, Any]], list[str]]:
    """
    Parse `codex exec --json` JSONL stream.

    Returns `(thread_id, combined_agent_text, structured_events, error_messages)`.
    """
    thread_id: str | None = None
    messages: list[str] = []
    plain_lines: list[str] = []
    events: list[dict[str, Any]] = []
    errors: list[str] = []

    for raw_line in (stdout_text or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if not line.startswith("{"):
            plain_lines.append(raw_line)
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            plain_lines.append(raw_line)
            continue

        if not isinstance(ev, dict):
            continue
        events.append(ev)
        ev_type = str(ev.get("type") or "")

        if ev_type == "thread.started":
            tid = ev.get("thread_id") or ev.get("session_id") or ev.get("id")
            if tid:
                thread_id = str(tid)
        elif not thread_id and (ev.get("thread_id") or ev.get("session_id")):
            thread_id = str(ev.get("thread_id") or ev.get("session_id"))

        if ev_type in ("item.completed", "item.updated"):
            item = ev.get("item")
            if isinstance(item, dict):
                item_type = str(item.get("type") or "")
                if item_type in ("agent_message", "assistant_message", "message"):
                    text_val = item.get("text")
                    if isinstance(text_val, str) and text_val.strip():
                        if ev_type == "item.completed":
                            messages.append(text_val.strip())
                    elif isinstance(item.get("content"), list) and ev_type == "item.completed":
                        parts = []
                        for block in item["content"]:
                            if isinstance(block, dict) and isinstance(block.get("text"), str):
                                parts.append(block["text"])
                        if parts:
                            messages.append("\n".join(parts).strip())
                elif item_type == "error":
                    msg = item.get("message") or item.get("text")
                    if msg and not _is_feature_warning(str(msg)):
                        errors.append(str(msg))
        elif ev_type in ("error", "turn.failed"):
            err_field = ev.get("error")
            if isinstance(err_field, dict):
                msg = err_field.get("message") or err_field.get("code") or json.dumps(err_field)
            elif err_field:
                msg = str(err_field)
            else:
                msg = str(ev.get("message") or "Codex turn failed")
            if ev_type == "turn.failed" or not _is_feature_warning(str(msg)):
                errors.append(msg)

    output = "\n\n".join(m for m in messages if m).strip()
    if not output and plain_lines:
        output = "\n".join(plain_lines).strip()
    return thread_id, output, events, errors


class CodexAdapter(BaseAdapter):
    """Adapter for executing colonize soldier turns via real OpenAI Codex CLI (`codex exec`)."""

    backend_name = "codex"

    def __init__(self, default_timeout_sec: float = 600.0) -> None:
        self.default_timeout_sec = default_timeout_sec

    def build_command(
        self,
        req: dict[str, Any],
        *,
        launcher: list[str] | None = None,
        force_fresh: bool = False,
    ) -> tuple[list[str], dict[str, Any] | None]:
        """Build exact `codex exec` or `codex exec resume` argv matching installed Codex CLI."""
        exe_prefix = launcher or find_codex_launcher()
        if not exe_prefix:
            raise FileNotFoundError(
                "OpenAI Codex CLI ('codex.cmd' / 'codex') was not found on PATH or %APPDATA%\\npm. "
                "Install `@openai/codex` or set COLONIZE_CODEX_BIN."
            )

        member = req.get("member") or {}
        workspace_path = str(Path(req.get("workspace_path") or os.getcwd()).resolve())
        requested_model = member.get("model") or req.get("model")
        strict_model = bool(req.get("strict_model"))
        cli_model, fallback_event = resolve_codex_model(requested_model, strict=strict_model)

        session_id = req.get("session_id") or member.get("session_id")
        use_resume = (
            not force_fresh
            and bool(req.get("is_resume"))
            and _is_resumable_codex_session(session_id)
        )

        extra_flags: list[str] = []
        effort = member.get("model_reasoning_effort")
        if effort:
            extra_flags.extend(["-c", f'model_reasoning_effort="{effort}"'])
        raw_extra = os.environ.get("COLONIZE_CODEX_EXTRA_ARGS", "").strip()
        if raw_extra:
            extra_flags.extend(raw_extra.split())

        # Sandbox and working directory are exec options, before the resume
        # subcommand. Otherwise a resumed CLI can revert to read-only access.
        if req.get("codex_full_access") is True:
            cmd = [*exe_prefix, "exec", "--sandbox", "danger-full-access"]
        else:
            cmd = [*exe_prefix, "exec", "--sandbox", "workspace-write",
                   "--add-dir", str(Path(req.get("state_dir") or workspace_path).resolve())]
            if os.name == "nt":
                # Prefer native isolation without admin provisioning on supported Windows hosts.
                cmd.extend(["-c", "features.prefer_mxc=true"])
        cmd.extend(["-C", workspace_path])
        if use_resume:
            cmd.extend(["resume", "--all"])
        cmd.extend(["--json", "--skip-git-repo-check"])
        if cli_model:
            cmd.extend(["-m", cli_model])
        cmd.extend(extra_flags)
        if use_resume:
            cmd.append(str(session_id))
        cmd.append("-")

        return cmd, fallback_event

    def _invoke_subprocess(
        self,
        cmd: list[str],
        prompt_text: str,
        cwd: str,
        env: dict[str, str],
        timeout_sec: float,
    ) -> subprocess.CompletedProcess[str]:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        return subprocess.run(
            cmd,
            input=prompt_text,
            text=True,
            encoding="utf-8",
            errors="replace",
            capture_output=True,
            cwd=cwd,
            env=env,
            timeout=timeout_sec,
            creationflags=creationflags,
        )

    def run_turn(self, req: dict[str, Any]) -> dict[str, Any]:
        launcher = find_codex_launcher()
        if not launcher:
            return make_turn_result(
                ok=False,
                session_id=req.get("session_id"),
                error=(
                    "OpenAI Codex CLI ('codex.cmd' / 'codex') was not found on PATH or "
                    "%APPDATA%\\npm. Install `@openai/codex` or set COLONIZE_CODEX_BIN."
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
        env = build_worker_env(req)
        # A standalone CLI has no access to the parent desktop runtime's
        # provisioning service or tool pipe. Keep its own workspace sandbox.
        for key in ("CODEX_WINDOWS_REGISTERED_CORE", "CODEX_WINDOWS_SANDBOX_PACKAGE_FAMILY",
                    "CODEX_APP_RUNTIME_CLI_PATH", "CODEX_APP_TOOLS_PIPE_PATH",
                    "CODEX_MCP_PARENT_BINDING", "CODEX_MCP_PARENT_PID",
                    "CODEX_THREAD_ID", "CODEX_SESSION_ID"):
            env.pop(key, None)
        framed_prompt = build_worker_prompt(req)

        cmd, fallback_event = self.build_command(req, launcher=launcher, force_fresh=False)
        initial_events: list[dict[str, Any]] = []
        if fallback_event:
            initial_events.append(fallback_event)

        try:
            proc = self._invoke_subprocess(
                cmd=cmd,
                prompt_text=framed_prompt,
                cwd=str(workspace_dir),
                env=env,
                timeout_sec=timeout_sec,
            )
        except subprocess.TimeoutExpired as exc:
            partial_out = exc.stdout if isinstance(exc.stdout, str) else ""
            tid, parsed_out, parsed_events, _ = parse_codex_jsonl(partial_out)
            return make_turn_result(
                ok=False,
                session_id=tid or req.get("session_id"),
                output=parsed_out,
                events=[*initial_events, *parsed_events],
                error=f"Codex CLI turn timed out after {timeout_sec:.0f}s.",
                quota_exhausted=False,
            )
        except OSError as exc:
            return make_turn_result(
                ok=False,
                session_id=req.get("session_id"),
                events=initial_events,
                error=f"Failed to launch Codex CLI: {exc}",
            )

        # If `codex exec resume <session_id>` failed because the session does not exist locally
        # (for example after a cross-member fork seed), fall back once to a fresh `codex exec`.
        combined_diag = f"{proc.stdout}\n{proc.stderr}".lower()
        used_resume = "resume" in cmd
        if (
            proc.returncode != 0
            and used_resume
            and "session" in combined_diag
            and any(
                phrase in combined_diag
                for phrase in ("not found", "no session", "does not exist", "unknown session", "invalid")
            )
        ):
            fresh_req = dict(req, is_resume=False)
            fresh_prompt = build_worker_prompt(fresh_req)
            fresh_cmd, _ = self.build_command(fresh_req, launcher=launcher, force_fresh=True)
            initial_events.append(
                {
                    "type": "adapter.resume_fallback",
                    "previous_session_id": req.get("session_id"),
                    "reason": "Session ID not found in Codex store; retried with fresh `codex exec`.",
                }
            )
            try:
                proc = self._invoke_subprocess(
                    cmd=fresh_cmd,
                    prompt_text=fresh_prompt,
                    cwd=str(workspace_dir),
                    env=env,
                    timeout_sec=timeout_sec,
                )
            except subprocess.TimeoutExpired as exc:
                partial_out = exc.stdout if isinstance(exc.stdout, str) else ""
                tid, parsed_out, parsed_events, _ = parse_codex_jsonl(partial_out)
                return make_turn_result(
                    ok=False,
                    session_id=tid or req.get("session_id"),
                    output=parsed_out,
                    events=[*initial_events, *parsed_events],
                    error=f"Codex CLI fallback turn timed out after {timeout_sec:.0f}s.",
                )
            except OSError as exc:
                return make_turn_result(
                    ok=False,
                    session_id=req.get("session_id"),
                    events=initial_events,
                    error=f"Failed to launch Codex CLI on resume fallback: {exc}",
                )

        thread_id, output, parsed_events, json_errors = parse_codex_jsonl(proc.stdout)
        all_events = [*initial_events, *parsed_events]
        effective_session_id = thread_id or (
            str(req.get("session_id")) if _is_resumable_codex_session(req.get("session_id")) else None
        )

        quota_hit = detect_quota_exhausted(
            proc.stderr,
            proc.stdout if proc.returncode else "",
            *json_errors,
            events=parsed_events,
        )

        ok = proc.returncode == 0 and not json_errors and not quota_hit
        error_msg: str | None = None
        if not ok:
            if json_errors:
                error_msg = "; ".join(json_errors)
            else:
                stderr_clean = [
                    ln.strip()
                    for ln in (proc.stderr or "").splitlines()
                    if ln.strip() and not ln.lstrip().startswith("WARNING:")
                ]
                tail = "\n".join(stderr_clean[-8:]) if stderr_clean else (output[-500:] if output else "")
                error_msg = (
                    f"Codex CLI exited with code {proc.returncode}"
                    + (f": {tail}" if tail else "")
                )

        return make_turn_result(
            ok=ok,
            session_id=effective_session_id,
            output=output,
            events=all_events,
            error=error_msg,
            quota_exhausted=quota_hit,
        )
