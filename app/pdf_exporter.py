"""东盟国别简报：单页及合集复用同一套 A4 印刷模板。"""

from __future__ import annotations

import html
import print_theme
import press_policy
import os
import re
import shutil
import subprocess
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from config import CATEGORIES, CATEGORY_ORDER, COUNTRY_CONFIG, PROJECT_ROOT
from indicators import format_fx_value

try:
    APP_VERSION = (PROJECT_ROOT / "VERSION").read_text(encoding="utf-8").strip()
except OSError:
    APP_VERSION = "dev"

TZ_CN = timezone(timedelta(hours=8))
_WEEKDAYS_CN = ("星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日")


def _format_cn_time(iso_str: str) -> str:
    if not iso_str:
        return ""
    try:
        dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
        return dt.astimezone(TZ_CN).strftime("%m-%d %H:%M")
    except Exception:
        return iso_str[:16]


def _normalize_site_url(site_url: str) -> str:
    url = (site_url or "").strip()
    if not url:
        return ""
    if not url.endswith("/"):
        url += "/"
    return url


def _article_link(article: Dict[str, Any], site_url: str, issue_date: str) -> str:
    aid = str(article.get("id") or "").strip()
    custom_base = _normalize_site_url(str(article.get("country_site_url") or ""))
    eff_site = custom_base or site_url
    if eff_site and aid:
        if issue_date:
            return f"{eff_site}archive/{issue_date}.html#read-{aid}"
        return f"{eff_site}#read-{aid}"
    return (article.get("direct_url") or article.get("resolved_url") or article.get("url") or "").strip()


def _article_weight(article: Dict[str, Any]) -> float:
    summary_len = len(str(article.get("summary") or ""))
    title_len = len(str(article.get("title") or ""))
    if article.get("_balance_scale") == 0:
        # Estimate wrapped lines separately for headlines, body, and source row.
        import math
        import unicodedata

        def lines(key, width):
            length = sum(1 if unicodedata.east_asian_width(ch) in "WF" else .55
                         for ch in str(article.get(key) or ""))
            return math.ceil(length / width)

        return .28 * (1.15 * lines("title", 28) + lines("summary", 31)
                      + .78 * max(1, lines("source_name", 19)) + .6)
    return 1.0 + min(0.55, summary_len / article.get("_balance_scale", 115.0)) + (0.25 if title_len > 26 else 0.0)


def _group_weight(arts: List[Dict[str, Any]]) -> float:
    return 1.15 + sum(_article_weight(a) for a in arts)


