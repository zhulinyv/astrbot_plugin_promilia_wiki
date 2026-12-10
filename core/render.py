"""卡片数据结构 + HTML 模板 + 纯文本兜底。

模板文件在 templates/ 下，由 AstrBot 的 html_render（Jinja2 + Playwright）渲染。
这里只负责把 wiki 原始 JSON 整理成模板需要的形状，保持与 AstrBot 解耦。
"""

from __future__ import annotations

from typing import Iterable

from . import aliasbook, paths
from .assets import AssetResolver
from .index import Entry, WikiIndex
from .textutil import (
    fmt_dt,
    fmt_price,
    next_daily,
    next_monthly,
    next_weekly,
    now_cst,
    truncate,
)

_TEMPLATE_CACHE: dict[str, str] = {}

# wiki 的模块入口图标并不是按 module 名命名的
ICON_ALIAS = {"equipment": "weapon", "items": "items", "soulessence": "soulessence"}


def icon_url(resolver: AssetResolver, module: str) -> str:
    return resolver.resolve(f"/media/entry-icons/{ICON_ALIAS.get(module, module)}.webp")


NOISE_LABELS = {"类型id", "大类id", "小类id", "标签", "配置数量上限"}


def tpl(name: str) -> str:
    if name in _TEMPLATE_CACHE:
        return _TEMPLATE_CACHE[name]
    path = paths.bundled(f"templates/{name}.html")
    text = path.read_text(encoding="utf-8")
    _TEMPLATE_CACHE[name] = text
    return text


# ---------------------------------------------------------------------- 帮助
def build_help(
    index: WikiIndex, resolver: AssetResolver, version: str, prefix: str = "ap"
) -> dict:
    def mod_group(
        title: str, desc: str, mods: list[str], extra: list[dict] | None = None
    ) -> dict:
        cmds = list(extra or [])
        for m in mods:
            meta = index.module_meta(m)
            cmds.append(
                {
                    "cmd": f"{prefix}{meta.get('name', m)}",
                    "desc": f"{meta.get('count', 0)} 条",
                }
            )
        return {
            "name": title,
            "desc": desc,
            "icon": icon_url(resolver, mods[0]),
            "commands": cmds,
        }

    groups = [
        mod_group(
            "图鉴查询",
            "角色 · 奇波 · 装备 · 灵子",
            ["hero", "pet", "equipment", "soulessence"],
            extra=[{"cmd": f"{prefix}图鉴", "desc": "16 个分类总览"}],
        ),
        mod_group(
            "物品与生活",
            "物品 · 料理 · 家园 · 载具 · 读物",
            ["items", "food", "home", "vehicle", "reading"],
        ),
        mod_group(
            "战斗与挑战",
            "敌人 · 副本 · 日渡尘影 · 对决",
            ["enemy", "dungeon", "abyss", "kiboduel"],
        ),
        mod_group("攻略与剧情", "教程 · 剧情 · 成就", ["guide", "task", "achievement"]),
        {
            "name": "商店与订阅",
            "desc": "限购刷新 · 涨价提醒",
            "icon": icon_url(resolver, "home"),
            "commands": [
                {"cmd": f"{prefix}商店 种子", "desc": "按关键词查商品"},
                {"cmd": f"{prefix}订阅 每周", "desc": "订阅刷新提醒"},
                {"cmd": f"{prefix}订阅 金麦种子", "desc": "订阅涨价提醒"},
            ],
        },
        {
            "name": "进阶用法",
            "desc": "筛选 · 别名 · 账号数据",
            "icon": icon_url(resolver, "hero"),
            "commands": [
                {"cmd": f"{prefix}奇波 火", "desc": "按元素筛选"},
                {"cmd": f"{prefix}阿比攻略", "desc": "= 阿比图鉴"},
                {"cmd": f"{prefix}我的抽卡", "desc": "需导入 data.json"},
            ],
        },
    ]
    return {
        "title": "蓝色星原 Wiki",
        "subtitle": f"星原档案室 · 数据 {index.wiki_version or version}",
        "version": f"v1.0.0 · {len(index.entries)} 条",
        "prefix": prefix,
        "groups": groups,
        "examples": [
            f"{prefix}阿比",
            f"{prefix}奇波 火",
            f"{prefix}装备 5星",
            f"{prefix}商店 种子",
            f"{prefix}订阅 每周",
        ],
        "footer": "数据来源 promilia.wiki · 非官方工具",
    }


