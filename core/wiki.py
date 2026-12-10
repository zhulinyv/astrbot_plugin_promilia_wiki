"""promilia.wiki 数据访问层。

站点是 Next.js 静态站，所有内容都以 gzip JSON 暴露：

    /content/v2/catalogs/{module}.json.gz
    /content/v2/details/{module}/{id}.json.gz

这里只做三件事：下载、解压、落盘缓存（失败时回落到随包的 catalogs）。
"""

from __future__ import annotations

import gzip
import json
import re
import time
from typing import Any

from . import paths
from .textutil import now_cst

try:  # AstrBot 自带 httpx；单独跑脚本时也能 import
    import httpx
except Exception:  # pragma: no cover
    httpx = None  # type: ignore

UA = "Mozilla/5.0 (compatible; astrbot-promilia-wiki/1.0; +https://promilia.wiki)"

CATALOG_TTL = 6 * 3600
DETAIL_TTL = 7 * 86400


class WikiError(RuntimeError):
    pass


class WikiClient:
    def __init__(
        self,
        base_url: str = "https://promilia.wiki",
        timeout: int = 20,
        debug: bool = False,
    ):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.debug = debug
        self._client = None
        self._catalog_mem: dict[str, dict] = {}
        self._detail_mem: dict[str, dict] = {}
        self.version: str | None = None

    # ------------------------------------------------------------------ 基础
    async def _cli(self):
        if self._client is None:
            if httpx is None:
                raise WikiError("缺少 httpx 依赖")
            self._client = httpx.AsyncClient(
                timeout=self.timeout,
                follow_redirects=True,
                headers={"User-Agent": UA, "Referer": self.base_url + "/"},
            )
        return self._client

    async def close(self) -> None:
        if self._client is not None:
            try:
                await self._client.aclose()
            finally:
                self._client = None

    async def _get(self, path: str) -> bytes:
        cli = await self._cli()
        url = path if path.startswith("http") else self.base_url + path
        last = None
        for attempt in range(3):
            try:
                r = await cli.get(url)
                if r.status_code == 404:
                    raise WikiError(f"未找到：{path}")
                r.raise_for_status()
                data = r.content
                if data[:2] == b"\x1f\x8b":  # 有些镜像会带上 Content-Encoding
                    data = gzip.decompress(data)
                return data
            except WikiError:
                raise
            except Exception as e:  # noqa: BLE001
                last = e
                if attempt < 2:
                    import asyncio

                    await asyncio.sleep(0.6 * (attempt + 1))
        raise WikiError(f"请求失败：{path}（{last}）")

    @staticmethod
    def _load_gz(raw: bytes) -> Any:
        import json

        if raw[:2] == b"\x1f\x8b":
            raw = gzip.decompress(raw)
        return json.loads(raw.decode("utf-8"))

    # ------------------------------------------------------------------ 目录
    async def catalog(self, module: str, force: bool = False) -> dict:
        if not force and module in self._catalog_mem:
            return self._catalog_mem[module]

        cache = paths.cache_dir() / f"catalog_{module}.json"
        if (
            not force
            and cache.exists()
            and time.time() - cache.stat().st_mtime < CATALOG_TTL
        ):
            try:
                data = self._load_gz(cache.read_bytes())
                self._catalog_mem[module] = data
                return data
            except Exception:
                cache.unlink(missing_ok=True)

        try:
            raw = await self._get(f"/content/v2/catalogs/{module}.json.gz")
            data = self._load_gz(raw)
            cache.write_bytes(
                __import__("json").dumps(data, ensure_ascii=False).encode("utf-8")
            )
        except Exception:
            # 回落到随包数据，保证断网可用
            bundled = paths.bundled(f"data/catalogs/{module}.json.gz")
            if bundled.exists():
                data = self._load_gz(bundled.read_bytes())
            else:
                raise
        self._catalog_mem[module] = data
        return data

    # ------------------------------------------------------------------ 详情
    async def detail(self, module: str, entity_id: str, force: bool = False) -> dict:
        key = f"{module}/{entity_id}"
        if not force and key in self._detail_mem:
            return self._detail_mem[key]

        cache = paths.cache_dir() / "details" / module / f"{entity_id}.json"
        if (
            not force
            and cache.exists()
            and time.time() - cache.stat().st_mtime < DETAIL_TTL
        ):
            try:
                data = self._load_gz(cache.read_bytes())
                self._detail_mem[key] = data
                return data
            except Exception:
                cache.unlink(missing_ok=True)

        raw = await self._get(f"/content/v2/details/{module}/{entity_id}.json.gz")
        data = self._load_gz(raw)
        try:
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_bytes(
                gzip.compress(
                    __import__("json").dumps(data, ensure_ascii=False).encode()
                )
            )
        except Exception:
            pass
        self._detail_mem[key] = data
        if len(self._detail_mem) > 64:
            self._detail_mem.pop(next(iter(self._detail_mem)))
        return data

    # ------------------------------------------------------------------ 版本
    async def wiki_version(self) -> str:
        if self.version:
            return self.version
        cached = paths.cache_dir() / "version.txt"
        if cached.exists() and time.time() - cached.stat().st_mtime < 86400:
            self.version = cached.read_text(encoding="utf-8").strip()
            return self.version
        try:
            import re

            html = (await self._get("/")).decode("utf-8", "ignore")
            m = re.search(r"国服公测\s*([0-9.]+)", html)
            self.version = m.group(1) if m else ""
            if self.version:
                cached.write_text(self.version, encoding="utf-8")
        except Exception:
            self.version = ""
        return self.version or "1.0.0.30"

    # ------------------------------------------------------------------ 商店
    async def shop_items(self, force: bool = False) -> list[dict]:
        """家园商店的限购商品（从 home 目录里筛），断网时回落到随包快照。"""
        try:
            return await self._shop_items(force=force)
        except Exception:
            cached = paths.read_json(paths.bundled("data/shops.json"), default={}) or {}
            return cached.get("items", [])

    async def _shop_items(self, force: bool = False) -> list[dict]:
        data = await self.catalog("home", force=force)
        out: list[dict] = []
        cycle_map = {"每日": "daily", "每周": "weekly", "每月": "monthly"}
        for it in data.get("items", []):
            if it.get("category") != "家园商店":
                continue
            facets = it.get("facets") or {}
            cycle_raw = (facets.get("限购周期") or ["未配周期"])[0]
            try:
                price = int(str((facets.get("硬币售价") or ["0"])[0]).replace(",", ""))
            except Exception:
                price = 0
            out.append(
                {
                    "id": it.get("id"),
                    "title": it.get("title"),
                    "subtitle": it.get("subtitle") or "",
                    "shop": (facets.get("店铺") or [""])[0],
                    "pay": (facets.get("支付资源") or [""])[0],
                    "price": price,
                    "cycle": cycle_map.get(cycle_raw, "none"),
                    "cycle_raw": cycle_raw,
                    "unlock": (facets.get("解锁等级") or [""])[0],
                    "image": (it.get("image") or {}).get("url", ""),
                    "href": it.get("href", ""),
                }
            )
        return out

    async def market_quotes(self) -> dict:
        """收购行情：优先用站点接口 /api/home/v1/market，失败再退回解析 HTML。"""
        try:
            raw = await self._get("/api/home/v1/market")
            data = json.loads(raw.decode("utf-8"))
            snap = data.get("snapshot") or {}
            prices = snap.get("prices") or []
            if prices:
                return self._group_market(data, snap, prices)
        except Exception:
            pass
        return await self._market_from_html()

    @staticmethod
    def _group_market(data: dict, snap: dict, prices: list) -> dict:
        qual = ("普通", "优质", "卓越", "完美", "臻品")
        groups: dict[str, dict] = {}
        for p in prices:
            name = str(p.get("name") or "")
            q, base = "", name
            for qq in qual:
                if name.startswith(qq):
                    q, base = qq, name[len(qq) :]
                    break
            g = groups.setdefault(
                base, {"name": base, "grades": 0, "tiers": [], "ids": []}
            )
            pct = p.get("marketPercent")
            pct_s = (
                f"+{pct}%"
                if isinstance(pct, (int, float)) and pct > 0
                else (f"{pct}%" if pct is not None else "")
            )
            g["tiers"].append(
                {
                    "q": q or "—",
                    "pct": pct_s,
                    "base": str(p.get("basePrice", "")),
                    "after": str(p.get("calculatedPrice", "")),
                }
            )
            g["grades"] = len(g["tiers"])
            if p.get("itemId"):
                g["ids"].append(str(p["itemId"]))

        status = str(data.get("status") or "")
        source = str(snap.get("source") or "")
        pct0 = next(
            (t["pct"] for g in groups.values() for t in g["tiers"] if t["pct"]), ""
        )
        event = snap.get("todayEvent") or ""
        if source == "previous_day_forecast" or status == "estimated":
            headline = (
                f"{event} · 按昨日预告估算 {pct0}"
                if event
                else f"按昨日预告估算 {pct0}"
            )
        elif status == "fallback":
            headline = f"{event} · 降级快照" if event else "降级快照"
        else:
            headline = f"{event} · 今日收购行情" if event else "今日收购行情"
        return {
            "empty": not groups,
            "items": list(groups.values()),
            "headline": headline,
            "percent": pct0,
            "date": snap.get("date") or "",
            "status": status,
        }

    async def _market_from_html(self) -> dict:
        html = (await self._get("/market/quotes")).decode("utf-8", "ignore")
        if "个品质" not in html:
            return {"empty": True, "items": [], "headline": "", "percent": ""}
        body = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", html, flags=re.S)
        text = re.sub(r"<[^>]+>", "\n", body)
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        qual = ("普通", "优质", "卓越", "完美", "臻品")
        items: list[dict] = []
        headline = ""
        for i, ln in enumerate(lines):
            if ("按昨日预告估算" in ln or "预估" in ln) and not headline:
                headline = ln
            m = re.fullmatch(r"(\d+)\s*个品质", ln)
            if m:
                name = lines[i - 1] if i else ""
                items.append(
                    {"name": name, "grades": int(m.group(1)), "tiers": [], "ids": []}
                )
                continue
            if ln in qual and items:
                pct, prices = "", ""
                for j in range(i + 1, min(i + 4, len(lines))):
                    if re.fullmatch(r"[+\-]\d+%", lines[j]):
                        pct = lines[j]
                    if "→" in lines[j]:
                        prices = lines[j]
                if prices:
                    a, b = [x.strip() for x in prices.split("→", 1)]
                    items[-1]["tiers"].append(
                        {"q": ln, "pct": pct, "base": a, "after": b}
                    )
        pct0 = items[0]["tiers"][0]["pct"] if items and items[0]["tiers"] else ""
        return {
            "empty": not items,
            "items": items,
            "headline": headline,
            "percent": pct0,
        }

    async def market_today_text(self) -> str:
        q = await self.market_quotes()
        if q.get("empty"):
            return ""
        lines = [q.get("headline", "")]
        for it in q["items"]:
            lines.append(it["name"])
            for t in it["tiers"]:
                lines.append(f"{t['q']} {t['pct']} {t['base']}→{t['after']}")
        return "\n".join(x for x in lines if x)

    async def ping(self) -> tuple[bool, str]:
        try:
            v = await self.wiki_version()
            return True, v
        except Exception as e:  # noqa: BLE001
            return False, str(e)

    def stamp(self) -> str:
        return now_cst().isoformat(timespec="seconds")
