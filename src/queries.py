"""全部只读 SQL。

约定：
- 只做 SELECT，不修改 TeslaMate 表结构；
- 所有位置类查询都带时间窗，避免 positions 变大后全表扫描；
- 时间比较统一使用 (now() at time zone 'UTC')，不受数据库会话时区影响。
"""

from datetime import datetime, timedelta, timezone

from . import config, db, geocode, util

TZ = config.app.tz

DEFAULT_DAYS = 3650

_CAR_FIELDS = "id, name, model, vin, marketing_name, trim_badging, efficiency, exterior_color"


def norm_days(days, max_days: int = DEFAULT_DAYS) -> int:
    """规范化 days 参数，0 或负数表示“全部”。"""
    aliases = {"week": 7, "month": 30, "year": 365}
    if isinstance(days, str):
        alias = aliases.get(days.strip().lower())
        if alias is not None:
            days = alias
    n = util.parse_int(days)
    if n is None or n <= 0:
        return max_days
    return min(n, max_days)


def bucket_for(days: int) -> int:
    if days <= 2:
        return 60
    if days <= 14:
        return 600
    if days <= 60:
        return 3600
    if days <= 200:
        return 10800
    return 86400


def _num(value, default=0.0) -> float:
    return util.to_float(value, default)


def _downsample_track(points, max_points=1000):
    """去掉连续重复坐标，并在点数过多时均匀抽样，保留首尾点与完整轨迹形状。"""
    if not points:
        return []
    deduped = []
    last = None
    for p in points:
        key = (p.get("latitude"), p.get("longitude"))
        if key != last:
            deduped.append(p)
            last = key
    n = len(deduped)
    if n <= max_points:
        return deduped
    step = (n - 1) / float(max_points - 1)
    sampled = [deduped[int(round(i * step))] for i in range(max_points)]
    sampled[0] = deduped[0]
    sampled[-1] = deduped[-1]
    return sampled


def _coord_label(lat, lng):
    """TeslaMate 尚未反查地址时，用经纬度兜底展示。"""
    la = util.to_float(lat, None)
    ln = util.to_float(lng, None)
    if la is None or ln is None:
        return None
    return "%.5f, %.5f" % (la, ln)


def resolve_car_id(car_id):
    n = util.parse_int(car_id)
    if n is not None:
        return n
    rows = db.query("select id from cars order by id limit 1")
    return rows[0]["id"] if rows else None


# --- meta -----------------------------------------------------------------


def get_meta():
    cars = db.query("select {} from cars order by id".format(_CAR_FIELDS))
    settings = db.query(
        "select unit_of_length, unit_of_temperature, preferred_range, language, theme_mode"
        " from settings order by id limit 1"
    )
    counts = db.query(
        """select 'positions' as name, count(*)::int as n from positions
           union all select 'drives', count(*)::int from drives
           union all select 'charging_processes', count(*)::int from charging_processes
           union all select 'charges', count(*)::int from charges
           union all select 'states', count(*)::int from states
           union all select 'geofences', count(*)::int from geofences
           union all select 'updates', count(*)::int from updates"""
    )
    date_range = db.query("select min(date) as first, max(date) as last from positions")
    version = db.query("select version() as version")

    counts_obj = {row["name"]: row["n"] for row in counts}
    version_text = str((version[0] or {}).get("version") or "").split(" ")[:2]

    return {
        "cars": cars,
        "settings": settings[0] if settings else {},
        "counts": counts_obj,
        "range": date_range[0] if date_range else {},
        "pgVersion": " ".join(version_text),
        "timezone": TZ,
        "serverTime": datetime.now(timezone.utc),
    }


# --- summary --------------------------------------------------------------

_PERIOD_ENERGY_SQL = """with p as (
       select drive_id, date, power, lead(date) over (partition by drive_id order by date) as nd
       from positions
       where car_id = %s and drive_id is not null and date >= (now() at time zone 'UTC') - make_interval(days => %s)
     )
     select coalesce(sum(power * extract(epoch from (nd - date)) / 3600.0), 0) as kwh
     from p where nd is not null"""

_TOTAL_ENERGY_SQL = """with p as (
       select drive_id, date, power, lead(date) over (partition by drive_id order by date) as nd
       from positions
       where car_id = %s and drive_id is not null
     )
     select coalesce(sum(power * extract(epoch from (nd - date)) / 3600.0), 0) as kwh
     from p where nd is not null"""