# ---------------------------------------------------------------------- 分类
def build_categories(index: WikiIndex, resolver: AssetResolver) -> dict:
    items = []
    for mod in aliasbook.MODULE_ORDER:
        meta = index.module_meta(mod)
        cats = meta.get("categories") or []
        top = "/".join(str(c[0]) for c in cats[:3])
        items.append(
            {
                "name": meta.get("name", mod),
                "sub": f"{meta.get('count', 0)} 条" + (f" · {top}" if top else ""),
                "img": icon_url(resolver, meta.get("icon", mod)),
                "id": mod,
            }
        )
    return {
        "title": "图鉴总览",
        "subtitle": f"共 {len(index.entries)} 条 · 发送 ap<分类名> 查看，如 ap角色",
        "groups": [{"name": "全部图鉴", "items": items}],
        "footer": "promilia.wiki",
    }


# ---------------------------------------------------------------------- 列表
def _balanced(entries: list[Entry], limit: int) -> list[Entry]:
    """条目多时按分类轮询取样，避免整屏都是同一个分类。"""
    if len(entries) <= limit:
        return entries
    buckets: dict[str, list[Entry]] = {}
    for e in entries:
        buckets.setdefault(e.category or "其他", []).append(e)
    if len(buckets) <= 1:
        return entries[:limit]
    out: list[Entry] = []
    i = 0
    while len(out) < limit:
        progressed = False
        for arr in buckets.values():
            if i < len(arr):
                out.append(arr[i])
                progressed = True
                if len(out) >= limit:
                    break
        if not progressed:
            break
        i += 1
    return out


def build_list(
    index: WikiIndex,
    resolver: AssetResolver,
    module: str,
    entries: list[Entry],
    facet: tuple[str, str] | None = None,
    query: str = "",
    limit: int = 24,
) -> dict:
    meta = index.module_meta(module)
    shown = _balanced(entries, limit)
    groups = index.groups_by_category(module, shown)
    for g in groups:
        for it in g["items"]:
            it["img"] = resolver.resolve(it["img"])
    bits = [meta.get("name", module)]
    if facet:
        bits.append(f"{facet[0]}={facet[1]}")
    if query:
        bits.append(query)
    total = len(entries)
    subtitle = f"共 {total} 条" + (f" · 仅显示前 {limit} 条" if total > limit else "")
    return {
        "title": " · ".join(bits),
        "subtitle": subtitle,
        "groups": groups,
        "footer": f"发送 ap{meta.get('name', module)} 名称 查看详情 · promilia.wiki",
    }


# ---------------------------------------------------------------------- 详情
def _attr_rows(attributes: Iterable[dict], limit: int = 8) -> list[dict]:
    rows = []
    for a in attributes or []:
        label = str(a.get("label") or "").strip()
        value = str(a.get("value") or "").strip()
        if not label or not value:
            continue
        if label in NOISE_LABELS or label.lower().endswith("id"):
            continue
        if len(value) > 60:
            value = truncate(value, 60)
        rows.append({"label": label, "value": value})
        if len(rows) >= limit:
            break
    return rows


def _row(name: str, desc: str = "", extra: str = "", img: str = "") -> dict:
    return {
        "name": truncate(name, 40),
        "desc": truncate(desc, 180),
        "extra": truncate(extra, 20),
        "img": img or "",
    }


def _img_url(node, resolver: AssetResolver) -> str:
    if isinstance(node, dict):
        return resolver.resolve(node.get("url") or "")
    if isinstance(node, str):
        return resolver.resolve(node)
    return ""


def _rec_img(item: dict, resolver: AssetResolver, index) -> str:
    """推荐条目优先用本地索引里的小图，避免抓原站大图。"""
    if index is not None:
        eid = str(item.get("id") or "")
        if eid:
            e = index.find_id(eid)
            if e and e.image:
                return resolver.resolve(e.image)
    return _img_url(item.get("image"), resolver)


