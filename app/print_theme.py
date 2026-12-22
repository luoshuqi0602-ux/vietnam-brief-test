"""Press layout for the daily PDF. Generalised silhouettes adapted from Natural Earth
1:50m and 1:10m Admin 0 countries (public domain), https://www.naturalearthdata.com/ .
"""
import json
from pathlib import Path

SHAPES = json.loads(Path(__file__).with_name("atlas.json").read_text(encoding="utf8"))

def plate(code):
    curves = ''.join(f'<path d="M0 90 C95 {14+i*3} 148 {126-i*4} 238 {51-i*1.75} S340 {24+i*2} 404 14"/>' for i in range(26))
    return f'''<svg class="plate" viewBox="0 0 404 96" aria-hidden="true">
    <g fill="none" stroke="#285267" stroke-width=".40">{curves}</g>
    <g transform="translate(113 3)">
    <circle cx="90" cy="45" r="39" fill="none" stroke="#51727d" stroke-width=".6" stroke-dasharray="1 3"/>
    <circle cx="90" cy="45" r="52" fill="none" stroke="#40616c" stroke-width=".4"/>
    <path d="{SHAPES.get(code,'')}" fill="#d9b77a" stroke="#f8deae" stroke-width=".36" stroke-linejoin="round"/>
    </g></svg>'''

