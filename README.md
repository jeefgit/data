# Tesla 数据大盘

一个自建的特斯拉数据可视化看板：只读接入 TeslaMate 使用的 PostgreSQL，由 Python 只读 API 提供 JSON，浏览器端用原生 HTML/CSS/JS + ECharts + Leaflet 渲染。不依赖 Grafana，随 TeslaMate 采集的数据自动增长。

- 深色 Tesla 风格界面，桌面/移动端自适应
- 车辆状态、电量与续航、每日里程与能耗、状态时长、行程、充电、地图轨迹
- 深度分析：充电分析（快充/慢充、电价、效率）、电池健康（满电续航趋势）、静置掉电、驾驶行为（速度分布、急加减速、动能回收）
- 空数据优雅降级：新部署时提示"数据积累中"，并内置演示模式
- 前端零构建，静态资源本地化，不依赖 CDN
- 运行环境：Python 3.9+（标准库 `http.server` + `psycopg2`，无 Web 框架）

## 功能截图

![Tesla 数据大盘](docs/screenshot.png)

> 演示模式（`/?demo=1`）下的实际界面。真实数据刚接入时，KPI 与图表会先显示"数据积累中"，随 TeslaMate 采集自动填充。

```
+----------------------------------------------------------+
|  Tesla 数据大盘                                           |
|  [车辆/状态] [7天] [30天] [90天] [全部] [演示] [刷新]      |
|                                                          |
|  KPI 卡片: 电量 | 续航 | 总里程 | 期间行驶 | 期间充电 | 花费 |
|  图表: 电量趋势 | 状态时长 | 每日里程/能耗 | 位置与轨迹      |
|  表格: 行程明细 | 充电记录                                |
+----------------------------------------------------------+
```

## 当前进度

- 已完成：数据库只读接入、全部 API、演示数据、前端页面（图表 / 地图 / 行程与充电详情）、自检与冒烟工具、一键启动脚本。
- 后端已从 Node.js 完整迁移到 Python，接口字段与行为保持一致。
- 真实库当前只有少量 position、0 条行程与充电记录，页面会显示"数据积累中"；用 `/?demo=1` 可以预览完整效果。

## 架构说明

```
Tesla 车辆
   |
   v
TeslaMate（负责采集与写入）
   |
   v
PostgreSQL  <-- 只读查询（仅 SELECT，20 秒内存缓存）
   |
   v
Python 标准库 HTTP 服务（app.py + src/*，无 Web 框架）
   |
   v
浏览器静态页（public/，原生 JS + ECharts + Leaflet）
```

- `app.py` 同时提供 `/api/*` 接口和 `public/` 静态资源。
- 数据库连接、时区与类型序列化统一在 `src/db.py` / `src/jsonutil.py`；全部 SQL 在 `src/queries.py`。
- 服务端对 API 响应做 20 秒 TTL 内存缓存，避免前端频繁刷新压垮数据库。
- 时间在数据库中以 UTC 存储，服务端按 `APP_TZ`（默认 `Asia/Shanghai`）聚合，界面也按北京时间展示。

## 快速开始

### 环境要求

- Python **3.5**
- 可访问的 TeslaMate PostgreSQL 数据库，以及一个只读账号

### 安装与启动

```bash
# 1. 创建虚拟环境并安装依赖（仅 psycopg2 与 pytz）
python -m venv .venv
#    Windows:
.venv\Scripts\python -m pip install -r requirements.txt
#    Linux / macOS:
.venv/bin/python -m pip install -r requirements.txt

# 2. 准备配置
#    Windows:
copy .env.example .env
#    Linux / macOS / Git Bash:
cp .env.example .env
# 然后编辑 .env，填入数据库地址、端口、账号和密码

# 3. 启动
#    Windows:
.venv\Scripts\python app.py
#    Linux / macOS:
.venv/bin/python app.py
```

启动后：

