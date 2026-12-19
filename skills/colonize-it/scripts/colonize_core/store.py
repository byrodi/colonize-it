"""Thread-safe and cross-process atomic persistence for .colonize/ state."""

from __future__ import annotations

from contextlib import contextmanager
import json
import os
from pathlib import Path
import threading
import time
from typing import Any, Iterator

from .models import default_plan, make_member_record, now_iso
from .workspaces import ensure_git_exclude

if os.name == "nt":
    import msvcrt
else:
    import fcntl


class ColonizeStore:
    """Manages colony.json, comms.jsonl, plan.json, and logs/<member>/ transcripts."""

    def __init__(self, workspace_dir: Path, state_dir: Path | None = None) -> None:
        self.workspace_dir = Path(workspace_dir).resolve()
        self.state_dir = Path(state_dir).resolve() if state_dir is not None else (self.workspace_dir / ".colonize")
        self.colonize_file = self.state_dir / "colony.json"
        self.comms_file = self.state_dir / "comms.jsonl"
        self.plan_file = self.state_dir / "plan.json"
        self.logs_dir = self.state_dir / "logs"
        self.lock_file = self.state_dir / ".colonize.lock"
        self.dispatcher_file = self.state_dir / "dispatcher.json"

        self._rlock = threading.RLock()
        self._tls = threading.local()

        self.ensure_initialized()

    @contextmanager
    def lock(self, timeout: float = 25.0) -> Iterator[None]:
        """Acquire both in-process RLock and cross-process OS file lock."""
        with self._rlock:
            depth = getattr(self._tls, "depth", 0)
            if depth > 0:
                self._tls.depth = depth + 1
                try:
                    yield
                finally:
                    self._tls.depth = depth
                return

            self.state_dir.mkdir(parents=True, exist_ok=True)
            fd = os.open(str(self.lock_file), os.O_CREAT | os.O_RDWR)
            deadline = time.monotonic() + timeout
            locked = False
            try:
                while True:
                    try:
                        if os.name == "nt":
                            os.lseek(fd, 0, os.SEEK_SET)
                            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                        else:
                            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        locked = True
                        break
                    except OSError:
                        if time.monotonic() >= deadline:
                            raise TimeoutError(f"Timed out acquiring lock {self.lock_file}")
                        time.sleep(0.005)

                self._tls.depth = 1
                try:
                    yield
                finally:
                    self._tls.depth = 0
            finally:
                if locked:
                    try:
                        if os.name == "nt":
                            os.lseek(fd, 0, os.SEEK_SET)
                            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                        else:
                            fcntl.flock(fd, fcntl.LOCK_UN)
                    except OSError:
                        pass
                os.close(fd)

    def ensure_initialized(self) -> None:
        """Create .colonize/ directories and baseline JSON/JSONL state files if absent."""
        self.workspace_dir.mkdir(parents=True, exist_ok=True)
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        ensure_git_exclude(self.workspace_dir, self.state_dir)

        with self.lock():
            if not self.colonize_file.exists():
                ts = now_iso()
                coord = make_member_record(
                    name="general",
                    role="general",
                    state="standby",
                    backend="codex",
                    workspace_mode="inherit",
                    workspace_path=str(self.workspace_dir),
                    sectors=["main"],
                    added_by="general",
                    cursor=0,
                    updated_at=ts,
                )
                initial_state: dict[str, Any] = {
                    "title": "Colonize It!",
                    "workspace": str(self.workspace_dir),
                    "captured": False,
                    "created_at": ts,
                    "updated_at": ts,
                    "sectors": [
                        {
                            "name": "main",
                            "topic": "Shared colonize coordination comms",
                            "creator": "general",
                            "archived": False,
                            "subscribers": ["general"],
                        }
                    ],
                    "members": [coord],
                }
                self._atomic_write_json(self.colonize_file, initial_state)
                self._ensure_member_logs("general")

            if not self.comms_file.exists():
                self.comms_file.write_text("", encoding="utf-8")

            if not self.plan_file.exists():
                self._atomic_write_json(self.plan_file, default_plan())

    def _atomic_write_json(self, path: Path, payload: Any) -> None:
        self._atomic_write_text(path, json.dumps(payload, indent=2, ensure_ascii=False) + "\n")

    def _atomic_write_text(self, path: Path, serialized: str) -> None:
        """Atomically replace a state file with Windows file-sharing retry backoff."""
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        tmp_path.write_text(serialized, encoding="utf-8")
        last_err: OSError | None = None
        for attempt in range(25):
            try:
                os.replace(str(tmp_path), str(path))
                return
            except PermissionError as exc:
                last_err = exc
                time.sleep(0.004 * (attempt + 1))
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        if last_err is not None:
            raise last_err

    def _read_json_with_retry(self, path: Path, fallback: Any) -> Any:
        if not path.exists():
            return fallback
        last_err: Exception | None = None
        for attempt in range(15):
            try:
                raw = path.read_text(encoding="utf-8")
                if not raw.strip():
                    return fallback
                return json.loads(raw)
            except (OSError, json.JSONDecodeError) as exc:
                last_err = exc
                time.sleep(0.004 * (attempt + 1))
        if last_err is not None:
            raise last_err
        return fallback

    def load_colonize(self) -> dict[str, Any]:
        """Load colony.json and guarantee required general & main sector invariants."""
        with self.lock():
            state = self._read_json_with_retry(self.colonize_file, None)
            if not isinstance(state, dict):
                self.ensure_initialized()
                state = self._read_json_with_retry(self.colonize_file, {})

            state.setdefault("title", "Colonize")
            state["workspace"] = str(self.workspace_dir)
            state.setdefault("captured", False)
            sectors: list[dict[str, Any]] = state.setdefault("sectors", [])
            members: list[dict[str, Any]] = state.setdefault("members", [])

            if not any(m.get("name") == "general" for m in members):
                members.insert(
                    0,
                    make_member_record(
                        name="general",
                        role="general",
                        state="standby",
                        backend="codex",
                        workspace_mode="inherit",
                        workspace_path=str(self.workspace_dir),
                        sectors=["main"],
                        added_by="general",
                        cursor=0,
                    ),
                )

            active_names = [m["name"] for m in members if m.get("state") != "retired"]
            main_ch = next((c for c in sectors if c.get("name") == "main"), None)
            if main_ch is None:
                main_ch = {
                    "name": "main",
                    "topic": "Shared colonize coordination comms",
                    "creator": "general",
                    "archived": False,
                    "subscribers": active_names,
                }
                sectors.insert(0, main_ch)
            else:
                main_ch["archived"] = False
                subs = list(main_ch.get("subscribers") or [])
                for m_name in active_names:
                    if m_name not in subs:
                        subs.append(m_name)
                main_ch["subscribers"] = [s for s in subs if s in active_names]

            for m in members:
                m_chs = list(m.get("sectors") or [])
                if "main" not in m_chs:
                    m_chs.insert(0, "main")
                m["sectors"] = m_chs

            return state

    def save_colonize(self, state: dict[str, Any]) -> None:
        """Persist colony.json under lock."""
        with self.lock():
            state["updated_at"] = now_iso()
            self._atomic_write_json(self.colonize_file, state)

    def read_all_posts(self) -> list[dict[str, Any]]:
        """Read all JSONL entries from comms.jsonl."""
        with self.lock():
            if not self.comms_file.exists():
                return []
            posts: list[dict[str, Any]] = []
            with self.comms_file.open("r", encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    stripped = line.strip()
                    if not stripped:
                        continue
                    try:
                        posts.append(json.loads(stripped))
                    except json.JSONDecodeError:
                        continue
            return posts

    def head_seq(self) -> int:
        """Return highest monotonic seq in comms.jsonl (0 if empty)."""
        posts = self.read_all_posts()
        if not posts:
            return 0
        return max(int(p.get("seq", 0)) for p in posts)

    def append_post(
        self,
        *,
        sender: str,
        sector: str,
        text: str,
        mentions: list[str],
        sector_mentions: list[str],
        is_captured: bool,
        is_stall: bool,
        direct_to: str | None = None,
        ts: str | None = None,
    ) -> dict[str, Any]:
        """Atomically assign next monotonic seq and append post to comms.jsonl."""
        with self.lock():
            next_seq = self.head_seq() + 1
            post: dict[str, Any] = {
                "seq": next_seq,
                "ts": ts or now_iso(),
                "sender": sender,
                "sector": sector,
                "text": text,
                "mentions": mentions,
                "sector_mentions": sector_mentions,
                "is_captured": bool(is_captured),
                "is_stall": bool(is_stall),
                "direct_to": direct_to,
            }
            line = json.dumps(post, ensure_ascii=False) + "\n"
            with self.comms_file.open("a", encoding="utf-8") as fh:
                fh.write(line)
                fh.flush()
            return post

    def load_plan(self) -> dict[str, Any]:
        """Read plan.json with fallback to empty Overview schema."""
        with self.lock():
            plan = self._read_json_with_retry(self.plan_file, None)
            if not isinstance(plan, dict):
                return default_plan()
            goal = plan.get("goal")
            if not isinstance(goal, dict):
                goal = {"title": str(goal or ""), "line": ""}
            return {
                "goal": {
                    "title": str(goal.get("title", "")),
                    "line": str(goal.get("line", "")),
                },
                "tasks": dict(plan.get("tasks") or {}) if isinstance(plan.get("tasks"), dict) else {},
                "sectors": list(plan.get("sectors") or []) if isinstance(plan.get("sectors"), list) else [],
            }

    def save_plan(self, plan: dict[str, Any]) -> dict[str, Any]:
        """Save normalized plan.json under lock."""
        with self.lock():
            normalized = {
                "goal": {
                    "title": str((plan.get("goal") or {}).get("title", "")),
                    "line": str((plan.get("goal") or {}).get("line", "")),
                },
                "tasks": {str(k): str(v) for k, v in (plan.get("tasks") or {}).items()},
                "sectors": [
                    {
                        "id": str(t.get("id") or f"sector-{idx + 1}"),
                        "title": str(t.get("title", "")),
                        "goal": str(t.get("goal", "")),
                        "tasks": [str(item) for item in (t.get("tasks") or [])],
                    }
                    for idx, t in enumerate(plan.get("sectors") or [])
                    if isinstance(t, dict)
                ],
            }
            self._atomic_write_json(self.plan_file, normalized)
            return normalized

    def member_log_dir(self, member_name: str) -> Path:
        return self.logs_dir / member_name

    def _ensure_member_logs(self, member_name: str) -> Path:
        mdir = self.member_log_dir(member_name)
        mdir.mkdir(parents=True, exist_ok=True)
        for fname in ("transcript.jsonl", "transcript_full.jsonl"):
            fpath = mdir / fname
            if not fpath.exists():
                fpath.write_text("", encoding="utf-8")
        return mdir

    def append_transcript(
        self,
        member_name: str,
        compact_entry: dict[str, Any],
        full_entry: dict[str, Any],
    ) -> None:
        """Append compact and full entries to logs/<member>/transcript*.jsonl."""
        with self.lock():
            mdir = self._ensure_member_logs(member_name)
            with (mdir / "transcript.jsonl").open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(compact_entry, ensure_ascii=False) + "\n")
                fh.flush()
            with (mdir / "transcript_full.jsonl").open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(full_entry, ensure_ascii=False) + "\n")
                fh.flush()

    def read_transcript(self, member_name: str, full: bool = False) -> list[dict[str, Any]]:
        """Read compact or full transcript JSONL entries for a member."""
        with self.lock():
            fname = "transcript_full.jsonl" if full else "transcript.jsonl"
            fpath = self.member_log_dir(member_name) / fname
            if not fpath.exists():
                return []
            entries: list[dict[str, Any]] = []
            with fpath.open("r", encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    stripped = line.strip()
                    if not stripped:
                        continue
                    try:
                        entries.append(json.loads(stripped))
                    except json.JSONDecodeError:
                        continue
            return entries

    def append_direct_message(self, member_name: str, sender: str, text: str) -> dict[str, Any]:
        """Store a private direct message for member_name without broadcasting on comms.jsonl."""
        with self.lock():
            mdir = self._ensure_member_logs(member_name)
            dm_file = mdir / "direct_messages.jsonl"
            existing = self.read_direct_messages(member_name)
            next_id = (max((int(d.get("dm_seq", 0)) for d in existing), default=0)) + 1
            ts = now_iso()
            dm_entry = {
                "dm_seq": next_id,
                "ts": ts,
                "sender": sender,
                "recipient": member_name,
                "text": text,
                "delivered": False,
            }
            with dm_file.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(dm_entry, ensure_ascii=False) + "\n")
                fh.flush()

            compact = {
                "turn": None,
                "ts": ts,
                "kind": "direct_message",
                "member": member_name,
                "sender": sender,
                "status": "received",
                "ok": True,
                "summary": f"Direct message from @{sender}: {text[:140]}",
                "text": text,
            }
            full = {
                **compact,
                "prompt": text,
                "output": "",
                "events": [{"type": "direct_message", "sender": sender, "text": text, "ts": ts}],
            }
            self.append_transcript(member_name, compact, full)
            # Wake other dispatchers without broadcasting private data on the Board.
            os.utime(self.colonize_file, None)
            return dm_entry

    def read_direct_messages(self, member_name: str, undelivered_only: bool = False) -> list[dict[str, Any]]:
        """Read private direct messages for member_name."""
        with self.lock():
            dm_file = self.member_log_dir(member_name) / "direct_messages.jsonl"
            if not dm_file.exists():
                return []
            items: list[dict[str, Any]] = []
            with dm_file.open("r", encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    stripped = line.strip()
                    if not stripped:
                        continue
                    try:
                        obj = json.loads(stripped)
                        if not undelivered_only or not obj.get("delivered", False):
                            items.append(obj)
                    except json.JSONDecodeError:
                        continue
            return items

    def mark_direct_messages_delivered(self, member_name: str, max_dm_seq: int) -> None:
        """Mark private direct messages up to max_dm_seq as delivered."""
        with self.lock():
            dm_file = self.member_log_dir(member_name) / "direct_messages.jsonl"
            if not dm_file.exists():
                return
            items = self.read_direct_messages(member_name, undelivered_only=False)
            changed = False
            for item in items:
                if int(item.get("dm_seq", 0)) <= max_dm_seq and not item.get("delivered", False):
                    item["delivered"] = True
                    changed = True
            if changed:
                serialized = "".join(json.dumps(item, ensure_ascii=False) + "\n" for item in items)
                self._atomic_write_text(dm_file, serialized)

    def save_fork_seed(self, target_member: str, source_member: str, seed_payload: dict[str, Any]) -> None:
        """Persist fork history seed and record fork event in target's transcripts."""
        with self.lock():
            mdir = self._ensure_member_logs(target_member)
            self._atomic_write_json(mdir / "fork_context.json", seed_payload)
            ts = now_iso()
            summary = f"Forked conversation history from @{source_member} ({seed_payload.get('entry_count', 0)} entries)"
            compact = {
                "turn": 0,
                "ts": ts,
                "kind": "fork_seed",
                "member": target_member,
                "forked_from": source_member,
                "status": "ok",
                "ok": True,
                "summary": summary,
            }
            full = {
                **compact,
                "seed": seed_payload,
                "events": [{"type": "fork.seeded", "source": source_member, "ts": ts}],
            }
            self.append_transcript(target_member, compact, full)

    def load_fork_seed(self, member_name: str) -> dict[str, Any] | None:
        """Load fork_context.json for member_name if present."""
        with self.lock():
            fpath = self.member_log_dir(member_name) / "fork_context.json"
            data = self._read_json_with_retry(fpath, None)
            return data if isinstance(data, dict) else None

    def disk_signature(self) -> tuple[int, int, int, int, int]:
        """Track colony.json (including DM wakeups), comms.jsonl, and plan.json."""
        def _stat_pair(p: Path) -> tuple[int, int]:
            try:
                st = p.stat()
                return (st.st_mtime_ns, st.st_size)
            except OSError:
                return (0, 0)

        s_m, s_sz = _stat_pair(self.colonize_file)
        b_m, b_sz = _stat_pair(self.comms_file)
        p_m, _ = _stat_pair(self.plan_file)
        return (s_m, b_m, b_sz, p_m, s_sz)
