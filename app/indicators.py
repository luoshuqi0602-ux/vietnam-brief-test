"""一手市场指标：多国官方/公开外汇牌价引擎。

- 越南（vn）：优先抓取 Vietcombank 官方公开 XML 牌价，不可用时自动降级到 OpenER 公开汇价；
- 其余 10 个东盟国家：从 OpenER（open.er-api.com）抓取全东盟货币基准汇率，失败时自动降级到 jsDelivr Currency API；
- 东帝汶（tl）法定流通货币为美元（USD），自动呈现 EUR/USD、AUD/USD、SGD/USD、CNY/USD 核心参考汇价。
"""

from __future__ import annotations

import json
import re
import time
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

VCB_FX_URL = "https://portal.vietcombank.com.vn/Usercontrols/TVPortal.TyGia/pXML.aspx"
OPEN_ER_URL = "https://open.er-api.com/v6/latest/USD"
FALLBACK_ER_URL = "https://cdn.jsdelivr.net/npm/@fawazahmed0/currency-api@latest/v1/currencies/usd.json"

WATCH_CODES = ["USD", "CNY", "EUR", "JPY"]
USD_OFFICIAL_WATCH_CODES = ["EUR", "AUD", "SGD", "CNY"]
CODE_LABELS = {
    "USD": "美元",
    "CNY": "人民币",
    "EUR": "欧元",
    "JPY": "日元",
    "AUD": "澳元",
    "SGD": "新元",
}

_ER_CACHE: Dict[str, Any] = {"ts": 0.0, "data": None}


def format_fx_value(val: Optional[float]) -> str:
    """按币种量级自适应小数位（如 IDR/VND 显示 2 位千分位，MYR/SGD/USD 叉盘显示 4 位）。"""
    if val is None:
        return "—"
    if abs(val) >= 10:
        return f"{val:,.2f}"
    return f"{val:,.4f}"


