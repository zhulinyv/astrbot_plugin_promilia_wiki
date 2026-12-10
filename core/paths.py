"""插件内所有子模块共享的常量与工具。"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

PLUGIN_NAME = "astrbot_plugin_promilia_wiki"


def plugin_root() -> Path:
    """插件根目录（随包发布、只读的部分）。"""
    return Path(__file__).resolve().parent.parent


def bundled(name: str) -> Path:
    return plugin_root() / name


def data_dir() -> Path:
    """可写的持久化目录。

    AstrBot 的插件目录在更新/重装时会被覆盖，所以运行时数据一律写到
    AstrBot 的 data/plugin_data 下。这里兼容几个版本的取法。
    """
    candidates = []
    try:  # AstrBot v4 推荐路径
        from astrbot.api.star import StarTools  # type: ignore

        try:
            candidates.append(Path(StarTools.get_data_dir(PLUGIN_NAME)))
        except TypeError:
            candidates.append(Path(StarTools.get_data_dir()))  # 老签名
    except Exception:
        pass
    try:
        from astrbot.core.star.star_tools import StarTools  # type: ignore

        try:
            candidates.append(Path(StarTools.get_data_dir(PLUGIN_NAME)))
        except TypeError:
            candidates.append(Path(StarTools.get_data_dir()))
    except Exception:
        pass

    env_home = os.environ.get("ASTRBOT_ROOT") or os.environ.get("ASTRBOT_HOME")
    if env_home:
        candidates.append(Path(env_home) / "data" / "plugin_data" / PLUGIN_NAME)
    candidates.append(Path.home() / ".astrbot" / "data" / "plugin_data" / PLUGIN_NAME)
    candidates.append(plugin_root() / ".runtime")

    for c in candidates:
        try:
            c.mkdir(parents=True, exist_ok=True)
            probe = c / ".write_test"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
            return c
        except Exception:
            continue
    raise RuntimeError("找不到可写的插件数据目录")


def cache_dir() -> Path:
    p = data_dir() / "cache"
    p.mkdir(parents=True, exist_ok=True)
    return p


def assets_dir() -> Path:
    """离线图片包解压目录。"""
    p = data_dir() / "assets_pack"
    p.mkdir(parents=True, exist_ok=True)
    return p


def bundled_assets() -> Path:
    return plugin_root() / "assets" / "mini"


def read_json(path: Path, default: Any = None) -> Any:
    try:
        with path.open("r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))
    tmp.replace(path)
