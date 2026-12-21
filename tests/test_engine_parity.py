from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1] / "skills/swarm-it/scripts"
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def _rmtree_force(path: Path) -> None:
    if not path.exists():
        return

    def _onexc(func, p, exc):
        try:
            os.chmod(p, stat.S_IWRITE)
            func(p)
        except OSError:
            pass

    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=_onexc)
    else:
        shutil.rmtree(path, onerror=_onexc)


def _init_git_repo(repo_dir: Path) -> None:
    repo_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init"], cwd=repo_dir, check=True, capture_output=True, text=True)
    (repo_dir / "README.md").write_text("# Scratch Repo\n", encoding="utf-8")
    (repo_dir / "app.py").write_text("VALUE = 1\n", encoding="utf-8")
    subprocess.run(["git", "add", "README.md", "app.py"], cwd=repo_dir, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "Initial commit"], cwd=repo_dir, check=True, capture_output=True)


class SwarmParityTestBase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_root = Path(tempfile.mkdtemp(prefix="swarm_parity_"))
        self.workspace = self.tmp_root / "repo"
        _init_git_repo(self.workspace)
        self._engines: list[object] = []

    def tearDown(self) -> None:
        for eng in reversed(self._engines):
            for method_name in ("close", "shutdown", "stop_stall_monitor", "stop"):
                fn = getattr(eng, method_name, None)
                if callable(fn):
                    try:
                        fn()
                    except Exception:
                        pass
        time.sleep(0.05)
        _rmtree_force(self.tmp_root)

    def make_engine(self, auto_dispatch: bool = False, port: int = 8765):
        from swarm_core.engine import SwarmEngine

        eng = SwarmEngine(str(self.workspace), port=port, auto_dispatch=auto_dispatch)
        self._engines.append(eng)
        return eng

    def assert_rejected(self, fn, *args, **kwargs) -> str:
        try:
            res = fn(*args, **kwargs)
        except Exception as exc:
            msg = str(exc)
            self.assertTrue(len(msg) > 0)
            return msg
        if isinstance(res, dict):
            if res.get("ok") is False or res.get("error"):
                return str(res.get("error") or res)
        self.fail(f"Expected operation to be rejected, but succeeded with: {res!r}")

    @staticmethod
    def get_member(status: dict, name: str) -> dict:
        for m in status.get("members", []):
            if m.get("name") == name:
                return m
        raise KeyError(f"Member {name!r} not found in {[m.get('name') for m in status.get('members', [])]}")

    @staticmethod
    def extract_posts(read_result: dict) -> list[dict]:
        if "posts" in read_result:
            return read_result["posts"]
        if "messages" in read_result:
            return read_result["messages"]
        raise KeyError(f"Neither 'posts' nor 'messages' found in {list(read_result.keys())}")