def _partition_category_groups(
    items: List[Dict[str, Any]],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """将全部报道按七类配平到两栏，保持统一版式且尽量不拆分同一维度。"""
    groups: List[Dict[str, Any]] = []
    for cat in CATEGORY_ORDER:
        bucket = [
            a for a in items
            if (a.get("category") if a.get("category") in CATEGORIES else "economy") == cat
        ]
        if bucket:
            groups.append({"cat": cat, "items": bucket, "continued": False, "weight": _group_weight(bucket)})

    if not groups:
        return [], []

    if len(groups) == 1 and len(items) > 13:
        only = groups[0]
        arts = only["items"]
        if len(arts) == 1:
            return [only], []
        split_at = (len(arts) + 1) // 2
        left_g = {"cat": only["cat"], "items": arts[:split_at], "continued": False, "weight": _group_weight(arts[:split_at])}
        right_g = {"cat": only["cat"], "items": arts[split_at:], "continued": True, "weight": _group_weight(arts[split_at:])}
        return [left_g], [right_g]

    k = len(groups)
    if len(items) <= 13:
        return groups, []
    # 两栏等宽
    side_factor = 1.0
    best_mask = 1
    best_score = float("inf")
    for mask in range(1, (1 << k) - 1):  # 保证左右两栏均至少包含 1 个维度
        lw = 0.0
        rw = 0.0
        order_penalty = 0.0
        for i in range(k):
            if mask & (1 << i):
                lw += groups[i]["weight"]
            else:
                rw += groups[i]["weight"] * side_factor
                order_penalty += (k - i) * 0.01
        diff = abs(lw - rw) + order_penalty
        if diff < best_score:
            best_score = diff
            best_mask = mask

    left_groups = [groups[i] for i in range(k) if best_mask & (1 << i)]
    right_groups = [groups[i] for i in range(k) if not (best_mask & (1 << i))]

    # 极端情况：单一维度条目过多导致左右视觉高度失衡超过 5.0 权重，将该维度平滑拆分为本栏 + （续）
    lw_final = sum(g["weight"] for g in left_groups)
    rw_final = sum(g["weight"] for g in right_groups) * side_factor
    if abs(lw_final - rw_final) > 5.0:
        heavier = right_groups if rw_final > lw_final else left_groups
        lighter = left_groups if rw_final > lw_final else right_groups
        biggest = max(heavier, key=lambda g: len(g["items"]), default=None)
        if biggest and len(biggest["items"]) >= 4:
            arts = biggest["items"]
            best_cut = len(arts) // 2
            best_diff = abs(lw_final - rw_final)
            for cut in range(2, len(arts) - 1):
                keep_w = _group_weight(arts[:cut])
                move_w = _group_weight(arts[cut:])
                if rw_final > lw_final:
                    new_rw = rw_final - (biggest["weight"] - move_w) * side_factor
                    new_lw = lw_final + keep_w
                else:
                    new_lw = lw_final - (biggest["weight"] - keep_w)
                    new_rw = rw_final + move_w * side_factor
                if abs(new_lw - new_rw) < best_diff:
                    best_diff = abs(new_lw - new_rw)
                    best_cut = cut
            keep_part = arts[:best_cut]
            move_part = arts[best_cut:]
            if rw_final > lw_final:
                biggest["items"] = move_part
                biggest["continued"] = True
                biggest["weight"] = _group_weight(move_part)
                lighter.append({"cat": biggest["cat"], "items": keep_part, "continued": False, "weight": _group_weight(keep_part)})
            else:
                biggest["items"] = keep_part
                biggest["weight"] = _group_weight(keep_part)
                lighter.insert(0, {"cat": biggest["cat"], "items": move_part, "continued": True, "weight": _group_weight(move_part)})

    return left_groups, right_groups


def _render_badges(article: Dict[str, Any]) -> str:
    badges: List[str] = []
    if article.get("shock_level") == "high":
        badges.append('<span class="b-shock">高冲击候选</span>')
    sent = article.get("sentiment")
    if sent == "positive":
        badges.append('<span class="b-pos">偏多</span>')
    elif sent == "negative":
        badges.append('<span class="b-neg">偏空</span>')
    return "".join(badges)


def _render_kpi_cards(
    items: List[Dict[str, Any]],
    fx: Optional[Dict[str, Any]],
    country_cfg: Optional[Dict[str, Any]] = None,
) -> str:
    cfg = country_cfg or COUNTRY_CONFIG
    n = len(items)
    high_cnt = sum(1 for a in items if a.get("shock_level") == "high")
    multi_cnt = sum(1 for a in items if int(a.get("source_count") or 1) > 1)
    pos_cnt = sum(1 for a in items if a.get("sentiment") == "positive")
    neg_cnt = sum(1 for a in items if a.get("sentiment") == "negative")
    neu_cnt = max(0, n - pos_cnt - neg_cnt)

    cards: List[str] = []
    if fx and fx.get("items"):
        default_ccy = str(fx.get("currency") or cfg.get("currency") or "VND").upper()
        fx_src = str(fx.get("source") or cfg.get("fx_source_label") or "")
        default_sub = "VCB 卖出" if fx_src == "Vietcombank" else (f"{fx_src}" if fx_src else "参考汇价")
        for r in fx["items"]:
            if not r.get("sell"):
                continue
            code = html.escape(str(r["code"]))
            pair_lbl = html.escape(str(r.get("pair") or f"{code} / {default_ccy}"))
            sub_lbl = html.escape(str(r.get("sub") or default_sub))
            val_str = format_fx_value(r["sell"])
            chg = r.get("chg_pct")
            chg_html = '<span class="kpi-chg flat">—</span>'
            if chg is not None:
                cls = "up" if chg > 0 else ("down" if chg < 0 else "flat")
                chg_html = f'<span class="kpi-chg {cls}">{chg:+.2f}%</span>'
            cards.append(
                '<div class="kpi-card">'
                f'<div class="kpi-top"><span class="kpi-lbl">{pair_lbl}</span><span class="kpi-sub">{sub_lbl}</span></div>'
                f'<div class="kpi-val-row"><span class="kpi-val">{val_str}</span>{chg_html}</div>'
                "</div>"
            )
            if len(cards) >= 3:
                break

    fallback_cards = [
        (
            '<div class="kpi-card">'
            '<div class="kpi-top"><span class="kpi-lbl">SHOCK ALERTS</span><span class="kpi-sub">高冲击事件</span></div>'
            f'<div class="kpi-val-row"><span class="kpi-val accent-val">{high_cnt}</span>'
            f'<span class="kpi-note">占比 {(high_cnt * 100 // n) if n else 0}%</span></div>'
            "</div>"
        ),
        (
            '<div class="kpi-card">'
            '<div class="kpi-top"><span class="kpi-lbl">MULTI-SOURCE</span><span class="kpi-sub">多源印证</span></div>'
            f'<div class="kpi-val-row"><span class="kpi-val">{multi_cnt}</span>'
            '<span class="kpi-note">跨媒交叉核验</span></div>'
            "</div>"
        ),
        (
            '<div class="kpi-card">'
            '<div class="kpi-top"><span class="kpi-lbl">FX BENCHMARK</span><span class="kpi-sub">汇率基准</span></div>'
            '<div class="kpi-val-row"><span class="kpi-val muted-val">暂缺</span>'
            '<span class="kpi-note">待下轮同步</span></div>'
            "</div>"
        ),
    ]
    for fc in fallback_cards:
        if len(cards) >= 3:
            break
        cards.append(fc)

    # 第四栏显示本期概览。
    pulse_card = (
        '<div class="kpi-card kpi-pulse">'
        '<div class="kpi-top"><span class="kpi-lbl pulse-lbl">本期精选</span>'
        f'<span class="kpi-sub"><strong>{n} 条</strong> · 高冲击 {high_cnt}</span></div>'
        '<div class="pulse-sent">'
        f'<span class="ps-pos">偏多 {pos_cnt}</span>'
        '<span class="ps-sep">·</span>'
        f'<span class="ps-neg">偏空 {neg_cnt}</span>'
        '<span class="ps-sep">·</span>'
        f'<span class="ps-neu">中性 {neu_cnt}</span>'
        "</div>"
        "</div>"
    )
    cards.append(pulse_card)
    return '<section class="kpi-grid">' + "".join(cards) + "</section>"


def _render_entry_html(
    article: Dict[str, Any],
    idx: int,
    *,
    site_url: str,
    issue_date: str,
    show_entities: bool,
    is_sidebar: bool,
) -> str:
    num = f"{idx:02d}"
    src_name = html.escape(re.sub(r"^https?://(?:www[.])?", "", str(article.get("source_name") or "")).rstrip("/"))
    src_cnt = int(article.get("source_count") or 1)
    src_display = f"{src_name} 等{src_cnt}家" if src_cnt > 1 else src_name
    country_tag = ""
    if article.get("country_zh"):
        c_zh = html.escape(str(article.get("country_zh")))
        country_tag = f'<span class="ctry-pill">{c_zh}</span>'
    pub_time = html.escape(_format_cn_time(str(article.get("published_at") or "")))
    pub_time = pub_time[-5:]
    badges_html = _render_badges(article)

    title = html.escape(str(article.get("title") or ""))
    summary = html.escape(str(article.get("summary") or ""))
    summary_html = f'<p class="entry-sum">{summary}</p>' if summary else ""
    basis = article.get("summary_basis")
    badge = {"related": "同题资料", "post": "帖文", "snippet": "导语"}.get(basis)
    evidence = str(article.get("evidence_url") or "")
    if badge and summary and "news.google.com/" in str(article.get("url")):
        label = f'<span class="ctry-pill">{badge}</span>'
        if evidence.startswith("https://"):
            label = f'<a href="{html.escape(evidence)}">{label}</a>'
        country_tag += label
    if not summary:
        country_tag += '<span class="ctry-pill">快讯</span>'
    href = _article_link(article, site_url, issue_date)
    title_inner = (
        f'<a href="{html.escape(href)}" target="_blank" rel="noopener noreferrer">{title}</a>'
        if href
        else title
    )

    ents_html = ""
    if show_entities:
        ents = [str(e).strip() for e in (article.get("entities") or []) if str(e).strip()][:3]
        if ents:
            ent_spans = "".join(f'<span class="ent-tag">#{html.escape(e)}</span>' for e in ents)
            ents_html = f'<div class="entry-ents">{ent_spans}</div>'

    num_cls = "entry-num side-num" if is_sidebar else "entry-num"
    return (
        '<article class="entry">'
        f'<div class="{num_cls}">{num}</div>'
        '<div class="entry-body">'
        f'<h3 class="entry-title">{title_inner}</h3>'
        f"{summary_html}"
        f"{ents_html}"
        '<div class="entry-meta">'
        '<span class="meta-l">'
        f'{country_tag}'
        f'<span class="src-lbl">{src_display}</span>'
        '<span class="sep">·</span>'
        f'<span class="tm-lbl">{pub_time}</span>'
        "</span>"
        f'<span class="meta-r">{badges_html}</span>'
        "</div>"
        "</div>"
        "</article>"
    )


def _render_category_group(
    group: Dict[str, Any],
    start_idx: int,
    *,
    site_url: str,
    issue_date: str,
    show_entities: bool,
    is_sidebar: bool,
) -> Tuple[str, int]:
    cat = group["cat"]
    meta = CATEGORIES[cat]
    suffix = "（续）" if group.get("continued") else ""
    label = html.escape(meta["label"]) + suffix
    en_kicker = html.escape(meta["en_kicker"])
    short_en = {"politics":"POLITICS","economy":"ECONOMY","culture":"CULTURE","society":"SOCIETY",
                "ecology":"ENVIRONMENT","diplomacy":"DIPLOMACY","military":"DEFENCE"}[cat]
    arts = group["items"]

    rows: List[str] = []
    cur = start_idx
    for a in arts:
        rows.append(
            _render_entry_html(
                a,
                cur,
                site_url=site_url,
                issue_date=issue_date,
                show_entities=show_entities,
                is_sidebar=is_sidebar,
            )
        )
        cur += 1

    ribbon_cls = "sec-ribbon side-ribbon" if is_sidebar else "sec-ribbon"
    group_html = (
        '<section class="cat-group">'
        f'<div class="{ribbon_cls}" style="border-left-color:{meta["color"]}">'
        '<span class="sec-l">'
        f'<span class="sec-zh">{label}</span>'
        f'<span class="sec-en" title="{en_kicker}">{short_en}</span>'
        "</span>"
        f'<span class="sec-cnt">{len(arts)}</span>'
        "</div>"
        f'<div class="cat-entries">{"".join(rows)}</div>'
        "</section>"
    )
    return group_html, cur


def _render_coverage_card(items: List[Dict[str, Any]]) -> str:
    """当期报道较少（1–8 条）时在右侧栏底部展示本期栏目分布面板，平衡版面视觉重心。"""
    n = max(1, len(items))
    rows = []
    for c in CATEGORY_ORDER:
        meta = CATEGORIES[c]
        cnt = sum(
            1 for a in items
            if (a.get("category") if a.get("category") in CATEGORIES else "economy") == c
        )
        pct = min(100.0, cnt * 100.0 / n)
        rows.append(
            '<div class="cov-row">'
            f'<span class="cov-lbl"><span class="cat-dot" style="background:{meta["color"]}"></span>{html.escape(meta["label"])}</span>'
            f'<span class="cov-track"><span class="cov-fill" style="width:{pct:.1f}%;background:{meta["color"]}"></span></span>'
            f'<span class="cov-num">{cnt}</span>'
            "</div>"
        )
    return (
        '<div class="cov-card">'
        '<div class="cov-head"><span>本期栏目分布</span><span class="cov-en">COVERAGE</span></div>'
        + "".join(rows)
        + "</div>"
    )


def _render_sheet_html(
    articles: List[Dict[str, Any]],
    *,
    generated_at: datetime,
    fx: Optional[Dict[str, Any]] = None,
    site_url: str = "",
    issue_date: str = "",
    output_dir: Optional[Path] = None,
    title_override: str = "",
    title_en_override: str = "",
    subtitle_override: str = "",
    empty_country_label: str = "",
    country_cfg: Optional[Dict[str, Any]] = None,
    page_num: int = 1,
    total_pages: int = 1,
    badge_label: str = "每日国别简报",
    single_page_ids: bool = False,
    unavailable: str = "",
) -> Tuple[str, str]:
    """渲染单张 A4 投行晨报 `.sheet` 区块（供单页与 11 国多页合集共用）。"""
    cfg = country_cfg or COUNTRY_CONFIG
    dt_cn = generated_at.astimezone(TZ_CN)
    weekday_cn = _WEEKDAYS_CN[dt_cn.weekday()]
    date_long_cn = f"{dt_cn.year}年{dt_cn.month}月{dt_cn.day}日 {weekday_cn}"
    time_hm_cn = dt_cn.strftime("%H:%M")
    day_str = issue_date or dt_cn.strftime("%Y-%m-%d")
    issue_code = day_str.replace("-", "")
    norm_site = _normalize_site_url(site_url)

    code = "asean" if title_override else str(cfg.get("code", "vn"))
    gutter, scale = press_policy.PROFILES[press_policy.profile(code)]
    items = [dict(a, _balance_scale=scale) for a in (articles or [])[:24]]
    n = len(items)

    kpi_html = _render_kpi_cards(items, fx, country_cfg=cfg)
    country_zh = empty_country_label or str(cfg.get("name_zh") or "越南")

    grid_id = ' id="briefGrid"' if single_page_ids else ""
    left_id = ' id="colLeft"' if single_page_ids else ""
    right_id = ' id="colRight"' if single_page_ids else ""
    sheet_id = ' id="sheetRoot"' if single_page_ids else ""
    wrap_id = ' id="contentWrap"' if single_page_ids else ""

    if n == 0:
        density_cls = "tier-empty"
        message = unavailable or f"今日暂无符合筛选条件的新增{country_zh}国别动态。"
        content_html = (
            '<div class="empty-box">'
            '<div class="empty-kicker">STRICT SAME-DAY BRIEFING · 严格自然日模式</div>'
            f"<p>{html.escape(message)}</p>"
            '<p class="empty-sub">系统仅收录当日有效事件，不混入往日旧闻，可访问在线互动终端查阅往期存档。</p>'
            "</div>"
        )
    else:
        if n <= 8:
            density_cls = "tier-spacious"
        elif n <= 16:
            density_cls = "tier-medium"
        else:
            density_cls = "tier-dense"

        left_groups, right_groups = _partition_category_groups(items)

        show_entities = n <= 6
        if n <= 13:
            density_cls += " single"
        idx = 1
        left_sections: List[str] = []
        for g in left_groups:
            sec_html, idx = _render_category_group(
                g,
                idx,
                site_url=norm_site,
                issue_date=day_str,
                show_entities=show_entities,
                is_sidebar=False,
            )
            left_sections.append(sec_html)

        right_sections: List[str] = []
        for g in right_groups:
            sec_html, idx = _render_category_group(
                g,
                idx,
                site_url=norm_site,
                issue_date=day_str,
                show_entities=show_entities,
                is_sidebar=True,
            )
            right_sections.append(sec_html)

        cov_html = _render_coverage_card(items) if n <= 8 else ""
        content_html = (
            f'<div class="ib-grid"{grid_id} style="column-gap:{gutter}pt">'
            f'<div class="col-main"{left_id}>{"".join(left_sections)}{cov_html}</div>'
            f'<aside class="ib-sidebar"{right_id}>{"".join(right_sections)}</aside></div>'
        )

    title_zh = html.escape(title_override or str(cfg.get("title") or f"{country_zh}国别动态每日简报"))
    display = "东盟总览" if title_override else html.escape(country_zh)
    english = "REGIONAL BRIEF" if title_override else html.escape(str(cfg.get("name_en",code)).upper())
    stamp = dt_cn.strftime("%Y.%m.%d")
    jump = f'<a href="{html.escape(norm_site)}">在线阅读 ↗</a>' if norm_site else "内部研究"
    sheet_html = f"""<div class="sheet {density_cls}"{sheet_id} data-page="{page_num}">
    <header class="ib-banner" aria-label="{title_zh}">
      {print_theme.plate(code)}
      <div class="bn-left">
        <div class="bn-kicker" title="MORNING RESEARCH NOTE"><svg viewBox="0 0 21 16" fill="#edc787"><path d="M0 15L6 1H10L4 15ZM6 15L12 1H16L10 15ZM12 15L16 6L20 15Z"/></svg>
          东盟国别简报 <small>ASEAN DAILY</small></div>
        <h1 class="bn-title">{display}<small>{english}</small></h1>
      </div>
      <div class="bn-right"><div class="issue">{stamp}</div>
        <div class="subdate">{weekday_cn}　{time_hm_cn} 北京时间</div>
        <div class="index" title="{html.escape(badge_label)}">第 {issue_code} 期</div>
      </div>
    </header>
    {kpi_html}
    <main class="content-wrap"{wrap_id}>{content_html}</main>
    <footer class="foot">
      <div><strong>东盟国别简报</strong>　·　仅供内部研究</div>
      <div>点击标题查看详情　 /　{jump}　 ·　v{APP_VERSION}</div>
      <div class="folio"><span class="page-tag">{"东盟 11 国" if total_pages>1 else "单页版"} · {page_num}/{total_pages}</span></div>
    </footer>
  </div>"""
    return sheet_html, title_zh


def _render_pdf_document_html(*, doc_title: str, sheets_html: str, multi_page: bool = False) -> str:
    return f"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="UTF-8">
    <title>{doc_title}</title><style>{print_theme.CSS}</style></head>
    <body>{sheets_html}<script>{print_theme.FIT}</script></body></html>"""


def render_onepage_pdf_html(
    articles: List[Dict[str, Any]],
    *,
    generated_at: datetime,
    fx: Optional[Dict[str, Any]] = None,
    site_url: str = "",
    issue_date: str = "",
    output_dir: Optional[Path] = None,
    title_override: str = "",
    title_en_override: str = "",
    subtitle_override: str = "",
    empty_country_label: str = "",
) -> str:
    """生成高盛 / 中金投行宏观晨报风格严格单页 A4 HTML（供 Headless Chrome 打印为 1 页 PDF）。"""
    dt_cn = generated_at.astimezone(TZ_CN)
    day_str = issue_date or dt_cn.strftime("%Y-%m-%d")
    sheet_html, title_zh = _render_sheet_html(
        articles,
        generated_at=generated_at,
        fx=fx,
        site_url=site_url,
        issue_date=day_str,
        output_dir=output_dir,
        title_override=title_override,
        title_en_override=title_en_override,
        subtitle_override=subtitle_override,
        empty_country_label=empty_country_label,
        page_num=1,
        total_pages=1,
        badge_label="每日国别简报",
        single_page_ids=True,
    )
    return _render_pdf_document_html(
        doc_title=f"{title_zh} · {html.escape(day_str)} 投行宏观晨报",
        sheets_html=sheet_html,
        multi_page=False,
    )


def render_multipage_pdf_html(
    pages: List[Dict[str, Any]],
    *,
    generated_at: datetime,
    issue_date: str = "",
    doc_title: str = "东盟 11 国国别动态每日合集",
) -> str:
    """生成多国合集 A4 打印 HTML（一国一页，每页独立自适应缩放，供 Chrome 导出严格 N 页 PDF）。"""
    dt_cn = generated_at.astimezone(TZ_CN)
    day_str = issue_date or dt_cn.strftime("%Y-%m-%d")
    total = len(pages)
    sheet_parts: List[str] = []
    for idx, spec in enumerate(pages, 1):
        sheet_html, _ = _render_sheet_html(
            spec.get("articles") or [],
            generated_at=spec.get("generated_at") or generated_at,
            fx=spec.get("fx"),
            site_url=str(spec.get("site_url") or ""),
            issue_date=str(spec.get("issue_date") or day_str),
            output_dir=spec.get("output_dir"),
            title_override=str(spec.get("title_override") or ""),
            title_en_override=str(spec.get("title_en_override") or ""),
            subtitle_override=str(spec.get("subtitle_override") or ""),
            empty_country_label=str(spec.get("empty_country_label") or ""),
            country_cfg=spec.get("country_cfg"),
            page_num=idx,
            total_pages=total,
            badge_label=str(spec.get("badge_label") or f"东盟{total}国合集 · {idx}/{total}"),
            single_page_ids=False,
            unavailable=spec.get("unavailable", ""),
        )
        sheet_parts.append(sheet_html)
    return _render_pdf_document_html(
        doc_title=f"{html.escape(doc_title)} · {html.escape(day_str)}",
        sheets_html="\n".join(sheet_parts),
        multi_page=True,
    )


def find_browser_binary() -> Optional[str]:
    """查找本机或云端可用的 Chrome / Chromium / Edge 可执行文件。"""
    env_bin = (os.environ.get("PDF_CHROME_BIN") or "").strip()
    if env_bin and Path(env_bin).is_file():
        return env_bin

    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome", "msedge"):
        found = shutil.which(name)
        if found:
            return found

    candidates = [
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Chromium.app/Contents/MacOS/Chromium",
        "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
        "/usr/bin/google-chrome",
        "/usr/bin/google-chrome-stable",
        "/usr/bin/chromium",
        "/usr/bin/chromium-browser",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    ]
    for path in candidates:
        if Path(path).is_file():
            return path
    return None


def count_pdf_pages(pdf_bytes: bytes) -> int:
    """零依赖统计 PDF 页数（匹配 `/Type /Page` 对象，排除 `/Type /Pages`）。"""
    if not pdf_bytes or not pdf_bytes.startswith(b"%PDF"):
        return 0
    pages = re.findall(rb"/Type\s*/Page\b", pdf_bytes)
    if pages:
        return len(pages)
    m = re.search(rb"/Type\s*/Pages\b[^>]*?/Count\s+(\d+)", pdf_bytes, flags=re.S)
    return int(m.group(1)) if m else 0


def export_html_to_pdf(
    html_path: Path,
    pdf_path: Path,
    timeout: int = 45,
    expected_pages: Optional[int] = None,
) -> bool:
    """使用系统 Chrome/Chromium Headless 将单页或多页 HTML 渲染为 PDF。成功返回 True，不可用时安全返回 False。"""
    binary = find_browser_binary()
    if not binary:
        return False

    src = Path(html_path).resolve()
    dst = Path(pdf_path).resolve()
    if not src.exists():
        return False
    dst.parent.mkdir(parents=True, exist_ok=True)
    vbudget = 3000 if (expected_pages and expected_pages > 1) else 2000

    for headless_flag in ("--headless=new", "--headless"):
        with tempfile.TemporaryDirectory(prefix="vb_pdf_") as tmp_dir:
            profile_dir = Path(tmp_dir) / "profile"
            tmp_pdf = Path(tmp_dir) / "briefing.pdf"
            cmd = [
                binary,
                headless_flag,
                "--disable-gpu",
                "--no-sandbox",
                "--disable-dev-shm-usage",
                "--disable-extensions",
                "--disable-background-networking",
                "--no-first-run",
                f"--user-data-dir={profile_dir}",
                "--no-pdf-header-footer",
                "--run-all-compositor-stages-before-draw",
                f"--virtual-time-budget={vbudget}",
                f"--print-to-pdf={tmp_pdf}",
                src.as_uri(),
            ]
            try:
                subprocess.run(
                    cmd,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                    timeout=timeout,
                    check=False,
                )
            except (OSError, subprocess.TimeoutExpired):
                continue

            if tmp_pdf.exists():
                data = tmp_pdf.read_bytes()
                if len(data) > 2000 and data.startswith(b"%PDF"):
                    if expected_pages is not None and count_pdf_pages(data) != expected_pages:
                        continue
                    dst.write_bytes(data)
                    return True
    return False
