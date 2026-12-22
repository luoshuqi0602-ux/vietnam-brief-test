"""Shared typography, responsive country navigation and regional daily front page."""
from html import escape
from pathlib import PurePosixPath

STYLE = """
:root:not([data-theme="dark"]){
 --bg:#faf9f5;--surface:#fff;--surface-warm:#f1eee6;--surface-subtle:#f4f3ef;
 --ink:#132938;--ink-body:#354856;--ink-muted:#5b6a73;--rule:#d7dbd8;
 --rule-strong:#172f40;--accent:#a02b2f;--accent-soft:#faece8
}
body{font-variant-numeric:tabular-nums}
.country-sidebar,.country-sidebar .sb-nav{
 --ink:#f9f8f1;--ink-body:#e6edf0;--ink-muted:#aec3d1;--surface:#233f52;
 --surface-warm:#2a4658;--rule:#345061;--rule-strong:#ffcf90;--accent:#ffd090;
 --accent-soft:#27475e
}
.site-shell .country-sidebar{background:#102939;color:#f8fbfb;padding:20px 13px}
.sb-head{padding:3px 9px 18px}.sb-head .sb-brand{font-size:20px;letter-spacing:.07em;color:var(--ink)}
.sb-head .sb-eyebrow{font-size:10px;letter-spacing:.19em;margin-bottom:6px}
.country-sidebar .sb-item{color:#e3ecf1;border-radius:3px;min-height:39px}
.country-sidebar .sb-item.active{background:#254557;color:#fff;border-color:transparent;border-left:3px solid #ffbf77}
.country-sidebar .sb-item:hover,.country-sidebar .sb-foot-link:hover{background:#29495c;color:white}
.country-sidebar .sb-group-label{color:#a4bccb;font-size:11px;letter-spacing:.045em}
.country-sidebar .sb-cnt{background:transparent;color:#d9e7ee;font-size:12px}
.country-sidebar .sb-code{color:#a4bdce}.country-sidebar .sb-foot-link{background:transparent;color:#dae6ed;border-color:transparent}
.country-sidebar .sb-foot-link{padding:6px}
.site-main .masthead-title-block{display:flex;align-items:baseline;gap:17px;flex-wrap:wrap;text-align:left;padding:18px 0 15px;border-top:2px solid var(--ink)}
.site-main .masthead-title-block:before{display:none}
.site-main .brand-title{order:-1;letter-spacing:.035em;font-size:clamp(24px,2.3vw,34px);line-height:1.25}
.site-main .brand-eyebrow{margin:0;font-size:11px;letter-spacing:.17em}
.site-main .brand-sub{display:none}
.site-main .util-btn{border-radius:4px;box-shadow:none}
.site-main .util-btn-accent{color:white;background:#9d3033;border-color:#9d3033}
.site-main .util-btn-accent:hover{color:white;background:#78232b}
.site-main .lead-card,.site-main .story-card,.site-main .brief-panel,.site-main .ev-card{border-radius:4px;box-shadow:none}
.site-main .brief-panel{background:var(--surface);border-top:3px solid var(--accent)}
.site-main .lead-title{font-size:clamp(22px,2vw,31px);line-height:1.45}
.site-main .lead-summary,.site-main .story-summary{line-height:1.85}
.jump{display:flex;gap:20px;margin-left:auto;font-size:14px;align-items:center;flex-wrap:wrap}
.jump a{color:var(--ink);text-decoration:none;font-weight:600}
.jump a:hover,.jump a:focus-visible{color:var(--accent)}
#regions,#stories{scroll-margin-top:15px}
.regional-front{display:grid;grid-template-columns:minmax(0,1.26fr) minmax(0,1fr);gap:30px;margin-bottom:32px}
.regional-front button{color:var(--ink);width:100%;border:0;background:none;padding:0;text-align:left;cursor:pointer;font-family:inherit}
.regional-front button:hover strong,.regional-front button:focus-visible strong{color:var(--accent);text-decoration:underline;text-underline-offset:4px}
.front-photo{width:100%;aspect-ratio:2.12;object-fit:cover;display:block;background:var(--surface-warm);border-radius:3px;margin-bottom:15px}
.front-meta{display:flex;gap:9px;align-items:center;font-size:12px;line-height:1.6;color:var(--ink-muted);flex-wrap:wrap}
.front-meta b{color:var(--accent);font-weight:700}
.front-title{font-family:var(--font-serif);display:block;font-size:clamp(23px,2.05vw,32px);line-height:1.4;margin:8px 0}
.front-summary{font-size:15px;line-height:1.8;color:var(--ink-body)}
.front-list{border-left:1px solid var(--rule);padding-left:27px;display:flex;flex-direction:column}
.front-list h2{display:flex;align-items:center;gap:12px;font-size:19px;font-family:var(--font-serif);margin:0;padding:0 0 10px;border-bottom:2px solid var(--ink)}
.front-list h2 small{font:700 10px var(--font-sans);color:var(--accent);letter-spacing:.16em}
.front-list button{flex:1;display:grid;grid-template-columns:32px 1fr;align-content:center;gap:3px;padding:13px 0;border-bottom:1px solid var(--rule)}
.front-list i{grid-row:span 2;color:var(--accent);font:italic 22px Georgia,serif}
.front-list strong{font-size:17px;line-height:1.5;font-family:var(--font-serif)}
.site-main .matrix-grid{gap:0 24px;border-bottom:1px solid var(--rule)}
.site-main .mc-card{background:transparent;border:0;border-bottom:1px solid var(--rule);border-radius:0;padding:16px 0;gap:9px}
.site-main .mc-card:hover{transform:none;background:var(--surface)}
.site-main .mc-headline{font-size:15px;line-height:1.65}.site-main .mc-foot{padding:0;border:0}
.site-main .mc-stats{flex-wrap:wrap;gap:6px}.mc-status{color:var(--ink-muted);margin-left:auto}
.mc-status.warn{color:var(--accent);font-weight:600}
.site-main .ev-title{line-height:1.5}.site-main .ev-meta-l{flex-wrap:wrap}
.site-main .filter-bar{position:static}
.site-main .sec-head{align-items:baseline;flex-wrap:wrap}
.site-main .sec-head h2{font-size:22px}
@media(max-width:1120px){.regional-front{gap:18px}.front-list{padding-left:18px}.site-main .matrix-grid{grid-template-columns:repeat(2,minmax(0,1fr))}.front-meta{gap:6px}.front-list strong{font-size:16px}}
@media(max-width:760px){
 .regional-front,.site-main .matrix-grid{grid-template-columns:minmax(0,1fr)}
 .front-list{border-left:0;padding:0}.front-list h2{padding-top:7px}
 .site-main .masthead,.site-main .container{padding-left:16px;padding-right:16px}
 .site-main .masthead-title-block{gap:10px;padding:14px 0}
 .site-main .masthead-title-block .brand-eyebrow,.site-main .sec-kicker{display:none}
 .site-main .util-actions{flex-wrap:nowrap;overflow:auto;max-width:100%;padding:1px 0 4px}
 .site-main .util-btn{flex-shrink:0;min-height:34px}
 .site-main .masthead-util{gap:8px;min-width:0;padding-bottom:6px}
 .site-main .market-ribbon-inner{padding:8px 16px}
 .jump{margin:0;width:100%;gap:18px;font-size:13px}
 .site-main .section-nav{padding-left:16px;padding-right:16px}
 .site-main .front-title{font-size:23px}
 .site-main .sec-head h2{font-size:19px}
}
"""

