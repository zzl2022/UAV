# 青岛市全市轮廓 GBA 模型（DEM + 分区高清底图 + 渐进渲染）

> 生成日期：2026-12-26　·　范围：青岛市行政边界 + 沿海向外 5 km（含海湾填洞）　·　本地已接入仿真平台。

## 1. 结果概览

| 项目 | 值 |
| --- | --- |
| 模型轮廓 | 青岛市 10 个区市行政边界（陆地）＋ 沿海向外 **5 km** 海域缓冲带；去除被轮廓包围的内部空洞（胶州湾等海域填满） |
| 轮廓组成 | 8 个面、1,403 个顶点、**0 个内部空洞**；陆域 11,233.25 km²，海域缓冲 2,330.22 km²（含填洞 22.05 km²），合计 13,563.45 km² |
| 建筑 | **476,172 栋**（全量原始 GBA LoD1 轮廓，未抽样、未转矩形） |
| 建筑高度 | 3.00–174.63 m（GBA 地面以上高度）；建筑基底高程 0.00–1,090.51 m（DEM 采样最大值） |
| 地形 DEM | Terrarium / SRTM 30 m，z12 480 张瓦片 → EPSG:4326 网格 5,025 × 6,144；`qingdao-dem.tif`（60 MB），最高 1,092.9 m |
| 地形网格 | 250 m 间距 DEM 网格（590 × 720 网格点，217,004 个有效单元）；全局 219,442 顶点 / 434,008 三角面；按 48 km 区块拆分，块间无裂缝 |
| 渲染区块 | **15 个**（14 个含建筑区块 + 1 个仅海域/地形区块 `tile-0-2-3`）；单区块最多 85,595 栋 |
| 底图 | 天地图 `img_w` **z13**，1,290 张瓦片 → 各区块独立高清底图（约 20.4 MB），约 15.4 m/像素（原 z12 约 30 m/像素的 2 倍清晰度） |
| 默认核心区 | **青岛奥林匹克帆船中心**（4 栋实际建筑：青岛国际会议中心、奥帆博物馆、奥帆中心大剧院、国际游艇俱乐部） |
| 核心所在区块 | `tile-0-2-2`（局部坐标约 `x=8,966 m, z=34,159 m`） |
| 坐标系 | 局部横轴墨卡托 `local_tmerc`，原点 `[120.290695, 36.36245]`，场景轴 `[东, 上, -北]`（米） |

### 分区建筑数量

| 区市 | 建筑数 | 最高 (m) | 区市 | 建筑数 | 最高 (m) |
| --- | ---: | ---: | --- | ---: | ---: |
| 市南区 | 8,855 | 174.63 | 城阳区 | 35,809 | 76.69 |
| 市北区 | 11,562 | 114.84 | 即墨区 | 84,064 | 127.30 |
| 黄岛区 | 61,127 | 99.89 | 胶州市 | 57,841 | 69.57 |
| 崂山区 | 20,644 | 127.90 | 平度市 | 113,687 | 70.73 |
| 李沧区 | 10,481 | 79.44 | 莱西市 | 71,383 | 45.61 |

另有 719 栋建筑质心位于行政边界外、但在 2 km 沿海缓冲带内。

## 2. 数据来源与许可

- **建筑轮廓与高度**：GlobalBuildingAtlas LoD1（TUM，CC BY-NC 4.0；署名 GlobalBuildingAtlas (TUM), 3D-GloBFP, © OpenStreetMap contributors）。
  - TUM GBA WFS 抓取 525 个 0.05° 单元；末段 WFS 限流（429 后不可达），青岛 120°E 以东 46 个缺失单元改从 HuggingFace 官方 `zhu-xlab/GBA.LoD1` / `GBA.ODbLPolygon` 的 `e120_n40_e125_n35` 5° 瓦片补齐（38 个单元有要素，另 8 个仅极小陆域，GBA 无要素）。
- **DEM**：Mapzen / AWS Terrarium 高程瓦片（SRTM/NED，NASA/USGS，30 m 级），z12 480 张；负值海面归零，并剔除 3 个孤立异常尖峰像素（原始尖峰 1,783 m → 修正后最高 1,092.9 m，崂山合理）。
- **轮廓边界**：DataV.GeoAtlas `370200_full` + 烟台 370600 / 潍坊 370700 / 日照 371100，用于扣除陆地方向缓冲，只保留向海 **5 km**；缓冲后去除全部内部环（`fill-holes`），保证胶州湾等海洋区域不会形成空洞。
- **影像底图**：天地图 WMTS `img_w` z13，按区块重采样为 EPSG:4326 正北底图；署名“© 天地图（国家地理信息公共服务平台）”，仅用于演示/研究。
- 许可：GBA CC BY-NC 4.0；天地图受服务条款约束；边界为公开行政区划数据。

