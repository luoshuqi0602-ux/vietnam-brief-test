"""金融实证版渲染层：输出 4 份标准化成果
1) output/index.html         —— 5 维实证图文卡片看板（标题 -> 图片 -> 1-2行总结 + 冲击/情绪标记）
2) output/events_dataset.csv —— 可直接导入 Stata / Python / Excel 的纵向实证事件底表（UTF-8 BOM）
3) output/briefing.md        —— 5 维分类 Markdown 周报/日报
4) output/news.json          —— 结构化 JSON 数据
"""

from __future__ import annotations

import csv
import html
import io
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from config import CATEGORIES, CATEGORY_ORDER, COUNTRY_CONFIG, PROJECT_ROOT

try:
    APP_VERSION = (PROJECT_ROOT / "VERSION").read_text(encoding="utf-8").strip()
except OSError:
    APP_VERSION = "dev"

TZ_CN = timezone(timedelta(hours=8))

SHOCK_LABELS = {"high": "高冲击候选", "medium": "中等关注", "low": "常规动态"}
SENTIMENT_LABELS = {"positive": "偏多", "neutral": "中性", "negative": "偏空"}


def _format_cn_time(iso_str: str) -> str:
    if not iso_str:
        return ""
    try:
        dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
        return dt.astimezone(TZ_CN).strftime("%m-%d %H:%M")
    except Exception:
        return iso_str[:16]


def _format_cn_date(iso_str: str) -> str:
    if not iso_str:
        return ""
    try:
        dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
        return dt.astimezone(TZ_CN).strftime("%Y-%m-%d")
    except Exception:
        return iso_str[:10]


def _format_cn_full(iso_str: str) -> str:
    if not iso_str:
        return ""
    try:
        dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
        return dt.astimezone(TZ_CN).strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return iso_str[:19]


def render_csv(events: List[Dict[str, Any]]) -> str:
    """生成可直接被 Excel / Stata / pandas 读取的实证事件底表 CSV。"""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "event_date",
            "published_at_cn",
            "category_code",
            "category_label",
            "shock_level",
            "policy_flag",
            "sentiment",
            "sentiment_score",
            "importance",
            "entities",
            "title",
            "summary",
            "source_name",
            "lang",
            "url",
            "processed_mode",
        ]
    )
    for ev in events:
        cat = ev.get("category") if ev.get("category") in CATEGORIES else "macro_market"
        writer.writerow(
            [
                _format_cn_date(ev.get("published_at", "")),
                _format_cn_full(ev.get("published_at", "")),
                cat,
                CATEGORIES[cat]["full_label"],
                ev.get("shock_level", "low"),
                1 if ev.get("policy_flag") else 0,
                ev.get("sentiment", "neutral"),
                ev.get("sentiment_score", 0.0),
                ev.get("importance", 3),
                "; ".join(ev.get("entities") or []),
                ev.get("title", ""),
                ev.get("summary", ""),
                ev.get("source_name", ""),
                ev.get("lang", ""),
                ev.get("url", ""),
                ev.get("processed_mode", "heuristic"),
            ]
        )
    return buf.getvalue()


def render_markdown(
    articles: List[Dict[str, Any]],
    *,
    generated_at: datetime,
    mode_label: str,
) -> str:
    dt_cn = generated_at.astimezone(TZ_CN)
    high_shocks = sum(1 for a in articles if a.get("shock_level") == "high")

    lines = [
        f"# {COUNTRY_CONFIG['title']} ({dt_cn.strftime('%Y-%m-%d')})",
        f"> 更新时间：{dt_cn.strftime('%Y-%m-%d %H:%M')} (UTC+8) | 模式：{mode_label} | 本期精选 {len(articles)} 条（高冲击候选 {high_shocks} 条）",
        "",
    ]

    for idx_cat, cat_code in enumerate(CATEGORY_ORDER, 1):
        meta = CATEGORIES[cat_code]
        group = [a for a in articles if a.get("category") == cat_code]
        if not group:
            continue
        lines.append(f"## {idx_cat}. {meta['full_label']}（{len(group)} 条）")
        lines.append("")
        for i, a in enumerate(group, 1):
            shock_tag = " [高冲击候选]" if a.get("shock_level") == "high" else ""
            sent_label = SENTIMENT_LABELS.get(a.get("sentiment", "neutral"), "中性")
            ents = " / ".join(a.get("entities") or [])
            ent_part = f" | 主体：{ents}" if ents else ""
            lines.append(f"{i}. **{a['title']}**{shock_tag}")
            lines.append(f"   - {a['summary']}")
            lines.append(
                f"   - 来源：{a['source_name']}（{_format_cn_time(a.get('published_at', ''))}） | 情绪：{sent_label}{ent_part} | [原文]({a['url']})"
            )
            lines.append("")

    return "\n".join(lines).strip() + "\n"


