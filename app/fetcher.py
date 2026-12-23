"""金融实证版采集层：多源并发抓取（RSS + Bing News）、礼宾外事过滤、真实配图提取与事件去重。"""

from __future__ import annotations

import google_news
import hashlib
import html
import json
import re
import time
import threading
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urljoin, urlparse

from config import (
    CATEGORY_KEYWORDS,
    COUNTRY_CONFIG,
    COUNTRY_KEYWORDS,
    COUNTRY_TIER1_PUBLISHERS,
    HARD_NOISE_KEYWORDS,
    LOW_QUALITY_PUBLISHERS,
    PROTOCOL_DIPLOMACY_KEYWORDS,
    SOURCES,
    SUBSTANTIVE_KEEP_KEYWORDS,
    NewsSource,
)


def _all_topic_keywords() -> List[str]:
    return sorted({kw for kws in CATEGORY_KEYWORDS.values() for kw in kws} | set(SUBSTANTIVE_KEEP_KEYWORDS))


USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

PUBLISHER_NORMALIZE = {
    "bloomberg.com": "Bloomberg",
    "bloomberg": "Bloomberg",
    "reuters": "Reuters",
    "asia.nikkei.com": "Nikkei Asia",
    "nikkei asia": "Nikkei Asia",
    "financial times": "FT",
    "ft.com": "FT",
    "yahoo finance": "Yahoo Finance",
    "yahoo! finance canada": "Yahoo Finance",
    "yahoo finance uk": "Yahoo Finance",
    "the diplomat – asia-pacific current affairs magazine": "The Diplomat",
    "the diplomat": "The Diplomat",
    "south china morning post": "SCMP",
    "dw.com": "DW 德国之声",
    "thông tấn xã việt nam": "越通社 VNA",
    "vietnam investment review": "VIR",
    "vietnamplus": "VietnamPlus 越通社",
    "the straits times": "The Straits Times",
    "the business times": "The Business Times",
    "channel newsasia": "CNA",
    "bangkok post": "Bangkok Post",
    "the jakarta post": "The Jakarta Post",
    "jakarta globe": "Jakarta Globe",
    "antara news": "Antara News EN",
    "cnbc indonesia": "CNBC Indonesia",
    "the edge malaysia": "The Edge Malaysia",
    "free malaysia today": "FMT Business",
    "malay mail": "Malay Mail",
    "businessworld online": "BusinessWorld PH",
    "philippine daily inquirer": "Inquirer Business",
    "the philippine star": "Philstar Business",
    "khmer times": "Khmer Times",
    "the phnom penh post": "Phnom Penh Post",
    "the laotian times": "Laotian Times",
    "the irrawaddy": "The Irrawaddy",
    "borneo bulletin online": "Borneo Bulletin",
    "tatoli": "Tatoli EN",
}

TIER1_PUBLISHERS = COUNTRY_TIER1_PUBLISHERS


