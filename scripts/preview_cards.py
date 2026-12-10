"""用本机 Chrome 无头渲染 4 张卡片，产出真实尺寸预览图。

python scripts/preview_cards.py
"""

from __future__ import annotations

import asyncio
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import render  # noqa: E402
from core.assets import AssetResolver  # noqa: E402
from core.index import WikiIndex  # noqa: E402
from core.wiki import WikiClient  # noqa: E402

CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
OUT = ROOT / "templates" / "_preview"


def wrap(fragment: str) -> str:
    return (
        "<!DOCTYPE html><html><head><meta charset='utf-8'>"
        "<style>html,body{margin:0;padding:0;background:transparent;}</style></head>"
        f"<body>{fragment}</body></html>"
    )


def shoot(name: str, fragment: str) -> Path:
    html = OUT / f"{name}.live.html"
    html.write_text(wrap(fragment), encoding="utf-8")
    png = OUT / f"{name}_live.png"
    cmd = [
        CHROME,
        "--headless=new",
        "--disable-gpu",
        "--hide-scrollbars",
        "--force-device-scale-factor=1",
        "--default-background-color=00000000",
        "--window-size=780,4000",
        f"--screenshot={png}",
        html.as_uri(),
    ]
    subprocess.run(cmd, capture_output=True, timeout=120)
    if png.exists():
        crop(png)
    return png


def crop(png: Path) -> None:
    im = Image.open(png).convert("RGB")
    w, h = im.size
    bg = im.getpixel((2, 2))
    last = 0
    for y in range(h - 1, -1, -1):
        row = [im.getpixel((x, y)) for x in range(0, w, 17)]
        if any(
            abs(c[0] - bg[0]) + abs(c[1] - bg[1]) + abs(c[2] - bg[2]) > 18 for c in row
        ):
            last = y
            break
    if last:
        im.crop((0, 0, w, min(h, last + 24))).save(png)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    idx = WikiIndex().load()
    resolver = AssetResolver(mode="online")

    # 直接用 jinja2 渲染 fragment
    from jinja2 import Template

    def frag(name: str, payload: dict) -> str:
        return Template(render.tpl(name)).render(**payload)

    shoot("help_live", frag("help", render.build_help(idx, resolver, idx.wiki_version)))
    shoot("categories_live", frag("list", render.build_categories(idx, resolver)))

    entries = idx.filter_entries("hero")
    shoot(
        "list_live",
        frag("list", render.build_list(idx, resolver, "hero", entries, limit=24)),
    )

    async def online():
        client = WikiClient()
        try:
            d = await client.detail("hero", "107003")
            e = idx.get("hero", "107003")
            dp = render.build_detail(d, e, resolver, wiki_url=e.href)
            shoot("detail_live", frag("detail", dp))
            items = await client.shop_items()
            sp = render.build_shop(items, resolver)
            shoot("shop_live", frag("shop", sp))
            print("cards:", [s["title"] for s in dp["sections"]])
        finally:
            await client.close()

    asyncio.run(online())
    for p in sorted(OUT.glob("*_live.png")):
        print(p.name, Image.open(p).size)


if __name__ == "__main__":
    main()