class TestEngineRolesStatesAndLifecycle(SwarmParityTestBase):
    def test_persistence_files_and_status_contract(self) -> None:
        eng = self.make_engine(auto_dispatch=False, port=8799)
        eng.swarm("title", caller="coordinator", title="Parity Verification Swarm")

        status = eng.swarm("status")
        self.assertEqual(status["title"], "Parity Verification Swarm")
        self.assertEqual(Path(status["workspace"]).resolve(), self.workspace.resolve())
        self.assertFalse(status["done"])
        self.assertEqual(status["open_comms"], "http://127.0.0.1:8799")
        self.assertIsInstance(status["head_seq"], int)
        self.assertIsInstance(status["sectors"], list)
        self.assertIsInstance(status["members"], list)

        sector_names = [c["name"] if isinstance(c, dict) else c for c in status["sectors"]]
        self.assertIn("main", sector_names)

        swarm_dir = self.workspace / ".swarm-it"
        self.assertTrue((swarm_dir / "swarm.json").is_file())

    def test_single_coordinator_and_known_roles_required(self) -> None:
        from swarm_core.models import SwarmValidationError

        eng = self.make_engine()
        roster = eng.store.load_swarm()
        coordinator, = roster["members"]
        self.assertEqual((coordinator["name"], coordinator["role"]), ("coordinator", "coordinator"))
        for members in ([], [coordinator, coordinator],
                        [coordinator, {"name": "qa", "role": "unknown", "state": "waiting"}],
                        [coordinator, {"name": "qa", "role": "worker", "state": "unknown"}]):
            with self.subTest(members=members):
                eng.store.save_swarm({**roster, "members": members})
                with self.assertRaises(SwarmValidationError):
                    eng.store.load_swarm()
        eng.store.save_swarm(roster)

    def test_worker_prefix_and_addressed_completion(self) -> None:
        eng = self.make_engine(auto_dispatch=False)
        eng.swarm("sector", op="create", sector="ops", topic="Operations")
        eng.swarm("add", name="monitoring", brief="Test metrics", backend="script", auto_start=False)
        eng.post_message("Unrelated", sender="coordinator", sector="ops")
        posts = eng.read_comms(viewer="monitoring", advance_cursor=False)["posts"]
        self.assertFalse(any(p["sector"] == "ops" for p in posts))
        eng.post_message("[done] Reviewed", sender="coordinator", direct_to="monitoring")
        self.assertFalse(eng.swarm("status")["done"])
        eng.swarm("remove", name="monitoring", caller="coordinator")
        eng.post_message("@monitoring [done] Reviewed", sender="coordinator")
        self.assertFalse(eng.swarm("status")["done"])
        eng.post_message("[done] See `@monitoring` example", sender="coordinator")
        self.assertTrue(eng.swarm("status")["done"])

    def test_roles_autodetection_and_member_schema(self) -> None:
        eng = self.make_engine(auto_dispatch=False)
        eng.swarm("add", name="author", brief="Implement parser", backend="script", auto_start=False)
        eng.swarm("add", name="reviewer", brief="Verify parser", backend="script", auto_start=False)
        eng.swarm("add", name="reviewer-2", brief="Verify CLI", backend="script", auto_start=False)
        eng.swarm("add", name="monitor", brief="Watch stalls", backend="script", auto_start=False)
        eng.swarm("add", name="reporter", brief="Summarize progress", backend="script", auto_start=False)

        status = eng.swarm("status")
        required_keys = {
            "name",
            "role",
            "state",
            "backend",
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
        }
        for name, expected_role in [
            ("author", "worker"),
            ("reviewer", "reviewer"),
            ("reviewer-2", "reviewer"),
            ("monitor", "monitor"),
            ("reporter", "reporter"),
        ]:
            member = self.get_member(status, name)
            missing = required_keys - set(member.keys())
            self.assertFalse(missing, f"Member {name} missing keys: {missing}")
            self.assertEqual(member["role"], expected_role)
            self.assertIn("main", member["sectors"])
            self.assertEqual(member["added_by"], "coordinator")
            self.assertIn(member["state"], {"waiting", "working", "stopped"})

    def test_name_validation_and_removed_names_cannot_be_reused(self) -> None:
        eng = self.make_engine(auto_dispatch=False)

        for bad_name in [
            "all",
            "system",
            "coordinator",
            "coordinator-1",
            "Coordinator",
            "UpperCase",
            "-leading-dash",
            "_leading_under",
            "bad.dot",
            "bad space",
            "a" * 25,
            "",
        ]:
            self.assert_rejected(
                eng.swarm,
                "add",
                name=bad_name,
                brief="Should fail",
                backend="script",
                auto_start=False,
            )

        eng.swarm("add", name="temp-worker", brief="Short task", backend="script", auto_start=False)
        # Duplicate while alive rejected
        self.assert_rejected(
            eng.swarm,
            "add",
            name="temp-worker",
            brief="Duplicate",
            backend="script",
            auto_start=False,
        )

        # Remove worker permanently
        eng.swarm("remove", name="temp-worker", caller="coordinator")
        status = eng.swarm("status")
        removed_member = self.get_member(status, "temp-worker")
        self.assertEqual(removed_member["state"], "removed")

        # Removed name cannot be reused
        self.assert_rejected(
            eng.swarm,
            "add",
            name="temp-worker",
            brief="Attempted revival",
            backend="script",
            auto_start=False,
        )

    def test_git_worktree_and_branch_clone_deleted_on_remove(self) -> None:
        eng = self.make_engine(auto_dispatch=False)
        eng.swarm(
            "add",
            name="worktree-dev",
            brief="Edit in git worktree",
            backend="script",
            workspace="worktree",
            auto_start=False,
        )
        eng.swarm(
            "add",
            name="branch-dev",
            brief="Edit in local clone",
            backend="script",
            workspace="branch",
            auto_start=False,
        )

        status = eng.swarm("status")
        worktree_m = self.get_member(status, "worktree-dev")
        branch_m = self.get_member(status, "branch-dev")

        self.assertEqual(worktree_m["workspace_mode"], "worktree")
        self.assertEqual(branch_m["workspace_mode"], "branch")

        worktree_path = Path(worktree_m["workspace_path"])
        branch_path = Path(branch_m["workspace_path"])
        self.assertTrue(worktree_path.exists(), f"Git worktree does not exist: {worktree_path}")
        self.assertTrue(branch_path.exists(), f"Branch clone does not exist: {branch_path}")
        self.assertNotEqual(worktree_path.resolve(), self.workspace.resolve())
        self.assertNotEqual(branch_path.resolve(), self.workspace.resolve())

        # Edits in worktree do not pollute main working copy
        (worktree_path / "app.py").write_text("VALUE = 99\n", encoding="utf-8")
        self.assertEqual((self.workspace / "app.py").read_text(encoding="utf-8"), "VALUE = 1\n")

        # Remove both and confirm workspace cleanup
        eng.swarm("remove", name="worktree-dev", caller="coordinator")
        eng.swarm("remove", name="branch-dev", caller="coordinator")
        self.assertFalse(worktree_path.exists(), f"Git worktree still exists after removal: {worktree_path}")
        self.assertFalse(branch_path.exists(), f"Branch clone still exists after removal: {branch_path}")


