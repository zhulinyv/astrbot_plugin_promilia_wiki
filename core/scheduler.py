"""定时任务：商店限购刷新提醒 + 商品价格变动提醒。

AstrBot 没有官方的 cron 扩展点，这里用 asyncio 后台循环实现：
每 60 秒醒来一次，判断是否跨过了刷新时刻；价格巡检按配置的小时间隔跑。
订阅关系存在 data/plugin_data 下，重启不丢。
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from typing import Awaitable, Callable

from . import paths
from .textutil import fmt_dt, now_cst

CYCLES = {
    "daily": ("每日", 4, 0),
    "weekly": ("每周", 4, 0),
    "monthly": ("每月", 4, 0),
}


def _prev_daily(now: datetime) -> datetime:
    t = now.replace(hour=4, minute=0, second=0, microsecond=0)
    return t if t <= now else t - timedelta(days=1)


def _prev_weekly(now: datetime) -> datetime:
    t = now.replace(hour=4, minute=0, second=0, microsecond=0)
    t -= timedelta(days=(now.weekday() - 0) % 7)
    if t > now:
        t -= timedelta(days=7)
    return t


def _prev_monthly(now: datetime) -> datetime:
    t = now.replace(day=1, hour=4, minute=0, second=0, microsecond=0)
    if t > now:
        t = (t - timedelta(days=1)).replace(
            day=1, hour=4, minute=0, second=0, microsecond=0
        )
    return t


class Subscriptions:
    def __init__(self) -> None:
        self.path = paths.data_dir() / "subscriptions.json"
        raw = paths.read_json(self.path, default={}) or {}
        self.subs: dict[str, dict] = raw.get("subs", {})
        self.fired: dict[str, str] = raw.get("fired", {})
        self.prices: dict[str, int] = raw.get("prices", {})
        self.last_price_check: str = raw.get("last_price_check", "")
        self.labels: dict[str, str] = raw.get("labels", {})

    def save(self) -> None:
        paths.write_json(
            self.path,
            {
                "subs": self.subs,
                "fired": self.fired,
                "prices": self.prices,
                "last_price_check": self.last_price_check,
                "labels": self.labels,
                "updated_at": now_cst().isoformat(timespec="seconds"),
            },
        )

    # ------------------------------------------------------------------ 增删
    def _ensure(self, umo: str, label: str = "") -> dict:
        d = self.subs.setdefault(umo, {"shops": [], "prices": {}})
        d.setdefault("shops", [])
        d.setdefault("prices", {})
        if label:
            self.labels[umo] = label
        return d

    def add_shop(self, umo: str, cycle: str, label: str = "") -> bool:
        d = self._ensure(umo, label)
        if cycle in d["shops"]:
            return False
        d["shops"].append(cycle)
        self.save()
        return True

    def add_price(self, umo: str, item_id: str, price: int, label: str = "") -> str:
        d = self._ensure(umo, label)
        if item_id in d["prices"]:
            return "exists"
        d["prices"][item_id] = price
        self.save()
        return "ok"

    def remove(self, umo: str, target: str) -> bool:
        d = self.subs.get(umo)
        if not d:
            return False
        changed = False
        if target in ("all", "全部"):
            self.subs.pop(umo, None)
            changed = True
        elif target in CYCLES:
            if target in d["shops"]:
                d["shops"].remove(target)
                changed = True
        elif target in d.get("prices", {}):
            d["prices"].pop(target, None)
            changed = True
        if changed:
            self.save()
        return changed

    def list_of(self, umo: str) -> dict:
        return self.subs.get(umo, {"shops": [], "prices": {}})

    def all_subs(self) -> dict[str, dict]:
        return self.subs

    # ------------------------------------------------------------------ 标记
    def mark_fired(self, key: str) -> bool:
        today = now_cst().strftime("%Y-%m-%d")
        if self.fired.get(key, "")[:10] == today:
            return False
        self.fired[key] = now_cst().isoformat(timespec="seconds")
        # 只留最近 40 条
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
    ) -> None:
        self.client = client
        self.config = config
        self.send = send
        self.log = log
        self.store = store or Subscriptions()
        self._task: asyncio.Task | None = None
        self._stop = asyncio.Event()

    # ------------------------------------------------------------------ 生命周期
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

    # ------------------------------------------------------------------ 主循环
    async def _loop(self) -> None:
        await asyncio.sleep(8)  # 等插件把索引/网络都准备好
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
        await self._check_shop_refresh(now)
        await self._maybe_check_prices(now)

    # ------------------------------------------------------------------ 刷新
    async def _check_shop_refresh(self, now: datetime) -> None:
        checks = {
            "daily": _prev_daily(now),
            "weekly": _prev_weekly(now),
            "monthly": _prev_monthly(now),
        }
        for cycle, prev in checks.items():
            if now - prev > timedelta(minutes=20):
                continue
            key = f"shop:{cycle}:{prev.strftime('%Y%m%d%H')}"
            if any(
                cycle in (d.get("shops") or []) for d in self.store.all_subs().values()
            ):
                if self.store.mark_fired(key):
                    await self._push_shop(cycle, prev)
            else:
                self.store.mark_fired(key)

    async def _push_shop(self, cycle: str, when: datetime) -> None:
        items = []
        try:
            all_items = await self.client.shop_items()
            items = [i for i in all_items if i.get("cycle") == cycle]
        except Exception as e:  # noqa: BLE001
            self._info(f"拉取商店失败：{e}")

        label = CYCLES[cycle][0]
        head = f"【蓝色星原】{label}限购已刷新（{fmt_dt(when)}）"
        if items:
            items.sort(key=lambda x: (x.get("shop") or "", x.get("price") or 0))
            lines = [head, f"本次 {len(items)} 件商品可再次购买："]
            for it in items[:18]:
                lines.append(
                    f"· {it['title']} — {it.get('price', 0)} {it.get('pay') or '硬币'} @ {it.get('shop', '')}"
                )
            if len(items) > 18:
                lines.append(f"…另有 {len(items) - 18} 件，发送「ap商店」查看全部")
        else:
            lines = [head, "发送「ap商店」查看当前限购商品。"]
        text = "\n".join(lines)

        for umo, d in list(self.store.all_subs().items()):
            if cycle in (d.get("shops") or []):
                try:
                    await self.send(umo, text)
                except Exception as e:  # noqa: BLE001
                    self._info(f"推送失败 {umo}: {e}")

    # ------------------------------------------------------------------ 价格
    async def _maybe_check_prices(self, now: datetime) -> None:
        hours = max(1, int(self.config.get("price_check_hours", 6) or 6))
        last = self.store.last_price_check
        if last:
            try:
                last_dt = datetime.fromisoformat(last)
                if now - last_dt < timedelta(hours=hours):
                    return
            except Exception:
                pass

        try:
            items = await self.client.shop_items()
        except Exception as e:  # noqa: BLE001
            self._info(f"价格巡检失败：{e}")
            return

        current = {i["id"]: int(i.get("price") or 0) for i in items}
        titles = {i["id"]: i.get("title", "") for i in items}
        changed = []
        for item_id, price in current.items():
            old = self.store.prices.get(item_id)
            if old is not None and old != price:
                changed.append((item_id, old, price))
        self.store.prices = current
        self.store.last_price_check = now.isoformat(timespec="seconds")
        self.store.save()

        if not changed:
            return

        for item_id, old, new in changed:
            arrow = "↑" if new > old else "↓"
            watchers = [
                umo
                for umo, d in self.store.all_subs().items()
                if item_id in (d.get("prices") or {})
            ]
            if not watchers:
                continue
            text = (
                f"【蓝色星原】商品价格变动\n"
                f"· {titles.get(item_id, item_id)}：{old} → {new}（{arrow}{abs(new - old)}）\n"
                f"发送「ap取消订阅 {item_id}」可取消提醒"
            )
            for umo in watchers:
                try:
                    await self.send(umo, text)
                except Exception as e:  # noqa: BLE001
                    self._info(f"价格推送失败 {umo}: {e}")
