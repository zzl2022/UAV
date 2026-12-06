# 部署方案 PDF 导出模板说明

> **完整版 v3（`integrated-v3.0`）**：自本版起，完整版改为“封面 → 目录 → 按勾选方案分章”的施工型报告，正文沿用精简版字体、字号与表格样式。旧修订版（`integrated-v2.0`）保留给未版本化/历史请求；精简版（`brief-v2.0`）结构不变。v3 的入口、数据口径与校验见本文第 0 节。

本文说明「优化部署」模块两个导出按钮的 PDF 模板：它对应哪两份基准文档、模板如何复刻基准排版与叙述结构、数据从哪里来、如何验证一致性，以及后续如何维护。

- 适用代码：`backend/plan_export/`（模板与渲染）、`src/task3/plan-export-payload.js`（前端请求体）、`src/task3/ui.js`（按钮入口）、`backend/server.py`（导出端点）
- 适用文档：
  - 《无锡市市民中心仿真部署方案（修订版）》——「导出已生成方案 PDF」按钮的基准
  - 《无锡市市民中心仿真部署方案（精简版）》——「导出精简版方案 PDF」按钮的基准
- 基准原件与生成脚本：`artifacts/wuxi-plan/交付文件/`（`两页版-构建/build_2p.py`、`两页版-构建/build_report_v2.py`）

---

## 0. 完整版 v3（`integrated-v3.0`）

### 0.1 入口与版本

- 前端按钮：`src/task3/ui.js` 的 `exportReport(false)`。
- 请求：`kind=full`、`templateVersion=integrated-v3.0`、`selectedPlanIds` 1–N 个勾选方案。
- 后端：`platform_payload.payload_from_platform` → `full_v3_context.build_full_v3_payload` → `full_v3.export_formal`。
- 用户可见名称为“详细版”；PDF 入口只在“方案对比”，文件名与精简版同口径：`{场景标题}（详细版）（方案名…）.pdf`。
- 旧完整版 `integrated-v2.0` 仍保留给未版本化/历史请求；精简版 `brief-v2.0` 三页结构不变。

### 0.2 结构

```text
封面（无页码）
目录（章 / 节 / 装备类型三级，页码取最终 PDF 正文页码）
第X章　{方案短名}方案
  X.1 方案总览
    X.1.1 部署方案概述  ← 复用 brief_content.overview_text 的第一段
    X.1.2 场景俯视图    ← 每方案一张，逐台标注设备编号
    X.1.3 装备清单      ← 复用 brief_content.attachment_data
  X.2 装备布设
    X.2.1 雷达设备
    X.2.2 无线电侦测设备
    …
  X.3 警车部署与排程（本方案配置警车时）
```

- 装备类型按平台六类定义排序：雷达 → 光电 → 无线电 → 声学 → 5G-A → 静电；只列实际配置类型，小节连续编号。
- 逐台段落：设备编号与型号、布设位置、安装方式与高度、场景局部坐标与 WGS84 经纬度、传感器高程、工作参数、已保存布设说明。
- 具体坐标同时给出局部 X/Y（m）与 WGS84 经纬度；局部坐标原点、坐标系与投影在 1.2 开头统一注明。源记录缺失时不推算、不填 0。
- 车辆清单读取 `review.dailyByPlan[planId]`；无匹配排程时保留车载设备清单并写明“尚未生成车辆排程”。

### 0.3 数据一致性

- 每章的设备、覆盖、EMC、盲区、威胁与调度均按同一 `planId` 读取；多方案之间不共享设备或评估结果。
- `review.dailyByPlan` 的 `identity.runId/planId/conditionId/siteId` 必须与当前运行、方案和工况一致。
- 封面“收录方案、方案数量、生成日期”动态生成；“报告编号/版本号”仅在 `run.runId`、`report.version` 存在时显示。

### 0.4 验证

```bash
.venv/Scripts/python.exe -m pytest backend/test_full_report_v3.py -q
```

