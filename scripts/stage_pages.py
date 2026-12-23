"""Prepare a separate Pages tree. Keep the full archive and source image cache in git."""
import os
from pathlib import Path
import re
import sys


def stage(root, dest):
    refs = set()
    for path in root.rglob("*"):
        if path.suffix.lower() in {".html", ".json", ".css", ".js", ".md", ".csv", ".xml", ".svg", ".txt"}:
            refs.update(re.findall(rb"(?i)[0-9a-f]{16}\.(?:webp|jpe?g|png|gif)", path.read_bytes()))
    size = skipped = 0
    dest.mkdir()
    for path in root.rglob("*"):
        if not path.is_file() or path.is_symlink():
            continue
        name = path.name.encode()
        if (path.parent.name == "images" and re.fullmatch(rb"[0-9a-f]{16}\.(?:webp|jpe?g|png|gif)", name)
                and name not in refs):
            skipped += path.stat().st_size
            continue
        target = dest / path.relative_to(root)
        target.parent.mkdir(parents=True, exist_ok=True)
        os.link(path, target)
        size += path.stat().st_size
    print(f"Pages {size:,} bytes, unreferenced image cache {skipped:,} bytes")
    if size > 930_000_000:
        print("::warning::Pages 上传内容超过 930 MB，需要检查归档体积")


if __name__ == "__main__":
    stage(Path("output"), Path(sys.argv[1]))
