"""全局配置：支持东盟 11 国多国注册表与单国配置切换，定义 7 大国别动态标准分类与关键词规则。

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
    kind: str = "rss"  # rss | bing_news | google_news | pelita
    fallback: Optional["NewsSource"] = None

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


VALID_SOURCE_TYPES = {"rss", "bing_news", "google_news", "pelita"}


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
                fallback=build_sources({"sources": [s["fallback"]]})[0] if s.get("fallback") else None,
            )
        )
    if not sources:
        raise SystemExit("[配置错误] settings.json 中没有任何启用的信源")
    return sources


# 东盟 11 国统一 7 大国别标准领域元数据（按 1.政治 -> 7.军事 规范排序）
CATEGORIES: Dict[str, Dict[str, str]] = {
    "politics": {
        "label": "政治",
        "full_label": "政治：党政会议、政策、法治与治理",
        "en_kicker": "POLITICS, LAW & GOVERNANCE",
        "desc": "党政会议、政策法规、法治建设、政务改革、反腐倡廉与国家治理",
        "color": "#991B1B",
        "bg": "#FEF2F2",
        "border": "#FECACA",
    },
    "economy": {
        "label": "经济",
        "full_label": "经济：发展、产业、财税、金融与贸易",
        "en_kicker": "ECONOMY, FINANCE & TRADE",
        "desc": "宏观发展、产业制造、财税金融、国际贸易关税、外资与资本市场",
        "color": "#1D4ED8",
        "bg": "#EFF6FF",
        "border": "#BFDBFE",
    },
    "culture": {
        "label": "文化",
        "full_label": "文化：文旅、文艺、非遗与体育",
        "en_kicker": "CULTURE, HERITAGE & SPORTS",
        "desc": "文旅政策、文化艺术、非遗保护、重大体育赛事与文明建设",
        "color": "#B45309",
        "bg": "#FFFBEB",
        "border": "#FDE68A",
    },
    "society": {
        "label": "社会",
        "full_label": "社会：教育、医疗、民生与公共安全",
        "en_kicker": "SOCIETY, LIVELIHOOD & SAFETY",
        "desc": "教育科研、医疗卫生、养老社保、就业民生保障与重大公共安全",
        "color": "#6D28D9",
        "bg": "#F5F3FF",
        "border": "#DDD6FE",
    },
    "ecology": {
        "label": "生态",
        "full_label": "生态：环保、污染治理与绿色发展",
        "en_kicker": "ECOLOGY & GREEN DEVELOPMENT",
        "desc": "环境保护、污染治理、资源保护、气候应对与绿色能源转型",
        "color": "#047857",
        "bg": "#ECFDF5",
        "border": "#A7F3D0",
    },
    "diplomacy": {
        "label": "对外外交",
        "full_label": "对外外交：国际交往与双多边合作",
        "en_kicker": "FOREIGN AFFAIRS & COOPERATION",
        "desc": "元首与高层外事访问、大国关系、东盟及多边外交与战略合作",
        "color": "#0E7490",
        "bg": "#ECFEFF",
        "border": "#A5F3FC",
    },
    "military": {
        "label": "军事",
        "full_label": "军事：国防建设与防务安全",
        "en_kicker": "DEFENSE & MILITARY",
        "desc": "国防政策、军队现代化建设、防务装备展、海防边防与军事交流",
        "color": "#334155",
        "bg": "#F8FAFC",
        "border": "#CBD5E1",
    },
}

CATEGORY_ORDER = ["politics", "economy", "culture", "society", "ecology", "diplomacy", "military"]

# 加权配额上限（每期 24 条默认：政经外交约占 60%，文化/社会/生态/军事精选高价值动态约占 40%）
CATEGORY_QUOTAS: Dict[str, int] = {
    "economy": 7,
    "politics": 5,
    "diplomacy": 4,
    "society": 3,
    "ecology": 2,
    "culture": 2,
    "military": 2,
}

# 默认越南相关性校验词（供 vn 配置默认使用）
_VIETNAM_KEYWORDS_DEFAULT = [
    "vietnam", "vietnamese", "hanoi", "ho chi minh", "hcmc", "saigon", "da nang",
    "hai phong", "phu quoc", "hung yen", "bac ninh", "hai duong", "binh duong",
    "dong nai", "quang ninh", "can tho", "long thanh", "thu thiem", "ha long", "hue", "hoi an",
    "dong", "vnd", "vn-index", "vnindex", "sbv", "state bank of vietnam",
    "vingroup", "vinfast", "vinhomes", "geleximco", "sun group", "vietjet",
    "fpt", "hoa phat", "novaland", "masan", "vietcombank", "bidv", "techcombank",
    "hdbank", "lpbank", "seabank", "petrovietnam", "evn", "to lam", "pham minh chinh",
    "le minh hung", "tran thanh man", "luong cuong", "national assembly", "mekong",
    "viettel", "sabeco", "vinamilk", "sjc", "hose", "hnx", "van thinh phat", "truong my lan",
    "越南", "河内", "胡志明", "岘港", "越共", "苏林", "越南盾", "湄公河", "下龙湾",
]

# 通用硬噪音词（跨国共享：拦截商业软广、行情报价页、娱乐选美八卦、外围俱乐部球赛、菜谱星座）
_BASE_HARD_NOISE_KEYWORDS = [
    "stock price, news, quote", "etf (", "quote & history", "live chart",
    "public holidays", "tet dates", "employer guide", "highest-paid", "salary guide",
    "children enjoy games", "orphan", "beauty queen", "miss universe",
    "premier league", "champions league", "la liga", "serie a", "betting odds",
    "concert", "movie", "celebrity", "recipe", "wedding", "lottery",
    "recognized for contributions", "best workplaces", "certificate of merit",
    "top 20 nơi làm việc", "ong dú", "儿童村", "夫人到访", "选美",
    "演唱会", "美食", "旅游打卡", "苹果“甜”进越南", "香蕉出口",
    "wikipedia", "britannica", "weather forecast", "horoscope",
    "seasonal returns", "netr usd", "(^", "price hikes in 2027", "ps5", "xbox",
    "cafe business", "divorce", "italian cuisine", "roman merchants",
    "tiktoker", "sâm quý", "cua lông", "phu nhân", "tiến sĩ danh dự",
    "lan tỏa tri thức", "dạo hồ gươm", "đưa nông sản", "từ hộ nghèo",
    "chứng khoán mỹ", "thao túng giá vàng", "30 năm chứng khoán",
    "from two stocks to a launchpad", "greater bay area", "paid national holiday",
    "gambling laundering", "mobile banking app", "hồ chí minh book",
    "consumer stocks with cost relief", "bet on blast furnaces", "vietnam news #",
]

# 纯礼宾贺电/献花通稿（仅拦截无实质内容的贺电与欢迎仪式；保留实质双多边外交会谈与合作协议）
PROTOCOL_DIPLOMACY_KEYWORDS = [
    "举行欢迎仪式", "欢迎仪式", "致贺电", "祝贺电", "敬献花圈", "敬献花篮", "礼节性拜会",
    "hosts welcome ceremony", "welcome ceremony", "pays courtesy call",
    "sends congratulations", "congratulatory message", "lays wreath",
    r"\bcongratulates?\b.*\b(national day|anniversary|birthday)\b",
]

# 低质量内容农场 / 无关转载站（Bing 检索时剔除）
_BASE_LOW_QUALITY_PUBLISHERS = [
    "legit.ng", "yen.com.gh", "health chosun", "educationist", "とれまが",
    "focus gaming", "briefly", "kami.com.ph", "msn", "biggo",
]

# 实质性国别动态豁免词（即便出现在礼宾场合，只要涉及实质政策/合作/防务/协议，就保留）
SUBSTANTIVE_KEEP_KEYWORDS = [
    "投资", "外资", "贸易", "关税", "半导体", "高科技", "金融", "银行", "央行",
    "货币", "利率", "汇率", "债务", "贷款", "股市", "立法", "法律", "改革", "反腐",
    "税收", "能源", "电力", "港口", "高铁", "合作", "协议", "备忘录", "战略伙伴",
    "防务", "国防", "军事", "环保", "碳市场", "非遗", "教育", "医疗", "cptpp", "fdi", "gdp", "grdp", "apec",
    "tariff", "trade deal", "investment", "semiconductor", "sanction", "reform",
    "central bank", "sbv", "law", "decree", "bond", "debt", "anti-corruption",
    "reshuffle", "ftse", "msci", "credit", "export", "supply chain", "budget", "petroleum",
    "nickel", "lng", "sukuk", "reit", "asean", "wto", "imf", "adb",
    "cooperation", "agreement", "mou", "strategic partnership", "defense", "defence",
    "military", "navy", "unesco", "heritage", "climate", "emissions",
]

# 7 大国别标准分类通用关键词基线（切换国家时会叠加各国特有词汇）
_BASE_CATEGORY_KEYWORDS: Dict[str, List[str]] = {
    "politics": [
        "to lam", "politburo", "anti-corruption", "corruption", "reshuffle", "personnel",
        "party chief", "general secretary", "communist party", "party congress", "governance",
        "national assembly", "parliament", "legislation", "amends law", "amend law", "law",
        "decree", "regulation", "administrative", "merger", "ministry", "prosecutors",
        "supreme court", "constitution", "public administration", "accountability", "resolution",
        "cabinet", "coalition", "impeachment", "election", "senate", "house of representatives",
        "chính trị", "quốc hội", "bộ chính trị", "nghị định", "luật", "cải cách", "tham nhũng",
        "苏林", "越共", "政治局", "反腐", "人事", "国会", "议会", "立法", "法令", "法治",
        "政务", "党政", "行政改革", "精简", "问责", "治理", "内阁", "弹劾", "选举", "决议",
    ],
    "economy": [
        "gdp", "grdp", "cpi", "inflation", "pmi", "gso", "economic growth", "economy",
        "tariff", "tariffs", "trade deal", "trade war", "anti-dumping", "transshipment",
        "export", "import", "customs", "fdi", "foreign direct investment", "supply chain",
        "semiconductor", "manufacturing", "industrial park", "cptpp", "evfta", "wto",
        "data center", "data centre", "export control", "smelter", "lng", "sez", "remittances",
        "sbv", "state bank", "central bank", "interest rate", "credit growth", "credit quota",
        "monetary policy", "reserve requirement", "ftse", "msci", "krx", "vn-index", "stock market",
        "ipo", "gold", "sjc", "dong", "vnd", "exchange rate", "fx", "currency", "fiscal deficit",
        "imf", "adb", "world bank", "moody", "fitch", "s&p", "sovereign", "bond", "default",
        "npl", "bad debt", "bank", "banking", "tax", "fiscal", "budget", "real estate", "property",
        "sukuk", "debenture", "reit", "novaland", "vingroup", "vinfast", "fpt", "hoa phat",
        "kinh tế", "tài chính", "ngân hàng", "chứng khoán", "xuất khẩu", "thuế", "lãi suất", "trái phiếu",
        "经济", "发展", "产业", "财税", "金融", "贸易", "关税", "外资", "出口", "进口",
        "央行", "利率", "汇率", "股市", "银行", "企业债", "地产", "半导体", "工业园", "评级", "数据中心",
    ],
    "culture": [
        "culture", "cultural", "heritage", "unesco", "intangible heritage", "museum", "arts",
        "cinema", "film festival", "literature", "tourism", "tourist", "travel", "destination",
        "festival", "sports", "sea games", "olympic", "national team", "civilization", "relic",
        "văn hóa", "du lịch", "di sản", "nghệ thuật", "thể thao", "lễ hội", "bảo tàng",
        "文化", "文旅", "旅游", "文艺", "非遗", "文化遗产", "博物", "体育", "文明建设", "影视", "艺术",
    ],
    "society": [
        "education", "school", "university", "student", "curriculum", "healthcare", "hospital",
        "medical", "vaccine", "epidemic", "public health", "pension", "retirement", "social security",
        "social insurance", "employment", "labor", "labour", "minimum wage", "workforce", "housing",
        "social housing", "poverty", "welfare", "food safety", "public safety", "disaster", "typhoon",
        "flood", "traffic safety", "police", "fire safety", "cybercrime", "demographic", "population",
        "giáo dục", "y tế", "bệnh viện", "bảo hiểm xã hội", "lương hưu", "việc làm", "an sinh", "xã hội", "an toàn",
        "社会", "教育", "高校", "医疗", "医院", "医保", "养老", "退休", "社保", "就业",
        "工资", "民生", "保障房", "食品安全", "公共安全", "防灾", "人口", "劳动",
    ],
    "ecology": [
        "environment", "environmental", "ecology", "ecological", "pollution", "air quality",
        "water pollution", "waste", "recycling", "plastic", "climate change", "net zero", "carbon",
        "carbon market", "emissions", "green growth", "green transition", "renewable energy",
        "solar", "wind power", "offshore wind", "forestry", "forest", "biodiversity", "mangrove",
        "conservation", "sustainability", "sustainable", "mekong delta", "salinity", "drought",
        "môi trường", "ô nhiễm", "khí hậu", "rừng", "xanh", "năng lượng tái tạo", "sinh thái", "các-bon",
        "生态", "环保", "环境保护", "污染", "污染治理", "空气质量", "碳排放", "碳市场",
        "绿色发展", "绿色转型", "可再生能源", "森林", "资源保护", "气候", "生物多样性", "新能源",
    ],
    "diplomacy": [
        "diplomacy", "diplomatic", "foreign affairs", "foreign minister", "foreign ministry",
        "bilateral", "multilateral", "strategic partnership", "comprehensive strategic",
        "state visit", "official visit", "summit", "asean", "apec", "united nations", "un ",
        "ambassador", "embassy", "treaty", "mou", "memorandum", "holds talks", "international cooperation",
        "foreign policy", "china-vietnam", "us-vietnam", "eu-vietnam", "brics", "g20",
        "ngoại giao", "đối ngoại", "hợp tác quốc tế", "thăm chính thức", "hội đàm", "đại sứ", "đối tác chiến lược",
        "外交", "对外外交", "国际交往", "双边", "多边", "战略伙伴", "会谈", "出访", "访越",
        "东盟", "联合国", "峰会", "大使", "外交部", "外长", "国际合作", "条约",
    ],
    "military": [
        "military", "defense", "defence", "defense expo", "army", "navy", "air force",
        "coast guard", "submarine", "warship", "frigate", "missile", "howitzer", "uav", "drone",
        "weapons", "arms", "defense industry", "ministry of national defense", "border guard",
        "south china sea", "east sea", "spratly", "paracel", "maritime security", "drill",
        "exercise", "peacekeeping", "naval", "defense cooperation", "general staff",
        "quốc phòng", "quân sự", "quân đội", "hải quân", "không quân", "biên phòng", "vũ khí", "triển lãm quốc phòng",
        "军事", "国防", "军队", "防务", "防务展", "海军", "空军", "陆军", "海警", "边防",
        "潜艇", "军舰", "军演", "武器", "军工", "南海", "维和", "国防部", "国防部长",
    ],
}

# 重点关注 / 高冲击候选信号词
HIGH_SHOCK_SIGNALS = [
    "tariff", "tariffs", "35%", "20%", "trade deal", "amends law", "decree",
    "rules take effect", "central bank", "sbv", "interest rate", "credit growth",
    "ftse", "msci", "upgrade", "downgrade", "rating", "overweight", "moody", "jpmorgan",
    "default", "divests", "anti-corruption", "reshuffle", "black market", "gold",
    "10%", "gdp", "grdp", "74%", "上调", "下调", "超配", "评级", "关税",
    "改革", "投资", "半导体", "cptpp", "违约", "央行", "sanction", "sanctions",
    "impeachment", "rate cut", "rate hike", "reserve requirement", "danantara",
    "s$neer", "export ban", "export control", "fatf", "debt restructuring", "制裁", "降息", "加息",
    "strategic partnership", "state visit", "defense expo", "submarine", "south china sea",
    "carbon market", "net zero", "unesco", "national assembly",
    "战略伙伴", "国事访问", "防务展", "国防", "碳市场", "非遗", "国会", "立法",
]

# 简单情绪词典（无 LLM 时的兜底倾向打分）
POSITIVE_SIGNALS = [
    "upgrade", "overweight", "surpass", "surge", "growth", "deal", "expand",
    "speed", "rally", "rise", "boost", "approve", "cooperation", "partnership",
    "上调", "超配", "激增", "增长", "上涨", "鼓励", "扩大", "积极", "翻一番", "合作", "流入", "获批", "推进",
]
NEGATIVE_SIGNALS = [
    "tariff", "threaten", "hit", "default", "bad debt", "npl", "dip", "slips",
    "fall", "drop", "crackdown", "arrest", "probe", "warning", "risk", "downgrade",
    "under pressure", "divests", "delay", "sanction", "outflow", "slump", "crisis",
    "pollution", "flood", "typhoon", "outbreak",
    "下调", "违约", "风险", "下跌", "回落", "走弱", "承压", "反腐", "调查", "处罚",
    "萎缩", "关税", "制裁", "流出", "污染", "洪灾", "预警",
]

# 默认越南关键主体提取表
_VIETNAM_ENTITY_PATTERNS: List[Tuple[str, List[str]]] = [
    ("越共高层/苏林", ["to lam", "politburo", "苏林", "政治局", "越共"]),
    ("越南国会/政府", ["national assembly", "prime minister", "government", "国会", "总理", "政府"]),
    ("SBV/越南央行", ["sbv", "state bank of vietnam", "central bank", "越南央行", "国家银行"]),
    ("美越关系/关税", ["us-vietnam", "us proposes", "us trade", "tariff", "美越", "关税"]),
    ("中越关系", ["china-vietnam", "beijing", "中越", "中国"]),
    ("东盟/APEC", ["asean", "apec", "cptpp", "东盟"]),
    ("越南国防部/军方", ["defense", "defence", "military", "navy", "国防", "防务", "海军"]),
    ("联合国/UNESCO", ["unesco", "united nations", "联合国", "非遗"]),
    ("环保/绿色转型", ["carbon", "climate", "pollution", "renewable", "环保", "绿色", "碳市场"]),
    ("教育/医疗民生", ["education", "healthcare", "hospital", "pension", "教育", "医疗", "社保", "养老"]),
    ("FTSE/股市", ["ftse", "msci", "vn-index", "vnindex", "hose", "股市"]),
    ("VND汇率/黄金", ["dong", "vnd", "exchange rate", "gold", "sjc", "越南盾", "汇率", "黄金"]),
    ("Vingroup/VinFast", ["vingroup", "vinfast"]),
    ("银行业/信用", ["banking", "bank", "novaland", "scb", "lpbank", "银行", "债券"]),
    ("河内/胡志明", ["hanoi", "ho chi minh", "hcmc", "河内", "胡志明"]),
]

# 默认越南术语表
VIETNAM_GLOSSARY = """
- Hanoi: 河内
- Ho Chi Minh City / HCMC / Saigon / Thu Thiem: 胡志明市 / 西贡 / 守添新区
- Da Nang / Hai Phong / Hung Yen / Phu Quoc / Ha Long / Hue: 岘港 / 海防 / 兴安省 / 富国岛 / 下龙 / 顺化
- Tô Lâm: 苏林（越共中央总书记）
- Lương Cường: 梁强（越南国家主席）
- Phạm Minh Chính / Lê Minh Hưng: 范明政 / 黎明兴（按原文职务如实翻译，勿自行改写头衔）
- Trần Thanh Mẫn: 陈青敏（越南国会主席）
- State Bank of Vietnam (SBV): 越南国家银行（越南央行）
- National Assembly (NA): 越南国会
- Ministry of National Defense (MND) / Vietnam People's Army (VPA): 越南国防部 / 越南人民军
- East Sea / South China Sea: 南海（原文写 East Sea 时可译为南海）
- ASEAN / CPTPP / EVFTA / APEC: 东盟 / 全面与进步跨太平洋伙伴关系协定 / 越欧自贸协定 / 亚太经合组织
- Credit Growth Quota / FOL / KRX / FTSE / MSCI: 信贷增长配额 / 外资持股上限 / 越南新证券清算系统 / 富时罗素 / 明晟
- HOSE / HNX / VN-Index / SJC: 胡志明证券交易所 / 河内交易所 / VN指数 / 西贡珠宝公司金条
- Net Zero 2050 / JETP: 2050年净零排放目标 / 公正能源转型伙伴关系
- UNESCO Intangible Cultural Heritage: 联合国教科文组织非物质文化遗产
- Vingroup / VinFast / FPT / Hoa Phat / Viettel / PetroVietnam / EVN / Novaland / Vietcombank: 越南核心龙头企业与国企
""".strip()

_VIETNAM_PROMPT_HINTS = (
    "全面覆盖越南 7 大国别领域：1) 政治（党政会议、政策法规、立法法治、政务改革与反腐治理）；"
    "2) 经济（宏观发展、产业制造、财税金融、银行信用、关税贸易与外资市场）；"
    "3) 文化（国家级文旅政策、文化艺术、非遗保护、重大体育赛事与文明建设）；"
    "4) 社会（教育医疗、养老社保、就业民生保障与重大公共安全）；"
    "5) 生态（环保治理、污染防治、资源保护、碳市场与绿色转型）；"
    "6) 对外外交（元首与高层交往、大国关系、东盟及多边合作）；"
    "7) 军事（国防政策、防务装备展、海防边防与国际防务安全）。"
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


def get_country_site_meta(country_code: str) -> Dict[str, Any]:
    """只读读取指定东盟国家的站点元数据（不修改全局 COUNTRY_CONFIG 状态）。"""
    code = (country_code or "vn").strip().lower()
    if code not in ASEAN_COUNTRY_MAP:
        raise ValueError(f"不支持的东盟国家代码: {country_code!r}")
    reg = ASEAN_COUNTRY_MAP[code]
    raw_settings = load_settings(get_country_paths(code)["settings"])
    site = raw_settings.get("site", {})
    currency = str(site.get("currency") or reg["currency"]).upper()
    fx_quote_mode = str(site.get("fx_quote_mode") or reg.get("fx_quote_mode") or "per_base")
    fx_source_label = str(site.get("fx_source_label") or ("Vietcombank" if code == "vn" else "OpenER 汇价"))
    tz_offset = float(site.get("tz_offset", 7))
    return {
        "code": code,
        "flag": str(site.get("flag") or reg["flag"]),
        "name_zh": str(site.get("country_zh") or reg["name_zh"]),
        "name_en": str(site.get("country_en") or reg["name_en"]),
        "title": str(site.get("title") or f"{reg['name_zh']}国别动态每日简报"),
        "title_en": str(site.get("title_en") or f"{reg['name_en'].upper()} DAILY BRIEFING"),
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
            "title": str(site.get("title") or f"{reg['name_zh']}国别动态每日简报"),
            "title_en": str(site.get("title_en") or f"{reg['name_en'].upper()} DAILY BRIEFING"),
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
    legacy_fold = {
        "political_gov": "politics",
        "policy_reg": "politics",
        "trade_fdi": "economy",
        "macro_market": "economy",
        "corp_credit": "economy",
    }
    folded_extra: Dict[str, List[str]] = {c: [] for c in CATEGORY_ORDER}
    for raw_k, kw_list in extra_cat.items():
        dst_k = raw_k if raw_k in folded_extra else legacy_fold.get(raw_k)
        if not dst_k or not isinstance(kw_list, list):
            continue
        folded_extra[dst_k].extend(kw_list)
    for cat in CATEGORY_ORDER:
        merged = list(_BASE_CATEGORY_KEYWORDS[cat])
        for kw in folded_extra.get(cat, []):
            k = str(kw).lower().strip()
            if k and k not in merged:
                merged.append(k)
        CATEGORY_KEYWORDS.setdefault(cat, [])[:] = merged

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
