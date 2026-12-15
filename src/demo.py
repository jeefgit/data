"""演示数据生成器。

当数据库里还没有足够数据时，用 ?demo=1 查看完整大盘效果。
所有时间都锚定在“当前时间”，数据由固定种子生成，同一天内结果稳定。
"""

import math
from datetime import datetime, timedelta, timezone

DAY_MS = 86400000
TZ_OFFSET = 8 * 3600000  # Asia/Shanghai 固定 +08:00
HOME = {"lat": 23.062917, "lng": 113.145486}

PLACES = ["佛山·万科广场", "广州·珠江新城", "顺德·欢乐海岸", "佛山·千灯湖", "广州·天河城", "南海·万达"]

_UINT32 = 0xFFFFFFFF


def now_ms() -> int:
    return int(datetime.now(timezone.utc).timestamp() * 1000)


def from_ms(ms) -> datetime:
    return datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(milliseconds=ms)


def to_ms(value: datetime) -> int:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return int(value.timestamp() * 1000)


def seeded(seed):
    """与 JavaScript mulberry32 等价的可复现随机数生成器。"""
    state = int(seed) & _UINT32

    def rand() -> float:
        nonlocal state
        state = (state + 0x6D2B79F5) & _UINT32
        t = state
        t = ((t ^ (t >> 15)) * (1 | t)) & _UINT32
        im = ((t ^ (t >> 7)) * (61 | t)) & _UINT32
        t = ((t + im) & _UINT32) ^ t
        return ((t ^ (t >> 14)) & _UINT32) / 4294967296

    return rand


def local_midnight(offset_days: int) -> int:
    """N 天前（本地时间）00:00 的时间戳。"""
    local = from_ms(now_ms() + TZ_OFFSET)
    midnight = datetime(local.year, local.month, local.day, tzinfo=timezone.utc)
    return int(midnight.timestamp() * 1000) - TZ_OFFSET - offset_days * DAY_MS


def local_date_str(ms) -> str:
    return from_ms(ms + TZ_OFFSET).strftime("%Y-%m-%d")


def round(value, precision: int = 0):
    """与 JavaScript Math.round 一致的“四舍五入”（非银行家舍入）。"""
    factor = 10 ** precision
    result = math.floor(float(value) * factor + 0.5) / factor
    return int(result) if precision <= 0 else result


def build_daily(days: int):
    rand = seeded(20261215)
    rows = []
    battery = 62.0
    odometer = 58125.0

    for i in range(days - 1, -1, -1):
        start = local_midnight(i)
        key = local_date_str(start)
        # JS getUTCDay(): 周日 = 0，周六 = 6
        dow = (from_ms(start + TZ_OFFSET).weekday() + 1) % 7
        weekend = dow == 0 or dow == 6
        drive_chance = 0.75 if weekend else 0.5
        did_drive = rand() < drive_chance
        distance = round(6 + rand() * (110 if weekend else 62), 1) if did_drive else 0
        minutes = round(distance * (1.1 + rand() * 0.9)) if did_drive else 0
        energy = round(distance * (0.135 + rand() * 0.05), 2) if distance > 0 else 0
        charged = rand() < 0.28
        charge_kwh = round(18 + rand() * 34, 2) if charged else 0
        unit_price = 1.7 if rand() < 0.2 else 0.55 + rand() * 0.35
        cost = round(charge_kwh * unit_price, 2) if charged else 0

        battery = max(9.0, min(98.0, battery - (distance / 5.2) * 1.05))
        if charged:
            battery = min(98.0, battery + charge_kwh * 1.6)
        odometer += distance

        rows.append(
            {
                "day": key,
                "start": from_ms(start),
                "drives": (2 if rand() < 0.35 else 1) if did_drive else 0,
                "distance": distance,
                "minutes": minutes,
                "max_speed": round(78 + rand() * 42) if did_drive else 0,
                "energy_kwh": energy,
                "charges": 1 if charged else 0,
                "charge_kwh": charge_kwh,
                "charge_cost": cost,
                "battery": round(battery, 1),
                "odometer": round(odometer, 2),
                "outside_temp": round(12 + rand() * 14, 1),
            }
        )
    return rows