def get_summary(car_id_input, days_input):
    car_id = resolve_car_id(car_id_input)
    if car_id is None:
        raise ValueError("数据库中没有车辆记录")
    days = norm_days(days_input, 3650)

    car = db.query("select {} from cars where id = %s".format(_CAR_FIELDS), (car_id,))
    position = db.query(
        "select * from positions where car_id = %s order by date desc limit 1", (car_id,)
    )
    state = db.query(
        "select state, start_date, end_date from states where car_id = %s order by start_date desc limit 1",
        (car_id,),
    )
    software = db.query(
        "select version, start_date from updates where car_id = %s order by start_date desc limit 1",
        (car_id,),
    )
    total_drives = db.query(
        """select count(*)::int as drives, coalesce(sum(distance), 0) as distance,
                  coalesce(sum(duration_min), 0)::int as minutes, coalesce(max(speed_max), 0) as max_speed,
                  min(start_date) as first_drive
           from drives where car_id = %s""",
        (car_id,),
    )
    total_charges = db.query(
        """select count(*)::int as n, coalesce(sum(charge_energy_added), 0) as kwh,
                  coalesce(sum(cost), 0) as cost, coalesce(sum(duration_min), 0)::int as minutes
           from charging_processes where car_id = %s""",
        (car_id,),
    )
    period_drives = db.query(
        """select count(*)::int as drives, coalesce(sum(distance), 0) as distance,
                  coalesce(sum(duration_min), 0)::int as minutes, coalesce(max(speed_max), 0) as max_speed
           from drives where car_id = %s and start_date >= (now() at time zone 'UTC') - make_interval(days => %s)""",
        (car_id, days),
    )
    period_charges = db.query(
        """select count(*)::int as n, coalesce(sum(charge_energy_added), 0) as kwh,
                  coalesce(sum(cost), 0) as cost
           from charging_processes where car_id = %s and start_date >= (now() at time zone 'UTC') - make_interval(days => %s)""",
        (car_id, days),
    )
    period_energy = db.query(_PERIOD_ENERGY_SQL, (car_id, days))
    total_energy = db.query(_TOTAL_ENERGY_SQL, (car_id,))
    versions = db.query("select count(*)::int as n from updates where car_id = %s", (car_id,))
    period_battery = db.query(
        """select min(battery_level) as min_level, max(battery_level) as max_level,
                  avg(battery_level) as avg_level
           from positions
           where car_id = %s and date >= (now() at time zone 'UTC') - make_interval(days => %s)""",
        (car_id, days),
    )

    p = position[0] if position else None
    pb = period_battery[0] if period_battery else {}
    level = _num(p.get("battery_level"), None) if p else None
    rated = _num(p.get("rated_battery_range_km"), None) if p else None
    full_range = (rated / (level / 100.0)) if (rated is not None and level is not None and level > 0) else None
    battery_info = {
        "level": level,
        "usableLevel": _num(p.get("usable_battery_level"), None) if p else None,
        "ratedRange": rated,
        "idealRange": _num(p.get("ideal_battery_range_km"), None) if p else None,
        "estRange": _num(p.get("est_battery_range_km"), None) if p else None,
        "fullRangeEstimate": round(full_range, 1) if full_range is not None else None,
        "periodMinLevel": _num(pb.get("min_level"), None),
        "periodMaxLevel": _num(pb.get("max_level"), None),
        "periodAvgLevel": _num(pb.get("avg_level"), None),
    }
    s = state[0] if state else None
    td = total_drives[0]
    tc = total_charges[0]
    pd = period_drives[0]
    pc = period_charges[0]
    period_kwh = _num(period_energy[0]["kwh"], 0.0)
    total_kwh = _num(total_energy[0]["kwh"], 0.0)

    total_distance = _num(td["distance"], 0.0)
    period_distance = _num(pd["distance"], 0.0)

    return {
        "car": car[0] if car else None,
        "status": {
            "state": s["state"] if s else None,
            "stateSince": s["start_date"] if s else None,
            "position": p,
            "software": software[0]["version"] if software else None,
            "softwareAt": software[0]["start_date"] if software else None,
            "updateCount": versions[0]["n"],
        },
        "battery": battery_info,
        "totals": {
            "drives": td["drives"],
            "distance": total_distance,
            "minutes": td["minutes"],
            "maxSpeed": td["max_speed"],
            "energyKwh": total_kwh,
            "odometer": p["odometer"] if p and p.get("odometer") else None,
            "firstDrive": td["first_drive"],
            "charges": tc["n"],
            "chargeKwh": _num(tc["kwh"], 0.0),
            "chargeCost": _num(tc["cost"], 0.0),
            "chargeMinutes": tc["minutes"],
            "efficiency": (total_kwh / total_distance) * 100 if total_distance > 0 else None,
        },
        "period": {
            "days": days,
            "drives": pd["drives"],
            "distance": period_distance,
            "minutes": pd["minutes"],
            "maxSpeed": pd["max_speed"],
            "energyKwh": period_kwh,
            "charges": pc["n"],
            "chargeKwh": _num(pc["kwh"], 0.0),
            "chargeCost": _num(pc["cost"], 0.0),
            "efficiency": (period_kwh / period_distance) * 100 if period_distance > 0 else None,
            "avgSpeed": (period_distance / (pd["minutes"] / 60)) if pd["minutes"] > 0 else None,
        },
    }


# --- time series ----------------------------------------------------------


def get_timeseries(car_id_input, days_input):
    car_id = resolve_car_id(car_id_input)
    if car_id is None:
        return {"battery": [], "daily": [], "bucketSec": 0}
    days = norm_days(days_input, 3650)
    bucket = bucket_for(days)

    battery = db.query(
        """select to_timestamp(floor(extract(epoch from date) / %s) * %s) as t,
                  avg(battery_level) as battery,
                  avg(rated_battery_range_km) as range,
                  avg(odometer) as odometer,
                  avg(outside_temp) as outside_temp
           from positions
           where car_id = %s and date >= (now() at time zone 'UTC') - make_interval(days => %s)
           group by 1 order by 1""",
        (bucket, bucket, car_id, days),
    )

    daily = db.query(
        """with axis as (
             select generate_series(
               ((now() at time zone %s)::date - (%s::int - 1))::timestamp,
               (now() at time zone %s)::date::timestamp,
               interval '1 day')::date as day
           ), d as (
             select (start_date at time zone 'UTC' at time zone %s)::date as day,
                    count(*)::int as drives, coalesce(sum(distance), 0) as distance,
                    coalesce(sum(duration_min), 0)::int as minutes, coalesce(max(speed_max), 0) as max_speed
             from drives where car_id = %s and start_date >= (now() at time zone 'UTC') - make_interval(days => %s)
             group by 1
           ), en as (
             select (dr.start_date at time zone 'UTC' at time zone %s)::date as day,
                    sum(x.kwh) as kwh
             from (
               select drive_id, sum(power * extract(epoch from (nd - date)) / 3600.0) as kwh
               from (
                 select drive_id, date, power, lead(date) over (partition by drive_id order by date) as nd
                 from positions
                 where car_id = %s and drive_id is not null and date >= (now() at time zone 'UTC') - make_interval(days => %s)
               ) s where nd is not null group by drive_id
             ) x join drives dr on dr.id = x.drive_id
             group by 1
           ), c as (
             select (start_date at time zone 'UTC' at time zone %s)::date as day,
                    count(*)::int as charges, coalesce(sum(charge_energy_added), 0) as kwh,
                    coalesce(sum(cost), 0) as cost,
                    coalesce(sum(cost), 0) / nullif(sum(charge_energy_added), 0) as unit_price
             from charging_processes where car_id = %s and start_date >= (now() at time zone 'UTC') - make_interval(days => %s)
             group by 1
           )
           select a.day,
                  coalesce(d.drives, 0) as drives,
                  coalesce(d.distance, 0) as distance,
                  coalesce(d.minutes, 0) as minutes,
                  coalesce(d.max_speed, 0) as max_speed,
                  coalesce(en.kwh, 0) as energy_kwh,
                  coalesce(c.charges, 0) as charges,
                  coalesce(c.kwh, 0) as charge_kwh,
                  coalesce(c.cost, 0) as charge_cost
           from axis a
           left join d on d.day = a.day
           left join en on en.day = a.day
           left join c on c.day = a.day
           order by a.day""",
        (TZ, days, TZ, TZ, car_id, days, TZ, car_id, days, TZ, car_id, days),
    )

    return {"days": days, "bucketSec": bucket, "battery": battery, "daily": daily}


