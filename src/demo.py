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


def build_charging_analysis(days, items):
    """聚合演示充电会话，daily 补齐时间轴；数值与 /api/charges 使用同一批会话。"""
    rows = list(items or [])
    axis_days = min(max(int(days or 30), 1), 180)

    total = len(rows)
    energy_added = 0.0
    energy_used = 0.0
    cost = 0.0
    minutes = 0
    max_power = 0.0
    power_sum = 0.0
    power_count = 0

    fast = {"count": 0, "energy": 0.0, "cost": 0.0, "minutes": 0}
    slow = {"count": 0, "energy": 0.0, "cost": 0.0, "minutes": 0}
    locations = {}
    daily_map = {}

    for item in rows:
        if not item:
            continue
        added = float(item.get("energyAdded") or 0)
        used = float(item.get("energyUsed") or 0)
        item_cost = float(item.get("cost") or 0)
        item_minutes = int(round(float(item.get("durationMin") or 0)))

        energy_added += added
        energy_used += used
        cost += item_cost
        minutes += item_minutes

        mp = item.get("maxPower")
        if mp is not None:
            mpf = float(mp)
            power_sum += mpf
            power_count += 1
            if mpf > max_power:
                max_power = mpf

        bucket = fast if item.get("fast") else slow
        bucket["count"] += 1
        bucket["energy"] += added
        bucket["cost"] += item_cost
        bucket["minutes"] += item_minutes

        loc_name = item.get("location") or "未知位置"
        loc = locations.get(loc_name)
        if not loc:
            loc = {"location": loc_name, "count": 0, "energy": 0.0, "cost": 0.0, "fastCount": 0}
            locations[loc_name] = loc
        loc["count"] += 1
        loc["energy"] += added
        loc["cost"] += item_cost
        if item.get("fast"):
            loc["fastCount"] += 1

        start = item.get("startDate")
        if start is not None:
            day = local_date_str(to_ms(start))
            drow = daily_map.get(day)
            if not drow:
                drow = {"count": 0, "energy": 0.0, "cost": 0.0}
                daily_map[day] = drow
            drow["count"] += 1
            drow["energy"] += added
            drow["cost"] += item_cost

    daily = []
    for i in range(axis_days - 1, -1, -1):
        day = local_date_str(local_midnight(i))
        drow = daily_map.get(day) or {}
        daily.append(
            {
                "day": day,
                "count": drow.get("count", 0),
                "energy": round(drow.get("energy", 0.0), 2),
                "cost": round(drow.get("cost", 0.0), 2),
            }
        )

    by_location = sorted(
        locations.values(), key=lambda row: (-row["energy"], -row["count"], row["location"])
    )

    return {
        "days": int(days),
        "total": total,
        "energyAdded": round(energy_added, 2),
        "energyUsed": round(energy_used, 2),
        "cost": round(cost, 2),
        "minutes": minutes,
        "efficiency": round(energy_added / energy_used, 4) if energy_used > 0 else None,
        "unitPrice": round(cost / energy_added, 4) if energy_added > 0 else None,
        "avgMaxPower": round(power_sum / power_count, 1) if power_count > 0 else None,
        "maxPower": round(max_power, 1),
        "fast": {
            "count": fast["count"],
            "energy": round(fast["energy"], 2),
            "cost": round(fast["cost"], 2),
            "minutes": fast["minutes"],
        },
        "slow": {
            "count": slow["count"],
            "energy": round(slow["energy"], 2),
            "cost": round(slow["cost"], 2),
            "minutes": slow["minutes"],
        },
        "byLocation": [
            {
                "location": row["location"],
                "count": row["count"],
                "energy": round(row["energy"], 2),
                "cost": round(row["cost"], 2),
                "fastCount": row["fastCount"],
            }
            for row in by_location
        ],
        "daily": daily,
    }


