"""把查询结果 / 演示数据序列化成与原来 Node 版本一致的 JSON。

- timestamp without time zone 在 TeslaMate 中按 UTC 存储，这里统一补上 Z；
- numeric(Decimal) 转为数字；
- 输出格式与 JSON.stringify 保持一致（紧凑、不带多余空格）。
"""

import json
import math
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation


def _iso(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + "{:03d}Z".format(dt.microsecond // 1000)


def to_jsonable(value):
    if isinstance(value, dict):
        return {str(key): to_jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_jsonable(item) for item in value]
    if isinstance(value, datetime):
        return _iso(value)
    if isinstance(value, date):
        return value.strftime("%Y-%m-%d")
    if isinstance(value, Decimal):
        try:
            number = float(value)
        except (InvalidOperation, ValueError):
            return None
        if not math.isfinite(number):
            return None
        return int(number) if number.is_integer() else number
    if isinstance(value, float):
        if not math.isfinite(value):
            return None
        return int(value) if value.is_integer() else value
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value).hex()
    return value


def dumps(payload) -> str:
    return json.dumps(
        to_jsonable(payload),
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
    )
