"""金融实证版加工层：5 维实证分类、冲击识别、情绪打分、实体抽取与中文两行精炼总结。"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from config import (
    AI_SETTINGS,
    CATEGORIES,
    CATEGORY_KEYWORDS,
    COUNTRY_CONFIG,
    ENTITY_PATTERNS,
    HIGH_SHOCK_SIGNALS,
    NEGATIVE_SIGNALS,
    POSITIVE_SIGNALS,
    PROTOCOL_DIPLOMACY_KEYWORDS,
    SUBSTANTIVE_KEEP_KEYWORDS,
    get_country_glossary,
    get_prompt_scope_hints,
)


def load_dotenv(env_path: Path) -> None:
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = val


def get_llm_config() -> Optional[Dict[str, Any]]:
    """检测可用的 OpenAI 兼容大模型（支持单密钥零配置自动识别免费与低成本接口）。"""
    llm_key = os.environ.get("LLM_API_KEY", "").strip()
    base_url = os.environ.get("LLM_BASE_URL", "").strip()
    model = os.environ.get("LLM_MODEL", "").strip()
    max_items = int(AI_SETTINGS.get("max_items_per_run", 96))

    # 1. 显式指定了 LLM_API_KEY + LLM_BASE_URL（自定义接口）
    if llm_key and base_url:
        low_url = base_url.lower()
        if "siliconflow" in low_url:
            return {
                "api_key": llm_key,
                "base_url": base_url.rstrip("/"),
                "model": model or "Qwen/Qwen2.5-7B-Instruct",
                "provider": "SiliconFlow (免费模型)",
                "min_interval": 1.2,
                "max_items": max_items,
                "batch_size": 4,
            }
        return {
            "api_key": llm_key,
            "base_url": base_url.rstrip("/"),
            "model": model or "gpt-4o-mini",
            "provider": "自定义接口",
            "min_interval": 0.0,
            "max_items": max_items,
            "batch_size": 4,
        }

    # 2. Google Gemini 免费版（AI Studio，Key 以 AIza 开头或设置 GEMINI_API_KEY）
    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip() or (llm_key if llm_key.startswith("AIza") else "")
    if gemini_key:
        return {
            "api_key": gemini_key,
            "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
            "model": model or AI_SETTINGS.get("default_gemini_model", "gemini-flash-latest"),
            "provider": "Google Gemini (Free)",
            "min_interval": 5.5,  # 控制在 10–15 RPM 免费限速以内
            "max_items": max_items,
            "batch_size": 6,
        }

    # 3. 硅基流动 SiliconFlow 免费模型（国内手机号注册免绑卡）
    sf_key = os.environ.get("SILICONFLOW_API_KEY", "").strip()
    if sf_key:
        return {
            "api_key": sf_key,
            "base_url": (base_url or "https://api.siliconflow.cn/v1").rstrip("/"),
            "model": model or "Qwen/Qwen2.5-7B-Instruct",
            "provider": "SiliconFlow (免费模型)",
            "min_interval": 1.2,
            "max_items": max_items,
            "batch_size": 4,
        }

    # 4. Groq 免费版（Key 以 gsk_ 开头或设置 GROQ_API_KEY）
    groq_key = os.environ.get("GROQ_API_KEY", "").strip() or (llm_key if llm_key.startswith("gsk_") else "")
    if groq_key:
        return {
            "api_key": groq_key,
            "base_url": "https://api.groq.com/openai/v1",
            "model": model or "llama-3.3-70b-versatile",
            "provider": "Groq (Free)",
            "min_interval": 3.5,
            "max_items": max_items,
            "batch_size": 6,
        }

    # 5. OpenRouter 免费模型（Key 以 sk-or- 开头或设置 OPENROUTER_API_KEY）
    or_key = os.environ.get("OPENROUTER_API_KEY", "").strip() or (llm_key if llm_key.startswith("sk-or-") else "")
    if or_key:
        return {
            "api_key": or_key,
            "base_url": "https://openrouter.ai/api/v1",
            "model": model or "meta-llama/llama-3.3-70b-instruct:free",
            "provider": "OpenRouter",
            "min_interval": 3.5,
            "max_items": min(max_items, 80),
            "batch_size": 6,
        }

    # 6. 其他低成本/付费 OpenAI 兼容接口与本地 Ollama
    deepseek_key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if deepseek_key:
        return {
            "api_key": deepseek_key,
            "base_url": (base_url or "https://api.deepseek.com/v1").rstrip("/"),
            "model": model or "deepseek-chat",
            "provider": "DeepSeek",
            "min_interval": 0.0,
            "max_items": max_items,
            "batch_size": 6,
        }

    dashscope_key = os.environ.get("DASHSCOPE_API_KEY", "").strip()
    if dashscope_key:
        return {
            "api_key": dashscope_key,
            "base_url": (base_url or "https://dashscope.aliyuncs.com/compatible-mode/v1").rstrip("/"),
            "model": model or "qwen-plus",
            "provider": "通义千问 DashScope",
            "min_interval": 0.0,
            "max_items": max_items,
            "batch_size": 6,
        }

    openai_key = os.environ.get("OPENAI_API_KEY", "").strip() or llm_key
    if openai_key:
        return {
            "api_key": openai_key,
            "base_url": (base_url or "https://api.openai.com/v1").rstrip("/"),
            "model": model or "gpt-4o-mini",
            "provider": "OpenAI",
            "min_interval": 0.0,
            "max_items": max_items,
            "batch_size": 6,
        }

    if base_url and ("localhost" in base_url or "127.0.0.1" in base_url):
        return {
            "api_key": "ollama",
            "base_url": base_url.rstrip("/"),
            "model": model or "qwen2.5:7b",
            "provider": "本地 Ollama",
            "min_interval": 0.0,
            "max_items": max_items,
            "batch_size": 6,
        }

    return None


def _trim_text(text: str, max_chars: int) -> str:
    text = re.sub(r"\s+", " ", (text or "")).strip()
    if len(text) <= max_chars:
        return text
    cut = text[:max_chars]
    for sep in ("。", "；", ". ", "，", ", ", " "):
        idx = cut.rfind(sep)
        if idx >= int(max_chars * 0.6):
            return cut[: idx + (1 if sep in ("。", "；") else 0)].rstrip(" ，,;；") + ("…" if sep != "。" else "")
    return cut.rstrip() + "…"


def _extract_entities(blob: str) -> List[str]:
    found = [label for label, kws in ENTITY_PATTERNS if any(k in blob for k in kws)]
    return found[:3]


def _classify_empirical_heuristic(article: Dict[str, Any]) -> Tuple[bool, str, int, str, str, float, bool, List[str]]:
    title_low = article["raw_title"].lower()
    desc_low = (article["raw_summary"] or "").lower()
    blob = f"{title_low} {desc_low}"

    # 二次纯礼宾贺电兜底过滤（仅拦截无实质内容的贺电/献花，保留实质双多边外交会谈）
    if any(re.search(pat, title_low) for pat in PROTOCOL_DIPLOMACY_KEYWORDS):
        if not any(kw in title_low for kw in SUBSTANTIVE_KEEP_KEYWORDS):
            return False, "diplomacy", 1, "low", "neutral", 0.0, False, []

    scores: Dict[str, int] = {}
    for cat, kws in CATEGORY_KEYWORDS.items():
        scores[cat] = sum(2 for kw in kws if kw in title_low) + sum(1 for kw in kws if kw in desc_low)

    hint = article.get("category_hint", "mixed")
    if hint in scores:
        scores[hint] += 2

    # 精确规则纠偏（7 大国别领域跨东盟高置信特征）
    if any(k in title_low for k in ["defense", "defence", "military", "navy", "submarine", "howitzer", "coast guard", "defense expo", "quốc phòng", "quân sự", "国防", "军事", "防务", "海军", "军队"]):
        scores["military"] += 5
    if any(k in title_low for k in ["diplomacy", "foreign minister", "strategic partnership", "bilateral", "holds talks", "state visit", "official visit", "ambassador", "asean summit", "ngoại giao", "外交", "双边", "会谈", "出访", "访越", "战略伙伴"]):
        scores["diplomacy"] += 5
    if any(k in title_low for k in ["pollution", "emissions", "carbon market", "net zero", "climate change", "biodiversity", "forestry", "environmental", "môi trường", "ô nhiễm", "环保", "污染", "生态", "碳市场", "绿色发展", "气候"]):
        scores["ecology"] += 5
    if any(k in title_low for k in ["unesco", "intangible heritage", "heritage", "cultural", "museum", "film festival", "tourism", "sea games", "văn hóa", "di sản", "非遗", "文旅", "文化", "体育", "文明建设"]):
        scores["culture"] += 5
    if any(k in title_low for k in ["education", "university", "school", "healthcare", "hospital", "pension", "retirement", "social security", "food safety", "public safety", "giáo dục", "y tế", "教育", "医疗", "养老", "退休", "社保", "民生", "公共安全"]):
        scores["society"] += 5
    if any(k in title_low for k in ["to lam", "prabowo", "anutin", "anwar", "lawrence wong", "marcos", "duterte", "hun manet", "min aung hlaing", "anti-corruption", "politburo", "reshuffle", "impeachment", "national assembly", "amends law", "land law", "decree", "quốc hội", "苏林", "反腐", "弹劾", "政治局", "国会", "立法", "法治"]):
        scores["politics"] += 4
    if any(k in title_low for k in ["tariff", "trade deal", "anti-dumping", "fdi", "gdp", "grdp", "cpi", "sbv", "central bank", "bank indonesia", "bank of thailand", "bank negara", "monetary authority", "bangko sentral", "interest rate", "credit growth", "bond", "sukuk", "npl", "bad debt", "novaland", "vingroup", "gold", "dong", "rupiah", "baht", "ringgit", "peso", "vn-index", "moody", "fitch", "关税", "央行", "汇率", "外资", "银行", "财税", "股市", "经济"]):
        scores["economy"] += 4

    best_cat = max(scores, key=lambda c: scores[c])
    if scores[best_cat] == 0:
        best_cat = hint if hint in scores else "economy"

    # 冲击等级识别（事件研究/准自然实验候选度）
    shock_hits = sum(1 for kw in HIGH_SHOCK_SIGNALS if kw in blob)
    tier1_source = article.get("source_name") in {"Bloomberg", "Reuters", "FT", "Nikkei Asia", "The Diplomat"}
    if shock_hits >= 2 or (shock_hits >= 1 and tier1_source):
        shock_level = "high"
        importance = 5
    elif shock_hits == 1 or tier1_source:
        shock_level = "medium"
        importance = 4
    else:
        shock_level = "low"
        importance = 3

    # 情绪打分（-1.0 ~ +1.0）
    pos = sum(1 for kw in POSITIVE_SIGNALS if kw in blob)
    neg = sum(1 for kw in NEGATIVE_SIGNALS if kw in blob)
    if pos > neg:
        sentiment = "positive"
        sentiment_score = min(1.0, 0.35 + 0.2 * (pos - neg))
    elif neg > pos:
        sentiment = "negative"
        sentiment_score = max(-1.0, -0.35 - 0.2 * (neg - pos))
    else:
        sentiment = "neutral"
        sentiment_score = 0.0

    policy_flag = best_cat in ("politics", "diplomacy") or any(
        k in blob for k in ["law", "decree", "tariff", "central bank", "sbv", "rules", "reform", "policy", "resolution", "法案", "改革", "关税", "政策", "央行", "决议"]
    )
    entities = _extract_entities(blob)
    return True, best_cat, importance, shock_level, sentiment, sentiment_score, policy_flag, entities


def process_heuristic(article: Dict[str, Any]) -> Dict[str, Any]:
    is_rel, cat, imp, shock, sent, sent_score, pol_flag, entities = _classify_empirical_heuristic(article)

    raw_title = re.sub(r"\s+", " ", article["raw_title"]).strip()
    raw_summary = re.sub(r"\s+", " ", article["raw_summary"]).strip()
    is_zh = article.get("lang") == "zh"

    title = _trim_text(raw_title, 38 if is_zh else 88)
    cat_meta = CATEGORIES[cat]

    if raw_summary:
        summary = _trim_text(raw_summary, 78 if is_zh else 150)
    else:
        entity_str = f"涉及 {' / '.join(entities[:2])}，" if entities else ""
        shock_hint = "具备潜在外生冲击/事件研究关注价值，" if shock == "high" else ""
        summary = f"【{cat_meta['full_label']}】来自 {article['source_name']} 的定向监测线索：{entity_str}{shock_hint}点击可直达原文核查细节。"

    tags = entities[:2] if entities else [cat_meta["label"]]

    return {
        "mode": "heuristic",
        "is_relevant": is_rel,
        "category": cat,
        "title": title,
        "summary": summary,
        "importance": imp,
        "tags": tags,
        "shock_level": shock,
        "sentiment": sent,
        "sentiment_score": sent_score,
        "policy_flag": pol_flag,
        "entities": entities,
    }


_EN_WORD_NUMS = {
    "one": "1", "two": "2", "three": "3", "four": "4", "five": "5",
    "six": "6", "seven": "7", "eight": "8", "nine": "9", "ten": "10",
    "eleven": "11", "twelve": "12", "first": "1", "second": "2", "third": "3",
}


def _norm_num(tok: str) -> str:
    tok = tok.strip()
    if "." in tok:
        tok = tok.rstrip("0").rstrip(".")
    return tok.lstrip("0") or "0"


def _normalize_amounts(text):
    text = re.sub(r"(?<=\d)\.(?=\d{3}(?:[.,]\d|[^\d]|$))", "", text)
    text = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", text)
    text = re.sub(r"(?<=\d),(?=\d{1,2}(?!\d))", ".", text)
    return re.sub(r"(?<=\d)-(?=(?:million|billion|trillion)\b)", " ", text, flags=re.I)


def _wrong_scale(text, source):
    """Catch a foreign amount copied unchanged before 亿, e.g. P80 billion → 80亿."""
    src = _normalize_amounts(source)
    billions = {float(v) for v in re.findall(r"(\d+(?:\.\d+)?)\s*(?:billion|bn|bil|miliar)\b", src, re.I)}
    for v in re.findall(r"(\d+(?:\.\d+)?)亿", text):
        if float(v) in billions and float(v)/10 not in billions and v+"亿" not in source:
            return True
    return False


def _extract_grounded_numbers(source_text: str, published_at: str = "") -> set:
    """从原文标题、简介/正文与发布日期中提取可溯源的数字集合（含中英文万/亿单位换算）。"""
    src = f"{source_text or ''} {(published_at or '')[:10]}"
    # 印尼语及越南语使用小数逗号，中文量词紧邻数字时不能依赖单词边界。
    normalized = _normalize_amounts(src)

    allowed = set()
    for m in re.finditer(r"\d+(?:\.\d+)?", normalized):
        raw = m.group(0)
        n = _norm_num(raw)
        allowed.add(n)
        try:
            val = float(raw)
        except ValueError:
            continue
        # 常见中英文单位换算：30,000 -> 3万；120,000 -> 12万；14.4m -> 1440万；25bn -> 250亿
        if val >= 10000:
            allowed.add(_norm_num(f"{val / 10000:.4f}"))
        if val >= 1000:
            allowed.add(_norm_num(f"{val / 1000:.4f}"))
        # 小数取整近似（如 10.26% -> 10%）
        allowed.add(str(int(val)))
        allowed.add(str(round(val)))

    # 显式 million/billion/trillion 与中文万/亿换算
    for m in re.finditer(r"(\d+(?:\.\d+)?)\s*(million|juta|mn|m\b|billion|miliar|bil\b|bn|b\b|trillion|triliun|tn)", normalized, flags=re.I):
        val = float(m.group(1))
        unit = m.group(2).lower()
        if unit in ("million", "juta", "mn", "m"):
            allowed.add(_norm_num(f"{val * 100:.2f}"))  # 万
            allowed.add(_norm_num(f"{val / 100:.4f}"))  # 亿
        elif unit in ("billion", "miliar", "bil", "bn", "b"):
            allowed.add(_norm_num(f"{val * 10:.2f}"))  # 亿
            allowed.add(_norm_num(f"{val * 100000:.0f}"))
        elif unit in ("trillion", "triliun", "tn"):
            allowed.add(_norm_num(f"{val:.2f}"))  # 万亿

    low = src.lower()
    for w, d in _EN_WORD_NUMS.items():
        if re.search(rf"\b{w}\b", low):
            allowed.add(d)
    # 英文月份缩写映射到数字月份（Nov -> 11）
    months = {"jan": "1", "feb": "2", "mar": "3", "apr": "4", "may": "5", "jun": "6",
              "jul": "7", "aug": "8", "sep": "9", "oct": "10", "nov": "11", "dec": "12"}
    for mname, mnum in months.items():
        if re.search(rf"\b{mname}[a-z]*\b", low):
            allowed.add(mnum)
    return allowed


def _find_ungrounded_numbers(summary: str, allowed: set) -> List[str]:
    """检测中文摘要里所有无法在原文数字集合中找到依据的数字/百分比。"""
    cleaned = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", summary or "")
    bad: List[str] = []
    for m in re.finditer(r"(\d+(?:\.\d+)?)(%?)", cleaned):
        raw, pct = m.group(1), m.group(2)
        n = _norm_num(raw)
        # 单位数非百分比（如“5大支柱”“2大方向”）放行；凡 >=2 位、带小数、或带百分号必须溯源
        if not pct and "." not in raw and len(n) < 2:
            continue
        if n not in allowed:
            bad.append(raw + pct)
    return bad


def verify_and_clean_numbers(
    summary_zh: str,
    source_text: str,
    published_at: str = "",
    fallback_title: str = "",
) -> Tuple[str, bool]:
    """数字核对与清洗：剔除原文中不存在的编造日期或统计数字，返回 (清洗后摘要, 是否100%可溯源)。"""
    text = (summary_zh or "").strip()
    if _wrong_scale(text, source_text):
        return "", False
    if not text:
        return text, True
    allowed = _extract_grounded_numbers(source_text, published_at)
    bad = _find_ungrounded_numbers(text, allowed)
    if not bad:
        return text, True

    # 1. 优先剔除模型常顺手编造的“YYYY年M月D日 / M月D日”时间前缀
    def _strip_bad_date(match: re.Match) -> str:
        chunk = match.group(0)
        return "" if _find_ungrounded_numbers(chunk, allowed) else chunk

    cleaned = re.sub(r"(?:于|截至|在)?\d{4}年\d{1,2}月\d{1,2}日(?:起)?", _strip_bad_date, text)
    cleaned = re.sub(r"(?:于|截至|在)?\d{1,2}月\d{1,2}日(?:起)?", _strip_bad_date, cleaned)
    cleaned = re.sub(r"^[,，、；;\s]+", "", cleaned).strip()
    if not _find_ungrounded_numbers(cleaned, allowed) and len(cleaned) >= 12:
        return cleaned, True

    # 2. 按分句剔除含未溯源数字的句子
    clauses = [c.strip() for c in re.split(r"[。；;]", cleaned) if c.strip()]
    safe_clauses = [c for c in clauses if not _find_ungrounded_numbers(c, allowed)]
    if safe_clauses:
        rebuilt = "。".join(safe_clauses) + "。"
        if len(rebuilt) >= 14 and not _find_ungrounded_numbers(rebuilt, allowed):
            return rebuilt, True

    # 无可验证的分句时留空，待正文补全后再提取。
    return "", True


def _call_llm_batch(cfg: Dict[str, str], batch: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    payload_items = []
    for idx, a in enumerate(batch):
        _, rule_cat, _, _, _, _, _, _ = _classify_empirical_heuristic(a)
        detail = (a.get("body_text") or a.get("raw_summary") or "").strip()
        combined = a["raw_title"].strip()
        if detail and detail[:30].lower() not in combined.lower():
            combined = f"{combined} — {detail[:650]}"
        payload_items.append(
            {
                "idx": idx,
                "source": a["source_name"],
                "lang": a["lang"],
                "rule_hint": rule_cat,
                "text": combined[:850],
            }
        )

    country_zh = COUNTRY_CONFIG.get("name_zh", "越南")
    country_en = COUNTRY_CONFIG.get("name_en", "Vietnam")
    glossary = get_country_glossary()
    scope_hints = get_prompt_scope_hints()

    system_prompt = f"""你是面向政企与研究机构的{country_zh}（{country_en}）国别动态高级情报分析师，负责编发《{country_zh}国别动态每日简报》。