# --- states ---------------------------------------------------------------


def get_states(car_id_input, days_input):
    car_id = resolve_car_id(car_id_input)
    days = norm_days(days_input, 3650)
    if car_id is None:
        return {"days": days, "byState": [], "daily": []}

    totals = db.query(
        """select state, sum(extract(epoch from (coalesce(end_date, now() at time zone 'UTC') - start_date))) as seconds,
                  count(*)::int as n
           from states
           where car_id = %s and coalesce(end_date, now() at time zone 'UTC') >= (now() at time zone 'UTC') - make_interval(days => %s)
           group by 1 order by 2 desc""",
        (car_id, days),
    )
    daily = db.query(
        """select (start_date at time zone 'UTC' at time zone %s)::date as day, state,
                  sum(extract(epoch from (coalesce(end_date, now() at time zone 'UTC') - start_date))) as seconds
           from states
           where car_id = %s and coalesce(end_date, now() at time zone 'UTC') >= (now() at time zone 'UTC') - make_interval(days => %s)
           group by 1, 2 order by 1""",
        (TZ, car_id, days),
    )

    return {"days": days, "byState": totals, "daily": daily}


# --- drives ---------------------------------------------------------------


def energy_for_drives(ids):
    if not ids:
        return {}
    rows = db.query(
        """with p as (
             select drive_id, date, power, lead(date) over (partition by drive_id order by date) as nd
             from positions where drive_id = any(%s::int[])
           )
           select drive_id, sum(power * extract(epoch from (nd - date)) / 3600.0) as kwh
           from p where nd is not null group by drive_id""",
        (list(ids),),
    )
    return {row["drive_id"]: _num(row["kwh"], 0.0) for row in rows}


def get_drives(car_id_input, days_input, limit_input, offset_input):
    car_id = resolve_car_id(car_id_input)
    days = norm_days(days_input, 3650)
    limit = min(max(util.parse_int(limit_input) or 50, 1), 200)
    offset = max(util.parse_int(offset_input) or 0, 0)
    if car_id is None:
        return {"days": days, "total": 0, "limit": limit, "offset": offset, "items": []}

    rows = db.query(
        """select d.id, d.start_date, d.end_date, d.distance, d.duration_min, d.speed_max, d.power_max,
                  d.outside_temp_avg, d.inside_temp_avg, d.ascent, d.descent,
                  d.start_rated_range_km, d.end_rated_range_km,
                  d.start_ideal_range_km, d.end_ideal_range_km,
                  d.start_address_id, d.end_address_id,
                  sa.display_name as start_address, ea.display_name as end_address,
                  sp.latitude as start_lat, sp.longitude as start_lng,
                  ep.latitude as end_lat, ep.longitude as end_lng
           from drives d
           left join addresses sa on sa.id = d.start_address_id
           left join addresses ea on ea.id = d.end_address_id
           left join positions sp on sp.id = d.start_position_id
           left join positions ep on ep.id = d.end_position_id
           where d.car_id = %s and d.start_date >= (now() at time zone 'UTC') - make_interval(days => %s)
           order by d.start_date desc
           limit %s offset %s""",
        (car_id, days, limit, offset),
    )
    count = db.query(
        """select count(*)::int as n, coalesce(sum(distance), 0) as distance
           from drives where car_id = %s and start_date >= (now() at time zone 'UTC') - make_interval(days => %s)""",
        (car_id, days),
    )

    ids = [row["id"] for row in rows]
    energy = energy_for_drives(ids)

    # TeslaMate 尚未反查地址时，批量用经纬度查中文地名
    need = []
    for row in rows:
        if not row["start_address"]:
            need.append((row["start_lat"], row["start_lng"]))
        if not row["end_address"]:
            need.append((row["end_lat"], row["end_lng"]))
    names = geocode.reverse_many(need) if need else []
    name_idx = 0

    items = []
    for row in rows:
        kwh = energy.get(row["id"], 0.0)
        duration = row["duration_min"]
        hours = duration / 60 if duration else 0
        distance = _num(row["distance"], 0.0)
        if row["start_address"]:
            start_address = row["start_address"]
        else:
            start_address = names[name_idx] or _coord_label(row["start_lat"], row["start_lng"])
            name_idx += 1
        if row["end_address"]:
            end_address = row["end_address"]
        else:
            end_address = names[name_idx] or _coord_label(row["end_lat"], row["end_lng"])
            name_idx += 1
        items.append(
            {
                "id": row["id"],
                "startDate": row["start_date"],
                "endDate": row["end_date"],
                "distance": distance,
                "durationMin": duration,
                "speedMax": row["speed_max"],
                "powerMax": row["power_max"],
                "outsideTempAvg": row["outside_temp_avg"],
                "insideTempAvg": row["inside_temp_avg"],
                "ascent": row["ascent"],
                "descent": row["descent"],
                "startRange": _num(row["start_rated_range_km"], None) or None,
                "endRange": _num(row["end_rated_range_km"], None) or None,
                "startAddress": start_address,
                "endAddress": end_address,
                "energyKwh": kwh,
                "avgSpeed": distance / hours if hours > 0 else None,
                "efficiency": (kwh / distance) * 100 if distance > 0 else None,
            }
        )

    return {
        "days": days,
        "total": count[0]["n"],
        "distance": _num(count[0]["distance"], 0.0),
        "limit": limit,
        "offset": offset,
        "items": items,
    }


