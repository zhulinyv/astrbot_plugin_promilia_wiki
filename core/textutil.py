"""文本处理小工具：归一化、截断、时间格式化。"""

from __future__ import annotations

import re
import unicodedata
from datetime import datetime, timedelta, timezone
from typing import Iterable

CST = timezone(timedelta(hours=8))

# 归一化时丢弃的标点/装饰字符
_DROP = set(
    " \t\r\n\u3000·・•:：,，.。、;；'\"“”‘’()（）[]【】{}<>《》!！?？~～-—_/\\|+=*&^%$#@`"
)

_PUNCT_MAP = {
    "（": "(",
    "）": ")",
    "：": ":",
    "，": ",",
}


def to_halfwidth(s: str) -> str:
    out = []
    for ch in s:
        code = ord(ch)
        if code == 0x3000:
            out.append(" ")
        elif 0xFF01 <= code <= 0xFF5E:
            out.append(chr(code - 0xFEE0))
        else:
            out.append(ch)
    return "".join(out)


def norm_key(s: str) -> str:
    """用于匹配的紧凑键：半角、小写、去标点空白。"""
    if not s:
        return ""
    s = unicodedata.normalize("NFKC", s)
    s = to_halfwidth(s).lower()
    return "".join(ch for ch in s if ch not in _DROP)


def norm_key_map(s: str) -> tuple[str, list[int]]:
    """返回 (归一化串, 每个归一化字符对应的原文下标)，便于按前缀切原文。"""
    if not s:
        return "", []
    src = to_halfwidth(s)
    out: list[str] = []
    idx: list[int] = []
    for i, ch in enumerate(src):
        low = ch.lower()
        if low in _DROP:
            continue
        out.append(low)
        idx.append(i)
    return "".join(out), idx


def clean_query(s: str) -> str:
    """仅去掉首尾空白与装饰性符号，保留中间可读内容。"""
    if not s:
        return ""
    s = unicodedata.normalize("NFKC", s).strip()
    return s.strip(" \t\u3000·・•.,，。、!！?？~～-—_/\\|")


def truncate(s: str, n: int, ellipsis: str = "…") -> str:
    if not s:
        return ""
    s = re.sub(r"\s+", " ", str(s)).strip()
    return s if len(s) <= n else s[: max(0, n - 1)] + ellipsis


def one_line(s: str, n: int) -> str:
    return truncate(s.replace("\n", " "), n)


def chunk(seq: Iterable, size: int):
    buf = []
    for x in seq:
        buf.append(x)
        if len(buf) >= size:
            yield buf
            buf = []
    if buf:
        yield buf


def now_cst() -> datetime:
    return datetime.now(CST)


def fmt_dt(dt: datetime) -> str:
    return dt.astimezone(CST).strftime("%m-%d %H:%M")


def fmt_delta(dt: datetime) -> str:
    """距离目标时间的可读倒计时。"""
    delta = dt - now_cst()
    sec = int(delta.total_seconds())
    if sec <= 0:
        return "即将刷新"
    d, rem = divmod(sec, 86400)
    h, rem = divmod(rem, 3600)
    m = rem // 60
    if d:
        return f"{d} 天 {h} 小时"
    if h:
        return f"{h} 小时 {m} 分"
    return f"{m} 分钟"


def next_daily(hour: int = 4, minute: int = 0, now: datetime | None = None) -> datetime:
    now = now or now_cst()
    target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if target <= now:
        target += timedelta(days=1)
    return target


def next_weekly(
    weekday: int = 0, hour: int = 4, minute: int = 0, now: datetime | None = None
) -> datetime:
    """weekday: 0=周一。"""
    now = now or now_cst()
    target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    days = (weekday - now.weekday()) % 7
    target += timedelta(days=days)
    if target <= now:
        target += timedelta(days=7)
    return target


def next_monthly(
    day: int = 1, hour: int = 4, minute: int = 0, now: datetime | None = None
) -> datetime:
    now = now or now_cst()
    year, month = now.year, now.month
    target = now.replace(
        day=1, hour=hour, minute=minute, second=0, microsecond=0
    ).replace(month=month)
    if day != 1:
        target += timedelta(days=day - 1)
    if target <= now:
        month += 1
        if month > 12:
            month = 1
            year += 1
        target = target.replace(year=year, month=month)
    return target


def fmt_price(v) -> str:
    try:
        n = int(v)
    except Exception:
        return str(v)
    return f"{n:,}"