请对输入的 articles 数组（共 N 条，idx 为 0..N-1）逐条处理并输出合法 JSON。

本国追踪聚焦：{scope_hints}

硬性要求：
1. 输入有 N 条，输出 items 数组必须原样返回全部 N 条且 idx 与输入一一对应，严禁漏掉或省略任何一条！
2. 处理顺序（先翻译、再判断相关性，严禁跳过翻译）：
   - 先为每一条写出 `title_zh`（14–28 字中文结论标题，不带媒体名）和 `summary_zh`（40–75 字中文事实总结，**严禁编造原文未出现的任何数字、百分比、金额或日期**）。标题交代事件，摘要直接给出标题没有的事实，优先写具体对象、基数与变化、实施条件、时间、地点或下一步。保留消息归属和预测语气。禁止重复标题、空泛影响或提示查阅原文。只有原始标题时将其中的不同事实分配到标题和摘要；只有单一事实时摘要留空。所有条目都必须填写 `title_zh`（哪怕最终判为无关）。
   - 再判断 `is_relevant`：**默认设为 `true`**。凡涉及{country_zh}本国实质性的以下 7 大领域动态均设为 `true`：
     * 政治：党政会议、政策法规、立法法治、政务体制改革、人事任免与反腐治理；
     * 经济：宏观发展、产业制造、财税金融、银行与企业信用、对外贸易关税、FDI 与资本市场；
     * 文化：国家级文旅政策与规划、文化艺术、非遗申遗与保护、重大国际/国家级体育赛事与文明建设；
     * 社会：教育科研改革、医疗卫生政策、养老社保、就业工资、民生保障与重大公共安全/防灾；
     * 生态：环境保护、大气与水污染治理、森林与资源保护、气候变化、碳市场与绿色低碳转型；
     * 对外外交：元首与高层出访会晤、双多边战略合作、东盟/国际组织交往与涉外条约；
     * 军事：国防政策、军队现代化、国际防务展与军工装备、海防边防与国际防务合作。
   - **仅当明确命中以下 5 类噪音之一时**，才设为 `is_relevant = false` 并用 4–10 字填写 `reject_reason`：
     1) 纯外事礼宾贺电/敬献花篮（无任何实质会谈、合作议题或协议）；
     2) 娱乐八卦、明星网红、美食菜谱、星座攻略、普通海外俱乐部足球比分或博彩赔率；
     3) 孤立的零星地方交通事故、普通邻里纠纷或无全国性公共安全/政策意义的琐碎社会花边；
     4) 商业软广、企业品牌营销通稿、纯行情报价页或未涉及{country_zh}监管的国际金价/币价纯技术面猜测；
     5) 与{country_zh}无直接关系的纯外国新闻或外国人物传记/讣告（即便由本地媒体编译转载，只要未直接涉及{country_zh}本国政策、经济、外交、社会或企业，一律设为 false）。
