"""Opt-in UI tests with a real local HTTP/SSE server and disposable data."""
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/colonize-it/scripts"))
from colonize_core.engine import ColonizeEngine
from colonize_core.server import create_server


@unittest.skipUnless(os.getenv("COLONIZE_BROWSER") == "1", "Opt-in Chromium tests")
class BrowserTests(unittest.TestCase):
    def setUp(self):
        from playwright.sync_api import sync_playwright
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.eng = ColonizeEngine(temp.name, auto_dispatch=False)
        self.addCleanup(self.eng.close)
        self.eng.colonize("add", name="scout", brief="Проверка", backend="script", auto_start=False)
        self.eng.colonize("plan", goal="QA", tasks={"scout": "Test"},
                          sectors=[dict(id="qa", title="Проверка", tasks=["scout"])])
        for i in range(12):
            self.eng.post_message(f"@scout Check {i}", sender="general")
        self.eng.post_message("@general " + "длинный текст " * 50, sender="scout")
        server = create_server(self.eng, port=0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        pw = sync_playwright().start()
        self.addCleanup(pw.stop)
        browser = pw.chromium.launch(channel=os.getenv("COLONIZE_BROWSER_CHANNEL"))
        self.addCleanup(browser.close)
        self.page = browser.new_page(viewport={"width": 1100, "height": 600})
        self.page.set_default_timeout(5000)
        self.errors = []
        self.page.on("pageerror", lambda exc: self.errors.append(str(exc)))
        self.page.goto(f"http://127.0.0.1:{server.server_port}/")
        self.page.wait_for_selector("#tab-comms-count:text-is('14')")

    def tearDown(self):
        self.assertEqual(self.errors, [])

    def test_capture_before_timeout_and_new_assignment(self):
        state = self.eng.store.load_colonize()
        scout = next(m for m in state["members"] if m["name"] == "scout")
        scout.update(error="Codex CLI turn timed out after 600s.", cursor=13)
        self.eng.store.save_colonize(state)
        self.eng.post_message("@general [captured] ready", sender="scout")
        self.page.reload()
        self.page.wait_for_selector("svg text:text-is('CAPTURED · 1/1')")
        self.eng.post_message("@scout review again", sender="general")
        self.page.wait_for_selector("svg text:text-is('STALLED · 0/1')")
        self.page.click("[data-tab=members]")
        self.page.wait_for_selector(".member-error-banner:has-text('timed out')", state="attached")

    def test_follow_filters_and_clear(self):
        p = self.page
        p.click("[data-tab=comms]")
        if not p.is_visible("#btn-comms-follow"):
            p.click("#btn-comms-filters-toggle")
        self.assertIn("@scout", p.inner_text("[data-pick-sender=scout]"))
        self.assertEqual(p.locator(".comms-post").first.get_attribute("id"), "post-14")
        self.assertEqual(p.inner_text("#btn-comms-oldest"), "Oldest")
        p.click("#btn-comms-oldest")
        p.wait_for_function("document.querySelector('#post-1').getBoundingClientRect().bottom <= innerHeight+1")
        self.eng.post_message("@scout delivered", sender="general")
        p.wait_for_function("document.querySelector('.comms-post')?.id === 'post-15' && scrollY === 0")
        p.click("#btn-comms-follow")
        p.evaluate("window.scrollTo(0,0)")
        self.eng.post_message("@scout paused", sender="general")
        p.wait_for_selector("#post-16")
        self.assertEqual(p.evaluate("scrollY"), 0)
        p.click("#btn-comms-follow")
        p.fill("#comms-search", "Check")
        self.assertEqual(p.locator(".comms-post").count(), 12)
        self.assertEqual(p.locator(".comms-post").first.get_attribute("id"), "post-13")
        self.assertEqual(p.locator(".comms-post").last.get_attribute("id"), "post-2")
        self.eng.post_message("@scout hidden", sender="general")
        p.wait_for_selector("#tab-comms-count:text-is('17')")
        self.assertEqual(p.evaluate("scrollY"), 0)
        self.assertFalse(p.is_visible("#post-17"))
        p.click("#btn-comms-clear")
        self.assertEqual(p.locator(".comms-post").count(), 17)
        self.assertEqual(p.input_value("#comms-search"), "")

    def test_radar_pipeline_and_unit_navigation(self):
        p = self.page
        p.click("[data-tab=graph]")
        for width in (1100, 800, 390):
            p.set_viewport_size({"width": width, "height": 700})
            radar = p.locator("svg.radar")
            p.click("#g-live")
            before = radar.bounding_box()
            p.click("#g-first")
            self.assertEqual(p.input_value("#g-slider"), "1")
            after = radar.bounding_box()
            for prop in ("width", "height", "x"):
                self.assertAlmostEqual(before[prop], after[prop], delta=1)
        p.click("[data-tab=pipelines]")
        p.click("#p-first")
        p.click("#p-live")
        self.assertEqual(p.get_attribute("#p-live", "aria-pressed"), "true")
        steps = p.locator("[data-pick-step]").count()
        self.eng.post_message("@scout live", sender="general")
        p.wait_for_function("n => document.querySelectorAll('[data-pick-step]').length > n", arg=steps)
        p.click("[data-tab=members]")
        p.click("#panel-members [data-overview-member=scout]")
        p.wait_for_selector("#panel-overview.is-active")