def get_drive(drive_id):
    drive_id = util.parse_int(drive_id)
    if drive_id is None:
        raise ValueError("无效的行程 ID")

    drive = db.query(
        """select d.*, sa.display_name as start_address, ea.display_name as end_address,
                  sp.latitude as start_lat, sp.longitude as start_lng,
                  ep.latitude as end_lat, ep.longitude as end_lng
           from drives d
           left join addresses sa on sa.id = d.start_address_id
           left join addresses ea on ea.id = d.end_address_id
           left join positions sp on sp.id = d.start_position_id
           left join positions ep on ep.id = d.end_position_id
           where d.id = %s""",
        (drive_id,),
    )
    if not drive:
        raise ValueError("行程不存在")

    d = dict(drive[0])
    need_names = []
    if not d.get("start_address"):
        need_names.append((d.get("start_lat"), d.get("start_lng")))
    if not d.get("end_address"):
        need_names.append((d.get("end_lat"), d.get("end_lng")))
    resolved = geocode.reverse_many(need_names) if need_names else []
    idx = 0
    if not d.get("start_address"):
        d["start_address"] = resolved[idx] or _coord_label(d.get("start_lat"), d.get("start_lng"))
        idx += 1
    if not d.get("end_address"):
        d["end_address"] = resolved[idx] or _coord_label(d.get("end_lat"), d.get("end_lng"))

    max_track = 80
    track = db.query(
        """select date, latitude, longitude, speed, power, battery_level, elevation, inside_temp, outside_temp
           from (
             select p.*, row_number() over (order by p.date) as rn,
                    count(*) over () as total
             from positions p where p.drive_id = %s
           ) t
           where total <= %s
              or (rn - 1) %% greatest(1, ceil(total::numeric / %s)::int) = 0
              or rn = total
           order by date asc""",
        (drive_id, max_track, max_track),
    )
    energy = energy_for_drives([drive_id])

    return {
        "drive": d,
        "energyKwh": energy.get(drive_id, 0.0),
        "track": track,
    }


# --- charging -------------------------------------------------------------


def get_charges(car_id_input, days_input, limit_input, offset_input):
    car_id = resolve_car_id(car_id_input)
    days = norm_days(days_input, 3650)
    limit = min(max(util.parse_int(limit_input) or 50, 1), 200)
    offset = max(util.parse_int(offset_input) or 0, 0)
    if car_id is None:
        return {"days": days, "total": 0, "items": []}

    rows = db.query(
        """select cp.id, cp.start_date, cp.end_date, cp.duration_min, cp.charge_energy_added,
                  cp.charge_energy_used, cp.start_battery_level, cp.end_battery_level, cp.cost,
                  cp.outside_temp_avg, cp.start_rated_range_km, cp.end_rated_range_km,
                  cp.address_id, cp.geofence_id,
                  a.display_name as address_name, g.name as geofence_name,
                  (select max(charger_power) from charges c where c.charging_process_id = cp.id) as max_power,
                  (select max(charger_voltage) from charges c where c.charging_process_id = cp.id) as max_voltage,
                  (select bool_or(coalesce(fast_charger_present, false)) from charges c where c.charging_process_id = cp.id) as fast
           from charging_processes cp
           left join addresses a on a.id = cp.address_id
           left join geofences g on g.id = cp.geofence_id
           where cp.car_id = %s and cp.start_date >= (now() at time zone 'UTC') - make_interval(days => %s)
           order by cp.start_date desc
           limit %s offset %s""",
        (car_id, days, limit, offset),
    )
    count = db.query(
        """select count(*)::int as n, coalesce(sum(charge_energy_added), 0) as kwh,
                  coalesce(sum(cost), 0) as cost
           from charging_processes where car_id = %s and start_date >= (now() at time zone 'UTC') - make_interval(days => %s)""",
        (car_id, days),
    )

    return {
        "days": days,
        "total": count[0]["n"],
        "energyKwh": _num(count[0]["kwh"], 0.0),
        "cost": _num(count[0]["cost"], 0.0),
        "limit": limit,
        "offset": offset,
        "items": [
            {
                "id": row["id"],
                "startDate": row["start_date"],
                "endDate": row["end_date"],
                "durationMin": row["duration_min"],
                "energyAdded": _num(row["charge_energy_added"], 0.0),
                "energyUsed": _num(row["charge_energy_used"], None),
                "startBattery": row["start_battery_level"],
                "endBattery": row["end_battery_level"],
                "cost": _num(row["cost"], 0.0),
                "outsideTempAvg": row["outside_temp_avg"],
                "maxPower": row["max_power"],
                "maxVoltage": row["max_voltage"],
                "fast": row["fast"],
                "location": row["geofence_name"] or row["address_name"] or "未知位置",
            }
            for row in rows
        ],
    }


def get_charge(charge_id):
    charge_id = util.parse_int(charge_id)
    if charge_id is None:
        raise ValueError("无效的充电 ID")

    process = db.query(
        """select cp.*, a.display_name as address_name, g.name as geofence_name
           from charging_processes cp
           left join addresses a on a.id = cp.address_id
           left join geofences g on g.id = cp.geofence_id
           where cp.id = %s""",
        (charge_id,),
    )
    if not process:
        raise ValueError("充电记录不存在")

    curve = db.query(
        """select date, battery_level, usable_battery_level, charger_power, charger_voltage,
                  charger_phases, charger_actual_current, charge_energy_added, outside_temp,
                  fast_charger_present
           from charges where charging_process_id = %s order by date""",
        (charge_id,),
    )

    return {"process": process[0], "curve": curve}


