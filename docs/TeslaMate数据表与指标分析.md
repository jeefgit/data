# TeslaMate 数据表与指标分析

> 分析对象：当前项目只读接入的 TeslaMate PostgreSQL（`public` schema，共 16 张表）。
> 结论基于实际库结构（`information_schema.columns`）和当前数据量，不是泛泛的官方文档摘抄。

## 1. 先说结论

TeslaMate 的数据可以分成三层：

1. **原始遥测层**：`positions`，约 30 个字段，是所有精细指标（能耗、温度影响、胎压、驾驶行为）的唯一来源。
2. **聚合层**：`drives`、`charging_processes`、`charges`，TeslaMate 已经替你算好的行程/充电汇总与充电曲线。
3. **上下文层**：`cars`、`car_settings`、`settings`、`states`、`updates`、`geofences`、`addresses`，提供车辆档案、连接状态、软件版本和位置语义。

当前库里真正有数据的只有：

| 表 | 行数 | 说明 |
|---|---:|---|
| `positions` | 20,016 | 2026-12-15 02:36 ~ 2026-12-16 04:35（UTC），约 26 小时 |
| `drives` | 2 | 两次行程，共约 69 km |
| `states` | 11 | 只有 `online` / `offline` 两种 |
| `charging_processes` | 0 | 还没有充电记录 |
| `charges` | 0 | 还没有充电采样 |
| `cars` / `settings` / `car_settings` | 各 1 | 单车配置 |
| `updates` | 1 | 1 次软件版本记录 |
| `geofences` / `addresses` | 0 | 尚未配置常用地点、也未反查地址 |

所以**能做的指标远多于现在页面上显示的指标**，主要缺口在充电、地理围栏和地址语义，而不是数据表本身。

## 2. 表全景

### 2.1 核心业务表（11 张）

| 表 | 粒度 | 作用 |
|---|---|---|
| `cars` | 每车 1 行 | 车辆档案：车型、VIN、颜色、轮毂、额定能耗 |
| `car_settings` | 每车 1 行 | 采集行为：休眠、LFP 电池、免费超充、Streaming API |
| `settings` | 全局 1 行 | 单位、续航口径、语言、主题、胎压单位 |
| `positions` | 每条遥测 1 行 | 时间、坐标、速度、功率、电量、续航、温度、海拔、空调、胎压 |
| `drives` | 每次行程 1 行 | 里程、时长、最高/最低功率、最高速度、爬升/下降、起终点 |
| `charging_processes` | 每次充电 1 行 | 充电量、起止电量、时长、费用、位置 |
| `charges` | 充电中每个采样 1 行 | 充电功率/电压/电流/相数、电池加热、充电类型 |
| `states` | 每段连接状态 1 行 | `online` / `offline` / `asleep` 及起止时间 |
| `updates` | 每次 OTA 1 行 | 软件版本与安装起止时间 |
| `geofences` | 每个地点 1 行 | 家/公司/充电站，半径、电价、服务费、计费方式 |
| `addresses` | 每个地址 1 行 | 反向地理编码结果（城市、道路、门牌、国家等） |

### 2.2 辅助表（5 张，不产生业务指标）

| 表 | 作用 |
|---|---|
| `schema_migrations` | 数据库迁移版本 |
| `import_runs` | TeslaFi / 历史数据导入任务 |
| `import_file_checkpoints` | 导入文件断点 |
| `import_rejections` | 导入失败行 |
| `terrain_elevation_queue` | 地形海拔补全队列 |

## 3. 指标清单（按业务域）

下面每条都标了**来源字段**和**计算口径**，可以直接落到 SQL / API。

### 3.1 车辆档案（静态）

| 指标 | 来源 | 说明 |
|---|---|---|
| 车型 / 市场名 / 配置 | `cars.model` / `marketing_name` / `trim_badging` | 如 `Y` / `SR` |
| VIN、车名 | `cars.vin` / `name` | |
| 外观颜色、轮毂、尾翼 | `cars.exterior_color` / `wheel_type` / `spoiler_type` | 当前看板只用了颜色 |
| 额定能耗 | `cars.efficiency` | Wh/km 常数，可做"理论能耗"基准；当前库该车为 `NULL` |
| 电池类型 | `car_settings.lfp_battery` | 影响充电建议与满充策略 |
| 免费超充 | `car_settings.free_supercharging` | 费用分析时要排除 |
| 显示优先级 | `cars.display_priority` | 多车排序 |

