import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from urllib.request import urlopen, Request
from urllib.error import HTTPError


class PortableSkillTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.skill = shutil.copytree(Path(__file__).resolve().parents[1]/"skills/colonize-it",
                                     self.root/"portable copy", ignore=shutil.ignore_patterns("__pycache__"))
        self.env = dict(os.environ, PYTHONPATH="", GEMINI_API_KEY="", COLONIZE_MEMBER="general")
        self.cmd = [sys.executable, "-B", str(self.skill/"scripts/colonize.py"),
                    "--workspace", str(self.root/"campaign")]

    def cli(self, *args, data=None):
        proc = subprocess.run([*self.cmd,*args,"--json"],env=self.env,cwd=self.root,input=data,
                              capture_output=True,encoding="utf-8",timeout=15)
        self.assertEqual(proc.returncode,0,proc.stdout+proc.stderr)
        return json.loads(proc.stdout)

    def test_files_and_stdin(self):
        self.assertTrue(self.cli("models")["models"])
        message='Проверить "штаб"\nи маршрут'
        (self.root/"orders.txt").write_text(message,encoding="utf-8-sig")
        for name,flag in (("ant","--brief-file"),("bee","--stdin"),("fly","--brief-stdin")):
            args=[flag,"orders.txt"] if flag.endswith("file") else [flag]
            result=self.cli("add",name,"--backend","script","--tier","low","--no-auto-start",*args,
                            data=None if len(args)==2 else message)
            self.assertIn(message,result["posts"][0]["text"])
            self.assertEqual(result["member"]["tier"],"low")
        plan=dict(goal="Campaign",tasks_map={"ant":"Audit"},sectors=[dict(id="hq",tasks=["ant"])])
        (self.root/"plan.json").write_text(json.dumps(plan))
        for flag in ("--plan-file","--json-file"):
            self.cli("plan",flag,"plan.json")
            self.assertEqual(self.cli("plan")["plan"]["tasks"],plan["tasks_map"])
        self.assertEqual(self.cli("post","--text-file","orders.txt")["post"]["text"], message)
        self.assertTrue(self.cli("post","--stdin",data="[captured] ready")["post"]["is_captured"])

    def test_read_only_server_and_sse(self):
        self.cli("add","ant","inspect","--backend","script","--wait")
        proc=subprocess.Popen([*self.cmd,"serve","--port","0","--no-auto-dispatch"],env=self.env,
                              cwd=self.root,stdout=subprocess.PIPE,encoding="utf-8")
        try:
            url=proc.stdout.readline().split("listening on ")[1].split()[0]
            def get(path):
                with urlopen(url+path,timeout=5) as res:
                    return res.read()
            page = get("/")
            for label in (b"Overview", b"Board", b"Units", b"Pipelines", b"Signal Map"):
                self.assertIn(b'role="tab">' + label, page)
            self.assertIn(b"battleMap",get("/battlemap.js"))
            self.assertNotRegex(get("/app.js").decode(),r"\b(POST|PUT|DELETE|PATCH)\b")
            with urlopen(url+"/api/events",timeout=5) as events:
                self.assertEqual(events.readline(),b"event: update\n")
                events.readline()
                events.readline()
                (self.root/"campaign"/"test.png").write_bytes(b"png")
                self.cli("post","--stdin",data="@general [captured] ok\nRecon: test.png | look")
                self.assertEqual(events.readline(),b"event: update\n")
            state=json.loads(get("/api/state"))
            self.assertEqual(set(state["model_tiers"]),{"low","medium","high"})
            self.assertNotIn("recon", state["posts"][-1])
            self.assertIn("Recon: test.png | look", state["posts"][-1]["text"])
            self.assertNotIn(b"Recon Timeline", get("/app.js"))
            self.assertTrue(json.loads(get("/api/members/ant/transcript?full=1"))["entries"])
            for req,code in [(Request(url+"/api/post",data=b"{}"),405),(url+"/api/recon?path=test.png",404)]:
                with self.assertRaises(HTTPError) as err:
                    urlopen(req,timeout=5)
                self.assertEqual(err.exception.code,code)
                err.exception.close()
        finally:
            proc.terminate()
            proc.wait(timeout=5)
            proc.stdout.close()
