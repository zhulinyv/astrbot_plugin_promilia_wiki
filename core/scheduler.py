"""定时任务：家园商店刷新 + 收购行情（涨价货物）变动。

只有两种订阅，和 wiki 首页的两块内容对应：

- ``shop``   家园商店限购刷新（每日 04:00，周/月商品同日刷新）
- ``market`` 收购行情，价格或预告变化时推送

AstrBot 没有 cron 扩展点，用 asyncio 后台循环：每分钟醒来一次判断是否跨过刷新时刻。
订阅关系落盘，重启不丢。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from datetime import datetime
from typing import Awaitable, Callable

from . import paths
from .textutil import now_cst

KINDS = {"shop": "家园商店", "market": "涨价货物"}
REFRESH_HOUR = 4


class Subscriptions:
    def __init__(self) -> None:
        self.path = paths.data_dir() / "subscriptions.json"
        raw = paths.read_json(self.path, default={}) or {}
        self.subs: dict[str, dict] = raw.get("subs", {})
        self.fired: dict[str, str] = raw.get("fired", {})
        self.market_hash: str = raw.get("market_hash", "")
        self.market_text: str = raw.get("market_text", "")
        self.labels: dict[str, str] = raw.get("labels", {})
        self._migrate()

    def _migrate(self) -> None:
        """兼容旧版按周期/单品订阅的数据。"""
        for _umo, d in list(self.subs.items()):
            if "shop" not in d:
                d["shop"] = bool(d.get("shops"))
            d.pop("shops", None)
            d.pop("prices", None)
            d.setdefault("market", False)

    def save(self) -> None:
        paths.write_json(
            self.path,
            {
                "subs": self.subs,
                "fired": self.fired,
                "market_hash": self.market_hash,
                "market_text": self.market_text,
                "labels": self.labels,
                "updated_at": now_cst().isoformat(timespec="seconds"),
            },
        )

    # ------------------------------------------------------------------ 增删
    def enable(self, umo: str, kind: str, label: str = "") -> bool:
        d = self.subs.setdefault(umo, {"shop": False, "market": False})
        d.setdefault("shop", False)
        d.setdefault("market", False)
        if label:
            self.labels[umo] = label
        if d.get(kind):
            return False
        d[kind] = True
        self.save()
        return True

    def disable(self, umo: str, kind: str) -> bool:
        d = self.subs.get(umo)
        if not d or not d.get(kind):
            return False
        d[kind] = False
        if not d.get("shop") and not d.get("market"):
            self.subs.pop(umo, None)
        self.save()
        return True

    def remove_all(self, umo: str) -> bool:
        if umo not in self.subs:
            return False
        self.subs.pop(umo, None)
        self.save()
        return True

    def list_of(self, umo: str) -> dict:
        return self.subs.get(umo, {"shop": False, "market": False})

    def targets(self, kind: str) -> list[str]:
        return [u for u, d in self.subs.items() if d.get(kind)]

    def all_subs(self) -> dict[str, dict]:
        return self.subs

    # ------------------------------------------------------------------ 标记
    def mark_fired(self, key: str) -> bool:
        today = now_cst().strftime("%Y-%m-%d")
        if self.fired.get(key, "")[:10] == today:
            return False
        self.fired[key] = now_cst().isoformat(timespec="seconds")
        if len(self.fired) > 40:
            for k in sorted(self.fired, key=lambda x: self.fired[x])[
                : len(self.fired) - 40
            ]:
                self.fired.pop(k, None)
        self.save()
        return True


class Scheduler:
    def __init__(
        self,
        client,
        config: dict,
        send: Callable[[str, str], Awaitable[None]],
        log=None,
        store: "Subscriptions | None" = None,
        push_card=None,
    ) -> None:
        self.client = client
        self.config = config
        self.send = send
        self.push_card = push_card
        self.log = log
        self.store = store or Subscriptions()
        self._task: asyncio.Task | None = None
        self._stop = asyncio.Event()

    async def start(self) -> None:
        if self._task and not self._task.done():
            return
        self._stop.clear()
        self._task = asyncio.create_task(self._loop(), name="promilia-wiki-scheduler")
        self._info("定时任务已启动")

    async def stop(self) -> None:
        self._stop.set()
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except Exception:
                pass
            self._task = None

    def _info(self, msg: str) -> None:
        if self.log:
            self.log.info(f"[promilia-wiki] {msg}")

    async def _loop(self) -> None:
        await asyncio.sleep(8)
        while not self._stop.is_set():
            try:
                await self._tick()
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001
                if self.log:
                    self.log.warning(f"[promilia-wiki] 定时任务异常：{e}")
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=60)
            except asyncio.TimeoutError:
                pass

    async def _tick(self) -> None:
        now = now_cst()
        if now.hour < REFRESH_HOUR:
            return
        day = now.strftime("%Y%m%d")
        if self.store.targets("shop") and self.store.mark_fired(f"shop:{day}"):
            await self._push_shop(now)
        if (
            now.hour >= REFRESH_HOUR
            and now.minute >= 5
            and self.store.targets("market")
        ):
            await self._check_market()

    # ------------------------------------------------------------------ 商店
    async def _push_shop(self, now: datetime) -> None:
        try:
            items = await self.client.shop_items()
        except Exception as e:  # noqa: BLE001
            self._info(f"拉取商店失败：{e}")
            return
        buckets: dict[str, list[dict]] = {}
        for it in items:
            buckets.setdefault(it.get("cycle") or "none", []).append(it)

        lines = ["【家园商店刷新】", f"· {now.strftime('%m-%d')} 04:00 已刷新"]
        for key, name in (("daily", "每日"), ("weekly", "每周"), ("monthly", "每月")):
            arr = buckets.get(key) or []
            if not arr:
                continue
            names = "、".join(i.get("title", "") for i in arr[:6])
            more = f" 等 {len(arr)} 件" if len(arr) > 6 else f"（{len(arr)} 件）"
            lines.append(f"· {name}：{names}{more}")
        lines.append("\n发送 ap商店 查看完整限购。")
        text = "\n".join(lines)
        for umo in self.store.targets("shop"):
            try:
                if self.push_card:
                    await self.push_card(umo, "shop", items, text)
                else:
                    await self.send(umo, text)
            except Exception as e:  # noqa: BLE001
                self._info(f"推送失败 {umo}: {e}")

    # ------------------------------------------------------------------ 行情
    async def _check_market(self) -> None:
        try:
            quotes = await self.client.market_quotes()
        except Exception as e:  # noqa: BLE001
            self._info(f"拉取行情失败：{e}")
            return
        if quotes.get("empty"):
            return
        h = hashlib.sha1(
            json.dumps(quotes, ensure_ascii=False, sort_keys=True).encode("utf-8")
        ).hexdigest()
        if h == self.store.market_hash:
            return
        self.store.market_hash = h
        self.store.save()

        lines = [quotes.get("headline", "")]
        for it in quotes.get("items", [])[:6]:
            for t in it.get("tiers", [])[:6]:
                lines.append(f"{it['name']} {t['q']} {t['pct']} {t['base']}→{t['after']}")
        text = "\n".join(x for x in lines if x)
        for umo in self.store.targets("market"):
            try:
                if self.push_card:
                    await self.push_card(umo, "market", quotes, text)
                else:
                    await self.send(umo, text)
            except Exception as e:  # noqa: BLE001
                self._info(f"推送失败 {umo}: {e}")
