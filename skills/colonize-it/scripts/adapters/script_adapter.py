"""Deterministic programmable/rule-driven soldier, inspector, and stall-radar adapter."""

from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .base import (
    DEFAULT_PYTHON_EXE,
    BaseAdapter,
    build_worker_env,
    make_turn_result,
    resolve_state_dir,
    resolve_colonize_root,
)

ScriptHandler = Callable[[dict[str, Any]], dict[str, Any] | str | None]

_HANDLERS_LOCK = threading.RLock()
_REGISTERED_HANDLERS: dict[str, ScriptHandler] = {}

_SLEEP_RX = re.compile(r"\[script:sleep=([0-9]+(?:\.[0-9]+)?)\]", re.IGNORECASE)
_QUOTA_RX = re.compile(
    r"(?:\[script:quota\]|\[simulate_quota_exhausted\]|\bSIMULATE_QUOTA_EXHAUSTED\b)",
    re.IGNORECASE,
)
_ERROR_RX = re.compile(
    r"(?:\[script:error(?:=([^\]]+))?\]|\[simulate_error\]|\bSIMULATE_TURN_ERROR\b)",
    re.IGNORECASE,
)
_AUTO_REPLY_RX = re.compile(r"\[auto_reply:\s*((?:\[[^\]]*\]|[^\]])+)\]", re.IGNORECASE)
_WRITE_BLOCK_RX = re.compile(
    r"\[script:write\s+([^\s<\]]+)\s*<<<\s*(.*?)\s*>>>\]",
    re.IGNORECASE | re.DOTALL,
)
_WRITE_LINE_RX = re.compile(
    r"^SCRIPT_WRITE:\s*([^\s:]+)\s*::\s*(.+)$",
    re.IGNORECASE | re.MULTILINE,
)
_POST_BLOCK_RX = re.compile(
    r"\[script:post(?:\s+sector=([a-z0-9_-]+))?\s*<<<\s*(.*?)\s*>>>\]",
    re.IGNORECASE | re.DOTALL,
)
_POST_INLINE_RX = re.compile(
    r"\[script:post(?:\s+sector=([a-z0-9_-]+))?\s+((?:\[[^\]]*\]|[^\]])+)\]",
    re.IGNORECASE,
)
_POST_LINE_RX = re.compile(
    r"^SCRIPT_POST(?:\(([a-z0-9_-]+)\))?:\s*(.+)$",
    re.IGNORECASE | re.MULTILINE,
)


def register_script_handler(member_name: str, handler: ScriptHandler) -> None:
    """Register a Python callback `handler(req)` for `member_name` (or `'*'` wildcard)."""
    with _HANDLERS_LOCK:
        _REGISTERED_HANDLERS[member_name.strip()] = handler


def unregister_script_handler(member_name: str) -> None:
    """Remove a previously registered script handler."""
    with _HANDLERS_LOCK:
        _REGISTERED_HANDLERS.pop(member_name.strip(), None)


def clear_script_handlers() -> None:
    """Clear all registered script handlers."""
    with _HANDLERS_LOCK:
        _REGISTERED_HANDLERS.clear()


def _lookup_handler(member_name: str) -> ScriptHandler | None:
    with _HANDLERS_LOCK:
        if member_name in _REGISTERED_HANDLERS:
            return _REGISTERED_HANDLERS[member_name]
        if "-" in member_name:
            prefix = member_name.rsplit("-", 1)[0]
            if f"{prefix}-*" in _REGISTERED_HANDLERS:
                return _REGISTERED_HANDLERS[f"{prefix}-*"]
        return _REGISTERED_HANDLERS.get("*")