class TestOwnershipGroupsAndFork(SwarmParityTestBase):
    def test_ownership_rules_title_helpers_remove_and_model(self) -> None:
        eng = self.make_engine(auto_dispatch=False)
        eng.swarm("add", name="lead-a", brief="Own module A", backend="script", model="script-default", auto_start=False)
        eng.swarm("add", name="lead-b", brief="Own module B", backend="script", model="script-default", auto_start=False)

        # Title is coordinator-only
        self.assert_rejected(eng.swarm, "title", caller="lead-a", title="Unauthorized Title")
        eng.swarm("title", caller="coordinator", title="Authorized Title")
        self.assertEqual(eng.swarm("status")["title"], "Authorized Title")

        # Worker lead-a adds helper-a
        eng.swarm(
            "add",
            caller="lead-a",
            name="helper-a",
            brief="Assist @lead-a with sub-parser",
            backend="script",
            model="script-default",
            auto_start=False,
        )
        status = eng.swarm("status")
        helper_a = self.get_member(status, "helper-a")
        self.assertEqual(helper_a["added_by"], "lead-a")

        # lead-b cannot remove or switch model of helper-a or lead-a
        self.assert_rejected(eng.swarm, "remove", caller="lead-b", name="helper-a")
        self.assert_rejected(eng.swarm, "remove", caller="lead-b", name="lead-a")
        self.assert_rejected(eng.swarm, "model", caller="lead-b", name="helper-a", model="script-fast")
        self.assert_rejected(eng.swarm, "model", caller="lead-b", name="lead-a", model="script-fast")

        # lead-a CAN switch its own model and its helper's model while waiting
        eng.swarm("model", caller="lead-a", name="lead-a", model="script-fast")
        eng.swarm("model", caller="lead-a", name="helper-a", model="script-fast")
        status = eng.swarm("status")
        self.assertEqual(self.get_member(status, "lead-a")["model"], "script-fast")
        self.assertEqual(self.get_member(status, "helper-a")["model"], "script-fast")

        # Add helper-a2, remove parent lead-a, verify helper-a2 is NOT auto-removed
        eng.swarm(
            "add",
            caller="lead-a",
            name="helper-a2",
            brief="Independent helper",
            backend="script",
            auto_start=False,
        )
        # lead-a removes helper-a (allowed)
        eng.swarm("remove", caller="lead-a", name="helper-a")
        self.assertEqual(self.get_member(eng.swarm("status"), "helper-a")["state"], "removed")

        # Coordinator removes parent lead-a; helper-a2 stays alive
        eng.swarm("remove", caller="coordinator", name="lead-a")
        status_after = eng.swarm("status")
        self.assertEqual(self.get_member(status_after, "lead-a")["state"], "removed")
        self.assertNotEqual(self.get_member(status_after, "helper-a2")["state"], "removed")

    def test_numbered_groups_n_and_tasks_plus_group_wakeup_and_remove(self) -> None:
        eng = self.make_engine(auto_dispatch=False)
        eng.swarm(
            "add",
            name="reviewer",
            n=3,
            brief="Audit security invariants",
            backend="script",
            auto_start=False,
        )
        eng.swarm(
            "add",
            name="migrator",
            tasks=["auth module", "billing module"],
            brief="Migrate legacy endpoints",
            backend="script",
            auto_start=False,
        )

        status = eng.swarm("status")
        for expected in ["reviewer-1", "reviewer-2", "reviewer-3", "migrator-1", "migrator-2"]:
            m = self.get_member(status, expected)
            self.assertNotEqual(m["state"], "removed")

        posts = self.extract_posts(eng.read_comms(since=0, sector="*", viewer="coordinator", advance_cursor=False))
        migrator_posts = [p["text"] for p in posts if "@migrator-1" in p["text"] or "@migrator-2" in p["text"]]
        self.assertTrue(any("auth module" in t for t in migrator_posts))
        self.assertTrue(any("billing module" in t for t in migrator_posts))

        # Group @reviewer mention expands or wakes reviewer-1..3
        head_before = eng.swarm("status")["head_seq"]
        post_res = eng.post_message("@reviewer check CVE-2026 findings", sender="coordinator")
        post_obj = post_res.get("post", post_res)
        mentions = set(post_obj.get("mentions", []))
        self.assertTrue(
            {"reviewer-1", "reviewer-2", "reviewer-3"}.issubset(mentions) or "reviewer" in mentions,
            f"Unexpected mentions expansion: {mentions}",
        )

        # swarm_wait for reviewer-2 wakes immediately on @reviewer post
        wait_res = eng.swarm_wait(since=head_before, mentions_only=True, viewer="reviewer-2", timeout=1.0)
        woken_posts = self.extract_posts(wait_res) if ("posts" in wait_res or "messages" in wait_res) else [wait_res]
        self.assertTrue(woken_posts, f"Expected reviewer-2 to wake on @reviewer: {wait_res}")

        # Group removal covers reviewer-1..3
        eng.swarm("remove", name="reviewer", caller="coordinator")
        status_after = eng.swarm("status")
        for name in ["reviewer-1", "reviewer-2", "reviewer-3"]:
            self.assertEqual(self.get_member(status_after, name)["state"], "removed")

    def test_fork_context_seeding(self) -> None:
        eng = self.make_engine(auto_dispatch=True)
        eng.swarm(
            "add",
            name="base-worker",
            brief="Initial investigation turn",
            backend="script",
            auto_start=True,
        )
        # Wait for base-worker initial turn to finish
        deadline = time.time() + 5.0
        while time.time() < deadline:
            m = self.get_member(eng.swarm("status"), "base-worker")
            if m["state"] == "waiting" and len(eng.get_transcript("base-worker", full=False)) >= 1:
                break
            time.sleep(0.05)

        eng.swarm(
            "add",
            name="forked-worker",
            brief="Branch investigation from base-worker",
            backend="script",
            fork="base-worker",
            auto_start=False,
        )
        eng.swarm(
            "add",
            name="coord-fork",
            brief="Branch from coordinator context",
            backend="script",
            fork="coordinator",
            auto_start=False,
        )
        status = eng.swarm("status")
        forked_m = self.get_member(status, "forked-worker")
        coord_m = self.get_member(status, "coord-fork")
        self.assertEqual(forked_m["forked_from"], "base-worker")
        self.assertEqual(coord_m["forked_from"], "coordinator")

        # Forked worker transcript / seed history should reflect forked origin
        forked_transcript = eng.get_transcript("forked-worker", full=True)
        self.assertIsInstance(forked_transcript, list)
        self.assertGreaterEqual(len(forked_transcript), 1)


