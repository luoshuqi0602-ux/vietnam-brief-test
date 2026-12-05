"""全局配置：支持东盟 11 国多国注册表与单国配置切换，定义 5 维实证分类与关键词规则。

- 越南配置保持在 config/settings.json（100% 向后兼容）；
- 其余 10 个东盟国家配置位于 config/countries/<code>.json；
- 通过 activate_country(code) 或环境变量 BRIEF_COUNTRY 在运行期切换当前国家上下文。
"""

from __future__ import annotations

import json
import os
import posixpath
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote, urlencode

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SETTINGS_PATH = Path(os.environ.get("BRIEF_SETTINGS", PROJECT_ROOT / "config" / "settings.json"))

# 东盟全部 11 国注册表（含 2025 年 10 月正式入盟的东帝汶）
ASEAN_COUNTRIES: List[Dict[str, Any]] = [
    {
        "code": "vn",
        "flag": "🇻🇳",
        "name_zh": "越南",
        "name_en": "Vietnam",
        "group": "core",
        "currency": "VND",
        "fx_quote_mode": "per_base",
        "output_subdir": "",
        "db_rel": "data/news.db",
        "settings_rel": "config/settings.json",
    },
    {
        "code": "id",
        "flag": "🇮🇩",
        "name_zh": "印尼",
        "name_en": "Indonesia",
        "group": "core",
        "currency": "IDR",
        "fx_quote_mode": "per_base",
        "output_subdir": "countries/id",
        "db_rel": "data/countries/id.db",
        "settings_rel": "config/countries/id.json",
    },
    {
        "code": "th",
        "flag": "🇹🇭",
        "name_zh": "泰国",
        "name_en": "Thailand",
        "group": "core",
        "currency": "THB",
        "fx_quote_mode": "per_base",
        "output_subdir": "countries/th",
        "db_rel": "data/countries/th.db",
        "settings_rel": "config/countries/th.json",
    },
    {
        "code": "my",
        "flag": "🇲🇾",
        "name_zh": "马来西亚",
        "name_en": "Malaysia",
        "group": "core",
        "currency": "MYR",
        "fx_quote_mode": "per_base",
        "output_subdir": "countries/my",
        "db_rel": "data/countries/my.db",
        "settings_rel": "config/countries/my.json",
    },
    {
        "code": "sg",
        "flag": "🇸🇬",
        "name_zh": "新加坡",
        "name_en": "Singapore",
        "group": "core",
        "currency": "SGD",
        "fx_quote_mode": "per_base",
        "output_subdir": "countries/sg",
        "db_rel": "data/countries/sg.db",
        "settings_rel": "config/countries/sg.json",
    },
    {
        "code": "ph",
        "flag": "🇵🇭",
        "name_zh": "菲律宾",
        "name_en": "Philippines",
        "group": "core",
        "currency": "PHP",
        "fx_quote_mode": "per_base",
        "output_subdir": "countries/ph",
        "db_rel": "data/countries/ph.db",
        "settings_rel": "config/countries/ph.json",
    },
    {
        "code": "kh",
        "flag": "🇰🇭",
        "name_zh": "柬埔寨",
        "name_en": "Cambodia",
        "group": "emerging",
        "currency": "KHR",
        "fx_quote_mode": "per_base",
        "output_subdir": "countries/kh",
        "db_rel": "data/countries/kh.db",
        "settings_rel": "config/countries/kh.json",
    },
    {
        "code": "la",
        "flag": "🇱🇦",
        "name_zh": "老挝",
        "name_en": "Laos",
        "group": "emerging",
        "currency": "LAK",
        "fx_quote_mode": "per_base",
        "output_subdir": "countries/la",
        "db_rel": "data/countries/la.db",
        "settings_rel": "config/countries/la.json",
    },
    {
        "code": "mm",
        "flag": "🇲🇲",
        "name_zh": "缅甸",
        "name_en": "Myanmar",
        "group": "emerging",
        "currency": "MMK",
        "fx_quote_mode": "per_base",
        "output_subdir": "countries/mm",
        "db_rel": "data/countries/mm.db",
        "settings_rel": "config/countries/mm.json",
    },
    {
        "code": "bn",
        "flag": "🇧🇳",
        "name_zh": "文莱",
        "name_en": "Brunei",
        "group": "emerging",
        "currency": "BND",
        "fx_quote_mode": "per_base",
        "output_subdir": "countries/bn",
        "db_rel": "data/countries/bn.db",
        "settings_rel": "config/countries/bn.json",
    },
    {
        "code": "tl",
        "flag": "🇹🇱",
        "name_zh": "东帝汶",
        "name_en": "Timor-Leste",
        "group": "emerging",
        "currency": "USD",
        "fx_quote_mode": "usd_official",
        "output_subdir": "countries/tl",
        "db_rel": "data/countries/tl.db",
        "settings_rel": "config/countries/tl.json",
    },
]