### 3.2 实时状态与原始遥测（`positions`）

| 指标 | 字段 | 说明 |
|---|---|---|
| 采样时间 | `date` | UTC 存储 |
| 经纬度 | `latitude` / `longitude` | 轨迹、热力图 |
| 速度 | `speed` | km/h |
| 电池功率 | `power` | **kW**，负值代表动能回收 |
| 总里程 | `odometer` | km，可算每日/每月行驶里程 |
| 电池电量 | `battery_level` / `usable_battery_level` | 表显 SOC / 可用 SOC |
| 三种续航 | `rated_battery_range_km` / `ideal_battery_range_km` / `est_battery_range_km` | 额定 / 理想 / BMS 估算 |
| 车内外温度 | `outside_temp` / `inside_temp` | 温度对能耗影响分析 |
| 空调设定 | `driver_temp_setting` / `passenger_temp_setting` | |
| 空调/除霜/风扇 | `is_climate_on` / `is_front_defroster_on` / `is_rear_defroster_on` / `fan_status` | 当前看板未使用 |
| 电池加热 | `battery_heater` / `battery_heater_on` / `battery_heater_no_power` | 冬季能耗分析 |
| 海拔 | `elevation` | 爬坡能耗、行程海拔曲线 |
| 四轮胎压 | `tpms_pressure_fl/fr/rl/rr` | 单位由 `settings.unit_of_pressure` 决定（当前 bar） |
| 关联行程 | `drive_id` | 把原始点归入某次行程 |

### 3.3 电池与续航

| 指标 | 计算方式 | 备注 |
|---|---|---|
| 当前 SOC | 最新 `positions.battery_level` | |
| 可用 SOC | 最新 `positions.usable_battery_level` | 更接近真实可用容量 |
| 当前续航 | `rated/ideal/est_battery_range_km` | |
| 满电续航估算 | `rated_battery_range_km / (battery_level/100)` | 当前看板已实现，作为衰减趋势的代理指标 |
| 期间 SOC 最低/最高/平均 | `min/max/avg(battery_level)` | 当前看板已实现 |
| 电池衰减趋势 | 长期跟踪"高 SOC 时满电续航估算"或"单位 SOC 对应续航" | 需剔除温度、SOC 区间影响，样本越多越准 |
| 充放电吞吐量 | `Σ charging_processes.charge_energy_added` + 行程能耗 | 可估算等效循环次数 |
| 电量消耗速率 | 静置时 `Δbattery_level` / 天数 | 即"幽灵掉电"/vampire drain |
| 续航口径差异 | `rated - est`、`rated - ideal` | 判断 BMS 估算偏差 |

### 3.4 行程与驾驶（`drives` + `positions`）

| 指标 | 来源 / 公式 |
|---|---|
| 行程次数 | `count(drives)` |
| 总里程 / 期间里程 | `sum(drives.distance)`，单位 km |
| 行程时长 | `drives.duration_min` |
| 平均速度 | `distance / (duration_min/60)` |
| 最高速度 | `drives.speed_max`（km/h） |
| 最高/最低功率 | `drives.power_max` / `power_min`（kW，与 `positions.power` 同单位） |
| 爬升 / 下降 | `drives.ascent` / `descent`（米） |
| 车内外平均温度 | `drives.outside_temp_avg` / `inside_temp_avg` |
| 起终点里程 | `drives.start_km` / `end_km`（odometer，km） |
| 起终点续航 | `start_rated_range_km` / `end_rated_range_km` 等 |
| 行程能耗 | `Σ power × Δt / 3600`，按 `drive_id` 分区、相邻点积分，单位 kWh |
| 百公里能耗 | 行程能耗 / `distance × 100`（kWh/100km） |
| 单程费用 | 能耗 × 电价（或按 `geofences.cost_per_unit`） |
| 驾驶行为 | 由 `positions.speed` 差分算急加速/急减速次数、速度分布 |
| 动能回收量 | `Σ max(-power, 0) × Δt / 3600`，负功率积分 |
| 行程轨迹 | 按 `drive_id` 取 `positions` 的坐标/速度/功率/海拔/温度 |

