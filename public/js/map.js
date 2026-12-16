/**
 * Tesla 数据大盘 · 地图模块（T3）
 * 依赖：window.L（Leaflet，本地 vendor）、window.TeslaCore（可选，读取 summary 定位）。
 * 导出：window.TeslaMap = { init, showLive, showTrack, clear, resize }
 * 约定：所有地图操作幂等；容器 / Leaflet / 坐标缺失时优雅跳过并写 #map-caption。
 */
(function (global) {
  'use strict';

  var TC = global.TeslaCore || null;

  var CHINA_CENTER = [34, 108];

  /**
   * 底图源列表：仅使用无需 Key 的高德地图（国内网络可直连）。
   * 加载失败时仍可显示轨迹与定位点。
   *
   * crs: 'wgs84'（默认，与 TeslaMate 数据一致）或 'gcj02'（高德/腾讯等国内图源，
   *      叠加前需把 WGS84 坐标纠偏成 GCJ-02，否则会有几百米偏移）。
   */
  var CRS_WGS84 = 'wgs84';
  var CRS_GCJ02 = 'gcj02';

  var TILE_PROVIDERS = [
    {
      name: '高德地图',
      url: 'https://webrd0{s}.is.autonavi.com/appmaptile?lang=zh_cn&size=1&scale=1&style=8&x={x}&y={y}&z={z}',
      subdomains: '1234',
      attribution:
        '&copy; <a href="https://www.amap.com/" target="_blank" rel="noopener noreferrer">高德地图</a>',
      maxNativeZoom: 18,
      dark: false,
      crs: CRS_GCJ02,
      // 高德瓦片不一定返回 CORS 头，关闭 crossOrigin 避免图片被判为加载失败
      crossOrigin: false,
    },
  ];

  var map = null;
  var tileLayer = null;
  var trackLayer = null;
  var liveLayer = null;
  var initialized = false;
  var initialPos = null;

  // 行程详情抽屉里的独立小地图
  var detailMap = null;
  var detailLayer = null;

  // --- 小工具 -------------------------------------------------------------
  function caption(text) {
    var el = document.getElementById('map-caption');
    if (el) el.textContent = text || '';
  }

  function hasLeaflet() {
    return !!global.L;
  }

  function toNum(v) {
    if (v === null || v === undefined || v === '') return null;
    var n = Number(v);
    return isFinite(n) ? n : null;
  }

  /** 把 {latitude, longitude} 转成 Leaflet 可用的 [lat, lng]，非法返回 null */
  function latlng(p) {
    if (!p) return null;
    var la = toNum(p.latitude);
    var ln = toNum(p.longitude);
    if (la === null || ln === null) return null;
    if (la < -90 || la > 90 || ln < -180 || ln > 180) return null;
    return [la, ln];
  }

  // --- WGS84 -> GCJ-02 纠偏（国内图源专用）--------------------------------
  var PI = Math.PI;
  var EE = 0.00669342162296594323; // 克拉索夫斯基椭球偏心率平方
  var AA = 6378245.0; // 长半轴

  function outOfChina(lat, lng) {
    return lng < 72.004 || lng > 137.8347 || lat < 0.8293 || lat > 55.8271;
  }

  function transformLat(x, y) {
    var ret = -100.0 + 2.0 * x + 3.0 * y + 0.2 * y * y + 0.1 * x * y + 0.2 * Math.sqrt(Math.abs(x));
    ret += ((20.0 * Math.sin(6.0 * x * PI) + 20.0 * Math.sin(2.0 * x * PI)) * 2.0) / 3.0;
    ret += ((20.0 * Math.sin(y * PI) + 40.0 * Math.sin((y / 3.0) * PI)) * 2.0) / 3.0;
    ret += ((160.0 * Math.sin((y / 12.0) * PI) + 320 * Math.sin((y * PI) / 30.0)) * 2.0) / 3.0;
    return ret;
  }

  function transformLng(x, y) {
    var ret = 300.0 + x + 2.0 * y + 0.1 * x * x + 0.1 * x * y + 0.1 * Math.sqrt(Math.abs(x));
    ret += ((20.0 * Math.sin(6.0 * x * PI) + 20.0 * Math.sin(2.0 * x * PI)) * 2.0) / 3.0;
    ret += ((20.0 * Math.sin(x * PI) + 40.0 * Math.sin((x / 3.0) * PI)) * 2.0) / 3.0;
    ret += ((150.0 * Math.sin((x / 12.0) * PI) + 300.0 * Math.sin((x / 30.0) * PI)) * 2.0) / 3.0;
    return ret;
  }

  /** 返回 [lat, lng]；境外坐标不偏移 */
  function wgs84ToGcj02(lat, lng) {
    if (outOfChina(lat, lng)) return [lat, lng];
    var dLat = transformLat(lng - 105.0, lat - 35.0);
    var dLng = transformLng(lng - 105.0, lat - 35.0);
    var radLat = (lat / 180.0) * PI;
    var magic = Math.sin(radLat);
    magic = 1 - EE * magic * magic;
    var sqrtMagic = Math.sqrt(magic);
    dLat = (dLat * 180.0) / (((AA * (1 - EE)) / (magic * sqrtMagic)) * PI);
    dLng = (dLng * 180.0) / ((AA / sqrtMagic) * Math.cos(radLat) * PI);
    return [lat + dLat, lng + dLng];
  }

  /** 当前底图使用的坐标系；切到国内图源时自动纠偏 */
  var currentCrs = CRS_WGS84;

  function project(ll) {
    if (!ll) return null;
    if (currentCrs !== CRS_GCJ02) return ll;
    return wgs84ToGcj02(ll[0], ll[1]);
  }

  function fmtTime(v) {
    if (TC && TC.fmt && TC.fmt.datetime) return TC.fmt.datetime(v);
    return v ? String(v).slice(5, 16).replace('T', ' ') : '--';
  }

  function fmtSpeed(v) {
    var n = toNum(v);
    return n === null ? '--' : Math.round(n) + ' km/h';
  }

  function fmtBattery(v) {
    var n = toNum(v);
    return n === null ? '--' : Math.round(n) + '%';
  }

  function speedColor(speed) {
    var s = toNum(speed);
    if (s === null) return '#35c4ff';
    if (s >= 100) return '#e82127';
    if (s >= 60) return '#fbbf24';
    if (s >= 25) return '#35c4ff';
    return '#34d399';
  }

  function pointSpeed(p) {
    var s = toNum(p && p.speed);
    return s === null ? 0 : s;
  }

  // --- 初始化 -------------------------------------------------------------
  function init() {
    if (initialized) {
      if (map) map.invalidateSize();
      return true;
    }

    var el = document.getElementById('map');
    if (!el) {
      caption('地图容器不存在，已跳过地图渲染');
      return false;
    }
    if (!hasLeaflet()) {
      caption('地图组件未加载（Leaflet 不可用），已跳过地图渲染');
      return false;
    }

    var pos = null;
    try {
      if (TC && TC.state && TC.state.summary && TC.state.summary.status) {
        pos = TC.state.summary.status.position;
      }
    } catch (e) {
      pos = null;
    }

    var center = project(latlng(pos)) || CHINA_CENTER;
    var zoom = latlng(pos) ? 13 : 4;
    initialPos = latlng(pos);

    try {
      map = global.L.map(el, {
        center: center,
        zoom: zoom,
        zoomControl: true,
        attributionControl: true,
        preferCanvas: true,
      });
    } catch (err) {
      map = null;
      caption('地图初始化失败：' + (err && err.message ? err.message : '未知错误'));
      return false;
    }

    function applyTileTheme(provider) {
      if (!el) return;
      if (provider.dark) {
        el.classList.remove('map-light-tiles');
      } else {
        // 亮色底图用 CSS 反相成深色，贴合大盘主题
        el.classList.add('map-light-tiles');
      }
    }

    function mountTiles(index) {
      if (!map) return null;
      if (index >= TILE_PROVIDERS.length) {
        caption('底图瓦片加载失败，仅显示轨迹与定位点（请检查网络或代理设置）');
        return null;
      }

      var provider = TILE_PROVIDERS[index];
      var errors = 0;
      var switched = false;

      var options = {
        maxZoom: 19,
        maxNativeZoom: provider.maxNativeZoom || 19,
        attribution: provider.attribution,
        crossOrigin: provider.crossOrigin !== false,
      };
      if (provider.subdomains) options.subdomains = provider.subdomains;

      var layer = global.L.tileLayer(provider.url, options);

      // 任一瓦片成功即视为该源可用，不再自动降级
      layer.on('tileload', function () {
        layer.__ok = true;
      });

      layer.on('tileerror', function () {
        if (switched || layer.__ok) return;
        errors += 1;
        if (errors < 3) return;
        switched = true;
        if (tileLayer === layer) {
          map.removeLayer(layer);
          tileLayer = null;
        }
        setTimeout(function () {
          mountTiles(index + 1);
        }, 20);
      });

      layer.addTo(map);
      tileLayer = layer;

      var nextCrs = provider.crs === CRS_GCJ02 ? CRS_GCJ02 : CRS_WGS84;
      var crsChanged = nextCrs !== currentCrs;
      currentCrs = nextCrs;

      applyTileTheme(provider);
      caption('地图已就绪 · ' + provider.name);

      // 坐标系变化时，已绘制的轨迹/定位点需要按新底图重新投影
      if (crsChanged) {
        if (lastRender) {
          rerender();
        } else if (initialPos) {
          map.setView(project(initialPos), map.getZoom());
        }
      }

      return layer;
    }

    mountTiles(0);

    trackLayer = global.L.layerGroup().addTo(map);
    liveLayer = global.L.layerGroup().addTo(map);

    initialized = true;

    setTimeout(function () {
      if (map) map.invalidateSize();
    }, 0);

    return true;
  }

  // --- 图层清理 -----------------------------------------------------------
  function clearLive() {
    if (liveLayer) liveLayer.clearLayers();
  }

  function clear() {
    if (trackLayer) trackLayer.clearLayers();
    caption('');
  }

  /** 记录最近一次渲染的数据，底图坐标系切换后据此重绘 */
  var lastRender = null;

  function rerender() {
    var r = lastRender;
    if (!r || !map) return;
    if (r.kind === 'live') showLive(r.position, r.recent);
    else if (r.kind === 'track') showTrack(r.track, r.opts);
  }

  // --- 当前位置 + 近 24 小时轨迹 -----------------------------------------
  function showLive(position, recent) {
    if (!init()) return false;

    lastRender = { kind: 'live', position: position, recent: recent };

    clear();
    clearLive();

    var ll = project(latlng(position));
    if (!ll) {
      caption('当前位置坐标缺失，无法在地图上定位');
      return false;
    }

    var battery = toNum(position && position.battery_level);

    // 外圈光晕
    global.L.circleMarker(ll, {
      radius: 18,
      color: '#e82127',
      weight: 1,
      opacity: 0.45,
      fill: false,
      interactive: false,
    }).addTo(liveLayer);

    var dot = global.L.circleMarker(ll, {
      radius: 8,
      color: '#ffffff',
      weight: 2,
      fillColor: '#e82127',
      fillOpacity: 1,
    }).addTo(liveLayer);

    dot.bindTooltip('当前位置 · 电量 ' + fmtBattery(battery), {
      direction: 'top',
      offset: [0, -8],
      className: 'map-tip',
    });

    var pts = [];
    (recent || []).forEach(function (p) {
      var p2 = project(latlng(p));
      if (p2) pts.push(p2);
    });

    if (pts.length > 1) {
      global.L.polyline(pts, {
        color: '#35c4ff',
        weight: 3,
        opacity: 0.5,
        lineJoin: 'round',
      }).addTo(liveLayer);
    }

    map.setView(ll, 13);
    caption(
      '当前位置 · 电量 ' + fmtBattery(battery) + (pts.length > 1 ? ' · 近 24 小时轨迹' : ' · 暂无历史轨迹')
    );
    return true;
  }

  // --- 方向箭头 -----------------------------------------------------------
  function addDirectionArrows(layer, pts) {
    if (!layer || !pts || pts.length < 3) return;
    var L = global.L;
    [0.25, 0.5, 0.75].forEach(function (f) {
      var idx = Math.floor((pts.length - 1) * f);
      if (idx <= 0 || idx >= pts.length - 1) return;
      var a = pts[idx];
      var b = pts[Math.min(idx + 2, pts.length - 1)];
      var dx = b[1] - a[1];
      var dy = b[0] - a[0];
      if (!dx && !dy) return;
      var deg = (Math.atan2(dx, dy) * 180) / Math.PI;
      var icon = L.divIcon({
        className: 'map-arrow-wrap',
        html: '<span class="map-arrow" style="transform:rotate(' + deg.toFixed(1) + 'deg)">▲</span>',
        iconSize: [14, 14],
        iconAnchor: [7, 7],
      });
      L.marker(a, { icon: icon, interactive: false, keyboard: false }).addTo(layer);
    });
  }

  // --- 轨迹绘制（通用：主地图 / 详情抽屉地图）-----------------------------
  function drawTrack(mapObj, layer, track, projectFn) {
    if (!mapObj || !layer) return null;
    var L = global.L;
    var pts = [];
    var raw = [];
    (track || []).forEach(function (p) {
      var ll = projectFn(latlng(p));
      if (ll) {
        pts.push(ll);
        raw.push(p);
      }
    });
    if (!pts.length) return { pts: pts, raw: raw };

    // 底层描边：提高轨迹与底图的对比度
    L.polyline(pts, {
      color: '#ffffff',
      weight: 10,
      opacity: 0.35,
      lineCap: 'round',
      lineJoin: 'round',
      interactive: false,
    }).addTo(layer);

    // 按速度分段着色
    var i;
    for (i = 1; i < pts.length; i++) {
      var sp = (pointSpeed(raw[i - 1]) + pointSpeed(raw[i])) / 2;
      L.polyline([pts[i - 1], pts[i]], {
        color: speedColor(sp),
        weight: 6,
        opacity: 1,
        lineCap: 'round',
        lineJoin: 'round',
        interactive: false,
      }).addTo(layer);
    }

    // 起点 / 终点
    var start = L.circleMarker(pts[0], {
      radius: 7,
      color: '#0b0d10',
      weight: 2,
      fillColor: '#34d399',
      fillOpacity: 1,
    }).addTo(layer);
    start.bindTooltip('起点 · ' + fmtTime(raw[0].date), { className: 'map-tip', direction: 'top' });

    var last = pts.length - 1;
    var end = L.circleMarker(pts[last], {
      radius: 7,
      color: '#0b0d10',
      weight: 2,
      fillColor: '#e82127',
      fillOpacity: 1,
    }).addTo(layer);
    end.bindTooltip('终点 · ' + fmtTime(raw[last].date), { className: 'map-tip', direction: 'top' });

    addDirectionArrows(layer, pts);

    // 每个点绑定 tooltip（点数过多时抽样，避免卡顿）
    var step = Math.max(1, Math.ceil(pts.length / 400));
    for (i = 0; i < pts.length; i += step) {
      var p = raw[i];
      var hotspot = L.circleMarker(pts[i], {
        radius: 6,
        stroke: false,
        fillColor: '#ffffff',
        fillOpacity: 0.001,
        opacity: 0,
      }).addTo(layer);
      hotspot.bindTooltip(
        fmtTime(p.date) +
          '<br>速度 ' +
          fmtSpeed(p.speed) +
          '<br>电量 ' +
          fmtBattery(p.battery_level) +
          (toNum(p.elevation) !== null ? '<br>海拔 ' + Math.round(toNum(p.elevation)) + ' m' : ''),
        { className: 'map-tip', direction: 'top', offset: [0, -4] }
      );
    }

    return { pts: pts, raw: raw };
  }

  function fitTrack(mapObj, pts, opts) {
    if (!mapObj || !pts || !pts.length) return;
    if (pts.length === 1) {
      mapObj.setView(pts[0], 15);
    } else if (!opts || opts.fit !== false) {
      mapObj.fitBounds(global.L.latLngBounds(pts), { padding: [28, 28], maxZoom: 16 });
    }
  }

  // --- 轨迹（主地图）------------------------------------------------------
  function showTrack(track, opts) {
    opts = opts || {};
    if (!init()) return false;

    lastRender = { kind: 'track', track: track, opts: opts };

    if (trackLayer) trackLayer.clearLayers();
    clearLive();

    var res = drawTrack(map, trackLayer, track, project);
    if (!res || !res.pts.length) {
      caption('暂无轨迹点，无法绘制行程轨迹');
      return false;
    }

    fitTrack(map, res.pts, opts);
    caption('行程轨迹 · ' + res.pts.length + ' 个点 · 颜色越红速度越高');
    return true;
  }

  // --- 轨迹（行程详情抽屉内嵌地图）---------------------------------------
  function ensureDetailMap(el, startPoint) {
    if (!el || !hasLeaflet()) return null;
    if (detailMap && detailMap.getContainer() === el) return detailMap;
    if (detailMap) {
      try {
        detailMap.remove();
      } catch (e) {
        /* ignore */
      }
      detailMap = null;
      detailLayer = null;
    }
    var p = TILE_PROVIDERS[0];
    var options = {
      maxZoom: 19,
      maxNativeZoom: p.maxNativeZoom || 19,
      attribution: p.attribution,
      crossOrigin: p.crossOrigin !== false,
    };
    if (p.subdomains) options.subdomains = p.subdomains;

    try {
      if (p.dark) el.classList.remove('map-light-tiles');
      else el.classList.add('map-light-tiles');
      detailMap = global.L.map(el, {
        center: startPoint || CHINA_CENTER,
        zoom: 13,
        zoomControl: true,
        attributionControl: true,
        preferCanvas: false,
      });
      global.L.tileLayer(p.url, options).addTo(detailMap);
      detailLayer = global.L.layerGroup().addTo(detailMap);
    } catch (e) {
      detailMap = null;
      detailLayer = null;
      return null;
    }
    return detailMap;
  }

  function showTrackIn(container, track, opts) {
    opts = opts || {};
    var el = typeof container === 'string' ? document.getElementById(container) : container;
    if (!el || !hasLeaflet()) return false;

    var projectGcj = function (ll) {
      if (!ll) return null;
      return wgs84ToGcj02(ll[0], ll[1]);
    };

    var pts = [];
    (track || []).forEach(function (p) {
      var ll = projectGcj(latlng(p));
      if (ll) pts.push(ll);
    });
    if (!pts.length) return false;

    var m = ensureDetailMap(el, pts[0]);
    if (!m) return false;
    if (detailLayer) detailLayer.clearLayers();

    var res = drawTrack(m, detailLayer, track, projectGcj);
    if (!res || !res.pts.length) return false;
    fitTrack(m, res.pts, opts);

    // 抽屉有滑入动画，延迟刷新尺寸并重新适配轨迹，避免线条错位或跑出视野
    var refresh = function () {
      if (!detailMap) return;
      try {
        detailMap.invalidateSize();
        fitTrack(detailMap, res.pts, opts);
      } catch (e) {
        /* ignore */
      }
    };
    setTimeout(refresh, 60);
    setTimeout(refresh, 340);
    return true;
  }

  function resize() {
    if (map) {
      try {
        map.invalidateSize();
      } catch (e) {
        /* ignore */
      }
    }
    if (detailMap) {
      try {
        detailMap.invalidateSize();
      } catch (e) {
        /* ignore */
      }
    }
  }

  global.TeslaMap = {
    init: init,
    showLive: showLive,
    showTrack: showTrack,
    showTrackIn: showTrackIn,
    clear: clear,
    resize: resize,
  };
})(window);