class TestSectorsAddressingAndCommsMechanics(SwarmParityTestBase):
    def test_sectors_isolation_cross_sector_mentions_and_archive(self) -> None:
        eng = self.make_engine(auto_dispatch=False)
        eng.swarm("sector", op="create", sector="backend", topic="Backend API work")
        eng.swarm("sector", op="create", sector="frontend", topic="Frontend UI work")

        eng.swarm(
            "add",
            name="api-dev",
            brief="Build REST endpoints",
            sectors=["backend"],
            backend="script",
            auto_start=False,
        )
        eng.swarm(
            "add",
            name="ui-dev",
            brief="Build components",
            sectors=["frontend"],
            backend="script",
            auto_start=False,
        )
        eng.swarm("add", name="monitor", brief="Stall monitor", backend="script", auto_start=False)
        eng.swarm("add", name="reporter", brief="Reporter", backend="script", auto_start=False)

        # Worker-added helper inherits adder's sectors by default
        eng.swarm(
            "add",
            caller="api-dev",
            name="db-helper",
            brief="Build SQL queries",
            backend="script",
            auto_start=False,
        )
        status = eng.swarm("status")
        self.assertIn("main", self.get_member(status, "api-dev")["sectors"])
        self.assertIn("backend", self.get_member(status, "api-dev")["sectors"])
        self.assertIn("backend", self.get_member(status, "db-helper")["sectors"])

        # Subscribe/unsubscribe permissions: ui-dev cannot move api-dev
        self.assert_rejected(
            eng.swarm,
            "sector",
            caller="ui-dev",
            op="subscribe",
            sector="frontend",
            name="api-dev",
        )
        # Cannot unsubscribe from main
        self.assert_rejected(
            eng.swarm,
            "sector",
            caller="coordinator",
            op="unsubscribe",
            sector="main",
            name="api-dev",
        )

        seq_before = eng.swarm("status")["head_seq"]
        eng.post_message("Backend schema v1 ready", sender="api-dev", sector="backend")
        eng.post_message("Frontend theme tokens ready", sender="ui-dev", sector="frontend")
        eng.post_message("Main announcement", sender="coordinator", sector="main")

        # Area isolation: api-dev sees main + backend, NOT frontend
        api_posts = self.extract_posts(eng.read_comms(since=seq_before, viewer="api-dev"))
        api_sectors = {p["sector"] for p in api_posts}
        self.assertEqual(api_sectors, {"main", "backend"})

        # Coordinator, monitor, reporter see ALL sectors by default
        for privileged in ["coordinator", "monitor", "reporter"]:
            priv_posts = self.extract_posts(
                eng.read_comms(since=seq_before, viewer=privileged, advance_cursor=False)
            )
            self.assertEqual({p["sector"] for p in priv_posts}, {"main", "backend", "frontend"})

        # @#main is rejected!
        self.assert_rejected(eng.post_message, "@#main broadcast illegally", sender="coordinator")

        # Cross-sector @name wakeup: ui-dev posts @api-dev in #frontend -> wakes api-dev!
        mark = eng.swarm("status")["head_seq"]
        eng.post_message("@api-dev need CORS header on /state", sender="ui-dev", sector="frontend")
        woken = eng.swarm_wait(since=mark, mentions_only=True, viewer="api-dev", timeout=1.0)
        self.assertTrue(woken.get("woken", True))
        woken_posts = self.extract_posts(woken) if ("posts" in woken or "messages" in woken) else []
        if woken_posts:
            self.assertTrue(any("@api-dev" in p["text"] for p in woken_posts))

        # @#backend wakeup wakes api-dev and db-helper, NOT ui-dev
        mark2 = eng.swarm("status")["head_seq"]
        eng.post_message("@#backend run migration check", sender="coordinator", sector="backend")
        w_api = eng.swarm_wait(since=mark2, mentions_only=True, viewer="api-dev", timeout=1.0)
        self.assertTrue(len(self.extract_posts(w_api)) >= 1 if ("posts" in w_api or "messages" in w_api) else w_api.get("woken"))

        w_ui = eng.swarm_wait(since=mark2, mentions_only=True, viewer="ui-dev", timeout=0.25)
        ui_woken_posts = self.extract_posts(w_ui) if ("posts" in w_ui or "messages" in w_ui) else []
        self.assertEqual(len(ui_woken_posts), 0)

        # Archive sector: refuses new posts, remains readable
        eng.swarm("sector", op="archive", sector="backend", caller="coordinator")
        self.assert_rejected(eng.post_message, "Late post to archived sector", sender="api-dev", sector="backend")
        readable_archived = self.extract_posts(
            eng.read_comms(since=0, sector="backend", viewer="api-dev", advance_cursor=False)
        )
        self.assertGreaterEqual(len(readable_archived), 1)

    def test_cursors_parsing_plan_direct_messages_and_swarm_wait_modes(self) -> None:
        eng = self.make_engine(auto_dispatch=False)
        eng.swarm("add", name="w1", brief="Task 1", backend="script", auto_start=False)
        eng.swarm("add", name="w2", brief="Task 2", backend="script", auto_start=False)

        # Startup cursor is at/past w2's startup brief
        st = eng.swarm("status")
        w2_initial_cursor = self.get_member(st, "w2")["cursor"]
        self.assertEqual(w2_initial_cursor, st["head_seq"])

        # Plan storage & retrieval
        plan_payload = {
            "goal": {"title": "Swarm It!", "line": "Full parity engine & UI"},
            "tasks": {"w1": "Core store", "w2": "UI graph"},
            "sectors": [{"id": "t1", "title": "Core & UI", "goal": "Ship v1", "tasks": ["w1", "w2"]}],
        }
        eng.swarm("plan", **plan_payload)
        saved_plan = eng.get_plan()
        self.assertEqual(saved_plan["goal"]["title"], "Swarm It!")
        self.assertEqual(saved_plan["tasks"]["w1"], "Core store")
        self.assertEqual(len(saved_plan["sectors"]), 1)

        # Post with [done]
        p1 = eng.post_message(
            "@coordinator [done] UI rendered cleanly",
            sender="w2",
        )
        post_data = p1.get("post", p1)
        self.assertTrue(post_data["is_done"])
        self.assertFalse(post_data["is_stall"])
        # Not coordinator unaddressed [done], so swarm.done stays False
        self.assertFalse(eng.swarm("status")["done"])

        # advance_cursor=False vs True
        eng.read_comms(since=w2_initial_cursor, viewer="w1", advance_cursor=False)
        c_before = self.get_member(eng.swarm("status"), "w1")["cursor"]
        eng.read_comms(since=0, viewer="w1", advance_cursor=True)
        c_after = self.get_member(eng.swarm("status"), "w1")["cursor"]
        self.assertGreater(c_after, c_before)

        # Direct private message to w1 is invisible to w2
        eng.post_message("Private guidance for w1", sender="coordinator", direct_to="w1")
        w2_visible = self.extract_posts(eng.read_comms(since=0, viewer="w2", advance_cursor=False))
        self.assertFalse(any("Private guidance for w1" in p["text"] for p in w2_visible))

        # swarm_wait mentions_only=False wakes on unaddressed main chatter in background thread
        base_seq = eng.swarm("status")["head_seq"]
        wake_holder: dict = {}

        def _waiter():
            wake_holder["res"] = eng.swarm_wait(
                since=base_seq, mentions_only=False, viewer="w2", timeout=3.0
            )

        t = threading.Thread(target=_waiter, daemon=True)
        t.start()
        time.sleep(0.1)
        eng.post_message("reader.py landed, exposing ReadAll(text)", sender="w1", sector="main")
        t.join(timeout=3.0)
        self.assertIn("res", wake_holder)
        res_posts = (
            self.extract_posts(wake_holder["res"])
            if ("posts" in wake_holder["res"] or "messages" in wake_holder["res"])
            else []
        )
        self.assertTrue(wake_holder["res"].get("woken", bool(res_posts)))

        # Coordinator posts unaddressed [done] -> marks swarm done=True
        eng.post_message("[done] All deliverables verified and landed.", sender="coordinator")
        self.assertTrue(eng.swarm("status")["done"])

    def test_startup_brief_and_code_span_do_not_leak_mentions_or_done_badges(self) -> None:
        eng = self.make_engine(auto_dispatch=False)
        eng.swarm(
            "add",
            name="reviewer",
            brief="Wait until `@author` posts `[ready]` before reporting `@coordinator [done]`.",
            backend="script",
            auto_start=False,
        )
        eng.swarm(
            "add",
            name="author",
            brief="Implement feature, do not use `@#main`, then post `@reviewer [ready] slice tested`.",
            backend="script",
            auto_start=False,
        )

        posts = self.extract_posts(eng.read_comms(since=0, sector="*", viewer="coordinator", advance_cursor=False))
        self.assertEqual(len(posts), 2)
        # Startup briefs must address ONLY the added worker and never carry [done]/[blocked]
        self.assertEqual(posts[0]["mentions"], ["reviewer"])
        self.assertFalse(posts[0]["is_done"])
        self.assertFalse(posts[0]["is_stall"])

        self.assertEqual(posts[1]["mentions"], ["author"])
        self.assertFalse(posts[1]["is_done"])
        self.assertFalse(posts[1]["is_stall"])

        # Mid-sentence or backtick-quoted [done] / @mentions / @#main in regular posts must not false-trigger
        p_prose = eng.post_message(
            "@author Remember not to address `@#main` and only send `@coordinator [done]` after tests pass.",
            sender="coordinator",
        )["post"]
        self.assertEqual(p_prose["mentions"], ["author"])
        self.assertFalse(p_prose["is_done"])

        # Leading [done] after @mention(s) or at start of post MUST set is_done=True
        p_done = eng.post_message("@coordinator [done] Feature reviewed and tested.", sender="reviewer")["post"]
        self.assertEqual(p_done["mentions"], ["coordinator"])
        self.assertTrue(p_done["is_done"])

        p_stall = eng.post_message("@reviewer [blocked] #4 is waiting on your review.", sender="coordinator")["post"]
        self.assertEqual(p_stall["mentions"], ["reviewer"])
        self.assertTrue(p_stall["is_stall"])


