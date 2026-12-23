import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import daily_iteration as it
import edition_review as review
from assemble import _select_regional_top_articles
from freshness import CN


def article(code, uid, title, source="daily"):
    return dict(id=uid, country_code=code, category="economy", source_name=source,
                title=title, summary="项目涉及两条跨境铁路和一座货运枢纽，预计下月正式通车。",
                importance=4, shock_level="medium", body_text="原始报道")


class EditionReviewTests(unittest.TestCase):
    def test_need_for_refresh(self):
        now = datetime(2026, 12, 23, 14, 30, tzinfo=CN)
        def check(hours, articles, status=None):
            return review.refresh_reason(dict(generated_at=(now-timedelta(hours=hours)).isoformat(),
                                              articles=articles), status or {}, now)
        self.assertEqual(check(2, [1]), "")
        self.assertTrue(check(2, []))
        self.assertTrue(check(2, [1], dict(sources_failed=["A"])))
        self.assertEqual(check(.5, []), "")
        self.assertTrue(check(5, [1]))
        self.assertTrue(check(24, [1]))

    def test_conservative_swap(self):
        a = article("vn","a","越南出口")
        b = article("vn","b","越南交通")
        c = article("vn","c","投资协议","wire")
        selected, swaps = review.selection_trial([a,b], [a,b,c], set())
        self.assertEqual(len({x["source_name"] for x in selected}),2)
        self.assertEqual(len(swaps),1)
        for changes in [dict(category="society"), dict(summary=""), dict(importance=3),
                        dict(shock_level="low"), dict(body_text="")]:
            self.assertFalse(review.selection_trial([a,b],[dict(c, **changes)],set())[1])
        self.assertFalse(review.selection_trial([a,b],[c],{"daily"})[1])

    def test_regional_duplicate_and_backfill(self):
        vn = article("vn","a","铁路新线通车")
        th = article("th","b","铁路新线通车！")
        extra = article("th","c","泰国出口")
        result = _select_regional_top_articles(dict(vn=[vn],th=[th,extra]),2)
        self.assertEqual({x["id"] for x in result},{"a","c"})

    def test_empty_page(self):
        self.assertEqual(it.choose({"standard":[0,False,0]}, "standard", 0), "standard")
        with self.assertRaises(RuntimeError):
            it.choose({"standard":[0,False,0]}, "standard", 1)

    @patch("edition_review.time.sleep")
    def test_critique_linked_to_article(self, sleep):
        page = dict(code="vn", country_cfg=dict(name_zh="越南"),
                    articles=[article("vn","a","越南出口")])
        for idx in [1,0,False,"1",3]:
            def ask(*args):
                return dict(index=idx,problem="来源单一",proposal="比较第二来源",summary=False)
            issues,_=review.review([page], [[8,False,1]], ask, {"model":"test"})
            self.assertEqual(bool(issues), idx == 1)
        self.assertNotIn("<", review.plain("<script>"))

    def test_priority_is_evidence_bound(self):
        counts = {"有稿国家":10, "入选":110, "摘要近似":6}
        def fake(data,cfg,prompt):
            return {"metric":"摘要近似","proposal":"复核原始正文","value":3000}
        watch, _ = review.priority(counts, counts, {}, {}, fake, True)
        self.assertEqual(watch, {"metric":"摘要近似","value":6,"base":110})
        recovered = {"有稿国家":11,"入选":123}
        watch, rows = review.priority(recovered, recovered, {"watch":watch}, {}, fake, True)
        self.assertEqual(watch, {})
        self.assertIn("6/110 到 0/123","".join(rows))

    def test_ambiguous_location(self):
        a = dict(title="泰国攀牙府", raw_title="Krabi investigation", body_text="In Krabi and Phang Nga")
        self.assertFalse(review.check_place(a))
        a["body_text"] = "Authorities in Krabi"
        self.assertTrue(review.check_place(a))
        self.assertEqual(a["title"], "泰国甲米府")

    def test_excerpt_stands_alone(self):
        a = dict(title="中老缅泰启动巡逻", summary="", body_text="中老缅泰合作15周年联合巡逻活动由此拉开序幕。")
        self.assertEqual(it.candidates(a), [])
