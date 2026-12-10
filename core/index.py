"""本地索引：加载 data/index.json，提供搜索、筛选、分组。"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Iterable

from . import paths
from .aliasbook import MODULES, NICKNAMES
from .textutil import norm_key


@dataclass
class Entry:
    module: str
    id: str
    title: str
    subtitle: str = ""
    category: str = ""
    tags: tuple[str, ...] = ()
    image: str = ""
    summary: str = ""
    facets: dict[str, list[str]] = field(default_factory=dict)

    @property
    def key(self) -> str:
        return f"{self.module}:{self.id}"

    @property
    def module_name(self) -> str:
        return MODULES.get(self.module, (self.module, self.module, ()))[0]

    @property
    def href(self) -> str:
        return f"/{self.module}/{self.id}"

    def to_card(self) -> dict:
        return {
            "name": self.title,
            "sub": self.subtitle or self.category,
            "id": self.id,
            "img": self.image,
        }


class WikiIndex:
    """索引常驻内存；约 3600 条，加载耗时 ~50ms。"""

    def __init__(self) -> None:
        self.entries: list[Entry] = []
        self.by_id: dict[str, Entry] = {}
        self.by_any_id: dict[str, list[Entry]] = {}
        self.by_title: dict[str, list[Entry]] = {}
        self.by_module: dict[str, list[Entry]] = {}
        self.modules: dict[str, dict] = {}
        self.generated_at: str = ""
        self.wiki_version: str = ""
        self._pinyin: dict[str, str] = {}
        self._pinyin_initials: dict[str, str] = {}
        self._loaded = False

    # ------------------------------------------------------------------ 载入
    def load(self, force: bool = False) -> "WikiIndex":
        if self._loaded and not force:
            return self
        path = paths.bundled("data/index.json")
        data = paths.read_json(path, default=None)
        if not data:
            raise RuntimeError("缺少 data/index.json，请先运行 scripts/build_data.py")

        self.modules = data.get("modules", {})
        self.generated_at = data.get("generated_at", "")
        self.wiki_version = data.get("wiki_version", "")
        self.entries = []
        self.by_id.clear()
        self.by_any_id.clear()
        self.by_title.clear()
        self.by_module.clear()
        for row in data.get("entries", []):
            if len(row) < 8:
                continue
            module, eid, title, subtitle, category, tags, image, summary = row[:8]
            facets = row[8] if len(row) > 8 and isinstance(row[8], dict) else {}
            e = Entry(
                module=module,
                id=str(eid),
                title=title,
                subtitle=subtitle or "",
                category=category or "",
                tags=tuple(tags or ()),
                image=image or "",
                summary=summary or "",
                facets=facets,
            )
            self.entries.append(e)
            self.by_id[e.key] = e
            self.by_any_id.setdefault(e.id, []).append(e)
            self.by_module.setdefault(e.module, []).append(e)
            self.by_title.setdefault(norm_key(e.title), []).append(e)
        self._loaded = True
        return self

    # ------------------------------------------------------------------ 音码
    def _build_pinyin(self) -> None:
        if self._pinyin:
            return
        try:
            from pypinyin import Style, lazy_pinyin

            for e in self.entries:
                full = "".join(lazy_pinyin(e.title))
                ini = "".join(lazy_pinyin(e.title, style=Style.FIRST_LETTER))
                self._pinyin[e.key] = full.lower()
                self._pinyin_initials[e.key] = ini.lower()
        except Exception:
            # 没装 pypinyin 就退化：只记录首字母（英文名仍然可搜）
            for e in self.entries:
                ini = "".join(c for c in e.title if c.isascii()).lower()
                self._pinyin[e.key] = ""
                self._pinyin_initials[e.key] = ini

    # ------------------------------------------------------------------ 查询
    def get(self, module: str, entity_id: str) -> Entry | None:
        return self.by_id.get(f"{module}:{entity_id}")

    def find_title(self, title: str) -> Entry | None:
        hits = self.by_title.get(norm_key(title)) or []
        return hits[0] if hits else None

    def find_id(self, entity_id: str) -> Entry | None:
        """按纯 id 找条目（不知道模块时用），主模块优先。"""
        arr = self.by_any_id.get(str(entity_id)) or []
        if not arr:
            return None
        for mod in ("hero", "pet", "equipment", "soulessence", "items", "food"):
            for e in arr:
                if e.module == mod:
                    return e
        return arr[0]

    def search(
        self, query: str, module: str | None = None, limit: int = 10
    ) -> list[Entry]:
        q = norm_key(query)
        if not q:
            return []
        pool: Iterable[Entry] = (
            self.by_module.get(module, []) if module else self.entries
        )

        # 昵称直通
        nick = NICKNAMES.get(query.strip()) or NICKNAMES.get(q)
        if nick:
            e = self.by_id.get(nick)
            if e and (module is None or e.module == module):
                return [e]

        scored: list[tuple[float, Entry]] = []
        self._build_pinyin()
        for e in pool:
            s = 0.0
            t = norm_key(e.title)
            if t == q:
                s = 100
            elif t.startswith(q):
                s = 88
            elif q in t:
                s = 78
            elif t in q:
                s = 72
            else:
                py = self._pinyin.get(e.key, "")
                ini = self._pinyin_initials.get(e.key, "")
                if py and (py == q or py.startswith(q)):
                    s = 70
                elif ini and ini == q:
                    s = 66
                elif ini and ini.startswith(q) and len(q) >= 2:
                    s = 60
                elif q in norm_key(e.subtitle) or q in norm_key(e.category):
                    s = 45
                elif any(q in norm_key(x) for x in e.tags):
                    s = 40
                elif q in norm_key(e.summary):
                    s = 32
            if s:
                # 同名时优先角色/奇波等主模块
                if e.module in ("hero", "pet", "equipment", "soulessence"):
                    s += 1.5
                scored.append((s, e))

        if not scored and len(q) >= 2:
            try:
                from rapidfuzz import fuzz

                for e in pool:
                    r = fuzz.partial_ratio(q, norm_key(e.title))
                    if r >= 72:
                        scored.append((r * 0.5, e))
            except Exception:
                pass

        scored.sort(key=lambda x: (-x[0], len(x[1].title), x[1].title))
        out: list[Entry] = []
        seen = set()
        for _s, e in scored:
            if e.key in seen:
                continue
            seen.add(e.key)
            out.append(e)
            if len(out) >= limit:
                break
        return out

    def filter_entries(
        self,
        module: str,
        *,
        facet: tuple[str, str] | None = None,
        text: str = "",
        limit: int = 5000,
    ) -> list[Entry]:
        out = []
        for e in self.by_module.get(module, []):
            if facet:
                dim, val = facet
                if dim == "分类":
                    if norm_key(e.category) != norm_key(val):
                        continue
                else:
                    vals = [norm_key(v) for v in (e.facets.get(dim) or [])]
                    if norm_key(val) not in vals:
                        continue
            if text:
                t = norm_key(text)
                blob = norm_key(" ".join([e.title, e.subtitle, e.category, *e.tags]))
                if t not in blob:
                    continue
            out.append(e)
            if len(out) >= limit:
                break
        return out

    def facet_of(self, module: str, value: str) -> tuple[str, str] | None:
        """判断一个词属于哪个 facet 维度（或直接是分类名）。

        返回 ("分类", x) 表示按 category 过滤，其余为 facets 维度。
        """
        nv = norm_key(value)
        if not nv:
            return None
        mod = self.modules.get(module, {})
        facets = mod.get("facets") or {}
        # 1) facet 精确命中
        for dim, vals in facets.items():
            if nv in [norm_key(v) for v in vals]:
                # 与分类同名的值优先按分类走（例如 pet 的「火」类别按元素更细）
                return dim, value
        # 2) 分类名精确命中
        for cat in mod.get("categories") or []:
            if isinstance(cat, (list, tuple)) and cat and nv == norm_key(cat[0]):
                return "分类", str(cat[0])
        # 3) 长词才允许模糊，避免「商店」误命中「栗栗花商店-种子商店」
        if len(nv) >= 3:
            for dim, vals in facets.items():
                for v in vals:
                    if nv in norm_key(v):
                        return dim, v
        return None

    def module_meta(self, module: str) -> dict:
        meta = self.modules.get(module) or {}
        if meta:
            return meta
        return {
            "name": MODULES.get(module, (module,))[0],
            "icon": module,
            "count": len(self.by_module.get(module, [])),
            "categories": [],
            "facets": {},
        }

    def groups_by_category(self, module: str, entries: list[Entry]) -> list[dict]:
        buckets: dict[str, list[Entry]] = {}
        for e in entries:
            buckets.setdefault(e.category or "其他", []).append(e)
        return [
            {"name": k, "items": [x.to_card() for x in v]} for k, v in buckets.items()
        ]

    def count(self, module: str) -> int:
        return len(self.by_module.get(module, []))

    def stats(self) -> dict[str, Any]:
        return {
            "entries": len(self.entries),
            "modules": {k: len(v) for k, v in self.by_module.items()},
            "generated_at": self.generated_at,
            "wiki_version": self.wiki_version,
            "loaded_ms": int((time.time()) * 1000),
        }


_INDEX: WikiIndex | None = None


def get_index() -> WikiIndex:
    global _INDEX
    if _INDEX is None:
        _INDEX = WikiIndex().load()
    return _INDEX
