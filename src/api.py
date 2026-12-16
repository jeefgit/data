"""API 路由与演示模式数据装配（对应原来的 server.js 中间层）。"""

from . import config, db, demo, queries
from .demo import from_ms, now_ms
from .util import parse_int

DEMO_CAR = {
    "id": 1,
    "name": "JEEF Y",
    "model": "Y",
    "vin": "LRWYGCFJ8RC571213",
    "marketing_name": "SR",
    "trim_badging": "",
    "efficiency": None,
    "exterior_color": "PearlWhite",
}

_demo_cache = {}


# --- 演示数据 -------------------------------------------------------------


def _demo_daily(days: int):
    n = min(max(int(days or 90), 7), 180)
    if n not in _demo_cache:
        _demo_cache[n] = demo.build_daily(n)
    return _demo_cache[n]


def _demo_meta():
    daily = _demo_daily(180)
    return {
        "demo": True,
        "cars": [DEMO_CAR],
        "settings": {
            "unit_of_length": "km",
            "unit_of_temperature": "C",
            "preferred_range": "rated",
            "language": "zh",
        },
        "counts": {
            "positions": 91240,
            "drives": 168,
            "charging_processes": 51,
            "charges": 18420,
            "states": 1731,
            "geofences": 3,
            "updates": 6,
        },
        "range": {"first": daily[0]["day"] + "T02:00:00.000Z", "last": from_ms(now_ms())},
        "pgVersion": "PostgreSQL (演示数据)",
        "timezone": config.app.tz,
        "serverTime": from_ms(now_ms()),
    }


def _sum_key(rows, key) -> float:
    return sum(float(row.get(key) or 0) for row in rows)


def _demo_summary(days_input):
    days = _norm_days(days_input)
    all_rows = _demo_daily(days)
    last = all_rows[-1]
    total_rows = _demo_daily(180)
    total_distance = _sum_key(total_rows, "distance")
    total_energy = _sum_key(total_rows, "energy_kwh")
    total_charge_kwh = _sum_key(total_rows, "charge_kwh")
    total_cost = _sum_key(total_rows, "charge_cost")
    total_drives = _sum_key(total_rows, "drives")

    period_distance = _sum_key(all_rows, "distance")
    period_energy = _sum_key(all_rows, "energy_kwh")
    period_minutes = _sum_key(all_rows, "minutes")
    battery = last["battery"]
    levels = [row["battery"] for row in all_rows] or [battery]
    rated_range = battery * 4.1

    return {
        "demo": True,
        "car": DEMO_CAR,
        "battery": {
            "level": demo.round(battery),
            "usableLevel": demo.round(battery),
            "ratedRange": demo.round(rated_range, 1),
            "idealRange": demo.round(battery * 4.15, 1),
            "estRange": demo.round(battery * 3.7, 1),
            "fullRangeEstimate": demo.round(rated_range / (battery / 100.0), 1)
            if battery > 0
            else None,
            "periodMinLevel": demo.round(min(levels)),
            "periodMaxLevel": demo.round(max(levels)),
            "periodAvgLevel": demo.round(sum(levels) / len(levels), 1),
        },
        "status": {
            "state": "asleep",
            "stateSince": from_ms(now_ms() - 47 * 60000),
            "software": "2026.26.300.12",
            "softwareAt": from_ms(now_ms() - 26 * 86400000),
            "updateCount": 6,
            "position": {
                "date": from_ms(now_ms() - 5 * 60000),
                "battery_level": demo.round(battery),
                "usable_battery_level": demo.round(battery),
                "rated_battery_range_km": demo.round(battery * 4.1, 1),
                "est_battery_range_km": demo.round(battery * 3.7, 1),
                "ideal_battery_range_km": demo.round(battery * 4.15, 1),
                "odometer": last["odometer"],
                "outside_temp": last["outside_temp"],
                "inside_temp": demo.round(last["outside_temp"] + 4, 1),
                "latitude": demo.HOME["lat"],
                "longitude": demo.HOME["lng"],
                "speed": 0,
                "power": 0,
                "tpms_pressure_fl": 2.8,
                "tpms_pressure_fr": 2.8,
                "tpms_pressure_rl": 2.9,
                "tpms_pressure_rr": 2.9,
                "is_climate_on": False,
            },
        },
        "totals": {
            "drives": total_drives,
            "distance": demo.round(total_distance, 1),
            "minutes": demo.round(total_distance * 2.1),
            "maxSpeed": 168,
            "energyKwh": demo.round(total_energy, 2),
            "odometer": last["odometer"],
            "firstDrive": from_ms(now_ms() - 180 * 86400000),
            "charges": 51,
            "chargeKwh": demo.round(total_charge_kwh, 2),
            "chargeCost": demo.round(total_cost, 2),
            "chargeMinutes": 51 * 42,
            "efficiency": demo.round((total_energy / total_distance) * 100, 1)
            if total_distance > 0
            else None,
        },
        "period": {
            "days": days,
            "drives": _sum_key(all_rows, "drives"),
            "distance": demo.round(period_distance, 1),
            "minutes": _sum_key(all_rows, "minutes"),
            "maxSpeed": max((row["max_speed"] for row in all_rows), default=0),
            "energyKwh": demo.round(period_energy, 2),
            "charges": _sum_key(all_rows, "charges"),
            "chargeKwh": demo.round(_sum_key(all_rows, "charge_kwh"), 2),
            "chargeCost": demo.round(_sum_key(all_rows, "charge_cost"), 2),
            "efficiency": demo.round((period_energy / period_distance) * 100, 1)
            if period_distance > 0
            else None,
            "avgSpeed": demo.round(period_distance / (period_minutes / 60), 1)
            if period_minutes > 0
            else None,
        },
    }


