import sys
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import google_news as g


class SourceRecovery(unittest.TestCase):
    article = dict(raw_title="Cambodia investment news", published_at="2025-03-02T17:30:00Z")
    head = '<meta property="og:title" content="Cambodia investment news">'

    def test_dates_are_compared_in_beijing(self):
        tag = '<meta property="article:published_time" content="{}">'
        for d, rejected in (("2025-03-02T15:59:00Z", True), ("2025-03-03T01:30:00+08:00", False)):
            self.assertEqual(bool(g.extract(self.head+tag.format(d), self.article).get("exclude")), rejected)

    def test_no_title_or_login_text(self):
        for t in ["Cambodia investment news", "Please subscribe to read our stories and interviews"]:
            self.assertNotIn("body_text", g.extract(self.head+f'<meta name="description" content="{t}">', self.article))

    def test_lead(self):
        lead = "The agreement includes funding for two new factories."
        page = self.head + f'<meta name="description" content="{lead}">'
        self.assertEqual(g.extract(page, self.article)["body_text"], lead)
        self.assertNotIn("body_text",g.extract(page,dict(self.article,raw_title="Unrelated report")))

    def test_channel_requires_title_and_id(self):
        page = ('<div data-post="khmertimesbreakingnews/123"><div class="tgme_widget_message_text">'
                'Cambodia investment news<br>Two factories will open in the capital next year.'
                '<br><a href="https://www.khmertimeskh.com/?p=2077893">READ</a></div>')
        url = "https://www.khmertimeskh.com/502077893/story/"
        self.assertIn("body_text",g.channel_lead(page,url,self.article["raw_title"]))
        self.assertFalse(g.channel_lead(page,url,"other title"))
        self.assertFalse(g.channel_lead(page,url.replace("893","890"),self.article["raw_title"]))

    @patch.object(g,"fetch",side_effect=TimeoutError)
    def test_no_network_fallback_to_different_article(self, mock):
        self.assertNotIn("body_text",g.recover(dict(url="https://news.google.com/rss/articles/abcdefghijk")))