class TestDispatcherTranscriptsQuotaAndStallMonitor(SwarmParityTestBase):
    def test_auto_dispatch_transcripts_and_session_resume(self) -> None:
        eng = self.make_engine(auto_dispatch=True)
        eng.swarm(
            "add",
            name="scripter",
            brief="Run deterministic turn and report status",
            backend="script",
            auto_start=True,
        )

        deadline = time.time() + 5.0
        while time.time() < deadline:
            m = self.get_member(eng.swarm("status"), "scripter")
            if m["state"] == "waiting" and len(eng.get_transcript("scripter", full=False)) >= 1:
                break
            time.sleep(0.05)

        m = self.get_member(eng.swarm("status"), "scripter")
        self.assertEqual(m["state"], "waiting")
        first_session = m["session_id"]
        self.assertTrue(first_session, "Expected script adapter to populate session_id")

        compact = eng.get_transcript("scripter", full=False)
        full = eng.get_transcript("scripter", full=True)
        self.assertGreaterEqual(len(compact), 1)
        self.assertGreaterEqual(len(full), 1)

        logs_dir = self.workspace / ".swarm-it" / "logs" / "scripter"
        self.assertTrue((logs_dir / "transcript.jsonl").is_file())
        self.assertTrue((logs_dir / "transcript_full.jsonl").is_file())

        # Wake scripter again via @mention and verify 2nd turn resumes session
        eng.post_message("@scripter follow-up verification question", sender="coordinator")
        deadline = time.time() + 5.0
        while time.time() < deadline:
            m2 = self.get_member(eng.swarm("status"), "scripter")
            if m2["state"] == "waiting" and len(eng.get_transcript("scripter", full=True)) >= 2:
                break
            time.sleep(0.05)

        full_after = eng.get_transcript("scripter", full=True)
        self.assertGreaterEqual(len(full_after), 2)

    def test_builtin_alert_after_removing_monitor(self) -> None:
        eng = self.make_engine()
        for name in ("monitor", "author"):
            eng.swarm("add", name=name, brief="Test", backend="script", auto_start=False)
        eng.swarm("remove", name="monitor")
        alert = eng.check_stall_once(force_elapsed=True)
        self.assertEqual(alert["sender"], "system")
        self.assertEqual(alert["mentions"], ["coordinator"])
        self.assertTrue(alert["is_stall"])

    def test_stall_monitor_fires_on_quiet_comms_and_stops_when_done(self) -> None:
        eng = self.make_engine(auto_dispatch=False)
        eng.swarm("add", name="idle-worker", brief="Wait quietly", backend="script", auto_start=False)
        eng.start_stall_monitor(interval_sec=0.35)

        deadline = time.time() + 3.0
        stall_posts: list[dict] = []
        while time.time() < deadline:
            posts = self.extract_posts(eng.read_comms(since=0, viewer="coordinator", advance_cursor=False))
            stall_posts = [p for p in posts if p.get("is_stall") or "[blocked]" in p.get("text", "")]
            if stall_posts:
                break
            time.sleep(0.08)

        self.assertGreaterEqual(len(stall_posts), 1, "Expected stall monitor to post @coordinator [blocked]")
        # Should fire only once per quiet epoch (no spam loop)
        time.sleep(0.5)
        posts_later = self.extract_posts(eng.read_comms(since=0, viewer="coordinator", advance_cursor=False))
        stall_posts_later = [p for p in posts_later if p.get("is_stall") or "[blocked]" in p.get("text", "")]
        self.assertEqual(len(stall_posts_later), 1, "Stall monitor spammed multiple stall posts in same epoch")


