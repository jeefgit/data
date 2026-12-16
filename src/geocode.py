"""经纬度 -> 中文地名（无需 API Key 的公开逆地理编码，带内存缓存）。

坐标来自 TeslaMate，为 WGS84；高德接口使用 GCJ-02，调用前先纠偏。
优先高德（国内直连、包含道路门牌），失败时降级 BigDataCloud（行政区划）。
任何失败都返回 None，由调用方兜底。
"""

import json
import math
import threading
import time
import urllib.parse
import urllib.request
from collections import OrderedDict

PI = math.pi
EE = 0.00669342162296594323
AA = 6378245.0

_CACHE_MAX = 2000
_CACHE_TTL_OK = 24 * 3600
_CACHE_TTL_FAIL = 300
_cache = OrderedDict()
_lock = threading.Lock()


def _out_of_china(lat, lng):
    return lng < 72.004 or lng > 137.8347 or lat < 0.8293 or lat > 55.8271


def _transform_lat(x, y):
    ret = -100.0 + 2.0 * x + 3.0 * y + 0.2 * y * y + 0.1 * x * y + 0.2 * math.sqrt(abs(x))
    ret += ((20.0 * math.sin(6.0 * x * PI) + 20.0 * math.sin(2.0 * x * PI)) * 2.0) / 3.0
    ret += ((20.0 * math.sin(y * PI) + 40.0 * math.sin((y / 3.0) * PI)) * 2.0) / 3.0
    ret += ((160.0 * math.sin((y / 12.0) * PI) + 320 * math.sin((y * PI) / 30.0)) * 2.0) / 3.0
    return ret


def _transform_lng(x, y):
    ret = 300.0 + x + 2.0 * y + 0.1 * x * x + 0.1 * x * y + 0.1 * math.sqrt(abs(x))
    ret += ((20.0 * math.sin(6.0 * x * PI) + 20.0 * math.sin(2.0 * x * PI)) * 2.0) / 3.0
    ret += ((20.0 * math.sin(x * PI) + 40.0 * math.sin((x / 3.0) * PI)) * 2.0) / 3.0
    ret += ((150.0 * math.sin((x / 12.0) * PI) + 300.0 * math.sin((x / 30.0) * PI)) * 2.0) / 3.0
    return ret


def wgs84_to_gcj02(lat, lng):
    if _out_of_china(lat, lng):
        return lat, lng
    d_lat = _transform_lat(lng - 105.0, lat - 35.0)
    d_lng = _transform_lng(lng - 105.0, lat - 35.0)
    rad_lat = (lat / 180.0) * PI
    magic = math.sin(rad_lat)
    magic = 1 - EE * magic * magic
    sqrt_magic = math.sqrt(magic)
    d_lat = (d_lat * 180.0) / (((AA * (1 - EE)) / (magic * sqrt_magic)) * PI)
    d_lng = (d_lng * 180.0) / ((AA / sqrt_magic) * math.cos(rad_lat) * PI)
    return lat + d_lat, lng + d_lng


def _http_json(url, timeout=2.0):
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "TeslaDashboard/1.0",
            "Accept": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def _amap_reverse(lat, lng):
    glat, glng = wgs84_to_gcj02(lat, lng)
    query = urllib.parse.urlencode({"longitude": "%.6f" % glng, "latitude": "%.6f" % glat})
    root = _http_json("https://ditu.amap.com/service/regeo?" + query)
    data = root.get("data") or {}
    if str(root.get("status")) not in ("1", "True", "true"):
        return None
    parts = []
    for key in ("province", "city", "district"):
        v = (data.get(key) or "").strip()
        if v and v not in parts:
            parts.append(v)
    desc = (data.get("desc") or "").replace(",", "")
    base = "".join(parts) or desc
    road = ""
    roads = data.get("road_list") or []
    if roads:
        road = (roads[0].get("name") or "").strip()
    hn = (data.get("hn") or "").strip()
    detail = road + (hn if hn and hn not in road else "")
    if base and detail:
        return base + detail
    if base:
        pos = (data.get("pos") or "").strip()
        return base + (" " + pos if pos else "")
    return None


def _bigdatacloud_reverse(lat, lng):
    query = urllib.parse.urlencode(
        {"latitude": "%.6f" % lat, "longitude": "%.6f" % lng, "localityLanguage": "zh"}
    )
    data = _http_json("https://api.bigdatacloud.net/data/reverse-geocode-client?" + query)
    names = []
    admins = (data.get("localityInfo") or {}).get("administrative") or []
    for item in sorted(admins, key=lambda x: x.get("order") or 0):
        name = (item.get("name") or "").strip()
        if name and 4 <= (item.get("order") or 0) <= 10 and name not in names:
            names.append(name)
    if names:
        return "".join(names)
    parts = [data.get("principalSubdivision"), data.get("city"), data.get("locality")]
    parts = [str(p).strip() for p in parts if p and str(p).strip()]
    return "".join(parts) or None


def _reverse_uncached(lat, lng):
    for fn in (_amap_reverse, _bigdatacloud_reverse):
        try:
            name = fn(lat, lng)
            if name:
                return name
        except Exception:
            continue
    return None


def reverse(lat, lng):
    """返回中文地名；失败返回 None。结果带内存缓存。"""
    try:
        lat = float(lat)
        lng = float(lng)
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(lat) and math.isfinite(lng)):
        return None
    if lat < -90 or lat > 90 or lng < -180 or lng > 180:
        return None

    key = (round(lat, 5), round(lng, 5))
    now = time.time()
    with _lock:
        hit = _cache.get(key)
        if hit is not None:
            value, expires = hit
            if expires > now:
                _cache.move_to_end(key)
                return value
            del _cache[key]

    value = _reverse_uncached(lat, lng)
    ttl = _CACHE_TTL_OK if value else _CACHE_TTL_FAIL
    with _lock:
        _cache[key] = (value, now + ttl)
        _cache.move_to_end(key)
        while len(_cache) > _CACHE_MAX:
            _cache.popitem(last=False)
    return value


def reverse_many(coords):
    """批量解析，返回与输入同序的列表；去重并限制并发。"""
    from concurrent.futures import ThreadPoolExecutor

    unique = []
    seen = set()
    for lat, lng in coords:
        try:
            key = (round(float(lat), 5), round(float(lng), 5))
        except (TypeError, ValueError):
            continue
        if key not in seen:
            seen.add(key)
            unique.append((float(lat), float(lng)))

    results = {}
    if unique:
        with ThreadPoolExecutor(max_workers=min(4, len(unique))) as pool:
            values = list(pool.map(lambda c: reverse(c[0], c[1]), unique))
        for c, v in zip(unique, values):
            results[(round(c[0], 5), round(c[1], 5))] = v

    out = []
    for lat, lng in coords:
        try:
            out.append(results.get((round(float(lat), 5), round(float(lng), 5))))
        except (TypeError, ValueError):
            out.append(None)
    return out
