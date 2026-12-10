"""用户账号数据（data.json）的导入与查询。

蓝色星原没有公开战绩接口，账号数据只能由用户自己导出后交给机器人。
这里同时兼容两种格式：

- ``yoyo-data``：promilia.wiki 的导入协议（account / characters / items / gacha + promilia.*）
- ``lsxy-gacha``：官方「小助手」App 导出的抽卡记录（account / completeness / records）

字段缺失一律跳过，宁可少显示也不报错。
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from . import paths
from .textutil import truncate

FORMATS = {"yoyo-data", "lsxy-gacha"}


# ---------------------------------------------------------------------- 存储
def user_dir(umo: str) -> Path:
    h = hashlib.sha1(umo.encode("utf-8")).hexdigest()[:16]
    p = paths.data_dir() / "users" / h
    p.mkdir(parents=True, exist_ok=True)
    return p


def save_raw(umo: str, raw: bytes) -> Path:
    p = user_dir(umo) / "data.json"
    p.write_bytes(raw)
    return p


def load(umo: str) -> dict | None:
    p = user_dir(umo) / "data.json"
    if not p.exists():
        return None
    try:
        with p.open("r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


# ---------------------------------------------------------------------- 解析
def detect_format(data: dict) -> str:
    fmt = str(data.get("format") or "")
    if fmt in FORMATS:
        return fmt
    # 没写 format 的老文件：有 promilia 分区就按 yoyo 处理
    if isinstance(data.get("promilia"), dict) or "characters" in data:
        return "yoyo-data"
    if "records" in data:
        return "lsxy-gacha"
    return ""


def validate(data: dict) -> tuple[bool, str]:
    if not isinstance(data, dict):
        return False, "文件内容不是 JSON 对象"
    fmt = detect_format(data)
    if not fmt:
        return False, "没有 format 字段，也不像 yoyo-data / lsxy-gacha"
    acc = data.get("account") or {}
    if fmt == "yoyo-data":
        uid = str(acc.get("uid") or "")
        if not uid or set(uid) == {"0"}:
            return False, "account.uid 缺失或不合法"
        for key in ("characters", "items", "gacha"):
            if key in data and not isinstance(data[key], list):
                return False, f"{key} 应当是数组"
        prom = data.get("promilia")
        if prom is not None and isinstance(prom, dict):
            for key in (
                "schema_version",
                "coverage",
                "shops",
                "inventory",
                "currencies",
                "handbook",
            ):
                if key not in prom:
                    return False, f"promilia.{key} 缺失（该分区一旦出现就要求五项齐全）"
    else:  # lsxy-gacha
        if not isinstance(data.get("records"), list):
            return False, "records 应当是数组"
    return True, fmt


def _records(data: dict) -> list[dict]:
    fmt = detect_format(data)
    if fmt == "lsxy-gacha":
        return [r for r in (data.get("records") or []) if isinstance(r, dict)]
    return [r for r in (data.get("gacha") or []) if isinstance(r, dict)]


def _stars(rec: dict, index=None) -> int:
    for key in ("stars", "rarity_raw", "rarity", "rank"):
        v = rec.get(key)
        if isinstance(v, (int, float)) and v:
            return int(v)
        if isinstance(v, str) and v.isdigit():
            return int(v)
    for item in rec.get("reward_items") or []:
        if isinstance(item, dict):
            s = _stars(item)
            if s:
                return s
    # yoyo-data 只给 item_id，星级要从本地索引反推
    if index is not None:
        iid = _item_id(rec)
        e = index.find_id(iid) if iid else None
        if e:
            import re

            for t in (e.subtitle, *e.tags):
                m = re.search(r"(\d)\s*星", str(t))
                if m:
                    return int(m.group(1))
    return 0


def _item_id(rec: dict) -> str:
    for key in ("item_id", "id"):
        if rec.get(key) not in (None, ""):
            return str(rec[key])
    items = rec.get("reward_items") or []
    if items and isinstance(items[0], dict):
        return str(items[0].get("item_id") or items[0].get("id") or "")
    return ""


def _rec_name(rec: dict, index=None) -> str:
    for key in ("item_name", "name", "title"):
        if rec.get(key):
            return str(rec[key])
    items = rec.get("reward_items") or []
    if items and isinstance(items[0], dict):
        for key in ("item_name", "name"):
            if items[0].get(key):
                return str(items[0][key])
    iid = _item_id(rec)
    if iid and index is not None:
        e = index.find_id(iid)
        if e:
            return e.title
    return f"物品 {iid}" if iid else "未知"


# ---------------------------------------------------------------------- 统计
def summary(data: dict, index=None) -> dict:
    acc = data.get("account") or {}
    recs = _records(data)
    five = [r for r in recs if _stars(r, index) >= 5]
    prom = data.get("promilia") if isinstance(data.get("promilia"), dict) else {}
    shops = prom.get("shops") if isinstance(prom.get("shops"), list) else []
    inv = prom.get("inventory") if isinstance(prom.get("inventory"), list) else []
    chars = data.get("characters") or []

    server = acc.get("server_id") or acc.get("server") or ""
    if not server and acc.get("global_zone_id"):
        server = f"zone {acc['global_zone_id']}"
    return {
        "format": detect_format(data),
        "uid": str(acc.get("uid") or acc.get("player_id") or ""),
        "nickname": acc.get("nickname") or acc.get("name") or "",
        "level": acc.get("level") or acc.get("home_level") or "",
        "server": server,
        "exported_at": data.get("exported_at") or "",
        "gacha_total": len(recs),
        "gacha_five": len(five),
        "characters": len(chars),
        "items": len(inv),
        "shops": len(shops),
        "five_list": [_rec_name(r, index) for r in five[:8]],
        "verified": bool(acc.get("verified_from_current_official_session")),
    }


def text_summary(data: dict, index=None) -> str:
    s = summary(data, index)
    lines = ["【我的蓝色星原数据】"]
    head = s["nickname"] or "未命名"
    if s["uid"]:
        lines.append(f"· 账号：{head}（{s['uid']}）")
    else:
        lines.append(f"· 账号：{head}")
    if s["server"]:
        lines.append(f"· 区服：{s['server']}")
    if s["level"]:
        lines.append(f"· 等级：{s['level']}")
    lines.append(
        f"· 文件格式：{s['format']}"
        + ("（官方小助手导出）" if s["format"] == "lsxy-gacha" else "（wiki 导入协议）")
    )
    if s["exported_at"]:
        lines.append(f"· 导出时间：{str(s['exported_at'])[:19]}")
    if s["gacha_total"]:
        rate = s["gacha_five"] / s["gacha_total"] * 100
        lines.append(
            f"· 抽卡：{s['gacha_total']} 抽，五星 {s['gacha_five']}（{rate:.2f}%）"
        )
    else:
        lines.append("· 抽卡：无记录")
    if s["five_list"]:
        lines.append("· 五星：" + "、".join(s["five_list"]))
    if s["characters"]:
        lines.append(f"· 角色：{s['characters']} 位")
    if s["items"]:
        lines.append(f"· 库存：{s['items']} 条")
    if s["shops"]:
        lines.append(f"· 商店记录：{s['shops']} 条")
    if s["format"] == "lsxy-gacha":
        lines.append("\n提示：该文件只有抽卡记录，发「ap抽卡」看卡池统计。")
    else:
        lines.append("\n发「ap抽卡」看卡池统计。")
    return "\n".join(lines)


def text_gacha(data: dict, index=None) -> str:
    recs = _records(data)
    if not recs:
        return "这份 data.json 里没有抽卡记录。请确认导出时勾选了抽卡历史。"

    pools: dict[str, list[dict]] = {}
    for r in recs:
        key = str(
            r.get("pool_name") or r.get("pool_id") or r.get("gacha_type") or "未知卡池"
        )
        pools.setdefault(key, []).append(r)

    lines = [f"【抽卡统计】共 {len(recs)} 条"]
    for pool, items in sorted(pools.items(), key=lambda kv: -len(kv[1]))[:8]:
        five = [r for r in items if _stars(r, index) >= 5]
        rate = len(five) / len(items) * 100 if items else 0
        pity = _pity(items, index)
        tip = f"，距上次五星 {pity} 抽" if pity is not None else ""
        lines.append(
            f"· {truncate(pool, 16)}：{len(items)} 抽 / 五星 {len(five)}（{rate:.1f}%）{tip}"
        )

    stars: dict[int, int] = {}
    for r in recs:
        s_ = _stars(r, index)
        stars[s_] = stars.get(s_, 0) + 1
    dist = "，".join(f"{k}★×{v}" for k, v in sorted(stars.items(), reverse=True) if k)
    if dist:
        lines.append(f"\n星级分布：{dist}")

    latest = [r for r in recs if _stars(r, index) >= 5][-5:]
    if latest:
        lines.append(
            "最近五星：" + "、".join(_rec_name(r, index) for r in reversed(latest))
        )
    lines.append("\n本地解析，不上传、不参与排行。")
    return "\n".join(lines)


def _pity(recs: list[dict], index=None) -> int | None:
    for i, r in enumerate(reversed(recs)):
        if _stars(r, index) >= 5:
            return i
    return None


def shop_progress(data: dict) -> list[dict]:
    """家园商店购买进度，用于限购提醒里标注已买数量。"""
    prom = data.get("promilia") if isinstance(data.get("promilia"), dict) else data
    out = []
    for s in prom.get("shops") or []:
        if not isinstance(s, dict):
            continue
        out.append(
            {
                "id": s.get("offerId") or s.get("id"),
                "shop": s.get("shopId") or s.get("shop"),
                "bought": s.get("bought") or s.get("purchased") or 0,
                "limit": s.get("limit") or s.get("max") or 0,
            }
        )
    return out
