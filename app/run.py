#!/usr/bin/env python3
"""越南金融实证政经简报 — 一键抓取、过滤礼宾噪音、5 维实证分类并导出图文看板 + CSV 事件底表。"""

from __future__ import annotations

import argparse
import json
import sys
import threading
import time
import webbrowser
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict

APP_DIR = Path(__file__).resolve().parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from config import CATEGORIES, CATEGORY_ORDER, COUNTRY_CONFIG, DISPLAY
from fetcher import (
    enrich_candidates_for_ai,
    enrich_curated_for_reader,
    fetch_vietnam_news,
    localize_curated_images,
)
from indicators import fetch_vcb_fx
from notifier import send_notifications
from renderer import write_outputs
from storage import NewsStore
from summarizer import (
    generate_reader_details,
    get_llm_config,
    load_dotenv,
    summarize_articles,
    translate_curated_bodies,
)
from datetime import datetime, timedelta, timezone

BASE_DIR = APP_DIR.parent
DATA_DIR = BASE_DIR / "data"
OUTPUT_DIR = BASE_DIR / "output"
DB_PATH = DATA_DIR / "news.db"
TZ_CN = timezone(timedelta(hours=8))

_PIPELINE_LOCK = threading.Lock()


def evaluate_health(
    *,
    source_report,
    curated,
    raw_count: int = -1,
    llm_enabled: bool,
    pending_count: int,
    ai_done: int,
    fx_ok: bool,
) -> Dict[str, Any]:
    """运行健康检查：ok 正常 / degraded 部分异常（照常发布并提示）/ failed 严重异常（不覆盖昨日网页并告警）。"""
    total = len(source_report)
    failed = [s for s in source_report if s.get("error")]
    empty = [s for s in source_report if not s.get("error") and s.get("count", 0) == 0]
    ok_ratio = (total - len(failed)) / total if total else 0.0
    problems = []
    if failed:
        problems.append(f"{len(failed)} 个信源抓取失败（{'、'.join(s['name'] for s in failed[:4])}{'等' if len(failed) > 4 else ''}）")
    if llm_enabled and pending_count and ai_done == 0:
        problems.append("AI 中文提炼本次未成功（额度用尽或接口异常），已临时使用规则摘要")
    if not fx_ok:
        problems.append("汇率指标暂不可用")

    if not curated:
        problems.append("今日暂无符合条件的新增事件")
    if raw_count == 0 or ok_ratio < 0.4:
        level = "failed"
    elif problems:
        level = "degraded"
    else:
        level = "ok"
    labels = {"ok": "✅ 运行正常", "degraded": "⚠️ 部分异常", "failed": "❌ 严重异常"}
    return {
        "level": level,
        "level_label": labels[level],
        "message": "；".join(problems) if problems else "全部信源与功能正常",
        "checked_at": datetime.now(TZ_CN).isoformat(timespec="seconds"),
        "sources_total": total,
        "sources_failed": [{"name": s["name"], "error": s["error"]} for s in failed],
        "sources_empty": [s["name"] for s in empty],
        "curated_count": len(curated),
        "ai_enabled": llm_enabled,
        "ai_processed_this_run": ai_done,
        "fx_ok": fx_ok,
    }


