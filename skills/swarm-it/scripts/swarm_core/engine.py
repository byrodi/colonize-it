"""SwarmEngine implementing multi-worker swarm orchestration, addressing, sectors, and wait."""

from __future__ import annotations

from pathlib import Path
import queue
import threading
import time
from typing import Any, Callable

from .dispatcher import SwarmDispatcher
from .model_registry import catalog, select_model, attributes
from .models import (
    AT_MENTION_RE,
    SECTOR_OPS,
    strip_code_spans,
    WORKSPACE_MODES,
    SwarmNotFoundError,
    SwarmPermissionError,
    SwarmValidationError,
    default_model_for_backend,
    detect_role_from_name,
    infer_backend_for_model,
    is_group_member_of,
    make_member_record,
    normalize_backend,
    normalize_sector_name,
    now_iso,
    parse_post_metadata,
    validate_worker_name,
)
from .store import SwarmStore
from .workspaces import cleanup_workspace, provision_workspace, validate_cleanup

MEMBER_PUBLIC_KEYS: tuple[str, ...] = (
    "name",
    "role",
    "state",
    "backend",
    "tier", "model_reasoning_effort",
    "model",
    "workspace_mode",
    "workspace_path",
    "sectors",
    "added_by",
    "cursor",
    "last_seq",
    "last_snippet",
    "session_id",
    "forked_from",
    "error",
    "updated_at",
)


def _clean_member(member: dict[str, Any]) -> dict[str, Any]:
    """Project member dict onto the  public schema."""
    return {key: member.get(key) for key in MEMBER_PUBLIC_KEYS}


def _clean_sector(sector: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": str(sector.get("name", "")),
        "topic": str(sector.get("topic", "")),
        "creator": str(sector.get("creator", "coordinator")),
        "archived": bool(sector.get("archived", False)),
        "subscribers": list(sector.get("subscribers") or []),
    }


