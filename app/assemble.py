#!/usr/bin/env python3
"""东盟 11 国总览汇编模块：汇总各国运行成果，产出
1) output/countries_manifest.json                  —— 全站左侧导航实时元数据（11 国今日条数、高冲击数、汇率、状态）
2) output/asean/index.html                         —— 东盟 11 国全景总览页（11 国矩阵卡 + 跨国高冲击要闻流 + 站内精读窗）
3) output/asean/asean_11_countries_latest.pdf      —— 东盟 11 国国别动态合集 PDF（严格 11 页，一国一页，越南排第 1 页）
4) output/asean/briefing_latest.pdf                —— 东盟 11 国联合投行宏观晨报（严格单页 A4 PDF）
5) output/asean/asean_events_dataset.csv           —— 全东盟 11 国合并跨国实证面板 CSV（Stata / Python / Excel 即用）
6) output/asean/asean_fx_rates.csv                 —— 全东盟 11 国合并日度汇率面板 CSV
"""

from __future__ import annotations

import argparse
import re
import csv
import html
import io
import json
import os
import hashlib
import shutil
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

APP_DIR = Path(__file__).resolve().parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from config import (
    ASEAN_COUNTRIES,
    ASEAN_COUNTRY_MAP,
    CATEGORIES,
    CATEGORY_ORDER,
    PROJECT_ROOT,
    get_country_paths,
    get_country_site_meta,
    rel_site_href,
)
from freshness import batch_id, screen_country
from pdf_exporter import count_pdf_pages
import editorial
from indicators import format_fx_value
from pdf_exporter import export_html_to_pdf, render_multipage_pdf_html, render_onepage_pdf_html
from renderer import (
    APP_VERSION,
    SIDEBAR_CSS,
    render_country_sidebar_html,
    render_sidebar_script,
)

TZ_CN = timezone(timedelta(hours=8))
_WEEKDAYS_CN = ("星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日")
SHOCK_RANK = {"high": 3, "medium": 2, "low": 1}


def _read_json_safe(path: Path) -> Dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _read_csv_rows(path: Path) -> List[Dict[str, str]]:
    if not path.is_file():
        return []
    try:
        text = path.read_text(encoding="utf-8-sig")
        return list(csv.DictReader(io.StringIO(text)))
    except Exception:
        return []


def _format_cn_time(iso_str: str) -> str:
    if not iso_str:
        return ""
    try:
        dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
        return dt.astimezone(TZ_CN).strftime("%m-%d %H:%M")
    except Exception:
        return iso_str[:16]


def _pick_flagship_fx(country_meta: Dict[str, Any], fx: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    items = (fx or {}).get("items") or []
    if not items:
        return None
    ccy = str(fx.get("currency") or country_meta["currency"]).upper()
    prefer = "EUR" if ccy == "USD" else "USD"
    chosen = next((r for r in items if r.get("code") == prefer and r.get("sell")), None)
    if chosen is None:
        chosen = next((r for r in items if r.get("sell")), None)
    if chosen is None:
        return None
    return {
        "pair": f"{chosen['code']}/{ccy}",
        "code": chosen["code"],
        "currency": ccy,
        "sell": chosen["sell"],
        "sell_fmt": format_fx_value(chosen["sell"]),
        "chg_pct": chosen.get("chg_pct"),
        "source": fx.get("source", ""),
    }


def _merge_panel_events(base_dir: Path) -> tuple[str, int]:
    """合并东盟 11 国各自的 events_dataset.csv 为标准化跨国实证面板 CSV。"""
    fieldnames = [
        "country_code",
        "country_zh",
        "country_en",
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
    all_rows: List[Dict[str, str]] = []
    for c in ASEAN_COUNTRIES:
        out_dir = get_country_paths(c["code"], base_dir)["output"]
        rows = _read_csv_rows(out_dir / "events_dataset.csv")
        for r in rows:
            row = {k: r.get(k, "") for k in fieldnames}
            if not row["country_code"]:
                row["country_code"] = c["code"].upper()
            if not row["country_zh"]:
                row["country_zh"] = c["name_zh"]
            if not row["country_en"]:
                row["country_en"] = c["name_en"]
            all_rows.append(row)

    all_rows.sort(key=lambda r: (r.get("published_at_cn", ""), r.get("country_code", "")), reverse=True)
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fieldnames)
    writer.writeheader()
    writer.writerows(all_rows)
    return buf.getvalue(), len(all_rows)


def _merge_panel_fx(base_dir: Path) -> tuple[str, int]:
    """合并东盟 11 国各自的 fx_rates.csv 为标准化跨国汇率面板 CSV。"""
    fieldnames = [
        "country_code",
        "country_zh",
        "local_currency",
        "snap_date",
        "as_of",
        "source",
        "currency",
        "buy",
        "transfer",
        "sell",
    ]
    all_rows: List[Dict[str, str]] = []
    for c in ASEAN_COUNTRIES:
        out_dir = get_country_paths(c["code"], base_dir)["output"]
        rows = _read_csv_rows(out_dir / "fx_rates.csv")
        for r in rows:
            row = {
                "country_code": r.get("country_code") or c["code"].upper(),
                "country_zh": r.get("country_zh") or c["name_zh"],
                "local_currency": r.get("local_currency") or c["currency"],
                "snap_date": r.get("snap_date", ""),
                "as_of": r.get("as_of") or r.get("as_of_vn_time", ""),
                "source": r.get("source", ""),
                "currency": r.get("currency", ""),
                "buy": r.get("buy", ""),
                "transfer": r.get("transfer", ""),
                "sell": r.get("sell", ""),
            }
            all_rows.append(row)

    all_rows.sort(key=lambda r: (r.get("snap_date", ""), r.get("country_code", ""), r.get("currency", "")), reverse=True)
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fieldnames)
    writer.writeheader()
    writer.writerows(all_rows)
    return buf.getvalue(), len(all_rows)


def _select_regional_top_articles(
    per_country_articles: Dict[str, List[Dict[str, Any]]],
    limit: int = 24,
) -> List[Dict[str, Any]]:
    """按国别轮询 + 高冲击优先，均衡遴选全东盟当日 Top N 联合晨报条目。"""
    # 先确保每个有新闻的国家至少入选 1–2 条最高冲击要闻，避免单一国家霸屏
    queues: Dict[str, List[Dict[str, Any]]] = {}
    for c in ASEAN_COUNTRIES:
        code = c["code"]
        arts = list(per_country_articles.get(code) or [])
        arts.sort(
            key=lambda a: (
                SHOCK_RANK.get(a.get("shock_level", "low"), 1),
                int(a.get("source_count") or 1),
                int(a.get("importance") or 3),
                a.get("published_at", ""),
            ),
            reverse=True,
        )
        if arts:
            queues[code] = arts

    selected: List[Dict[str, Any]] = []
    seen: set = set()
    # 同一篇报道可能同时被两国收录，速览只展示一次，国别页均保留。
    def key(article):
        return re.sub(r"[\W_]", "", (article.get("title") or "").casefold()) or article["id"]

    max_rounds = 6
    for r_idx in range(max_rounds):
        for c in ASEAN_COUNTRIES:
            code = c["code"]
            q = queues.get(code) or []
            if len(selected) >= limit:
                break
            if r_idx < len(q):
                a = q[r_idx]
                uid = key(a)
                if uid not in seen:
                    seen.add(uid)
                    selected.append(a)
        if len(selected) >= limit:
            break

    if len(selected) < limit:
        rest = [a for q in queues.values() for a in q]
        rest.sort(
            key=lambda a: (
                SHOCK_RANK.get(a.get("shock_level", "low"), 1),
                int(a.get("importance") or 3),
                a.get("published_at", ""),
            ),
            reverse=True,
        )
        for a in rest:
            uid = key(a)
            if uid not in seen:
                seen.add(uid)
                selected.append(a)
                if len(selected) >= limit:
                    break

    selected.sort(
        key=lambda a: (
            SHOCK_RANK.get(a.get("shock_level", "low"), 1),
            int(a.get("importance") or 3),
            a.get("published_at", ""),
        ),
        reverse=True,
    )
    return selected[:limit]