- 服务地址：`http://localhost:3000`
- 健康检查：`http://localhost:3000/api/health`
- 演示模式：`http://localhost:3000/?demo=1`
  - 也可以直接访问演示接口，例如 `http://localhost:3000/api/summary?days=30&demo=1`

Windows 下也可以双击 `start.bat`；Linux / macOS / Git Bash 下可执行 `bash start.sh`。两个脚本会自动创建 `.venv`、安装依赖（缺失时），然后启动服务，不会写入任何数据库密码。

Linux / macOS / Git Bash 下还支持后台运行和停止：

```bash
bash start.sh start    # 后台启动，PID 写入 .app.pid，日志写入 app.log
bash start.sh status   # 查看运行状态
bash start.sh restart  # 重启
bash start.sh stop     # 停止
bash start.sh          # 前台运行（默认）
```

### 自检与冒烟测试

```bash
# 数据库连通性、表行数、数据区间、车辆与设置
.venv/bin/python tools/health_check.py

# 本地服务接口冒烟测试（需先启动 app.py）
.venv/bin/python tools/api_smoke.py
# 输出完整响应：
.venv/bin/python tools/api_smoke.py --verbose

# 演示数据一致性检查（列表与详情数值必须对得上）
.venv/bin/python tools/demo_check.py
```

Windows 下把 `.venv/bin/python` 换成 `.venv\Scripts\python`。`health_check.py` 连接失败时会打印数据库地址与排查建议，并以退出码 1 结束；`api_smoke.py` 会在任一用例失败时以退出码 1 结束，便于接入 CI 或计划任务。

### 数据库备份与恢复

Python 脚本从项目根目录的 `.env` 读取数据库连接配置，支持备份及恢复：

```powershell
# 备份到用户目录下的 teslamate-backups
python tools\backup_database.py backup

# 需要更高权限的备份账号时可指定用户和输出目录
python tools\backup_database.py backup --user postgres --output-dir "E:\Backups\TeslaMate"
```

恢复时脚本会先创建一个**不能已存在**的新数据库，避免覆盖现有数据库；使用具备创建数据库和恢复权限的账号。若数据库已存在，请另选新名称。恢复失败时新数据库可能只恢复了一部分，删除该测试库后再重试。

```powershell
python tools\backup_database.py restore "C:\Users\you\teslamate-backups\teslamate_20261216_150000_000000.dump" --database teslamate_restore --user postgres
```

运行前需安装 PostgreSQL 客户端工具（`pg_dump`、`pg_restore`、`createdb`）并加入 `PATH`；备份会提示输入数据库密码，恢复时创建数据库和导入数据各提示一次。备份包含单个数据库的结构和数据，不包含整个 PostgreSQL 实例的全局角色；恢复到其他实例前，需先准备好数据库对象原先所属的角色。备份文件请妥善保管，并复制到其他磁盘或安全的远端位置。

## 配置项

配置来自项目根目录的 `.env`。系统环境变量优先于 `.env`，便于临时覆盖。仓库中只提交 `.env.example`，不要提交 `.env`。

| 变量 | 含义 | 默认值 / 示例 |
|---|---|---|
| `PG_HOST` | PostgreSQL 主机地址 | `127.0.0.1` |
| `PG_PORT` | PostgreSQL 端口 | `5432` |
| `PG_USER` | 数据库用户名（建议只读账号） | `teslamate` |
| `PG_PASSWORD` | 数据库密码 | 空，必须填写 |
| `PG_DB` | 数据库名 | `teslamate` |
| `PG_SSL` | 是否启用 SSL（`true` / `false`） | `false` |
| `APP_PORT` | 看板 HTTP 端口 | `3000` |
| `APP_HOST` | 监听地址；`0.0.0.0` 表示所有网卡 | `0.0.0.0` |
| `APP_TZ` | 展示与按天聚合使用的时区 | `Asia/Shanghai` |
| `CACHE_TTL` | API 内存缓存秒数，`0` 表示关闭 | `20` |

