from __future__ import annotations

import os
import shutil
import stat
import subprocess
import sys
import tempfile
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


def _init_scratch_repo(repo_dir: Path) -> None:
    repo_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init"], cwd=repo_dir, check=True, capture_output=True, text=True)
    (repo_dir / ".gitignore").write_text(".swarm-it/\n__pycache__/\n*.pyc\n", encoding="utf-8")
    (repo_dir / "README.md").write_text("# Codex Swarm E2E Scratch Project\n", encoding="utf-8")
    (repo_dir / "math_ops.py").write_text(
        '"""Math utilities."""\n\n\ndef fib(n: int) -> int:\n    return 0\n',
        encoding="utf-8",
    )
    (repo_dir / "text_ops.py").write_text(
        '"""Text utilities."""\n\n\ndef slugify(text: str) -> str:\n    return ""\n',
        encoding="utf-8",
    )
    subprocess.run(
        ["git", "add", ".gitignore", "README.md", "math_ops.py", "text_ops.py"],
        cwd=repo_dir,
        check=True,
        capture_output=True,
    )
    subprocess.run(["git", "commit", "-m", "Initial project scaffold"], cwd=repo_dir, check=True, capture_output=True)


@unittest.skipUnless(os.getenv("SWARM_IT_E2E") == "1", "Opt-in live CLI")
class TestCodexCLIEndToEnd(unittest.TestCase):
    def setUp(self) -> None:
        keep_dir = os.environ.get("SWARM_IT_E2E_KEEP_DIR", "").strip()
        if keep_dir:
            self.keep = True
            self.tmp_root = Path(keep_dir)
            if self.tmp_root.exists():
                raise FileExistsError(self.tmp_root)
            self.workspace = self.tmp_root
        else:
            self.keep = False
            self.tmp_root = Path(tempfile.mkdtemp(prefix="swarm_codex_e2e_"))
            self.workspace = self.tmp_root / "repo"

        _init_scratch_repo(self.workspace)
        self.engine = None

    def tearDown(self) -> None:
        if self.engine is not None:
            for method_name in ("close", "shutdown", "stop_stall_monitor", "stop"):
                fn = getattr(self.engine, method_name, None)
                if callable(fn):
                    try:
                        fn()
                    except Exception:
                        pass
        if not self.keep:
            time.sleep(0.1)
            _rmtree_force(self.tmp_root)

    def test_02_real_codex_workers_in_worktrees_and_codex_inspector(self) -> None:
        from swarm_core.engine import SwarmEngine

        self.engine = SwarmEngine(str(self.workspace), port=8765, auto_dispatch=True)
        eng = self.engine

        eng.swarm("title", caller="foreman", title="Codex Live Worktree Swarm E2E")
        eng.swarm("sector", op="create", sector="implementation", topic="Parallel worktree implementation")
        eng.swarm("sector", op="create", sector="verification", topic="Diff and unit verification")
        eng.swarm(
            "plan",
            goal={
                "title": "Parallel Python Utilities via Real Codex Worktrees",
                "line": "Two Codex workers edit isolated git worktrees in parallel; Codex inspector checks diffs and tests.",
            },
            tasks={
                "math-worker": "Implement fib(n) and clamp(val, lo, hi) in math_ops.py",
                "text-worker": "Implement slugify(text) in text_ops.py",
                "inspector": "Inspect both git worktrees, execute tests, report @foreman [done]",
            },
            sectors=[
                {
                    "id": "impl",
                    "title": "Worktree Authors",
                    "goal": "Implement and verify isolated modules",
                    "tasks": ["math-worker", "text-worker"],
                },
                {
                    "id": "verify",
                    "title": "Independent Verification",
                    "goal": "Verify worktree diffs and runtime behavior",
                    "tasks": ["inspector"],
                },
            ],
        )

        # Register Codex @inspector standby on the comms for @inspector mentions
        inspector_brief = (
            f"You are @inspector for workspace `{self.workspace}`. "
            f"Read the comms first. Wait until BOTH `@math-worker` and `@text-worker` have posted `[done]`. "
            f"If only one of them has posted `[done]` so far, post a brief status note WITHOUT `@foreman` and WITHOUT `[done]` "
            f"saying which worker is still pending, then finish your turn so the next `@inspector` mention wakes you. "
            f"Once BOTH `@math-worker` and `@text-worker` have posted `[done]`, inspect both worktrees at "
            f"`{self.workspace / '.swarm-it' / 'worktrees' / 'math-worker' / 'math_ops.py'}` and "
            f"`{self.workspace / '.swarm-it' / 'worktrees' / 'text-worker' / 'text_ops.py'}`, "
            f"run `{sys.executable}` to verify `fib(10) == 55`, `clamp(15, 0, 10) == 10`, and "
            f"`slugify('Hello, Swarm World!') == 'hello-swarm-world'`, check `git status`/`git log -n 1` in both worktrees, "
            f"and post `@foreman [done] Verified math-worker and text-worker worktrees and unit tests` to the comms."
        )
        eng.swarm(
            "add",
            name="inspector",
            role="inspector",
            backend="codex",
            workspace="inherit",
            sectors=["verification", "implementation"],
            brief=inspector_brief,
            auto_start=False,
        )

        # Spawn two real Codex workers concurrently in isolated workspace="worktree" git worktrees
        math_brief = (
            "You own ONLY `math_ops.py` in your assigned git worktree. Do NOT touch any other file. "
            "Implement `fib(n: int) -> int` (returning 0 for n <= 0, 1 for n == 1, and nth Fibonacci for n >= 2) "
            "and `clamp(val: int, lo: int, hi: int) -> int` (clamping val to [lo, hi]). "
            f"Verify with `{sys.executable} -c \"import math_ops; assert math_ops.fib(10) == 55 and math_ops.clamp(15, 0, 10) == 10\"`, "
            "leave the changes unstaged for the test runner to commit, "
            "then post `@inspector [done] math_ops.py implemented and tested` on the swarm comms."
        )
        text_brief = (
            "You own ONLY `text_ops.py` in your assigned git worktree. Do NOT touch any other file. "
            "Implement `slugify(text: str) -> str` (lowercase ASCII/alphanumeric words separated by single hyphens, stripping punctuation and leading/trailing hyphens). "
            f"Verify with `{sys.executable} -c \"import text_ops; assert text_ops.slugify('Hello, Swarm World!') == 'hello-swarm-world'\"`, "
            "leave the changes unstaged for the test runner to commit, "
            "then post `@inspector [done] text_ops.py implemented and tested` on the swarm comms."
        )

        eng.swarm(
            "add",
            name="math-worker",
            backend="codex",
            workspace="worktree",
            sectors=["implementation"],
            brief=math_brief,
            auto_start=True,
        )
        eng.swarm(
            "add",
            name="text-worker",
            backend="codex",
            workspace="worktree",
            sectors=["implementation"],
            brief=text_brief,
            auto_start=True,
        )

        # Wait up to 240s for both Codex workers and Codex inspector to complete and post @foreman [done]
        deadline = time.time() + 240.0
        inspector_done_post = None
        nudged_inspector = False
        while time.time() < deadline:
            comms = eng.read_comms(since=0, sector="*", viewer="foreman", advance_cursor=False)
            posts = comms.get("posts", comms.get("messages", []))
            status = eng.swarm("status")
            members = {m["name"]: m for m in status["members"]}

            for p in posts:
                if p.get("sender") == "inspector" and p.get("is_done") and "foreman" in p["mentions"]:
                    inspector_done_post = p
                    break
            if inspector_done_post is not None and all(
                members[n]["state"] == "standby" for n in ("math-worker", "text-worker", "inspector")
            ):
                break

            # Fail fast if a member encountered an unrecoverable error
            for n in ("math-worker", "text-worker", "inspector"):
                err = members[n].get("error")
                if err and members[n]["state"] == "standby":
                    self.fail(f"Codex member {n} failed with error: {err}")

            # Safety check: if both workers finished and are standby, and inspector is also standby without having posted [done]
            math_done = any(p.get("sender") == "math-worker" and "[done]" in p.get("text", "") for p in posts)
            text_done = any(p.get("sender") == "text-worker" and "[done]" in p.get("text", "") for p in posts)
            if (
                math_done
                and text_done
                and not nudged_inspector
                and all(members[n]["state"] == "standby" for n in ("math-worker", "text-worker", "inspector"))
                and inspector_done_post is None
            ):
                nudged_inspector = True
                eng.post_message(
                    "@inspector Both implementation reports are ready; please complete verification and report @foreman [done].",
                    sender="foreman",
                    sector="verification",
                )

            time.sleep(1.5)

        comms_final = eng.read_comms(since=0, sector="*", viewer="foreman", advance_cursor=False)
        posts_final = comms_final.get("posts", comms_final.get("messages", []))
        status_final = eng.swarm("status")
        members_final = {m["name"]: m for m in status_final["members"]}

        self.assertIsNotNone(
            inspector_done_post,
            f"Timed out waiting for Codex @inspector [done]. Posts: {posts_final}\nMembers: {members_final}",
        )

        # 1. Confirm real Codex session IDs on all 3 Codex agents
        for name in ("math-worker", "text-worker", "inspector"):
            sid = members_final[name].get("session_id")
            self.assertTrue(sid and len(str(sid)) >= 8, f"Expected real Codex session_id for {name}, got {sid!r}")

        # 2. Confirm worktree commits/diffs and functional Python code
        math_wt = Path(members_final["math-worker"]["workspace_path"])
        text_wt = Path(members_final["text-worker"]["workspace_path"])
        self.assertTrue((math_wt / "math_ops.py").is_file())
        self.assertTrue((text_wt / "text_ops.py").is_file())

        # Main workspace untouched while worktrees contain the changes
        self.assertIn("return 0", (self.workspace / "math_ops.py").read_text(encoding="utf-8"))

        chk_math = subprocess.run(
            [sys.executable, "-c", "import math_ops; assert math_ops.fib(10) == 55 and math_ops.clamp(15, 0, 10) == 10"],
            cwd=math_wt,
            capture_output=True,
            text=True,
        )
        self.assertEqual(chk_math.returncode, 0, f"math_ops check failed: {chk_math.stderr}")

        chk_text = subprocess.run(
            [sys.executable, "-c", "import text_ops; assert text_ops.slugify('Hello, Swarm World!') == 'hello-swarm-world'"],
            cwd=text_wt,
            capture_output=True,
            text=True,
        )
        self.assertEqual(chk_text.returncode, 0, f"text_ops check failed: {chk_text.stderr}")

        # Workers have workspace-write access. Only the test runner can
        # update Git metadata in the parent repository.
        for wt, filename, message in ((math_wt, "math_ops.py", "Implement fib and clamp"),
                                      (text_wt, "text_ops.py", "Implement slugify")):
            changes = subprocess.check_output(["git", "diff", "--name-only", "HEAD"], cwd=wt, text=True)
            self.assertEqual(changes.splitlines(), [filename])
            subprocess.run(["git", "commit", "-m", message, "--", filename],
                           cwd=wt, check=True, capture_output=True)
            diff_res = subprocess.run(
                ["git", "log", "--oneline", "-n", "2"],
                cwd=wt,
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertGreaterEqual(len(diff_res.stdout.strip().splitlines()), 2, f"Expected new commit in {wt}")

        # 3. Confirm comms #seq posts from math-worker, text-worker, and inspector
        senders_with_done = {
            p.get("sender")
            for p in posts_final
            if p.get("is_done") or "[done]" in p.get("text", "")
        }
        self.assertTrue(
            {"math-worker", "text-worker", "inspector"}.issubset(senders_with_done),
            f"Expected [done] posts from math-worker, text-worker, inspector; got {senders_with_done}",
        )

        # 4. Confirm transcript.jsonl and transcript_full.jsonl populated for all 3 Codex members
        for name in ("math-worker", "text-worker", "inspector"):
            t_compact = eng.get_transcript(name, full=False)
            t_full = eng.get_transcript(name, full=True)
            self.assertGreaterEqual(len(t_compact), 1, f"Empty compact transcript for {name}")
            self.assertGreaterEqual(len(t_full), 1, f"Empty full transcript for {name}")
            log_dir = self.workspace / ".swarm-it" / "logs" / name
            self.assertTrue((log_dir / "transcript.jsonl").is_file())
            self.assertTrue((log_dir / "transcript_full.jsonl").is_file())

        # A fresh exec and a resumed exec must both be able to write to the Board.
        original_session = members_final["math-worker"]["session_id"]
        request = eng.post_message(
            "@math-worker Follow-up: check fib(12) in Python. Leave files unchanged. "
            "Post the numerical result to @foreman with [done].", sender="foreman",
        )
        self.assertTrue(eng.dispatcher.wait_for_idle(120))
        turns = eng.get_transcript("math-worker", full=True)
        self.assertTrue(turns[-1]["is_resume"])
        self.assertTrue(turns[-1]["ok"], turns[-1]["error"])
        self.assertEqual(turns[-1]["session_id"], original_session)
        self.assertTrue(any(p["sender"] == "math-worker" and "144" in p["text"]
                            and "foreman" in p["mentions"] and p["is_done"]
                            for p in eng.read_comms(since=request["post"]["seq"], sector="*")["posts"]))


if __name__ == "__main__":
    unittest.main()
