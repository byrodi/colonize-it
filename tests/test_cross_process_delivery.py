from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/colonize-it/scripts"
sys.path.insert(0, str(SCRIPTS))

from colonize_core.engine import ColonizeEngine


class CrossProcessDeliveryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "кампания с пробелами"
        with ColonizeEngine(self.root, auto_dispatch=False) as setup:
            setup.colonize("add", name="reader", backend="script", brief="Wait", auto_start=False)

    def run_child(self, *args):
        return subprocess.run(
            [sys.executable, "-B", "-X", "utf8", *args],
            cwd=SCRIPTS, capture_output=True, encoding="utf-8", timeout=30, check=True,
        )

    def test_cli_dm_wakes_running_dispatcher_once_without_a_public_post(self):
        with ColonizeEngine(self.root) as server:
            arrived = threading.Event()
            turns = []

            def receive(req):
                turns.append(req["prompt"])
                arrived.set()
                return "acknowledged"

            server.register_callable("reader", receive)
            self.run_child("colonize.py", "--workspace", str(self.root), "direct-message", "reader", "личное")
            self.assertTrue(arrived.wait(5))
            self.assertTrue(server.dispatcher.wait_for_idle(5))
            # Give the watcher two more polls to see the claim and completion writes.
            time.sleep(0.4)
            self.assertEqual(len(turns), 1)
            self.assertIn("личное", turns[0])
            self.assertEqual(server.store.head_seq(), 1)
            self.assertEqual(server.store.read_direct_messages("reader", undelivered_only=True), [])

    def test_local_notification_does_not_consume_external_dispatch(self):
        with ColonizeEngine(self.root) as server, ColonizeEngine(self.root, auto_dispatch=False) as other:
            received = threading.Event()
            server.register_callable("reader", lambda req: received.set())
            with server.store.lock():
                # The CLI holds a separate file lock, so stage its completed write
                # through the reentrant store just before a local notification.
                server.store.append_direct_message("reader", "general", "request")
                server.notify_state_change()
            self.assertTrue(received.wait(5))
            self.assertTrue(server.dispatcher.wait_for_idle(5))
            self.assertEqual(len(other.get_transcript("reader")), 2)

    def test_concurrent_processes_preserve_public_and_private_sequences(self):
        writer = """
import sys
from colonize_core.engine import ColonizeEngine
with ColonizeEngine(sys.argv[1], auto_dispatch=False) as engine:
    for i in range(10):
        text = f'{sys.argv[2]}/{i}'
        engine.post_message(text)
        engine.send_direct_message("reader", text)
"""
        with ThreadPoolExecutor(max_workers=6) as pool:
            futures = [pool.submit(self.run_child, "-c", writer, str(self.root), str(i)) for i in range(6)]
            for future in futures:
                future.result()
        with ColonizeEngine(self.root, auto_dispatch=False) as engine:
            public = engine.store.read_all_posts()[1:]
            private = engine.store.read_direct_messages("reader")
            expected = {f"{i}/{n}" for i in range(6) for n in range(10)}
            self.assertEqual([p["seq"] for p in public], list(range(2, 62)))
            self.assertEqual([d["dm_seq"] for d in private], list(range(1, 61)))
            self.assertEqual({p["text"] for p in public}, expected)
            self.assertEqual({d["text"] for d in private}, expected)
            for full in (False, True):
                self.assertEqual([e["text"] for e in engine.get_transcript("reader", full=full)],
                                 [d["text"] for d in private])
