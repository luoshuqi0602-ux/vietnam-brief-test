#!/usr/bin/env python3
"""东盟 11 国金融实证政经简报 — 单国/全东盟一键抓取、七类国别动态、左侧国家导航网页、单页 PDF 与面板 CSV。"""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
import webbrowser
from datetime import datetime, timedelta, timezone
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, urlparse

APP_DIR = Path(__file__).resolve().parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from config import (
    ASEAN_COUNTRY_CODES,
    ASEAN_COUNTRY_MAP,
    CATEGORIES,
    CATEGORY_ORDER,
    COUNTRY_CONFIG,
    DISPLAY,
    activate_country,
    get_country_paths,
)
from fetcher import (
    enrich_candidates_for_ai,
    enrich_curated_for_reader,
    fetch_country_news,
    localize_curated_images,
)
from indicators import fetch_country_fx
from notifier import send_notifications
from renderer import write_outputs
from storage import NewsStore
from edition_review import check_place
from press_policy import reuse_edits
from google_news import reviewed
from summarizer import (
    generate_reader_details,
    get_llm_config,
    load_dotenv,
    refine_summary,
    summarize_articles,
    translate_curated_bodies,
)

BASE_DIR = APP_DIR.parent
DATA_DIR = BASE_DIR / "data"
OUTPUT_DIR = BASE_DIR / "output"
DB_PATH = DATA_DIR / "news.db"
TZ_CN = timezone(timedelta(hours=8))

_PIPELINE_LOCK = threading.Lock()


def _resolve_country_site_url(base_site_url: str, country_code: str) -> str:
    url = (base_site_url or "").strip()
    if not url:
        return ""
    if not url.endswith("/"):
        url += "/"
    subdir = ASEAN_COUNTRY_MAP[country_code]["output_subdir"]
    return f"{url}{subdir}/" if subdir else url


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

    today_count = sum(s.get("today_count", 0) for s in source_report)
    backups = [s for s in source_report if s.get("used_fallback") and not s.get("error")]
    if not curated:
        problems.append("未抓到通过初筛的当日稿件" if not today_count else "当日候选经相关性筛选和去重后未入选")
    if raw_count == 0 or ok_ratio < 0.4:
        level = "failed"
    elif problems:
        level = "degraded"
    else:
        level = "ok"
    labels = {"ok": "✅ 运行正常", "degraded": "⚠️ 部分异常", "failed": "❌ 严重异常"}
    return {
        "country": COUNTRY_CONFIG.get("code", "vn"),
        "country_zh": COUNTRY_CONFIG.get("name_zh", "越南"),
        "level": level,
        "level_label": labels[level],
        "message": "；".join(problems) if problems else (f"{len(backups)} 路由备用源补充" if backups else "全部信源与功能正常"),
        "sources_recovered": backups,
        "today_candidates_before_dedup": today_count,
        "checked_at": datetime.now(TZ_CN).isoformat(timespec="seconds"),
        "sources_total": total,
        "sources_failed": [{"name": s["name"], "error": s["error"]} for s in failed],
        "sources_empty": [s["name"] for s in empty],
        "curated_count": len(curated),
        "ai_enabled": llm_enabled,
        "ai_processed_this_run": ai_done,
        "fx_ok": fx_ok,
    }