ASEAN_COUNTRY_MAP: Dict[str, Dict[str, Any]] = {c["code"]: c for c in ASEAN_COUNTRIES}
ASEAN_COUNTRY_CODES: List[str] = [c["code"] for c in ASEAN_COUNTRIES]


def rel_site_href(from_dir: str, target_dir: str, filename: str = "index.html") -> str:
    """计算站点内任意两个子目录页面之间的相对路径（兼容 GitHub Pages 子路径与本地 file://）。"""
    src = from_dir.strip("/")
    dst = posixpath.join(target_dir.strip("/"), filename) if target_dir.strip("/") else filename
    if not src:
        return dst
    return posixpath.relpath(dst, start=src)


def root_prefix_for(subdir: str) -> str:
    """从指定输出子目录回到站点根 output/ 的相对前缀（如 '' / '../' / '../../'）。"""
    clean = subdir.strip("/")
    if not clean:
        return ""
    depth = len([p for p in clean.split("/") if p])
    return "../" * depth


def get_country_paths(country_code: str, base_dir: Path = PROJECT_ROOT) -> Dict[str, Path]:
    code = (country_code or "vn").strip().lower()
    if code not in ASEAN_COUNTRY_MAP:
        raise SystemExit(f"[配置错误] 不支持的东盟国家代码: {country_code!r}（可选：{', '.join(ASEAN_COUNTRY_CODES)}）")
    meta = ASEAN_COUNTRY_MAP[code]
    settings_file = base_dir / meta["settings_rel"]
    if code == "vn" and os.environ.get("BRIEF_SETTINGS"):
        settings_file = Path(os.environ["BRIEF_SETTINGS"])
    out_dir = base_dir / "output" / meta["output_subdir"] if meta["output_subdir"] else base_dir / "output"
    return {
        "settings": settings_file,
        "db": base_dir / meta["db_rel"],
        "output": out_dir,
    }


@dataclass(frozen=True)
class NewsSource:
    id: str
    name: str
    url: str
    lang: str  # "zh" | "en" | "vi" | "id" | "th" | "pt" | ...
    category_hint: str  # 5 维之一或 "mixed"
    priority: int = 1
    requires_llm: bool = False  # 小语种信源在开启 AI 后才启用
    strict_vietnam_filter: bool = False  # 国家相关性强校验（保留字段名以向后兼容）
    kind: str = "rss"  # rss | bing_news | google_news

    @property
    def strict_country_filter(self) -> bool:
        return self.strict_vietnam_filter


def bing_news_url(query: str) -> str:
    """按时间倒序的 Bing News RSS 检索地址（返回真实原文链接 + 新闻配图）。"""
    return "https://www.bing.com/news/search?" + urlencode(
        {"q": query, "format": "rss", "qft": 'sortbydate="1"', "setlang": "en-US", "cc": "US", "mkt": "en-US"}
    )


def google_news_url(query: str, region: str = "en-US") -> str:
    if region.lower().startswith("zh"):
        return f"https://news.google.com/rss/search?q={quote(query)}&hl=zh-CN&gl=CN&ceid=CN:zh-Hans"
    return f"https://news.google.com/rss/search?q={quote(query)}&hl=en-US&gl=US&ceid=US:en"


def load_settings(path: Path = SETTINGS_PATH) -> Dict[str, Any]:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise SystemExit(f"[配置错误] 找不到配置文件: {path}")
    except json.JSONDecodeError as e:
        raise SystemExit(f"[配置错误] {path} 不是合法的 JSON（第 {e.lineno} 行第 {e.colno} 列附近）: {e.msg}")


VALID_SOURCE_TYPES = {"rss", "bing_news", "google_news"}


