"""金融实证版 SQLite 持久化层：缓存新闻、实证标签并持续沉淀历史事件库。"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from config import (
    CATEGORY_ORDER,
    CATEGORY_QUOTAS,
    COUNTRY_CONFIG,
    COUNTRY_STOP_WORDS,
    COUNTRY_TIER1_PUBLISHERS,
)

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS articles (
    id TEXT PRIMARY KEY,
    url TEXT NOT NULL,
    source_id TEXT NOT NULL,
    source_name TEXT NOT NULL,
    lang TEXT NOT NULL,
    raw_title TEXT NOT NULL,
    raw_summary TEXT DEFAULT '',
    image_url TEXT DEFAULT '',
    published_at TEXT DEFAULT '',
    fetched_at TEXT NOT NULL,
    category_hint TEXT DEFAULT 'mixed',
    processed INTEGER DEFAULT 0,
    processed_mode TEXT DEFAULT '',
    is_relevant INTEGER DEFAULT 1,
    category TEXT DEFAULT 'economy',
    title TEXT DEFAULT '',
    summary TEXT DEFAULT '',
    importance INTEGER DEFAULT 3,
    tags_json TEXT DEFAULT '[]',
    shock_level TEXT DEFAULT 'low',
    sentiment TEXT DEFAULT 'neutral',
    sentiment_score REAL DEFAULT 0.0,
    policy_flag INTEGER DEFAULT 0,
    entities_json TEXT DEFAULT '[]',
    first_shown_date TEXT DEFAULT NULL,
    body_text TEXT DEFAULT '',
    summary_basis TEXT DEFAULT 'snippet',
    detail_zh TEXT DEFAULT '',
    resolved_url TEXT DEFAULT '',
    body_zh TEXT DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_articles_published ON articles(published_at DESC);
CREATE INDEX IF NOT EXISTS idx_articles_category ON articles(category);

CREATE TABLE IF NOT EXISTS fx_rates (
    snap_date TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    source TEXT NOT NULL,
    as_of TEXT DEFAULT '',
    code TEXT NOT NULL,
    buy REAL,
    transfer REAL,
    sell REAL,
    PRIMARY KEY (snap_date, source, code)
);
"""

MIGRATION_COLUMNS = [
    ("shock_level", "TEXT DEFAULT 'low'"),
    ("sentiment", "TEXT DEFAULT 'neutral'"),
    ("sentiment_score", "REAL DEFAULT 0.0"),
    ("policy_flag", "INTEGER DEFAULT 0"),
    ("entities_json", "TEXT DEFAULT '[]'"),
    ("first_shown_date", "TEXT DEFAULT NULL"),  # 首次出现在某一期简报的日期（北京时间），用于“每期只放新增”
    ("body_text", "TEXT DEFAULT ''"),
    ("summary_basis", "TEXT DEFAULT 'snippet'"),  # fulltext | snippet
    ("detail_zh", "TEXT DEFAULT ''"),             # JSON list of grounded Chinese key-points for in-site reader
    ("resolved_url", "TEXT DEFAULT ''"),          # 解包后的真实原网站直链（替代 news.google.com 跳转链接）
    ("body_zh", "TEXT DEFAULT ''"),               # 全文逐段中文翻译（免梯子站内阅读窗）
]


