#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""构建「蓝色星原：旅谣」Wiki 插件内置数据与图片资源。

用法::

    python scripts/build_data.py            # 增量构建（已存在的文件跳过）
    python scripts/build_data.py --force    # 全量重建
    python scripts/build_data.py --force --skip-full   # 只重建索引/商店/小图

产出：
    data/catalogs/{module}.json.gz   16 个模块原始目录（gzip 原样字节）
    data/index.json                  紧凑总索引（apwiki/2）
    data/shops.json                  家园商店限购数据（apwiki/shops/1）
    assets/mini/hero/{id}.webp       角色头像
    assets/mini/icons/{key}.webp     首页入口图标
    assets/mini/logo.png             站点 Logo（256×256）
    dist/assets-full.zip             完整图片包
    dist/assets-manifest.json        图片包清单

依赖：httpx（必装）、Pillow（可选，用于 logo 缩放 / 超限时压缩头像）。
"""

from __future__ import annotations

import argparse
import concurrent.futures as futures
import gzip
import hashlib
import io
import json
import os
import re
import shutil
import tempfile
import threading
import time
import zipfile
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

BASE = "https://promilia.wiki"
USER_AGENT = "Mozilla/5.0 (compatible; astrbot-promilia-wiki/1.0)"
ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
CATALOG_DIR = DATA_DIR / "catalogs"
ASSET_DIR = ROOT / "assets" / "mini"
DIST_DIR = ROOT / "dist"

CONCURRENCY = 8
RETRIES = 3
RETRY_DELAY = 0.05
SUMMARY_LIMIT = 60
INDEX_MAX_BYTES = int(2.5 * 1024 * 1024)
MINI_MAX_BYTES = int(3 * 1024 * 1024)
FULL_MAX_BYTES = 80 * 1024 * 1024

INDEX_SCHEMA = "apwiki/2"
SHOPS_SCHEMA = "apwiki/shops/1"
ASSETS_SCHEMA = "apwiki/assets/1"

# (module, 中文名, 首页入口图标 key)
MODULES: list[tuple[str, str, str]] = [
    ("hero", "角色", "hero"),
    ("pet", "奇波", "pet"),
    ("equipment", "装备", "weapon"),
    ("soulessence", "灵子", "soulessence"),
    ("items", "物品", "items"),
    ("vehicle", "载具", "vehicle"),
    ("food", "料理", "food"),
    ("achievement", "成就", "achievement"),
    ("home", "家园", "home"),
    ("reading", "阅读物", "reading"),
    ("dungeon", "副本", "dungeon"),
    ("abyss", "日渡尘影", "abyss"),
    ("kiboduel", "奇波对决", "kiboduel"),
    ("guide", "教程", "guide"),
    ("task", "剧情与任务", "task"),
    ("enemy", "敌人", "enemy"),
]
MODULE_KEYS = [m for m, _, _ in MODULES]
ICON_KEYS = [k for _, _, k in MODULES]

FULL_PACK_MODULES = [
    "hero",
    "pet",
    "equipment",
    "soulessence",
    "items",
    "food",
    "vehicle",
    "enemy",
    "achievement",
]
FULL_PACK_FALLBACK = ["hero", "pet", "equipment", "soulessence", "food", "vehicle"]

CYCLE_MAP = {"每日": "daily", "每周": "weekly", "每月": "monthly"}

WARNINGS: list[str] = []
PRINT_LOCK = threading.Lock()


def log(msg: str) -> None:
    with PRINT_LOCK:
        print(msg, flush=True)


def warn(msg: str) -> None:
    WARNINGS.append(msg)
    log(f"[warn] {msg}")


def now_iso() -> str:
    return datetime.now(timezone(timedelta(hours=8))).replace(microsecond=0).isoformat()


def human(num: int) -> str:
    if num >= 1024 * 1024:
        return f"{num / 1024 / 1024:.2f}MB"
    if num >= 1024:
        return f"{num / 1024:.1f}KB"
    return f"{num}B"


def rel(path: Path) -> str:
    try:
        return str(path.relative_to(ROOT)).replace("\\", "/")
    except ValueError:
        return str(path)


# --------------------------------------------------------------------------- #
# 网络
# --------------------------------------------------------------------------- #
def make_client() -> httpx.Client:
    return httpx.Client(
        headers={"User-Agent": USER_AGENT},
        timeout=httpx.Timeout(60.0, connect=20.0),
        follow_redirects=True,
        limits=httpx.Limits(
            max_connections=CONCURRENCY + 4, max_keepalive_connections=CONCURRENCY
        ),
    )


def fetch(client: httpx.Client, url: str) -> bytes:
    """带 3 次重试 + 0.05s 间隔的下载，失败抛 RuntimeError。"""
    if url.startswith("/"):
        url = BASE + url
    last = "unknown"
    for _ in range(RETRIES):
        try:
            resp = client.get(url)
            if resp.status_code == 200 and resp.content:
                return resp.content
            last = f"HTTP {resp.status_code}"
        except Exception as exc:  # noqa: BLE001 - 网络异常统一重试
            last = f"{type(exc).__name__}: {exc}"
        time.sleep(RETRY_DELAY)
    raise RuntimeError(f"{url} -> {last}")


def write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def ensure_file(
    client: httpx.Client, path: Path, url: str, force: bool, label: str = ""
) -> tuple[Path, int, bool]:
    """确保 path 存在；已存在则跳过。返回 (路径, 字节数, 是否新下载)。"""
    if path.exists() and not force:
        return path, path.stat().st_size, False
    data = fetch(client, url)
    write_atomic(path, data)
    return path, len(data), True


# --------------------------------------------------------------------------- #
# 模块目录
# --------------------------------------------------------------------------- #
def load_catalogs(client: httpx.Client, force: bool) -> dict[str, dict]:
    def one(module: str) -> tuple[str, dict]:
        path = CATALOG_DIR / f"{module}.json.gz"
        if path.exists() and not force:
            raw = path.read_bytes()
        else:
            raw = fetch(client, f"/content/v2/catalogs/{module}.json.gz")
            write_atomic(path, raw)
        doc = json.loads(gzip.decompress(raw))
        return module, {"items": doc.get("items") or [], "gzip_bytes": len(raw)}

    catalogs: dict[str, dict] = {}
    with futures.ThreadPoolExecutor(max_workers=CONCURRENCY) as pool:
        for module, doc in pool.map(one, MODULE_KEYS):
            catalogs[module] = doc
    for module in MODULE_KEYS:
        doc = catalogs[module]
        size = (CATALOG_DIR / f"{module}.json.gz").stat().st_size
        doc["gzip_bytes"] = size
        log(f"  catalog {module:<12} {len(doc['items']):>5} 条  {human(size)}")
    return catalogs


def detect_wiki_version(client: httpx.Client) -> str:
    fallback = "1.0.0.30"
    try:
        html = fetch(client, "/").decode("utf-8", "replace")
    except Exception as exc:  # noqa: BLE001
        warn(f"获取首页失败，wiki_version 使用默认 {fallback}：{exc}")
        return fallback
    m = re.search(r'<meta[^>]+name="description"[^>]+content="([^"]+)"', html)
    text = m.group(1) if m else html
    hit = re.search(r"国服公测\s*([0-9]+(?:\.[0-9]+){2,3})", text)
    if hit:
        return hit.group(1)
    hit = re.search(r"公测\s*([0-9]+(?:\.[0-9]+){2,3})", text)
    if hit:
        return hit.group(1)
    warn(f"首页 meta 中未找到版本号，使用默认 {fallback}")
    return fallback


# --------------------------------------------------------------------------- #
# index.json
# --------------------------------------------------------------------------- #
def sorted_counter(counter: Counter) -> list[tuple[str, int]]:
    return sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))


def build_categories(items: list[dict], limit: int = 30) -> list[list]:
    counter = Counter((i.get("category") or "未分类") for i in items)
    ordered = sorted_counter(counter)
    if limit and len(ordered) > limit:
        head = [list(kv) for kv in ordered[:limit]]
        rest = sum(n for _, n in ordered[limit:])
        if rest:
            head.append(["其他", rest])
        return head
    return [list(kv) for kv in ordered]


def build_module_facets(items: list[dict], limit: int = 40) -> dict[str, list[str]]:
    dims: dict[str, Counter] = {}
    for item in items:
        for dim, values in (item.get("facets") or {}).items():
            if not isinstance(values, list):
                continue
            counter = dims.setdefault(dim, Counter())
            for value in values:
                if isinstance(value, str) and value:
                    counter[value] += 1
    out: dict[str, list[str]] = {}
    for dim, counter in dims.items():
        if not counter:
            continue
        out[dim] = [v for v, _ in sorted_counter(counter)][:limit]
    return out


def shorten_summary(text: str, limit: int) -> str:
    if not text:
        return ""
    text = " ".join(str(text).split())
    if len(text) <= limit:
        return text
    return text[: max(limit - 1, 1)].rstrip() + "…"


def make_entry(
    module: str, item: dict, summary_limit: int, facet_value_limit: int | None
) -> list:
    facets = item.get("facets") or {}
    if facet_value_limit:
        trimmed: dict[str, list[str]] = {}
        for dim, values in facets.items():
            if isinstance(values, list) and values:
                trimmed[dim] = [v for v in values if isinstance(v, str)][
                    :facet_value_limit
                ]
        facets = trimmed
    image_url = (item.get("image") or {}).get("url") or ""
    return [
        module,
        str(item.get("id", "")),
        item.get("title") or "",
        item.get("subtitle") or "",
        item.get("category") or "",
        [t for t in (item.get("tags") or []) if isinstance(t, str)],
        image_url,
        shorten_summary(item.get("summary") or "", summary_limit),
        facets,
    ]


def build_index_payload(
    catalogs: dict[str, dict],
    wiki_version: str,
    summary_limit: int = SUMMARY_LIMIT,
    facet_value_limit: int | None = None,
    entry_facets: bool = True,
    module_facet_limit: int = 40,
) -> dict:
    modules: dict[str, dict] = {}
    entries: list[list] = []
    for module, cn_name, _icon in MODULES:
        items = catalogs[module]["items"]
        modules[module] = {
            "name": cn_name,
            "icon": module,
            "count": len(items),
            "categories": build_categories(items),
            "facets": build_module_facets(items, module_facet_limit),
        }
        for item in items:
            entry = make_entry(module, item, summary_limit, facet_value_limit)
            if not entry_facets:
                entry[8] = {}
            entries.append(entry)
    return {
        "schema": INDEX_SCHEMA,
        "generated_at": now_iso(),
        "wiki_version": wiki_version,
        "modules": modules,
        "entries": entries,
    }


def dump_json(payload: dict) -> bytes:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode(
        "utf-8"
    )


def build_index(catalogs: dict[str, dict], wiki_version: str) -> tuple[bytes, int]:
    levels = [
        dict(
            summary_limit=60,
            facet_value_limit=None,
            entry_facets=True,
            module_facet_limit=40,
        ),
        dict(
            summary_limit=40,
            facet_value_limit=12,
            entry_facets=True,
            module_facet_limit=24,
        ),
        dict(
            summary_limit=40,
            facet_value_limit=None,
            entry_facets=False,
            module_facet_limit=12,
        ),
    ]
    payload = dump_json(build_index_payload(catalogs, wiki_version, **levels[0]))
    count = len(json.loads(payload)["entries"])
    if len(payload) < INDEX_MAX_BYTES:
        return payload, count
    log(
        f"  index.json {human(len(payload))} 超过 2.5MB，降级压缩 summary→40 字 / facets→部分值"
    )
    for level in levels[1:]:
        payload = dump_json(build_index_payload(catalogs, wiki_version, **level))
        if len(payload) < INDEX_MAX_BYTES:
            break
    if len(payload) >= INDEX_MAX_BYTES:
        warn(f"index.json 仍为 {human(len(payload))}（>2.5MB）")
    return payload, count


# --------------------------------------------------------------------------- #
# shops.json
# --------------------------------------------------------------------------- #
def parse_int(value) -> int | None:
    if isinstance(value, int):
        return value
    if not value:
        return None
    hit = re.search(r"-?\d+", str(value).replace(",", "").replace("，", ""))
    return int(hit.group(0)) if hit else None


def first_value(facets: dict, dim: str, default: str = "") -> str:
    values = facets.get(dim) or []
    return values[0] if values and isinstance(values[0], str) else default


def build_shops(
    client: httpx.Client, home_items: list[dict], force: bool
) -> tuple[dict, int]:
    path = DATA_DIR / "shops.json"
    shop_items = [i for i in home_items if (i.get("category") or "") == "家园商店"]

    def detail_stock(item: dict) -> tuple[str, int]:
        detail_url = item.get("detailUrl") or ""
        if not detail_url:
            return str(item.get("id")), 0
        try:
            raw = fetch(client, detail_url)
            doc = json.loads(gzip.decompress(raw))
        except Exception as exc:  # noqa: BLE001 - 单个详情失败不影响整体
            warn(f"商店详情失败 {item.get('id')}：{exc}")
            return str(item.get("id")), 0
        stock = 0
        for attr in doc.get("attributes") or []:
            if attr.get("label") == "库存配置":
                value = parse_int(attr.get("value"))
                stock = value if value and value > 0 else 0
                break
        return str(item.get("id")), stock

    stocks: dict[str, int] = {}
    if shop_items:
        with futures.ThreadPoolExecutor(max_workers=CONCURRENCY) as pool:
            for item_id, stock in pool.map(detail_stock, shop_items):
                stocks[item_id] = stock

    out: list[dict] = []
    for item in shop_items:
        facets = item.get("facets") or {}
        raw_cycle = first_value(facets, "限购周期")
        price = parse_int(first_value(facets, "硬币售价")) or 0
        out.append(
            {
                "id": str(item.get("id")),
                "title": item.get("title") or "",
                "shop": first_value(facets, "店铺") or item.get("subtitle") or "",
                "pay": first_value(facets, "支付资源"),
                "price": price,
                "cycle": CYCLE_MAP.get(raw_cycle, "none"),
                "cycle_raw": raw_cycle,
                "unlock": first_value(facets, "解锁等级"),
                "stock": stocks.get(str(item.get("id")), 0),
                "image": (item.get("image") or {}).get("url") or "",
                "href": item.get("href") or "",
            }
        )

    payload = {
        "schema": SHOPS_SCHEMA,
        "generated_at": now_iso(),
        "items": out,
    }
    data = json.dumps(payload, ensure_ascii=False, indent=1).encode("utf-8")
    if force or not path.exists():
        write_atomic(path, data)
    return payload, len(out)


# --------------------------------------------------------------------------- #
# assets/mini
# --------------------------------------------------------------------------- #
def build_mini_assets(
    client: httpx.Client, catalogs: dict[str, dict], force: bool
) -> dict:
    hero_dir = ASSET_DIR / "hero"
    icon_dir = ASSET_DIR / "icons"
    hero_dir.mkdir(parents=True, exist_ok=True)
    icon_dir.mkdir(parents=True, exist_ok=True)

    stats = {"hero": 0, "icons": 0, "logo": 0, "failed": []}

    def hero_job(item: dict) -> int:
        url = (item.get("image") or {}).get("url") or ""
        if not url:
            return 0
        suffix = Path(url).suffix or ".webp"
        path = hero_dir / f"{item.get('id')}{suffix}"
        try:
            ensure_file(client, path, url, force)
            return path.stat().st_size
        except Exception as exc:  # noqa: BLE001
            warn(f"角色头像失败 {item.get('id')}：{exc}")
            stats["failed"].append(f"hero/{item.get('id')}")
            return 0

    hero_items = catalogs["hero"]["items"]
    with futures.ThreadPoolExecutor(max_workers=CONCURRENCY) as pool:
        stats["hero"] = sum(pool.map(hero_job, hero_items))

    def icon_job(key: str) -> int:
        path = icon_dir / f"{key}.webp"
        url = f"/media/entry-icons/{key}.webp"
        try:
            ensure_file(client, path, url, force)
            return path.stat().st_size
        except Exception as exc:  # noqa: BLE001
            warn(f"入口图标失败 {key}：{exc}")
            stats["failed"].append(f"icons/{key}")
            return 0

    with futures.ThreadPoolExecutor(max_workers=CONCURRENCY) as pool:
        stats["icons"] = sum(pool.map(icon_job, ICON_KEYS))

    logo_path = ASSET_DIR / "logo.png"
    if force or not logo_path.exists():
        try:
            raw = fetch(client, "/og.png")
            mode = save_logo(raw, logo_path)
            log(f"  logo.png 已生成（{mode}）")
        except Exception as exc:  # noqa: BLE001
            warn(f"logo 生成失败：{exc}")
            stats["failed"].append("logo.png")
    stats["logo"] = logo_path.stat().st_size if logo_path.exists() else 0

    total = dir_size(ASSET_DIR)
    if total >= MINI_MAX_BYTES:
        log(f"  assets/mini {human(total)} ≥ 3MB，压缩角色头像到 128×128 webp q80")
        shrink_heroes(hero_dir)
        total = dir_size(ASSET_DIR)
        stats["hero"] = dir_size(hero_dir)
    if total >= MINI_MAX_BYTES:
        warn(f"assets/mini 仍为 {human(total)}（≥3MB）")
    stats["total"] = total
    return stats


def save_logo(raw: bytes, path: Path) -> str:
    """og.png → 256×256 PNG（等比缩放 + 透明底留白）。无 PIL 时原样复制。"""
    try:
        from PIL import Image
    except ImportError:
        write_atomic(path, raw)
        return "copied（Pillow 不可用，未缩放）"
    with Image.open(io.BytesIO(raw)) as img:
        img = img.convert("RGBA")
        img.thumbnail((256, 256), Image.LANCZOS)
        canvas = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
        canvas.paste(img, ((256 - img.width) // 2, (256 - img.height) // 2), img)
        buf = io.BytesIO()
        canvas.save(buf, "PNG", optimize=True)
    write_atomic(path, buf.getvalue())
    return "256×256 PNG"


def shrink_heroes(hero_dir: Path) -> None:
    try:
        from PIL import Image
    except ImportError:
        warn("Pillow 不可用，无法压缩角色头像")
        return
    for file in sorted(hero_dir.glob("*.webp")):
        try:
            with Image.open(file) as img:
                img = img.convert("RGBA").resize((128, 128), Image.LANCZOS)
                buf = io.BytesIO()
                img.save(buf, "WEBP", quality=80, method=4)
            file.write_bytes(buf.getvalue())
        except Exception as exc:  # noqa: BLE001
            warn(f"压缩头像失败 {file.name}：{exc}")


def dir_size(path: Path) -> int:
    if not path.exists():
        return 0
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())


# --------------------------------------------------------------------------- #
# dist/full 图片包
# --------------------------------------------------------------------------- #
def collect_images(catalogs: dict[str, dict], modules: list[str]) -> dict[str, dict]:
    seen: dict[str, dict] = {}
    for module in modules:
        for item in catalogs[module]["items"]:
            image = item.get("image") or {}
            url = image.get("url") or ""
            if not url or url in seen:
                continue
            seen[url] = {
                "module": module,
                "id": str(item.get("id")),
                "declared_bytes": image.get("bytes") or 0,
            }
    return seen


def build_full_pack(
    client: httpx.Client, catalogs: dict[str, dict], force: bool
) -> dict:
    zip_path = DIST_DIR / "assets-full.zip"
    manifest_path = DIST_DIR / "assets-manifest.json"
    if zip_path.exists() and manifest_path.exists() and not force:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["_skipped"] = True
        manifest["_zip_bytes"] = zip_path.stat().st_size
        return manifest

    DIST_DIR.mkdir(parents=True, exist_ok=True)
    modules = list(FULL_PACK_MODULES)
    images = collect_images(catalogs, modules)
    estimated = sum(info["declared_bytes"] for info in images.values())
    if estimated > FULL_MAX_BYTES:
        modules = list(FULL_PACK_FALLBACK)
        images = collect_images(catalogs, modules)
        estimated = sum(info["declared_bytes"] for info in images.values())
        log(f"  完整图片包预估 {human(estimated)} > 80MB，收窄范围至 {modules}")

    tmpdir = Path(tempfile.mkdtemp(prefix="apwiki-assets-"))
    files: list[dict] = []
    total = 0
    failed: list[str] = []
    try:

        def job(item: tuple[str, dict]) -> dict | None:
            url, info = item
            arcname = url.lstrip("/")
            target = tmpdir / arcname
            try:
                data = fetch(client, url)
            except Exception as exc:  # noqa: BLE001
                warn(f"图片下载失败 {url}：{exc}")
                failed.append(url)
                return None
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            return {
                "path": arcname,
                "bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
            }

        items = list(images.items())
        done = 0
        with futures.ThreadPoolExecutor(max_workers=CONCURRENCY) as pool:
            for result in pool.map(job, items):
                done += 1
                if result:
                    files.append(result)
                    total += result["bytes"]
                if done % 200 == 0:
                    log(f"    图片 {done}/{len(items)} 累计 {human(total)}")

        files.sort(key=lambda f: f["path"])
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_STORED, allowZip64=True) as zf:
            for entry in files:
                zf.write(tmpdir / entry["path"], entry["path"])
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)

    manifest = {
        "schema": ASSETS_SCHEMA,
        "generated_at": now_iso(),
        "count": len(files),
        "bytes": total,
        "scope": modules,
        "zip": "assets-full.zip",
        "failed": failed,
        "files": files,
    }
    write_atomic(
        manifest_path,
        json.dumps(manifest, ensure_ascii=False, indent=1).encode("utf-8"),
    )
    manifest["_zip_bytes"] = zip_path.stat().st_size
    return manifest


# --------------------------------------------------------------------------- #
# 主流程
# --------------------------------------------------------------------------- #
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="构建蓝色星原 Wiki 插件内置数据与图片资源"
    )
    parser.add_argument(
        "--force", action="store_true", help="忽略已有文件，全部重新下载/生成"
    )
    parser.add_argument("--skip-full", action="store_true", help="跳过 dist 完整图片包")
    parser.add_argument(
        "--skip-mini", action="store_true", help="跳过 assets/mini 小图"
    )
    args = parser.parse_args(argv)

    started = time.time()
    CATALOG_DIR.mkdir(parents=True, exist_ok=True)
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    with make_client() as client:
        log("[1/5] 下载模块目录 data/catalogs/*.json.gz")
        catalogs = load_catalogs(client, args.force)
        total_entries = sum(len(c["items"]) for c in catalogs.values())

        log("[2/5] 生成 data/index.json")
        wiki_version = detect_wiki_version(client)
        index_bytes, index_count = build_index(catalogs, wiki_version)
        index_path = DATA_DIR / "index.json"
        if (
            args.force
            or not index_path.exists()
            or index_path.read_bytes() != index_bytes
        ):
            write_atomic(index_path, index_bytes)
        log(
            f"  index.json {index_count} 条  {human(len(index_bytes))}  wiki_version={wiki_version}"
        )
        load_start = time.perf_counter()
        json.loads(index_path.read_bytes())
        load_ms = (time.perf_counter() - load_start) * 1000

        log("[3/5] 生成 data/shops.json")
        shops_payload, shop_count = build_shops(
            client, catalogs["home"]["items"], args.force
        )
        shops_path = DATA_DIR / "shops.json"
        log(f"  shops.json {shop_count} 条  {human(shops_path.stat().st_size)}")

        mini_stats: dict = {"total": dir_size(ASSET_DIR)}
        if not args.skip_mini:
            log("[4/5] 下载 assets/mini 图片资源")
            mini_stats = build_mini_assets(client, catalogs, args.force)
            log(
                f"  assets/mini 合计 {human(mini_stats['total'])}"
                f"（hero {human(mini_stats['hero'])} / icons {human(mini_stats['icons'])} / logo {human(mini_stats['logo'])}）"
            )

        full_manifest: dict | None = None
        if not args.skip_full:
            log("[5/5] 构建 dist/assets-full.zip 与 manifest")
            full_manifest = build_full_pack(client, catalogs, args.force)
            log(
                f"  assets-full.zip {full_manifest['count']} 个文件  {human(full_manifest.get('_zip_bytes', 0))}"
            )

    # ---- 摘要 ----
    log("")
    log("=" * 62)
    log("构建完成，产出清单：")
    rows: list[tuple[str, str, str]] = []
    rows.append(
        (
            "data/catalogs/*.json.gz",
            human(dir_size(CATALOG_DIR)),
            f"16 个模块 / {total_entries} 条",
        )
    )
    index_size = (
        (DATA_DIR / "index.json").stat().st_size
        if (DATA_DIR / "index.json").exists()
        else 0
    )
    rows.append(
        (
            "data/index.json",
            human(index_size),
            f"{index_count} 条 / wiki {wiki_version}",
        )
    )
    shops_size = (
        (DATA_DIR / "shops.json").stat().st_size
        if (DATA_DIR / "shops.json").exists()
        else 0
    )
    rows.append(("data/shops.json", human(shops_size), f"{shop_count} 条"))
    if not args.skip_mini:
        rows.append(
            (
                "assets/mini",
                human(mini_stats["total"]),
                f"hero {len(list((ASSET_DIR / 'hero').glob('*')))} / icons {len(list((ASSET_DIR / 'icons').glob('*')))}",
            )
        )
    if full_manifest:
        rows.append(
            (
                "dist/assets-full.zip",
                human(full_manifest.get("_zip_bytes", 0)),
                f"{full_manifest['count']} 个文件",
            )
        )
        rows.append(
            (
                "dist/assets-manifest.json",
                human((DIST_DIR / "assets-manifest.json").stat().st_size),
                f"scope={','.join(full_manifest.get('scope') or [])}",
            )
        )
    width = max(len(r[0]) for r in rows)
    for name, size, note in rows:
        log(f"  {name.ljust(width)}  {size:>9}  {note}")
    log(f"  index.json 加载耗时 {load_ms:.0f}ms；总耗时 {time.time() - started:.1f}s")
    if WARNINGS:
        log(f"警告 {len(WARNINGS)} 条：")
        for item in WARNINGS[:20]:
            log(f"  - {item}")
    log("=" * 62)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
