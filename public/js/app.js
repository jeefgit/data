/**
 * Tesla 数据大盘 · 页面装配
 * 依赖：window.TeslaCore（必需）、window.TeslaCharts / TeslaMap / TeslaDetails（可选）。
 * 负责：拉取 API、渲染 KPI / 状态卡 / 数据概览 / 表格、筛选与自动刷新。
 */
(function (global) {
  'use strict';

  var C = global.TeslaCore;
  if (!C) return;

  var doc = global.document;
  var PAGE_SIZE = 50;
  var refreshToken = 0;
  var mapInited = false;
  var resizeTimer = null;

  var drives = { gen: 0, offset: 0, total: 0, loading: false };
  var charges = { gen: 0, offset: 0, total: 0, loading: false };

  // --- 小工具 -------------------------------------------------------------
  function $(id) {
    return doc.getElementById(id);
  }

  function isNum(v) {
    return v !== null && v !== undefined && v !== '' && !isNaN(Number(v));
  }

  function n(v, digits) {
    return isNum(v) ? C.fmt.num(v, digits === undefined ? 0 : digits) : '--';
  }

  function hexAlpha(hex, a) {
    var m = /^#([0-9a-f]{6})$/i.exec(String(hex || ''));
    if (!m) return 'rgba(139,149,165,' + a + ')';
    var v = parseInt(m[1], 16);
    return 'rgba(' + ((v >> 16) & 255) + ',' + ((v >> 8) & 255) + ',' + (v & 255) + ',' + a + ')';
  }

  function esc(v) {
    return C.escapeHtml(v);
  }

  function toastError(prefix, err) {
    C.toast(prefix + ': ' + (err && err.message ? err.message : '网络错误'), 'error');
  }

  /** 统一请求：失败提示并返回 null，避免未捕获异常。 */
  function load(path, extra) {
    return C.api(path, extra).catch(function (err) {
      toastError('加载失败', err);
      return null;
    });
  }

  function emptyRow(colspan) {
    return '<tr class="empty-row"><td colspan="' + colspan + '">暂无数据 · 数据积累中</td></tr>';
  }

  function kv(label, value) {
    return (
      '<div class="kv"><span class="kv-label">' +
      esc(label) +
      '</span><span class="kv-value">' +
      value +
      '</span></div>'
    );
  }

  function infoRow(label, value) {
    return (
      '<div class="info-row"><span class="info-label">' +
      esc(label) +
      '</span><span class="info-value">' +
      value +
      '</span></div>'
    );
  }

  function kpi(label, value, unit, sub) {
    return (
      '<div class="kpi">' +
      '<div class="kpi-label">' + esc(label) + '</div>' +
      '<div class="kpi-value">' + value + (unit ? '<span class="kpi-unit">' + esc(unit) + '</span>' : '') + '</div>' +
      (sub ? '<div class="kpi-sub">' + esc(sub) + '</div>' : '') +
      '</div>'
    );
  }

  // --- 顶栏 ---------------------------------------------------------------
  function syncRangeButtons() {
    var box = $('range-switch');
    if (!box) return;
    var buttons = box.querySelectorAll('button[data-days]');
    for (var i = 0; i < buttons.length; i += 1) {
      var d = Number(buttons[i].getAttribute('data-days'));
      var active = d === Number(C.state.days);
      buttons[i].classList.toggle('active', active);
      buttons[i].setAttribute('aria-pressed', active ? 'true' : 'false');
    }
  }

  function syncDemoBadge() {
    var badge = $('demo-badge');
    if (badge) badge.hidden = !C.state.demo;
    var btn = $('demo-toggle');
    if (btn) {
      btn.setAttribute('aria-pressed', C.state.demo ? 'true' : 'false');
      btn.textContent = C.state.demo ? '演示 · 开' : '演示';
    }
  }

  function touchUpdated() {
    C.state.lastUpdated = Date.now();
    var el = $('updated-at');
    if (el) el.textContent = '更新于 ' + C.fmt.datetimeFull(new Date());
  }

  function setBusy(busy) {
    var btn = $('refresh-btn');
    if (!btn) return;
    btn.disabled = !!busy;
    btn.textContent = busy ? '刷新中…' : '刷新';
  }

  function fillCars(cars) {
    var sel = $('car-select');
    if (!sel) return;
    var list = Array.isArray(cars) ? cars : [];
    if (!list.length) {
      sel.innerHTML = '<option value="">暂无车辆</option>';
      return;
    }
    var html = '';
    list.forEach(function (car) {
      var label = car.name || ('车辆 ' + car.id);
      if (car.model) label += ' · Model ' + car.model;
      var value = car.id === null || car.id === undefined ? '' : String(car.id);
      html += '<option value="' + esc(value) + '">' + esc(label) + '</option>';
    });
    sel.innerHTML = html;
    if (C.state.carId !== null && C.state.carId !== undefined) sel.value = String(C.state.carId);
    else if (list[0]) sel.value = String(list[0].id);
  }

  // --- 数据加载 -----------------------------------------------------------
  function loadMeta() {
    return C.api('/meta')
      .then(function (meta) {
        if (!meta) return null;
        C.state.meta = meta;
        C.state.cars = Array.isArray(meta.cars) ? meta.cars : [];
        if ((C.state.carId === null || C.state.carId === undefined) && C.state.cars[0]) {
          C.state.carId = C.state.cars[0].id;
        }
        fillCars(C.state.cars);
        renderInfo(meta);
        return meta;
      })
      .catch(function (err) {
        toastError('车辆信息加载失败', err);
        return null;
      });
  }

  function loadLive() {
    return load('/live', { days: C.state.days }).then(function (d) {
      if (!d) return;
      initMap();
      var mapHandled = false;
      if (global.TeslaMap && typeof global.TeslaMap.showLive === 'function') {
        mapHandled = true;
        try {
          global.TeslaMap.showLive(d.position || null, Array.isArray(d.recent) ? d.recent : []);
        } catch (e) {
          console.error('[map] showLive failed', e);
        }
      }
      // 地图模块存在时由它维护 #map-caption，避免互相覆盖。
      if (!mapHandled) {
        var cap = $('map-caption');
        if (cap) {
          var pos = d.position;
          var state = d.state ? C.stateInfo(d.state.state) : null;
          if (pos && isNum(pos.latitude) && isNum(pos.longitude)) {
            cap.textContent = '最近位置 ' + C.fmt.datetimeFull(pos.date) + (state ? ' · ' + state.label : '');
          } else {
            cap.textContent = '暂无位置数据 · 数据积累中';
          }
        }
      }
    });
  }

  function initMap() {
    if (mapInited) return;
    var node = $('map');
    if (!node) return;
    if (global.TeslaMap && typeof global.TeslaMap.init === 'function') {
      try {
        global.TeslaMap.init();
        mapInited = true;
      } catch (e) {
        console.error('[map] init failed', e);
      }
    }
  }

  function refreshAll() {
    var token = (refreshToken += 1);
    setBusy(true);
    var days = C.state.days;

    var jobs = [
      load('/summary', { days: days }).then(function (d) {
        if (d && token === refreshToken) {
          C.state.summary = d;
          renderSummary(d);
        }
      }),
      load('/timeseries', { days: days }).then(function (d) {
        if (d && token === refreshToken) renderCharts(d);
      }),
      load('/states', { days: days }).then(function (d) {
        if (d && token === refreshToken && global.TeslaCharts) {
          global.TeslaCharts.renderStates($('chart-states'), d.byState);
        }
      }),
      resetDrives(),
      resetCharges(),
    ];

    return Promise.all(jobs)
      .catch(function (err) {
        console.error('[app] refresh failed', err);
      })
      .then(function () {
        if (token === refreshToken) {
          setBusy(false);
          touchUpdated();
        }
      });
  }

  function renderCharts(ts) {
    if (!global.TeslaCharts) return;
    global.TeslaCharts.renderBattery($('chart-battery'), ts ? ts.battery : null);
    global.TeslaCharts.renderDaily($('chart-daily'), ts ? ts.daily : null);
  }

  // --- 渲染：KPI / 状态 / 概览 ---------------------------------------------
  function renderSummary(s) {
    renderKpis(s);
    renderStatus(s);
    updateEmptyHint();
  }

  function renderKpis(s) {
    var row = $('kpi-row');
    if (!row) return;
    var st = s.status || {};
    var pos = st.position || {};
    var total = s.totals || {};
    var period = s.period || {};
    var stateLabel = st.state ? C.stateInfo(st.state).label : '';
    var periodLabel =
      Number(C.state.days) === 0
        ? '全部'
        : Number(period.days) > 0
        ? '近 ' + period.days + ' 天'
        : '全部';

    row.innerHTML = [
      kpi('当前电量', n(pos.battery_level, 0), '%', stateLabel || '--'),
      kpi('剩余续航', n(pos.rated_battery_range_km, 1), 'km', pos.date ? '数据 ' + C.fmt.ago(pos.date) : '--'),
      kpi('总里程', n(total.odometer, 0), 'km', '累计'),
      kpi('期间行驶', n(period.distance, 1), 'km', periodLabel),
      kpi('期间充电', n(period.chargeKwh, 1), 'kWh', n(period.charges, 0) + ' 次'),
      kpi('期间花费', C.fmt.cny(period.chargeCost), '', '充电费用'),
    ].join('');
  }

  function renderStatus(s) {
    var body = $('status-body');
    if (!body) return;
    var st = s.status || {};
    var pos = st.position || {};
    var info = C.stateInfo(st.state);

    var html = '<div class="status-top">';
    html +=
      '<span class="status-badge" style="color:' +
      info.color +
      ';border-color:' +
      hexAlpha(info.color, 0.42) +
      ';background:' +
      hexAlpha(info.color, 0.12) +
      '">' +
      esc(info.label) +
      '</span>';
    html += '<span class="status-since">' + esc(C.fmt.ago(st.stateSince)) + '</span>';
    html += '</div>';

    html += '<div class="kv-grid">';
    html += kv('车外温度', esc(C.fmt.temp(pos.outside_temp)));
    html += kv('车内温度', esc(C.fmt.temp(pos.inside_temp)));
    html += kv('软件版本', st.software ? esc(st.software) : '--');
    html += kv('最后数据', pos.date ? esc(C.fmt.datetime(pos.date)) : '--');
    html += '</div>';

    var bat = s.battery || {};
    var levelRange =
      isNum(bat.periodMinLevel) && isNum(bat.periodMaxLevel)
        ? n(bat.periodMinLevel, 0) + '% → ' + n(bat.periodMaxLevel, 0) + '%'
        : '--';
    html += '<div class="battery-info"><div class="tpms-title">电池信息</div><div class="kv-grid">';
    html += kv('当前电量', esc(C.fmt.pct(bat.level)));
    html += kv('可用电量', esc(C.fmt.pct(bat.usableLevel)));
    html += kv('额定续航', esc(C.fmt.km(bat.ratedRange, 1)));
    html += kv('理想续航', esc(C.fmt.km(bat.idealRange, 1)));
    html += kv('估算续航', esc(C.fmt.km(bat.estRange, 1)));
    html += kv('满电续航估算', esc(C.fmt.km(bat.fullRangeEstimate, 1)));
    html += kv('期间电量区间', levelRange);
    html += kv('期间平均电量', esc(C.fmt.pct(bat.periodAvgLevel, 1)));
    html += '</div></div>';

    var tot = s.totals || {};
    html += '<div class="battery-info"><div class="tpms-title">累计充电</div><div class="kv-grid">';
    html += kv('累计充电次数', n(tot.charges, 0) + ' 次');
    html += kv('累计充入电量', esc(C.fmt.kwh(tot.chargeKwh, 1)));
    html += kv('累计充电费用', esc(C.fmt.cny(tot.chargeCost)));
    html += kv('累计充电时长', esc(C.fmt.duration(tot.chargeMinutes)));
    html += '</div></div>';

    html += '<div class="tpms"><div class="tpms-title">胎压 · bar</div><div class="tpms-grid">';
    html += tpmsCell('左前', pos.tpms_pressure_fl);
    html += tpmsCell('右前', pos.tpms_pressure_fr);
    html += tpmsCell('左后', pos.tpms_pressure_rl);
    html += tpmsCell('右后', pos.tpms_pressure_rr);
    html += '</div></div>';

    body.innerHTML = html;
  }

  function tpmsCell(label, value) {
    return '<div class="tpms-cell"><span>' + esc(label) + '</span>' + (isNum(value) ? C.fmt.num(value, 1) : '--') + '</div>';
  }

  function renderInfo(meta) {
    var body = $('info-body');
    if (!body) return;
    var m = meta || C.state.meta || {};
    var counts = m.counts || {};
    var range = m.range || {};

    var html = '<div class="info-list">';
    html += infoRow('位置记录', n(counts.positions, 0) + ' 条');
    html += infoRow('状态记录', n(counts.states, 0) + ' 条');
    html += infoRow('行程记录', n(counts.drives, 0) + ' 条');
    html += infoRow('充电记录', n(counts.charging_processes, 0) + ' 条');
    html += infoRow(
      '数据区间',
      range.first && range.last
        ? esc(C.fmt.dateFull(range.first)) + ' → ' + esc(C.fmt.dateFull(range.last))
        : '暂无数据'
    );
    html += infoRow('数据库', esc(m.pgVersion || '--'));
    html += infoRow('时区', esc(m.timezone || '--'));
    html += infoRow('服务器时间', esc(C.fmt.datetimeFull(m.serverTime)));
    html += '</div>';
    body.innerHTML = html;
  }

  function updateEmptyHint() {
    var hint = $('empty-hint');
    if (!hint) return;
    var s = C.state.summary;
    if (!s || C.state.demo) {
      hint.hidden = true;
      return;
    }
    var period = s.period || {};
    var none = Number(period.drives || 0) === 0 && Number(period.charges || 0) === 0;
    hint.hidden = !none;
  }

  // --- 表格 ---------------------------------------------------------------
  function routeCell(it) {
    var start = it.startAddress || '--';
    var end = it.endAddress || '--';
    return (
      '<div class="route">' +
      '<span class="route-text" title="' + esc(start) + '">' + esc(start) + '</span>' +
      '<span class="route-arrow">→</span>' +
      '<span class="route-text" title="' + esc(end) + '">' + esc(end) + '</span>' +
      '</div>'
    );
  }

  function driveRow(it) {
    var id = it.id === null || it.id === undefined ? '' : String(it.id);
    var energy = isNum(it.energyKwh)
      ? esc(C.fmt.kwh(it.energyKwh, 2)) +
        '<div class="cell-sub">' + (isNum(it.efficiency) ? n(it.efficiency, 1) + ' kWh/100km' : '--') + '</div>'
      : '--';

    return (
      '<tr class="data-row" data-id="' + esc(id) + '">' +
      '<td><div class="cell-strong">' + esc(C.fmt.datetime(it.startDate)) + '</div>' +
      '<div class="cell-sub">→ ' + esc(C.fmt.time(it.endDate)) + '</div></td>' +
      '<td>' + routeCell(it) + '</td>' +
      '<td class="num">' + esc(C.fmt.km(it.distance, 1)) + '</td>' +
      '<td class="num">' + esc(C.fmt.duration(it.durationMin)) + '</td>' +
      '<td class="num">' + esc(C.fmt.speed(it.avgSpeed)) + '</td>' +
      '<td class="num">' + energy + '</td>' +
      '</tr>'
    );
  }

  function chargeRow(it) {
    var id = it.id === null || it.id === undefined ? '' : String(it.id);
    var loc = it.location || '--';
    var tag = it.fast
      ? '<span class="tag fast">快充</span>'
      : '<span class="tag slow">慢充</span>';
    var batteryRange =
      (isNum(it.startBattery) ? n(it.startBattery, 0) + '%' : '--') +
      ' → ' +
      (isNum(it.endBattery) ? n(it.endBattery, 0) + '%' : '--');

    return (
      '<tr class="data-row" data-id="' + esc(id) + '">' +
      '<td><div class="cell-strong">' + esc(C.fmt.datetime(it.startDate)) + '</div>' +
      '<div class="cell-sub">→ ' + esc(C.fmt.time(it.endDate)) + '</div></td>' +
      '<td><span class="route-text" title="' + esc(loc) + '">' + esc(loc) + '</span>' + tag + '</td>' +
      '<td>' + batteryRange + '</td>' +
      '<td class="num">' + (isNum(it.energyAdded) ? esc(C.fmt.kwh(it.energyAdded, 1)) : '--') + '</td>' +
      '<td class="num">' + (isNum(it.maxPower) ? n(it.maxPower, 0) + ' kW' : '--') + '</td>' +
      '<td class="num">' + esc(C.fmt.duration(it.durationMin)) + '</td>' +
      '<td class="num">' + esc(C.fmt.cny(it.cost)) + '</td>' +
      '</tr>'
    );
  }

  function fetchDrives(gen, append) {
    if (gen !== drives.gen || drives.loading) return Promise.resolve();
    drives.loading = true;
    var body = $('drive-body');
    var more = $('drive-more');

    return C.api('/drives', { days: C.state.days, limit: PAGE_SIZE, offset: drives.offset })
      .then(function (d) {
        if (gen !== drives.gen) return;
        var items = (d && d.items) || [];
        var total = Number(d && d.total) || 0;
        if (!body) return;

        if (!append) body.innerHTML = '';
        if (!items.length) {
          if (!append) body.innerHTML = emptyRow(6);
          drives.total = total;
          if (more) more.hidden = true;
          return;
        }

        var html = '';
        items.forEach(function (it) {
          html += driveRow(it);
        });
        body.insertAdjacentHTML('beforeend', html);
        drives.offset += items.length;
        drives.total = total;
        if (more) more.hidden = drives.offset >= drives.total || items.length < PAGE_SIZE;
      })
      .catch(function (err) {
        if (gen === drives.gen) {
          toastError('行程加载失败', err);
          if (!append && body) body.innerHTML = emptyRow(6);
          if (more) more.hidden = true;
        }
      })
      .then(function () {
        if (gen === drives.gen) drives.loading = false;
      });
  }

  function resetDrives() {
    drives.gen += 1;
    drives.offset = 0;
    drives.total = 0;
    drives.loading = false;
    var body = $('drive-body');
    if (body) body.innerHTML = '';
    var more = $('drive-more');
    if (more) more.hidden = true;
    return fetchDrives(drives.gen, false);
  }

  function fetchCharges(gen, append) {
    if (gen !== charges.gen || charges.loading) return Promise.resolve();
    charges.loading = true;
    var body = $('charge-body');
    var more = $('charge-more');

    return C.api('/charges', { days: C.state.days, limit: PAGE_SIZE, offset: charges.offset })
      .then(function (d) {
        if (gen !== charges.gen) return;
        var items = (d && d.items) || [];
        var total = Number(d && d.total) || 0;
        if (!body) return;

        if (!append) body.innerHTML = '';
        if (!items.length) {
          if (!append) body.innerHTML = emptyRow(7);
          charges.total = total;
          if (more) more.hidden = true;
          return;
        }

        var html = '';
        items.forEach(function (it) {
          html += chargeRow(it);
        });
        body.insertAdjacentHTML('beforeend', html);
        charges.offset += items.length;
        charges.total = total;
        if (more) more.hidden = charges.offset >= charges.total || items.length < PAGE_SIZE;
      })
      .catch(function (err) {
        if (gen === charges.gen) {
          toastError('充电记录加载失败', err);
          if (!append && body) body.innerHTML = emptyRow(7);
          if (more) more.hidden = true;
        }
      })
      .then(function () {
        if (gen === charges.gen) charges.loading = false;
      });
  }

  function resetCharges() {
    charges.gen += 1;
    charges.offset = 0;
    charges.total = 0;
    charges.loading = false;
    var body = $('charge-body');
    if (body) body.innerHTML = '';
    var more = $('charge-more');
    if (more) more.hidden = true;
    return fetchCharges(charges.gen, false);
  }

  // --- 详情跳转 -----------------------------------------------------------
  function selectDrive(id) {
    if (global.TeslaDetails && typeof global.TeslaDetails.openDrive === 'function') {
      global.TeslaDetails.openDrive(id);
      ensureMapVisible();
    }
  }

  // 打开行程详情时，如果地图不在视野内就滚过去，方便同时看轨迹
  function ensureMapVisible() {
    var card = document.getElementById('card-map');
    if (!card || typeof card.getBoundingClientRect !== 'function') return;
    var rect = card.getBoundingClientRect();
    if (rect.top < 80 || rect.bottom > global.innerHeight) {
      try {
        card.scrollIntoView({ behavior: 'smooth', block: 'center' });
      } catch (e) {
        card.scrollIntoView();
      }
    }
  }

  function selectCharge(id) {
    if (global.TeslaDetails && typeof global.TeslaDetails.openCharge === 'function') {
      global.TeslaDetails.openCharge(id);
    }
  }

  // --- 交互 ---------------------------------------------------------------
  function onFilterChanged() {
    C.syncUrl();
    syncRangeButtons();
    syncDemoBadge();
    C.emit('reload');
    refreshAll();
    loadLive();
  }

  function bindHeader() {
    var box = $('range-switch');
    if (box) {
      box.addEventListener('click', function (e) {
        var btn = e.target.closest ? e.target.closest('button[data-days]') : null;
        if (!btn) return;
        var days = Number(btn.getAttribute('data-days'));
        if (isNaN(days) || days === Number(C.state.days)) return;
        C.state.days = days;
        onFilterChanged();
      });
    }

    var demo = $('demo-toggle');
    if (demo) {
      demo.addEventListener('click', function () {
        C.state.demo = !C.state.demo;
        onFilterChanged();
      });
    }

    var refresh = $('refresh-btn');
    if (refresh) {
      refresh.addEventListener('click', function () {
        refreshAll();
        loadLive();
      });
    }

    var car = $('car-select');
    if (car) {
      car.addEventListener('change', function () {
        var v = Number(car.value);
        C.state.carId = isNaN(v) || car.value === '' ? null : v;
        onFilterChanged();
      });
    }

    var driveBody = $('drive-body');
    if (driveBody) {
      driveBody.addEventListener('click', function (e) {
        var tr = e.target.closest ? e.target.closest('tr[data-id]') : null;
        if (tr) selectDrive(tr.getAttribute('data-id'));
      });
    }

    var chargeBody = $('charge-body');
    if (chargeBody) {
      chargeBody.addEventListener('click', function (e) {
        var tr = e.target.closest ? e.target.closest('tr[data-id]') : null;
        if (tr) selectCharge(tr.getAttribute('data-id'));
      });
    }

    var driveMore = $('drive-more');
    if (driveMore) {
      driveMore.addEventListener('click', function () {
        fetchDrives(drives.gen, true);
      });
    }

    var chargeMore = $('charge-more');
    if (chargeMore) {
      chargeMore.addEventListener('click', function () {
        fetchCharges(charges.gen, true);
      });
    }
  }

  // --- 自动刷新 / 自适应 ---------------------------------------------------
  function isDetailOpen() {
    if (global.TeslaDetails && typeof global.TeslaDetails.isOpen === 'function') {
      try {
        return global.TeslaDetails.isOpen();
      } catch (e) {
        /* ignore */
      }
    }
    if (document.querySelector('.detail-drawer-backdrop.open')) return true;
    var modal = document.getElementById('modal');
    return !!(modal && !modal.hasAttribute('hidden'));
  }

  function tick() {
    if (doc.hidden || !C.state.meta) return;
    load('/summary', { days: C.state.days }).then(function (d) {
      if (d) {
        C.state.summary = d;
        renderSummary(d);
        touchUpdated();
      }
    });
    // 正在查看某个行程/充电详情时，不要用实时位置覆盖地图上的轨迹
    if (!isDetailOpen()) loadLive();
  }

  function onResize() {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(function () {
      C.resizeAll();
      if (global.TeslaMap && typeof global.TeslaMap.resize === 'function') {
        try {
          global.TeslaMap.resize();
        } catch (e) {
          /* ignore */
        }
      }
    }, 160);
  }

  // --- 启动 ---------------------------------------------------------------
  function boot() {
    bindHeader();
    syncRangeButtons();
    syncDemoBadge();
    initMap();

    loadMeta()
      .then(function () {
        return refreshAll();
      })
      .then(function () {
        loadLive();
      });

    global.setInterval(tick, 60000);

    global.addEventListener('resize', onResize);

    doc.addEventListener('visibilitychange', function () {
      if (doc.hidden) return;
      if (!C.state.lastUpdated || Date.now() - C.state.lastUpdated > 60000) tick();
    });
  }

  // 供地图 / 详情模块调用的公共入口
  global.TeslaUI = {
    refresh: function () {
      return refreshAll().then(function () {
        loadLive();
      });
    },
    selectDrive: selectDrive,
    selectCharge: selectCharge,
  };

  if (doc.readyState === 'loading') doc.addEventListener('DOMContentLoaded', boot);
  else boot();
})(window);
