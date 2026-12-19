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

REPO_ROOT = Path(__file__).resolve().parents[1] / "skills/colonize-it/scripts"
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
    (repo_dir / ".gitignore").write_text(".colonize/\n__pycache__/\n*.pyc\n", encoding="utf-8")
    (repo_dir / "README.md").write_text("# Codex Colonize E2E Scratch Project\n", encoding="utf-8")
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


@unittest.skipUnless(os.getenv("COLONIZE_E2E") == "1", "Opt-in live CLI")
class TestCodexCLIEndToEnd(unittest.TestCase):
    def setUp(self) -> None:
        keep_dir = os.environ.get("COLONIZE_E2E_KEEP_DIR", "").strip()
        if keep_dir:
            self.keep = True
            self.tmp_root = Path(keep_dir)
            if self.tmp_root.exists():
                raise FileExistsError(self.tmp_root)
            self.workspace = self.tmp_root
        else:
            self.keep = False
            self.tmp_root = Path(tempfile.mkdtemp(prefix="colonize_codex_e2e_"))
            self.workspace = self.tmp_root / "repo"

        _init_scratch_repo(self.workspace)
        self.engine = None

    def tearDown(self) -> None:
        if self.engine is not None:
            for method_name in ("close", "shutdown", "stop_stall_radar", "stop"):
                fn = getattr(self.engine, method_name, None)
                if callable(fn):
                    try:
                        fn()
                    except Exception:
                        pass
        if not self.keep:
            time.sleep(0.1)
            _rmtree_force(self.tmp_root)

    def test_02_real_codex_soldiers_in_worktrees_and_codex_inspector(self) -> None:
        from colonize_core.engine import ColonizeEngine

        self.engine = ColonizeEngine(str(self.workspace), port=8765, auto_dispatch=True)
        eng = self.engine

        eng.colonize("title", caller="general", title="Codex Live Worktree Colonize E2E")
        eng.colonize("sector", op="create", sector="implementation", topic="Parallel worktree implementation")
        eng.colonize("sector", op="create", sector="verification", topic="Diff and unit verification")
        eng.colonize(
            "plan",
            goal={
                "title": "Parallel Python Utilities via Real Codex Worktrees",
                "line": "Two Codex soldiers edit isolated git worktrees in parallel; Codex inspector checks diffs and tests.",
            },
            tasks={
                "math-soldier": "Implement fib(n) and clamp(val, lo, hi) in math_ops.py",
                "text-soldier": "Implement slugify(text) in text_ops.py",
                "inspector": "Inspect both git worktrees, execute tests, report @general [captured]",
            },
            sectors=[
                {
                    "id": "impl",
                    "title": "Worktree Authors",
                    "goal": "Implement and verify isolated modules",
                    "tasks": ["math-soldier", "text-soldier"],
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
            f"Read the comms first. Wait until BOTH `@math-soldier` and `@text-soldier` have posted `[captured]`. "
            f"If only one of them has posted `[captured]` so far, post a brief status note WITHOUT `@general` and WITHOUT `[captured]` "
            f"saying which soldier is still pending, then finish your turn so the next `@inspector` mention wakes you. "
            f"Once BOTH `@math-soldier` and `@text-soldier` have posted `[captured]`, inspect both worktrees at "
            f"`{self.workspace / '.colonize' / 'worktrees' / 'math-soldier' / 'math_ops.py'}` and "
            f"`{self.workspace / '.colonize' / 'worktrees' / 'text-soldier' / 'text_ops.py'}`, "
            f"run `{sys.executable}` to verify `fib(10) == 55`, `clamp(15, 0, 10) == 10`, and "
            f"`slugify('Hello, Colonize World!') == 'hello-colonize-world'`, check `git status`/`git log -n 1` in both worktrees, "
            f"and post `@general [captured] Verified math-soldier and text-soldier worktrees and unit tests` to the comms."
        )
        eng.colonize(
            "add",
            name="inspector",
            role="inspector",
            backend="codex",
            workspace="inherit",
            sectors=["verification", "implementation"],
            brief=inspector_brief,
            auto_start=False,
        )

        # Spawn two real Codex soldiers concurrently in isolated workspace="worktree" git worktrees
        math_brief = (
            "You own ONLY `math_ops.py` in your assigned git worktree. Do NOT touch any other file. "
            "Implement `fib(n: int) -> int` (returning 0 for n <= 0, 1 for n == 1, and nth Fibonacci for n >= 2) "
            "and `clamp(val: int, lo: int, hi: int) -> int` (clamping val to [lo, hi]). "
            f"Verify with `{sys.executable} -c \"import math_ops; assert math_ops.fib(10) == 55 and math_ops.clamp(15, 0, 10) == 10\"`, "
            "leave the changes unstaged for the test runner to commit, "
            "then post `@inspector [captured] math_ops.py implemented and tested` on the colonize comms."
        )
        text_brief = (
            "You own ONLY `text_ops.py` in your assigned git worktree. Do NOT touch any other file. "
            "Implement `slugify(text: str) -> str` (lowercase ASCII/alphanumeric words separated by single hyphens, stripping punctuation and leading/trailing hyphens). "
            f"Verify with `{sys.executable} -c \"import text_ops; assert text_ops.slugify('Hello, Colonize World!') == 'hello-colonize-world'\"`, "
            "leave the changes unstaged for the test runner to commit, "
            "then post `@inspector [captured] text_ops.py implemented and tested` on the colonize comms."
        )

        eng.colonize(
            "add",
            name="math-soldier",
            backend="codex",
            workspace="worktree",
            sectors=["implementation"],
            brief=math_brief,
            auto_start=True,
        )
        eng.colonize(
            "add",
            name="text-soldier",
            backend="codex",
            workspace="worktree",
            sectors=["implementation"],
            brief=text_brief,
            auto_start=True,
        )

        # Wait up to 240s for both Codex soldiers and Codex inspector to complete and post @general [captured]
        deadline = time.time() + 240.0
        inspector_captured_post = None
        nudged_inspector = False
        while time.time() < deadline:
            comms = eng.read_comms(since=0, sector="*", viewer="general", advance_cursor=False)
            posts = comms.get("posts", comms.get("messages", []))
            status = eng.colonize("status")
            members = {m["name"]: m for m in status["members"]}

            for p in posts:
                if p.get("sender") == "inspector" and p.get("is_captured") and "general" in p["mentions"]:
                    inspector_captured_post = p
                    break
            if inspector_captured_post is not None and all(
                members[n]["state"] == "standby" for n in ("math-soldier", "text-soldier", "inspector")
            ):
                break

            # Fail fast if a member encountered an unrecoverable error
            for n in ("math-soldier", "text-soldier", "inspector"):
                err = members[n].get("error")
                if err and members[n]["state"] == "standby":
                    self.fail(f"Codex member {n} failed with error: {err}")

            # Safety check: if both soldiers finished and are standby, and inspector is also standby without having posted [captured]
            math_captured = any(p.get("sender") == "math-soldier" and "[captured]" in p.get("text", "") for p in posts)
            text_captured = any(p.get("sender") == "text-soldier" and "[captured]" in p.get("text", "") for p in posts)
            if (
                math_captured
                and text_captured
                and not nudged_inspector
                and all(members[n]["state"] == "standby" for n in ("math-soldier", "text-soldier", "inspector"))
                and inspector_captured_post is None
            ):
                nudged_inspector = True
                eng.post_message(
                    "@inspector Both implementation reports are ready; please complete verification and report @general [captured].",
                    sender="general",
                    sector="verification",
                )

            time.sleep(1.5)

        comms_final = eng.read_comms(since=0, sector="*", viewer="general", advance_cursor=False)
        posts_final = comms_final.get("posts", comms_final.get("messages", []))
        status_final = eng.colonize("status")
        members_final = {m["name"]: m for m in status_final["members"]}

        self.assertIsNotNone(
            inspector_captured_post,
            f"Timed out waiting for Codex @inspector [captured]. Posts: {posts_final}\nMembers: {members_final}",
        )

        # 1. Confirm real Codex session IDs on all 3 Codex agents
        for name in ("math-soldier", "text-soldier", "inspector"):
            sid = members_final[name].get("session_id")
            self.assertTrue(sid and len(str(sid)) >= 8, f"Expected real Codex session_id for {name}, got {sid!r}")

        # 2. Confirm worktree commits/diffs and functional Python code
        math_wt = Path(members_final["math-soldier"]["workspace_path"])
        text_wt = Path(members_final["text-soldier"]["workspace_path"])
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
            [sys.executable, "-c", "import text_ops; assert text_ops.slugify('Hello, Colonize World!') == 'hello-colonize-world'"],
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

        # 3. Confirm comms #seq posts from math-soldier, text-soldier, and inspector
        senders_with_captured = {
            p.get("sender")
            for p in posts_final
            if p.get("is_captured") or "[captured]" in p.get("text", "")
        }
        self.assertTrue(
            {"math-soldier", "text-soldier", "inspector"}.issubset(senders_with_captured),
            f"Expected [captured] posts from math-soldier, text-soldier, inspector; got {senders_with_captured}",
        )

        # 4. Confirm transcript.jsonl and transcript_full.jsonl populated for all 3 Codex members
        for name in ("math-soldier", "text-soldier", "inspector"):
            t_compact = eng.get_transcript(name, full=False)
            t_full = eng.get_transcript(name, full=True)
            self.assertGreaterEqual(len(t_compact), 1, f"Empty compact transcript for {name}")
            self.assertGreaterEqual(len(t_full), 1, f"Empty full transcript for {name}")
            log_dir = self.workspace / ".colonize" / "logs" / name
            self.assertTrue((log_dir / "transcript.jsonl").is_file())
            self.assertTrue((log_dir / "transcript_full.jsonl").is_file())

        # A fresh exec and a resumed exec must both be able to write to the Board.
        original_session = members_final["math-soldier"]["session_id"]
        request = eng.post_message(
            "@math-soldier Follow-up: check fib(12) in Python. Leave files unchanged. "
            "Post the numerical result to @general with [captured].", sender="general",
        )
        self.assertTrue(eng.dispatcher.wait_for_idle(120))
        turns = eng.get_transcript("math-soldier", full=True)
        self.assertTrue(turns[-1]["is_resume"])
        self.assertTrue(turns[-1]["ok"], turns[-1]["error"])
        self.assertEqual(turns[-1]["session_id"], original_session)
        self.assertTrue(any(p["sender"] == "math-soldier" and "144" in p["text"]
                            and "general" in p["mentions"] and p["is_captured"]
                            for p in eng.read_comms(since=request["post"]["seq"], sector="*")["posts"]))


if __name__ == "__main__":
    unittest.main()
