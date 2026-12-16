/**
 * Tesla 数据大盘 · 行程 / 充电详情（T3）
 * 导出：window.TeslaDetails = { openDrive, openCharge, close }
 * 依赖：window.TeslaCore（api / fmt / initChart / toast / escapeHtml / chartBase）。
 * 本模块自行创建抽屉 / 弹窗 DOM，不要求 index.html 提供结构。
 */
(function (global) {
  'use strict';

  var TC = global.TeslaCore;
  if (!TC) return;

  var drawer = null;
  var drawerBackdrop = null;
  var drawerBody = null;
  var modalEl = null;
  var modalBody = null;
  var modalBound = false;

  // --- 基础工具 -----------------------------------------------------------
  function esc(v) {
    return TC.escapeHtml ? TC.escapeHtml(v) : String(v === null || v === undefined ? '' : v);
  }

  function toNum(v) {
    if (v === null || v === undefined || v === '') return null;
    var n = Number(v);
    return isFinite(n) ? n : null;
  }

  function setMapCaption(text) {
    var el = document.getElementById('map-caption');
    if (el) el.textContent = text || '';
  }

  function disposeChart(id) {
    var node = document.getElementById(id);
    if (!node) return;
    try {
      if (global.echarts && global.echarts.getInstanceByDom) {
        var chart = global.echarts.getInstanceByDom(node);
        if (chart) chart.dispose();
      }
    } catch (e) {
      /* ignore */
    }
  }

  function metric(label, value, extraClass) {
    return (
      '<div class="detail-metric' +
      (extraClass ? ' ' + extraClass : '') +
      '"><div class="detail-label">' +
      esc(label) +
      '</div><div class="detail-value">' +
      value +
      '</div></div>'
    );
  }

  function emptyBlock(text) {
    return '<div class="detail-empty">' + esc(text || '暂无数据 · 数据积累中') + '</div>';
  }

  function closeButtonHtml() {
    return '<button type="button" class="detail-close" data-detail-close aria-label="关闭">×</button>';
  }

  function bindCloseButtons(root) {
    if (!root) return;
    var btns = root.querySelectorAll('[data-detail-close]');
    for (var i = 0; i < btns.length; i++) {
      btns[i].addEventListener('click', close);
    }
  }

  // --- 抽屉（行程） -------------------------------------------------------
  function ensureDrawer() {
    if (drawer && document.body.contains(drawer)) return;

    drawerBackdrop = document.createElement('div');
    drawerBackdrop.className = 'detail-drawer-backdrop';
    drawerBackdrop.addEventListener('click', close);

    drawer = document.createElement('aside');
    drawer.className = 'detail-drawer';
    drawer.setAttribute('role', 'dialog');
    drawer.setAttribute('aria-modal', 'true');
    drawer.innerHTML =
      '<div class="detail-drawer-head">' +
      '<div class="detail-head-text"><div class="detail-eyebrow">行程详情</div>' +
      '<div class="detail-title" id="detail-drive-title">行程</div></div>' +
      closeButtonHtml() +
      '</div>' +
      '<div class="detail-scroll" id="detail-drawer-body"></div>';

    document.body.appendChild(drawerBackdrop);
    document.body.appendChild(drawer);

    drawerBody = document.getElementById('detail-drawer-body');
    bindCloseButtons(drawer);
  }

  function showDrawer() {
    ensureDrawer();
    if (drawerBackdrop) drawerBackdrop.classList.add('open');
    if (drawer) drawer.classList.add('open');
  }

  function hideDrawer() {
    if (drawerBackdrop) drawerBackdrop.classList.remove('open');
    if (drawer) drawer.classList.remove('open');
  }

  function setDrawerTitle(text) {
    var el = document.getElementById('detail-drive-title');
    if (el) el.textContent = text;
  }

  // --- 弹窗（充电） -------------------------------------------------------
  function ensureModal() {
    if (modalEl && document.body.contains(modalEl)) return modalEl;

    modalEl = document.getElementById('modal');

    if (modalEl) {
      modalEl.classList.add('detail-modal');
      var existingBody = document.getElementById('modal-body');
      if (existingBody) {
        existingBody.classList.add('detail-modal-body');
        modalBody = existingBody;
      } else {
        var card = document.createElement('div');
        card.className = 'detail-modal-card';
        modalBody = document.createElement('div');
        modalBody.className = 'detail-modal-body';
        card.appendChild(modalBody);
        modalEl.appendChild(card);
      }
    } else {
      modalEl = document.createElement('div');
      modalEl.id = 'modal';
      modalEl.className = 'detail-modal';
      var card2 = document.createElement('div');
      card2.className = 'detail-modal-card';
      modalBody = document.createElement('div');
      modalBody.className = 'detail-modal-body';
      card2.appendChild(modalBody);
      modalEl.appendChild(card2);
      document.body.appendChild(modalEl);
    }

    if (!modalBound) {
      modalBound = true;
      modalEl.addEventListener('click', function (e) {
        var t = e.target;
        if (!t) return;
        if (t === modalEl) {
          close();
          return;
        }
        if (t.classList && (t.classList.contains('detail-modal-backdrop') || t.classList.contains('modal-backdrop'))) {
          close();
        }
      });
    }

    return modalEl;
  }

  function hideModal() {
    disposeChart('detail-charge-chart');
    if (modalEl) {
      modalEl.classList.remove('open');
      modalEl.setAttribute('hidden', '');
    }
    if (modalBody) modalBody.innerHTML = '';
  }

  function renderModal(title, inner) {
    ensureModal();
    if (!modalBody) return;
    modalBody.innerHTML =
      '<div class="detail-modal-head">' +
      '<div class="detail-head-text"><div class="detail-eyebrow">充电详情</div>' +
      '<div class="detail-title">' +
      esc(title) +
      '</div></div>' +
      closeButtonHtml() +
      '</div><div class="detail-modal-content">' +
      inner +
      '</div>';
    bindCloseButtons(modalBody);
    if (modalEl) {
      modalEl.removeAttribute('hidden');
      modalEl.classList.add('open');
    }
  }

  // --- 图表 ---------------------------------------------------------------
  function tooltipBase() {
    return Object.assign({}, (TC.chartBase && TC.chartBase.tooltip) || {});
  }

  function categoryAxis(extra) {
    return Object.assign({}, (TC.chartBase && TC.chartBase.categoryAxis) || {}, extra || {});
  }

  function valueAxis(extra) {
    return Object.assign({}, (TC.chartBase && TC.chartBase.valueAxis) || {}, extra || {});
  }

  function xLabels(list, key, fn) {
    var out = [];
    for (var i = 0; i < list.length; i++) {
      out.push(fn(list[i][key]));
    }
    return out;
  }

  function drawDriveChart(track) {
    var chartEl = document.getElementById('detail-track-chart');
    var emptyEl = document.getElementById('detail-track-empty');
    if (!chartEl) return;

    var list = track || [];
    var usable = [];
    for (var i = 0; i < list.length; i++) {
      if (list[i] && list[i].date) usable.push(list[i]);
    }

    if (!usable.length) {
      chartEl.style.display = 'none';
      if (emptyEl) emptyEl.style.display = 'block';
      return;
    }
    chartEl.style.display = 'block';
    if (emptyEl) emptyEl.style.display = 'none';

    var times = [];
    var speeds = [];
    var battery = [];
    for (var j = 0; j < usable.length; j++) {
      var p = usable[j];
      times.push(TC.fmt.datetime(p.date));
      speeds.push(toNum(p.speed));
      battery.push(toNum(p.battery_level));
    }

    var chart = TC.initChart(chartEl);
    if (!chart) {
      chartEl.style.display = 'none';
      if (emptyEl) {
        emptyEl.style.display = 'block';
        emptyEl.textContent = '图表组件不可用，无法绘制曲线';
      }
      return;
    }

    chart.setOption(
      {
        animation: false,
        textStyle: (TC.chartBase && TC.chartBase.textStyle) || { color: '#c9d1d9' },
        grid: { left: 8, right: 14, top: 38, bottom: 6, containLabel: true },
        tooltip: Object.assign(tooltipBase(), { trigger: 'axis' }),
        legend: Object.assign({}, (TC.chartBase && TC.chartBase.legend) || {}, {
          top: 0,
          right: 0,
          data: ['速度', '电量'],
        }),
        xAxis: categoryAxis({
          type: 'category',
          boundaryGap: false,
          data: times,
          axisLabel: { color: '#7d8797', fontSize: 10, hideOverlap: true },
        }),
        yAxis: [
          valueAxis({
            type: 'value',
            name: 'km/h',
            nameTextStyle: { color: '#7d8797', fontSize: 10 },
            axisLabel: { color: '#7d8797', fontSize: 10 },
          }),
          valueAxis({
            type: 'value',
            name: '%',
            min: 0,
            max: 100,
            nameTextStyle: { color: '#7d8797', fontSize: 10 },
            axisLabel: { color: '#7d8797', fontSize: 10 },
            splitLine: { show: false },
          }),
        ],
        series: [
          {
            name: '速度',
            type: 'line',
            yAxisIndex: 0,
            data: speeds,
            smooth: true,
            showSymbol: false,
            connectNulls: true,
            lineStyle: { width: 2, color: '#35c4ff' },
            itemStyle: { color: '#35c4ff' },
            areaStyle: { color: 'rgba(53,196,255,0.12)' },
          },
          {
            name: '电量',
            type: 'line',
            yAxisIndex: 1,
            data: battery,
            smooth: true,
            showSymbol: false,
            connectNulls: true,
            lineStyle: { width: 2, color: '#34d399' },
            itemStyle: { color: '#34d399' },
          },
        ],
      },
      true
    );

    setTimeout(function () {
      try {
        chart.resize();
      } catch (e) {
        /* ignore */
      }
    }, 60);
  }

  function drawChargeChart(curve) {
    var chartEl = document.getElementById('detail-charge-chart');
    var emptyEl = document.getElementById('detail-charge-empty');
    if (!chartEl) return;

    var list = curve || [];
    var usable = [];
    for (var i = 0; i < list.length; i++) {
      if (list[i] && list[i].date) usable.push(list[i]);
    }

    if (!usable.length) {
      chartEl.style.display = 'none';
      if (emptyEl) emptyEl.style.display = 'block';
      return;
    }
    chartEl.style.display = 'block';
    if (emptyEl) emptyEl.style.display = 'none';

    var times = [];
    var powers = [];
    var battery = [];
    for (var j = 0; j < usable.length; j++) {
      var p = usable[j];
      times.push(TC.fmt.datetime(p.date));
      powers.push(toNum(p.charger_power));
      battery.push(toNum(p.battery_level));
    }

    var chart = TC.initChart(chartEl);
    if (!chart) {
      chartEl.style.display = 'none';
      if (emptyEl) {
        emptyEl.style.display = 'block';
        emptyEl.textContent = '图表组件不可用，无法绘制曲线';
      }
      return;
    }

    chart.setOption(
      {
        animation: false,
        textStyle: (TC.chartBase && TC.chartBase.textStyle) || { color: '#c9d1d9' },
        grid: { left: 8, right: 14, top: 38, bottom: 6, containLabel: true },
        tooltip: Object.assign(tooltipBase(), { trigger: 'axis' }),
        legend: Object.assign({}, (TC.chartBase && TC.chartBase.legend) || {}, {
          top: 0,
          right: 0,
          data: ['功率', '电量'],
        }),
        xAxis: categoryAxis({
          type: 'category',
          boundaryGap: false,
          data: times,
          axisLabel: { color: '#7d8797', fontSize: 10, hideOverlap: true },
        }),
        yAxis: [
          valueAxis({
            type: 'value',
            name: 'kW',
            nameTextStyle: { color: '#7d8797', fontSize: 10 },
            axisLabel: { color: '#7d8797', fontSize: 10 },
          }),
          valueAxis({
            type: 'value',
            name: '%',
            min: 0,
            max: 100,
            nameTextStyle: { color: '#7d8797', fontSize: 10 },
            axisLabel: { color: '#7d8797', fontSize: 10 },
            splitLine: { show: false },
          }),
        ],
        series: [
          {
            name: '功率',
            type: 'line',
            yAxisIndex: 0,
            data: powers,
            smooth: true,
            showSymbol: false,
            connectNulls: true,
            lineStyle: { width: 2, color: '#e82127' },
            itemStyle: { color: '#e82127' },
            areaStyle: { color: 'rgba(232,33,39,0.14)' },
          },
          {
            name: '电量',
            type: 'line',
            yAxisIndex: 1,
            data: battery,
            smooth: true,
            showSymbol: false,
            connectNulls: true,
            lineStyle: { width: 2, color: '#34d399' },
            itemStyle: { color: '#34d399' },
          },
        ],
      },
      true
    );

    setTimeout(function () {
      try {
        chart.resize();
      } catch (e) {
        /* ignore */
      }
    }, 60);
  }

  // --- 行程详情 -----------------------------------------------------------
  function renderDrive(id, data) {
    if (!drawerBody) return;
    var d = (data && data.drive) || {};
    var track = (data && data.track) || [];
    var energy = data ? data.energyKwh : null;

    var km = toNum(d.distance);
    var mins = toNum(d.duration_min);
    var avg = km !== null && mins !== null && mins > 0 ? km / (mins / 60) : null;
    var eff = toNum(energy) !== null && km !== null && km > 0 ? (toNum(energy) / km) * 100 : null;

    setDrawerTitle('行程 #' + id);

    var energyValue = TC.fmt.kwh(energy, 2);
    if (eff !== null) {
      energyValue += '<span class="detail-sub">' + TC.fmt.num(eff, 1) + ' kWh/100km</span>';
    }

    var rangeText = '--';
    if (toNum(d.start_rated_range_km) !== null || toNum(d.end_rated_range_km) !== null) {
      rangeText = TC.fmt.km(d.start_rated_range_km, 0) + ' → ' + TC.fmt.km(d.end_rated_range_km, 0);
    }

    var climbText = '--';
    if (toNum(d.ascent) !== null || toNum(d.descent) !== null) {
      climbText = '+' + TC.fmt.num(d.ascent, 0) + ' m / -' + TC.fmt.num(d.descent, 0) + ' m';
    }

    var html =
      '<div class="detail-address">' +
      '<div class="detail-addr"><span class="detail-dot detail-dot-start"></span><div class="detail-addr-main">' +
      '<div class="detail-label">起点</div><div class="detail-addr-text">' +
      esc(d.start_address || '未知起点') +
      '</div><div class="detail-addr-time">' +
      esc(TC.fmt.datetimeFull(d.start_date)) +
      '</div></div></div>' +
      '<div class="detail-addr"><span class="detail-dot detail-dot-end"></span><div class="detail-addr-main">' +
      '<div class="detail-label">终点</div><div class="detail-addr-text">' +
      esc(d.end_address || '未知终点') +
      '</div><div class="detail-addr-time">' +
      esc(TC.fmt.datetimeFull(d.end_date)) +
      '</div></div></div>' +
      '</div>' +
      '<div class="detail-section">' +
      '<div class="detail-section-title">运行指标</div>' +
      '<div class="detail-metrics">' +
      metric('里程', TC.fmt.km(d.distance, 1)) +
      metric('时长', TC.fmt.duration(d.duration_min)) +
      metric('平均速度', TC.fmt.speed(avg)) +
      metric('最高速度', TC.fmt.speed(d.speed_max)) +
      metric('能耗', energyValue) +
      metric('爬升 / 下降', climbText) +
      metric('开始续航', TC.fmt.km(d.start_rated_range_km, 0)) +
      metric('结束续航', TC.fmt.km(d.end_rated_range_km, 0)) +
      '</div>' +
      '<div class="detail-note">续航变化：' +
      rangeText +
      '</div>' +
      '</div>' +
      '<div class="detail-section">' +
      '<div class="detail-section-title">行程轨迹</div>' +
      '<div class="detail-map" id="detail-track-map" style="height:240px"></div>' +
      '<div class="detail-empty" id="detail-track-map-empty" style="display:none">暂无轨迹数据 · 数据积累中</div>' +
      '</div>' +
      '<div class="detail-section">' +
      '<div class="detail-section-title">速度 / 电量曲线</div>' +
      '<div class="detail-chart" id="detail-track-chart"></div>' +
      '<div class="detail-empty" id="detail-track-empty" style="display:none">暂无轨迹数据 · 数据积累中</div>' +
      '</div>';

    drawerBody.innerHTML = html;
    drawDriveChart(track);

    var mapShown = false;
    if (global.TeslaMap && typeof global.TeslaMap.showTrackIn === 'function') {
      try {
        mapShown = global.TeslaMap.showTrackIn('detail-track-map', track, { fit: true }) !== false;
      } catch (e) {
        mapShown = false;
      }
    }
    if (!mapShown) {
      var mapEl = document.getElementById('detail-track-map');
      var mapEmpty = document.getElementById('detail-track-map-empty');
      if (mapEl) mapEl.style.display = 'none';
      if (mapEmpty) mapEmpty.style.display = '';
    }
  }

  function openDrive(id) {
    hideModal();
    showDrawer();
    setDrawerTitle('行程 #' + id);

    disposeChart('detail-track-chart');
    if (drawerBody) {
      drawerBody.scrollTop = 0;
      drawerBody.innerHTML = '<div class="detail-loading">正在加载行程 #' + esc(id) + ' …</div>';
    }

    TC.api('/drives/' + encodeURIComponent(id))
      .then(function (data) {
        renderDrive(id, data);
      })
      .catch(function (err) {
        if (drawerBody) {
          drawerBody.innerHTML =
            '<div class="detail-error">加载失败：' + esc(err && err.message ? err.message : '未知错误') + '</div>';
        }
        TC.toast('加载失败: ' + (err && err.message ? err.message : '未知错误'));
      });
  }

  // --- 充电详情 -----------------------------------------------------------
  function renderCharge(id, data) {
    var p = (data && data.process) || {};
    var curve = (data && data.curve) || [];

    var maxPower = null;
    for (var i = 0; i < curve.length; i++) {
      var pw = toNum(curve[i] && curve[i].charger_power);
      if (pw !== null && (maxPower === null || pw > maxPower)) maxPower = pw;
    }

    var location = p.address_name || p.geofence_name || '未知地点';
    var batteryRange =
      TC.fmt.pct(p.start_battery_level) + ' → ' + TC.fmt.pct(p.end_battery_level);

    var html =
      '<div class="detail-section">' +
      '<div class="detail-section-title">充电概要</div>' +
      '<div class="detail-metrics">' +
      metric('地点', esc(location), 'detail-metric-wide') +
      metric('开始时间', esc(TC.fmt.datetimeFull(p.start_date))) +
      metric('时长', TC.fmt.duration(p.duration_min)) +
      metric('充入电量', TC.fmt.kwh(p.charge_energy_added, 2)) +
      metric('费用', TC.fmt.cny(p.cost)) +
      metric('电量区间', batteryRange) +
      metric('最高功率', maxPower === null ? '--' : TC.fmt.num(maxPower, 0) + ' kW') +
      '</div>' +
      '</div>' +
      '<div class="detail-section">' +
      '<div class="detail-section-title">功率 / 电量曲线</div>' +
      '<div class="detail-chart" id="detail-charge-chart"></div>' +
      '<div class="detail-empty" id="detail-charge-empty" style="display:none">暂无充电曲线 · 数据积累中</div>' +
      '</div>';

    renderModal(location, html);
    drawChargeChart(curve);
  }

  function openCharge(id) {
    hideDrawer();
    ensureModal();
    disposeChart('detail-charge-chart');
    if (modalBody) {
      modalBody.scrollTop = 0;
      modalBody.innerHTML =
        '<div class="detail-modal-head"><div class="detail-head-text">' +
        '<div class="detail-eyebrow">充电详情</div><div class="detail-title">充电 #' +
        esc(id) +
        '</div></div>' +
        closeButtonHtml() +
        '</div><div class="detail-modal-content"><div class="detail-loading">正在加载充电记录 #' +
        esc(id) +
        ' …</div></div>';
      bindCloseButtons(modalBody);
    }
    if (modalEl) {
      modalEl.removeAttribute('hidden');
      modalEl.classList.add('open');
    }

    TC.api('/charges/' + encodeURIComponent(id))
      .then(function (data) {
        renderCharge(id, data);
      })
      .catch(function (err) {
        TC.toast('加载失败: ' + (err && err.message ? err.message : '未知错误'));
        if (modalBody) {
          modalBody.innerHTML =
            '<div class="detail-modal-head">' +
            '<div class="detail-head-text"><div class="detail-eyebrow">充电详情</div>' +
            '<div class="detail-title">加载失败</div></div>' +
            closeButtonHtml() +
            '</div><div class="detail-modal-content"><div class="detail-error">' +
            esc(err && err.message ? err.message : '未知错误') +
            '</div></div>';
          bindCloseButtons(modalBody);
        }
      });
  }

  // --- 关闭 ---------------------------------------------------------------
  function close() {
    hideDrawer();
    hideModal();
    disposeChart('detail-track-chart');
    disposeChart('detail-charge-chart');
  }

  function isOpen() {
    if (drawer && drawer.classList.contains('open')) return true;
    if (modalEl && modalEl.classList.contains('open')) return true;
    return false;
  }

  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' || e.key === 'Esc' || e.keyCode === 27) {
      if (isOpen()) close();
    }
  });

  global.TeslaDetails = {
    openDrive: openDrive,
    openCharge: openCharge,
    close: close,
    isOpen: isOpen,
  };
})(window);
