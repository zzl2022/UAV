"""公共叙述、表格和指标展示。百分数只转换显示单位。"""
from collections import Counter

MISSING = "缺失"
TYPES = {"radar": "雷达", "radio": "无线电", "optical": "光电", "acoustic": "声学"}


def value(v):
    if v is None or v == "":
        return MISSING
    if isinstance(v, float):
        return f"{v:.2f}".rstrip("0").rstrip(".")
    if isinstance(v, list):
        return "、".join(map(str, v)) if v else "无"
    return str(v)


def percent(v):
    return MISSING if v is None else f"{v:.2%}"


def summary(ctx):
    p, m = ctx["activePlan"], ctx["activePlan"]["metric"]
    repair, emc = ctx["mobileRepair"], ctx["emc"]
    review = (emc.get("remediation") or {}).get("warningReview")
    return [
        ("设备数量（台）", p["deviceCount"]), ("已选站点记录（条）", p["siteCount"]),
        ("相对成本", p["cost"]), ("有效采样点（个）", ctx["sampling"]["count"]),
        ("当前工况覆盖率", percent(m.get("coverageRate"))), ("核心覆盖率", percent(m.get("coreCoverageRate"))),
        ("核心二重覆盖率", percent(m.get("coreRedundantRate"))), ("未覆盖样本数", ctx["blindspots"]["count"]),
        ("电磁兼容校核", {"pass":"通过","degraded":"存在提示","fail":"未通过"}.get(emc.get("verdict"),value(emc.get("verdict"))) if emc else "未评估"),
        ("提示复核", "已有复核记录" if review else "未复核"),
        ("移动补盲", value(repair.get("status")) if repair else "未启用"),
        ("移动补盲新增设备（台）", repair.get("addedDeviceCount") if repair else "未启用"),
        ("威胁推演", f"已记录 {len(ctx['threats'])} 类场景" if ctx["threats"] else
         ("未运行" if ctx["states"]["threats"]=="not_run" else "未评估")),
    ]


TEXT = {
    "spatialBasis": "水平范围、网格间距和建筑高度使用各自的数据单位。若源地形采用地理坐标系，像元大小以角度登记；用于显示的三维几何采用局部米制坐标。平面地表可用于承载建筑模型，但不能提供地形起伏证据。",
    "observations": "雷达记录目标回波，无线电设备观测辐射信号，光电设备依据图像细节识别目标，声学设备利用阵列接收的声音。清单保留设备实例编号和型号，同一型号出现多次代表不同实例。每台代表设备依次给出当前方案部署平面图、该设备真实采样覆盖图和实际点位精细三维图，三图共同核对设备身份、空间位置、安装姿态与覆盖状态。",
    "metricBasis": "设有效样本集合为 S，至少一次满足探测条件的样本集合为 C，覆盖率为 |C|/|S|；核心二重覆盖只统计核心样本中至少由两台设备覆盖的部分。每个样本先由场景查询计算设备至目标的遮挡、地形和建筑穿障上下文，再由对应感知模型检查距离、视场、传播损耗、检出裕量和目标发射状态。代表设备导出图不读取距离分档聚合值反推空间分布，而是在导出时逐点重算当前工况掩膜，并叠加当前设备组合的 EMC 降额。表内汇总直接读取对应运行指标，掩膜用于解释设备空间贡献，二者不得混用统计口径。",
    "identity": "每次交付绑定运行 ID、场景 ID、方案 ID 和工况 ID。每张代表设备图另带设备编号与图件类型，须同时与当前方案清单和本次捕获身份对应；缺图或身份不符时导出失败，不以其他设备或占位图代替。切换界面选择会取消正在进行的下载。历史规则库及资料目录按项目级来源登记，与本轮运行分别追溯。",
    "publish": "完整版先生成初稿，并从 PDF 书签和页面文字核对各章起始位置。随后将页码写入静态目录，再次转换，对照正文起点和页脚逐项验证。精简版连续编号。转换或校验失败时，服务端返回中文原因。",
    "geography": "场景模型由带真实轮廓和高度的立体建筑、地表高程及可用影像组成。局部 ENU 坐标统一水平位置与高程，地表高程、建筑离地高度和屋顶安装高度分别记录。优化采样只保留有地形与支承依据的有效位置，建筑即使禁止部署仍作为遮挡体参与计算。LoD1 建筑和平面地表不能证明细部结构、道路可达或现场施工条件；场景图取自本次加载模型，而非固定城市样例。",
    "sensors": "雷达、无线电、光电与声学使用不同的观测量。比较多元感知能力时，应同时保留装备型号与评估工况。三维证据图在真实建筑与地面上表现设备细节、安装基座、支架和朝向；型号与姿态仍以当前方案清单及参数快照为准。",
    "limits": "覆盖统计适用于本轮有效离散样本，不等于连续空域无死角证明；网格之间、未采样高度和建筑细部仍需现场复核。感知、EMC、施工可行性和相对成本均为有来源与边界的工程模型，不能直接换算为采购报价或合规认证。移动补盲只陈述实际消除的样本盲点，有限车辆调度不证明道路许可；威胁推演是运动学与感知模型的逐帧结果，不替代实飞试验。",
    "architectureText": "平台按数据、场景、感知、方案、评估和交付六层组织证据。数据层保存模型、地形与来源；场景层生成建筑、地面和空间查询；感知层在工况中评估设备；方案层保存候选、最终设备及比较结果；评估层复核覆盖、EMC、移动补盲、车辆调度和威胁；交付层只读取同一运行快照。六张代表设备图和平台界面截图均带身份，用于把界面操作、计算结果和文档证据连成可复核链路。",
    "pipeline": "导出时锁定场景、运行、方案及工况，并按真实覆盖贡献或用户选择确定最多两台代表设备。专用 Worker 使用当前场景 query.trace、感知 evaluate 和 EMC 环境逐点生成等长掩膜；主线程随后捕获部署平面、二维覆盖、精细三维和关键界面。服务端逐图核对身份，整理共享 DocumentContext，生成 Word 并转换 PDF，再检查章节、图注、图片、中文和页码。切换地图、方案、工况或输入会取消旧导出；任一必需步骤失败只返回中文原因，不回退旧 pdfmake／Node 模板。",
    "reproduce": "使用本附录登记的运行、方案、工况和模板版本复核本报告。复现需保留原始运行快照及其地图输入；单独保留 PDF 只能核对已展示的结果。",
}
ARCH = [("数据", "模型、地形与来源"), ("场景", "建筑几何和地表"), ("感知", "装备参数与工况"),
        ("方案", "设备清单与结果比较"), ("评估", "覆盖与复核记录"), ("交付", "运行快照、文档与 PDF")]
