"""Only bounded data settings are accepted from the daily edition trial."""
import json
from pathlib import Path

POLICY = Path(__file__).resolve().parents[1] / "data" / "press-policy.json"
# gutter (pt), weight of a long summary in the column partition.
PROFILES = {"standard": (21, 115), "compact": (16, 115),
            "weighted": (21, 58), "balanced": (16, 58),
            "lines": (19, 0), "narrow": (15, 0)}


def load():
    try:
        data = json.loads(POLICY.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def profile(code):
    value = load().get("layout", {}).get(code, "standard")
    return value if value in PROFILES else "standard"


def reuse_edits(articles, day):
    """Only reuse a checked excerpt on the same article with the same text."""
    data = load()
    if data.get("day") != day:
        return
    from summarizer import refine_summary
    for article in articles:
        record = data.get("edits", {}).get(article["id"])
        if not record or record["title"] != article["title"] or article["summary"] not in (record["old"], record.get("original",record["old"])):
            continue
        excerpt = record["new"]
        if excerpt in (article.get("body_zh") or article.get("body_text") or "") and refine_summary(
                dict(article, summary=excerpt)) == excerpt:
            article["summary"] = excerpt
