"""全局配置：读取 config/settings.json（信源、站点、显示、过滤），并定义 5 维实证分类与关键词规则。

日常需要修改的内容（信源、网站标题、条数、屏蔽词）全部在 config/settings.json，
本文件中的分类关键词属于算法规则，一般无需改动。
"""

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List
from urllib.parse import quote, urlencode

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SETTINGS_PATH = Path(os.environ.get("BRIEF_SETTINGS", PROJECT_ROOT / "config" / "settings.json"))


@dataclass(frozen=True)
class NewsSource:
    id: str
    name: str
    url: str
    lang: str  # "zh" | "en" | "vi"
    category_hint: str  # 5 维之一或 "mixed"
    priority: int = 1
    requires_llm: bool = False  # 越文信源在开启 AI 后才启用
    strict_vietnam_filter: bool = False
    kind: str = "rss"  # rss | bing_news | google_news


def bing_news_url(query: str) -> str:
    """按时间倒序的 Bing News RSS 检索地址（返回真实原文链接 + 新闻配图）。"""
    return "https://www.bing.com/news/search?" + urlencode(
        {"q": query, "format": "rss", "qft": 'interval="7"+sortbydate="1"', "setlang": "en-US", "cc": "US", "mkt": "en-US"}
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


SETTINGS: Dict[str, Any] = load_settings()
SITE: Dict[str, Any] = SETTINGS.get("site", {})
DISPLAY: Dict[str, Any] = SETTINGS.get("display", {})
AI_SETTINGS: Dict[str, Any] = SETTINGS.get("ai", {})
FILTER_SETTINGS: Dict[str, Any] = SETTINGS.get("filters", {})

COUNTRY_CONFIG = {
    "name_zh": SITE.get("country_zh", "越南"),
    "name_en": SITE.get("country_en", "Vietnam"),
    "title": SITE.get("title", "越南金融实证政经简报"),
    "title_en": SITE.get("title_en", "VIETNAM EMPIRICAL FINANCE BRIEF"),
    "subtitle": SITE.get("subtitle", ""),
    "update_time_label": SITE.get("update_time_label", "每日 08:00 自动更新"),
    "footer_note": SITE.get("footer_note", ""),
}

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
        sources.append(
            NewsSource(
                id=sid,
                name=s.get("name", sid),
                url=url,
                lang=s.get("lang", "en"),
                category_hint=s.get("category_hint", "mixed"),
                priority=int(s.get("priority", 3)),
                requires_llm=bool(s.get("requires_ai", False)),
                strict_vietnam_filter=bool(s.get("vietnam_keyword_filter", False)),
                kind=stype,
            )
        )
    if not sources:
        raise SystemExit("[配置错误] settings.json 中没有任何启用的信源")
    return sources


SOURCES: List[NewsSource] = build_sources(SETTINGS)

# 金融实证 5 大研究维度元数据
CATEGORIES: Dict[str, Dict[str, str]] = {
    "policy_reg": {
        "label": "制度与监管",
        "full_label": "制度改革与金融监管",
        "en_kicker": "REGULATORY & POLICY SHOCK",
        "desc": "资本市场制度(FTSE/FOL/KRX)、央行信贷配额/利率、土地法/信贷法/财税立法",
        "color": "#1d4ed8",
        "bg": "#eff6ff",
        "border": "#bfdbfe",
    },
    "political_gov": {
        "label": "政局与反腐",
        "full_label": "政治人事、反腐与治理",
        "en_kicker": "POLITICAL ECONOMY & GOVERNANCE",
        "desc": "高层/省市人事更迭、反腐与政商关联冲击、部委精简与国企股份化",
        "color": "#991b1b",
        "bg": "#fef2f2",
        "border": "#fecaca",
    },
    "trade_fdi": {
        "label": "贸易与关税",
        "full_label": "国际贸易、关税与供应链",
        "en_kicker": "TRADE, TARIFFS & SUPPLY CHAIN",
        "desc": "美越关税/反倾销/转口审查、汇率操纵名单、FDI 与跨国产业链迁移",
        "color": "#9a3412",
        "bg": "#fff7ed",
        "border": "#fed7aa",
    },
    "macro_market": {
        "label": "宏观与摩擦",
        "full_label": "宏观数据与市场分割信号",
        "en_kicker": "MACRO & MARKET FRICTIONS",
        "desc": "GDP/CPI/PMI 公告、金价溢价、黑市/官方汇率价差、外资流向与主权评级",
        "color": "#0f5132",
        "bg": "#ecfdf5",
        "border": "#a7f3d0",
    },
    "corp_credit": {
        "label": "信用与银行",
        "full_label": "公司信用、银行坏账与治理",
        "en_kicker": "CORPORATE CREDIT & BANKING",
        "desc": "企业债违约/展期、地产债务处置、银行不良率 NPL/重组与龙头公司资本运作",
        "color": "#6b21a8",
        "bg": "#faf5ff",
        "border": "#e9d5ff",
    },
}

CATEGORY_ORDER = ["policy_reg", "trade_fdi", "macro_market", "political_gov", "corp_credit"]

# 越南相关性校验词
VIETNAM_KEYWORDS = [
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

# 严格剔除的噪音（软广、行情报价页、体育娱乐、薪酬八卦、节假日攻略、越语生活花边）
HARD_NOISE_KEYWORDS = [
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
LOW_QUALITY_PUBLISHERS = [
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
    "reshuffle", "ftse", "msci", "credit", "export", "supply chain",
]

# 5 维实证分类关键词表
CATEGORY_KEYWORDS: Dict[str, List[str]] = {
    "policy_reg": [
        "law", "amend", "amends law", "decree", "regulation", "rule", "rules",
        "trading rules", "foreign investors", "permit", "ifc", "financial center", "financial centre",
        "sbv", "state bank", "central bank", "interest rate", "credit growth",
        "credit quota", "ftse", "msci", "prefunding", "krx", "foreign ownership limit", "foreign ownership",
        "national assembly", "parliament", "legislation", "tax", "work permit",
        "land clearance", "land expropriation", "land law", "banking ai rules", "policy",
        "electricity market", "data hub", "tài sản mã hóa", "thủy điện", "quy định", "nghị định", "pin lưu trữ",
        "央行", "利率", "立法", "法令", "监管", "死刑", "改革", "政策", "新规",
        "土地法", "信贷", "税", "证监会", "预资金", "外资持股", "国会", "法案",
    ],
    "political_gov": [
        "to lam", "politburo", "anti-corruption", "corruption", "reshuffle",
        "personnel", "minister", "party chief", "general secretary", "communist party",
        "governance", "equitization", "soe", "state-owned", "restructuring",
        "administrative", "merger", "province", "where is to lam taking",
        "flawed", "accountability", "ordered to vouch",
        "苏林", "反腐", "人事", "政治局", "书记", "部长", "行政改革", "精简",
        "国企", "私有化", "股份化", "中央", "治理", "政局", "视察",
    ],
    "trade_fdi": [
        "tariff", "tariffs", "trade deal", "trade war", "anti-dumping", "transshipment",
        "overcapacity", "export", "exports", "import", "customs", "origin", "fdi",
        "foreign direct investment", "supply chain", "semiconductor", "manufacturing",
        "plant", "factory", "jv", "joint venture", "autos", "chip", "robotics",
        "industrial cluster", "industrial park", "wind power", "energy cooperation",
        "cptpp", "evfta", "wto", "market economy", "us-vietnam", "clothing, footwear",
        "关税", "贸易", "出口", "进口", "反倾销", "转口", "原产地", "外资", "投资",
        "奇瑞", "半导体", "高科技", "产业链", "供应链", "制造", "工业园", "协定", "风电",
    ],
    "macro_market": [
        "gdp", "grdp", "cpi", "inflation", "pmi", "gso", "economic growth", "growth", "pct",
        "resilience", "ipo", "gold", "gold prices", "sjc", "dollar", "dong", "vnd", "black market",
        "exchange rate", "fx", "vn-index", "vnindex", "stock market", "equities",
        "overweight", "jpmorgan", "moody", "fitch", "s&p", "rating", "upgrade",
        "sovereign", "yield", "foreign inflow", "foreign outflow", "per capita",
        "lãi suất", "giá xăng", "kinh tế",
        "经济", "增长", "通胀", "金价", "黄金", "美元", "越南盾", "汇率", "黑市",
        "股市", "vn指数", "摩根大通", "穆迪", "标普", "惠誉", "评级", "超配", "宏观",
    ],
    "corp_credit": [
        "bond", "corporate bond", "default", "debt", "bad debt", "npl", "restructure",
        "divest", "divests", "bank", "banking", "scb", "van thinh phat", "truong my lan",
        "novaland", "vingroup", "vinfast", "fpt", "hoa phat", "masan", "vietcombank",
        "techcombank", "bidv", "developer", "real estate", "property", "liquidity",
        "land auction", "auction", "m&a", "acquisition", "stake", "loan", "credit risk", "treasury",
        "chia tiền", "cổ tức", "tổng giám đốc", "trái phiếu",
        "违约", "展期", "企业债", "地产债", "坏账", "不良贷款", "银行", "重组",
        "并购", "股权", "剥离", "融资", "房企", "上市公司", "财报", "破产",
    ],
}

# 高冲击候选信号词（准自然实验 / 事件研究高概率候选）
HIGH_SHOCK_SIGNALS = [
    "tariff", "tariffs", "35%", "20%", "trade deal", "amends law", "decree",
    "rules take effect", "central bank", "sbv", "interest rate", "credit growth",
    "ftse", "msci", "upgrade", "downgrade", "rating", "overweight", "moody", "jpmorgan",
    "default", "divests", "anti-corruption", "reshuffle", "black market", "gold",
    "10%", "gdp", "grdp", "74%", "死刑", "上调", "下调", "超配", "评级", "关税",
    "改革", "投资", "半导体", "cptpp", "违约", "央行",
]

# 简单情绪词典（无 LLM 时的兜底倾向打分）
POSITIVE_SIGNALS = [
    "upgrade", "overweight", "surpass", "surge", "growth", "deal", "expand",
    "speed", "rally", "rise", "boost", "approve", "上调", "超配", "激增",
    "增长", "上涨", "鼓励", "扩大", "积极", "翻一番", "合作",
]
NEGATIVE_SIGNALS = [
    "tariff", "threaten", "hit", "default", "bad debt", "npl", "dip", "slips",
    "fall", "drop", "crackdown", "arrest", "probe", "warning", "risk", "downgrade",
    "under pressure", "divests", "delay", "下调", "违约", "风险", "下跌", "回落",
    "走弱", "承压", "反腐", "调查", "处罚", "萎缩", "关税",
]

# 关键实证主体提取表（用于卡片实体标签 + CSV 事件底表）
ENTITY_PATTERNS = [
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

# 喂给大模型的金融实证专用越南术语表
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


# ---- 合并 settings.json 中的自定义过滤规则 ----
HARD_NOISE_KEYWORDS = HARD_NOISE_KEYWORDS + [str(x).lower() for x in FILTER_SETTINGS.get("extra_noise_keywords", []) if str(x).strip()]
LOW_QUALITY_PUBLISHERS = LOW_QUALITY_PUBLISHERS + [str(x).lower() for x in FILTER_SETTINGS.get("blocked_publishers", []) if str(x).strip()]