> 注意：`drives` 表本身**没有**能耗字段，必须回 `positions` 积分；当前看板正是这么做的。

### 3.5 充电（`charging_processes` + `charges`）

| 指标 | 来源 / 公式 |
|---|---|
| 充电次数 | `count(charging_processes)` |
| 充电总电量 | `sum(charge_energy_added)`（进电池的电量） |
| 电网侧用电 | `sum(charge_energy_used)`（含损耗） |
| 充电效率 | `charge_energy_added / charge_energy_used` |
| 充电费用 | `sum(cost)` |
| 单位电价 | `cost / charge_energy_added` |
| 充电时长 | `duration_min` |
| 起止 SOC | `start_battery_level` / `end_battery_level` |
| SOC 增量 | `end - start` |
| 最大充电功率 | `max(charges.charger_power)` |
| 最大电压 | `max(charges.charger_voltage)` |
| 最大电流 / 相数 | `charges.charger_actual_current` / `charger_phases` |
| 快充 / 慢充 | `charges.fast_charger_present`、`fast_charger_type`、`fast_charger_brand` |
| 充电曲线 | `charges` 按时间序列：功率、SOC、电压、电流、温度 |
| 充电位置 | `charging_processes.geofence_id` / `address_id` |
| 充电时环境温度 | `outside_temp_avg` / `charges.outside_temp` |
| 电池加热耗时 | `charges.battery_heater` 相关字段 |
| 充电时段分布 | 按 `start_date` 的小时/星期聚合 |
| 家充 vs 外面充 | 按 geofence 或 `fast_charger_present` 区分 |

### 3.6 连接状态（`states`）

| 指标 | 来源 |
|---|---|
| 各状态总时长 | `Σ (coalesce(end_date, now()) - start_date)` group by `state` |
| 每日状态时长 | 按 `APP_TZ` 转日期后 group by |
| 在线率 | `online` 时长 / 总时长 |
| 休眠占比 | `asleep` 时长 / 总时长 |
| 离线次数 / 平均离线时长 | 按 `offline` 段统计 |

> 重要：当前 TeslaMate 的 `states` 枚举只有 `online` / `offline` / `asleep` 三种。**行驶与充电时长不在 `states` 里**，要分别从 `drives` 和 `charging_processes` 统计。页面上的"状态时长"实际是连接状态，不应解读为"驾驶/充电状态"。

### 3.7 位置与地理（`geofences` + `addresses`）

| 指标 | 来源 |
|---|---|
| 常用地点清单 | `geofences`（家、公司、充电站） |
| 地点访问次数 / 停留时长 | `drives.start_geofence_id` / `end_geofence_id` + 时间 |
| 充电地点排行 | `charging_processes.geofence_id` |
| 地点电价 / 服务费 / 计费方式 | `geofences.cost_per_unit` / `session_fee` / `billing_type`（`per_kwh` / `per_minute`） |
| 地址语义 | `addresses`：`display_name`、城市、道路、门牌、国家 |
| 轨迹热力图 | `positions` 经纬度聚合 |
| 最远/最常去 | `drives` 起终点 + 距离 |

### 3.8 软件与 OTA（`updates`）

| 指标 | 来源 |
|---|---|
| 软件版本时间线 | `updates.version` + `start_date` |
| 更新次数 | `count(updates)` |
| 安装耗时 | `end_date - start_date` |
| 版本间能耗/续航对比 | `updates` 时间点与 `positions`/`drives` 关联 |

### 3.9 数据质量（自检类指标）

| 指标 | 计算 |
|---|---|
| 采样间隔中位数 / 最大间隔 | `date - lag(date)` |
| 数据缺口 | 间隔 > 阈值的区段 |
| 每日采样点数 | 按天 `count(positions)` |
| 字段缺失率 | 各关键字段 `count(*) filter (where x is null)` |
| 重复坐标占比 | 连续相同经纬度的比例 |
| 地址/围栏覆盖率 | 有 `address_id` / `geofence_id` 的行程、充电占比 |

## 4. 当前看板已用 vs 未用

已用（`src/queries.py`）：