def render_asean_overview_html(
    *,
    manifest: Dict[str, Any],
    all_today_articles: List[Dict[str, Any]],
    total_panel_events: int,
    generated_at: datetime,
    pdf_ok: bool,
    combined_pdf_ok: bool = False,
) -> str:
    """渲染东盟 11 国全景总览页 output/asean/index.html（共用左侧国家切换栏 + 11 国矩阵卡 + 跨国筛选流 + 精读窗）。"""
    dt_cn = generated_at.astimezone(TZ_CN)
    weekday_cn = _WEEKDAYS_CN[dt_cn.weekday()]
    date_long_cn = f"{dt_cn.year}年{dt_cn.month}月{dt_cn.day}日 {weekday_cn}"
    time_hm_cn = dt_cn.strftime("%H:%M")
    day = dt_cn.strftime("%Y-%m-%d")

    countries_map = manifest.get("countries") or {}
    total_curated = int(manifest.get("total_curated") or 0)
    total_high = int(manifest.get("total_high_shocks") or 0)
    active_cnt = sum(1 for v in countries_map.values() if v.get("has_data"))

    sidebar_html = render_country_sidebar_html(
        active_code="asean",
        from_dir="asean",
        manifest=manifest,
    )
    sidebar_js = render_sidebar_script("asean")

    # 顶部东盟核心货币汇率滚动条
    fx_parts: List[str] = []
    for c in ASEAN_COUNTRIES:
        info = countries_map.get(c["code"]) or {}
        fx_top = info.get("flagship_fx")
        if not fx_top:
            continue
        chg = fx_top.get("chg_pct")
        chg_html = ""
        if chg is not None:
            cls = "up" if chg > 0 else ("down" if chg < 0 else "flat")
            chg_html = f'<span class="tk-chg {cls}">{chg:+.2f}%</span>'
        fx_parts.append(
            f'<span class="tk-item">'
            f'<span class="tk-code">{html.escape(fx_top["pair"])}</span>'
            f'<span class="tk-val">{html.escape(fx_top["sell_fmt"])}</span>{chg_html}'
            f"</span>"
        )
    if fx_parts:
        fx_ribbon_html = (
            '<span class="tk-label">ASEAN-11 FX</span>'
            + '<span class="tk-sep">·</span>'.join(fx_parts)
            + '<a class="tk-csv" href="asean_fx_rates.csv" download>11国汇率CSV</a>'
        )
    else:
        fx_ribbon_html = '<span class="tk-label">ASEAN-11 FX 待各成员国首次同步</span>'

    # 11 国快速矩阵卡片
    country_cards: List[str] = []
    for c in ASEAN_COUNTRIES:
        code = c["code"]
        info = countries_map.get(code) or {}
        page_href = rel_site_href("asean", c["output_subdir"], "index.html")
        pdf_rel = rel_site_href("asean", c["output_subdir"], "briefing_latest.pdf")
        has_pdf = bool(info.get("has_pdf"))
        cnt = int(info.get("curated_count") or 0)
        high = int(info.get("high_shocks") or 0)
        top_title = html.escape(str(info.get("top_headline") or "点击进入查看该国当日简报与往期存档"))
        fx_top = info.get("flagship_fx")
        fx_chip = (
            f'<span class="mc-fx">{html.escape(fx_top["pair"])} <strong>{html.escape(fx_top["sell_fmt"])}</strong></span>'
            if fx_top
            else f'<span class="mc-fx">{c["currency"]}</span>'
        )
        shock_badge = f'<span class="mc-shock">⚡ {high} 高冲击</span>' if high else ""
        pdf_btn = (
            f'<a class="mc-pdf" href="{html.escape(pdf_rel)}" download="{html.escape(c["name_zh"])}政经简报_{day}.pdf" title="下载{html.escape(c["name_zh"])}单页A4 PDF">⬇ PDF</a>'
            if has_pdf
            else ""
        )
        stamp = _format_cn_time(info.get("generated_at",""))[-5:]
        notice = "未更新" if info.get("unavailable") else ("今日暂无入选" if not cnt else
                 ("部分信源异常" if info.get("failed_sources") else ("备用源补充" if info.get("recovered_sources") else "")))
        badge = f'<span class="mc-status {"warn" if notice else ""}">{notice} {stamp if not info.get("unavailable") else ""}</span>'
        country_cards.append(
            f'<article class="mc-card">'
            f'<div class="mc-top">'
            f'<a class="mc-title-link" href="{html.escape(page_href)}">'
            f'<span class="mc-flag">{c["flag"]}</span>'
            f'<span class="mc-name">{html.escape(c["name_zh"])}</span>'
            f'<span class="mc-en">{html.escape(c["name_en"])}</span>'
            f'</a>'
            f'{fx_chip}'
            f'</div>'
            f'<div class="mc-stats">'
            f'<span>今日 <strong>{cnt}</strong> 条</span>'
            f'{shock_badge}{badge}'
            f'</div>'
            f'<p class="mc-headline"><a href="{html.escape(page_href)}">{top_title}</a></p>'
            f'<div class="mc-foot">'
            f'<a class="mc-go" href="{html.escape(page_href)}">进入简报 →</a>'
            f'{pdf_btn}'
            f'</div>'
            f'</article>'
        )

    # 国家筛选按钮
    c_filter_btns = [f'<button class="c-pill active" data-cc="all" type="button">全部 11 国 ({len(all_today_articles)})</button>']
    for c in ASEAN_COUNTRIES:
        code = c["code"]
        c_cnt = sum(1 for a in all_today_articles if a.get("country_code") == code)
        if c_cnt:
            c_filter_btns.append(
                f'<button class="c-pill" data-cc="{code}" type="button">{c["flag"]} {html.escape(c["name_zh"])} ({c_cnt})</button>'
            )

    cat_tabs = ['<button class="sec-tab active" data-cat="all" type="button">全部维度</button>']
    for cat in CATEGORY_ORDER:
        cat_tabs.append(f'<button class="sec-tab" data-cat="{cat}" type="button">{html.escape(CATEGORIES[cat]["label"])}</button>')

    combined_pdf_btn_html = (
        f'<a class="util-btn util-btn-accent" href="asean_11_countries_latest.pdf" '
        f'download="东盟11国国别动态合集_{day}.pdf" '
        f'title="下载东盟 11 国合集 PDF（一国一页，共 11 页，越南排第 1 页）">📑 11国合集PDF (11页)</a>'
        if combined_pdf_ok
        else '<a class="util-btn util-btn-accent" href="asean_11_countries_print.html" target="_blank" rel="noopener noreferrer">📑 11国合集打印版</a>'
    )
    pdf_btn_html = (
        f'<a class="util-btn" href="briefing_latest.pdf" download="东盟11国联合晨报_{day}.pdf">⬇ 联合晨报 (1页)</a>'
        if pdf_ok
        else '<a class="util-btn" href="briefing_print.html" target="_blank" rel="noopener noreferrer">⬇ 联合打印版</a>'
    )

    articles_json = json.dumps(all_today_articles, ensure_ascii=False).replace("</", "<\\/")
    cat_meta_json = json.dumps(CATEGORIES, ensure_ascii=False).replace("</", "<\\/")

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <meta name="theme-color" content="#FBF8F3" />
  <title>东盟 11 国国别动态总览 · ASEAN-11 DAILY BRIEFING</title>
  <script>
    (function () {{
      try {{
        var saved = localStorage.getItem("vb_theme");
        if (saved === "dark" || (!saved && window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches)) {{
          document.documentElement.setAttribute("data-theme", "dark");
        }}
      }} catch (e) {{}}
    }})();
  </script>
  <style>
    :root {{
      --bg: #FBF8F3;
      --bg-glass: rgba(251, 248, 243, 0.92);
      --surface: #FFFFFF;
      --surface-warm: #F3EDE2;
      --surface-subtle: #F7F3EB;
      --ink: #121417;
      --ink-body: #373D47;
      --ink-muted: #6E7683;
      --rule: #E6DFD3;
      --rule-strong: #121417;
      --accent: #990F3D;
      --accent-soft: rgba(153, 15, 61, 0.08);
      --up: #0D6B4B;
      --down: #A61B29;
      --font-serif: "Songti SC", "STSong", "Noto Serif SC", "Source Han Serif SC", Georgia, serif;
      --font-sans: -apple-system, BlinkMacSystemFont, "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", system-ui, sans-serif;
    }}
    [data-theme="dark"] {{
      --bg: #0F1216;
      --bg-glass: rgba(15, 18, 22, 0.92);
      --surface: #171B21;
      --surface-warm: #1D232C;
      --surface-subtle: #1B2028;
      --ink: #F3F4F6;
      --ink-body: #C5CBD6;
      --ink-muted: #8A93A2;
      --rule: #262E3B;
      --rule-strong: #E5E7EB;
      --accent: #E85D85;
      --accent-soft: rgba(232, 93, 133, 0.14);
      --up: #34D399;
      --down: #F87171;
    }}
    * {{ box-sizing: border-box; }}
    body {{ margin: 0; background: var(--bg); color: var(--ink); font-family: var(--font-sans); line-height: 1.6; -webkit-font-smoothing: antialiased; }}
    a {{ color: inherit; }}
    .tabular {{ font-variant-numeric: tabular-nums; }}

    .market-ribbon {{ background: var(--surface-warm); border-bottom: 1px solid var(--rule); font-size: 12px; color: var(--ink-body); }}
    .market-ribbon-inner {{ max-width: 1240px; margin: 0 auto; padding: 7px 24px; display: flex; align-items: center; justify-content: space-between; gap: 14px; min-height: 36px; }}
    .tk-track {{ display: flex; align-items: center; gap: 10px; overflow-x: auto; scrollbar-width: none; white-space: nowrap; flex: 1; }}
    .tk-track::-webkit-scrollbar {{ display: none; }}
    .tk-label {{ font-size: 11px; font-weight: 700; letter-spacing: 0.06em; text-transform: uppercase; color: var(--accent); flex-shrink: 0; }}
    .tk-sep {{ color: var(--rule); }}
    .tk-item {{ display: inline-flex; align-items: baseline; gap: 5px; font-variant-numeric: tabular-nums; flex-shrink: 0; }}
    .tk-code {{ font-weight: 600; color: var(--ink-muted); font-size: 11.5px; }}
    .tk-val {{ font-weight: 700; color: var(--ink); }}
    .tk-chg {{ font-weight: 600; font-size: 11px; }}
    .tk-chg.up {{ color: var(--down); }}
    .tk-chg.down {{ color: var(--up); }}
    .tk-chg.flat {{ color: var(--ink-muted); }}
    .tk-csv {{ margin-left: 4px; font-size: 11.5px; color: var(--ink-muted); text-decoration: none; border-bottom: 1px dotted var(--ink-muted); flex-shrink: 0; }}
    .tk-csv:hover {{ color: var(--accent); }}
    .ribbon-stats {{ display: flex; align-items: center; gap: 12px; white-space: nowrap; color: var(--ink-muted); font-size: 11.5px; font-variant-numeric: tabular-nums; flex-shrink: 0; }}
    .ribbon-stats strong {{ color: var(--ink); }}
    .ribbon-stats .accent-num {{ color: var(--accent); }}

    .masthead {{ max-width: 1240px; width: 100%; margin: 0 auto; padding: 14px 24px 0; }}
    .masthead-util {{ display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 10px; padding-bottom: 12px; font-size: 12.5px; color: var(--ink-muted); }}
    .edition-date {{ display: inline-flex; align-items: center; gap: 8px; font-variant-numeric: tabular-nums; }}
    .live-dot {{ width: 6px; height: 6px; border-radius: 50%; background: var(--up); display: inline-block; }}
    .util-actions {{ display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }}
    .util-btn {{ appearance: none; background: transparent; border: 1px solid var(--rule); color: var(--ink-body); padding: 4px 10px; border-radius: 6px; font-size: 12px; font-weight: 500; cursor: pointer; text-decoration: none; display: inline-flex; align-items: center; gap: 4px; transition: all 0.15s ease; }}
    .util-btn:hover {{ border-color: var(--ink); color: var(--ink); background: var(--surface); }}
    .util-btn-accent {{ border-color: var(--accent); color: var(--accent); font-weight: 600; }}
    .util-btn-accent:hover {{ background: var(--accent); color: #fff; border-color: var(--accent); }}

    .masthead-title-block {{ border-top: 2px solid var(--rule-strong); border-bottom: 1px solid var(--rule); position: relative; padding: 18px 0 16px; text-align: center; }}
    .masthead-title-block::before {{ content: ""; position: absolute; top: 3px; left: 0; right: 0; height: 1px; background: var(--rule); }}
    .brand-eyebrow {{ font-size: 11px; font-weight: 700; letter-spacing: 0.18em; text-transform: uppercase; color: var(--accent); margin-bottom: 6px; }}
    .brand-title {{ margin: 0; font-family: var(--font-serif); font-size: clamp(24px, 3vw, 34px); font-weight: 700; letter-spacing: 0.04em; color: var(--ink); }}
    .brand-sub {{ margin: 7px 0 0; font-size: 13.5px; color: var(--ink-muted); }}

    .container {{ max-width: 1240px; width: 100%; margin: 0 auto; padding: 22px 24px 60px; }}
    .sec-head {{ display: flex; align-items: baseline; justify-content: space-between; gap: 12px; border-bottom: 2px solid var(--rule-strong); padding-bottom: 8px; margin-bottom: 16px; }}
    .sec-head h2 {{ margin: 0; font-family: var(--font-serif); font-size: 20px; font-weight: 700; }}
    .sec-kicker {{ font-size: 11px; font-weight: 700; letter-spacing: 0.12em; text-transform: uppercase; color: var(--accent); }}

    .matrix-grid {{ display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 14px; margin-bottom: 34px; }}
    .mc-card {{ background: var(--surface); border: 1px solid var(--rule); border-radius: 10px; padding: 13px 15px; display: flex; flex-direction: column; gap: 8px; transition: border-color 0.15s ease, transform 0.15s ease; }}
    .mc-card:hover {{ border-color: var(--accent); transform: translateY(-1px); }}
    .mc-top {{ display: flex; align-items: center; justify-content: space-between; gap: 8px; }}
    .mc-title-link {{ display: inline-flex; align-items: baseline; gap: 6px; text-decoration: none; min-width: 0; }}
    .mc-flag {{ font-size: 17px; }}
    .mc-name {{ font-family: var(--font-serif); font-size: 16px; font-weight: 700; color: var(--ink); }}
    .mc-en {{ font-size: 11px; color: var(--ink-muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
    .mc-fx {{ font-size: 11px; color: var(--ink-muted); font-variant-numeric: tabular-nums; white-space: nowrap; }}
    .mc-fx strong {{ color: var(--ink); }}
    .mc-stats {{ display: flex; align-items: center; gap: 10px; font-size: 12px; color: var(--ink-muted); font-variant-numeric: tabular-nums; }}
    .mc-stats strong {{ color: var(--ink); }}
    .mc-shock {{ color: var(--accent); font-weight: 700; font-size: 11.5px; }}
    .mc-headline {{ margin: 0; font-size: 13px; color: var(--ink-body); line-height: 1.5; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; flex: 1; }}
    .mc-headline a {{ text-decoration: none; }}
    .mc-headline a:hover {{ color: var(--accent); }}
    .mc-foot {{ display: flex; align-items: center; justify-content: space-between; gap: 8px; padding-top: 8px; border-top: 1px dashed var(--rule); font-size: 12px; }}
    .mc-go {{ color: var(--accent); font-weight: 600; text-decoration: none; }}
    .mc-go:hover {{ text-decoration: underline; }}
    .mc-pdf {{ border: 1px solid var(--rule); border-radius: 5px; padding: 2px 8px; font-size: 11.5px; font-weight: 600; color: var(--ink-body); text-decoration: none; }}
    .mc-pdf:hover {{ border-color: var(--accent); color: var(--accent); }}

    .filter-bar {{ background: var(--surface); border: 1px solid var(--rule); border-radius: 10px; padding: 12px 14px; margin-bottom: 18px; display: flex; flex-direction: column; gap: 10px; }}
    .pill-row {{ display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }}
    .c-pill {{ appearance: none; border: 1px solid var(--rule); background: var(--surface-subtle); color: var(--ink-body); padding: 4px 10px; border-radius: 99px; font-size: 12px; font-weight: 600; cursor: pointer; }}
    .c-pill:hover {{ border-color: var(--accent); color: var(--accent); }}
    .c-pill.active {{ background: var(--accent); border-color: var(--accent); color: #fff; }}
    .dim-row {{ display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; border-top: 1px solid var(--rule); padding-top: 8px; }}
    .sec-tabs {{ display: flex; align-items: center; gap: 4px; flex-wrap: wrap; }}
    .sec-tab {{ appearance: none; border: none; border-bottom: 2px solid transparent; background: transparent; color: var(--ink-muted); padding: 5px 8px; font-size: 13px; font-weight: 600; cursor: pointer; }}
    .sec-tab.active {{ color: var(--ink); border-bottom-color: var(--accent); }}
    .ctrl-right {{ display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }}
    .shock-toggle {{ appearance: none; border: 1px solid var(--rule); background: transparent; color: var(--ink-body); padding: 4px 10px; border-radius: 6px; font-size: 12px; font-weight: 600; cursor: pointer; }}
    .shock-toggle.active {{ background: var(--accent); border-color: var(--accent); color: #fff; }}
    .search-box {{ width: 190px; border: 1px solid var(--rule); background: var(--bg); color: var(--ink); padding: 5px 10px; border-radius: 6px; font-size: 12.5px; }}

    .feed-list {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px; }}
    .ev-card {{ background: var(--surface); border: 1px solid var(--rule); border-radius: 10px; padding: 14px 16px; display: flex; flex-direction: column; gap: 6px; transition: border-color 0.15s ease; }}
    .ev-card:hover {{ border-color: var(--accent); }}
    .ev-meta {{ display: flex; align-items: center; justify-content: space-between; gap: 8px; font-size: 12px; color: var(--ink-muted); flex-wrap: wrap; }}
    .ev-meta-l {{ display: inline-flex; align-items: center; gap: 6px; flex-wrap: wrap; }}
    .ev-ctry {{ font-weight: 700; color: var(--ink); background: var(--surface-warm); padding: 1px 7px; border-radius: 4px; font-size: 11.5px; text-decoration: none; }}
    .ev-ctry:hover {{ color: var(--accent); }}
    .cat-dot {{ width: 7px; height: 7px; border-radius: 50%; display: inline-block; }}
    .ev-shock {{ color: var(--accent); font-weight: 700; }}
    .ev-title {{ margin: 2px 0; font-family: var(--font-serif); font-size: 16.5px; font-weight: 700; line-height: 1.4; cursor: pointer; }}
    .ev-title:hover {{ color: var(--accent); }}
    .ev-sum {{ margin: 0; font-size: 13.5px; color: var(--ink-body); line-height: 1.6; flex: 1; }}
    .ev-foot {{ display: flex; align-items: center; justify-content: space-between; gap: 8px; padding-top: 8px; border-top: 1px solid var(--rule); font-size: 12px; color: var(--ink-muted); }}
    .ev-actions {{ display: inline-flex; align-items: center; gap: 8px; }}
    .read-btn {{ appearance: none; border: 1px solid var(--accent); background: transparent; color: var(--accent); padding: 2px 8px; border-radius: 5px; font-size: 11.5px; font-weight: 600; cursor: pointer; }}
    .read-btn:hover {{ background: var(--accent); color: #fff; }}
    .empty-msg {{ grid-column: 1 / -1; text-align: center; padding: 40px 16px; color: var(--ink-muted); background: var(--surface); border: 1px dashed var(--rule); border-radius: 10px; }}

    /* 站内精读抽屉 */
    .reader-backdrop {{ position: fixed; inset: 0; background: rgba(15, 18, 22, 0.56); backdrop-filter: blur(4px); z-index: 300; display: none; align-items: center; justify-content: center; padding: 20px; }}
    .reader-backdrop.open {{ display: flex; }}
    .reader-sheet {{ width: 100%; max-width: 780px; max-height: 90vh; background: var(--bg); border: 1px solid var(--rule); border-radius: 12px; display: flex; flex-direction: column; overflow: hidden; box-shadow: 0 24px 60px rgba(0, 0, 0, 0.35); }}
    .reader-head {{ padding: 12px 18px; background: var(--surface); border-bottom: 1px solid var(--rule); display: flex; align-items: center; justify-content: space-between; gap: 10px; }}
    .reader-scroll {{ padding: 22px 24px; overflow-y: auto; flex: 1; }}
    .reader-title {{ margin: 0 0 8px; font-family: var(--font-serif); font-size: 22px; line-height: 1.35; }}
    .reader-raw {{ margin: 0 0 14px; font-size: 13px; color: var(--ink-muted); }}
    .reader-box {{ background: var(--surface-warm); border-left: 3px solid var(--accent); border-radius: 0 8px 8px 0; padding: 14px 16px; margin-bottom: 18px; }}
    .reader-para {{ margin: 0 0 12px; font-size: 15px; line-height: 1.82; color: var(--ink); }}
    .reader-foot {{ padding: 12px 18px; background: var(--surface); border-top: 1px solid var(--rule); display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; font-size: 12.5px; }}
    .page-footer {{ margin-top: 36px; padding-top: 16px; border-top: 1px solid var(--rule); display: flex; justify-content: space-between; gap: 12px; flex-wrap: wrap; font-size: 12px; color: var(--ink-muted); }}

    @media (max-width: 1260px) {{
      .matrix-grid {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
    }}
    @media (max-width: 820px) {{
      .matrix-grid, .feed-list {{ grid-template-columns: 1fr; }}
      .ribbon-stats {{ display: none; }}
    }}
{SIDEBAR_CSS}
    {editorial.STYLE}
  </style>
</head>
<body>
<div class="site-shell">
  {sidebar_html}
  <div class="site-main">
    <div class="market-ribbon">
      <div class="market-ribbon-inner">
        <button class="mobile-country-btn" id="mobileCountryBtn" type="button">☰ 🌏 东盟总览 ▾</button>
        <div class="tk-track">{fx_ribbon_html}</div>
        <div class="ribbon-stats">
          <span>成员国 <strong>{active_cnt}/11</strong></span>
          <span>今日汇总 <strong>{total_curated}</strong></span>
          <span>高冲击 <strong class="accent-num">{total_high}</strong></span>
          <span>面板底表 <strong>{total_panel_events}</strong></span>
        </div>
      </div>
    </div>

    <header class="masthead">
      <div class="masthead-util">
        <div class="edition-date">
          <span class="live-dot"></span>
          <span>{date_long_cn}</span>
          <span>·</span>
          <span>更新于 {time_hm_cn} (UTC+8)</span>
        </div>
        <div class="util-actions">
          {combined_pdf_btn_html}
          {pdf_btn_html}
          <a class="util-btn" href="asean_events_dataset.csv" download="asean11_empirical_events_{dt_cn.strftime('%Y%m%d')}.csv">报道 CSV</a>
          <a class="util-btn" href="asean_fx_rates.csv" download="asean11_fx_rates_{dt_cn.strftime('%Y%m%d')}.csv">汇率 CSV</a>
          <button class="util-btn" id="themeToggleBtn" type="button">☾ 深色</button>
          {editorial.MORE}
        </div>
      </div>
      <div class="masthead-title-block">
        <div class="brand-eyebrow">ASEAN DAILY BRIEF</div>
        <h1 class="brand-title">东盟 11 国动态</h1>
        <nav class="jump"><a href="#regions">国别简报</a><a href="#stories">全部新闻</a><a href="#stories" id="jumpSearch">搜索新闻 ↘</a></nav>
        <p class="brand-sub">统一 7 大国别维度（政治 · 经济 · 文化 · 社会 · 生态 · 对外外交 · 军事）· 左侧一键切换各国独立简报、单页 A4 晨报 PDF 与跨国事件底表</p>
      </div>
    </header>

    <main class="container">
      {editorial.front_page(all_today_articles)}
      <div class="sec-head" id="regions">
        <h2>国别简报</h2>
        <span class="sec-kicker">COUNTRY BRIEFS</span>
      </div>
      <section class="matrix-grid">
        {"".join(country_cards)}
      </section>

      <div class="sec-head" id="stories">
        <h2>全部新闻</h2>
        <span class="sec-kicker">NEWS INDEX</span>
      </div>
      <div class="filter-bar">
        <div class="pill-row" id="countryPills">
          {"".join(c_filter_btns)}
        </div>
        <div class="dim-row">
          <div class="sec-tabs" id="catTabs">
            {"".join(cat_tabs)}
          </div>
          <div class="ctrl-right">
            <button class="shock-toggle" id="shockOnlyBtn" type="button">⚡ 仅看高冲击 ({total_high})</button>
            <input class="search-box" id="searchInput" type="search" placeholder="跨国搜政治、经济、外交、防务…" />
          </div>
        </div>
      </div>
      <section class="feed-list" id="feedList"></section>

      <footer class="page-footer">
        <div>仅供内部研究参考 · 东盟 11 国统一金融实证面板框架</div>
        <div class="tabular">v{APP_VERSION} · 面板累计 {total_panel_events} 条</div>
      </footer>
    </main>
  </div>
</div>

<div class="reader-backdrop" id="readerModal" role="dialog" aria-modal="true">
  <div class="reader-sheet">
    <div class="reader-head">
      <div id="readerMeta" style="font-size:12.5px;color:var(--ink-muted)"></div>
      <button class="util-btn util-btn-accent" id="readerCloseBtn" type="button">✕ 关闭</button>
    </div>
    <div class="reader-scroll" id="readerBody"></div>
    <div class="reader-foot" id="readerFoot"></div>
  </div>
</div>

<script>
  const ARTICLES = {articles_json};
  const CAT_META = {cat_meta_json};
  let activeCountry = "all";
  let activeCat = "all";
  let shockOnly = false;
  let kw = "";

  function esc(s) {{
    return String(s || "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }}

  function renderFeed() {{
    const q = kw.trim().toLowerCase();
    const list = ARTICLES.filter((a) => {{
      if (activeCountry !== "all" && a.country_code !== activeCountry) return false;
      if (activeCat !== "all" && a.category !== activeCat) return false;
      if (shockOnly && a.shock_level !== "high") return false;
      if (q && !(a.title + " " + a.summary + " " + a.country_zh + " " + (a.entities || []).join(" ")).toLowerCase().includes(q)) return false;
      return true;
    }});
    const el = document.getElementById("feedList");
    if (!list.length) {{
      el.innerHTML = '<div class="empty-msg">当前筛选条件下暂无符合的新闻，可切换国家或放宽筛选条件。</div>';
      return;
    }}
    el.innerHTML = list.map((a) => {{
      const color = (CAT_META[a.category] && CAT_META[a.category].color) || "#990F3D";
      const catLbl = (CAT_META[a.category] && CAT_META[a.category].label) || "政经";
      const shock = a.shock_level === "high" ? '<span class="ev-shock">⚡ 高冲击</span>' : "";
      return `<article class="ev-card">
        <div class="ev-meta">
          <span class="ev-meta-l">
            <a class="ev-ctry" href="${{esc(a.country_href)}}">${{esc(a.country_flag)}} ${{esc(a.country_zh)}}</a>
            <span class="cat-dot" style="background:${{color}}"></span>
            <span>${{esc(catLbl)}}</span>
            <span>·</span>
            <span>${{esc(a.source_name)}}</span>
            <span>·</span>
            <span class="tabular">${{esc(a.published_display)}}</span>
          </span>
          <span>${{shock}}</span>
        </div>
        <h3 class="ev-title" data-uid="${{esc(a.uid)}}">${{esc(a.title)}}</h3>
        <p class="ev-sum">${{esc(a.summary)}}</p>
        <div class="ev-foot">
          <span>${{(a.entities || []).slice(0, 2).map((e) => "#" + esc(e)).join(" ")}}</span>
          <span class="ev-actions">
            <button class="read-btn" data-uid="${{esc(a.uid)}}" type="button">站内精读</button>
            <a href="${{esc(a.country_href)}}#read-${{esc(a.id)}}" style="color:var(--ink-muted);text-decoration:none">去国别页 ↗</a>
          </span>
        </div>
      </article>`;
    }}).join("");
  }}

  function openReader(uid) {{
    const a = ARTICLES.find((x) => x.uid === uid);
    if (!a) return;
    document.getElementById("readerMeta").textContent = `${{a.country_flag}} ${{a.country_zh}} · ${{a.source_name}} · ${{a.published_display}}`;
    const pts = (a.detail_points || []).map((p) => `<li>${{esc(p)}}</li>`).join("");
    const paras = (a.body_zh || a.body_text || "").split(/\\n\\n+/).filter(Boolean).map((p) => `<p class="reader-para">${{esc(p)}}</p>`).join("");
    document.getElementById("readerBody").innerHTML = `
      <h2 class="reader-title">${{esc(a.title)}}</h2>
      ${{a.raw_title && a.raw_title !== a.title ? `<p class="reader-raw">${{esc(a.raw_title)}}</p>` : ""}}
      <div class="reader-box">
        <div style="font-weight:700;margin-bottom:6px">${{esc(a.summary)}}</div>
        ${{pts ? `<ul style="margin:6px 0 0;padding-left:18px;font-size:13.5px">${{pts}}</ul>` : ""}}
      </div>
      ${{paras || '<p style="color:var(--ink-muted);font-size:13.5px">本条仅有摘要，请打开原文了解详情。</p>'}}
    `;
    document.getElementById("readerFoot").innerHTML = `
      <a class="util-btn util-btn-accent" href="${{esc(a.country_href)}}#read-${{esc(a.id)}}">打开 ${{esc(a.country_zh)}} 国别阅读页 →</a>
      <a class="util-btn" href="${{esc(a.direct_url || a.url)}}" target="_blank" rel="noopener noreferrer">原文 ↗</a>
    `;
    document.getElementById("readerModal").classList.add("open");
  }}

  document.getElementById("jumpSearch").addEventListener("click", () => document.getElementById("searchInput").focus({{preventScroll:true}}));
  document.addEventListener("keydown", (e) => {{
    if (e.key === "Escape") document.getElementById("readerModal").classList.remove("open");
  }});
  document.querySelector("main").addEventListener("click", (e) => {{
    const t = e.target.closest("[data-uid]");
    if (t) openReader(t.getAttribute("data-uid"));
  }});
  document.getElementById("readerCloseBtn").addEventListener("click", () => document.getElementById("readerModal").classList.remove("open"));
  document.getElementById("readerModal").addEventListener("click", (e) => {{
    if (e.target.id === "readerModal") document.getElementById("readerModal").classList.remove("open");
  }});
  document.getElementById("countryPills").addEventListener("click", (e) => {{
    const btn = e.target.closest(".c-pill");
    if (!btn) return;
    document.querySelectorAll(".c-pill").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    activeCountry = btn.getAttribute("data-cc");
    renderFeed();
  }});
  document.getElementById("catTabs").addEventListener("click", (e) => {{
    const btn = e.target.closest(".sec-tab");
    if (!btn) return;
    document.querySelectorAll(".sec-tab").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    activeCat = btn.getAttribute("data-cat");
    renderFeed();
  }});
  document.getElementById("shockOnlyBtn").addEventListener("click", (e) => {{
    shockOnly = !shockOnly;
    e.currentTarget.classList.toggle("active", shockOnly);
    renderFeed();
  }});
  document.getElementById("searchInput").addEventListener("input", (e) => {{
    kw = e.target.value;
    renderFeed();
  }});
  const themeBtn = document.getElementById("themeToggleBtn");
  function syncTheme() {{
    const isDark = document.documentElement.getAttribute("data-theme") === "dark";
    themeBtn.textContent = isDark ? "☀ 纸感" : "☾ 深色";
  }}
  themeBtn.addEventListener("click", () => {{
    const isDark = document.documentElement.getAttribute("data-theme") === "dark";
    if (isDark) {{
      document.documentElement.removeAttribute("data-theme");
      localStorage.setItem("vb_theme", "light");
    }} else {{
      document.documentElement.setAttribute("data-theme", "dark");
      localStorage.setItem("vb_theme", "dark");
    }}
    syncTheme();
  }});
  syncTheme();
  renderFeed();
  {sidebar_js}
</script>
</body>
</html>
"""


def reprint_country_pdfs(pages, countries):
    """仅汇编时同步重排有效的当日单页，保留原始采集时间。"""
    import config
    original = config.ACTIVE_COUNTRY_CODE
    try:
        for page in pages:
            code = page["code"]
            if not countries[code]["has_pdf"]:
                continue
            config.activate_country(code)
            root = page["output_dir"]
            source = root / "briefing_print.html"
            pdf = root / "briefing_latest.pdf"
            source.write_text(render_onepage_pdf_html(
                page["articles"], generated_at=page["generated_at"], fx=page["fx"],
                site_url=page["site_url"], issue_date=page["issue_date"], output_dir=root,
            ), encoding="utf-8")
            if not export_html_to_pdf(source, pdf, timeout=60, expected_pages=1):
                raise RuntimeError(f"{code} 国别 PDF 重排失败，停止发布")
            (root / "archive").mkdir(exist_ok=True)
            shutil.copy2(pdf, root / "archive" / f"{page['issue_date']}.pdf")
    finally:
        config.activate_country(original)


def refresh_country_pages(base_dir, manifest, pages):
    """刷新同日页面样式及侧栏，沿用国别采集时间，历史存档保持原样。"""
    import config
    from renderer import render_html, render_markdown
    original = config.ACTIVE_COUNTRY_CODE
    try:
        for page in pages:
            code = page["code"]
            meta = manifest["countries"][code]
            if not meta["has_data"]:
                continue
            root = get_country_paths(code, base_dir)["output"]
            if not (root / "briefing.md").is_file() or not (root / "events_dataset.csv").is_file():
                continue
            data = _read_json_safe(root / "news.json")
            config.activate_country(code)
            day = manifest["issue_date"]
            if (os.getenv("ITERATE") == "true" or os.getenv("BRIEF_SELECTED") == "none") and meta["generated_at"].startswith(day):
                md = render_markdown(page["articles"], generated_at=datetime.fromisoformat(meta["generated_at"]),
                                     mode_label="审校版")
                (root / "briefing.md").write_text(md, encoding="utf-8")
                (root / "archive" / f"{day}.md").write_text(md, encoding="utf-8")
            common = dict(total_archive_count=meta["archive_count"],
                generated_at=datetime.fromisoformat(meta["generated_at"]),
                llm_enabled=data.get("mode") == "llm", llm_model="",
                markdown_text=(root / "briefing.md").read_text(encoding="utf-8"),
                csv_text=(root / "events_dataset.csv").read_text(encoding="utf-8-sig"),
                fx=page["fx"], manifest=manifest,
            )
            if (os.getenv("ITERATE") == "true" or os.getenv("BRIEF_SELECTED") == "none") and meta["generated_at"].startswith(day):
                archive = render_html(page["articles"], data.get("sources", []), **common,
                    link_prefix="../", snapshot_label=day,
                    from_dir=(meta["output_subdir"] + "/archive").strip("/"),
                    pdf_href=f"{day}.pdf" if meta["has_pdf"] else "",
                    pdf_download_name=f"{meta['name_zh']}国别动态_{day}.pdf")
                (root / "archive" / f"{day}.html").write_text(archive, encoding="utf-8")
            rendered = render_html(page["articles"], data.get("sources", []), **common,
                from_dir=meta["output_subdir"],
                pdf_href="briefing_latest.pdf" if meta["has_pdf"] else "",
                pdf_download_name=f"{meta['name_zh']}国别动态_{manifest['issue_date']}.pdf",
            )
            (root / "index.html").write_text(rendered, encoding="utf-8")
    finally:
        config.activate_country(original)


def assemble_asean(
    base_dir: Path = PROJECT_ROOT,
    *,
    site_url: Optional[str] = None,
    skip_pdf: bool = False,
) -> Dict[str, Any]:
    """汇总全部 11 国产出，生成 manifest、东盟全景总览页、联合单页 PDF 与跨国面板 CSV。"""
    output_root = base_dir / "output"
    asean_dir = output_root / "asean"
    asean_dir.mkdir(parents=True, exist_ok=True)
    asean_archive_dir = asean_dir / "archive"
    asean_archive_dir.mkdir(parents=True, exist_ok=True)

    now = datetime.now(timezone.utc)
    dt_cn = now.astimezone(TZ_CN)
    day = dt_cn.strftime("%Y-%m-%d")
    eff_site_url = (site_url if site_url is not None else os.environ.get("SITE_URL", "")).strip()
    if eff_site_url and not eff_site_url.endswith("/"):
        eff_site_url += "/"

    manifest_countries: Dict[str, Any] = {}
    per_country_articles: Dict[str, List[Dict[str, Any]]] = {}
    country_pages: List[Dict[str, Any]] = []
    all_today_articles: List[Dict[str, Any]] = []
    total_curated = 0
    total_high = 0

    for idx_c, c in enumerate(ASEAN_COUNTRIES, 1):
        code = c["code"]
        c_out = get_country_paths(code, base_dir)["output"]
        news_data = _read_json_safe(c_out / "news.json")
        status_data = _read_json_safe(c_out / "status.json")
        arts, reason, rejected = screen_country(code, news_data, status_data, now)
        if reason or rejected:
            print(f"::warning::{code} {reason} 时间异常 {rejected} 条")
        fx = {} if reason else (news_data.get("fx") or {})
        has_pdf = not reason and not rejected and bool(news_data.get("pdf")) and (c_out / "briefing_latest.pdf").is_file()
        curated_cnt = len(arts)
        high_cnt = sum(1 for a in arts if a.get("shock_level") == "high")
        total_curated += curated_cnt
        total_high += high_cnt

        flagship_fx = _pick_flagship_fx(c, fx)
        top_headline = arts[0].get("title", "") if arts else (reason or "当日暂无符合条件的新闻")
        manifest_countries[code] = {
            "code": code,
            "flag": c["flag"],
            "name_zh": c["name_zh"],
            "name_en": c["name_en"],
            "group": c["group"],
            "currency": c["currency"],
            "output_subdir": c["output_subdir"],
            "has_data": not reason,
            "unavailable": reason,
            "rejected_times": rejected,
            "failed_sources": len(status_data.get("sources_failed") or []),
            "recovered_sources": len(status_data.get("sources_recovered") or []),
            "has_pdf": has_pdf,
            "curated_count": curated_cnt,
            "high_shocks": high_cnt,
            "archive_count": int(news_data.get("archive_count") or 0),
            "generated_at": news_data.get("generated_at", ""),
            "health": "unavailable" if reason else status_data.get("level", "unknown"),
            "top_headline": top_headline,
            "flagship_fx": flagship_fx,
        }

        country_href = rel_site_href("asean", c["output_subdir"], "index.html")
        country_site_url = f"{eff_site_url}{c['output_subdir']}/" if (eff_site_url and c["output_subdir"]) else eff_site_url
        base_meta = get_country_site_meta(code)
        saved_country = news_data.get("country") if isinstance(news_data.get("country"), dict) else {}
        merged_cfg = {**base_meta, **{k: v for k, v in saved_country.items() if v not in (None, "")}}
        country_pages.append(
            {
                "code": code,
                "articles": arts,
                "fx": fx or None,
                "site_url": country_site_url,
                "issue_date": day,
                "output_dir": c_out,
                "country_cfg": base_meta if reason else merged_cfg,
                "unavailable": reason,
                "generated_at": now if reason else datetime.fromisoformat(news_data["generated_at"]),
                "empty_country_label": c["name_zh"],
                "badge_label": f"东盟11国合集 · {idx_c}/{len(ASEAN_COUNTRIES)}",
            }
        )
        enriched_arts: List[Dict[str, Any]] = []
        for a in arts:
            item = {
                "photo": editorial.photo_href(a, c["output_subdir"]),
                "uid": f"{code}:{a['id']}",
                "id": a["id"],
                "country_code": code,
                "country_zh": c["name_zh"],
                "country_flag": c["flag"],
                "country_href": country_href,
                "country_site_url": country_site_url,
                "category": a.get("category") if a.get("category") in CATEGORIES else "economy",
                "title": a.get("title", ""),
                "raw_title": a.get("raw_title", ""),
                "summary": a.get("summary", ""),
                "body_text": (a.get("body_text") or a.get("raw_summary") or "")[:2400],
                "body_zh": (a.get("body_zh") or "")[:2800],
                "detail_points": (a.get("detail_points") or [])[:4],
                "source_name": a.get("source_name", ""),
                "source_count": int(a.get("source_count") or 1),
                "published_at": a.get("published_at", ""),
                "published_display": _format_cn_time(a.get("published_at", "")),
                "shock_level": a.get("shock_level", "low"),
                "sentiment": a.get("sentiment", "neutral"),
                "importance": int(a.get("importance") or 3),
                "entities": a.get("entities") or [],
                "url": a.get("url", ""),
                "direct_url": a.get("direct_url") or a.get("resolved_url") or a.get("url", ""),
            }
            enriched_arts.append(item)
            all_today_articles.append(item)
        per_country_articles[code] = enriched_arts

    all_today_articles.sort(
        key=lambda a: (
            SHOCK_RANK.get(a.get("shock_level", "low"), 1),
            int(a.get("importance") or 3),
            a.get("published_at", ""),
        ),
        reverse=True,
    )

    # 2. 合并全东盟 11 国实证事件底表与汇率面板 CSV
    if batch_id() and not any(v["has_data"] for v in manifest_countries.values()):
        raise RuntimeError("全部国别产物失效，保留上次发布并停止发信")
    panel_csv, total_panel_events = _merge_panel_events(base_dir)
    (asean_dir / "asean_events_dataset.csv").write_text(panel_csv, encoding="utf-8-sig")
    panel_fx_csv, total_panel_fx = _merge_panel_fx(base_dir)
    (asean_dir / "asean_fx_rates.csv").write_text(panel_fx_csv, encoding="utf-8-sig")

    if not skip_pdf and (os.getenv("BRIEF_SELECTED") == "none" or os.getenv("ITERATE") == "true"):
        reprint_country_pdfs(country_pages, manifest_countries)

    # 3A. 生成东盟 11 国合集 PDF（严格 11 页，一国一页，越南排第 1 页）
    combined_print_html = asean_dir / "asean_11_countries_print.html"
    combined_pdf_path = asean_dir / "asean_11_countries_latest.pdf"
    combined_print_text = render_multipage_pdf_html(
        country_pages,
        generated_at=now,
        issue_date=day,
        doc_title="东盟 11 国国别动态每日合集",
    )
    combined_print_html.write_text(combined_print_text, encoding="utf-8")
    combined_pdf_ok = (
        False
        if skip_pdf
        else export_html_to_pdf(
            combined_print_html,
            combined_pdf_path,
            timeout=60,
            expected_pages=len(ASEAN_COUNTRIES),
        )
    )
    if combined_pdf_ok:
        shutil.copy2(combined_pdf_path, asean_archive_dir / f"{day}_11countries.pdf")
    has_combined_pdf = combined_pdf_ok
    if not combined_pdf_ok and not skip_pdf:
        raise RuntimeError("本期合集 PDF 生成失败，停止发布和发信")

    # 3B. 生成东盟 11 国联合投行宏观晨报（严格单页 A4 PDF）
    top_regional = _select_regional_top_articles(per_country_articles, limit=24)
    regional_fx_items: List[Dict[str, Any]] = []
    for k_code, k_sub in (("vn", "越南盾"), ("id", "印尼盾"), ("th", "泰铢"), ("sg", "新元"), ("my", "林吉特")):
        f_top = (manifest_countries.get(k_code) or {}).get("flagship_fx")
        if f_top:
            regional_fx_items.append(
                {
                    "code": f_top["code"],
                    "pair": f"{f_top['code']} / {f_top['currency']}",
                    "sub": k_sub,
                    "sell": f_top["sell"],
                    "chg_pct": f_top.get("chg_pct"),
                }
            )
        if len(regional_fx_items) >= 3:
            break

    asean_print_html = asean_dir / "briefing_print.html"
    asean_pdf_path = asean_dir / "briefing_latest.pdf"
    asean_print_text = render_onepage_pdf_html(
        top_regional,
        generated_at=now,
        fx={"items": regional_fx_items} if regional_fx_items else None,
        site_url=f"{eff_site_url}asean/" if eff_site_url else "",
        issue_date=day,
        output_dir=asean_dir,
        title_override="东盟 11 国国别动态联合晨报",
        title_en_override="ASEAN-11 DAILY BRIEFING",
        subtitle_override="东盟全成员国（含东帝汶）政治、经济、文化、社会、生态、对外外交与军事每日联合追踪",
        empty_country_label="东盟11国",
    )
    asean_print_html.write_text(asean_print_text, encoding="utf-8")
    pdf_ok = False if skip_pdf else export_html_to_pdf(asean_print_html, asean_pdf_path, expected_pages=1)
    if pdf_ok:
        shutil.copy2(asean_pdf_path, asean_archive_dir / f"{day}.pdf")
    has_asean_pdf = pdf_ok
    if not pdf_ok and not skip_pdf:
        raise RuntimeError("本期区域单页 PDF 生成失败，停止发布")

    # 1. 写入全站 manifest（供 11 国页面左侧边栏实时拉取角标与合集 PDF 路径）
    manifest = {
        "generated_at": dt_cn.isoformat(),
        "batch_id": batch_id(),
        "combined_sha256": hashlib.sha256(combined_pdf_path.read_bytes()).hexdigest() if combined_pdf_ok else "",
        "unavailable": [v["name_zh"] for v in manifest_countries.values() if v["unavailable"]],
        "issue_date": day,
        "total_countries": len(ASEAN_COUNTRIES),
        "total_curated": total_curated,
        "total_high_shocks": total_high,
        "combined_pdf": "asean/asean_11_countries_latest.pdf" if has_combined_pdf else "",
        "countries": manifest_countries,
    }
    manifest_path = output_root / "countries_manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    refresh_country_pages(base_dir, manifest, country_pages)

    # 4. 生成东盟全景总览网页 output/asean/index.html
    overview_html = render_asean_overview_html(
        manifest=manifest,
        all_today_articles=all_today_articles,
        total_panel_events=total_panel_events,
        generated_at=now,
        pdf_ok=has_asean_pdf,
        combined_pdf_ok=has_combined_pdf,
    )
    if os.environ.get("GITHUB_STEP_SUMMARY") and batch_id():
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as log:
            print(f"### {day} 国别核查", file=log)
            for row in manifest_countries.values():
                print(f"- {row['name_zh']} · {row['curated_count']} 条 · "
                      f"{row['unavailable'] or row['health']} · 时间异常 {row['rejected_times']} 条", file=log)
    overview_path = asean_dir / "index.html"
    overview_path.write_text(overview_html, encoding="utf-8")

    print(
        f"[🌏 东盟 11 国总览] 汇编完成: 今日汇总 {total_curated} 条（高冲击 {total_high} 条）"
        f" | 面板底表 {total_panel_events} 条 | 汇率记录 {total_panel_fx} 条"
        f" | 11国合集PDF(11页): {'已生成' if combined_pdf_ok else '仅打印HTML'}"
        f" | 联合晨报PDF(1页): {'已生成' if pdf_ok else '仅打印HTML'}"
    )
    return {
        "manifest": manifest_path,
        "overview_html": overview_path,
        "panel_csv": asean_dir / "asean_events_dataset.csv",
        "panel_fx_csv": asean_dir / "asean_fx_rates.csv",
        "combined_pdf": combined_pdf_path if combined_pdf_ok else None,
        "pdf": asean_pdf_path if pdf_ok else None,
        "total_curated": total_curated,
        "total_high_shocks": total_high,
        "total_panel_events": total_panel_events,
    }


def _dispatch_combined_email(base_dir: Path, *, strict: bool = False) -> Dict[str, Any]:
    from notifier import send_asean_combined_email

    output_root = base_dir / "output"
    pdf_path = output_root / "asean" / "asean_11_countries_latest.pdf"
    manifest = _read_json_safe(output_root / "countries_manifest.json")
    site_url = os.environ.get("SITE_URL", "").strip()
    payload = pdf_path.read_bytes() if pdf_path.is_file() else b""
    if (manifest.get("issue_date") != datetime.now(TZ_CN).date().isoformat()
            or (batch_id() and batch_id() != manifest.get("batch_id"))
            or not manifest.get("total_curated")
            or manifest.get("combined_sha256") != hashlib.sha256(payload).hexdigest()
            or count_pdf_pages(payload) != len(ASEAN_COUNTRIES)):
        raise RuntimeError("附件日期、批次、内容或页数无效，取消发信")
    res = send_asean_combined_email(pdf_path=pdf_path, manifest=manifest, site_url=site_url)
    receipt = f"邮件 {manifest['issue_date']} · SMTP {res.get('status')} · SHA256 {manifest['combined_sha256']}"
    print(receipt)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as log:
            print(receipt, file=log)
    if strict and res.get("status") != "sent":
        raise SystemExit(1)
    return res


def main() -> None:
    parser = argparse.ArgumentParser(description="汇总东盟 11 国简报产出并生成全景总览、11 国合集 PDF、面板 CSV 与邮件推送")
    parser.add_argument("--skip-pdf", action="store_true", help="跳过 PDF 导出")
    parser.add_argument("--send-email", action="store_true", help="汇编完成后发送 11 国合集 PDF 邮件")
    parser.add_argument("--email-only", action="store_true", help="仅使用已生成的 11 国合集 PDF 发送邮件（不重新汇编）")
    parser.add_argument("--strict-email", action="store_true", help="邮件发送失败时以非零状态码退出")
    args = parser.parse_args()
    if args.email_only:
        _dispatch_combined_email(PROJECT_ROOT, strict=args.strict_email)
        return
    assemble_asean(PROJECT_ROOT, skip_pdf=args.skip_pdf)
    if args.send_email:
        _dispatch_combined_email(PROJECT_ROOT, strict=args.strict_email)


if __name__ == "__main__":
    main()
