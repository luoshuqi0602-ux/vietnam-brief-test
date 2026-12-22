import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from summarizer import adds_detail, refine_summary, verify_and_clean_numbers


class AbstractTests(unittest.TestCase):
    def test_echo(self):
        title = "文莱与英国重申深化合作"
        for summary in (title, "文莱与英国重申将深化双边合作。", title + "，具体细节与最新进展请查阅原文报道。"):
            self.assertFalse(adds_detail(title, summary))

    def test_repair(self):
        article = dict(title="胡志明市批准道路扩建", summary="胡志明市批准了道路扩建。",
                       body_text="胡志明市批准道路扩建。道路将从4车道扩至10车道，其中4条为高架车道。")
        self.assertEqual(refine_summary(article), "道路将从4车道扩至10车道，其中4条为高架车道。")

    def test_no_body(self):
        self.assertEqual(refine_summary(dict(title="宣布新政策", summary="宣布新政策。")), "")
        self.assertEqual(refine_summary(dict(title="进口燃料", body_text="Anubis 网站管理员设置了保护机制，限制进口燃料页面的访问。")), "")

    def test_foreign_units(self):
        for raw, valid in [("Rp304,9 miliar", "3049亿印尼盾"), ("P80 billion", "800亿比索"),
                           ("$16.9-billion", "169亿美元"), ("5.164,61", "5164.61点")]:
            self.assertEqual(verify_and_clean_numbers(valid, raw)[0], valid)
        self.assertEqual(verify_and_clean_numbers("80亿比索", "P80 billion")[0], "")

    def test_unsupported_number(self):
        self.assertEqual(verify_and_clean_numbers("增长18.5%。", "growth", fallback_title="业务增长")[0], "")
