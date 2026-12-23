"""Background worker turn dispatcher, transcript recorder, and built-in fallback adapter."""

from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
import re
import sys
import threading
import time
from typing import TYPE_CHECKING, Any, Callable

from .models import SwarmError, now_iso

if TYPE_CHECKING:
    from .engine import SwarmEngine

REPO_ROOT = str(Path(__file__).resolve().parent.parent)
AUTO_REPLY_RE = re.compile(r"\[auto_reply:\s*([^\]]+)\]", re.IGNORECASE)


class BuiltinAdapter:
    """Fallback pure-stdlib adapter supporting mock, echo, builtin, and registered callables."""

    def __init__(
        self,
        backend: str,
        engine: SwarmEngine,
        callables: dict[str, Callable[[dict[str, Any]], Any]] | None = None,
    ) -> None:
        self.backend = backend
        self.engine = engine
        self.callables = callables or {}

    def run_turn(self, req: dict[str, Any]) -> dict[str, Any]:
        member = req.get("member") or {}
        name = str(member.get("name", "worker"))
        model = str(member.get("model", "builtin-default"))
        prompt = str(req.get("directive_text", req.get("prompt", "")))
        prev_sid = req.get("session_id")
        sid = str(prev_sid) if prev_sid else f"{self.backend}-{name}-session-1"

        handler = (
            self.callables.get(name)
            or self.callables.get(model)
            or self.callables.get(self.backend)
        )
        if handler is not None:
            raw = handler(req)
            if isinstance(raw, dict):
                return {
                    "ok": bool(raw.get("ok", True)),
                    "session_id": raw.get("session_id", sid),
                    "output": str(raw.get("output", "")),
                    "events": list(raw.get("events") or []),
                    "error": raw.get("error"),
                    "quota_exhausted": bool(raw.get("quota_exhausted", False)),
                }
            return {
                "ok": True,
                "session_id": sid,
                "output": str(raw),
                "events": [{"type": "callable.completed", "member": name}],
                "error": None,
                "quota_exhausted": False,
            }

        if model == "mock-quota-exhausted" or "[simulate_quota_exhausted]" in prompt:
            return {
                "ok": False,
                "session_id": sid,
                "output": "",
                "events": [{"type": "turn.failed", "reason": "quota_exhausted"}],
                "error": f"Model quota exhausted for {model}",
                "quota_exhausted": True,
            }

        if model == "mock-error" or "[simulate_error]" in prompt:
            return {
                "ok": False,
                "session_id": sid,
                "output": "",
                "events": [{"type": "turn.failed", "reason": "runtime_error"}],
                "error": f"Simulated turn failure for {name}",
                "quota_exhausted": False,
            }

        replies_sent: list[int] = []
        for match in AUTO_REPLY_RE.finditer(prompt):
            reply_text = match.group(1).strip()
            if reply_text:
                res = self.engine.post_message(reply_text, sender=name, sector="main")
                post_obj = res.get("post") or {}
                if "seq" in post_obj:
                    replies_sent.append(int(post_obj["seq"]))

        summary = f"@{name} processed turn via {self.backend} ({model})."
        if replies_sent:
            refs = ", ".join(f"#{s}" for s in replies_sent)
            summary += f" Posted {refs}."

        return {
            "ok": True,
            "session_id": sid,
            "output": summary,
            "events": [
                {
                    "type": "turn.completed",
                    "backend": self.backend,
                    "model": model,
                    "member": name,
                    "posts": replies_sent,
                }
            ],
            "error": None,
            "quota_exhausted": False,
        }