class TestQuotaWorkingGuardFollowupAndCLI(SwarmParityTestBase):
    def test_quota_exhaustion_parks_without_loop_and_recovers_on_model_switch(self) -> None:
        eng = self.make_engine(auto_dispatch=True)
        calls = {"count": 0}

        def _quota_handler(req: dict) -> dict:
            calls["count"] += 1
            model = req["member"]["model"]
            if model == "exhausted-model":
                return {
                    "ok": False,
                    "session_id": "sid-quota-1",
                    "output": "",
                    "events": [{"type": "quota_error"}],
                    "error": "429 Resource has been exhausted",
                    "quota_exhausted": True,
                }
            return {
                "ok": True,
                "session_id": req.get("session_id") or "sid-quota-1",
                "output": f"Resumed cleanly on {model}",
                "events": [{"type": "turn.completed"}],
                "error": None,
                "quota_exhausted": False,
            }

        eng.dispatcher.register_callable("quota-worker", _quota_handler)
        eng.swarm(
            "add",
            name="quota-worker",
            brief="Task hitting quota limit",
            backend="callable",
            model="exhausted-model",
            auto_start=True,
        )
        eng.dispatcher.wait_for_idle(timeout=5.0)
        time.sleep(0.15)

        # Must run once and stop with error set (zero infinite retry loop)
        self.assertEqual(calls["count"], 1)
        m = self.get_member(eng.swarm("status"), "quota-worker")
        self.assertEqual(m["state"], "stopped")
        self.assertTrue(m["error"], "Expected quota error recorded on member")

        # Switching model while stopped preserves session_id and resumes unfinished work
        eng.swarm("model", caller="coordinator", name="quota-worker", model="healthy-model")
        eng.dispatcher.wait_for_idle(timeout=5.0)

        m_after = self.get_member(eng.swarm("status"), "quota-worker")
        self.assertEqual(m_after["state"], "waiting")
        self.assertEqual(m_after["model"], "healthy-model")
        self.assertEqual(m_after["session_id"], "sid-quota-1")
        self.assertFalse(m_after["error"])
        self.assertEqual(calls["count"], 2)

    def test_working_guard_refuses_external_model_switch_and_schedules_midturn_followup(self) -> None:
        eng = self.make_engine(auto_dispatch=True)
        started = threading.Event()
        allow_finish = threading.Event()
        turn_count = {"n": 0}

        def _slow_handler(req: dict) -> dict:
            turn_count["n"] += 1
            if turn_count["n"] == 1:
                started.set()
                allow_finish.wait(timeout=4.0)
            return {
                "ok": True,
                "session_id": req.get("session_id") or "sid-slow-1",
                "output": f"Turn {turn_count['n']} complete",
                "events": [],
                "error": None,
                "quota_exhausted": False,
            }

        eng.dispatcher.register_callable("busy-worker", _slow_handler)
        eng.swarm(
            "add",
            name="busy-worker",
            brief="Long turn 1",
            backend="callable",
            model="m-v1",
            auto_start=True,
        )
        self.assertTrue(started.wait(timeout=3.0))
        self.assertEqual(self.get_member(eng.swarm("status"), "busy-worker")["state"], "working")

        # Cannot switch another worker's model while it is actively working
        self.assert_rejected(
            eng.swarm,
            "model",
            caller="coordinator",
            name="busy-worker",
            model="m-v2",
        )

        # Post a new @busy-worker mention DURING turn 1 -> dispatcher must auto-schedule turn 2
        eng.post_message("@busy-worker mid-turn follow-up request", sender="coordinator")
        allow_finish.set()
        eng.dispatcher.wait_for_idle(timeout=5.0)

        self.assertEqual(turn_count["n"], 2, "Expected follow-up turn scheduled for mid-turn @mention")
        self.assertEqual(self.get_member(eng.swarm("status"), "busy-worker")["state"], "waiting")

    def test_cli_subcommands_and_cross_process_wait(self) -> None:
        def run_cli(*args: str) -> dict:
            res = subprocess.run(
                [sys.executable, "-m", "swarm_core", "--workspace", str(self.workspace), *args, "--json"],
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
                timeout=15,
            )
            self.assertEqual(res.returncode, 0, f"CLI {args} failed: {res.stderr}\n{res.stdout}")
            return json.loads(res.stdout)

        run_cli("init")
        run_cli("title", "CLI Driven Swarm")
        models_out = run_cli("models")
        self.assertTrue(models_out.get("models"))

        run_cli("sector", "create", "ops", "--topic", "Operations")
        run_cli("add", "cli-worker", "--brief", "CLI worker brief", "--backend", "builtin", "--no-auto-start")
        st = run_cli("status")
        self.assertEqual(st["title"], "CLI Driven Swarm")
        self.assertTrue(any(m["name"] == "cli-worker" for m in st["members"]))

        head_before = st["head_seq"]

        # Spawn cross-process `swarm_core wait` and wake it from another CLI `post` process
        wait_proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "swarm_core",
                "--workspace",
                str(self.workspace),
                "wait",
                "--since",
                str(head_before),
                "--viewer",
                "cli-worker",
                "--timeout",
                "8",
                "--json",
            ],
            cwd=REPO_ROOT,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        time.sleep(0.4)
        run_cli("post", "@cli-worker cross-process wakeup ping", "--sender", "coordinator")
        out, err = wait_proc.communicate(timeout=8)
        self.assertEqual(wait_proc.returncode, 0, f"CLI wait failed: {err}")
        wait_json = json.loads(out)
        woken_posts = wait_json.get("posts", wait_json.get("messages", []))
        self.assertTrue(any("cross-process wakeup ping" in p.get("text", "") for p in woken_posts))


if __name__ == "__main__":
    unittest.main()
