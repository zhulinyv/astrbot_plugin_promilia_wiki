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


NOISE_LABELS = {
    "类型id",
    "大类id",
    "小类id",
    "标签",
    "配置数量上限",
    "特殊描述",
    "描述",
}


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
    def mods(names: list[str]) -> list[dict]:
        out = []
        for m in names:
            meta = index.module_meta(m)
            out.append(
                {
                    "cmd": f"{prefix}{meta.get('name', m)}",
                    "desc": f"{meta.get('count', 0)} 条",
                }
            )
        return out

    groups = [
        {
            "name": "角色与养成",
            "desc": "图鉴主体，养成数据都在这里",
            "icon": icon_url(resolver, "hero"),
            "commands": mods(
                [
                    "hero",
                    "pet",
                    "equipment",
                    "soulessence",
                    "food",
                    "items",
                    "vehicle",
                    "achievement",
                ]
            ),
        },
        {
            "name": "世界与剧情",
            "desc": "家园、副本、敌人与读物",
            "icon": icon_url(resolver, "home"),
            "commands": mods(
                [
                    "home",
                    "dungeon",
                    "abyss",
                    "kiboduel",
                    "enemy",
                    "reading",
                    "guide",
                    "task",
                ]
            ),
        },
        {
            "name": "查询与筛选",
            "desc": "详情 / 条件筛选 / 翻页",
            "icon": icon_url(resolver, "pet"),
            "commands": [
                {"cmd": f"{prefix}图鉴", "desc": "16 个分类总览"},
                {"cmd": f"{prefix}阿比", "desc": "按名字查详情（别名也行）"},
                {"cmd": f"{prefix}阿比技能", "desc": "只看技能段落"},
                {"cmd": f"{prefix}奇波 火", "desc": "按元素 / 稀有度 / 职业筛选"},
                {"cmd": f"{prefix}装备 套装=行旅磨锋", "desc": "维度=值 精确筛选"},
                {"cmd": f"{prefix}奇波 2", "desc": "列表翻页（每页 48 条）"},
            ],
        },
        {
            "name": "商店与行情",
            "desc": "家园限购 + 收购行情",
            "icon": icon_url(resolver, "items"),
            "commands": [
                {"cmd": f"{prefix}商店", "desc": "全部限购商品"},
                {"cmd": f"{prefix}商店 种子", "desc": "按关键词找商品"},
                {"cmd": f"{prefix}商店 每周", "desc": "每日 / 每周 / 每月 周期"},
                {"cmd": f"{prefix}涨价货物", "desc": "今日收购行情（图标+涨幅+价格）"},
                {"cmd": f"{prefix}涨价货物 2", "desc": "行情翻页"},
            ],
        },
        {
            "name": "订阅提醒",
            "desc": "只推你关心的两类",
            "icon": icon_url(resolver, "enemy"),
            "commands": [
                {"cmd": f"{prefix}订阅家园商店", "desc": "每日 04:00 限购刷新摘要"},
                {"cmd": f"{prefix}订阅涨价货物", "desc": "收购行情变化提醒"},
                {"cmd": f"{prefix}订阅列表", "desc": "查看当前订阅"},
                {"cmd": f"{prefix}取消订阅 全部", "desc": "取消某一项或全部"},
            ],
        },
        {
            "name": "账号与工具",
            "desc": "数据导入与运行状态",
            "icon": icon_url(resolver, "guide"),
            "commands": [
                {"cmd": f"{prefix}关于", "desc": "版本、连通性、离线包状态"},
                {"cmd": f"{prefix}更新数据", "desc": "刷新站点缓存（管理员）"},
                {"cmd": f"{prefix}资源包", "desc": "安装离线图片包（管理员）"},
            ],
        },
    ]
    return {
        "title": "蓝色星原 Wiki",
        "subtitle": f"星原档案室 · 数据 {index.wiki_version or version} · 共 {len(index.entries)} 条",
        "version": "v1.0.0",
        "prefix": prefix,
        "groups": groups,
        "examples": [
            f"{prefix}阿比",
            f"{prefix}奇波 火",
            f"{prefix}装备 5星",
            f"{prefix}商店 每周",
            f"{prefix}涨价货物",
            f"{prefix}订阅家园商店",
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
    limit: int = 48,
    page: int = 1,
) -> dict:
    meta = index.module_meta(module)
    ordered = _balanced(entries, len(entries))
    total = len(entries)
    pages = max(1, (total + limit - 1) // limit)
    page = min(max(1, page), pages)
    shown = ordered[(page - 1) * limit : page * limit]
    # 不按分类分组：分类信息并进副标题，避免每组最后一行留白
    items = []
    for e in shown:
        sub = e.subtitle or ""
        if e.category and e.category not in sub:
            sub = f"{e.category} · {sub}" if sub else e.category
        items.append(
            {
                "name": e.title,
                "sub": sub,
                "img": resolver.resolve(e.image or ""),
                "id": e.id,
            }
        )
    groups = [{"name": "", "items": items}]
    bits = [meta.get("name", module)]
    if facet:
        bits.append(f"{facet[0]}={facet[1]}")
    if query:
        bits.append(query)
    subtitle = f"共 {total} 条"
    if pages > 1:
        subtitle += f" · 第 {page}/{pages} 页"
        if page < pages:
            subtitle += f" · ap{meta.get('name', module)} {page + 1} 看下一页"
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
    """推荐奇波、灵子、装备——攻略核心，用网格排布避免右侧留白。"""
    rec = detail.get("recommendations")
    if not isinstance(rec, dict):
        return []
    out: list[dict] = []

    formation = rec.get("formation") or []
    cells = []
    for p in formation:
        if not isinstance(p, dict):
            continue
        cells.append(
            {
                "img": _rec_img(p, resolver, index),
                "name": p.get("name", ""),
                "sub": p.get("label", "") or "推荐奇波",
            }
        )
    if cells:
        out.append({"title": "推荐奇波", "grid": cells})

    souls = rec.get("souls") or {}
    if isinstance(souls, dict):
        cells = []
        for tag, arr in (
            ("核心", souls.get("core") or []),
            ("备选", souls.get("alternatives") or []),
        ):
            for s in arr[:4]:
                if not isinstance(s, dict):
                    continue
                sub = s.get("subtitle", "")
                cells.append(
                    {
                        "img": _rec_img(s, resolver, index),
                        "name": s.get("name", ""),
                        "sub": f"{tag} · {sub}" if sub else tag,
                    }
                )
        if cells:
            out.append({"title": "推荐灵子", "grid": cells})

    for g in rec.get("gear") or []:
        if not isinstance(g, dict):
            continue
        items = [i for i in (g.get("items") or []) if isinstance(i, dict)]
        if not items:
            continue
        lv = g.get("recommendedLevel")
        title = f"推荐装备 · {g.get('name', '方案')}" + (f" Lv.{lv}" if lv else "")
        out.append(
            {
                "title": title,
                "grid": [
                    {
                        "img": _rec_img(i, resolver, index),
                        "name": i.get("name", ""),
                        "sub": i.get("slot", ""),
                    }
                    for i in items
                ],
            }
        )
    return out


def _growth_rows(gs) -> list[dict]:
    """growthSources 有时是数组，有时是 {item:{acquisition:[...]}}。"""
    rows: list[dict] = []
    acq = []
    if isinstance(gs, list):
        acq = gs
    elif isinstance(gs, dict):
        item = gs.get("item") if isinstance(gs.get("item"), dict) else {}
        acq = item.get("acquisition") or gs.get("acquisition") or []
    for a in acq[:8]:
        if isinstance(a, dict):
            rows.append(_row(a.get("relation") or "获取", a.get("target") or ""))
        elif isinstance(a, str):
            rows.append(_row(a))
    return rows


def _relation_rows(rel) -> list[dict]:
    rows: list[dict] = []
    if isinstance(rel, list):
        for r in rel[:6]:
            if isinstance(r, dict):
                rows.append(_row(r.get("relation") or "关联", r.get("target") or ""))
    return rows


def _item_prop_rows(detail: dict) -> list[dict]:
    """采集工具的伤害/耐久等数值。"""
    props = detail.get("itemProperties")
    if not isinstance(props, dict):
        return []
    tool = props.get("tool")
    if not isinstance(tool, dict):
        return []
    label = {
        "damage": "伤害",
        "endurance": "耐久",
        "enduranceCost": "耐久消耗",
        "dropRate": "采集加成",
        "technologyExp": "科技经验",
    }
    rows = []
    for k, name in label.items():
        v = tool.get(k)
        if v in (None, "", 0, "0"):
            continue
        text = str(v).split("#")[0] if k == "technologyExp" else str(v)
        rows.append({"label": name, "value": text})
    return rows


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
    tags = [
        str(t)
        for t in (detail.get("tags") or [])
        if not str(t).replace("_", "").isalnum() or str(t).isupper()
    ][:6]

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

    # 材料 / 产出 / 获取 / 关联
    for key, name in (("materials", "材料"), ("rewards", "产出")):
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

    rows = _growth_rows(detail.get("growthSources")) + _relation_rows(
        detail.get("relations")
    )
    uniq: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for r in rows:
        key = (r.get("name", ""), r.get("desc", ""))
        if key in seen:
            continue
        seen.add(key)
        uniq.append(r)
    if uniq:
        sections.append({"title": "获取", "rows": uniq[:8]})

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
        "attrs": _attr_rows(detail.get("attributes") or []) + _item_prop_rows(detail),
        "sections": sections[:8],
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
        if len(arr) > limit:
            arr = arr[:limit]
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


def build_market(
    quotes: dict, index, resolver: AssetResolver, page: int = 1, per_page: int = 24
) -> dict:
    """今日涨价货物卡片（分页，默认 6 个货物/页）。"""
    all_items = quotes.get("items", [])
    total = len(all_items)
    pages = max(1, (total + per_page - 1) // per_page)
    page = min(max(1, page), pages)
    page_items = all_items[(page - 1) * per_page : page * per_page]

    items = []
    for it in page_items:
        e = None
        if index is not None:
            for iid in it.get("ids") or []:
                e = index.find_id(iid)
                if e:
                    break
            if e is None:
                e = index.find_title(it.get("name", ""))
        if e is None and index is not None:
            hits = index.search(it.get("name", ""), limit=1)
            e = hits[0] if hits else None
        img = resolver.resolve(e.image) if e and e.image else ""
        items.append(
            {
                "name": it.get("name", ""),
                "grades": it.get("grades") or len(it.get("tiers") or []),
                "img": img,
                "tiers": it.get("tiers") or [],
            }
        )
    pct = quotes.get("percent") or ""
    subtitle = quotes.get("headline") or ""
    if pages > 1:
        subtitle += (
            f"（{page}/{pages} 页，ap涨价货物 {page + 1 if page < pages else 1} 翻页）"
        )
    return {
        "title": "今日涨价货物",
        "subtitle": subtitle,
        "tag": f"涨幅 {pct}" if pct else "收购行情",
        "items": items,
        "empty": bool(quotes.get("empty")) or not items,
        "page": page,
        "pages": pages,
        "footer": "数据来源 promilia.wiki · 每日 04:00 同步",
    }


def text_market(payload: dict) -> str:
    if payload.get("empty"):
        return (
            "【今日涨价货物】\n站点行情还未同步（每日 04:00 更新）。\n"
            "可以先 ap订阅涨价货物，有数据后我推给你。"
        )
    lines = [f"【{payload['title']}】{payload.get('subtitle', '')}"]
    for it in payload.get("items", []):
        lines.append(f"\n▍{it['name']}（{it['grades']} 个品质）")
        for t in it.get("tiers", []):
            lines.append(f"· {t['q']} {t['pct']}　{t['base']} → {t['after']}")
    return "\n".join(lines)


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
        for c in sec.get("grid", [])[:12]:
            lines.append(f"· {c['name']}（{c.get('sub', '')}）")
        for r in sec.get("rows", [])[:8]:
            extra = f"（{r['extra']}）" if r.get("extra") else ""
            lines.append(
                f"· {r['name']}{extra}：{r['desc']}"
                if r.get("desc")
                else f"· {r['name']}{extra}"
            )
    lines.append(f"\n{payload.get('footer', '')}")
    return "\n".join(lines)


def text_list(payload: dict, max_items: int = 48) -> str:
    lines = [f"【{payload['title']}】{payload.get('subtitle', '')}"]
    n = 0
    for g in payload.get("groups", []):
        if g.get("name"):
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
