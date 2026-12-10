"""打包插件为可发布 zip（排除开发文件与离线资源包）。

python scripts/package.py
"""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
LIMIT = 16 * 1024 * 1024

EXCLUDE_DIRS = {
    "dist",
    "scripts",
    "docs",
    "_preview",
    "__pycache__",
    ".git",
    ".pytest_cache",
    ".runtime",
    ".ruff_cache",
}
EXCLUDE_FILES = {"SPEC.md", "package-lock.json"}


def iter_files():
    for p in ROOT.rglob("*"):
        if not p.is_file():
            continue
        rel = p.relative_to(ROOT)
        if any(part in EXCLUDE_DIRS for part in rel.parts):
            continue
        if p.name in EXCLUDE_FILES or p.name.endswith((".pyc", ".log")):
            continue
        if p.name == ".write_test":
            continue
        yield p, rel


def main() -> None:
    DIST.mkdir(exist_ok=True)
    version = "1.0.0"
    meta = (ROOT / "metadata.yaml").read_text(encoding="utf-8")
    for line in meta.splitlines():
        if line.startswith("version:"):
            version = line.split(":", 1)[1].strip().strip('"')
            break

    out = DIST / f"astrbot_plugin_promilia_wiki-{version}.zip"
    files = list(iter_files())
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for p, rel in files:
            z.write(p, rel.as_posix())

    size = out.stat().st_size
    top = sorted(
        ((p.stat().st_size, rel.as_posix()) for p, rel in files),
        reverse=True,
    )[:10]
    print(f"打包完成：{out}")
    print(f"文件数：{len(files)}　体积：{size / 1024 / 1024:.2f} MiB（上限 16 MiB）")
    for s, name in top:
        print(f"  {s / 1024 / 1024:6.2f} MiB  {name}")
    if size > LIMIT:
        print("!! 超过 16MB，请把大文件移到离线资源包")
    json.dump(
        {"file": out.name, "bytes": size, "files": len(files)},
        (DIST / "package-info.json").open("w", encoding="utf-8"),
        ensure_ascii=False,
        indent=2,
    )


if __name__ == "__main__":
    main()