def build_sources(settings: Dict[str, Any]) -> List[NewsSource]:
    sources: List[NewsSource] = []
    seen = set()
    for i, s in enumerate(settings.get("sources", []), 1):
        if not s.get("enabled", True):
            continue
        sid = str(s.get("id") or f"source_{i}")
        stype = s.get("type", "rss")
        if stype not in VALID_SOURCE_TYPES:
            raise SystemExit(f"[配置错误] 信源 {sid} 的 type 必须是 {sorted(VALID_SOURCE_TYPES)} 之一，当前为 {stype!r}")
        if sid in seen:
            raise SystemExit(f"[配置错误] 信源 id 重复: {sid}")
        seen.add(sid)
        if stype == "bing_news":
            url = bing_news_url(s["query"])
        elif stype == "google_news":
            url = google_news_url(s["query"], s.get("region", "en-US"))
        else:
            url = s.get("url", "")
            if not url.startswith("http"):
                raise SystemExit(f"[配置错误] RSS 信源 {sid} 缺少合法的 url")
        strict_flag = bool(s.get("country_keyword_filter", s.get("vietnam_keyword_filter", False)))
        sources.append(
            NewsSource(
                id=sid,
                name=s.get("name", sid),
                url=url,
                lang=s.get("lang", "en"),
                category_hint=s.get("category_hint", "mixed"),
                priority=int(s.get("priority", 3)),
                requires_llm=bool(s.get("requires_ai", False)),
                strict_vietnam_filter=strict_flag,
                kind=stype,
            )
        )
    if not sources:
        raise SystemExit("[配置错误] settings.json 中没有任何启用的信源")
    return sources


# 金融实证 5 大研究维度元数据（全东盟 11 国统一面板口径）
CATEGORIES: Dict[str, Dict[str, str]] = {
    "policy_reg": {
        "label": "制度与监管",
        "full_label": "制度改革与金融监管",
        "en_kicker": "REGULATORY & POLICY SHOCK",
        "desc": "央行利率与货币框架、资本市场与外汇监管、财税/产业立法及主权投资制度改革",
        "color": "#1d4ed8",
        "bg": "#eff6ff",
        "border": "#bfdbfe",
    },
    "political_gov": {
        "label": "政局与反腐",
        "full_label": "政治人事、反腐与治理",
        "en_kicker": "POLITICAL ECONOMY & GOVERNANCE",
        "desc": "高层内阁更迭、反腐与政商关联冲击、议会/宪政博弈与国企治理改革",
        "color": "#991b1b",
        "bg": "#fef2f2",
        "border": "#fecaca",
    },
    "trade_fdi": {
        "label": "贸易与关税",
        "full_label": "国际贸易、关税与供应链",
        "en_kicker": "TRADE, TARIFFS & SUPPLY CHAIN",
        "desc": "双边关税/反倾销/转口与出口管制、大宗资源政策、FDI 落地与跨国产业链迁移",
        "color": "#9a3412",
        "bg": "#fff7ed",
        "border": "#fed7aa",
    },
    "macro_market": {
        "label": "宏观与摩擦",
        "full_label": "宏观数据与市场分割信号",
        "en_kicker": "MACRO & MARKET FRICTIONS",
        "desc": "GDP/CPI/PMI 公告、汇率波动与双轨汇差、股市外资流向、财政赤字与主权评级",
        "color": "#0f5132",
        "bg": "#ecfdf5",
        "border": "#a7f3d0",
    },
    "corp_credit": {
        "label": "信用与银行",
        "full_label": "公司信用、银行坏账与治理",
        "en_kicker": "CORPORATE CREDIT & BANKING",
        "desc": "企业债/伊斯兰债违约与展期、地产债务处置、银行不良率 NPL/流动性及龙头并购",
        "color": "#6b21a8",
        "bg": "#faf5ff",
        "border": "#e9d5ff",
    },
}

CATEGORY_ORDER = ["policy_reg", "trade_fdi", "macro_market", "political_gov", "corp_credit"]

# 默认越南相关性校验词（供 vn 配置默认使用）
_VIETNAM_KEYWORDS_DEFAULT = [
    "vietnam", "vietnamese", "hanoi", "ho chi minh", "hcmc", "saigon", "da nang",
    "hai phong", "phu quoc", "hung yen", "bac ninh", "hai duong", "binh duong",
    "dong nai", "quang ninh", "can tho", "long thanh", "thu thiem",
    "dong", "vnd", "vn-index", "vnindex", "sbv", "state bank of vietnam",
    "vingroup", "vinfast", "vinhomes", "geleximco", "sun group", "vietjet",
    "fpt", "hoa phat", "novaland", "masan", "vietcombank", "bidv", "techcombank",
    "hdbank", "lpbank", "seabank", "petrovietnam", "evn", "to lam", "pham minh chinh",
    "le minh hung", "national assembly", "mekong", "viettel", "sabeco", "vinamilk",
    "sjc", "hose", "hnx", "van thinh phat", "truong my lan",
    "越南", "河内", "胡志明", "岘港", "越共", "苏林", "越南盾",
]

