"""离线自动化测试：不访问网络，验证配置加载、解析、过滤、去重、分类、入库、渲染与健康检查。

运行：python3 -m unittest discover -s tests -v
"""

import html
import json
import sys
from datetime import datetime, timedelta, timezone
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))

import config  # noqa: E402
import fetcher  # noqa: E402
import pdf_exporter  # noqa: E402
import renderer  # noqa: E402
import summarizer  # noqa: E402
from storage import NewsStore  # noqa: E402

RSS_SAMPLE = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>t</title>
<item>
  <title>Vietnam central bank raises interest rate to curb inflation</title>
  <link>https://example.com/a1</link>
  <description><![CDATA[<img src="https://bcp.cdnchinhphu.vn/thumb_w/100/x.jpg"/>The State Bank of Vietnam raised its refinancing rate.]]></description>
  <pubDate>Mon, 30 Nov 2026 17:31:11 GMT+7</pubDate>
</item>
<item>
  <title>Prime Minister hosts welcome ceremony for Vanuatu Prime Minister</title>
  <link>https://example.com/a2</link>
  <description>Ceremony in Hanoi.</description>
  <pubDate>Mon, 30 Nov 2026 10:00:00 +0700</pubDate>
</item>
<item>
  <title>Vietnam Public Holidays 2027: Tet Dates and Employer Guide</title>
  <link>https://example.com/a3</link>
  <description>Holiday guide.</description>
  <pubDate>Mon, 30 Nov 2026 09:00:00 +0700</pubDate>
</item>
</channel></rss>"""

BING_SAMPLE = b"""<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0" xmlns:News="https://www.bing.com/news/search?q=x&amp;format=rss"><channel><title>b</title>
<item>
  <title>US proposes 35% tariff on Vietnam as trade deal talks continue</title>
  <link>http://www.bing.com/news/apiclick.aspx?ref=FexRss&amp;aid=&amp;tid=1&amp;url=https%3a%2f%2fwww.reuters.com%2fworld%2fvietnam-tariff&amp;c=1</link>
  <description>Washington proposed tariffs on Vietnamese goods.</description>
  <pubDate>Mon, 30 Nov 2026 08:00:00 GMT</pubDate>
  <News:Source>Reuters on MSN</News:Source>
  <News:Image>http://www.bing.com/th?id=ONUT.abc&amp;pid=News</News:Image>