样例 PDF：`artifacts/full-v3-para/`（段落版单方案、多方案与含警车排程样张）与 `artifacts/task3/plan-pdf-v2/regen/`（浏览器请求生成的多方案完整版）。

---

## 一、基准文档解析结论

两份基准都出自同一套仿真数据（无锡市市民中心，30 台设备、4 个工况、3 档威胁、472 栋禁部署建筑），排版参数完全一致，差别在篇幅与章节。

### 1.1 共同排版参数（模板已逐项复刻）

| 项目 | 基准取值 | 模板实现位置 |
| --- | --- | --- |
| 纸张 | A4 21 × 29.7 cm | `builder.py::_page_setup` |
| 页边距 | 上 2.0 / 下 1.8 / 左右 1.9 cm | `builder.py` 常量 `MARGIN_*` |
| 正文 | 宋体 10.5 pt，行距 1.32，段前 0 / 段后 5 pt，首行缩进 21 pt（2 字符） | `BriefDoc.para` / `FullDoc.p` |
| 一级标题 | 黑体 15 pt 加粗，段前 11 / 段后 6 pt，不缩进 | `FullDoc.h(1)` |
| 二级标题 | 黑体 12 pt 加粗 | `FullDoc.h(2)` |
| 三级标题 | 黑体 11 pt 加粗 | `FullDoc.h(3)` |
| 文档标题 | 黑体 22 pt（修订版 Title 样式，标题分两行） | `FullDoc._cover` |
| 图题 / 表题 | 宋体 9 pt，居中，行距 1.0 | `BriefDoc.caption`、`FullDoc.fig` |
| 表格 | `Table Grid` 全网格线、固定列宽、单元格 9 pt（附件/台账 8 pt）、垂直居中、无缩进、行距 1.0；表头底纹：精简版 `EDF1F5`、修订版 `EAF0F4`；修订版表头跨页重复（`tblHeader`）、行不跨页（`cantSplit`）、表后自动空段 | `BriefDoc.table`、`FullDoc.table` |
| 页眉 | 修订版：「无锡市市民中心区域低空防御装备部署方案」宋体 8 pt，不缩进 | `FullDoc.__init__` |
| 页脚 | 居中「第 N 页」（`PAGE` 域） | `BriefDoc.footer_page_number`、`FullDoc.__init__` |
| 图片 | 通栏宽 15.2 cm；精简版图1 双栏左栏 10.2 cm、图2 宽 8.8 cm；图题紧贴图下方（`keep_with_next`） | `FullDoc.fig`、`BriefDoc.side_by_side` |

### 1.2 精简版结构（4 页：正文 2 页 + 附件清单 2 页）

| 顺序 | 内容 | 版式要点 |
| --- | --- | --- |
| — | 标题「无锡市市民中心区域低空防御装备部署方案」/ 副标题「仿真推演与效果分析」/ 日期「2026年11月」 | 18 / 11 / 9 pt 居中 |
| 一 部署方案概述 | 3 段 | 首行缩进 21 pt |
| 二 装备部署清单 | 1 段 + 表1（型号/类型/数量/部署方式/主要任务，列宽 4.1/2.9/1.5/3.2/5.5 cm）+ 表2（区域/固定/车载/合计，7.4/3.2/3.2/3.4 cm） | 表题在表上方 9 pt |
| 三 关键点位展示 | 1 段 + **图1 与表3 双栏并排**（左右列宽 10.4 / 6.8 cm；左：点位分布图 10.2 cm + 「图1  全部点位分布与关键点位标注」；右：8 行 × 4 列表格「表3  关键点位及作用（距核心，米）」）+ 1 段 S06 单站说明 + 图2（宽 8.8 cm）+ 图题 | 双栏为无框 1×2 表格 |
| 四 推演效果分析 | 表4（各工况覆盖情况，5.2/3.1/3.1/3.1/3.1 cm）+ 2 段 + 2 段动态推演 + 表5（场景/目标规模/进入方式/平均检出率/最差检出率/平均首次发现/容量溢出，1.9/2.1/3.2/2.7/2.7/2.7/1.9 cm，8.5 pt）+ 1 段收束 | |
| 分页 | `page_break` | |
| 附件 装备部署位置清单 | 1 段说明 + 30 行表（编号/型号/方式/区域/距核心/东/北/高程，1.2/4.2/1.5/1.6/2.2/2.3/2.3/1.9 cm，8.5 pt）+ 1 条注 | 页脚页码 |