def front_page(articles):
    if not articles:
        return ""
    def metadata(a):
        return (f'<span class="front-meta"><b>{escape(a["country_zh"])}</b>'
                f'<span>{escape(a["source_name"])}</span><span>{escape(a["published_display"])}</span></span>')
    lead = next((a for a in articles[:8] if a.get("photo")), articles[0])
    used = {lead["country_code"]}
    rows = []
    for art in articles:
        if art["country_code"] in used:
            continue
        used.add(art["country_code"])
        rows.append(f'<button type="button" data-uid="{escape(art["uid"])}"><i>{len(rows)+1:02}</i>'
                    f'{metadata(art)}<strong>{escape(art["title"])}</strong></button>')
        if len(rows) == 4:
            break
    image = (f'<img class="front-photo" src="{escape(lead["photo"])}" alt="" onerror="this.hidden=true;this.style.display=\'none\'">'
             if lead.get("photo") else "")
    return (f'<section class="regional-front" aria-label="今日要闻"><div><button type="button" data-uid="{escape(lead["uid"])}">'
            f'{image}{metadata(lead)}<strong class="front-title">{escape(lead["title"])}</strong>'
            f'<span class="front-summary">{escape(lead["summary"])}</span></button></div>'
            f'<div class="front-list"><h2>跨国速览 <small>REGIONAL BRIEF</small></h2>{"".join(rows)}</div></section>')

def photo_href(article, folder):
    path = PurePosixPath(article.get("local_image") or "")
    if len(path.parts) != 2 or path.parts[0] != "images" or path.suffix.lower() not in (".png",".jpg",".webp",".jpeg"):
        return ""
    return str(PurePosixPath("..") / folder / path)

STYLE += """
.site-main .util-actions{min-width:0}
.site-main .masthead .edition-date{white-space:nowrap}
.site-main .source-note{border-bottom:1px solid var(--rule);margin:0 0 18px;padding-bottom:12px;font-size:13px;color:var(--ink-body)}
.source-note summary{cursor:pointer;color:var(--accent);font-weight:600}
.source-note p{margin:8px 0;line-height:1.7}
.more-actions{display:none!important}
@media(max-width:1080px){.country-sidebar:not(.open){box-shadow:none}}
@media(max-width:760px){
 .site-main .util-actions{display:flex;flex-wrap:wrap;overflow:visible;gap:6px}
 .site-main .util-btn{padding:6px 9px}
 .site-main .util-actions:not(.expanded)>.util-btn:nth-child(n+3):not(.more-actions){display:none}
 .site-main .util-actions .more-actions{display:inline-flex!important;order:0}
 .site-main .util-actions>.util-btn:nth-child(n+3):not(.more-actions){order:1}
 .site-main .edition-date{font-size:12px;gap:5px}
 .site-main .filter-bar .dim-row,.site-main .filter-bar .ctrl-right{flex-wrap:wrap}
}
@media(max-width:369px){
 .site-main .util-actions:not(.expanded)>.util-btn:nth-child(2){display:none}
}
"""

MORE = """<button class="util-btn more-actions" type="button" aria-expanded="false"
 onclick="let expanded=this.parentNode.classList.toggle('expanded'); this.setAttribute('aria-expanded',expanded); this.textContent=expanded?'收起 −':'更多 ＋'">更多 ＋</button>"""

def source_note(report):
    notes = []
    for row in report:
        if row.get("error"):
            notes.append(f'{row["name"]} · 未获取到数据')
        elif row.get("used_fallback"):
            notes.append(f'{row["name"]} → {row["actual_source"]} · 当日初筛 {row.get("today_count",0)} 条')
    if not notes:
        return ""
    return ('<details class="source-note"><summary>采集说明 · ' + str(len(notes)) +
            ' 路信源有变动</summary>' + ''.join(f'<p>{escape(note)}</p>' for note in notes) + '</details>')