def _demo_timeseries(days_input):
    days = _norm_days(days_input)
    daily = _demo_daily(days)
    bucket = queries.bucket_for(days)
    battery = demo.build_battery(days, daily, bucket)
    return {
        "demo": True,
        "days": days,
        "bucketSec": bucket,
        "battery": [
            {
                "t": point["t"],
                "battery": point["battery"],
                "range": point["range"],
                "odometer": point["odometer"],
                "outside_temp": point["outside_temp"],
            }
            for point in battery
        ],
        "daily": [
            {
                "day": row["day"],
                "drives": row["drives"],
                "distance": row["distance"],
                "minutes": row["minutes"],
                "max_speed": row["max_speed"],
                "energy_kwh": row["energy_kwh"],
                "charges": row["charges"],
                "charge_kwh": row["charge_kwh"],
                "charge_cost": row["charge_cost"],
            }
            for row in daily
        ],
    }


def _demo_states(days_input):
    days = _norm_days(days_input)
    built = demo.build_states(days)
    return {"demo": True, "days": days, "byState": built["byState"], "daily": built["daily"]}


def _demo_canonical_drives():
    # 统一用 180 天的“全量”演示数据，再按天窗口过滤，保证不同 days 参数下同一条记录数值一致
    if "drives" not in _demo_cache:
        _demo_cache["drives"] = demo.build_drives(180, _demo_daily(180), 100000, 0)["items"]
    return _demo_cache["drives"]


def _demo_canonical_charges():
    if "charges" not in _demo_cache:
        _demo_cache["charges"] = demo.build_charges(180, _demo_daily(180), 100000, 0)["items"]
    return _demo_cache["charges"]


def _demo_window(items, days):
    since = demo.local_midnight(min(days, 180) - 1)
    return [item for item in items if demo.to_ms(item["startDate"]) >= since]


def _demo_drives(days_input, limit_input, offset_input):
    days = _norm_days(days_input)
    limit = min(max(parse_int(limit_input) or 50, 1), 200)
    offset = max(parse_int(offset_input) or 0, 0)
    items = _demo_window(_demo_canonical_drives(), days)
    return {
        "demo": True,
        "days": days,
        "total": len(items),
        "distance": demo.round(sum(item["distance"] for item in items), 1),
        "limit": limit,
        "offset": offset,
        "items": items[offset : offset + limit],
    }