def build_battery_health(days: int, daily=None):
    """满电续航演示点：180 天内缓慢下降约 4.5 km，带轻微波动，同一天结果稳定。"""
    day_count = min(max(int(days or 30), 1), 180)
    efficiency = 145.0  # Wh/km，用于估算可用电池容量
    points = []

    for i in range(day_count - 1, -1, -1):
        day_start = local_midnight(i)
        day = local_date_str(day_start)
        rand = seeded(int(day.replace("-", "")) * 7 + 13)
        # 以 180 天为固定标尺，保证不同 days 参数下同一天的数值一致
        age = 180 - i
        full_range = 406.2 - age * 0.025 + (rand() - 0.5) * 0.9
        level = 52 + rand() * 44
        points.append(
            {
                "day": day,
                "fullRange": round(full_range, 1),
                "level": round(level),
                "ratedRange": round(full_range * level / 100.0, 1),
                "outsideTemp": round(11 + rand() * 15, 1),
                "odometer": round(58140.0 - i * 37 + (rand() - 0.5) * 20, 1),
                "samples": 60 + int(rand() * 180),
            }
        )

    ranges = [p["fullRange"] for p in points]
    first = ranges[0] if ranges else None
    current = ranges[-1] if ranges else None
    change = round(current - first, 1) if ranges else None
    change_pct = round(change / first * 100.0, 2) if (ranges and first) else None

    return {
        "days": day_count,
        "points": points,
        "summary": {
            "samples": sum(p["samples"] for p in points),
            "days": len(points),
            "current": current,
            "first": first,
            "change": change,
            "changePct": change_pct,
            "min": round(min(ranges), 1) if ranges else None,
            "max": round(max(ranges), 1) if ranges else None,
            "estimatedCapacityKwh": round(current * efficiency / 1000.0, 2)
            if current is not None
            else None,
        },
    }


def build_vampire_drain(days: int):
    """夜间静置掉电演示：每天 1~2 段，单日掉电 0.3~1.5%，按日期固定种子可复现。"""
    day_count = min(max(int(days or 30), 1), 180)
    rows = build_daily(day_count)
    segments = []
    daily = []

    for row in rows:
        day = row["day"]
        rand = seeded(int(day.replace("-", "")) * 11 + 5)
        temp = row["outside_temp"]
        day_loss = round(0.3 + rand() * 1.2, 2)
        two = rand() < 0.45
        day_start = row["start"]
        if two:
            # 两段：深夜 + 凌晨
            specs = [
                (21.5 + rand() * 1.0, 2.0 + rand() * 2.5, 0.45),
                (2.5 + rand() * 1.0, 3.0 + rand() * 2.5, 0.55),
            ]
        else:
            specs = [(21.5 + rand() * 1.5, 5.0 + rand() * 4.0, 1.0)]

        day_hours = 0.0
        day_loss_sum = 0.0
        for offset_h, hours, share in specs:
            # day_loss 是“全天掉电百分比”，按静置时长折算，避免短时段被放大成 %/天
            loss = round(day_loss * share * (hours / 24.0), 2)
            if loss <= 0:
                continue
            start = day_start + timedelta(hours=offset_h)
            end = start + timedelta(hours=hours)
            seg = {
                "start": start,
                "end": end,
                "hours": round(hours, 2),
                "lossPct": loss,
                "pctPerDay": round(loss / hours * 24.0, 2),
                "rangeLost": round(loss * 4.1, 2),
                "temp": temp,
            }
            segments.append(seg)
            day_hours += hours
            day_loss_sum += loss

        if day_hours > 0:
            daily.append(
                {
                    "day": day,
                    "segments": len(specs),
                    "hours": round(day_hours, 1),
                    "lossPct": round(day_loss_sum, 1),
                    "pctPerDay": round(day_loss_sum / day_hours * 24.0, 2),
                    "temp": temp,
                }
            )

    segments.sort(key=lambda s: s["start"], reverse=True)
    if not segments:
        return {
            "days": day_count,
            "summary": {
                "segments": 0,
                "parkedHours": 0,
                "lostPct": 0,
                "avgPctPerDay": 0,
                "lostKm": 0,
                "avgTemp": None,
                "maxSegment": None,
            },
            "daily": [],
            "segments": [],
        }

    total_hours = sum(s["hours"] for s in segments)
    total_loss = sum(s["lossPct"] for s in segments)
    total_km = sum(s["rangeLost"] for s in segments)
    avg_temp = sum(s["temp"] * s["hours"] for s in segments) / total_hours if total_hours > 0 else None
    max_seg = max(segments, key=lambda s: s["pctPerDay"])

    def public(seg):
        return {
            "start": seg["start"],
            "end": seg["end"],
            "hours": seg["hours"],
            "lossPct": seg["lossPct"],
            "pctPerDay": seg["pctPerDay"],
            "rangeLost": seg["rangeLost"],
            "temp": seg["temp"],
        }

    return {
        "days": day_count,
        "summary": {
            "segments": len(segments),
            "parkedHours": round(total_hours, 1),
            "lostPct": round(total_loss, 1),
            "avgPctPerDay": round(total_loss / total_hours * 24.0, 2) if total_hours > 0 else 0,
            "lostKm": round(total_km, 1),
            "avgTemp": round(avg_temp, 1) if avg_temp is not None else None,
            "maxSegment": public(max_seg),
        },
        "daily": daily,
        "segments": [public(seg) for seg in segments[:100]],
    }


