#!/usr/bin/env python3
"""生成交付压缩包：dist/vietnam-brief-v<版本>.zip

- 只包含源代码、配置、工作流、文档与测试；
- 不包含本地私密配置（.env）、本地数据库与生成结果（甲方部署后会自动重新生成）；
- 压缩包内文件名统一为 UTF-8，Windows / macOS / Linux 解压均不乱码。

用法：python3 scripts/package_release.py
"""

import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VERSION = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
DIST = ROOT / "dist"

INCLUDE = [
    ".github/workflows",
    "app",
    "config",
    "docs",
    "tests",
    "eval",
    "scripts",
    "local",
    ".env.example",
    ".gitignore",
    "README.md",
    "CHANGELOG.md",
    "VERSION",
]
EXCLUDE_PARTS = {"__pycache__", ".DS_Store", "dist"}
EMPTY_DIRS = ["data", "output"]


def iter_files():
    for item in INCLUDE:
        p = ROOT / item
        if p.is_file():
            yield p
        elif p.is_dir():
            for f in sorted(p.rglob("*")):
                if f.is_file() and not (set(f.relative_to(ROOT).parts) & EXCLUDE_PARTS) and f.suffix != ".pyc":
                    yield f


def main() -> None:
    DIST.mkdir(exist_ok=True)
    top = f"vietnam-brief-v{VERSION}"
    out = DIST / f"{top}.zip"
    count = 0
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for f in iter_files():
            arc = f"{top}/{f.relative_to(ROOT).as_posix()}"
            info = zipfile.ZipInfo.from_file(f, arc)
            info.flag_bits |= 0x800  # UTF-8 文件名
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, f.read_bytes())
            count += 1
        for d in EMPTY_DIRS:
            zf.writestr(f"{top}/{d}/.gitkeep", "")
    print(f"已生成交付包：{out}（{count} 个文件）")


if __name__ == "__main__":
    main()