</item>
</channel></rss>"""


class ConfigTests(unittest.TestCase):
    def test_settings_loaded_and_sources_valid(self):
        self.assertTrue(config.SOURCES, "至少应有一个启用的信源")
        ids = [s.id for s in config.SOURCES]
        self.assertEqual(len(ids), len(set(ids)), "信源 id 不能重复")
        for s in config.SOURCES:
            self.assertTrue(s.url.startswith("http"), s.id)
            self.assertIn(s.kind, config.VALID_SOURCE_TYPES)
            self.assertIn(s.category_hint, list(config.CATEGORIES) + ["mixed"], s.id)

    def test_invalid_source_type_rejected(self):
        with self.assertRaises(SystemExit):
            config.build_sources({"sources": [{"id": "x", "type": "unknown", "url": "https://a"}]})

    def test_duplicate_source_id_rejected(self):
        bad = {"sources": [{"id": "x", "type": "rss", "url": "https://a"}, {"id": "x", "type": "rss", "url": "https://b"}]}
        with self.assertRaises(SystemExit):
            config.build_sources(bad)


class FetcherTests(unittest.TestCase):
    def _source(self, kind="rss", strict=False):
        return config.NewsSource(id="t", name="测试源", url="https://x", lang="en", category_hint="mixed",
                                 priority=3, strict_vietnam_filter=strict, kind=kind)

    def test_rss_parse_filters_protocol_and_noise(self):
        with mock.patch.object(fetcher, "_http_get", return_value=(RSS_SAMPLE, "application/rss+xml")):
            _, items, err = fetcher._fetch_single_source(self._source())
        self.assertIsNone(err)
        titles = [i["raw_title"] for i in items]
        self.assertEqual(len(items), 1, titles)
        self.assertIn("central bank", titles[0])
        self.assertIn("/thumb_w/800/", items[0]["image_url"], "政府网缩略图应升级为高清图")
        self.assertTrue(items[0]["published_at"].startswith("2026-11-30T10:31"), "GMT+7 时区应正确换算为 UTC")
        # 实质性双边外事会谈应保留（归入对外外交），不再误杀
        self.assertTrue(
            fetcher._is_empirical_worthy(
                self._source(),
                "Vietnam Prime Minister holds talks with Singapore counterpart on strategic cooperation",
                "Both leaders discussed bilateral strategic partnership.",
                "VGP",
            )
        )

    def test_bing_parse_real_url_source_and_image(self):
        with mock.patch.object(fetcher, "_http_get", return_value=(BING_SAMPLE, "application/rss+xml")):
            _, items, err = fetcher._fetch_single_source(self._source(kind="bing_news", strict=True))
        self.assertIsNone(err)
        self.assertEqual(len(items), 1)
        it = items[0]
        self.assertEqual(it["url"], "https://www.reuters.com/world/vietnam-tariff")
        self.assertEqual(it["source_name"], "Reuters")
        self.assertTrue(it["image_url"].startswith("https://www.bing.com/th?id=ONUT.abc"))
        self.assertIn("w=800", it["image_url"])

    def test_dedupe_keeps_authority_and_borrows_image(self):
        items = [
            {"id": "1", "raw_title": "Vietnam expects to sign US trade deal to limit tariff hit", "priority": 7, "image_url": "", "published_at": "2026-11-30"},
            {"id": "2", "raw_title": "Vietnam expects to sign US trade deal, limiting tariff hit", "priority": 4, "image_url": "https://img/x.jpg", "published_at": "2026-11-30"},
        ]
        kept = fetcher._deduplicate_items(items)
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0]["id"], "1")
        self.assertEqual(kept[0]["image_url"], "https://img/x.jpg")

    def test_vietnam_filter_ignores_source_name(self):
        src = self._source(kind="google_news", strict=True)
        # 信源名带“越南”，但新闻正文与标题与越南无关，必须被过滤
        self.assertFalse(
            fetcher._is_empirical_worthy(src, "Is the Baloch Insurgency Fracturing Again?", "", "国际外媒越南政经")
        )
        self.assertTrue(
            fetcher._is_empirical_worthy(src, "Stavian inaugurates industrial cluster in Hung Yen", "", "VnExpress")
        )

    def test_vnn_signed_image_not_mutated_and_local_cache(self):
        vnn_url = "https://static-images.vnncdn.net/vps/a.jpg?width=260&s=VALID_SIG"
        self.assertEqual(fetcher._upgrade_image_url(vnn_url), vnn_url)
        fake_jpg = b"\xff\xd8\xff\xe0" + b"0" * 2048

        class _FakeResp:
            headers = {"Content-Type": "image/jpeg"}
            def read(self, n=-1):
                return fake_jpg
            def __enter__(self):
                return self
            def __exit__(self, *a):
                return False

        with tempfile.TemporaryDirectory() as tmp:
            img_dir = Path(tmp) / "images"
            with mock.patch("urllib.request.urlopen", return_value=_FakeResp()):
                cached = fetcher.localize_curated_images(
                    [{"id": "abc123", "url": "https://vietnamnet.vn/x", "image_url": vnn_url}],
                    img_dir,
                )
            self.assertEqual(cached["abc123"], "images/abc123.jpg")
            self.assertTrue((img_dir / "abc123.jpg").exists())

    def test_extract_body_falls_back_when_article_tag_is_short_sidebar(self):
        html_doc = """<html><body>
        <article><p>Short sidebar promo text here that is barely fifty characters long.</p></article>
        <div class="maincontent">
          <p>Vietnam State Bank announced a comprehensive package of interest rate measures to support credit growth across commercial banks in 2026.</p>
          <p>Commercial lenders including Vietcombank, BIDV, and LPBank lowered deposit rates by 20 to 40 basis points following the central bank directive.</p>
          <p>Analysts expect the policy shift to ease refinancing costs for domestic manufacturers and real estate developers over the coming two quarters.</p>
        </div>
        </body></html>"""
        body = fetcher._extract_body_from_html(html_doc)
        self.assertIn("comprehensive package", body)
        self.assertIn("\n\n", body)
        self.assertGreater(len(body), 300)

    def test_baochinhphu_pubdate_prefers_url_timestamp_and_us_format(self):
        # cn.baochinhphu.vn RSS 会把 pubDate 错填成当前时间，应从 URL 内嵌时间戳还原真实日期 2026-12-01
        iso_cn = fetcher._parse_pubdate(
            "Wed, 02 Dec 2026 10:09:30 GMT+7",
            "https://cn.baochinhphu.vn/test-116261201174612292.htm",
        )
        self.assertTrue(iso_cn.startswith("2026-12-01T10:46:12"), iso_cn)
        # en.baochinhphu.vn 使用 US 日期格式，应按越南时区 UTC+7 换算为 UTC
        iso_en = fetcher._parse_pubdate("12/2/2026 9:05:00 AM", "https://en.baochinhphu.vn/plain.htm")
        self.assertTrue(iso_en.startswith("2026-12-02T02:05:00"), iso_en)

    def test_bing_html_throttle_retries_once(self):
        side_effects = [
            (b"<!DOCTYPE html><html><body>Rate limited</body></html>", "text/html"),
            (BING_SAMPLE, "application/rss+xml"),
        ]
        with mock.patch.object(fetcher, "_http_get", side_effect=side_effects) as m_get, \
             mock.patch.object(fetcher.time, "sleep") as m_sleep:
            _, items, err = fetcher._fetch_single_source(self._source(kind="bing_news", strict=True))
        self.assertIsNone(err)
        self.assertEqual(len(items), 1)
        self.assertEqual(m_get.call_count, 2)
        self.assertEqual(m_sleep.call_count, 1)


class SummarizerTests(unittest.TestCase):
    def _a(self, title, hint="mixed", lang="en"):
        return {"id": title[:8], "raw_title": title, "raw_summary": "", "category_hint": hint, "source_name": "Reuters", "lang": lang}

    def test_heuristic_categories(self):
        cases = {
            "To Lam reshuffle deepens anti-corruption drive and National Assembly amends law": "politics",
            "US proposes 35% tariff on Vietnam footwear exports as GDP grows": "economy",
            "UNESCO recognizes Vietnam intangible cultural heritage festival": "culture",
            "Vietnam expands public healthcare insurance and university education reform": "society",
            "Vietnam launches carbon market to cut emissions and curb air pollution": "ecology",
            "Vietnam and Singapore foreign ministers hold talks to upgrade strategic partnership": "diplomacy",
            "Vietnam unveils homegrown submarine and weapons at International Defense Expo": "military",
        }
        for title, expected in cases.items():
            res = summarizer.process_heuristic(self._a(title))
            self.assertEqual(res["category"], expected, title)
            self.assertTrue(res["summary"])

    def test_no_llm_without_keys(self):
        with mock.patch.dict("os.environ", {}, clear=True):
            self.assertIsNone(summarizer.get_llm_config())

    def test_free_providers_autodetect(self):
        # GitHub Models 已停服：仅存在 GITHUB_ACTIONS + GITHUB_TOKEN 时不应启用 AI
        with mock.patch.dict("os.environ", {"GITHUB_ACTIONS": "true", "GITHUB_TOKEN": "t"}, clear=True):
            self.assertIsNone(summarizer.get_llm_config())

        # Google Gemini 免费版（AIza 前缀单密钥自动识别）
        with mock.patch.dict("os.environ", {"LLM_API_KEY": "AIzaSyTest123"}, clear=True):
            cfg = summarizer.get_llm_config()
        self.assertEqual(cfg["base_url"], "https://generativelanguage.googleapis.com/v1beta/openai")
        self.assertEqual(cfg["model"], "gemini-flash-latest")
        self.assertGreaterEqual(cfg["min_interval"], 5.0)

        # 硅基流动免费模型（SILICONFLOW_API_KEY 单密钥自动识别）
        with mock.patch.dict("os.environ", {"SILICONFLOW_API_KEY": "sk-sf-test"}, clear=True):
            cfg = summarizer.get_llm_config()
        self.assertEqual(cfg["base_url"], "https://api.siliconflow.cn/v1")
        self.assertEqual(cfg["model"], "Qwen/Qwen2.5-7B-Instruct")

        # Groq 免费版（gsk_ 前缀单密钥自动识别）
        with mock.patch.dict("os.environ", {"LLM_API_KEY": "gsk_test123"}, clear=True):
            cfg = summarizer.get_llm_config()
        self.assertEqual(cfg["base_url"], "https://api.groq.com/openai/v1")

    def test_verify_and_clean_numbers(self):
        # 合法换算（$30,000 -> 3万美元；1.000 USD -> 1000美元）应保留
        s1, ok1 = summarizer.verify_and_clean_numbers(
            "越南人均GDP到2045年有望达到3万美元。",
            "Vietnam GDP per capita could reach $30,000 by 2045.",
        )
        self.assertTrue(ok1)
        self.assertIn("3万", s1)
        s2, ok2 = summarizer.verify_and_clean_numbers(
            "加密资产交易满1000美元须履行客户识别义务。",
            "Giao dịch tài sản mã hóa từ 1.000 USD phải nhận biết khách hàng.",
        )
        self.assertTrue(ok2)
        self.assertIn("1000", s2)
        # 编造原文不存在的日期与涨幅应被剥离
        s3, ok3 = summarizer.verify_and_clean_numbers(
            "2026年11月30日越南发布赌场新规。预计带动板块上涨18.5%。",
            "New Regulations for Casino Business and Management in Vietnam.",
            fallback_title="越南发布赌场业务管理新规",
        )
        self.assertTrue(ok3)
        self.assertNotIn("18.5%", s3)
        self.assertNotIn("11月30日", s3)


class EndToEndOfflineTests(unittest.TestCase):
    def test_store_curate_render_and_health(self):
        import run as runmod

        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            store = NewsStore(tmp / "news.db")
            raw = []
            titles = [
                ("Vietnam National Assembly amends Land Law in governance reform", "politics"),
                ("US proposes 35% tariff on Vietnam exports", "economy"),
                ("UNESCO recognizes Vietnam intangible cultural heritage", "culture"),
                ("Vietnam expands universal healthcare and university education funding", "society"),
                ("Vietnam launches carbon market to curb industrial air pollution", "ecology"),
                ("Vietnam and Singapore hold bilateral diplomacy talks on ASEAN cooperation", "diplomacy"),
                ("Vietnam Navy unveils defense equipment at International Defense Expo", "military"),
            ]
            tz_cn = timezone(timedelta(hours=8))
            day1_dt = (datetime.now(tz_cn) - timedelta(days=1)).replace(hour=12, minute=0, second=0, microsecond=0)
            day1 = day1_dt.strftime("%Y-%m-%d")
            day2 = (day1_dt + timedelta(days=1)).strftime("%Y-%m-%d")
            day2_noon_utc = (day1_dt + timedelta(days=1)).astimezone(timezone.utc).isoformat()
            yesterday_late_utc = (day1_dt - timedelta(days=1)).replace(hour=23, minute=30).astimezone(timezone.utc).isoformat()

            for i, (t, hint) in enumerate(titles):
                pub_utc = (day1_dt - timedelta(minutes=i * 15)).astimezone(timezone.utc).isoformat()
                raw.append({"id": f"id{i}", "url": f"https://ex.com/{i}", "source_id": "t", "source_name": "Reuters",
                            "lang": "en", "raw_title": t, "raw_summary": "", "image_url": "",
                            "published_at": pub_utc, "category_hint": hint})
            # 额外插入一条昨晚 23:30 的新闻，严格当日模式下绝不能混入今天简报
            raw.append({"id": "old1", "url": "https://ex.com/old1", "source_id": "t", "source_name": "Reuters",
                        "lang": "en", "raw_title": "Yesterday Vietnam tariff update should be excluded", "raw_summary": "",
                        "image_url": "", "published_at": yesterday_late_utc, "category_hint": "economy"})
            self.assertEqual(store.upsert_raw_articles(raw), 8)
            pending = store.get_unprocessed("heuristic")
            for aid, res in summarizer.summarize_articles(pending).items():
                store.save_processed(aid, **{k: res[k] for k in ("is_relevant", "category", "title", "summary", "importance",
                                                                    "tags", "shock_level", "sentiment", "sentiment_score",
                                                                    "policy_flag", "entities")}, mode=res["mode"])
            curated = store.get_curated_articles(limit=24, issue_date=day1)
            self.assertEqual(len(curated), 7)
            self.assertNotIn("old1", [a["id"] for a in curated], "昨日新闻不得混入严格当日简报")
            self.assertEqual({a["category"] for a in curated}, set(config.CATEGORIES))

            # 跨语种同事件合并：中文 + 英文同时报道穆迪上调评级至 Ba1 应合并为 1 张多源卡片
            day1_now_utc = day1_dt.astimezone(timezone.utc).isoformat()
            store.upsert_raw_articles([
                {"id": "m1", "url": "https://ex.com/m1", "source_id": "t", "source_name": "Bloomberg",
                 "lang": "en", "raw_title": "Moody's upgrades Vietnam rating to Ba1", "raw_summary": "",
                 "image_url": "", "published_at": day1_now_utc, "category_hint": "economy"},
                {"id": "m2", "url": "https://ex.com/m2", "source_id": "t", "source_name": "新浪财经",
                 "lang": "zh", "raw_title": "穆迪将越南主权评级上调至Ba1", "raw_summary": "",
                 "image_url": "https://img/moody.jpg", "published_at": day1_now_utc, "category_hint": "economy"},
            ])
            for aid, res in summarizer.summarize_articles(store.get_unprocessed("heuristic")).items():
                store.save_processed(aid, **{k: res[k] for k in ("is_relevant", "category", "title", "summary", "importance",
                                                                    "tags", "shock_level", "sentiment", "sentiment_score",
                                                                    "policy_flag", "entities")}, mode=res["mode"])
            curated_merged = store.get_curated_articles(limit=24, issue_date=day1)
            moody_cards = [c for c in curated_merged if "ba1" in c["title"].lower() or "moody" in c["title"].lower() or "穆迪" in c["title"]]
            self.assertEqual(len(moody_cards), 1)
            self.assertEqual(moody_cards[0]["source_count"], 2)
            self.assertEqual(moody_cards[0]["image_url"], "https://img/moody.jpg")

            # 每期只放新增：当天重复刷新保持不变，第二天不再重复出现（含合并进来的同事件从属报道）
            shown_ids = [mid for a in curated_merged for mid in (a.get("merged_ids") or [a["id"]])]
            store.mark_shown(shown_ids, day1)
            self.assertEqual(len(store.get_curated_articles(limit=24, issue_date=day1)), 8)
            self.assertEqual(store.get_curated_articles(limit=24, issue_date=day2), [])
            # 第二天出现同一事件的另一家媒体报道 → 视为旧闻跟进，不再占位
            store.upsert_raw_articles([{"id": "dup1", "url": "https://other.com/x", "source_id": "t", "source_name": "Bloomberg",
                                        "lang": "en", "raw_title": "US proposes 35% tariff on Vietnam goods", "raw_summary": "",
                                        "image_url": "", "published_at": day2_noon_utc, "category_hint": "economy"}])
            for aid, res in summarizer.summarize_articles(store.get_unprocessed("heuristic")).items():
                store.save_processed(aid, **{k: res[k] for k in ("is_relevant", "category", "title", "summary", "importance",
                                                                    "tags", "shock_level", "sentiment", "sentiment_score",
                                                                    "policy_flag", "entities")}, mode=res["mode"])
            self.assertEqual(store.get_curated_articles(limit=24, issue_date=day2), [])

            store.save_fx_snapshot("2026-11-30", {"source": "Vietcombank", "as_of": "2026-11-30 08:00",
                                                  "rates": [{"code": "USD", "buy": 25900.0, "transfer": 25930.0, "sell": 26030.0}]})
            fx = store.get_fx_display()
            paths = renderer.write_outputs(tmp / "out", curated_merged, store.get_all_relevant_events(), [{"name": "t", "count": 5, "error": None}],
                                           llm_enabled=False, llm_model="", fx=fx, fx_series=store.get_fx_series())
            html_text = paths["html"].read_text(encoding="utf-8")
            self.assertIn(config.COUNTRY_CONFIG["title"], html_text)
            self.assertIn("USD/VND", html_text)
            self.assertIn("WORLD IN BRIEF", html_text)
            self.assertIn("今日速览", html_text)
            self.assertIn("story-card text-only", html_text)
            self.assertIn("readerModal", html_text)
            self.assertIn("中文全文", html_text)
            self.assertIn("中文译文", html_text)
            self.assertIn("双语对照", html_text)
            self.assertNotIn("mono-cover", html_text)
            self.assertIn("rel-src", html_text)
            self.assertIn("Bloomberg", html_text)
            self.assertIn("新浪财经", html_text)
            self.assertIn("下载今日 PDF", html_text)
            self.assertIn("openFromHash", html_text)
            archive_html = (tmp / "out" / "archive" / "index.html").read_text(encoding="utf-8")
            self.assertIn("往期简报存档", archive_html)
            if paths.get("pdf"):
                self.assertTrue(paths["pdf"].exists())
                self.assertIn("briefing_latest.pdf", html_text)
                self.assertIn("下载 PDF", archive_html)
            self.assertIn("event_date", paths["csv"].read_text(encoding="utf-8-sig").splitlines()[0])

            ok = runmod.evaluate_health(source_report=[{"name": "a", "count": 3, "error": None}], curated=curated,
                                        llm_enabled=False, pending_count=0, ai_done=0, fx_ok=True)
            self.assertEqual(ok["level"], "ok")
            bad = runmod.evaluate_health(source_report=[{"name": "a", "count": 0, "error": "timeout"}], curated=[],
                                         llm_enabled=False, pending_count=0, ai_done=0, fx_ok=False)
            self.assertEqual(bad["level"], "failed")

    def test_legacy_5cat_migration(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "legacy.db"
            store = NewsStore(db_path)
            old_ts = (datetime.now(timezone.utc) - timedelta(days=5)).isoformat()
            fresh_ts = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
            with store._connect() as conn:
                conn.execute(
                    "INSERT INTO articles (id, url, source_id, source_name, lang, raw_title, published_at, fetched_at, processed, processed_mode, is_relevant, category, title, summary) VALUES (?,?,?,?,?,?,?,?,1,'llm',1,?,?,?)",
                    ("hist1", "https://ex/1", "s", "R", "en", "Vietnam GDP grows", old_ts, old_ts, "macro_market", "GDP增长", "摘要"),
                )
                conn.execute(
                    "INSERT INTO articles (id, url, source_id, source_name, lang, raw_title, published_at, fetched_at, processed, processed_mode, is_relevant, category, title, summary) VALUES (?,?,?,?,?,?,?,?,1,'llm',1,?,?,?)",
                    ("hist2", "https://ex/2", "s", "R", "en", "To Lam reshuffle", old_ts, old_ts, "political_gov", "高层调整", "摘要"),
                )
                conn.execute(
                    "INSERT INTO articles (id, url, source_id, source_name, lang, raw_title, published_at, fetched_at, processed, processed_mode, is_relevant, category, title, summary) VALUES (?,?,?,?,?,?,?,?,1,'llm',1,?,?,?)",
                    ("fresh1", "https://ex/3", "s", "R", "en", "Fresh policy", fresh_ts, fresh_ts, "policy_reg", "新政", "摘要"),
                )
            # 重新初始化触发幂等迁移
            store2 = NewsStore(db_path)
            with store2._connect() as conn:
                rows = {r["id"]: dict(r) for r in conn.execute("SELECT id, category, processed FROM articles").fetchall()}
            self.assertEqual(rows["hist1"]["category"], "economy")
            self.assertEqual(rows["hist2"]["category"], "politics")
            self.assertEqual(rows["fresh1"]["processed"], 0)


class PdfExporterTests(unittest.TestCase):
    def _sample_articles(self, count: int):
        cats = list(config.CATEGORY_ORDER)
        out = []
        for i in range(count):
            cat = cats[i % len(cats)]
            out.append(
                {
                    "id": f"art{i:02d}",
                    "category": cat,
                    "title": f"越南央行与财政部联合推出第{i + 1}号资本市场与信贷增长新规（2026年实施）",
                    "summary": f"越南监管机构发布第{i + 1}项政策配套措施，明确银行信贷配额、企业债信息披露与外资持股上限改革时间表，影响胡志明市交易所估值定价。",
                    "source_name": "VnExpress 财经" if i % 2 == 0 else "Reuters",
                    "source_count": 2 if i % 5 == 0 else 1,
                    "published_at": "2026-12-05T02:15:00+00:00",
                    "shock_level": "high" if i < 3 else "medium",
                    "sentiment": "positive" if i % 3 == 0 else ("negative" if i % 3 == 1 else "neutral"),
                    "entities": ["SBV", "HOSE", "Vietcombank"],
                    "url": f"https://example.com/news/{i}",
                    "direct_url": f"https://example.com/news/{i}",
                }
            )
        return out

    def test_render_onepage_pdf_html_tiers(self):
        now = datetime(2026, 12, 5, 4, 0, 0, tzinfo=timezone.utc)
        fx = {"items": [{"code": "USD", "sell": 26280.0, "chg_pct": -0.27}, {"code": "CNY", "sell": 3974.1, "chg_pct": -0.42}]}
        h0 = pdf_exporter.render_onepage_pdf_html([], generated_at=now, fx=fx, site_url="https://ex.github.io/vb", issue_date="2026-12-05")
        self.assertIn("tier-empty", h0)
        self.assertIn("MORNING RESEARCH NOTE", h0)

        s6 = self._sample_articles(6)
        h6 = pdf_exporter.render_onepage_pdf_html(
            s6, generated_at=now, fx=fx, site_url="https://ex.github.io/vb/", issue_date="2026-12-05"
        )
        self.assertIn("tier-spacious", h6)
        self.assertNotIn("TOP CALL", h6)
        self.assertNotIn('<div class="lead-photo">', h6)
        self.assertIn("kpi-grid", h6)
        self.assertIn("sec-ribbon", h6)
        self.assertIn("cov-card", h6)
        self.assertIn("https://ex.github.io/vb/archive/2026-12-05.html#read-art00", h6)
        self.assertIn("USD / VND", h6)
        self.assertIn(">01<", h6)
        self.assertIn(">06<", h6)

        s24 = self._sample_articles(24)
        h24 = pdf_exporter.render_onepage_pdf_html(
            s24, generated_at=now, fx=fx, site_url="https://ex.github.io/vb/", issue_date="2026-12-05"
        )
        self.assertIn("tier-dense", h24)
        self.assertIn("ib-sidebar", h24)
        self.assertNotIn("TOP CALL", h24)
        self.assertIn(">01<", h24)
        self.assertIn(">24<", h24)
        for cat in config.CATEGORY_ORDER:
            self.assertIn(html.escape(config.CATEGORIES[cat]["en_kicker"]), h24)
        for art in s24:
            self.assertIn(art["title"], h24)
            self.assertIn(art["summary"], h24)

    def test_count_pdf_pages_handles_page_vs_pages(self):
        fake = b"%PDF-1.4\n1 0 obj << /Type /Pages /Kids [2 0 R] /Count 1 >> endobj\n2 0 obj << /Type /Page /Parent 1 0 R >> endobj\n"
        self.assertEqual(pdf_exporter.count_pdf_pages(fake), 1)
        self.assertEqual(pdf_exporter.count_pdf_pages(b"not a pdf"), 0)

    def test_export_real_24_item_pdf_is_strictly_one_page(self):
        if not pdf_exporter.find_browser_binary():
            self.skipTest("当前环境未安装 Chrome/Chromium，跳过真实 PDF 导出验证")
        now = datetime(2026, 12, 5, 4, 0, 0, tzinfo=timezone.utc)
        fx = {
            "items": [
                {"code": "USD", "sell": 26280.0, "chg_pct": -0.27},
                {"code": "CNY", "sell": 3974.1, "chg_pct": -0.42},
                {"code": "EUR", "sell": 28906.45, "chg_pct": -0.34},
            ]
        }
        tiny_png = (
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
            b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00"
            b"\x03\x01\x01\x00\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82"
        )
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            (tmp_path / "images").mkdir()
            (tmp_path / "images" / "art00.png").write_bytes(tiny_png)

            for count in (6, 24):
                arts = self._sample_articles(count)
                arts[0]["local_image"] = "images/art00.png"
                html_file = tmp_path / f"briefing_{count}.html"
                pdf_file = tmp_path / f"briefing_{count}.pdf"
                html_file.write_text(
                    pdf_exporter.render_onepage_pdf_html(
                        arts, generated_at=now, fx=fx, site_url="https://ex.github.io/vb/",
                        issue_date="2026-12-05", output_dir=tmp_path
                    ),
                    encoding="utf-8",
                )
                ok = pdf_exporter.export_html_to_pdf(html_file, pdf_file)
                self.assertTrue(ok, f"Chrome Headless 应成功导出 {count} 条单页 PDF")
                pdf_bytes = pdf_file.read_bytes()
                self.assertTrue(pdf_bytes.startswith(b"%PDF"))
                self.assertGreater(len(pdf_bytes), 5000)
                self.assertEqual(pdf_exporter.count_pdf_pages(pdf_bytes), 1, f"{count} 条投行晨报 PDF 必须严格控制在 1 页内")


class MultiCountryAseanTests(unittest.TestCase):
    def tearDown(self):
        # 始终恢复默认激活国家为越南，防止影响其他测试用例
        config.activate_country("vn")

    def test_all_11_asean_country_configs_are_valid(self):
        self.assertEqual(len(config.ASEAN_COUNTRIES), 11)
        expected_codes = {"vn", "id", "th", "my", "sg", "ph", "kh", "la", "mm", "bn", "tl"}
        self.assertEqual(set(config.ASEAN_COUNTRY_CODES), expected_codes)

        for code in config.ASEAN_COUNTRY_CODES:
            cfg = config.activate_country(code)
            self.assertEqual(cfg["code"], code)
            self.assertTrue(cfg["name_zh"], code)
            self.assertTrue(cfg["currency"], code)
            self.assertTrue(config.SOURCES, f"{code} 至少应有一个信源")
            ids = [s.id for s in config.SOURCES]
            self.assertEqual(len(ids), len(set(ids)), f"{code} 信源 id 重复")
            for s in config.SOURCES:
                self.assertTrue(s.url.startswith("http"), f"{code}:{s.id}")
                self.assertIn(s.kind, config.VALID_SOURCE_TYPES, f"{code}:{s.id}")
                self.assertIn(s.category_hint, list(config.CATEGORIES) + ["mixed"], f"{code}:{s.id}")
            self.assertTrue(config.COUNTRY_KEYWORDS, f"{code} 缺少国家关键词")
            self.assertTrue(config.ENTITY_PATTERNS, f"{code} 缺少实体模式")
            self.assertTrue(config.get_country_glossary(), f"{code} 缺少术语表")

    def test_rel_site_href_paths(self):
        self.assertEqual(config.rel_site_href("", "asean", "index.html"), "asean/index.html")
        self.assertEqual(config.rel_site_href("", "countries/id", "index.html"), "countries/id/index.html")
        self.assertEqual(config.rel_site_href("countries/id", "", "index.html"), "../../index.html")
        self.assertEqual(config.rel_site_href("countries/id", "countries/th", "index.html"), "../th/index.html")
        self.assertEqual(config.rel_site_href("countries/id/archive", "asean", "index.html"), "../../../asean/index.html")
        self.assertEqual(config.rel_site_href("asean", "", "index.html"), "../index.html")

    def test_multi_country_fx_per_base_and_usd_official(self):
        import indicators

        fake_table = (
            "OpenER",
            "2026-12-05 00:02 UTC",
            {"USD": 1.0, "IDR": 18400.0, "CNY": 7.25, "EUR": 0.95, "JPY": 150.0, "AUD": 1.54, "SGD": 1.30},
        )
        with mock.patch.object(indicators, "_fetch_usd_rates_table", return_value=fake_table):
            id_fx = indicators.fetch_country_fx({"code": "id", "currency": "IDR", "fx_quote_mode": "per_base"})
            self.assertIsNotNone(id_fx)
            self.assertEqual(id_fx["currency"], "IDR")
            by_code = {r["code"]: r["sell"] for r in id_fx["rates"]}
            self.assertAlmostEqual(by_code["USD"], 18400.0, places=2)
            self.assertAlmostEqual(by_code["CNY"], 18400.0 / 7.25, places=2)

            tl_fx = indicators.fetch_country_fx({"code": "tl", "currency": "USD", "fx_quote_mode": "usd_official"})
            self.assertIsNotNone(tl_fx)
            self.assertEqual(tl_fx["currency"], "USD")
            tl_codes = [r["code"] for r in tl_fx["rates"]]
            self.assertEqual(tl_codes, ["EUR", "AUD", "SGD", "CNY"])
            self.assertAlmostEqual(tl_fx["rates"][0]["sell"], 1.0 / 0.95, places=4)

        self.assertEqual(indicators.format_fx_value(18416.95), "18,416.95")
        self.assertEqual(indicators.format_fx_value(1.2953), "1.2953")

    def test_sidebar_and_asean_assemble_end_to_end(self):
        import assemble

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            now = datetime.now(timezone.utc)
            samples = {
                "vn": ("越南央行维持信贷配额并发布新规", "VND", 26280.0),
                "id": ("印尼央行维持基准利率以稳住印尼盾汇率", "IDR", 18416.95),
                "tl": ("东帝汶议会审议东盟入盟后2026财年预算案", "USD", 1.0526),
            }
            for code, (title, ccy, fx_val) in samples.items():
                config.activate_country(code)
                out_dir = config.get_country_paths(code, base)["output"]
                art = {
                    "id": f"{code}001",
                    "category": "politics",
                    "title": title,
                    "raw_title": title,
                    "summary": f"{title}，供跨国金融实证事件研究使用。",
                    "source_name": "Reuters",
                    "lang": "en",
                    "url": f"https://example.com/{code}/1",
                    "direct_url": f"https://example.com/{code}/1",
                    "published_at": now.isoformat(),
                    "importance": 5,
                    "shock_level": "high",
                    "sentiment": "neutral",
                    "sentiment_score": 0.0,
                    "policy_flag": True,
                    "entities": [code.upper()],
                    "tags": ["监管"],
                    "processed_mode": "llm",
                }
                fx_code = "EUR" if ccy == "USD" else "USD"
                fx_obj = {
                    "source": "Vietcombank" if code == "vn" else "OpenER",
                    "as_of": "2026-12-05 08:00",
                    "currency": ccy,
                    "items": [{"code": fx_code, "sell": fx_val, "chg_pct": -0.15}],
                }
                fx_series = [{"snap_date": "2026-12-05", "as_of": "2026-12-05 08:00", "source": fx_obj["source"], "code": fx_code, "buy": fx_val, "transfer": fx_val, "sell": fx_val}]
                paths = renderer.write_outputs(
                    out_dir, [art], [art], [{"name": "t", "count": 1, "error": None}],
                    llm_enabled=True, llm_model="test", fx=fx_obj, fx_series=fx_series,
                    site_url="https://ex.github.io/asean/", skip_pdf=True,
                )
                page_html = paths["html"].read_text(encoding="utf-8")
                self.assertIn("countrySidebar", page_html)
                self.assertIn("东盟全景总览", page_html)
                self.assertIn("东帝汶", page_html)
                self.assertIn("asean_11_countries_latest.pdf", page_html)
                self.assertIn("11国合集PDF", page_html)
                self.assertIn(f"{fx_code}/{ccy}", page_html)

            res = assemble.assemble_asean(base, site_url="https://ex.github.io/asean/", skip_pdf=True)
            self.assertEqual(res["total_curated"], 3)
            self.assertEqual(res["total_high_shocks"], 3)
            self.assertEqual(res["total_panel_events"], 3)
            overview_html = res["overview_html"].read_text(encoding="utf-8")
            self.assertIn("东盟 11 国国别动态总览", overview_html)
            self.assertIn("countrySidebar", overview_html)
            self.assertIn("东帝汶议会审议", overview_html)
            self.assertIn("11国合集", overview_html)
            combined_print = (base / "output" / "asean" / "asean_11_countries_print.html").read_text(encoding="utf-8")
            self.assertEqual(combined_print.count('class="sheet '), 11)
            self.assertIn(" · 1/11<", combined_print)
            self.assertIn(" · 11/11<", combined_print)
            panel_csv = res["panel_csv"].read_text(encoding="utf-8-sig")
            self.assertIn("country_code,country_zh,country_en,event_date", panel_csv.splitlines()[0])
            self.assertIn("ID,印尼,Indonesia", panel_csv)
            self.assertIn("TL,东帝汶,Timor-Leste", panel_csv)

    def test_export_real_11_country_combined_pdf_is_strictly_11_pages(self):
        if not pdf_exporter.find_browser_binary():
            self.skipTest("当前环境未安装 Chrome/Chromium，跳过 11 页合集 PDF 导出验证")
        now = datetime(2026, 12, 6, 10, 0, 0, tzinfo=timezone.utc)
        sample_helper = PdfExporterTests()
        counts_by_idx = [24, 16, 12, 8, 24, 10, 6, 4, 8, 0, 5]
        pages = []
        for idx, c in enumerate(config.ASEAN_COUNTRIES):
            meta = config.get_country_site_meta(c["code"])
            cnt = counts_by_idx[idx]
            arts = sample_helper._sample_articles(cnt) if cnt else []
            fx_code = "EUR" if meta["currency"] == "USD" else "USD"
            pages.append(
                {
                    "code": c["code"],
                    "articles": arts,
                    "fx": {
                        "currency": meta["currency"],
                        "source": meta["fx_source_label"],
                        "items": [{"code": fx_code, "sell": 25000.0 if idx == 0 else 10.5, "chg_pct": -0.15}],
                    },
                    "site_url": f"https://ex.github.io/vb/{c['output_subdir']}/" if c["output_subdir"] else "https://ex.github.io/vb/",
                    "issue_date": "2026-12-06",
                    "country_cfg": meta,
                    "empty_country_label": c["name_zh"],
                    "badge_label": f"东盟11国合集 · {idx + 1}/11",
                }
            )
        html_doc = pdf_exporter.render_multipage_pdf_html(pages, generated_at=now, issue_date="2026-12-06")
        self.assertNotIn("{{", html_doc)
        self.assertNotIn("}}", html_doc)
        self.assertEqual(html_doc.count('class="sheet '), 11)
        self.assertIn("越南国别动态每日简报", html_doc)
        self.assertIn("东帝汶国别动态每日简报", html_doc)
        self.assertIn(" · 1/11<", html_doc)
        self.assertIn(" · 11/11<", html_doc)

        with tempfile.TemporaryDirectory() as tmp:
            html_file = Path(tmp) / "asean11.html"
            pdf_file = Path(tmp) / "asean11.pdf"
            html_file.write_text(html_doc, encoding="utf-8")
            ok = pdf_exporter.export_html_to_pdf(html_file, pdf_file, timeout=60, expected_pages=11)
            self.assertTrue(ok, "Chrome Headless 应成功导出严格 11 页东盟合集 PDF")
            data = pdf_file.read_bytes()
            self.assertEqual(pdf_exporter.count_pdf_pages(data), 11, "11 国合集 PDF 必须严格等于 11 页（一国一页）")


class CombinedEmailNotifierTests(unittest.TestCase):
    def test_resolve_smtp_endpoint_auto_inference(self):
        import notifier

        self.assertEqual(notifier._resolve_smtp_endpoint("", "", "alice@qq.com"), ("smtp.qq.com", 465))
        self.assertEqual(notifier._resolve_smtp_endpoint("", "", "bob@foxmail.com"), ("smtp.qq.com", 465))
        self.assertEqual(notifier._resolve_smtp_endpoint("", "", "carol@163.com"), ("smtp.163.com", 465))
        self.assertEqual(notifier._resolve_smtp_endpoint("", "", "dave@outlook.com"), ("smtp.office365.com", 587))
        self.assertEqual(notifier._resolve_smtp_endpoint("smtp.custom.cn", "587", "x@custom.cn"), ("smtp.custom.cn", 587))

    def test_build_and_send_combined_email_with_pdf_attachment(self):
        import os
        import smtplib
        import notifier

        manifest = {
            "issue_date": "2026-12-06",
            "total_curated": 188,
            "total_high_shocks": 14,
            "countries": {
                "vn": {
                    "curated_count": 24,
                    "high_shocks": 3,
                    "top_headline": "越南央行维持信贷增长配额并引导房贷利率下行",
                    "flagship_fx": {"pair": "USD/VND", "sell_fmt": "26,280.00"},
                }
            },
        }
        with tempfile.TemporaryDirectory() as tmp:
            pdf_file = Path(tmp) / "asean_11_countries_latest.pdf"
            pdf_file.write_bytes(b"%PDF-1.4\n%fake-11-page-pdf\n%%EOF\n")

            msg = notifier.build_asean_combined_email_message(
                pdf_path=pdf_file,
                manifest=manifest,
                sender_user="sender@qq.com",
                recipients=["dest@163.com"],
                site_url="https://ex.github.io/vb/",
            )
            self.assertIn("2026-12-06", msg["Subject"])
            self.assertIn("11页", msg["Subject"])
            self.assertIn("sender@qq.com", msg["From"])
            wire_from = next(ln for ln in msg.as_string().splitlines() if ln.startswith("From:"))
            self.assertTrue(wire_from.isascii(), f"SMTP 传输层 From 头必须纯 ASCII RFC-2047：{wire_from}")
            self.assertIn("<sender@qq.com>", wire_from)
            self.assertIn("=?utf-8?", wire_from.lower())
            atts = list(msg.iter_attachments())
            self.assertEqual(len(atts), 1)
            self.assertEqual(atts[0].get_content_type(), "application/pdf")
            self.assertEqual(atts[0].get_filename(), "东盟11国国别动态合集_2026-12-06.pdf")
            self.assertTrue(atts[0].get_payload(decode=True).startswith(b"%PDF-1.4"))

            # 未配置环境变量时应安全跳过
            with mock.patch.dict(os.environ, {"SMTP_USER": "", "SMTP_PASS": "", "MAIL_TO": ""}, clear=False):
                skipped = notifier.send_asean_combined_email(pdf_path=pdf_file, manifest=manifest)
                self.assertEqual(skipped["status"], "skipped")

            # Mock SMTP_SSL 发送，并验证兼容 QQ 邮箱 quit() 偶发断连
            fake_srv = mock.MagicMock()
            fake_srv.send_message.return_value = {}
            fake_srv.quit.side_effect = smtplib.SMTPServerDisconnected("bye")
            env = {
                "SMTP_HOST": "",
                "SMTP_PORT": "",
                "SMTP_USER": "sender@qq.com",
                "SMTP_PASS": "authcode16chars",
                "MAIL_TO": "dest@163.com",
                "SITE_URL": "https://ex.github.io/vb/",
            }
            with mock.patch.dict(os.environ, env, clear=False), mock.patch.object(smtplib, "SMTP_SSL", return_value=fake_srv) as m_ssl:
                res = notifier.send_asean_combined_email(pdf_path=pdf_file, manifest=manifest)
                self.assertEqual(res["status"], "sent")
                m_ssl.assert_called_once()
                self.assertEqual(m_ssl.call_args[0][0], "smtp.qq.com")
                self.assertEqual(m_ssl.call_args[0][1], 465)
                fake_srv.login.assert_called_once_with("sender@qq.com", "authcode16chars")
                fake_srv.send_message.assert_called_once()


if __name__ == "__main__":
    unittest.main()