模板实现：`backend/plan_export/brief.py::build_brief(ctx, figure_provider)`，共 388 行，章节顺序、列宽、字号与基准逐项对应。

### 1.3 修订版结构（正文 249 个 body 元素，打印 47–51 页）

| 章 | 内容 |
| --- | --- |
| 封面区 | 标题两行（Title 22 pt）+ 副标题「仿真推演  点位清单  约束校核」+ 日期 + 导语段（台数/圈内外/警车数/禁部署数/坐标口径） |
| 一 需求与参数 | 1.1 统计边界与城市环境（2 段 + 图1）；1.2 参数取值（表 3 列 9 行 + 图2）；1.3 装备指标与限制（1 段 + 表 2.8/7/7 cm 5 行） |
| 二 禁部署清单与约束校核 | 1 段 + 类别表（4/4/1.3/7.5 cm，G01/R01/L01/C01）+ 2 段 + 图3、图4 |
| 三 装备点位与分工 | 2 段 + 图5（定位平面图）+ 30 行点位表（1.8/5.0/3.4/4.4/2.2 cm）+ 30 个二级小节（每台 = 2 段：安装对象/源建筑/东-北-上/距核心/圈内外/职责；选点证据/补盲理由 + 四工况新增覆盖 + 工作参数） |
| 四 方案复核与优化 | 2 段 + 4.1 优化原理（方法逐条 + 原理段）+ 阶段表（4.1/1.5/2.3/2.5/6.4 cm）+ 取舍段 + 排名表（6/1.5/2.5/2/4.8 cm）+ 说明段 + 图6 |
| 五 警车移动雷达补盲 | 1 段 + 移动设备表（6/5/2.8/3 cm）+ 3 段 + 图7 |
| 六 覆盖与电磁兼容 | 1 段 + 最终工况表（4.2/3.1/3.2/3.2/3.1 cm）+ 2 公里关注圈表（5.2/2.8/2.7/2.7/3.4 cm）+ 结论段 + 冲突表（3/3.1/1.4/2/7.3 cm）+ 处置段 + 图8、图9 |
| 七 动态推演 | 1 段 + 威胁配置表（2.1/5.8/2.8/2.7/3.4 cm）+ 1 段 + 结果表（4/3/5/4.8 cm）+ 1 段 + 图10、图11、图12 |
| 八 工作成果 | 8 行表（2.4/7.0/7.4 cm）+ 1 段可靠性边界 |
| 九 常见问题 | 15 组「9.N 问题」二级标题 + 解答段 |
| 十 验收条件 | 2 个表（5/6.5/5.3 cm、3/7.8/6 cm）+ 交付声明段 |
| 附录A 禁部署建筑台账 | 1 段 + 472 行表（2.2/6.2/2.6/1.4/4.4 cm，8 pt） |
| 附录B 设备参数快照 | 1 段 + 每个型号一组（二级标题「型号 基准参数」+ 适用点位段 + 参数表 5.5/2.5/2/6.8 cm + 差异表 2.5/14.3 cm） |

模板实现：`backend/plan_export/full.py::build_full(ctx, figure_provider)`，共约 810 行，章节函数一一对应（`_cover`、`_section_requirement`、`_section_forbidden`、`_section_devices`、`_section_review`、`_section_mobile`、`_section_coverage`、`_section_threats`、`_section_achievements`、`_section_faq`、`_section_acceptance`、`_section_appendix_a`、`_section_appendix_b`）。

### 1.4 叙述规范（量化口径）

修订版与精简版的正文都用「可复核的量化表述」而非形容词堆砌，模板沿用：

