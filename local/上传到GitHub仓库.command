#!/bin/zsh
# 【乙方本机工具，可选】把本项目上传到一个已在 GitHub 网页上创建好的空仓库（只用 git，不需要额外下载任何工具）
# 首次上传时 git 会要求输入：用户名 = GitHub 用户名；密码 = Personal Access Token（不是登录密码）

cd "$(dirname "$0")/.." || exit 1
echo "请先在 GitHub 网页上新建一个空仓库（不要勾选 README），然后粘贴它的地址，"
read -r "REPO?例如 https://github.com/your-org/vietnam-brief.git ："
[ -z "$REPO" ] && { echo "未输入地址，已退出"; read -r "?按回车关闭"; exit 1; }

[ -d .git ] || git init -b main >/dev/null
git config user.name  >/dev/null 2>&1 || git config user.name  "vietnam-brief"
git config user.email >/dev/null 2>&1 || git config user.email "vietnam-brief@users.noreply.github.com"
git add -A
git commit -m "vietnam-brief v$(cat VERSION)" >/dev/null 2>&1 || true
git branch -M main
git remote remove origin >/dev/null 2>&1
git remote add origin "$REPO"

if git push -u origin main; then
  echo ""
  echo "✅ 上传成功。接下来请按 docs/部署指南.md 第 3 步，在仓库 Settings → Pages 中把 Source 设为 GitHub Actions。"
else
  echo ""
  echo "❌ 上传失败：请确认仓库地址正确、Token 勾选了 Contents 与 Workflows 的读写权限，或网络能访问 github.com。"
fi
read -r "?按回车关闭"