# 通用硬噪音词（跨国共享）
_BASE_HARD_NOISE_KEYWORDS = [
    "stock price, news, quote", "etf (", "quote & history", "live chart",
    "public holidays", "tet dates", "employer guide", "highest-paid", "salary guide",
    "children enjoy games", "orphan", "beauty queen", "miss universe", "football",
    "soccer", "concert", "movie", "celebrity", "recipe", "wedding", "lottery",
    "recognized for contributions", "best workplaces", "certificate of merit",
    "top 20 nơi làm việc", "ong dú", "儿童村", "夫人到访", "选美", "足球",
    "演唱会", "美食", "旅游打卡", "苹果“甜”进越南", "香蕉出口",
    "wikipedia", "britannica", "weather forecast", "horoscope",
    "seasonal returns", "netr usd", "(^", "price hikes in 2027", "ps5", "xbox",
    "cafe business", "divorce", "italian cuisine", "roman merchants", "archaeological",
    "unesco", "cuisine", "culinary", "food festival",
    "tiktoker", "sâm quý", "cua lông", "phu nhân", "tiến sĩ danh dự",
    "lan tỏa tri thức", "dạo hồ gươm", "đưa nông sản", "từ hộ nghèo",
    "khoán giữ rừng", "pháo tàu", "uav của việt nam", "chứng khoán mỹ",
    "thao túng giá vàng", "30 năm chứng khoán", "from two stocks to a launchpad",
    "greater bay area", "paid national holiday", "hospital merger", "gambling laundering",
    "mobile banking app", "hồ chí minh book", "prosecutors want him jailed",
    "direct route strengthens", "growing tourism competition", "very large wave' of tourism",
    "predicts 'very large wave", "consumer stocks with cost relief", "bet on blast furnaces",
    "wins vietnam approval, first for korean", "vietnam news #",
]

# 礼宾外交关键词：如果标题命中这些词且不含实质经贸/政策/改革词，则判定为“纯礼宾通稿”直接过滤
PROTOCOL_DIPLOMACY_KEYWORDS = [
    "举行仪式", "欢迎仪式", "欢迎.*访越", "抵达河内", "正式访问", "致贺电", "祝贺",
    "礼节性", "并肩同行", "传统友谊", "友好合作", "会见.*市长", "会见.*副秘书",
    "会见.*首相", "会见.*总理", "会见.*总统", "会见.*大使", "东盟秘书长",
    "hosts welcome ceremony", "arrives in hanoi", "pays courtesy call",
    "sends congratulations", "meeting with president of vietnam",
    "police chief meets vietnamese counterpart", "official visit", "to visit vietnam",
    r"\bhosts\b.*\b(prime minister|president|minister|delegation|leader|chairman)\b",
    r"\breceives\b.*\b(ambassador|delegation|minister|president)\b",
    r"\bholds talks\b", r"\bvows? to\b", r"\bsolidarity\b", r"\bcourtesy\b",
    r"\bmeets\b.*\b(counterpart|prime minister|president|ambassador)\b",
    r"\bcongratulat", r"\bwelcomes?\b.*\b(prime minister|president|delegation)\b",
    r"\bfriendship\b", r"\btakeaways from\b",
    r"\bpledge to advance\b", r"\breception for\b", r"\bbilateral ties\b", r"parliamentary cooperation",
    r"strategic autonomy", r"\bhonorary\b",
    r"\barrives? in\b", r"\bto visit\b", r"welcome ceremony", r"\baccorded\b", r"\bstate visit\b",
]

# 低质量内容农场 / 与金融实证无关的转载站（Bing 检索时剔除）
_BASE_LOW_QUALITY_PUBLISHERS = [
    "legit.ng", "yen.com.gh", "health chosun", "educationist", "とれまが",
    "focus gaming", "travel", "briefly", "kami.com.ph", "msn", "biggo",
]

# 实质性政经/实证价值豁免词（即便出现在外交场合，只要涉及实质政策/关税/投资/金融，就保留）
SUBSTANTIVE_KEEP_KEYWORDS = [
    "投资", "外资", "贸易", "关税", "半导体", "高科技", "金融", "银行", "央行",
    "货币", "利率", "汇率", "债务", "贷款", "股市", "立法", "法律", "改革", "反腐",
    "税收", "能源", "电力", "港口", "高铁", "cptpp", "fdi", "gdp", "grdp", "apec",
    "tariff", "trade deal", "investment", "semiconductor", "sanction", "reform",
    "central bank", "sbv", "law", "decree", "bond", "debt", "anti-corruption",
    "reshuffle", "ftse", "msci", "credit", "export", "supply chain", "budget", "petroleum",
    "nickel", "lng", "sukuk", "reit", "asean", "wto", "imf", "adb",
]