## API 一览

统一前缀 `/api`，只支持 `GET`，返回 JSON。公共参数：

| 参数 | 说明 |
|---|---|
| `car` | 车辆 id，缺省取第一辆 |
| `days` | 统计窗口天数，缺省 30；`0` 表示全部；`week` / `month` / `year` 分别对应 7 / 30 / 365 天 |
| `limit` / `offset` | 列表分页，默认 50 / 0，`limit` 上限 200 |
| `demo=1` | 使用演示数据，不查询数据库 |

| 路径 | 主要参数 | 用途 |
|---|---|---|
| `GET /api/health` | - | 服务与数据库健康状态、PostgreSQL 版本 |
| `GET /api/meta` | - | 车辆、设置、各表记录数、数据区间、时区 |
| `GET /api/summary` | `car`、`days` | 当前状态 + 累计/期间汇总（里程、能耗、充电、花费） |
| `GET /api/timeseries` | `car`、`days` | 电量/续航时间序列 + 按天里程、能耗、充电 |
| `GET /api/states` | `car`、`days` | 车辆状态时长（总计与按天） |
| `GET /api/drives` | `car`、`days`、`limit`、`offset` | 行程列表（含能耗、均速、地址） |
| `GET /api/drives/:id` | `id` | 单次行程详情 + 轨迹点 |
| `GET /api/charges` | `car`、`days`、`limit`、`offset` | 充电记录列表 |
| `GET /api/charges/:id` | `id` | 单次充电详情 + 充电曲线 |
| `GET /api/charging-analysis` | `car`、`days` | 充电深度分析（快充/慢充、电费、效率、地点与每日汇总） |
| `GET /api/battery-health` | `car`、`days` | 电池健康：按天满电续航估算（额定续航 ÷ 电量中位数） |
| `GET /api/vampire-drain` | `car`、`days` | 静置掉电：停车未充电时的电量下降速度、等效续航损失与每日汇总 |
| `GET /api/driving-behavior` | `car`、`days` | 驾驶行为：速度分布、急加速/急减速事件、动能回收与每日汇总 |
| `GET /api/live` | `car` | 最新位置、当前状态、近 24 小时轨迹 |

所有接口都支持追加 `demo=1` 使用演示数据。错误统一返回 `{ "error": "..." }`，HTTP 500；非 `GET` 请求返回 405。完整字段定义见 `docs/开发计划.md` 第 5 节「后端 API 契约」。

## 目录结构

```
tesla-dashboard/
├─ app.py                   # HTTP 服务：路由、静态资源、TTL 缓存
├─ requirements.txt         # 依赖（psycopg2 / pytz）
├─ .env.example             # 配置模板（复制为 .env 使用）
├─ .env                     # 本地配置（含密码，已被 .gitignore 忽略）
├─ start.bat                # Windows 一键启动
├─ start.sh                 # Linux / macOS / Git Bash 一键启动
├─ src/
│  ├─ config.py             # 读取 .env 与默认配置
│  ├─ db.py                 # psycopg 连接池、只读查询封装
│  ├─ queries.py            # 全部只读 SQL
│  ├─ api.py                # API 路由与演示模式装配
│  ├─ demo.py               # 演示数据生成器
│  ├─ jsonutil.py           # 时间 / Decimal / JSON 序列化
│  └─ util.py               # parseInt 等小工具
├─ public/
│  ├─ index.html            # 页面骨架
│  ├─ css/                  # 样式
│  ├─ js/
│  │  ├─ core.js            # 前端基础：请求、格式化、状态色
│  │  ├─ charts.js          # ECharts 配置
│  │  ├─ app.js             # 页面装配与交互
│  │  ├─ map.js             # Leaflet 地图
│  │  └─ details.js         # 行程 / 充电详情
│  └─ vendor/               # echarts.min.js / leaflet.js / leaflet.css
├─ tools/
│  ├─ health_check.py       # 数据库自检
│  ├─ api_smoke.py          # 接口冒烟测试
│  ├─ demo_check.py         # 演示数据一致性检查
│  └─ backup_database.py    # PostgreSQL 数据库备份与恢复
├─ docs/
│  └─ 开发计划.md           # 方案、表结构、API 契约、验收清单
└─ README.md
```

