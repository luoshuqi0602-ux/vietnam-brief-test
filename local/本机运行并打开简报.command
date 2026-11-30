#!/bin/zsh
# 【本机调试用，可选】在这台 Mac 上立即抓取最新新闻并打开网页（与云端部署无关）

cd "$(dirname "$0")/.." || exit 1
PORT=8765
URL="http://127.0.0.1:${PORT}"

if curl -sf "${URL}/" >/dev/null 2>&1; then
  curl -sf -X POST "${URL}/api/refresh" >/dev/null 2>&1
  open "${URL}"
  exit 0
fi

PY="$(command -v python3)"
"$PY" app/run.py --serve --port "${PORT}" --open