CSS = """
@page {size:A4 portrait;margin:0}
*{box-sizing:border-box;-webkit-print-color-adjust:exact;print-color-adjust:exact}
:root{--navy:#0c293c;--teal:#006863;--ink:#102c40;--text:#334858;--muted:#586d7b;--rule:#d6dfdd;
--serif:'Songti SC','STSong','Noto Serif CJK SC','Noto Sans CJK SC',serif;
--sans:Arial,'PingFang SC','Noto Sans CJK SC',sans-serif}
body{width:210mm;margin:0;font-family:var(--sans);background:white;color:var(--ink);font-variant-numeric:tabular-nums}
h1,h2,h3,p{margin:0}a{color:inherit;text-decoration:none}
.sheet{width:210mm;height:296.4mm;background:#fff;break-after:page;display:flex;flex-direction:column;--size:9pt;--gap:3pt;padding:0 23pt 13pt}
.sheet:last-child,.sheet:last-of-type{break-after:auto}
.ib-banner{position:relative;display:flex;align-items:center;justify-content:space-between;flex:none;background:var(--navy);color:white;
margin:0 -23pt;height:90pt;padding:0 23pt;overflow:hidden;border-bottom:2.2pt solid #c5a063}
.plate{position:absolute;left:25%;top:0;height:100%;width:56%;pointer-events:none}
.bn-left,.bn-right{position:relative}
.bn-kicker{font-weight:600;font-size:8.5pt;color:#f1d09b;letter-spacing:.14em;display:flex;align-items:center;gap:6pt}
.bn-kicker svg{width:14pt;height:12pt}.bn-kicker small{font:600 6.7pt Arial;letter-spacing:.15em}
.bn-title{font-size:26pt;line-height:1.18;font-family:var(--serif);letter-spacing:.085em;margin-top:6pt}
.bn-title small{margin-left:8pt;font:400 11pt Georgia,'Times New Roman',serif;letter-spacing:.13em;color:#f4e8d3}
.bn-right{text-align:right}.issue{font:normal 17pt Georgia,serif;letter-spacing:.04em}
.subdate{margin-top:6pt;font-size:7.7pt;color:#d6e4ea}.index{font-size:7pt;color:#f1d09b;margin-top:6pt;letter-spacing:.08em}
.kpi-grid{display:grid;grid-template-columns:repeat(3,1fr) 1.15fr;padding:10pt 0 9pt;flex:none;border-bottom:.75pt solid #7f989b}
.kpi-card{padding:0 10pt;min-width:0;border-left:.55pt solid #c8d4d3}
.kpi-card:first-child{padding-left:0;border:0}.kpi-card:last-child{padding-right:0}
.kpi-top,.kpi-val-row,.pulse-sent{display:flex;align-items:baseline;justify-content:space-between;gap:3pt}
.kpi-top{font:600 7.3pt var(--sans);letter-spacing:.03em;white-space:nowrap;color:var(--muted)}
.kpi-sub{font:400 6.6pt var(--sans);letter-spacing:0}
.kpi-val-row,.pulse-sent{margin-top:3pt;height:14pt}
.kpi-val{font:600 12.1pt Arial;letter-spacing:-.02em}.kpi-chg,.kpi-note{font-size:7.3pt}.up,.ps-pos{color:#006b60}.down,.ps-neg,.hl{color:#a13e27}
.pulse-sent{font-size:7.7pt;line-height:14pt}.ps-sep{color:#b9c7cb}.dim-bar{display:none}
.content-wrap{flex:1;min-height:0;padding:0;margin:9pt 0}
.ib-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:21pt;align-items:start;position:relative}
.ib-grid:before{position:absolute;content:'';left:50%;top:0;bottom:0;border-left:.55pt solid var(--rule)}
.col-main,.ib-sidebar{min-width:0;font-size:var(--size)}
.cat-group+.cat-group{margin-top:.67em}
.sec-ribbon{display:flex;align-items:center;gap:7pt;height:1.96em;color:var(--teal);border-bottom:1pt solid #32766e}
.sec-ribbon:before{content:'';height:.83em;width:2.3pt;background:#c49350}
.sec-l{display:flex;align-items:baseline;gap:6pt;flex:1}
.sec-zh{font:bold 1.15em var(--sans);letter-spacing:.1em}
.sec-en{font:600 .72em Arial;letter-spacing:.105em;color:#54767a}
.sec-cnt{font:italic 1em Georgia,serif;color:#587579}
.entry{display:flex;gap:.58em;align-items:flex-start;padding:var(--gap) 0}
.entry+.entry{border-top:.5pt solid var(--rule)}
.entry-body{min-width:0;flex:1}
.entry-num{font:italic 1.14em/1.28 Georgia,'Times New Roman',serif;color:#9d6b32;min-width:1.18em}
.entry-title{font:700 1.11em/1.34 var(--sans);color:var(--ink);overflow-wrap:anywhere;letter-spacing:.005em}
.entry-sum{font:400 1em/1.4 var(--sans);color:var(--text);margin-top:.15em;overflow-wrap:anywhere;text-align:justify}
.entry-meta{display:flex;align-items:baseline;justify-content:space-between;gap:4pt;color:var(--muted);font-size:.8em;line-height:1.27;margin-top:.22em}
.meta-l,.meta-r{display:flex;gap:.58em;align-items:baseline}.meta-l{min-width:0;overflow-wrap:anywhere}
.meta-r,.tm-lbl,.ctry-pill{flex:none;color:#516574}.ctry-pill{font-weight:700;color:var(--teal)}
.b-shock{color:#a3432a;font-weight:bold}.b-pos,.b-neg{color:#667983}
.entry-ents{font-size:.81em;color:var(--teal);margin-top:.26em}.ent-tag{margin-right:.9em}
.single .ib-grid{display:block}.single .ib-grid:before,.single .ib-sidebar{display:none}
.single .entry-body{display:grid;grid-template-columns:1fr 112pt;column-gap:12pt}
.single .entry-title,.single .entry-sum,.single .entry-ents{grid-column:1}
.single .entry-meta{grid-column:2;grid-row:1/4;display:block;text-align:right;margin:0}
.single .src-lbl{width:100%;line-height:1.4}.single .sep{display:none}.single .meta-l,.single .meta-r{justify-content:flex-end;flex-wrap:wrap;gap:2pt 4pt}.single .meta-r{margin-top:1pt}.single .meta-l{row-gap:1pt}
.single .entry-num{font-size:1.4em;line-height:1.1}
.cov-card{margin-top:16pt;display:grid;grid-template-columns:repeat(7,1fr);gap:8pt;background:#f1f5f3;padding:12pt 14pt}
.cov-head{grid-column:1/-1;display:flex;justify-content:space-between;align-items:center;font-size:9pt;color:var(--teal);font-weight:bold}
.cov-en{font:600 7pt Arial;letter-spacing:.14em}
.cov-row{display:grid;grid-template-columns:1fr auto;align-items:center;gap:5pt;font-size:8pt}
.cov-track{grid-column:1/-1;grid-row:2;height:3pt;background:#d8e1df}.cov-fill{display:block;height:100%;background:var(--teal)!important}
.cov-num{font:bold 10pt Arial}
.foot{flex:none;display:flex;justify-content:space-between;align-items:center;gap:7pt;border-top:1.1pt solid var(--navy);padding-top:6pt;font-size:7.2pt;color:var(--muted)}
.foot strong{color:var(--navy)}.foot a{color:var(--teal);font-weight:600}.folio{font:600 8pt var(--sans)}
.empty-box{border-top:1pt solid var(--teal);padding:22pt 0}.empty-box p{font-size:15pt;margin:14pt 0}.empty-box .empty-sub{font-size:10pt;color:var(--muted)}
.empty-kicker{font-size:8pt;color:var(--teal);letter-spacing:.12em}
"""

FIT = """
function compose(){
 for(const page of document.querySelectorAll('.sheet')){
  const wrap=page.querySelector('.content-wrap'), grid=page.querySelector('.ib-grid');
  if(!grid)continue;
  const cols=Array.from(grid.children).filter(c=>c.offsetWidth);
  const limit=wrap.clientHeight-4, count=page.querySelectorAll('.entry').length;
  const max=count<=6?14:count<=9?12.6:count<=13?11.6:11;
  function choose(key,el,low,high,check){
   for(let step=0;step<10;step++){
    const mid=(high+low)/2;
    el.style.setProperty(key,mid+'pt');
    if(check())low=mid;else high=mid;
   }
   el.style.setProperty(key,low+'pt');return low;
  }
  cols.forEach(c=>c.style.removeProperty('--gap'));
  page.style.setProperty('--gap',count<14?'4pt':'2.15pt');
  const size=choose('--size',page,4,max,()=>grid.scrollHeight<=limit);
  for(const col of cols)choose('--gap',col,0,Math.min(17,size*.94),()=>col.scrollHeight<=limit);
  page.dataset.font=size.toFixed(2);
  if(grid.scrollHeight>limit+3) page.dataset.overflow='true';
 }
}
compose();
document.fonts.ready.then(compose);
"""
