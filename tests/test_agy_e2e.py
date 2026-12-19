"""Real Antigravity CLI, never substitute Gemini or REST in this check."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/colonize-it/scripts"))
from adapters.agy_gemini_adapter import find_agy_or_gemini_launcher
from colonize_core.engine import ColonizeEngine


@unittest.skipUnless(os.getenv("COLONIZE_AGY_E2E") == "1", "Opt-in live Antigravity CLI")
class AntigravityCampaign(unittest.TestCase):
    def test_create_and_resume(self):
        launcher = find_agy_or_gemini_launcher("agy")
        self.assertTrue(launcher and launcher[0] == "agy", "Install agy or set COLONIZE_AGY_BIN")
        with tempfile.TemporaryDirectory() as root, ColonizeEngine(root) as eng:
            eng.colonize("add", name="formatter", backend="agy", brief=(
                "Create duration.py only. Implement format_seconds(n) for nonnegative integers "
                "returning minutes and two-digit seconds like 2:05. Test it. Report to @general."
            ))
            self.assertTrue(eng.dispatcher.wait_for_idle(180))
            turn = eng.get_transcript("formatter", full=True)[-1]
            self.assertTrue(turn["ok"], turn["error"])
            self.assertTrue(turn["session_id"])
            subprocess.run([sys.executable, "-B", "-c",
                            "from duration import format_seconds as f; "
                            "assert [f(i) for i in (0,59,125,3600)] == ['0:00','0:59','2:05','60:00']"],
                           cwd=root, check=True, timeout=15)
            post = eng.post_message("@formatter Verify format_seconds(723). Report its result to @general.")
            self.assertTrue(eng.dispatcher.wait_for_idle(180))
            last = eng.get_transcript("formatter", full=True)[-1]
            self.assertTrue(last["ok"], last["error"])
            self.assertTrue(last["is_resume"])
            self.assertEqual(last["session_id"], turn["session_id"])
            self.assertTrue(any("12:03" in p["text"] and p["sender"] == "formatter"
                                for p in eng.read_comms(since=post["post"]["seq"], sector="*")["posts"]))