# 5 维实证分类通用关键词基线（切换国家时会叠加各国特有词汇）
_BASE_CATEGORY_KEYWORDS: Dict[str, List[str]] = {
    "policy_reg": [
        "law", "amend", "amends law", "decree", "regulation", "rule", "rules",
        "trading rules", "foreign investors", "permit", "ifc", "financial center", "financial centre",
        "sbv", "state bank", "central bank", "interest rate", "credit growth",
        "credit quota", "ftse", "msci", "prefunding", "krx", "foreign ownership limit", "foreign ownership",
        "national assembly", "parliament", "legislation", "tax", "work permit",
        "land clearance", "land expropriation", "land law", "banking ai rules", "policy",
        "electricity market", "data hub", "tài sản mã hóa", "thủy điện", "quy định", "nghị định", "pin lưu trữ",
        "monetary policy", "reserve requirement", "sanction", "sanctions", "budget", "subsidy", "license",
        "央行", "利率", "立法", "法令", "监管", "死刑", "改革", "政策", "新规",
        "土地法", "信贷", "税", "证监会", "预资金", "外资持股", "国会", "法案", "金管局", "补贴", "制裁",
    ],
    "political_gov": [
        "to lam", "politburo", "anti-corruption", "corruption", "reshuffle",
        "personnel", "minister", "party chief", "general secretary", "communist party",
        "governance", "equitization", "soe", "state-owned", "restructuring",
        "administrative", "merger", "province", "where is to lam taking",
        "flawed", "accountability", "ordered to vouch", "cabinet", "coalition", "impeachment", "election",
        "苏林", "反腐", "人事", "政治局", "书记", "部长", "行政改革", "精简",
        "国企", "私有化", "股份化", "中央", "治理", "政局", "视察", "内阁", "弹劾", "选举",
    ],
    "trade_fdi": [
        "tariff", "tariffs", "trade deal", "trade war", "anti-dumping", "transshipment",
        "overcapacity", "export", "exports", "import", "customs", "origin", "fdi",
        "foreign direct investment", "supply chain", "semiconductor", "manufacturing",
        "plant", "factory", "jv", "joint venture", "autos", "chip", "robotics",
        "industrial cluster", "industrial park", "wind power", "energy cooperation",
        "cptpp", "evfta", "wto", "market economy", "us-vietnam", "clothing, footwear",
        "data center", "data centre", "export control", "smelter", "lng", "sez", "remittances",
        "关税", "贸易", "出口", "进口", "反倾销", "转口", "原产地", "外资", "投资",
        "奇瑞", "半导体", "高科技", "产业链", "供应链", "制造", "工业园", "协定", "风电", "数据中心", "特区",
    ],
    "macro_market": [
        "gdp", "grdp", "cpi", "inflation", "pmi", "gso", "economic growth", "growth", "pct",
        "resilience", "ipo", "gold", "gold prices", "sjc", "dollar", "dong", "vnd", "black market",
        "exchange rate", "fx", "vn-index", "vnindex", "stock market", "equities",
        "overweight", "jpmorgan", "moody", "fitch", "s&p", "rating", "upgrade",
        "sovereign", "yield", "foreign inflow", "foreign outflow", "per capita",
        "lãi suất", "giá xăng", "kinh tế", "imf", "adb", "world bank", "fiscal deficit", "currency",
        "经济", "增长", "通胀", "金价", "黄金", "美元", "越南盾", "汇率", "黑市",
        "股市", "vn指数", "摩根大通", "穆迪", "标普", "惠誉", "评级", "超配", "宏观", "财政赤字",
    ],
    "corp_credit": [
        "bond", "corporate bond", "default", "debt", "bad debt", "npl", "restructure",
        "divest", "divests", "bank", "banking", "scb", "van thinh phat", "truong my lan",
        "novaland", "vingroup", "vinfast", "fpt", "hoa phat", "masan", "vietcombank",
        "techcombank", "bidv", "developer", "real estate", "property", "liquidity",
        "land auction", "auction", "m&a", "acquisition", "stake", "loan", "credit risk", "treasury",
        "chia tiền", "cổ tức", "tổng giám đốc", "trái phiếu", "sukuk", "debenture", "bankruptcy", "reit",
        "违约", "展期", "企业债", "地产债", "坏账", "不良贷款", "银行", "重组",
        "并购", "股权", "剥离", "融资", "房企", "上市公司", "财报", "破产", "伊斯兰债",
    ],
}

