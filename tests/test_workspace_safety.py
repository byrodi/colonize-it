from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/swarm-it/scripts"))

from swarm_core.engine import SwarmEngine
from swarm_core.models import SwarmValidationError
from swarm_core.workspaces import cleanup_workspace


class WorkspaceSafetyTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.engine = SwarmEngine(self.base / "original", auto_dispatch=False)
        self.addCleanup(self.engine.close)

    def add(self, name, **options):
        return self.engine.swarm(
            "add", name=name, brief="check", backend="script", auto_start=False, **options
        )["member"]

    def test_copied_project_cannot_delete_original_workspace(self):
        unit = self.add("author", workspace="branch")
        original = Path(unit["workspace_path"])
        marker = original / "work.txt"
        marker.write_text("pending")
        copy = self.base / "copy"
        shutil.copytree(self.engine.state_dir, copy / ".swarm-it", ignore=shutil.ignore_patterns("clones"))
        with SwarmEngine(copy, auto_dispatch=False) as copied:
            with self.assertRaisesRegex(SwarmValidationError, "path mismatch"):
                copied.swarm("retire", name="author")
            self.assertEqual(copied.swarm("status")["members"][-1]["state"], "standby")
        self.assertEqual(marker.read_text(), "pending")

    def test_worktree_in_use_by_helper_and_repeated_retirement(self):
        path = Path(self.add("worker", workspace="worktree")["workspace_path"])
        self.add("helper", caller="worker")
        with self.assertRaisesRegex(SwarmValidationError, "helper"):
            self.engine.swarm("retire", name="worker")
        self.assertTrue(path.is_dir())
        self.engine.swarm("retire", name="helper")
        self.engine.swarm("retire", name="worker")
        self.assertFalse(path.exists())
        path.mkdir(parents=True)
        self.engine.swarm("retire", name="worker")
        self.assertTrue(path.is_dir())

    def test_working_group_member_prevents_partial_retirement(self):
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
            with SwarmEngine(self.engine.workspace_dir, auto_dispatch=False) as other:
                with self.assertRaisesRegex(SwarmValidationError, "working"):
                    other.swarm("retire", name="team")
                states = [m["state"] for m in other.swarm("status")["members"][1:]]
                self.assertEqual(states, ["standby", "working"])
        finally:
            release.set()
            future.result(timeout=5)

    def test_locked_worktree_is_not_force_deleted(self):
        path = Path(self.add("worker", workspace="worktree")["workspace_path"])
        subprocess.run(["git", "worktree", "lock", str(path)], cwd=self.engine.workspace_dir, check=True)
        with self.assertRaisesRegex(SwarmValidationError, "locked worktree"):
            self.engine.swarm("retire", name="worker")
        self.assertEqual(self.engine.swarm("status")["members"][-1]["state"], "standby")
        self.assertTrue(path.is_dir())

    def test_replaced_clone_is_not_deleted(self):
        path = Path(self.add("worker", workspace="branch")["workspace_path"])
        path.rename(self.base / "moved")
        path.mkdir()
        with self.assertRaisesRegex(SwarmValidationError, "Git metadata"):
            self.engine.swarm("retire", name="worker")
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
        with self.assertRaisesRegex(SwarmValidationError, "redirected"):
            cleanup_workspace(
                workspace_dir=self.engine.workspace_dir,
                state_dir=self.engine.state_dir,
                member={"name": "unit", "workspace_mode": "branch", "workspace_path": str(clones / "unit")},
            )
        self.assertTrue((outside / "unit").is_dir())