def _recommend_sections(
    detail: dict, resolver: AssetResolver, index=None
) -> list[dict]:
    """角色/奇波的推荐配队、灵子、装备——攻略核心内容。"""
    rec = detail.get("recommendations")
    if not isinstance(rec, dict):
        return []
    out: list[dict] = []

    formation = rec.get("formation") or []
    rows = [
        _row(
            p.get("name", ""),
            p.get("label", ""),
            f"{p.get('slot')} 号位" if p.get("slot") else "",
            _rec_img(p, resolver, index),
        )
        for p in formation[:4]
        if isinstance(p, dict)
    ]
    if rows:
        out.append({"title": "推荐配队", "rows": rows})

    souls = rec.get("souls") or {}
    if isinstance(souls, dict):
        rows = []
        for s in (souls.get("core") or [])[:3]:
            if isinstance(s, dict):
                rows.append(
                    _row(
                        s.get("name", ""),
                        s.get("subtitle", ""),
                        "核心",
                        _rec_img(s, resolver, index),
                    )
                )
        for s in (souls.get("alternatives") or [])[:3]:
            if isinstance(s, dict):
                rows.append(
                    _row(
                        s.get("name", ""),
                        s.get("subtitle", ""),
                        "备选",
                        _rec_img(s, resolver, index),
                    )
                )
        if rows:
            out.append({"title": "推荐灵子", "rows": rows})

    gear = rec.get("gear") or []
    rows = []
    for g in gear[:2]:
        if not isinstance(g, dict):
            continue
        names = [
            i.get("name", "") for i in (g.get("items") or []) if isinstance(i, dict)
        ][:6]
        lv = g.get("recommendedLevel")
        first = next((i for i in (g.get("items") or []) if isinstance(i, dict)), {})
        rows.append(
            _row(
                g.get("name", ""),
                "、".join(names),
                f"Lv.{lv}" if lv else "",
                _rec_img(first, resolver, index),
            )
        )
    if rows:
        out.append({"title": "推荐装备", "rows": rows})

    return out


def build_detail(
    detail: dict,
    entry: Entry | None,
    resolver: AssetResolver,
    section: str | None = None,
    wiki_url: str = "",
    index=None,
) -> dict:
    module = detail.get("module") or (entry.module if entry else "")
    title = detail.get("title") or (entry.title if entry else "")
    subtitle = detail.get("subtitle") or (entry.subtitle if entry else "")
    raw_image = detail.get("image")
    if isinstance(raw_image, dict):
        image = raw_image.get("url") or ""
    elif isinstance(raw_image, str):
        image = raw_image
    else:
        image = ""
    if not image and entry:
        image = entry.image
    tags = [str(t) for t in (detail.get("tags") or [])][:6]

    sections: list[dict] = []

    # 设定向文案（简介/故事/语音）对攻略没用，只保留功能性说明
    body = (detail.get("body") or "").strip()
    keep_body = module in (
        "items",
        "food",
        "vehicle",
        "home",
        "reading",
        "guide",
        "task",
        "dungeon",
    )
    if body and keep_body and len(body) <= 400:
        sections.append({"title": "说明", "text": truncate(body, 380)})

    # 技能（角色 / 奇波）
    skills = detail.get("skills") or []
    if skills and section in (None, "skill"):
        rows = []
        for s in skills[:6]:
            rows.append(
                _row(
                    s.get("title") or s.get("name") or "",
                    s.get("body") or s.get("description") or "",
                    s.get("kind") or "",
                    _img_url(s.get("image"), resolver),
                )
            )
        if rows:
            sections.append({"title": "技能", "rows": rows})

    # 推荐配队 / 灵子 / 装备（攻略核心）
    sections.extend(_recommend_sections(detail, resolver, index))

    # 材料 / 产出
    for key, name in (
        ("materials", "材料"),
        ("rewards", "产出"),
        ("growthSources", "获取"),
    ):
        items = detail.get(key) or []
        rows = []
        for it in items[:6]:
            if isinstance(it, str):
                rows.append(_row(it))
                continue
            qty = it.get("quantity")
            rows.append(
                _row(
                    it.get("name") or "",
                    it.get("note") or it.get("category") or "",
                    f"×{qty}" if qty not in (None, "") else "",
                )
            )
        if rows:
            sections.append({"title": name, "rows": rows})

    if not sections:
        sections.append(
            {
                "title": "说明",
                "text": truncate(body or (entry.summary if entry else ""), 500),
            }
        )

    if section == "skill":
        sections = [s for s in sections if s["title"] == "技能"] or sections[:1]

    href = wiki_url or f"/{module}/{detail.get('id', '')}"
    return {
        "title": title,
        "subtitle": subtitle,
        "module_name": aliasbook.module_name(module),
        "image": resolver.resolve(image) if image else "",
        "tags": tags,
        "attrs": _attr_rows(detail.get("attributes") or []),
        "sections": sections[:5],
        "footer": f"promilia.wiki{href}",
    }


# ---------------------------------------------------------------------- 商店
CYCLE_LABEL = {"daily": "每日", "weekly": "每周", "monthly": "每月", "none": "常驻"}