# 高冲击候选信号词（准自然实验 / 事件研究高概率候选）
HIGH_SHOCK_SIGNALS = [
    "tariff", "tariffs", "35%", "20%", "trade deal", "amends law", "decree",
    "rules take effect", "central bank", "sbv", "interest rate", "credit growth",
    "ftse", "msci", "upgrade", "downgrade", "rating", "overweight", "moody", "jpmorgan",
    "default", "divests", "anti-corruption", "reshuffle", "black market", "gold",
    "10%", "gdp", "grdp", "74%", "死刑", "上调", "下调", "超配", "评级", "关税",
    "改革", "投资", "半导体", "cptpp", "违约", "央行", "sanction", "sanctions",
    "impeachment", "rate cut", "rate hike", "reserve requirement", "danantara",
    "s$neer", "export ban", "export control", "fatf", "debt restructuring", "制裁", "降息", "加息",
]

# 简单情绪词典（无 LLM 时的兜底倾向打分）
POSITIVE_SIGNALS = [
    "upgrade", "overweight", "surpass", "surge", "growth", "deal", "expand",
    "speed", "rally", "rise", "boost", "approve", "上调", "超配", "激增",
    "增长", "上涨", "鼓励", "扩大", "积极", "翻一番", "合作", "流入", "获批",
]
NEGATIVE_SIGNALS = [
    "tariff", "threaten", "hit", "default", "bad debt", "npl", "dip", "slips",
    "fall", "drop", "crackdown", "arrest", "probe", "warning", "risk", "downgrade",
    "under pressure", "divests", "delay", "sanction", "outflow", "slump", "crisis",
    "下调", "违约", "风险", "下跌", "回落", "走弱", "承压", "反腐", "调查", "处罚", "萎缩", "关税", "制裁", "流出",
]

# 默认越南关键实证主体提取表
_VIETNAM_ENTITY_PATTERNS: List[Tuple[str, List[str]]] = [
    ("SBV/越南央行", ["sbv", "state bank of vietnam", "central bank", "越南央行", "国家银行"]),
    ("美越关税/USTR", ["us proposes", "us trade deal", "us-vietnam", "trump", "tariff", "关税"]),
    ("越南国会/立法", ["national assembly", "amends law", "land law", "decree", "国会", "死刑", "法案"]),
    ("FTSE/MSCI", ["ftse", "msci"]),
    ("VN-Index/股市", ["vn-index", "vnindex", "vn指数", "股市", "stock"]),
    ("VND汇率", ["dong", "vnd", "black market", "exchange rate", "越南盾", "汇率"]),
    ("越南黄金/SJC", ["gold", "sjc", "黄金", "金价"]),
    ("Vingroup/VinFast", ["vingroup", "vinfast"]),
    ("Novaland", ["novaland"]),
    ("SCB/万盛发", ["scb", "van thinh phat", "truong my lan", "万盛发", "张美兰"]),
    ("奇瑞/中资FDI", ["chery", "奇瑞"]),
    ("摩根大通", ["jpmorgan", "jp morgan", "摩根大通"]),
    ("穆迪/评级机构", ["moody", "fitch", "s&p", "穆迪"]),
    ("CPTPP/APEC", ["cptpp", "apec"]),
    ("苏林/越共高层", ["to lam", "politburo", "苏林", "政治局"]),
    ("银行业", ["banking", "bank", "bny", "银行"]),
    ("河内/地方宏观", ["hanoi", "ho chi minh", "hcmc", "河内", "胡志明"]),
]

# 默认越南术语表
VIETNAM_GLOSSARY = """
- Hanoi: 河内
- Ho Chi Minh City / HCMC / Saigon / Thu Thiem: 胡志明市 / 西贡 / 守添新区
- Da Nang / Hai Phong / Hung Yen / Phu Quoc: 岘港 / 海防 / 兴安省 / 富国岛
- Tô Lâm: 苏林（越共中央总书记、国家主席）
- Lê Minh Hưng: 黎明兴（越南政府总理）
- State Bank of Vietnam (SBV): 越南国家银行（越南央行）
- Credit Growth Quota: 商业银行信贷增长配额（越南央行核心货币数量工具）
- Prefunding Rule: 外资机构买入股票前 100% 预缴资金要求（FTSE 新兴市场升级核心障碍）
- Trading Rules for Foreign Investors: 外资证券交易规则（属资本市场监管 policy_reg，非国际贸易）
- FOL (Foreign Ownership Limit): 外资持股比例上限
- KRX: 越南新证券交易清算系统
- GSO: 越南国家统计局
- HOSE / HNX / VN-Index: 胡志明证券交易所 / 河内交易所 / VN指数
- SJC Gold Premium: 越南国内 SJC 金条相对国际金价的溢价（资本管制/市场分割指标）
- Decree 24 / Decree 65 / Decree 08: 黄金市场管理令 / 企业债发行与展期关键监管法令
- MES (Market Economy Status): 市场经济地位（美越贸易反倾销关键认定）
- Transshipment / Overcapacity Tariff: 原产地转口审查 / 产能过剩关税
- Van Thinh Phat / SCB / Truong My Lan: 万盛发集团 / 西贡商业银行 / 张美兰金融反腐大案
- Novaland (NVL) / Vingroup (VIC) / FPT / Hoa Phat (HPG) / LPBank / HDBank: 越南核心地产、科技、钢铁与上市银行
""".strip()

