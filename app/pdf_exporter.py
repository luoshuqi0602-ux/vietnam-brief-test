"""单页 A4 极简早报 PDF 导出模块（纯标准库 + 系统 Chrome/Chromium Headless）。

将当期精选新闻排版为 FT / 经济学人报刊纸感风格的单页 A4 简报（与网页「极简早报」一致），
通过自适应单/双栏布局与前端同步缩放脚本确保 1–24 条均严格控制在 1 页内，零第三方 pip 依赖。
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
from typing import Any, Dict, List, Optional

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


def _render_entry_html(
    article: Dict[str, Any],
    idx: int,
    *,
    site_url: str,
    issue_date: str,
    show_entities: bool,
) -> str:
    num = f"{idx:02d}"
    cat = article.get("category") if article.get("category") in CATEGORIES else "macro_market"
    cat_meta = CATEGORIES[cat]
    cat_color = cat_meta["color"]
    cat_label = html.escape(cat_meta["label"])

    src_name = html.escape(str(article.get("source_name") or ""))
    src_cnt = int(article.get("source_count") or 1)
    src_display = f"{src_name} 等{src_cnt}家" if src_cnt > 1 else src_name
    pub_time = html.escape(_format_cn_time(str(article.get("published_at") or "")))

    badges: List[str] = []
    if article.get("shock_level") == "high":
        badges.append('<span class="b-shock">◆高冲击</span>')
    sent = article.get("sentiment")
    if sent == "positive":
        badges.append('<span class="b-pos">偏多</span>')
    elif sent == "negative":
        badges.append('<span class="b-neg">偏空</span>')
    badges_html = "".join(badges)

    title = html.escape(str(article.get("title") or ""))
    summary = html.escape(str(article.get("summary") or ""))
    href = _article_link(article, site_url, issue_date)
    if href:
        title_inner = f'<a href="{html.escape(href)}" target="_blank" rel="noopener noreferrer">{title}</a>'
    else:
        title_inner = title

    ents_html = ""
    if show_entities:
        ents = [str(e).strip() for e in (article.get("entities") or []) if str(e).strip()][:3]
        if ents:
            ent_spans = "".join(f'<span class="ent-tag">#{html.escape(e)}</span>' for e in ents)
            ents_html = f'<div class="entry-ents">{ent_spans}</div>'

    return (
        f'<article class="entry">'
        f'<div class="entry-num">{num}</div>'
        f'<div class="entry-body">'
        f'<div class="entry-meta">'
        f'<span class="meta-l">'
        f'<span class="cat-dot" style="background:{cat_color}"></span>'
        f'<span class="cat-lbl">{cat_label}</span>'
        f'<span class="sep">·</span>'
        f'<span class="src-lbl">{src_display}</span>'
        f'<span class="sep">·</span>'
        f'<span class="tm-lbl">{pub_time}</span>'
        f"</span>"
        f'<span class="meta-r">{badges_html}</span>'
        f"</div>"
        f'<h2 class="entry-title">{title_inner}</h2>'
        f'<p class="entry-sum">{summary}</p>'
        f"{ents_html}"
        f"</div>"
        f"</article>"
    )


def render_onepage_pdf_html(
    articles: List[Dict[str, Any]],
    *,
    generated_at: datetime,
    fx: Optional[Dict[str, Any]] = None,
    site_url: str = "",
    issue_date: str = "",
) -> str:
    """生成严格单页 A4 极简早报 HTML（供 Headless Chrome 打印为 1 页 PDF）。"""
    dt_cn = generated_at.astimezone(TZ_CN)
    weekday_cn = _WEEKDAYS_CN[dt_cn.weekday()]
    date_long_cn = f"{dt_cn.year}年{dt_cn.month}月{dt_cn.day}日 {weekday_cn}"
    time_hm_cn = dt_cn.strftime("%H:%M")
    day_str = issue_date or dt_cn.strftime("%Y-%m-%d")
    norm_site = _normalize_site_url(site_url)
    items = list(articles or [])[:24]
    n = len(items)
    high_cnt = sum(1 for a in items if a.get("shock_level") == "high")

    # 5 维分类计数摘要（先统计，再决定汇率条展示几组核心货币，避免任何截断或悬空分隔符）
    cat_bits = []
    for c in CATEGORY_ORDER:
        cnt = sum(1 for a in items if a.get("category") == c)
        if cnt:
            meta = CATEGORIES[c]
            cat_bits.append(
                f'<span class="cat-stat"><span class="cat-dot" style="background:{meta["color"]}"></span>'
                f'{html.escape(meta["label"])} <strong>{cnt}</strong></span>'
            )
    cat_strip_html = "".join(cat_bits)

    # 汇率行情条：5 维度全满时展示核心 USD / CNY 两组，维度较少时展示 USD / CNY / EUR 三组
    max_fx = 2 if len(cat_bits) >= 4 else 3
    fx_parts: List[str] = []
    if fx and fx.get("items"):
        for r in fx["items"]:
            if not r.get("sell"):
                continue
            chg = r.get("chg_pct")
            chg_html = ""
            if chg is not None:
                cls = "up" if chg > 0 else ("down" if chg < 0 else "flat")
                chg_html = f'<span class="fx-chg {cls}">{chg:+.2f}%</span>'
            fx_parts.append(
                f'<span class="fx-item">'
                f'<span class="fx-code">{html.escape(str(r["code"]))}/VND</span>'
                f'<span class="fx-val">{r["sell"]:,.2f}</span>{chg_html}'
                f"</span>"
            )
            if len(fx_parts) >= max_fx:
                break
    if fx_parts:
        fx_html = '<span class="fx-brand">Vietcombank</span>' + '<span class="fx-dot">·</span>'.join(fx_parts)
    else:
        fx_html = '<span class="fx-brand">Vietcombank 汇率暂不可用</span>'

    # 根据条目数切换密度档位与单/双栏布局
    if n == 0:
        density_cls = "tier-empty"
        content_html = (
            '<div class="empty-box">'
            "<p>今日暂无符合筛选条件的新增越南政经事件。</p>"
            '<p class="empty-sub">系统按严格自然日模式运行（宁缺毋滥，不混入往日旧闻），可在网站查阅往期存档。</p>'
            "</div>"
        )
    elif n <= 8:
        density_cls = "tier-spacious"
        rows = "\n".join(
            _render_entry_html(a, i, site_url=norm_site, issue_date=day_str, show_entities=True)
            for i, a in enumerate(items, 1)
        )
        content_html = f'<div class="col-single" id="briefGrid">{rows}</div>'
    else:
        density_cls = "tier-medium" if n <= 16 else "tier-dense"
        mid = (n + 1) // 2
        left_rows = "\n".join(
            _render_entry_html(a, i, site_url=norm_site, issue_date=day_str, show_entities=False)
            for i, a in enumerate(items[:mid], 1)
        )
        right_rows = "\n".join(
            _render_entry_html(a, i, site_url=norm_site, issue_date=day_str, show_entities=False)
            for i, a in enumerate(items[mid:], mid + 1)
        )
        content_html = (
            '<div class="col-two" id="briefGrid">'
            f'<div class="col-pane col-left" id="colLeft">{left_rows}</div>'
            f'<div class="col-pane col-right" id="colRight">{right_rows}</div>'
            "</div>"
        )

    site_display = norm_site.replace("https://", "").replace("http://", "").rstrip("/")
    header_site_link = (
        f'<a class="site-pill" href="{html.escape(norm_site)}" target="_blank" rel="noopener noreferrer">在线版完整译文 ↗</a>'
        if norm_site
        else ""
    )
    footer_right_site = (
        f'<a class="foot-link" href="{html.escape(norm_site)}" target="_blank" rel="noopener noreferrer">{html.escape(site_display)}</a> · '
        if norm_site
        else ""
    )
    title_zh = html.escape(COUNTRY_CONFIG["title"])
    title_en = html.escape(COUNTRY_CONFIG["title_en"])
    footer_note = html.escape(COUNTRY_CONFIG.get("footer_note") or "仅供内部研究参考")

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <title>{title_zh} · {html.escape(day_str)} 极简早报</title>
  <style>
    @page {{
      size: A4 portrait;
      margin: 0;
    }}

    :root {{
      --fit: 1;
      --paper: #FBF8F3;
      --paper-warm: #F2ECE1;
      --ink: #121417;
      --ink-body: #323842;
      --ink-muted: #666F7D;
      --rule: #E2DACB;
      --rule-strong: #121417;
      --accent: #990F3D;
      --up: #0D6B4B;
      --down: #A61B29;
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

    a {{
      color: inherit;
      text-decoration: none;
    }}

    .sheet {{
      width: 210mm;
      height: 296.5mm;
      max-height: 296.5mm;
      padding: 8.5mm 10.5mm 7.5mm;
      display: flex;
      flex-direction: column;
      overflow: hidden;
      background: var(--paper);
      break-after: avoid;
      page-break-after: avoid;
    }}

    /* ---- 报头 ---- */
    .masthead {{
      flex: 0 0 auto;
      border-top: 2.2pt solid var(--rule-strong);
      border-bottom: 1pt solid var(--rule-strong);
      padding: 5.5pt 0 5pt;
      position: relative;
    }}

    .masthead::before {{
      content: "";
      position: absolute;
      top: 2pt;
      left: 0;
      right: 0;
      height: 0.6pt;
      background: var(--rule);
    }}

    .mh-row {{
      display: flex;
      align-items: flex-end;
      justify-content: space-between;
      gap: 10pt;
    }}

    .mh-eyebrow {{
      font-size: 6.5pt;
      font-weight: 700;
      letter-spacing: 0.16em;
      text-transform: uppercase;
      color: var(--accent);
      margin-bottom: 2pt;
    }}

    .mh-title {{
      margin: 0;
      font-family: var(--font-serif);
      font-size: 18pt;
      font-weight: 700;
      letter-spacing: 0.03em;
      line-height: 1.15;
      color: var(--ink);
    }}

    .mh-right {{
      text-align: right;
      display: flex;
      flex-direction: column;
      align-items: flex-end;
      gap: 2.5pt;
      flex-shrink: 0;
    }}

    .mh-date {{
      font-size: 8.2pt;
      font-weight: 600;
      color: var(--ink);
      font-variant-numeric: tabular-nums;
    }}

    .mh-sub {{
      font-size: 7pt;
      color: var(--ink-muted);
      display: inline-flex;
      align-items: center;
      gap: 6pt;
      font-variant-numeric: tabular-nums;
    }}

    .mh-sub strong {{ color: var(--ink); }}
    .mh-sub .hl {{ color: var(--accent); }}

    .site-pill {{
      border: 0.7pt solid var(--accent);
      color: var(--accent);
      padding: 1pt 5pt;
      border-radius: 3pt;
      font-size: 6.5pt;
      font-weight: 600;
    }}

    /* ---- 汇率与维度条 ---- */
    .ribbon {{
      flex: 0 0 auto;
      margin-top: 4.5pt;
      margin-bottom: 5.5pt;
      padding: 3.5pt 7pt;
      background: var(--paper-warm);
      border: 0.6pt solid var(--rule);
      border-radius: 3pt;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8pt;
      font-size: 6.8pt;
      font-variant-numeric: tabular-nums;
    }}

    .fx-strip {{
      display: flex;
      align-items: center;
      gap: 5pt;
      flex-wrap: nowrap;
      white-space: nowrap;
      overflow: hidden;
    }}

    .fx-brand {{
      font-weight: 700;
      letter-spacing: 0.05em;
      text-transform: uppercase;
      color: var(--accent);
      font-size: 6.4pt;
    }}

    .fx-dot {{ color: #C2B8A6; }}
    .fx-item {{ display: inline-flex; align-items: baseline; gap: 2.5pt; }}
    .fx-code {{ color: var(--ink-muted); font-weight: 600; }}
    .fx-val {{ color: var(--ink); font-weight: 700; }}
    .fx-chg {{ font-size: 6.2pt; font-weight: 600; }}
    .fx-chg.up {{ color: var(--down); }}
    .fx-chg.down {{ color: var(--up); }}
    .fx-chg.flat {{ color: var(--ink-muted); }}

    .cat-strip {{
      display: flex;
      align-items: center;
      gap: 6pt;
      white-space: nowrap;
      flex-shrink: 0;
      color: var(--ink-muted);
      font-size: 6.5pt;
    }}

    .cat-stat {{ display: inline-flex; align-items: center; gap: 2.5pt; }}
    .cat-stat strong {{ color: var(--ink); font-weight: 700; }}

    /* ---- 正文容器（占满中间可用高度，严格不溢出） ---- */
    .content-wrap {{
      flex: 1 1 auto;
      min-height: 0;
      overflow: hidden;
      display: flex;
      flex-direction: column;
    }}

    .col-single {{
      display: flex;
      flex-direction: column;
    }}

    .col-two {{
      display: grid;
      grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
      column-gap: 0;
      align-items: start;
    }}

    .col-pane {{
      display: flex;
      flex-direction: column;
      min-width: 0;
    }}

    .col-left {{
      padding-right: 4.5mm;
      border-right: 0.6pt solid var(--rule);
    }}

    .col-right {{
      padding-left: 4.5mm;
    }}

    /* ---- 单条极简早报条目 ---- */
    .entry {{
      display: grid;
      grid-template-columns: calc(var(--num-w) * var(--fit)) minmax(0, 1fr);
      gap: calc(var(--col-gap) * var(--fit));
      padding: calc(var(--pad-y) * var(--fit)) 0;
      border-bottom: 0.55pt solid var(--rule);
      align-items: start;
    }}

    .entry:first-child {{ padding-top: 1pt; }}
    .entry:last-child {{ border-bottom: none; padding-bottom: 1pt; }}

    .entry-num {{
      font-family: var(--font-serif);
      font-size: calc(var(--fs-num) * var(--fit));
      font-weight: 700;
      color: var(--accent);
      line-height: 1.2;
      font-variant-numeric: tabular-nums;
      padding-top: 0.5pt;
    }}

    .entry-body {{ min-width: 0; }}

    .entry-meta {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 4pt;
      font-size: calc(var(--fs-meta) * var(--fit));
      line-height: 1.25;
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
      gap: 4pt;
      flex-shrink: 0;
      font-weight: 600;
    }}

    .cat-dot {{
      width: 4pt;
      height: 4pt;
      border-radius: 50%;
      display: inline-block;
      flex-shrink: 0;
    }}

    .cat-lbl {{ font-weight: 650; color: var(--ink-body); }}
    .sep {{ color: #BDB4A5; }}
    .tm-lbl {{ font-variant-numeric: tabular-nums; }}
    .b-shock {{ color: var(--accent); font-weight: 700; }}
    .b-pos {{ color: var(--up); }}
    .b-neg {{ color: var(--down); }}

    .entry-title {{
      margin: 0 0 calc(var(--mb-title) * var(--fit));
      font-size: calc(var(--fs-title) * var(--fit));
      font-weight: 700;
      line-height: var(--lh-title);
      color: var(--ink);
    }}

    .entry-sum {{
      margin: 0;
      font-size: calc(var(--fs-sum) * var(--fit));
      line-height: var(--lh-sum);
      color: var(--ink-body);
    }}

    .entry-ents {{
      margin-top: calc(3pt * var(--fit));
      display: flex;
      flex-wrap: wrap;
      gap: 5pt;
      font-size: calc(7pt * var(--fit));
      color: var(--ink-muted);
    }}

    /* ---- 密度档位：按当日条数自动匹配最佳纸面呼吸感 ---- */
    .tier-spacious {{
      --num-w: 24pt;
      --col-gap: 8pt;
      --pad-y: 10.5pt;
      --fs-num: 14pt;
      --fs-meta: 8pt;
      --mb-meta: 3pt;
      --fs-title: 11.5pt;
      --lh-title: 1.38;
      --mb-title: 4pt;
      --fs-sum: 9.4pt;
      --lh-sum: 1.58;
    }}

    .tier-medium {{
      --num-w: 16pt;
      --col-gap: 4.5pt;
      --pad-y: 5.5pt;
      --fs-num: 10pt;
      --fs-meta: 6.7pt;
      --mb-meta: 1.5pt;
      --fs-title: 8.8pt;
      --lh-title: 1.32;
      --mb-title: 2pt;
      --fs-sum: 7.6pt;
      --lh-sum: 1.42;
    }}

    .tier-dense {{
      --num-w: 14pt;
      --col-gap: 3.5pt;
      --pad-y: 3.3pt;
      --fs-num: 8.6pt;
      --fs-meta: 6.1pt;
      --mb-meta: 1pt;
      --fs-title: 7.9pt;
      --lh-title: 1.26;
      --mb-title: 1.4pt;
      --fs-sum: 6.8pt;
      --lh-sum: 1.34;
    }}

    .tight-clamp .entry-title {{
      display: -webkit-box;
      -webkit-line-clamp: 2;
      -webkit-box-orient: vertical;
      overflow: hidden;
    }}

    .tight-clamp .entry-sum {{
      display: -webkit-box;
      -webkit-line-clamp: 2;
      -webkit-box-orient: vertical;
      overflow: hidden;
    }}

    .empty-box {{
      margin: auto 0;
      padding: 26pt 18pt;
      border: 0.8pt dashed var(--rule);
      border-radius: 5pt;
      background: #FFFFFF;
      text-align: center;
      font-size: 10.5pt;
      color: var(--ink-body);
    }}

    .empty-sub {{
      margin: 6pt 0 0;
      font-size: 8.2pt;
      color: var(--ink-muted);
    }}

    /* ---- 页脚 ---- */
    .foot {{
      flex: 0 0 auto;
      margin-top: 4.5pt;
      padding-top: 4pt;
      border-top: 1.2pt solid var(--rule-strong);
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 10pt;
      font-size: 6.4pt;
      color: var(--ink-muted);
      font-variant-numeric: tabular-nums;
      white-space: nowrap;
    }}

    .foot-left {{
      overflow: hidden;
      text-overflow: ellipsis;
    }}

    .foot-right {{
      flex-shrink: 0;
    }}

    .foot-link {{
      color: var(--accent);
      font-weight: 600;
    }}
  </style>
</head>
<body>
  <div class="sheet {density_cls}" id="sheetRoot">
    <header class="masthead">
      <div class="mh-row">
        <div>
          <div class="mh-eyebrow">{title_en} · EXECUTIVE DAILY BRIEF</div>
          <h1 class="mh-title">{title_zh}</h1>
        </div>
        <div class="mh-right">
          <div class="mh-date">{date_long_cn} · 更新于 {time_hm_cn} (UTC+8)</div>
          <div class="mh-sub">
            <span>今日精选 <strong>{n}</strong> 条</span>
            <span>·</span>
            <span><span class="hl">◆</span> 高冲击 <strong class="hl">{high_cnt}</strong> 条</span>
            {header_site_link}
          </div>
        </div>
      </div>
    </header>

    <div class="ribbon">
      <div class="fx-strip">{fx_html}</div>
      <div class="cat-strip">{cat_strip_html}</div>
    </div>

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
        var panes = grid.querySelectorAll(".col-pane");
        for (var i = 0; i < panes.length; i++) {{
          if (panes[i].scrollHeight > avail + 1) return true;
        }}
        return false;
      }}

      var scale = 1.0;
      while (scale > 0.62 && isOverflowing()) {{
        scale = Math.round((scale - 0.025) * 1000) / 1000;
        root.style.setProperty("--fit", String(scale));
      }}
      if (isOverflowing() && sheet) {{
        sheet.classList.add("tight-clamp");
        while (scale > 0.56 && isOverflowing()) {{
          scale = Math.round((scale - 0.025) * 1000) / 1000;
          root.style.setProperty("--fit", String(scale));
        }}
      }}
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