def _demo_charges(days_input, limit_input, offset_input):
    days = _norm_days(days_input)
    limit = min(max(parse_int(limit_input) or 50, 1), 200)
    offset = max(parse_int(offset_input) or 0, 0)
    items = _demo_window(_demo_canonical_charges(), days)
    return {
        "demo": True,
        "days": days,
        "total": len(items),
        "energyKwh": demo.round(sum(item["energyAdded"] for item in items), 2),
        "cost": demo.round(sum(item["cost"] for item in items), 2),
        "limit": limit,
        "offset": offset,
        "items": items[offset : offset + limit],
    }


def _demo_charging_analysis(days_input):
    days = _norm_days(days_input)
    items = _demo_window(_demo_canonical_charges(), days)
    result = demo.build_charging_analysis(days, items)
    result["demo"] = True
    return result


def _demo_battery_health(days_input):
    days = _norm_days(days_input)
    result = demo.build_battery_health(days)
    result["demo"] = True
    return result


def _demo_vampire_drain(days_input):
    days = _norm_days(days_input)
    result = demo.build_vampire_drain(days)
    result["demo"] = True
    return result


def _demo_driving_behavior(days_input):
    days = _norm_days(days_input)
    daily = _demo_daily(days)
    drives_items = _demo_window(_demo_canonical_drives(), days)
    result = demo.build_driving_behavior(days, daily, drives_items)
    result["demo"] = True
    return result


def _demo_drive_detail(record_id):
    row = None
    for item in _demo_canonical_drives():
        if str(item["id"]) == str(record_id):
            row = item
            break

    base_date = row["startDate"] if row else from_ms(now_ms() - 3 * 3600000)
    track = demo.build_track(parse_int(record_id) or 1, base_date)
    start_battery = track[0]["battery_level"]
    end_battery = track[-1]["battery_level"]

    return {
        "demo": True,
        "energyKwh": row["energyKwh"] if row else demo.round(len(track) * 0.03, 2),
        "drive": {
            "id": row["id"] if row else record_id,
            "start_date": row["startDate"] if row else track[0]["date"],
            "end_date": row["endDate"] if row else track[-1]["date"],
            "distance": row["distance"] if row else demo.round(len(track) * 0.19, 1),
            "duration_min": row["durationMin"] if row else demo.round((len(track) * 30000) / 60000),
            "speed_max": row["speedMax"] if row else 99,
            "power_max": row["powerMax"] if row else 142,
            "outside_temp_avg": row["outsideTempAvg"] if row else 18.4,
            "inside_temp_avg": row["insideTempAvg"] if row else 22.1,
            "ascent": row["ascent"] if row else 42,
            "descent": row["descent"] if row else 39,
            "start_rated_range_km": demo.round(start_battery * 4.12, 1),
            "end_rated_range_km": demo.round(end_battery * 4.12, 1),
            "start_address": row["startAddress"] if row else "佛山·万科广场",
            "end_address": row["endAddress"] if row else "广州·珠江新城",
        },
        "track": track,
    }