_VIETNAM_PROMPT_HINTS = (
    "重点覆盖：美越/欧美/东盟关税与反倾销转口、FDI 建厂/半导体/产业链迁移、"
    "越南及河内/胡志明 GDP/GRDP 与主权评级、汇率/黑市与 SJC 黄金监管、"
    "越南央行（SBV）利率与信贷配额、外资证券交易规则/土地法/加密 KYC/电力改革/国际金融中心（IFC）、"
    "越共高层人事与反腐国企改革、以及商业银行/企业债/地产房企信用动态。"
)

_GLOBAL_TIER1_PUBLISHERS = {
    "Bloomberg", "Reuters", "FT", "Nikkei Asia", "The Diplomat", "SCMP", "DW 德国之声",
}
_VIETNAM_TIER1_PUBLISHERS = {"VnExpress 财经", "越南政府新闻网", "虎嗅网"}
_UNIVERSAL_STOP_WORDS = {
    "says", "said", "will", "with", "from", "that", "after", "amid", "into", "over",
    "for", "and", "the", "new", "year", "消息人士", "预计", "表示", "称",
}

# ---- 运行期可变国家上下文容器（通过 activate_country 原地更新，保持全模块引用同步）----
ACTIVE_COUNTRY_CODE: str = "vn"
SETTINGS: Dict[str, Any] = {}
SITE: Dict[str, Any] = {}
DISPLAY: Dict[str, Any] = {}
AI_SETTINGS: Dict[str, Any] = {}
FILTER_SETTINGS: Dict[str, Any] = {}
COUNTRY_CONFIG: Dict[str, Any] = {}
SOURCES: List[NewsSource] = []
COUNTRY_KEYWORDS: List[str] = []
VIETNAM_KEYWORDS: List[str] = COUNTRY_KEYWORDS  # 同对象别名，兼容旧引用与测试
HARD_NOISE_KEYWORDS: List[str] = []
LOW_QUALITY_PUBLISHERS: List[str] = []
CATEGORY_KEYWORDS: Dict[str, List[str]] = {c: [] for c in CATEGORY_ORDER}
ENTITY_PATTERNS: List[Tuple[str, List[str]]] = []
COUNTRY_STOP_WORDS: set = set()
COUNTRY_TIER1_PUBLISHERS: set = set()
COUNTRY_PROMPT_CONTEXT: Dict[str, str] = {}


def get_active_country_code() -> str:
    return ACTIVE_COUNTRY_CODE


def get_country_glossary() -> str:
    return COUNTRY_PROMPT_CONTEXT.get("glossary") or VIETNAM_GLOSSARY


def get_prompt_scope_hints() -> str:
    return COUNTRY_PROMPT_CONTEXT.get("prompt_scope_hints") or _VIETNAM_PROMPT_HINTS


