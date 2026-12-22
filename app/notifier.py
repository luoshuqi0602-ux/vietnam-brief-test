"""每日推送：飞书 / 企业微信 / Telegram / 东盟 11 国合集 PDF 邮件（全部可选，按环境变量自动启用）。

环境变量（本地写在 .env；云端写在 GitHub 仓库 Settings → Secrets and variables → Actions）：
  SITE_URL            简报网页地址（云端自动填写 GitHub Pages 地址）
  FEISHU_WEBHOOK      飞书群自定义机器人 Webhook 地址
  FEISHU_SECRET       （可选）飞书机器人“签名校验”密钥
  WECOM_WEBHOOK       企业微信群机器人 Webhook 地址
  TELEGRAM_BOT_TOKEN  Telegram Bot Token
  TELEGRAM_CHAT_ID    Telegram 接收者 chat_id
  SMTP_USER           发件邮箱账号（如 yourname@qq.com 或 yourname@163.com）
  SMTP_PASS           发件邮箱 SMTP 授权码（非登录密码）
  MAIL_TO             收件邮箱（多个用英文逗号分隔）
  SMTP_HOST / SMTP_PORT （可选；QQ/163/126/Foxmail/企业邮/Gmail/Outlook 自动识别，自定义企业邮可手动指定）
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
from email.headerregistry import Address
from email.message import EmailMessage
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from config import ASEAN_COUNTRIES, CATEGORIES, COUNTRY_CONFIG, DISPLAY, PROJECT_ROOT
from indicators import format_fx_value
from summarizer import load_dotenv

TZ_CN = timezone(timedelta(hours=8))
SHOCK_RANK = {"high": 3, "medium": 2, "low": 1}

_SMTP_DOMAIN_PRESETS: Dict[str, Tuple[str, int]] = {
    "qq.com": ("smtp.qq.com", 465),
    "foxmail.com": ("smtp.qq.com", 465),
    "exmail.qq.com": ("smtp.exmail.qq.com", 465),
    "163.com": ("smtp.163.com", 465),
    "126.com": ("smtp.126.com", 465),
    "yeah.net": ("smtp.yeah.net", 465),
    "sina.com": ("smtp.sina.com", 465),
    "sina.cn": ("smtp.sina.com", 465),
    "aliyun.com": ("smtp.aliyun.com", 465),
    "gmail.com": ("smtp.gmail.com", 465),
    "outlook.com": ("smtp.office365.com", 587),
    "hotmail.com": ("smtp.office365.com", 587),
    "live.com": ("smtp.office365.com", 587),
}


def _resolve_smtp_endpoint(host: str, port_raw: str, user: str) -> Tuple[str, int]:
    """根据显式配置或发件邮箱后缀自动推断 SMTP 服务器与端口。"""
    eff_host = (host or "").strip()
    inferred_port = 465
    if not eff_host and "@" in (user or ""):
        domain = user.rsplit("@", 1)[1].strip().lower()
        preset = _SMTP_DOMAIN_PRESETS.get(domain)
        if preset:
            eff_host, inferred_port = preset
    if (port_raw or "").strip():
        try:
            eff_port = int(str(port_raw).strip())
        except ValueError:
            eff_port = inferred_port
    else:
        eff_port = inferred_port
    return eff_host, eff_port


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
    if os.environ.get("SINGLE_COUNTRY_EMAIL") == "1" and os.environ.get("SMTP_HOST") and os.environ.get("MAIL_TO"):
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


def build_asean_combined_email_message(
    *,
    pdf_path: Path,
    manifest: Optional[Dict[str, Any]],
    sender_user: str,
    recipients: List[str],
    site_url: str = "",
) -> EmailMessage:
    """构建东盟 11 国合集 PDF（一国一页，共 11 页）邮件对象（兼容 QQ / 163 / 企业邮编码规范）。"""
    manifest = manifest or {}
    issue_date = str(manifest.get("issue_date") or datetime.now(TZ_CN).strftime("%Y-%m-%d"))
    total_curated = int(manifest.get("total_curated") or 0)
    total_high = int(manifest.get("total_high_shocks") or 0)
    countries_map = manifest.get("countries") or {}

    base_url = (site_url or "").strip()
    if base_url and not base_url.endswith("/"):
        base_url += "/"
    asean_url = f"{base_url}asean/index.html" if base_url else ""
    combined_pdf_url = f"{base_url}asean/asean_11_countries_latest.pdf" if base_url else ""

    pdf_bytes = Path(pdf_path).read_bytes()
    pdf_size_mb = len(pdf_bytes) / (1024 * 1024)
    attach_name = f"东盟11国国别动态合集_{issue_date}.pdf"
    subject = f"东盟11国国别动态每日简报（{issue_date}）｜11国合集PDF（一国一页·共{len(ASEAN_COUNTRIES)}页）"

    plain_lines = [
        f"东盟 11 国国别动态每日简报（{issue_date}）",
        f"今日 11 国共精选 {total_curated} 条动态（高冲击 {total_high} 条），随信附上 11 页合集 PDF（一国一页，越南排第 1 页，约 {pdf_size_mb:.2f} MB）。",
        "",
    ]
    table_rows: List[str] = []
    for idx, c in enumerate(ASEAN_COUNTRIES, 1):
        info = countries_map.get(c["code"]) or {}
        cnt = int(info.get("curated_count") or 0)
        high = int(info.get("high_shocks") or 0)
        fx_top = info.get("flagship_fx") or {}
        fx_str = f"{fx_top.get('pair', '')} {fx_top.get('sell_fmt', '')}".strip() or c["currency"]
        headline = str(info.get("top_headline") or "今日暂无新增入选动态")
        plain_lines.append(f"P{idx:02d} {c['flag']} {c['name_zh']}（{cnt}条/高冲击{high} | {fx_str}）：{headline}")
        shock_cell = (
            f'<span style="color:#9E1B32;font-weight:700">◆{high}</span>'
            if high
            else '<span style="color:#94A3B8">0</span>'
        )
        bg = "#FFFFFF" if idx % 2 == 1 else "#F8FAFC"
        table_rows.append(
            f'<tr style="background:{bg}">'
            f'<td style="padding:7px 8px;border-bottom:1px solid #E2E8F0;color:#64748B;font-variant-numeric:tabular-nums">P{idx:02d}</td>'
            f'<td style="padding:7px 8px;border-bottom:1px solid #E2E8F0;font-weight:700;color:#0F172A;white-space:nowrap">{c["flag"]} {html.escape(c["name_zh"])}</td>'
            f'<td style="padding:7px 8px;border-bottom:1px solid #E2E8F0;text-align:center;font-variant-numeric:tabular-nums">{cnt}</td>'
            f'<td style="padding:7px 8px;border-bottom:1px solid #E2E8F0;text-align:center;font-variant-numeric:tabular-nums">{shock_cell}</td>'
            f'<td style="padding:7px 8px;border-bottom:1px solid #E2E8F0;color:#334155;white-space:nowrap;font-variant-numeric:tabular-nums;font-size:12px">{html.escape(fx_str)}</td>'
            f'<td style="padding:7px 8px;border-bottom:1px solid #E2E8F0;color:#334155;font-size:12.5px">{html.escape(headline[:56])}</td>'
            "</tr>"
        )

    if base_url:
        plain_lines.extend(["", f"在线 11 国合集 PDF：{combined_pdf_url}", f"东盟 11 国总览页：{asean_url}", f"越南简报主站：{base_url}"])

    links_html = ""
    if base_url:
        links_html = (
            '<div style="margin-top:16px;padding:12px 14px;background:#F3F5F9;border-radius:6px;font-size:13px">'
            f'<a href="{html.escape(combined_pdf_url)}" style="display:inline-block;margin-right:14px;color:#9E1B32;font-weight:700;text-decoration:none">📑 在线打开 11 国合集 PDF ↗</a>'
            f'<a href="{html.escape(asean_url)}" style="display:inline-block;margin-right:14px;color:#0F223D;font-weight:600;text-decoration:none">🌏 东盟 11 国全景总览 ↗</a>'
            f'<a href="{html.escape(base_url)}" style="display:inline-block;color:#0F223D;font-weight:600;text-decoration:none">🇻🇳 越南简报主站 ↗</a>'
            "</div>"
        )

    html_body = f"""<!DOCTYPE html>
