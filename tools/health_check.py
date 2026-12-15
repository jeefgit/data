#!/usr/bin/env python3
"""TeslaMate 数据大盘 - 数据库自检。

用法:
  python tools/health_check.py

检查内容:
  1. 数据库连通性 / 版本 / 当前时间 / 时区
  2. 关键数据表是否存在、各有多少行
  3. 车辆列表
  4. positions 数据区间（按 APP_TZ 展示）
  5. 车辆设置与最近一次软件版本
  6. 给出简短结论
"""

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
import pytz

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import config, db  # noqa: E402

TZ = config.app.tz
try:
    ZONE = pytz.timezone(TZ)
except pytz.UnknownTimeZoneError:
    ZONE = timezone(timedelta(hours=8))

TABLE_LIST = [
    "cars",
    "settings",
    "positions",
    "drives",
    "charging_processes",
    "charges",
    "states",
    "updates",
    "geofences",
    "addresses",
]

SEP = "=" * 60
SUB = "-" * 60


def pad(text, width: int) -> str:
    value = "-" if text is None else str(text)
    return value + " " * max(0, width - len(value))


def pad_left(text, width: int) -> str:
    value = "-" if text is None else str(text)
    return " " * max(0, width - len(value)) + value


def _as_datetime(value):
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        try:
            text = value.replace("Z", "+00:00")
            for fmt in ("%Y-%m-%dT%H:%M:%S.%f%z", "%Y-%m-%dT%H:%M:%S%z"):
                try:
                    return datetime.strptime(text, fmt)
                except ValueError:
                    pass
        except (TypeError, ValueError):
            pass
        return None
    return None


def format_tz(value) -> str:
    """按指定时区格式化时间为 YYYY-MM-DD HH:mm:ss。"""
    dt = _as_datetime(value)
    if dt is None:
        return "无"
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(ZONE).strftime("%Y-%m-%d %H:%M:%S")


def format_day(value) -> str:
    full = format_tz(value)
    return full if full == "无" else full[:10]


def format_utc(value) -> str:
    dt = _as_datetime(value)
    if dt is None:
        return "无"
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") + (
        "{:03d}Z".format(dt.microsecond // 1000)
    )


def format_duration(ms) -> str:
    if ms is None or ms <= 0:
        return "0 分钟"
    minutes = round(ms / 60000)
    if minutes < 60:
        return "{} 分钟".format(minutes)
    hours = minutes / 60
    if hours < 48:
        return "{} 分钟 (约 {:.1f} 小时)".format(minutes, hours)
    return "{} 分钟 (约 {:.1f} 天)".format(minutes, hours / 24)


def table_counts():
    exists = db.query(
        """select c.relname as name
             from pg_class c
             join pg_namespace n on n.oid = c.relnamespace
            where n.nspname = 'public' and c.relkind in ('r', 'p')"""
    )
    present = {row["name"] for row in exists}

    result = []
    for name in TABLE_LIST:
        count = None
        error = None
        if name in present:
            try:
                rows = db.query('select count(*)::int as n from "{}"'.format(name))
                count = rows[0]["n"]
            except Exception as exc:  # noqa: BLE001
                error = str(exc)
        result.append({"name": name, "exists": name in present, "count": count, "error": error})
    return result