def render_html(
    articles: List[Dict[str, Any]],
    source_report: List[Dict[str, Any]],
    *,
    total_archive_count: int,
    generated_at: datetime,
    llm_enabled: bool,
    llm_model: str,
    markdown_text: str,
    csv_text: str,
    fx: Optional[Dict[str, Any]] = None,
    link_prefix: str = "",
    snapshot_label: str = "",
) -> str:
    dt_cn = generated_at.astimezone(TZ_CN)
    gen_str = dt_cn.strftime("%Y年%m月%d日 %H:%M")
    date_badge = dt_cn.strftime("%Y.%m.%d")
    high_shock_cnt = sum(1 for a in articles if a.get("shock_level") == "high")
    policy_cnt = sum(1 for a in articles if a.get("policy_flag"))
    ok_sources = sum(1 for s in source_report if not s.get("error"))

    # Vietcombank 外汇牌价指标条
    fx_html = ""
    if fx and fx.get("items"):
        chips = []
        for r in fx["items"]:
            if not r.get("sell"):
                continue
            chg = r.get("chg_pct")
            chg_html = ""
            if chg is not None:
                cls = "up" if chg > 0 else ("down" if chg < 0 else "flat")
                chg_html = f'<span class="fx-chg {cls}">{chg:+.2f}%</span>'
            chips.append(
                f'<div class="fx-chip"><span class="fx-code">{html.escape(r["code"])}/VND</span>'
                f'<span class="fx-val">{r["sell"]:,.2f}</span>{chg_html}</div>'
            )
        fx_html = (
            '<section class="fx-strip">'
            f'<div class="fx-title">💱 Vietcombank 外汇牌价（卖出价）<span>{html.escape(fx.get("as_of", ""))} 越南时间</span></div>'
            f'<div class="fx-chips">{"".join(chips)}</div>'
            f'<a class="fx-link" href="{link_prefix}fx_rates.csv" download>下载日度汇率序列 CSV</a>'
            "</section>"
        )
    snapshot_html = (
        f'<div class="snapshot-banner">📁 这是 {html.escape(snapshot_label)} 的历史存档版本 · <a href="{link_prefix}index.html">返回最新简报</a></div>'
        if snapshot_label
        else ""
    )

    mode_badge = (
        f"AI 实证提炼模式 · {html.escape(llm_model)}"
        if llm_enabled
        else "零密钥直出模式 · 配置 .env 自动开启全语种中文提炼"
    )

    cat_counts = {c: sum(1 for a in articles if a.get("category") == c) for c in CATEGORY_ORDER}
    tab_buttons = [f'<button class="tab active" data-cat="all" type="button">全部 ({len(articles)})</button>']
    for c in CATEGORY_ORDER:
        meta = CATEGORIES[c]
        tab_buttons.append(
            f'<button class="tab" data-cat="{c}" type="button">{html.escape(meta["label"])} ({cat_counts[c]})</button>'
        )
    tabs_html = "\n        ".join(tab_buttons)

    payload = []
    for a in articles:
        cat = a.get("category") if a.get("category") in CATEGORIES else "macro_market"
        payload.append(
            {
                "id": a["id"],
                "category": cat,
                "category_label": CATEGORIES[cat]["label"],
                "category_full": CATEGORIES[cat]["full_label"],
                "category_kicker": CATEGORIES[cat]["en_kicker"],
                "title": a["title"],
                "summary": a["summary"],
                "image_url": a.get("image_url") or "",
                "source_name": a["source_name"],
                "lang": a["lang"],
                "url": a["url"],
                "published_at": a.get("published_at", ""),
                "published_display": _format_cn_time(a.get("published_at", "")),
                "event_date": _format_cn_date(a.get("published_at", "")),
                "importance": int(a.get("importance") or 3),
                "shock_level": a.get("shock_level", "low"),
                "sentiment": a.get("sentiment", "neutral"),
                "sentiment_score": float(a.get("sentiment_score") or 0.0),
                "policy_flag": bool(a.get("policy_flag")),
                "entities": a.get("entities") or [],
                "tags": a.get("tags") or [],
                "processed_mode": a.get("processed_mode") or "heuristic",
                "summary_basis": a.get("summary_basis") or "snippet",
                "source_count": int(a.get("source_count") or 1),
                "related_sources": (a.get("related_sources") or [])[:4],
            }
        )

    articles_json = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    sources_json = json.dumps(source_report, ensure_ascii=False).replace("</", "<\\/")
    md_json = json.dumps(markdown_text, ensure_ascii=False).replace("</", "<\\/")
    csv_json = json.dumps(csv_text, ensure_ascii=False).replace("</", "<\\/")
    cat_meta_json = json.dumps(CATEGORIES, ensure_ascii=False).replace("</", "<\\/")

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <meta name="apple-mobile-web-app-capable" content="yes" />
  <meta name="mobile-web-app-capable" content="yes" />
  <meta name="apple-mobile-web-app-title" content="越南简报" />
  <meta name="theme-color" content="#111827" />
  <title>{html.escape(COUNTRY_CONFIG['title'])} · {html.escape(COUNTRY_CONFIG['title_en'])}</title>
  <style>
    .fx-strip {{
      background: #ffffff;
      border: 1px solid #e4dfd4;
      border-radius: 12px;
      padding: 10px 14px;
      margin-bottom: 16px;
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 10px 18px;
    }}
    .fx-title {{ font-size: 13px; font-weight: 700; color: #0f5132; }}
    .fx-title span {{ font-weight: 500; color: #768091; margin-left: 6px; font-size: 12px; }}
    .fx-chips {{ display: flex; flex-wrap: wrap; gap: 8px; flex: 1; }}
    .fx-chip {{ display: inline-flex; align-items: baseline; gap: 6px; background: #faf9f6; border: 1px solid #ece7dc; border-radius: 8px; padding: 4px 10px; }}
    .fx-code {{ font-size: 11.5px; color: #768091; font-weight: 700; }}
    .fx-val {{ font-size: 14px; font-weight: 750; color: #141923; }}
    .fx-chg {{ font-size: 11.5px; font-weight: 700; }}
    .fx-chg.up {{ color: #b91c1c; }}
    .fx-chg.down {{ color: #047857; }}
    .fx-chg.flat {{ color: #768091; }}
    .fx-link {{ font-size: 12px; color: #1d4ed8; text-decoration: none; font-weight: 600; }}
    .btn-link {{ text-decoration: none; display: inline-flex; align-items: center; }}
    .snapshot-banner {{ background: #fff7ed; border: 1px solid #fed7aa; color: #9a3412; padding: 9px 14px; border-radius: 10px; font-size: 13px; margin-bottom: 14px; }}
    .snapshot-banner a {{ color: #9a3412; font-weight: 700; }}
    :root {{
      --bg: #f5f3ee;
      --surface: #ffffff;
      --surface-soft: #faf9f6;
      --ink: #141923;
      --ink-secondary: #434c5c;
      --ink-muted: #768091;
      --border: #e4dfd4;
      --border-strong: #cfc7b8;
      --shadow: 0 2px 10px rgba(20, 25, 35, 0.05);
      --shadow-hover: 0 10px 28px rgba(20, 25, 35, 0.11);
      --radius: 14px;
    }}

    * {{ box-sizing: border-box; }}

    body {{
      margin: 0;
      background: var(--bg);
      color: var(--ink);
      font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Hiragino Sans GB",
                   "Microsoft YaHei", "Segoe UI", Roboto, sans-serif;
      line-height: 1.55;
      -webkit-font-smoothing: antialiased;
    }}

    .topbar {{
      background: linear-gradient(120deg, #111827 0%, #1b2436 100%);
      color: #f3f4f6;
      border-bottom: 3px solid #b91c1c;
    }}

    .topbar-inner {{
      max-width: 1280px;
      margin: 0 auto;
      padding: 22px 24px 20px;
      display: flex;
      flex-wrap: wrap;
      align-items: flex-end;
      justify-content: space-between;
      gap: 16px;
    }}

    .brand-eyebrow {{
      display: inline-flex;
      align-items: center;
      gap: 8px;
      font-size: 11.5px;
      letter-spacing: 0.09em;
      text-transform: uppercase;
      color: #fbbf24;
      font-weight: 700;
      margin-bottom: 6px;
    }}

    .brand-title {{
      margin: 0;
      font-size: 25px;
      font-weight: 750;
      letter-spacing: -0.02em;
      color: #ffffff;
    }}

    .brand-sub {{
      margin: 5px 0 0;
      font-size: 13px;
      color: #9ca3af;
    }}

    .meta-panel {{
      display: flex;
      flex-direction: column;
      align-items: flex-end;
      gap: 9px;
    }}

    .mode-pill {{
      font-size: 12px;
      padding: 4px 10px;
      border-radius: 999px;
      background: rgba(255, 255, 255, 0.09);
      color: #e5e7eb;
      border: 1px solid rgba(255, 255, 255, 0.16);
    }}

    .actions {{
      display: flex;
      gap: 8px;
      flex-wrap: wrap;
    }}

    .btn {{
      appearance: none;
      border: 1px solid rgba(255,255,255,0.22);
      background: rgba(255,255,255,0.08);
      color: #fff;
      padding: 7px 12px;
      border-radius: 8px;
      font-size: 12.5px;
      font-weight: 600;
      cursor: pointer;
      transition: all 0.16s ease;
    }}

    .btn:hover {{ background: rgba(255,255,255,0.18); }}
    .btn-primary {{ background: #b91c1c; border-color: #b91c1c; }}
    .btn-primary:hover {{ background: #991b1b; }}
    .btn-csv {{ background: #0f5132; border-color: #198754; }}
    .btn-csv:hover {{ background: #0b3d25; }}
    .btn:disabled {{ opacity: 0.6; cursor: wait; }}

    .container {{
      max-width: 1280px;
      margin: 0 auto;
      padding: 20px 24px 52px;
    }}

    .stats-bar {{
      display: grid;
      grid-template-columns: repeat(4, minmax(0, 1fr));
      gap: 12px;
      margin-bottom: 16px;
    }}

    .stat-card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 12px 16px;
      display: flex;
      align-items: baseline;
      justify-content: space-between;
    }}

    .stat-label {{ font-size: 12.5px; color: var(--ink-muted); }}
    .stat-value {{ font-size: 21px; font-weight: 750; color: var(--ink); }}
    .stat-value.shock {{ color: #b91c1c; }}
    .stat-value.policy {{ color: #1d4ed8; }}
    .stat-value.archive {{ color: #0f5132; }}

    .toolbar {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 12px 14px;
      margin-bottom: 18px;
      display: flex;
      flex-direction: column;
      gap: 10px;
    }}

    .toolbar-row {{
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
    }}

    .tabs {{
      display: flex;
      gap: 6px;
      flex-wrap: wrap;
    }}

    .tab {{
      border: 1px solid var(--border);
      background: var(--surface-soft);
      color: var(--ink-secondary);
      padding: 6px 12px;
      border-radius: 999px;
      font-size: 13px;
      font-weight: 600;
      cursor: pointer;
      transition: all 0.15s ease;
    }}

    .tab:hover {{ border-color: var(--border-strong); color: var(--ink); }}
    .tab.active {{
      background: var(--ink);
      color: #ffffff;
      border-color: var(--ink);
    }}

    .controls-right {{
      display: flex;
      align-items: center;
      gap: 8px;
      flex-wrap: wrap;
    }}

    .pill-toggle {{
      border: 1px solid #fca5a5;
      background: #fef2f2;
      color: #991b1b;
      padding: 6px 11px;
      border-radius: 999px;
      font-size: 12.5px;
      font-weight: 700;
      cursor: pointer;
      transition: all 0.15s ease;
    }}

    .pill-toggle.active {{
      background: #b91c1c;
      color: #fff;
      border-color: #b91c1c;
    }}

    .select-box, .search-input {{
      border: 1px solid var(--border-strong);
      background: var(--surface-soft);
      border-radius: 8px;
      padding: 6px 11px;
      font-size: 13px;
      color: var(--ink);
      outline: none;
    }}

    .search-input {{ width: 220px; }}
    .search-input:focus, .select-box:focus {{ border-color: var(--ink); background: #fff; }}

    .view-toggle {{
      display: inline-flex;
      border: 1px solid var(--border-strong);
      border-radius: 8px;
      overflow: hidden;
    }}

    .view-btn {{
      border: none;
      background: var(--surface-soft);
      color: var(--ink-secondary);
      padding: 6px 10px;
      font-size: 12.5px;
      font-weight: 600;
      cursor: pointer;
    }}

    .view-btn.active {{ background: var(--ink); color: #fff; }}

    /* 核心卡片结构：标题 -> 图片 -> 1-2行总结 */
    .cards-grid {{
      display: grid;
      grid-template-columns: repeat(3, minmax(0, 1fr));
      gap: 18px;
    }}

    .card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      box-shadow: var(--shadow);
      overflow: hidden;
      display: flex;
      flex-direction: column;
      transition: transform 0.18s ease, box-shadow 0.18s ease, border-color 0.18s ease;
      text-decoration: none;
      color: inherit;
    }}

    .card:hover {{
      transform: translateY(-3px);
      box-shadow: var(--shadow-hover);
      border-color: var(--border-strong);
    }}

    .card-header {{ padding: 14px 16px 11px; }}

    .card-meta-top {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 6px;
      margin-bottom: 8px;
    }}

    .badge-group {{
      display: flex;
      align-items: center;
      gap: 5px;
      flex-wrap: wrap;
    }}

    .cat-badge {{
      font-size: 11px;
      font-weight: 700;
      padding: 2px 7px;
      border-radius: 5px;
      border: 1px solid transparent;
    }}

    .shock-badge {{
      font-size: 10.5px;
      font-weight: 700;
      color: #b91c1c;
      background: #fee2e2;
      border: 1px solid #fca5a5;
      padding: 1.5px 6px;
      border-radius: 5px;
    }}

    .sent-badge {{
      font-size: 10.5px;
      font-weight: 700;
      padding: 1.5px 6px;
      border-radius: 4px;
    }}

    .sent-positive {{ color: #065f46; background: #d1fae5; }}
    .sent-negative {{ color: #991b1b; background: #fee2e2; }}
    .sent-neutral  {{ color: #4b5563; background: #f3f4f6; }}

    .card-title {{
      margin: 0;
      font-size: 16px;
      font-weight: 700;
      line-height: 1.4;
      color: var(--ink);
      display: -webkit-box;
      -webkit-line-clamp: 2;
      -webkit-box-orient: vertical;
      overflow: hidden;
      min-height: 45px;
    }}

    .card-media {{
      position: relative;
      width: 100%;
      aspect-ratio: 16 / 9;
      background: #e9e5dc;
      overflow: hidden;
    }}

    .card-media img {{
      width: 100%;
      height: 100%;
      object-fit: cover;
      display: block;
      transition: transform 0.35s ease;
    }}

    .card:hover .card-media img {{ transform: scale(1.03); }}

    /* 国际金融外媒（无 RSS 缩略图时）的高质感实证封面 */
    .editorial-cover {{
      width: 100%;
      height: 100%;
      padding: 15px 16px;
      display: flex;
      flex-direction: column;
      justify-content: space-between;
      color: #ffffff;
      position: relative;
      overflow: hidden;
    }}

    .editorial-cover::after {{
      content: "";
      position: absolute;
      inset: 0;
      background-image: radial-gradient(rgba(255,255,255,0.12) 1px, transparent 1px);
      background-size: 16px 16px;
      pointer-events: none;
    }}

    .cover-policy_reg    {{ background: linear-gradient(135deg, #172554 0%, #1d4ed8 100%); }}
    .cover-political_gov {{ background: linear-gradient(135deg, #450a0a 0%, #991b1b 100%); }}
    .cover-trade_fdi     {{ background: linear-gradient(135deg, #431407 0%, #c2410c 100%); }}
    .cover-macro_market  {{ background: linear-gradient(135deg, #064e3b 0%, #047857 100%); }}
    .cover-corp_credit   {{ background: linear-gradient(135deg, #3b0764 0%, #7e22ce 100%); }}

    .cover-top {{
      position: relative;
      z-index: 1;
      display: flex;
      justify-content: space-between;
      align-items: center;
      font-size: 10.5px;
      letter-spacing: 0.1em;
      text-transform: uppercase;
      opacity: 0.85;
      font-weight: 700;
    }}

    .cover-mid {{
      position: relative;
      z-index: 1;
      font-size: 20px;
      font-weight: 800;
      letter-spacing: -0.01em;
    }}

    .cover-bottom {{
      position: relative;
      z-index: 1;
      display: flex;
      gap: 6px;
      flex-wrap: wrap;
    }}

    .cover-chip {{
      font-size: 11px;
      padding: 2px 8px;
      border-radius: 999px;
      background: rgba(255, 255, 255, 0.18);
      border: 1px solid rgba(255, 255, 255, 0.25);
      font-weight: 600;
    }}

    .card-body {{
      padding: 12px 16px 14px;
      display: flex;
      flex-direction: column;
      flex: 1;
      justify-content: space-between;
      gap: 9px;
    }}

    .card-summary {{
      margin: 0;
      font-size: 13.5px;
      line-height: 1.55;
      color: var(--ink-secondary);
      display: -webkit-box;
      -webkit-line-clamp: 2;
      -webkit-box-orient: vertical;
      overflow: hidden;
    }}

    .entity-row {{
      display: flex;
      gap: 5px;
      flex-wrap: wrap;
    }}

    .entity-chip {{
      font-size: 11px;
      color: #4b5563;
      background: #f2efe9;
      padding: 1.5px 7px;
      border-radius: 4px;
    }}

    .card-footer {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding-top: 8px;
      border-top: 1px dashed var(--border);
      font-size: 12px;
      color: var(--ink-muted);
    }}

    .card-link-hint {{ color: var(--ink); font-weight: 600; }}

    /* 实证事件表 / 早报列表模式 */
    .brief-list {{ display: flex; flex-direction: column; gap: 9px; }}

    .brief-row {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 13px 16px;
      display: grid;
      grid-template-columns: 110px 1fr;
      gap: 15px;
      align-items: center;
      text-decoration: none;
      color: inherit;
    }}

    .brief-row:hover {{ border-color: var(--border-strong); box-shadow: var(--shadow); }}

    .brief-thumb {{
      width: 110px;
      height: 66px;
      border-radius: 8px;
      overflow: hidden;
      background: #e9e5dc;
    }}

    .brief-thumb img {{ width: 100%; height: 100%; object-fit: cover; display: block; }}
    .brief-thumb .editorial-cover {{ padding: 8px; }}
    .brief-thumb .cover-mid {{ font-size: 12px; }}
    .brief-thumb .cover-top, .brief-thumb .cover-bottom {{ display: none; }}

    .brief-title {{ margin: 4px 0; font-size: 15.5px; font-weight: 700; }}
    .brief-summary {{
      margin: 0;
      font-size: 13px;
      color: var(--ink-secondary);
      display: -webkit-box;
      -webkit-line-clamp: 2;
      -webkit-box-orient: vertical;
      overflow: hidden;
    }}

    .empty-state {{
      background: var(--surface);
      border: 1px dashed var(--border-strong);
      border-radius: 14px;
      padding: 46px 20px;
      text-align: center;
      color: var(--ink-muted);
    }}

    .sources-footer {{
      margin-top: 32px;
      padding-top: 16px;
      border-top: 1px solid var(--border);
      font-size: 12px;
      color: var(--ink-muted);
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      gap: 10px;
    }}

    .toast {{
      position: fixed;
      right: 22px;
      bottom: 22px;
      background: #141923;
      color: #fff;
      padding: 10px 16px;
      border-radius: 10px;
      font-size: 13px;
      box-shadow: 0 10px 30px rgba(0,0,0,0.22);
      opacity: 0;
      transform: translateY(8px);
      pointer-events: none;
      transition: all 0.2s ease;
      z-index: 999;
    }}

    .toast.show {{ opacity: 1; transform: translateY(0); }}

    @media (max-width: 1024px) {{
      .cards-grid {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
      .stats-bar {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
    }}

    @media (max-width: 680px) {{
      .cards-grid {{ grid-template-columns: 1fr; }}
      .topbar-inner {{ padding: 18px 16px; }}
      .container {{ padding: 16px; }}
      .meta-panel {{ align-items: flex-start; }}
      .brief-row {{ grid-template-columns: 1fr; }}
      .brief-thumb {{ width: 100%; height: 140px; }}
      .search-input {{ width: 100%; }}
    }}
  </style>
</head>
<body>
  <header class="topbar">
    <div class="topbar-inner">
      <div>
        <div class="brand-eyebrow">
          <span>{html.escape(COUNTRY_CONFIG['title_en'])}</span>
          <span>·</span>
          <span>{date_badge}</span>
        </div>
        <h1 class="brand-title">{html.escape(COUNTRY_CONFIG['title'])}</h1>
        <p class="brand-sub">{html.escape(COUNTRY_CONFIG['subtitle'])} · 更新于 {gen_str} (UTC+8)</p>
      </div>
      <div class="meta-panel">
        <span class="mode-pill">{mode_badge}</span>
        <div class="actions">
          <a class="btn btn-link" href="{link_prefix}archive/index.html">往期简报</a>
          <button class="btn btn-csv" id="downloadCsvBtn" type="button">导出实证底表 (CSV)</button>
          <button class="btn" id="copyMdBtn" type="button">复制简报 (Markdown)</button>
          <button class="btn btn-primary" id="refreshBtn" type="button">立即刷新新闻</button>
        </div>
      </div>
    </div>
  </header>

  <main class="container">
    {snapshot_html}
    <section class="stats-bar">
      <div class="stat-card">
        <span class="stat-label">今日新增事件</span>
        <span class="stat-value">{len(articles)}</span>
      </div>
      <div class="stat-card">
        <span class="stat-label">⚡ 高冲击候选 (Shock)</span>
        <span class="stat-value shock">{high_shock_cnt}</span>
      </div>
      <div class="stat-card">
        <span class="stat-label">政策 / 监管 / 关税类</span>
        <span class="stat-value policy">{policy_cnt}</span>
      </div>
      <div class="stat-card">
        <span class="stat-label">累计沉淀底表（条）</span>
        <span class="stat-value archive">{total_archive_count}</span>
      </div>
    </section>

    {fx_html}

    <section class="toolbar">
      <div class="toolbar-row">
        <div class="tabs" id="catTabs">
          {tabs_html}
        </div>
        <div class="controls-right">
          <button class="pill-toggle" id="shockOnlyBtn" type="button">⚡ 仅看高冲击候选</button>
          <select class="select-box" id="daysSelect" title="按发布时间筛选">
            <option value="0">全部时间</option>
            <option value="3">近 3 天</option>
            <option value="7">近 7 天</option>
            <option value="14">近 14 天</option>
          </select>
          <input class="search-input" id="searchInput" type="search" placeholder="搜关税、央行、FTSE、地产债…" />
          <div class="view-toggle">
            <button class="view-btn active" data-view="grid" type="button">图文卡片</button>
            <button class="view-btn" data-view="list" type="button">事件列表</button>
          </div>
        </div>
      </div>
    </section>

    <section id="feedContainer"></section>

    <footer class="sources-footer">
      <div id="sourceStatus"></div>
      <div>{html.escape(COUNTRY_CONFIG['footer_note'])} · 信源连通 {ok_sources}/{len(source_report)} · 系统版本 v{APP_VERSION}</div>
    </footer>
  </main>

  <div class="toast" id="toast"></div>

  <script>
    const ARTICLES = {articles_json};
    const SOURCES = {sources_json};
    const BRIEFING_MD = {md_json};
    const EVENTS_CSV = {csv_json};
    const CAT_META = {cat_meta_json};
    const UPDATE_LABEL = {json.dumps(COUNTRY_CONFIG['update_time_label'], ensure_ascii=False)};

    let activeCat = "all";
    let activeView = "grid";
    let shockOnly = false;
    let maxDays = 0;
    let keyword = "";

    function escapeHtml(str) {{
      return String(str || "")
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;");
    }}

    function showToast(msg) {{
      const el = document.getElementById("toast");
      el.textContent = msg;
      el.classList.add("show");
      clearTimeout(window.__toastTimer);
      window.__toastTimer = setTimeout(() => el.classList.remove("show"), 2800);
    }}

    function editorialCoverHtml(item) {{
      const chips = (item.entities || []).slice(0, 2)
        .map((e) => `<span class="cover-chip">${{escapeHtml(e)}}</span>`).join("");
      const shockTag = item.shock_level === "high" ? "⚡ SHOCK CANDIDATE" : item.event_date;
      return `<div class="editorial-cover cover-${{item.category}}">
        <div class="cover-top">
          <span>${{escapeHtml(item.category_kicker)}}</span>
          <span>${{escapeHtml(shockTag)}}</span>
        </div>
        <div class="cover-mid">${{escapeHtml(item.source_name)}}</div>
        <div class="cover-bottom">${{chips || `<span class="cover-chip">${{escapeHtml(item.category_label)}}</span>`}}</div>
      </div>`;
    }}

    window.handleImgError = function(imgEl, idx) {{
      const wrap = imgEl.parentElement;
      const item = ARTICLES.find((a) => a.id === idx);
      if (!wrap || !item) return;
      wrap.innerHTML = editorialCoverHtml(item);
    }};

    function renderMedia(item) {{
      if (item.image_url) {{
        return `<img src="${{escapeHtml(item.image_url)}}" alt="${{escapeHtml(item.title)}}" loading="lazy" referrerpolicy="no-referrer"
          onerror="handleImgError(this, '${{item.id}}')" />`;
      }}
      return editorialCoverHtml(item);
    }}

    function sentimentBadge(sent) {{
      if (sent === "positive") return `<span class="sent-badge sent-positive">偏多</span>`;
      if (sent === "negative") return `<span class="sent-badge sent-negative">偏空</span>`;
      return `<span class="sent-badge sent-neutral">中性</span>`;
    }}

    function catBadgeStyle(cat) {{
      const m = CAT_META[cat] || CAT_META.macro_market;
      return `color:${{m.color}};background:${{m.bg}};border-color:${{m.border}}`;
    }}

    function render() {{
      const q = keyword.trim().toLowerCase();
      const nowMs = Date.now();
      const filtered = ARTICLES.filter((a) => {{
        if (activeCat !== "all" && a.category !== activeCat) return false;
        if (shockOnly && a.shock_level !== "high") return false;
        if (maxDays > 0 && a.published_at) {{
          const ts = Date.parse(a.published_at);
          if (!Number.isNaN(ts) && (nowMs - ts) > maxDays * 86400 * 1000) return false;
        }}
        if (!q) return true;
        const hay = `${{a.title}} ${{a.summary}} ${{a.source_name}} ${{a.category_full}} ${{(a.entities || []).join(" ")}}`.toLowerCase();
        return hay.includes(q);
      }});

      const container = document.getElementById("feedContainer");
      if (!ARTICLES.length) {{
        container.innerHTML = `<div class="empty-state">今日暂无符合条件的新增事件。往期内容可在右上角「往期简报」查看。</div>`;
        return;
      }}
      if (!filtered.length) {{
        container.innerHTML = `<div class="empty-state">当前筛选条件下暂无匹配事件，可放宽时间范围或取消「仅看高冲击候选」。</div>`;
        return;
      }}

      if (activeView === "grid") {{
        container.innerHTML = `<div class="cards-grid">${{filtered.map((item) => {{
          const shockHtml = item.shock_level === "high" ? `<span class="shock-badge">⚡ 高冲击</span>` : "";
          const basisHtml = item.summary_basis === "fulltext"
            ? `<span class="entity-chip" style="color:#0f5132;background:#ecfdf5">正文提炼</span>`
            : `<span class="entity-chip" style="color:#6b7280;background:#f3f4f6">基于摘要</span>`;
          const entHtml = (item.entities || []).slice(0, 3)
            .map((e) => `<span class="entity-chip">${{escapeHtml(e)}}</span>`).join("");
          const srcNames = (item.related_sources || []).map((s) => s.source_name).filter(Boolean);
          const sourceText = item.source_count > 1
            ? `${{escapeHtml(srcNames.slice(0, 2).join("、"))}} 等 ${{item.source_count}} 家报道`
            : escapeHtml(item.source_name);

          return `<a class="card" href="${{escapeHtml(item.url)}}" target="_blank" rel="noopener noreferrer">
            <div class="card-header">
              <div class="card-meta-top">
                <div class="badge-group">
                  <span class="cat-badge" style="${{catBadgeStyle(item.category)}}">${{escapeHtml(item.category_label)}}</span>
                  ${{shockHtml}}
                </div>
                ${{sentimentBadge(item.sentiment)}}
              </div>
              <h2 class="card-title">${{escapeHtml(item.title)}}</h2>
            </div>
            <div class="card-media">${{renderMedia(item)}}</div>
            <div class="card-body">
              <div>
                <p class="card-summary">${{escapeHtml(item.summary)}}</p>
                <div class="entity-row" style="margin-top:8px">${{basisHtml}}${{entHtml}}</div>
              </div>
              <div class="card-footer">
                <span>${{sourceText}} · ${{escapeHtml(item.published_display)}}</span>
                <span class="card-link-hint">原文 ↗</span>
              </div>
            </div>
          </a>`;
        }}).join("")}}</div>`;
      }} else {{
        container.innerHTML = `<div class="brief-list">${{filtered.map((item) => {{
          const shockHtml = item.shock_level === "high" ? `<span class="shock-badge">⚡ 高冲击</span>` : "";
          return `<a class="brief-row" href="${{escapeHtml(item.url)}}" target="_blank" rel="noopener noreferrer">
            <div class="brief-thumb">${{renderMedia(item)}}</div>
            <div>
              <div class="badge-group">
                <span class="cat-badge" style="${{catBadgeStyle(item.category)}}">${{escapeHtml(item.category_label)}}</span>
                ${{shockHtml}}
                ${{sentimentBadge(item.sentiment)}}
                <span style="font-size:12px;color:var(--ink-muted)">${{escapeHtml(item.source_name)}} · ${{escapeHtml(item.published_display)}}</span>
              </div>
              <h2 class="brief-title">${{escapeHtml(item.title)}}</h2>
              <p class="brief-summary">${{escapeHtml(item.summary)}}</p>
            </div>
          </a>`;
        }}).join("")}}</div>`;
      }}
    }}

    document.getElementById("catTabs").addEventListener("click", (e) => {{
      const btn = e.target.closest(".tab");
      if (!btn) return;
      document.querySelectorAll(".tab").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      activeCat = btn.dataset.cat;
      render();
    }});

    document.getElementById("shockOnlyBtn").addEventListener("click", (e) => {{
      shockOnly = !shockOnly;
      e.currentTarget.classList.toggle("active", shockOnly);
      render();
    }});

    document.getElementById("daysSelect").addEventListener("change", (e) => {{
      maxDays = Number(e.target.value) || 0;
      render();
    }});

    document.querySelectorAll(".view-btn").forEach((btn) => {{
      btn.addEventListener("click", () => {{
        document.querySelectorAll(".view-btn").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        activeView = btn.dataset.view;
        render();
      }});
    }});

    document.getElementById("searchInput").addEventListener("input", (e) => {{
      keyword = e.target.value;
      render();
    }});

    document.getElementById("downloadCsvBtn").addEventListener("click", () => {{
      const blob = new Blob(["\uFEFF" + EVENTS_CSV], {{ type: "text/csv;charset=utf-8;" }});
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "vietnam_empirical_events_{dt_cn.strftime('%Y%m%d')}.csv";
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
      showToast("已导出实证事件底表 CSV（支持 Excel / Stata / Python 直接读取）");
    }});

    document.getElementById("copyMdBtn").addEventListener("click", async () => {{
      try {{
        await navigator.clipboard.writeText(BRIEFING_MD);
        showToast("已复制 Markdown 简报，可直接发飞书 / 企微 / 笔记");
      }} catch {{
        showToast("浏览器限制剪贴板访问，可直接打开 output/briefing.md");
      }}
    }});

    const IS_LOCAL_SERVER = location.protocol.startsWith("http") && ["127.0.0.1", "localhost"].includes(location.hostname);
    if (!IS_LOCAL_SERVER) {{
      const rb = document.getElementById("refreshBtn");
      rb.textContent = UPDATE_LABEL;
      rb.classList.remove("btn-primary");
    }}

    document.getElementById("refreshBtn").addEventListener("click", async () => {{
      const btn = document.getElementById("refreshBtn");
      if (!IS_LOCAL_SERVER) {{
        showToast(location.protocol === "file:"
          ? "离线预览：运行 local/本机运行并打开简报.command 可立即抓取最新新闻"
          : "云端版每天北京时间 08:00 左右自动抓取并发布，如需立即更新可在 GitHub Actions 手动运行");
        return;
      }}
      btn.disabled = true;
      btn.textContent = "正在抓取更新…";
      try {{
        const res = await fetch("/api/refresh", {{ method: "POST" }});
        if (!res.ok) throw new Error("HTTP " + res.status);
        showToast("已更新最新新闻与 CSV 底表，正在刷新页面…");
        setTimeout(() => location.reload(), 500);
      }} catch (err) {{
        showToast("刷新失败，请检查终端日志");
        btn.disabled = false;
        btn.textContent = "立即刷新新闻";
      }}
    }});

    document.getElementById("sourceStatus").textContent =
      "监测信源：" + SOURCES.map((s) => `${{s.name}}(${{s.error ? "异常" : s.count + "条"}})`).join(" · ");

    render();
  </script>
</body>
</html>
"""


def render_fx_csv(series: List[Dict[str, Any]]) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["snap_date", "as_of_vn_time", "source", "currency", "buy", "transfer", "sell"])
    for r in series:
        writer.writerow([r["snap_date"], r.get("as_of", ""), r.get("source", ""), r["code"], r.get("buy"), r.get("transfer"), r.get("sell")])
    return buf.getvalue()


def render_archive_index(entries: List[Dict[str, Any]]) -> str:
    rows = "\n".join(
        f'<a class="row" href="{html.escape(e["file"])}"><span class="d">{html.escape(e["date"])}</span>'
        f'<span class="m">精选 {e["count"]} 条 · ⚡高冲击 {e["high"]} 条</span><span class="go">查看 ↗</span></a>'
        for e in entries
    ) or '<p class="empty">暂无存档，系统每天自动生成一期。</p>'
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>往期简报 · {html.escape(COUNTRY_CONFIG['title'])}</title>
  <style>
    body {{ margin: 0; background: #f5f3ee; font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif; color: #141923; }}
    header {{ background: #111827; color: #fff; padding: 22px 20px; border-bottom: 3px solid #b91c1c; }}
    header h1 {{ margin: 0; font-size: 22px; }}
    header a {{ color: #fbbf24; font-size: 13px; text-decoration: none; }}
    main {{ max-width: 760px; margin: 0 auto; padding: 18px 16px 40px; display: flex; flex-direction: column; gap: 8px; }}
    .row {{ display: flex; align-items: center; justify-content: space-between; gap: 10px; background: #fff; border: 1px solid #e4dfd4; border-radius: 12px; padding: 13px 16px; text-decoration: none; color: inherit; }}
    .row:hover {{ border-color: #cfc7b8; }}
    .d {{ font-weight: 750; font-size: 15px; }}
    .m {{ color: #768091; font-size: 13px; flex: 1; }}
    .go {{ color: #1d4ed8; font-size: 13px; font-weight: 600; }}
    .empty {{ color: #768091; }}
  </style>
</head>
<body>
  <header>
    <h1>往期简报存档</h1>
    <a href="../index.html">← 返回最新简报</a>
  </header>
  <main>
    {rows}
  </main>
</body>
</html>
"""


def write_outputs(
    output_dir: Path,
    articles: List[Dict[str, Any]],
    all_archive_events: List[Dict[str, Any]],
    source_report: List[Dict[str, Any]],
    *,
    llm_enabled: bool,
    llm_model: str,
    fx: Optional[Dict[str, Any]] = None,
    fx_series: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    archive_dir = output_dir / "archive"
    archive_dir.mkdir(parents=True, exist_ok=True)

    now = datetime.now(timezone.utc)
    dt_cn = now.astimezone(TZ_CN)
    mode_label = f"AI 实证提炼 ({llm_model})" if llm_enabled else "零密钥直出模式"

    md_text = render_markdown(articles, generated_at=now, mode_label=mode_label)
    csv_text = render_csv(all_archive_events)
    common = dict(
        total_archive_count=len(all_archive_events),
        generated_at=now,
        llm_enabled=llm_enabled,
        llm_model=llm_model,
        markdown_text=md_text,
        csv_text=csv_text,
        fx=fx,
    )
    html_text = render_html(articles, source_report, link_prefix="", **common)

    html_path = output_dir / "index.html"
    md_path = output_dir / "briefing.md"
    csv_path = output_dir / "events_dataset.csv"
    fx_path = output_dir / "fx_rates.csv"
    json_path = output_dir / "news.json"

    html_path.write_text(html_text, encoding="utf-8")
    md_path.write_text(md_text, encoding="utf-8")
    csv_path.write_text(csv_text, encoding="utf-8-sig")
    fx_path.write_text(render_fx_csv(fx_series or []), encoding="utf-8-sig")
    json_path.write_text(
        json.dumps(
            {
                "generated_at": dt_cn.isoformat(),
                "country": COUNTRY_CONFIG,
                "mode": "llm" if llm_enabled else "heuristic",
                "sources": source_report,
                "fx": fx or {},
                "curated_count": len(articles),
                "archive_count": len(all_archive_events),
                "articles": articles,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    # 每日存档：archive/YYYY-MM-DD.html + .md，同日多次运行以最后一次为准
    day = dt_cn.strftime("%Y-%m-%d")
    snapshot_html = render_html(articles, source_report, link_prefix="../", snapshot_label=day, **common)
    (archive_dir / f"{day}.html").write_text(snapshot_html, encoding="utf-8")
    (archive_dir / f"{day}.md").write_text(md_text, encoding="utf-8")

    meta_path = archive_dir / "archive_meta.json"
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
    except json.JSONDecodeError:
        meta = {}
    meta[day] = {"count": len(articles), "high": sum(1 for a in articles if a.get("shock_level") == "high")}
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    entries = [
        {"date": d, "file": f"{d}.html", "count": v.get("count", 0), "high": v.get("high", 0)}
        for d, v in sorted(meta.items(), reverse=True)
        if (archive_dir / f"{d}.html").exists()
    ]
    (archive_dir / "index.html").write_text(render_archive_index(entries), encoding="utf-8")

    return {"html": html_path, "md": md_path, "csv": csv_path, "fx": fx_path, "json": json_path, "archive": archive_dir}
