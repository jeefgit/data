"""全部只读 SQL。

约定：
- 只做 SELECT，不修改 TeslaMate 表结构；
- 所有位置类查询都带时间窗，避免 positions 变大后全表扫描；
- 时间比较统一使用 (now() at time zone 'UTC')，不受数据库会话时区影响。
"""

from datetime import datetime, timezone

from . import config, db, geocode, util

TZ = config.app.tz

DEFAULT_DAYS = 3650

_CAR_FIELDS = "id, name, model, vin, marketing_name, trim_badging, efficiency, exterior_color"


def norm_days(days, max_days: int = DEFAULT_DAYS) -> int:
    """规范化 days 参数，0 或负数表示“全部”。"""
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

    max_track = 300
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