- 车辆档案、最新位置、最新连接状态、最新软件版本
- 总/期间里程、行程数、时长、最高速度
- 行程能耗积分、百公里能耗、平均速度
- 充电次数/电量/费用、充电功率与电压峰值、快充标记
- 电池 SOC、三种续航、满电续航估算、期间 SOC 统计
- 每日里程/能耗/充电、状态时长、轨迹、地址兜底反查

尚未使用、但表里已有数据可算的：

- `positions`：四轮胎压、海拔趋势、空调/除霜/风扇、电池加热、车内温度、功率分布、动能回收
- `drives`：`power_min`、`start_km/end_km`、起终点 geofence、爬升/下降（已有字段但未在页面呈现）
- `charging_processes`：`charge_energy_used`（当前列表未展示）、`start/end_rated_range_km`
- `charges`：`fast_charger_brand/type`、`conn_charge_cable`、`charger_phases`、`charger_pilot_current`、`battery_heater*`
- `geofences`：电价、服务费、计费方式、地点访问统计
- `addresses`：城市/道路/国家等结构化字段（只用了 `display_name`）
- `cars.efficiency`、`settings.unit_of_pressure`、`updates.end_date`
- `states`：在线率、离线次数、每日连接状态

## 5. 建议优先新增的指标

> 已落地：充电分析、电池健康（满电续航趋势）、静置掉电、驾驶行为（速度分布 / 急加减速 / 动能回收），对应 API 见 README「API 一览」。

按"数据现成、价值高、实现成本低"排序：

1. **充电分析页**：充电曲线、家充/快充占比、单位电价、充电效率、每月充电费用。等有充电记录即可，字段齐全。
2. **电池健康趋势**：满电续航估算随时间变化 + 温度分层，判断衰减。
3. **幽灵掉电（vampire drain）**：静置时段 `battery_level` 下降 / 天数，按温度分组。
4. **胎压趋势与异常提醒**：四轮 `tpms_pressure_*` 时间序列。
5. **温度-能耗关系**：`outside_temp` 分桶 vs `kWh/100km`，解释冬季能耗上升。
6. **驾驶行为**：速度分布、急加速/急减速、动能回收占比。
7. **地点洞察**：最常去地点、停留时长、充电地点排行（需先配置 geofence）。
8. **软件版本对比**：升级前后能耗/续航变化。
9. **数据质量面板**：采样间隔、缺口、字段缺失率，便于判断指标是否可信。

## 6. 口径与坑

- **时间**：所有 `timestamp without time zone` 存的是 UTC；按天聚合必须 `at time zone 'UTC' at time zone 'Asia/Shanghai'`，不要硬编码 `+8`。
- **功率单位**：`positions.power`、`drives.power_max`、`drives.power_min` 都是 **kW**，负值 = 动能回收；`charges.charger_power` 也是 kW（整数）。
- **能耗不是表字段**：`drives` 没有 kWh，必须用 `positions` 相邻点积分；当前实现是左端矩形积分，采样越稀误差越大。
- **充电两个电量**：`charge_energy_added` 是进电池的电，`charge_energy_used` 是电网侧用电，做效率/电费时要区分。
- **`states` 不含驾驶/充电**：只有 online/offline/asleep，别把它当车辆运行状态。
- **`cars.efficiency` 可能为空**：当前这辆车就是 `NULL`，用它算理论能耗前要兜底。
- **地址/围栏为空**：`addresses`、`geofences` 为 0 时，位置只能靠经纬度或外部反查兜底；充电费用若没配 `cost_per_unit`，`cost` 也可能为空。
- **多车**：所有查询都要带 `car_id`，`resolve_car_id` 缺省取第一辆，指标不要跨车混合。
- **数据量**：`positions` 增长最快，任何轨迹/序列查询都要带时间窗和降采样；当前 2 万行无压力，长期要按时间桶聚合。

## 7. 一句话总结

TeslaMate 的指标能力几乎全部集中在 `positions`（原始遥测）+ `drives`（行程汇总）+ `charging_processes/charges`（充电汇总/曲线）这三组表上；`states` 只负责连接状态，`geofences/addresses` 负责位置语义，`updates` 负责软件版本。当前看板已经覆盖了"里程、能耗、充电、电池、轨迹"的主干，下一步最值得补的是**充电深度分析、电池衰减、幽灵掉电、胎压和温度影响**——这些字段现在就有，不需要改 TeslaMate 表结构。
