"""蓝色星原 Wiki —— AstrBot 插件入口。

所有指令以 `ap` 开头，统一由一个入口解析，支持别名、分类筛选与订阅。
数据来自 promilia.wiki 的公开静态 JSON。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

from astrbot.api import logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star

# 兼容 AstrBot 以包 / 以脚本两种方式加载 main.py
if __package__ in (None, ""):  # pragma: no cover
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from core import aliasbook, parser, render
    from core.assets import AssetResolver
    from core.index import WikiIndex
    from core.localrender import render_html
    from core.paths import data_dir
    from core.scheduler import Scheduler, Subscriptions
    from core.textutil import (
        norm_key,
    )
    from core.wiki import WikiClient, WikiError
else:
    from .core import aliasbook, parser, render
    from .core.assets import AssetResolver
    from .core.index import WikiIndex
    from .core.localrender import render_html
    from .core.paths import data_dir
    from .core.scheduler import Scheduler, Subscriptions
    from .core.textutil import (
        norm_key,
    )
    from .core.wiki import WikiClient, WikiError

# 「ap」前缀：允许前置 / ! # 等唤醒符与少量装饰字符。
# 关键：要求 ap 后面是中文/分隔符/结尾，避免 "apple" 这类英文词误触发。
AP_RE = re.compile(
    r"^[\s/／!#。、·]*ap(?:(?=[\u4e00-\u9fff])|(?=$)|(?=[\s\u3000:：,，.。·\-])"
    r"|(?=(?:help|menu|wiki|about|shop|pack|list)\b))[\s\u3000:：,，.。·\-]*",
    re.IGNORECASE,
)

HELP_TEXT = """「ap」开头即可使用，例如：
· ap阿比 / ap阿比攻略 / ap阿比图鉴   查角色
· ap奇波 火                          按元素筛选
· ap商店 种子                        查限购商品
· ap订阅 每周                        订阅刷新提醒
· ap帮助                             完整指令面板"""


def _match_sub(text: str) -> tuple[str, str] | None:
    """识别订阅/取消订阅指令，返回 (action, 参数)。"""
    t = text.strip()
    for p in ("取消订阅", "取消关注", "取消提醒", "退订"):
        if t.startswith(p):
            return "cancel", t[len(p) :].strip()
    for p in ("订阅列表", "我的订阅"):
        if t.startswith(p):
            return "list", ""
    for p in ("订阅", "关注", "提醒"):
        if t.startswith(p):
            rest = t[len(p) :].strip()
            if rest in ("列表", "list"):
                return "list", ""
            return "add", rest
    return None


def _sub_text(d: dict) -> str:
    shop = bool(d.get("shop"))
    market = bool(d.get("market"))
    if not shop and not market:
        return (
            "还没有订阅。\n"
            "· ap订阅家园商店 —— 每日 04:00 限购刷新摘要\n"
            "· ap订阅涨价货物 —— 收购行情变化提醒"
        )
    lines = ["【我的订阅】"]
    lines.append(("✅" if shop else "⬜") + " 家园商店：每日 04:00 刷新推送")
    lines.append(("✅" if market else "⬜") + " 涨价货物：收购行情变化推送")
    lines.append("\n取消：ap取消订阅 家园商店 / 涨价货物 / 全部")
    return "\n".join(lines)


class PromiliaWikiPlugin(Star):
    def __init__(self, context: Context, config: dict | None = None):
        super().__init__(context)
        self.config = config if config is not None else {}
        self.index: WikiIndex | None = None
        self.client: WikiClient | None = None
        self.resolver: AssetResolver | None = None
        self.scheduler: Scheduler | None = None
        self.store: Subscriptions | None = None
        self._ready = False
        self._init_error = ""

    # ------------------------------------------------------------------ 生命周期
    async def initialize(self) -> None:
        try:
            self.index = WikiIndex().load()
            self.client = WikiClient(
                base_url=self.config.get("wiki_base_url") or "https://promilia.wiki",
                timeout=int(self.config.get("request_timeout") or 20),
                debug=bool(self.config.get("debug")),
            )
            self.resolver = AssetResolver(
                base_url=self.client.base_url,
                mode=str(self.config.get("assets_mode") or "auto"),
            )
            self._ready = True
            logger.info(
                f"[promilia-wiki] 索引就绪：{len(self.index.entries)} 条 / "
                f"{len(self.index.by_module)} 个模块"
            )
            self.store = Subscriptions()
            if self.config.get("enable_scheduler", True):
                self.scheduler = Scheduler(
                    self.client,
                    self.config,
                    self._push,
                    logger,
                    store=self.store,
                    push_card=self._push_card,
                )
                await self.scheduler.start()
        except Exception as e:  # noqa: BLE001
            self._init_error = str(e)
            logger.error(f"[promilia-wiki] 初始化失败：{e}")

    async def terminate(self) -> None:
        if self.scheduler:
            await self.scheduler.stop()
        if self.client:
            await self.client.close()

    async def _push(self, umo: str, text: str) -> None:
        from astrbot.api.event import MessageChain

        await self.context.send_message(umo, MessageChain().message(text))

    async def _push_card(self, umo: str, kind: str, data, text: str) -> None:
        """订阅推送：优先渲染成卡片图片，失败则退回纯文本。"""
        from astrbot.api.event import MessageChain
        from jinja2 import Template

        try:
            if kind == "shop":
                payload = render.build_shop(  # type: ignore[arg-type]
                    data, self.resolver, limit=48  # type: ignore[arg-type]
                )
                template, text_fn = "shop", render.text_shop
            else:
                payload = render.build_market(
                    data, self.index, self.resolver  # type: ignore[arg-type]
                )
                template, text_fn = "market", render.text_market

            html = Template(render.tpl(template)).render(**payload)
            path = await __import__("asyncio").to_thread(render_html, html)
            if path:
                await self.context.send_message(
                    umo, MessageChain().file_image(str(path))
                )
                logger.info(f"[promilia-wiki] {kind} 图片推送已发送")
                return
            await self._push(umo, text_fn(payload))
        except Exception as e:  # noqa: BLE001
            logger.warning(f"[promilia-wiki] {kind} 图片推送失败，改用文本：{e}")
            await self._push(umo, text)

    # ------------------------------------------------------------------ 入口
    @filter.regex(AP_RE.pattern, flags=re.IGNORECASE)
    async def ap_entry(self, event: AstrMessageEvent, *args, **kwargs):
        """统一入口：所有 ap 指令都从这里分发。"""
        text = (event.message_str or "").strip()
        if not text:
            return
        m = AP_RE.match(text)
        if not m:
            return
        rest = text[m.end() :].strip()
        if not parser.looks_like_ap_command(rest):
            return

        # 是插件指令：不进入 LLM，也不让别的插件再处理
        try:
            event.should_call_llm(False)
        except Exception:
            pass

        if not self._ready:
            yield event.plain_result(
                "插件还没准备好："
                + (self._init_error or "索引未加载，请检查 data/index.json")
            )
            event.stop_event()
            return

        try:
            async for result in self._dispatch(event, rest):
                yield result
        except WikiError as e:
            yield event.plain_result(
                f"查询失败：{e}\n稍后再试，或发送「ap帮助」查看用法。"
            )
        except Exception as e:  # noqa: BLE001
            logger.error(f"[promilia-wiki] 处理 {rest!r} 出错：{e}", exc_info=True)
            yield event.plain_result("出了点问题，已经记到日志里了。换个关键词试试？")
        finally:
            event.stop_event()

    # ------------------------------------------------------------------ 分发
    async def _dispatch(self, event: AstrMessageEvent, rest: str):
        sub = _match_sub(rest)
        if sub is not None:
            async for r in self._cmd_sub_simple(event, sub[0], sub[1]):
                yield r
            return

        cmd = parser.parse(rest, self.index)  # type: ignore[arg-type]
        if self.config.get("debug"):
            logger.info(f"[promilia-wiki] {cmd}")

        handler = {
            "help": self._cmd_help,
            "categories": self._cmd_categories,
            "module_list": self._cmd_list,
            "detail": self._cmd_detail,
            "shop": self._cmd_shop,
            "market": self._cmd_market,
            "subscribe": self._cmd_subscribe,
            "sublist": self._cmd_sublist,
            "unsub": self._cmd_unsub,
            "update": self._cmd_update,
            "pack": self._cmd_pack,
            "about": self._cmd_about,
        }.get(cmd.kind, self._cmd_help)

        async for r in handler(event, cmd):
            yield r

    # ------------------------------------------------------------------ 渲染
    async def _card(
        self, event: AstrMessageEvent, template: str, payload: dict, text_fn
    ):
        if self.config.get("enable_image", True):
            tmpl = render.tpl(template)
            mode = str(self.config.get("render_mode") or "auto")
            # 装了离线图片包时必须本地渲染：远程文转图取不到 file:// 图片
            pack_ready = bool(self.resolver and self.resolver.stats().get("pack"))
            # 1) AstrBot 官方渲染（远程文转图 / 自建端点）
            try:
                if mode == "local":
                    raise RuntimeError("配置为本地渲染")
                if mode == "auto" and pack_ready:
                    raise RuntimeError("已安装离线图片包，改用本地渲染")
                options = {
                    "type": "jpeg",
                    "quality": int(self.config.get("image_quality") or 95),
                    "full_page": True,
                    "scale": "css",
                }
                url = await self.html_render(tmpl, payload, options=options)
                yield event.image_result(url)
                return
            except Exception as e:  # noqa: BLE001
                logger.warning(
                    f"[promilia-wiki] 官方文转图不可用（{e}），尝试本地浏览器渲染"
                )

            # 2) 本机 Chrome / Edge 兜底
            if self.config.get("local_render_fallback", True):
                try:
                    import asyncio

                    from jinja2 import Template

                    html = Template(tmpl).render(**payload)
                    path = await asyncio.to_thread(render_html, html)
                    if path:
                        yield event.image_result(str(path))
                        return
                except Exception as e:  # noqa: BLE001
                    logger.warning(f"[promilia-wiki] 本地渲染失败：{e}")

        yield event.plain_result(text_fn(payload))

    # ------------------------------------------------------------------ 指令
    async def _cmd_help(self, event: AstrMessageEvent, cmd: parser.Cmd):
        payload = render.build_help(
            self.index,  # type: ignore[arg-type]
            self.resolver,  # type: ignore[arg-type]
            self.index.wiki_version,  # type: ignore[union-attr]
        )
        async for r in self._card(event, "help", payload, render.text_help):
            yield r

    async def _cmd_categories(self, event: AstrMessageEvent, cmd: parser.Cmd):
        payload = render.build_categories(self.index, self.resolver)  # type: ignore[arg-type]
        async for r in self._card(event, "list", payload, render.text_list):
            yield r

    async def _cmd_list(self, event: AstrMessageEvent, cmd: parser.Cmd):
        if not cmd.module:
            # 没有模块：当作全库搜索的候选
            hits = self.index.search(cmd.query, limit=8)  # type: ignore[union-attr]
            if hits:
                yield event.plain_result(self._candidates_text(cmd.query, hits))
            else:
                yield event.plain_result(
                    f"没找到「{cmd.query}」。试试「ap图鉴」看全部图鉴分类。"
                )
            return

        entries = self.index.filter_entries(  # type: ignore[union-attr]
            cmd.module,
            facet=cmd.facet,
            text=cmd.query,
        )
        if not entries:
            meta = self.index.module_meta(cmd.module)  # type: ignore[union-attr]
            tip = (
                f"「{cmd.query}」没有一个字对得上" if cmd.query else "该筛选下没有条目"
            )
            yield event.plain_result(
                f"{tip}。\n可用分类：{'、'.join(c[0] for c in (meta.get('categories') or [])[:10])}"
            )
            return

        payload = render.build_list(
            self.index,  # type: ignore[arg-type]
            self.resolver,  # type: ignore[arg-type]
            cmd.module,
            entries,
            facet=cmd.facet,
            query=cmd.query,
            limit=int(self.config.get("card_max_items") or 48),
            page=cmd.page,
        )
        async for r in self._card(event, "list", payload, render.text_list):
            yield r

    async def _cmd_detail(self, event: AstrMessageEvent, cmd: parser.Cmd):
        hits = self.index.search(cmd.query, module=cmd.module, limit=6)  # type: ignore[union-attr]
        if not hits:
            meta_name = aliasbook.module_name(cmd.module) if cmd.module else ""
            yield event.plain_result(
                f"没找到「{cmd.query}」{('（' + meta_name + '）') if meta_name else ''}。\n"
                f"可以试试「ap图鉴」浏览分类，或换个更短的关键词。"
            )
            return

        # 命中多个且名称不完全一致时，先给候选，避免答非所问
        top = hits[0]
        if len(hits) > 1 and norm_key(cmd.query) not in norm_key(top.title):
            yield event.plain_result(self._candidates_text(cmd.query, hits))
            return

        detail = await self.client.detail(top.module, top.id)  # type: ignore[union-attr]
        payload = render.build_detail(
            detail,
            top,
            self.resolver,  # type: ignore[arg-type]
            section=cmd.section,
            wiki_url=top.href,
            index=self.index,
        )
        async for r in self._card(event, "detail", payload, render.text_detail):
            yield r

    async def _cmd_market(self, event: AstrMessageEvent, cmd: parser.Cmd):
        quotes = await self.client.market_quotes()  # type: ignore[union-attr]
        payload = render.build_market(  # type: ignore[arg-type]
            quotes, self.index, self.resolver, page=cmd.page
        )
        async for r in self._card(event, "market", payload, render.text_market):
            yield r

    async def _cmd_shop(self, event: AstrMessageEvent, cmd: parser.Cmd):
        items = await self.client.shop_items()  # type: ignore[union-attr]
        words = cmd.args or ([cmd.query] if cmd.query else [])
        cycle_map = {
            "每日": "daily",
            "每天": "daily",
            "每周": "weekly",
            "周一": "weekly",
            "每月": "monthly",
        }
        cycle = ""
        rest: list[str] = []
        for w in words:
            if norm_key(w) in [norm_key(x) for x in cycle_map] and not cycle:
                cycle = cycle_map[
                    next(k for k in cycle_map if norm_key(k) == norm_key(w))
                ]
            else:
                rest.append(w)
        keyword = " ".join(rest)
        payload = render.build_shop(items, self.resolver, keyword=keyword, cycle=cycle)  # type: ignore[arg-type]
        if not payload["tabs"]:
            yield event.plain_result(
                f"「{keyword}」没有匹配的商品，试试「ap商店」看全部。"
            )
            return
        async for r in self._card(event, "shop", payload, render.text_shop):
            yield r

    # ------------------------------------------------------------------ 订阅
    async def _cmd_sub_simple(self, event: AstrMessageEvent, action: str, arg: str):
        """两种订阅：家园商店 / 涨价货物。"""
        store = self.store
        if store is None:
            yield event.plain_result("订阅功能还没准备好，稍后再试。")
            return
        umo = event.unified_msg_origin
        key = norm_key(arg)

        if action == "list":
            yield event.plain_result(_sub_text(store.list_of(umo)))
            return

        if action == "cancel":
            if not key or key in ("全部", "all", "所有"):
                store.remove_all(umo)
                yield event.plain_result("已取消全部订阅。")
            elif "家园" in key or "商店" in key or "限购" in key:
                yield event.plain_result(
                    "已取消「家园商店」订阅。"
                    if store.disable(umo, "shop")
                    else "你本来就没订阅家园商店。"
                )
            elif "涨价" in key or "行情" in key or "货物" in key or "收购" in key:
                yield event.plain_result(
                    "已取消「涨价货物」订阅。"
                    if store.disable(umo, "market")
                    else "你本来就没订阅涨价货物。"
                )
            else:
                yield event.plain_result(
                    "要取消哪个？发送「ap取消订阅 家园商店」或「ap取消订阅 涨价货物」。"
                )
            return

        # 订阅
        if "家园" in key or "商店" in key or "限购" in key:
            ok = store.enable(umo, "shop", event.unified_msg_origin)
            yield event.plain_result(
                "已订阅「家园商店」：每日 04:00 刷新后推送每日/每周/每月限购摘要。"
                if ok
                else "你已经在订阅家园商店了。"
            )
            return
        if "涨价" in key or "行情" in key or "货物" in key or "收购" in key:
            ok = store.enable(umo, "market", event.unified_msg_origin)
            note = ""
            try:
                txt = await self.client.market_today_text()  # type: ignore[union-attr]
                if not txt:
                    note = "\n（当前站点行情还未同步，有数据后我会推送。）"
            except Exception:
                pass
            yield event.plain_result(
                (
                    "已订阅「涨价货物」：收购行情变化时推送。"
                    if ok
                    else "你已经在订阅涨价货物了。"
                )
                + note
            )
            return

        yield event.plain_result(
            "订阅分两种：\n"
            "· ap订阅家园商店 —— 每日 04:00 限购刷新摘要\n"
            "· ap订阅涨价货物 —— 收购行情变化提醒\n"
            "查看：ap订阅列表　取消：ap取消订阅 全部"
        )

    async def _cmd_sublist(self, event: AstrMessageEvent, cmd: parser.Cmd):
        yield event.plain_result(
            _sub_text(
                self.store.list_of(event.unified_msg_origin) if self.store else {}
            )
        )

    async def _cmd_unsub(self, event: AstrMessageEvent, cmd: parser.Cmd):
        async for r in self._cmd_sub_simple(
            event, "cancel", " ".join(cmd.args) or cmd.query
        ):
            yield r

    async def _cmd_subscribe(self, event: AstrMessageEvent, cmd: parser.Cmd):
        async for r in self._cmd_sub_simple(
            event, "add", " ".join(cmd.args) or cmd.query
        ):
            yield r

    async def _cmd_update(self, event: AstrMessageEvent, cmd: parser.Cmd):
        if self.config.get("admin_only_update", True) and not self._is_admin(event):
            yield event.plain_result("只有管理员能刷新数据。")
            return
        try:
            version = await self.client.wiki_version()  # type: ignore[union-attr]
            for m in aliasbook.MODULE_ORDER[:4]:
                await self.client.catalog(m, force=True)  # type: ignore[union-attr]
            yield event.plain_result(f"已刷新缓存，当前 wiki 版本：{version}")
        except Exception as e:  # noqa: BLE001
            yield event.plain_result(f"刷新失败：{e}")

    async def _cmd_pack(self, event: AstrMessageEvent, cmd: parser.Cmd):
        if self.config.get("admin_only_update", True) and not self._is_admin(event):
            yield event.plain_result("只有管理员能安装资源包。")
            return
        # ap资源包 本地：从数据目录里的 assets-pack.zip 安装（无需外网）
        arg = (cmd.args[0] if cmd.args else "").strip()
        if arg == "本地":
            local_zip = data_dir() / "assets-pack.zip"
            if not local_zip.exists():
                yield event.plain_result(
                    f"没找到 {local_zip}。\n把资源包改名成 assets-pack.zip 放到这个目录再试。"
                )
                return
            try:
                n = self.resolver.install_pack(local_zip)  # type: ignore[union-attr]
                yield event.plain_result(
                    f"资源包安装完成，共 {n} 个文件，之后优先使用本地图片。"
                )
            except Exception as e:  # noqa: BLE001
                yield event.plain_result(f"安装失败：{e}")
            return

        url = (self.config.get("assets_pack_url") or "").strip()
        if not url:
            yield event.plain_result(
                "还没有配置资源包地址。\n"
                "把 dist/assets-full.zip 上传到 GitHub Release，再把直链填到插件配置的「离线图片包下载地址」。"
            )
            return
        yield event.plain_result("开始下载资源包，可能需要一两分钟…")
        try:
            client = await self.client._cli()  # type: ignore[union-attr]
            tmp = data_dir() / "assets-full.zip"
            async with client.stream("GET", url) as r:
                r.raise_for_status()
                with tmp.open("wb") as f:
                    async for chunk in r.aiter_bytes(1 << 16):
                        f.write(chunk)
            n = self.resolver.install_pack(tmp)  # type: ignore[union-attr]
            tmp.unlink(missing_ok=True)
            yield event.plain_result(
                f"资源包安装完成，共 {n} 个文件。之后优先使用本地图片。"
            )
        except Exception as e:  # noqa: BLE001
            yield event.plain_result(f"安装失败：{e}")

    async def _cmd_about(self, event: AstrMessageEvent, cmd: parser.Cmd):
        stats = await self.client.ping()  # type: ignore[union-attr]
        assets = self.resolver.stats()  # type: ignore[union-attr]
        lines = [
            "【蓝色星原 Wiki 插件】v1.0.0",
            f"· 索引：{len(self.index.entries)} 条 / {len(self.index.by_module)} 模块",  # type: ignore[union-attr]
            f"· 随包数据版本：{self.index.wiki_version}",  # type: ignore[union-attr]
            f"· 站点连通：{'正常' if stats[0] else '失败'}（{stats[1]}）",
            "· 图片："
            + ("离线包已安装" if assets["pack"] else "在线直链")
            + f"（内置 {assets['mini_bytes'] // 1024} KB）",
            f"· 订阅：{len(self.store.all_subs()) if self.store else 0} 个会话，"
            f"{'推送已开启' if self.scheduler else '推送已关闭'}",
            "· 数据来源：promilia.wiki（非官方）",
        ]
        yield event.plain_result("\n".join(lines))

    # ------------------------------------------------------------------ 工具
    def _is_admin(self, event: AstrMessageEvent) -> bool:
        try:
            if hasattr(event, "is_admin"):
                return bool(event.is_admin())
        except Exception:
            pass
        role = getattr(event, "role", "") or ""
        return role in ("admin", "owner")

    def _candidates_text(self, query: str, hits) -> str:
        lines = [f"「{query}」可能是："]
        for e in hits[:8]:
            sub = (
                f"（{e.module_name}·{e.subtitle}）"
                if e.subtitle
                else f"（{e.module_name}）"
            )
            lines.append(f"· {e.title}{sub}")
        lines.append(f"\n发送 ap{query} 直接看第一个，或加上分类名精确查询。")
        return "\n".join(lines)