TERMS = [("当前方案", "导出时 activePlanId 标识的单一方案。"), ("候选变体", "优化前产生的候选组合，区别于已选站点。"),
         ("有效采样", "report.sampling.samples 中本轮实际保留的离散样本。"),
         ("覆盖率", "读取对应工况的 coverageRate，以百分数显示。"),
         ("核心二重覆盖", "读取对应工况的 coreRedundantRate。"),
         ("缺失", "快照未提供所需字段。"), ("未评估", "没有对应评估记录。"), ("零", "快照明确记录为零。")]


def paragraph(key, c):
    p, scene = c["activePlan"], c["sceneName"]
    m = p["metric"]
    if key in TEXT:
        return TEXT[key]
    if key == "scope":
        return f"本次在{scene}复核「{p['name']}」。正文的设备、成本和评估结果均属于这一方案，比较表单独列出本轮各备选方案。报告选取 {len(c['representativeDevices'])} 台代表设备，每台以部署平面、真实二维覆盖和实际点位三维渲染组成独立证据组；工况汇总图与设备图共用本轮快照口径，但不把离散采样外推为连续空间证明。"
    if key == "coverageText":
        return f"本轮采用 {value(c['settings'].get('spacing'))} m 网格，有效采样 {value(c['sampling']['count'])} 个。汇总图按工况呈现快照记录的覆盖率；代表设备覆盖图另逐点呈现该设备在当前工况的真实掩膜，不以通用扇形替代，也不把采样结果解释为连续空域无死角。"
    if key == "migration":
        return f"以{scene}为本次实例。迁移时先核对坐标、地形数据来源、禁部署清单、装备参数和采样口径，再重新生成候选、逐设备覆盖、EMC 与威胁结果，不能复制另一地图的点位或样例数字。下表登记项目级规则库的来源、证据类别和适用范围；只有具备真实运行案例与设备关联的规则才可用于解释，历史规则不能替代当前地图的重新计算。"
    if key == "inventoryText":
        snapshot = c["projectSnapshot"]
        if snapshot["status"] == "missing":
            return "版本化文件清单缺失。"
        return f"交付清单快照共收录 {len(snapshot['files'])} 个文件。分类和文件名沿用归档清单，统计范围为项目资料。"
    if key == "conclusion":
        return (f"「{p['name']}」在「{m['name']}」工况下登记 {p['deviceCount']} 台设备，"
                f"相对成本为 {value(p['cost'])}，样本覆盖率为 {percent(m.get('coverageRate'))}，"
                f"核心二重覆盖率为 {percent(m.get('coreRedundantRate'))}。电磁兼容、移动补盲和已运行威胁结果按本报告状态表解释；"
                "未运行项目不作效果承诺。后续复核应保留相同运行快照与采样口径，场景、参数或设备组合变化后重新计算。")
    raise KeyError(key)


