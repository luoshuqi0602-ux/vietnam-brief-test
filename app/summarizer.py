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
    ENTITY_PATTERNS,
    HIGH_SHOCK_SIGNALS,
    NEGATIVE_SIGNALS,
    POSITIVE_SIGNALS,
    PROTOCOL_DIPLOMACY_KEYWORDS,
    SUBSTANTIVE_KEEP_KEYWORDS,
    VIETNAM_GLOSSARY,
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
                "min_interval": 2.5,
                "max_items": max_items,
                "batch_size": 6,
            }
        return {
            "api_key": llm_key,
            "base_url": base_url.rstrip("/"),
            "model": model or "gpt-4o-mini",
            "provider": "自定义接口",
            "min_interval": 0.0,
            "max_items": max_items,
            "batch_size": 6,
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
            "batch_size": 8,
        }

    # 3. 硅基流动 SiliconFlow 免费模型（国内手机号注册免绑卡）
    sf_key = os.environ.get("SILICONFLOW_API_KEY", "").strip()
    if sf_key:
        return {
            "api_key": sf_key,
            "base_url": (base_url or "https://api.siliconflow.cn/v1").rstrip("/"),
            "model": model or "Qwen/Qwen2.5-7B-Instruct",
            "provider": "SiliconFlow (免费模型)",
            "min_interval": 2.5,
            "max_items": max_items,
            "batch_size": 6,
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

    # 二次礼宾兜底过滤（防止旧库历史记录混入）
    if any(re.search(pat, title_low) for pat in PROTOCOL_DIPLOMACY_KEYWORDS):
        if not any(kw in title_low for kw in SUBSTANTIVE_KEEP_KEYWORDS):
            return False, "political_gov", 1, "low", "neutral", 0.0, False, []

    scores: Dict[str, int] = {}
    for cat, kws in CATEGORY_KEYWORDS.items():
        scores[cat] = sum(2 for kw in kws if kw in title_low) + sum(1 for kw in kws if kw in desc_low)

    hint = article.get("category_hint", "mixed")
    if hint in scores:
        scores[hint] += 2

    # 精确规则纠偏（典型高频金融实证主题）
    if any(k in title_low for k in ["tariff", "trade deal", "anti-dumping", "transshipment", "关税", "奇瑞", "cptpp", "fdi"]):
        scores["trade_fdi"] += 4
    if any(k in title_low for k in ["amends law", "land law", "decree", "rules take effect", "work permit", "死刑", "立法", "央行"]):
        scores["policy_reg"] += 4
    if any(k in title_low for k in ["novaland", "vingroup", "divests", "bond", "npl", "bad debt", "scb", "van thinh phat"]):
        scores["corp_credit"] += 4
    if any(k in title_low for k in ["gold", "dong", "black market", "gdp", "grdp", "jpmorgan", "moody", "vn指数", "超配", "评级"]):
        scores["macro_market"] += 4
    if any(k in title_low for k in ["to lam", "anti-corruption", "politburo", "reshuffle", "苏林", "反腐"]):
        scores["political_gov"] += 4

    best_cat = max(scores, key=lambda c: scores[c])
    if scores[best_cat] == 0:
        best_cat = hint if hint in scores else "macro_market"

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

    policy_flag = best_cat in ("policy_reg", "trade_fdi") or any(
        k in blob for k in ["law", "decree", "tariff", "central bank", "sbv", "rules", "reform", "法案", "改革", "关税", "政策", "央行"]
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


def _call_llm_batch(cfg: Dict[str, str], batch: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    payload_items = [
        {
            "id": a["id"],
            "source": a["source_name"],
            "lang": a["lang"],
            "title": a["raw_title"],
            "snippet": (a["raw_summary"] or "")[:400],
        }
        for a in batch
    ]

    system_prompt = f"""你是服务于金融实证（Empirical Finance）研究团队的越南情报分析师。
你的任务是将输入的多语种（中文/英文/越文）越南新闻，按金融实证价值筛选、分类并提炼为统一中文卡片与结构化事件数据。

请严格遵守以下规则：
1. 严格过滤噪音：纯礼宾外交（欢迎仪式、礼节性会见、贺电、夫人访问）、软广获奖、体育娱乐、行情报价页、非越南无关报道，一律设 is_relevant = false。
2. category 只能是以下 5 选 1：
   - "policy_reg"（制度改革与金融监管：FTSE/MSCI升级、预资金/FOL/KRX、央行利率与信贷配额、土地法/信贷法/财税立法）
   - "political_gov"（政局人事与反腐治理：高层及省市人事更迭、反腐与政商关联案件、部委合并改革、国企股份化）
   - "trade_fdi"（贸易关税与供应链：美越关税/反倾销/转口审查、市场经济地位、大型 FDI/半导体/制造供应链、CPTPP）
   - "macro_market"（宏观数据与市场摩擦：GDP/CPI/PMI、金价溢价、黑市与官方汇率价差、外资流向、主权/股市评级）
   - "corp_credit"（公司信用与银行风险：企业债违约/展期、地产债、银行不良率 NPL/重组、核心上市公司资本运作与治理）
3. title_zh：精炼中文短标题（14–28 字），直指核心事实或政策变动，不带媒体名。
4. summary_zh：1–2 行极简中文总结（45–75 字），说清“关键变动/数据 + 潜在金融或经济影响”，严禁编造原文未出现的数字。
5. shock_level：评估作为事件研究（Event Study）或准自然实验（DID）外生冲击的候选程度，只能是 "high" / "medium" / "low"。
6. sentiment："positive" / "neutral" / "negative"，sentiment_score 在 -1.0 到 1.0 之间（从市场/经济预期角度）。
7. policy_flag：是否涉及法规/政策/关税/监管规则变动（true / false）。
8. entities：提取 1–3 个核心主体或代码（如 ["SBV", "VN-Index", "Novaland"]）。
9. importance：1–5 整数。
10. 专有名词参考术语表：
{VIETNAM_GLOSSARY}

请只输出合法 JSON：
{{"items": [{{"id": "...", "is_relevant": true, "category": "policy_reg|political_gov|trade_fdi|macro_market|corp_credit", "title_zh": "...", "summary_zh": "...", "importance": 4, "shock_level": "high|medium|low", "sentiment": "positive|neutral|negative", "sentiment_score": 0.5, "policy_flag": true, "entities": ["..."]}}]}}
"""

    body = {
        "model": cfg["model"],
        "temperature": 0.15,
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
    items = parsed.get("items", parsed if isinstance(parsed, list) else [])

    mapped: Dict[str, Dict[str, Any]] = {}
    valid_cats = set(CATEGORIES.keys())
    for entry in items:
        aid = str(entry.get("id", "")).strip()
        if not aid:
            continue
        cat = entry.get("category", "macro_market")
        if cat not in valid_cats:
            cat = "macro_market"
        shock = entry.get("shock_level", "low")
        if shock not in ("high", "medium", "low"):
            shock = "low"
        sent = entry.get("sentiment", "neutral")
        if sent not in ("positive", "neutral", "negative"):
            sent = "neutral"
        entities = [str(x).strip() for x in (entry.get("entities") or [])[:3] if str(x).strip()]
        mapped[aid] = {
            "mode": "llm",
            "is_relevant": bool(entry.get("is_relevant", True)),
            "category": cat,
            "title": str(entry.get("title_zh") or "").strip(),
            "summary": str(entry.get("summary_zh") or "").strip(),
            "importance": int(entry.get("importance") or 3),
            "tags": entities[:2] or [CATEGORIES[cat]["label"]],
            "shock_level": shock,
            "sentiment": sent,
            "sentiment_score": max(-1.0, min(1.0, float(entry.get("sentiment_score") or 0.0))),
            "policy_flag": bool(entry.get("policy_flag", False)),
            "entities": entities,
        }
    return mapped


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
                if is_rate_limit and attempt == 0:
                    print("[WARN] 触发免费接口频率限制 (429)，等待 12 秒后重试一次...")
                    time.sleep(12)
                    continue
                break

        if batch_res is not None:
            llm_quota_left -= len(batch)
            for a in batch:
                item = batch_res.get(a["id"])
                if item and (not item["is_relevant"] or (item.get("title") and item.get("summary"))):
                    results[a["id"]] = item
                else:
                    results[a["id"]] = process_heuristic(a)
        else:
            msg = str(last_err)
            print(f"[WARN] AI 批次调用失败（自动回退规则模式）: {msg[:200]}")
            fatal_markers = (
                "429", "RateLimit", "RESOURCE_EXHAUSTED", "quota",
                "401", "403", "API key", "INVALID_ARGUMENT", "model_not_found", "Model Not Found",
            )
            if any(m.lower() in msg.lower() for m in fatal_markers):
                llm_disabled = True
            for a in batch:
                results[a["id"]] = process_heuristic(a)

    return results