# --- charging analysis ----------------------------------------------------

_CHARGING_ANALYSIS_SESSIONS = """cs as (
       select c.charging_process_id,
              bool_or(coalesce(c.fast_charger_present, false)) as fast,
              max(c.charger_power) as max_power
       from charges c
       join charging_processes cp on cp.id = c.charging_process_id
       where cp.car_id = %s and cp.start_date >= (now() at time zone 'UTC') - make_interval(days => %s)
       group by c.charging_process_id
     ), s as (
       select cp.id, cp.start_date, cp.duration_min,
              coalesce(cp.charge_energy_added, 0) as added,
              coalesce(cp.charge_energy_used, 0) as used,
              coalesce(cp.cost, 0) as cost,
              coalesce(nullif(g.name, ''), nullif(a.display_name, ''), '未知位置') as location,
              coalesce(cs.fast, false) as fast,
              cs.max_power as max_power
       from charging_processes cp
       left join addresses a on a.id = cp.address_id
       left join geofences g on g.id = cp.geofence_id
       left join cs on cs.charging_process_id = cp.id
       where cp.car_id = %s and cp.start_date >= (now() at time zone 'UTC') - make_interval(days => %s)
     )"""


def _empty_charging_analysis(days):
    zero = {"count": 0, "energy": 0.0, "cost": 0.0, "minutes": 0}
    return {
        "days": days,
        "total": 0,
        "energyAdded": 0.0,
        "energyUsed": 0.0,
        "cost": 0.0,
        "minutes": 0,
        "efficiency": None,
        "unitPrice": None,
        "avgMaxPower": None,
        "maxPower": 0.0,
        "fast": dict(zero),
        "slow": dict(zero),
        "byLocation": [],
        "daily": [],
    }


def get_charging_analysis(car_id_input, days_input):
    car_id = resolve_car_id(car_id_input)
    days = norm_days(days_input, 3650)
    if car_id is None:
        return _empty_charging_analysis(days)

    base_params = (car_id, days, car_id, days)
    totals = db.query(
        "with " + _CHARGING_ANALYSIS_SESSIONS + """
        select count(*)::int as total,
               coalesce(sum(added), 0) as energy_added,
               coalesce(sum(used), 0) as energy_used,
               coalesce(sum(cost), 0) as cost,
               coalesce(sum(coalesce(duration_min, 0)), 0)::int as minutes,
               avg(max_power) as avg_max_power,
               coalesce(max(max_power), 0) as max_power,
               (count(*) filter (where fast))::int as fast_count,
               coalesce(sum(case when fast then added else 0 end), 0) as fast_energy,
               coalesce(sum(case when fast then cost else 0 end), 0) as fast_cost,
               coalesce(sum(case when fast then coalesce(duration_min, 0) else 0 end), 0)::int as fast_minutes,
               (count(*) filter (where not fast))::int as slow_count,
               coalesce(sum(case when not fast then added else 0 end), 0) as slow_energy,
               coalesce(sum(case when not fast then cost else 0 end), 0) as slow_cost,
               coalesce(sum(case when not fast then coalesce(duration_min, 0) else 0 end), 0)::int as slow_minutes
        from s""",
        base_params,
    )
    by_location = db.query(
        "with " + _CHARGING_ANALYSIS_SESSIONS + """
        select location, count(*)::int as count,
               coalesce(sum(added), 0) as energy,
               coalesce(sum(cost), 0) as cost,
               (count(*) filter (where fast))::int as fast_count
        from s
        group by location
        order by energy desc, count desc, location asc""",
        base_params,
    )
    daily = db.query(
        """with axis as (
             select generate_series(
               ((now() at time zone %s)::date - (%s::int - 1))::timestamp,
               (now() at time zone %s)::date::timestamp,
               interval '1 day')::date as day
           ), """
        + _CHARGING_ANALYSIS_SESSIONS
        + """, d as (
             select (start_date at time zone 'UTC' at time zone %s)::date as day,
                    count(*)::int as count,
                    coalesce(sum(added), 0) as energy,
                    coalesce(sum(cost), 0) as cost
             from s
             group by 1
           )
           select a.day,
                  coalesce(d.count, 0) as count,
                  coalesce(d.energy, 0) as energy,
                  coalesce(d.cost, 0) as cost
           from axis a
           left join d on d.day = a.day
           order by a.day""",
        (TZ, days, TZ, car_id, days, car_id, days, TZ),
    )

    t = totals[0] if totals else {}
    energy_added = _num(t.get("energy_added"), 0.0)
    energy_used = _num(t.get("energy_used"), 0.0)
    cost = _num(t.get("cost"), 0.0)
    avg_max_power = _num(t.get("avg_max_power"), None)

    return {
        "days": days,
        "total": t.get("total") or 0,
        "energyAdded": round(energy_added, 2),
        "energyUsed": round(energy_used, 2),
        "cost": round(cost, 2),
        "minutes": t.get("minutes") or 0,
        "efficiency": round(energy_added / energy_used, 4) if energy_used > 0 else None,
        "unitPrice": round(cost / energy_added, 4) if energy_added > 0 else None,
        "avgMaxPower": round(avg_max_power, 1) if avg_max_power is not None else None,
        "maxPower": round(_num(t.get("max_power"), 0.0), 1),
        "fast": {
            "count": t.get("fast_count") or 0,
            "energy": round(_num(t.get("fast_energy"), 0.0), 2),
            "cost": round(_num(t.get("fast_cost"), 0.0), 2),
            "minutes": t.get("fast_minutes") or 0,
        },
        "slow": {
            "count": t.get("slow_count") or 0,
            "energy": round(_num(t.get("slow_energy"), 0.0), 2),
            "cost": round(_num(t.get("slow_cost"), 0.0), 2),
            "minutes": t.get("slow_minutes") or 0,
        },
        "byLocation": [
            {
                "location": row["location"],
                "count": row["count"],
                "energy": round(_num(row["energy"], 0.0), 2),
                "cost": round(_num(row["cost"], 0.0), 2),
                "fastCount": row["fast_count"],
            }
            for row in by_location
        ],
        "daily": [
            {
                "day": row["day"],
                "count": row["count"],
                "energy": round(_num(row["energy"], 0.0), 2),
                "cost": round(_num(row["cost"], 0.0), 2),
            }
            for row in daily
        ],
    }