def _http_get(url: str, timeout: int = 10, max_bytes: Optional[int] = None) -> Tuple[bytes, str]:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/rss+xml, application/xml, text/xml, text/html;q=0.9, */*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9,zh-CN;q=0.8,vi;q=0.7",
        },
    )
    last_err: Optional[Exception] = None
    for attempt in range(2):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                ctype = resp.headers.get("Content-Type", "")
                data = resp.read(max_bytes) if max_bytes else resp.read()
                return data, ctype
        except urllib.error.HTTPError as e:
            if attempt or e.code not in (429, 502, 503, 504):
                raise
            retry = (e.headers or {}).get("Retry-After", "").strip()
            if retry:
                try:
                    delay = int(retry) if retry.isdigit() else parsedate_to_datetime(retry).timestamp() - time.time()
                except (ValueError, TypeError, OverflowError):
                    raise e
                if delay > 30:
                    raise
            else:
                delay = 5 if e.code == 429 else 2
            time.sleep(max(1, delay))
        except Exception as e:
            last_err = e
            if not attempt:
                time.sleep(1.5)
    raise last_err  # type: ignore[misc]


def _clean_html(raw: str) -> str:
    if not raw:
        return ""
    text = html.unescape(raw)
    text = re.sub(r"<script[^>]*>.*?</script>", " ", text, flags=re.S | re.I)
    text = re.sub(r"<style[^>]*>.*?</style>", " ", text, flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _upgrade_image_url(url: str) -> str:
    if not url:
        return ""
    url = html.unescape(url.strip())
    if url.startswith("//"):
        url = "https:" + url
    if url.startswith("http://"):
        url = "https://" + url[len("http://"):]
    if "cdnchinhphu.vn/thumb_w/100/" in url:
        url = url.replace("/thumb_w/100/", "/thumb_w/800/")
    elif "cdnchinhphu.vn/thumb_w/200/" in url:
        url = url.replace("/thumb_w/200/", "/thumb_w/800/")
    # 注意：static-images.vnncdn.net 携带基于 width 的 &s= 签名，切勿改写 width 否则会 403
    # Bing 新闻缩略图支持按尺寸输出高清图
    if "bing.com/th" in url and "w=" not in url:
        url += "&w=800&h=450&c=14"
    lower = url.lower()
    if any(bad in lower for bad in ["pixel", "tracker", "favicon", "blank.gif", "default-image", "placeholder"]):
        return ""
    if re.search(r"/logo[^/]*\.(png|svg|jpg)", lower):
        return ""
    return url


def _extract_image_from_item(item: ET.Element, raw_desc: str) -> str:
    enc = item.find("enclosure")
    if enc is not None and enc.attrib.get("url"):
        img = _upgrade_image_url(enc.attrib["url"])
        if img:
            return img

    for child in item:
        tag = child.tag.split("}")[-1].lower()
        if tag in ("content", "thumbnail"):
            url = child.attrib.get("url", "")
            if url and ("image" in child.attrib.get("type", "image") or re.search(r"\.(jpg|jpeg|png|webp)", url, re.I)):
                img = _upgrade_image_url(url)
                if img:
                    return img
        if tag == "image" and (child.text or "").startswith("http"):
            img = _upgrade_image_url(child.text)
            if img:
                return img

    m = re.search(r'<img[^>]+src=["\']([^"\']+)["\']', raw_desc or "", flags=re.I)
    if m:
        return _upgrade_image_url(m.group(1))
    return ""


def _parse_pubdate(raw_date: str, link: str = "") -> str:
    tz_local = timezone(timedelta(hours=float(COUNTRY_CONFIG.get("tz_offset", 7))))
    # 越南政府网 (cn/en.baochinhphu.vn) RSS 常把 pubDate 错写成服务器当前时间，而 URL 内嵌真实发布时间 YYMMDDHHMMSS（越南时间 UTC+7）
    if link and "baochinhphu.vn" in link:
        m_url = re.search(r"-11\d(\d{2})(\d{2})(\d{2})(\d{2})(\d{2})(\d{2})\d*\.htm", link)
        if m_url:
            try:
                yy, mo, dd, hh, mi, ss = (int(x) for x in m_url.groups())
                return datetime(2000 + yy, mo, dd, hh, mi, ss, tzinfo=timezone(timedelta(hours=7))).astimezone(timezone.utc).isoformat()
            except ValueError:
                pass
    if not raw_date:
        return ""
    cleaned = raw_date.strip()
    cleaned = re.sub(r"GMT([+-])(\d)$", r"\g<1>0\g<2>00", cleaned)
    cleaned = re.sub(r"GMT([+-])(\d{2})$", r"\g<1>\g<2>00", cleaned)
    try:
        dt = parsedate_to_datetime(cleaned)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=tz_local)
        return dt.astimezone(timezone.utc).isoformat()
    except Exception:
        pass
    try:
        dt_iso = datetime.fromisoformat(cleaned.replace("Z", "+00:00"))
        if dt_iso.tzinfo is None:
            dt_iso = dt_iso.replace(tzinfo=tz_local)
        return dt_iso.astimezone(timezone.utc).isoformat()
    except ValueError:
        pass
    for fmt in ("%m/%d/%Y %I:%M:%S %p", "%m/%d/%Y %H:%M:%S", "%d/%m/%Y %H:%M:%S"):
        try:
            return datetime.strptime(cleaned, fmt).replace(tzinfo=tz_local).astimezone(timezone.utc).isoformat()
        except Exception:
            continue
    for fmt in ("%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%d %H:%M:%S", "%a, %d %b %Y %H:%M:%S"):
        try:
            return datetime.strptime(cleaned[:25], fmt).replace(tzinfo=timezone.utc).isoformat()
        except Exception:
            continue
    return ""


def _normalize_publisher(name: str) -> str:
    cleaned = re.sub(r"[_｜|].*$", "", (name or "").strip()).strip()
    cleaned = re.sub(r"\s+on\s+MSN$", "", cleaned, flags=re.I).strip()
    return PUBLISHER_NORMALIZE.get(cleaned.lower(), cleaned)


def _is_empirical_worthy(source: NewsSource, title: str, summary: str, publisher: str = "") -> bool:
    """金融实证过滤：剔除硬噪音、百科词条、日韩文转载、非目标国新闻与纯礼宾外交通稿。"""
    title_low = title.lower()
    noise_blob = f"{title} {summary} {publisher}".lower()
    # 国家相关性只检查正文与标题，避免信源名本身带国家名造成误放
    country_blob = f"{title} {summary}".lower()

    if any(noise in noise_blob for noise in HARD_NOISE_KEYWORDS):
        return False
    # Bing 检索偶尔混入日文/韩文转载，统一剔除（保留中/英/东盟各国语种）
    if re.search(r"[\u3040-\u30ff\uac00-\ud7af]", title):
        return False
    if source.strict_country_filter and not any(kw in country_blob for kw in COUNTRY_KEYWORDS):
        return False

    # Bing 宽检索：剔除内容农场转载，并要求标题或摘要命中政经/金融主题词
    if source.kind == "bing_news":
        pub_low = (publisher or "").lower()
        if any(bad in pub_low for bad in LOW_QUALITY_PUBLISHERS):
            return False
        if not any(kw in country_blob for kw in _all_topic_keywords()):
            return False

    is_protocol = any(re.search(pat, title_low) for pat in PROTOCOL_DIPLOMACY_KEYWORDS)
    if is_protocol and not any(kw in title_low for kw in SUBSTANTIVE_KEEP_KEYWORDS):
        return False
    return True


def _normalize_title_tokens(title: str) -> set:
    lowered = re.sub(r"viet\s+nam", "vietnam", title.lower())
    cleaned = re.sub(r"[^\w\u4e00-\u9fff]+", " ", lowered).strip()
    tokens = set()
    for part in cleaned.split():
        if re.search(r"[\u4e00-\u9fff]", part):
            for i in range(max(1, len(part) - 1)):
                tokens.add(part[i : i + 2])
        elif len(part) >= 3:
            tokens.add(part)
    return tokens


def _title_similarity(a: str, b: str) -> float:
    ta, tb = _normalize_title_tokens(a), _normalize_title_tokens(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def _pelita_feed(text: str) -> ET.Element:
    """每条标题只配对同卡片的本地发布时间，不推断缺失日期。"""
    root = ET.Element("rss")
    for block in re.split(r'class="views-field views-field-title[^"]*"', text)[1:]:
        block = block.split('class="views-col', 1)[0]
        link = re.search(r'<a href="(/berita/nasional/[^"]+)"[^>]*>(.*?)</a>', block, re.S)
        stamp = re.search(r'<time datetime="([^"]+)"', block)
        if link and stamp:
            item = ET.SubElement(root, "item")
            ET.SubElement(item, "title").text = link[2]
            ET.SubElement(item, "link").text = "https://www.pelitabrunei.gov.bn" + link[1]
            ET.SubElement(item, "pubDate").text = stamp[1]
    if not len(root):
        raise ValueError("Pelita 国内新闻未找到带日期的文章")
    return root


def _fetch_single_source(
    source: NewsSource, max_per_source: int = 16, apply_filter: bool = True
) -> Tuple[NewsSource, List[Dict[str, Any]], Optional[str]]:
    """抓取并解析单个信源。apply_filter=False 时保留被过滤的条目并标记 filter_pass（用于构建评测集）。"""
    try:
        raw_bytes, _ = _http_get(source.url, timeout=25 if source.id == "tl_gov_en" else 12)
        text = raw_bytes.decode("utf-8", errors="replace")
        # Bing News 并发偶发返回 HTML 限流页而非 RSS XML，短暂退避后重试一次
        if source.kind != "pelita" and "<rss" not in text[:400].lower() and "<feed" not in text[:400].lower():
            time.sleep(1.5)
            raw_bytes, _ = _http_get(source.url, timeout=12)
            text = raw_bytes.decode("utf-8", errors="replace")
        text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text)
        root = _pelita_feed(text) if source.kind == "pelita" else ET.fromstring(text.encode("utf-8"))
        if root.tag.split("}")[-1].lower() not in {"rss", "feed", "rdf"}:
            raise ValueError("未返回有效的新闻订阅源")
    except Exception as e:
        return source, [], f"{type(e).__name__}: {str(e)[:120]}"

    results: List[Dict[str, Any]] = []
    entries = root.findall(".//item")
    is_atom = False
    if not entries:
        entries = root.findall(".//{http://www.w3.org/2005/Atom}entry")
        is_atom = bool(entries)

    if source.kind == "google_news":
        entries.sort(key=lambda e: _parse_pubdate(e.findtext("pubDate") or ""), reverse=True)
    for item in entries:
        if len(results) >= max_per_source:
            break
        if is_atom:
            title = _clean_html(item.findtext("{http://www.w3.org/2005/Atom}title") or "")
            link_el = item.find("{http://www.w3.org/2005/Atom}link")
            link = (link_el.attrib.get("href", "") if link_el is not None else "").strip()
            raw_desc = (
                item.findtext("{http://www.w3.org/2005/Atom}summary")
                or item.findtext("{http://www.w3.org/2005/Atom}content")
                or ""
            )
            raw_pub = (
                item.findtext("{http://www.w3.org/2005/Atom}published")
                or item.findtext("{http://www.w3.org/2005/Atom}updated")
                or ""
            )
        else:
            title = _clean_html(item.findtext("title") or "")
            link = (item.findtext("link") or "").strip()
            raw_desc = item.findtext("description") or ""
            raw_pub = item.findtext("pubDate") or ""
        if not title or not link:
            continue

        image_url = _extract_image_from_item(item, raw_desc)
        summary = _clean_html(raw_desc)
        summary = re.sub(r"^(VGP\s*[-–—－:]\s*|\(VGP\)\s*[-–—－:]?\s*)", "", summary).strip()
        source_display = source.name

        if source.kind == "bing_news":
            real_url = parse_qs(urlparse(link).query).get("url", [""])[0]
            if real_url:
                link = real_url
            for child in item:
                if child.tag.split("}")[-1] == "Source" and (child.text or "").strip():
                    source_display = _normalize_publisher(child.text)

        elif source.kind == "google_news":
            m = re.match(r"^(.*)\s+-\s+([^-]{2,64})$", title)
            if m:
                title = m.group(1).strip()
                source_display = _normalize_publisher(m.group(2))
            title = re.sub(
                r"[_｜|]\s*(公司新闻|财经频道|宏观经济|东方财富网|证券之星|新闻中心|7x24快讯.*|外汇动态报道|新浪财经.*)$",
                "",
                title,
            ).strip()
            if summary and (title[:16].lower() in summary.lower() or len(summary) < 24):
                summary = ""

        passed = _is_empirical_worthy(source, title, summary, source_display)
        if apply_filter and not passed:
            continue

        pub_iso = _parse_pubdate(raw_pub, link)
        if not pub_iso or datetime.fromisoformat(pub_iso) > datetime.now(timezone.utc):
            continue
        article_id = hashlib.sha256(link.encode("utf-8")).hexdigest()[:16]
        tier_bonus = 2 if source_display in COUNTRY_TIER1_PUBLISHERS else 0

        results.append(
            {
                "id": article_id,
                "url": link,
                "source_id": source.id,
                "source_name": source_display,
                "lang": source.lang,
                "raw_title": title,
                "raw_summary": summary,
                "image_url": image_url,
                "published_at": pub_iso,
                "category_hint": source.category_hint,
                "priority": source.priority + tier_bonus,
                "filter_pass": passed,
            }
        )
    return source, results, None


def _deduplicate_items(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """跨源事件去重：保留权威度最高的报道；若其缺图，则借用同一事件其他报道的真实配图。"""
    ranked = sorted(
        items,
        key=lambda x: (x.get("priority", 1), 1 if x.get("image_url") else 0, x.get("published_at", "")),
        reverse=True,
    )
    kept: List[Dict[str, Any]] = []
    seen_ids = set()
    for item in ranked:
        if item["id"] in seen_ids:
            continue
        dup_of = None
        for prev in kept:
            if _title_similarity(item["raw_title"], prev["raw_title"]) >= 0.50:
                dup_of = prev
                break
        if dup_of is not None:
            if not dup_of.get("image_url") and item.get("image_url"):
                dup_of["image_url"] = item["image_url"]
            continue
        seen_ids.add(item["id"])
        kept.append(item)
    return kept


_BOILERPLATE_MARKERS = (
    "cookie", "subscribe", "sign in", "log in", "all rights reserved", "copyright",
    "privacy policy", "terms of service", "enable javascript", "read more", "advertisement",
    "follow us", "newsletter", "download app", "đăng nhập", "bản quyền",
)


def _collect_paras(fragment: str, max_chars: int = 3200) -> List[str]:
    paras: List[str] = []
    total = 0
    for m in re.finditer(r"<p\b[^>]*>(.*?)</p>", fragment, flags=re.S | re.I):
        text = _clean_html(m.group(1))
        if len(text) < 35:
            continue
        low = text.lower()
        if any(b in low for b in _BOILERPLATE_MARKERS):
            continue
        paras.append(text)
        total += len(text) + 2
        if total >= max_chars:
            break
    return paras


def _extract_body_from_html(page: str, max_chars: int = 3200) -> str:
    """轻量零依赖正文抽取：优先 <article>/<main> 内实质段落并保留分段；若首块过短则回退全页 <p> 扫描。"""
    cleaned = re.sub(r"<(script|style|noscript|nav|header|footer|aside)[^>]*>.*?</\1>", " ", page, flags=re.S | re.I)

    best_paras: List[str] = []
    for tag in ("article", "main"):
        for m in re.finditer(rf"<{tag}\b[^>]*>(.*?)</{tag}>", cleaned, flags=re.S | re.I):
            if len(m.group(1)) <= 200:
                continue
            cand = _collect_paras(m.group(1), max_chars=max_chars)
            if sum(len(x) for x in cand) > sum(len(x) for x in best_paras):
                best_paras = cand

    # VietnamNet 等站点正文在 <div class="maincontent"> 而非 <article>，若首块不足 300 字则扫描全页 <p>
    if sum(len(x) for x in best_paras) < 300:
        full_paras = _collect_paras(cleaned, max_chars=max_chars)
        if sum(len(x) for x in full_paras) > sum(len(x) for x in best_paras):
            best_paras = full_paras

    if best_paras:
        return "\n\n".join(best_paras)[:max_chars].strip()

    # 兜底提取 og:description / meta description
    for pat in (
        r'<meta[^>]+property=["\']og:description["\'][^>]+content=["\']([^"\']+)["\']',
        r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:description["\']',
        r'<meta[^>]+name=["\']description["\'][^>]+content=["\']([^"\']+)["\']',
        r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+name=["\']description["\']',
    ):
        m = re.search(pat, page, flags=re.I)
        if m:
            desc = _clean_html(m.group(1))
            if len(desc) >= 30:
                return desc[:max_chars]
    return ""


def _fetch_msn_article_info(url: str, timeout: int = 8, max_chars: int = 3200) -> Dict[str, str]:
    """解包 MSN 聚合转载页（ar-XXXX），提取完整正文、配图与原媒体直链。"""
    out = {"image_url": "", "body_text": "", "summary_basis": "snippet", "resolved_url": ""}
    m = re.search(r"msn\.com/([a-z]{2}-[a-z]{2})/.*/ar-([A-Za-z0-9]+)", url, flags=re.I)
    if not m:
        return out
    locale, ar_id = m.group(1), m.group(2)
    api_url = f"https://assets.msn.com/content/view/v2/Detail/{locale}/{ar_id}"
    try:
        raw, _ = _http_get(api_url, timeout=timeout, max_bytes=520_000)
        data = json.loads(raw.decode("utf-8", errors="ignore"))
    except Exception:
        return out
    if not isinstance(data, dict):
        return out
    src_href = (data.get("sourceHref") or "").strip()
    if src_href.startswith("http"):
        out["resolved_url"] = src_href
    body_html = data.get("body") or ""
    body = _extract_body_from_html(body_html, max_chars=max_chars) if body_html else ""
    if not body:
        body = _clean_html(data.get("abstract") or "")[:max_chars]
    if body:
        out["body_text"] = body
        out["summary_basis"] = "fulltext" if len(body) >= 220 else "snippet"
    for res in (data.get("imageResources") or []):
        if isinstance(res, dict) and (res.get("url") or "").startswith("http"):
            img = _upgrade_image_url(res["url"])
            if img:
                out["image_url"] = img
                break
    return out