3. category 必须从以下 7 个代码中精确 7 选 1（优先根据语义归类，语义模糊时参考 `rule_hint`）：
   - "politics"（政治：党政会议、政策、法治、政务、治理、反腐、人事）
   - "economy"（经济：发展、产业、财税、金融、贸易、市场、外资、银行与企业）
   - "culture"（文化：文旅、文艺、非遗、体育、文明建设）
   - "society"（社会：教育、医疗、养老、就业、民生保障、公共安全）
   - "ecology"（生态：环保、污染治理、资源保护、绿色发展、气候与新能源环保）
   - "diplomacy"（对外外交：国际交往、元首/高官会晤、双多边合作、东盟与国际组织）
   - "military"（军事：国防、军事、防务展、海空军与边海防安全）
4. shock_level：国家级重大新政、高层重要人事/反腐、重大关税/经济指标、元首级外交突破或重大国防安全动态标 "high"；一般重要动态标 "medium"；常规动态标 "low"。
5. 专有名词参考术语表：
{glossary}

只输出合法 JSON：
{{"items": [{{"idx": 0, "title_zh": "...", "summary_zh": "...", "is_relevant": true, "reject_reason": "", "category": "economy", "importance": 4, "shock_level": "high|medium|low", "sentiment": "positive|neutral|negative", "sentiment_score": 0.3, "policy_flag": true, "entities": ["..."]}}]}}
"""

    body = {
        "model": cfg["model"],
        "temperature": 0.1,
        "max_tokens": 1800,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": json.dumps({"articles": payload_items}, ensure_ascii=False)},
        ],
    }

    url = f"{cfg['base_url']}/chat/completions"

    def _post(req_body: Dict[str, Any]) -> Dict[str, Any]:
        req = urllib.request.Request(
            url,
            data=json.dumps(req_body).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {cfg['api_key']}",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=50) as resp:
            return json.loads(resp.read().decode("utf-8"))

    try:
        raw = _post(body)
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="ignore")[:300]
        err_low = err_body.lower()
        if e.code == 400 and ("response_format" in err_low or "json" in err_low):
            body.pop("response_format", None)
            raw = _post(body)
        else:
            raise RuntimeError(f"LLM API HTTP {e.code}: {err_body}") from e

    if not isinstance(raw, dict) or not raw.get("choices"):
        raise RuntimeError(f"LLM API 返回非预期结构: {str(raw)[:200]}")

    content = raw["choices"][0]["message"]["content"].strip()
    content = re.sub(r"^```(?:json)?\s*|\s*```$", "", content, flags=re.S).strip()
    parsed = json.loads(content)
    if isinstance(parsed, dict):
        raw_items = parsed.get("items")
        if isinstance(raw_items, list):
            items = raw_items
        elif any(k in parsed for k in ("idx", "id", "title_zh")):
            items = [parsed]
        else:
            items = [v for v in parsed.values() if isinstance(v, dict)]
    elif isinstance(parsed, list):
        items = parsed
    else:
        items = []

    mapped: Dict[str, Dict[str, Any]] = {}
    valid_cats = set(CATEGORIES.keys())
    for pos, entry in enumerate(items):
        if not isinstance(entry, dict):
            continue
        # 优先按整数 idx 精准回映原 article_id，兼容旧 id 字段
        target_article = None
        if "idx" in entry:
            try:
                i = int(entry["idx"])
                if 0 <= i < len(batch):
                    target_article = batch[i]
            except (TypeError, ValueError):
                pass
        if target_article is None and entry.get("id"):
            eid = str(entry["id"]).strip()
            target_article = next((a for a in batch if a["id"] == eid), None)
        if target_article is None and pos < len(batch) and len(items) == len(batch):
            target_article = batch[pos]
        if target_article is None:
            continue

        aid = target_article["id"]
        cat = entry.get("category", "economy")
        if cat not in valid_cats:
            cat = _classify_empirical_heuristic(target_article)[1]
        shock = entry.get("shock_level", "low")
        if shock not in ("high", "medium", "low"):
            shock = "low"
        sent = entry.get("sentiment", "neutral")
        if sent not in ("positive", "neutral", "negative"):
            sent = "neutral"
        entities = [str(x).strip() for x in (entry.get("entities") or [])[:3] if str(x).strip()]
        raw_rel = entry.get("is_relevant", True)
        if isinstance(raw_rel, str):
            is_rel = raw_rel.strip().lower() not in ("false", "0", "no")
        else:
            is_rel = bool(raw_rel)
        title_zh = str(entry.get("title_zh") or "").strip()
        summary_zh = str(entry.get("summary_zh") or "").strip()

        source_text = f"{target_article.get('raw_title', '')} {target_article.get('raw_summary', '')} {target_article.get('body_text', '')}"
        if is_rel and summary_zh:
            summary_zh, num_ok = verify_and_clean_numbers(
                summary_zh,
                source_text,
                published_at=target_article.get("published_at", ""),
                fallback_title=title_zh,
            )
        else:
            num_ok = True

        mapped[aid] = {
            "mode": "llm",
            "is_relevant": is_rel,
            "category": cat,
            "title": title_zh,
            "summary": summary_zh,
            "importance": int(entry.get("importance") or 3),
            "tags": entities[:2] or [CATEGORIES[cat]["label"]],
            "shock_level": shock,
            "sentiment": sent,
            "sentiment_score": max(-1.0, min(1.0, float(entry.get("sentiment_score") or 0.0))),
            "policy_flag": bool(entry.get("policy_flag", False)),
            "entities": entities,
            "numeric_verified": num_ok,
        }
    return mapped


def _is_valid_llm_item(item: Optional[Dict[str, Any]], article: Dict[str, Any]) -> bool:
    if not item:
        return False
    if not item.get("is_relevant", True):
        return True
    title = (item.get("title") or "").strip()
    if not title:
        return False
    if _wrong_scale(title, " ".join(article.get(k) or "" for k in ("raw_title", "raw_summary", "body_text"))):
        return False
    # 非中文来源若模型未译成中文，视为无效并触发单条重试
    if not re.search(r"[\u4e00-\u9fff]", title):
        return False
    return True


def summarize_articles(
    articles: List[Dict[str, Any]],
    llm_cfg: Optional[Dict[str, Any]] = None,
    batch_size: Optional[int] = None,
) -> Dict[str, Dict[str, Any]]:
    results: Dict[str, Dict[str, Any]] = {}
    if not articles:
        return results

    if not llm_cfg:
        for a in articles:
            results[a["id"]] = process_heuristic(a)
        return results

    bs = batch_size or int(llm_cfg.get("batch_size", 6))
    min_interval = float(llm_cfg.get("min_interval", 0.0))
    llm_quota_left = int(llm_cfg.get("max_items", 120))
    llm_disabled = False
    last_call = 0.0
    fatal_markers = (
        "429", "RateLimit", "RESOURCE_EXHAUSTED", "quota",
        "401", "403", "API key", "INVALID_ARGUMENT", "model_not_found", "Model Not Found",
    )
    retry_singles: List[Dict[str, Any]] = []

    for i in range(0, len(articles), bs):
        batch = articles[i : i + bs]
        if llm_disabled or llm_quota_left <= 0:
            # 超出本次 AI 额度：先用规则兜底，下一次运行会自动继续用 AI 补齐中文
            for a in batch:
                results[a["id"]] = process_heuristic(a)
            continue

        wait = min_interval - (time.time() - last_call)
        if wait > 0:
            time.sleep(wait)

        batch_res = None
        last_err = None
        for attempt in range(2):
            try:
                last_call = time.time()
                batch_res = _call_llm_batch(llm_cfg, batch)
                break
            except Exception as e:
                last_err = e
                msg = str(e)
                is_rate_limit = "429" in msg or "RateLimit" in msg or "RESOURCE_EXHAUSTED" in msg
                is_auth_fatal = any(m.lower() in msg.lower() for m in ("401", "403", "API key", "INVALID_ARGUMENT", "model_not_found", "Model Not Found"))
                if is_auth_fatal:
                    break
                if attempt == 0:
                    if is_rate_limit:
                        print("[WARN] 触发免费接口频率限制 (429)，等待 12 秒后重试一次...")
                        time.sleep(12)
                    else:
                        time.sleep(1.5)
                    continue
                break

        if batch_res is not None:
            llm_quota_left -= len(batch)
            for a in batch:
                item = batch_res.get(a["id"])
                if _is_valid_llm_item(item, a):
                    results[a["id"]] = item
                else:
                    retry_singles.append(a)
        else:
            msg = str(last_err)
            print(f"[WARN] AI 批次调用失败（自动回退规则模式）: {msg[:200]}")
            if any(m.lower() in msg.lower() for m in fatal_markers):
                llm_disabled = True
            for a in batch:
                if not llm_disabled:
                    retry_singles.append(a)
                else:
                    results[a["id"]] = process_heuristic(a)

    # 对批次中漏返或未翻译成中文的极少数条目做单条补跑（确保中文覆盖率 100%）
    for a in retry_singles:
        if llm_disabled:
            results[a["id"]] = process_heuristic(a)
            continue
        wait = min_interval - (time.time() - last_call)
        if wait > 0:
            time.sleep(wait)
        try:
            last_call = time.time()
            single_res = _call_llm_batch(llm_cfg, [a])
            item = single_res.get(a["id"])
            if _is_valid_llm_item(item, a):
                results[a["id"]] = item
                continue
        except Exception as e:
            msg = str(e)
            print(f"[WARN] AI 单条补跑失败: {msg[:160]}")
            if any(m.lower() in msg.lower() for m in fatal_markers):
                llm_disabled = True
        results[a["id"]] = process_heuristic(a)

    return results


def _call_llm_reader_batch(cfg: Dict[str, Any], batch: List[Dict[str, Any]]) -> Dict[str, List[str]]:
    """针对当期入选卡片提取 3–4 条基于原文的中文精读要点（供站内免梯子阅读窗展示）。"""
    payload_items = []
    for idx, a in enumerate(batch):
        text = (a.get("body_text") or a.get("raw_summary") or "").strip()
        payload_items.append(
            {
                "idx": idx,
                "title_zh": a.get("title") or a.get("raw_title") or "",
                "source": a.get("source_name") or "",
                "text": text[:2200],
            }
        )

    glossary = get_country_glossary()
    system_prompt = f"""你是金融实证研究编辑。请根据每条新闻的原文内容 `text`，为读者整理 3–4 条中文精读要点（用于免翻墙站内阅读窗，帮助研究者不必点开外网即可掌握核心细节）。