class SwarmDispatcher:
    """Executes worker turns asynchronously in a thread pool and logs transcripts."""

    def __init__(self, engine: SwarmEngine, max_workers: int = 16) -> None:
        self.engine = engine
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="swarm-worker")
        self._lock = threading.RLock()
        self._in_flight: dict[str, Future[dict[str, Any]]] = {}
        self._errors: dict[str, str] = {}
        self._callables: dict[str, Callable[[dict[str, Any]], Any]] = {}
        self._closed = False

    def register_callable(self, key: str, fn: Callable[[dict[str, Any]], Any]) -> None:
        """Register an in-process callable turn handler by member name, model, or backend."""
        with self._lock:
            self._callables[key] = fn

    def is_member_running(self, member_name: str) -> bool:
        with self._lock:
            fut = self._in_flight.get(member_name)
            return fut is not None and not fut.done()

    def active_count(self) -> int:
        with self._lock:
            return sum(1 for fut in self._in_flight.values() if not fut.done())

    def close(self, wait: bool = False) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
        # Queued turns already own a persistent claim, including consumed DMs.
        # Drain those claims without accepting any new work.
        self._executor.shutdown(wait=wait)

    def errors(self) -> dict[str, str]:
        with self._lock:
            return self._errors.copy()

    def _resolve_adapter(self, backend: str, member_name: str, model: str) -> Any:
        if (
            member_name in self._callables
            or model in self._callables
            or backend in self._callables
            or backend in ("builtin", "echo", "callable")
        ):
            return BuiltinAdapter(backend, self.engine, self._callables)

        try:
            from adapters import get_adapter  # type: ignore[import-not-found]

            return get_adapter(backend)
        except (ImportError, ValueError):
            if backend in ("mock", "script", "builtin", "echo", "callable"):
                return BuiltinAdapter(backend, self.engine, self._callables)
            raise

    def maybe_schedule_member(
        self,
        member_name: str,
        *,
        force_initial: bool = False,
        resume_note: str | None = None,
    ) -> Future[dict[str, Any]] | None:
        """Atomically inspect member state and dispatch a background turn if work is pending."""
        if member_name == "coordinator":
            return None

        with self._lock:
            if self._closed:
                return None
            existing = self._in_flight.get(member_name)
            if existing is not None and not existing.done():
                return existing

            claim = self._claim_turn(member_name, force_initial=force_initial, resume_note=resume_note)
            if claim is None:
                return None

            fut = self._executor.submit(self._execute_turn, claim)
            self._in_flight[member_name] = fut
            return fut

    def scan_and_dispatch_all(self, *, include_deferred_initial: bool = False) -> list[Future[dict[str, Any]]]:
        """Check all waiting workers and dispatch any that have unread qualifying wakeups."""
        state = self.engine.store.load_swarm()
        dispatched: list[Future[dict[str, Any]]] = []
        for member in state.get("members", []):
            m_name = member.get("name")
            if not m_name or m_name == "coordinator":
                continue
            if member.get("state") not in ("waiting", "stopped"):
                continue
            fut = self.maybe_schedule_member(m_name, force_initial=include_deferred_initial)
            if fut is not None:
                dispatched.append(fut)
        return dispatched

    def wait_for_idle(self, timeout: float = 60.0) -> bool:
        """Block until all currently running and cascading follow-up turns settle."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            with self._lock:
                active = [f for f in self._in_flight.values() if not f.done()]
            if not active:
                # External CLI posts can precede the disk watcher's next tick.
                # Claim outstanding handoffs before a synchronous caller exits.
                if self.engine.auto_dispatch and self.scan_and_dispatch_all():
                    continue
                with self._lock:
                    active_recheck = [f for f in self._in_flight.values() if not f.done()]
                if not active_recheck:
                    return True
            time.sleep(0.05)
        return False

    def _claim_turn(
        self,
        member_name: str,
        *,
        force_initial: bool = False,
        resume_note: str | None = None,
    ) -> dict[str, Any] | None:
        """Under store lock, check if member has work to run and mark member state='working'."""
        store = self.engine.store
        with store.lock():
            state = store.load_swarm()
            members_list: list[dict[str, Any]] = state.get("members", [])
            member = next((m for m in members_list if m.get("name") == member_name), None)
            if member is None or member.get("state") not in ("waiting", "stopped"):
                return None

            meta_map: dict[str, dict[str, Any]] = state.setdefault("member_meta", {})
            meta = meta_map.setdefault(member_name, {})

            all_posts = store.read_all_posts()
            sectors_map = {c["name"]: c for c in state.get("sectors", [])}
            head_seq = max((int(p.get("seq", 0)) for p in all_posts), default=0)

            undelivered_dms = store.read_direct_messages(member_name, undelivered_only=True)
            last_dispatched = int(meta.get("last_dispatched_seq", member.get("cursor", 0)))
            scan_since = max(int(member.get("cursor", 0)), last_dispatched)

            qualifying_posts = [
                p
                for p in all_posts
                if int(p.get("seq", 0)) > scan_since
                and self.engine.post_wakes_member(
                    p,
                    member=member,
                    sectors_map=sectors_map,
                    mentions_only=True,
                )
            ]

            pending_resume = meta.pop("pending_resume", None)
            resume_note = resume_note or pending_resume
            unfinished = ""
            if resume_note and not member.get("session_id"):
                history = store.read_transcript(member_name, full=True)
                failed = next((h for h in reversed(history) if h.get("kind") == "turn"), None)
                if failed and not failed.get("ok"):
                    if member["backend"] == "gateway" and failed.get("backend") != "gateway":
                        # Only the public brief is safe to carry across this boundary.
                        unfinished = meta.get("initial_brief", "")
                    else:
                        unfinished = failed.get("unfinished") or failed.get("prompt", "")
                    if unfinished:
                        resume_note += "\n[Unfinished turn]\n" + unfinished
            needs_initial = not bool(meta.get("initial_turn_started", True))
            is_deferred = bool(meta.get("deferred_start", False))

            if member["state"] == "stopped" and not resume_note:
                stopped_seq = int(meta.get("stopped_at_seq", head_seq))
                newer_qualifying = [p for p in qualifying_posts if int(p.get("seq", 0)) > stopped_seq]
                if not newer_qualifying and not undelivered_dms and not force_initial:
                    return None

            should_run = False
            include_initial_brief = False
            if needs_initial and (not is_deferred or force_initial or qualifying_posts or undelivered_dms):
                should_run = True
                include_initial_brief = True
            elif qualifying_posts or undelivered_dms or resume_note:
                should_run = True

            if not should_run:
                return None

            # Gather visible context posts since scan_since plus any cross-sector mention posts
            visible_posts = self.engine.filter_posts_for_viewer(
                all_posts,
                since=scan_since,
                sector=None,
                viewer=member_name,
                state=state,
            )
            seen_seqs = {int(p["seq"]) for p in visible_posts}
            for qp in qualifying_posts:
                if int(qp["seq"]) not in seen_seqs:
                    visible_posts.append(qp)
                    seen_seqs.add(int(qp["seq"]))
            visible_posts.sort(key=lambda p: int(p["seq"]))

            max_consumed_seq = max([scan_since, *[int(p["seq"]) for p in visible_posts]], default=scan_since)
            if include_initial_brief:
                max_consumed_seq = max(max_consumed_seq, int(meta.get("brief_seq", 0)), int(member.get("cursor", 0)))

            turn_number = int(meta.get("turn_count", 0)) + 1
            meta["turn_count"] = turn_number
            meta["initial_turn_started"] = True
            meta["deferred_start"] = False
            meta["last_dispatched_seq"] = max_consumed_seq

            member["state"] = "working"
            member["error"] = None
            meta.pop("stopped_at_seq", None)
            member["cursor"] = max(int(member.get("cursor", 0)), max_consumed_seq)
            member["updated_at"] = now_iso()

            max_dm_seq = max((int(d.get("dm_seq", 0)) for d in undelivered_dms), default=0)
            if max_dm_seq > 0:
                store.mark_direct_messages_delivered(member_name, max_dm_seq)

            fork_seed = store.load_fork_seed(member_name) if turn_number == 1 and member.get("forked_from") else None
            prior_history: list[dict[str, Any]] = []
            if meta.get("needs_history_seed") and not member.get("session_id"):
                prior_history = store.read_transcript(member_name, full=True)[-6:]
                meta["needs_history_seed"] = False

            store.save_swarm(state)

        self.engine.notify_state_change()

        prompt_text, trigger_label = self._build_turn_prompt(
            member=dict(member),
            meta=dict(meta),
            include_initial_brief=include_initial_brief,
            visible_posts=visible_posts,
            direct_messages=undelivered_dms,
            fork_seed=fork_seed,
            prior_history=prior_history,
            resume_note=resume_note,
        )

        # A fresh gateway turn gets the addressed task only. Prior CLI
        # transcripts and other board messages stay with the coordinator.
        addressed = "\n".join([
            meta.get("initial_brief", "") if include_initial_brief else "",
            *(p["text"] for p in qualifying_posts if p["seq"] != meta.get("brief_seq")),
            *(dm["text"] for dm in undelivered_dms),
        ])
        if member["backend"] == "gateway":
            prompt_text = "\n".join(filter(None, (unfinished, addressed.strip())))
        return {
            "turn": turn_number,
            "unfinished": unfinished,
            "start_head": head_seq,
            "member": dict(member),
            "prompt": prompt_text,
            # Only addressed inputs may execute script directives. Other Board
            # traffic and historical context remain visible to normal workers.
            "directive_text": addressed,
            "trigger": trigger_label,
            "snapshot_seq": max_consumed_seq,
        }

    def _build_turn_prompt(
        self,
        *,
        member: dict[str, Any],
        meta: dict[str, Any],
        include_initial_brief: bool,
        visible_posts: list[dict[str, Any]],
        direct_messages: list[dict[str, Any]],
        fork_seed: dict[str, Any] | None,
        prior_history: list[dict[str, Any]],
        resume_note: str | None,
    ) -> tuple[str, str]:
        sections: list[str] = []
        triggers: list[str] = []
        name = member["name"]

        sections.append(
            f"You are @{name} (role: {member['role']}) in swarm workspace '{self.engine.workspace_dir}'.\n"
            f"Your working directory: {member['workspace_path']} (mode: {member['workspace_mode']}).\n"
            f"Subscribed sectors: {', '.join('#' + c for c in member.get('sectors', ['main']))}."
        )

        if fork_seed:
            src = fork_seed.get("source", member.get("forked_from"))
            triggers.append(f"fork:@{src}")
            seed_lines = [f"[Forked Conversation History from @{src}]"]
            for item in fork_seed.get("entries", [])[-10:]:
                seed_lines.append(f"- {item}")
            sections.append("\n".join(seed_lines))

        if prior_history:
            hist_lines = ["[Prior Session Transcript Context]"]
            for h in prior_history:
                if h.get("kind") == "turn":
                    hist_lines.append(
                        f"- Turn #{h.get('turn')}: trigger={h.get('trigger')} -> {str(h.get('summary', ''))[:240]}"
                    )
            sections.append("\n".join(hist_lines))

        if include_initial_brief:
            b_seq = meta.get("brief_seq", 1)
            b_chan = meta.get("brief_sector", "main")
            b_sender = member.get("added_by", "coordinator")
            b_text = meta.get("initial_brief", "")
            triggers.append(f"brief #{b_seq}")
            sections.append(f"[Initial Assignment — Board #{b_seq} in #{b_chan} from @{b_sender}]\n{b_text}")

        if visible_posts:
            first_seq = visible_posts[0]["seq"]
            last_seq = visible_posts[-1]["seq"]
            triggers.append(f"comms #{first_seq}" if first_seq == last_seq else f"comms #{first_seq}..#{last_seq}")
            msg_lines = ["[New Swarm Board Messages]"]
            for post in visible_posts:
                dm_tag = f" (direct to @{post['direct_to']})" if post.get("direct_to") else ""
                msg_lines.append(
                    f"#{post['seq']} [{post['ts']}] @{post['sender']} in #{post['sector']}{dm_tag}:\n{post['text']}"
                )
            sections.append("\n".join(msg_lines))

        if direct_messages:
            triggers.append(f"dm({len(direct_messages)})")
            dm_lines = ["[Private Direct Messages]"]
            for dm in direct_messages:
                dm_lines.append(f"[Direct from @{dm['sender']} at {dm['ts']}]:\n{dm['text']}")
            sections.append("\n".join(dm_lines))

        if resume_note:
            triggers.append("model_switch")
            sections.append(f"[System Notice]\n{resume_note}")

        trigger_label = ", ".join(triggers) if triggers else "manual_wave"
        return "\n\n".join(sections), trigger_label

    def _execute_turn(self, claim: dict[str, Any]) -> dict[str, Any]:
        member = claim["member"]
        name = str(member["name"])
        backend = str(member["backend"])
        model = str(member["model"])
        turn_num = int(claim["turn"])
        prompt = str(claim["prompt"])
        trigger = str(claim["trigger"])
        started_iso = now_iso()
        t0 = time.perf_counter()

        engine_cli = f'"{sys.executable}" "{Path(__file__).resolve().parents[1] / "swarm.py"}" --workspace "{self.engine.workspace_dir}"'
        req: dict[str, Any] = {
            "member": member,
            "prompt": prompt,
            "directive_text": claim["directive_text"],
            "codex_full_access": backend == "codex" and name in self.engine.codex_full_access_for,
            "workspace_path": str(member["workspace_path"]),
            "is_resume": bool(member.get("session_id")),
            "session_id": member.get("session_id"),
            "engine_cli": engine_cli,
            "state_dir": str(self.engine.state_dir),
            "workspace_dir": str(self.engine.workspace_dir),
            "repo_root": REPO_ROOT,
        }

        try:
            path = Path(member["workspace_path"])
            if not path.is_dir() or not any(
                path.resolve().is_relative_to(root)
                for root in (self.engine.workspace_dir, self.engine.state_dir)
            ):
                raise ValueError(f"Missing or foreign workspace: {path}")
            adapter = self._resolve_adapter(backend, name, model)
            res = adapter.run_turn(req)
            if (backend in {"codex", "agy", "gemini", "claude"}
                    and not isinstance(adapter, BuiltinAdapter) and res.get("ok")
                    and member.get("role") != "monitor"):
                reports = self.engine.store.read_all_posts()
                if not any(p["seq"] > claim["start_head"] and p["sender"] == name for p in reports):
                    res = {**res, "ok": False, "error": "CLI finished without posting a Board report"}
            if not isinstance(res, dict):
                res = {
                    "ok": True,
                    "session_id": member.get("session_id"),
                    "output": str(res),
                    "events": [],
                    "error": None,
                    "quota_exhausted": False,
                }
        except Exception as exc:
            res = {
                "ok": False,
                "session_id": member.get("session_id"),
                "output": "",
                "events": [{"type": "adapter.exception", "error": str(exc)}],
                "error": f"{type(exc).__name__}: {exc}",
                "quota_exhausted": False,
            }

        duration_ms = int((time.perf_counter() - t0) * 1000)
        finished_iso = now_iso()

        ok = bool(res.get("ok", False))
        quota_exhausted = bool(res.get("quota_exhausted", False))
        error_msg = res.get("error")
        if not ok and not error_msg:
            error_msg = "Quota exhausted" if quota_exhausted else "Worker turn failed"

        output_text = str(res.get("output") or "")
        events = list(res.get("events") or [])
        new_session_id = res.get("session_id") or member.get("session_id")

        tool_calls = []
        for ev in events:
            if not isinstance(ev, dict):
                continue
            kind = ev.get("type", "")
            if kind == "item.completed" and isinstance(ev.get("item"), dict):
                kind = ev["item"].get("type", "")
            if any(k in str(kind).lower() for k in ("tool", "command", "exec", "patch", "file_change")):
                tool_calls.append(ev)
        stdout_text = str(res.get("stdout") or output_text)
        stderr_text = str(res.get("stderr") or (error_msg or ""))
        status_str = "ok" if ok else ("quota_exhausted" if quota_exhausted else "error")
        summary_line = (output_text.strip().splitlines()[0] if output_text.strip() else (error_msg or "Turn finished"))[:220]

        compact_entry: dict[str, Any] = {
            "turn": turn_num,
            "ts": finished_iso,
            "kind": "turn",
            "member": name,
            "backend": backend,
            "model": model,
            "status": status_str,
            "ok": ok,
            "session_id": new_session_id,
            "duration_ms": duration_ms,
            "trigger": trigger,
            "prompt_preview": prompt[:200],
            "summary": summary_line,
            "output_preview": output_text[:280],
            "tool_calls_count": len(tool_calls),
            "error": error_msg,
            "quota_exhausted": quota_exhausted,
        }
        full_entry: dict[str, Any] = {
            **compact_entry,
            **({"unfinished": claim["unfinished"]} if not ok and claim["unfinished"] else {}),
            "started_at": started_iso,
            "finished_at": finished_iso,
            "workspace_path": member["workspace_path"],
            "is_resume": bool(member.get("session_id")),
            "prompt": prompt,
            "output": output_text,
            "events": events,
            "tool_calls": tool_calls,
            "stdout": stdout_text,
            "stderr": stderr_text,
        }

        store = self.engine.store
        store.append_transcript(name, compact_entry, full_entry)

        # A read-only worker cannot write to the board. Never interpret
        # model output as routing directives, tags or worker mentions.
        if backend == "gateway" and ok:
            try:
                self.engine.post_message(
                    f"@coordinator [done] Report available in transcript {name} --full (turn {turn_num}).",
                    sender=name,
                )
            except SwarmError:
                # A coordinator can remove a member while a turn is running.
                pass

        should_check_followup = False
        with store.lock():
            state = store.load_swarm()
            cur_member = next((m for m in state.get("members", []) if m.get("name") == name), None)
            meta_map = state.setdefault("member_meta", {})
            meta = meta_map.setdefault(name, {})
            if cur_member is not None and cur_member.get("state") != "removed":
                cur_member["session_id"] = new_session_id
                cur_member["updated_at"] = finished_iso
                if not ok or quota_exhausted:
                    if quota_exhausted:
                        blocked = state.setdefault("exhausted", {}).setdefault(cur_member["backend"], [])
                        if cur_member["model"] not in blocked:
                            blocked.append(cur_member["model"])
                    cur_member["error"] = str(error_msg)
                    cur_member["state"] = "stopped"
                    meta["stopped_at_seq"] = store.head_seq()
                else:
                    cur_member["state"] = "waiting"
                    cur_member["error"] = None
                    should_check_followup = True
                store.save_swarm(state)

        with self._lock:
            if ok and not quota_exhausted:
                self._errors.pop(name, None)
            else:
                self._errors[name] = str(error_msg)
            if self._in_flight.get(name) is not None:
                self._in_flight.pop(name, None)

        self.engine.record_turn_activity()
        self.engine.notify_state_change()

        if should_check_followup and self.engine.auto_dispatch and not self._closed:
            self.maybe_schedule_member(name)

        return res
