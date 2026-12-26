# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 项目概述

无人机目标侦测红蓝攻防仿真推演系统，基于上游 `zzl2022/UAV`（提交 `f684c3b9feac`）的本地整合版本。核心能力分三层：

1. **蓝方态势构建（三维城市场景）**：用郑州河南博物院片区真实建筑 Shapefile + DEM + 正射影像生成可浏览、可导出的 Three.js 城市模型（LoD1）。主界面下拉 7 项：郑州重建、核心区域——深圳国际交流中心、核心区域——郑州城铁交通学校、复杂城市——无锡市市民中心、机场区域——杭州萧山机场、铁路沿线——郑州站、全市区域——青岛市（后六者注册在 `src/main.js::BUILTIN_SITES`；郑州两张地图共用 `zhengzhou-gba` 数据，学校地图通过独立 meta 将校园范围内 39 栋实际建筑设为默认核心；青岛市为 15 个 48 km DEM/影像/建筑区块，按摄像头由近及远渐进加载并保留，默认核心为青岛奥林匹克帆船中心，数据位于 `public/data/sites/qingdao/`）。`public/data` 另保留北京故宫（`data/beijing/`）、大兴机场、北京—通州铁路、房山核设施、海南昌江核电厂的归档站点数据，但不在主界面下拉中。
2. **红方装备建模（子任务二）**：雷达 / 光电 / 无线电 / 声学 / 5G-A / 静电六类设备的能力特性建模。
3. **攻防仿真推演（子任务三）**：全域采样部署优化、多威胁验证、电磁兼容、盲区消除与无人机飞行推演。

关键认知：**光电/声学默认走 Python 后端的资料基础评估，也可切换为明确标注的 JS 假设环境仿真；雷达/无线电及任务三走浏览器内 JavaScript 仿真链路。** 两套链路并存，模式在界面与导出字段中区分。

## 架构

### 双引擎（前端 JS + 后端 Python）

- **前端**：`index.html` → `src/main.js`（入口，单文件启动器）。`main.js` 初始化 Three.js 场景并挂载：
  - `src/sensors/` — 设备建模面板与 JS 物理仿真。`engine.js`/`physics.js` 是雷达/无线电/光电/声学的“假设参数·环境仿真”计算核心；`scene.js` 提供建筑/地形遮挡查询（`createSceneQuery.trace`）；`volume*`、`heatmap*`、`coverage.js` 是体场与热力图；`equipment-*`（catalog/library/manager/demo/models）负责型号库、参数保存与设备仿真；`capability-*` 是 Python 资料基础评估的界面层，请求由 `src/student-capabilities/api.js` 组装。
  - `src/planning/` — “部署与飞行”：`optimizer.js` 做加权集合覆盖，`flight.js` 做航线抬升与连续线段检查，`worker.js` 在 Worker 内跑覆盖优化，`ui.js` 组合面板、遥测与语音报警。
  - `src/task3/` — “攻防仿真推演”：`pipeline.js` 是纯计算主流程，`worker.js` 在 Worker 中调度 pipeline、移动补盲、威胁仿真、电磁兼容与导出覆盖掩膜；`fleet-worker.js` 用 `highs` 求解警车排班；`ui.js` 组合推演输入、方案对比、盲区、通用布设规则与 EMC 面板。`main.js` 末尾动态 `import('./task3/ui.js')` 挂载，失败会禁用入口。
  - `src/student-capabilities/` — 红方装备建模统一入口的 API 客户端，通过 `/api/capabilities` 调 Python。
  - `src/scene-weather.js`、`src/scene-menu.js`、`src/intro.js`、`src/hud-menu.js`、`src/ac8-hud.js` — 气象表现、场景模型选择、开场、HUD 菜单。
  - `src/custom-sites.js` / `src/custom-site-core.js` — 自定义区域导入与核心建筑编辑（走 `/api/sites`）。
  - `src/project-chat.js` — “项目问答”对话（走 `/api/project-chat`）。
  - `src/workspace.js` — 基于 `<dialog>` 的浮动窗口管理（拖动/缩放/收起）。
  - 计算密集的优化/推演在 Web Worker 中执行：`planning/worker.js`、`task3/worker.js`；警车排班在 `task3/fleet-worker.js` 中用 `highs`（HiGHS）求解，主优化仍是加权集合覆盖启发式。