def build_battery(days: int, daily, bucket_sec: int):
    rand = seeded(8891)
    start = local_midnight(days - 1)
    now = now_ms()
    step = max(bucket_sec, 1800) * 1000
    points = []

    ts = start
    while ts <= now:
        idx = (ts - start) // DAY_MS
        i = min(max(idx, 0), len(daily) - 1)
        progress = min(max((ts - (start + idx * DAY_MS)) / DAY_MS, 0), 1)
        from_level = daily[i - 1]["battery"] if i > 0 else max(8, daily[i]["battery"] - 8)
        to_level = daily[i]["battery"]
        level = from_level + (to_level - from_level) * progress + (rand() - 0.5) * 0.8
        level = max(5, min(100, level))
        points.append(
            {
                "t": from_ms(ts),
                "battery": round(level, 0),
                "range": round(level * 4.12, 1),
                "odometer": daily[i]["odometer"],
                "outside_temp": daily[i]["outside_temp"],
            }
        )
        ts += step
    return points


def haversine(a, b) -> float:
    """两个坐标之间的球面距离（km）。"""
    radius = 6371.0

    def to_rad(deg):
        return deg * math.pi / 180

    d_lat = to_rad(b["latitude"] - a["latitude"])
    d_lng = to_rad(b["longitude"] - a["longitude"])
    lat1 = to_rad(a["latitude"])
    lat2 = to_rad(b["latitude"])
    h = (
        math.sin(d_lat / 2) * math.sin(d_lat / 2)
        + math.cos(lat1) * math.cos(lat2) * math.sin(d_lng / 2) * math.sin(d_lng / 2)
    )
    return 2 * radius * math.asin(math.sqrt(h))


def build_drives(days: int, daily, limit: int, offset: int):
    rand = seeded(4242)
    now = now_ms()
    rows = []

    for i in range(days):
        row = daily[i] if i < len(daily) else None
        if not row or not row["drives"]:
            continue
        day_start = local_midnight(days - 1 - i)
        for k in range(row["drives"]):
            start = day_start + (8 + k * 6 + rand() * 3) * 3600000
            if start > now - 15 * 60000:
                continue
            duration = max(4, round(row["minutes"] / row["drives"]))
            distance = round(row["distance"] / row["drives"], 1)
            energy = round(row["energy_kwh"] / row["drives"], 2)
            rows.append(
                {
                    "id": int(local_date_str(day_start).replace("-", "")) * 10 + k,
                    "startDate": from_ms(start),
                    "endDate": from_ms(start + duration * 60000),
                    "distance": distance,
                    "durationMin": duration,
                    "speedMax": round(72 + rand() * 48),
                    "powerMax": round(60 + rand() * 80),
                    "outsideTempAvg": round(12 + rand() * 14, 1),
                    "insideTempAvg": round(20 + rand() * 6, 1),
                    "ascent": round(rand() * 90),
                    "descent": round(rand() * 80),
                    "startRange": round(300 + rand() * 60, 0),
                    "endRange": round(250 + rand() * 50, 0),
                    "startAddress": PLACES[int(rand() * len(PLACES))],
                    "endAddress": PLACES[int(rand() * len(PLACES))],
                    "energyKwh": energy,
                    "avgSpeed": round(distance / (duration / 60), 1) if duration > 0 else None,
                    "efficiency": round((energy / distance) * 100, 1) if distance > 0 else None,
                }
            )

    rows.sort(key=lambda item: item["startDate"], reverse=True)

    return {
        "total": len(rows),
        "distance": round(sum(item["distance"] for item in rows), 1),
        "limit": limit,
        "offset": offset,
        "items": rows[offset : offset + limit],
    }


