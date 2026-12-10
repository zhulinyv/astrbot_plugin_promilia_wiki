"""内置别名表。

这里是「人工维护」的一层：模块名、动作词、常用昵称。
真实条目名由 index 自动收录，昵称只补那些玩家习惯叫法。
"""

from __future__ import annotations

from typing import Iterable

from .textutil import norm_key, norm_key_map

# module -> (中文名, 图标 key, 别名)
MODULES: dict[str, tuple[str, str, tuple[str, ...]]] = {
    "hero": ("角色", "hero", ("角色", "英雄", "人物", "干员", "星临者")),
    "pet": ("奇波", "pet", ("奇波", "宠物", "精灵", "召唤兽", "宝宝")),
    "equipment": ("装备", "weapon", ("装备", "武器", "防具", "饰品", "配件")),
    "soulessence": ("灵子", "soulessence", ("灵子", "魂", "灵子石", "灵魂")),
    "items": ("物品", "items", ("物品", "道具", "材料", "素材", "货币")),
    "vehicle": ("载具", "vehicle", ("载具", "坐骑", "座驾", "飞行器")),
    "food": ("料理", "food", ("料理", "食物", "食谱", "烹饪", "菜谱")),
    "achievement": ("成就", "achievement", ("成就", "奖杯", "奖章")),
    "home": ("家园", "home", ("家园", "宅邸", "建造", "宿舍")),
    "reading": ("阅读物", "reading", ("阅读物", "书籍", "书", "读物", "文档")),
    "dungeon": ("副本", "dungeon", ("副本", "关卡", "地下城", "试炼")),
    "abyss": ("日渡尘影", "abyss", ("日渡尘影", "深渊", "圜影", "尘影")),
    "kiboduel": ("奇波对决", "kiboduel", ("奇波对决", "对决", "卡牌", "牌局")),
    "guide": ("教程", "guide", ("教程", "指南", "教学", "玩法")),
    "task": ("剧情", "task", ("剧情", "任务", "主线", "支线")),
    "enemy": ("敌人", "enemy", ("敌人", "怪物", "boss", "首领", "精英")),
}

MODULE_ORDER: list[str] = [
    "hero",
    "pet",
    "equipment",
    "soulessence",
    "items",
    "food",
    "home",
    "achievement",
    "dungeon",
    "abyss",
    "kiboduel",
    "enemy",
    "vehicle",
    "reading",
    "guide",
    "task",
]

ACTION_DETAIL = (
    "攻略",
    "图鉴",
    "详情",
    "资料",
    "查询",
    "查",
    "介绍",
    "wiki",
    "面板",
    "属性",
)
ACTION_LIST = ("列表", "全部", "一览", "清单")
ACTION_SKILL = ("技能", "天赋")
ACTION_VOICE = ("语音", "台词")

GLOBAL = {
    "help": ("帮助", "help", "菜单", "menu", "指令", "功能", "说明", "?"),
    "categories": ("图鉴", "分类", "目录", "全部图鉴", "总览"),
    "shop": ("商店", "限购", "刷新", "采购", "商品", "集市"),
    "subscribe": ("订阅", "提醒", "推送", "关注"),
    "sublist": ("订阅列表", "我的订阅", "订阅查询"),
    "unsub": ("取消订阅", "退订", "取消提醒"),
    "import": ("导入", "上传"),
    "me": ("我的", "我的数据", "账号", "个人信息"),
    "gacha": ("抽卡", "抽卡记录", "记录"),
    "update": ("更新数据", "同步数据", "刷新数据", "更新", "同步"),
    "pack": ("资源包", "图片包", "下载图片"),
    "about": ("关于", "版本", "状态"),
}

# 玩家常用昵称 -> "module:id"
NICKNAMES: dict[str, str] = {
    "阿比": "hero:107003",
    "寒悠悠": "hero:101003",
    "忒拉拉": "hero:108001",
    "米砂": "hero:107002",
    "西芙莉雅": "hero:107001",
    "小芽狐": "pet:500258",
}


def _build_index() -> dict[str, list[tuple[str, str]]]:
    """别名 -> [(kind, value)]，按长度降序匹配。"""
    table: dict[str, list[tuple[str, str]]] = {}

    def add(alias: str, kind: str, value: str) -> None:
        k = norm_key(alias)
        if not k:
            return
        table.setdefault(k, []).append((kind, value))

    for mod, (name, _icon, aliases) in MODULES.items():
        for a in (name, *aliases):
            add(a, "module", mod)
    for key, aliases in GLOBAL.items():
        for a in aliases:
            add(a, "global", key)
    for a in ACTION_DETAIL:
        add(a, "action", "detail")
    for a in ACTION_LIST:
        add(a, "action", "list")
    for a in ACTION_SKILL:
        add(a, "action", "skill")
    for a in ACTION_VOICE:
        add(a, "action", "voice")
    return table


ALIAS_TABLE = _build_index()
ALIAS_KEYS = sorted(ALIAS_TABLE.keys(), key=len, reverse=True)


def lookup_exact(text: str) -> list[tuple[str, str]]:
    return ALIAS_TABLE.get(norm_key(text), [])


def match_prefix(text: str) -> tuple[str, list[tuple[str, str]]] | None:
    """在原文开头匹配最长别名，返回 (剩余原文, 命中项)。"""
    nk, idx = norm_key_map(text)
    if not nk:
        return None
    for alias in ALIAS_KEYS:
        if nk.startswith(alias):
            return text[idx[len(alias) - 1] + 1 :], ALIAS_TABLE[alias]
    return None


def match_suffix(text: str) -> tuple[str, list[tuple[str, str]]] | None:
    """在原文结尾匹配最长别名，返回 (剩余原文, 命中项)。"""
    nk, idx = norm_key_map(text)
    if not nk:
        return None
    for alias in ALIAS_KEYS:
        if nk.endswith(alias) and len(nk) > len(alias):
            start = idx[len(nk) - len(alias)]
            return text[:start], ALIAS_TABLE[alias]
    return None


def module_name(mod: str) -> str:
    return MODULES.get(mod, (mod, mod, ()))[0]


def all_aliases_of(kind: str) -> Iterable[tuple[str, str]]:
    for alias, items in ALIAS_TABLE.items():
        for k, v in items:
            if k == kind:
                yield alias, v
