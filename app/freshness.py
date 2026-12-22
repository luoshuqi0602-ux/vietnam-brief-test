"""北京时间刊期、抓取时序和当批产物校验。"""
from datetime import datetime, timedelta, timezone
import os

CN = timezone(timedelta(hours=8))


def parse_time(value):
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return dt.astimezone(CN) if dt.tzinfo else None
    except (TypeError, ValueError, OverflowError):
        return None


def batch_id():
    return os.environ.get("BRIEF_BATCH", "")


def screen_country(code, news, status, now):
    """返回可刊发条目、整页缺失原因及剔除条数。"""
    now = now.astimezone(CN)
    stamp = parse_time(news.get("generated_at"))
    if not stamp or (news.get("country") or {}).get("code") != code:
        return [], "本期国别数据缺失或无法验证", 0
    if stamp.date() != now.date() or stamp > now:
        return [], "本期未更新，已排除其他刊期数据", 0
    selected = [s.strip() for s in os.getenv("BRIEF_SELECTED", "all").lower().split(",")]
    if batch_id() and ("all" in selected or code in selected) and news.get("batch_id") != batch_id():
        return [], "本轮采集未完成，已排除上轮数据", 0
    if status.get("level") == "failed":
        return [], "本轮信源采集失败", 0
    items = news.get("articles") or []
    valid = []
    for item in items:
        pub = parse_time(item.get("published_at"))
        fetched = parse_time(item.get("fetched_at")) if "fetched_at" in item else stamp
        if pub and fetched and pub.date() == now.date() and pub <= fetched <= stamp:
            valid.append(item)
    if items and not valid:
        return [], "新闻时间未通过核验，暂不刊发", len(items)
    return valid, "", len(items) - len(valid)
