"""Exercise the same CLI entry point in-process for lifecycle and error paths."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/swarm-it/scripts"))
from swarm_core.cli import main


class ProjectCLI(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def cli(self, *args, code=0):
        with redirect_stdout(io.StringIO()) as out:
            actual = main(["--workspace", str(self.root), *args, "--json"])
        self.assertEqual(actual, code, out.getvalue())
        return json.loads(out.getvalue())

    def test_complete_project(self):
        self.assertEqual(self.cli("init", "--title", "Test")["status"]["title"], "Test")
        self.cli("title", "Release")
        self.assertEqual(self.cli("status")["title"], "Release")
        self.cli("sector", "create", "qa", "--topic", "Check release")
        self.cli("plan", "--goal-title", "Test", "--goal-line", "Выпуск")
        self.assertEqual(self.cli("plan")["plan"]["goal"]["line"], "Выпуск")
        self.assertTrue(self.cli("models", "--backend", "script")["models"])
        self.cli("add", "ant", "--backend", "script", "--sector", "qa",
                 "--brief", "[script:write test.txt <<< ok >>>]", "--no-auto-start")
        self.assertEqual(self.cli("run-wave", "--member", "ant")["dispatched"], 1)
        self.assertEqual((self.root/"test.txt").read_text(), "ok")
        self.cli("model", "ant", "--backend", "script", "--model", "script-default")
        self.cli("post", "--sector", "qa", "--text", "@ant verify", "--wait")
        self.cli("direct-message", "ant", "internal", "--wait")
        log = self.cli("transcript", "ant", "--full", "--limit", "1")["entries"]
        self.assertEqual(len(log), 1)
        self.assertIn("internal", log[0]["prompt"])
        self.cli("post", "--sender", "ant", "--text", "@coordinator [done] ready")
        self.assertTrue(self.cli("wait", "--viewer", "coordinator", "--since", "2", "--timeout", "1")["posts"])
        self.assertNotIn("internal", str(self.cli("read", "--sector", "*", "--no-advance")["posts"]))
        self.cli("remove", "ant")
        self.cli("post", "[done] complete")
        self.assertTrue(self.cli("status")["done"])

    def test_bad_request_and_failed_handoffs(self):
        self.assertFalse(self.cli("plan", "--data", "{", code=1)["ok"])
        self.assertFalse(self.cli("remove", "coordinator", code=1)["ok"])
        self.cli("add", "ant", "Check", "--backend", "script", "--wait")
        for cmd in (("post", "@ant [script:error=blocked]"),
                    ("direct-message", "ant", "[script:error=blocked]")):
            self.assertIn("blocked", self.cli(*cmd, "--wait", code=1)["error"])

    def test_old_board_is_ignored(self):
        old = self.root / ".colonize"
        old.mkdir()
        (old / "colony.json").write_text("untouched")
        self.assertEqual(self.cli("status")["title"], "Swarm It!")
        self.assertTrue((self.root / ".swarm-it" / "swarm.json").is_file())
        self.assertEqual(list(old.iterdir()), [old / "colony.json"])
        self.assertEqual((old / "colony.json").read_text(), "untouched")

    def test_only_current_roles_and_tags_are_interpreted(self):
        for role in ("soldier", "radar"):
            self.assertFalse(self.cli("add", "bee", "Task", "--role", role, "--backend", "script",
                                      "--no-auto-start", code=1)["ok"])
        self.cli("add", "general", "Task", "--backend", "script", "--no-auto-start")
        post = self.cli("post", "@general [stalled] paused")["post"]
        self.assertEqual(post["mentions"], ["general"])
        self.assertFalse(post["is_stall"])
        self.assertFalse(self.cli("post", "`[done]`")["post"]["is_done"])
        self.assertFalse(self.cli("post", "[captured] end")["post"]["is_done"])
        self.assertFalse(self.cli("status")["done"])
