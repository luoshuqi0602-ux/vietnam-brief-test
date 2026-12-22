from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import daily_iteration as it


class IterationTests(unittest.TestCase):
    def test_trials(self):
        options = {"standard":(8, False, 24), "weighted":(8.05, False, 24),
                   "compact":(10, True, 24), "balanced":(10, False, 23)}
        self.assertEqual(it.choose(options, "standard", 24), "standard")
        options["weighted"] = (8.35, False, 24)
        self.assertEqual(it.choose(options, "standard", 24), "weighted")
        with self.assertRaises(RuntimeError):
            it.choose(options, "standard", 25)

    def test_only_existing_excerpt(self):
        a = dict(id="example",title="越南铁路建设计划",summary="",
                 body_text="越南铁路建设计划已获批准，预计2030年建成首条线路并投入使用。")
        with patch.object(it.summarizer,"get_llm_config",return_value={"model":"mock"}), \
             patch.object(it.time,"sleep"), patch.object(it,"judge") as judge:
            for answer in [True,-1,2,"arbitrary",0]:
                judge.return_value={"example":answer}
                it.improve([{"articles":[a]}])
                self.assertEqual(a["summary"],"")
            judge.return_value={"example":1}
            edits,_=it.improve([{"articles":[a]}])
            self.assertEqual(a["summary"],a["body_text"])
            with patch.object(it.policy,"load",return_value=dict(day="2026-12-22",edits=edits)):
                a["summary"]=""
                it.policy.reuse_edits([a],"2026-12-23")
                self.assertEqual(a["summary"],"")
                it.policy.reuse_edits([a],"2026-12-22")
                self.assertEqual(a["summary"],a["body_text"])