<html lang="zh-CN">
<body style="margin:0;padding:16px;background:#F8FAFC;font-family:-apple-system,BlinkMacSystemFont,'PingFang SC','Microsoft YaHei',sans-serif;color:#0F172A">
  <div style="max-width:740px;margin:0 auto;background:#FFFFFF;border:1px solid #DCE2EC;border-radius:8px;overflow:hidden">
    <div style="background:#0F223D;color:#FFFFFF;padding:18px 22px;border-bottom:3px solid #9E1B32">
      <div style="font-size:11px;letter-spacing:0.14em;color:#DFB878;font-weight:700">ASEAN-11 DAILY BRIEFING · MORNING &amp; EVENING DIGEST</div>
      <h2 style="margin:6px 0 4px;font-size:20px;line-height:1.3">东盟 11 国国别动态每日简报（{html.escape(issue_date)}）</h2>
      <div style="font-size:12.5px;color:#CBD5E1">覆盖政治、经济、文化、社会、生态、对外外交与军事七大维度 · 随信附带严格 11 页合集 PDF（一国一页，约 {pdf_size_mb:.2f} MB）</div>
    </div>
    <div style="padding:18px 22px">
      <div style="margin-bottom:14px;font-size:13.5px;color:#334155">
        今日 11 国共精选 <strong style="color:#0F223D">{total_curated}</strong> 条动态，其中高冲击事件 <strong style="color:#9E1B32">{total_high}</strong> 条。点击附件标题查看详情，正文和译文以来源可用性为准。
      </div>
      <table style="width:100%;border-collapse:collapse;font-size:13px;border:1px solid #E2E8F0">
        <thead>
          <tr style="background:#EEF2F7;color:#0F223D;text-align:left">
            <th style="padding:8px;border-bottom:1px solid #CBD5E1">页码</th>
            <th style="padding:8px;border-bottom:1px solid #CBD5E1">国家</th>
            <th style="padding:8px;border-bottom:1px solid #CBD5E1;text-align:center">条数</th>
            <th style="padding:8px;border-bottom:1px solid #CBD5E1;text-align:center">高冲击</th>
            <th style="padding:8px;border-bottom:1px solid #CBD5E1">代表汇率</th>
            <th style="padding:8px;border-bottom:1px solid #CBD5E1">头版要闻</th>
          </tr>
        </thead>
        <tbody>
          {"".join(table_rows)}
        </tbody>
      </table>
      {links_html}
      <p style="margin:14px 0 0;font-size:11.5px;color:#64748B">本邮件由东盟 11 国国别动态自动简报系统每日 18:00 自动发送 · 仅供内部研究参考。</p>
    </div>
  </div>
