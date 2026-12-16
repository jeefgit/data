/**
 * Tesla 数据大盘 · 图表模块
 * 依赖 window.TeslaCore（状态/格式化/图表基础），挂载 window.TeslaCharts。
 * 所有渲染函数：容器不存在、数据为空、数组长度为 0 均不抛错。
 */
(function (global) {
  'use strict';

  var C = global.TeslaCore;
  if (!C) return;

  var EMPTY_TEXT = '暂无数据 · 数据积累中';
  var FONT = '-apple-system, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif';

  // --- 小工具 -------------------------------------------------------------
  function numOrNull(v) {
    return v === null || v === undefined || v === '' || isNaN(Number(v)) ? null : Number(v);
  }

  function alpha(hex, a) {
    var m = /^#([0-9a-f]{6})$/i.exec(String(hex || ''));
    if (!m) return hex;
    var n = parseInt(m[1], 16);
    return 'rgba(' + ((n >> 16) & 255) + ',' + ((n >> 8) & 255) + ',' + (n & 255) + ',' + a + ')';
  }

  function areaStyle(hex, top, bottom) {
    var ec = global.echarts;
    if (ec && ec.graphic && ec.graphic.LinearGradient) {
      return {
        color: new ec.graphic.LinearGradient(0, 0, 0, 1, [
          { offset: 0, color: alpha(hex, top === undefined ? 0.36 : top) },
          { offset: 1, color: alpha(hex, bottom === undefined ? 0.02 : bottom) },
        ]),
      };
    }
    return { color: alpha(hex, 0.16) };
  }

  function frame() {
    return {
      textStyle: C.chartBase.textStyle,
      animationDuration: 480,
      animationEasing: 'cubicOut',
      grid: { left: 12, right: 18, top: 52, bottom: 8, containLabel: true },
      tooltip: C.chartBase.tooltip,
      legend: C.chartBase.legend,
    };
  }

  function emptyOption(text) {
    return {
      textStyle: C.chartBase.textStyle,
      animation: false,
      graphic: [
        {
          type: 'text',
          left: 'center',
          top: 'middle',
          silent: true,
          style: {
            text: text || EMPTY_TEXT,
            fill: '#7d8797',
            fontSize: 13,
            fontFamily: FONT,
            textAlign: 'center',
          },
        },
      ],
    };
  }

  function catAxis(data, gap) {
    var axis = {
      type: 'category',
      data: data,
      boundaryGap: gap !== false,
      axisLine: C.chartBase.categoryAxis.axisLine,
      axisTick: C.chartBase.categoryAxis.axisTick,
      axisLabel: Object.assign({}, C.chartBase.categoryAxis.axisLabel, { hideOverlap: true }),
      splitLine: { show: false },
    };
    return axis;
  }

  function valAxis(extra) {
    return Object.assign(
      {
        type: 'value',
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: { color: '#7d8797', fontSize: 11 },
        splitLine: { lineStyle: { color: 'rgba(255,255,255,0.06)' } },
      },
      extra || {}
    );
  }

  function apply(chart, option) {
    try {
      chart.setOption(option, true);
    } catch (e) {
      console.error('[charts] setOption failed', e);
    }
  }

  // --- 电量 / 续航趋势 ----------------------------------------------------
  function renderBattery(el, points) {
    var chart = C.initChart(el);
    if (!chart) return;
    var list = Array.isArray(points) ? points : [];
    if (!list.length) {
      apply(chart, emptyOption());
      return;
    }

    var cats = [];
    var battery = [];
    var range = [];
    list.forEach(function (p) {
      var t = p ? p.t : null;
      cats.push(C.fmt.date(t) + ' ' + C.fmt.time(t));
      battery.push(numOrNull(p ? p.battery : null));
      range.push(numOrNull(p ? p.range : null));
    });

    var option = frame();
    option.grid.top = 54;
    option.xAxis = catAxis(cats, false);
    option.yAxis = [
      valAxis({
        name: '电量 %',
        nameTextStyle: { color: '#8b95a5', fontSize: 10 },
        min: 0,
        max: 100,
        axisLabel: { color: '#7d8797', fontSize: 11, formatter: '{value}%' },
      }),
      valAxis({
        name: '续航 km',
        nameTextStyle: { color: '#8b95a5', fontSize: 10 },
        scale: true,
        splitLine: { show: false },
        axisLabel: { color: '#7d8797', fontSize: 11 },
      }),
    ];
    option.series = [
      {
        name: '电量 (%)',
        type: 'line',
        yAxisIndex: 0,
        smooth: true,
        showSymbol: false,
        symbol: 'circle',
        symbolSize: 6,
        connectNulls: true,
        lineStyle: { width: 2, color: C.palette.electric },
        itemStyle: { color: C.palette.electric },
        areaStyle: areaStyle(C.palette.electric, 0.34, 0.02),
        emphasis: { focus: 'series' },
        data: battery,
      },
      {
        name: '续航 (km)',
        type: 'line',
        yAxisIndex: 1,
        smooth: true,
        showSymbol: false,
        symbol: 'circle',
        symbolSize: 6,
        connectNulls: true,
        lineStyle: { width: 1.6, color: C.palette.amber, type: 'dashed' },
        itemStyle: { color: C.palette.amber },
        emphasis: { focus: 'series' },
        data: range,
      },
    ];
    apply(chart, option);
  }

  // --- 每日里程 / 能耗 ----------------------------------------------------
  function renderDaily(el, daily) {
    var chart = C.initChart(el);
    if (!chart) return;
    var list = Array.isArray(daily) ? daily : [];
    if (!list.length) {
      apply(chart, emptyOption());
      return;
    }

    var cats = [];
    var distance = [];
    var efficiency = [];
    var chargeKwh = [];
    var hasCharge = false;

    list.forEach(function (d) {
      var day = d && d.day ? String(d.day) : '';
      cats.push(day.length >= 10 ? day.slice(5) : day);
      var dist = numOrNull(d ? d.distance : null) || 0;
      var energy = numOrNull(d ? d.energy_kwh : null) || 0;
      var ch = numOrNull(d ? d.charge_kwh : null) || 0;
      distance.push(Math.round(dist * 10) / 10);
      efficiency.push(dist > 0 ? Math.round((energy / dist) * 1000) / 10 : null);
      chargeKwh.push(Math.round(ch * 10) / 10);
      if (ch > 0) hasCharge = true;
    });

    var option = frame();
    option.grid.top = 54;
    option.xAxis = catAxis(cats, true);
    option.yAxis = [
      valAxis({
        name: 'km',
        nameTextStyle: { color: '#8b95a5', fontSize: 10 },
        min: 0,
      }),
      valAxis({
        name: 'kWh/100km',
        nameTextStyle: { color: '#8b95a5', fontSize: 10 },
        scale: true,
        splitLine: { show: false },
      }),
    ];

    var series = [
      {
        name: '里程 (km)',
        type: 'bar',
        yAxisIndex: 0,
        barMaxWidth: 18,
        itemStyle: { color: alpha(C.palette.electric, 0.72), borderRadius: [4, 4, 0, 0] },
        emphasis: { itemStyle: { color: C.palette.electric } },
        data: distance,
      },
      {
        name: '能耗 (kWh/100km)',
        type: 'line',
        yAxisIndex: 1,
        smooth: true,
        showSymbol: false,
        symbol: 'circle',
        symbolSize: 6,
        connectNulls: false,
        lineStyle: { width: 2, color: C.palette.accent },
        itemStyle: { color: C.palette.accent },
        emphasis: { focus: 'series' },
        data: efficiency,
      },
    ];

    if (hasCharge) {
      series.splice(1, 0, {
        name: '充电 (kWh)',
        type: 'bar',
        yAxisIndex: 0,
        barMaxWidth: 18,
        itemStyle: { color: alpha(C.palette.green, 0.4), borderRadius: [4, 4, 0, 0] },
        emphasis: { itemStyle: { color: alpha(C.palette.green, 0.7) } },
        data: chargeKwh,
      });
    }

    option.series = series;
    apply(chart, option);
  }

  // --- 状态时长环形图 -----------------------------------------------------
  function renderStates(el, byState) {
    var chart = C.initChart(el);
    if (!chart) return;
    var list = Array.isArray(byState) ? byState : [];
    var rows = [];
    var total = 0;

    list.forEach(function (s) {
      if (!s) return;
      var sec = numOrNull(s.seconds);
      if (sec === null || sec <= 0) return;
      var info = C.stateInfo(s.state);
      rows.push({
        name: info.label,
        value: Math.round(sec),
        itemStyle: { color: info.color },
      });
      total += sec;
    });

    if (!rows.length) {
      apply(chart, emptyOption('暂无状态数据 · 数据积累中'));
      return;
    }

    var option = {
      textStyle: C.chartBase.textStyle,
      animationDuration: 480,
      tooltip: Object.assign({}, C.chartBase.tooltip, {
        trigger: 'item',
        axisPointer: undefined,
        formatter: function (p) {
          return p.marker + p.name + '<br/>' + C.fmt.durationShort(p.value) + ' · ' + p.percent + '%';
        },
      }),
      legend: {
        bottom: 0,
        left: 'center',
        itemWidth: 10,
        itemHeight: 10,
        textStyle: { color: '#8b95a5', fontSize: 11 },
        inactiveColor: '#4b5563',
      },
      graphic: [
        {
          type: 'text',
          left: 'center',
          top: '34%',
          silent: true,
          style: {
            text: C.fmt.durationShort(total),
            fill: '#e6edf3',
            fontSize: 21,
            fontWeight: 700,
            fontFamily: FONT,
            textAlign: 'center',
          },
        },
        {
          type: 'text',
          left: 'center',
          top: '47%',
          silent: true,
          style: {
            text: '总时长',
            fill: '#7d8797',
            fontSize: 11,
            fontFamily: FONT,
            textAlign: 'center',
          },
        },
      ],
      series: [
        {
          name: '状态时长',
          type: 'pie',
          radius: ['52%', '72%'],
          center: ['50%', '44%'],
          avoidLabelOverlap: true,
          label: { show: false },
          labelLine: { show: false },
          emphasis: { scale: true, scaleSize: 4 },
          data: rows,
        },
      ],
    };
    apply(chart, option);
  }

  // --- 充电曲线 -----------------------------------------------------------
  function renderChargeCurve(el, curve) {
    var chart = C.initChart(el);
    if (!chart) return;
    var list = Array.isArray(curve) ? curve : [];
    if (!list.length) {
      apply(chart, emptyOption('暂无充电曲线 · 数据积累中'));
      return;
    }

    var cats = [];
    var power = [];
    var battery = [];
    list.forEach(function (p) {
      var t = p ? p.date : null;
      cats.push(C.fmt.date(t) + ' ' + C.fmt.time(t));
      power.push(numOrNull(p ? p.charger_power : null));
      battery.push(numOrNull(p ? p.battery_level : null));
    });

    var option = frame();
    option.grid.top = 54;
    option.xAxis = catAxis(cats, false);
    option.yAxis = [
      valAxis({
        name: '功率 kW',
        nameTextStyle: { color: '#8b95a5', fontSize: 10 },
        min: 0,
      }),
      valAxis({
        name: '电量 %',
        nameTextStyle: { color: '#8b95a5', fontSize: 10 },
        min: 0,
        max: 100,
        splitLine: { show: false },
        axisLabel: { color: '#7d8797', fontSize: 11, formatter: '{value}%' },
      }),
    ];
    option.series = [
      {
        name: '充电功率 (kW)',
        type: 'line',
        yAxisIndex: 0,
        smooth: true,
        showSymbol: false,
        symbol: 'circle',
        symbolSize: 6,
        connectNulls: true,
        lineStyle: { width: 2, color: C.palette.accent },
        itemStyle: { color: C.palette.accent },
        areaStyle: areaStyle(C.palette.accent, 0.3, 0.02),
        emphasis: { focus: 'series' },
        data: power,
      },
      {
        name: '电量 (%)',
        type: 'line',
        yAxisIndex: 1,
        smooth: true,
        showSymbol: false,
        symbol: 'circle',
        symbolSize: 6,
        connectNulls: true,
        lineStyle: { width: 2, color: C.palette.green },
        itemStyle: { color: C.palette.green },
        emphasis: { focus: 'series' },
        data: battery,
      },
    ];
    apply(chart, option);
  }

  // --- 充电分析：快充 / 慢充电量占比 -------------------------------------
  function renderChargeMix(el, fast, slow) {
    var chart = C.initChart(el);
    if (!chart) return;
    var fastEnergy = numOrNull(fast ? fast.energy : null) || 0;
    var slowEnergy = numOrNull(slow ? slow.energy : null) || 0;
    if (fastEnergy <= 0 && slowEnergy <= 0) {
      apply(chart, emptyOption('暂无充电数据 · 数据积累中'));
      return;
    }

    var total = fastEnergy + slowEnergy;
    var rows = [];
    if (fastEnergy > 0) {
      rows.push({ name: '快充', value: Math.round(fastEnergy * 100) / 100, itemStyle: { color: C.palette.green } });
    }
    if (slowEnergy > 0) {
      rows.push({ name: '慢充', value: Math.round(slowEnergy * 100) / 100, itemStyle: { color: C.palette.electric } });
    }

    var option = {
      textStyle: C.chartBase.textStyle,
      animationDuration: 480,
      tooltip: Object.assign({}, C.chartBase.tooltip, {
        trigger: 'item',
        axisPointer: undefined,
        formatter: function (p) {
          return p.marker + p.name + '<br/>' + C.fmt.kwh(p.value, 1) + ' · ' + p.percent + '%';
        },
      }),
      legend: {
        bottom: 0,
        left: 'center',
        itemWidth: 10,
        itemHeight: 10,
        textStyle: { color: '#8b95a5', fontSize: 11 },
        inactiveColor: '#4b5563',
      },
      graphic: [
        {
          type: 'text',
          left: 'center',
          top: '34%',
          silent: true,
          style: {
            text: C.fmt.kwh(total, 1),
            fill: '#e6edf3',
            fontSize: 18,
            fontWeight: 700,
            fontFamily: FONT,
            textAlign: 'center',
          },
        },
        {
          type: 'text',
          left: 'center',
          top: '47%',
          silent: true,
          style: {
            text: '充电电量',
            fill: '#7d8797',
            fontSize: 11,
            fontFamily: FONT,
            textAlign: 'center',
          },
        },
      ],
      series: [
        {
          name: '充电电量',
          type: 'pie',
          radius: ['52%', '72%'],
          center: ['50%', '44%'],
          avoidLabelOverlap: true,
          label: { show: false },
          labelLine: { show: false },
          emphasis: { scale: true, scaleSize: 4 },
          data: rows,
        },
      ],
    };
    apply(chart, option);
  }

  // --- 充电分析：每日充电电量 / 费用（双 Y 轴） ---------------------------
  function renderChargeDaily(el, daily) {
    var chart = C.initChart(el);
    if (!chart) return;
    var list = Array.isArray(daily) ? daily : [];
    if (!list.length) {
      apply(chart, emptyOption('暂无充电数据 · 数据积累中'));
      return;
    }

    var cats = [];
    var energy = [];
    var cost = [];
    var hasData = false;
    list.forEach(function (d) {
      var day = d && d.day ? String(d.day) : '';
      cats.push(day.length >= 10 ? day.slice(5) : day);
      var en = numOrNull(d ? d.energy : null) || 0;
      var co = numOrNull(d ? d.cost : null) || 0;
      if (en > 0 || co > 0) hasData = true;
      energy.push(Math.round(en * 100) / 100);
      cost.push(Math.round(co * 100) / 100);
    });

    if (!hasData) {
      apply(chart, emptyOption('暂无充电数据 · 数据积累中'));
      return;
    }

    var option = frame();
    option.grid.top = 54;
    option.xAxis = catAxis(cats, true);
    option.yAxis = [
      valAxis({
        name: 'kWh',
        nameTextStyle: { color: '#8b95a5', fontSize: 10 },
        min: 0,
      }),
      valAxis({
        name: '费用 ¥',
        nameTextStyle: { color: '#8b95a5', fontSize: 10 },
        min: 0,
        splitLine: { show: false },
      }),
    ];
    option.series = [
      {
        name: '充电电量 (kWh)',
        type: 'bar',
        yAxisIndex: 0,
        barMaxWidth: 18,
        itemStyle: { color: alpha(C.palette.green, 0.72), borderRadius: [4, 4, 0, 0] },
        emphasis: { itemStyle: { color: C.palette.green } },
        data: energy,
      },
      {
        name: '费用 (¥)',
        type: 'line',
        yAxisIndex: 1,
        smooth: true,
        showSymbol: false,
        symbol: 'circle',
        symbolSize: 6,
        connectNulls: true,
        lineStyle: { width: 2, color: C.palette.amber },
        itemStyle: { color: C.palette.amber },
        emphasis: { focus: 'series' },
        data: cost,
      },
    ];
    apply(chart, option);
  }

  // --- 电池健康：满电续航趋势 ---------------------------------------------
  function renderBatteryHealth(el, points) {
    var chart = C.initChart(el);
    if (!chart) return;
    var list = Array.isArray(points) ? points : [];
    if (!list.length) {
      apply(chart, emptyOption('暂无电池数据 · 数据积累中'));
      return;
    }

    var cats = [];
    var ranges = [];
    var temps = [];
    var hasRange = false;
    var hasTemp = false;

    list.forEach(function (p) {
      var day = p && p.day ? String(p.day) : '';
      cats.push(day.length >= 10 ? day.slice(5) : day);
      var range = numOrNull(p ? p.fullRange : null);
      var temp = numOrNull(p ? p.outsideTemp : null);
      if (range !== null) hasRange = true;
      if (temp !== null) hasTemp = true;
      ranges.push(range);
      temps.push(temp);
    });

    if (!hasRange) {
      apply(chart, emptyOption('暂无电池数据 · 数据积累中'));
      return;
    }

    var option = frame();
    option.grid.top = 54;
    option.xAxis = catAxis(cats, false);
    option.yAxis = [
      valAxis({
        name: '满电续航 km',
        nameTextStyle: { color: '#8b95a5', fontSize: 10 },
        scale: true,
      }),
      valAxis({
        name: '温度 °C',
        nameTextStyle: { color: '#8b95a5', fontSize: 10 },
        scale: true,
        splitLine: { show: false },
      }),
    ];

    var series = [
      {
        name: '满电续航 (km)',
        type: 'line',
        yAxisIndex: 0,
        smooth: true,
        showSymbol: list.length <= 30,
        symbol: 'circle',
        symbolSize: 6,
        connectNulls: true,
        lineStyle: { width: 2, color: C.palette.electric },
        itemStyle: { color: C.palette.electric },
        areaStyle: areaStyle(C.palette.electric, 0.3, 0.02),
        emphasis: { focus: 'series' },
        data: ranges,
      },
    ];

    if (hasTemp) {
      series.push({
        name: '车外温度 (°C)',
        type: 'line',
        yAxisIndex: 1,
        smooth: true,
        showSymbol: false,
        symbol: 'circle',
        symbolSize: 5,
        connectNulls: true,
        lineStyle: { width: 1.4, color: C.palette.amber, type: 'dashed' },
        itemStyle: { color: C.palette.amber },
        emphasis: { focus: 'series' },
        data: temps,
      });
    }

    option.series = series;
    apply(chart, option);
  }

  // --- 静置掉电：每日掉电速度 + 温度 -------------------------------------
  function renderVampireDrain(el, daily) {
    var chart = C.initChart(el);
    if (!chart) return;
    var list = Array.isArray(daily) ? daily : [];
    if (!list.length) {
      apply(chart, emptyOption('暂无静置数据 · 数据积累中'));
      return;
    }

    var cats = [];
    var rates = [];
    var temps = [];
    var hasData = false;
    var hasTemp = false;

    list.forEach(function (d) {
      var day = d && d.day ? String(d.day) : '';
      cats.push(day.length >= 10 ? day.slice(5) : day);
      var rate = numOrNull(d ? d.pctPerDay : null);
      var segs = numOrNull(d ? d.segments : null) || 0;
      var temp = numOrNull(d ? d.temp : null);
      if ((rate !== null && rate > 0) || segs > 0) hasData = true;
      if (temp !== null) hasTemp = true;
      rates.push(rate === null ? 0 : Math.round(rate * 100) / 100);
      temps.push(temp);
    });

    if (!hasData) {
      apply(chart, emptyOption('暂无静置数据 · 数据积累中'));
      return;
    }

    var option = frame();
    option.grid.top = 54;
    option.xAxis = catAxis(cats, true);
    option.yAxis = [
      valAxis({
        name: '%/天',
        nameTextStyle: { color: '#8b95a5', fontSize: 10 },
        min: 0,
      }),
      valAxis({
        name: '温度 °C',
        nameTextStyle: { color: '#8b95a5', fontSize: 10 },
        scale: true,
        splitLine: { show: false },
      }),
    ];

    var series = [
      {
        name: '日均掉电 (%/天)',
        type: 'bar',
        yAxisIndex: 0,
        barMaxWidth: 18,
        itemStyle: { color: alpha(C.palette.electric, 0.72), borderRadius: [4, 4, 0, 0] },
        emphasis: { itemStyle: { color: C.palette.electric } },
        data: rates,
      },
    ];

    if (hasTemp) {
      series.push({
        name: '车外温度 (°C)',
        type: 'line',
        yAxisIndex: 1,
        smooth: true,
        showSymbol: false,
        symbol: 'circle',
        symbolSize: 5,
        connectNulls: true,
        lineStyle: { width: 1.4, color: C.palette.amber, type: 'dashed' },
        itemStyle: { color: C.palette.amber },
        emphasis: { focus: 'series' },
        data: temps,
      });
    }

    option.series = series;
    apply(chart, option);
  }

  // --- 驾驶行为：速度区间分布 ---------------------------------------------
  function renderSpeedDist(el, buckets) {
    var chart = C.initChart(el);
    if (!chart) return;
    var list = Array.isArray(buckets) ? buckets : [];
    var cats = [];
    var counts = [];
    var total = 0;
    list.forEach(function (b) {
      if (!b) return;
      var label = b.label === null || b.label === undefined ? '' : String(b.label);
      cats.push(label);
      var count = numOrNull(b.count) || 0;
      counts.push(count);
      total += count;
    });
    if (!list.length || total <= 0) {
      apply(chart, emptyOption('暂无驾驶数据 · 数据积累中'));
      return;
    }

    var option = frame();
    option.grid.top = 54;
    option.xAxis = catAxis(cats, true);
    option.yAxis = valAxis({
      name: '采样点',
      nameTextStyle: { color: '#8b95a5', fontSize: 10 },
      min: 0,
    });
    option.series = [
      {
        name: '采样点',
        type: 'bar',
        barMaxWidth: 26,
        itemStyle: { color: alpha(C.palette.electric, 0.72), borderRadius: [4, 4, 0, 0] },
        emphasis: { itemStyle: { color: C.palette.electric } },
        data: counts,
      },
    ];
    apply(chart, option);
  }

  // --- 驾驶行为：每日急加速 / 急减速次数 ----------------------------------
  function renderDrivingDaily(el, daily) {
    var chart = C.initChart(el);
    if (!chart) return;
    var list = Array.isArray(daily) ? daily : [];
    if (!list.length) {
      apply(chart, emptyOption('暂无驾驶数据 · 数据积累中'));
      return;
    }

    var cats = [];
    var accel = [];
    var brake = [];
    var hasData = false;
    list.forEach(function (d) {
      var day = d && d.day ? String(d.day) : '';
      cats.push(day.length >= 10 ? day.slice(5) : day);
      var a = numOrNull(d ? d.accel : null) || 0;
      var b = numOrNull(d ? d.brake : null) || 0;
      var dist = numOrNull(d ? d.distance : null) || 0;
      if (a > 0 || b > 0 || dist > 0) hasData = true;
      accel.push(a);
      brake.push(b);
    });

    if (!hasData) {
      apply(chart, emptyOption('暂无驾驶数据 · 数据积累中'));
      return;
    }

    var option = frame();
    option.grid.top = 54;
    option.xAxis = catAxis(cats, true);
    option.yAxis = valAxis({
      name: '次数',
      nameTextStyle: { color: '#8b95a5', fontSize: 10 },
      minInterval: 1,
    });
    option.series = [
      {
        name: '急加速',
        type: 'bar',
        barMaxWidth: 14,
        itemStyle: { color: alpha(C.palette.amber, 0.78), borderRadius: [3, 3, 0, 0] },
        emphasis: { itemStyle: { color: C.palette.amber } },
        data: accel,
      },
      {
        name: '急减速',
        type: 'bar',
        barMaxWidth: 14,
        itemStyle: { color: alpha(C.palette.red, 0.78), borderRadius: [3, 3, 0, 0] },
        emphasis: { itemStyle: { color: C.palette.red } },
        data: brake,
      },
    ];
    apply(chart, option);
  }

  global.TeslaCharts = {
    renderSpeedDist: renderSpeedDist,
    renderDrivingDaily: renderDrivingDaily,
    renderVampireDrain: renderVampireDrain,
    renderBattery: renderBattery,
    renderDaily: renderDaily,
    renderStates: renderStates,
    renderChargeCurve: renderChargeCurve,
    renderChargeMix: renderChargeMix,
    renderChargeDaily: renderChargeDaily,
    renderBatteryHealth: renderBatteryHealth,
  };
})(window);
