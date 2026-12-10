"""本地 HTML→图片 兜底渲染。

AstrBot 的 `html_render` 依赖远程文转图服务（t2i_endpoint），在无外网或服务不可用时
会整体失败。这里用本机已安装的 Chrome / Edge 无头模式截图，保证卡片始终能出图。

不引入 playwright：浏览器自带 --headless --screenshot 足够，且省掉几百 MB 内核下载。
"""

from __future__ import annotations

import os
import shutil
import subprocess
import time
from pathlib import Path

from . import paths

_WIN_CANDIDATES = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
]

_NIX_CANDIDATES = [
    "/usr/bin/google-chrome",
    "/usr/bin/google-chrome-stable",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
]

_HTML_WRAP = (
    "<!DOCTYPE html><html><head><meta charset='utf-8'>"
    "<style>html,body{{margin:0;padding:0;background:#0f1420;}}</style></head>"
    "<body>{}</body></html>"
)


def find_browser(explicit: str = "") -> str | None:
    if explicit:
        p = Path(explicit)
        if p.exists():
            return str(p)
    env = os.environ.get("PROMILIA_BROWSER") or os.environ.get("CHROME_PATH")
    if env and Path(env).exists():
        return env
    for name in ("chrome", "google-chrome", "chromium", "msedge"):
        hit = shutil.which(name)
        if hit:
            return hit
    for c in _WIN_CANDIDATES + _NIX_CANDIDATES:
        if c and Path(c).exists():
            return c
    return None


def _crop(png: Path) -> None:
    """裁掉四周空白：先按内容包围盒裁，再留一点内边距。"""
    try:
        from PIL import Image
    except Exception:
        return
    try:
        im = Image.open(png).convert("RGB")
        w, h = im.size
        bg = im.getpixel((2, 2))

        def diff(p):
            return abs(p[0] - bg[0]) + abs(p[1] - bg[1]) + abs(p[2] - bg[2])

        left, right, top, bottom = w, -1, h, -1
        for y in range(0, h, 4):
            for x in range(0, w, 4):
                if diff(im.getpixel((x, y))) > 16:
                    left = min(left, x)
                    right = max(right, x)
                    top = min(top, y)
                    bottom = max(bottom, y)
        if right < 0:
            return
        pad = 10
        box = (
            max(0, left - pad),
            max(0, top - pad),
            min(w, right + pad),
            min(h, bottom + pad),
        )
        im.crop(box).save(png)
    except Exception:
        pass


def render_html(
    html: str, width: int = 780, max_height: int = 6000, timeout: int = 60
) -> Path | None:
    """渲染 HTML 片段为 PNG，返回文件路径；失败返回 None。"""
    browser = find_browser()
    if not browser:
        return None
    out_dir = paths.cache_dir() / "render"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = f"{int(time.time() * 1000)}_{os.getpid()}"
    html_path = out_dir / f"card_{stamp}.html"
    png_path = out_dir / f"card_{stamp}.png"
    html_path.write_text(_HTML_WRAP.format(html), encoding="utf-8")

    cmd = [
        browser,
        "--headless=new",
        "--disable-gpu",
        "--hide-scrollbars",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-extensions",
        "--force-device-scale-factor=2",
        "--default-background-color=0f1420",
        f"--window-size={width},{max_height}",
        f"--screenshot={png_path}",
        html_path.as_uri(),
    ]
    try:
        subprocess.run(cmd, capture_output=True, timeout=timeout)
    except Exception:
        return None
    finally:
        html_path.unlink(missing_ok=True)

    if not png_path.exists() or png_path.stat().st_size < 1000:
        return None
    _crop(png_path)
    return png_path


def cleanup(max_age_hours: int = 24) -> None:
    """清掉过期的渲染缓存。"""
    d = paths.cache_dir() / "render"
    if not d.exists():
        return
    cut = time.time() - max_age_hours * 3600
    for f in d.iterdir():
        try:
            if f.is_file() and f.stat().st_mtime < cut:
                f.unlink()
        except Exception:
            pass