- 百分比统一两位小数（精简版表格一位小数），由 payload 传入的「已乘 100 的数值」直接格式化，模板不再二次换算。
- 距离单位「米」保留一位小数；公里数在整数时写「2 公里」，非整数保留一位。
- 条件名称使用运行期实际名称（如「基线 · 发射」「雨雾及街道噪声」），不硬编码。
- 每台设备都写清「安装对象 / 源建筑 ID / 东-北-上坐标 / 距核心距离 / 圈内外」，并附选点证据与四工况覆盖增量，便于逐项复核。
- 静态叙述（章节导语、常见问题、工作成果等）内置为模板默认文本，payload 的 `narrative` 与 `full.faq` / `full.deliverables` 可按项目覆盖。

---

## 二、模板实现架构

```
浏览器「优化部署」面板
  ├─ 导出已生成方案 PDF  → kind=full  → 修订版结构
  └─ 导出精简版方案 PDF  → kind=brief → 精简版结构
        │ POST /api/export/plan  {kind, report, run, activePlanId, conditionId, sceneId, sceneName, review, buildingExclusions}
        ▼
backend/server.py（端点）→ backend/plan_export/platform_payload.py（平台数据 → 统一 payload）
        ▼
backend/plan_export/payload.py（规范化 + 校验，产出 ctx）
        ▼
backend/plan_export/brief.py | full.py（python-docx 建模，复刻基准排版）
        ▼
backend/plan_export/export.py（编排 + FigureProvider 出图）→ .docx
        ▼
backend/plan_export/convert.py（Word COM 优先，soffice 兜底）→ .pdf → 浏览器下载
```

模块职责：

| 文件 | 职责 |
| --- | --- |
| `payload.py` | 统一数据契约：设备编号、圈内外、方向、工况百分比、动态推演、电磁兼容、图件；缺字段抛中文 `PayloadError` |
| `platform_payload.py` | 平台运行期数据（report/run/plan）→ 统一 payload；与 `scripts/plan_payload_from_artifacts.py`（离线 artifacts → payload）保持同一套字段口径 |
| `builder.py` | 页面设置、字体字号、表格/双栏/图题/页码等 Word 排版基元 |
| `brief.py` / `full.py` | 两套文档结构（章节、表格、图位、静态叙述） |
| `scene.py` | 从 `public/data/sites/<scene>/` 读取建筑轮廓与核心建筑，供平面图渲染（请求体不必携带十几兆几何） |
| `figures.py` | 按数据生成四类图：关键点位分布图（1450×1500）、单站覆盖图（1100×1220）、全部点位定位图（2100×1900）、平台面板风格示意图（1680×1120） |
| `export.py` | 组装文档、按图名供图（payload 指定 → 数据生成 → 占位）、写 core properties、调用转换器 |
| `convert.py` | docx → PDF：Word COM（`ExportAsFixedFormat`）优先，LibreOffice 兜底，返回页数 |

### 2.1 图件规格（与基准逐图对应）

| 图名（模板内） | 尺寸 | 基准对应 | 生成要素 |
| --- | --- | --- | --- |
| `keySites` | 1450×1500 | 精简版图1 | 建筑底图、禁部署建筑红、2 公里圈、固定/车载点、关键点位白底标签 + 引线避让、图例、指北针、1 km 比例尺 |
| `coverage` | 1100×1220 | 精简版图2 | 60 m 高度层可视域、距离分段着色、2 公里圈、遮挡与高层标注、图例与说明 |
| `layout`（别名 `locator`） | 2100×1900 | 修订版图5 | 全部点位 + S 编号标签、禁部署建筑、核心与 2 公里圈 |
| `map-selection` / `parameters` / `forbidden-settings` / `forbidden-buildings` / `comparison` / `mobile` / `blindspots` / `emc` / `replay-*` | 1680×1120 | 修订版图1、2、3、4、6、7、8、9、10–12（平台截图位） | 统一深色科技面板风格：标题条、参数侧栏、指标卡、平面图或条形图、图例、说明行；数据来自运行期 |

