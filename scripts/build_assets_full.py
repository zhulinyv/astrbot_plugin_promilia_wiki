"""构建「全离线」图片包：把卡片会用到的所有图片下载到本地。

与 build_data.py 的区别：那个只打列表缩略图；这个会把详情页里的
技能图标、推荐奇波/灵子/装备图标、立绘等一并抓下来，并按 URL 路径原样存放，
运行时 AssetResolver 直接按路径命中，不需要额外映射表。

    python scripts/build_assets_full.py --dry-run     # 只统计
    python scripts/build_assets_full.py               # 下载并打包
"""

from __future__ import annotations

import argparse
import gzip
import json
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
PACK = DIST / "assets-pack"
BASE = "https://promilia.wiki"
UA = "Mozilla/5.0 (compatible; astrbot-promilia-wiki/1.0)"

# 需要抓详情的模块（其余模块详情图基本等于列表图，跳过）
DETAIL_MODULES = ("hero", "pet", "equipment", "soulessence", "food", "vehicle", "enemy")


def gj(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=40) as r:
        raw = r.read()
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    return json.loads(raw.decode("utf-8"))


def walk_images(node, out: set[str]) -> None:
    if isinstance(node, dict):
        url = node.get("url")
        if isinstance(url, str) and url.startswith(("/media/", "/api/media/")):
            out.add(url)
        for v in node.values():
            walk_images(v, out)
    elif isinstance(node, list):
        for v in node:
            walk_images(v, out)


def collect() -> set[str]:
    urls: set[str] = set()
    idx = json.loads((ROOT / "data" / "index.json").read_text(encoding="utf-8"))
    for e in idx["entries"]:
        u = e[6]
        if isinstance(u, str) and u.startswith(("/media/", "/api/media/")):
            urls.add(u)
    print(f"索引图片：{len(urls)}")

    for mod in DETAIL_MODULES:
        cat = gj(f"{BASE}/content/v2/catalogs/{mod}.json.gz")
        items = cat.get("items", [])
        before = len(urls)
        for i, it in enumerate(items, 1):
            try:
                d = gj(f"{BASE}/content/v2/details/{mod}/{it['id']}.json.gz")
                walk_images(d, urls)
            except Exception:
                pass
            if i % 50 == 0:
                print(f"  {mod}: {i}/{len(items)}，累计 {len(urls)} 张")
        print(f"{mod} 详情补充 {len(urls) - before} 张，累计 {len(urls)}")
    return urls


def local_path(url: str) -> Path:
    """统一按 .webp 存放（下载时压缩），解析时优先原后缀再退化到 .webp。"""
    p = PACK / url.lstrip("/")
    if p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg"):
        wp = p.with_suffix(".webp")
        return wp if wp.exists() or not p.exists() else p
    return p


def pack_path(url: str) -> Path:
    p = PACK / url.lstrip("/")
    return p.with_suffix(".webp") if p.suffix else p


MAX_SIDE = 512


def shrink(data: bytes) -> tuple[bytes, str]:
    """大图压到 512px webp；无法解码就原样返回。"""
    try:
        import io

        from PIL import Image

        im = Image.open(io.BytesIO(data))
        if im.width <= MAX_SIDE and im.height <= MAX_SIDE and len(data) < 120_000:
            return data, "orig"
        im = im.convert("RGBA" if im.mode in ("RGBA", "LA", "P") else "RGB")
        im.thumbnail((MAX_SIDE, MAX_SIDE), Image.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, format="WEBP", quality=82, method=4)
        out = buf.getvalue()
        return (out, "webp") if len(out) < len(data) else (data, "orig")
    except Exception:
        return data, "orig"


shrink_enabled = True


def download_one(url: str) -> tuple[str, int, float]:
    p = pack_path(url) if shrink_enabled else (PACK / url.lstrip("/"))
    if p.exists() and p.stat().st_size > 0:
        return url, p.stat().st_size, 0.0
    p.parent.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    for attempt in range(3):
        try:
            req = urllib.request.Request(BASE + url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=60) as r:
                data = r.read()
            if shrink_enabled:
                data, kind = shrink(data)
                target = (
                    p if kind == "webp" else p.with_suffix(Path(url).suffix or ".bin")
                )
            else:
                target = PACK / url.lstrip("/")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            return url, len(data), time.time() - t0
        except Exception:
            if attempt == 2:
                return url, 0, time.time() - t0
            time.sleep(0.5 * (attempt + 1))
    return url, 0, time.time() - t0


URL_CACHE = DIST / "assets-urls.json"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--refresh", action="store_true", help="重新扫描详情页收集图片")
    ap.add_argument("--workers", type=int, default=32)
    ap.add_argument(
        "--raw", action="store_true", help="原图直存，不压缩（更快，体积大）"
    )
    args = ap.parse_args()
    global shrink_enabled
    shrink_enabled = not args.raw

    if URL_CACHE.exists() and not args.refresh:
        urls = json.loads(URL_CACHE.read_text(encoding="utf-8"))
        print(f"复用已收集清单：{len(urls)} 张")
    else:
        urls = sorted(collect())
        URL_CACHE.parent.mkdir(parents=True, exist_ok=True)
        URL_CACHE.write_text(json.dumps(urls, ensure_ascii=False), encoding="utf-8")
        print(f"去重后共 {len(urls)} 张图片")

    # 已经下过的先算进体积
    def _p(u):
        return pack_path(u) if shrink_enabled else (PACK / u.lstrip("/"))

    known = sum(_p(u).stat().st_size for u in urls if _p(u).exists())
    print(f"本地已有 {known / 1024 / 1024:.1f} MB")
    if args.dry_run:
        return

    PACK.mkdir(parents=True, exist_ok=True)
    total = 0
    failed: list[str] = []
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        for i, (url, size, _cost) in enumerate(ex.map(download_one, urls), 1):
            if size:
                total += size
            else:
                failed.append(url)
            if i % 100 == 0:
                print(
                    f"  {i}/{len(urls)}  {total / 1024 / 1024:.1f} MB  {time.time() - t0:.0f}s"
                )

    files = [p for p in PACK.rglob("*") if p.is_file()]
    size = sum(p.stat().st_size for p in files)
    manifest = {
        "schema": "apwiki/assets-full/1",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "count": len(files),
        "bytes": size,
        "failed": failed,
    }
    (DIST / "assets-packed-manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        f"完成：{len(files)} 个文件 / {size / 1024 / 1024:.1f} MB，失败 {len(failed)}"
    )

    zpath = DIST / "assets-pack.zip"
    import zipfile

    with zipfile.ZipFile(
        zpath, "w", zipfile.ZIP_STORED if args.raw else zipfile.ZIP_DEFLATED
    ) as z:
        for p in files:
            z.write(p, p.relative_to(PACK).as_posix())
    print(f"打包：{zpath} {zpath.stat().st_size / 1024 / 1024:.1f} MB")


if __name__ == "__main__":
    main()