def _to_float(val: Optional[str]) -> Optional[float]:
    if not val:
        return None
    cleaned = val.replace(",", "").strip()
    if cleaned in ("", "-"):
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def fetch_vcb_fx(timeout: int = 10) -> Optional[Dict[str, Any]]:
    """抓取 Vietcombank 牌价（官方注明每 5 分钟最多请求一次，本工具每日按需快照）。"""
    req = urllib.request.Request(VCB_FX_URL, headers={"User-Agent": "Mozilla/5.0 (ASEANBrief daily snapshot)"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="ignore")
    except Exception as e:
        print(f"[WARN] Vietcombank 汇率抓取失败（不影响新闻）: {e}")
        return None

    raw = re.sub(r"^\ufeff", "", raw).strip()
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as e:
        print(f"[WARN] Vietcombank 汇率解析失败: {e}")
        return None

    as_of = (root.findtext("DateTime") or "").strip()
    try:
        as_of_iso = datetime.strptime(as_of, "%m/%d/%Y %I:%M:%S %p").strftime("%Y-%m-%d %H:%M")
    except ValueError:
        as_of_iso = as_of

    rates: List[Dict[str, Any]] = []
    for node in root.findall("Exrate"):
        code = (node.attrib.get("CurrencyCode") or "").strip()
        if code not in WATCH_CODES:
            continue
        rates.append(
            {
                "code": code,
                "label": CODE_LABELS.get(code, code),
                "buy": _to_float(node.attrib.get("Buy")),
                "transfer": _to_float(node.attrib.get("Transfer")),
                "sell": _to_float(node.attrib.get("Sell")),
            }
        )
    rates.sort(key=lambda r: WATCH_CODES.index(r["code"]))
    if not rates:
        return None
    return {"source": "Vietcombank", "as_of": as_of_iso, "currency": "VND", "rates": rates}


def _fetch_usd_rates_table(timeout: int = 10) -> Optional[Tuple[str, str, Dict[str, float]]]:
    """拉取全币种相对 USD 的参考汇率表（进程内 10 分钟缓存，避免 11 国重复请求）。"""
    now = time.time()
    if _ER_CACHE["data"] is not None and (now - _ER_CACHE["ts"]) < 600:
        return _ER_CACHE["data"]

    # 1. 主数据源：open.er-api.com（覆盖东盟全部 11 国货币）
    try:
        req = urllib.request.Request(OPEN_ER_URL, headers={"User-Agent": "Mozilla/5.0 (ASEANBrief daily snapshot)"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8", errors="ignore"))
        raw_rates = payload.get("rates") or {}
        if raw_rates.get("USD"):
            rates = {str(k).upper(): float(v) for k, v in raw_rates.items() if isinstance(v, (int, float)) and v > 0}
            raw_time = str(payload.get("time_last_update_utc") or "").strip()
            try:
                as_of = datetime.strptime(raw_time, "%a, %d %b %Y %H:%M:%S +0000").strftime("%Y-%m-%d %H:%M UTC")
            except ValueError:
                as_of = raw_time[:24]
            result = ("OpenER", as_of, rates)
            _ER_CACHE["ts"] = now
            _ER_CACHE["data"] = result
            return result
    except Exception as e:
        print(f"[WARN] OpenER 汇率主源抓取失败，尝试备用源: {e}")

    # 2. 备用数据源：jsDelivr Currency API
    try:
        req = urllib.request.Request(FALLBACK_ER_URL, headers={"User-Agent": "Mozilla/5.0 (ASEANBrief daily snapshot)"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8", errors="ignore"))
        raw_rates = payload.get("usd") or {}
        if raw_rates:
            rates = {str(k).upper(): float(v) for k, v in raw_rates.items() if isinstance(v, (int, float)) and v > 0}
            rates.setdefault("USD", 1.0)
            as_of = str(payload.get("date") or "")
            result = ("CurrencyAPI", as_of, rates)
            _ER_CACHE["ts"] = now
            _ER_CACHE["data"] = result
            return result
    except Exception as e:
        print(f"[WARN] 备用汇率源抓取失败（不影响新闻）: {e}")
    return None


def fetch_open_er_fx(
    currency: str,
    *,
    quote_mode: str = "per_base",
    timeout: int = 10,
) -> Optional[Dict[str, Any]]:
    """根据目标国家本币生成 USD/CNY/EUR/JPY（或东帝汶 USD 下的 EUR/AUD/SGD/CNY）参考汇率快照。"""
    table = _fetch_usd_rates_table(timeout=timeout)
    if not table:
        return None
    source, as_of, usd_rates = table
    ccy = (currency or "VND").upper()

    rates: List[Dict[str, Any]] = []
    if quote_mode == "usd_official" or ccy == "USD":
        # 东帝汶官方货币为 USD：展示 1 外币 = X USD（统一 CODE/USD 标价方向）
        for code in USD_OFFICIAL_WATCH_CODES:
            per_usd = usd_rates.get(code)
            if not per_usd:
                continue
            val = round(1.0 / per_usd, 6)
            rates.append(
                {
                    "code": code,
                    "label": CODE_LABELS.get(code, code),
                    "buy": val,
                    "transfer": val,
                    "sell": val,
                }
            )
    else:
        local_per_usd = usd_rates.get(ccy)
        if not local_per_usd:
            return None
        for code in WATCH_CODES:
            base_per_usd = usd_rates.get(code)
            if not base_per_usd:
                continue
            val = round(local_per_usd / base_per_usd, 6)
            rates.append(
                {
                    "code": code,
                    "label": CODE_LABELS.get(code, code),
                    "buy": val,
                    "transfer": val,
                    "sell": val,
                }
            )

    if not rates:
        return None
    return {"source": source, "as_of": as_of, "currency": ccy, "rates": rates}


def fetch_country_fx(country_cfg: Optional[Dict[str, Any]] = None, timeout: int = 10) -> Optional[Dict[str, Any]]:
    """统一多国汇率抓取入口：越南优先 Vietcombank，其余 10 国走 OpenER / CurrencyAPI。"""
    cfg = country_cfg or {}
    code = str(cfg.get("code") or "vn").lower()
    currency = str(cfg.get("currency") or "VND").upper()
    quote_mode = str(cfg.get("fx_quote_mode") or "per_base")

    if code == "vn":
        vcb = fetch_vcb_fx(timeout=timeout)
        if vcb:
            return vcb
    return fetch_open_er_fx(currency, quote_mode=quote_mode, timeout=timeout)
