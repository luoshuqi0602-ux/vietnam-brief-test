"""Resolve a Google News RSS item to its public publisher page. No login or paywall access."""
import html
import ipaddress
import json
import re
import socket
import urllib.parse as parse
import urllib.request as request
from datetime import datetime
from html.parser import HTMLParser
from difflib import SequenceMatcher

from freshness import CN, parse_time

UA = "Mozilla/5.0 (compatible; ASEANBrief/2.8; +https://luoshuqi0602-ux.github.io/vietnam-brief-test/)"
NEWS = "news.google.com"


def public(url):
    parsed = parse.urlsplit(url)
    if (parsed.scheme not in ("https", "http") or not parsed.hostname or parsed.username is not None
            or parsed.port not in (None, 443, 80) or "\\" in url):
        raise ValueError("not a public HTTP URL")
    for addr in socket.getaddrinfo(parsed.hostname, parsed.port or 443):
        if not ipaddress.ip_address(addr[4][0]).is_global:
            raise ValueError("not a public address")
    return url


class Redirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return super().redirect_request(req, fp, code, msg, headers, public(newurl))


def fetch(url, data=None):
    req = request.Request(public(url), data=data, headers={"User-Agent":UA})
    with request.build_opener(Redirect).open(req, timeout=10) as response:
        return response.read(1500000).decode("utf-8", "replace")


def resolve(url):
    # RSS reader redirect, interoperable with googlenewsdecoder's Fbv4je request.
    parsed = parse.urlsplit(url)
    match = re.fullmatch(r"/(?:rss/)?(?:articles|read)/([A-Za-z0-9_-]{10,2048})", parsed.path)
    if parsed.hostname != NEWS or not match:
        return ""
    key = match[1]
    page = fetch("https://news.google.com/rss/articles/"+key)
    stamp = re.search(r'data-n-a-ts="(\d+)"', page)
    token = re.search(r'data-n-a-sg="([^"]+)"', page)
    if not stamp or not token:
        return ""
    context = [["X","X",["X","X"],None,None,1,1,"US:en",None,1,None,None,None,None,None,0,1],
               "X","X",1,[1,1,1],1,1,None,0,0,None,0]
    args = ["garturlreq", context, key, int(stamp[1]), html.unescape(token[1])]
    payload = [[["Fbv4je",json.dumps(args, separators=(",",":"))]]]
    result = fetch("https://news.google.com/_/DotsSplashUi/data/batchexecute",
                   parse.urlencode({"f.req": json.dumps(payload)}).encode())
    for line in result.splitlines():
        if line.startswith("[["):
            for item in json.loads(line):
                if len(item) >= 3 and item[1] == "Fbv4je":
                    decoded = json.loads(item[2])
                    if decoded[0] == "garturlres":
                        return public(decoded[1].replace("http://","https://",1))
    return ""