def build_shop(
    items: list[dict],
    resolver: AssetResolver,
    keyword: str = "",
    limit: int = 12,
    cycle: str = "",
) -> dict:
    if cycle:
        items = [i for i in items if i.get("cycle") == cycle]
    if keyword:
        from .textutil import norm_key

        k = norm_key(keyword)
        items = [
            i
            for i in items
            if k in norm_key(i.get("title", "")) or k in norm_key(i.get("shop", ""))
        ]

    buckets: dict[str, list[dict]] = {
        "daily": [],
        "weekly": [],
        "monthly": [],
        "none": [],
    }
    for it in items:
        buckets.setdefault(it.get("cycle", "none"), []).append(it)

    tabs = []
    order = (cycle,) if cycle else ("daily", "weekly", "monthly", "none")
    for cyc in order:
        arr = buckets.get(cyc) or []
        if not arr:
            continue
        arr.sort(key=lambda x: (x.get("shop") or "", x.get("price") or 0))
        tabs.append(
            {
                "name": f"{CYCLE_LABEL[cyc]} · {len(arr)}",
                "items": [
                    {
                        "name": it.get("title", ""),
                        "shop": it.get("shop", "")
                        + (f" · {it['unlock']}" if it.get("unlock") else ""),
                        "price": f"{fmt_price(it.get('price', 0))} {it.get('pay') or '硬币'}",
                        "stock": str(it.get("stock") or "?"),
                        "img": resolver.resolve(it.get("image", "")),
                    }
                    for it in arr[:limit]
                ],
            }
        )

    now = now_cst()
    nxt = {
        "daily": fmt_dt(next_daily(4, 0, now)),
        "weekly": fmt_dt(next_weekly(0, 4, 0, now)),
        "monthly": fmt_dt(next_monthly(1, 4, 0, now)),
    }
    return {
        "title": "家园商店 · 限购",
        "subtitle": (f"关键词「{keyword}」· " if keyword else "")
        + f"共 {len(items)} 件商品",
        "tabs": tabs,
        "next": nxt,
        "footer": "每日 04:00 / 每周一 04:00 / 每月 1 日 04:00 刷新 · 用 ap商店 关键词 查更多",
    }


# ---------------------------------------------------------------------- 文本兜底
def text_detail(payload: dict) -> str:
    lines = [f"【{payload['title']}】{payload.get('subtitle', '')}"]
    if payload.get("tags"):
        lines.append(" ".join(f"#{t}" for t in payload["tags"]))
    for a in payload.get("attrs", []):
        lines.append(f"· {a['label']}：{a['value']}")
    for sec in payload.get("sections", []):
        lines.append(f"\n▍{sec['title']}")
        if sec.get("text"):
            lines.append(sec["text"])
        for r in sec.get("rows", [])[:8]:
            extra = f"（{r['extra']}）" if r.get("extra") else ""
            lines.append(
                f"· {r['name']}{extra}：{r['desc']}"
                if r.get("desc")
                else f"· {r['name']}{extra}"
            )
    lines.append(f"\n{payload.get('footer', '')}")
    return "\n".join(lines)


def text_list(payload: dict, max_items: int = 30) -> str:
    lines = [f"【{payload['title']}】{payload.get('subtitle', '')}"]
    n = 0
    for g in payload.get("groups", []):
        lines.append(f"\n▍{g['name']}")
        for it in g.get("items", []):
            if n >= max_items:
                lines.append("…（更多请加筛选条件）")
                break
            sub = f" · {it['sub']}" if it.get("sub") else ""
            lines.append(f"· {it['name']}{sub}")
            n += 1
    lines.append(f"\n{payload.get('footer', '')}")
    return "\n".join(lines)


def text_shop(payload: dict, max_items: int = 24) -> str:
    lines = [f"【{payload['title']}】{payload.get('subtitle', '')}"]
    for tab in payload.get("tabs", []):
        lines.append(f"\n▍{tab['name']}")
        for it in tab.get("items", [])[:max_items]:
            lines.append(f"· {it['name']} — {it['price']}／{it['shop']}")
    nxt = payload.get("next") or {}
    if nxt:
        lines.append(
            f"\n下次刷新：每日 {nxt.get('daily')}｜每周 {nxt.get('weekly')}｜每月 {nxt.get('monthly')}"
        )
    return "\n".join(lines)


def text_help(payload: dict) -> str:
    lines = [f"【{payload['title']}】{payload.get('subtitle', '')}"]
    for g in payload.get("groups", []):
        lines.append(f"\n▍{g['name']}（{g.get('desc', '')}）")
        for c in g.get("commands", []):
            lines.append(f"· {c['cmd']} — {c['desc']}")
    lines.append("\n示例：" + "　".join(payload.get("examples", [])))
    lines.append(payload.get("footer", ""))
    return "\n".join(lines)