图位选择规则：payload `figures` 里给了路径或 data URI 就用它（可放平台实时截图）；没给就按运行期数据生成；生成失败退化为灰底占位图并在 `problems` 里留痕，文档不会中断。

---

## 三、两个按钮的调用链

1. 用户在「优化部署」生成方案后点击按钮（`src/task3/ui.js` 的 `exportReport(brief)`）。
2. 前端先探测 `/api/export/plan/health`；可用则组装请求体（`src/task3/plan-export-payload.js::buildPlanExportPayload`）并 `POST /api/export/plan`。
3. 后端按 `kind` 走 `build_full` 或 `build_brief`，生成 docx 并转 PDF，直接返回二进制。
4. 浏览器以「场景名-部署方案-修订版/精简版.pdf」下载。
5. 后端不可用（或返回 5xx/网络错误）时降级为原 pdfmake 浏览器端导出，并在状态栏提示；参数类错误（400）不降级，直接展示中文错误。

导出的文件名与内容版本对应：**修订版 = 完整十节 + 附录**，**精简版 = 四节 + 附件清单**。

---

## 四、验证方法

### 4.1 基准一致性回归（已通过）

把交付基准的生成脚本（`build_2p.py`、`build_report_v2.py`）重新执行，产出 docx，再用模板生成同参数的 docx，逐元素比对 body：

- 比对内容：段落（样式名 + 文本）、表格（行数、列数、每个单元格的首段文本）。
- 精简版：34 / 34 元素一致；修订版：249 / 249 元素一致。
- 命令：

```bash
python scripts/plan_export_verify.py --kind brief --pdf
python scripts/plan_export_verify.py --kind full --pdf
```

输出 `[OK] 与基准 docx 逐段一致` 即通过；差异会写入 `_tmp/plan-export/diff-<kind>.txt`。

> 说明：PDF 分页随转换器浮动（同一 docx：Word 47 页、LibreOffice 51 页），因此**分页不是硬判据**，硬判据是 docx 结构与排版参数与基准一致、PDF 由同一 docx 转换而来。

### 4.2 生成态冒烟（已通过）

不注入基准叙述，只用运行期数据（图件按数据现画）：

```bash
python _tmp/smoke_generated.py full    # docx 4.3 s 生成，Word 转 PDF 47 页
python _tmp/smoke_generated.py brief   # docx 3.4 s 生成，Word 转 PDF 4 页
```

检查点：标题区版式、表 1.2/表 34 网格与列宽、图1/图2/图3/图5 图位与图题、页码、页眉，均与基准一致；`problems` 为空。

### 4.3 平台链路验证（已通过）

不用基准文件，而是拿平台真实 `report` 构造请求体，走 `payload_from_platform → export_plan_document → convert` 全链路：

| 导出 | 页数 | 耗时 | 说明 |
| --- | --- | --- | --- |
| 精简版 | 4 页 | 8.0 s | 与基准同为 4 页 |
| 修订版 | 43 页 | 16.2 s | 基准 47 页（Word 渲染同一 docx）；差异来自平台只解出 392 行禁部署台账、方案阶段不足 3 段 |

- 页面渲染抽检：精简版第 2 页「左图1 + 右表3 + 表3 题 + S06 单站段 + 图2 + 图2 题 + 页码」，修订版第 1 页标题区/页眉、第 43 页附录B 参数快照表，版式与基准一致。
- HTTP 层：`./.venv/Scripts/python.exe -m pytest backend/test_plan_export_api.py -q` → 9 passed。
- 平台完整 payload 体积：带几何 3.23 MB、不带几何 0.23 MB，均在 32 MB 上限内。
- 真实浏览器点击（起 5173 + 8765）请按下面步骤在正常桌面会话复验：