# --- battery health -------------------------------------------------------


def _battery_health_summary(points, efficiency):
    """由按天点集计算汇总；无点时数值返回 null，避免 NaN。"""
    if not points:
        return {
            "samples": 0,
            "days": 0,
            "current": None,
            "first": None,
            "change": None,
            "changePct": None,
            "min": None,
            "max": None,
            "estimatedCapacityKwh": None,
        }

    ranges = [p["fullRange"] for p in points if p.get("fullRange") is not None]
    samples = sum(int(p.get("samples") or 0) for p in points)
    first = points[0].get("fullRange")
    current = points[-1].get("fullRange")
    change = (current - first) if (current is not None and first is not None) else None
    change_pct = (change / first * 100.0) if (change is not None and first) else None
    capacity = (
        round(current * efficiency / 1000.0, 2)
        if (current is not None and efficiency is not None and efficiency > 0)
        else None
    )

    return {
        "samples": samples,
        "days": len(points),
        "current": round(current, 1) if current is not None else None,
        "first": round(first, 1) if first is not None else None,
        "change": round(change, 1) if change is not None else None,
        "changePct": round(change_pct, 2) if change_pct is not None else None,
        "min": round(min(ranges), 1) if ranges else None,
        "max": round(max(ranges), 1) if ranges else None,
        "estimatedCapacityKwh": capacity,
    }


def get_battery_health(car_id_input, days_input):
    """按天估算满电续航（额定续航 ÷ 电量），低 SOC 样本噪声大已过滤。"""
    car_id = resolve_car_id(car_id_input)
    days = norm_days(days_input, 3650)
    if car_id is None:
        return {"days": days, "points": [], "summary": _battery_health_summary([], None)}

    rows = db.query(
        """select (date at time zone 'UTC' at time zone %s)::date as day,
                  percentile_cont(0.5) within group (
                    order by rated_battery_range_km / (battery_level / 100.0)
                  ) as full_range,
                  percentile_cont(0.5) within group (order by battery_level) as level,
                  percentile_cont(0.5) within group (order by rated_battery_range_km) as rated_range,
                  percentile_cont(0.5) within group (order by outside_temp) as outside_temp,
                  max(odometer) as odometer,
                  count(*)::int as samples
           from positions
           where car_id = %s
             and date >= (now() at time zone 'UTC') - make_interval(days => %s)
             and battery_level >= 30
             and rated_battery_range_km > 0
           group by 1
           order by 1""",
        (TZ, car_id, days),
    )

    car = db.query("select efficiency from cars where id = %s", (car_id,))
    efficiency = _num(car[0].get("efficiency"), None) if car else None

    points = []
    for row in rows:
        full_range = _num(row["full_range"], None)
        if full_range is None:
            continue
        level = _num(row["level"], None)
        points.append(
            {
                "day": row["day"],
                "fullRange": round(full_range, 1),
                "level": round(level) if level is not None else None,
                "ratedRange": round(_num(row["rated_range"], 0.0), 1),
                "outsideTemp": (
                    round(_num(row["outside_temp"], 0.0), 1)
                    if row["outside_temp"] is not None
                    else None
                ),
                "odometer": round(_num(row["odometer"], 0.0), 1)
                if row["odometer"] is not None
                else None,
                "samples": row["samples"] or 0,
            }
        )

    return {
        "days": days,
        "points": points,
        "summary": _battery_health_summary(points, efficiency),
    }


# --- vampire drain --------------------------------------------------------


_VAMPIRE_DRAIN_SQL = """with p as (
       select date, battery_level, odometer, rated_battery_range_km, outside_temp, drive_id,
              lead(date) over (order by date) as next_date,
              lead(battery_level) over (order by date) as next_battery,
              lead(odometer) over (order by date) as next_odometer,
              lead(rated_battery_range_km) over (order by date) as next_range,
              lead(outside_temp) over (order by date) as next_temp,
              lead(drive_id) over (order by date) as next_drive
       from positions
       where car_id = %s
         and date >= (now() at time zone 'UTC') - make_interval(days => %s)
     )
     select date, next_date, battery_level, next_battery,
            rated_battery_range_km, next_range, outside_temp, next_temp,
            (date at time zone 'UTC' at time zone %s)::date as day
     from p
     where drive_id is null
       and next_drive is null
       and next_date is not null
       and battery_level is not null
       and next_battery is not null
       and battery_level >= 10
       and next_date > date + interval '20 minutes'
       and next_date <= date + interval '48 hours'
       and (battery_level - next_battery) >= 0
       and (battery_level - next_battery) <= 20
       and (odometer is null or next_odometer is null or odometer = next_odometer)
       and not exists (
         select 1 from charging_processes cp
         where cp.car_id = %s
           and cp.start_date < next_date
           and coalesce(cp.end_date, now() at time zone 'UTC') > date
       )
     order by date asc"""