def build_charges(days: int, daily, limit: int, offset: int):
    rand = seeded(777)
    now = now_ms()
    rows = []

    for i in range(days):
        row = daily[i] if i < len(daily) else None
        if not row or not row["charges"]:
            continue
        day_start = local_midnight(days - 1 - i)
        # 一半在家里过夜充，一半白天补电
        start = day_start + (0.6 if rand() < 0.5 else 22) * 3600000
        if start > now - 20 * 60000:
            continue
        duration_min = round((row["charge_kwh"] / (60 if rand() < 0.25 else 7)) * 60 + 8)
        start_level = max(8, round(row["battery"] - row["charge_kwh"] * 1.55))
        max_power = round(120 + rand() * 60) if rand() < 0.25 else round(6 + rand() * 5)
        max_voltage = 400 if rand() < 0.25 else 228
        fast = rand() < 0.25
        location = PLACES[int(rand() * len(PLACES))]
        rows.append(
            {
                "id": int(local_date_str(day_start).replace("-", "")) * 10,
                "startDate": from_ms(start),
                "endDate": from_ms(start + duration_min * 60000),
                "durationMin": duration_min,
                "energyAdded": row["charge_kwh"],
                "energyUsed": round(row["charge_kwh"] * 1.06, 2),
                "startBattery": start_level,
                "endBattery": round(row["battery"]),
                "cost": row["charge_cost"],
                "outsideTempAvg": row["outside_temp"],
                "maxPower": max_power,
                "maxVoltage": max_voltage,
                "fast": fast,
                "location": location,
            }
        )

    rows.sort(key=lambda item: item["startDate"], reverse=True)

    return {
        "total": len(rows),
        "energyKwh": round(sum(item["energyAdded"] for item in rows), 2),
        "cost": round(sum(item["cost"] for item in rows), 2),
        "limit": limit,
        "offset": offset,
        "items": rows[offset : offset + limit],
    }


def build_states(days: int):
    rand = seeded(31337)
    per_day = [
        {"state": "asleep", "base": 13 * 3600, "vary": 3 * 3600},
        {"state": "online", "base": 5 * 3600, "vary": 2 * 3600},
        {"state": "driving", "base": 1.6 * 3600, "vary": 1.2 * 3600},
        {"state": "charging", "base": 1.1 * 3600, "vary": 0.8 * 3600},
        {"state": "offline", "base": 1.2 * 3600, "vary": 1.5 * 3600},
    ]
    totals = {}
    daily = []

    for i in range(days - 1, -1, -1):
        key = local_date_str(local_midnight(i))
        for item in per_day:
            secs = max(0, round(item["base"] + (rand() - 0.5) * item["vary"]))
            totals[item["state"]] = totals.get(item["state"], 0) + secs
            daily.append({"day": key, "state": item["state"], "seconds": secs})

    by_state = sorted(
        ({"state": key, "seconds": value, "n": days} for key, value in totals.items()),
        key=lambda item: item["seconds"],
        reverse=True,
    )

    return {"byState": by_state, "daily": daily}


def build_track(track_id, base_date=None):
    rand = seeded(track_id or 1234)
    count = 180
    points = []
    lat = HOME["lat"]
    lng = HOME["lng"]
    battery = 80.0
    if isinstance(base_date, datetime):
        t = to_ms(base_date)
    elif base_date is not None:
        t = int(base_date)
    else:
        t = now_ms() - 3600000
    t += 60000

    for i in range(count):
        angle = math.sin(i / 14) * 1.4 + rand() * 0.25
        lat += math.cos(angle) * 0.0016
        lng += math.sin(angle) * 0.0019
        battery -= 0.055 + rand() * 0.02
        points.append(
            {
                "date": from_ms(t),
                "latitude": round(lat, 6),
                "longitude": round(lng, 6),
                "speed": round(abs(math.sin(i / 9)) * 92 + rand() * 8),
                "power": round(rand() * 90),
                "battery_level": round(battery),
                "elevation": round(8 + rand() * 30),
                "inside_temp": round(21 + rand() * 3, 1),
                "outside_temp": round(16 + rand() * 6, 1),
            }
        )
        t += 30000
    return points