def fetch_article_page_info(url: str, timeout: int = 8, max_chars: int = 3200) -> Dict[str, str]:
    """单次抓取原文页面，同时提取 og:image 与多段文章正文（支持 MSN 聚合解包，Google News 跳过）。"""
    out = {"image_url": "", "body_text": "", "summary_basis": "snippet", "resolved_url": ""}
    if not url or "news.google.com" in url:
        return out
    if "msn.com/" in url.lower() and "/ar-" in url:
        msn_info = _fetch_msn_article_info(url, timeout=timeout, max_chars=max_chars)
        if msn_info.get("body_text") or msn_info.get("resolved_url"):
            return msn_info
    try:
        data, ctype = _http_get(url, timeout=timeout, max_bytes=520_000)
    except Exception:
        return out
    if "html" not in (ctype or "").lower():
        return out
    page = data.decode("utf-8", errors="ignore")

    for pat in (
        r'<meta[^>]+property=["\']og:image(?::secure_url)?["\'][^>]+content=["\']([^"\']+)["\']',
        r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image["\']',
        r'<meta[^>]+name=["\']twitter:image(?::src)?["\'][^>]+content=["\']([^"\']+)["\']',
        r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+name=["\']twitter:image["\']',
    ):
        m = re.search(pat, page, flags=re.I)
        if m:
            img = _upgrade_image_url(urljoin(url, html.unescape(m.group(1))))
            if img:
                out["image_url"] = img
                break

    body = _extract_body_from_html(page, max_chars=max_chars)
    if body:
        out["body_text"] = body
        out["summary_basis"] = "fulltext" if len(body) >= 220 else "snippet"
    return out


def fetch_og_image(url: str, timeout: int = 8) -> str:
    """访问原文页面提取 og:image / twitter:image 作为真实新闻配图（Google News 跳转链接跳过）。"""
    return fetch_article_page_info(url, timeout=timeout)["image_url"]


def enrich_candidates_for_ai(items: List[Dict[str, Any]], max_workers: int = 8, max_fetch: int = 48) -> Dict[str, Dict[str, str]]:
    """在 AI 摘要前并发抓取可访问原文的正文与配图（每篇最多请求一次）。"""
    targets = [
        a for a in items
        if not a.get("body_text") and "news.google.com" not in (a.get("url") or "")
    ][:max_fetch]
    found: Dict[str, Dict[str, str]] = {}
    if not targets:
        return found
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futs = {pool.submit(fetch_article_page_info, a["url"]): a["id"] for a in targets}
        for fut in as_completed(futs):
            try:
                info = fut.result()
            except Exception:
                info = {"image_url": "", "body_text": "", "summary_basis": "snippet"}
            if info.get("body_text") or info.get("image_url"):
                found[futs[fut]] = info
    return found


def bing_lookup_article(title: str) -> Dict[str, str]:
    """用标题在 Bing News 检索同题报道，同时提取真实原网站直链、高清缩略图与简介。"""
    from urllib.parse import urlencode

    out = {"url": "", "image_url": "", "snippet": ""}
    if not title:
        return out
    is_zh = bool(re.search(r"[\u4e00-\u9fff]", title))
    params = {"q": title[:120], "format": "rss"}
    # cn.bing.com (cc=CN) 不支持新闻 RSS XML，中文检索使用 zh-HK 市场
    params.update({"setlang": "zh-Hans", "cc": "HK", "mkt": "zh-HK"} if is_zh else {"setlang": "en-US", "cc": "US", "mkt": "en-US"})
    try:
        data, _ = _http_get("https://www.bing.com/news/search?" + urlencode(params), timeout=8)
        root = ET.fromstring(data)
    except Exception:
        return out
    for item in root.findall(".//item")[:6]:
        cand = _clean_html(item.findtext("title") or "")
        if _title_similarity(cand, title) < 0.42:
            continue
        link = (item.findtext("link") or "").strip()
        real_url = parse_qs(urlparse(link).query).get("url", [""])[0] or link
        if real_url and "bing.com/news/apiclick" not in real_url:
            out["url"] = real_url
        desc = _clean_html(item.findtext("description") or "")
        if desc and len(desc) >= 24:
            out["snippet"] = desc
        for child in item:
            if child.tag.split("}")[-1] == "Image" and (child.text or "").startswith("http"):
                img = _upgrade_image_url(child.text)
                if img:
                    out["image_url"] = img
                    break
        if out["url"] or out["image_url"]:
            return out
    return out


def bing_lookup_image(title: str) -> str:
    """用标题在 Bing News 检索同题报道配图。"""
    return bing_lookup_article(title)["image_url"]


def _is_broken_vnn_img(img_url: str) -> bool:
    return bool(img_url and "static-images.vnncdn.net" in img_url and "width=800" in img_url)


def _enrich_single_curated_for_reader(article: Dict[str, Any]) -> Dict[str, str]:
    """为入选当期简报的单条新闻补齐：真实原站直链、多段原文正文与有效高清配图。"""
    url = article.get("direct_url") or article.get("resolved_url") or article.get("url") or ""
    img_url = article.get("image_url") or ""
    body_text = article.get("body_text") or ""
    basis = article.get("summary_basis") or "snippet"
    resolved_url = article.get("resolved_url") or ""
    overwrite_img = False
    raw_title = article.get("raw_title") or article.get("title") or ""

    if urlparse(article.get("url") or "").hostname == "news.google.com":
        info = google_news.recover(article, resolved_url)
        if info.get("exclude") or info.get("body_text") or info.get("resolved_url"):
            return info
        # Do not mistake a different article from a title search for this publisher.
        return {}

    broken_vnn = _is_broken_vnn_img(img_url)
    need_page = (
        ("news.google.com" not in url)
        and (
            not body_text
            or len(body_text) < 220
            or "\n\n" not in body_text
            or not img_url
            or broken_vnn
        )
    )
    if need_page and url:
        info = fetch_article_page_info(url, timeout=8, max_chars=3200)
        if info.get("resolved_url"):
            resolved_url = info["resolved_url"]
            url = resolved_url
        if info.get("body_text") and len(info["body_text"]) >= len(body_text):
            body_text = info["body_text"]
            basis = info.get("summary_basis", basis)
        if info.get("image_url") and (not img_url or broken_vnn):
            img_url = info["image_url"]
            overwrite_img = broken_vnn

    # 主链接受付费墙或防爬限制未取到正文时，尝试同题合并的其余可访问来源
    if len(body_text) < 220:
        for rel in (article.get("related_sources") or []):
            rel_url = (rel.get("url") or "").strip() if isinstance(rel, dict) else ""
            if not rel_url or rel_url == url or "news.google.com" in rel_url:
                continue
            rinfo = fetch_article_page_info(rel_url, timeout=8, max_chars=3200)
            if rinfo.get("body_text") and len(rinfo["body_text"]) > len(body_text):
                body_text = rinfo["body_text"]
                basis = rinfo.get("summary_basis", basis)
            if not img_url and rinfo.get("image_url"):
                img_url = rinfo["image_url"]
            if len(body_text) >= 220:
                break

    # 若仍缺正文，尝试通过 Bing News 同题检索补抓可访问页面或公开摘要
    if len(body_text) < 220 and raw_title:
        looked = bing_lookup_article(raw_title)
        if looked.get("url") and looked["url"] != url:
            binfo = fetch_article_page_info(looked["url"], timeout=8, max_chars=3200)
            if binfo.get("body_text") and len(binfo["body_text"]) > len(body_text):
                body_text = binfo["body_text"]
                basis = binfo.get("summary_basis", basis)
                if "news.google.com" in url or not resolved_url:
                    resolved_url = binfo.get("resolved_url") or looked["url"]
        if len(body_text) < 60:
            fallback = (article.get("raw_summary") or looked.get("snippet") or "").strip()
            if len(fallback) > len(body_text):
                body_text = fallback

    if (not img_url or broken_vnn) and not overwrite_img:
        bing_img = bing_lookup_image(raw_title)
        if bing_img:
            img_url = bing_img
            overwrite_img = broken_vnn

    return {
        "resolved_url": resolved_url,
        "image_url": img_url,
        "body_text": body_text,
        "summary_basis": basis,
        "overwrite_image": "1" if overwrite_img else "",
    }


def enrich_curated_for_reader(curated: List[Dict[str, Any]], max_workers: int = 6) -> Dict[str, Dict[str, str]]:
    """并发补齐当期 24 条入选新闻的直链、多段正文与有效配图，支持站内免梯子阅读。"""
    found: Dict[str, Dict[str, str]] = {}
    if not curated:
        return found
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futs = {pool.submit(_enrich_single_curated_for_reader, a): a["id"] for a in curated}
        for fut in as_completed(futs):
            aid = futs[fut]
            try:
                found[aid] = fut.result()
            except Exception:
                continue
    google_news.supplement(curated, found)
    return found


def _detect_image_ext(data: bytes, ctype: str) -> Optional[str]:
    low = (ctype or "").lower()
    if data[:3] == b"\xff\xd8\xff":
        return "jpg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if "jpeg" in low or "jpg" in low:
        return "jpg"
    if "png" in low:
        return "png"
    if "webp" in low:
        return "webp"
    return None


def _download_single_image(article: Dict[str, Any], images_dir: Path) -> str:
    aid = article["id"]
    for ext in ("jpg", "png", "webp", "gif"):
        existing = images_dir / f"{aid}.{ext}"
        if existing.exists() and existing.stat().st_size >= 1500:
            return f"images/{aid}.{ext}"

    img_url = (article.get("image_url") or "").strip()
    if not img_url or not img_url.startswith("http"):
        return ""

    page_url = article.get("direct_url") or article.get("resolved_url") or article.get("url") or ""
    parsed_page = urlparse(page_url) if page_url else None
    referer = f"{parsed_page.scheme}://{parsed_page.netloc}/" if (parsed_page and parsed_page.netloc and "google.com" not in parsed_page.netloc) else ""

    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
    }
    if referer:
        headers["Referer"] = referer

    try:
        req = urllib.request.Request(img_url, headers=headers)
        with urllib.request.urlopen(req, timeout=8) as resp:
            ctype = resp.headers.get("Content-Type", "")
            data = resp.read(1_800_000)
    except Exception:
        return ""

    if len(data) < 1500:
        return ""
    ext = _detect_image_ext(data, ctype)
    if not ext:
        return ""

    out_path = images_dir / f"{aid}.{ext}"
    out_path.write_bytes(data)
    return f"images/{aid}.{ext}"


def localize_curated_images(
    curated: List[Dict[str, Any]],
    images_dir: Path,
    *,
    max_workers: int = 6,
    keep_days: int = 14,
) -> Dict[str, str]:
    """将当期入选新闻配图下载缓存到 output/images/，免梯子秒开并彻底消除外链 403/裂图。"""
    images_dir.mkdir(parents=True, exist_ok=True)
    # 清理超过 keep_days 天的旧图缓存，避免仓库持续膨胀
    cutoff_ts = time.time() - keep_days * 86400
    for old in images_dir.iterdir():
        if old.is_file():
            try:
                if old.stat().st_mtime < cutoff_ts:
                    old.unlink()
            except OSError:
                pass

    results: Dict[str, str] = {}
    if not curated:
        return results
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futs = {pool.submit(_download_single_image, a, images_dir): a["id"] for a in curated}
        for fut in as_completed(futs):
            aid = futs[fut]
            try:
                results[aid] = fut.result()
            except Exception:
                results[aid] = ""
    return results


def _find_image_for(article: Dict[str, Any]) -> str:
    url = article.get("url") or ""
    if "news.google.com" in url:
        return bing_lookup_image(article.get("raw_title") or article.get("title") or "")
    return fetch_og_image(url) or bing_lookup_image(article.get("raw_title") or article.get("title") or "")


def enrich_missing_images(items: List[Dict[str, Any]], max_workers: int = 6) -> Dict[str, str]:
    """为缺图卡片补抓真实配图：原文 og:image 优先，Google News 条目走 Bing 同题检索，返回 {article_id: image_url}。"""
    targets = [a for a in items if not a.get("image_url")]
    found: Dict[str, str] = {}
    if not targets:
        return found
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futs = {pool.submit(_find_image_for, a): a["id"] for a in targets}
        for fut in as_completed(futs):
            try:
                img = fut.result()
            except Exception:
                img = ""
            if img:
                found[futs[fut]] = img
    return found


def fetch_country_news(
    *,
    llm_enabled: bool = False,
    include_local: bool = False,
    include_vi: bool = False,
    max_per_source: int = 16,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    allow_local = include_local or include_vi
    active_sources = [s for s in SOURCES if (llm_enabled or allow_local or not s.requires_llm)]
    all_items: List[Dict[str, Any]] = []
    report: List[Dict[str, Any]] = []

    google_lock = threading.Lock()

    def read(src):
        if src.kind != "google_news":
            return _fetch_single_source(src, max_per_source)
        with google_lock:
            try:
                return _fetch_single_source(src, max_per_source)
            finally:
                time.sleep(1.2)

    def collect(primary):
        src, items, err = read(primary)
        failed = err
        if err and primary.fallback:
            src, items, err = read(primary.fallback)
            if not err and not items:
                err = "备用源未返回有效条目"
        today = datetime.now(timezone(timedelta(hours=8))).date()
        dates = [datetime.fromisoformat(a["published_at"]).astimezone(timezone(timedelta(hours=8))).date() for a in items]
        return items, {"id": primary.id, "name": primary.name, "lang": src.lang,
                       "count": len(items), "error": err, "primary_error": failed,
                       "actual_source": src.name, "used_fallback": src is not primary,
                       "today_count": dates.count(today), "latest_date": str(max(dates)) if dates else ""}

    with ThreadPoolExecutor(max_workers=min(10, max(1, len(active_sources)))) as pool:
        futures = [pool.submit(collect, src) for src in sorted(active_sources, key=lambda s: s.kind == "google_news")]
        for fut in as_completed(futures):
            items, row = fut.result()
            report.append(row)
            all_items.extend(items)

    deduped = _deduplicate_items(all_items)
    report.sort(key=lambda r: r["name"])
    return deduped, report


# 保持向后兼容的别名
fetch_vietnam_news = fetch_country_news
