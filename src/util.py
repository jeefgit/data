"""通用小工具，行为尽量与原来的 JavaScript 版本保持一致。"""

import math
import re

_INT_PREFIX = re.compile(r"^\s*([+-]?\d+)")


def parse_int(value):
    """模拟 JavaScript 的 parseInt：允许前后空白，遇到非数字即停止。"""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value) if math.isfinite(value) else None
    match = _INT_PREFIX.match(str(value))
    return int(match.group(1)) if match else None


def to_float(value, default=None):
    if value is None:
        return default
    try:
        result = float(value)
    except (TypeError, ValueError):
        return default
    return result if math.isfinite(result) else default