- **后端**：`backend/server.py` 是仅回环（127.0.0.1:8765）的标准库 HTTP 服务，按路径分组：
  - `/api/capabilities/*` → `backend/capabilities.py` 的 `CapabilityService`，加载 `equipment_models/` 下的两套 Python 模型包，提供 `dataset_only` 模式的资料基础评估。
  - `/api/sites/*`、`/data/custom-sites/*` → `backend/sites.py`，负责自定义区域上传、后台生成、核心建筑 `PATCH` 与删除；开发默认存 `public/data/custom-sites`，生产用 `UAV_CUSTOM_SITES_DIR`。
  - `/api/project-chat` → `backend/project_chat.py`，需要 `PROJECT_CHAT_API_KEY`。
  - `/api/export/plan` → `backend/plan_export/`，生成完整/精简 PDF。
  - `/api/auth/*` → `backend/auth.py`，由 `UAV_WEB_USER` / `UAV_WEB_PASSWORD` / `UAV_SESSION_SECRET` 开启登录门禁；未配置时本地开发不启用。

  Vite 开发态把 `/api/capabilities`、`/api/project-chat`、`/api/sites`、`/api/export` 和 `/data/custom-sites/` 代理到 8765（见 `vite.config.js`）。`npm run build` 设置了 `copyPublicDir: false`，由自定义插件 `uav-public-assets` 在 `writeBundle` 阶段复制 `public/`，并排除 `data/custom-sites` 与 `UAV_CUSTOM_SITES_DIR`——`dist/` 默认不含用户自定义区域。

### 装备模型包（`equipment_models/`）

- `optical/` → `optical_model` 包（NVT-951 光电），`acoustic/` → `acoustic_model` 包（CRY8500 声学）。
- 每个包结构一致：`config/`（设备/环境 YAML，运行时每次评估重新读取）、`src/`、`tests/`、`examples/`、`docs/`。
- 两包是 `requirements-integration.txt` 里的可编辑安装（`-e ./equipment_models/optical[test]`）。`source_manifest.json` 记录从原低空项目拷贝来的文件哈希，用于核对来源。

### 坐标系与数据流

- Three.js 用 `[东, 上, -北]`（米）；Python 模型用 `[东, 北, 上]`。转换集中在 `backend/capabilities.py::to_enu`。
- 数据管线：`scripts/prepare_data.py` 读取 `创意二文件/创意二数据集/区域数据/`（SHP 建筑轮廓、DEM、影像、白模），产出 `public/data/`（`city.json`、`terrain.json`、`buildings.geojson`、`report.json` 等）。
- `public/data/` 已随仓库提交（包含基础场景和全部站点模型，保证下载后可直接运行）；`dist/`、`artifacts/` 是可再生产物，不提交；`创意二文件/` 是比赛原始数据，不打包，只有重新生成数据时才需要它。

### 其他目录

- `radar/`、`rf/`：MATLAB 雷达 / 射频仿真（与 Web 平台分离，各自 `run_all.m` + `config/core/environment/sim`）。
- `scripts/`：数据准备（Python）、模型导出（Node）、浏览器冒烟测试、任务三文档生成脚本。
- `tests/`：Node 单测（`node --test`）；`tests/test_imagery.py`、`tests/test_footprints.py` 是数据管线 Python 测试。
- `deploy/`：Linux 生产部署（Nginx、systemd、安装脚本）；登录门禁、静态站点和自定义区域存储见 `docs/linux-deployment.md`。
- `docs/`、`output/documents/`：中文交付文档与报告（任务三算法、设备统一说明、参数与原理等），改动界面文案或导出字段时需与这些口径保持一致。
- `README.md` 面向使用者，篇幅较长且含历史说明；代码行为以 `src/`、`backend/` 和测试为准。注意 README 里“`public/data/` 不提交”的说法已过时：实际 `.gitignore` 没有忽略它，基础场景和站点模型是随仓库提交的运行数据。

## 常用命令

环境要求：Node.js ≥ 22.12（推荐 24）、Python 3.12、支持 WebGL 的浏览器。以下为 Windows（本机主环境）写法，Unix 把 `.venv\Scripts\python.exe` 换成 `.venv/bin/python`、`npm.cmd` 换成 `npm`。

### 首次安装

Windows 直接双击仓库根目录的 `启动平台.bat`。启动器会自动创建 `.venv`、安装 `requirements-integration.txt` 的 Python 依赖、执行 `npm ci`，然后启动 5173 页面与 8765 Python 服务；仓库已包含 `public/data`，无需运行 `prepare_data.py`。

手动安装（macOS / Linux）：

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-integration.txt
npm ci
.venv/bin/python scripts/start_integrated.py
```

### 运行

```powershell
# Windows 一体化启动（页面 5173，Python 服务 8765）
.\启动平台.bat

# 一体化启动（Python 8765 + Vite 5173，自动打开浏览器）
npm.cmd run dev
# 仅前端（光电/声学的资料基础评估不可用；需自行启动后端）
npm.cmd run dev:frontend
```

`npm.cmd run dev` 与 `dev:integrated` 等价，会先校验 `.venv` 和 Python ≥ 3.12；可传参换端口并禁用自动开浏览器：`npm.cmd run dev -- --no-browser --port 5174 --api-port 8766`。Ctrl+C 同时停止前后端。

`dev:frontend` 通过 `CAPABILITY_API_URL`（默认 `http://127.0.0.1:8765`）连接后端。

浏览器打开 `http://127.0.0.1:5173/`。页面和 Python 服务都要运行才能做光电/声学评估；静态部署 `dist/` 时需另配 `/api/capabilities` 反向代理到 Python 服务。

