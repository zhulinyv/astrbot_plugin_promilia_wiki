"""把「ap……」后面的自然语言拆成结构化指令。

设计目标：玩家想到什么就打什么，不要逼他们记语法。
    ap阿比 / ap阿比攻略 / ap阿比图鉴      -> 同一个详情
    ap角色 / ap角色 5星 / ap奇波 火        -> 分类列表 + 筛选
    ap商店 / ap订阅 每周 / ap订阅 金麦种子  -> 功能指令
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import aliasbook
from .index import WikiIndex
from .textutil import clean_query, norm_key

GLOBAL_KIND = {
    "help": "help",
    "categories": "categories",
    "shop": "shop",
    "subscribe": "subscribe",
    "sublist": "sublist",
    "unsub": "unsub",
    "import": "import",
    "me": "me",
    "gacha": "gacha",
    "update": "update",
    "pack": "pack",
    "about": "about",
}


@dataclass
class Cmd:
    kind: str
    module: str | None = None
    query: str = ""
    args: list[str] = field(default_factory=list)
    facet: tuple[str, str] | None = None
    section: str | None = None
    page: int = 1
    raw: str = ""

    def __str__(self) -> str:  # 便于调试日志
        return f"Cmd({self.kind},m={self.module},q={self.query!r},a={self.args},f={self.facet})"


def _split(text: str) -> list[str]:
    parts = re.split(r"[\s,，、+＋/|]+", text.strip())
    return [p for p in parts if p]


def parse(text: str, index: WikiIndex) -> Cmd:
    raw = text
    text = clean_query(text)
    if not text:
        return Cmd("help", raw=raw)

    # 0) 行情（涨价货物）
    nm = norm_key(text)
    if nm.startswith(("涨价货物", "今日涨价货物", "收购行情", "行情", "涨价")):
        tail = re.sub(r"^(今日)?(涨价货物|收购行情|行情|涨价)", "", nm)
        page = int(tail) if tail.isdigit() and int(tail) > 0 else 1
        return Cmd("market", page=page, raw=raw)

    # 1) 全局精确命中
    hits = aliasbook.lookup_exact(text)
    for kind, value in hits:
        if kind == "global":
            k = GLOBAL_KIND.get(value, "help")
            if k == "subscribe":
                return Cmd("subscribe", args=[], raw=raw)
            return Cmd(k, raw=raw)

    # 2) 「全局指令 + 参数」开头匹配：ap商店 种子 / ap订阅 每周
    m = aliasbook.match_prefix(text)
    if m:
        rest, items = m
        gl = next((v for k, v in items if k == "global"), None)
        if gl:
            kind = GLOBAL_KIND.get(gl, "help")
            args = _split(rest)
            return Cmd(kind, args=args, query=" ".join(args), raw=raw)
        mod = next((v for k, v in items if k == "module"), None)
        if mod:
            return _parse_module(mod, rest.strip(), raw, index)

    # 3) 「实体 + 动作」结尾匹配
    m2 = aliasbook.match_suffix(text)
    if m2:
        head, items = m2
        action = next((v for k, v in items if k == "action"), None)
        if action == "detail" and head.strip():
            return Cmd("detail", query=head.strip(), raw=raw)
        if action in ("skill", "voice") and head.strip():
            return Cmd("detail", query=head.strip(), section=action, raw=raw)
        if action == "list" and head.strip():
            return _parse_module_like(head.strip(), raw, index)

    # 4) 全库搜索
    return Cmd("detail", query=text, raw=raw)


def _parse_module(module: str, rest: str, raw: str, index: WikiIndex) -> Cmd:
    if not rest:
        return Cmd("module_list", module=module, raw=raw)

    # 去掉结尾的动作词：ap角色列表 / ap奇波图鉴
    m2 = aliasbook.match_suffix(rest)
    if m2:
        head, items = m2
        action = next((v for k, v in items if k == "action"), None)
        if action in ("detail", "list", "skill", "voice"):
            rest = head.strip()
            if not rest:
                return Cmd("module_list", module=module, raw=raw)
            if action in ("skill", "voice"):
                return Cmd("detail", module=module, query=rest, section=action, raw=raw)
            if action == "detail":
                return Cmd("detail", module=module, query=rest, raw=raw)

    tokens = _split(rest)
    facet = None
    page = 1
    leftover: list[str] = []
    for tok in tokens:
        # 纯数字 = 翻页（ap奇波 2）
        if tok.isdigit() and 1 <= int(tok) <= 99 and not leftover:
            page = int(tok)
            continue
        if "=" in tok or ":" in tok:
            parts = re.split(r"[=:]", tok, maxsplit=1)
            if len(parts) == 2 and parts[0].strip() and parts[1].strip():
                facet = (parts[0].strip(), parts[1].strip())
                continue
        if facet is None:
            f = index.facet_of(module, tok)
            if f:
                facet = f
                continue
        leftover.append(tok)

    query = " ".join(leftover).strip()
    if not query:
        return Cmd("module_list", module=module, facet=facet, page=page, raw=raw)

    # 模块内优先当实体查；查不到就退化成列表筛选
    found = index.search(query, module=module, limit=5)
    if found and _is_confident(found[0], query):
        return Cmd("detail", module=module, query=query, facet=facet, raw=raw)
    return Cmd(
        "module_list", module=module, facet=facet, query=query, page=page, raw=raw
    )


def _parse_module_like(text: str, raw: str, index: WikiIndex) -> Cmd:
    found = index.search(text, limit=5)
    if found:
        return Cmd("detail", query=text, raw=raw)
    return Cmd("module_list", module=None, query=text, raw=raw)


def _is_confident(entry, query: str) -> bool:
    """只在标题层面命中时才算「这就是用户要找的条目」。

    副标题/分类里出现关键词（例如「商店」）不算，交给列表筛选更合适。
    """
    q = norm_key(query)
    t = norm_key(entry.title)
    if not q:
        return False
    return q == t or t.startswith(q) or (len(q) >= 2 and q in t)


def looks_like_ap_command(rest: str) -> bool:
    """避免把 "apple 好吃" 之类的普通聊天当成指令。"""
    r = rest.strip()
    if not r:
        return True
    if re.search(r"[\u4e00-\u9fff]", r):
        return True
    head = re.split(r"[\s]+", r)[0].lower()
    known = {
        a
        for a, items in aliasbook.ALIAS_TABLE.items()
        if any(k == "global" for k, _ in items)
    }
    if head in known:
        return True
    # 纯英文长单词（>8 且不命中别名）大概率不是指令
    return len(head) <= 8 and r.isascii()