class ScriptAdapter(BaseAdapter):
    """
    Deterministic, zero-quota adapter for automated parity testing, demos, and built-in `@radar`.

    Supports:
    - Registered Python callbacks via `register_script_handler(name, fn)` or `req["handler"]`
    - Inline directives in prompts/briefs:
      - `[script:sleep=0.5]`
      - `[script:quota]` / `SIMULATE_QUOTA_EXHAUSTED`
      - `[script:error=reason]` / `SIMULATE_TURN_ERROR`
      - `[script:write rel/path.txt <<< content >>>]` or `SCRIPT_WRITE: rel/path.txt :: content`
      - `[script:post sector=main <<< @inspector [captured] ready >>>]` or `[script:post @inspector [captured] ok]`
    - Built-in stall diagnosis when `role == "radar"` is woken with a `[radar] tick` or `check_stall`.
    """

    def __init__(self, variant: str = "script") -> None:
        self.variant = (variant or "script").strip().lower()
        self.backend_name = "mock" if self.variant == "mock" else "script"

    @staticmethod
    def _post_to_comms(
        req: dict[str, Any],
        *,
        sender: str,
        sector: str,
        text: str,
    ) -> dict[str, Any]:
        """Publish a scripted post to the active colonize comms."""
        eng_ref = req.get("engine")
        if eng_ref is not None and hasattr(eng_ref, "post_message"):
            return eng_ref.post_message(text=text, sender=sender, sector=sector)

        workspace_path = str(req.get("workspace_path") or os.getcwd())
        colonize_root = req.get("workspace_dir") or resolve_colonize_root(workspace_path, req.get("state_dir"))
        env = build_worker_env(req)
        cmd = [
            DEFAULT_PYTHON_EXE,
            str(Path(__file__).resolve().parents[1] / "colonize.py"),
            "--workspace",
            colonize_root,
            "--json",
            "post",
            "--sender",
            sender,
            "--sector",
            sector,
            "--text",
            text,
        ]
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        try:
            proc = subprocess.run(
                cmd,
                text=True,
                encoding="utf-8",
                errors="replace",
                capture_output=True,
                cwd=colonize_root,
                env=env,
                timeout=15.0,
                creationflags=creationflags,
            )
            if proc.returncode == 0:
                out = (proc.stdout or "").strip()
                try:
                    return json.loads(out)
                except Exception:
                    return {"ok": True, "stdout": out}
        except Exception:
            pass

        try:
            from colonize_core.engine import ColonizeEngine

            with ColonizeEngine(colonize_root, state_dir=req.get("state_dir"), auto_dispatch=False) as eng:
                return eng.post_message(text=text, sender=sender, sector=sector)
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def _evaluate_radar_tick(
        self,
        req: dict[str, Any],
        member_name: str,
    ) -> tuple[str, list[dict[str, Any]]]:
        """Inspect `.colonize/colony.json` and `.colonize/comms.jsonl` on a radar tick and break stalls."""
        workspace_path = str(req.get("workspace_path") or os.getcwd())
        state_dir = Path(resolve_state_dir(workspace_path, req.get("state_dir")))
        colonize_file = state_dir / "colony.json"
        comms_file = state_dir / "comms.jsonl"
        events: list[dict[str, Any]] = []

        if not colonize_file.is_file():
            return f"[{member_name}] No colony.json state present; radar idle.", events

        try:
            state = json.loads(colonize_file.read_text(encoding="utf-8"))
        except Exception as exc:
            return f"[{member_name}] Failed reading colony.json: {exc}", events

        if state.get("captured"):
            return f"[{member_name}] Colonize marked captured; radar dormant.", events

        raw_members = state.get("members") or []
        members: list[dict[str, Any]] = (
            list(raw_members.values()) if isinstance(raw_members, dict) else list(raw_members)
        )

        live_soldiers = [
            m
            for m in members
            if isinstance(m, dict)
            and m.get("state") != "retired"
            and m.get("role") not in ("general", "radar", "chronicle")
            and not str(m.get("name") or "").startswith(("radar", "chronicle"))
        ]
        if any(m.get("state") == "deployed" for m in live_soldiers):
            return f"[{member_name}] Soldiers currently active; no stall.", events

        posts: list[dict[str, Any]] = []
        if comms_file.is_file():
            for ln in comms_file.read_text(encoding="utf-8", errors="replace").splitlines():
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    p = json.loads(ln)
                    if isinstance(p, dict) and not p.get("direct_to"):
                        posts.append(p)
                except Exception:
                    continue

        if posts and posts[-1].get("is_stall"):
            return f"[{member_name}] Latest post #{posts[-1].get('seq')} is already a stall alert.", events

        last_post_by_member: dict[str, int] = {}
        for p in posts:
            sender = str(p.get("sender") or "")
            seq = int(p.get("seq") or 0)
            if sender:
                last_post_by_member[sender] = seq

        for soldier in live_soldiers:
            wname = str(soldier.get("name") or "")
            w_last = last_post_by_member.get(wname, 0)
            for p in reversed(posts):
                seq = int(p.get("seq") or 0)
                if seq <= w_last:
                    break
                mentions = p.get("mentions") or []
                if wname in mentions and p.get("sender") != member_name:
                    alert = f"@{wname} [stalled] #{seq} needs your response."
                    res = self._post_to_comms(req, sender=member_name, sector="main", text=alert)
                    events.append({"type": "script.radar_alert", "target": wname, "result": res})
                    return alert, events

        latest_seq = posts[-1].get("seq") if posts else 0
        standby_names = ", ".join(str(m.get("name")) for m in live_soldiers) or "none"
        alert = (
            f"@general [stalled] All soldiers standby ({standby_names}); "
            f"latest comms post is #{latest_seq}."
        )
        res = self._post_to_comms(req, sender=member_name, sector="main", text=alert)
        events.append({"type": "script.radar_alert", "target": "general", "result": res})
        return alert, events

    def run_turn(self, req: dict[str, Any]) -> dict[str, Any]:
        member = req.get("member") or {}
        member_name = str(member.get("name") or "soldier")
        member_role = str(member.get("role") or "soldier")
        existing_sid = req.get("session_id") or member.get("session_id")
        session_id = (
            str(existing_sid)
            if existing_sid
            else f"{self.backend_name}-{member_name}-{uuid.uuid4().hex[:8]}"
        )

        # 1. Check direct or registered Python callable handler first.
        inline_handler = req.get("handler") or member.get("handler")
        handler = inline_handler if callable(inline_handler) else _lookup_handler(member_name)
        if callable(handler):
            try:
                custom_res = handler(req)
                if isinstance(custom_res, dict):
                    return make_turn_result(
                        ok=bool(custom_res.get("ok", True)),
                        session_id=str(custom_res.get("session_id") or session_id),
                        output=str(custom_res.get("output") or ""),
                        events=list(custom_res.get("events") or [{"type": "script.handler", "member": member_name}]),
                        error=custom_res.get("error"),
                        quota_exhausted=bool(custom_res.get("quota_exhausted", False)),
                    )
                return make_turn_result(
                    ok=True,
                    session_id=session_id,
                    output=str(custom_res or ""),
                    events=[{"type": "script.handler", "member": member_name}],
                )
            except Exception as exc:
                return make_turn_result(
                    ok=False,
                    session_id=session_id,
                    events=[{"type": "script.handler_error", "member": member_name}],
                    error=str(exc),
                )

        raw_prompt = str(req.get("directive_text", req.get("prompt")) or "")
        script_spec = str(member.get("script") or "")
        directive_source = f"{script_spec}\n{raw_prompt}".strip()
        events: list[dict[str, Any]] = [
            {
                "type": "script.turn_started",
                "member": member_name,
                "role": member_role,
                "is_resume": bool(req.get("is_resume")),
                "session_id": session_id,
            }
        ]

        # 2. Optional sleep directive for testing `state == "deployed"` concurrency.
        sleep_match = _SLEEP_RX.search(directive_source)
        if sleep_match:
            delay = min(max(float(sleep_match.group(1)), 0.0), 30.0)
            time.sleep(delay)
            events.append({"type": "script.sleep", "seconds": delay})

        # 3. Quota simulation directive.
        member_model = str(member.get("model") or "").strip().lower()
        if member_model == "mock-quota-exhausted" or _QUOTA_RX.search(directive_source):
            err_msg = f"429 insufficient_quota: simulated quota exhaustion for {member.get('model') or 'script-model'}"
            events.append({"type": "script.quota_exhausted", "error": err_msg})
            return make_turn_result(
                ok=False,
                session_id=session_id,
                output="",
                events=events,
                error=err_msg,
                quota_exhausted=True,
            )

        # 4. Error simulation directive.
        err_match = _ERROR_RX.search(directive_source)
        if member_model == "mock-error" or err_match:
            reason = (
                (err_match.group(1) if err_match and err_match.lastindex else None)
                or f"Simulated turn failure for {member_name}"
            ).strip()
            events.append({"type": "script.error", "error": reason})
            return make_turn_result(
                ok=False,
                session_id=session_id,
                output="",
                events=events,
                error=reason,
                quota_exhausted=False,
            )

        # 5. Deterministic file-write directives inside `workspace_path`.
        workspace_dir = Path(str(req.get("workspace_path") or os.getcwd())).resolve()
        written_files: list[str] = []
        write_ops: list[tuple[str, str]] = [
            *[(m.group(1).strip(), m.group(2)) for m in _WRITE_BLOCK_RX.finditer(directive_source)],
            *[(m.group(1).strip(), m.group(2)) for m in _WRITE_LINE_RX.finditer(directive_source)],
        ]
        for rel_path, content in write_ops:
            target = (workspace_dir / rel_path).resolve()
            if workspace_dir == target or workspace_dir in target.parents:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content, encoding="utf-8")
                written_files.append(str(target))
                events.append({"type": "script.file_written", "path": str(target)})

        # 6. Deterministic comms-post directives.
        sectors = list(member.get("sectors") or ["main"])
        non_main = [c for c in sectors if c != "main"]
        default_ch = non_main[0] if non_main else "main"

        # Strip matched block directives first so inline regex doesn't re-match them.
        post_ops: list[tuple[str, str]] = []
        cleaned_for_inline = directive_source
        for m in _POST_BLOCK_RX.finditer(directive_source):
            ch = (m.group(1) or default_ch).strip()
            post_ops.append((ch, m.group(2).strip()))
        cleaned_for_inline = _POST_BLOCK_RX.sub("", cleaned_for_inline)

        for m in _POST_INLINE_RX.finditer(cleaned_for_inline):
            ch = (m.group(1) or default_ch).strip()
            post_ops.append((ch, m.group(2).strip()))

        for m in _POST_LINE_RX.finditer(cleaned_for_inline):
            ch = (m.group(1) or default_ch).strip()
            post_ops.append((ch, m.group(2).strip()))

        for m in _AUTO_REPLY_RX.finditer(cleaned_for_inline):
            reply_txt = m.group(1).strip()
            if reply_txt:
                post_ops.append(("main", reply_txt))

        posted_texts: list[str] = []
        for ch, msg_text in post_ops:
            if not msg_text:
                continue
            res = self._post_to_comms(req, sender=member_name, sector=ch, text=msg_text)
            if not res.get("ok"):
                return make_turn_result(ok=False, session_id=session_id, events=events,
                                        error=str(res.get("error") or "Board post failed"))
            posted_texts.append(msg_text)
            events.append({"type": "script.post_message", "sector": ch, "text": msg_text, "result": res})

        # 7. Built-in stall radar tick handling.
        is_radar = member_role == "radar" or member_name.startswith("radar")
        if is_radar and not post_ops:
            lowered_prompt = raw_prompt.lower()
            if "[radar] tick" in lowered_prompt or "check_stall" in lowered_prompt or "tick:" in lowered_prompt:
                mon_out, mon_events = self._evaluate_radar_tick(req, member_name)
                events.extend(mon_events)
                return make_turn_result(
                    ok=True,
                    session_id=session_id,
                    output=mon_out,
                    events=events,
                )
            return make_turn_result(
                ok=True,
                session_id=session_id,
                output=f"[{member_name}] Stall radar armed and standby.",
                events=events,
            )

        summary_parts = [f"[{member_name}] Completed {self.backend_name} turn ({member_role})."]
        if written_files:
            summary_parts.append(f"Wrote {len(written_files)} file(s): {', '.join(written_files)}")
        if posted_texts:
            summary_parts.append(f"Posted {len(posted_texts)} message(s) to comms.")

        events.append({"type": "script.turn_completed", "member": member_name})
        return make_turn_result(
            ok=True,
            session_id=session_id,
            output=" ".join(summary_parts),
            events=events,
            error=None,
            quota_exhausted=False,
        )
