"""蓝色星原 Wiki —— AstrBot 插件入口。

所有指令以 `ap` 开头，统一由一个入口解析，支持别名、分类筛选与订阅。
数据来自 promilia.wiki 的公开静态 JSON。
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from astrbot.api import logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star

# 兼容 AstrBot 以包 / 以脚本两种方式加载 main.py
if __package__ in (None, ""):  # pragma: no cover
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from core import aliasbook, parser, render, userdata
    from core.assets import AssetResolver
    from core.index import WikiIndex
    from core.localrender import render_html
    from core.paths import data_dir
    from core.scheduler import CYCLES, Scheduler, Subscriptions
    from core.textutil import (
        fmt_dt,
        norm_key,
        next_daily,
        next_monthly,
        next_weekly,
        now_cst,
    )
    from core.wiki import WikiClient, WikiError
else:
    from .core import aliasbook, parser, render, userdata
    from .core.assets import AssetResolver
    from .core.index import WikiIndex
    from .core.localrender import render_html
    from .core.paths import data_dir
    from .core.scheduler import CYCLES, Scheduler, Subscriptions
    from .core.textutil import (
        fmt_dt,
        norm_key,
        next_daily,
        next_monthly,
        next_weekly,
        now_cst,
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
        cmd = parser.parse(rest, self.index)  # type: ignore[arg-type]
        if self.config.get("debug"):
            logger.info(f"[promilia-wiki] {cmd}")

        handler = {
            "help": self._cmd_help,
            "categories": self._cmd_categories,
            "module_list": self._cmd_list,
            "detail": self._cmd_detail,
            "shop": self._cmd_shop,
            "subscribe": self._cmd_subscribe,
            "sublist": self._cmd_sublist,
            "unsub": self._cmd_unsub,
            "import": self._cmd_import,
            "me": self._cmd_me,
            "gacha": self._cmd_gacha,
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
            # 1) AstrBot 官方渲染（远程文转图 / 自建端点）
            try:
                if mode == "local":
                    raise RuntimeError("配置为本地渲染")
                options = {
                    "type": "jpeg",
                    "quality": int(self.config.get("image_quality") or 88),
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
            limit=int(self.config.get("card_max_items") or 24),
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
    async def _cmd_subscribe(self, event: AstrMessageEvent, cmd: parser.Cmd):
        umo = event.unified_msg_origin
        label = event.get_group_id() or event.get_sender_id()
        arg = "".join(cmd.args) if cmd.args else ""

        if not arg:
            yield event.plain_result(
                "订阅商店刷新或商品涨价：\n"
                "· ap订阅 每日 / 每周 / 每月 —— 对应周期的限购刷新提醒\n"
                "· ap订阅 金麦种子 —— 这件商品的价格变动提醒\n"
                "· ap订阅列表 —— 查看已订阅\n"
                "· ap取消订阅 <每日|每周|每月|商品名|全部>"
            )
            return

        # 周期
        cycle_hit = None
        for key, names in (
            ("daily", ("每日", "每天", "日")),
            ("weekly", ("每周", "周", "周一")),
            ("monthly", ("每月", "月")),
        ):
            if norm_key(arg) in [norm_key(x) for x in names]:
                cycle_hit = key
                break
        if cycle_hit:
            added = self.store.add_shop(umo, cycle_hit, str(label))  # type: ignore[union-attr]
            name = CYCLES[cycle_hit][0]
            yield event.plain_result(
                f"已订阅「{name}限购刷新」提醒。"
                if added
                else f"你已经订阅过「{name}」了。"
            )
            return

        # 商品价格
        items = await self.client.shop_items()  # type: ignore[union-attr]
        k = norm_key(arg)
        matched = [i for i in items if k and k in norm_key(i.get("title", ""))]
        if not matched:
            yield event.plain_result(
                f"没找到商品「{arg}」。\n试试「ap商店 {arg}」先确认名字。"
            )
            return
        if len(matched) > 1:
            lines = [f"「{arg}」匹配到 {len(matched)} 件商品，请用更完整的名字："]
            for i in matched[:8]:
                lines.append(f"· {i['title']}（{i['shop']}）")
            yield event.plain_result("\n".join(lines))
            return

        item = matched[0]
        state = self.store.add_price(  # type: ignore[union-attr]
            umo, item["id"], int(item.get("price") or 0), str(label)
        )
        if state == "exists":
            yield event.plain_result(f"已经在盯「{item['title']}」的价格了。")
        else:
            yield event.plain_result(
                f"已订阅「{item['title']}」价格提醒，当前 {item.get('price', 0)} {item.get('pay') or '硬币'}。\n"
                f"价格变化时我会推送。取消：ap取消订阅 {item['title']}"
            )

    async def _cmd_sublist(self, event: AstrMessageEvent, cmd: parser.Cmd):
        umo = event.unified_msg_origin
        d = self.store.list_of(umo)  # type: ignore[union-attr]
        lines = ["【我的订阅】"]
        if d.get("shops"):
            lines.append(
                "· 刷新提醒："
                + "、".join(CYCLES[c][0] for c in d["shops"] if c in CYCLES)
            )
        if d.get("prices"):
            items = await self.client.shop_items()  # type: ignore[union-attr]
            names = {i["id"]: i["title"] for i in items}
            lines.append(
                "· 价格提醒：" + "、".join(names.get(k, k) for k in d["prices"])
            )
        if len(lines) == 1:
            lines.append("还没有订阅。发送「ap订阅 每周」或「ap订阅 商品名」。")
        else:
            now = now_cst()
            lines.append(
                f"\n下次刷新：每日 {fmt_dt(next_daily(4, 0, now))} · 每周一 {fmt_dt(next_weekly(0, 4, 0, now))}"
            )
            lines.append(f"每月 {fmt_dt(next_monthly(1, 4, 0, now))}")
        yield event.plain_result("\n".join(lines))

    async def _cmd_unsub(self, event: AstrMessageEvent, cmd: parser.Cmd):
        umo = event.unified_msg_origin
        arg = "".join(cmd.args) if cmd.args else ""
        if not arg:
            yield event.plain_result(
                "用法：ap取消订阅 每周 / ap取消订阅 金麦种子 / ap取消订阅 全部"
            )
            return
        store = self.store  # type: ignore[union-attr]
        if arg in ("全部", "all", "所有"):
            ok = store.remove(umo, "all")
            yield event.plain_result("已取消全部订阅。" if ok else "你还没有任何订阅。")
            return
        for key, names in (
            ("daily", ("每日", "每天")),
            ("weekly", ("每周", "周一")),
            ("monthly", ("每月",)),
        ):
            if arg in names and key in store.list_of(umo).get("shops", []):
                store.remove(umo, key)
                yield event.plain_result(f"已取消「{CYCLES[key][0]}」刷新提醒。")
                return
        items = await self.client.shop_items()  # type: ignore[union-attr]
        k = norm_key(arg)
        for it in items:
            if norm_key(it["title"]) == k or it["id"] == arg:
                if store.remove(umo, it["id"]):
                    yield event.plain_result(f"已取消「{it['title']}」价格提醒。")
                else:
                    yield event.plain_result(f"没有在盯「{it['title']}」。")
                return
        yield event.plain_result(f"没找到订阅项「{arg}」。发送「ap订阅列表」查看。")

    # ------------------------------------------------------------------ 账号数据
    async def _cmd_import(self, event: AstrMessageEvent, cmd: parser.Cmd):
        if not self.config.get("enable_user_data", False):
            yield event.plain_result(
                "账号数据导入默认关闭。\n"
                "原因：蓝色星原没有官方公开的战绩接口，data.json 只能由用户自己导出。\n"
                "如需开启，请管理员在插件配置里打开「启用账号数据（data.json）导入」。"
            )
            return

        # 方式二：ap导入 <直链>
        raw = None
        arg = (cmd.args[0] if cmd.args else "").strip()
        if arg.startswith(("http://", "https://")):
            try:
                client = await self.client._cli()  # type: ignore[union-attr]
                r = await client.get(arg)
                r.raise_for_status()
                raw = r.content
            except Exception as e:  # noqa: BLE001
                yield event.plain_result(f"下载失败：{e}")
                return
        elif arg == "本地":
            inbox = data_dir() / "inbox.json"
            if inbox.exists():
                raw = inbox.read_bytes()
        else:
            raw = await self._extract_file(event)

        if raw is None:
            yield event.plain_result(
                "没收到文件。三种导入方式，任选一种：\n"
                "1. 私聊机器人，把 data.json 当「文件」发过来（群里可能不支持文件，建议私聊）\n"
                "2. 把文件传到任意直链/网盘直链，发 `ap导入 <链接>`\n"
                "3. 管理员把文件放到插件数据目录后发 `ap导入 本地`\n\n"
                "data.json 怎么来：电脑打开 promilia.wiki → 首页「下载与导入」→ 下载「星图桌面版」，\n"
                "点「开始同步游戏数据」→ 重新登录游戏 → 导出 data.json。\n"
                "（yoyo-data 不是软件，就是这份文件的格式名；官方小助手导出的 lsxy-gacha 也能读。）"
            )
            return

        max_bytes = int(self.config.get("user_data_max_mb") or 20) * 1024 * 1024
        if len(raw) > max_bytes:
            yield event.plain_result(
                f"文件太大了（{len(raw) // 1024 // 1024}MB），上限 {max_bytes // 1024 // 1024}MB。"
            )
            return
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception as e:  # noqa: BLE001
            yield event.plain_result(f"不是合法的 JSON：{e}")
            return

        ok, info = userdata.validate(data)
        if not ok:
            yield event.plain_result(f"这份文件用不了：{info}")
            return

        userdata.save_raw(event.unified_msg_origin, raw)
        yield event.plain_result(userdata.text_summary(data, self.index))

    async def _extract_file(self, event: AstrMessageEvent) -> bytes | None:
        """从消息链里找文件并读出来。不同平台字段不一致，尽力而为。"""
        try:
            import astrbot.api.message_components as Comp
        except Exception:
            return None
        for comp in getattr(event.message_obj, "message", []) or []:
            if not isinstance(comp, Comp.File):
                continue
            for attr in ("url", "file", "path", "file_"):
                val = getattr(comp, attr, None)
                if not val:
                    continue
                try:
                    if str(val).startswith("base64://"):
                        import base64

                        return base64.b64decode(str(val)[9:])
                    if str(val).startswith("http"):
                        client = await self.client._cli()  # type: ignore[union-attr]
                        r = await client.get(val)
                        r.raise_for_status()
                        return r.content
                    p = Path(str(val))
                    if p.exists():
                        return p.read_bytes()
                except Exception:
                    continue
        return None

    async def _cmd_me(self, event: AstrMessageEvent, cmd: parser.Cmd):
        data = userdata.load(event.unified_msg_origin)
        if not data:
            yield event.plain_result("还没有你的账号数据。发送「ap导入」查看怎么导入。")
            return
        yield event.plain_result(userdata.text_summary(data, self.index))

    async def _cmd_gacha(self, event: AstrMessageEvent, cmd: parser.Cmd):
        data = userdata.load(event.unified_msg_origin)
        if not data:
            yield event.plain_result("还没有你的账号数据。发送「ap导入」查看怎么导入。")
            return
        yield event.plain_result(userdata.text_gacha(data, self.index))

    # ------------------------------------------------------------------ 管理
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
