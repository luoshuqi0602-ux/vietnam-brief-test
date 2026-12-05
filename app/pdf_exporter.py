"""单页 A4 投行宏观晨报 PDF 导出模块（纯标准库 + 系统 Chrome/Chromium Headless）。

融合高盛 / 中金投行宏观晨报（Institutional Morning Research Note）视觉规范：
- 顶部深海军蓝研报眉栏 + 酒红鎏金分割线 + 期号与在线交互终端入口
- 4 张独立 KPI 指标卡（Vietcombank 核心汇率 + 本期实证脉冲与五维占比色条）
- 左宽右窄（56.5% : 43.5%）非对称研报栅格：左侧「头版焦点（含本地缓存实景配图）」+ 栏目色带分组；
  右侧冷灰分维快讯栏，全部 1–24 条均保留完整摘要、衬线粗体标题与无衬线正文对比，
  并由前端同步自适应缩放严格保证 1 页输出，零第三方 pip 依赖。
"""

from __future__ import annotations

import html
import os
import re
import shutil
import subprocess
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from config import CATEGORIES, CATEGORY_ORDER, COUNTRY_CONFIG, PROJECT_ROOT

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
    if site_url and aid:
        if issue_date:
            return f"{site_url}archive/{issue_date}.html#read-{aid}"
        return f"{site_url}#read-{aid}"
    return (article.get("direct_url") or article.get("resolved_url") or article.get("url") or "").strip()


def _resolve_local_image(article: Dict[str, Any], output_dir: Optional[Path]) -> str:
    """仅返回磁盘上实际存在的本地缓存配图相对路径，避免无头打印时阻塞或裂图。"""
    if output_dir is None:
        return ""
    loc = str(article.get("local_image") or "").strip()
    if not loc or loc.startswith(("http://", "https://", "/")):
        return ""
    candidate = Path(output_dir) / loc
    if candidate.is_file():
        return loc
    return ""


def _pick_lead_article(items: List[Dict[str, Any]], output_dir: Optional[Path]) -> Dict[str, Any]:
    """优选头版焦点：高冲击带图 > 多源印证带图 > 首篇带图 > 首篇高冲击 > 首篇。"""
    for a in items:
        if a.get("shock_level") == "high" and _resolve_local_image(a, output_dir):
            return a
    for a in items:
        if int(a.get("source_count") or 1) > 1 and _resolve_local_image(a, output_dir):
            return a
    for a in items:
        if _resolve_local_image(a, output_dir):
            return a
    for a in items:
        if a.get("shock_level") == "high":
            return a
    return items[0]


def _article_weight(article: Dict[str, Any]) -> float:
    summary_len = len(str(article.get("summary") or ""))
    title_len = len(str(article.get("title") or ""))
    return 1.0 + min(0.55, summary_len / 115.0) + (0.25 if title_len > 26 else 0.0)


def _group_weight(arts: List[Dict[str, Any]]) -> float:
    return 1.15 + sum(_article_weight(a) for a in arts)