class NewsStore:
    def __init__(self, db_path: Path):
        self.selection_changes = []
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(SCHEMA_SQL)
            existing = {r["name"] for r in conn.execute("PRAGMA table_info(articles)").fetchall()}
            for col_name, col_def in MIGRATION_COLUMNS:
                if col_name not in existing:
                    conn.execute(f"ALTER TABLE articles ADD COLUMN {col_name} {col_def}")
            # 从旧 5 维（policy_reg/trade_fdi/macro_market/political_gov/corp_credit）平滑升级至 7 大国别分类：
            # 1) 近 30 小时内仍为旧分类的活跃稿件重置为待重新 AI 分类（以便当日立即覆盖 7 大领域）
            cutoff_30h = (datetime.now(timezone.utc) - timedelta(hours=30)).isoformat()
            legacy_cats = "('policy_reg', 'trade_fdi', 'macro_market', 'political_gov', 'corp_credit', 'finance')"
            conn.execute(
                f"""
                UPDATE articles
                SET processed = 0, processed_mode = '', is_relevant = 1, first_shown_date = NULL
                WHERE category IN {legacy_cats} AND published_at >= ?
                """,
                (cutoff_30h,),
            )
            # 2) 更早的历史沉淀数据直接映射为对应新分类，保证历史 CSV 与归档数据零丢失且幂等
            conn.execute(
                """
                UPDATE articles
                SET category = CASE
                    WHEN category = 'political_gov' THEN 'politics'
                    WHEN category = 'policy_reg' AND (
                        lower(raw_title) LIKE '%national assembly%'
                        OR lower(raw_title) LIKE '%law%'
                        OR lower(raw_title) LIKE '%decree%'
                        OR lower(raw_title) LIKE '%court%'
                        OR lower(raw_title) LIKE '%governance%'
                        OR raw_title LIKE '%国会%'
                        OR raw_title LIKE '%立法%'
                        OR raw_title LIKE '%法案%'
                        OR raw_title LIKE '%法治%'
                    ) THEN 'politics'
                    ELSE 'economy'
                END
                WHERE category IN ('policy_reg', 'trade_fdi', 'macro_market', 'political_gov', 'corp_credit', 'finance')
                  AND (published_at < ? OR published_at = '' OR published_at IS NULL)
                """,
                (cutoff_30h,),
            )

    def upsert_raw_articles(self, items: List[Dict[str, Any]]) -> int:
        now = datetime.now(timezone.utc).isoformat()
        inserted = 0
        with self._connect() as conn:
            for item in items:
                cur = conn.execute("SELECT id, image_url FROM articles WHERE id = ?", (item["id"],))
                row = cur.fetchone()
                if row is None:
                    conn.execute(
                        """
                        INSERT INTO articles (
                            id, url, source_id, source_name, lang,
                            raw_title, raw_summary, image_url, published_at,
                            fetched_at, category_hint
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            item["id"],
                            item["url"],
                            item["source_id"],
                            item["source_name"],
                            item["lang"],
                            item["raw_title"],
                            item["raw_summary"],
                            item["image_url"],
                            item["published_at"],
                            now,
                            item["category_hint"],
                        ),
                    )
                    inserted += 1
                elif not row["image_url"] and item.get("image_url"):
                    conn.execute(
                        "UPDATE articles SET image_url = ? WHERE id = ?",
                        (item["image_url"], item["id"]),
                    )
        return inserted

    def get_unprocessed(self, target_mode: str, limit: int = 80) -> List[Dict[str, Any]]:
        fresh_cutoff = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()
        with self._connect() as conn:
            if target_mode == "llm":
                rows = conn.execute(
                    """
                    SELECT * FROM articles
                    WHERE processed = 0 OR processed_mode != 'llm'
                    ORDER BY
                        CASE
                            WHEN first_shown_date IS NOT NULL THEN 2
                            WHEN published_at >= ? THEN 1
                            ELSE 0
                        END DESC,
                        published_at DESC
                    LIMIT ?
                    """,
                    (fresh_cutoff, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT * FROM articles
                    WHERE processed = 0
                    ORDER BY published_at DESC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
        return [dict(r) for r in rows]

    def save_processed(
        self,
        article_id: str,
        *,
        mode: str,
        is_relevant: bool,
        category: str,
        title: str,
        summary: str,
        importance: int,
        tags: List[str],
        shock_level: str,
        sentiment: str,
        sentiment_score: float,
        policy_flag: bool,
        entities: List[str],
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE articles
                SET processed = 1,
                    processed_mode = ?,
                    is_relevant = ?,
                    category = ?,
                    title = ?,
                    summary = ?,
                    importance = ?,
                    tags_json = ?,
                    shock_level = ?,
                    sentiment = ?,
                    sentiment_score = ?,
                    policy_flag = ?,
                    entities_json = ?
                WHERE id = ?
                """,
                (
                    mode,
                    1 if is_relevant else 0,
                    category,
                    title,
                    summary,
                    max(1, min(5, int(importance))),
                    json.dumps(tags, ensure_ascii=False),
                    shock_level,
                    sentiment,
                    round(float(sentiment_score), 2),
                    1 if policy_flag else 0,
                    json.dumps(entities, ensure_ascii=False),
                    article_id,
                ),
            )

    def _hydrate(self, row: sqlite3.Row) -> Dict[str, Any]:
        d = dict(row)
        for field_in, field_out in (("tags_json", "tags"), ("entities_json", "entities")):
            try:
                d[field_out] = json.loads(d.get(field_in) or "[]")
            except json.JSONDecodeError:
                d[field_out] = []
        try:
            raw_pts = json.loads(d.get("detail_zh") or "[]")
            d["detail_points"] = [str(x).strip() for x in raw_pts if str(x).strip()] if isinstance(raw_pts, list) else []
        except json.JSONDecodeError:
            d["detail_points"] = []
        d["direct_url"] = (d.get("resolved_url") or "").strip() or d["url"]
        d["policy_flag"] = bool(d.get("policy_flag"))
        return d

    def get_curated_articles(
        self,
        *,
        limit: int = 24,
        include_vi_without_llm: bool = False,
        llm_enabled: bool = False,
        issue_date: Optional[str] = None,
        recent_days: int = 3,
    ) -> List[Dict[str, Any]]:
        """生成某一期（issue_date，北京时间日期）的严格当日精选：
        - 严格只收录北京时间当天（issue_date 00:00:00 至 23:59:59）发布的新闻，宁缺毋滥、绝不拿往日旧闻凑数；
        - 同一天多次刷新（如 08:30 / 12:00 / 18:00）持续纳入当日新增，并排除往期已展示事件；
        - 与最近 recent_days 天已展示事件高度相似的报道视为“旧闻跟进”，不重复占位；
        - 在 5 个实证维度之间均衡，优先高冲击与权威来源。
        """
        tz_cn = timezone(timedelta(hours=8))
        issue_date = issue_date or datetime.now(tz_cn).strftime("%Y-%m-%d")
        day_start_cn = datetime.strptime(issue_date, "%Y-%m-%d").replace(tzinfo=tz_cn)
        day_end_cn = day_start_cn + timedelta(days=1)
        start_utc = day_start_cn.astimezone(timezone.utc).isoformat()
        end_utc = day_end_cn.astimezone(timezone.utc).isoformat()
        recent_start = (datetime.strptime(issue_date, "%Y-%m-%d") - timedelta(days=recent_days)).strftime("%Y-%m-%d")
        with self._connect() as conn:
            recent_titles = [
                r["title"]
                for r in conn.execute(
                    "SELECT title FROM articles WHERE first_shown_date IS NOT NULL AND first_shown_date < ? AND first_shown_date >= ?",
                    (issue_date, recent_start),
                ).fetchall()
            ]
            rows = conn.execute(
                """
                SELECT * FROM articles
                WHERE processed = 1 AND is_relevant = 1
                  AND (first_shown_date IS NULL OR first_shown_date = ?)
                  AND published_at >= ? AND published_at < ?
                  AND julianday(published_at) <= julianday(fetched_at)
                  AND julianday(fetched_at) <= julianday('now')
                ORDER BY
                    CASE shock_level WHEN 'high' THEN 3 WHEN 'medium' THEN 2 ELSE 1 END DESC,
                    importance DESC,
                    CASE WHEN image_url != '' THEN 1 ELSE 0 END DESC,
                    published_at DESC
                LIMIT 300
                """,
                (issue_date, start_utc, end_utc),
            ).fetchall()

        pool: List[Dict[str, Any]] = []
        for r in rows:
            d = self._hydrate(r)
            is_local_lang = d["lang"] not in ("en", "zh")
            if not llm_enabled and not include_vi_without_llm and is_local_lang and d["processed_mode"] != "llm":
                continue
            pool.append(d)

        import re

        # AI 模式下保证页面统一中文：优先展示已译为中文的条目，未翻译的外文条目仅在数量不足时补位
        if llm_enabled:
            chinese_ready = [
                d for d in pool
                if (d["processed_mode"] == "llm" or d["lang"] == "zh")
                and re.search(r"[\u4e00-\u9fff]", d.get("title") or "")
            ]
            if len(chinese_ready) >= limit:
                pool = chinese_ready
            else:
                pool = chinese_ready + [d for d in pool if d not in chinese_ready and d["lang"] in ("en", "zh")]

        # 展示前跨语种事件合并：结合标题语义 token + 关键实体/数字锚点，把中/英/本土语多篇报道合并为一张多源卡片
        stop_words = set(COUNTRY_STOP_WORDS)

        def _sig_tokens(title: str) -> set:
            lowered = re.sub(r"viet\s+nam", "vietnam", (title or "").lower())
            cleaned = re.sub(r"[^\w\u4e00-\u9fff]+", " ", lowered).strip()
            toks = set()
            for part in cleaned.split():
                if re.search(r"[\u4e00-\u9fff]", part):
                    for i in range(max(1, len(part) - 1)):
                        bg = part[i : i + 2]
                        if bg not in stop_words:
                            toks.add(bg)
                elif len(part) >= 3 and part not in stop_words:
                    toks.add(part.rstrip("s"))
            return toks

        def _event_anchors(item: Dict[str, Any]) -> set:
            """跨语种事件锚点（统一映射到概念词与关键数字，解决英/中/越同一事件合并）。"""
            blob = f"{item.get('title', '')} {item.get('raw_title', '')} {' '.join(item.get('entities') or [])}".lower()
            anchors = set()
            concept_map = {
                "moody": ("moody", "穆迪"),
                "fitch": ("fitch", "惠誉"),
                "sp": ("s&p", "标普"),
                "imf": ("imf", "国际货币基金"),
                "adb": ("adb", "亚行", "亚洲开发银行"),
                "ba1": ("ba1",),
                "jpmorgan": ("jpmorgan", "jp morgan", "摩根大通"),
                "tariff_us": ("tariff", "关税", "301"),
                "rate_decision": ("interest rate", "rate cut", "rate hike", "bi-rate", "opr", "降息", "加息", "基准利率"),
                "danantara": ("danantara",),
                "nickel": ("nickel", "镍矿", "镍"),
                "js_sez": ("js-sez", "柔新"),
                "funan_techo": ("funan techo", "扶南运河"),
                "greater_sunrise": ("greater sunrise", "大日出"),
                "petroleum_fund": ("petroleum fund", "石油基金"),
                "chery": ("chery", "奇瑞", "geleximco"),
                "novaland": ("novaland",),
                "shinhan": ("shinhan", "新韩"),
                "hdbank": ("hdbank",),
                "lpbank": ("lpbank",),
                "long_thanh": ("long thanh", "隆城"),
                "apec": ("apec",),
                "cptpp": ("cptpp",),
                "land_law": ("land clearance", "land expropriation", "土地征", "征地"),
                "death_penalty": ("death sentence", "死刑"),
                "hanoi_grdp": ("10.26", "hanoi", "河内"),
                "work_permit": ("work permit", "工作许可", "劳工许可"),
                "casino": ("casino", "赌场"),
            }
            for cname, kws in concept_map.items():
                if any(k in blob for k in kws):
                    anchors.add(cname)
            for num in re.findall(r"\b\d{2,4}(?:\.\d+)?%?", blob):
                if num not in ("2025", "2026", "2027", "2030", "100"):
                    anchors.add(f"n:{num.rstrip('%')}")
            return anchors

        def _is_near_dup(t1: str, t2: str) -> bool:
            s1, s2 = _sig_tokens(t1), _sig_tokens(t2)
            if not s1 or not s2:
                return False
            inter = len(s1 & s2)
            if inter / len(s1 | s2) >= 0.30:
                return True
            if min(len(s1), len(s2)) >= 3 and inter / min(len(s1), len(s2)) >= 0.55:
                return True
            return False

        def _is_same_event(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
            if _is_near_dup(a["title"], b["title"]) or _is_near_dup(a.get("raw_title", ""), b.get("raw_title", "")):
                return True
            anc_a, anc_b = _event_anchors(a), _event_anchors(b)
            shared = anc_a & anc_b
            # 同一分类下命中 >=2 个跨语种强锚点（如 moody+ba1、tariff_us+n:35、chery+n:120000）即合并
            if a.get("category") == b.get("category") and len(shared) >= 2:
                return True
            # 特定高区分度单一主体+事件（如 shinhan 网银、death_penalty）
            if shared & {"shinhan", "death_penalty", "long_thanh"} and a.get("category") == b.get("category"):
                return True
            return False

        # 优先保留权威外媒、正文提炼与带高清实拍图的条目
        tier1 = set(COUNTRY_TIER1_PUBLISHERS)
        shock_rank = {"high": 3, "medium": 2, "low": 1}
        pool.sort(
            key=lambda x: (
                shock_rank.get(x.get("shock_level", "low"), 1),
                1 if x.get("processed_mode") == "llm" else 0,
                1 if x.get("source_name") in tier1 else 0,
                1 if x.get("summary_basis") == "fulltext" else 0,
                1 if x.get("image_url") else 0,
                x.get("importance", 3),
                x.get("published_at", ""),
            ),
            reverse=True,
        )

        deduped_pool: List[Dict[str, Any]] = []
        for item in pool:
            dup = next((prev for prev in deduped_pool if _is_same_event(item, prev)), None)
            if dup is not None:
                if not dup.get("image_url") and item.get("image_url"):
                    dup["image_url"] = item["image_url"]
                related = dup.setdefault("related_sources", [{"source_name": dup["source_name"], "url": dup["url"]}])
                if not any(rs["source_name"] == item["source_name"] for rs in related):
                    related.append({"source_name": item["source_name"], "url": item["url"]})
                dup["source_count"] = len(related)
                dup.setdefault("merged_ids", [dup["id"]]).append(item["id"])
                continue
            item["related_sources"] = [{"source_name": item["source_name"], "url": item["url"]}]
            item["source_count"] = 1
            item["merged_ids"] = [item["id"]]
            deduped_pool.append(item)

        # 与最近几期已展示的事件高度相似 → 属于旧闻跟进，不重复占位
        deduped_pool = [it for it in deduped_pool if not any(_is_near_dup(it["title"], t) for t in recent_titles)]

        # 按 7 大国别领域加权轮询配额（政经外交为主力骨架，同时保障文化/社会/生态/军事高价值动态上版）
        buckets: Dict[str, List[Dict[str, Any]]] = {c: [] for c in CATEGORY_ORDER}
        for item in deduped_pool:
            cat = item.get("category") if item.get("category") in buckets else "economy"
            buckets[cat].append(item)

        selected: List[Dict[str, Any]] = []
        seen_ids = set()
        max_rounds = max(CATEGORY_QUOTAS.values()) if CATEGORY_QUOTAS else 4

        for round_idx in range(max_rounds):
            for cat in CATEGORY_ORDER:
                if len(selected) >= limit:
                    break
                cap = CATEGORY_QUOTAS.get(cat, 3)
                if round_idx < cap and round_idx < len(buckets[cat]):
                    cand = buckets[cat][round_idx]
                    if cand["id"] not in seen_ids:
                        selected.append(cand)
                        seen_ids.add(cand["id"])

        # 若部分领域当日稿件不足导致未满 limit，从剩余高分条目按重要度补齐
        if len(selected) < limit:
            for item in deduped_pool:
                if item["id"] not in seen_ids:
                    selected.append(item)
                    seen_ids.add(item["id"])
                    if len(selected) >= limit:
                        break

        from edition_review import selection_trial
        selected, self.selection_changes = selection_trial(selected, deduped_pool, tier1)
        selected.sort(
            key=lambda x: (
                shock_rank.get(x.get("shock_level", "low"), 1),
                x.get("importance", 3),
                x.get("published_at", ""),
            ),
            reverse=True,
        )
        return selected[:limit]

    def get_all_relevant_events(self, limit: int = 1000) -> List[Dict[str, Any]]:
        """导出全量历史有效事件（按发布时间倒序），用于生成纵向 CSV 实证事件底表。"""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM articles
                WHERE processed = 1 AND is_relevant = 1
                  AND julianday(published_at) <= julianday(fetched_at)
                  AND julianday(fetched_at) <= julianday('now')
                ORDER BY published_at DESC, importance DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [self._hydrate(r) for r in rows]

    def mark_shown(self, article_ids: List[str], issue_date: str) -> None:
        """记录本期已展示的新闻；已在往期出现过的保持原日期不变。"""
        if not article_ids:
            return
        with self._connect() as conn:
            conn.executemany(
                "UPDATE articles SET first_shown_date = ? WHERE id = ? AND first_shown_date IS NULL",
                [(issue_date, aid) for aid in article_ids],
            )

    # ---------------- 配图与正文补全 ----------------
    def update_images(self, mapping: Dict[str, str]) -> None:
        if not mapping:
            return
        with self._connect() as conn:
            for aid, url in mapping.items():
                conn.execute("UPDATE articles SET image_url = ? WHERE id = ?", (url, aid))

    def update_article_enrichment(self, mapping: Dict[str, Dict[str, str]]) -> None:
        if not mapping:
            return
        with self._connect() as conn:
            for aid, info in mapping.items():
                body = info.get("body_text") or ""
                basis = info.get("summary_basis") or "snippet"
                img = info.get("image_url") or ""
                resolved = info.get("resolved_url") or ""
                overwrite_img = bool(info.get("overwrite_image"))
                if body:
                    conn.execute(
                        "UPDATE articles SET body_text = ?, summary_basis = ? WHERE id = ?",
                        (body, basis, aid),
                    )
                if resolved:
                    conn.execute(
                        "UPDATE articles SET resolved_url = ? WHERE id = ?",
                        (resolved, aid),
                    )
                if img:
                    if overwrite_img:
                        conn.execute("UPDATE articles SET image_url = ? WHERE id = ?", (img, aid))
                    else:
                        conn.execute(
                            "UPDATE articles SET image_url = ? WHERE id = ? AND (image_url IS NULL OR image_url = '')",
                            (img, aid),
                        )

    def save_detail_points(self, mapping: Dict[str, List[str]]) -> None:
        if not mapping:
            return
        with self._connect() as conn:
            for aid, pts in mapping.items():
                clean = [str(p).strip() for p in (pts or []) if str(p).strip()]
                if clean:
                    conn.execute(
                        "UPDATE articles SET detail_zh = ? WHERE id = ?",
                        (json.dumps(clean, ensure_ascii=False), aid),
                    )

    def save_body_translations(self, mapping: Dict[str, str]) -> None:
        if not mapping:
            return
        with self._connect() as conn:
            for aid, txt in mapping.items():
                clean = (txt or "").strip()
                if clean:
                    conn.execute(
                        "UPDATE articles SET body_zh = ? WHERE id = ?",
                        (clean, aid),
                    )

    # ---------------- 汇率日度快照 ----------------
    def fx_recently_fetched(self, minutes: int = 10) -> bool:
        with self._connect() as conn:
            row = conn.execute("SELECT MAX(fetched_at) AS t FROM fx_rates").fetchone()
        if not row or not row["t"]:
            return False
        try:
            last = datetime.fromisoformat(row["t"])
        except ValueError:
            return False
        return (datetime.now(timezone.utc) - last).total_seconds() < minutes * 60

    def save_fx_snapshot(self, snap_date: str, snapshot: Dict[str, Any]) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            for r in snapshot.get("rates", []):
                conn.execute(
                    """
                    INSERT OR REPLACE INTO fx_rates (snap_date, fetched_at, source, as_of, code, buy, transfer, sell)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        snap_date,
                        now,
                        snapshot.get("source", COUNTRY_CONFIG.get("fx_source_label", "OpenER")),
                        snapshot.get("as_of", ""),
                        r["code"],
                        r.get("buy"),
                        r.get("transfer"),
                        r.get("sell"),
                    ),
                )

    def get_fx_series(self, limit_days: int = 400) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT snap_date, source, as_of, code, buy, transfer, sell FROM fx_rates
                WHERE snap_date IN (
                    SELECT DISTINCT snap_date FROM fx_rates ORDER BY snap_date DESC LIMIT ?
                )
                ORDER BY snap_date DESC, code
                """,
                (limit_days,),
            ).fetchall()
        return [dict(r) for r in rows]

    def get_fx_display(self) -> Dict[str, Any]:
        """最新一期牌价 + 相对上一期的涨跌幅（用于看板指标条与推送）。"""
        series = self.get_fx_series(limit_days=2)
        if not series:
            return {}
        dates = sorted({r["snap_date"] for r in series}, reverse=True)
        latest = [r for r in series if r["snap_date"] == dates[0]]
        prev = {r["code"]: r for r in series if len(dates) > 1 and r["snap_date"] == dates[1]}
        quote_mode = COUNTRY_CONFIG.get("fx_quote_mode", "per_base")
        order = ["EUR", "AUD", "SGD", "CNY"] if quote_mode == "usd_official" else ["USD", "CNY", "EUR", "JPY"]
        items = []
        for r in sorted(latest, key=lambda x: order.index(x["code"]) if x["code"] in order else 99):
            chg = None
            p = prev.get(r["code"])
            if p and p.get("sell") and r.get("sell"):
                chg = (r["sell"] - p["sell"]) / p["sell"] * 100
            items.append({**r, "chg_pct": chg})
        return {
            "snap_date": dates[0],
            "as_of": latest[0].get("as_of", ""),
            "source": latest[0].get("source", ""),
            "currency": COUNTRY_CONFIG.get("currency", "VND"),
            "items": items,
        }

    def get_archive_stats(self) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT substr(published_at, 1, 10) AS d, COUNT(*) AS n,
                       SUM(CASE WHEN shock_level = 'high' THEN 1 ELSE 0 END) AS hs
                FROM articles WHERE processed = 1 AND is_relevant = 1
                GROUP BY d ORDER BY d DESC LIMIT 400
                """
            ).fetchall()
        return [dict(r) for r in rows]
