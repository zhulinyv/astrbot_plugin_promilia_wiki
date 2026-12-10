"""不装 AstrBot 也能验证插件链路：用最小桩模拟 AstrBot 的 API。

python scripts/stub_test.py            # 文本模式
python scripts/stub_test.py --image    # 卡片模式（渲染成占位文件）
"""

from __future__ import annotations

import asyncio
import sys
import tempfile
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

WANT_IMAGE = "--image" in sys.argv
BROKEN = "--broken" in sys.argv


# --------------------------------------------------------------------- 桩
def build_stubs() -> dict:
    astrbot = types.ModuleType("astrbot")
    api = types.ModuleType("astrbot.api")
    event_mod = types.ModuleType("astrbot.api.event")
    star_mod = types.ModuleType("astrbot.api.star")
    comp_mod = types.ModuleType("astrbot.api.message_components")

    class _Filter:
        @staticmethod
        def event_message_type(t, **_kw):
            def deco(fn):
                fn.__handler__ = ("event_message_type", t)
                return fn

            return deco

        @staticmethod
        def command(name, alias=None, **_kw):
            def deco(fn):
                fn.__handler__ = ("command", name, alias)
                return fn

            return deco

        @staticmethod
        def regex(pattern, **_kw):
            def deco(fn):
                fn.__handler__ = ("regex", pattern)
                return fn

            return deco

    class EventMessageType:
        ALL = "all"
        PRIVATE_MESSAGE = "private"
        GROUP_MESSAGE = "group"

    class AstrMessageEvent:
        pass

    class MessageChain:
        def __init__(self):
            self.parts = []

        def message(self, text):
            self.parts.append(("text", text))
            return self

    class Star:
        def __init__(self, context=None):
            self.context = context

        async def html_render(self, tmpl, data, options=None, **_kw):
            if BROKEN:
                raise RuntimeError("stub: 文转图服务不可用")
            if not WANT_IMAGE:
                raise RuntimeError("stub: 未启用图片渲染")
            out = Path(tempfile.gettempdir()) / "stub_card.png"
            out.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 64)
            return str(out)

    class Context:
        def __init__(self):
            self.sent = []

        async def send_message(self, umo, chain):
            self.sent.append((umo, chain))

    class _Comp:
        pass

    class File(_Comp):
        pass

    api.logger = types.SimpleNamespace(
        info=lambda *a, **k: None,
        warning=lambda *a, **k: print("[warn]", *a),
        error=lambda *a, **k: print("[error]", *a),
    )
    _Filter.EventMessageType = EventMessageType
    _Filter.PlatformAdapterType = types.SimpleNamespace(ALL=0, AIOCQHTTP=1)
    _Filter.PermissionType = types.SimpleNamespace(ADMIN=0)
    event_mod.filter = _Filter()
    event_mod.EventMessageType = EventMessageType
    event_mod.AstrMessageEvent = AstrMessageEvent
    event_mod.MessageChain = MessageChain
    star_mod.Star = Star
    star_mod.Context = Context
    comp_mod.File = File
    api.event = event_mod
    api.star = star_mod
    astrbot.api = api

    return {
        "astrbot": astrbot,
        "astrbot.api": api,
        "astrbot.api.event": event_mod,
        "astrbot.api.star": star_mod,
        "astrbot.api.message_components": comp_mod,
    }


class Result:
    def __init__(self, kind, payload):
        self.kind = kind
        self.payload = payload

    def __repr__(self):
        return f"{self.kind}:{self.payload!r}"


class FakeEvent:
    def __init__(self, text: str, umo: str = "stub:FriendMessage:10001"):
        self.message_str = text
        self.unified_msg_origin = umo
        self.message_obj = types.SimpleNamespace(message=[])
        self.stopped = False
        self.llm = True
        self.role = "admin"

    def plain_result(self, text):
        return Result("text", text)

    def image_result(self, url):
        return Result("image", url)

    def chain_result(self, chain):
        return Result("chain", chain)

    def should_call_llm(self, v):
        self.llm = v

    def stop_event(self):
        self.stopped = True

    def get_group_id(self):
        return ""

    def get_sender_id(self):
        return "10001"

    def is_admin(self):
        return True


async def run() -> None:
    sys.modules.update(build_stubs())

    import main as plugin_main

    cfg = {
        "enable_image": WANT_IMAGE,
        "enable_scheduler": False,
        "enable_user_data": True,
        "admin_only_update": False,
        "image_quality": 88,
        "card_max_items": 12,
    }
    plugin = plugin_main.PromiliaWikiPlugin(ContextProxy(), cfg)
    await plugin.initialize()

    cases = [
        "ap",
        "ap帮助",
        "ap阿比",
        "ap阿比攻略",
        "ap阿比图鉴",
        "ap角色",
        "ap角色 5星",
        "ap奇波 火",
        "ap装备 5星",
        "ap图鉴",
        "ap商店",
        "ap商店 种子",
        "ap商店 每周",
        "ap奇波",
        "ap奇波 2",
        "ap订阅家园商店",
        "ap订阅涨价货物",
        "ap取消订阅 家园商店",
        "ap取消订阅 全部",
        "ap没这个角色",
        "ap敌人 Boss",
        "ap寒悠悠技能",
        "ap装备 套装=鸣雷",
        "ap物品 奇波蛋",
        "ap家园 商店",
        "ap小芽狐",
        "ap寒悠悠 语音",
        "ap料理 战斗",
        "ap关于",
        "ap订阅 金麦种子*10",
        "apple好吃",
    ]
    for c in cases:
        ev = FakeEvent(c)
        out = [r async for r in plugin.ap_entry(ev)]
        head = ""
        if out:
            r = out[0]
            text = r.payload if isinstance(r.payload, str) else str(r.payload)
            head = text.replace("\n", " | ")[:90]
        print(
            f"{c:16s} -> {len(out)} 条 / stopped={ev.stopped} / llm={ev.llm} :: {head}"
        )

    await plugin.terminate()


class ContextProxy:
    """复用桩 Context 的收集能力。"""

    def __init__(self):
        self.sent = []

    async def send_message(self, umo, chain):
        self.sent.append((umo, chain))


if __name__ == "__main__":
    asyncio.run(run())
