"""每日推送：飞书 / 企业微信 / Telegram / 邮件（全部可选，按环境变量自动启用）。

环境变量（本地写在 .env；云端写在 GitHub 仓库 Settings → Secrets and variables → Actions）：
  SITE_URL            简报网页地址（云端自动填写 GitHub Pages 地址）
  FEISHU_WEBHOOK      飞书群自定义机器人 Webhook 地址
  FEISHU_SECRET       （可选）飞书机器人“签名校验”密钥
  WECOM_WEBHOOK       企业微信群机器人 Webhook 地址
  TELEGRAM_BOT_TOKEN  Telegram Bot Token
  TELEGRAM_CHAT_ID    Telegram 接收者 chat_id
  SMTP_HOST / SMTP_PORT / SMTP_USER / SMTP_PASS / MAIL_TO   邮件推送（如 QQ 邮箱 smtp.qq.com:465 + 授权码）
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import html
import json
import os
import smtplib
import ssl
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr
from typing import Any, Dict, List

from config import CATEGORIES, COUNTRY_CONFIG, DISPLAY
from indicators import format_fx_value

TZ_CN = timezone(timedelta(hours=8))
SHOCK_RANK = {"high": 3, "medium": 2, "low": 1}


def _post_json(url: str, payload: Dict[str, Any], timeout: int = 12) -> str:
    req = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="ignore")[:300]


def _top_items(articles: List[Dict[str, Any]], n: int = 8) -> List[Dict[str, Any]]:
    return sorted(
        articles,
        key=lambda a: (SHOCK_RANK.get(a.get("shock_level", "low"), 1), a.get("importance", 3), a.get("published_at", "")),
        reverse=True,
    )[:n]


def _cat_label(a: Dict[str, Any]) -> str:
    return CATEGORIES.get(a.get("category", ""), {}).get("label", "政经")


def _fx_line(fx: Dict[str, Any]) -> str:
    if not fx or not fx.get("items"):
        return ""
    ccy = fx.get("currency") or COUNTRY_CONFIG.get("currency", "VND")
    src = fx.get("source") or COUNTRY_CONFIG.get("fx_source_label", "参考汇价")
    watch = ("EUR", "CNY") if ccy == "USD" else ("USD", "CNY")
    parts = []
    for r in fx["items"]:
        if r["code"] in watch and r.get("sell"):
            chg = f"（{r['chg_pct']:+.2f}%）" if r.get("chg_pct") is not None else ""
            parts.append(f"{r['code']}/{ccy} {format_fx_value(r['sell'])}{chg}")
    return f"{src}：" + "；".join(parts) if parts else ""


def _send_feishu(webhook: str, secret: str, title: str, items: List[Dict[str, Any]], site_url: str, fx_text: str) -> str:
    content: List[List[Dict[str, Any]]] = []
    if fx_text:
        content.append([{"tag": "text", "text": f"💱 {fx_text}"}])
    for i, a in enumerate(items, 1):
        mark = "⚡" if a.get("shock_level") == "high" else "•"
        content.append([
            {"tag": "text", "text": f"{mark} {i}. 【{_cat_label(a)}】"},
            {"tag": "a", "text": a["title"], "href": a["url"]},
        ])
        content.append([{"tag": "text", "text": f"    {a['summary']}"}])
    if site_url:
        content.append([{"tag": "a", "text": "👉 打开完整图文简报（含配图与 CSV 底表）", "href": site_url}])

    payload: Dict[str, Any] = {"msg_type": "post", "content": {"post": {"zh_cn": {"title": title, "content": content}}}}
    if secret:
        ts = str(int(time.time()))
        string_to_sign = f"{ts}\n{secret}".encode("utf-8")
        sign = base64.b64encode(hmac.new(string_to_sign, b"", digestmod=hashlib.sha256).digest()).decode("utf-8")
        payload.update({"timestamp": ts, "sign": sign})
    return _post_json(webhook, payload)


def _send_wecom(webhook: str, title: str, items: List[Dict[str, Any]], site_url: str) -> str:
    # 企业微信图文消息（最多 8 条，自带配图）
    articles = []
    head_pic = next((a.get("image_url") for a in items if a.get("image_url")), "")
    if site_url:
        articles.append({"title": title, "description": "点击查看完整图文简报", "url": site_url, "picurl": head_pic})
    for a in items[: 8 - len(articles)]:
        articles.append({
            "title": f"【{_cat_label(a)}】{a['title']}",
            "description": a["summary"],
            "url": a["url"],
            "picurl": a.get("image_url") or "",
        })
    return _post_json(webhook, {"msgtype": "news", "news": {"articles": articles}})


def _send_telegram(token: str, chat_id: str, title: str, items: List[Dict[str, Any]], site_url: str, fx_text: str) -> str:
    lines = [f"<b>{html.escape(title)}</b>"]
    if fx_text:
        lines.append(f"💱 {html.escape(fx_text)}")
    for i, a in enumerate(items, 1):
        mark = "⚡" if a.get("shock_level") == "high" else "•"
        lines.append(
            f"\n{mark} {i}. [{html.escape(_cat_label(a))}] <a href=\"{html.escape(a['url'])}\">{html.escape(a['title'])}</a>\n{html.escape(a['summary'])}"
        )
    if site_url:
        lines.append(f"\n👉 <a href=\"{html.escape(site_url)}\">打开完整图文简报</a>")
    text = "\n".join(lines)[:4000]
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    return _post_json(url, {"chat_id": chat_id, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True})


def _send_email(title: str, items: List[Dict[str, Any]], site_url: str, fx_text: str) -> str:
    host = os.environ.get("SMTP_HOST", "").strip()
    port = int(os.environ.get("SMTP_PORT", "465") or 465)
    user = os.environ.get("SMTP_USER", "").strip()
    password = os.environ.get("SMTP_PASS", "").strip()
    to_list = [x.strip() for x in os.environ.get("MAIL_TO", "").split(",") if x.strip()]
    if not (host and user and password and to_list):
        return "skip"

    rows = []
    for a in items:
        img = (
            f'<img src="{html.escape(a["image_url"])}" width="560" style="width:100%;max-width:560px;border-radius:8px;display:block;margin:8px 0" />'
            if a.get("image_url")
            else ""
        )
        shock = '<span style="color:#b91c1c;font-weight:700">⚡高冲击 </span>' if a.get("shock_level") == "high" else ""
        rows.append(
            f'<div style="padding:14px 0;border-bottom:1px solid #eee">'
            f'<div style="font-size:12px;color:#666">{shock}【{html.escape(_cat_label(a))}】{html.escape(a["source_name"])}</div>'
            f'<a href="{html.escape(a["url"])}" style="font-size:17px;font-weight:700;color:#111;text-decoration:none">{html.escape(a["title"])}</a>'
            f'{img}<div style="font-size:14px;color:#444;line-height:1.6">{html.escape(a["summary"])}</div></div>'
        )
    fx_html = f'<p style="color:#0f5132">💱 {html.escape(fx_text)}</p>' if fx_text else ""
    link_html = f'<p><a href="{html.escape(site_url)}">👉 打开完整图文简报（含 CSV 实证底表）</a></p>' if site_url else ""
    body = (
        f'<div style="max-width:600px;margin:auto;font-family:-apple-system,PingFang SC,sans-serif">'
        f'<h2>{html.escape(title)}</h2>{fx_html}{"".join(rows)}{link_html}</div>'
    )

    msg = MIMEMultipart("alternative")
    msg["Subject"] = title
    msg["From"] = formataddr((COUNTRY_CONFIG["title"], user))
    msg["To"] = ", ".join(to_list)
    msg.attach(MIMEText(body, "html", "utf-8"))

    if port == 465:
        with smtplib.SMTP_SSL(host, port, context=ssl.create_default_context(), timeout=20) as s:
            s.login(user, password)
            s.sendmail(user, to_list, msg.as_string())
    else:
        with smtplib.SMTP(host, port, timeout=20) as s:
            s.starttls(context=ssl.create_default_context())
            s.login(user, password)
            s.sendmail(user, to_list, msg.as_string())
    return "ok"


def send_notifications(articles: List[Dict[str, Any]], fx: Dict[str, Any], status: Dict[str, Any] = None) -> List[str]:
    """按已配置渠道发送每日摘要，返回各渠道执行结果。"""
    site_url = os.environ.get("SITE_URL", "").strip()
    date_str = datetime.now(TZ_CN).strftime("%Y-%m-%d")
    status = status or {}
    if status.get("level") == "failed":
        # 严重异常：不推送内容，只发运维告警
        items = []
        title = f"【告警】{COUNTRY_CONFIG['title']} {date_str} 生成失败：{status.get('message', '')}"
        fx_text = "本次未发布新网页，网站保留上一期内容。请在 GitHub 仓库 Actions 页面查看运行日志。"
    else:
        items = _top_items(articles, int(DISPLAY.get("push_top_n", 8)))
        high = sum(1 for a in articles if a.get("shock_level") == "high")
        title = f"{COUNTRY_CONFIG['title']} {date_str}｜精选 {len(articles)} 条，高冲击 {high} 条"
        fx_text = _fx_line(fx)
        if status.get("level") == "degraded":
            fx_text = (fx_text + "\n" if fx_text else "") + f"⚠️ 系统提示：{status.get('message', '')}"

    channels = []
    if os.environ.get("FEISHU_WEBHOOK"):
        channels.append(("飞书", lambda: _send_feishu(os.environ["FEISHU_WEBHOOK"], os.environ.get("FEISHU_SECRET", ""), title, items, site_url, fx_text)))
    if os.environ.get("WECOM_WEBHOOK"):
        channels.append(("企业微信", lambda: _send_wecom(os.environ["WECOM_WEBHOOK"], title, items, site_url)))
    if os.environ.get("TELEGRAM_BOT_TOKEN") and os.environ.get("TELEGRAM_CHAT_ID"):
        channels.append(("Telegram", lambda: _send_telegram(os.environ["TELEGRAM_BOT_TOKEN"], os.environ["TELEGRAM_CHAT_ID"], title, items, site_url, fx_text)))
    if os.environ.get("SMTP_HOST") and os.environ.get("MAIL_TO"):
        channels.append(("邮件", lambda: _send_email(title, items, site_url, fx_text)))

    results = []
    if not channels:
        return ["未配置任何推送渠道（可选：飞书/企业微信/Telegram/邮件）"]
    for name, fn in channels:
        try:
            resp = fn()
            results.append(f"{name}: 已发送 {resp[:80] if isinstance(resp, str) else ''}")
        except Exception as e:
            results.append(f"{name}: 发送失败 {type(e).__name__}: {str(e)[:120]}")
    return results