</body>
</html>"""

    msg = EmailMessage()
    if manifest.get("unavailable"):
        subject = "【未更新：" + "、".join(manifest["unavailable"]) + "】" + subject
    msg["Subject"] = subject
    # 使用标准 Address 对象：发往 SMTP 线上自动编码为未加引号的 RFC-2047 ASCII 显示名 + 精确授权账号地址，兼容 QQ/163 SMTP
    msg["From"] = Address("东盟11国每日简报", addr_spec=sender_user)
    msg["To"] = ", ".join(recipients)
    msg.set_content("\n".join(plain_lines), subtype="plain", charset="utf-8")
    msg.add_alternative(html_body, subtype="html", charset="utf-8")
    msg.add_attachment(
        pdf_bytes,
        maintype="application",
        subtype="pdf",
        filename=attach_name,
    )
    return msg


def send_asean_combined_email(
    *,
    pdf_path: Path,
    manifest: Optional[Dict[str, Any]] = None,
    site_url: str = "",
) -> Dict[str, Any]:
    """通过国内/通用 SMTP 发送东盟 11 国合集 PDF 附件邮件。未配置凭证时安全跳过。"""
    load_dotenv(PROJECT_ROOT / ".env")
    user = os.environ.get("SMTP_USER", "").strip()
    password = os.environ.get("SMTP_PASS", "").strip()
    to_list = [x.strip() for x in os.environ.get("MAIL_TO", "").split(",") if x.strip()]
    host_raw = os.environ.get("SMTP_HOST", "").strip()
    port_raw = os.environ.get("SMTP_PORT", "").strip()

    if not (user and password and to_list):
        return {
            "status": "skipped",
            "message": "未检测到完整的 SMTP_USER / SMTP_PASS / MAIL_TO 环境变量，已跳过邮件推送",
        }

    host, port = _resolve_smtp_endpoint(host_raw, port_raw, user)
    if not host:
        return {
            "status": "failed",
            "message": f"无法根据发件邮箱 {user} 自动识别 SMTP 服务器，请显式配置 SMTP_HOST（如 smtp.qq.com / smtp.163.com）",
        }

    pdf_file = Path(pdf_path)
    if not pdf_file.is_file():
        return {
            "status": "failed",
            "message": f"未找到 11 国合集 PDF 附件：{pdf_file}",
        }

    msg = build_asean_combined_email_message(
        pdf_path=pdf_file,
        manifest=manifest,
        sender_user=user,
        recipients=to_list,
        site_url=site_url or os.environ.get("SITE_URL", "").strip(),
    )

    try:
        ctx = ssl.create_default_context()
        if port == 465:
            server = smtplib.SMTP_SSL(host, port, context=ctx, timeout=45)
        else:
            server = smtplib.SMTP(host, port, timeout=45)
            server.ehlo()
            server.starttls(context=ctx)
            server.ehlo()
        try:
            server.login(user, password)
            refused = server.send_message(msg, from_addr=user, to_addrs=to_list)
            if refused:
                return {"status": "failed", "message": f"SMTP 拒收 {len(refused)} 个地址，请检查投递记录"}
        finally:
            try:
                server.quit()
            except smtplib.SMTPException:
                # QQ 邮箱 SMTP 在 DATA 返回 250 OK 后偶尔会主动断开连接导致 QUIT 抛错，忽略即可
                pass
        size_kb = pdf_file.stat().st_size // 1024
        return {
            "status": "sent",
            "host": host,
            "port": port,
            "recipients": to_list,
            "pdf_kb": size_kb,
            "message": f"已通过 {host}:{port} 发送至 {', '.join(to_list)}（附件 {size_kb} KB）",
        }
    except smtplib.SMTPAuthenticationError as e:
        return {
            "status": "failed",
            "message": f"SMTP 认证失败（{host}:{port}）：请确认 SMTP_PASS 填写的是邮箱「SMTP 授权码」而非登录密码（{e}）",
        }
    except Exception as e:
        return {
            "status": "failed",
            "message": f"SMTP 发送失败（{host}:{port}）{type(e).__name__}: {str(e)[:200]}",
        }