## 3. 建筑处理统计

| 阶段 | 数量 |
| --- | ---: |
| 读取要素（WFS + HF 补全） | 698,433 |
| 重复键剔除 | 9,250 |
| 高度不合格（<3 m 或 >300 m） | 132,074 |
| 在轮廓外 | 55,800 |
| 面积 <20 m² | 24,938 |
| 与轮廓相交被裁边 | 319 |
| 近似重复（质心 ≤1.5 m、面积差 ≤5%、高度差 ≤10%） | 233 |
| **最终入模** | **476,172** |

来源：WFS 454,291 栋；HF 补全 21,881 栋（ours2 21,593、osm 288）。最终 `sourceCounts`：ours2 461,612、osm 14,560。

每栋建筑所有顶点 y 设为“建筑足迹范围内 DEM 最高值”（`ground`），`foundation` 为最低值，`foundationDepth = ground - foundation`，`height` 仍为 GBA 地面以上高度。

## 4. 文件说明

| 路径 | 说明 |
| --- | --- |
| `blocks/manifest.json` | 15 个渲染区块索引：地形/底图/建筑文件、局部与 WGS84 范围、高程范围、核心区块 |
| `blocks/<block-id>/terrain.json` | 区块 DEM 多边形网格（positions / uvs / indices、DEM 高程范围） |
| `blocks/<block-id>/imagery.jpg` / `.json` | 区块高清底图（天地图 z13，WGS84 正北）及元数据 |
| `tiles/tile-*.json` | 14 个建筑瓦片（GBA 原始轮廓，全部瓦片共用同一局部坐标系，已带 DEM 基底高程） |
| `tiles/manifest.json` | 建筑瓦片清单（兼容旧查看方式） |
| `qingdao-building-meta.json` | 共享元数据：原点、`ecefTransform`、`localBounds`、DEM、核心建筑、处理统计 |
| `qingdao-dem.tif` / `qingdao-dem.json` | DEM 栅格（EPSG:4326，5,025×6,144，float32 压缩）与元数据 |
| `qingdao-terrain.json` | 全局 250 m DEM 网格（219,442 顶点 / 434,008 三角面，供任务三/规划 Worker） |
| `qingdao-extent-local.json` / `qingdao-extent.geojson` / `qingdao-admin.geojson` | 模型轮廓（局部/ WGS84）与行政陆地轮廓 |
| `qingdao-boundary-meta.json` | 轮廓构建元数据（面积、中心、投影） |
| `qingdao-district-stats.json` | 分区建筑数量与高度统计 |
| `qingdao-tile-grid.json` / `qingdao-overview.json` / `qingdao-imagery.*` | 旧版 z12 整市底图/概览/瓦片线（保留归档；平台与查看器已改用区块数据） |

> 平台运行副本位于 `public/data/sites/qingdao/`（不含 60 MB `qingdao-dem.tif` 与旧版整市底图；烘焙后的区块地形和建筑高程已包含 DEM 信息）。

## 5. 仿真平台接入与渲染模式

主界面场景模型下拉新增 **“全市区域——青岛市”**（`src/main.js::BUILTIN_SITES.qingdao`，`src/tiled-site.js` 负责区块加载）。