def _empty_vampire_drain(days):
    return {
        "days": days,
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


def get_vampire_drain(car_id_input, days_input):
    """静置（未充电）时段电量下降速度；窗口多取 1 天避免起点段被截断。"""
    car_id = resolve_car_id(car_id_input)
    days = norm_days(days_input, 3650)
    if car_id is None:
        return _empty_vampire_drain(days)

    rows = db.query(_VAMPIRE_DRAIN_SQL, (car_id, days + 1, TZ, car_id))

    window_start = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=days)
    segments = []
    for row in rows:
        cur_date = row.get("date")
        next_date = row.get("next_date")
        if cur_date is None or next_date is None:
            continue
        if cur_date < window_start:
            continue
        cur_level = _num(row.get("battery_level"), None)
        next_level = _num(row.get("next_battery"), None)
        if cur_level is None or next_level is None:
            continue
        hours = (next_date - cur_date).total_seconds() / 3600.0
        if hours <= 0:
            continue
        loss_pct = cur_level - next_level
        pct_per_day = loss_pct / hours * 24.0
        cur_range = _num(row.get("rated_battery_range_km"), None)
        next_range = _num(row.get("next_range"), None)
        range_lost = abs(cur_range - next_range) if (cur_range is not None and next_range is not None) else 0.0
        temps = [
            t
            for t in (
                _num(row.get("outside_temp"), None),
                _num(row.get("next_temp"), None),
            )
            if t is not None
        ]
        temp = sum(temps) / len(temps) if temps else None
        segments.append(
            {
                "start": cur_date,
                "end": next_date,
                "hours": round(hours, 2),
                "lossPct": round(loss_pct, 2),
                "pctPerDay": round(pct_per_day, 2),
                "rangeLost": round(range_lost, 2),
                "temp": round(temp, 1) if temp is not None else None,
                "_day": row.get("day"),
                "_hours": hours,
                "_loss": loss_pct,
                "_rangeLost": range_lost,
                "_temp": temp,
            }
        )

    if not segments:
        return _empty_vampire_drain(days)

    total_hours = sum(s["_hours"] for s in segments)
    total_loss = sum(s["_loss"] for s in segments)
    total_km = sum(s["_rangeLost"] for s in segments)
    temp_weight = sum(s["_temp"] * s["_hours"] for s in segments if s["_temp"] is not None)
    temp_hours = sum(s["_hours"] for s in segments if s["_temp"] is not None)
    avg_temp = temp_weight / temp_hours if temp_hours > 0 else None
    avg_rate = total_loss / total_hours * 24.0 if total_hours > 0 else None

    by_day = {}
    for seg in segments:
        day = seg["_day"]
        acc = by_day.get(day)
        if not acc:
            acc = {"segments": 0, "hours": 0.0, "loss": 0.0, "temp_w": 0.0, "temp_h": 0.0}
            by_day[day] = acc
        acc["segments"] += 1
        acc["hours"] += seg["_hours"]
        acc["loss"] += seg["_loss"]
        if seg["_temp"] is not None:
            acc["temp_w"] += seg["_temp"] * seg["_hours"]
            acc["temp_h"] += seg["_hours"]

    daily = []
    for day in sorted(by_day.keys()):
        acc = by_day[day]
        day_hours = acc["hours"]
        daily.append(
            {
                "day": day,
                "segments": acc["segments"],
                "hours": round(day_hours, 1),
                "lossPct": round(acc["loss"], 1),
                "pctPerDay": round(acc["loss"] / day_hours * 24.0, 2) if day_hours > 0 else 0,
                "temp": round(acc["temp_w"] / acc["temp_h"], 1) if acc["temp_h"] > 0 else None,
            }
        )

    segments.sort(key=lambda s: s["start"], reverse=True)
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
        "days": days,
        "summary": {
            "segments": len(segments),
            "parkedHours": round(total_hours, 1),
            "lostPct": round(total_loss, 1),
            "avgPctPerDay": round(avg_rate, 2) if avg_rate is not None else 0,
            "lostKm": round(total_km, 1),
            "avgTemp": round(avg_temp, 1) if avg_temp is not None else None,
            "maxSegment": public(max_seg),
        },
        "daily": daily,
        "segments": [public(seg) for seg in segments[:100]],
    }


# --- driving behavior -----------------------------------------------------


_DRIVING_PAIRS_CTE = """b as (
       select drive_id,
              to_timestamp(floor(extract(epoch from date) / 5) * 5) as bucket,
              avg(power) as power,
              avg(speed) as speed,
              (min(date) at time zone 'UTC' at time zone %s)::date as day
       from positions
       where car_id = %s
         and drive_id is not null
         and date >= (now() at time zone 'UTC') - make_interval(days => %s)
       group by 1, 2
     ), f as (
       select b.*,
              case when power >= 100 then 1 else 0 end as accel_flag,
              case when power <= -40 then 1 else 0 end as brake_flag
       from b
     ), w as (
       select f.*,
              sum(1 - accel_flag) over (partition by drive_id order by bucket) as accel_group,
              sum(1 - brake_flag) over (partition by drive_id order by bucket) as brake_group
       from f
     )"""

_DRIVING_BUCKETS = [
    ("0-20", "< 20"),
    ("20-40", ">= 20 and speed < 40"),
    ("40-60", ">= 40 and speed < 60"),
    ("60-80", ">= 60 and speed < 80"),
    ("80-100", ">= 80 and speed < 100"),
    ("100-120", ">= 100 and speed < 120"),
    ("120+", ">= 120"),
]


def _empty_driving_behavior(days):
    return {
        "days": days,
        "summary": {
            "drives": 0,
            "distance": 0.0,
            "minutes": 0,
            "avgSpeed": None,
            "maxSpeed": 0,
            "accelEvents": 0,
            "brakeEvents": 0,
            "eventsPer100km": None,
            "regenKwh": 0.0,
            "regenShare": None,
            "driveKwh": 0.0,
            "samples": 0,
        },
        "speedBuckets": [{"label": label, "count": 0} for label, _ in _DRIVING_BUCKETS],
        "daily": [],
    }