def _demo_charge_detail(record_id):
    found = None
    for item in _demo_canonical_charges():
        if str(item["id"]) == str(record_id):
            found = item
            break

    start_ms = demo.to_ms(found["startDate"]) if found else now_ms() - 26 * 3600000
    duration_min = found["durationMin"] if found else 60
    start_level = found["startBattery"] if found else 24
    end_level = found["endBattery"] if found else 90
    energy = found["energyAdded"] if found else 33
    rand = demo.seeded(parse_int(record_id) or 9)

    n = max(6, min(duration_min, 90))
    dt_min = duration_min / n
    weights = []
    for k in range(n):
        if k < 3:
            weights.append(0.6 + rand() * 0.3)
        else:
            weights.append(max(0.15, 1 - (k / n) * 0.7 - rand() * 0.08))
    sum_w = sum(weights)

    curve = []
    acc = 0.0
    for k in range(n):
        power = (energy / (sum_w * (dt_min / 60))) * weights[k]
        acc += power * (dt_min / 60)
        level = end_level if n <= 1 else start_level + ((end_level - start_level) * k) / (n - 1)
        curve.append(
            {
                "date": from_ms(start_ms + k * dt_min * 60000),
                "battery_level": demo.round(level),
                "usable_battery_level": demo.round(level),
                "charger_power": demo.round(power),
                "charger_voltage": 402 if found and found["fast"] else 228,
                "charger_phases": 1 if found and found["fast"] else 3,
                "charger_actual_current": demo.round(
                    (power * 1000) / (402 if found and found["fast"] else 228)
                ),
                "charge_energy_added": demo.round(acc, 2),
                "outside_temp": found["outsideTempAvg"] if found else 19,
                "fast_charger_present": bool(found and found["fast"]),
            }
        )

    return {
        "demo": True,
        "process": {
            "id": found["id"] if found else record_id,
            "start_date": from_ms(start_ms),
            "end_date": from_ms(start_ms + duration_min * 60000),
            "duration_min": duration_min,
            "charge_energy_added": energy,
            "start_battery_level": start_level,
            "end_battery_level": end_level,
            "cost": found["cost"] if found else demo.round(energy * 1.2, 2),
            "outside_temp_avg": found["outsideTempAvg"] if found else 19,
            "address_name": found["location"] if found else "广州·珠江新城超充",
            "geofence_name": found["location"] if found else "珠江新城超充站",
        },
        "curve": curve,
    }


def _demo_live():
    summary = _demo_summary(7)
    return {
        "demo": True,
        "state": {"state": "asleep", "start_date": from_ms(now_ms() - 47 * 60000)},
        "position": summary["status"]["position"],
        "recent": [],
    }


def _norm_days(days_input) -> int:
    return queries.norm_days(days_input, 3650)


# --- API 路由 -------------------------------------------------------------


def handle_api(segments, query):
    is_demo = query.get("demo") in ("1", "true")
    car = query.get("car")
    days = query.get("days")
    limit = query.get("limit") or 50
    offset = query.get("offset") or 0

    route = segments[1] if len(segments) > 1 else ""
    record_id = segments[2] if len(segments) > 2 else None

    if route == "health":
        try:
            ping = db.ping()
            version = " ".join(str(ping.get("version") or "").split(" ")[:2])
            return {
                "ok": True,
                "db": config.db.label,
                "now": ping.get("now"),
                "version": version,
            }
        except Exception as exc:  # noqa: BLE001 - 健康检查需要把错误原样返回
            return {"ok": False, "db": config.db.label, "error": str(exc)}

    if is_demo:
        if route == "meta":
            return _demo_meta()
        if route == "summary":
            return _demo_summary(days)
        if route == "timeseries":
            return _demo_timeseries(days)
        if route == "states":
            return _demo_states(days)
        if route == "drives":
            return _demo_drive_detail(record_id) if record_id else _demo_drives(days, limit, offset)
        if route == "charges":
            return _demo_charge_detail(record_id) if record_id else _demo_charges(days, limit, offset)
        if route == "charging-analysis":
            return _demo_charging_analysis(days)
        if route == "battery-health":
            return _demo_battery_health(days)
        if route == "vampire-drain":
            return _demo_vampire_drain(days)
        if route == "driving-behavior":
            return _demo_driving_behavior(days)
        if route == "live":
            return _demo_live()
        raise ValueError("未知接口: " + route)

    if route == "meta":
        return queries.get_meta()
    if route == "summary":
        return queries.get_summary(car, days)
    if route == "timeseries":
        return queries.get_timeseries(car, days)
    if route == "states":
        return queries.get_states(car, days)
    if route == "drives":
        return queries.get_drive(record_id) if record_id else queries.get_drives(car, days, limit, offset)
    if route == "charges":
        return queries.get_charge(record_id) if record_id else queries.get_charges(car, days, limit, offset)
    if route == "charging-analysis":
        return queries.get_charging_analysis(car, days)
    if route == "battery-health":
        return queries.get_battery_health(car, days)
    if route == "vampire-drain":
        return queries.get_vampire_drain(car, days)
    if route == "driving-behavior":
        return queries.get_driving_behavior(car, days)
    if route == "live":
        return queries.get_live(car)
    raise ValueError("未知接口: " + route)
