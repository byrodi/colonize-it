"""Exercise the same CLI entry point in-process for lifecycle and error paths."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/colonize-it/scripts"))
from colonize_core.cli import main


class CampaignCLI(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def cli(self, *args, code=0):
        with redirect_stdout(io.StringIO()) as out:
            actual = main(["--workspace", str(self.root), *args, "--json"])
        self.assertEqual(actual, code, out.getvalue())
        return json.loads(out.getvalue())

    def test_complete_campaign(self):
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
        self.cli("post", "--sender", "ant", "--text", "@general [captured] ready")
        self.assertTrue(self.cli("wait", "--viewer", "general", "--since", "2", "--timeout", "1")["posts"])
        self.assertNotIn("internal", str(self.cli("read", "--sector", "*", "--no-advance")["posts"]))
        self.cli("kill", "ant")
        self.cli("post", "[captured] complete")
        self.assertTrue(self.cli("status")["captured"])

    def test_bad_request_and_failed_handoffs(self):
        self.assertFalse(self.cli("plan", "--data", "{", code=1)["ok"])
        self.assertFalse(self.cli("kill", "general", code=1)["ok"])
        self.cli("add", "ant", "Check", "--backend", "script", "--wait")
        for cmd in (("post", "@ant [script:error=blocked]"),
                    ("direct-message", "ant", "[script:error=blocked]")):
            self.assertIn("blocked", self.cli(*cmd, "--wait", code=1)["error"])