def run_pipeline(*, limit: int = 24, include_vi: bool = False, notify: bool = False) -> Dict[str, Any]:
    with _PIPELINE_LOCK:
        load_dotenv(BASE_DIR / ".env")
        llm_cfg = get_llm_config()
        llm_enabled = llm_cfg is not None
        llm_model = llm_cfg["model"] if llm_cfg else ""

        print(
            f"[1/6] 模式检测: {'AI 中文提炼模式 (' + llm_cfg['provider'] + ' · ' + llm_model + ')' if llm_enabled else '零密钥直出模式（配置 GEMINI_API_KEY / SILICONFLOW_API_KEY / LLM_API_KEY 后开启全中文 AI 提炼）'}"
        )

        raw_items, source_report = fetch_vietnam_news(llm_enabled=llm_enabled, include_vi=include_vi)
        ok_cnt = sum(1 for s in source_report if not s.get("error"))
        print(f"[2/6] 新闻抓取完成: {ok_cnt}/{len(source_report)} 个信源正常，过滤去重后 {len(raw_items)} 条有效事件")
        for s in source_report:
            if s.get("error"):
                print(f"      ! {s['name']} 暂不可用: {s['error'][:90]}")

        store = NewsStore(DB_PATH)
        inserted = store.upsert_raw_articles(raw_items)

        target_mode = "llm" if llm_enabled else "heuristic"
        ai_done = 0
        pending = store.get_unprocessed(target_mode=target_mode, limit=160 if llm_enabled else 80)
        if pending:
            if llm_enabled:
                enriched = enrich_candidates_for_ai(pending, max_fetch=48)
                store.update_article_enrichment(enriched)
                fulltext_cnt = sum(1 for v in enriched.values() if v.get("summary_basis") == "fulltext")
                for item in pending:
                    info = enriched.get(item["id"])
                    if info:
                        if info.get("body_text"):
                            item["body_text"] = info["body_text"]
                            item["summary_basis"] = info.get("summary_basis", "snippet")
                        if not item.get("image_url") and info.get("image_url"):
                            item["image_url"] = info["image_url"]
                print(f"[3/6] 已提取 {fulltext_cnt} 篇可访问原文正文，正在对 {len(pending)} 条事件做 AI 中文提炼与数字核对（新增入库 {inserted} 条）...")
            else:
                print(f"[3/6] 正在对 {len(pending)} 条事件做 5 维实证标注与摘要（新增入库 {inserted} 条）...")
            processed_map = summarize_articles(pending, llm_cfg=llm_cfg)
            ai_done = sum(1 for r in processed_map.values() if r.get("mode") == "llm")
            for aid, res in processed_map.items():
                store.save_processed(
                    aid,
                    mode=res["mode"],
                    is_relevant=res["is_relevant"],
                    category=res["category"],
                    title=res["title"],
                    summary=res["summary"],
                    importance=res["importance"],
                    tags=res["tags"],
                    shock_level=res["shock_level"],
                    sentiment=res["sentiment"],
                    sentiment_score=res["sentiment_score"],
                    policy_flag=res["policy_flag"],
                    entities=res["entities"],
                )
        else:
            print(f"[3/6] 候选事件均已缓存处理完毕（新增入库 {inserted} 条）")

        issue_date = datetime.now(TZ_CN).strftime("%Y-%m-%d")
        curated = store.get_curated_articles(
            limit=limit, include_vi_without_llm=include_vi, llm_enabled=llm_enabled, issue_date=issue_date
        )

        reader_info = enrich_curated_for_reader(curated)
        if reader_info:
            store.update_article_enrichment(reader_info)
            for a in curated:
                info = reader_info.get(a["id"])
                if not info:
                    continue
                if info.get("resolved_url"):
                    a["resolved_url"] = info["resolved_url"]
                    a["direct_url"] = info["resolved_url"]
                if info.get("body_text") and len(info["body_text"]) >= len(a.get("body_text") or ""):
                    a["body_text"] = info["body_text"]
                    a["summary_basis"] = info.get("summary_basis", a.get("summary_basis", "snippet"))
                if info.get("image_url") and (not a.get("image_url") or info.get("overwrite_image")):
                    a["image_url"] = info["image_url"]

        local_imgs = localize_curated_images(curated, OUTPUT_DIR / "images")
        for a in curated:
            loc = local_imgs.get(a["id"], "")
            a["local_image"] = loc
            if not loc:
                # 无法下载有效图片时清空，前端自然展示纯文字报刊卡片而非裂图/黑框
                a["image_url"] = ""
        with_img = sum(1 for a in curated if a.get("local_image"))
        print(f"[4/6] 配图本地缓存与直链补全: {with_img}/{len(curated)} 张卡片已缓存高清配图到 output/images/")

        if llm_enabled:
            detail_map = generate_reader_details(curated, llm_cfg=llm_cfg)
            if detail_map:
                store.save_detail_points(detail_map)
                for a in curated:
                    if a["id"] in detail_map:
                        a["detail_points"] = detail_map[a["id"]]
                print(f"      -> 已为 {len(detail_map)} 篇入选报道生成免翻墙站内中文精读要点")

            body_zh_map = translate_curated_bodies(curated, llm_cfg=llm_cfg)
            if body_zh_map:
                store.save_body_translations(body_zh_map)
                for a in curated:
                    if a["id"] in body_zh_map:
                        a["body_zh"] = body_zh_map[a["id"]]
                print(f"      -> 已完成 {len(body_zh_map)} 篇入选报道的正文逐段中文全文翻译")

        if not store.fx_recently_fetched(minutes=10):
            snap = fetch_vcb_fx()
            if snap:
                store.save_fx_snapshot(datetime.now(TZ_CN).strftime("%Y-%m-%d"), snap)
        fx = store.get_fx_display()
        print(f"[5/6] 汇率指标: {'Vietcombank ' + fx.get('as_of', '') if fx else '暂不可用'}")

        all_events = store.get_all_relevant_events(limit=2000)
        paths = write_outputs(
            OUTPUT_DIR,
            curated,
            all_events,
            source_report,
            llm_enabled=llm_enabled,
            llm_model=llm_model,
            fx=fx,
            fx_series=store.get_fx_series(),
        )
        dist = " / ".join(
            f"{CATEGORIES[c]['label']} {sum(1 for a in curated if a['category'] == c)}" for c in CATEGORY_ORDER
        )
        high_shocks = sum(1 for a in curated if a.get("shock_level") == "high")
        print(f"[6/6] 渲染完成: 本期精选 {len(curated)} 条（高冲击候选 {high_shocks} 条 | {dist}）")
        print(f"      -> 图文看板 : {paths['html']}")
        print(f"      -> 实证底表 : {paths['csv']}（累计 {len(all_events)} 条）")
        print(f"      -> 汇率序列 : {paths['fx']}")
        print(f"      -> 往期存档 : {paths['archive']}")
        if paths.get("pdf"):
            print(f"      -> 单页PDF  : {paths['pdf']}")
        else:
            print(f"      -> 打印版   : {paths['print_html']}（未检测到 Chrome/Chromium，暂未导出 PDF）")

        shown_ids = [mid for a in curated for mid in (a.get("merged_ids") or [a["id"]])]
        store.mark_shown(shown_ids, issue_date)
        status = evaluate_health(
            raw_count=len(raw_items),
            source_report=source_report,
            curated=curated,
            llm_enabled=llm_enabled,
            pending_count=len(pending),
            ai_done=ai_done,
            fx_ok=bool(fx),
        )
        (OUTPUT_DIR / "status.json").write_text(json.dumps(status, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"      -> 运行状态 : {status['level_label']}（{status['message']}）")

        if notify:
            for line in send_notifications(curated, fx, status=status):
                print(f"      [推送] {line}")

        return {
            "health": status["level"],
            "health_message": status["message"],
            "count": len(curated),
            "high_shocks": high_shocks,
            "archive_count": len(all_events),
            "with_image": with_img,
            "mode": target_mode,
        }


def _make_handler(limit: int, include_vi: bool):
    class BriefingHandler(SimpleHTTPRequestHandler):
        def do_POST(self) -> None:
            if self.path == "/api/refresh":
                try:
                    stats = run_pipeline(limit=limit, include_vi=include_vi)
                    body = json.dumps({"ok": True, **stats}, ensure_ascii=False).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                except Exception as e:
                    body = json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False).encode("utf-8")
                    self.send_response(500)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                return
            self.send_error(404)

        def log_message(self, format: str, *args: Any) -> None:
            if args and "/api/" in str(args[0]):
                super().log_message(format, *args)

    return partial(BriefingHandler, directory=str(OUTPUT_DIR))


