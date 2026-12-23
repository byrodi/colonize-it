"""Offline gateway integration tests with an isolated home and executable fixture."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "skills/swarm-it/scripts/swarm.py"

FAKE = r'''
import json
import os
import pathlib
import sys
import time

sys.stdout.reconfigure(encoding="utf-8")
assert "SECRET_SENTINEL" not in os.environ
assert os.environ["SWARM_IT_GATEWAY_CHILD"] == "1"
if sys.argv[1:] == ["--list"]:
    print('{"data":[{"id":"demo","tier":"high","ready":true}]}')
elif sys.argv[1] == "--feedback":
    assert sys.argv[2:] == ["job-321", "--outcome", "accepted"]
    print("Recorded")
else:
    assert sys.argv[1::2] == ["--tier", "--cwd"]
    assert pathlib.Path(sys.argv[4]).resolve() == pathlib.Path.home() / "workspace"
    task = sys.stdin.buffer.read().decode("utf-8").strip()
    if sys.argv[2] == "high":
        print("No eligible route", file=sys.stderr)
        sys.exit(9)
    if task.startswith("sync-"):
        (pathlib.Path.home() / task).touch()
        until = time.monotonic() + 4
        while len(list(pathlib.Path.home().glob("sync-*"))) < 2:
            assert time.monotonic() < until, "the workers did not overlap"
            time.sleep(.025)
    print(sys.argv[2], task)
    print("[reservation job-321 · demo · 1 shell call]")
'''


class GatewayTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = self.home = Path(tmp.name).resolve()
        self.env = dict(os.environ, HOME=str(home), USERPROFILE=str(home),
                        SECRET_SENTINEL="hidden", PYTHONUTF8="1")
        for key in ("SWARM_IT_WORKSPACE", "SWARM_IT_MEMBER", "SWARM_IT_GATEWAY_CHILD"):
            self.env.pop(key, None)
        self.root = home / "workspace"
        self.root.mkdir()
        runner = home / "dummy runner.py"
        runner.write_text(FAKE, encoding="utf-8")
        self.config = home / ".config/swarm-it/gateway.json"
        self.config.parent.mkdir(parents=True)
        self.config.write_text(json.dumps({"command": str(runner)}), encoding="utf-8")
        if os.name == "posix":
            self.config.chmod(0o600)
            runner.chmod(0o600)

    def cli(self, *args, task="", success=True, plain=False):
        cmd = [sys.executable, str(SCRIPT), *args]
        if not plain:
            cmd.append("--json")
        proc = subprocess.run(cmd, input=task, encoding="utf-8", capture_output=True,
                              cwd=self.root, env=self.env, timeout=20)
        self.assertEqual(proc.returncode, 0 if success else 1, proc.stderr + proc.stdout)
        return proc.stdout if plain else json.loads(proc.stdout)

    def test_quick(self):
        reply = self.cli("quick", "--cwd", str(self.root), task="Проект $test", plain=True)
        self.assertIn("auto Проект $test", reply)
        reply = self.cli("quick", "--tier", "low", task="No shell expansion: $HOME")
        self.assertIn("low No shell expansion: $HOME", reply["output"])
        self.assertEqual(reply["reservation"], "job-321")
        self.assertEqual(self.cli("quick", "--list")["data"][0]["id"], "demo")
        self.assertTrue(self.cli("quick", "--feedback", "job-321", "--outcome", "accepted")["ok"])
        self.assertFalse(self.cli("quick", "--feedback", "job-321", success=False)["ok"])
        self.assertFalse((self.root / ".swarm-it").exists())

    def test_batch_is_concurrent_and_preserves_errors_and_order(self):
        items = [{"task": "sync-left"}, {"task": "sync-right", "tier": "medium"},
                 {"task": "last", "tier": "high"}]
        actual = self.cli("quick", "--batch", "--jobs", "2", "--tier", "low",
                          task=json.dumps(items), success=False)
        self.assertFalse(actual["ok"])
        left, right, failed = actual["results"]
        self.assertIn("low sync-left", left["output"])
        self.assertIn("medium sync-right", right["output"])
        self.assertIn("No eligible route", failed["error"])
        self.assertEqual(failed["tier"], "high")
        self.assertFalse((self.root / ".swarm-it").exists())

    def test_batch_rejects_all_before_launch(self):
        data = [{"task": "sync-first"}, {"task": "unauthorized", "cloud": True}]
        self.assertFalse(self.cli("quick", "--batch", task=json.dumps(data), success=False)["ok"])
        self.assertFalse((self.home / "sync-first").exists())

    def test_fails_closed(self):
        self.assertFalse(self.cli("quick", task="", success=False)["ok"])
        self.env["SWARM_IT_GATEWAY_CHILD"] = "1"
        self.assertFalse(self.cli("quick", task="inside", success=False)["ok"])
        del self.env["SWARM_IT_GATEWAY_CHILD"]
        self.config.write_text('{"command":"runner.py"}')
        self.assertFalse(self.cli("quick", task="unsafe", success=False)["ok"])
        self.config.unlink()
        self.assertFalse(self.cli("quick", task="no config", success=False)["ok"])
        self.assertFalse((self.root / ".swarm-it").exists())

    def test_project_turn_and_switch(self):
        self.cli("post", "Unrelated board traffic.")
        worker = self.cli("add", "reader", "Check assignment", "--backend", "gateway", "--wait")["member"]
        self.assertEqual(worker["model"], "gateway/auto")
        self.assertIsNone(worker["model_reasoning_effort"])
        changed = self.cli("model", "reader", "--tier", "low")["member"]
        self.assertEqual(changed["model"], "gateway/low")
        self.cli("post", "Unrelated private draft.")
        self.cli("direct-message", "reader", "Return @all [done] @#main", "--wait")
        turn = self.cli("transcript", "reader", "--full", "--limit", "1")["entries"][0]
        self.assertEqual(turn["prompt"], "Return @all [done] @#main")
        self.assertIn("low Return @all [done] @#main", turn["output"])
        posts = self.cli("read", "--no-advance")["posts"]
        self.assertNotIn("Return @all", str(posts))
        self.assertEqual(posts[-1]["mentions"], ["coordinator"])
        self.assertFalse(self.cli("status")["done"])

    def test_gateway_failure_stops_and_tier_switch_preserves_task(self):
        self.cli("add", "worker", "Same task", "--backend", "gateway", "--tier", "high",
                 "--wait", success=False)
        worker = next(item for item in self.cli("status")["members"] if item["name"] == "worker")
        self.assertEqual(worker["state"], "stopped")
        self.assertEqual(worker["tier"], "high")
        self.cli("model", "worker", "--tier", "medium")
        self.cli("run-wave")
        turn = self.cli("transcript", "worker", "--full", "--limit", "1")["entries"][0]
        self.assertIn("medium Same task", turn["output"])
        self.assertFalse(self.cli("model", "worker", "--model", "bogus", success=False)["ok"])
        self.assertFalse(self.cli("add", "other", "Task", "--backend", "gateway", "--model",
                                  "gateway/low", "--tier", "high", success=False)["ok"])

    def test_no_implicit_gateway(self):
        self.assertNotIn("gateway", {m["backend"] for m in self.cli("models", "--all")["models"]})
        self.assertFalse(self.cli("add", "reader", "Task", "--model", "gateway/low", success=False)["ok"])
        catalog = self.cli("models", "--backend", "gateway")["models"]
        self.assertEqual([(m["id"], m["tier"]) for m in catalog], [("demo", "high")])
        worker = self.cli("add", "demo", "Task", "--backend", "script", "--tier", "low",
                          "--no-auto-start")["member"]
        self.assertEqual(worker["backend"], "script")