## 数据说明

### 时区

- TeslaMate 的 `timestamp without time zone` 列里存的是 **UTC**。
- `src/jsonutil.py` 在序列化时统一为 naive `datetime` 补上 `Z`，避免出现 8 小时偏移。
- 按天聚合使用 `at time zone 'UTC' at time zone %s`，默认 `Asia/Shanghai`；界面展示同样使用该时区。
- 因此同一个时间点在数据库里看是 UTC，在页面上看是北京时间，这是预期行为。

### 能耗算法

- `positions.power` 的单位是 **kW**，不是 kWh。
- 单次行程能耗按相邻位置点积分：`Σ power × Δt / 3600`，单位 kWh；只在 `drive_id` 相同且相邻点之间积分。
- 百公里能耗 = 能耗（kWh）/ 里程（km）× 100；里程为 0 时返回 `null`，不会出现 `NaN` 或除零。
- 不使用"里程 × 固定电耗"的估算方式，避免不同路况/温度下失真。

### 为什么现在图表是空的

当前数据库刚部署，只有 **2 条 position**、3 条 state，而 `drives`、`charging_processes`、`charges` 均为 0。因此：

- 行程列表、充电列表为空，每日里程与能耗为 0，这是正常现象。
- KPI 会显示 0 而不是 `NaN`。
- 想先看完整效果，使用演示模式 `?demo=1`，或直接请求带 `demo=1` 的接口。
- 车辆产生行程和充电记录后，图表会自动出现，不需要改配置。

可随时运行 `python tools/health_check.py` 查看当前数据量。

## 部署建议

1. **修改端口**：在 `.env` 中设置 `APP_PORT`，例如 `8080`；只在本机使用可设置 `APP_HOST=127.0.0.1`。
2. **局域网访问**：设置 `APP_HOST=0.0.0.0`，在系统防火墙放行对应端口，然后用 `http://<主机局域网IP>:<端口>` 访问。不要直接把 PostgreSQL 端口暴露给局域网或公网。
3. **反向代理与 HTTPS**：生产环境建议在前面放 Nginx 或 Caddy，由它们处理域名、TLS 和访问控制，Python 服务只监听 `127.0.0.1`。Nginx 最小示例：

   ```nginx
   server {
     listen 443 ssl;
     server_name tesla.example.com;

     ssl_certificate     /path/to/fullchain.pem;
     ssl_certificate_key /path/to/privkey.pem;

     location / {
       proxy_pass http://127.0.0.1:3000;
       proxy_set_header Host $host;
       proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
     }
   }
   ```

4. **安全提示**：
   - 把 PostgreSQL 直接暴露在公网风险很高。看板只读不代表数据库安全，请优先使用 **SSH 隧道**、**限制来源 IP** 或 **只读账号 + 最小权限**。
   - 只读账号应只有 `CONNECT` 和业务表的 `SELECT` 权限，不要授予写权限。
   - 如必须跨公网连接，开启 `PG_SSL=true`，并在数据库侧限制来源地址。
   - `.env` 含数据库密码，**不要提交到 git**。项目 `.gitignore` 已忽略 `.env`，提交前可用 `git status` 确认。
   - 看板本身没有登录鉴权，放到公网时请在反向代理层增加认证（如 Basic Auth）或仅允许内网访问。

## 常见问题排障

**1. 启动时报数据库连接失败**