1. 启动平台（`启动平台.bat` 或 `python scripts/start_integrated.py`，前端 5173、后端 8765）。
2. 「优化部署」生成方案 → 点击两个导出按钮 → 应分别下载修订版/精简版 PDF。
3. 抽检：页数、章节标题、图数（修订版 12 张、精简版 2 张）、表格网格与列宽、页眉页码。

### 4.4 转换器环境变量与故障处置

| 变量 | 作用 |
| --- | --- |
| `PLAN_EXPORT_WORD_TIMEOUT_S` | Word 子进程转换超时，默认 240 s；超时抛出中文错误而不是无限挂起 |
| `PLAN_EXPORT_WORD_INPROCESS` | 置 `1` 时在当前进程内直接调用 Word COM（调试用；默认走子进程以便超时保护） |
| `PLAN_EXPORT_PYTHON` | 执行 Word 转换的 Python 解释器绝对路径（默认 `sys.executable`），需装 `pywin32` |
| `PLAN_EXPORT_GEN_CACHE` | pywin32 `gen_py` 缓存目录（默认 `<仓库>/.cache/pywin32`，仅当系统临时目录不可写时使用） |

Word 卡住的排查顺序：`taskkill /F /IM WINWORD.EXE` → 删除注册表 `HKCU\Software\Microsoft\Office\16.0\Word\Resiliency` → 重试。反复强杀 Word 会进入恢复状态，之后所有自动化都会挂起，必须先清理再用。

> 已知环境限制：在没有桌面交互的受限会话里，由 Python 进程派生的子进程可能无法完成 Word 自动化（会挂起）；此时用 `PLAN_EXPORT_WORD_INPROCESS=1` 并保证没有残留 `WINWORD.EXE`。正常桌面会话（`启动平台.bat`）不受影响。


---

## 五、维护与扩展

- **换城市/站点**：只要 `public/data/sites/<id>/` 下有站点几何与 meta（含 `coreBuilding`），请求体带 `sceneId` 即可；平面图自动使用该场景建筑。新增站点无需改模板。
- **调整文案**：静态段落在 `full.py` 的常量（`EQUIPMENT_ROWS`、`DEFAULT_METHODS`、`FAQ`、`DELIVERABLE_ROWS`、`ACCEPTANCE_ROWS`、`CHECK_ROWS`）或 `brief.py` 的 `_text` 兜底；项目个性化文案通过 payload 的 `narrative["full.s1p2"]` 等键覆盖。
- **调整表格列宽/字号**：只在 `brief.py` / `full.py` 的宽度常量里改，基线与模板的对应关系见第 1.2、1.3 节。
- **新增图**：在 `figures.py` 增加函数，在 `export.py::FigureProvider._spec/_generate` 注册图名，在章节函数里 `doc.fig(path, "图N 题注")`。
- **字体**：模板用宋体正文 + 黑体标题，使用系统字体；Linux 上需安装等效中文字体（`Noto Serif CJK`/`Noto Sans CJK`）后由 LibreOffice 转换。
- **转换器**：Windows 有 Word 时用 Word COM（版式最接近 DOCX 语义）；否则用 LibreOffice（`soffice --headless --convert-to pdf`）。

## 六、已知边界

- 仿真结论本身仍受数据与模型限制（采样 500 m 网格、30/60/100 m 三层高度、工程代理参数），模板只负责如实呈现，不改写结论。
- 修订版图1–4、6–12 在基准中是平台界面截图；模板在拿不到实时截图时用同尺寸、同风格的数据面板图代替，版位与比例一致，像素内容不同。
- 禁部署台账与设备参数快照按实际条数渲染，条数变化会改变页数（属预期）。
- 平台 `report.settings.buildingExclusions` 记录 472 个源建筑 ID，其中 392 个能在站点几何里找到轮廓；正文按 472 统计、附录A 只列 392 行，差额是连通扩展单元与未入模建筑，不是渲染丢行。
- 平台不提供基准三套方案（原始/固定/补盲）与逐条入选证据时，第 4.1、4.2 节的证明性文字与阶段表会自动降级为「本轮只有一个可比方案」等通用表述，保证不出现空表或越界。
