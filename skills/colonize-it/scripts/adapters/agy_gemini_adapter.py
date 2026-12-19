"""Google Antigravity (`agy`) / Gemini CLI (`gemini`) + `GEMINI_API_KEY` REST fallback adapter."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any

from .base import (
    BaseAdapter,
    build_worker_env,
    build_worker_prompt,
    detect_quota_exhausted,
    make_turn_result,
    resolve_state_dir,
    resolve_colonize_root,
)

AGY_PLACEHOLDER_MODELS = frozenset(
    {
        "",
        "default",
        "auto",
        "inherit",
        "agy",
        "antigravity",
        "gemini",
        "gemini-default",
        "agy-default",
        "none",
    }
)
DEFAULT_GEMINI_REST_MODEL = "gemini-flash-latest"


def find_agy_or_gemini_launcher(variant: str = "agy") -> tuple[str, list[str]] | None:
    """
    Locate `agy` or `gemini` CLI binary.

    Returns `(flavor, argv_prefix)` where `flavor` is `'agy'` or `'gemini'`, or None if absent.
    """
    norm = (variant or "agy").strip().lower()
    prefer_gemini = norm in ("gemini", "gemini-cli")

    env_checks = (
        [("gemini", "COLONIZE_GEMINI_BIN"), ("agy", "COLONIZE_AGY_BIN")]
        if prefer_gemini
        else [("agy", "COLONIZE_AGY_BIN"), ("gemini", "COLONIZE_GEMINI_BIN")]
    )
    for flavor, env_key in env_checks:
        explicit = os.environ.get(env_key, "").strip()
        if not explicit:
            continue
        p = Path(explicit).expanduser()
        if p.exists():
            if p.suffix.lower() == ".ps1":
                return flavor, [
                    "powershell.exe",
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(p),
                ]
            return flavor, [str(p)]
        hit = shutil.which(explicit)
        if hit:
            return flavor, [hit]

    search_order = (
        [("gemini", ("gemini.cmd", "gemini.exe", "gemini")), ("agy", ("agy.cmd", "agy.exe", "agy"))]
        if prefer_gemini
        else [("agy", ("agy.cmd", "agy.exe", "agy")), ("gemini", ("gemini.cmd", "gemini.exe", "gemini"))]
    )

    for flavor, names in search_order:
        for name in names:
            hit = shutil.which(name)
            if hit:
                if hit.lower().endswith(".ps1"):
                    return flavor, [
                        "powershell.exe",
                        "-NoProfile",
                        "-ExecutionPolicy",
                        "Bypass",
                        "-File",
                        hit,
                    ]
                return flavor, [hit]

        if os.name == "nt":
            if flavor == "agy":
                win_paths = [
                    Path(os.environ.get("LOCALAPPDATA", "")) / "agy" / "bin" / "agy.exe",
                    Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Antigravity" / "bin" / "agy.cmd",
                    Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Antigravity" / "agy.exe",
                    Path(os.environ.get("APPDATA", "")) / "npm" / "agy.cmd",
                ]
            else:
                win_paths = [
                    Path(os.environ.get("APPDATA", "")) / "npm" / "gemini.cmd",
                ]
            for wp in win_paths:
                if str(wp) and wp.is_file():
                    return flavor, [str(wp)]

    return None


def parse_agy_gemini_output(stdout_text: str) -> tuple[str | None, str, list[dict[str, Any]], list[str]]:
    """Parse JSON or JSONL or plain-text output from `agy` or `gemini` CLI."""
    stripped = (stdout_text or "").strip()
    if not stripped:
        return None, "", [], []

    session_id: str | None = None
    messages: list[str] = []
    events: list[dict[str, Any]] = []
    errors: list[str] = []

    try:
        obj = json.loads(stripped)
        if isinstance(obj, dict):
            events.append(obj)
            sid = obj.get("session_id") or obj.get("conversation_id") or obj.get("id")
            if sid:
                session_id = str(sid)
            if obj.get("status") == "ERROR" and not obj.get("error"):
                errors.append("Antigravity reported an error")
            if obj.get("error"):
                err = obj["error"]
                errors.append(str(err.get("message") or err) if isinstance(err, dict) else str(err))
            resp = obj.get("response") or obj.get("output") or obj.get("result") or obj.get("text")
            if isinstance(resp, str) and resp.strip():
                messages.append(resp.strip())
            return session_id, "\n\n".join(messages), events, errors
    except json.JSONDecodeError:
        pass

    plain_lines: list[str] = []
    for line in stripped.splitlines():
        ln = line.strip()
        if ln.startswith("{"):
            try:
                ev = json.loads(ln)
                if isinstance(ev, dict):
                    events.append(ev)
                    sid = ev.get("session_id") or ev.get("conversation_id")
                    if sid:
                        session_id = str(sid)
                    txt = ev.get("response") or ev.get("text") or ev.get("content")
                    if isinstance(txt, str) and txt.strip():
                        messages.append(txt.strip())
                    if ev.get("error"):
                        err = ev["error"]
                        errors.append(str(err.get("message") or err) if isinstance(err, dict) else str(err))
                    continue
            except json.JSONDecodeError:
                pass
        plain_lines.append(line)

    output = "\n\n".join(messages).strip() if messages else "\n".join(plain_lines).strip()
    return session_id, output, events, errors


class AgyGeminiAdapter(BaseAdapter):
    """Adapter for Antigravity (`agy`), Gemini CLI (`gemini`), or `GEMINI_API_KEY` REST fallback."""

    def __init__(self, variant: str = "agy", default_timeout_sec: float = 600.0) -> None:
        self.variant = (variant or "agy").strip().lower()
        self.backend_name = "gemini" if "gemini" in self.variant else "agy"
        self.default_timeout_sec = default_timeout_sec

    def build_command(
        self,
        req: dict[str, Any],
        *,
        flavor: str | None = None,
        launcher: list[str] | None = None,
    ) -> list[str]:
        """Build CLI invocation for `agy` or `gemini`."""
        resolved_flavor = flavor or ("gemini" if "gemini" in self.variant else "agy")
        exe_prefix = launcher or [resolved_flavor]
        member = req.get("member") or {}
        model = str(member.get("model") or req.get("model") or "").strip()
        session_id = req.get("session_id") or member.get("session_id")
        is_resume = (
            bool(req.get("is_resume"))
            and bool(session_id)
            and not str(session_id).startswith(("fork-", "script-", "mock-", "gemini-rest-"))
        )

        if resolved_flavor == "gemini":
            cmd = [*exe_prefix, "-p", "", "--output-format", "json"]
            if model and model.lower() not in AGY_PLACEHOLDER_MODELS:
                cmd.extend(["-m", model])
            if is_resume:
                cmd.extend(["--resume", str(session_id)])
            return cmd

        # Antigravity `agy` CLI invocation; full prompt delivered via stdin (or `-p -`).
        cmd = [*exe_prefix, "-p", "-", "--output-format", "json"]
        if model and model.lower() not in AGY_PLACEHOLDER_MODELS:
            cmd.extend(["--model", model])
        if is_resume:
            cmd.extend(["--resume", str(session_id)])
        return cmd

    def _run_gemini_rest_fallback(
        self,
        req: dict[str, Any],
        api_key: str,
    ) -> dict[str, Any]:
        """Pure-stdlib `urllib.request` fallback against Gemini `generateContent` REST API."""
        member = req.get("member") or {}
        member_name = str(member.get("name") or "soldier")
        requested_model = str(member.get("model") or req.get("model") or "").strip()
        model_id = (
            DEFAULT_GEMINI_REST_MODEL
            if requested_model.lower() in AGY_PLACEHOLDER_MODELS or not requested_model.startswith("gemini-")
            else requested_model
        )

        workspace_path = str(req.get("workspace_path") or os.getcwd())
        colonize_root = req.get("workspace_dir") or resolve_colonize_root(workspace_path, req.get("state_dir"))
        state_dir = Path(resolve_state_dir(workspace_path, req.get("state_dir")))
        sessions_dir = state_dir / "sessions"
        sessions_dir.mkdir(parents=True, exist_ok=True)

        existing_sid = req.get("session_id") or member.get("session_id")
        if req.get("is_resume") and existing_sid and str(existing_sid).startswith("gemini-rest-"):
            session_id = str(existing_sid)
        else:
            session_id = f"gemini-rest-{member_name}-{uuid.uuid4().hex[:10]}"

        session_file = sessions_dir / f"{session_id}.json"
        history: list[dict[str, Any]] = []
        if req.get("is_resume") and session_file.is_file():
            try:
                loaded = json.loads(session_file.read_text(encoding="utf-8"))
                if isinstance(loaded, list):
                    history = loaded
            except Exception:
                history = []

        framed_prompt = build_worker_prompt(req)
        history.append({"role": "user", "parts": [{"text": framed_prompt}]})

        tools_decl = [
            {
                "functionDeclarations": [
                    {
                        "name": "read_comms",
                        "description": "Read messages from the shared colonize message comms.",
                        "parameters": {
                            "type": "OBJECT",
                            "properties": {
                                "since": {"type": "INTEGER", "description": "Sequence cursor."},
                                "sector": {"type": "STRING", "description": "Optional sector name or '*'."},
                            },
                        },
                    },
                    {
                        "name": "post_message",
                        "description": "Post a message to the shared colonize message comms.",
                        "parameters": {
                            "type": "OBJECT",
                            "properties": {
                                "text": {"type": "STRING", "description": "Message text with @mention."},
                                "sector": {"type": "STRING", "description": "Target sector (default main)."},
                            },
                            "required": ["text"],
                        },
                    },
                ]
            }
        ]

        events: list[dict[str, Any]] = []
        text_chunks: list[str] = []
        timeout_sec = float(req.get("timeout") or self.default_timeout_sec)
        base_url = os.environ.get(
            "COLONIZE_GEMINI_API_BASE",
            "https://generativelanguage.googleapis.com/v1beta",
        ).rstrip("/")
        endpoint = f"{base_url}/models/{urllib.parse.quote(model_id)}:generateContent?key={urllib.parse.quote(api_key)}"

        for _step in range(6):
            payload = {"contents": history, "tools": tools_decl}
            body_bytes = json.dumps(payload).encode("utf-8")
            http_req = urllib.request.Request(
                endpoint,
                data=body_bytes,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            try:
                with urllib.request.urlopen(http_req, timeout=min(timeout_sec, 120.0)) as resp:
                    resp_data = json.loads(resp.read().decode("utf-8", errors="replace"))
            except urllib.error.HTTPError as exc:
                err_body = ""
                try:
                    err_body = exc.read().decode("utf-8", errors="replace")
                except Exception:
                    pass
                err_text = f"Gemini REST HTTP {exc.code}: {err_body or exc.reason}"
                quota = exc.code == 429 or detect_quota_exhausted(err_text)
                return make_turn_result(
                    ok=False,
                    session_id=session_id,
                    output="\n\n".join(text_chunks),
                    events=events,
                    error=err_text,
                    quota_exhausted=quota,
                )
            except Exception as exc:
                return make_turn_result(
                    ok=False,
                    session_id=session_id,
                    output="\n\n".join(text_chunks),
                    events=events,
                    error=f"Gemini REST request failed: {exc}",
                )

            events.append({"type": "gemini_rest.response", "model": model_id, "data": resp_data})
            candidates = resp_data.get("candidates") or []
            if not candidates:
                break
            content = candidates[0].get("content") or {}
            parts = content.get("parts") or []
            history.append({"role": "model", "parts": parts})

            fn_responses: list[dict[str, Any]] = []
            for part in parts:
                if isinstance(part.get("text"), str) and part["text"].strip():
                    text_chunks.append(part["text"].strip())
                fn_call = part.get("functionCall")
                if isinstance(fn_call, dict):
                    fn_name = str(fn_call.get("name") or "")
                    fn_args = fn_call.get("args") if isinstance(fn_call.get("args"), dict) else {}
                    tool_result = self._dispatch_local_comms_tool(
                        colonize_root=colonize_root,
                        state_dir=str(state_dir),
                        member_name=member_name,
                        tool_name=fn_name,
                        tool_args=fn_args,
                    )
                    events.append(
                        {
                            "type": "gemini_rest.tool_call",
                            "tool": fn_name,
                            "args": fn_args,
                            "result": tool_result,
                        }
                    )
                    fn_responses.append(
                        {
                            "functionResponse": {
                                "name": fn_name,
                                "response": {"result": tool_result},
                            }
                        }
                    )

            if not fn_responses:
                break
            history.append({"role": "user", "parts": fn_responses})

        try:
            session_file.write_text(json.dumps(history, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass

        return make_turn_result(
            ok=True,
            session_id=session_id,
            output="\n\n".join(text_chunks).strip(),
            events=events,
            error=None,
            quota_exhausted=False,
        )

    @staticmethod
    def _dispatch_local_comms_tool(
        *,
        colonize_root: str,
        state_dir: str | None = None,
        member_name: str,
        tool_name: str,
        tool_args: dict[str, Any],
    ) -> dict[str, Any]:
        """Execute `read_comms` or `post_message` via `ColonizeEngine` during Gemini REST turns."""
        try:
            from colonize_core.engine import ColonizeEngine

            with ColonizeEngine(colonize_root, state_dir=state_dir, auto_dispatch=False) as eng:
                if tool_name == "read_comms":
                    return eng.read_comms(
                        since=int(tool_args.get("since") or 0),
                        sector=tool_args.get("sector"),
                        viewer=member_name,
                    )
                if tool_name == "post_message":
                    return eng.post_message(
                        text=str(tool_args.get("text") or ""),
                        sender=member_name,
                        sector=str(tool_args.get("sector") or "main"),
                    )
                return {"error": f"Unknown tool: {tool_name}"}
        except Exception as exc:
            return {"error": str(exc)}

    def run_turn(self, req: dict[str, Any]) -> dict[str, Any]:
        found = find_agy_or_gemini_launcher(self.variant)
        if not found:
            api_key = (
                os.environ.get("GEMINI_API_KEY", "").strip()
                or os.environ.get("GOOGLE_API_KEY", "").strip()
            )
            if api_key:
                return self._run_gemini_rest_fallback(req, api_key)
            return make_turn_result(
                ok=False,
                session_id=req.get("session_id"),
                error=(
                    f"Neither '{self.variant}' ('agy'/'gemini') CLI binary on PATH nor "
                    "GEMINI_API_KEY environment variable is configured. "
                    "Set COLONIZE_AGY_BIN / COLONIZE_GEMINI_BIN or export GEMINI_API_KEY."
                ),
            )

        flavor, launcher = found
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
        cmd = self.build_command(req, flavor=flavor, launcher=launcher)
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
                error=f"{flavor} CLI turn timed out after {timeout_sec:.0f}s.",
            )
        except OSError as exc:
            return make_turn_result(
                ok=False,
                session_id=req.get("session_id"),
                error=f"Failed to launch {flavor} CLI: {exc}",
            )

        sid, output, events, errors = parse_agy_gemini_output(proc.stdout)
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
                    f"{flavor} CLI exited with code {proc.returncode}"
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


def discover_gemini_models():
    import tempfile
    import time
    import hashlib

    rows = []
    key = os.getenv("GEMINI_API_KEY")
    for backend in ("agy", "gemini"):
        launcher = find_agy_or_gemini_launcher(backend)
        available = bool(launcher and launcher[0] == backend)
        if backend == "gemini" and key:
            cache = Path.home() / ".cache/colonize-it" / (hashlib.sha256(key.encode()).hexdigest()[:16]+".json")
            try:
                if cache.exists() and time.time()-cache.stat().st_mtime < 86400:
                    data = json.loads(cache.read_text())
                else:
                    req = urllib.request.Request("https://generativelanguage.googleapis.com/v1beta/models?pageSize=1000",
                                                 headers={"x-goog-api-key": key})
                    with urllib.request.urlopen(req, timeout=2) as response:
                        data = json.load(response)
                    cache.parent.mkdir(parents=True, exist_ok=True)
                    with tempfile.NamedTemporaryFile(mode="w", dir=cache.parent, delete=False) as tmp:
                        json.dump(data, tmp)
                    os.replace(tmp.name, cache)
                for item in data.get("models", []):
                    slug = item["name"].removeprefix("models/")
                    if (slug.startswith("gemini-") and "generateContent" in item.get("supportedGenerationMethods", [])
                            and not any(x in slug for x in ("image", "tts", "audio", "robotics", "computer-use"))):
                        rows.append(dict(backend=backend, id=slug, description=item.get("description", ""), available=True))
                available = available or any(m["backend"] == backend for m in rows)
            except (OSError, ValueError, KeyError, TimeoutError):
                pass
        rows.append(dict(id=backend+"-default", backend=backend, available=available, default=True))
    return rows
