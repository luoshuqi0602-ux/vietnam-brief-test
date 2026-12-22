#!/usr/bin/env bash
# Use a pinned Noto CJK font when the runner has no Chinese font installed.
set -euo pipefail
ready() { fc-list :lang=zh | grep . >/dev/null; }
if ready; then exit 0; fi
ref=f8d157532fbfaeda587e826d4cd5b21a49186f7c
digest=2c76254f6fc379fddfce0a7e84fb5385bb135d3e399294f6eeb6680d0365b74b
font=NotoSansCJKsc-Regular.otf
dir="$HOME/.local/share/fonts"
tmp=$(mktemp)
trap 'rm -f "$tmp"' EXIT
if curl -fsSL --retry 2 --connect-timeout 10 --max-time 60 \
    "https://raw.githubusercontent.com/notofonts/noto-cjk/$ref/Sans/OTF/SimplifiedChinese/$font" -o "$tmp" &&
    echo "$digest  $tmp" | sha256sum --check; then
    mkdir -p "$dir"
    install -m 644 "$tmp" "$dir/$font"
    fc-cache -f "$dir"
fi
if ! ready; then
    sudo timeout 75 apt-get -o Acquire::Retries=1 update -qq || true
    sudo timeout 180 apt-get -o Acquire::Retries=1 install -y --no-install-recommends fonts-noto-cjk
fi
ready