def build_driving_behavior(days, daily, drives_items):
    """驾驶行为演示：按每日里程生成速度分布/急加减速/回收，按日期固定种子可复现。"""
    rows = list(daily or [])
    items = list(drives_items or [])
    bucket_labels = ["0-20", "20-40", "40-60", "60-80", "80-100", "100-120", "120+"]
    base_weights = [0.08, 0.27, 0.32, 0.21, 0.08, 0.03, 0.01]
    bucket_counts = [0] * len(bucket_labels)

    total_distance = 0.0
    total_minutes = 0
    total_regen = 0.0
    total_drive = 0.0
    total_accel = 0
    total_brake = 0
    out_daily = []

    for row in rows:
        if not row:
            continue
        day = row["day"]
        rand = seeded(int(str(day).replace("-", "")) * 17 + 3)
        distance = float(row.get("distance") or 0)
        total_distance += distance
        total_minutes += int(round(float(row.get("minutes") or 0)))

        if distance > 0:
            accel = int(rand() * 7)
            brake = int(rand() * 7)
            samples = max(10, round(distance * 9 + rand() * 12))
            weights = [max(0.005, w * (0.8 + rand() * 0.4)) for w in base_weights]
            weight_sum = sum(weights)
            allocated = 0
            for i, w in enumerate(weights):
                count = int(round(samples * w / weight_sum))
                bucket_counts[i] += count
                allocated += count
            bucket_counts[3] += samples - allocated  # 余数归入 60-80 保持总数一致
            if bucket_counts[3] < 0:
                bucket_counts[0] -= bucket_counts[3]
                bucket_counts[3] = 0

            share = 0.15 + rand() * 0.07
            total_energy = distance * (0.13 + rand() * 0.04)
            total_regen += total_energy * share
            total_drive += total_energy * (1.0 - share)
            total_accel += accel
            total_brake += brake
        else:
            accel = 0
            brake = 0

        out_daily.append(
            {
                "day": day,
                "distance": round(distance, 1),
                "accel": accel,
                "brake": brake,
            }
        )

    summary_distance = total_distance
    summary_minutes = total_minutes
    if items:
        drive_count = len(items)
        max_speed = max((float(it.get("speedMax") or 0) for it in items), default=0.0)
    else:
        drive_count = sum(int(r.get("drives") or 0) for r in rows if r)
        max_speed = max((float(r.get("max_speed") or 0) for r in rows if r), default=0.0)

    avg_speed = summary_distance / (summary_minutes / 60.0) if summary_minutes > 0 else None
    events_per_100 = (total_accel + total_brake) / summary_distance * 100.0 if summary_distance > 0 else None
    regen_total = total_regen + total_drive
    samples = sum(bucket_counts)

    return {
        "days": int(days),
        "summary": {
            "drives": drive_count,
            "distance": round(summary_distance, 1),
            "minutes": summary_minutes,
            "avgSpeed": round(avg_speed, 1) if avg_speed is not None else None,
            "maxSpeed": round(max_speed, 1),
            "accelEvents": total_accel,
            "brakeEvents": total_brake,
            "eventsPer100km": round(events_per_100, 1) if events_per_100 is not None else None,
            "regenKwh": round(total_regen, 2),
            "regenShare": round(total_regen / regen_total, 4) if regen_total > 0 else None,
            "driveKwh": round(total_drive, 2),
            "samples": samples,
        },
        "speedBuckets": [
            {"label": label, "count": count} for label, count in zip(bucket_labels, bucket_counts)
        ],
        "daily": out_daily,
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
