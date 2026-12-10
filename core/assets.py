"""图片资源解析：在线直链 / 内置小图标 / 离线图片包。"""

from __future__ import annotations

import re
import zipfile
from pathlib import Path

from . import paths
from .textutil import now_cst

# 站点上部分条目引用了已下线接口（/api/dataset/v1/objects/...），返回 404。
# 用一个中性灰占位图，避免卡片里出现破图图标。
PLACEHOLDER = (
    "data:image/svg+xml;charset=utf-8,"
    "%3Csvg xmlns='http://www.w3.org/2000/svg' width='96' height='96'%3E"
    "%3Crect width='96' height='96' rx='16' fill='%23253549'/%3E%3C/svg%3E"
)


class AssetResolver:
    """把 wiki 里的 /media/... 路径转成卡片可用的地址。

    优先级：离线包 > 内置小图 > 在线直链（mode 可以强制）。
    """

    def __init__(self, base_url: str = "https://promilia.wiki", mode: str = "auto"):
        self.base_url = base_url.rstrip("/")
        self.mode = mode or "auto"
        self._pack = paths.assets_dir()
        self._mini = paths.bundled_assets()
        self._has_pack = (self._pack / "media").exists()

    def refresh(self) -> None:
        self._has_pack = (self._pack / "media").exists()

    # ------------------------------------------------------------------ 路径
    def local_path(self, url_path: str) -> Path | None:
        if not url_path or url_path.startswith("http"):
            return None
        rel = url_path.lstrip("/")
        if self._has_pack:
            p = self._pack / rel
            if p.exists():
                return p
            # 资源包统一下载为 512px webp，后缀会变
            wp = p.with_suffix(".webp")
            if wp.exists():
                return wp
        # 内置：角色头像 / 模块入口图标
        m = re.match(r"media/hero-avatars-fixed/hero-(\d+)\.webp$", rel)
        if m:
            p = self._mini / "hero" / f"{m.group(1)}.webp"
            if p.exists():
                return p
        m = re.match(r"media/entry-icons/([a-z0-9_-]+)\.webp$", rel)
        if m:
            p = self._mini / "icons" / f"{m.group(1)}.webp"
            if p.exists():
                return p
        return None

    def resolve(self, url_path: str) -> str:
        if not url_path:
            return ""
        if url_path.startswith(("file://", "data:")):
            return url_path
        if url_path.startswith("http://") or url_path.startswith("https://"):
            return url_path
        if url_path.startswith("/api/dataset/"):
            # 站点已下线该接口，只剩 404
            return PLACEHOLDER
        if self.mode != "online":
            p = self.local_path(url_path)
            if p:
                return p.as_uri()
            if self.mode == "local":
                return ""
        return self.base_url + url_path

    # ------------------------------------------------------------------ 安装
    def install_pack(self, zip_path: Path, dest: Path | None = None) -> int:
        dest = dest or self._pack
        dest.mkdir(parents=True, exist_ok=True)
        n = 0
        with zipfile.ZipFile(zip_path) as z:
            for info in z.infolist():
                if info.is_dir():
                    continue
                name = info.filename.replace("\\", "/").lstrip("/")
                if ".." in name.split("/"):
                    continue
                target = dest / name
                target.parent.mkdir(parents=True, exist_ok=True)
                with z.open(info) as src, target.open("wb") as out:
                    out.write(src.read())
                n += 1
        self.refresh()
        return n

    def stats(self) -> dict:
        def size(p: Path) -> int:
            if not p.exists():
                return 0
            return sum(f.stat().st_size for f in p.rglob("*") if f.is_file())

        return {
            "mode": self.mode,
            "pack": self._has_pack,
            "pack_bytes": size(self._pack),
            "mini_bytes": size(self._mini),
            "checked_at": now_cst().isoformat(timespec="seconds"),
        }