def activate_country(country_code: str = "vn", settings_override: Optional[Path] = None) -> Dict[str, Any]:
    """切换当前激活的东盟国家，并原地更新所有配置容器。"""
    global ACTIVE_COUNTRY_CODE

    code = (country_code or "vn").strip().lower()
    if code not in ASEAN_COUNTRY_MAP:
        raise SystemExit(f"[配置错误] 不支持的东盟国家代码: {country_code!r}")

    reg = ASEAN_COUNTRY_MAP[code]
    cfg_path = settings_override or get_country_paths(code)["settings"]
    raw_settings = load_settings(cfg_path)

    ACTIVE_COUNTRY_CODE = code
    SETTINGS.clear()
    SETTINGS.update(raw_settings)

    site = raw_settings.get("site", {})
    SITE.clear()
    SITE.update(site)

    DISPLAY.clear()
    DISPLAY.update(raw_settings.get("display", {}))

    AI_SETTINGS.clear()
    AI_SETTINGS.update(raw_settings.get("ai", {}))

    flt = raw_settings.get("filters", {})
    FILTER_SETTINGS.clear()
    FILTER_SETTINGS.update(flt)

    currency = str(site.get("currency") or reg["currency"]).upper()
    fx_quote_mode = str(site.get("fx_quote_mode") or reg.get("fx_quote_mode") or "per_base")
    fx_source_label = str(site.get("fx_source_label") or ("Vietcombank" if code == "vn" else "OpenER 汇价"))
    tz_offset = float(site.get("tz_offset", 7))

    COUNTRY_CONFIG.clear()
    COUNTRY_CONFIG.update(
        {
            "code": code,
            "flag": str(site.get("flag") or reg["flag"]),
            "name_zh": str(site.get("country_zh") or reg["name_zh"]),
            "name_en": str(site.get("country_en") or reg["name_en"]),
            "title": str(site.get("title") or f"{reg['name_zh']}金融实证政经简报"),
            "title_en": str(site.get("title_en") or f"{reg['name_en'].upper()} EMPIRICAL FINANCE BRIEF"),
            "subtitle": str(site.get("subtitle") or ""),
            "currency": currency,
            "fx_quote_mode": fx_quote_mode,
            "fx_source_label": fx_source_label,
            "tz_offset": tz_offset,
            "output_subdir": reg["output_subdir"],
            "db_rel": reg["db_rel"],
            "update_time_label": str(site.get("update_time_label") or "每日 08:30 / 12:00 / 18:00 自动更新"),
            "footer_note": str(site.get("footer_note") or "仅供内部研究参考 · 新闻内容与配图版权归原媒体所有"),
        }
    )

    SOURCES[:] = build_sources(raw_settings)

    emp = raw_settings.get("empirical", {})
    if emp.get("country_keywords"):
        COUNTRY_KEYWORDS[:] = [str(x).lower() for x in emp["country_keywords"] if str(x).strip()]
    else:
        COUNTRY_KEYWORDS[:] = list(_VIETNAM_KEYWORDS_DEFAULT)

    HARD_NOISE_KEYWORDS[:] = list(_BASE_HARD_NOISE_KEYWORDS) + [
        str(x).lower() for x in flt.get("extra_noise_keywords", []) if str(x).strip()
    ]
    LOW_QUALITY_PUBLISHERS[:] = list(_BASE_LOW_QUALITY_PUBLISHERS) + [
        str(x).lower() for x in flt.get("blocked_publishers", []) if str(x).strip()
    ]

    extra_cat = emp.get("extra_category_keywords") or {}
    for cat in CATEGORY_ORDER:
        merged = list(_BASE_CATEGORY_KEYWORDS[cat])
        for kw in extra_cat.get(cat, []):
            k = str(kw).lower().strip()
            if k and k not in merged:
                merged.append(k)
        CATEGORY_KEYWORDS[cat][:] = merged

    if emp.get("entity_patterns"):
        ENTITY_PATTERNS[:] = [
            (str(pair[0]), [str(k).lower() for k in pair[1]])
            for pair in emp["entity_patterns"]
            if isinstance(pair, (list, tuple)) and len(pair) == 2
        ]
    else:
        ENTITY_PATTERNS[:] = list(_VIETNAM_ENTITY_PATTERNS)

    COUNTRY_STOP_WORDS.clear()
    COUNTRY_STOP_WORDS.update(_UNIVERSAL_STOP_WORDS)
    if emp.get("stop_words"):
        COUNTRY_STOP_WORDS.update(str(w).lower() for w in emp["stop_words"] if str(w).strip())
    else:
        COUNTRY_STOP_WORDS.update({"vietnam", "vietnamese", "越南"})

    COUNTRY_TIER1_PUBLISHERS.clear()
    COUNTRY_TIER1_PUBLISHERS.update(_GLOBAL_TIER1_PUBLISHERS)
    if emp.get("tier1_publishers"):
        COUNTRY_TIER1_PUBLISHERS.update(str(p) for p in emp["tier1_publishers"] if str(p).strip())
    else:
        COUNTRY_TIER1_PUBLISHERS.update(_VIETNAM_TIER1_PUBLISHERS)

    COUNTRY_PROMPT_CONTEXT.clear()
    COUNTRY_PROMPT_CONTEXT.update(
        {
            "code": code,
            "name_zh": COUNTRY_CONFIG["name_zh"],
            "name_en": COUNTRY_CONFIG["name_en"],
            "currency": currency,
            "glossary": str(emp.get("glossary") or VIETNAM_GLOSSARY).strip(),
            "prompt_scope_hints": str(emp.get("prompt_scope_hints") or _VIETNAM_PROMPT_HINTS).strip(),
        }
    )

    return COUNTRY_CONFIG


# 模块加载时默认激活 BRIEF_COUNTRY（缺省为 vn，保持完全向后兼容）
activate_country(os.environ.get("BRIEF_COUNTRY", "vn"))