硬性要求：
1. 输入有 N 条，输出 items 数组必须按 idx 0..N-1 原样返回全部 N 条。
2. 每条输出 `points`（字符串数组，2–4 条，每条 35–85 字），分别覆盖：核心事件/政策细节、关键主体与数据、时间节点、以及对市场/行业/制度的潜在影响。
3. **严禁编造原文中未出现的任何数字、百分比、金额、日期或人名**；如果原文内容较短，仅提炼 2 条确凿事实，切勿扩写猜测。
4. 专有名词参考术语表：
{glossary}

只输出合法 JSON：
{{"items": [{{"idx": 0, "points": ["要点1...", "要点2...", "要点3..."]}}]}}
"""
    body = {
        "model": cfg["model"],
        "temperature": 0.1,
        "max_tokens": 1600,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": json.dumps({"articles": payload_items}, ensure_ascii=False)},
        ],
    }
    url = f"{cfg['base_url']}/chat/completions"

    def _post(req_body: Dict[str, Any]) -> Dict[str, Any]:
        req = urllib.request.Request(
            url,
            data=json.dumps(req_body).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {cfg['api_key']}",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=50) as resp:
            return json.loads(resp.read().decode("utf-8"))

    try:
        raw = _post(body)
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="ignore")[:240]
        if e.code == 400 and ("response_format" in err_body.lower() or "json" in err_body.lower()):
            body.pop("response_format", None)
            raw = _post(body)
        else:
            raise RuntimeError(f"LLM reader HTTP {e.code}: {err_body}") from e

    content = raw["choices"][0]["message"]["content"].strip()
    content = re.sub(r"^```(?:json)?\s*|\s*```$", "", content, flags=re.S).strip()
    parsed = json.loads(content)
    if isinstance(parsed, dict):
        raw_items = parsed.get("items")
        items = raw_items if isinstance(raw_items, list) else ([parsed] if "points" in parsed else [])
    elif isinstance(parsed, list):
        items = parsed
    else:
        items = []

    out: Dict[str, List[str]] = {}
    for pos, entry in enumerate(items):
        if not isinstance(entry, dict):
            continue
        target = None
        if "idx" in entry:
            try:
                i = int(entry["idx"])
                if 0 <= i < len(batch):
                    target = batch[i]
            except (TypeError, ValueError):
                pass
        if target is None and pos < len(batch) and len(items) == len(batch):
            target = batch[pos]
        if target is None:
            continue

        pts = entry.get("points")
        if not isinstance(pts, list):
            continue
        src_text = f"{target.get('raw_title', '')} {target.get('raw_summary', '')} {target.get('body_text', '')}"
        cleaned_pts: List[str] = []
        for p in pts[:4]:
            s = str(p).strip()
            if len(s) < 12 or not re.search(r"[\u4e00-\u9fff]", s):
                continue
            s_clean, _ = verify_and_clean_numbers(
                s,
                src_text,
                published_at=target.get("published_at", ""),
                fallback_title="",
            )
            if s_clean and len(s_clean) >= 12 and s_clean not in cleaned_pts:
                cleaned_pts.append(s_clean)
        if cleaned_pts:
            out[target["id"]] = cleaned_pts
    return out


def generate_reader_details(
    articles: List[Dict[str, Any]],
    llm_cfg: Optional[Dict[str, Any]] = None,
) -> Dict[str, List[str]]:
    """为当期 24 条入选新闻生成基于原文的中文精读要点（已缓存的自动跳过）。"""
    if not llm_cfg or not articles:
        return {}
    targets = [
        a for a in articles
        if not (a.get("detail_points")) and len((a.get("body_text") or a.get("raw_summary") or "").strip()) >= 60
    ]
    if not targets:
        return {}

    min_interval = float(llm_cfg.get("min_interval", 0.0))
    last_call = 0.0
    results: Dict[str, List[str]] = {}

    for i in range(0, len(targets), 3):
        batch = targets[i : i + 3]
        wait = min_interval - (time.time() - last_call)
        if wait > 0:
            time.sleep(wait)
        try:
            last_call = time.time()
            res = _call_llm_reader_batch(llm_cfg, batch)
            results.update(res)
        except Exception as e:
            print(f"[WARN] 站内精读要点批次生成失败（跳过该批）: {str(e)[:160]}")
            if any(k in str(e) for k in ("401", "403", "429", "quota")):
                break
    return results


def _translate_para_chunk(paras: List[str], title_zh: str, cfg: Dict[str, Any]) -> List[str]:
    """将一组外文正文段落逐段翻译为简体中文，保持与输入段落 1:1 对齐。"""
    country_zh = COUNTRY_CONFIG.get("name_zh", "越南")
    glossary = get_country_glossary()
    system_prompt = f"""你是专业财经与{country_zh}政经翻译官。请将输入的 `paragraphs` 数组（共 K 段，顺序 0..K-1）逐段完整、准确、流畅地翻译为简体中文。