### 测试

```powershell
npm.cmd test                                      # 全部 JS 单测（node --test tests/*.test.js）
node --test tests/sensors.test.js                 # 跑单个 JS 测试
.\.venv\Scripts\python.exe -m pytest backend/ -q  # 后端 API（能力/站点/问答/PDF 导出）
.\.venv\Scripts\python.exe -m pytest equipment_models/optical/tests -q
.\.venv\Scripts\python.exe -m pytest equipment_models/acoustic/tests -q
.\.venv\Scripts\python.exe -m pytest tests/test_imagery.py -q
npm.cmd run build                                 # 产出可静态部署的 dist/
```

> 三组 Python 测试必须**分开运行**——两套模型包里有同名测试文件，一起跑会导入冲突。
> 仓库没有 ESLint/Prettier/TypeScript 检查脚本，`npm test` 也不递归发现子目录；新增 JS 测试必须放在 `tests/*.test.js`。
> `npm run test:imagery` 实际执行 `unittest discover`，且脚本内写的是 `.venv/bin/python`（Unix 路径）；Windows 用 `.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py"`。`tests/test_footprints.py` 同理。

CI（`.github/workflows/*.yml`）的完整校验顺序：`npm test` → 上述三组 pytest 分别运行 → `npm run test:imagery` → `npm run plan:build` → `npm run build` → `npm run export:model` → `npm run report:sensors`。提交前至少跑与改动相关的 JS 单测和对应 Python 组。

浏览器冒烟测试需先起服务并安装 Chromium/Edge（用 `CHROMIUM_PATH` 指定，`APP_URL` 指定已运行的服务器）：

```powershell
npm.cmd run test:equipment:browser                 # 红方装备建模统一入口
npm.cmd run test:browser                           # 城市模型渲染/导出
npm.cmd run test:planning:browser                  # 任务三部署
npm.cmd run test:workspace:browser                 # 浮动窗口
npm.cmd run test:sites:browser                     # 站点切换
npm.cmd run test:task3:review:browser              # 任务三评审/验收
npm.cmd run test:task3:plan-pdf:browser            # 任务三方案 PDF
```

其余启动、装备库、检测、交互、移动端修复等冒烟入口都以 `test:*:browser` 命名，完整清单见 `package.json`。

### 数据与报告

```powershell
npm.cmd run plan:build        # 用真实 GIS 重算，输出 artifacts/deployment-report.json
npm.cmd run export:model      # 输出 artifacts/zhengzhou-city-enu.glb
npm.cmd run report:sensors    # 输出 artifacts/sensor-model-report.json
npm.cmd run prepare:sites:win # 重建大兴/房山/铁路站点数据（也可单独 prepare:daxing:win 等）
```

`prepare:data` / `prepare:sites` 的脚本里写的是 `.venv/bin/python`（Unix 路径）；Windows 用 `prepare:*:win` 或直接调用 `.\.venv\Scripts\python.exe scripts\...`。

## 关键约束与约定

- **资料基础评估（dataset_only）不注入任何外界环境/天气/噪声**，也不虚构设备能力；无标定数据时输出 `not_evaluated`/`missing`，而不是编造数值。修改设备能力时保持这一“证据优先、不伪造”的边界。
- 修改 `equipment_models/*/config/*.yaml` 后，前端点“刷新设备资料”即可生效（每次评估重新读 YAML，并用配置哈希核对版本）。
- 光电/声学评估失败时前端会清空结果并禁止保存/导出，**不回退**到 JS 假设结果。
- 建筑遮挡只表示直达路径受影响，不能据此把声学/光电能力判为零。
- 自定义区域导入上限：单文件 64 MB、总计 200 MB、200 个文件；必须提供 SHP + 同名 DBF/PRJ 和带坐标系的 DEM GeoTIFF，影像与白模可选。生成结果存服务器，删除后不可恢复。
- 5G-A 与静电两类当前只做参数管理与资料展示，不参与雷达/无线电/任务三的覆盖优化计算；不要把这两类当作可部署设备接入推演。
- 资料基础评估结果不会进入任务三/部署优化的评分，两套链路保持隔离；主界面三维探测场只支持雷达/无线电，装备仿真面板另按设备类型生成体场。
- 型号参数保存在浏览器 localStorage；装备库首次会自动加入各类型默认型号，之后点击“加入装备库”的型号进入任务三装备清单，清单上限 50 条引用。
- 环境、目标、装备库或场景变化后，任务三旧方案与回放会失效，必须重新生成；不要拿旧回放数据下新结论。
- 任务三 50 m 精细网格有组合上限：当采样点数 × 候选点数超过 200 万时，`pipeline.js` 直接报错，需要缩小范围或增大间距。
- 本地 `npm run dev` 默认无登录门禁；生产由 Nginx `auth_request` + `/etc/uav/uav-web.env` 控制，未登录访问 `/api/capabilities` 等接口会返回 401。
- 界面文案、报告、文档均为中文；新增界面与导出字段需与既有中文口径一致。