def _partition_category_groups(
    rest: List[Dict[str, Any]],
    *,
    lead_weight: float,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """将剩余报道按 5 维研究分类智能配平到左栏与右侧栏，尽量保持同一维度完整不拆分。"""
    groups: List[Dict[str, Any]] = []
    for cat in CATEGORY_ORDER:
        bucket = [
            a for a in rest
            if (a.get("category") if a.get("category") in CATEGORIES else "macro_market") == cat
        ]
        if bucket:
            groups.append({"cat": cat, "items": bucket, "continued": False, "weight": _group_weight(bucket)})

    if not groups:
        return [], []

    if len(groups) == 1:
        only = groups[0]
        arts = only["items"]
        if len(arts) <= 3:
            return [], [only]
        split_at = max(1, (len(arts) - 1) // 2)
        left_g = {"cat": only["cat"], "items": arts[:split_at], "continued": False, "weight": _group_weight(arts[:split_at])}
        right_g = {"cat": only["cat"], "items": arts[split_at:], "continued": True, "weight": _group_weight(arts[split_at:])}
        return [left_g], [right_g]

    k = len(groups)
    # 右侧栏宽度较窄（43.5% vs 左栏 56.5%），同字数折行高度约高 1.28 倍，按等效视觉高度配平左右两栏
    side_factor = 1.28
    best_mask = 0
    best_score = float("inf")
    for mask in range(0, (1 << k) - 1):  # 保证右侧栏至少包含 1 个维度
        lw = lead_weight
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
    lw_final = lead_weight + sum(g["weight"] for g in left_groups)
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
        badges.append('<span class="b-shock">◆高冲击</span>')
    sent = article.get("sentiment")
    if sent == "positive":
        badges.append('<span class="b-pos">偏多</span>')
    elif sent == "negative":
        badges.append('<span class="b-neg">偏空</span>')
    return "".join(badges)


def _render_kpi_cards(
    items: List[Dict[str, Any]],
    fx: Optional[Dict[str, Any]],
) -> str:
    n = len(items)
    high_cnt = sum(1 for a in items if a.get("shock_level") == "high")
    multi_cnt = sum(1 for a in items if int(a.get("source_count") or 1) > 1)
    pos_cnt = sum(1 for a in items if a.get("sentiment") == "positive")
    neg_cnt = sum(1 for a in items if a.get("sentiment") == "negative")
    neu_cnt = max(0, n - pos_cnt - neg_cnt)

    cards: List[str] = []
    if fx and fx.get("items"):
        for r in fx["items"]:
            if not r.get("sell"):
                continue
            code = html.escape(str(r["code"]))
            val_str = f"{r['sell']:,.2f}"
            chg = r.get("chg_pct")
            chg_html = '<span class="kpi-chg flat">持平</span>'
            if chg is not None:
                cls = "up" if chg > 0 else ("down" if chg < 0 else "flat")
                chg_html = f'<span class="kpi-chg {cls}">{chg:+.2f}%</span>'
            cards.append(
                '<div class="kpi-card">'
                f'<div class="kpi-top"><span class="kpi-lbl">{code} / VND</span><span class="kpi-sub">VCB 卖出</span></div>'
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

    # 第 4 张卡片：本期实证脉冲 + 5 维分布色条
    seg_parts: List[str] = []
    if n > 0:
        for c in CATEGORY_ORDER:
            cnt = sum(
                1 for a in items
                if (a.get("category") if a.get("category") in CATEGORIES else "macro_market") == c
            )
            if cnt:
                pct = cnt * 100.0 / n
                seg_parts.append(f'<span class="bar-seg" style="width:{pct:.2f}%;background:{CATEGORIES[c]["color"]}"></span>')
    bar_html = "".join(seg_parts) or '<span class="bar-seg" style="width:100%;background:#CBD5E1"></span>'

    pulse_card = (
        '<div class="kpi-card kpi-pulse">'
        '<div class="kpi-top"><span class="kpi-lbl pulse-lbl">RESEARCH PULSE</span>'
        f'<span class="kpi-sub">精选 <strong>{n}</strong> · <span class="hl">◆{high_cnt}</span></span></div>'
        '<div class="pulse-sent">'
        f'<span class="ps-pos">偏多 {pos_cnt}</span>'
        '<span class="ps-sep">·</span>'
        f'<span class="ps-neg">偏空 {neg_cnt}</span>'
        '<span class="ps-sep">·</span>'
        f'<span class="ps-neu">中性 {neu_cnt}</span>'
        "</div>"
        f'<div class="dim-bar">{bar_html}</div>'
        "</div>"
    )
    cards.append(pulse_card)
    return '<section class="kpi-grid">' + "".join(cards) + "</section>"


def _render_lead_card(
    article: Dict[str, Any],
    *,
    site_url: str,
    issue_date: str,
    output_dir: Optional[Path],
    show_extra_point: bool,
) -> Tuple[str, bool]:
    cat = article.get("category") if article.get("category") in CATEGORIES else "macro_market"
    cat_meta = CATEGORIES[cat]
    src_name = html.escape(str(article.get("source_name") or ""))
    src_cnt = int(article.get("source_count") or 1)
    src_display = f"{src_name} 等{src_cnt}家" if src_cnt > 1 else src_name
    pub_time = html.escape(_format_cn_time(str(article.get("published_at") or "")))
    badges_html = _render_badges(article)

    title = html.escape(str(article.get("title") or ""))
    summary = html.escape(str(article.get("summary") or ""))
    href = _article_link(article, site_url, issue_date)
    title_inner = (
        f'<a href="{html.escape(href)}" target="_blank" rel="noopener noreferrer">{title}</a>'
        if href
        else title
    )

    local_img = _resolve_local_image(article, output_dir)
    has_photo = bool(local_img)
    photo_html = (
        '<div class="lead-photo">'
        f'<img src="{html.escape(local_img)}" alt="{title}" '
        'onerror="var p=this.closest(\'.lead-photo\');if(p){var b=p.parentElement;p.remove();if(b)b.classList.remove(\'has-photo\');}" />'
        "</div>"
        if has_photo
        else ""
    )

    extra_html = ""
    if show_extra_point:
        pts = [str(p).strip() for p in (article.get("detail_points") or []) if str(p).strip()][:2]
        if pts:
            li_html = "".join(f"<li>{html.escape(p)}</li>" for p in pts)
            extra_html = f'<ul class="lead-points">{li_html}</ul>'

    ents = [str(e).strip() for e in (article.get("entities") or []) if str(e).strip()][:3]
    ents_html = (
        '<div class="lead-ents">' + "".join(f'<span class="ent-pill">#{html.escape(e)}</span>' for e in ents) + "</div>"
        if ents and show_extra_point
        else ""
    )

    body_cls = "lead-inner has-photo" if has_photo else "lead-inner"
    card_html = (
        '<article class="lead-card">'
        '<div class="lead-head">'
        '<span class="lead-head-l">'
        '<span class="top-call-pill">01 · 头版焦点 TOP CALL</span>'
        f'<span class="cat-dot" style="background:{cat_meta["color"]}"></span>'
        f'<span class="lead-cat">{html.escape(cat_meta["label"])}</span>'
        '<span class="sep">·</span>'
        f'<span class="lead-src">{src_display}</span>'
        '<span class="sep">·</span>'
        f'<span class="tm-lbl">{pub_time}</span>'
        "</span>"
        f'<span class="meta-r">{badges_html}</span>'
        "</div>"
        f'<div class="{body_cls}">'
        f"{photo_html}"
        '<div class="lead-copy">'
        f'<h2 class="lead-title">{title_inner}</h2>'
        f'<p class="lead-sum">{summary}</p>'
        "</div>"
        "</div>"
        f"{extra_html}"
        f"{ents_html}"
        "</article>"
    )
    return card_html, has_photo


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
    src_name = html.escape(str(article.get("source_name") or ""))
    src_cnt = int(article.get("source_count") or 1)
    src_display = f"{src_name} 等{src_cnt}家" if src_cnt > 1 else src_name
    pub_time = html.escape(_format_cn_time(str(article.get("published_at") or "")))
    badges_html = _render_badges(article)

    title = html.escape(str(article.get("title") or ""))
    summary = html.escape(str(article.get("summary") or ""))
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
        '<div class="entry-meta">'
        '<span class="meta-l">'
        f'<span class="src-lbl">{src_display}</span>'
        '<span class="sep">·</span>'
        f'<span class="tm-lbl">{pub_time}</span>'
        "</span>"
        f'<span class="meta-r">{badges_html}</span>'
        "</div>"
        f'<h3 class="entry-title">{title_inner}</h3>'
        f'<p class="entry-sum">{summary}</p>'
        f"{ents_html}"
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
    label = html.escape(meta["label"] if is_sidebar else meta["full_label"]) + suffix
    en_kicker = html.escape(meta["en_kicker"])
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
        f'<span class="sec-en">{en_kicker}</span>'
        "</span>"
        f'<span class="sec-cnt">{len(arts)}</span>'
        "</div>"
        f'<div class="cat-entries">{"".join(rows)}</div>'
        "</section>"
    )
    return group_html, cur


def _render_coverage_card(items: List[Dict[str, Any]]) -> str:
    """当期报道较少（1–8 条）时在右侧栏底部展示五维研究覆盖度面板，平衡版面视觉重心。"""
    n = max(1, len(items))
    rows = []
    for c in CATEGORY_ORDER:
        meta = CATEGORIES[c]
        cnt = sum(
            1 for a in items
            if (a.get("category") if a.get("category") in CATEGORIES else "macro_market") == c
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
        '<div class="cov-head"><span>五维研究分布</span><span class="cov-en">5-DIM COVERAGE</span></div>'
        + "".join(rows)
        + "</div>"
    )


def render_onepage_pdf_html(
    articles: List[Dict[str, Any]],
    *,
    generated_at: datetime,
    fx: Optional[Dict[str, Any]] = None,
    site_url: str = "",
    issue_date: str = "",
    output_dir: Optional[Path] = None,
) -> str:
    """生成高盛 / 中金投行宏观晨报风格严格单页 A4 HTML（供 Headless Chrome 打印为 1 页 PDF）。"""
    dt_cn = generated_at.astimezone(TZ_CN)
    weekday_cn = _WEEKDAYS_CN[dt_cn.weekday()]
    date_long_cn = f"{dt_cn.year}年{dt_cn.month}月{dt_cn.day}日 {weekday_cn}"
    time_hm_cn = dt_cn.strftime("%H:%M")
    day_str = issue_date or dt_cn.strftime("%Y-%m-%d")
    issue_code = day_str.replace("-", "")
    norm_site = _normalize_site_url(site_url)

    items = list(articles or [])[:24]
    n = len(items)

    kpi_html = _render_kpi_cards(items, fx)

    if n == 0:
        density_cls = "tier-empty"
        content_html = (
            '<div class="empty-box">'
            '<div class="empty-kicker">STRICT SAME-DAY BRIEFING · 严格自然日模式</div>'
            "<p>今日暂无符合筛选条件的新增越南政经事件。</p>"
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

        lead = _pick_lead_article(items, output_dir)
        lead_html, has_photo = _render_lead_card(
            lead,
            site_url=norm_site,
            issue_date=day_str,
            output_dir=output_dir,
            show_extra_point=(n <= 10),
        )
        rest = [a for a in items if a.get("id") != lead.get("id")]
        lead_weight = 2.7 if has_photo else 2.0
        left_groups, right_groups = _partition_category_groups(rest, lead_weight=lead_weight)

        show_entities = n <= 8
        idx = 2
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
        sidebar_head = (
            '<div class="side-title-bar">'
            '<span class="side-kicker">SECTOR &amp; POLICY BRIEFING</span>'
            '<span class="side-zh">分维快讯全览</span>'
            "</div>"
        )
        content_html = (
            '<div class="ib-grid" id="briefGrid">'
            f'<div class="col-main" id="colLeft">{lead_html}{"".join(left_sections)}</div>'
            f'<aside class="ib-sidebar" id="colRight">{sidebar_head}{"".join(right_sections)}{cov_html}</aside>'
            "</div>"
        )

    site_display = norm_site.replace("https://", "").replace("http://", "").rstrip("/")
    header_site_link = (
        f'<a class="banner-pill" href="{html.escape(norm_site)}" target="_blank" rel="noopener noreferrer">在线交互终端 ↗</a>'
        if norm_site
        else ""
    )
    footer_right_site = (
        f'<a class="foot-link" href="{html.escape(norm_site)}" target="_blank" rel="noopener noreferrer">{html.escape(site_display)}</a> · '
        if norm_site
        else ""
    )
    title_zh = html.escape(COUNTRY_CONFIG["title"])
    subtitle_zh = html.escape(COUNTRY_CONFIG.get("subtitle") or "越南政策冲击、政治治理、贸易关税与市场摩擦每日追踪")
    footer_note = html.escape(COUNTRY_CONFIG.get("footer_note") or "仅供内部研究参考")

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <title>{title_zh} · {html.escape(day_str)} 投行宏观晨报</title>
  <style>
    @page {{
      size: A4 portrait;
      margin: 0;
    }}

    :root {{
      --fit: 1;
      --paper: #FAF9F6;
      --surface: #FFFFFF;
      --navy: #0F223D;
      --navy-mid: #1E3A5F;
      --crimson: #9E1B32;
      --gold: #C59B57;
      --gold-light: #DFB878;
      --slate-bg: #F3F5F9;
      --slate-border: #DCE2EC;
      --ink: #0F172A;
      --ink-body: #3A4352;
      --ink-muted: #64748B;
      --rule: #E2E8F0;
      --up: #0D6B4B;
      --down: #B42318;
      --font-serif: "Noto Serif CJK SC", "Noto Serif SC", "Source Han Serif SC", "Songti SC", "STSong", Georgia, serif;
      --font-sans: "Noto Sans CJK SC", "Noto Sans SC", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", system-ui, sans-serif;
    }}

    * {{ box-sizing: border-box; }}

    html, body {{
      margin: 0;
      padding: 0;
      width: 210mm;
      height: 296.5mm;
      max-height: 296.5mm;
      overflow: hidden;
      background: var(--paper);
      color: var(--ink);
      font-family: var(--font-sans);
      -webkit-print-color-adjust: exact;
      print-color-adjust: exact;
      -webkit-font-smoothing: antialiased;
    }}

    a {{ color: inherit; text-decoration: none; }}

    .sheet {{
      width: 210mm;
      height: 296.5mm;
      max-height: 296.5mm;
      padding: 6.2mm 8.2mm 5.8mm;
      display: flex;
      flex-direction: column;
      overflow: hidden;
      background: var(--paper);
      break-after: avoid;
      page-break-after: avoid;
    }}

    /* ---- 1. 投行深海蓝研报顶栏 ---- */
    .ib-banner {{
      flex: 0 0 auto;
      background: linear-gradient(135deg, #0D1E36 0%, #152D4F 100%);
      color: #FFFFFF;
      border-radius: 3.5pt 3.5pt 0 0;
      padding: 7.5pt 10.5pt 7pt;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 10pt;
      position: relative;
    }}

    .ib-banner-accent {{
      flex: 0 0 auto;
      height: 2.2pt;
      background: linear-gradient(90deg, #9E1B32 0%, #C59B57 52%, #1E3A5F 100%);
      border-radius: 0 0 2pt 2pt;
      margin-bottom: 5pt;
    }}

    .bn-kicker {{
      font-size: 6pt;
      font-weight: 700;
      letter-spacing: 0.18em;
      text-transform: uppercase;
      color: var(--gold-light);
      margin-bottom: 2pt;
    }}

    .bn-title {{
      margin: 0;
      font-family: var(--font-serif);
      font-size: 16.5pt;
      font-weight: 700;
      letter-spacing: 0.04em;
      line-height: 1.15;
      color: #FFFFFF;
    }}

    .bn-sub {{
      margin: 2pt 0 0;
      font-size: 6.5pt;
      color: #B8C7DC;
      letter-spacing: 0.02em;
    }}

    .bn-right {{
      text-align: right;
      display: flex;
      flex-direction: column;
      align-items: flex-end;
      gap: 3pt;
      flex-shrink: 0;
    }}

    .bn-date {{
      font-size: 8pt;
      font-weight: 600;
      color: #F8FAFC;
      font-variant-numeric: tabular-nums;
    }}

    .bn-meta {{
      font-size: 6.4pt;
      color: #CBD5E1;
      display: inline-flex;
      align-items: center;
      gap: 6pt;
      font-variant-numeric: tabular-nums;
    }}

    .banner-pill {{
      border: 0.7pt solid var(--gold-light);
      color: var(--gold-light);
      padding: 1pt 5.5pt;
      border-radius: 2.5pt;
      font-size: 6.2pt;
      font-weight: 600;
      background: rgba(223, 184, 120, 0.08);
    }}

    /* ---- 2. 4 张 KPI 指标卡 ---- */
    .kpi-grid {{
      flex: 0 0 auto;
      display: grid;
      grid-template-columns: repeat(4, minmax(0, 1fr));
      gap: 3mm;
      margin-bottom: 5.5pt;
    }}

    .kpi-card {{
      background: var(--surface);
      border: 0.6pt solid var(--slate-border);
      border-top: 1.6pt solid var(--navy);
      border-radius: 2.5pt;
      padding: 4pt 6pt 4.5pt;
      display: flex;
      flex-direction: column;
      justify-content: space-between;
      gap: 2pt;
    }}

    .kpi-pulse {{
      border-top-color: var(--crimson);
      background: linear-gradient(180deg, #FFFFFF 0%, #FDFBF7 100%);
    }}

    .kpi-top {{
      display: flex;
      align-items: baseline;
      justify-content: space-between;
      gap: 4pt;
      font-size: 6pt;
      white-space: nowrap;
    }}

    .kpi-lbl {{
      font-weight: 700;
      letter-spacing: 0.06em;
      color: var(--navy);
    }}

    .pulse-lbl {{ color: var(--crimson); }}

    .kpi-sub {{
      color: var(--ink-muted);
      font-variant-numeric: tabular-nums;
    }}

    .kpi-sub strong {{ color: var(--ink); }}
    .kpi-sub .hl {{ color: var(--crimson); font-weight: 700; }}

    .kpi-val-row {{
      display: flex;
      align-items: baseline;
      justify-content: space-between;
      gap: 4pt;
      font-variant-numeric: tabular-nums;
    }}

    .kpi-val {{
      font-size: 9.8pt;
      font-weight: 700;
      color: var(--ink);
      line-height: 1.15;
    }}

    .accent-val {{ color: var(--crimson); }}
    .muted-val {{ color: var(--ink-muted); font-size: 8.5pt; }}

    .kpi-chg {{
      font-size: 6.3pt;
      font-weight: 700;
      padding: 0.5pt 3.5pt;
      border-radius: 2pt;
    }}

    .kpi-chg.up {{ color: var(--down); background: #FEF2F2; }}
    .kpi-chg.down {{ color: var(--up); background: #ECFDF5; }}
    .kpi-chg.flat {{ color: var(--ink-muted); background: #F1F5F9; }}

    .kpi-note {{ font-size: 6pt; color: var(--ink-muted); }}

    .pulse-sent {{
      display: flex;
      align-items: center;
      gap: 4pt;
      font-size: 6.2pt;
      font-weight: 600;
      font-variant-numeric: tabular-nums;
    }}

    .ps-pos {{ color: var(--up); }}
    .ps-neg {{ color: var(--down); }}
    .ps-neu {{ color: var(--ink-muted); }}
    .ps-sep {{ color: #CBD5E1; }}

    .dim-bar {{
      display: flex;
      width: 100%;
      height: 3.2pt;
      border-radius: 2pt;
      overflow: hidden;
      background: #E2E8F0;
      margin-top: 1pt;
    }}

    .bar-seg {{ display: block; height: 100%; }}

    /* ---- 3. 左宽右窄非对称研报主体 ---- */
    .content-wrap {{
      flex: 1 1 auto;
      min-height: 0;
      overflow: hidden;
      display: flex;
      flex-direction: column;
    }}

    .ib-grid {{
      display: grid;
      grid-template-columns: 56.5fr 43.5fr;
      gap: 3.8mm;
      align-items: start;
      min-height: 0;
    }}

    .col-main {{
      display: flex;
      flex-direction: column;
      min-width: 0;
    }}

    .ib-sidebar {{
      background: var(--slate-bg);
      border: 0.6pt solid var(--slate-border);
      border-top: 2pt solid var(--navy);
      border-radius: 0 0 3.5pt 3.5pt;
      padding: calc(5pt * var(--fit)) calc(6.5pt * var(--fit));
      display: flex;
      flex-direction: column;
      min-width: 0;
    }}

    .side-title-bar {{
      display: flex;
      align-items: baseline;
      justify-content: space-between;
      padding-bottom: calc(3pt * var(--fit));
      margin-bottom: calc(4pt * var(--fit));
      border-bottom: 0.8pt solid #CBD5E1;
    }}

    .side-kicker {{
      font-size: calc(5.8pt * var(--fit));
      font-weight: 700;
      letter-spacing: 0.12em;
      color: var(--navy);
    }}

    .side-zh {{
      font-size: calc(6.4pt * var(--fit));
      font-weight: 700;
      color: var(--ink-muted);
    }}

    /* ---- 头版焦点盒 (TOP CALL + 实景图) ---- */
    .lead-card {{
      background: linear-gradient(135deg, #FBF8F1 0%, #F4EDE0 100%);
      border: 0.7pt solid #DECFA8;
      border-left: 3pt solid var(--crimson);
      border-radius: 3pt;
      padding: calc(5.5pt * var(--fit)) calc(7pt * var(--fit));
      margin-bottom: calc(5.5pt * var(--fit));
    }}

    .lead-head {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 4pt;
      margin-bottom: calc(3.5pt * var(--fit));
      font-size: calc(6.1pt * var(--fit));
      color: var(--ink-muted);
    }}

    .lead-head-l {{
      display: inline-flex;
      align-items: center;
      gap: 3.5pt;
      min-width: 0;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }}

    .top-call-pill {{
      background: var(--crimson);
      color: #FFFFFF;
      font-size: calc(5.7pt * var(--fit));
      font-weight: 700;
      letter-spacing: 0.05em;
      padding: 1pt 4.5pt;
      border-radius: 2pt;
      flex-shrink: 0;
    }}

    .lead-cat {{ font-weight: 700; color: var(--ink); }}

    .lead-inner {{
      display: block;
    }}

    .lead-inner.has-photo {{
      display: grid;
      grid-template-columns: calc(var(--lead-img-w) * var(--fit)) minmax(0, 1fr);
      gap: calc(6.5pt * var(--fit));
      align-items: start;
    }}

    .lead-photo {{
      width: 100%;
      height: calc(var(--lead-img-h) * var(--fit));
      border-radius: 2.5pt;
      overflow: hidden;
      border: 0.6pt solid rgba(15, 34, 61, 0.16);
      background: #E7E0D2;
    }}

    .lead-photo img {{
      width: 100%;
      height: 100%;
      object-fit: cover;
      display: block;
    }}

    .lead-copy {{ min-width: 0; }}

    .lead-title {{
      margin: 0 0 calc(2.5pt * var(--fit));
      font-family: var(--font-serif);
      font-size: calc(var(--fs-lead-title) * var(--fit));
      font-weight: 700;
      line-height: 1.28;
      color: var(--navy);
    }}

    .lead-sum {{
      margin: 0;
      font-size: calc(var(--fs-lead-sum) * var(--fit));
      line-height: 1.42;
      color: var(--ink-body);
    }}

    .lead-points {{
      margin: calc(4.5pt * var(--fit)) 0 0;
      padding: calc(4pt * var(--fit)) 0 0 11pt;
      border-top: 0.5pt dashed #DECFA8;
      font-size: calc(var(--fs-sum) * var(--fit));
      line-height: 1.45;
      color: var(--ink-body);
    }}

    .lead-points li {{ margin-bottom: 2pt; }}

    .lead-ents {{
      margin-top: calc(4pt * var(--fit));
      display: flex;
      flex-wrap: wrap;
      gap: 4pt;
    }}

    .ent-pill {{
      font-size: calc(6.3pt * var(--fit));
      color: var(--navy-mid);
      background: rgba(15, 34, 61, 0.07);
      padding: 0.5pt 4pt;
      border-radius: 2pt;
    }}

    /* ---- 栏目色带 (Section Ribbon) ---- */
    .cat-group {{
      margin-bottom: calc(var(--grp-mb) * var(--fit));
    }}

    .cat-group:last-child {{ margin-bottom: 0; }}

    .sec-ribbon {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 6pt;
      background: #EEF2F7;
      border-left: 3pt solid var(--navy);
      border-bottom: 0.6pt solid #CBD5E1;
      padding: calc(1.9pt * var(--fit)) 5.5pt;
      margin-bottom: calc(2.5pt * var(--fit));
    }}

    .side-ribbon {{
      background: #FFFFFF;
      border: 0.5pt solid var(--slate-border);
      border-left-width: 3pt;
      border-radius: 0 2pt 2pt 0;
    }}

    .sec-l {{
      display: inline-flex;
      align-items: baseline;
      gap: 5pt;
      min-width: 0;
      overflow: hidden;
      white-space: nowrap;
    }}

    .sec-zh {{
      font-family: var(--font-serif);
      font-size: calc(var(--fs-sec) * var(--fit));
      font-weight: 700;
      color: var(--navy);
    }}

    .sec-en {{
      font-size: calc(var(--fs-sec-en) * var(--fit));
      font-weight: 700;
      letter-spacing: 0.08em;
      color: var(--ink-muted);
      text-transform: uppercase;
      overflow: hidden;
      text-overflow: ellipsis;
    }}

    .sec-cnt {{
      font-size: calc(5.8pt * var(--fit));
      font-weight: 700;
      color: var(--navy);
      background: rgba(15, 34, 61, 0.08);
      padding: 0.4pt 4pt;
      border-radius: 6pt;
      font-variant-numeric: tabular-nums;
      flex-shrink: 0;
    }}

    /* ---- 单条研报新闻条目（衬线粗标题 × 无衬线正文） ---- */
    .entry {{
      display: grid;
      grid-template-columns: calc(var(--num-w) * var(--fit)) minmax(0, 1fr);
      gap: calc(var(--col-gap) * var(--fit));
      padding: calc(var(--pad-y) * var(--fit)) 0;
      border-bottom: 0.5pt solid var(--rule);
      align-items: start;
    }}

    .ib-sidebar .entry {{
      border-bottom-color: #DCE2EC;
    }}

    .entry:first-child {{ padding-top: 0.5pt; }}
    .entry:last-child {{ border-bottom: none; padding-bottom: 0.5pt; }}

    .entry-num {{
      font-family: var(--font-serif);
      font-size: calc(var(--fs-num) * var(--fit));
      font-weight: 700;
      color: var(--crimson);
      line-height: 1.25;
      font-variant-numeric: tabular-nums;
      padding-top: 0.5pt;
    }}

    .side-num {{ color: var(--navy-mid); }}

    .entry-body {{ min-width: 0; }}

    .entry-meta {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 4pt;
      font-size: calc(var(--fs-meta) * var(--fit));
      line-height: 1.2;
      color: var(--ink-muted);
      margin-bottom: calc(var(--mb-meta) * var(--fit));
    }}

    .meta-l {{
      display: inline-flex;
      align-items: center;
      gap: 3pt;
      min-width: 0;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }}

    .meta-r {{
      display: inline-flex;
      align-items: center;
      gap: 3.5pt;
      flex-shrink: 0;
      font-weight: 700;
    }}

    .cat-dot {{
      width: 4pt;
      height: 4pt;
      border-radius: 50%;
      display: inline-block;
      flex-shrink: 0;
    }}

    .src-lbl {{ font-weight: 600; color: var(--ink-body); }}
    .sep {{ color: #CBD5E1; }}
    .tm-lbl {{ font-variant-numeric: tabular-nums; }}
    .b-shock {{ color: var(--crimson); font-weight: 700; }}
    .b-pos {{ color: var(--up); }}
    .b-neg {{ color: var(--down); }}

    .entry-title {{
      margin: 0 0 calc(var(--mb-title) * var(--fit));
      font-family: var(--font-serif);
      font-size: calc(var(--fs-title) * var(--fit));
      font-weight: 700;
      line-height: var(--lh-title);
      color: var(--ink);
    }}

    .entry-sum {{
      margin: 0;
      font-family: var(--font-sans);
      font-size: calc(var(--fs-sum) * var(--fit));
      line-height: var(--lh-sum);
      color: var(--ink-body);
    }}

    .entry-ents {{
      margin-top: calc(2.5pt * var(--fit));
      display: flex;
      flex-wrap: wrap;
      gap: 4.5pt;
      font-size: calc(6.5pt * var(--fit));
      color: var(--ink-muted);
    }}

    /* ---- 少条目时的右侧栏五维覆盖度面板 ---- */
    .cov-card {{
      margin-top: 8pt;
      background: #FFFFFF;
      border: 0.6pt solid var(--slate-border);
      border-radius: 3pt;
      padding: 6pt 7pt;
    }}

    .cov-head {{
      display: flex;
      justify-content: space-between;
      align-items: baseline;
      font-size: 7pt;
      font-weight: 700;
      color: var(--navy);
      padding-bottom: 4pt;
      margin-bottom: 5pt;
      border-bottom: 0.6pt solid var(--rule);
    }}

    .cov-en {{ font-size: 5.5pt; letter-spacing: 0.1em; color: var(--ink-muted); }}

    .cov-row {{
      display: grid;
      grid-template-columns: 52pt 1fr 14pt;
      align-items: center;
      gap: 5pt;
      font-size: 6.8pt;
      margin-bottom: 4pt;
      font-variant-numeric: tabular-nums;
    }}

    .cov-row:last-child {{ margin-bottom: 0; }}
    .cov-lbl {{ display: inline-flex; align-items: center; gap: 3.5pt; color: var(--ink-body); }}
    .cov-track {{ height: 4pt; background: #EEF2F7; border-radius: 2pt; overflow: hidden; display: block; }}
    .cov-fill {{ height: 100%; display: block; border-radius: 2pt; }}
    .cov-num {{ text-align: right; font-weight: 700; color: var(--ink); }}

    /* ---- 密度档位：确保 1–24 条均保留完整摘要并呈现最佳印刷比例 ---- */
    .tier-spacious {{
      --lead-img-w: 44mm;
      --lead-img-h: 29mm;
      --fs-lead-title: 11.4pt;
      --fs-lead-sum: 8.8pt;
      --fs-sec: 8.6pt;
      --fs-sec-en: 5.8pt;
      --grp-mb: 8pt;
      --num-w: 17pt;
      --col-gap: 5pt;
      --pad-y: 6.5pt;
      --fs-num: 10.5pt;
      --fs-meta: 7pt;
      --mb-meta: 2pt;
      --fs-title: 10pt;
      --lh-title: 1.34;
      --mb-title: 2.5pt;
      --fs-sum: 8.4pt;
      --lh-sum: 1.5;
    }}

    .tier-medium {{
      --lead-img-w: 38mm;
      --lead-img-h: 25mm;
      --fs-lead-title: 10pt;
      --fs-lead-sum: 7.7pt;
      --fs-sec: 7.9pt;
      --fs-sec-en: 5.4pt;
      --grp-mb: 5.5pt;
      --num-w: 14pt;
      --col-gap: 4pt;
      --pad-y: 4pt;
      --fs-num: 9pt;
      --fs-meta: 6.2pt;
      --mb-meta: 1.2pt;
      --fs-title: 8.6pt;
      --lh-title: 1.3;
      --mb-title: 1.6pt;
      --fs-sum: 7.3pt;
      --lh-sum: 1.4;
    }}

    .tier-dense {{
      --lead-img-w: 33mm;
      --lead-img-h: 22mm;
      --fs-lead-title: 9.1pt;
      --fs-lead-sum: 6.9pt;
      --fs-sec: 7.3pt;
      --fs-sec-en: 5pt;
      --grp-mb: 4pt;
      --num-w: 12.5pt;
      --col-gap: 3.2pt;
      --pad-y: 2.4pt;
      --fs-num: 8pt;
      --fs-meta: 5.8pt;
      --mb-meta: 0.8pt;
      --fs-title: 7.8pt;
      --lh-title: 1.24;
      --mb-title: 1pt;
      --fs-sum: 6.6pt;
      --lh-sum: 1.32;
    }}

    .tight-clamp .entry-title {{
      display: -webkit-box;
      -webkit-line-clamp: 2;
      -webkit-box-orient: vertical;
      overflow: hidden;
    }}

    .tight-clamp .entry-sum {{
      display: -webkit-box;
      -webkit-line-clamp: 3;
      -webkit-box-orient: vertical;
      overflow: hidden;
    }}

    .empty-box {{
      margin: auto 0;
      padding: 28pt 20pt;
      border: 0.8pt dashed var(--slate-border);
      border-top: 2pt solid var(--navy);
      border-radius: 4pt;
      background: #FFFFFF;
      text-align: center;
      font-size: 10.5pt;
      color: var(--ink);
    }}

    .empty-kicker {{
      font-size: 6.5pt;
      font-weight: 700;
      letter-spacing: 0.14em;
      color: var(--crimson);
      margin-bottom: 6pt;
    }}

    .empty-sub {{
      margin: 6pt 0 0;
      font-size: 8pt;
      color: var(--ink-muted);
    }}

    /* ---- 4. 机构研报单行页脚 ---- */
    .foot {{
      flex: 0 0 auto;
      margin-top: 4pt;
      padding-top: 3.5pt;
      border-top: 1.2pt solid var(--navy);
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 10pt;
      font-size: 6.2pt;
      color: var(--ink-muted);
      font-variant-numeric: tabular-nums;
      white-space: nowrap;
    }}

    .foot-left {{
      overflow: hidden;
      text-overflow: ellipsis;
    }}

    .foot-right {{ flex-shrink: 0; }}
    .foot-link {{ color: var(--crimson); font-weight: 700; }}
  </style>
</head>
<body>
  <div class="sheet {density_cls}" id="sheetRoot">
    <header class="ib-banner">
      <div>
        <div class="bn-kicker">VIETNAM EMPIRICAL FINANCE · MORNING RESEARCH NOTE</div>
        <h1 class="bn-title">{title_zh}</h1>
        <p class="bn-sub">{subtitle_zh}</p>
      </div>
      <div class="bn-right">
        <div class="bn-date">{date_long_cn} · {time_hm_cn} (UTC+8)</div>
        <div class="bn-meta">
          <span>ISSUE {html.escape(issue_code)}</span>
          <span>·</span>
          <span>每日宏观晨报</span>
          {header_site_link}
        </div>
      </div>
    </header>
    <div class="ib-banner-accent"></div>

    {kpi_html}

    <main class="content-wrap" id="contentWrap">
      {content_html}
    </main>

    <footer class="foot">
      <div class="foot-left">点击标题可跳转网站免翻墙读中文全文 · {footer_note}</div>
      <div class="foot-right">{footer_right_site}v{APP_VERSION} · 1/1</div>
    </footer>
  </div>

  <script>
    (function fitToOnePage() {{
      var root = document.documentElement;
      var sheet = document.getElementById("sheetRoot");
      var wrap = document.getElementById("contentWrap");
      var grid = document.getElementById("briefGrid");
      if (!wrap || !grid) return;

      function isOverflowing() {{
        var avail = wrap.clientHeight;
        if (avail <= 0) return false;
        if (grid.scrollHeight > avail + 1) return true;
        var colL = document.getElementById("colLeft");
        var colR = document.getElementById("colRight");
        if (colL && colL.scrollHeight > avail + 1) return true;
        if (colR && colR.scrollHeight > avail + 1) return true;
        return false;
      }}

      var scale = 1.0;
      while (scale > 0.62 && isOverflowing()) {{
        scale = Math.round((scale - 0.02) * 1000) / 1000;
        root.style.setProperty("--fit", String(scale));
      }}
      if (isOverflowing() && sheet) {{
        sheet.classList.add("tight-clamp");
        while (scale > 0.56 && isOverflowing()) {{
          scale = Math.round((scale - 0.02) * 1000) / 1000;
          root.style.setProperty("--fit", String(scale));
        }}
      }}
      if (sheet) sheet.setAttribute("data-fit-scale", String(scale));
    }})();
  </script>
</body>
</html>
"""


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


def export_html_to_pdf(html_path: Path, pdf_path: Path, timeout: int = 35) -> bool:
    """使用系统 Chrome/Chromium Headless 将单页 HTML 渲染为 PDF。成功返回 True，不可用时安全返回 False。"""
    binary = find_browser_binary()
    if not binary:
        return False

    src = Path(html_path).resolve()
    dst = Path(pdf_path).resolve()
    if not src.exists():
        return False
    dst.parent.mkdir(parents=True, exist_ok=True)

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
                "--virtual-time-budget=2000",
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
                    dst.write_bytes(data)
                    return True
    return False
