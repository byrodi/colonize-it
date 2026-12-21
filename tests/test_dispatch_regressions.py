"""Regression cases for CLI handoffs, failed turns and adapter boundaries."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/swarm-it/scripts"
sys.path.insert(0, str(SCRIPTS))
from adapters import AgyGeminiAdapter, ClaudeAdapter, CodexAdapter
from swarm_core.engine import SwarmEngine
from swarm_core.dispatcher import SwarmDispatcher


class DispatchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="QA board ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def cli(self, *args, expected=0):
        proc = subprocess.run([sys.executable, "-B", str(SCRIPTS / "swarm.py"),
                               "--workspace", str(self.root), *args, "--json"],
                              capture_output=True, encoding="utf-8", timeout=15,
                              env=dict(os.environ, SWARM_IT_MEMBER="coordinator", PYTHONUTF8="1"))
        self.assertEqual(proc.returncode, expected, proc.stdout + proc.stderr)
        result = json.loads(proc.stdout)
        self.assertEqual(result["ok"], expected == 0)
        return result

    def test_wait_drains_external_handoff_without_replaying_other_briefs(self):
        self.cli("add", "reviewer", "--backend", "script", "--no-auto-start",
                 "--brief", "[script:post <<< @coordinator reviewed >>>]")
        self.cli("add", "author", "--backend", "script", "--wait",
                 "--brief", "[script:post <<< @reviewer report >>>]")
        with SwarmEngine(self.root, auto_dispatch=False) as eng:
            posts = eng.store.read_all_posts()
            self.assertEqual([(p["sender"], p["text"]) for p in posts[2:]],
                             [("author", "@reviewer report"), ("reviewer", "@coordinator reviewed")])
            self.assertEqual(len(eng.get_transcript("reviewer")), 1)

    def test_worker_posts_to_custom_board_only(self):
        with SwarmEngine(self.root, state_dir=self.root/".custom-board") as eng:
            eng.swarm("add", name="ant", backend="script",
                         brief="[script:post <<< @coordinator ready >>>]")
            self.assertTrue(eng.dispatcher.wait_for_idle(5))
            self.assertEqual(eng.store.read_all_posts()[-1]["sender"], "ant")
            self.assertFalse((self.root/".swarm-it").exists())

    def test_cli_errors_and_timeouts_are_not_success(self):
        failure = self.cli("add", "ant", "--backend", "script", "--wait",
                           "--brief", "[script:error=offline]", expected=1)
        self.assertIn("offline", failure["error"])
        self.cli("add", "bee", "--backend", "script", "--no-auto-start",
                 "--brief", "[script:error=bad input]")
        self.assertIn("bee", self.cli("run-wave", "--member", "bee", expected=1)["errors"])
        timeout = self.cli("add", "fly", "--backend", "script", "--wait", "--timeout", "0.01",
                           "--brief", "[script:sleep=0.2]", expected=1)
        self.assertIn("timed out", timeout["error"])

    def test_stopped_member_resumes_on_new_assignment(self):
        calls = []

        def handler(req):
            calls.append(req["prompt"])
            return dict(ok=len(calls) > 1, session_id=None)

        with SwarmEngine(self.root) as eng:
            eng.register_callable("ant", handler)
            eng.swarm("add", name="ant", backend="callable", brief="Start")
            self.assertTrue(eng.dispatcher.wait_for_idle(5))
            self.assertEqual(eng.swarm("status")["members"][-1]["state"], "stopped")
            eng.post_message("Unrelated")
            self.assertEqual(len(calls), 1)
            eng.post_message("@ant Try again")
            self.assertTrue(eng.dispatcher.wait_for_idle(5))
            member = eng.swarm("status")["members"][-1]
            self.assertEqual(member["state"], "waiting")
            self.assertFalse(member["error"])
            self.assertEqual(len(calls), 2)

    def test_switch_without_session_retries_original_input_once(self):
        prompts = []
        def handler(req):
            prompts.append(req["prompt"])
            return dict(ok=len(prompts) > 1, session_id=None)
        with SwarmEngine(self.root) as eng:
            eng.register_callable("ant", handler)
            eng.swarm("add", name="ant", backend="callable", brief="Test unicode Ё")
            self.assertTrue(eng.dispatcher.wait_for_idle(5))
            eng.swarm("model", name="ant", model="replacement")
            self.assertTrue(eng.dispatcher.wait_for_idle(5))
            self.assertEqual(len(prompts), 2)
            self.assertIn("Test unicode Ё", prompts[1])

    def test_shutdown_drains_claimed_queue(self):
        gate = threading.Event()
        with SwarmEngine(self.root) as eng:
            eng.dispatcher.close()
            eng.dispatcher = SwarmDispatcher(eng, max_workers=1)
            eng.register_callable("callable", lambda req: gate.wait(5))
            for name in ("ant", "bee"):
                eng.swarm("add", name=name, backend="callable", brief="Wait")
            eng.close()
            gate.set()
            self.assertTrue(eng.dispatcher.wait_for_idle(5))
            self.assertEqual(len(eng.get_transcript("bee")), 1)
            self.assertTrue(all(m["state"] == "waiting" for m in eng.swarm("status")["members"]))

    def test_codex_feature_warning_does_not_fail_successful_turn(self):
        warning = "Under-development features enabled: prefer_mxc. Under-development features are incomplete."
        req = dict(workspace_path=str(self.root), member={"name": "ant"})
        with patch("adapters.codex_adapter.find_codex_launcher", return_value=["codex"]), patch("subprocess.run") as run:
            for event in (dict(type="error", message=warning),
                          dict(type="item.completed", item=dict(type="error", message=warning))):
                for code, extra, ok in (
                    (0, dict(type="turn.completed"), True),
                    (1, dict(type="turn.completed"), False),
                    (0, dict(type="turn.failed", message=warning), False),
                    (0, dict(type="error", message="workspace unavailable"), False),
                ):
                    with self.subTest(event=event, code=code, extra=extra):
                        stdout = json.dumps(event) + "\n" + json.dumps(extra)
                        run.return_value = subprocess.CompletedProcess([], code, stdout, "")
                        result = CodexAdapter().run_turn(req)
                        self.assertEqual(result["ok"], ok, result)
                        self.assertIn(event, result["events"])

    def test_adapters_distinguish_output_from_quota_errors(self):
        for adapter, module, launcher, prefix in (
            (CodexAdapter(), "codex_adapter", "find_codex_launcher", ["codex"]),
            (ClaudeAdapter(), "claude_adapter", "find_claude_launcher", ["claude"]),
            (AgyGeminiAdapter(), "agy_gemini_adapter", "find_agy_or_gemini_launcher", ("agy", ["agy"])),
        ):
            with self.subTest(module=module), patch(f"adapters.{module}.{launcher}", return_value=prefix), \
                    patch("subprocess.run") as run:
                req = dict(workspace_path=str(self.root), member={"name": "ant"})
                run.return_value = subprocess.CompletedProcess([], 0, '{"response":"rate limit tests passed"}', "")
                with patch("os.environ", dict(os.environ, CODEX_WINDOWS_REGISTERED_CORE="parent")):
                    result = adapter.run_turn(req)
                self.assertTrue(result["ok"], result)
                if module == "codex_adapter":
                    self.assertNotIn("CODEX_WINDOWS_REGISTERED_CORE", run.call_args.kwargs["env"])
                run.return_value = subprocess.CompletedProcess([], 1, "", "HTTP 429")
                self.assertTrue(adapter.run_turn(req)["quota_exhausted"])
                run.reset_mock()
                self.assertFalse(adapter.run_turn(dict(req, workspace_path=str(self.root/"missing")))["ok"])
                run.assert_not_called()

    def test_cli_resume_arguments_and_agy_response(self):
        sid = "da21a244-584d-433f-bc48-e28edfa87211"
        req = dict(is_resume=True, session_id=sid, workspace_path=str(self.root))
        cmd, _ = CodexAdapter().build_command(req, launcher=["codex"])
        self.assertLess(cmd.index("--sandbox"), cmd.index("resume"))
        self.assertIn("workspace-write", cmd)
        with patch("adapters.agy_gemini_adapter.find_agy_or_gemini_launcher", return_value=("agy", ["agy"])), \
                patch("subprocess.run") as run:
            run.return_value = subprocess.CompletedProcess([], 0, json.dumps(
                dict(conversation_id=sid, status="SUCCESS", response="done")), "")
            result = AgyGeminiAdapter().run_turn(req)
            self.assertEqual((result["session_id"], result["output"]), (sid, "done"))
            argv = run.call_args.args[0]
            self.assertEqual(argv[argv.index("--output-format")+1], "json")
            self.assertEqual(argv[argv.index("--resume")+1], sid)
            for error in ("Eligibility check failed", {"code": "UNAVAILABLE"}):
                run.return_value = subprocess.CompletedProcess([], 0, json.dumps(
                    dict(status="ERROR", error=error)), "")
                result = AgyGeminiAdapter().run_turn(req)
                self.assertFalse(result["ok"])
                self.assertTrue(result["error"])
                self.assertFalse(result["quota_exhausted"])

    def test_codex_sandbox_is_scoped_to_named_workers_and_process(self):
        with SwarmEngine(self.root, auto_dispatch=False, codex_full_access_for=("audit",)) as eng, patch.object(
            CodexAdapter, "run_turn", return_value=dict(ok=True, output="Test", events=[])
        ) as run:
            for name in ("audit", "audit2"):
                eng.swarm("add", name=name, backend="codex", brief="Test")
                eng.run_wave(name)
                req = run.call_args.args[0]
                self.assertEqual(req["codex_full_access"], name == "audit")
                for resume in (False, True):
                    cmd, _ = CodexAdapter().build_command(dict(
                        req, is_resume=resume, session_id="da21a244-584d-433f-bc48-e28edfa87211"
                    ), launcher=["codex"])
                    self.assertEqual(cmd[cmd.index("--sandbox")+1],
                                     "danger-full-access" if name == "audit" else "workspace-write")
                    self.assertEqual("--add-dir" in cmd, name != "audit")
                    self.assertEqual("features.prefer_mxc=true" in cmd, os.name == "nt" and name != "audit")
                    if resume:
                        self.assertLess(cmd.index("--sandbox"), cmd.index("resume"))
        with SwarmEngine(self.root, auto_dispatch=False) as eng:
            self.assertFalse(eng.codex_full_access_for)

    def test_failed_script_post_is_visible(self):
        with SwarmEngine(self.root, auto_dispatch=False) as eng:
            eng.swarm("add", name="ant", backend="script",
                         brief="[script:post sector=unknown <<< @coordinator ready >>>]")
            result = eng.run_wave("ant")
            self.assertFalse(result["ok"])
            self.assertIn("unknown", result["errors"]["ant"])

    def test_live_cli_exit_without_report_is_not_success(self):
        events = [dict(type=kind, item={"type": "command_execution"})
                  for kind in ("item.started", "item.completed")]
        with SwarmEngine(self.root) as eng, patch.object(
            CodexAdapter, "run_turn", return_value=dict(ok=True, output="Blocked", events=events)
        ):
            eng.swarm("add", name="ant", backend="codex", brief="Test")
            self.assertTrue(eng.dispatcher.wait_for_idle(5))
            entry = eng.get_transcript("ant")[-1]
            self.assertEqual(entry["tool_calls_count"], 1)
            self.assertFalse(entry["ok"])
            self.assertIn("Board report", entry["error"])

    def test_missing_worktree_never_writes_in_parent(self):
        with SwarmEngine(self.root, auto_dispatch=False) as eng:
            member = eng.swarm("add", name="ant", backend="script", workspace="worktree",
                                  brief="[script:write test.txt <<< wrong >>>]")["member"]
            path = Path(member["workspace_path"])
            path.rename(self.root/"saved")
            result = eng.run_wave("ant")
            self.assertFalse(result["ok"])
            self.assertFalse((self.root/"test.txt").exists())
            self.assertFalse(path.exists())