硬性要求：
1. 输入有 K 段，输出的 `paragraphs_zh` 数组必须严格包含 K 个字符串且与输入逐段一一对应，严禁合并、省略或增删段落。
2. 忠实原文，严格保留原文中的所有数字、百分比、金额、日期与机构名称，严禁编造或发挥评论。
3. 专有名词请统一参照以下术语表：
{glossary}

只输出合法 JSON：
{{"paragraphs_zh": ["第一段中文译文...", "第二段中文译文..."]}}
"""
    body = {
        "model": cfg["model"],
        "temperature": 0.1,
        "max_tokens": 2000,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": json.dumps({"title_zh": title_zh, "paragraphs": paras}, ensure_ascii=False)},
        ],
    }
    url = f"{cfg['base_url']}/chat/completions"

    def _post(req_body: Dict[str, Any]) -> Dict[str, Any]:
        req = urllib.request.Request(
            url,
            data=json.dumps(req_body).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {cfg['api_key']}",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=55) as resp:
            return json.loads(resp.read().decode("utf-8"))

    try:
        raw = _post(body)
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="ignore")[:240]
        if e.code == 400 and ("response_format" in err_body.lower() or "json" in err_body.lower()):
            body.pop("response_format", None)
            raw = _post(body)
        else:
            raise RuntimeError(f"LLM translate HTTP {e.code}: {err_body}") from e

    content = raw["choices"][0]["message"]["content"].strip()
    content = re.sub(r"^```(?:json)?\s*|\s*```$", "", content, flags=re.S).strip()
    parsed = json.loads(content)
    if isinstance(parsed, dict):
        zh_list = parsed.get("paragraphs_zh") or parsed.get("paragraphs") or parsed.get("translations")
        if not isinstance(zh_list, list):
            zh_list = [v for v in parsed.values() if isinstance(v, str)]
    elif isinstance(parsed, list):
        zh_list = parsed
    else:
        zh_list = []

    cleaned = [str(x).strip() for x in zh_list if str(x).strip()]
    if not cleaned or not re.search(r"[\u4e00-\u9fff]", "".join(cleaned)):
        return []
    return cleaned


def translate_single_body(article: Dict[str, Any], cfg: Dict[str, Any]) -> str:
    """将单篇入选报道的正文段落逐段翻译为简体中文（中文原文直接返回）。"""
    src_body = (article.get("body_text") or article.get("raw_summary") or "").strip()
    if not src_body:
        return ""
    paras = [p.strip() for p in re.split(r"\n\n+", src_body) if p.strip()][:12]
    if not paras:
        return ""

    # 已是中文原文（汉字占比 >= 35%）直接返回，无需调用大模型
    zh_chars = len(re.findall(r"[\u4e00-\u9fff]", src_body))
    if zh_chars / max(1, len(src_body)) >= 0.35:
        return "\n\n".join(paras)

    title_zh = article.get("title") or article.get("raw_title") or ""
    translated_all: List[str] = []
    # 每 6 段分块翻译，防止长文超出 7B 模型单次输出长度导致截断
    for i in range(0, len(paras), 6):
        chunk = paras[i : i + 6]
        chunk_zh = None
        for attempt in range(2):
            try:
                chunk_zh = _translate_para_chunk(chunk, title_zh, cfg)
                break
            except Exception as e:
                if "429" in str(e) and attempt == 0:
                    time.sleep(10)
                    continue
                if attempt == 0 and not any(k in str(e) for k in ("401", "403", "quota")):
                    time.sleep(1.2)
                    continue
                raise
        if chunk_zh:
            translated_all.extend(chunk_zh)
    return "\n\n".join(translated_all).strip()


def translate_curated_bodies(
    articles: List[Dict[str, Any]],
    llm_cfg: Optional[Dict[str, Any]] = None,
) -> Dict[str, str]:
    """为当期入选的 24 篇报道生成逐段中文全文译文（已缓存的自动跳过）。"""
    if not llm_cfg or not articles:
        return {}
    targets = []
    for a in articles:
        src = (a.get("body_text") or a.get("raw_summary") or "").strip()
        if not src:
            continue
        existing = (a.get("body_zh") or "").strip()
        if existing and (len(src) <= 400 or len(existing) >= 120):
            continue
        targets.append(a)
    if not targets:
        return {}

    min_interval = max(0.8, float(llm_cfg.get("min_interval", 0.0)))
    last_call = 0.0
    results: Dict[str, str] = {}
    for a in targets:
        src = (a.get("body_text") or a.get("raw_summary") or "").strip()
        zh_chars = len(re.findall(r"[\u4e00-\u9fff]", src))
        if zh_chars / max(1, len(src)) >= 0.35:
            results[a["id"]] = "\n\n".join(p.strip() for p in re.split(r"\n\n+", src) if p.strip())
            continue
        wait = min_interval - (time.time() - last_call)
        if wait > 0:
            time.sleep(wait)
        try:
            last_call = time.time()
            zh_text = translate_single_body(a, llm_cfg)
            if zh_text:
                results[a["id"]] = zh_text
        except Exception as e:
            print(f"[WARN] 全文中文翻译失败（跳过该篇）: {str(e)[:160]}")
            if any(k in str(e) for k in ("401", "403", "quota")):
                break
    return results


# Publication check runs after full-text enrichment, including cached stories.
_FILLER = re.compile(
    r"查阅原文|点击可直达|定向监测线索|详情请|具体细节|进一步进展|相关(?:年|月|日|亿|万|人|%|车道)|"
    r"Anubis|验证码|订阅以|网站管理员|版权所有|免责声明|请启用|登录后|图片来源|截图|广告|https?://|…|\.\.\.", re.I
)


def adds_detail(title, text):
    """Reject title echoes even with inserted particles and boilerplate."""
    if not text or _FILLER.search(text):
        return False
    def tokens(s):
        return re.sub(r"[\W_的了在将对为已于而并正着与和及是]", "", s.lower())
    t, s = tokens(title), tokens(text)
    if not t or not s or s in t:
        return False
    def grams(x):
        return set(zip(x, x[1:]))
    if re.search(r"带来新的发展机遇|具有重要意义|具体情况尚不清楚|旨在推动双方关系|进一步加强合作|显示.*持续复苏|未详细说明|属于.{2,4}领域", text):
        return False
    extra = grams(s) - grams(t)
    return len(extra) >= 5 and len(extra) >= len(grams(s)) * .32 and len(set(s)-set(t)) >= 3


def refine_summary(article):
    """Prefer an informative verified summary, then a complete sourced sentence."""
    title = article.get("title") or ""
    source = " ".join(article.get(k) or "" for k in ("raw_title", "raw_summary", "body_text"))
    allowed = _extract_grounded_numbers(source, article.get("published_at") or "")
    summary = (article.get("summary") or "").strip()
    body = article.get("body_zh") or article.get("body_text") or article.get("raw_summary") or ""
    if adds_detail(title, summary) and not _wrong_scale(summary, source) and not _find_ungrounded_numbers(summary, allowed):
        return summary
    if re.search(r"Anubis|checking your browser|captcha|网站管理员", body, re.I):
        return ""
    choices = []
    for i, sentence in enumerate(re.split(r"[。\n]", body)[:9]):
        sentence = sentence.strip()
        if not 14 <= len(sentence) <= 68 or len(re.findall(r"[一-鿿]", sentence)) < 9:
            continue
        if sentence.startswith(("他", "她", "它", "这", "上述", "此外", "其中", "对此", "该人士", "记者", "图为", "据悉", "在此期间")):
            continue
        if not adds_detail(title, sentence) or _wrong_scale(sentence, source) or _find_ungrounded_numbers(sentence, allowed):
            continue
        if not set(zip(title, title[1:])).intersection(zip(sentence, sentence[1:])):
            continue
        score = 4 * bool(re.search(r"\d", sentence)) + 2 * bool(re.search(r"涉及|预计|实施|负责|通过|签署|增加|减少|生效|批准", sentence)) - i
        choices.append((score, sentence))
    return max(choices)[1] + "。" if choices else ""
