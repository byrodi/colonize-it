"""Opt-in UI tests with a real local HTTP/SSE server and disposable data."""
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/swarm-it/scripts"))
from swarm_core.engine import SwarmEngine
from swarm_core.server import create_server


@unittest.skipUnless(os.getenv("SWARM_IT_BROWSER") == "1", "Opt-in Chromium tests")
class BrowserTests(unittest.TestCase):
    def setUp(self):
        from playwright.sync_api import sync_playwright
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.eng = SwarmEngine(temp.name, auto_dispatch=False)
        self.addCleanup(self.eng.close)
        self.eng.swarm("add", name="scout", brief="Проверка", backend="script", auto_start=False)
        self.eng.swarm("plan", goal="QA", tasks={"scout": "Test"},
                          sectors=[dict(id="qa", title="Проверка", tasks=["scout"])])
        for i in range(12):
            self.eng.post_message(f"@scout Check {i}", sender="coordinator")
        self.eng.post_message("@coordinator " + "длинный текст " * 50, sender="scout")
        server = create_server(self.eng, port=0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        pw = sync_playwright().start()
        self.addCleanup(pw.stop)
        browser = pw.chromium.launch(channel=os.getenv("SWARM_IT_BROWSER_CHANNEL"))
        self.addCleanup(browser.close)
        self.page = browser.new_page(viewport={"width": 1100, "height": 600})
        self.page.set_default_timeout(5000)
        self.errors = []
        self.page.on("response", lambda r: self.errors.append(f"{r.status} {r.url}")
                     if r.status >= 400 and "/assets/" in r.url else None)
        self.page.on("pageerror", lambda exc: self.errors.append(str(exc)))
        self.page.goto(f"http://127.0.0.1:{server.server_port}/")
        self.page.wait_for_selector("#tab-comms-count:text-is('14')")

    def tearDown(self):
        self.assertEqual(self.errors, [])

    def test_completion_before_timeout_and_new_assignment(self):
        state = self.eng.store.load_swarm()
        scout = next(m for m in state["members"] if m["name"] == "scout")
        scout.update(state="stopped", error="Codex CLI turn timed out after 600s.", cursor=13)
        self.eng.store.save_swarm(state)
        self.eng.post_message("@coordinator [done] ready", sender="scout")
        self.page.reload()
        self.page.wait_for_selector("svg text:text-is('DONE · 1/1')")
        self.eng.post_message("@scout review again", sender="coordinator")
        self.page.wait_for_selector("svg text:text-is('BLOCKED · 0/1')")
        self.page.click("[data-tab=members]")
        self.page.wait_for_selector(".member-error-banner:has-text('timed out')", state="attached")
        row = self.page.locator("#panel-members [data-overview-member=scout]")
        row.locator(".ant-state-stopped").wait_for()
        self.assertIn("Stopped", row.inner_text())
        self.assertEqual(row.locator(".zzz").count(), 0)

    def test_worker_handoff_and_completion_labels(self):
        self.eng.swarm("add", name="qa", role="reviewer", brief="Review", backend="script", auto_start=False)
        self.eng.post_message("@qa [ready] Fixed ranking, 12 tests passed", sender="scout")
        self.eng.post_message("@coordinator [done] ready", sender="scout")
        self.eng.post_message("@scout [done] checks passed", sender="qa")
        p = self.page
        p.reload()
        p.click("[data-tab=pipelines]")
        p.wait_for_selector(".step-chip:has-text('Verified')")
        labels = p.locator(".step-chip").all_inner_texts()
        self.assertEqual([label.split()[-1] for label in labels[-3:]], ["Ready", "Done", "Verified"])

    def test_review_and_cross_thread_reports(self):
        p = self.page
        self.eng.swarm("add", name="qa", role="reviewer", brief="Review", backend="script", auto_start=False)
        self.eng.post_message("@qa [ready] test it", sender="scout")
        p.reload()
        p.wait_for_selector(".review-dot-text")
        self.eng.post_message("@scout revise", sender="coordinator")
        p.wait_for_selector(".review-dot-text", state="detached")
        self.eng.post_message("@coordinator [done] verified", sender="scout")
        self.eng.post_message("@scout [blocked] sample missing", sender="qa")
        self.eng.post_message("@coordinator unrelated", sender="qa")
        p.reload()
        p.wait_for_selector("[data-zone] text:text-is('DONE · 1/1')")
        p.click("[data-tab=members]")
        qa = p.locator("#panel-members [data-overview-member=qa]")
        qa.locator(".status-micro-pill:has-text('Waiting')").wait_for()
        qa.locator(".status-micro-pill:text-is('Task Blocked')").wait_for()
        p.click("[data-tab=pipelines]")
        p.click("#p-live")
        p.wait_for_selector(".pipeline-detail .kind-chip:text-is('Blocked')")
        self.assertIn("qa → scout", p.inner_text(".pipeline-detail-output"))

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
        self.eng.post_message("@scout delivered", sender="coordinator")
        p.wait_for_function("document.querySelector('.comms-post')?.id === 'post-15' && scrollY === 0")
        p.click("#btn-comms-follow")
        p.evaluate("window.scrollTo(0,0)")
        self.eng.post_message("@scout paused", sender="coordinator")
        p.wait_for_selector("#post-16")
        self.assertEqual(p.evaluate("scrollY"), 0)
        p.click("#btn-comms-follow")
        p.fill("#comms-search", "Check")
        self.assertEqual(p.locator(".comms-post").count(), 12)
        self.assertEqual(p.locator(".comms-post").first.get_attribute("id"), "post-13")
        self.assertEqual(p.locator(".comms-post").last.get_attribute("id"), "post-2")
        self.eng.post_message("@scout hidden", sender="coordinator")
        p.wait_for_selector("#tab-comms-count:text-is('17')")
        self.assertEqual(p.evaluate("scrollY"), 0)
        self.assertFalse(p.is_visible("#post-17"))
        p.click("#btn-comms-clear")
        self.assertEqual(p.locator(".comms-post").count(), 17)
        self.assertEqual(p.input_value("#comms-search"), "")

    def test_sleeping_ants_across_tabs(self):
        p = self.page
        p.emulate_media(reduced_motion="reduce")
        for tab in ("overview", "members", "comms", "pipelines", "graph"):
            p.click(f"[data-tab={tab}]")
            panel = p.locator(".tab-panel.is-active")
            for name in ("scout", "coordinator"):
                ant = panel.locator(f"svg.ant-sprite[aria-label^='{name} worker ant']").first
                ant.locator(".zzz").first.wait_for(state="visible")
                self.assertEqual(ant.locator(".zzz").count(), 2)
        p.click("[data-tab=overview]")
        state = self.eng.store.load_swarm()
        next(m for m in state["members"] if m["name"] == "scout")["state"] = "working"
        self.eng.store.save_swarm(state)
        p.wait_for_selector(".build-map .is-working")
        self.assertEqual(p.locator(".build-map .is-working .zzz").count(), 0)

    def test_connections_pipeline_and_crew_navigation(self):
        p = self.page
        p.click("[data-tab=graph]")
        for width in (1100, 800, 390):
            p.set_viewport_size({"width": width, "height": 700})
            monitor = p.locator("svg.connections")
            p.click("#g-live")
            before = monitor.bounding_box()
            p.click("#g-first")
            self.assertEqual(p.input_value("#g-slider"), "1")
            after = monitor.bounding_box()
            for prop in ("width", "height", "x"):
                self.assertAlmostEqual(before[prop], after[prop], delta=1)
        p.click("[data-tab=pipelines]")
        p.click("#p-first")
        p.click("#p-live")
        self.assertEqual(p.get_attribute("#p-live", "aria-pressed"), "true")
        steps = p.locator("[data-pick-step]").count()
        self.eng.post_message("@scout live", sender="coordinator")
        p.wait_for_function("n => document.querySelectorAll('[data-pick-step]').length > n", arg=steps)
        p.click("[data-tab=members]")
        p.click("#panel-members [data-overview-member=scout]")
        p.wait_for_selector("#panel-overview.is-active")

    def test_header_shows_duplicate_goal_but_omits_empty_goal(self):
        p = self.page
        self.assertEqual(p.locator("#swarm-title").text_content(), "Swarm It! · QA")
        self.assertEqual(p.locator(".goal-card").count(), 0)
        for title, expected in [("Swarm It!", "Swarm It! · Swarm It!"), ("", "Swarm It!")]:
            self.eng.swarm("plan", goal={"title":title, "line":"Check " + title + " now"})
            p.wait_for_function("line => document.querySelector('.goal-line')?.textContent === line",
                                arg="Check " + title + " now")
            self.assertEqual(p.locator("#swarm-title").text_content(), expected)

    def test_statuses_stay_on_map_without_a_separate_legend(self):
        p = self.page
        for width in (1100, 390, 320):
            p.set_viewport_size({"width": width, "height": 780})
            self.assertEqual(p.locator(".site-key, [aria-label='Map legend']").count(), 0)
            self.assertEqual(p.locator(".build-map + .running-card").count(), 1)
            self.assertEqual(p.locator(".map-caption text:last-child").count(), 2)
            self.assertEqual(p.evaluate("document.documentElement.scrollWidth"), width)

    def test_goal_and_thread_follow_status_colors(self):
        p = self.page
        blue = p.evaluate("getComputedStyle(document.querySelector('.running-head .status-dot-blue')).backgroundColor")
        for status, expected in [("Not Started", "rgb(198, 217, 237)"),
                                 ("Waiting", "rgb(255, 191, 89)"), ("In Progress", blue),
                                 ("Done", "rgb(102, 229, 170)"), ("Blocked", "rgb(255, 129, 115)")]:
            colors = p.evaluate("""async status => {
              const {buildMap} = await import('./buildmap.js');
              const root = document.createElement('div');
              const thread = {id:'sample',title:'Test',taskNames:[],totalCount:1,
                              builtCount:status==='Done'?1:0,status};
              root.innerHTML = buildMap([thread],[],[],s=>s);
              document.body.append(root);
              const labels = [...root.querySelectorAll('.map-caption text:last-child')];
              if (labels.some(el=>!el.textContent.startsWith(status.toUpperCase()+' · ')))
                throw new Error('Missing status caption for '+status);
              const [goal,threadHill] = root.querySelectorAll('.anthill');
              if (!goal.isEqualNode(threadHill)) throw new Error('Different markers for '+status);
              const size = el => el.getBoundingClientRect().width;
              const frame = goal.querySelector('use[href="#hill-frame"]');
              const earth = goal.querySelector('use[href="#hill-art"]');
              if (status==='Not Started' && (goal.childElementCount!==1 || !goal.querySelector(':scope > path')))
                throw new Error('Expected only the question mark');
              if (!!frame !== ['Waiting','In Progress','Blocked'].includes(status) || !!earth !== (status!=='Not Started'))
                throw new Error('Wrong construction stage for '+status);
              const clip = {Waiting:'hill-base', 'In Progress':'hill-partial', Blocked:'hill-partial'}[status];
              if (goal.querySelector('[clip-path]')?.getAttribute('clip-path') !== (clip && `url(#${clip})`))
                throw new Error('Wrong amount of soil for '+status);
              if (!size(threadHill) || Math.abs(size(goal)/size(threadHill)-1.5) > .001)
                throw new Error('Unexpected goal scale for '+status);
              if ([goal, threadHill].some(el=>el.getAnimations({subtree:true}).length))
                throw new Error('Animated marker for '+status);
              if (root.querySelectorAll('.site-crane').length !== (status==='In Progress'?2:0))
                throw new Error('Unexpected crane state for '+status);
              const result = [goal,threadHill,...labels].map(el=>getComputedStyle(el).fill);
              root.remove();
              return result;
            }""", status)
            self.assertEqual(colors, [expected]*4, status)

    def test_anthill_only_changes_with_status_and_survives_reload(self):
        p = self.page
        self.eng.swarm("add", name="builder", backend="script", auto_start=False, brief="Build")
        self.eng.swarm("plan", goal={"title":"Status updates", "line":"Check live changes"}, tasks={"builder":"Build"},
                       sectors=[dict(id="new", title="New site", tasks=["builder"])])
        # The add event may render a new thread before the plan replaces the previous goal.
        p.wait_for_selector("#swarm-title:text-is('Swarm It! · Status updates')")
        p.wait_for_selector(".build-map [data-filter-team='all'] text:text-is('NOT STARTED · 0/1')")
        self.assertEqual(p.locator(".anthill").count(), 2)
        self.assertEqual(p.locator(".build-map [data-filter-team='all'] .map-caption text").all_text_contents(),
                         ["Goal", "NOT STARTED · 0/1"])
        self.assertEqual(p.locator("#swarm-title").text_content(), "Swarm It! · Status updates")
        self.assertEqual(p.locator(".goal-kicker").text_content(), "Goal")
        self.assertEqual(p.locator(".goal-line").text_content(), "Check live changes")
        self.assertNotIn("Status updates", p.locator(".goal-card").text_content())
        self.assertEqual(p.locator("#overview-sectors-heading").inner_text(), "Threads")
        self.assertEqual(p.locator(".coord-name").inner_text(), "Coordinator")
        state = self.eng.store.load_swarm()
        worker = next(m for m in state["members"] if m["name"] == "builder")
        worker.update(state="working", tier="low")
        self.eng.store.save_swarm(state)
        p.wait_for_selector(".build-map .worker-tool-low")
        p.wait_for_selector("svg text:text-is('IN PROGRESS · 0/1')")

        def markers():
            return p.locator(".anthill").evaluate_all("els => els.map(el => el.outerHTML)")

        initial = markers()
        self.assertEqual(p.locator(".site-crane").count(), 2)
        self.assertEqual(p.locator(".scaffold").count(), 2)
        self.assertIn("In Progress", p.inner_text(".sector-status"))
        p.click("#toggle-progress-btn")
        self.assertIn("In Progress", p.inner_text(".progress-checklist"))
        self.eng.post_message("@coordinator first update", sender="builder")
        p.wait_for_selector("#tab-comms-count:text-is(\'16\')")
        self.assertEqual(markers(), initial)
        self.eng.post_message("@reviewer [ready] test it", sender="builder")
        p.wait_for_selector("#tab-comms-count:text-is('17')")
        self.assertEqual(markers(), initial)
        self.eng.post_message("@coordinator [done] verified", sender="builder")
        state = self.eng.store.load_swarm()
        next(m for m in state["members"] if m["name"] == "builder")["state"] = "waiting"
        self.eng.store.save_swarm(state)
        p.wait_for_selector("svg text:text-is('DONE · 1/1')")
        finished = markers()
        self.assertNotEqual(initial, finished)
        p.reload()
        p.wait_for_selector("[data-zone] text:text-is('DONE · 1/1')")
        self.assertEqual(markers(), finished)
        self.assertEqual(p.locator(".site-crane, .scaffold").count(), 0)
        self.assertEqual(p.locator(".anthill").count(), 2)
        self.assertEqual(p.locator("[data-level]").count(), 0)
        self.assertEqual(p.inner_text(".sector-status"), "Done")
        home = p.locator(".build-map [data-filter-team='all']")
        self.assertEqual(home.locator(".map-caption text").all_text_contents(), ["Goal", "DONE · 1/1"])
        # A live refresh can replace the SVG between separate bounding_box calls.
        mound, coord = p.wait_for_function("""() => {
            const goal = document.querySelector(".build-map [data-filter-team='all']");
            const boxes = [".anthill", ".ant-sprite"].map(sel =>
                goal?.querySelector(sel)?.getBoundingClientRect());
            if (boxes.some(box => !box?.width || !box.height)) return false;
            return boxes.map(box => box.toJSON());
        }""").json_value()
        self.assertAlmostEqual(mound["x"] + mound["width"]/2, coord["x"] + coord["width"]/2, delta=1)
        self.assertLess(mound["y"] + mound["height"], coord["y"])
        p.click("[data-zone='0']")
        self.assertTrue(p.locator("[data-zone='0'].is-selected").count())
        p.click(".build-map [data-filter-team='builder']")
        self.assertIn("@builder", p.inner_text("#toggle-progress-btn"))
        p.set_viewport_size({"width":390, "height":780})
        self.assertEqual(p.evaluate("document.documentElement.scrollWidth"), 390)

    def test_workers_alternate_sides_in_assignment_order(self):
        for count in range(1, 10):
            slots = self.page.evaluate("""async count => {
              const {buildMap} = await import('./buildmap.js');
              const members = Array.from({length:count}, (_,i)=>({name:'m'+i,state:i%2?'working':'waiting'}));
              const thread = {id:'task',title:'Test',taskNames:members.map(m=>m.name),
                              builtCount:0,totalCount:count,status:'In Progress'};
              const root = document.createElement('div');
              root.innerHTML = buildMap([thread],members.reverse(),[],s=>s);
              return [...root.querySelectorAll('rect[data-filter-team]')].map(rect=>{
                const {e:x,f:y} = rect.parentNode.transform.baseVal.consolidate().matrix;
                return [rect.dataset.filterTeam,x,y,x+rect.width.baseVal.value,y+rect.height.baseVal.value];
              });
            }""", count)
            self.assertEqual(len(slots), count)
            for i, (name, left, top, right, bottom) in enumerate(slots):
                self.assertEqual(name, f"m{i}")
                if i % 2:
                    self.assertGreater(left, 0)
                else:
                    self.assertLess(right, 0)
                self.assertGreaterEqual(top, -89)
                self.assertLessEqual(bottom, 31)
                if i >= 2:
                    self.assertGreaterEqual(top + .001, slots[i-2][4])