class Meta(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags = {}
        self.heading = ""
        self.active = False

    def handle_starttag(self, tag, attrs):
        if tag == "title":
            self.active = True
        elif tag == "meta":
            d = dict(attrs)
            key = d.get("property") or d.get("name") or d.get("itemprop")
            if key and d.get("content"):
                self.tags.setdefault(key.lower(), d["content"])

    def handle_data(self, data):
        if self.active:
            self.heading += data

    def handle_endtag(self, tag):
        if tag == "title":
            self.active = False


def normalized(text):
    return re.sub(r"[\W_]", "", html.unescape(text).casefold())


def extract(page, article):
    from fetcher import _extract_body_from_html
    meta = Meta()
    meta.feed(page)
    tags = meta.tags
    expected = normalized(article["raw_title"])
    titles = [normalized(x) for x in (tags.get("og:title",""), meta.heading)]
    if not expected or not any(t and (expected in t or (len(t) >= 10 and t in expected)
            or SequenceMatcher(None, expected, t).ratio() >= .66) for t in titles):
        return {"reason":"标题未匹配"}
    dates = re.findall(r'"datePublished"\s*:\s*"([^"]+)"', page.replace(chr(92),""))
    stamp = next((dt for dt in (parse_time(x) for x in
                  [tags.get("article:published_time"), tags.get("datepublished"), *dates]) if dt), None)
    original = parse_time(article.get("published_at"))
    out = {}
    if stamp and original:
        out["publisher_time"] = stamp.isoformat()
        if stamp.date() != original.date() or stamp > datetime.now(CN):
            return dict(out, reason="原站刊期不符", exclude=True)
    lead = html.unescape(tags.get("og:description") or tags.get("description") or "").strip()
    raw = _extract_body_from_html(page)
    paras = []
    if "Make Kalkine Media My Trusted Source" in raw:
        raw = raw.split("Make Kalkine Media My Trusted Source",1)[1].strip()
    for p in raw.split("\n\n"):
        p = " ".join(p.split())
        if re.search(r"(?i)stay ahead with our breaking|reset your password|select visibility|exclusive interviews, market data|need team access|^source:|translated by AI|"
                     r"subscribe|subscription|sign in|log in|photo by|cookie|all rights reserved|"
                     r"copyright|^read also|^related articles|^advertisement|captcha|cloudflare|"
                     r"enable javascript|access denied|^share this|^tags:|^follow us", p):
            continue
        if p and p not in paras and normalized(p) != expected:
            paras.append(p)
    text = "\n\n".join(paras)
    if len(text) >= 220 and len(paras) >= 2 and normalized(text) != normalized(lead):
        out.update(body_text=text,summary_basis="fulltext")
    else:
        for snippet in (lead, text):
            if len(snippet) >= 32 and normalized(snippet) not in expected and not re.search(
                    r"subscribe|subscription|login|javascript|cookies|exclusive interviews|access denied|captcha",snippet,re.I):
                out.update(body_text=" ".join(snippet.split())[:650],summary_basis="snippet")
                break
    return out


def recover(a, link=""):
    result = {}
    try:
        url = link or resolve(a["url"])
        if not url or parse.urlsplit(url).hostname == NEWS:
            return {"reason":"未取得直链"}
        result["resolved_url"] = public(url)
        result.update(extract(fetch(url), a))
        if parse.urlsplit(url).hostname == "asia.nikkei.com" and len(result.get("body_text","")) < 600:
            result["summary_basis"] = "snippet"
    except Exception as exc:
        result["reason"] = str(getattr(exc, "code", None) or type(exc).__name__)
    return result


def channel_lead(page, url, title):
    """Match both the publisher's story identifier and headline in its public feed."""
    match = re.search(r"khmertimeskh\.com/(?:\?p=)?(?:50)?(\d{7})(?:/|$)", url)
    if not match:
        return {}
    for chunk in page.split('data-post="khmertimesbreakingnews/')[1:]:
        post = chunk.split('"', 1)[0]
        if not post.isdigit() or not re.search(
                r'khmertimeskh\.com/(?:\?p=)?(?:50)?'+match[1]+r'(?:/|["<])', chunk):
            continue
        block = re.search(r'<div class="tgme_widget_message_text[^>]*>(.*?)</div>', chunk, re.S)
        if not block:
            continue
        parts = [html.unescape(re.sub(r"<[^>]+>", "", part)).strip()
                 for part in re.split(r"<br\s*/?>", block[1])]
        if not parts or normalized(parts[0]) != normalized(title):
            continue
        for part in parts[1:]:
            if len(part) >= 38 and not part.startswith(("#","READ","http")):
                return dict(body_text=part, summary_basis="snippet",
                            evidence_url="https://t.me/khmertimesbreakingnews/"+post)
    return {}


def supplement(items, found):
    missing = [a for a in items if not found.get(a["id"],{}).get("body_text")
               and not found.get(a["id"],{}).get("exclude")
               and parse.urlsplit(found.get(a["id"],{}).get("resolved_url","")).hostname
                   in ("www.khmertimeskh.com", "khmertimeskh.com")]
    cursor = ""
    for _ in range(3):
        if not missing:
            return
        try:
            page = fetch("https://t.me/s/khmertimesbreakingnews"+cursor)
            oldest = re.search(r'data-post="khmertimesbreakingnews/(\d+)"', page)
            for a in missing[:]:
                row = found[a["id"]]
                lead = channel_lead(page,row["resolved_url"],a["raw_title"])
                if lead:
                    row.update(lead)
                    missing.remove(a)
            if not oldest:
                return
            cursor = "?before="+oldest[1]
        except (OSError,ValueError):
            return


def reviewed(articles, day):
    """Apply only verified same-day edits matched by both article ID and source title."""
    from pathlib import Path
    path = Path(__file__).resolve().parents[1] / "data" / "editorial-review.json"
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("day") != str(day):
        return {}
    return {a["id"]: data["items"][a["id"]] for a in articles
            if a["id"] in data["items"] and a.get("raw_title") == data["items"][a["id"]]["raw_title"]}
