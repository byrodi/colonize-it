import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"skills/colonize-it/scripts"))
from colonize_core.model_registry import classify, discover, select_model, get_codex_home
from colonize_core.engine import ColonizeEngine
from adapters.codex_adapter import CodexAdapter


class RegistryTests(unittest.TestCase):
    def test_future_and_fallback(self):
        rows = [classify(r) for r in [
            dict(slug="gpt-8.1-nova", priority=1),
            dict(slug="claude-sonnet-9", backend="claude"),
            dict(slug="gpt-99-max", visibility="hide", description="legacy"),
            dict(slug="nova-flash", priority=1, quota_remaining=0),
            dict(slug="gpt-20-opus", description="previous generation"),
        ]]
        self.assertEqual([m["tier"] for m in rows], ["high","medium","high","low","high"])
        self.assertEqual(select_model(rows,"high"),rows[0])
        self.assertEqual(select_model(rows,"low"),rows[1])
        self.assertEqual(discover("mock")[0]["speed"],5)

    @patch("colonize_core.model_registry.find_codex_launcher", return_value=["codex"])
    def test_refresh_quota_and_switch(self, launcher):
        with (tempfile.TemporaryDirectory() as d,
              patch("colonize_core.model_registry.get_codex_home", return_value=Path(d)),
              patch("adapters.codex_adapter.get_codex_home", return_value=Path(d))):
            cache = Path(d)/"models_cache.json"
            cache.write_text('{"models":[{"slug":"old-mini"}]}')
            self.assertEqual(discover("codex")[0]["id"],"old-mini")
            cache.write_text(json.dumps({"models":[dict(slug="nova-max",supported_reasoning_levels=[{"effort":"high"}]),
                                                    dict(slug="nova-mini"),dict(slug="nova-sonnet")]}))
            ns = cache.stat().st_mtime_ns+1000000000
            os.utime(cache,ns=(ns,ns))
            with ColonizeEngine(d,auto_dispatch=False) as eng:
                unit=eng.colonize("add",name="scout",brief="Review",backend="codex",tier="low")["member"]
                self.assertEqual(unit["model"],"nova-mini")
                unit=eng.colonize("model",name="scout",backend="codex",tier="high")["member"]
                self.assertEqual(unit["tier"],"high")
                args,_=CodexAdapter().build_command(dict(member=unit),launcher=["codex"])
                self.assertIn('model_reasoning_effort="high"',args)
                state=eng.store.load_colonize()
                state["exhausted"]={"codex":["nova-max"]}
                eng.store.save_colonize(state)
                self.assertEqual(eng.colonize("model",name="scout",backend="codex",tier="high")["member"]["model"],"nova-sonnet")

    def test_local_cache(self):
        path = get_codex_home()/"models_cache.json"
        if not path.exists():
            self.skipTest("No local Codex cache")
        rows = discover("codex")
        self.assertTrue({m["slug"] for m in json.loads(path.read_text(encoding="utf-8"))["models"]} <= {m["id"] for m in rows})
