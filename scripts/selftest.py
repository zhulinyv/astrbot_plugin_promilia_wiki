"""离线自检：不启动 AstrBot，直接跑核心逻辑。

python scripts/selftest.py
"""

from __future__ import annotations

import asyncio
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import parser, render  # noqa: E402
from core.assets import AssetResolver  # noqa: E402
from core.index import WikiIndex  # noqa: E402
from core.wiki import WikiClient  # noqa: E402

try:
    from jinja2 import StrictUndefined, Template
except Exception:  # pragma: no cover
    StrictUndefined = None  # type: ignore
    Template = None  # type: ignore


def render_tpl(name: str, payload: dict) -> int:
    if Template is None:
        return -1
    t = Template(render.tpl(name), undefined=StrictUndefined)
    html = t.render(**payload)
    return len(html)


def main() -> None:
    idx = WikiIndex().load()
    print(
        f"index: {len(idx.entries)} 条 / {len(idx.by_module)} 模块 / v{idx.wiki_version}"
    )

    cases = [
        "",
        "帮助",
        "阿比",
        "阿比攻略",
        "阿比图鉴",
        "角色",
        "角色 5星",
        "奇波 火",
        "装备 5星",
        "商店",
        "商店 种子",
        "订阅 每周",
        "订阅 金麦种子",
        "订阅列表",
        "取消订阅 每周",
        "图鉴",
        "寒悠悠 技能",
        "apple",
    ]
    for c in cases:
        cmd = parser.parse(c, idx)
        print(f"  {('ap' + c):16s} -> {cmd}")

    resolver = AssetResolver()
    for name, payload in [
        ("help", render.build_help(idx, resolver, idx.wiki_version)),
        ("list", render.build_categories(idx, resolver)),
        ("shop", render.build_shop([], resolver)),
    ]:
        n = render_tpl(name, payload)
        print(f"tpl {name}: {n} chars")

    # 列表卡片
    entries = idx.filter_entries("pet", facet=("元素", "火"))
    lp = render.build_list(idx, resolver, "pet", entries, facet=("元素", "火"))
    print("list payload groups:", len(lp["groups"]), "tpl:", render_tpl("list", lp))

    # 详情卡片（联网）
    async def online():
        client = WikiClient()
        try:
            hits = idx.search("阿比")
            print("search 阿比:", [e.key for e in hits])
            d = await client.detail(hits[0].module, hits[0].id)
            dp = render.build_detail(d, hits[0], resolver, wiki_url=hits[0].href)
            print(
                "detail payload:",
                dp["title"],
                dp["subtitle"],
                "sections:",
                [s["title"] for s in dp["sections"]],
            )
            print("detail tpl:", render_tpl("detail", dp))
            print(
                "text fallback head:", render.text_detail(dp)[:120].replace("\n", " | ")
            )
            items = await client.shop_items()
            print("shop items:", len(items))
            sp = render.build_shop(items, resolver)
            print("shop tabs:", [(t["name"], len(t["items"])) for t in sp["tabs"]])
            print("shop tpl:", render_tpl("shop", sp))
        finally:
            await client.close()

    asyncio.run(online())


if __name__ == "__main__":
    main()