def table_data(key, c):
    p, s, scene = c["activePlan"], c["settings"], c["scene"]
    fields = ("项目", "记录")
    if key == "summary":
        return "当前方案关键量化指标", fields, summary(c)
    if key == "objectives":
        return "任务与交付内容", ("任务", "本报告记录"), [("场景建模", scene["name"]), ("能力建模", "当前装备与代表视图"), ("方案评估", p["name"]), ("迁移复核", "输入与版本追溯")]
    if key == "architecture":
        return "平台六层分工", ("层次", "关键产物"), ARCH
    if key == "scene":
        unit = "（度）" if scene.get("terrainCRS")=="EPSG:4326" else "（源坐标单位）"
        res = scene.get("terrainResolution")
        if isinstance(res,list):
            res=" × ".join(format(v,".7g") if isinstance(v,(int,float)) else value(v) for v in res)
        return "本次场景与数据", fields, [("场景", scene["name"]), ("场景 ID", scene["id"]), ("建筑数量", scene.get("buildingCount")), ("最低／最高建筑高度（m）", " ／ ".join(value(scene.get(k)) for k in ("minHeight","maxHeight"))), ("地表模型",scene.get("terrainModel")), ("源网格分辨率"+unit, res), ("地表影像", {True:"已加载", False:"未加载"}.get(scene.get("imagery"), MISSING))]
    if key == "settings":
        items = [("网格间距（m）",s.get("spacing")), ("范围宽／深（m）", " ／ ".join(value(s.get(k)) for k in ("scopeWidthM","scopeDepthM"))), ("高度层（m）",s.get("heights")), ("核心半径（m）",s.get("coreRadius")), ("预算",s.get("budget")), ("设备上限",s.get("maxDevices")), ("初始站点",c["sampling"]["siteCount"]), ("候选变体",c["sampling"]["candidateCount"]), ("有效样本",c["sampling"]["count"])]
        if s.get("modelCosts"):
            names = {d.get("presetId"): d.get("name") for d in c.get("equipment", [])}
            items.extend((f"{names.get(k) or k}单位成本", v) for k, v in s["modelCosts"].items())
        else:
            items.extend((f"{TYPES.get(k,k)}单位成本", v) for k,v in (s.get("costs") or {}).items())
        excluded=s.get("buildingExclusions")
        if isinstance(excluded,dict):
            excluded=excluded.get("buildingIds")
        items.append(("禁部署建筑数",len(excluded) if isinstance(excluded,list) else None))
        return "本轮输入与采样",fields,items
    if key == "comparison":
        return "本轮方案对比", ("方案", "主体", "设备数", "相对成本", "综合评分"), [
            (r.get("name") or r.get("id"), "当前" if r.get("id")==p["id"] else "对比", r.get("deviceCount"),r.get("cost"),r.get("score")) for r in c["planComparison"]]
    if key == "equipment":
        return "当前方案设备清单",("设备编号","设备名称","型号"),[(d["id"],d["name"],d["presetId"]) for d in c["equipment"]]
    if key == "types":
        return "当前装备构成",("类别","型号","数量（台）"),[(TYPES.get(t,t),model,n) for (t,model),n in Counter((d["type"],d["presetId"]) for d in c["equipment"]).items()]
    if key == "coverage":
        return "各工况覆盖",("工况","已覆盖／总样本","覆盖率","核心覆盖率","核心二重覆盖率"),[(m["name"],f"{value(m.get('covered'))} ／ {value(m.get('total'))}",*[percent(m.get(k)) for k in ("coverageRate","coreCoverageRate","coreRedundantRate")]) for m in c["coverage"]]
    if key == "assessment":
        return "评估与复核状态",fields,summary(c)[7:]+[("可用车辆",c["daily"].get("available") if c["daily"] else "未评估")]
    if key == "rules":
        book=c["rules"]
        rows=[("规则库版本",book.get("schema")),("项目级优化轮数",book.get("optimizationRuns"))]
        rows.extend((r.get("id")," ／ ".join(value(r.get(k)) for k in ("status","evidenceClass"))) for r in (book.get("displayRules") or book.get("acceptedRules") or []))
        return "迁移规则及来源",fields,rows
    if key == "delivery":
        return "本次交付与输入变更",fields,[("场景",scene["name"]),("当前方案",p["name"]),("运行",c["meta"]["runId"]),("工况",p["metric"]["name"]),("历史输入快照数",len(c["previousInputs"]) if isinstance(c["previousInputs"],list) else None),("缺失项目",c["problems"])]
    if key == "inventory":
        return "版本化文件清单",("类别","归档相对路径"),c["projectSnapshot"]["files"]
    if key == "terms":
        return "术语与统计口径",("术语","含义"),TERMS
    if key == "reproduction":
        return "运行与交付记录",fields,[(label,c["meta"].get(k)) for label,k in (("运行 ID","runId"),("场景 ID","sceneId"),("方案 ID","planId"),("工况 ID","conditionId"),("模板版本","templateVersion"),("转换器","converter"),("校验","validation"))]+[("清单 SHA-256",c["projectSnapshot"]["digest"])]
    raise KeyError(key)