def main() -> int:
    print(SEP)
    print(" TeslaMate 数据大盘 - 数据库自检")
    print(" 时间: {} ({})".format(format_tz(datetime.now(timezone.utc)), TZ))
    print(SEP)

    # --- 1. 连接 ---------------------------------------------------------
    try:
        ping = db.ping()
    except Exception as exc:  # noqa: BLE001
        print("")
        print("[失败] 数据库连接失败")
        print("  地址: {}:{}/{}".format(config.db.host, config.db.port, config.db.database))
        print("  用户: {}".format(config.db.user))
        print("  原因: {}".format(exc))
        print("")
        print("排查建议:")
        print("  1) 确认 .env 中 PG_HOST / PG_PORT / PG_USER / PG_PASSWORD / PG_DB 正确")
        print("  2) 确认数据库允许来自本机的连接（防火墙 / pg_hba.conf / 云安全组）")
        print("  3) 若数据库有 SSL 要求，尝试设置 PG_SSL=true")
        print("")
        print("[结论] 自检未通过:无法连接数据库")
        db.close_pool()
        return 1

    try:
        rows = db.query("show timezone")
        db_tz = rows[0].get("TimeZone") or rows[0].get("timezone") or "未知"
    except Exception:  # noqa: BLE001
        db_tz = "(读取失败)"

    version = " ".join(str(ping.get("version") or "").split(" ")[:2])
    ping_now = _as_datetime(ping.get("now"))
    utc_text = (
        ping_now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S") if ping_now else "-"
    )

    print("")
    print("[数据库]")
    print("  地址      : {}".format(config.db.label))
    print("  版本      : {}".format(version))
    print("  当前时间  : {} ({})".format(format_tz(ping.get("now")), TZ))
    print("  UTC 时间  : {} UTC".format(utc_text))
    print("  时区配置  : APP_TZ={}  数据库会话 TimeZone={}".format(TZ, db_tz))

    # --- 2. 表与行数 -----------------------------------------------------
    tables = table_counts()
    print("")
    print("[数据表]")
    print("  " + pad("表名", 20) + pad_left("行数", 8) + "   状态")
    print("  " + SUB[2:])
    missing = []
    counts = {}
    for table in tables:
        status = "正常"
        if not table["exists"]:
            status = "缺失"
            missing.append(table["name"])
        elif table["error"]:
            status = "计数失败: " + table["error"]
        else:
            counts[table["name"]] = table["count"]
        print(
            "  "
            + pad(table["name"], 22)
            + pad_left("-" if table["count"] is None else table["count"], 10)
            + "   "
            + status
        )

    # --- 3. 车辆 ---------------------------------------------------------
    print("")
    print("[车辆列表]")
    try:
        cars = db.query(
            "select id, name, model, vin, marketing_name, trim_badging from cars order by id"
        )
        if not cars:
            print("  (没有车辆记录)")
        else:
            print("  " + pad("id", 4) + pad("name", 16) + pad("model", 8) + pad("版本", 6) + "vin")
            for car in cars:
                model = "{}/{}".format(car["model"], car["marketing_name"]) if car["marketing_name"] else car["model"]
                print(
                    "  "
                    + pad(car["id"], 4)
                    + pad(car["name"], 16)
                    + pad(model, 8)
                    + pad(car["trim_badging"], 8)
                    + (car["vin"] or "-")
                )
    except Exception as exc:  # noqa: BLE001
        print("  (读取失败: {})".format(exc))

    # --- 4. 数据区间 -----------------------------------------------------
    print("")
    print("[数据区间] positions")
    first = None
    last = None
    try:
        rows = db.query("select min(date) as first, max(date) as last from positions")
        first = rows[0]["first"] if rows else None
        last = rows[0]["last"] if rows else None
        if not first or not last:
            print("  暂无位置数据")
        else:
            first_dt = _as_datetime(first)
            last_dt = _as_datetime(last)
            print("  起点: {} ({})".format(format_tz(first), TZ))
            print("  终点: {} ({})".format(format_tz(last), TZ))
            span = (last_dt - first_dt).total_seconds() * 1000 if first_dt and last_dt else 0
            print("  跨度: {}".format(format_duration(span)))
            print("  UTC : {}  ->  {}".format(format_utc(first), format_utc(last)))
    except Exception as exc:  # noqa: BLE001
        print("  (读取失败: {})".format(exc))

    # --- 5. 设置与软件版本 -----------------------------------------------
    print("")
    print("[车辆设置]")
    settings = None
    try:
        rows = db.query(
            "select unit_of_length, unit_of_temperature, preferred_range, language from settings order by id limit 1"
        )
        settings = rows[0] if rows else None
        if not settings:
            print("  (没有设置记录)")
        else:
            print("  长度单位: {}".format(settings["unit_of_length"] or "-"))
            print("  温度单位: {}".format(settings["unit_of_temperature"] or "-"))
            print("  续航显示: {}".format(settings["preferred_range"] or "-"))
            print("  语言    : {}".format(settings["language"] or "-"))
    except Exception as exc:  # noqa: BLE001
        print("  (读取失败: {})".format(exc))

    print("")
    print("[软件版本]")
    try:
        rows = db.query("select version, start_date from updates order by start_date desc limit 1")
        cnt = db.query("select count(*)::int as n from updates")
        update_count = cnt[0]["n"]
        if not rows:
            print("  (没有更新记录)")
        else:
            update = rows[0]
            print("  最近版本: {}".format(update["version"]))
            print("  安装时间: {} ({})".format(format_tz(update["start_date"]), TZ))
            print("  更新次数: {}".format(update_count))
    except Exception as exc:  # noqa: BLE001
        print("  (读取失败: {})".format(exc))

    # --- 6. 结论 ---------------------------------------------------------
    positions = counts.get("positions") or 0
    drives = counts.get("drives") or 0
    charge_processes = counts.get("charging_processes") or 0

    print("")
    print(SEP)
    if missing:
        print("[结论] 存在缺失的数据表: {},请确认 TeslaMate 是否完整初始化".format(", ".join(missing)))
    elif drives == 0 and charge_processes == 0:
        extra = ""
        if positions > 0 and first and last:
            first_dt = _as_datetime(first)
            last_dt = _as_datetime(last)
            span = (last_dt - first_dt).total_seconds() * 1000 if first_dt and last_dt else 0
            extra = "(positions 共 {} 条,已采集 {})".format(positions, format_duration(span))
        elif positions == 0:
            extra = "(positions 暂无数据)"
        print("[结论] 数据积累中:还没有行程与充电记录{}".format(extra))
        print("       这是新部署的正常状态,等车辆产生行程 / 充电后图表会自动出现。")
        print("       可先用演示模式预览页面: http://localhost:{}/?demo=1".format(config.app.port))
    else:
        range_text = "{} 至 {}".format(format_tz(first), format_tz(last)) if first and last else "无位置数据"
        print("[结论] 数据正常:行程 {} 条,充电 {} 次,positions {} 条".format(drives, charge_processes, positions))
        print("       数据区间: {} ({})".format(range_text, TZ))
    if settings:
        print(
            "[提示] 设置: {} / {} / {} / {}".format(
                settings["unit_of_length"],
                settings["unit_of_temperature"],
                settings["preferred_range"],
                settings["language"],
            )
        )
    print(SEP)

    db.close_pool()
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001
        print("")
        print("[失败] 自检脚本异常: {}".format(exc))
        import traceback

        traceback.print_exc()
        raise SystemExit(1)
