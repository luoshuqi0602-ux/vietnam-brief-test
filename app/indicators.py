"""一手市场指标：Vietcombank 公开外汇牌价（官方公开 XML，按日快照沉淀为汇率时间序列）。"""

from __future__ import annotations

import re
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime
from typing import Any, Dict, List, Optional

VCB_FX_URL = "https://portal.vietcombank.com.vn/Usercontrols/TVPortal.TyGia/pXML.aspx"
WATCH_CODES = ["USD", "CNY", "EUR", "JPY"]
CODE_LABELS = {"USD": "美元", "CNY": "人民币", "EUR": "欧元", "JPY": "日元"}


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
    """抓取 Vietcombank 牌价（官方注明每 5 分钟最多请求一次，本工具每天仅请求一次）。"""
    req = urllib.request.Request(VCB_FX_URL, headers={"User-Agent": "Mozilla/5.0 (VietnamBrief daily snapshot)"})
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
    return {"source": "Vietcombank", "as_of": as_of_iso, "rates": rates}