def main() -> None:
    parser = argparse.ArgumentParser(description=COUNTRY_CONFIG["title"])
    parser.add_argument("--limit", type=int, default=int(DISPLAY.get("cards_per_issue", 24)), help="网页看板每期精选展示条数（默认读取 config/settings.json）")
    parser.add_argument("--include-vi", action="store_true", help="无 API Key 时也纳入越文原始信源")
    parser.add_argument("--serve", action="store_true", help="启动本地网页服务，支持页面内一键刷新")
    parser.add_argument("--host", default="127.0.0.1", help="监听地址（团队局域网共享填 0.0.0.0）")
    parser.add_argument("--port", type=int, default=8765, help="监听端口（默认 8765）")
    parser.add_argument("--auto-refresh", type=int, default=0, help="后台自动刷新间隔秒数（如 3600）")
    parser.add_argument("--open", dest="open_browser", action="store_true", help="完成后自动用默认浏览器打开")
    parser.add_argument("--notify", action="store_true", help="完成后按已配置渠道推送（飞书/企业微信/Telegram/邮件）")
    parser.add_argument("--strict", action="store_true", help="严重异常时以非零状态退出（云端据此跳过发布并发出失败通知）")
    args = parser.parse_args()

    result = run_pipeline(limit=args.limit, include_vi=args.include_vi, notify=args.notify)
    if args.strict and result.get("health") == "failed":
        print(f"[严重异常] {result.get('health_message')}，本次不发布新网页（保留上一期）。")
        sys.exit(2)

    if args.serve:
        if args.auto_refresh > 0:
            def _bg_loop() -> None:
                while True:
                    time.sleep(args.auto_refresh)
                    try:
                        print(f"\n[AUTO] 触发定时刷新（间隔 {args.auto_refresh}s）...")
                        run_pipeline(limit=args.limit, include_vi=args.include_vi)
                    except Exception as e:
                        print(f"[AUTO] 定时刷新失败: {e}")

            t = threading.Thread(target=_bg_loop, daemon=True)
            t.start()

        server = ThreadingHTTPServer((args.host, args.port), _make_handler(args.limit, args.include_vi))
        url = f"http://{args.host}:{args.port}"
        print(f"\n本地服务已启动: {url}  （按 Ctrl+C 停止）")
        if args.open_browser:
            threading.Timer(0.6, lambda: webbrowser.open(url)).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("\n服务已停止。")
    elif args.open_browser:
        webbrowser.open((OUTPUT_DIR / "index.html").as_uri())


if __name__ == "__main__":
    main()