def run_pipeline(
    *,
    country: str = "vn",
    limit: Optional[int] = None,
    include_vi: bool = False,
    notify: bool = False,
    skip_pdf: bool = False,
) -> Dict[str, Any]:
    with _PIPELINE_LOCK:
        code = (country or "vn").strip().lower()
        activate_country(code)
        cpaths = get_country_paths(code, BASE_DIR)
        db_path = cpaths["db"]
        out_dir = cpaths["output"]
        eff_limit = int(limit if limit is not None else DISPLAY.get("cards_per_issue", 24))
        c_flag = COUNTRY_CONFIG.get("flag", "")
        c_zh = COUNTRY_CONFIG.get("name_zh", code.upper())
        prefix = f"[{c_flag} {c_zh} ({code})]"

        load_dotenv(BASE_DIR / ".env")
        llm_cfg = get_llm_config()
        llm_enabled = llm_cfg is not None
        llm_model = llm_cfg["model"] if llm_cfg else ""

        print(
            f"{prefix} [1/6] 模式检测: {'AI 中文提炼模式 (' + llm_cfg['provider'] + ' · ' + llm_model + ')' if llm_enabled else '零密钥直出模式（配置 GEMINI_API_KEY / SILICONFLOW_API_KEY / LLM_API_KEY 后开启全中文 AI 提炼）'}"
        )

        raw_items, source_report = fetch_country_news(llm_enabled=llm_enabled, include_vi=include_vi)
        ok_cnt = sum(1 for s in source_report if not s.get("error"))
        print(f"{prefix} [2/6] 新闻抓取完成: {ok_cnt}/{len(source_report)} 个信源正常，过滤去重后 {len(raw_items)} 条有效事件")
        for s in source_report:
            if s.get("used_fallback"):
                print(f"      {s['name']} 主路异常 {s['primary_error']}，备用 {s['actual_source']} 返回 {s['count']} 条")
            if s.get("error"):
                print(f"      ! {s['name']} 暂不可用: {s['error'][:90]}")

        store = NewsStore(db_path)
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
                print(f"{prefix} [3/6] 已提取 {fulltext_cnt} 篇可访问原文正文，正在对 {len(pending)} 条事件做 AI 中文提炼与数字核对（新增入库 {inserted} 条）...")
            else:
                print(f"{prefix} [3/6] 正在对 {len(pending)} 条事件做 5 维实证标注与摘要（新增入库 {inserted} 条）...")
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
            print(f"{prefix} [3/6] 候选事件均已缓存处理完毕（新增入库 {inserted} 条）")

        issue_date = datetime.now(TZ_CN).strftime("%Y-%m-%d")
        curated = store.get_curated_articles(
            limit=eff_limit, include_vi_without_llm=include_vi, llm_enabled=llm_enabled, issue_date=issue_date
        )

        reader_info = enrich_curated_for_reader(curated)
        edits = reviewed(curated, issue_date)
        reader_info.update({k: v for k, v in edits.items() if v.get("exclude")})
        excluded = {aid: row.get("publisher_time") or row.get("reason")
                    for aid, row in reader_info.items() if row.get("exclude")}
        if reader_info:
            curated = [a for a in curated if a["id"] not in excluded]
            store.update_article_enrichment({k:v for k,v in reader_info.items() if k not in excluded})
            for a in curated:
                info = reader_info.get(a["id"])
                if not info:
                    continue
                for field in ("publisher_time", "evidence_url"):
                    if info.get(field):
                        a[field] = info[field]
                if info.get("resolved_url"):
                    a["resolved_url"] = info["resolved_url"]
                    a["direct_url"] = info["resolved_url"]
                if info.get("body_text") and len(info["body_text"]) >= len(a.get("body_text") or ""):
                    a["body_text"] = info["body_text"]
                    a["summary_basis"] = info.get("summary_basis", a.get("summary_basis", "snippet"))
                if info.get("image_url") and (not a.get("image_url") or info.get("overwrite_image")):
                    a["image_url"] = info["image_url"]

        local_imgs = localize_curated_images(curated, out_dir / "images")
        for a in curated:
            loc = local_imgs.get(a["id"], "")
            a["local_image"] = loc
            if not loc:
                a["image_url"] = ""
        with_img = sum(1 for a in curated if a.get("local_image"))
        print(f"{prefix} [4/6] 配图本地缓存与直链补全: {with_img}/{len(curated)} 张卡片已缓存高清配图到 {out_dir.relative_to(BASE_DIR)}/images/")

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

        for article in curated:
            article["summary"] = refine_summary(article)

        reuse_edits(curated, issue_date)
        for article in curated:
            if article["id"] in edits:
                article.update(edits[article["id"]])
            check_place(article)

        if not store.fx_recently_fetched(minutes=10):
            snap = fetch_country_fx(COUNTRY_CONFIG)
            if snap:
                store.save_fx_snapshot(datetime.now(TZ_CN).strftime("%Y-%m-%d"), snap)
        fx = store.get_fx_display()
        fx_label = f"{fx.get('source', '')} {fx.get('as_of', '')}".strip() if fx else "暂不可用"
        print(f"{prefix} [5/6] 汇率指标 ({COUNTRY_CONFIG.get('currency')}): {fx_label}")

        if datetime.now(TZ_CN).date().isoformat() != issue_date:
            raise RuntimeError("采集跨越北京时间午夜，须重新生成本期简报")
        all_events = store.get_all_relevant_events(limit=-1)
        country_site_url = _resolve_country_site_url(os.environ.get("SITE_URL", ""), code)
        paths = write_outputs(
            out_dir,
            curated,
            all_events,
            source_report,
            llm_enabled=llm_enabled,
            llm_model=llm_model,
            fx=fx,
            fx_series=store.get_fx_series(),
            site_url=country_site_url,
            skip_pdf=skip_pdf,
        )
        dist = " / ".join(
            f"{CATEGORIES[c]['label']} {sum(1 for a in curated if a['category'] == c)}" for c in CATEGORY_ORDER
        )
        high_shocks = sum(1 for a in curated if a.get("shock_level") == "high")
        print(f"{prefix} [6/6] 渲染完成: 本期精选 {len(curated)} 条（高冲击候选 {high_shocks} 条 | {dist}）")
        print(f"      -> 图文看板 : {paths['html']}")
        print(f"      -> 实证底表 : {paths['csv']}（累计 {len(all_events)} 条）")
        print(f"      -> 汇率序列 : {paths['fx']}")
        print(f"      -> 往期存档 : {paths['archive']}")
        if paths.get("pdf"):
            print(f"      -> 单页PDF  : {paths['pdf']}")
        else:
            print(f"      -> 打印版   : {paths['print_html']}（未导出 PDF）")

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
        status["excluded_publisher_dates"] = excluded
        status["selection_changes"] = store.selection_changes
        (out_dir / "status.json").write_text(json.dumps(status, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"      -> 运行状态 : {status['level_label']}（{status['message']}）")

        if notify:
            for line in send_notifications(curated, fx, status=status):
                print(f"      [推送] {line}")

        return {
            "country": code,
            "country_zh": c_zh,
            "health": status["level"],
            "health_message": status["message"],
            "count": len(curated),
            "high_shocks": high_shocks,
            "archive_count": len(all_events),
            "with_image": with_img,
            "mode": target_mode,
        }


def _parse_country_arg(raw: str) -> List[str]:
    val = (raw or "vn").strip().lower()
    if val == "all":
        return list(ASEAN_COUNTRY_CODES)
    codes = [c.strip() for c in val.split(",") if c.strip()]
    invalid = [c for c in codes if c not in ASEAN_COUNTRY_MAP]
    if invalid:
        raise SystemExit(f"[参数错误] 未知东盟国家代码: {', '.join(invalid)}（可选：all 或 {', '.join(ASEAN_COUNTRY_CODES)}）")
    return codes


def _make_handler(default_country: str, limit: Optional[int], include_vi: bool):
    class BriefingHandler(SimpleHTTPRequestHandler):
        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            if parsed.path == "/api/refresh":
                qs = parse_qs(parsed.query)
                target = (qs.get("country", [default_country])[0] or default_country).strip().lower()
                try:
                    if target == "all":
                        stats = [run_pipeline(country=c, limit=limit, include_vi=include_vi) for c in ASEAN_COUNTRY_CODES]
                        from assemble import assemble_asean
                        assemble_asean(BASE_DIR)
                        payload: Any = {"ok": True, "countries": stats}
                    else:
                        if target not in ASEAN_COUNTRY_MAP:
                            target = default_country
                        stat = run_pipeline(country=target, limit=limit, include_vi=include_vi)
                        from assemble import assemble_asean
                        assemble_asean(BASE_DIR)
                        payload = {"ok": True, **stat}
                    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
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
    parser = argparse.ArgumentParser(description="东盟 11 国金融实证政经简报（支持单国/全东盟运行）")
    parser.add_argument(
        "--country",
        default=os.environ.get("BRIEF_COUNTRY", "vn"),
        help=f"国家代码（默认 vn；可填逗号分隔如 vn,id,sg 或 all 运行全部 11 国：{','.join(ASEAN_COUNTRY_CODES)}）",
    )
    parser.add_argument("--limit", type=int, default=None, help="网页看板每期精选展示条数（默认读取各国配置，全员 24 条）")
    parser.add_argument("--include-vi", "--include-local", dest="include_vi", action="store_true", help="无 API Key 时也纳入本土小语种原始信源")
    parser.add_argument("--skip-pdf", action="store_true", help="跳过 Chrome Headless 单页 PDF 导出（仅生成 HTML 打印版）")
    parser.add_argument("--assemble", action="store_true", help="运行结束后汇总生成东盟 11 国总览页、联合 PDF 与跨国面板 CSV")
    parser.add_argument("--serve", action="store_true", help="启动本地网页服务，支持页面内一键刷新与左侧 11 国切换")
    parser.add_argument("--host", default="127.0.0.1", help="监听地址（团队局域网共享填 0.0.0.0）")
    parser.add_argument("--port", type=int, default=8765, help="监听端口（默认 8765）")
    parser.add_argument("--auto-refresh", type=int, default=0, help="后台自动刷新间隔秒数（如 3600）")
    parser.add_argument("--open", dest="open_browser", action="store_true", help="完成后自动用默认浏览器打开")
    parser.add_argument("--notify", action="store_true", help="完成后按已配置渠道推送（飞书/企业微信/Telegram/邮件）")
    parser.add_argument("--strict", action="store_true", help="严重异常时以非零状态退出（云端据此跳过发布并发出失败通知）")
    args = parser.parse_args()

    codes = _parse_country_arg(args.country)
    results: List[Dict[str, Any]] = []
    for code in codes:
        try:
            res = run_pipeline(
                country=code,
                limit=args.limit,
                include_vi=args.include_vi,
                notify=args.notify,
                skip_pdf=args.skip_pdf,
            )
            results.append(res)
        except Exception as e:
            print(f"[ERROR] 国家 {code} 运行异常: {e}")
            results.append({"country": code, "health": "failed", "health_message": str(e)})
            if len(codes) == 1 and args.strict:
                sys.exit(2)

    if args.assemble or len(codes) > 1 or (not os.getenv("BRIEF_BATCH") and (OUTPUT_DIR / "asean").exists()):
        try:
            from assemble import assemble_asean
            assemble_asean(BASE_DIR, skip_pdf=args.skip_pdf)
        except Exception as e:
            print(f"[WARN] 东盟总览汇总失败（不影响单国简报）: {e}")

    if args.strict and len(codes) == 1 and results and results[0].get("health") == "failed":
        print(f"[严重异常] {results[0].get('health_message')}，本次不发布新网页（保留上一期）。")
        sys.exit(2)

    default_code = codes[0] if len(codes) == 1 else "vn"
    if args.serve:
        if args.auto_refresh > 0:
            def _bg_loop() -> None:
                while True:
                    time.sleep(args.auto_refresh)
                    for c in codes:
                        try:
                            print(f"\n[AUTO] 触发定时刷新 {c}（间隔 {args.auto_refresh}s）...")
                            run_pipeline(country=c, limit=args.limit, include_vi=args.include_vi, skip_pdf=args.skip_pdf)
                        except Exception as e:
                            print(f"[AUTO] {c} 定时刷新失败: {e}")
                    try:
                        from assemble import assemble_asean
                        assemble_asean(BASE_DIR, skip_pdf=args.skip_pdf)
                    except Exception as e:
                        print(f"[AUTO] 东盟总览刷新失败: {e}")

            t = threading.Thread(target=_bg_loop, daemon=True)
            t.start()

        server = ThreadingHTTPServer((args.host, args.port), _make_handler(default_code, args.limit, args.include_vi))
        subdir = ASEAN_COUNTRY_MAP[default_code]["output_subdir"] if len(codes) == 1 else "asean"
        url = f"http://{args.host}:{args.port}/{subdir + '/' if subdir else ''}"
        print(f"\n本地服务已启动: {url}  （按 Ctrl+C 停止）")
        if args.open_browser:
            threading.Timer(0.6, lambda: webbrowser.open(url)).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("\n服务已停止。")
    elif args.open_browser:
        open_target = (OUTPUT_DIR / "asean" / "index.html") if len(codes) > 1 else (get_country_paths(default_code, BASE_DIR)["output"] / "index.html")
        webbrowser.open(open_target.as_uri())


if __name__ == "__main__":
    main()
