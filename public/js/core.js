/**
 * Tesla 数据大盘 · 前端基础层
 * 约定：所有模块通过 window.TeslaCore 共享 状态 / 请求 / 格式化 / 图表主题。
 * 任何页面模块不要自己写 fetch 和日期格式化，避免时区与参数不一致。
 */
(function (global) {
  'use strict';

  var TZ = 'Asia/Shanghai';
  var params = new URLSearchParams(global.location.search);

  // --- 全局状态 -----------------------------------------------------------
  var rawDays = params.get('days');
  var parsedDays = rawDays === null ? 30 : Number(rawDays);
  var state = {
    demo: params.get('demo') === '1',
    carId: params.get('car') ? Number(params.get('car')) : null,
    days: rawDays !== null && isNaN(parsedDays) ? rawDays : parsedDays,
    meta: null,
    summary: null,
    cars: [],
    loading: 0,
    lastUpdated: null,
  };

  // --- 事件总线 -----------------------------------------------------------
  var listeners = {};

  function on(event, fn) {
    (listeners[event] = listeners[event] || []).push(fn);
    return function off() {
      listeners[event] = (listeners[event] || []).filter(function (f) {
        return f !== fn;
      });
    };
  }

  function emit(event, payload) {
    (listeners[event] || []).slice().forEach(function (fn) {
      try {
        fn(payload);
      } catch (e) {
        console.error('[event:' + event + ']', e);
      }
    });
  }

  // --- 请求 ---------------------------------------------------------------
  function qs(extra) {
    var q = new URLSearchParams();
    if (state.demo) q.set('demo', '1');
    if (state.carId) q.set('car', String(state.carId));
    if (state.days) q.set('days', String(state.days));
    Object.keys(extra || {}).forEach(function (k) {
      if (extra[k] !== undefined && extra[k] !== null && extra[k] !== '') q.set(k, String(extra[k]));
    });
    return q.toString();
  }

  function api(path, extra) {
    var url = '/api' + path + '?' + qs(extra);
    state.loading += 1;
    return fetch(url, { headers: { Accept: 'application/json' } })
      .then(function (res) {
        return res.json().then(function (body) {
          if (!res.ok) throw new Error(body.error || 'HTTP ' + res.status);
          return body;
        });
      })
      .catch(function (err) {
        console.error('[api] ' + url, err);
        throw err;
      })
      .then(
        function (body) {
          state.loading -= 1;
          return body;
        },
        function (err) {
          state.loading -= 1;
          throw err;
        }
      );
  }

  // --- 日期/数字格式化（固定 Asia/Shanghai） ------------------------------
  function parts(value) {
    var d = value instanceof Date ? value : new Date(value);
    if (isNaN(d.getTime())) return null;
    var fmt = new Intl.DateTimeFormat('en-CA', {
      timeZone: TZ,
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
      hour12: false,
    });
    var out = {};
    fmt.formatToParts(d).forEach(function (p) {
      out[p.type] = p.value;
    });
    if (out.hour === '24') out.hour = '00';
    return out;
  }

  function pad(n) {
    return n < 10 ? '0' + n : String(n);
  }

  function isNum(v) {
    return v !== null && v !== undefined && v !== '' && !isNaN(Number(v));
  }

  var fmt = {
    date: function (v) {
      var p = parts(v);
      return p ? p.month + '-' + p.day : '--';
    },
    dateFull: function (v) {
      var p = parts(v);
      return p ? p.year + '-' + p.month + '-' + p.day : '--';
    },
    time: function (v) {
      var p = parts(v);
      return p ? p.hour + ':' + p.minute : '--';
    },
    datetime: function (v) {
      var p = parts(v);
      return p ? p.month + '-' + p.day + ' ' + p.hour + ':' + p.minute : '--';
    },
    datetimeFull: function (v) {
      var p = parts(v);
      return p ? p.year + '-' + p.month + '-' + p.day + ' ' + p.hour + ':' + p.minute : '--';
    },
    /** 相对时间：3 分钟前 */
    ago: function (v) {
      if (!v) return '--';
      var diff = Date.now() - new Date(v).getTime();
      if (isNaN(diff)) return '--';
      var s = Math.max(0, Math.round(diff / 1000));
      if (s < 60) return s + ' 秒前';
      if (s < 3600) return Math.round(s / 60) + ' 分钟前';
      if (s < 86400) return Math.round(s / 3600) + ' 小时前';
      return Math.round(s / 86400) + ' 天前';
    },
    num: function (v, digits) {
      if (!isNum(v)) return '--';
      var d = digits === undefined ? 0 : digits;
      return Number(v).toLocaleString('zh-CN', { minimumFractionDigits: d, maximumFractionDigits: d });
    },
    km: function (v, digits) {
      return isNum(v) ? fmt.num(v, digits === undefined ? 1 : digits) + ' km' : '--';
    },
    kwh: function (v, digits) {
      return isNum(v) ? fmt.num(v, digits === undefined ? 1 : digits) + ' kWh' : '--';
    },
    cny: function (v) {
      return isNum(v) ? '¥' + fmt.num(v, 2) : '--';
    },
    pct: function (v, digits) {
      return isNum(v) ? fmt.num(v, digits === undefined ? 0 : digits) + '%' : '--';
    },
    temp: function (v) {
      return isNum(v) ? fmt.num(v, 1) + '°C' : '--';
    },
    /** 分钟 -> 1小时23分 */
    duration: function (min) {
      if (!isNum(min)) return '--';
      var m = Math.round(Number(min));
      if (m < 60) return m + ' 分钟';
      var h = Math.floor(m / 60);
      var rest = m % 60;
      return h + ' 小时' + (rest ? ' ' + rest + ' 分' : '');
    },
    /** 秒 -> 1h 23m（图表/表格用短格式） */
    durationShort: function (sec) {
      if (!isNum(sec)) return '--';
      var h = Math.floor(sec / 3600);
      var m = Math.round((sec % 3600) / 60);
      if (h > 0) return h + 'h ' + pad(m) + 'm';
      return m + 'm';
    },
    speed: function (v) {
      return isNum(v) ? fmt.num(v, 0) + ' km/h' : '--';
    },
  };

  // --- 状态语义 -----------------------------------------------------------
  var STATES = {
    driving: { label: '行驶中', color: '#35c4ff' },
    charging: { label: '充电中', color: '#34d399' },
    online: { label: '在线', color: '#a78bfa' },
    asleep: { label: '休眠', color: '#64748b' },
    offline: { label: '离线', color: '#f87171' },
    updating: { label: '升级中', color: '#fbbf24' },
    waiting_for_charge: { label: '待充电', color: '#22d3ee' },
  };

  function stateInfo(name) {
    return STATES[name] || { label: name || '未知', color: '#8b95a5' };
  }

  // --- 配色 ---------------------------------------------------------------
  var palette = {
    accent: '#e82127',
    electric: '#35c4ff',
    green: '#34d399',
    amber: '#fbbf24',
    purple: '#a78bfa',
    red: '#f87171',
    gray: '#8b95a5',
    grid: 'rgba(255,255,255,0.06)',
    axis: 'rgba(255,255,255,0.35)',
    series: ['#e82127', '#35c4ff', '#34d399', '#fbbf24', '#a78bfa', '#f87171', '#22d3ee', '#94a3b8'],
  };

  // --- ECharts 主题基础 ---------------------------------------------------
  var chartRegistry = [];

  function initChart(el) {
    var node = typeof el === 'string' ? document.getElementById(el) : el;
    if (!node || !global.echarts) return null;
    var existing = global.echarts.getInstanceByDom(node);
    var chart = existing || global.echarts.init(node, null, { renderer: 'canvas' });
    if (chartRegistry.indexOf(chart) === -1) chartRegistry.push(chart);
    return chart;
  }

  function resizeAll() {
    chartRegistry.forEach(function (c) {
      try {
        c.resize();
      } catch (e) {
        /* ignore */
      }
    });
  }

  var chartBase = {
    textStyle: { fontFamily: '-apple-system, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif', color: '#c9d1d9' },
    grid: { left: 12, right: 20, top: 36, bottom: 8, containLabel: true },
    tooltip: {
      trigger: 'axis',
      backgroundColor: 'rgba(20,23,28,0.95)',
      borderColor: 'rgba(255,255,255,0.12)',
      borderWidth: 1,
      textStyle: { color: '#e6edf3', fontSize: 12 },
      axisPointer: { type: 'cross', lineStyle: { color: 'rgba(255,255,255,0.25)' }, crossStyle: { color: 'rgba(255,255,255,0.25)' } },
    },
    legend: {
      top: 0,
      right: 0,
      itemWidth: 10,
      itemHeight: 10,
      textStyle: { color: '#8b95a5', fontSize: 11 },
      inactiveColor: '#4b5563',
    },
    categoryAxis: {
      axisLine: { lineStyle: { color: 'rgba(255,255,255,0.12)' } },
      axisTick: { show: false },
      axisLabel: { color: '#7d8797', fontSize: 11 },
      splitLine: { show: false },
    },
    valueAxis: {
      axisLine: { show: false },
      axisTick: { show: false },
      axisLabel: { color: '#7d8797', fontSize: 11 },
      splitLine: { lineStyle: { color: 'rgba(255,255,255,0.06)' } },
    },
  };

  // --- 工具 ---------------------------------------------------------------
  function toast(message, kind) {
    var node = document.getElementById('toast');
    if (!node) return;
    node.textContent = message;
    node.className = 'toast show' + (kind ? ' ' + kind : '');
    clearTimeout(node._timer);
    node._timer = setTimeout(function () {
      node.className = 'toast';
    }, 3200);
  }

  function escapeHtml(value) {
    return String(value === null || value === undefined ? '' : value).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  /** 更新 URL 参数但不刷新页面 */
  function syncUrl() {
    var url = new URL(global.location.href);
    url.searchParams.set('days', String(state.days));
    if (state.demo) url.searchParams.set('demo', '1');
    else url.searchParams.delete('demo');
    if (state.carId) url.searchParams.set('car', String(state.carId));
    global.history.replaceState(null, '', url.toString());
  }

  global.TeslaCore = {
    TZ: TZ,
    state: state,
    api: api,
    qs: qs,
    fmt: fmt,
    stateInfo: stateInfo,
    palette: palette,
    chartBase: chartBase,
    initChart: initChart,
    resizeAll: resizeAll,
    on: on,
    emit: emit,
    toast: toast,
    escapeHtml: escapeHtml,
    syncUrl: syncUrl,
  };
})(window);
