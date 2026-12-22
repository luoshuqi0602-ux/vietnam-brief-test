import hashlib
import json
import os
from datetime import datetime
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import assemble
from freshness import CN, screen_country
from fetcher import _parse_pubdate


class EditionTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 21, 20, 1, tzinfo=CN)
        self.item = dict(published_at="2026-12-21T00:00:00+08:00",
                         fetched_at="2026-12-21T01:00:00+08:00")
        self.news = dict(generated_at="2026-12-21T19:47:00+08:00", country={"code":"vn"},
                         batch_id="a", articles=[self.item])
        env = patch.dict(os.environ, {"BRIEF_BATCH":"a", "BRIEF_SELECTED":"all"})
        env.start()
        self.addCleanup(env.stop)

    def check_news(self, **updates):
        return screen_country("vn", {**self.news, **updates}, {}, self.now)

    def test_valid_midnight(self):
        self.assertEqual(self.check_news(), ([self.item], "", 0))

    def test_cross_day(self):
        self.assertIn("刊期", self.check_news(generated_at="2026-12-20T23:37:00+08:00")[1])

    def test_same_day_retry(self):
        self.assertIn("上轮", self.check_news(batch_id="old")[1])

    def test_manual_subset(self):
        with patch.dict(os.environ, {"BRIEF_SELECTED":"ph, id"}):
            self.assertEqual(self.check_news(batch_id="old")[0], [self.item])
            self.assertFalse(self.check_news(generated_at="2026-12-20T23:59:00+08:00")[0])

    def test_empty_differs_from_missing(self):
        self.assertEqual(self.check_news(articles=[]), ([], "", 0))
        self.assertTrue(self.check_news(country={"code":"ph"})[1])

    def test_time_anomalies(self):
        rows = [{**self.item, "published_at":p} for p in
                ("", "invalid", "2026-12-20T15:59:00Z", "2026-12-21T10:55:00+08:00")]
        self.assertEqual(self.check_news(articles=rows+[self.item]), ([self.item], "", 4))

    def test_unknown_time(self):
        for raw in ("", "unavailable"):
            self.assertFalse(_parse_pubdate(raw))

    def test_fail_closed_if_no_countries(self):
        with tempfile.TemporaryDirectory() as tmp, self.assertRaisesRegex(RuntimeError, "全部国别"):
            assemble.assemble_asean(Path(tmp), skip_pdf=True)

    def test_old_or_tampered_attachment(self):
        with tempfile.TemporaryDirectory() as tmp, patch("notifier.send_asean_combined_email") as send:
            base = Path(tmp)
            out = base / "output"
            (out / "asean").mkdir(parents=True)
            path = out / "asean/asean_11_countries_latest.pdf"
            for n, day, batch, tamper in [(1,True,"a",False),(11,False,"a",False),
                                          (11,True,"old",False),(11,True,"a",True)]:
                data = b"%PDF" + n*b" /Type /Page "
                path.write_bytes(data + (b"x" if tamper else b""))
                meta = dict(issue_date=datetime.now(CN).date().isoformat() if day else "2001-01-01",
                            batch_id=batch,total_curated=20,combined_sha256=hashlib.sha256(data).hexdigest())
                (out / "countries_manifest.json").write_text(json.dumps(meta))
                with self.assertRaises(RuntimeError):
                    assemble._dispatch_combined_email(base, strict=True)
            send.assert_not_called()
            path.write_bytes(data)
            for status in ("failed", "skipped"):
                send.return_value = {"status":status}
                with self.assertRaises(SystemExit):
                    assemble._dispatch_combined_email(base, strict=True)
