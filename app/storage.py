"""金融实证版 SQLite 持久化层：缓存新闻、实证标签并持续沉淀历史事件库。"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from config import CATEGORY_ORDER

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
    category TEXT DEFAULT 'macro_market',
    title TEXT DEFAULT '',
    summary TEXT DEFAULT '',
    importance INTEGER DEFAULT 3,
    tags_json TEXT DEFAULT '[]',
    shock_level TEXT DEFAULT 'low',
    sentiment TEXT DEFAULT 'neutral',
    sentiment_score REAL DEFAULT 0.0,
    policy_flag INTEGER DEFAULT 0,
    entities_json TEXT DEFAULT '[]'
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
]


class NewsStore:
    def __init__(self, db_path: Path):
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
            # 如果是从旧版双分类（politics/finance）升级过来，标记重新加工
            conn.execute(
                "UPDATE articles SET processed = 0 WHERE category IN ('politics', 'finance')"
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
        with self._connect() as conn:
            if target_mode == "llm":
                rows = conn.execute(
                    """
                    SELECT * FROM articles
                    WHERE processed = 0 OR processed_mode != 'llm'
                    ORDER BY CASE WHEN first_shown_date IS NOT NULL THEN 1 ELSE 0 END DESC, published_at DESC
                    LIMIT ?
                    """,
                    (limit,),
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
        d["policy_flag"] = bool(d.get("policy_flag"))
        return d

    def get_curated_articles(
        self,
        *,
        limit: int = 24,
        include_vi_without_llm: bool = False,
        llm_enabled: bool = False,
        issue_date: Optional[str] = None,
        fresh_hours: int = 72,
        recent_days: int = 3,
    ) -> List[Dict[str, Any]]:
        """生成某一期（issue_date，北京时间日期）的精选：
        - 只收录从未在往期出现过的新闻（同一天多次刷新保持稳定）；
        - 只收录 fresh_hours 小时内发布的新闻；
        - 与最近 recent_days 天已展示事件高度相似的报道视为“旧闻跟进”，不重复占位；
        - 在 5 个实证维度之间均衡，优先高冲击与权威来源。
        """
        issue_date = issue_date or datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d")
        cutoff = (datetime.now(timezone.utc) - timedelta(hours=fresh_hours)).isoformat()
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
                  AND published_at >= ?
                ORDER BY
                    CASE shock_level WHEN 'high' THEN 3 WHEN 'medium' THEN 2 ELSE 1 END DESC,
                    importance DESC,
                    substr(published_at, 1, 10) DESC,
                    CASE WHEN image_url != '' THEN 1 ELSE 0 END DESC,
                    published_at DESC
                LIMIT 300
                """,
                (issue_date, cutoff),
            ).fetchall()

        pool: List[Dict[str, Any]] = []
        for r in rows:
            d = self._hydrate(r)
            if not llm_enabled and not include_vi_without_llm and d["lang"] == "vi" and d["processed_mode"] != "llm":
                continue
            pool.append(d)

        # AI 模式下保证页面统一中文：优先展示 AI 已提炼的条目，未翻译的外文条目仅在数量不足时补位
        if llm_enabled:
            chinese_ready = [d for d in pool if d["processed_mode"] == "llm" or d["lang"] == "zh"]
            if len(chinese_ready) >= limit:
                pool = chinese_ready
            else:
                pool = chinese_ready + [d for d in pool if d not in chinese_ready and d["lang"] != "vi"]

        # 展示前二次事件聚类去重：避免同一热点（如“美越关税协议”“穆迪评级上调”“新韩银行遭入侵”）被不同媒体重复刷屏
        import re
        stop_words = {"vietnam", "vietnamese", "says", "said", "will", "with", "from", "that", "after", "amid", "into", "over", "for", "and", "the", "new", "year", "越南", "消息人士"}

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

        def _is_near_dup(t1: str, t2: str) -> bool:
            s1, s2 = _sig_tokens(t1), _sig_tokens(t2)
            if not s1 or not s2:
                return False
            inter = len(s1 & s2)
            # Jaccard >= 0.34 或小集合重合 >= 60% 即判为同一事件不同媒体转载
            if inter / len(s1 | s2) >= 0.34:
                return True
            if min(len(s1), len(s2)) >= 3 and inter / min(len(s1), len(s2)) >= 0.60:
                return True
            return False

        # 优先保留权威外媒与带高清实拍图的条目
        tier1 = {"Bloomberg", "Reuters", "FT", "Nikkei Asia", "The Diplomat", "SCMP", "VnExpress 财经", "越南政府新闻网", "虎嗅网", "DW 德国之声"}
        shock_rank = {"high": 3, "medium": 2, "low": 1}
        pool.sort(
            key=lambda x: (
                shock_rank.get(x.get("shock_level", "low"), 1),
                1 if x.get("source_name") in tier1 else 0,
                1 if x.get("image_url") else 0,
                x.get("importance", 3),
                x.get("published_at", ""),
            ),
            reverse=True,
        )

        deduped_pool: List[Dict[str, Any]] = []
        for item in pool:
            dup = next((prev for prev in deduped_pool if _is_near_dup(item["title"], prev["title"])), None)
            if dup is not None:
                # 同一事件：权威报道缺图时，借用其他媒体报道的真实配图
                if not dup.get("image_url") and item.get("image_url"):
                    dup["image_url"] = item["image_url"]
                continue
            deduped_pool.append(item)

        # 与最近几期已展示的事件高度相似 → 属于旧闻跟进，不重复占位
        deduped_pool = [it for it in deduped_pool if not any(_is_near_dup(it["title"], t) for t in recent_titles)]

        # 按 5 大实证维度轮询配额，避免单一主题霸屏
        buckets: Dict[str, List[Dict[str, Any]]] = {c: [] for c in CATEGORY_ORDER}
        for item in deduped_pool:
            cat = item.get("category") if item.get("category") in buckets else "macro_market"
            buckets[cat].append(item)

        selected: List[Dict[str, Any]] = []
        seen_ids = set()
        per_bucket_cap = max(3, (limit + len(CATEGORY_ORDER) - 1) // len(CATEGORY_ORDER))

        for round_idx in range(per_bucket_cap):
            for cat in CATEGORY_ORDER:
                if len(selected) >= limit:
                    break
                if round_idx < len(buckets[cat]):
                    cand = buckets[cat][round_idx]
                    if cand["id"] not in seen_ids:
                        selected.append(cand)
                        seen_ids.add(cand["id"])

        # 若某个维度条目不足导致未满 limit，从剩余高分条目补齐
        if len(selected) < limit:
            for item in deduped_pool:
                if item["id"] not in seen_ids:
                    selected.append(item)
                    seen_ids.add(item["id"])
                    if len(selected) >= limit:
                        break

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

    # ---------------- 配图补全 ----------------
    def update_images(self, mapping: Dict[str, str]) -> None:
        if not mapping:
            return
        with self._connect() as conn:
            for aid, url in mapping.items():
                conn.execute("UPDATE articles SET image_url = ? WHERE id = ?", (url, aid))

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
                        snapshot.get("source", "Vietcombank"),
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
        order = ["USD", "CNY", "EUR", "JPY"]
        items = []
        for r in sorted(latest, key=lambda x: order.index(x["code"]) if x["code"] in order else 99):
            chg = None
            p = prev.get(r["code"])
            if p and p.get("sell") and r.get("sell"):
                chg = (r["sell"] - p["sell"]) / p["sell"] * 100
            items.append({**r, "chg_pct": chg})
        return {"snap_date": dates[0], "as_of": latest[0].get("as_of", ""), "source": latest[0].get("source", ""), "items": items}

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