- 检查 `.env` 中的 `PG_HOST`、`PG_PORT`、`PG_USER`、`PG_PASSWORD`、`PG_DB`。
- 确认数据库端口可从本机访问：防火墙、云安全组、`pg_hba.conf` 是否放行。
- 数据库要求 SSL 时设置 `PG_SSL=true`。
- 先运行 `python tools/health_check.py`，错误信息会带上连接地址，便于定位。

**2. 端口被占用（`WinError 10013` / `Address already in use`）**

- 查看占用进程：`netstat -ano | findstr :3000`（Windows）或 `lsof -i :3000`（Linux / macOS）。
- 结束占用进程，或在 `.env` 中把 `APP_PORT` 改成其他端口后重启。

**3. 页面图为空**

- 新部署只有极少量位置数据时属正常，见上文「为什么现在图表是空的」。
- 用 `python tools/health_check.py` 确认 `drives` / `charging_processes` / `charges` 是否有数据。
- 用演示模式确认是数据问题还是渲染问题。
- 检查浏览器控制台和 `app.py` 控制台是否有报错。

**4. 缺少时区数据**

- 运行 `pip install -r requirements.txt` 安装 `pytz`（包含 IANA 时区数据）。
- 自检脚本在无法识别 `APP_TZ` 时会退化为固定 +08:00，不影响主服务。

**5. 地图瓦片加载不出来**

- 底图默认使用 **Esri 深色**（WGS84，无需 API Key），并会自动降级：Esri 深色 → Esri 街道 → 高德地图 → Carto 深色；全部不可用时仍显示轨迹与定位点。
- 原来排在最后的 OpenStreetMap 瓦片在部分网络下会被拦截，已换成**高德地图**（国内直连、无需 Key）。高德使用 GCJ-02 坐标系，`map.js` 已内置 WGS84 → GCJ-02 纠偏，底图切换后会自动重绘轨迹与定位点，不会出现几百米偏移。
- 若某个图源被网络或代理拦截，可在 `public/js/map.js` 的 `TILE_PROVIDERS` 中调整顺序，或把可访问的图源放到第一位。
- 底图只影响街道/地名显示，轨迹、速度着色、起终点与定位点都由本地绘制，不依赖瓦片服务。

**6. `pip install` 很慢或失败**

- 检查网络，或切换到可用 pip 源后重试。
- 本项目仅依赖 `psycopg2` 与 `pytz`，安装体积很小。

## 开发与维护

### 新增一个图表接口

1. 在 `src/queries.py` 中新增查询函数，例如 `get_battery_health(car_id, days)`。要求：
   - 只读 SQL，只做 `SELECT`；
   - 必须带时间窗（`date >= now() - make_interval(days => %s)`）；
   - 大数据量按时间桶降采样，列表必须支持 `limit` / `offset`。
2. 在 `src/api.py` 的 `handle_api()` 中增加路由分支，例如 `if route == "battery-health": return queries.get_battery_health(car, days)`。
3. 若需要演示数据，在 `src/api.py` 的 demo 分支增加对应返回（演示数据生成逻辑可放在 `src/demo.py`）。
4. 在 `tools/api_smoke.py` 的 `CASES` 中增加真实接口和演示接口用例。
5. 前端在图表模块中请求 `/api/battery-health?days=30`，复用 `public/js/core.js` 的请求与格式化工具。
6. 运行 `python -m compileall app.py src tools`、`tools/health_check.py`、`tools/api_smoke.py` 验证。

### 开发约束

- 后端只使用 Python 标准库 + psycopg，不引入 Web 框架。
- 不修改 TeslaMate 表结构，不写入业务数据。
- 新增查询注意性能，避免全表扫描；接口响应走现有 20 秒缓存。
- 时间展示统一按 `APP_TZ`，不要在 SQL 里硬编码 `+8`。
- 前端静态资源放在 `public/`，第三方库放 `public/vendor/`，不要引入 CDN。
