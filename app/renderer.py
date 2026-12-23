"""金融实证版渲染层：输出 5 份标准化成果
1) output/index.html          —— FT/经济学人智库晨报风图文看板（上图下文卡片 / 左图右文列表 / 极简早报）
2) output/briefing_latest.pdf —— 严格单页 A4 极简早报 PDF（同步存档至 output/archive/YYYY-MM-DD.pdf）
3) output/events_dataset.csv  —— 可直接导入 Stata / Python / Excel 的纵向实证事件底表（UTF-8 BOM）
4) output/briefing.md         —— 5 维分类 Markdown 周报/日报
5) output/news.json           —— 结构化 JSON 数据
"""

from __future__ import annotations

import csv
import html
import io
import json
import os
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from config import (
    ASEAN_COUNTRIES,
    ASEAN_COUNTRY_MAP,
    CATEGORIES,
    CATEGORY_ORDER,
    COUNTRY_CONFIG,
    PROJECT_ROOT,
    rel_site_href,
    root_prefix_for,
)
import editorial
from indicators import format_fx_value
from pdf_exporter import export_html_to_pdf, render_onepage_pdf_html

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
    c_code = str(COUNTRY_CONFIG.get("code", "vn")).upper()
    c_zh = str(COUNTRY_CONFIG.get("name_zh", "越南"))
    c_en = str(COUNTRY_CONFIG.get("name_en", "Vietnam"))
    writer.writerow(
        [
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
    )
    for ev in events:
        cat = ev.get("category") if ev.get("category") in CATEGORIES else "economy"
        writer.writerow(
            [
                str(ev.get("country_code") or c_code).upper(),
                str(ev.get("country_zh") or c_zh),
                str(ev.get("country_en") or c_en),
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


_WEEKDAYS_CN = ("星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日")

SIDEBAR_CSS = """
    /* ---- 左侧东盟 11 国导航栏（FT / EIU 报刊终端风）---- */
    .site-shell {
      display: flex;
      min-height: 100vh;
      align-items: stretch;
    }

    .site-main {
      flex: 1;
      min-width: 0;
      display: flex;
      flex-direction: column;
    }

    .site-main > .market-ribbon,
    .site-main > .section-nav-wrap,
    .site-main > .container,
    .site-main > .masthead {
      width: 100%;
    }

    .country-sidebar {
      width: 224px;
      flex: 0 0 224px;
      position: sticky;
      top: 0;
      height: 100vh;
      overflow-y: auto;
      background: var(--surface-subtle, #F5EFE4);
      border-right: 1px solid var(--rule);
      padding: 14px 10px 16px;
      display: flex;
      flex-direction: column;
      z-index: 70;
      scrollbar-width: thin;
    }

    [data-theme="dark"] .country-sidebar {
      background: #12161C;
    }

    .sb-head {
      display: flex;
      align-items: flex-start;
      justify-content: space-between;
      gap: 8px;
      padding: 2px 6px 12px;
      border-bottom: 1px solid var(--rule);
      margin-bottom: 10px;
    }

    .sb-eyebrow {
      font-size: 9.5px;
      font-weight: 700;
      letter-spacing: 0.14em;
      text-transform: uppercase;
      color: var(--accent);
      line-height: 1.2;
    }

    .sb-brand {
      margin: 3px 0 0;
      font-family: var(--font-serif);
      font-size: 16px;
      font-weight: 700;
      color: var(--ink);
      letter-spacing: 0.03em;
      line-height: 1.25;
    }

    .sb-close-btn {
      display: none;
      appearance: none;
      border: 1px solid var(--rule);
      background: var(--surface);
      color: var(--ink-body);
      width: 28px;
      height: 28px;
      border-radius: 6px;
      font-size: 13px;
      cursor: pointer;
      flex-shrink: 0;
    }

    .sb-group-label {
      font-size: 10px;
      font-weight: 700;
      letter-spacing: 0.08em;
      text-transform: uppercase;
      color: var(--ink-muted);
      padding: 10px 8px 5px;
    }

    .sb-nav {
      display: flex;
      flex-direction: column;
      gap: 2px;
      flex: 1;
    }

    .sb-item {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      padding: 7px 9px;
      border-radius: 7px;
      text-decoration: none;
      color: var(--ink-body);
      font-size: 13px;
      font-weight: 500;
      border: 1px solid transparent;
      border-left: 3px solid transparent;
      transition: background 0.14s ease, color 0.14s ease, border-color 0.14s ease;
    }

    .sb-item:hover {
      background: var(--surface);
      color: var(--ink);
      border-color: var(--rule);
      border-left-color: var(--rule-strong);
    }

    .sb-item.active {
      background: var(--surface);
      color: var(--accent);
      font-weight: 700;
      border-color: var(--rule);
      border-left: 3px solid var(--accent);
      box-shadow: 0 1px 2px rgba(18, 20, 23, 0.05);
    }

    .sb-item.sb-overview {
      margin-bottom: 2px;
      font-weight: 600;
    }

    .sb-left {
      display: inline-flex;
      align-items: center;
      gap: 7px;
      min-width: 0;
    }

    .sb-flag {
      font-size: 15px;
      line-height: 1;
      flex-shrink: 0;
    }

    .sb-name {
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }

    .sb-code {
      font-size: 10px;
      font-weight: 600;
      color: var(--ink-muted);
      letter-spacing: 0.04em;
    }

    .sb-right {
      display: inline-flex;
      align-items: center;
      gap: 4px;
      flex-shrink: 0;
      font-variant-numeric: tabular-nums;
    }

    .sb-shock-dot {
      width: 5px;
      height: 5px;
      border-radius: 50%;
      background: var(--accent);
      display: none;
    }

    .sb-shock-dot.show {
      display: inline-block;
    }

    .sb-cnt {
      font-size: 11px;
      font-weight: 600;
      color: var(--ink-muted);
      background: var(--surface-warm, #EDE5D8);
      padding: 1px 6px;
      border-radius: 99px;
      min-width: 22px;
      text-align: center;
    }

    .sb-item.active .sb-cnt {
      background: var(--accent-soft, rgba(153, 15, 61, 0.1));
      color: var(--accent);
    }

    .sb-foot {
      margin-top: 12px;
      padding-top: 10px;
      border-top: 1px solid var(--rule);
      display: flex;
      flex-direction: column;
      gap: 5px;
    }

    .sb-foot-link {
      display: flex;
      align-items: center;
      gap: 6px;
      padding: 6px 8px;
      border-radius: 6px;
      font-size: 11.5px;
      font-weight: 600;
      color: var(--ink-body);
      text-decoration: none;
      border: 1px solid var(--rule);
      background: var(--surface);
      transition: border-color 0.14s ease, color 0.14s ease;
    }

    .sb-foot-link:hover {
      border-color: var(--accent);
      color: var(--accent);
    }

    .mobile-country-btn {
      display: none;
      appearance: none;
      border: 1px solid var(--accent);
      background: var(--surface);
      color: var(--accent);
      padding: 3px 9px;
      border-radius: 6px;
      font-size: 12px;
      font-weight: 700;
      cursor: pointer;
      white-space: nowrap;
      flex-shrink: 0;
      align-items: center;
      gap: 5px;
    }

    .sidebar-backdrop {
      display: none;
      position: fixed;
      inset: 0;
      background: rgba(15, 18, 22, 0.45);
      z-index: 240;
      backdrop-filter: blur(2px);
    }

    .sidebar-backdrop.open {
      display: block;
    }

    @media (max-width: 1280px) {
      .cards-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    }

    @media (max-width: 1080px) {
      .country-sidebar {
        position: fixed;
        left: 0;
        top: 0;
        bottom: 0;
        width: 256px;
        z-index: 250;
        transform: translateX(-100%);
        transition: transform 0.2s ease;
        box-shadow: 0 16px 40px rgba(0, 0, 0, 0.25);
      }
      .country-sidebar.open {
        transform: translateX(0);
      }
      .sb-close-btn {
        display: inline-flex;
        align-items: center;
        justify-content: center;
      }
      .mobile-country-btn {
        display: inline-flex;
      }
    }
"""


def _load_manifest_safe(root_output_dir: Optional[Path] = None) -> Dict[str, Any]:
    base = root_output_dir or (PROJECT_ROOT / "output")
    mpath = base / "countries_manifest.json"
    if not mpath.is_file():
        return {}
    try:
        return json.loads(mpath.read_text(encoding="utf-8"))
    except Exception:
        return {}


def render_country_sidebar_html(
    *,
    active_code: str,
    from_dir: str,
    manifest: Optional[Dict[str, Any]] = None,
    current_count: Optional[int] = None,
    current_high: Optional[int] = None,
) -> str:
    """渲染全站统一的左侧东盟 11 国导航栏（含东盟总览入口、核心6国与新兴5国分组及快捷下载）。"""
    m_countries = (manifest or {}).get("countries") or {}

    def _badge_for(code: str) -> tuple[str, bool]:
        if code == active_code and current_count is not None:
            cnt = current_count
            high = int(current_high or 0)
        elif code in m_countries:
            cnt = m_countries[code].get("curated_count")
            high = int(m_countries[code].get("high_shocks") or 0)
        else:
            cnt = None
            high = 0
        cnt_txt = str(cnt) if cnt is not None else "·"
        return cnt_txt, high > 0

    asean_total = (manifest or {}).get("total_curated")
    asean_cnt_txt = str(asean_total) if asean_total is not None else "11"
    overview_href = rel_site_href(from_dir, "asean", "index.html")
    overview_cls = "sb-item sb-overview active" if active_code == "asean" else "sb-item sb-overview"

    core_items: List[str] = []
    emerging_items: List[str] = []
    for c in ASEAN_COUNTRIES:
        code = c["code"]
        href = rel_site_href(from_dir, c["output_subdir"], "index.html")
        cls = "sb-item active" if active_code == code else "sb-item"
        cnt_txt, has_shock = _badge_for(code)
        dot_cls = "sb-shock-dot show" if has_shock else "sb-shock-dot"
        row = (
            f'<a class="{cls}" href="{html.escape(href)}" data-sb-country="{code}">'
            f'<span class="sb-left">'
            f'<span class="sb-flag">{c["flag"]}</span>'
            f'<span class="sb-name">{html.escape(c["name_zh"])}</span>'
            f'<span class="sb-code">{code.upper()}</span>'
            f"</span>"
            f'<span class="sb-right">'
            f'<span class="{dot_cls}" data-sb-shock="{code}" title="今日含高冲击事件"></span>'
            f'<span class="sb-cnt" data-sb-count="{code}">{html.escape(cnt_txt)}</span>'
            f"</span>"
            f"</a>"
        )
        if c["group"] == "core":
            core_items.append(row)
        else:
            emerging_items.append(row)

    asean_all_pdf_href = rel_site_href(from_dir, "asean", "asean_11_countries_latest.pdf")
    asean_pdf_href = rel_site_href(from_dir, "asean", "briefing_latest.pdf")
    asean_csv_href = rel_site_href(from_dir, "asean", "asean_events_dataset.csv")

    return (
        '<aside class="country-sidebar" id="countrySidebar" aria-label="东盟11国切换导航">'
        '<div class="sb-head">'
        '<div>'
        '<div class="sb-eyebrow">ASEAN / DAILY</div>'
        '<div class="sb-brand">东盟政经简报</div>'
        '</div>'
        '<button class="sb-close-btn" id="sidebarCloseBtn" type="button" aria-label="关闭国家菜单">✕</button>'
        '</div>'
        '<nav class="sb-nav">'
        f'<a class="{overview_cls}" href="{html.escape(overview_href)}" data-sb-country="asean">'
        '<span class="sb-left"><span class="sb-flag">🌏</span><span class="sb-name">东盟全景总览</span></span>'
        f'<span class="sb-right"><span class="sb-cnt" data-sb-count="asean">{html.escape(asean_cnt_txt)}</span></span>'
        '</a>'
        '<div class="sb-group-label">核心经济体 · ASEAN-6</div>'
        + "".join(core_items)
        + '<div class="sb-group-label">新兴与前沿 · CLMBT</div>'
        + "".join(emerging_items)
        + '</nav>'
        '<div class="sb-foot">'
        f'<a class="sb-foot-link" href="{html.escape(asean_all_pdf_href)}" download="东盟11国国别动态合集.pdf">↓　11 国合集 PDF</a>'
        f'<a class="sb-foot-link" href="{html.escape(asean_pdf_href)}" download>↓　联合晨报 PDF</a>'
        f'<a class="sb-foot-link" href="{html.escape(asean_csv_href)}" download>↓　全东盟面板 CSV</a>'
        '</div>'
        '</aside>'
        '<div class="sidebar-backdrop" id="sidebarBackdrop"></div>'
    )


def render_sidebar_script(from_dir: str) -> str:
    """侧边栏移动端抽屉交互 + 自动拉取 countries_manifest.json 实时同步 11 国条目角标。"""
    manifest_url = root_prefix_for(from_dir) + "countries_manifest.json"
    return f"""
    (function initCountrySidebar() {{
      const sb = document.getElementById("countrySidebar");
      const bd = document.getElementById("sidebarBackdrop");
      const openBtn = document.getElementById("mobileCountryBtn");
      const closeBtn = document.getElementById("sidebarCloseBtn");
      function toggle(show) {{
        if (!sb || !bd) return;
        sb.classList.toggle("open", show);
        bd.classList.toggle("open", show);
        document.body.style.overflow = show ? "hidden" : "";
      }}
      if (openBtn) openBtn.addEventListener("click", () => toggle(true));
      if (closeBtn) closeBtn.addEventListener("click", () => toggle(false));
      if (bd) bd.addEventListener("click", () => toggle(false));
      document.addEventListener("keydown", (e) => {{
        if (e.key === "Escape" && sb && sb.classList.contains("open")) toggle(false);
      }});

      if (location.protocol !== "file:") {{
        fetch({json.dumps(manifest_url)}, {{ cache: "no-cache" }})
          .then((r) => (r.ok ? r.json() : null))
          .then((data) => {{
            if (!data || !data.countries) return;
            if (typeof data.total_curated === "number") {{
              const aEl = document.querySelector('[data-sb-count="asean"]');
              if (aEl) aEl.textContent = String(data.total_curated);
            }}
            Object.entries(data.countries).forEach(([code, info]) => {{
              const cEl = document.querySelector('[data-sb-count="' + code + '"]');
              if (cEl && typeof info.curated_count === "number") {{
                cEl.textContent = String(info.curated_count);
              }}
              const sEl = document.querySelector('[data-sb-shock="' + code + '"]');
              if (sEl) {{
                sEl.classList.toggle("show", Number(info.high_shocks || 0) > 0);
              }}
            }});
          }})
          .catch(() => {{}});
      }}
    }})();
"""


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
    pdf_href: str = "",
    pdf_download_name: str = "",
    from_dir: Optional[str] = None,
    manifest: Optional[Dict[str, Any]] = None,
) -> str:
    dt_cn = generated_at.astimezone(TZ_CN)
    weekday_cn = _WEEKDAYS_CN[dt_cn.weekday()]
    date_long_cn = f"{dt_cn.year}年{dt_cn.month}月{dt_cn.day}日 {weekday_cn}"
    time_hm_cn = dt_cn.strftime("%H:%M")
    high_shock_cnt = sum(1 for a in articles if a.get("shock_level") == "high")
    ok_sources = sum(1 for s in source_report if not s.get("error"))

    active_code = str(COUNTRY_CONFIG.get("code") or "vn")
    active_flag = str(COUNTRY_CONFIG.get("flag") or "🇻🇳")
    active_zh = str(COUNTRY_CONFIG.get("name_zh") or "越南")
    active_en_slug = str(COUNTRY_CONFIG.get("name_en") or "Vietnam").lower().replace(" ", "_")
    base_subdir = str(COUNTRY_CONFIG.get("output_subdir") or "")
    if from_dir is None:
        if snapshot_label:
            eff_from_dir = f"{base_subdir}/archive" if base_subdir else "archive"
        else:
            eff_from_dir = base_subdir
    else:
        eff_from_dir = from_dir

    sidebar_html = render_country_sidebar_html(
        active_code=active_code,
        from_dir=eff_from_dir,
        manifest=manifest,
        current_count=len(articles),
        current_high=high_shock_cnt,
    )
    sidebar_js = render_sidebar_script(eff_from_dir)

    # 顶部单行汇率行情条（FT / Bloomberg 风格精简 Ticker）
    fx_ccy = str((fx or {}).get("currency") or COUNTRY_CONFIG.get("currency") or "VND").upper()
    fx_src_label = str((fx or {}).get("source") or COUNTRY_CONFIG.get("fx_source_label") or "参考汇价")
    fx_items_html = ""
    if fx and fx.get("items"):
        parts = []
        for r in fx["items"]:
            if not r.get("sell"):
                continue
            chg = r.get("chg_pct")
            chg_html = ""
            if chg is not None:
                cls = "up" if chg > 0 else ("down" if chg < 0 else "flat")
                chg_html = f'<span class="tk-chg {cls}">{chg:+.2f}%</span>'
            parts.append(
                f'<span class="tk-item">'
                f'<span class="tk-code">{html.escape(r["code"])}/{html.escape(fx_ccy)}</span>'
                f'<span class="tk-val">{format_fx_value(r["sell"])}</span>{chg_html}'
                f"</span>"
            )
        if parts:
            fx_items_html = (
                f'<span class="tk-label">{html.escape(fx_src_label)}</span>'
                + '<span class="tk-sep">·</span>'.join(parts)
                + f'<a class="tk-csv" href="{link_prefix}fx_rates.csv" download title="下载日度汇率序列 CSV">下载汇率</a>'
            )
    if not fx_items_html:
        fx_items_html = f'<span class="tk-label">{html.escape(fx_src_label)} 暂不可用</span>'

    snapshot_html = (
        f'<div class="snapshot-banner">历史存档期次：<strong>{html.escape(snapshot_label)}</strong>'
        f' · <a href="{link_prefix}index.html">返回最新一期简报 →</a></div>'
        if snapshot_label
        else ""
    )

    pdf_label = "下载当期 PDF" if snapshot_label else "下载今日 PDF"
    if pdf_href:
        dl_attr = f' download="{html.escape(pdf_download_name)}"' if pdf_download_name else " download"
        pdf_btn_html = (
            f'<a class="util-btn util-btn-accent" href="{html.escape(pdf_href)}"{dl_attr} '
            f'title="下载单页 A4 极简早报 PDF（与极简早报一致）">⬇ {pdf_label}</a>'
        )
    else:
        pdf_btn_html = (
            f'<a class="util-btn util-btn-accent" href="{link_prefix}briefing_print.html" '
            f'target="_blank" rel="noopener noreferrer" title="打开单页 A4 打印版（可在浏览器另存为 PDF）">⬇ {pdf_label}</a>'
        )

    combined_pdf_href = rel_site_href(eff_from_dir, "asean", "asean_11_countries_latest.pdf")
    day_cn_str = dt_cn.strftime("%Y-%m-%d")
    combined_pdf_btn_html = (
        f'<a class="util-btn" href="{html.escape(combined_pdf_href)}" '
        f'download="东盟11国国别动态合集_{day_cn_str}.pdf" '
        f'title="下载东盟 11 国合集 PDF（一国一页，共 11 页，越南排第 1 页）">📑 11国合集PDF</a>'
        if not snapshot_label
        else ""
    )

    cat_counts = {c: sum(1 for a in articles if a.get("category") == c) for c in CATEGORY_ORDER}
    tab_buttons = [f'<button class="sec-tab active" data-cat="all" type="button">全部 <span class="tab-cnt">{len(articles)}</span></button>']
    for c in CATEGORY_ORDER:
        meta = CATEGORIES[c]
        tab_buttons.append(
            f'<button class="sec-tab" data-cat="{c}" type="button">{html.escape(meta["label"])} <span class="tab-cnt">{cat_counts[c]}</span></button>'
        )
    tabs_html = "\n          ".join(tab_buttons)

    payload = []
    for a in articles:
        cat = a.get("category") if a.get("category") in CATEGORIES else "economy"
        local_img = (a.get("local_image") or "").strip()
        img_src = f"{link_prefix}{local_img}" if local_img else (a.get("image_url") or "")
        direct_url = (a.get("direct_url") or a.get("resolved_url") or a.get("url") or "").strip()
        body_for_reader = (a.get("body_text") or a.get("raw_summary") or "").strip()[:3200]
        payload.append(
            {
                "id": a["id"],
                "category": cat,
                "category_label": CATEGORIES[cat]["label"],
                "category_full": CATEGORIES[cat]["full_label"],
                "category_kicker": CATEGORIES[cat]["en_kicker"],
                "title": a["title"],
                "raw_title": a.get("raw_title") or "",
                "summary": a["summary"],
                "body_text": body_for_reader,
                "body_zh": (a.get("body_zh") or "").strip()[:3600],
                "detail_points": (a.get("detail_points") or [])[:4],
                "image_url": img_src,
                "source_name": a["source_name"],
                "lang": a["lang"],
                "url": a["url"],
                "direct_url": direct_url,
                "evidence_url": a.get("evidence_url") or "",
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
    cat_order_json = json.dumps(CATEGORY_ORDER, ensure_ascii=False)
    footer_mode = "AI 中文实证提炼" if llm_enabled else "规则模式"

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <meta name="apple-mobile-web-app-capable" content="yes" />
  <meta name="mobile-web-app-capable" content="yes" />
  <meta name="apple-mobile-web-app-title" content="{html.escape(active_zh)}简报" />
  <meta name="theme-color" content="#FBF8F3" />
  <title>{html.escape(COUNTRY_CONFIG['title'])} · {html.escape(COUNTRY_CONFIG['title_en'])}</title>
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
      --accent-hover: #7A0B30;
      --accent-soft: rgba(153, 15, 61, 0.08);
      --up: #0D6B4B;
      --down: #A61B29;
      --radius: 10px;
      --shadow-card: 0 1px 2px rgba(18, 20, 23, 0.04);
      --shadow-hover: 0 8px 24px rgba(18, 20, 23, 0.08);
      --font-serif: "Songti SC", "STSong", "Noto Serif SC", "Source Han Serif SC", Georgia, "Times New Roman", serif;
      --font-sans: -apple-system, BlinkMacSystemFont, "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", "Inter", system-ui, sans-serif;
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
      --accent-hover: #F27A9B;
      --accent-soft: rgba(232, 93, 133, 0.14);
      --up: #34D399;
      --down: #F87171;
      --shadow-card: 0 1px 3px rgba(0, 0, 0, 0.28);
      --shadow-hover: 0 10px 28px rgba(0, 0, 0, 0.42);
    }}

    * {{ box-sizing: border-box; }}

    html {{ scroll-behavior: smooth; }}

    body {{
      margin: 0;
      background: var(--bg);
      color: var(--ink);
      font-family: var(--font-sans);
      line-height: 1.6;
      -webkit-font-smoothing: antialiased;
      text-rendering: optimizeLegibility;
    }}

    a {{ color: inherit; }}

    .tabular {{ font-variant-numeric: tabular-nums; }}

    /* ---- 1. 顶部单行汇率与状态行情条 ---- */
    .market-ribbon {{
      background: var(--surface-warm);
      border-bottom: 1px solid var(--rule);
      font-size: 12px;
      color: var(--ink-body);
    }}

    .market-ribbon-inner {{
      max-width: 1240px;
      margin: 0 auto;
      padding: 7px 24px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 16px;
      min-height: 36px;
    }}

    .tk-track {{
      display: flex;
      align-items: center;
      gap: 10px;
      overflow-x: auto;
      scrollbar-width: none;
      white-space: nowrap;
      flex: 1;
    }}

    .tk-track::-webkit-scrollbar {{ display: none; }}

    .tk-label {{
      font-size: 11px;
      font-weight: 700;
      letter-spacing: 0.06em;
      text-transform: uppercase;
      color: var(--accent);
      flex-shrink: 0;
    }}

    .tk-sep {{ color: var(--rule); opacity: 0.9; }}

    .tk-item {{
      display: inline-flex;
      align-items: baseline;
      gap: 5px;
      font-variant-numeric: tabular-nums;
      flex-shrink: 0;
    }}

    .tk-code {{ font-weight: 600; color: var(--ink-muted); font-size: 11.5px; }}
    .tk-val {{ font-weight: 700; color: var(--ink); }}
    .tk-chg {{ font-weight: 600; font-size: 11px; }}
    .tk-chg.up {{ color: var(--down); }}
    .tk-chg.down {{ color: var(--up); }}
    .tk-chg.flat {{ color: var(--ink-muted); }}

    .tk-csv {{
      margin-left: 4px;
      font-size: 11.5px;
      color: var(--ink-muted);
      text-decoration: none;
      border-bottom: 1px dotted var(--ink-muted);
      flex-shrink: 0;
    }}

    .tk-csv:hover {{ color: var(--accent); border-color: var(--accent); }}

    .ribbon-stats {{
      display: flex;
      align-items: center;
      gap: 12px;
      white-space: nowrap;
      color: var(--ink-muted);
      font-size: 11.5px;
      font-variant-numeric: tabular-nums;
      flex-shrink: 0;
    }}

    .ribbon-stats strong {{ color: var(--ink); font-weight: 650; }}
    .ribbon-stats .accent-num {{ color: var(--accent); }}

    /* ---- 2. FT / 经济学人经典报头 ---- */
    .masthead {{
      max-width: 1240px;
      width: 100%;
      margin: 0 auto;
      padding: 14px 24px 0;
    }}

    .masthead-util {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      flex-wrap: wrap;
      gap: 10px;
      padding-bottom: 12px;
      font-size: 12.5px;
      color: var(--ink-muted);
    }}

    .edition-date {{
      display: inline-flex;
      align-items: center;
      gap: 8px;
      font-variant-numeric: tabular-nums;
    }}

    .live-dot {{
      width: 6px;
      height: 6px;
      border-radius: 50%;
      background: var(--up);
      display: inline-block;
    }}

    .util-actions {{
      display: flex;
      align-items: center;
      gap: 6px;
      flex-wrap: wrap;
    }}

    .util-btn {{
      appearance: none;
      background: transparent;
      border: 1px solid var(--rule);
      color: var(--ink-body);
      padding: 4px 10px;
      border-radius: 6px;
      font-size: 12px;
      font-weight: 500;
      cursor: pointer;
      text-decoration: none;
      display: inline-flex;
      align-items: center;
      gap: 4px;
      transition: border-color 0.15s ease, color 0.15s ease, background 0.15s ease;
    }}

    .util-btn:hover {{
      border-color: var(--ink);
      color: var(--ink);
      background: var(--surface);
    }}

    .util-btn-accent {{
      border-color: var(--accent);
      color: var(--accent);
    }}

    .util-btn-accent:hover {{
      background: var(--accent);
      color: #fff;
      border-color: var(--accent);
    }}

    .util-btn:disabled {{ opacity: 0.55; cursor: wait; }}

    .masthead-title-block {{
      border-top: 2px solid var(--rule-strong);
      border-bottom: 1px solid var(--rule);
      position: relative;
      padding: 18px 0 16px;
      text-align: center;
    }}

    .masthead-title-block::before {{
      content: "";
      position: absolute;
      top: 3px;
      left: 0;
      right: 0;
      height: 1px;
      background: var(--rule);
    }}

    .brand-eyebrow {{
      font-size: 11px;
      font-weight: 700;
      letter-spacing: 0.18em;
      text-transform: uppercase;
      color: var(--accent);
      margin-bottom: 6px;
    }}

    .brand-title {{
      margin: 0;
      font-family: var(--font-serif);
      font-size: clamp(26px, 3.2vw, 36px);
      font-weight: 700;
      letter-spacing: 0.04em;
      line-height: 1.2;
      color: var(--ink);
    }}

    .brand-sub {{
      margin: 7px 0 0;
      font-size: 13.5px;
      color: var(--ink-muted);
      letter-spacing: 0.01em;
    }}

    /* ---- 3. 吸顶板块导航与筛选栏 ---- */
    .section-nav-wrap {{
      position: sticky;
      top: 0;
      z-index: 40;
      background: var(--bg-glass);
      backdrop-filter: blur(12px);
      -webkit-backdrop-filter: blur(12px);
      border-bottom: 1px solid var(--rule);
    }}

    .section-nav {{
      max-width: 1240px;
      margin: 0 auto;
      padding: 0 24px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 14px;
      min-height: 48px;
    }}

    .sec-tabs {{
      display: flex;
      align-items: stretch;
      gap: 4px;
      overflow-x: auto;
      scrollbar-width: none;
    }}

    .sec-tabs::-webkit-scrollbar {{ display: none; }}

    .sec-tab {{
      appearance: none;
      border: none;
      border-bottom: 2px solid transparent;
      background: transparent;
      color: var(--ink-muted);
      padding: 12px 10px 10px;
      font-size: 13.5px;
      font-weight: 600;
      cursor: pointer;
      white-space: nowrap;
      transition: color 0.15s ease, border-color 0.15s ease;
    }}

    .sec-tab:hover {{ color: var(--ink); }}

    .sec-tab.active {{
      color: var(--ink);
      border-bottom-color: var(--accent);
    }}

    .tab-cnt {{
      font-size: 11.5px;
      font-weight: 500;
      color: var(--ink-muted);
      margin-left: 2px;
      font-variant-numeric: tabular-nums;
    }}

    .nav-controls {{
      display: flex;
      align-items: center;
      gap: 8px;
      flex-shrink: 0;
    }}

    .shock-toggle {{
      appearance: none;
      border: 1px solid var(--rule);
      background: transparent;
      color: var(--ink-body);
      padding: 5px 10px;
      border-radius: 6px;
      font-size: 12px;
      font-weight: 600;
      cursor: pointer;
      white-space: nowrap;
      transition: all 0.15s ease;
    }}

    .shock-toggle:hover {{ border-color: var(--accent); color: var(--accent); }}
    .shock-toggle.active {{
      background: var(--accent);
      border-color: var(--accent);
      color: #fff;
    }}

    .search-box {{
      width: 175px;
      border: 1px solid var(--rule);
      background: var(--surface);
      color: var(--ink);
      border-radius: 6px;
      padding: 5px 10px;
      font-size: 12.5px;
      outline: none;
      transition: border-color 0.15s ease, width 0.2s ease;
    }}

    .search-box:focus {{ border-color: var(--ink); width: 215px; }}
    .search-box::placeholder {{ color: var(--ink-muted); }}

    .view-switch {{
      display: inline-flex;
      border: 1px solid var(--rule);
      border-radius: 6px;
      overflow: hidden;
      background: var(--surface);
    }}

    .view-btn {{
      appearance: none;
      border: none;
      background: transparent;
      color: var(--ink-muted);
      padding: 5px 9px;
      font-size: 12px;
      font-weight: 600;
      cursor: pointer;
      white-space: nowrap;
      transition: background 0.15s ease, color 0.15s ease;
    }}

    .view-btn + .view-btn {{ border-left: 1px solid var(--rule); }}
    .view-btn:hover {{ color: var(--ink); }}
    .view-btn.active {{ background: var(--ink); color: var(--bg); }}

    /* ---- 主体容器 ---- */
    .container {{
      max-width: 1240px;
      margin: 0 auto;
      padding: 24px 24px 64px;
    }}

    .snapshot-banner {{
      background: var(--surface-warm);
      border-left: 3px solid var(--accent);
      padding: 10px 14px;
      margin-bottom: 20px;
      font-size: 13px;
      color: var(--ink-body);
    }}

    .snapshot-banner a {{ color: var(--accent); font-weight: 600; text-decoration: none; }}

    /* ---- 4. 头版焦点 + 今日速览 (World in Brief) ---- */
    .hero-grid {{
      display: grid;
      grid-template-columns: minmax(0, 7fr) minmax(0, 5fr);
      gap: 28px;
      padding-bottom: 32px;
      margin-bottom: 32px;
      border-bottom: 1px solid var(--rule);
      align-items: stretch;
    }}

    .lead-card {{
      background: var(--surface);
      border: 1px solid var(--rule);
      border-radius: var(--radius);
      overflow: hidden;
      display: flex;
      flex-direction: column;
      box-shadow: var(--shadow-card);
      transition: box-shadow 0.2s ease, border-color 0.2s ease;
    }}

    .lead-card:hover {{
      box-shadow: var(--shadow-hover);
      border-color: var(--ink-muted);
    }}

    .lead-media-link {{
      position: relative;
      display: block;
      width: 100%;
      aspect-ratio: 16 / 9;
      overflow: hidden;
      background: var(--surface-warm);
      text-decoration: none;
    }}

    .lead-media-link img,
    .story-media-link img,
    .split-media-link img {{
      width: 100%;
      height: 100%;
      object-fit: cover;
      display: block;
      transition: transform 0.4s ease;
    }}

    .lead-card:hover .lead-media-link img,
    .story-card:hover .story-media-link img,
    .split-card:hover .split-media-link img {{
      transform: scale(1.028);
    }}

    .lead-body {{
      padding: 20px 22px 18px;
      display: flex;
      flex-direction: column;
      flex: 1;
      justify-content: space-between;
      gap: 12px;
    }}

    .lead-title {{
      margin: 6px 0 10px;
      font-family: var(--font-serif);
      font-size: clamp(20px, 2.1vw, 25px);
      font-weight: 700;
      line-height: 1.35;
      color: var(--ink);
    }}

    .lead-title a {{ text-decoration: none; }}
    .lead-title a:hover {{ color: var(--accent); }}

    .lead-summary {{
      margin: 0;
      font-size: 14.5px;
      line-height: 1.68;
      color: var(--ink-body);
    }}

    /* 右侧：今日速览 · WORLD IN BRIEF */
    .brief-panel {{
      background: var(--surface-warm);
      border-top: 3px solid var(--accent);
      border-radius: 0 0 var(--radius) var(--radius);
      padding: 20px 22px 18px;
      display: flex;
      flex-direction: column;
    }}

    .brief-panel-head {{
      display: flex;
      align-items: baseline;
      justify-content: space-between;
      padding-bottom: 12px;
      margin-bottom: 4px;
      border-bottom: 1px solid var(--rule);
    }}

    .brief-panel-title {{
      margin: 0;
      font-family: var(--font-serif);
      font-size: 18px;
      font-weight: 700;
      color: var(--ink);
      letter-spacing: 0.02em;
    }}

    .brief-panel-kicker {{
      font-size: 10.5px;
      font-weight: 700;
      letter-spacing: 0.14em;
      text-transform: uppercase;
      color: var(--accent);
    }}

    .brief-panel-list {{
      list-style: none;
      margin: 0;
      padding: 0;
      display: flex;
      flex-direction: column;
      flex: 1;
      justify-content: space-between;
    }}

    .wib-item {{
      display: grid;
      grid-template-columns: 28px 1fr;
      gap: 10px;
      padding: 13px 0;
      border-bottom: 1px solid var(--rule);
      align-items: start;
    }}

    .wib-item:last-child {{ border-bottom: none; padding-bottom: 2px; }}

    .wib-num {{
      font-family: var(--font-serif);
      font-size: 16px;
      font-weight: 700;
      color: var(--accent);
      line-height: 1.35;
      font-variant-numeric: tabular-nums;
    }}

    .wib-kicker {{
      display: flex;
      align-items: center;
      gap: 6px;
      font-size: 11.5px;
      color: var(--ink-muted);
      margin-bottom: 3px;
    }}

    .wib-headline {{
      margin: 0 0 4px;
      font-size: 15px;
      font-weight: 650;
      line-height: 1.42;
      color: var(--ink);
    }}

    .wib-headline a {{ text-decoration: none; }}
    .wib-headline a:hover {{ color: var(--accent); }}

    .wib-snippet {{
      margin: 0;
      font-size: 12.5px;
      line-height: 1.5;
      color: var(--ink-body);
      display: -webkit-box;
      -webkit-line-clamp: 2;
      -webkit-box-orient: vertical;
      overflow: hidden;
    }}

    /* ---- 5. 分板块标题（杂志视图） ---- */
    .cat-section {{ margin-bottom: 38px; }}
    .cat-section:last-child {{ margin-bottom: 0; }}

    .section-head {{
      border-top: 2px solid var(--rule-strong);
      padding-top: 12px;
      margin-bottom: 18px;
      display: flex;
      align-items: baseline;
      justify-content: space-between;
      gap: 12px;
      flex-wrap: wrap;
    }}

    .section-head-left {{
      display: flex;
      align-items: baseline;
      gap: 12px;
      flex-wrap: wrap;
    }}

    .section-title {{
      margin: 0;
      font-family: var(--font-serif);
      font-size: 20px;
      font-weight: 700;
      color: var(--ink);
      display: inline-flex;
      align-items: center;
      gap: 8px;
    }}

    .section-kicker {{
      font-size: 10.5px;
      font-weight: 700;
      letter-spacing: 0.12em;
      text-transform: uppercase;
      color: var(--ink-muted);
    }}

    .section-desc {{
      font-size: 12.5px;
      color: var(--ink-muted);
    }}

    /* ---- 6. 现代「上图下文」卡片（Perplexity / Apple News / 财新） ---- */
    .cards-grid {{
      display: grid;
      grid-template-columns: repeat(3, minmax(0, 1fr));
      gap: 20px;
    }}

    .story-card {{
      background: var(--surface);
      border: 1px solid var(--rule);
      border-radius: var(--radius);
      overflow: hidden;
      display: flex;
      flex-direction: column;
      box-shadow: var(--shadow-card);
      transition: transform 0.18s ease, box-shadow 0.2s ease, border-color 0.2s ease;
    }}

    .story-card:hover {{
      transform: translateY(-2px);
      box-shadow: var(--shadow-hover);
      border-color: var(--ink-muted);
    }}

    .story-media-link {{
      position: relative;
      display: block;
      width: 100%;
      aspect-ratio: 16 / 10;
      overflow: hidden;
      background: var(--surface-warm);
      text-decoration: none;
    }}

    .media-shock-tag {{
      position: absolute;
      top: 10px;
      left: 10px;
      background: rgba(153, 15, 61, 0.9);
      color: #fff;
      font-size: 10.5px;
      font-weight: 700;
      letter-spacing: 0.04em;
      padding: 2px 8px;
      border-radius: 4px;
      backdrop-filter: blur(4px);
    }}

    /* 无图快讯：自然纯文字报刊排版（彻底去除突兀大黑块占位） */
    .story-card.text-only {{
      background: linear-gradient(180deg, var(--surface) 0%, var(--surface-subtle) 100%);
    }}

    .story-card.text-only .story-content {{
      padding: 20px 20px 16px;
    }}

    .story-card.text-only .story-title {{
      font-family: var(--font-serif);
      font-size: 18.5px;
      line-height: 1.44;
      -webkit-line-clamp: 3;
      margin-bottom: 10px;
    }}

    .story-card.text-only .story-summary {{
      font-size: 14px;
      line-height: 1.7;
      -webkit-line-clamp: 6;
    }}

    .text-only-kicker {{
      font-size: 10.5px;
      letter-spacing: 0.12em;
      text-transform: uppercase;
      color: var(--ink-muted);
      font-weight: 700;
      margin-bottom: 8px;
    }}

    .split-card.no-media {{
      grid-template-columns: 1fr;
    }}

    .read-inline-btn {{
      appearance: none;
      border: 1px solid var(--rule);
      background: var(--surface-warm);
      color: var(--ink);
      padding: 2px 8px;
      border-radius: 5px;
      font-size: 11.5px;
      font-weight: 600;
      cursor: pointer;
      transition: border-color 0.15s ease, color 0.15s ease, background 0.15s ease;
    }}

    .read-inline-btn:hover {{
      border-color: var(--accent);
      color: var(--accent);
      background: var(--accent-soft);
    }}

    .ext-link {{
      color: var(--ink-muted);
      text-decoration: none;
      font-size: 11.5px;
      font-weight: 500;
    }}

    .ext-link:hover {{ color: var(--accent); }}

    .clickable-trigger {{ cursor: pointer; }}

    .story-content {{
      padding: 15px 17px 14px;
      display: flex;
      flex-direction: column;
      flex: 1;
      justify-content: space-between;
      gap: 10px;
    }}

    .kicker-row {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      font-size: 12px;
      color: var(--ink-muted);
      margin-bottom: 6px;
    }}

    .kicker-left {{
      display: inline-flex;
      align-items: center;
      gap: 6px;
      min-width: 0;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }}

    .cat-dot {{
      width: 6px;
      height: 6px;
      border-radius: 50%;
      flex-shrink: 0;
      display: inline-block;
    }}

    .cat-name {{
      font-weight: 650;
      color: var(--ink-body);
    }}

    .kicker-right {{
      display: inline-flex;
      align-items: center;
      gap: 6px;
      flex-shrink: 0;
      font-size: 11.5px;
      font-weight: 600;
    }}

    .shock-txt {{ color: var(--accent); }}
    .sent-pos {{ color: var(--up); }}
    .sent-neg {{ color: var(--down); }}

    .story-title {{
      margin: 0 0 8px;
      font-size: 16.5px;
      font-weight: 650;
      line-height: 1.42;
      color: var(--ink);
      display: -webkit-box;
      -webkit-line-clamp: 2;
      -webkit-box-orient: vertical;
      overflow: hidden;
    }}

    .story-title a {{ text-decoration: none; }}
    .story-title a:hover {{ color: var(--accent); }}

    .story-summary {{
      margin: 0;
      font-size: 13.5px;
      line-height: 1.62;
      color: var(--ink-body);
      display: -webkit-box;
      -webkit-line-clamp: 3;
      -webkit-box-orient: vertical;
      overflow: hidden;
    }}

    .story-footer {{
      padding-top: 10px;
      border-top: 1px solid var(--rule);
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      flex-wrap: wrap;
      font-size: 11.5px;
      color: var(--ink-muted);
    }}

    .meta-tags {{
      display: inline-flex;
      align-items: center;
      gap: 8px;
      flex-wrap: wrap;
    }}

    .entity-txt {{ color: var(--ink-muted); }}
    .basis-txt {{ color: var(--up); font-weight: 600; }}

    .sources-links {{
      display: inline-flex;
      align-items: center;
      gap: 5px;
      flex-wrap: wrap;
    }}

    .multi-label {{
      color: var(--ink-body);
      font-weight: 600;
    }}

    .rel-src {{
      color: var(--ink-body);
      text-decoration: none;
      padding: 1px 6px;
      border-radius: 4px;
      background: var(--surface-warm);
      border: 1px solid var(--rule);
      font-size: 11px;
      transition: border-color 0.15s ease, color 0.15s ease;
    }}

    .rel-src:hover {{
      border-color: var(--accent);
      color: var(--accent);
    }}

    .read-more {{
      color: var(--ink-body);
      font-weight: 600;
      text-decoration: none;
    }}

    .read-more:hover {{ color: var(--accent); }}

    /* ---- 7. 左图右文列表视图 (Split View) ---- */
    .split-list {{
      max-width: 940px;
      margin: 0 auto;
      display: flex;
      flex-direction: column;
    }}

    .split-card {{
      display: grid;
      grid-template-columns: 220px minmax(0, 1fr);
      gap: 20px;
      padding: 20px 0;
      border-bottom: 1px solid var(--rule);
      align-items: start;
    }}

    .split-card:first-child {{ padding-top: 4px; }}

    .split-media-link {{
      position: relative;
      display: block;
      width: 100%;
      aspect-ratio: 16 / 10;
      border-radius: 8px;
      overflow: hidden;
      background: var(--surface-warm);
      border: 1px solid var(--rule);
      text-decoration: none;
    }}

    .split-body {{
      display: flex;
      flex-direction: column;
      gap: 6px;
      min-width: 0;
    }}

    .split-title {{
      margin: 0;
      font-size: 18px;
      font-weight: 650;
      line-height: 1.38;
      color: var(--ink);
    }}

    .split-title a {{ text-decoration: none; }}
    .split-title a:hover {{ color: var(--accent); }}

    .split-summary {{
      margin: 2px 0 4px;
      font-size: 14px;
      line-height: 1.62;
      color: var(--ink-body);
    }}

    .split-footer {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
      flex-wrap: wrap;
      font-size: 12px;
      color: var(--ink-muted);
      margin-top: 2px;
    }}

    /* ---- 8. 极简早报视图 (Economist World in Brief / Readhub 扫读模式) ---- */
    .brief-stream {{
      max-width: 820px;
      margin: 0 auto;
      background: var(--surface);
      border: 1px solid var(--rule);
      border-top: 3px solid var(--rule-strong);
      border-radius: 0 0 var(--radius) var(--radius);
      padding: 8px 28px 16px;
    }}

    .brief-entry {{
      display: grid;
      grid-template-columns: 38px minmax(0, 1fr);
      gap: 12px;
      padding: 16px 0;
      border-bottom: 1px solid var(--rule);
    }}

    .brief-entry:last-child {{ border-bottom: none; }}

    .brief-idx {{
      font-family: var(--font-serif);
      font-size: 18px;
      font-weight: 700;
      color: var(--accent);
      line-height: 1.35;
      font-variant-numeric: tabular-nums;
    }}

    .brief-entry-title {{
      margin: 2px 0 6px;
      font-size: 16.5px;
      font-weight: 650;
      line-height: 1.42;
      color: var(--ink);
    }}

    .brief-entry-title a {{ text-decoration: none; }}
    .brief-entry-title a:hover {{ color: var(--accent); }}

    .brief-entry-sum {{
      margin: 0 0 8px;
      font-size: 14px;
      line-height: 1.64;
      color: var(--ink-body);
    }}

    /* ---- 空状态 & 页脚 ---- */
    .empty-state {{
      background: var(--surface);
      border: 1px dashed var(--rule);
      border-radius: var(--radius);
      padding: 48px 20px;
      text-align: center;
      color: var(--ink-muted);
      font-size: 14px;
    }}

    .page-footer {{
      margin-top: 48px;
      padding-top: 18px;
      border-top: 2px solid var(--rule-strong);
      font-size: 12px;
      color: var(--ink-muted);
      display: flex;
      flex-direction: column;
      gap: 8px;
    }}

    .footer-top {{
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      gap: 10px;
    }}

    .footer-sources {{
      font-size: 11.5px;
      line-height: 1.65;
      color: var(--ink-muted);
      opacity: 0.9;
    }}

    /* ---- 9. 免梯子站内精读阅读抽屉 (Reader Modal) ---- */
    .reader-backdrop {{
      position: fixed;
      inset: 0;
      z-index: 900;
      background: rgba(15, 18, 22, 0.56);
      backdrop-filter: blur(4px);
      display: none;
      align-items: center;
      justify-content: center;
      padding: 20px;
    }}

    .reader-backdrop.open {{ display: flex; }}

    .reader-sheet {{
      width: 100%;
      max-width: 740px;
      max-height: 88vh;
      background: var(--bg);
      color: var(--ink);
      border: 1px solid var(--rule);
      border-radius: 14px;
      box-shadow: 0 24px 64px rgba(0, 0, 0, 0.34);
      display: flex;
      flex-direction: column;
      overflow: hidden;
    }}

    .reader-head {{
      padding: 13px 20px;
      background: var(--surface);
      border-bottom: 1px solid var(--rule);
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      flex-shrink: 0;
    }}

    .reader-head-meta {{
      display: inline-flex;
      align-items: center;
      gap: 7px;
      font-size: 12.5px;
      color: var(--ink-muted);
      min-width: 0;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }}

    .reader-head-actions {{
      display: inline-flex;
      align-items: center;
      gap: 6px;
      flex-shrink: 0;
    }}

    .reader-scroll {{
      padding: 24px 28px 28px;
      overflow-y: auto;
      flex: 1;
    }}

    .reader-title {{
      margin: 0 0 8px;
      font-family: var(--font-serif);
      font-size: clamp(21px, 2.5vw, 27px);
      font-weight: 700;
      line-height: 1.35;
      color: var(--ink);
    }}

    .reader-raw-title {{
      margin: 0 0 18px;
      font-size: 13.5px;
      line-height: 1.5;
      color: var(--ink-muted);
    }}

    .reader-photo {{
      width: 100%;
      max-height: 360px;
      object-fit: cover;
      border-radius: 10px;
      border: 1px solid var(--rule);
      margin-bottom: 20px;
      display: block;
    }}

    .reader-brief-box {{
      background: var(--surface-warm);
      border-left: 3px solid var(--accent);
      border-radius: 0 8px 8px 0;
      padding: 16px 18px;
      margin-bottom: 22px;
    }}

    .reader-box-label {{
      font-size: 11px;
      font-weight: 700;
      letter-spacing: 0.12em;
      text-transform: uppercase;
      color: var(--accent);
      margin-bottom: 8px;
      display: flex;
      align-items: center;
      justify-content: space-between;
    }}

    .reader-lead-sum {{
      margin: 0 0 10px;
      font-size: 15px;
      font-weight: 600;
      line-height: 1.65;
      color: var(--ink);
    }}

    .reader-points {{
      margin: 8px 0 0;
      padding-left: 18px;
      color: var(--ink-body);
      font-size: 14px;
      line-height: 1.72;
    }}

    .reader-points li {{ margin-bottom: 6px; }}
    .reader-points li:last-child {{ margin-bottom: 0; }}

    .reader-orig-section {{
      border-top: 1px solid var(--rule);
      padding-top: 18px;
    }}

    .reader-sec-head {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      flex-wrap: wrap;
      margin-bottom: 14px;
    }}

    .reader-orig-title {{
      margin: 0;
      font-size: 12.5px;
      font-weight: 700;
      letter-spacing: 0.06em;
      color: var(--ink-muted);
    }}

    .reader-lang-tabs {{
      display: inline-flex;
      border: 1px solid var(--rule);
      border-radius: 6px;
      overflow: hidden;
      background: var(--surface);
    }}

    .reader-lang-btn {{
      appearance: none;
      border: none;
      background: transparent;
      color: var(--ink-muted);
      padding: 4px 10px;
      font-size: 12px;
      font-weight: 600;
      cursor: pointer;
    }}

    .reader-lang-btn + .reader-lang-btn {{ border-left: 1px solid var(--rule); }}
    .reader-lang-btn:hover {{ color: var(--ink); }}
    .reader-lang-btn.active {{ background: var(--accent); color: #fff; }}

    .reader-zh-para {{
      margin: 0 0 15px;
      font-size: 15.5px;
      line-height: 1.85;
      color: var(--ink);
    }}

    .reader-orig-para {{
      margin: 0 0 13px;
      font-size: 14.5px;
      line-height: 1.78;
      color: var(--ink-body);
    }}

    .reader-bi-block {{
      margin-bottom: 16px;
      padding-bottom: 14px;
      border-bottom: 1px dashed var(--rule);
    }}

    .reader-bi-block:last-child {{ border-bottom: none; margin-bottom: 0; padding-bottom: 0; }}

    .reader-bi-zh {{
      margin: 0 0 6px;
      font-size: 15px;
      line-height: 1.78;
      color: var(--ink);
    }}

    .reader-bi-orig {{
      margin: 0;
      font-size: 13px;
      line-height: 1.66;
      color: var(--ink-muted);
    }}

    .reader-orig-empty {{
      font-size: 13.5px;
      color: var(--ink-muted);
      font-style: italic;
    }}

    .reader-foot {{
      padding: 12px 20px;
      background: var(--surface);
      border-top: 1px solid var(--rule);
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
      flex-wrap: wrap;
      flex-shrink: 0;
    }}

    .reader-ext-group {{
      display: inline-flex;
      align-items: center;
      gap: 8px;
      flex-wrap: wrap;
      font-size: 12.5px;
    }}

    .toast {{
      position: fixed;
      right: 22px;
      bottom: 22px;
      background: var(--ink);
      color: var(--bg);
      padding: 10px 16px;
      border-radius: 8px;
      font-size: 13px;
      box-shadow: 0 10px 30px rgba(0, 0, 0, 0.22);
      opacity: 0;
      transform: translateY(8px);
      pointer-events: none;
      transition: all 0.2s ease;
      z-index: 999;
    }}

    .toast.show {{ opacity: 1; transform: translateY(0); }}

    /* ---- 响应式适配 ---- */
    @media (max-width: 1040px) {{
      .cards-grid {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
      .hero-grid {{ grid-template-columns: 1fr; gap: 20px; }}
      .ribbon-stats {{ display: none; }}
    }}

    @media (max-width: 720px) {{
      .market-ribbon-inner, .masthead, .section-nav, .container {{ padding-left: 16px; padding-right: 16px; }}
      .section-nav {{ flex-direction: column; align-items: stretch; padding-top: 4px; padding-bottom: 10px; gap: 8px; }}
      .nav-controls {{ justify-content: space-between; flex-wrap: wrap; }}
      .search-box {{ flex: 1; min-width: 130px; width: auto; }}
      .search-box:focus {{ width: auto; }}
      .cards-grid {{ grid-template-columns: 1fr; gap: 16px; }}
      .split-card {{ grid-template-columns: 1fr; gap: 12px; }}
      .brief-stream {{ padding: 6px 16px 12px; }}
      .masthead-util {{ font-size: 12px; }}
      .reader-backdrop {{ padding: 0; align-items: flex-end; }}
      .reader-sheet {{ max-height: 92vh; border-radius: 14px 14px 0 0; }}
      .reader-scroll {{ padding: 18px 18px 24px; }}
    }}
{SIDEBAR_CSS}
    {editorial.STYLE}
  </style>
</head>
<body>
<div class="site-shell">
  {sidebar_html}
  <div class="site-main">
  <div class="market-ribbon" role="region" aria-label="市场汇率与本期概览">
    <div class="market-ribbon-inner">
      <button class="mobile-country-btn" id="mobileCountryBtn" type="button">☰ {active_flag} {html.escape(active_zh)} ▾</button>
      <div class="tk-track">{fx_items_html}</div>
      <div class="ribbon-stats">
        <span>今日精选 <strong>{len(articles)}</strong></span>
        <span>高冲击 <strong class="accent-num">{high_shock_cnt}</strong></span>
        <span>沉淀底表 <strong>{total_archive_count}</strong></span>
        <span>信源 <strong>{ok_sources}/{len(source_report)}</strong></span>
      </div>
    </div>
  </div>

  <header class="masthead">
    <div class="masthead-util">
      <div class="edition-date">
        <span class="live-dot" aria-hidden="true"></span>
        <span>{date_long_cn}</span>
        <span>·</span>
        <span>更新于 {time_hm_cn} (UTC+8)</span>
      </div>
      <div class="util-actions">
        {pdf_btn_html}
        {combined_pdf_btn_html}
        <a class="util-btn" href="{link_prefix}archive/index.html">往期存档</a>
        <button class="util-btn" id="copyMdBtn" type="button">复制简报</button>
        <button class="util-btn" id="downloadCsvBtn" type="button">导出底表 CSV</button>
        <button class="util-btn" id="refreshBtn" type="button">立即刷新</button>
        <button class="util-btn" id="themeToggleBtn" type="button" aria-label="切换深浅色主题">☾ 深色</button>
          {editorial.MORE}
      </div>
    </div>

    <div class="masthead-title-block">
      <div class="brand-eyebrow">{html.escape(COUNTRY_CONFIG['title_en'])}</div>
      <h1 class="brand-title">{html.escape(COUNTRY_CONFIG['title'])}</h1>
      <p class="brand-sub">{html.escape(COUNTRY_CONFIG['subtitle'])}</p>
    </div>
  </header>

  <nav class="section-nav-wrap" aria-label="研究维度与视图切换">
    <div class="section-nav">
      <div class="sec-tabs" id="catTabs">
        {tabs_html}
      </div>
      <div class="nav-controls">
        <button class="shock-toggle" id="shockOnlyBtn" type="button">⚡ 高冲击 ({high_shock_cnt})</button>
        <input class="search-box" id="searchInput" type="search" placeholder="搜政治、经济、外交、防务、民生…" aria-label="搜索简报" />
        <div class="view-switch" role="group" aria-label="视图切换">
          <button class="view-btn active" data-view="grid" type="button">上图卡片</button>
          <button class="view-btn" data-view="split" type="button">左图列表</button>
          <button class="view-btn" data-view="brief" type="button">极简早报</button>
        </div>
      </div>
    </div>
  </nav>

  <main class="container">
    {snapshot_html}
    {editorial.source_note(source_report)}
    <section id="feedContainer"></section>

    <footer class="page-footer">
      <div class="footer-top">
        <div>{html.escape(COUNTRY_CONFIG['footer_note'])}</div>
        <div class="tabular">{footer_mode} · 信源连通 {ok_sources}/{len(source_report)} · v{APP_VERSION}</div>
      </div>
      <div class="footer-sources" id="sourceStatus"></div>
    </footer>
  </main>
  </div>
</div>

  <div class="reader-backdrop" id="readerModal" role="dialog" aria-modal="true" aria-labelledby="readerTitle">
    <div class="reader-sheet">
      <div class="reader-head">
        <div class="reader-head-meta" id="readerMeta"></div>
        <div class="reader-head-actions">
          <button class="util-btn" id="readerPrevBtn" type="button">← 上一篇</button>
          <button class="util-btn" id="readerNextBtn" type="button">下一篇 →</button>
          <button class="util-btn util-btn-accent" id="readerCloseBtn" type="button" aria-label="关闭阅读窗">✕ 关闭</button>
        </div>
      </div>
      <div class="reader-scroll" id="readerBody"></div>
      <div class="reader-foot" id="readerFoot"></div>
    </div>
  </div>

  <div class="toast" id="toast" role="status" aria-live="polite"></div>

  <script>
    const ARTICLES = {articles_json};
    const SOURCES = {sources_json};
    const BRIEFING_MD = {md_json};
    const EVENTS_CSV = {csv_json};
    const CAT_META = {cat_meta_json};
    const CAT_ORDER = {cat_order_json};
    const UPDATE_LABEL = {json.dumps(COUNTRY_CONFIG['update_time_label'], ensure_ascii=False)};

    let activeCat = "all";
    let activeView = "grid";
    let shockOnly = false;
    let keyword = "";
    let currentFiltered = ARTICLES.slice();
    let currentReaderId = null;
    let readerLangMode = "zh";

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

    function catColor(cat) {{
      return (CAT_META[cat] && CAT_META[cat].color) || "#990F3D";
    }}

    window.handleImgError = function(imgEl) {{
      const wrap = imgEl.parentElement;
      if (!wrap) return;
      const card = wrap.closest("article");
      wrap.remove();
      if (card) {{
        if (card.classList.contains("story-card")) card.classList.add("text-only");
        if (card.classList.contains("split-card")) card.classList.add("no-media");
      }}
    }};

    function mediaImgHtml(item, showShockCorner) {{
      if (!item.image_url) return "";
      const corner = showShockCorner && item.shock_level === "high"
        ? `<span class="media-shock-tag">⚡ 高冲击</span>` : "";
      return `<img src="${{escapeHtml(item.image_url)}}" alt="${{escapeHtml(item.title)}}" loading="lazy" referrerpolicy="no-referrer"
        onerror="handleImgError(this)" />${{corner}}`;
    }}

    function sentimentHtml(sent) {{
      if (sent === "positive") return `<span class="sent-pos">偏多</span>`;
      if (sent === "negative") return `<span class="sent-neg">偏空</span>`;
      return "";
    }}

    function sourcesFooterRight(item) {{
      const rel = (item.related_sources || []).filter((s) => s && s.source_name && s.url);
      const readBtn = `<button class="read-inline-btn" data-open="${{escapeHtml(item.id)}}" type="button">中文全文</button>`;
      if (item.source_count > 1 && rel.length > 1) {{
        const chips = rel.slice(0, 2)
          .map((s) => `<a class="rel-src" href="${{escapeHtml(s.url)}}" target="_blank" rel="noopener noreferrer" title="打开外部原媒体网站（外文原版）">${{escapeHtml(s.source_name)}} ↗</a>`)
          .join("");
        return `<div class="sources-links">${{readBtn}}<span class="multi-label">同题 ${{item.source_count}} 家</span>${{chips}}</div>`;
      }}
      const extUrl = item.direct_url || item.url;
      const tip = extUrl.includes("news.google.com") ? "Google 跳转链接（需海外网络，建议点击中文全文）" : "访问原媒体外部网站（原版语言）";
      return `<div class="sources-links">${{readBtn}}<a class="ext-link" href="${{escapeHtml(extUrl)}}" target="_blank" rel="noopener noreferrer" title="${{tip}}">原外网 ↗</a></div>`;
    }}

    function footerMetaLeft(item) {{
      const basis = item.summary_basis === "fulltext" ? `<span class="basis-txt">正文提炼</span>` : "";
      const ents = (item.entities || []).slice(0, 2)
        .map((e) => `<span class="entity-txt">#${{escapeHtml(e)}}</span>`).join("");
      return `<div class="meta-tags">${{basis}}${{ents}}</div>`;
    }}

    function storyCardHtml(item) {{
      const sent = sentimentHtml(item.sentiment);
      const hasImg = Boolean(item.image_url);
      const shockInline = !hasImg && item.shock_level === "high" ? `<span class="shock-txt">⚡ 高冲击</span>` : "";
      const cardCls = hasImg ? "story-card" : "story-card text-only";
      const topBorder = hasImg ? "" : ` style="border-top:3px solid ${{catColor(item.category)}}"`;
      const mediaBlock = hasImg
        ? `<div class="story-media-link clickable-trigger" data-open="${{escapeHtml(item.id)}}">${{mediaImgHtml(item, true)}}</div>`
        : "";
      const textLeadKicker = hasImg ? "" : `<div class="text-only-kicker">${{escapeHtml(item.category_kicker)}}</div>`;
      const summaryText = (!hasImg && item.detail_points && item.detail_points.length)
        ? `${{item.summary}} ${{item.detail_points[0]}}`
        : item.summary;

      return `<article class="${{cardCls}}"${{topBorder}}>
        ${{mediaBlock}}
        <div class="story-content">
          <div class="clickable-trigger" data-open="${{escapeHtml(item.id)}}">
            ${{textLeadKicker}}
            <div class="kicker-row">
              <div class="kicker-left">
                <span class="cat-dot" style="background:${{catColor(item.category)}}"></span>
                <span class="cat-name">${{escapeHtml(item.category_label)}}</span>
                <span>·</span>
                <span>${{escapeHtml(item.source_name)}}</span>
                <span>·</span>
                <span class="tabular">${{escapeHtml(item.published_display)}}</span>
              </div>
              <div class="kicker-right">${{shockInline}}${{sent}}</div>
            </div>
            <h3 class="story-title"><a href="#read-${{escapeHtml(item.id)}}" data-open="${{escapeHtml(item.id)}}">${{escapeHtml(item.title)}}</a></h3>
            <p class="story-summary">${{escapeHtml(summaryText)}}</p>
          </div>
          <div class="story-footer">
            ${{footerMetaLeft(item)}}
            ${{sourcesFooterRight(item)}}
          </div>
        </div>
      </article>`;
    }}

    function pickHeroAndBrief(list) {{
      if (!list.length) return {{ lead: null, brief: [] }};
      const isGoodHeroPhoto = (a) => Boolean(a.image_url) && !a.image_url.includes("static-images.vnncdn.net");
      const lead = list.find((a) => a.source_count > 1 && isGoodHeroPhoto(a) && a.source_name !== "note")
        || list.find((a) => a.shock_level === "high" && isGoodHeroPhoto(a) && a.source_name !== "note")
        || list.find((a) => isGoodHeroPhoto(a) && a.source_name !== "note")
        || list.find((a) => a.image_url)
        || list[0];
      const others = list.filter((a) => a.id !== lead.id);
      const brief = [];
      const seenCats = new Set([lead.category]);
      for (const a of others) {{
        if (brief.length >= 4) break;
        if (!seenCats.has(a.category)) {{
          brief.push(a);
          seenCats.add(a.category);
        }}
      }}
      for (const a of others) {{
        if (brief.length >= 4) break;
        if (!brief.includes(a)) brief.push(a);
      }}
      return {{ lead, brief }};
    }}

    function heroSectionHtml(lead, brief) {{
      if (!lead) return "";
      const shockTxt = lead.shock_level === "high" ? `<span class="shock-txt">⚡ 高冲击候选</span>` : "";
      const sent = sentimentHtml(lead.sentiment);
      const leadMedia = lead.image_url
        ? `<div class="lead-media-link clickable-trigger" data-open="${{escapeHtml(lead.id)}}">${{mediaImgHtml(lead, false)}}</div>`
        : "";
      const wibRows = brief.map((item, idx) => {{
        const num = String(idx + 1).padStart(2, "0");
        return `<li class="wib-item clickable-trigger" data-open="${{escapeHtml(item.id)}}">
          <div class="wib-num">${{num}}</div>
          <div>
            <div class="wib-kicker">
              <span class="cat-dot" style="background:${{catColor(item.category)}}"></span>
              <span class="cat-name">${{escapeHtml(item.category_label)}}</span>
              <span>·</span>
              <span>${{escapeHtml(item.source_name)}}</span>
            </div>
            <h3 class="wib-headline"><a href="#read-${{escapeHtml(item.id)}}" data-open="${{escapeHtml(item.id)}}">${{escapeHtml(item.title)}}</a></h3>
            <p class="wib-snippet">${{escapeHtml(item.summary)}}</p>
          </div>
        </li>`;
      }}).join("");

      return `<section class="hero-grid" aria-label="头版焦点与今日速览">
        <article class="lead-card">
          ${{leadMedia}}
          <div class="lead-body">
            <div class="clickable-trigger" data-open="${{escapeHtml(lead.id)}}">
              <div class="kicker-row">
                <div class="kicker-left">
                  <span class="cat-dot" style="background:${{catColor(lead.category)}}"></span>
                  <span class="cat-name">${{escapeHtml(lead.category_label)}}</span>
                  <span>·</span>
                  <span>头版焦点</span>
                  <span>·</span>
                  <span>${{escapeHtml(lead.source_name)}}</span>
                  <span>·</span>
                  <span class="tabular">${{escapeHtml(lead.published_display)}}</span>
                </div>
                <div class="kicker-right">${{shockTxt}}${{sent}}</div>
              </div>
              <h2 class="lead-title"><a href="#read-${{escapeHtml(lead.id)}}" data-open="${{escapeHtml(lead.id)}}">${{escapeHtml(lead.title)}}</a></h2>
              <p class="lead-summary">${{escapeHtml(lead.summary)}}</p>
            </div>
            <div class="story-footer">
              ${{footerMetaLeft(lead)}}
              ${{sourcesFooterRight(lead)}}
            </div>
          </div>
        </article>
        <aside class="brief-panel" aria-label="今日速览">
          <div class="brief-panel-head">
            <h2 class="brief-panel-title">今日速览</h2>
            <span class="brief-panel-kicker">WORLD IN BRIEF</span>
          </div>
          <ol class="brief-panel-list">${{wibRows}}</ol>
        </aside>
      </section>`;
    }}

    function splitRowHtml(item) {{
      const shockTxt = item.shock_level === "high" ? `<span class="shock-txt">⚡ 高冲击</span>` : "";
      const sent = sentimentHtml(item.sentiment);
      const hasImg = Boolean(item.image_url);
      const mediaBlock = hasImg
        ? `<div class="split-media-link clickable-trigger" data-open="${{escapeHtml(item.id)}}">${{mediaImgHtml(item, false)}}</div>`
        : "";
      return `<article class="split-card${{hasImg ? "" : " no-media"}}">
        ${{mediaBlock}}
        <div class="split-body">
          <div class="clickable-trigger" data-open="${{escapeHtml(item.id)}}">
            <div class="kicker-row" style="margin-bottom:4px">
              <div class="kicker-left">
                <span class="cat-dot" style="background:${{catColor(item.category)}}"></span>
                <span class="cat-name">${{escapeHtml(item.category_label)}}</span>
                <span>·</span>
                <span>${{escapeHtml(item.source_name)}}</span>
                <span>·</span>
                <span class="tabular">${{escapeHtml(item.published_display)}}</span>
              </div>
              <div class="kicker-right">${{shockTxt}}${{sent}}</div>
            </div>
            <h3 class="split-title"><a href="#read-${{escapeHtml(item.id)}}" data-open="${{escapeHtml(item.id)}}">${{escapeHtml(item.title)}}</a></h3>
            <p class="split-summary">${{escapeHtml(item.summary)}}</p>
          </div>
          <div class="split-footer">
            ${{footerMetaLeft(item)}}
            ${{sourcesFooterRight(item)}}
          </div>
        </div>
      </article>`;
    }}

    function briefEntryHtml(item, idx) {{
      const num = String(idx + 1).padStart(2, "0");
      const shockTxt = item.shock_level === "high" ? `<span class="shock-txt">⚡ 高冲击</span>` : "";
      const sent = sentimentHtml(item.sentiment);
      return `<article class="brief-entry">
        <div class="brief-idx">${{num}}</div>
        <div>
          <div class="clickable-trigger" data-open="${{escapeHtml(item.id)}}">
            <div class="kicker-row" style="margin-bottom:2px">
              <div class="kicker-left">
                <span class="cat-dot" style="background:${{catColor(item.category)}}"></span>
                <span class="cat-name">${{escapeHtml(item.category_label)}}</span>
                <span>·</span>
                <span>${{escapeHtml(item.source_name)}}</span>
                <span>·</span>
                <span class="tabular">${{escapeHtml(item.published_display)}}</span>
              </div>
              <div class="kicker-right">${{shockTxt}}${{sent}}</div>
            </div>
            <h3 class="brief-entry-title"><a href="#read-${{escapeHtml(item.id)}}" data-open="${{escapeHtml(item.id)}}">${{escapeHtml(item.title)}}</a></h3>
            <p class="brief-entry-sum">${{escapeHtml(item.summary)}}</p>
          </div>
          <div class="split-footer">
            ${{footerMetaLeft(item)}}
            ${{sourcesFooterRight(item)}}
          </div>
        </div>
      </article>`;
    }}

    function renderReaderTextContent(item) {{
      const zhParas = (item.body_zh || "").split(/\\n\\n+/).map((p) => p.trim()).filter(Boolean);
      const origParas = (item.body_text || "").split(/\\n\\n+/).map((p) => p.trim()).filter(Boolean);
      const hasZh = zhParas.length > 0;
      const hasOrig = origParas.length > 0;
      const isNativeZh = item.lang === "zh";

      if (!hasZh && !hasOrig) {{
        return `<p class="reader-orig-empty">该来源仅公开了上述标题与摘要，未开放正文页面；如需查看完整原版报道，可点击下方链接访问外文原网页。</p>`;
      }}

      const effMode = (!hasZh && readerLangMode !== "orig") ? "orig" : (isNativeZh ? "zh" : readerLangMode);
      if (effMode === "zh") {{
        const list = hasZh ? zhParas : origParas;
        return list.map((p) => `<p class="reader-zh-para">${{escapeHtml(p)}}</p>`).join("");
      }}
      if (effMode === "bi") {{
        const count = Math.max(zhParas.length, origParas.length);
        const blocks = [];
        for (let i = 0; i < count; i++) {{
          const z = zhParas[i] ? `<p class="reader-bi-zh">${{escapeHtml(zhParas[i])}}</p>` : "";
          const o = origParas[i] ? `<p class="reader-bi-orig">${{escapeHtml(origParas[i])}}</p>` : "";
          blocks.push(`<div class="reader-bi-block">${{z}}${{o}}</div>`);
        }}
        return blocks.join("");
      }}
      return origParas.map((p) => `<p class="reader-orig-para">${{escapeHtml(p)}}</p>`).join("");
    }}

    function openReader(id) {{
      const item = ARTICLES.find((a) => a.id === id);
      if (!item) return;
      currentReaderId = id;
      const modal = document.getElementById("readerModal");
      const metaEl = document.getElementById("readerMeta");
      const bodyEl = document.getElementById("readerBody");
      const footEl = document.getElementById("readerFoot");

      metaEl.innerHTML = `
        <span class="cat-dot" style="background:${{catColor(item.category)}}"></span>
        <span class="cat-name">${{escapeHtml(item.category_full)}}</span>
        <span>·</span>
        <span>${{escapeHtml(item.source_name)}}</span>
        <span>·</span>
        <span class="tabular">${{escapeHtml(item.published_display)}}</span>`;

      const photoHtml = item.image_url
        ? `<img class="reader-photo" src="${{escapeHtml(item.image_url)}}" alt="${{escapeHtml(item.title)}}" referrerpolicy="no-referrer" onerror="this.remove()" />`
        : "";
      const rawTitleHtml = (item.raw_title && item.raw_title.trim() !== item.title.trim())
        ? `<p class="reader-raw-title">原标题：${{escapeHtml(item.raw_title)}}</p>`
        : "";
      const basisLabel = ({{fulltext:"正文节选", related:"同题资料", post:"公开帖文", headline:"仅标题快讯"}})[item.summary_basis] || "公开导语";
      const evidence = (item.evidence_url || "").startsWith("https://")
        ? `<a href="${{escapeHtml(item.evidence_url)}}" target="_blank" rel="noopener noreferrer">核查出处 ↗</a>` : "";
      const pts = (item.detail_points || []).filter(Boolean);
      const ptsHtml = pts.length
        ? `<ul class="reader-points">${{pts.map((p) => `<li>${{escapeHtml(p)}}</li>`).join("")}}</ul>`
        : "";

      const hasZh = Boolean((item.body_zh || "").trim());
      const hasOrig = Boolean((item.body_text || "").trim());
      const showTabs = hasZh && hasOrig && item.lang !== "zh";
      const tabsHtml = showTabs ? `<div class="reader-lang-tabs" role="tablist">
          <button class="reader-lang-btn${{readerLangMode === "zh" ? " active" : ""}}" data-rmode="zh" type="button">中文译文</button>
          <button class="reader-lang-btn${{readerLangMode === "bi" ? " active" : ""}}" data-rmode="bi" type="button">双语对照</button>
          <button class="reader-lang-btn${{readerLangMode === "orig" ? " active" : ""}}" data-rmode="orig" type="button">外文原文</button>
        </div>` : "";
      const secHeading = hasZh ? "报道节选与译文" : basisLabel;

      bodyEl.innerHTML = `
        <h2 class="reader-title" id="readerTitle">${{escapeHtml(item.title)}}</h2>
        ${{rawTitleHtml}}
        ${{photoHtml}}
        <div class="reader-brief-box">
          <div class="reader-box-label">
            <span>中文精读提要</span>
            <span>${{basisLabel}} ${{evidence}}</span>
          </div>
          <p class="reader-lead-sum">${{escapeHtml(item.summary)}}</p>
          ${{ptsHtml}}
        </div>
        <div class="reader-orig-section" ${{!item.body_text || item.body_text === item.summary ? "hidden" : ""}}>
          <div class="reader-sec-head">
            <h3 class="reader-orig-title">${{secHeading}}</h3>
            ${{tabsHtml}}
          </div>
          <div id="readerTextMount">${{renderReaderTextContent(item)}}</div>
        </div>`;

      const extUrl = item.direct_url || item.url;
      const isGnews = extUrl.includes("news.google.com");
      const rel = (item.related_sources || []).filter((s) => s && s.source_name && s.url);
      const relLinks = rel.length > 1
        ? rel.map((s) => `<a class="rel-src" href="${{escapeHtml(s.url)}}" target="_blank" rel="noopener noreferrer" title="跳转外部原媒体网站（原版语言）">${{escapeHtml(s.source_name)}} ↗</a>`).join("")
        : `<a class="util-btn" href="${{escapeHtml(extUrl)}}" target="_blank" rel="noopener noreferrer">访问 ${{escapeHtml(item.source_name)}} 外文原网页 ↗</a>`;
      const vpnHint = isGnews ? `<span style="color:var(--ink-muted);font-size:11.5px">（外链经 Google 跳转，国内直连建议以上方站内译文为准）</span>` : "";

      footEl.innerHTML = `
        <div class="reader-ext-group">${{relLinks}}${{vpnHint}}</div>
        <div class="meta-tags">${{footerMetaLeft(item)}}</div>`;

      const idx = currentFiltered.findIndex((a) => a.id === id);
      document.getElementById("readerPrevBtn").disabled = idx <= 0;
      document.getElementById("readerNextBtn").disabled = idx < 0 || idx >= currentFiltered.length - 1;

      bodyEl.scrollTop = 0;
      modal.classList.add("open");
      document.body.style.overflow = "hidden";
    }}

    document.getElementById("readerBody").addEventListener("click", (e) => {{
      const btn = e.target.closest(".reader-lang-btn");
      if (!btn || !currentReaderId) return;
      readerLangMode = btn.dataset.rmode || "zh";
      document.querySelectorAll(".reader-lang-btn").forEach((b) => b.classList.toggle("active", b === btn));
      const item = ARTICLES.find((a) => a.id === currentReaderId);
      const mount = document.getElementById("readerTextMount");
      if (item && mount) mount.innerHTML = renderReaderTextContent(item);
    }});

    function closeReader() {{
      document.getElementById("readerModal").classList.remove("open");
      document.body.style.overflow = "";
      currentReaderId = null;
      if (location.hash && location.hash.startsWith("#read-")) {{
        try {{ history.replaceState(null, "", location.pathname + location.search); }} catch (e) {{}}
      }}
    }}

    function stepReader(delta) {{
      if (!currentReaderId) return;
      const idx = currentFiltered.findIndex((a) => a.id === currentReaderId);
      const next = currentFiltered[idx + delta];
      if (next) openReader(next.id);
    }}

    document.getElementById("readerCloseBtn").addEventListener("click", closeReader);
    document.getElementById("readerPrevBtn").addEventListener("click", () => stepReader(-1));
    document.getElementById("readerNextBtn").addEventListener("click", () => stepReader(1));
    document.getElementById("readerModal").addEventListener("click", (e) => {{
      if (e.target === e.currentTarget) closeReader();
    }});
    document.addEventListener("keydown", (e) => {{
      if (!currentReaderId) return;
      if (e.key === "Escape") closeReader();
      else if (e.key === "ArrowLeft") stepReader(-1);
      else if (e.key === "ArrowRight") stepReader(1);
    }});

    document.getElementById("feedContainer").addEventListener("click", (e) => {{
      const ext = e.target.closest("a.rel-src, a.ext-link");
      if (ext) return;
      const trigger = e.target.closest("[data-open]");
      if (!trigger) return;
      e.preventDefault();
      openReader(trigger.getAttribute("data-open"));
    }});

    function render() {{
      const q = keyword.trim().toLowerCase();
      const filtered = ARTICLES.filter((a) => {{
        if (activeCat !== "all" && a.category !== activeCat) return false;
        if (shockOnly && a.shock_level !== "high") return false;
        if (!q) return true;
        const hay = `${{a.title}} ${{a.summary}} ${{a.source_name}} ${{a.category_full}} ${{(a.entities || []).join(" ")}}`.toLowerCase();
        return hay.includes(q);
      }});
      currentFiltered = filtered;

      const container = document.getElementById("feedContainer");
      if (!ARTICLES.length) {{
        container.innerHTML = `<div class="empty-state">今日暂无符合条件的新增事件，可点击顶部「往期存档」查阅历史期次。</div>`;
        return;
      }}
      if (!filtered.length) {{
        container.innerHTML = `<div class="empty-state">当前筛选条件下暂无匹配事件，可清空搜索词或取消「⚡ 高冲击」。</div>`;
        return;
      }}

      if (activeView === "grid") {{
        const showEditorial = activeCat === "all" && !shockOnly && !q;
        if (showEditorial) {{
          const {{ lead, brief }} = pickHeroAndBrief(filtered);
          const rest = lead ? filtered.filter((a) => a.id !== lead.id) : filtered;
          const sections = CAT_ORDER.map((code) => {{
            const group = rest.filter((a) => a.category === code);
            if (!group.length) return "";
            const meta = CAT_META[code];
            return `<section class="cat-section">
              <div class="section-head">
                <div class="section-head-left">
                  <h2 class="section-title"><span class="cat-dot" style="background:${{meta.color}};width:8px;height:8px"></span>${{escapeHtml(meta.full_label)}}</h2>
                  <span class="section-kicker">${{escapeHtml(meta.en_kicker)}}</span>
                </div>
                <span class="section-desc">${{escapeHtml(meta.desc)}}</span>
              </div>
              <div class="cards-grid">${{group.map(storyCardHtml).join("")}}</div>
            </section>`;
          }}).join("");
          container.innerHTML = heroSectionHtml(lead, brief) + sections;
        }} else {{
          container.innerHTML = `<div class="cards-grid">${{filtered.map(storyCardHtml).join("")}}</div>`;
        }}
      }} else if (activeView === "split") {{
        container.innerHTML = `<div class="split-list">${{filtered.map(splitRowHtml).join("")}}</div>`;
      }} else {{
        container.innerHTML = `<div class="brief-stream">${{filtered.map(briefEntryHtml).join("")}}</div>`;
      }}
    }}

    function syncThemeBtn() {{
      const isDark = document.documentElement.getAttribute("data-theme") === "dark";
      const btn = document.getElementById("themeToggleBtn");
      if (btn) btn.textContent = isDark ? "☀ 纸感" : "☾ 深色";
      const metaTheme = document.querySelector('meta[name="theme-color"]');
      if (metaTheme) metaTheme.setAttribute("content", isDark ? "#0F1216" : "#FBF8F3");
    }}

    document.getElementById("themeToggleBtn").addEventListener("click", () => {{
      const next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
      if (next === "dark") document.documentElement.setAttribute("data-theme", "dark");
      else document.documentElement.removeAttribute("data-theme");
      try {{ localStorage.setItem("vb_theme", next); }} catch (e) {{}}
      syncThemeBtn();
    }});
    syncThemeBtn();

    document.getElementById("catTabs").addEventListener("click", (e) => {{
      const btn = e.target.closest(".sec-tab");
      if (!btn) return;
      document.querySelectorAll(".sec-tab").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      activeCat = btn.dataset.cat;
      render();
    }});

    document.getElementById("shockOnlyBtn").addEventListener("click", (e) => {{
      shockOnly = !shockOnly;
      e.currentTarget.classList.toggle("active", shockOnly);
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
      a.download = "{active_en_slug}_empirical_events_{dt_cn.strftime('%Y%m%d')}.csv";
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
      showToast("已导出实证事件底表 CSV（支持 Excel / Stata / Python）");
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
      rb.classList.remove("util-btn-accent");
    }}

    document.getElementById("refreshBtn").addEventListener("click", async () => {{
      const btn = document.getElementById("refreshBtn");
      if (!IS_LOCAL_SERVER) {{
        showToast(location.protocol === "file:"
          ? "离线预览：运行 local/本机运行并打开简报.command 可立即抓取最新新闻"
          : "云端版每日北京时间 08:00 自动发布，也可在 GitHub Actions 手动运行");
        return;
      }}
      btn.disabled = true;
      btn.textContent = "抓取更新中…";
      try {{
        const res = await fetch("/api/refresh?country={active_code}", {{ method: "POST" }});
        if (!res.ok) throw new Error("HTTP " + res.status);
        showToast("已更新最新新闻与 CSV 底表，正在刷新页面…");
        setTimeout(() => location.reload(), 500);
      }} catch (err) {{
        showToast("刷新失败，请检查终端日志");
        btn.disabled = false;
        btn.textContent = "立即刷新";
      }}
    }});

    document.getElementById("sourceStatus").textContent =
      "监测信源：" + SOURCES.map((s) => `${{s.name}}(${{s.error ? "异常" : s.count + "条"}})`).join(" · ");

    function openFromHash() {{
      if (location.hash && location.hash.startsWith("#read-")) {{
        const aid = decodeURIComponent(location.hash.slice(6));
        if (aid && ARTICLES.some((a) => a.id === aid)) openReader(aid);
      }}
    }}
    window.addEventListener("hashchange", openFromHash);

    render();
    openFromHash();
    {sidebar_js}
  </script>
</body>
</html>
"""


def render_fx_csv(series: List[Dict[str, Any]]) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf)
    c_code = str(COUNTRY_CONFIG.get("code", "vn")).upper()
    c_zh = str(COUNTRY_CONFIG.get("name_zh", "越南"))
    local_ccy = str(COUNTRY_CONFIG.get("currency", "VND")).upper()
    writer.writerow(["country_code", "country_zh", "local_currency", "snap_date", "as_of", "source", "currency", "buy", "transfer", "sell"])
    for r in series:
        writer.writerow([
            c_code, c_zh, local_ccy, r["snap_date"], r.get("as_of", ""), r.get("source", ""),
            r["code"], r.get("buy"), r.get("transfer"), r.get("sell"),
        ])
    return buf.getvalue()


def render_archive_index(
    entries: List[Dict[str, Any]],
    *,
    from_dir: Optional[str] = None,
    manifest: Optional[Dict[str, Any]] = None,
) -> str:
    active_code = str(COUNTRY_CONFIG.get("code") or "vn")
    active_flag = str(COUNTRY_CONFIG.get("flag") or "🇻🇳")
    active_zh = str(COUNTRY_CONFIG.get("name_zh") or "越南")
    base_subdir = str(COUNTRY_CONFIG.get("output_subdir") or "")
    eff_from_dir = from_dir if from_dir is not None else (f"{base_subdir}/archive" if base_subdir else "archive")
    sidebar_html = render_country_sidebar_html(active_code=active_code, from_dir=eff_from_dir, manifest=manifest)
    sidebar_js = render_sidebar_script(eff_from_dir)

    row_items = []
    for e in entries:
        date_esc = html.escape(e["date"])
        file_esc = html.escape(e["file"])
        pdf_file = e.get("pdf") or ""
        pdf_link = (
            f'<a class="pdf-btn" href="{html.escape(pdf_file)}" download="{html.escape(active_zh)}政经简报_{date_esc}.pdf" '
            f'title="下载 {date_esc} 单页 A4 投行晨报 PDF">⬇ 下载 PDF</a>'
            if pdf_file
            else ""
        )
        row_items.append(
            f'<div class="row">'
            f'<a class="row-main" href="{file_esc}">'
            f'<span class="d">{date_esc}</span>'
            f'<span class="m">精选 {e["count"]} 条 · ⚡ 高冲击 {e["high"]} 条</span>'
            f"</a>"
            f'<div class="row-actions">'
            f"{pdf_link}"
            f'<a class="go" href="{file_esc}">阅读本期 →</a>'
            f"</div>"
            f"</div>"
        )
    rows = "\n".join(row_items) or '<p class="empty">暂无历史存档，系统每日定时自动生成一期。</p>'
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>往期简报 · {html.escape(COUNTRY_CONFIG['title'])}</title>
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
      --font-serif: "Songti SC", "STSong", "Noto Serif SC", Georgia, serif;
      --font-sans: -apple-system, BlinkMacSystemFont, "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif;
    }}
    [data-theme="dark"] {{
      --bg: #0F1216;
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
    }}
    * {{ box-sizing: border-box; }}
    body {{ margin: 0; background: var(--bg); color: var(--ink); font-family: var(--font-sans); line-height: 1.6; }}
    .wrap {{ max-width: 860px; width: 100%; margin: 0 auto; padding: 24px 20px 60px; }}
    .top-bar {{ display: flex; align-items: center; justify-content: space-between; gap: 10px; margin-bottom: 14px; flex-wrap: wrap; }}
    .top-link {{ display: inline-block; font-size: 13px; color: var(--ink-muted); text-decoration: none; }}
    .top-link:hover {{ color: var(--accent); }}
    header {{
      border-top: 2px solid var(--rule-strong);
      border-bottom: 1px solid var(--rule);
      padding: 18px 0 16px;
      margin-bottom: 24px;
      position: relative;
    }}
    header::before {{ content: ""; position: absolute; top: 3px; left: 0; right: 0; height: 1px; background: var(--rule); }}
    .eyebrow {{ font-size: 11px; font-weight: 700; letter-spacing: 0.16em; text-transform: uppercase; color: var(--accent); margin-bottom: 5px; }}
    h1 {{ margin: 0; font-family: var(--font-serif); font-size: 28px; font-weight: 700; }}
    .list {{ display: flex; flex-direction: column; }}
    .row {{
      display: flex; align-items: center; justify-content: space-between; gap: 14px;
      padding: 13px 16px; color: inherit;
      background: var(--surface); border: 1px solid var(--rule); border-radius: 10px; margin-bottom: 10px;
      transition: border-color 0.15s ease, transform 0.15s ease;
    }}
    .row:hover {{ border-color: var(--accent); transform: translateY(-1px); }}
    .row-main {{
      display: flex; align-items: center; gap: 14px; flex: 1; min-width: 0;
      text-decoration: none; color: inherit;
    }}
    .d {{ font-family: var(--font-serif); font-weight: 700; font-size: 17px; font-variant-numeric: tabular-nums; flex-shrink: 0; }}
    .m {{ color: var(--ink-muted); font-size: 13px; flex: 1; font-variant-numeric: tabular-nums; }}
    .row-actions {{ display: inline-flex; align-items: center; gap: 10px; flex-shrink: 0; }}
    .pdf-btn {{
      border: 1px solid var(--accent); color: var(--accent); border-radius: 6px;
      padding: 3px 9px; font-size: 12px; font-weight: 600; text-decoration: none;
      transition: background 0.15s ease, color 0.15s ease;
    }}
    .pdf-btn:hover {{ background: var(--accent); color: #fff; }}
    .go {{ color: var(--accent); font-size: 13px; font-weight: 600; text-decoration: none; }}
    .go:hover {{ text-decoration: underline; }}
    .empty {{ color: var(--ink-muted); text-align: center; padding: 40px 0; }}
    @media (max-width: 600px) {{
      .row {{ flex-wrap: wrap; gap: 8px; }}
      .row-main {{ flex-basis: 100%; }}
      .row-actions {{ width: 100%; justify-content: flex-end; }}
    }}
{SIDEBAR_CSS}
  </style>
</head>
<body>
<div class="site-shell">
  {sidebar_html}
  <div class="site-main">
  <div class="wrap">
    <div class="top-bar">
      <a class="top-link" href="../index.html">← 返回{html.escape(active_zh)}最新一期简报</a>
      <button class="mobile-country-btn" id="mobileCountryBtn" type="button">☰ {active_flag} {html.escape(active_zh)} ▾</button>
    </div>
    <header>
      <div class="eyebrow">ARCHIVE EDITIONS · {html.escape(COUNTRY_CONFIG['title_en'])}</div>
      <h1>往期简报存档</h1>
    </header>
    <main class="list">
      {rows}
    </main>
  </div>
  </div>
</div>
<script>
{sidebar_js}
</script>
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
    site_url: Optional[str] = None,
    skip_pdf: bool = False,
) -> Dict[str, Optional[Path]]:
    output_dir.mkdir(parents=True, exist_ok=True)
    archive_dir = output_dir / "archive"
    archive_dir.mkdir(parents=True, exist_ok=True)

    now = datetime.now(timezone.utc)
    dt_cn = now.astimezone(TZ_CN)
    day = dt_cn.strftime("%Y-%m-%d")
    mode_label = f"AI 实证提炼 ({llm_model})" if llm_enabled else "零密钥直出模式"
    eff_site_url = (site_url if site_url is not None else os.environ.get("SITE_URL", "")).strip()
    active_zh = str(COUNTRY_CONFIG.get("name_zh") or "越南")
    base_subdir = str(COUNTRY_CONFIG.get("output_subdir") or "")
    root_out = output_dir.parent.parent if base_subdir.count("/") == 1 else output_dir
    manifest = _load_manifest_safe(root_out)

    # 1. 先生成单页 A4 投行宏观晨报 HTML 并导出 PDF（含每日存档副本）
    print_html_path = output_dir / "briefing_print.html"
    latest_pdf_path = output_dir / "briefing_latest.pdf"
    archive_pdf_path = archive_dir / f"{day}.pdf"
    print_html_text = render_onepage_pdf_html(
        articles,
        generated_at=now,
        fx=fx,
        site_url=eff_site_url,
        issue_date=day,
        output_dir=output_dir,
    )
    print_html_path.write_text(print_html_text, encoding="utf-8")
    pdf_ok = False if skip_pdf else export_html_to_pdf(print_html_path, latest_pdf_path, expected_pages=1)
    if pdf_ok:
        shutil.copy2(latest_pdf_path, archive_pdf_path)
    has_latest_pdf = pdf_ok
    if not pdf_ok and not skip_pdf:
        latest_pdf_path.unlink(missing_ok=True)
    has_arch_pdf = pdf_ok or archive_pdf_path.is_file()

    pdf_dl_name = f"{active_zh}政经简报_{day}.pdf"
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
        manifest=manifest,
    )
    html_text = render_html(
        articles,
        source_report,
        link_prefix="",
        pdf_href="briefing_latest.pdf" if has_latest_pdf else "",
        pdf_download_name=pdf_dl_name,
        from_dir=base_subdir,
        **common,
    )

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
                "batch_id": os.environ.get("BRIEF_BATCH", ""),
                "country": dict(COUNTRY_CONFIG),
                "mode": "llm" if llm_enabled else "heuristic",
                "sources": source_report,
                "fx": fx or {},
                "curated_count": len(articles),
                "high_shocks": sum(1 for a in articles if a.get("shock_level") == "high"),
                "archive_count": len(all_archive_events),
                "pdf": "briefing_latest.pdf" if has_latest_pdf else "",
                "articles": articles,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    # 每日存档：archive/YYYY-MM-DD.html + .md + .pdf，同日多次运行以最后一次为准
    arch_from_dir = f"{base_subdir}/archive" if base_subdir else "archive"
    snapshot_html = render_html(
        articles,
        source_report,
        link_prefix="../",
        snapshot_label=day,
        pdf_href=f"{day}.pdf" if has_arch_pdf else "",
        pdf_download_name=pdf_dl_name,
        from_dir=arch_from_dir,
        **common,
    )
    (archive_dir / f"{day}.html").write_text(snapshot_html, encoding="utf-8")
    (archive_dir / f"{day}.md").write_text(md_text, encoding="utf-8")

    meta_path = archive_dir / "archive_meta.json"
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
    except json.JSONDecodeError:
        meta = {}
    day_meta: Dict[str, Any] = {
        "count": len(articles),
        "high": sum(1 for a in articles if a.get("shock_level") == "high"),
    }
    if pdf_ok or archive_pdf_path.exists():
        day_meta["pdf"] = f"{day}.pdf"
    meta[day] = day_meta
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    entries = [
        {
            "date": d,
            "file": f"{d}.html",
            "pdf": f"{d}.pdf" if (archive_dir / f"{d}.pdf").exists() else "",
            "count": v.get("count", 0),
            "high": v.get("high", 0),
        }
        for d, v in sorted(meta.items(), reverse=True)
        if (archive_dir / f"{d}.html").exists()
    ]
    (archive_dir / "index.html").write_text(
        render_archive_index(entries, from_dir=arch_from_dir, manifest=manifest),
        encoding="utf-8",
    )

    return {
        "html": html_path,
        "md": md_path,
        "csv": csv_path,
        "fx": fx_path,
        "json": json_path,
        "archive": archive_dir,
        "print_html": print_html_path,
        "pdf": latest_pdf_path if pdf_ok else None,
    }
