from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/colonize-it/scripts"))

from colonize_core.engine import ColonizeEngine
from colonize_core.models import ColonizeValidationError
from colonize_core.workspaces import cleanup_workspace


class WorkspaceSafetyTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.engine = ColonizeEngine(self.base / "original", auto_dispatch=False)
        self.addCleanup(self.engine.close)

    def add(self, name, **options):
        return self.engine.colonize(
            "add", name=name, brief="check", backend="script", auto_start=False, **options
        )["member"]

    def test_copied_campaign_cannot_delete_original_workspace(self):
        unit = self.add("author", workspace="branch")
        original = Path(unit["workspace_path"])
        marker = original / "work.txt"
        marker.write_text("pending")
        copy = self.base / "copy"
        shutil.copytree(self.engine.state_dir, copy / ".colonize", ignore=shutil.ignore_patterns("clones"))
        with ColonizeEngine(copy, auto_dispatch=False) as copied:
            with self.assertRaisesRegex(ColonizeValidationError, "path mismatch"):
                copied.colonize("kill", name="author")
            self.assertEqual(copied.colonize("status")["members"][-1]["state"], "standby")
        self.assertEqual(marker.read_text(), "pending")

    def test_worktree_in_use_by_helper_and_repeated_retirement(self):
        path = Path(self.add("worker", workspace="worktree")["workspace_path"])
        self.add("helper", caller="worker")
        with self.assertRaisesRegex(ColonizeValidationError, "helper"):
            self.engine.colonize("kill", name="worker")
        self.assertTrue(path.is_dir())
        self.engine.colonize("kill", name="helper")
        self.engine.colonize("kill", name="worker")
        self.assertFalse(path.exists())
        path.mkdir(parents=True)
        self.engine.colonize("kill", name="worker")
        self.assertTrue(path.is_dir())

    def test_deployed_group_member_prevents_partial_retirement(self):
        self.add("team", n=2)
        started = threading.Event()
        release = threading.Event()

        def wait_for_release(req):
            started.set()
            release.wait(5)
            return "finished"

        self.engine.register_callable("team-2", wait_for_release)
        future = self.engine.dispatcher.maybe_schedule_member("team-2", force_initial=True)
        try:
            self.assertTrue(started.wait(3))
            with ColonizeEngine(self.engine.workspace_dir, auto_dispatch=False) as other:
                with self.assertRaisesRegex(ColonizeValidationError, "deployed"):
                    other.colonize("kill", name="team")
                states = [m["state"] for m in other.colonize("status")["members"][1:]]
                self.assertEqual(states, ["standby", "deployed"])
        finally:
            release.set()
            future.result(timeout=5)

    def test_locked_worktree_is_not_force_deleted(self):
        path = Path(self.add("worker", workspace="worktree")["workspace_path"])
        subprocess.run(["git", "worktree", "lock", str(path)], cwd=self.engine.workspace_dir, check=True)
        with self.assertRaisesRegex(ColonizeValidationError, "locked worktree"):
            self.engine.colonize("kill", name="worker")
        self.assertEqual(self.engine.colonize("status")["members"][-1]["state"], "standby")
        self.assertTrue(path.is_dir())

    def test_replaced_clone_is_not_deleted(self):
        path = Path(self.add("worker", workspace="branch")["workspace_path"])
        path.rename(self.base / "moved")
        path.mkdir()
        with self.assertRaisesRegex(ColonizeValidationError, "Git metadata"):
            self.engine.colonize("kill", name="worker")
        self.assertTrue(path.is_dir())

    def test_redirected_parent_cannot_escape_state_directory(self):
        outside = self.base / "elsewhere"
        (outside / "unit").mkdir(parents=True)
        clones = self.engine.state_dir / "clones"
        if sys.platform == "win32":
            # Junctions resolve like directory links without elevated privileges.
            import _winapi
            _winapi.CreateJunction(str(outside), str(clones))
        else:
            clones.symlink_to(outside, target_is_directory=True)
        with self.assertRaisesRegex(ColonizeValidationError, "redirected"):
            cleanup_workspace(
                workspace_dir=self.engine.workspace_dir,
                state_dir=self.engine.state_dir,
                member={"name": "unit", "workspace_mode": "branch", "workspace_path": str(clones / "unit")},
            )
        self.assertTrue((outside / "unit").is_dir())