class SwarmEngine:
    """Thread-safe and cross-process local swarm coordinator engine."""

    def __init__(
        self,
        workspace_dir: str | Path,
        state_dir: str | Path | None = None,
        port: int = 8765,
        auto_dispatch: bool = True,
        codex_full_access_for: tuple[str, ...] = (),
    ) -> None:
        self.workspace_dir = Path(workspace_dir).resolve()
        self.port = int(port)
        self.auto_dispatch = bool(auto_dispatch)
        self.codex_full_access_for = frozenset(codex_full_access_for)

        self.store = SwarmStore(self.workspace_dir, state_dir)
        self.state_dir = self.store.state_dir
        self._cond = threading.Condition()
        self._state_version = 1
        self._sse_queues_lock = threading.Lock()
        self._sse_queues: list[queue.Queue[dict[str, Any]]] = []

        self._closed = False
        self._last_activity_mono = time.monotonic()
        self._last_observed_head_seq = self.store.head_seq()
        self._last_disk_sig = self.store.disk_signature()
        self._last_notified_sig = self._last_disk_sig

        self._stall_thread: threading.Thread | None = None
        self._stall_stop = threading.Event()
        self._stall_interval: float = 15.0
        self._last_stall_alert_seq: int = -1

        self.dispatcher = SwarmDispatcher(self)

        self._watcher_thread = threading.Thread(
            target=self._disk_watch_loop,
            name="swarm-disk-watcher",
            daemon=True,
        )
        self._watcher_thread.start()

    def __enter__(self) -> SwarmEngine:
        return self

    def __exit__(self, _exc_type: Any, _exc_val: Any, _exc_tb: Any) -> None:
        self.close()

    def close(self, wait_dispatcher: bool = False) -> None:
        """Stop background watcher, stall monitor, and dispatcher threads."""
        self._closed = True
        self.stop_stall_monitor()
        self.dispatcher.close(wait=wait_dispatcher)
        with self._cond:
            self._cond.notify_all()

    def register_callable(self, key: str, fn: Callable[[dict[str, Any]], Any]) -> None:
        """Register an in-process Python turn handler for unit testing or embedded bots."""
        self.dispatcher.register_callable(key, fn)

    def record_turn_activity(self) -> None:
        self._last_activity_mono = time.monotonic()

    def subscribe_events(self) -> queue.Queue[dict[str, Any]]:
        """Create an event queue for an SSE client."""
        q: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=128)
        with self._sse_queues_lock:
            self._sse_queues.append(q)
        return q

    def unsubscribe_events(self, q: queue.Queue[dict[str, Any]]) -> None:
        with self._sse_queues_lock:
            if q in self._sse_queues:
                self._sse_queues.remove(q)

    def notify_state_change(self, seq: int | None = None) -> None:
        """Wake in-process swarm_wait callers and push SSE update payloads."""
        current_seq = seq if seq is not None else self.store.head_seq()
        ts = now_iso()
        with self._cond:
            self._state_version += 1
            ver = self._state_version
            # A local notification may observe a concurrent CLI write. Only the
            # disk watcher can acknowledge that the dispatcher scanned it.
            self._last_notified_sig = self.store.disk_signature()
            self._cond.notify_all()

        payload = {"seq": current_seq, "ts": ts, "version": ver}
        with self._sse_queues_lock:
            queues = list(self._sse_queues)
        for q in queues:
            try:
                q.put_nowait(payload)
            except queue.Full:
                try:
                    q.get_nowait()
                    q.put_nowait(payload)
                except queue.Empty:
                    pass

    def _disk_watch_loop(self) -> None:
        """Watch .swarm-it/ files for cross-process CLI mutations."""
        while not self._closed:
            time.sleep(0.15)
            if self._closed:
                break
            try:
                sig = self.store.disk_signature()
                if sig != self._last_disk_sig:
                    posts = self.store.read_all_posts()
                    head = max((int(p.get("seq", 0)) for p in posts), default=0)
                    if head > self._last_observed_head_seq:
                        new_posts = [p for p in posts if int(p.get("seq", 0)) > self._last_observed_head_seq]
                        self._last_observed_head_seq = head
                        if any(not p.get("is_stall", False) for p in new_posts):
                            self._last_activity_mono = time.monotonic()
                    if sig != self._last_notified_sig:
                        self.notify_state_change(seq=head)
                    if self.auto_dispatch and not self._closed:
                        self.dispatcher.scan_and_dispatch_all()
                    self._last_disk_sig = sig
            except Exception:
                continue

    # ------------------------------------------------------------------
    # Stall Monitor
    # ------------------------------------------------------------------

    def start_stall_monitor(self, interval_sec: float = 15.0) -> None:
        """Start background stall monitor timer."""
        self.stop_stall_monitor()
        self._stall_interval = max(0.05, float(interval_sec))
        self._stall_stop = threading.Event()
        self._last_activity_mono = time.monotonic()
        self._stall_thread = threading.Thread(
            target=self._stall_monitor_loop,
            name="swarm-stall-monitor",
            daemon=True,
        )
        self._stall_thread.start()

    def stop_stall_monitor(self) -> None:
        """Stop background stall monitor timer if running."""
        if self._stall_thread is not None:
            self._stall_stop.set()
            self._stall_thread.join(timeout=1.5)
            self._stall_thread = None

    def check_stall_once(self, force_elapsed: bool = False) -> dict[str, Any] | None:
        """Evaluate stall conditions once and post [blocked] if quiet for interval_sec."""
        if not force_elapsed and (time.monotonic() - self._last_activity_mono) < self._stall_interval:
            return None

        if self.dispatcher.active_count() > 0:
            return None

        with self.store.lock():
            state = self.store.load_swarm()
            if state.get("done", False):
                return None

            members: list[dict[str, Any]] = state.get("members", [])
            tracked_workers = [
                m
                for m in members
                if m.get("role") not in ("coordinator", "monitor", "reporter")
                and m.get("state") != "removed"
            ]
            if not tracked_workers:
                return None
            if any(m.get("state") == "working" for m in tracked_workers):
                return None

            posts = self.store.read_all_posts()
            head_seq = max((int(p.get("seq", 0)) for p in posts), default=0)
            if head_seq == self._last_stall_alert_seq:
                return None
            if posts and posts[-1].get("is_stall", False):
                self._last_stall_alert_seq = head_seq
                return None

            monitor_member = next(
                (m for m in members if m.get("role") == "monitor" and m.get("state") != "removed"),
                None,
            )
            sender = str(monitor_member["name"]) if monitor_member else "system"

            recent_seqs = [f"#{p['seq']}" for p in posts[-3:]]
            refs_str = ", ".join(recent_seqs) if recent_seqs else "none"
            stall_text = f"@coordinator [blocked] No active workers; latest posts {refs_str}"

        res = self.post_message(stall_text, sender=sender, sector="main")
        post = res["post"]
        self._last_stall_alert_seq = int(post["seq"])
        return post

    def _stall_monitor_loop(self) -> None:
        poll_step = min(0.25, max(0.02, self._stall_interval / 4.0))
        while not self._closed and not self._stall_stop.is_set():
            if self._stall_stop.wait(timeout=poll_step):
                break
            if self._closed:
                break
            try:
                self.check_stall_once(force_elapsed=False)
            except Exception:
                continue

    # ------------------------------------------------------------------
    # Primary Swarm Control Multiplexer
    # ------------------------------------------------------------------

    def swarm(self, action: str, caller: str = "coordinator", **kwargs: Any) -> dict[str, Any]:
        """Execute a swarm management action with strict ownership and lifecycle rules."""
        if not isinstance(action, str) or not action.strip():
            raise SwarmValidationError("Action is required.")
        act = action.strip().lower()
        caller_name = str(caller or "coordinator").strip()

        if act == "status":
            return self._action_status()
        if act == "title":
            return self._action_title(caller=caller_name, **kwargs)
        if act == "models":
            return self._action_models(**kwargs)
        if act == "add":
            return self._action_add(caller=caller_name, **kwargs)
        if act == "model":
            return self._action_model(caller=caller_name, **kwargs)
        if act == "remove":
            return self._action_remove(caller=caller_name, **kwargs)
        if act == "sector":
            return self._action_sector(caller=caller_name, **kwargs)
        if act == "plan":
            return self._action_plan(caller=caller_name, **kwargs)

        raise SwarmValidationError(
            f"Unknown swarm action '{action}'. Valid actions: status, title, models, add, model, remove, sector, plan."
        )

    def _require_valid_caller(self, state: dict[str, Any], caller: str) -> dict[str, Any]:
        members: list[dict[str, Any]] = state.get("members", [])
        member = next((m for m in members if m.get("name") == caller), None)
        if member is None:
            raise SwarmPermissionError(f"Unknown caller '{caller}'.")
        if member.get("state") == "removed":
            raise SwarmPermissionError(f"Removed member '{caller}' cannot perform swarm actions.")
        return member

    def _action_status(self) -> dict[str, Any]:
        with self.store.lock():
            state = self.store.load_swarm()
            head = self.store.head_seq()
            sectors_out = [_clean_sector(c) for c in state.get("sectors", [])]
            members_out = [_clean_member(m) for m in state.get("members", [])]
            return {
                "title": str(state.get("title", "Swarm")),
                "workspace": str(self.workspace_dir),
                "head_seq": head,
                "done": bool(state.get("done", False)),
                "open_comms": f"http://127.0.0.1:{self.port}",
                "sectors": sectors_out,
                "members": members_out,
            }

    def _action_title(self, *, caller: str, **kwargs: Any) -> dict[str, Any]:
        if caller != "coordinator":
            raise SwarmPermissionError("Only 'coordinator' may set the swarm title.")
        new_title = str(kwargs.get("title") or "").strip()
        if not new_title:
            raise SwarmValidationError("Title must be a non-empty string.")
        with self.store.lock():
            state = self.store.load_swarm()
            state["title"] = new_title
            self.store.save_swarm(state)
        self.notify_state_change()
        return {"ok": True, "title": new_title}

    def _action_models(self, **kwargs: Any) -> dict[str, Any]:
        include_all = bool(kwargs.get("all", False))
        backend = kwargs.get("backend")
        if backend == "gateway":
            from adapters.gateway_adapter import list_routes
            routes = list_routes()["data"]
            return {
                "ok": True,
                "models": [
                    dict(row, backend="gateway", default=False, name=row.get("name") or row["id"],
                         tier=row.get("tier") or "unrated", available=row.get("ready") is True)
                    for row in routes if isinstance(row, dict) and isinstance(row.get("id"), str)
                    and (include_all or row.get("ready") is True)
                ],
            }
        return {
            "ok": True,
            "models": [m for m in catalog(self.store.load_swarm(), backend) if include_all or m["available"]],
        }

    def _action_add(self, *, caller: str, **kwargs: Any) -> dict[str, Any]:
        base_name = str(kwargs.get("name") or "").strip()
        validate_worker_name(base_name)

        brief = str(kwargs.get("brief") or "").strip()
        tasks = kwargs.get("tasks")
        raw_n = kwargs.get("n")
        auto_start = bool(kwargs.get("auto_start", True))

        specs: list[tuple[str, str]] = []
        if tasks is not None:
            if not isinstance(tasks, (list, tuple)) or len(tasks) == 0:
                raise SwarmValidationError("'tasks' must be a non-empty list of task strings.")
            if raw_n is not None and int(raw_n) != len(tasks):
                raise SwarmValidationError("'n' must match len(tasks) when both are provided.")
            total = len(tasks)
            for idx, slice_text in enumerate(tasks, start=1):
                s_clean = str(slice_text or "").strip()
                if not s_clean:
                    raise SwarmValidationError(f"Task slice #{idx} must be non-empty.")
                t_name = f"{base_name}-{idx}"
                combined_brief = f"{brief}\n\nSlice ({idx}/{total}): {s_clean}" if brief else s_clean
                specs.append((t_name, combined_brief))
        elif raw_n is not None:
            try:
                count = int(raw_n)
            except (TypeError, ValueError) as exc:
                raise SwarmValidationError("'n' must be a positive integer.") from exc
            if count < 1:
                raise SwarmValidationError("'n' must be >= 1.")
            if count == 1:
                specs.append((base_name, brief))
            else:
                for idx in range(1, count + 1):
                    specs.append((f"{base_name}-{idx}", brief))
        else:
            specs.append((base_name, brief))

        for t_name, t_brief in specs:
            validate_worker_name(t_name)
            if not t_brief:
                raise SwarmValidationError(f"Brief for worker '{t_name}' must be non-empty.")

        ws_mode = str(kwargs.get("workspace") or kwargs.get("workspace_mode") or "inherit").strip().lower()
        if ws_mode not in WORKSPACE_MODES:
            raise SwarmValidationError(
                f"Invalid workspace mode '{ws_mode}'. Must be one of: {', '.join(WORKSPACE_MODES)}."
            )

        raw_fork = kwargs.get("fork")
        fork_source = str(raw_fork).strip() if raw_fork and str(raw_fork).strip().lower() != "none" else None

        raw_sectors = kwargs.get("sectors")
        explicit_sectors: list[str] = []
        if isinstance(raw_sectors, str) and raw_sectors.strip():
            explicit_sectors = [normalize_sector_name(p) for p in raw_sectors.split(",") if p.strip()]
        elif isinstance(raw_sectors, (list, tuple)):
            explicit_sectors = [normalize_sector_name(str(p)) for p in raw_sectors if str(p).strip()]

        explicit_role = kwargs.get("role")
        raw_backend = kwargs.get("backend")
        raw_model = kwargs.get("model")

        created_members: list[dict[str, Any]] = []
        created_posts: list[dict[str, Any]] = []

        with self.store.lock():
            state = self.store.load_swarm()
            caller_member = self._require_valid_caller(state, caller)
            members: list[dict[str, Any]] = state.get("members", [])
            members_by_name = {m["name"]: m for m in members}

            # Enforce unique names and permanent ban on removed names
            for t_name, _ in specs:
                if t_name in members_by_name:
                    prev = members_by_name[t_name]
                    if prev.get("state") == "removed":
                        raise SwarmValidationError(
                            f"Worker name '{t_name}' was previously removed and cannot be reused."
                        )
                    raise SwarmValidationError(f"Worker '{t_name}' already exists.")

            if len(specs) == 1 and specs[0][0] == base_name:
                if any(is_group_member_of(existing_name, base_name) for existing_name in members_by_name):
                    raise SwarmValidationError(
                        f"Cannot add worker '{base_name}' because numbered group '{base_name}-*' exists."
                    )
            else:
                if base_name in members_by_name:
                    raise SwarmValidationError(
                        f"Cannot add numbered group '{base_name}-*' because member '{base_name}' already exists."
                    )

            if fork_source is not None and fork_source not in members_by_name:
                raise SwarmValidationError(f"Fork source '{fork_source}' does not exist in swarm roster.")

            if raw_backend and normalize_backend(raw_backend) == "gateway":
                raw_backend = "gateway"
                if raw_model or fork_source:
                    raise SwarmValidationError("Gateway workers accept only tier routing and fresh context")
            if kwargs.get("tier") and not raw_model:
                choice = select_model(catalog(state, raw_backend), kwargs["tier"], raw_backend)
                raw_model, raw_backend = choice["id"], choice["backend"]

            if raw_backend:
                resolved_backend = normalize_backend(str(raw_backend))
            elif raw_model:
                fallback_b = caller_member["backend"] if caller != "coordinator" else "codex"
                resolved_backend = infer_backend_for_model(str(raw_model), fallback_backend=fallback_b)
            elif caller != "coordinator":
                resolved_backend = normalize_backend(caller_member.get("backend", "codex"))
            else:
                resolved_backend = "codex"

            if raw_model:
                resolved_model = str(raw_model).strip()
            elif caller != "coordinator" and caller_member.get("backend") == resolved_backend:
                resolved_model = str(caller_member.get("model") or default_model_for_backend(resolved_backend))
            else:
                resolved_model = default_model_for_backend(resolved_backend)

            # Resolve sectors & brief target sector
            sectors_list: list[dict[str, Any]] = state.setdefault("sectors", [])
            sectors_by_name = {c["name"]: c for c in sectors_list}

            if explicit_sectors:
                for ch in explicit_sectors:
                    if ch in sectors_by_name and sectors_by_name[ch].get("archived", False):
                        raise SwarmValidationError(f"Cannot add worker to archived sector '#{ch}'.")
                    if ch not in sectors_by_name:
                        new_ch = {
                            "name": ch,
                            "topic": "",
                            "creator": caller,
                            "archived": False,
                            "subscribers": [],
                        }
                        sectors_list.append(new_ch)
                        sectors_by_name[ch] = new_ch
                brief_sector = explicit_sectors[0]
                worker_sectors = ["main", *[c for c in explicit_sectors if c != "main"]]
            else:
                if caller != "coordinator":
                    inherited = [
                        c
                        for c in caller_member.get("sectors", ["main"])
                        if c in sectors_by_name and not sectors_by_name[c].get("archived", False)
                    ]
                    worker_sectors = ["main", *[c for c in inherited if c != "main"]]
                    custom_inherited = [c for c in worker_sectors if c != "main"]
                    brief_sector = custom_inherited[0] if custom_inherited else "main"
                else:
                    worker_sectors = ["main"]
                    brief_sector = "main"

            # Build fork context seed once if fork requested
            fork_seed_payload: dict[str, Any] | None = None
            if fork_source is not None:
                src_transcript = self.store.read_transcript(fork_source, full=True)
                seed_entries: list[str] = []
                for entry in src_transcript[-12:]:
                    if entry.get("kind") == "turn":
                        seed_entries.append(
                            f"Turn #{entry.get('turn')} ({entry.get('ts')}): "
                            f"prompt={str(entry.get('prompt_preview', ''))[:160]} | "
                            f"result={str(entry.get('summary', ''))[:200]}"
                        )
                all_posts = self.store.read_all_posts()
                visible_to_src = self.filter_posts_for_viewer(
                    all_posts,
                    since=0,
                    sector=None,
                    viewer=fork_source,
                    state=state,
                )
                for p in visible_to_src[-12:]:
                    seed_entries.append(f"Board #{p['seq']} @{p['sender']} in #{p['sector']}: {p['text'][:200]}")
                fork_seed_payload = {
                    "source": fork_source,
                    "seeded_at": now_iso(),
                    "entry_count": len(seed_entries),
                    "entries": seed_entries,
                }

            inherit_base = (
                Path(caller_member["workspace_path"]) if caller != "coordinator" else self.workspace_dir
            )

            ts = now_iso()
            meta_map: dict[str, dict[str, Any]] = state.setdefault("member_meta", {})
            newly_added_records: list[tuple[dict[str, Any], str]] = []

            for t_name, t_brief in specs:
                resolved_role = detect_role_from_name(t_name, explicit_role)
                w_path = provision_workspace(
                    workspace_dir=self.workspace_dir,
                    state_dir=self.state_dir,
                    member_name=t_name,
                    mode=ws_mode,
                    inherit_path=inherit_base,
                )
                record = make_member_record(
                    name=t_name,
                    role=resolved_role,
                    state="waiting",
                    backend=resolved_backend,
                    model=resolved_model,
                    workspace_mode=ws_mode,
                    workspace_path=str(w_path),
                    sectors=list(worker_sectors),
                    added_by=caller,
                    cursor=0,
                    forked_from=fork_source,
                    updated_at=ts,
                )
                members.append(record)
                members_by_name[t_name] = record
                self.store._ensure_member_logs(t_name)

                for ch_name in worker_sectors:
                    ch_obj = sectors_by_name[ch_name]
                    if t_name not in ch_obj["subscribers"]:
                        ch_obj["subscribers"].append(t_name)

                if fork_source is not None and fork_seed_payload is not None:
                    self.store.save_fork_seed(t_name, fork_source, fork_seed_payload)

                newly_added_records.append((record, t_brief))

            # Post public brief @<name> <brief> for each worker as caller
            # Startup briefs address ONLY the newly added worker and never leak mentions/[done]/[blocked]
            for record, t_brief in newly_added_records:
                t_name = record["name"]
                public_text = f"@{t_name} {t_brief}"
                post = self.store.append_post(
                    sender=caller,
                    sector=brief_sector,
                    text=public_text,
                    mentions=[t_name],
                    sector_mentions=[],
                    is_done=False,
                    is_stall=False,
                    direct_to=None,
                )
                created_posts.append(post)
                caller_member["last_seq"] = post["seq"]
                caller_member["last_snippet"] = public_text.replace("\n", " ").strip()[:140]
                caller_member["updated_at"] = post["ts"]
                meta_map[t_name] = {
                    "initial_brief": t_brief,
                    "brief_seq": post["seq"],
                    "brief_sector": brief_sector,
                    "initial_turn_started": False,
                    "deferred_start": not auto_start,
                    "last_dispatched_seq": post["seq"],
                    "turn_count": 0,
                }

            # Set every newly added worker's cursor to current head_seq (past startup briefs!)
            final_head_seq = self.store.head_seq()
            for record, _ in newly_added_records:
                record["cursor"] = final_head_seq
                meta_map[record["name"]]["last_dispatched_seq"] = final_head_seq
                created_members.append(_clean_member(record))

            state["done"] = False
            self.store.save_swarm(state)
            self._last_observed_head_seq = final_head_seq
            self._last_activity_mono = time.monotonic()

        self.notify_state_change(seq=final_head_seq)

        # Auto-enable built-in stall monitor if a monitor worker on builtin backend was added
        for m in created_members:
            if m["role"] == "monitor" and m["backend"] == "builtin" and self._stall_thread is None:
                self.start_stall_monitor(interval_sec=self._stall_interval)

        if auto_start and self.auto_dispatch:
            for m in created_members:
                self.dispatcher.maybe_schedule_member(m["name"], force_initial=True)

        return {
            "ok": True,
            "added": created_members,
            "member": created_members[0] if len(created_members) == 1 else None,
            "posts": created_posts,
            "head_seq": final_head_seq,
        }

    def _action_model(self, *, caller: str, **kwargs: Any) -> dict[str, Any]:
        target_name = str(kwargs.get("name") or caller).strip()
        req_model = kwargs.get("model")
        req_backend = kwargs.get("backend")

        resume_after_switch = False
        old_backend = ""
        old_model = ""
        new_backend = ""
        new_model = ""

        with self.store.lock():
            state = self.store.load_swarm()
            caller_member = self._require_valid_caller(state, caller)
            members: list[dict[str, Any]] = state.get("members", [])
            target = next((m for m in members if m.get("name") == target_name), None)
            if target is None:
                raise SwarmNotFoundError(f"Unknown member '{target_name}'.")
            if target.get("state") == "removed":
                raise SwarmValidationError(f"Cannot switch model of removed member '{target_name}'.")

            if caller != "coordinator" and target_name != caller and target.get("added_by") != caller:
                raise SwarmPermissionError(
                    f"@{caller} may only switch its own model or helpers it added (@{target_name} added by @{target.get('added_by')})."
                )

            if target.get("state") == "working" and target_name != caller:
                raise SwarmValidationError(
                    f"Member '{target_name}' is currently working; let the current turn finish before switching its model."
                )

            old_backend = str(target.get("backend", "codex"))
            old_model = str(target.get("model", ""))

            if old_backend == "gateway" and not req_backend:
                req_backend = "gateway"
                if not kwargs.get("tier") and not req_model:
                    raise SwarmValidationError("Specify a gateway tier or an explicit backend")
            if req_backend and normalize_backend(req_backend) == "gateway":
                req_backend = "gateway"
                if req_model:
                    raise SwarmValidationError("Choose a gateway tier with --tier")
            if kwargs.get("tier") and not req_model:
                choice = select_model(catalog(state, req_backend), kwargs["tier"], req_backend)
                req_model, req_backend = choice["id"], choice["backend"]
            if not req_model and not req_backend:
                new_backend = str(caller_member.get("backend", old_backend))
                new_model = str(caller_member.get("model", default_model_for_backend(new_backend)))
            else:
                if req_backend:
                    new_backend = normalize_backend(str(req_backend))
                elif req_model:
                    new_backend = infer_backend_for_model(str(req_model), fallback_backend=old_backend)
                else:
                    new_backend = old_backend
                new_model = str(req_model).strip() if req_model else default_model_for_backend(new_backend)

            ts = now_iso()
            target["backend"] = new_backend
            target["model"] = new_model
            target.update(attributes(new_backend, new_model))
            target["error"] = None
            target["updated_at"] = ts

            meta_map: dict[str, dict[str, Any]] = state.setdefault("member_meta", {})
            meta = meta_map.setdefault(target_name, {})
            if new_backend != old_backend and target.get("session_id"):
                target["session_id"] = None
                meta["needs_history_seed"] = True

            if target["state"] == "stopped":
                target["state"] = "waiting"
                meta.pop("stopped_at_seq", None)
                resume_after_switch = True
                meta["pending_resume"] = "Model changed. Resume unfinished work."

            self.store.save_swarm(state)

            compact = {
                "turn": None,
                "ts": ts,
                "kind": "model_switch",
                "member": target_name,
                "backend": new_backend,
                "model": new_model,
                "status": "ok",
                "ok": True,
                "summary": f"Switched model from {old_backend}:{old_model} to {new_backend}:{new_model} (by @{caller})",
            }
            full = {
                **compact,
                "previous_backend": old_backend,
                "previous_model": old_model,
                "switched_by": caller,
                "events": [{"type": "model.switched", "from": f"{old_backend}:{old_model}", "to": f"{new_backend}:{new_model}"}],
            }
            self.store.append_transcript(target_name, compact, full)
            cleaned = _clean_member(target)

        self.notify_state_change()

        if resume_after_switch and self.auto_dispatch and target_name != "coordinator":
            # The disk watcher may have already claimed the persisted resume.
            self.dispatcher.maybe_schedule_member(target_name)

        return {"ok": True, "member": cleaned}

    def _action_remove(self, *, caller: str, **kwargs: Any) -> dict[str, Any]:
        raw_name = str(kwargs.get("name") or "").strip()
        if not raw_name:
            raise SwarmValidationError("Member name or group prefix is required for removal.")
        if raw_name == "coordinator":
            raise SwarmPermissionError("Cannot remove 'coordinator'.")

        removed_records: list[dict[str, Any]] = []
        with self.store.lock():
            state = self.store.load_swarm()
            self._require_valid_caller(state, caller)
            members: list[dict[str, Any]] = state.get("members", [])

            exact = [m for m in members if m.get("name") == raw_name]
            targets = exact if exact else [m for m in members if is_group_member_of(str(m.get("name", "")), raw_name)]
            if not targets:
                raise SwarmNotFoundError(f"Unknown member or group '{raw_name}'.")

            if caller != "coordinator":
                for target in targets:
                    if target.get("added_by") != caller:
                        raise SwarmPermissionError(
                            f"@{caller} can only remove helpers it added; @{target['name']} was added by @{target.get('added_by')}."
                        )

            # Validate the whole group under the claim lock before changing any member.
            targets = [m for m in targets if m.get("state") != "removed"]
            removed_names_set = {m["name"] for m in targets}
            for target in targets:
                if target.get("state") == "working":
                    raise SwarmValidationError(f"Cannot remove working member @{target['name']}.")
                path = validate_cleanup(
                    workspace_dir=self.workspace_dir, state_dir=self.state_dir, member=target,
                )
                if path is None:
                    continue
                for other in members:
                    if other["name"] in removed_names_set or other.get("state") == "removed":
                        continue
                    if Path(other["workspace_path"]).resolve().is_relative_to(path):
                        raise SwarmValidationError(
                            f"Cannot remove @{target['name']}: @{other['name']} still uses {path}."
                        )

            ts = now_iso()
            for target in targets:
                target["state"] = "removed"
                target["updated_at"] = ts
                removed_records.append(dict(target))

            for ch in state.get("sectors", []):
                ch["subscribers"] = [s for s in (ch.get("subscribers") or []) if s not in removed_names_set]

            self.store.save_swarm(state)

        for rec in removed_records:
            cleanup_workspace(
                workspace_dir=self.workspace_dir,
                state_dir=self.state_dir,
                member=rec,
            )

        self.notify_state_change()
        return {
            "ok": True,
            "removed": [r["name"] for r in removed_records],
        }

    def _action_sector(self, *, caller: str, **kwargs: Any) -> dict[str, Any]:
        op = str(kwargs.get("op") or "list").strip().lower()
        if op not in SECTOR_OPS:
            raise SwarmValidationError(
                f"Invalid sector op '{op}'. Valid ops: {', '.join(SECTOR_OPS)}."
            )

        with self.store.lock():
            state = self.store.load_swarm()
            self._require_valid_caller(state, caller)
            sectors_list: list[dict[str, Any]] = state.setdefault("sectors", [])
            sectors_by_name = {c["name"]: c for c in sectors_list}
            members_list: list[dict[str, Any]] = state.get("members", [])
            members_by_name = {m["name"]: m for m in members_list}

            if op == "list":
                return {"ok": True, "sectors": [_clean_sector(c) for c in sectors_list]}

            raw_ch = kwargs.get("sector")
            ch_name = normalize_sector_name(str(raw_ch) if raw_ch is not None else "")

            def _resolve_target_members(default_to_caller: bool = True) -> list[dict[str, Any]]:
                raw_targets = kwargs.get("name") or kwargs.get("member") or kwargs.get("members") or kwargs.get("subscribers")
                names: list[str] = []
                if raw_targets is None:
                    if default_to_caller:
                        names = [caller]
                elif isinstance(raw_targets, str):
                    names = [p.strip() for p in raw_targets.split(",") if p.strip()]
                elif isinstance(raw_targets, (list, tuple)):
                    names = [str(p).strip() for p in raw_targets if str(p).strip()]

                resolved: list[dict[str, Any]] = []
                for n in names:
                    if n in members_by_name:
                        m = members_by_name[n]
                        if m.get("state") == "removed":
                            raise SwarmValidationError(f"Cannot modify sectors for removed member '{n}'.")
                        resolved.append(m)
                    else:
                        group = [
                            m
                            for m in members_list
                            if is_group_member_of(m["name"], n) and m.get("state") != "removed"
                        ]
                        if not group:
                            raise SwarmNotFoundError(f"Unknown member '{n}'.")
                        resolved.extend(group)

                if caller != "coordinator":
                    for m in resolved:
                        if m["name"] != caller and m.get("added_by") != caller:
                            raise SwarmPermissionError(
                                f"@{caller} can only move itself and helpers it added (not @{m['name']})."
                            )
                return resolved

            if op == "create":
                if ch_name in sectors_by_name:
                    raise SwarmValidationError(f"Sector '#{ch_name}' already exists.")
                topic = str(kwargs.get("topic") or "").strip()
                has_explicit_targets = any(
                    kwargs.get(k) is not None for k in ("name", "member", "members", "subscribers")
                )
                initial_targets = _resolve_target_members(default_to_caller=(caller != "coordinator")) if (has_explicit_targets or caller != "coordinator") else []
                sub_names: list[str] = []
                for m in initial_targets:
                    if m["name"] not in sub_names:
                        sub_names.append(m["name"])
                    if ch_name not in m["sectors"]:
                        m["sectors"].append(ch_name)
                new_ch = {
                    "name": ch_name,
                    "topic": topic,
                    "creator": caller,
                    "archived": False,
                    "subscribers": sub_names,
                }
                sectors_list.append(new_ch)
                self.store.save_swarm(state)
                cleaned_ch = _clean_sector(new_ch)
                self.notify_state_change()
                return {"ok": True, "sector": cleaned_ch}

            if ch_name not in sectors_by_name:
                raise SwarmNotFoundError(f"Sector '#{ch_name}' does not exist.")
            ch_obj = sectors_by_name[ch_name]

            if op == "archive":
                if ch_name == "main":
                    raise SwarmValidationError("Cannot archive '#main'.")
                if caller != "coordinator" and ch_obj.get("creator") != caller:
                    raise SwarmPermissionError(
                        f"Only 'coordinator' or sector creator '@{ch_obj.get('creator')}' can archive '#{ch_name}'."
                    )
                ch_obj["archived"] = True
                self.store.save_swarm(state)
                cleaned_ch = _clean_sector(ch_obj)
                self.notify_state_change()
                return {"ok": True, "sector": cleaned_ch}

            if op == "subscribe":
                if ch_obj.get("archived", False):
                    raise SwarmValidationError(f"Cannot subscribe to archived sector '#{ch_name}'.")
                targets = _resolve_target_members(default_to_caller=True)
                for m in targets:
                    if ch_name not in m["sectors"]:
                        m["sectors"].append(ch_name)
                    if m["name"] not in ch_obj["subscribers"]:
                        ch_obj["subscribers"].append(m["name"])
                self.store.save_swarm(state)
                cleaned_ch = _clean_sector(ch_obj)
                self.notify_state_change()
                return {"ok": True, "sector": cleaned_ch}

            # op == "unsubscribe"
            if ch_name == "main":
                raise SwarmValidationError("Cannot unsubscribe from '#main'; '#main' always includes everyone.")
            targets = _resolve_target_members(default_to_caller=True)
            removed_names = {m["name"] for m in targets}
            for m in targets:
                m["sectors"] = [c for c in m["sectors"] if c != ch_name]
                if "main" not in m["sectors"]:
                    m["sectors"].insert(0, "main")
            ch_obj["subscribers"] = [s for s in ch_obj["subscribers"] if s not in removed_names]
            self.store.save_swarm(state)
            cleaned_ch = _clean_sector(ch_obj)
            self.notify_state_change()
            return {"ok": True, "sector": cleaned_ch}

    def _action_plan(self, *, caller: str, **kwargs: Any) -> dict[str, Any]:
        with self.store.lock():
            state = self.store.load_swarm()
            self._require_valid_caller(state, caller)
            current = self.store.load_plan()

            nested = kwargs.get("plan")
            if isinstance(nested, dict):
                kwargs = {**nested, **{k: v for k, v in kwargs.items() if k != "plan"}}

            if "goal" in kwargs and kwargs["goal"] is not None:
                g = kwargs["goal"]
                if isinstance(g, dict):
                    current["goal"] = {
                        "title": str(g.get("title", current["goal"].get("title", ""))),
                        "line": str(g.get("line", current["goal"].get("line", ""))),
                    }
                else:
                    current["goal"] = {
                        "title": str(g),
                        "line": str(kwargs.get("line", current["goal"].get("line", ""))),
                    }

            tasks_payload = kwargs.get("tasks_map") if kwargs.get("tasks_map") is not None else kwargs.get("tasks")
            if isinstance(tasks_payload, dict):
                current["tasks"] = {str(k): str(v) for k, v in tasks_payload.items()}

            if "sectors" in kwargs and isinstance(kwargs["sectors"], list):
                current["sectors"] = kwargs["sectors"]

            saved = self.store.save_plan(current)

        self.notify_state_change()
        return {"ok": True, "plan": saved}

    def get_plan(self) -> dict[str, Any]:
        """Return current .swarm-it/plan.json Overview structure."""
        return self.store.load_plan()

    def get_transcript(self, member_name: str, full: bool = False) -> list[dict[str, Any]]:
        """Return compact or full transcript entries for member_name."""
        with self.store.lock():
            state = self.store.load_swarm()
            exists = any(m.get("name") == member_name for m in state.get("members", []))
            if not exists and not self.store.member_log_dir(member_name).exists():
                raise SwarmNotFoundError(f"Unknown member '{member_name}'.")
            return self.store.read_transcript(member_name, full=full)

    # ------------------------------------------------------------------
    # Board Messaging, Visibility, Direct Messages, and Zero-Token Wait
    # ------------------------------------------------------------------

    def post_message(
        self,
        text: str,
        sender: str = "coordinator",
        sector: str = "main",
        direct_to: str | None = None,
    ) -> dict[str, Any]:
        """Append a message to comms.jsonl, enforce addressing/sector rules, and wake recipients."""
        if not isinstance(text, str) or not text.strip():
            raise SwarmValidationError("Message text must be a non-empty string.")
        sender_name = str(sender or "coordinator").strip()
        ch_name = normalize_sector_name(sector or "main")
        dm_target = str(direct_to).strip() if direct_to else None

        with self.store.lock():
            state = self.store.load_swarm()
            members: list[dict[str, Any]] = state.get("members", [])
            members_by_name = {m["name"]: m for m in members}

            if sender_name != "system" and sender_name not in members_by_name:
                raise SwarmValidationError(f"Unknown sender '{sender_name}'.")
            if members_by_name.get(sender_name, {}).get("state") == "removed":
                raise SwarmPermissionError(f"Removed member '{sender_name}' cannot post messages.")

            if dm_target is not None:
                if dm_target not in members_by_name:
                    raise SwarmNotFoundError(f"Unknown direct_to recipient '{dm_target}'.")
                if members_by_name[dm_target].get("state") == "removed":
                    raise SwarmValidationError(f"Cannot direct-message removed member '{dm_target}'.")

            sectors_by_name = {c["name"]: c for c in state.get("sectors", [])}
            if ch_name not in sectors_by_name:
                raise SwarmNotFoundError(f"Sector '#{ch_name}' does not exist.")
            if sectors_by_name[ch_name].get("archived", False):
                raise SwarmValidationError(f"Sector '#{ch_name}' is archived and refuses new posts.")

            mentions, ch_mentions, is_done, is_stall = parse_post_metadata(
                text,
                members_by_name,
            )

            post = self.store.append_post(
                sender=sender_name,
                sector=ch_name,
                text=text,
                mentions=mentions,
                sector_mentions=ch_mentions,
                is_done=is_done,
                is_stall=is_stall,
                direct_to=dm_target,
            )

            if sender_name in members_by_name and dm_target is None:
                s_mem = members_by_name[sender_name]
                s_mem["last_seq"] = post["seq"]
                s_mem["last_snippet"] = text.replace("\n", " ").strip()[:140]
                s_mem["updated_at"] = post["ts"]

            # Coordinator [done] with no @ mentions marks swarm done=True and quiets stall monitor
            if (sender_name == "coordinator" and is_done and dm_target is None
                    and not ch_mentions and not AT_MENTION_RE.search(strip_code_spans(text))):
                state["done"] = True

            self.store.save_swarm(state)
            self._last_observed_head_seq = int(post["seq"])
            if not is_stall:
                self._last_activity_mono = time.monotonic()

            sectors_map_snapshot = dict(sectors_by_name)
            wake_candidates = [
                dict(m)
                for m in members
                if m.get("name") != "coordinator" and m.get("state") in ("waiting", "stopped")
            ]

        self.notify_state_change(seq=int(post["seq"]))

        if self.auto_dispatch:
            for m in wake_candidates:
                if self.post_wakes_member(
                    post,
                    member=m,
                    sectors_map=sectors_map_snapshot,
                    mentions_only=True,
                ):
                    self.dispatcher.maybe_schedule_member(m["name"])

        return {"ok": True, "post": post}

    def send_direct_message(
        self,
        member_name: str,
        text: str,
        sender: str = "coordinator",
    ) -> dict[str, Any]:
        """Send a private direct message to member_name, log to transcript, and wake directly."""
        target = str(member_name or "").strip()
        if not target:
            raise SwarmValidationError("Recipient member name is required.")
        if not isinstance(text, str) or not text.strip():
            raise SwarmValidationError("Direct message text must be non-empty.")

        with self.store.lock():
            state = self.store.load_swarm()
            members_by_name = {m["name"]: m for m in state.get("members", [])}
            if target not in members_by_name:
                raise SwarmNotFoundError(f"Unknown member '{target}'.")
            if members_by_name[target].get("state") == "removed":
                raise SwarmValidationError(f"Cannot message removed member '{target}'.")
            dm_entry = self.store.append_direct_message(target, sender=sender, text=text)

        self._last_activity_mono = time.monotonic()
        self.notify_state_change()

        if self.auto_dispatch and target != "coordinator":
            self.dispatcher.maybe_schedule_member(target)

        return {"ok": True, "message": dm_entry}

    def _is_privileged_all_sector_viewer(self, viewer: str, member: dict[str, Any] | None) -> bool:
        if viewer == "coordinator":
            return True
        if not member and viewer in ("reporter", "monitor"):
            return True
        if member and member.get("role") in ("coordinator", "reporter", "monitor"):
            return True
        return False

    def filter_posts_for_viewer(
        self,
        all_posts: list[dict[str, Any]],
        *,
        since: int = 0,
        sector: str | None = None,
        viewer: str = "coordinator",
        state: dict[str, Any] | None = None,
        seqs: list[int] | None = None,
    ) -> list[dict[str, Any]]:
        """Filter comms posts according to sector subscriptions and direct_to visibility."""
        swarm_state = state if state is not None else self.store.load_swarm()
        members_by_name = {m["name"]: m for m in swarm_state.get("members", [])}
        member = members_by_name.get(viewer)
        sees_all = self._is_privileged_all_sector_viewer(viewer, member)

        ch_filter: str | None = None
        if isinstance(sector, str) and sector.strip():
            raw_ch = sector.strip()
            ch_filter = "*" if raw_ch == "*" else normalize_sector_name(raw_ch)

        allowed_sectors: set[str] | None = None
        if ch_filter == "*":
            allowed_sectors = None
        elif ch_filter is not None:
            allowed_sectors = {ch_filter}
        elif sees_all:
            allowed_sectors = None
        else:
            sub_list = member.get("sectors", ["main"]) if member else ["main"]
            allowed_sectors = {"main", *sub_list}

        seq_set = {int(s) for s in seqs} if seqs is not None else None
        min_seq = int(since or 0)

        results: list[dict[str, Any]] = []
        for post in all_posts:
            p_seq = int(post.get("seq", 0))
            if seq_set is not None:
                if p_seq not in seq_set:
                    continue
            elif p_seq <= min_seq:
                continue

            dm_to = post.get("direct_to")
            if dm_to is not None:
                if viewer != "coordinator" and dm_to != viewer and post.get("sender") != viewer:
                    continue

            if allowed_sectors is not None and post.get("sector") not in allowed_sectors:
                continue

            results.append(post)

        return results

    def read_comms(
        self,
        since: int = 0,
        sector: str | None = None,
        viewer: str = "coordinator",
        advance_cursor: bool = True,
        seqs: list[int] | None = None,
        limit: int | None = None,
    ) -> dict[str, Any]:
        """Read comms messages oldest-first with sector isolation and optional cursor advancement."""
        viewer_name = str(viewer or "coordinator").strip()
        since_val = int(since or 0)

        cursor_advanced = False
        with self.store.lock():
            state = self.store.load_swarm()
            all_posts = self.store.read_all_posts()
            head = max((int(p.get("seq", 0)) for p in all_posts), default=0)

            filtered = self.filter_posts_for_viewer(
                all_posts,
                since=since_val,
                sector=sector,
                viewer=viewer_name,
                state=state,
                seqs=seqs,
            )
            if limit is not None and int(limit) > 0:
                filtered = filtered[: int(limit)]

            member = next((m for m in state.get("members", []) if m.get("name") == viewer_name), None)
            prev_cursor = int(member.get("cursor", 0)) if member else 0
            new_cursor = prev_cursor

            if advance_cursor and member is not None:
                if limit is not None and filtered:
                    target_seq = max(prev_cursor, int(filtered[-1]["seq"]))
                elif seqs is not None and filtered:
                    target_seq = max(prev_cursor, max(int(p["seq"]) for p in filtered))
                else:
                    target_seq = max(prev_cursor, head)
                if target_seq != prev_cursor:
                    member["cursor"] = target_seq
                    member["updated_at"] = now_iso()
                    self.store.save_swarm(state)
                    new_cursor = target_seq
                    cursor_advanced = True

        if cursor_advanced:
            self.notify_state_change(seq=head)

        return {
            "ok": True,
            "posts": filtered,
            "head_seq": head,
            "cursor": new_cursor,
        }

    def post_wakes_member(
        self,
        post: dict[str, Any],
        *,
        member: dict[str, Any] | None,
        viewer_name: str | None = None,
        sectors_map: dict[str, dict[str, Any]],
        mentions_only: bool = True,
    ) -> bool:
        """Evaluate swarm wakeup addressing rules for a single post."""
        v_name = viewer_name or (str(member.get("name")) if member else "coordinator")
        if post.get("sender") == v_name:
            return False

        dm_to = post.get("direct_to")
        if dm_to is not None:
            return dm_to == v_name

        sees_all = self._is_privileged_all_sector_viewer(v_name, member)
        subscribed = {"main", *(member.get("sectors", ["main"]) if member else ["main"])}

        mentions = list(post.get("mentions") or [])
        is_named = (
            "all" in mentions
            or v_name in mentions
            or any(is_group_member_of(v_name, m_tok) for m_tok in mentions)
        )

        is_sector_mentioned = False
        for ch_tok in post.get("sector_mentions") or []:
            if ch_tok == "main":
                continue
            ch_obj = sectors_map.get(ch_tok)
            if ch_obj is None or ch_obj.get("archived", False):
                continue
            if ch_tok in subscribed:
                is_sector_mentioned = True
                break

        if is_named or is_sector_mentioned:
            return True

        if mentions_only:
            return False

        # mentions_only == False: wake on any post in viewer's subscribed sectors + main (or all for privileged)
        if sees_all:
            return True
        return str(post.get("sector", "main")) in subscribed

    def swarm_wait(
        self,
        since: int,
        mentions_only: bool = True,
        viewer: str = "coordinator",
        timeout: float = 30.0,
    ) -> dict[str, Any]:
        """Zero-token wait until a qualifying message > since arrives (in-process + cross-process)."""
        viewer_name = str(viewer or "coordinator").strip()
        since_seq = int(since or 0)
        deadline = time.monotonic() + max(0.0, float(timeout))
        initial_dms = len(self.store.read_direct_messages(viewer_name, undelivered_only=False))

        while not self._closed:
            state = self.store.load_swarm()
            all_posts = self.store.read_all_posts()
            head = max((int(p.get("seq", 0)) for p in all_posts), default=0)
            members_by_name = {m["name"]: m for m in state.get("members", [])}
            member = members_by_name.get(viewer_name)
            sectors_map = {c["name"]: c for c in state.get("sectors", [])}

            matched = [
                p
                for p in all_posts
                if int(p.get("seq", 0)) > since_seq
                and self.post_wakes_member(
                    p,
                    member=member,
                    viewer_name=viewer_name,
                    sectors_map=sectors_map,
                    mentions_only=mentions_only,
                )
            ]

            all_dms = self.store.read_direct_messages(viewer_name, undelivered_only=False)
            new_dms = all_dms[initial_dms:] if len(all_dms) > initial_dms else []

            if matched or new_dms:
                visible = self.filter_posts_for_viewer(
                    all_posts,
                    since=since_seq,
                    sector=None,
                    viewer=viewer_name,
                    state=state,
                )
                seen_seqs = {int(p["seq"]) for p in visible}
                for mp in matched:
                    if int(mp["seq"]) not in seen_seqs:
                        visible.append(mp)
                        seen_seqs.add(int(mp["seq"]))
                visible.sort(key=lambda p: int(p["seq"]))
                return {
                    "ok": True,
                    "woke": True,
                    "timed_out": False,
                    "posts": visible,
                    "matched_posts": matched,
                    "direct_messages": new_dms,
                    "head_seq": head,
                    "cursor": int(member.get("cursor", 0)) if member else 0,
                }

            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return {
                    "ok": True,
                    "woke": False,
                    "timed_out": True,
                    "posts": [],
                    "matched_posts": [],
                    "direct_messages": [],
                    "head_seq": head,
                    "cursor": int(member.get("cursor", 0)) if member else 0,
                }

            with self._cond:
                self._cond.wait(timeout=min(0.15, remaining))

        head_final = self.store.head_seq()
        return {
            "ok": True,
            "woke": False,
            "timed_out": True,
            "posts": [],
            "matched_posts": [],
            "direct_messages": [],
            "head_seq": head_final,
            "cursor": 0,
        }

    def run_wave(self, member_name: str | None = None, timeout: float = 120.0) -> dict[str, Any]:
        """Dispatch pending/initial turns and wait until all active worker turns settle."""
        if member_name:
            fut = self.dispatcher.maybe_schedule_member(member_name, force_initial=True)
            dispatched = 1 if fut is not None else 0
        else:
            futs = self.dispatcher.scan_and_dispatch_all(include_deferred_initial=True)
            dispatched = len(futs)

        settled = self.dispatcher.wait_for_idle(timeout=timeout)
        errors = self.dispatcher.errors()
        return {
            "ok": settled and not errors,
            "errors": errors,
            "dispatched": dispatched,
            "settled": settled,
            "status": self._action_status(),
        }