- **按摄像头由近及远逐步渲染并保留已渲染区块**：动画循环每 140 ms 检查一次当前摄像头可见的未加载区块，按区块包围盒到摄像头距离升序，每次加载最近的一个；加载完成后不卸载、不隐藏。
- **初始核心区与镜头**：默认核心为青岛奥林匹克帆船中心 4 栋实际建筑；初始镜头仅覆盖该核心所在区块范围内的帆船中心周边（约 10 km 视域），只加载 `tile-0-2-2`，其他 14 个区块需镜头移出/缩放后按距离逐步进入渲染。
- **全息荧光方框**：青岛市区块组内含一个隐藏的全域包围盒标记，HUD 方框按整幅青岛市地图（含沿海 5 km 缓冲）取景，初始与全域视角下都能完整包住地图，不再只按当前已加载区块缩放。
- **清晰底图按区块加载**：每个区块自带天地图 z13 高清底图（约 15.4 m/px，原整市 z12 约 30 m/px）；随区块一起加载并保留。
- **DEM 接入**：区块地面为 DEM 网格；建筑基底按足迹内最高 DEM 高程放置；任务三/规划 Worker 的 `groundAt`/遮挡计算使用全局 DEM 网格。
- **仿真联动**：红方装备建模与攻防仿真推演以核心区周边（以核心为中心 2.6 km 半径分析子集 + 核心区块 DEM 地面）建立场景查询；任务三默认 2400×2400 m 核心范围可按 task3/worker 的范围参数加载对应区块建筑与全局 DEM。建筑禁部署选择使用核心区分析子集。

### 使用

```bash
cd UAV-github
npx vite --port 5173
# 浏览器打开 http://127.0.0.1:5173/ → 场景模型选择 “全市区域——青岛市”
# 独立本地查看器（读取 artifacts 模型）：http://127.0.0.1:5173/qingdao-viewer.html
```

平台按钮：`↗ 全域视角` 会把镜头拉到全市范围并触发由近及远渐进加载；`⌖ 青岛奥林匹克帆船中心` 聚焦核心建筑；图层勾选可分别开关建筑、地形与影像底图。

## 6. 生成脚本（`scripts/`）

```bash
# 1) 轮廓（陆地 + 沿海 5km，去除内部空洞）
.venv/Scripts/python.exe scripts/qingdao_boundary.py
# 2) GBA WFS 网格抓取（已抓 525/571 单元；WFS 当时限流）
.venv/Scripts/python.exe scripts/fetch_gba_polygon.py --boundary artifacts/qingdao/boundary/370200_full.json --cell 0.05 --out-dir artifacts/qingdao/gba/cells-0.05
# 3) HuggingFace 官方 5° 瓦片补 missing 单元
.venv/Scripts/python.exe scripts/merge_qingdao_hf_cells.py
# 4) 建筑瓦片化（WGS84 → 局部 tmerc，48 km，100k/块上限）
.venv/Scripts/python.exe scripts/build_qingdao_model.py --tile-meters 48000 --max-buildings-per-tile 100000
# 5) Terrarium DEM（z12 → GeoTIFF）
.venv/Scripts/python.exe scripts/fetch_qingdao_dem.py
# 6) DEM 地形网格 + 建筑基底高程 + 15 区块清单 + 核心元数据
.venv/Scripts/python.exe scripts/build_qingdao_blocks.py
# 7) 各区块天地图 z13 高清底图（需 TIANDITU_TK）
TIANDITU_TK=*** .venv/Scripts/python.exe scripts/fetch_qingdao_block_imagery.py --zoom 13 --max-size 4096
# 8) 同步运行副本
cp -a artifacts/qingdao/model/blocks artifacts/qingdao/model/tiles public/data/sites/qingdao/
cp artifacts/qingdao/model/qingdao-building-meta.json artifacts/qingdao/model/qingdao-terrain.json artifacts/qingdao/model/*.geojson public/data/sites/qingdao/
```

> 注意：`build_qingdao_blocks.py` 会重建 `blocks/` 目录（删除已有底图），重跑后需再执行步骤 7。

## 7. 限制与注意

- DEM 为 Terrarium/SRTM 30 m 重采样到 250 m 网格的展示/分析用高程，非测绘 DEM；海面与 2 km 海域缓冲按 0 m 处理。
- DEM 未做局部水准面/高程基准校正；个别地形/建筑基底高程为模型估计。
- 当前底图为天地图 z13（约 15.4 m/px）；如需街道级细节（z15）可对指定区块追加更高 zoom 底图。
- 沿海 5 km 缓冲与填洞使模型总面积由 12,254 km² 增至 13,563 km²；地形网格按 250 m 栅格近似海岸/缓冲边界（可见 250 m 阶梯）。
- GBA 高度为模型估计，非实测；GBA 为 CC BY-NC 4.0，天地图影像受服务条款约束，需保留署名。
- 平台任务三/规划对青岛市按范围加载区块建筑子集；分析范围默认核心区 2.4×2.4 km；超出核心区块的超大自定义范围会加载更多区块与建筑，耗时/内存随之上升。
- 文件尚未提交 Git，也未上传服务器；当前为本地版本。
