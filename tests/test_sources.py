import sys
from pathlib import Path
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import config
import fetcher


class Sources(unittest.TestCase):
    def setUp(self):
        self.addCleanup(config.activate_country, config.ACTIVE_COUNTRY_CODE)
        config.activate_country("bn")

    def test_local_timestamp_and_missing_date(self):
        src = next(s for s in config.SOURCES if s.kind == "pelita")
        card = '<div class="views-field views-field-title node-title"><a href="/berita/nasional/abc">News</a></div>'
        page = card + card.replace("abc", "xyz") + '<time datetime="2025-01-02T00:15:00+08:00">'
        with patch.object(fetcher, "_http_get", return_value=(page.encode(), "")):
            _, items, error = fetcher._fetch_single_source(src)
        self.assertIsNone(error)
        self.assertEqual(len(items), 1)
        self.assertTrue(items[0]["url"].endswith("/xyz"))
        self.assertEqual(items[0]["published_at"], "2025-01-01T16:15:00+00:00")

    def test_drift(self):
        with self.assertRaises(ValueError):
            fetcher._pelita_feed("<html>Changed template</html>")

    def test_noise(self):
        src = next(s for s in config.SOURCES if s.id == "bn_daily")
        for pub in ("Flightradar24", "Transfermarkt"):
            self.assertFalse(fetcher._is_empirical_worthy(src, "Brunei International", "", pub))

    def test_delayed_retry(self):
        for code, delay, expected in [(429,"3",2),(503,"1",2),(429,"120",1),(451,"1",1)]:
            error = HTTPError("https://example.org",code,"error",{"Retry-After":delay},None)
            with patch.object(fetcher.urllib.request, "urlopen",side_effect=error) as get, patch.object(fetcher.time,"sleep") as sleep:
                with self.assertRaises(HTTPError):
                    fetcher._http_get("https://example.org")
                self.assertEqual(get.call_count, expected)
                self.assertEqual(sleep.call_count, expected-1)

    def test_independent_substitute(self):
        config.activate_country("th")
        src = next(s for s in config.SOURCES if s.id == "bangkokpost_biz")
        for records in ([], [{"id":"a","raw_title":"Thai GDP","published_at":"2025-01-01T00:00:00+00:00"}]):
            with patch.object(fetcher,"SOURCES",[src]), patch.object(fetcher,"_fetch_single_source",
                side_effect=[(src,[],"HTTP 451"),(src.fallback,records,None)]):
                items, report = fetcher.fetch_country_news()
            self.assertEqual(report[0]["primary_error"],"HTTP 451")
            self.assertEqual(report[0]["actual_source"],"Thailand Business News")
            self.assertEqual(bool(report[0]["error"]),not records)
            self.assertEqual(len(items),len(records))
