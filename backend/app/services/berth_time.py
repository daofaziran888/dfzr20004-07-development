"""时间窗口工具：统一解析时刻/时长/长度，并提供区间相交判断。

时刻统一用 "YYYY-MM-DD HH:MM" 文本存储；纯时长（如 "15:40"）按当天补日期。
所有判断只依赖标准库 datetime，避免在业务服务里散落解析细节。
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any

DEFAULT_DATE = "2026-11-28"
_TIME_FMT = "%Y-%m-%d %H:%M"


class WindowError(ValueError):
    """窗口/时刻无法解析或区间非法时抛出，路由层转成可读提示。"""


def parse_moment(value: Any, *, default_date: str = DEFAULT_DATE) -> datetime:
    """把 'YYYY-MM-DD HH:MM'、'YYYY-MM-DDTHH:MM' 或 'HH:MM' 解析成 datetime。"""
    if value is None:
        raise WindowError("时刻不能为空")
    text = str(value).strip().replace("T", " ")
    if not text:
        raise WindowError("时刻不能为空")
    if re.fullmatch(r"\d{1,2}:\d{2}", text):
        text = f"{default_date} {text}"
    for fmt in (_TIME_FMT, "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    raise WindowError(f"时刻格式无法识别：{value}（应为 YYYY-MM-DD HH:MM 或 HH:MM）")


def format_moment(moment: datetime) -> str:
    return moment.strftime(_TIME_FMT)


def parse_length_meters(value: Any) -> float:
    """从 '110米'、'110'、'110 m' 等文本里提取米数。"""
    if value is None:
        raise WindowError("船长/泊位长度不能为空")
    if isinstance(value, (int, float)):
        return float(value)
    match = re.search(r"\d+(?:\.\d+)?", str(value))
    if not match:
        raise WindowError(f"长度无法识别：{value}")
    return float(match.group())


def parse_window(start: Any, end: Any) -> tuple[datetime, datetime]:
    start_dt = parse_moment(start)
    end_dt = parse_moment(end)
    if end_dt <= start_dt:
        raise WindowError(f"作业窗口结束时刻必须晚于开始时刻：{start} ~ {end}")
    return start_dt, end_dt


def windows_overlap(
    start_a: datetime, end_a: datetime, start_b: datetime, end_b: datetime
) -> bool:
    """两个半开区间 [start, end) 是否相交；首尾相接（a.end == b.start）不算冲突。"""
    return start_a < end_b and start_b < end_a


def add_minutes(moment: datetime, minutes: float) -> datetime:
    return moment + timedelta(minutes=minutes)