def get_driving_behavior(car_id_input, days_input):
    """驾驶行为：按 5 秒桶聚合 positions，用功率阈值识别大功率加速/回收减速，并统计速度分布与回收电量。"""
    car_id = resolve_car_id(car_id_input)
    days = norm_days(days_input, 3650)
    if car_id is None:
        return _empty_driving_behavior(days)

    drives_row = db.query(
        """select count(*)::int as drives, coalesce(sum(distance), 0) as distance,
                  coalesce(sum(duration_min), 0)::int as minutes,
                  coalesce(max(speed_max), 0) as max_speed
           from drives
           where car_id = %s and start_date >= (now() at time zone 'UTC') - make_interval(days => %s)""",
        (car_id, days),
    )
    totals_row = db.query(
        "with " + _DRIVING_PAIRS_CTE + """
        select count(*)::int as samples,
               (count(distinct (drive_id, accel_group)) filter (
                 where accel_flag = 1
               ))::int as accel,
               (count(distinct (drive_id, brake_group)) filter (
                 where brake_flag = 1
               ))::int as brake,
               coalesce(sum(greatest(-coalesce(power, 0), 0) * 5 / 3600.0), 0) as regen_kwh,
               coalesce(sum(greatest(coalesce(power, 0), 0) * 5 / 3600.0), 0) as drive_kwh
        from w""",
        (TZ, car_id, days),
    )
    bucket_selects = []
    for _, cond in _DRIVING_BUCKETS:
        if cond.startswith("<"):
            bucket_selects.append("(count(*) filter (where speed < 20))::int as b_%d" % len(bucket_selects))
        else:
            bucket_selects.append(
                "(count(*) filter (where speed %s))::int as b_%d" % (cond, len(bucket_selects))
            )
    buckets_row = db.query(
        "with " + _DRIVING_PAIRS_CTE + "\n        select " + ", ".join(bucket_selects) + " from w",
        (TZ, car_id, days),
    )
    daily_rows = db.query(
        "with axis as ("
        " select generate_series("
        "   ((now() at time zone %s)::date - (%s::int - 1))::timestamp,"
        "   (now() at time zone %s)::date::timestamp,"
        "   interval '1 day')::date as day"
        " ), "
        + _DRIVING_PAIRS_CTE
        + """, d as (
              select (start_date at time zone 'UTC' at time zone %s)::date as day,
                     coalesce(sum(distance), 0) as distance
              from drives
              where car_id = %s
                and start_date >= (now() at time zone 'UTC') - make_interval(days => %s)
              group by 1
            ), ev as (
              select day,
                     (count(distinct (drive_id, accel_group)) filter (
                       where accel_flag = 1
                     ))::int as accel,
                     (count(distinct (drive_id, brake_group)) filter (
                       where brake_flag = 1
                     ))::int as brake
              from w
              group by day
            )
            select a.day,
                   coalesce(d.distance, 0) as distance,
                   coalesce(ev.accel, 0) as accel,
                   coalesce(ev.brake, 0) as brake
            from axis a
            left join d on d.day = a.day
            left join ev on ev.day = a.day
            order by a.day""",
        (TZ, days, TZ, TZ, car_id, days, TZ, car_id, days),
    )

    dr = drives_row[0] if drives_row else {}
    tr = totals_row[0] if totals_row else {}
    br = buckets_row[0] if buckets_row else {}
    distance = _num(dr.get("distance"), 0.0)
    minutes = dr.get("minutes") or 0
    max_speed = _num(dr.get("max_speed"), 0.0)
    accel = tr.get("accel") or 0
    brake = tr.get("brake") or 0
    samples = tr.get("samples") or 0
    regen = _num(tr.get("regen_kwh"), 0.0)
    drive_kwh = _num(tr.get("drive_kwh"), 0.0)
    regen_total = regen + drive_kwh
    avg_speed = distance / (minutes / 60.0) if minutes > 0 else None
    events_per_100 = (accel + brake) / distance * 100.0 if distance > 0 else None
    regen_share = regen / regen_total if regen_total > 0 else None

    speed_buckets = [
        {"label": label, "count": br.get("b_%d" % idx) or 0}
        for idx, (label, _) in enumerate(_DRIVING_BUCKETS)
    ]
    daily = [
        {
            "day": row["day"],
            "distance": round(_num(row["distance"], 0.0), 1),
            "accel": row["accel"] or 0,
            "brake": row["brake"] or 0,
        }
        for row in daily_rows
    ]

    return {
        "days": days,
        "summary": {
            "drives": dr.get("drives") or 0,
            "distance": round(distance, 1),
            "minutes": minutes,
            "avgSpeed": round(avg_speed, 1) if avg_speed is not None else None,
            "maxSpeed": round(max_speed, 1),
            "accelEvents": accel,
            "brakeEvents": brake,
            "eventsPer100km": round(events_per_100, 1) if events_per_100 is not None else None,
            "regenKwh": round(regen, 2),
            "regenShare": round(regen_share, 4) if regen_share is not None else None,
            "driveKwh": round(drive_kwh, 2),
            "samples": samples,
        },
        "speedBuckets": speed_buckets,
        "daily": daily,
    }


# --- live -----------------------------------------------------------------


def get_live(car_id_input):
    car_id = resolve_car_id(car_id_input)
    if car_id is None:
        return {"position": None, "state": None, "recent": []}

    position = db.query(
        "select * from positions where car_id = %s order by date desc limit 1", (car_id,)
    )
    state = db.query(
        "select state, start_date from states where car_id = %s order by start_date desc limit 1",
        (car_id,),
    )
    max_recent = 1000
    recent = db.query(
        """select date, latitude, longitude
           from (
             select p.date, p.latitude, p.longitude,
                    row_number() over (order by p.date) as rn,
                    count(*) over () as total
             from positions p
             where p.car_id = %s and p.date >= (now() at time zone 'UTC') - interval '24 hours'
           ) t
           where total <= %s
              or (rn - 1) %% greatest(1, ceil(total::numeric / %s)::int) = 0
              or rn = total
           order by date asc""",
        (car_id, max_recent, max_recent),
    )

    return {
        "position": position[0] if position else None,
        "state": state[0] if state else None,
        "recent": recent,
    }
