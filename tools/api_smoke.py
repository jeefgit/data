#!/usr/bin/env python3
"""TeslaMate 数据大盘 - 接口冒烟测试。

用法:
  python tools/api_smoke.py
  python tools/api_smoke.py --verbose

依次请求真实接口与 demo=1 演示接口，校验 HTTP 200、JSON 合法、无 error 字段。
演示接口额外要求返回的 demo 字段为 true。全部通过退出码 0，否则 1。
"""

import json
import socket
import sys
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import config  # noqa: E402

VERBOSE = "--verbose" in sys.argv
HOST = "127.0.0.1"
PORT = config.app.port
TIMEOUT = 15

SEP = "=" * 60
SUB = "-" * 60

CASES = [
    {"name": "健康检查", "path": "/api/health", "demo": False},
    {"name": "元信息", "path": "/api/meta", "demo": False},
    {"name": "汇总(30天)", "path": "/api/summary?days=30", "demo": False},
    {"name": "时间序列(30天)", "path": "/api/timeseries?days=30", "demo": False},
    {"name": "状态时长(30天)", "path": "/api/states?days=30", "demo": False},
    {"name": "行程列表(30天)", "path": "/api/drives?days=30&limit=5", "demo": False},
    {"name": "充电列表(30天)", "path": "/api/charges?days=30&limit=5", "demo": False},
    {"name": "充电分析(30天)", "path": "/api/charging-analysis?days=30", "demo": False},
    {"name": "电池健康(30天)", "path": "/api/battery-health?days=30", "demo": False},
    {"name": "静置掉电(30天)", "path": "/api/vampire-drain?days=30", "demo": False},
    {"name": "驾驶行为(30天)", "path": "/api/driving-behavior?days=30", "demo": False},
    {"name": "实时位置", "path": "/api/live", "demo": False},
    {"name": "演示汇总", "path": "/api/summary?days=30&demo=1", "demo": True},
    {"name": "演示行程列表", "path": "/api/drives?days=30&limit=2&demo=1", "demo": True},
    {"name": "演示充电列表", "path": "/api/charges?days=30&limit=2&demo=1", "demo": True},
    {"name": "演示充电分析", "path": "/api/charging-analysis?days=30&demo=1", "demo": True},
    {"name": "演示电池健康", "path": "/api/battery-health?days=30&demo=1", "demo": True},
    {"name": "演示静置掉电", "path": "/api/vampire-drain?days=30&demo=1", "demo": True},
    {"name": "演示驾驶行为", "path": "/api/driving-behavior?days=30&demo=1", "demo": True},
    {"name": "演示行程详情", "path": "/api/drives/1?demo=1", "demo": True},
    {"name": "演示实时位置", "path": "/api/live?demo=1", "demo": True},
]


def pad(text, width: int) -> str:
    value = "" if text is None else str(text)
    return value + " " * max(0, width - len(value))


def pad_left(text, width: int) -> str:
    value = "" if text is None else str(text)
    return " " * max(0, width - len(value)) + value


def one_line(text, maximum: int) -> str:
    value = " ".join(str(text).split())
    return value[:maximum] + "..." if len(value) > maximum else value


def request(path: str):
    """发起一次 GET 请求，返回 (status, body, ms)。"""
    started = time.monotonic()
    url = "http://{}:{}{}".format(HOST, PORT, path)
    req = Request(url, headers={"Accept": "application/json"})
    try:
        with urlopen(req, timeout=TIMEOUT) as response:
            body = response.read().decode("utf-8", "replace")
            status = response.status
    except HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")
        status = exc.code
    except (URLError, ConnectionError, socket.timeout) as exc:
        reason = getattr(exc, "reason", exc)
        raise ConnectionError(str(reason)) from exc
    elapsed = round((time.monotonic() - started) * 1000)
    return status, body, elapsed


def run_case(item):
    label = item["path"]
    try:
        status, body, ms = request(label)
    except ConnectionError as exc:
        message = str(exc)
        hint = ""
        if "refused" in message.lower():
            hint = " 服务未启动?请先运行 python app.py"
        elif "reset" in message.lower():
            hint = " 连接被重置"
        print("[FAIL] {}{}{}  {}".format(pad(label, 40), pad_left("-", 4), pad_left("-", 7), one_line(message + hint, 80)))
        return False, message + hint

    ms_text = "{}ms".format(ms)
    try:
        data = json.loads(body)
        parse_error = None
    except json.JSONDecodeError as exc:
        data = None
        parse_error = str(exc)

    if status != 200:
        print("[FAIL] {}{}{}  {}".format(pad(label, 40), pad_left(status, 4), pad_left(ms_text, 7), one_line(body, 80)))
        if VERBOSE:
            print(body)
        return False, "HTTP {}".format(status)

    if parse_error:
        print("[FAIL] {}{}{}  JSON 解析失败: {}".format(pad(label, 40), pad_left(status, 4), pad_left(ms_text, 7), parse_error))
        print("       响应: {}".format(one_line(body, 160)))
        if VERBOSE:
            print(body)
        return False, "JSON 解析失败"

    if isinstance(data, dict) and "error" in data:
        print("[FAIL] {}{}{}  返回 error: {}".format(pad(label, 40), pad_left(status, 4), pad_left(ms_text, 7), one_line(data["error"], 60)))
        if VERBOSE:
            print(json.dumps(data, ensure_ascii=False, indent=2))
        return False, "返回 error 字段: {}".format(data["error"])

    if item["demo"] and (not isinstance(data, dict) or data.get("demo") is not True):
        print("[FAIL] {}{}{}  演示模式缺少 demo=true".format(pad(label, 40), pad_left(status, 4), pad_left(ms_text, 7)))
        if VERBOSE:
            print(json.dumps(data, ensure_ascii=False, indent=2))
        return False, "演示模式 demo 字段不为 true"

    print("[PASS] {}{}{}  {}".format(pad(label, 40), pad_left(status, 4), pad_left(ms_text, 7), one_line(body, 80)))
    if VERBOSE:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    return True, None


def main() -> int:
    print(SEP)
    print(" TeslaMate 数据大盘 - API 冒烟测试")
    print(" 目标: http://{}:{}".format(HOST, PORT))
    print(" 用例: {} 个{}".format(len(CASES), "(详细模式)" if VERBOSE else ""))
    print(SEP)

    passed = 0
    failures = []
    for item in CASES:
        ok, reason = run_case(item)
        if ok:
            passed += 1
        else:
            failures.append((item["path"], reason))

    print(SUB)
    print(" 结果: 通过 {}/{}".format(passed, len(CASES)))
    if failures:
        print(" 失败用例:")
        for path, reason in failures:
            print("   - {}  ({})".format(path, reason))
        print(" 提示: 请确认服务已在 {} 端口启动，或检查 app.py 控制台是否有异常日志。".format(PORT))
    else:
        print(" 所有接口正常。")
    print(SEP)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
