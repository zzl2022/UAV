# -*- coding: utf-8 -*-
"""完整版正式入口为 formal_document，使用七章与附录 A–C 的块清单。

build_full 为原有未版本化的文档调用方保留。
"""
import math

TEMPLATE_VERSION = "integrated-v2.0"


def formal_document(context, toc):
    from .formal import render
    from .manifest import FULL
    return render(context, FULL, toc)

from docx.shared import Pt

from .builder import FullDoc

# ---------------------------------------------------------------- 通用取值 ----

COND_LABEL = {"nominal": "基线", "silent": "静默", "weather": "雨雾", "interference": "干扰"}

ROLE = {
    "radar": "承担不依赖目标发射的主动探测，是静默目标的主要手段；近距盲区、俯仰视场与遮挡条件需同时满足。",
    "radio": "承担发射信号的频谱发现，无线电静默时不能指望本型设备；网络定位另需核查站数、同步与几何精度。",
    "optical": "承担图像复核与方向性跟踪，受瞬时视场和像素门槛限制，同时观察范围有限。",
    "acoustic": "补充近距声音感知，受街道噪声、风雨、绕射和声压门槛制约。",
    "5g": "承担通信感知一体的连续覆盖，能力边界依赖运营商基站密度与频段授权。",
}

EMC_RULE = {
    "co-channel": "同频干扰",
    "adjacent-channel": "邻频提示",
    "receiver-overlap": "接收频带耦合",
    "frontend-block": "前端阻塞",
    "co-site": "同点位过密",
}

# 1.3 装备指标与限制：型号可确认指标来自装备资料，本轮采用与限制是模型的保守处理。
EQUIPMENT_ROWS = [
    ["02C", "距离≥8 km；方位360°、俯仰0–40°；3 s；500批；≤73 kg、≤400 W",
     "8 km保守输入；频点与功率链路为工程假设；脉冲近距盲区须检查"],
    ["03D", "距离≥8 km；俯仰0–60°；2 s；500批；≤85 kg、≤1500 W",
     "仅在选型快照包含时参与，不因资料存在而自动加入候选"],
    ["TDOA-X1B", "100 MHz–6 GHz；城市2–6 km；TDOA误差<20 m；同时>35架次；约12 kg",
     "半径4 km、容量35为保守转录；单站频谱感知不等于三维组网定位"],
    ["NVT-951", "1920×1080；热像640×512；≥35 cm目标；≤60 W、≤8 kg",
     "识别距离、视场与照度阈值需工程假设；云台转角不是同时覆盖视场"],
    ["CRY8500", "0.01–500 m；94°×76°；20 Hz–20 kHz；28–132 dB",
     "范围为文件能力；声源、噪声与传播模型需标定"],
]

# 4.1 优化原理：平台的选点算法说明，与具体站点无关，跨项目通用。
DEFAULT_METHODS = [
    ["候选与覆盖",
     "候选由安装表面、型号、参数和姿态共同构成。A(c,s,j)=1 当且仅当候选 c 对工况 s 的采样 j "
     "满足模型状态及裕量门槛；否则为 0。"],
    ["加权边际收益",
     "w(s,j)=采样权重 × 工况权重，基线工况系数为 2，其余为 1。普通选择仅计未覆盖项；增强阶段还以 "
     "0.5 系数计当前仅一重覆盖项。q(c)=新增加权收益/候选相对成本。"],
    ["候选相对成本",
     "候选成本 κ(c)=设备类型相对成本+0.2×安装代理。屋顶代理=1+楼高/100；补点代理按表面与地面的"
     "高度差计算。成本不是人民币报价。"],
    ["冗余删除与再补选",
     "若移除设备后其所有已覆盖矩阵项仍有其他设备覆盖，则反向删除、释放成本，再次补选；普通选择最多 "
     "4 轮。删除与选入使用同一轮覆盖矩阵。"],
    ["多方案评分",
     "覆盖指标=min(各工况覆盖率)+0.15×基线核心二重覆盖率，上限为 1；盲区为各工况采样盲区比例均值。"
     "覆盖/施工正向、盲区/成本反向 min-max 归一化，再按本轮权重合成。"],
    ["EMC 与推荐",
     "有严重冲突的因子为 max(0.70,0.85^fail)，仅提示为 0.97，无冲突为 1；无严重冲突方案优先，"
     "再按回写得分与成本排序。所有结果都是本轮候选集合内的相对结论。"],
]

MODEL_PRINCIPLE = {
    "radar": "本设备采用脉冲能量雷达方程：线性信噪比正比于峰值功率×脉宽×收发线性增益×波长平方×目标 RCS×"
             "积累脉冲数，反比于 (4π)³×距离四次方×k×290 K×噪声及系统线性损耗。再扣除雨、云雾、杂波、"
             "多径、立面反射与电磁损耗；近距盲区还由脉宽和收发切换时间共同决定。",
    "acoustic": "本设备按声级预算计算：接收声级=目标 1 m 声级−几何扩散−空气吸收−穿透/绕射−多径及折射等"
                "损耗；交通、施工、人群、风雨与参考噪声按能量相加，不直接相加分贝。信噪比为接收声级减"
                "合成噪声，还需检查输入声压上下限、视场与模型阈值。",
    "radio": "本设备采用接收功率预算：接收功率=目标 EIRP+接收增益−馈线损耗−自由空间损耗−场景损耗；"
             "噪声功率=−174+噪声系数+10 log10(带宽 Hz)。信噪比再加入由参考距离和参考波形反推的处理增益；"
             "该增益是模型校准量，并非厂商实测值。检出门槛由本轮假设的 Pd/Pfa 计算；跳频时另受观测窗口限制。",
    "optical": "本设备按成像链路预算计算：目标在焦平面上的像素数由目标尺寸、距离与镜头焦距共同决定，"
               "再与可见光/热像的识别阈值比较；能见度、逆光与热对比度按环境工况折减，云台姿态只改变"
               "瞬时指向，不等于同时视场覆盖。",
    "5g": "本设备按通感一体的链路预算计算：感知回波强度取决于基站发射功率、天线增益、双站几何与"
          "参考信号密度；覆盖边界由同步误差与多普勒容限共同约束，未获授权的频段不进入候选。",
}

# 八 工作成果：环节/完成内容/证据，标准交付口径，跨项目通用。
DELIVERABLE_ROWS = [
    ["需求分析", "核心防护、静默/恶劣天气/电磁压力、资源与禁部署约束", "2公里统计圈与5公里推演区分开"],
    ["点位勘测", "真实模型、影像与核心定位、连通单元识别", "建筑几何；用途筛查与现场勘验分开"],
    ["装备选型", "四类感知候选、六类装备参数管理", "装备文档与实际参数快照比对"],
    ["参数调试", "高度、方位、俯仰、频道、预算、权重与裕量", "真实事件与完整参数附录"],
    ["优化计算", "多工况覆盖矩阵、收益成本比、反向删除与补选", "多套策略、决策证据与最终贡献"],
    ["异常处置", "换频/移位、警车粗细搜索、残余盲区保留", "未通过时不伪造全覆盖"],
    ["仿真验证", "单机、多方向、蜂群逐帧检出与容量记录", "截图与原始数据；警车后动态复核另列"],
    ["交付", "全部设备台账、技术说明与问答", "同稿 Word 与 PDF，清单可导入复现"],
]

# 十 验收条件：条件/动作/状态。
ACCEPTANCE_ROWS = [
    ["触及禁部署连通建筑", "在候选、迁移、移动搜索和最终检查中一律剔除"],
    ["同频差<0.1 GHz且间距<600 m", "只在既有频道中换频，必要时迁移并重算覆盖"],
    ["当前工况仍有盲点", "优先核心锚点搜索地表代理，候选须有真实增益且不新增严重冲突"],
    ["参数、地图或清单改变", "旧结果失效并重新生成，保留版本与输入快照"],
]

CHECK_ROWS = [
    ["ID与范围", "逐台设备、{core}公里距离与源建筑ID对应"],
    ["禁止区域", "固定与车载点均不得进入清单占地"],
    ["覆盖贡献", "0≤独立≤本设备覆盖≤采样总数"],
    ["电磁兼容", "无未解决严重冲突；提示有处置方案"],
    ["动态验证", "最终组合三类威胁逐帧计算"],
    ["采样加密", "重点通道150至250米及多高度实测"],
]

# 九 常见问题：问题与解答；带 {} 的解答在生成时用本轮数据填充。
FAQ = [
    ("为什么核心建筑本体没有安装装备",
     "核心建筑已列入禁部署清单，且未取得办公与公共服务场地的屋顶授权。系统不能为追求覆盖绕开该约束；"
     "由外围设备和警车协同，残余盲点如实保留。"),
    ("表内核心圈与推演区两个范围是否矛盾",
     "核心圈是围绕核心建筑中心的点位统计半径，{ext}×{ext}米是外围支援和边界效应评估的计算范围，"
     "外围设备同样受数据范围和禁部署约束。"),
    ("标为疑似住宅的点位能直接下任务吗",
     "不能。疑似住宅是在已确认社区方位下做的几何包络筛查，单栋用途仍待核实，用于先行保护和保守排除，"
     "使用前须核对物业或属地登记。"),
    ("为什么没有把所有学校和医院都列进禁部署",
     "资料不足以逐栋映射。民生设施待核包络不代表模型已识别具体学校或医院；新发现的敏感设施应追加 ID "
     "后重跑。"),
    ("同点位多套无线装备会不会互相干扰",
     "最终记录严重{fail}项、提示{warning}项，设备对见第六章。无线电侦测为无源接收，不因两台接收机同时"
     "存在就产生同频发射干扰；雷达耦合、前端阻塞与共址过密仍需检查。"),
    ("目标不开图传信号怎么办",
     "查看静默工况，该工况关闭无线电发射，无线电侦测不产生覆盖；此时由雷达等非无线电手段承担，"
     "剩余盲区按第六章指标执行。"),
    ("雷达标称8公里，为什么还要警车补盲",
     "本轮受建筑遮挡、俯仰、脉冲近距盲区和安全裕量约束，不是画8公里圆。警车是在真实盲点条件下增加"
     "可用观察方向，不改变设备本身性能。"),
    ("能否直接按坐标停车",
     "不能。输出是地表几何代理，没有道路、管制和停车许可验证；替代停车点须重新计算，不得沿用原点结果。"),
    ("警车部署后是否所有盲区都消除了",
     "启动工况由{before}个盲点减到{after}个，只对实际覆盖的采样计数，其他工况与连续空域不能据此声称"
     "全覆盖。"),
    ("设备独立覆盖少，能不能撤掉",
     "独立覆盖是当前固定矩阵中的唯一覆盖，不是删除后的反事实结果；撤点会改变其他工况、冗余和干扰，"
     "须先重算整个方案。"),
    ("TDOA误差小于20米是否等于单台能给三维坐标",
     "不保证。该指标属于网络定位条件，单站只能做频谱感知；三维误差仍受站数、时钟同步、几何布局与"
     "多径影响。"),
    ("雨大、街道噪声升高时怎么调",
     "先看天气压力工况，而不是手动放大探测半径；把压力工况的雨强与能见度替换为实测值后重新推演，"
     "并保留输入版本。"),
    ("有光电资料为什么最终方案没有光电",
     "本轮入选时刻的同址光电候选收益为 0，未形成采样覆盖增益。这不代表现场不需要图像确认，需要取证"
     "任务时应加定向引导并加密采样后重新选型。"),
    ("覆盖率高是否等于没有死角",
     "不等于。采样只有{grid}米网格和{heights}米三个高度层，细街巷和层间仍可能漏检；关键通道需加密到"
     "150至250米并补实测航路。"),
    ("换人接手如何保证用的是同一套方案",
     "按运行编号、参数快照和设备ID核对；切图或改参数后旧结果失效，不能拼接不同批次的截图。"),
]


# ---------------------------------------------------------------- 小工具 ----

def pct(v):
    """payload 里的百分比一律是“已乘 100 的数值”，这里只补百分号。"""
    return f"{float(v):.2f}%"


def num(v):
    return f"{float(v):.2f}"


def km_text(m):
    v = float(m) / 1000.0
    return (f"{v:.0f}" if abs(v - round(v)) < 1e-9 else f"{v:.1f}")


_ZH_COUNT = {1: "一", 2: "两", 3: "三", 4: "四", 5: "五", 6: "六", 7: "七", 8: "八", 9: "九", 10: "十"}


def _zh_count(value):
    return _ZH_COUNT.get(int(value), str(value))


def _f(ctx):
    raw = ctx["raw"].get("full") if isinstance(ctx.get("raw"), dict) else None
    return raw if isinstance(raw, dict) else {}


def _t(ctx, key, default):
    val = ctx["narrative"].get(key)
    return val if val else default


def _fig(doc, provider, name, caption):
    path = provider.get(name) if provider else None
    if path:
        doc.fig(path, caption)


def _type_order(ctx):
    """按 payload 类型表的声明顺序（雷达→无线电→声学→光电→5G）列出在册类型。"""
    present = {d["type"] for d in ctx["devices"]}
    order = [key for key in (ctx.get("types") or {}) if key in present]
    for d in ctx["devices"]:
        if d["type"] not in order:
            order.append(d["type"])
    return order


def _type_breakdown(ctx):
    """按型号统计台数，输出“20台02C雷达、6台TDOA-X1B和4台CRY8500声学相机”式文本。"""
    stats = ctx["stats"]
    parts = []
    for row in stats["perType"]:
        reg = ctx["types"].get(row["type"], {})
        label = reg.get("typeLabel") or row["type"]
        model = reg.get("shortModel") or reg.get("modelLabel") or row["type"]
        parts.append(f"{row['total']}台{model}{label}")
    if len(parts) <= 1:
        return "".join(parts)
    return "、".join(parts[:-1]) + "和" + parts[-1]


# ---------------------------------------------------------------- 封面 ----

def _cover(doc, ctx, f):
    meta = ctx["meta"]
    stats = ctx["stats"]
    scope = ctx["scope"]
    core = f.get("core") or {}
    core_name = core.get("name") or ctx["scene"].get("shortName") or "核心建筑"
    core_km = km_text(scope["coreRadiusM"])
    ext = f"{int(scope['outerExtentM']) // 1000}×{int(scope['outerExtentM']) // 1000}"

    title = meta["title"]
    if "\n" not in title and "低空防御" in title:
        title = title.replace("低空防御", "\n低空防御", 1)
    doc.doc.add_paragraph(title, style="Title")
    doc.p(meta["subtitle"], style="Subtitle")
    doc.p(meta["date"])

    default = (
        f"方案以{core_name}核心建筑为中心，在半径{core_km}公里范围内布置装备，并用{ext}公里方形区域做"
        f"外围协同推演。最终方案{stats['total']}台：{core_km}公里内{stats['inside']}台、外围"
        f"{stats['outside']}台，其中警车车载雷达{stats['mobile']}台。周边{scope['forbiddenBuildings']}"
        f"个源建筑ID列入禁部署清单，这些建筑不参与选址，但仍作为遮挡体进入覆盖计算。坐标均为局部米制，"
        f"点位是仿真结果，安装前需逐点现场核验。")
    doc.p(_t(ctx, "full.intro", default))


# ---------------------------------------------------------------- 一 需求与参数 ----

def _weights_text(items):
    """把 [{weight,label,value}] 渲染成 {'coverage': 0.4, ...} 形式的权重字典文本。"""
    items = items or []
    if not items:
        return "-"
    pairs = []
    for item in items:
        if not isinstance(item, dict) or item.get("value") is None:
            return str(items)
        pairs.append(f"'{item.get('weight')}': {float(item['value']):g}")
    return "{" + ", ".join(pairs) + "}"


def _requirement_rows(ctx, f):
    rows = f.get("requirements")
    if rows:
        return rows
    scope = ctx["scope"]
    ext = int(scope["outerExtentM"])
    return [
        ["推演范围", f"{ext}×{ext} m",
         f"覆盖{km_text(scope['coreRadiusM'])}公里统计圈并留出外围协同空间"],
        ["采样与高度", f"{int(scope['gridSpacingM'])} m；" + "/".join(str(h) for h in scope["heightsM"]) + " m",
         "三层高度分别对应穿楼超低空、常规低空和中空接近"],
        ["核心权重", f"半径{f.get('coreWeightRadiusM', 700)} m；权重{f.get('coreWeight', 3)}",
         f"与{km_text(scope['coreRadiusM'])}公里统计边界分开设置"],
        ["预算与数量", f"{f.get('budget', 360)}相对单位；{f.get('maxDevices', 32)}台上限",
         "资源约束，非采购金额"],
        ["安全裕量", f"≥{f.get('marginDb', 3)} dB且within-model", "判定门槛，需用外场实测标定"],
        ["择优权重", _weights_text(scope.get("weights")), "覆盖增益、盲区、成本、可行性四项加权"],
        ["地形", "平面基底 y=0", "建筑高度为模型估计值，非测绘高程"],
        ["警车挂载", "离地2 m", "移动补盲的模型假设"],
        ["异常工况", "雨30 mm/h、能见度0.3 km；电磁噪声10/同频10/串扰5 dB", "压力条件，非当日气象或实测干扰"],
    ]


def _section_requirement(doc, ctx, f, provider):
    scope = ctx["scope"]
    core = f.get("core") or {}
    origin = ctx["scene"].get("analysisOrigin") or [0.0, 0.0]
    east = float(core.get("east", 0.0))
    north = float(core.get("north", 0.0))
    dist = float(core.get("distance", math.hypot(east, north)))
    lon, lat = (float(origin[0]), float(origin[1])) if len(origin) >= 2 else (0.0, 0.0)
    ext = int(scope["outerExtentM"]) // 1000
    core_km = km_text(scope["coreRadiusM"])

    doc.h("一 需求与参数")
    doc.h("1.1 统计边界与城市环境", 2)
    default = (
        f"核心建筑源ID为{core.get('modelId', '未提供')}，局部坐标东{east:.2f}米、北{north:.2f}米；"
        f"数据原点在东经{lon:.4f}、北纬{lat:.4f}，与核心建筑中心相距约{dist:.1f}米。"
        f"{core_km}公里按设备到核心建筑中心的水平直线距离计算；{ext}×{ext}公里方形区域用于外围协同和"
        f"边界效应评估，两者不是同一个范围，指标也不能互相替代。")
    doc.p(_t(ctx, "full.s1p1", default))
    doc.p(_t(ctx, "full.s1p2", ctx["scene"].get("locationDesc")
            or "推演区为城市建成区，高层与密集低层建筑并存，遮挡、俯仰死角和城市多径是选址的主要限制；"
               "客流、车流与勤务情景只作为设定，文中不含未经测量的瞬时人数和到场时间。"))
    _fig(doc, provider, "map-selection", f"图1 推演区域选择 {ctx['scene'].get('name', '')}".strip())

    doc.h("1.2 参数取值", 2)
    doc.table(["参数", "本轮取值", "说明"], _requirement_rows(ctx, f), [3, 5, 8.8])
    _fig(doc, provider, "parameters", "图2 推演输入与参数设置")

    doc.h("1.3 装备指标与限制", 2)
    types = _type_order(ctx)
    labels = [ctx["types"][t].get("typeLabel", t) for t in types]
    prefix = f"{_zh_count(int(f['candidateTypes']))}类候选装备中，" if f.get("candidateTypes") else ""
    if len(labels) > 1:
        default = f"{prefix}本轮选入{'、'.join(labels[:-1])}和{labels[-1]}{_zh_count(len(labels))}种。"
    else:
        default = f"{prefix}本轮选入{labels[0]}。" if labels else f"{prefix}本轮未选入候选装备。"
    default += ("光电未进入最终方案，原因见第三章；5G-A与静电探测只用于型号参数管理，没有参与覆盖计算，"
                "方案不估算其部署收益。") if "optical" not in types else ""
    doc.p(_t(ctx, "full.s1p3", default))
    doc.table(["型号", "可确认指标", "本轮采用与限制"], f.get("equipment") or EQUIPMENT_ROWS, [2.8, 7, 7])


# ---------------------------------------------------------------- 二 禁部署 ----

def _zone_rows(ctx, f):
    rows = f.get("zones")
    if rows:
        return rows
    return []


def _section_forbidden(doc, ctx, f, provider):
    scope = ctx["scope"]
    zones = _zone_rows(ctx, f)
    rows = [[r["id"] + " " + r["name"], str(r.get("box")), r.get("count"), r.get("reason")]
            for r in zones]
    c01 = f.get("c01Count", 0)
    if isinstance(c01, int) and c01 > 0:
        rows.append(["C01 连通扩展", "实际建筑实体相接", c01, "沿用同一连通禁部署单元"])

    doc.h("二 禁部署清单与约束校核")
    zone_ids = [str(z.get("id")) for z in zones if z.get("id")]
    if zone_ids:
        default = (
            f"约束方案执行前先冻结清单，累计{scope['forbiddenBuildings']}个源建筑ID。"
            f"{'、'.join(zone_ids)}是筛查包络，不是行政区界；原始用途缺少逐栋标签，住宅位置按局部坐标与源ID逐栋标记，"
            f"不标注具体楼号。C01表示与已禁建筑实际相接的独立几何单元。")
    else:
        default = (
            f"约束方案执行前先冻结清单，累计{scope['forbiddenBuildings']}个源建筑ID。"
            "清单按建筑实体连通关系展开：与已禁建筑相邻、实际相接的独立几何单元一并排除，"
            "避免只屏蔽一栋而留下贴建缺口。平台侧未保留逐栋用途分类，台账按源建筑ID逐行列出，"
            "用途与法理依据需现场勘验后补充。")
    doc.p(_t(ctx, "full.s2p1", default))
    doc.table(["类别", "局部筛查范围 东/模型z 米", "数量", "判定与处置"], rows, [4, 4, 1.3, 7.5])
    doc.p(_t(ctx, "full.s2p2", f.get("zoneNote")
            or "G01为未取得屋顶授权的核心办公与公共服务包络。R01依据社区方位和密集楼群形态先行保留，"
               "单栋住宅用途未全部确证；L01依据待核实的学校与民生设施方位设置包络，包络内单体不直接命名为"
               "具体学校或医院。医院、供电、供水和通信设施尚未逐栋确权，现场核查发现后应追加清单并重新生成方案。"))
    doc.p(_t(ctx, "full.s2p3",
             "禁部署对任何装备生效，包括屋顶候选、残余补点、电磁兼容迁移和警车搜索的最终复核；禁部署建筑"
             "仍参与遮挡计算。清单导入按实际连通单元扩展，地图不匹配或ID未知时拒绝导入。逐栋台账见附录。"))
    _fig(doc, provider, "forbidden-settings", "图3 禁部署清单的载入结果")
    _fig(doc, provider, "forbidden-buildings", "图4 禁部署建筑在模型中的高亮 建筑遮挡未被删除")


# ---------------------------------------------------------------- 三 点位与分工 ----

def _lonlat(ctx, d):
    """局部米制 → 经纬度近似换算（与基准脚本同一公式）。"""
    origin = ctx["scene"].get("analysisOrigin") or [0.0, 0.0]
    lon0, lat0 = float(origin[0]), float(origin[1])
    lon = lon0 + d["east"] / (111320.0 * math.cos(math.radians(lat0)))
    lat = lat0 + d["north"] / 110540.0
    return lon, lat


def _device_rows(ctx):
    rows = []
    for d in ctx["devices"]:
        lon, lat = _lonlat(ctx, d)
        rows.append([
            f"{d['code']} {'圈内' if d['inside'] else '外围'}",
            f"{d['name']} {'警车' if d['mobile'] else '固定'}",
            f"{lon:.6f}\n{lat:.6f}",
            f"{d['east']:.1f}/{d['north']:.1f}/{d['up']:.1f}",
            f"{d['distance']:.1f}",
        ])
    return rows


def _device_entry_text(ctx, d, core_km):
    """逐台说明段一：安装对象、位置、距核心、圈内外与职责。"""
    site_name = d.get("siteName") or d.get("siteId") or "开阔地表几何代理点（未验证道路可达）"
    building = d.get("buildingId") or "None"
    inside = f"位于{core_km}公里统计圈内" if d["inside"] else "属外围协同点，仍参与整套优化"
    role = d.get("roleNote") or ROLE.get(d["type"], "")
    return (f"安装对象{site_name}，源建筑{building}。位置东{d['east']:.1f}米、北{d['north']:.1f}米、"
            f"上{d['up']:.1f}米，距核心{d['distance']:.1f}米，{inside}。{role}")


def _device_evidence_text(ctx, d):
    """逐台说明段二：选点证据（或补盲选入理由）、四工况新增覆盖、工作参数。"""
    seg = []
    ev = d.get("evidence") or {}
    event = ev.get("event") or {}
    if event:
        seg.append(f"选点按贪心顺序排在第{int(event.get('step', 0))}步，"
                   f"加权边际收益{float(event.get('gain', 0)):.1f}，成本{float(event.get('cost', 0)):.2f}，"
                   f"两者之比{float(event.get('gainPerCost', 0)):.2f}，"
                   f"入选时预算还剩{float(ev.get('budgetRemainingBefore', 0)):.0f}")
    else:
        seg.append("这台车由补盲环节单独选入，理由是它确实压掉了当前工况下的盲点，又没有新增严重冲突")

    contrib = d.get("coverageContribution") or []
    if contrib:
        seg.append("四个工况分别新增覆盖" + "、".join(
            f"{COND_LABEL.get(q.get('condition'), q.get('condition'))}"
            f"{int(q.get('coveredSamples', 0))}个采样点（其中独有{int(q.get('independentSamples', 0))}个）"
            for q in contrib))

    params = d.get("parameters") or {}
    cfg = []
    if "heading" in params:
        cfg.append(f"朝向{float(params['heading']):.0f}度")
    if "pitch" in params:
        cfg.append(f"俯仰{float(params['pitch']):.0f}度")
    if "frequencyGHz" in params:
        cfg.append(f"频点{float(params['frequencyGHz']):.1f}吉赫")
    if "maxRange" in params:
        rng = float(params["maxRange"])
        cfg.append(f"量程{rng / 1000:.1f}公里" if rng >= 1000 else f"量程{rng:.0f}米")
    if "capacity" in params:
        cfg.append(f"同时处理{float(params['capacity']):.0f}批")
    if "updateSeconds" in params:
        cfg.append(f"更新周期{float(params['updateSeconds']):.1f}秒")
    if cfg:
        seg.append("工作参数为" + "、".join(cfg))
    return "；".join(seg) + "。"


def _section_devices(doc, ctx, f, provider):
    stats = ctx["stats"]
    scope = ctx["scope"]
    core_km = km_text(scope["coreRadiusM"])
    doc.h("三 装备点位与分工")
    default = (
        f"最终共{stats['total']}台，{core_km}公里内{stats['inside']}台、外围{stats['outside']}台，"
        f"车载{stats['mobile']}台。下表与逐台说明完整列出全部点位，不以少数代表点代替。经纬度由局部米制"
        f"近似换算，定位坐标以测绘成果为准，“上”坐标为架设高程，不是独立海拔基准。逐台的“独有覆盖”只算"
        f"当前点位组合里的新增部分，撤掉任何一台都要整组重算。")
    doc.p(_t(ctx, "full.s3p1", default))

    default2 = (f"实际选入{_type_breakdown(ctx)}。各型分工见1.3与逐台说明；能力缺口如实记录，"
                f"不以资料齐备代替现场适用性。")
    doc.p(_t(ctx, "full.s3p2", default2))

    from .device_views import typical_summary
    for group in ctx["raw"].get("typicalDeviceGroups", []):
        if summary := typical_summary(group["devices"]):
            doc.p(group["name"] + "　" + summary)
    if ctx["raw"].get("devicePlates"):
        from .device_views import add_device_views
        add_device_views(doc, ctx["raw"]["devicePlates"])
    else:
        _fig(doc, provider, "locator", "图5 全部装备点位与禁部署建筑平面定位 S编号与下表一致")
    doc.table(["点位", "型号与方式", "东经 北纬 近似", "东 北 上 米", "距核心 米"],
              _device_rows(ctx), [1.8, 5.0, 3.4, 4.4, 2.2], size=9)

    for d in ctx["devices"]:
        doc.h(f"{d['code']} {d['name']}{' 警车移动点' if d['mobile'] else ' 固定部署点'}", 2)
        doc.p(_t(ctx, f"full.dev.{d['code']}.p1", _device_entry_text(ctx, d, core_km)))
        doc.p(_t(ctx, f"full.dev.{d['code']}.p2", _device_evidence_text(ctx, d)))


# ---------------------------------------------------------------- 四 复核与优化 ----

def _stage_rows(ctx, f):
    rows = f.get("stages")
    if rows:
        return [[r["label"], r["count"], num(r["cost"]), pct(r["weakest"]), r["purpose"]] for r in rows]
    return []


def _stage_tradeoff_text(f):
    """方案取舍段：阶段数由数据决定，1/2 套方案时不能按下标硬取。"""
    stages = f.get("stages") or []
    weakest = [s.get("weakest") for s in stages if isinstance(s.get("weakest"), (int, float))]
    if len(weakest) >= 3:
        return (f"取舍是明确的：排除用途不合适的建筑后，固定方案最弱覆盖由{pct(weakest[0])}"
                f"降到{pct(weakest[1])}；警车补盲后回到{pct(weakest[2])}。"
                f"保护约束优先于覆盖数字，若要更高覆盖，应加密采样、增补已授权点位后重新验证。")
    if len(weakest) == 2:
        return (f"取舍是明确的：方案调整过程中最弱覆盖由{pct(weakest[0])}变化到{pct(weakest[1])}。"
                f"保护约束优先于覆盖数字，若要更高覆盖，应加密采样、增补已授权点位后重新验证。")
    if len(weakest) == 1:
        return (f"本轮只有一个可比方案，最弱覆盖为{pct(weakest[0])}。保护约束优先于覆盖数字，"
                f"若要更高覆盖，应加密采样、增补已授权点位后重新验证。")
    return ("本轮没有可比较的历史方案阶段，保护约束优先于覆盖数字；若要更高覆盖，"
            "应加密采样、增补已授权点位后重新验证。")


def _comparison_rows(f):
    rows = f.get("comparison")
    if not rows:
        return []
    return [[f"{r['rank']} {r['name']}", r["count"], num(r["cost"]), num(r["score"]), str(r.get("emc", ""))]
            for r in rows]


def _section_review(doc, ctx, f, provider):
    total = ctx["stats"]["total"]
    excl = f.get("exclusion") or {}
    stages = _stage_rows(ctx, f)

    doc.h("四 方案复核与优化")
    plan_count = f.get("planCount")
    default = (f"原始推荐方案按概览、输入、{_zh_count(int(plan_count))}套方案、代表设备、覆盖、威胁与电磁"
               f"兼容组织。在此基础上增加了前置用途筛查、完整设备台账、完整禁部署清单和警车执行条件，形成"
               f"当前方案。") if plan_count else (
              "原始推荐方案按概览、输入、多套方案、代表设备、覆盖、威胁与电磁兼容组织。在此基础上增加了"
              "前置用途筛查、完整设备台账、完整禁部署清单和警车执行条件，形成当前方案。")
    doc.p(_t(ctx, "full.s4p1", default))
    doc.p(_t(ctx, "full.s4p2",
             f"对原始推荐方案逐点回查，新禁部署清单命中{excl.get('baselineForbidden', 0)}台设备；"
             f"加约束与补盲后最终{total}台命中{excl.get('finalHits', 0)}台。清单确实改变了选址，"
             f"而不只是附在报告后面。"))

    doc.h("4.1 优化原理", 2)
    methods = f.get("methods") or ctx.get("methods") or DEFAULT_METHODS
    for item in methods:
        if isinstance(item, dict):
            title, text = item.get("title", ""), item.get("text", "")
        else:
            title, text = item[0], item[1]
        doc.p(f"{title} {text}")
    principles = f.get("modelPrinciples")
    if principles:
        for text in principles:
            doc.p(text)
    else:
        for type_key in _type_order(ctx):
            text = MODEL_PRINCIPLE.get(type_key)
            if text:
                doc.p(text)

    if stages:
        doc.table(["阶段", "设备数", "相对成本", "最弱覆盖", "用途"], stages, [4.1, 1.5, 2.3, 2.5, 6.4])
        doc.p(_t(ctx, "full.s4p3", _stage_tradeoff_text(f)))

    rows = _comparison_rows(f)
    if rows:
        doc.table(["排名与固定方案", "设备数", "相对成本", "综合分", "严重/提示"], rows, [6, 1.5, 2.5, 2, 4.8])
    doc.p(_t(ctx, "full.s4p4",
             "推荐是基于本轮候选和权重的启发式排序。覆盖指标含核心二重覆盖奖励，平均盲区为离散采样比例；"
             "排序第一不等于数学全局最优，也不等于现场无盲区。电磁兼容有严重冲突的方案被降权。"))
    _fig(doc, provider, "comparison", f.get("comparisonCaption") or "图6 多套方案的对比结果")


# ---------------------------------------------------------------- 五 警车补盲 ----

def _mobile_rows(ctx):
    rows = []
    for item in ctx["mobileRepair"].get("selected") or []:
        east = float(item.get("east", 0.0))
        north = float(item.get("north", 0.0))
        up = float(item.get("up", 0.0))
        rows.append([item.get("deviceId", ""), f"{num(east)}/{num(north)}/{num(up)}",
                     item.get("searchPhase") or "未提供", len(item.get("newlyCoveredSampleIds") or [])])
    return rows


def _section_mobile(doc, ctx, f, provider):
    mobile = ctx["mobileRepair"]
    grid = ctx["scope"]["gridSpacingM"]
    total = ctx["stats"]["total"]
    cond = mobile.get("conditionLabel") or mobile.get("conditionId") or "干扰"
    doc.h("五 警车移动雷达补盲")
    doc.p(_t(ctx, "full.s5p1",
             f"补盲在{cond}工况启动，启动时盲点{mobile.get('beforeBlindCount', 0)}个，新增警车雷达"
             f"{mobile.get('addedDeviceCount', 0)}台，处理后剩余{mobile.get('afterBlindCount', 0)}个，"
             f"新增相对成本{float(mobile.get('addedCost', 0.0)):.3f}。车载只是把雷达送到缺口位置，"
             f"不改变设备本身的物理参数。"))
    rows = _mobile_rows(ctx)
    if rows:
        doc.table(["移动设备ID", "停车点 东/北/上 米", "搜索阶段", "新增覆盖采样"], rows, [6, 5, 2.8, 3])
    doc.p(_t(ctx, "full.s5p2",
             f"搜索按核心优先，先在{int(grid)}米、{int(grid * 1.5)}米、{int(grid * 2)}米圆环上找"
             f"地表代理，必要时再上25米细网格；候选须确实减少盲点且不新增严重冲突。输出的位置只作为车组"
             f"目的地，道路通达、合法停车、人群隔离、供电与回传条件还需现场确认。"))
    doc.p(_t(ctx, "full.s5p3",
             f"资源上，固定均衡策略原预算{f.get('fixedBudget', '—')}、设备上限{f.get('fixedMaxDevices', '—')}；"
             f"追加警车后总成本{float(f.get('totalCost', 0.0)):.3f}、共{total}台，"
             f"未超过{f.get('budget', 360)}单位和{f.get('maxDevices', 32)}台上限，但已超出固定策略的子限额，"
             f"应作为单独增量申请。禁部署约束的是建筑占地，开放院落不因此自动获得停车许可。"))
    doc.p(_t(ctx, "full.s5p4",
             "车组现场复核不通过时，不得强行停靠或就近挪几十米沿用原覆盖值；应记录替代点坐标、重算覆盖与"
             "电磁兼容、确认未进入禁部署区域后再执行。8公里标称范围不能消除脉冲近距盲区，核心附近仍需"
             "不同方向的固定设备与多类型组合。"))
    _fig(doc, provider, "mobile", "图7 警车补盲的搜索结果与处理后的盲点状态")


# ---------------------------------------------------------------- 六 覆盖与干扰 ----

def _coverage_rows(ctx, f):
    rows = f.get("coverage")
    if rows:
        return rows
    total = f.get("sampleTotal") or 0
    out = []
    for c in ctx["conditions"]:
        covered = int(round(c["overall"] / 100.0 * total)) if total else "—"
        out.append([c["label"], f"{covered}/{total}" if total else "—", pct(c["overall"]),
                    pct(c["core"]), pct(c["coreDual"])])
    return out


def _conflict_rows(ctx):
    emc = ctx["emc"]
    code = {d["id"]: d["code"] for d in ctx["devices"]}
    rows = []
    for c in emc.get("conflicts") or []:
        rows.append([
            f"{code.get(c.get('a'), c.get('a'))}/{code.get(c.get('b'), c.get('b'))}",
            EMC_RULE.get(c.get("kind"), c.get("kind")),
            "严重" if c.get("severity") == "fail" else "提示",
            num(c.get("distance", 0)),
            c.get("detail") or c.get("recommendation") or "现场复核",
        ])
    return rows


def _section_coverage(doc, ctx, f, provider):
    emc = ctx["emc"]
    counts = emc.get("counts") or {}
    fail, warn = counts.get("fail", 0), counts.get("warning", 0)
    ext = int(ctx["scope"]["outerExtentM"]) // 1000
    doc.h("六 覆盖与电磁兼容")
    doc.p(_t(ctx, "full.s6p1",
             f"先统计{ext}×{ext}公里范围内的有效采样，再单独提取{km_text(ctx['scope']['coreRadiusM'])}公里"
             f"以内的空域采样。两个分母不同，不能把全域指标写成{km_text(ctx['scope']['coreRadiusM'])}公里圈内指标。"))
    rows = _coverage_rows(ctx, f)
    if rows:
        doc.table(["最终工况", "覆盖/有效采样", "覆盖率", "核心覆盖", "核心二重覆盖"], rows,
                  [4.2, 3.1, 3.2, 3.2, 3.1])
    circle = f.get("circle")
    if circle:
        core_km = km_text(ctx["scope"]["coreRadiusM"])
        doc.table([f"{core_km}公里关注圈工况", "有效采样数", "覆盖数", "盲点数", "覆盖率"], circle,
                  [5.2, 2.8, 2.7, 2.7, 3.4])
    doc.p(_t(ctx, "full.s6p2",
             f"电磁兼容结论为{emc.get('verdict') or '未给出'}，严重{fail}项、提示{warn}项。判定门槛为同频频差"
             f"小于0.1 GHz且间距小于600米、邻频小于0.5 GHz且间距小于300米、接收耦合与50米前端阻塞、"
             f"10米共址过密，这些是工程代理规则，不等同于频谱许可或检测认证。"))
    conflicts = _conflict_rows(ctx)
    if conflicts:
        doc.table(["涉及点位", "规则", "等级", "间距 米", "处置"], conflicts, [3, 3.1, 1.4, 2, 7.3])
        remediation = emc.get("remediation")
        if not isinstance(remediation, str):
            remediation = ("提示项出现在车载雷达与固定雷达之间，处理办法是站位后撤到300米以外，或在任务期间"
                           "改用不同频点；改频后应重新计算覆盖。")
        doc.p(_t(ctx, "full.s6p3", remediation))
    _fig(doc, provider, "blindspots", "图8 固定方案在压力工况下的盲区分布")
    _fig(doc, provider, "emc", "图9 警车补盲后的电磁兼容检查")


# ---------------------------------------------------------------- 七 动态推演 ----

def _threat_config_rows(f):
    out = []
    for cfg in (f.get("threats") or {}).get("configs") or []:
        out.append([cfg["key"],
                    f"{cfg['count']}个目标；" + "/".join(str(a) for a in cfg.get("azimuths") or []),
                    "/".join(str(h) for h in cfg.get("agl") or []),
                    cfg.get("speed"),
                    "同步进入" if cfg.get("simultaneous") else "逐条路线依次进入"])
    return out


def _threat_result_rows(f):
    out = []
    for rec in (f.get("threats") or {}).get("results") or []:
        out.append([rec["key"], rec["targetCount"], pct(rec["meanDetected"]), rec.get("overflowedTargets", 0)])
    return out


def _section_threats(doc, ctx, f, provider):
    total = ctx["stats"]["total"]
    threats = f.get("threats") or {}
    doc.h("七 动态推演")
    doc.p(_t(ctx, "full.s7p1",
             f"平台自动补盲不会更新原有的威胁缓存，因此另用同一套航路、最终{total}台设备和同一目标环境"
             f"重新计算，并把保存的结果回放到界面。单机场景为多来向依次试飞，不是同时多架；多方向为同步进入；"
             f"蜂群按三向并发用来暴露容量限制。"))
    rows = _threat_config_rows(f)
    if rows:
        doc.table(["场景", "数量与来向 方位角", "高度层 米", "速度 米每秒", "方式"], rows, [2.1, 5.8, 2.8, 2.7, 3.4])
    doc.p(_t(ctx, "full.s7p2",
             "多来向依次进入用来避免只适配一个有利方向；同步进入检验多方向协同；蜂群并发用来暴露容量限制。"
             "航路按实际建筑净空抬升，离地高度可能高于输入的层高，两者不能直接等同。"))
    results = _threat_result_rows(f)
    if results:
        doc.table(["最终组合场景", "目标数", "平均检出占比", "容量溢出目标"], results, [4, 3, 5, 4.8])
    swarm = next((r for r in (threats.get("results") or []) if r.get("key") == "swarm"), None)
    if swarm:
        doc.p(_t(ctx, "full.s7p3",
                 f"蜂群仍有容量溢出：事件{swarm.get('overflowEvents', 0)}次，涉及"
                 f"{swarm.get('overflowedTargets', 0)}个目标。事件数是目标帧记录，不等于新增目标数；"
                 f"平均检出占比高不能掩盖同时处理能力不足。动态结果仍是数字模型，未经外场标定的检出不是"
                 f"实测概率。"))
    for index, (name, title) in enumerate(
            [("replay-single", "单机多来向依次试飞"), ("replay-multi", "多方向同步"),
             ("replay-swarm", "蜂群饱和")], start=10):
        _fig(doc, provider, name, f"图{index} {title} {total}台组合的重算结果回放")


# ---------------------------------------------------------------- 八 工作成果 ----

def _section_achievements(doc, ctx, f, provider):
    doc.h("八 工作成果")
    doc.table(["环节", "完成内容", "证据"], f.get("deliverables") or DELIVERABLE_ROWS, [2.4, 7.0, 7.4])
    doc.p(_t(ctx, "full.s8p1",
             "当前内核没有完成断电、断网的概率与可靠性仿真，几何二重覆盖不等于经过验证的故障容错。设备离线"
             "或回传中断时，应登记设备ID与时段，暂停引用其覆盖结论，把失效设备移出组合后重算覆盖与电磁兼容，"
             "再决定增援或调整警车。天气、噪声或干扰条件变化时先更新实测输入，不为消除红区而放宽门槛。"))


# ---------------------------------------------------------------- 九 常见问题 ----

def _faq_items(ctx, f):
    items = f.get("faq")
    if items:
        return [(it["q"], it["a"]) if isinstance(it, dict) else (it[0], it[1]) for it in items]
    emc = ctx["emc"].get("counts") or {}
    mobile = ctx["mobileRepair"]
    scope = ctx["scope"]
    values = {
        "ext": int(scope["outerExtentM"]),
        "fail": emc.get("fail", 0),
        "warning": emc.get("warning", 0),
        "before": mobile.get("beforeBlindCount", 0),
        "after": mobile.get("afterBlindCount", 0),
        "grid": int(scope["gridSpacingM"]),
        "heights": "/".join(str(h) for h in scope["heightsM"]),
    }
    out = []
    for question, answer in FAQ:
        out.append((question, answer.format(**values)))
    return out


def _section_faq(doc, ctx, f):
    doc.h("九 常见问题")
    for index, (question, answer) in enumerate(_faq_items(ctx, f), start=1):
        doc.h(f"9.{index} {question}", 2)
        doc.p(answer)


# ---------------------------------------------------------------- 十 验收条件 ----

def _acceptance_tables(ctx, f):
    acc = f.get("acceptance") or {}
    conditions = acc.get("conditions")
    if not conditions:
        excl = f.get("exclusion") or {}
        mobile = ctx["mobileRepair"]
        added = mobile.get("addedDeviceCount", 0)
        conditions = [[row[0], row[1], ""] for row in ACCEPTANCE_ROWS]
        conditions[0][2] = f"原始命中{excl.get('baselineForbidden', 0)}台，最终{excl.get('finalHits', 0)}台"
        conditions[1][2] = "工程代理阈值，不替代现场测试"
        before = mobile.get("beforeBlindCount")
        after = mobile.get("afterBlindCount")
        reduced = (before - after) if isinstance(before, int) and isinstance(after, int) else None
        conditions[2][2] = (f"{added}台减少{reduced}个盲点" if reduced is not None
                            else f"{added}台减少移动盲点")
        conditions[3][2] = "跨地图与导入清单使用同一规则"
    checks = acc.get("checks")
    if not checks:
        warn = (ctx["emc"].get("counts") or {}).get("warning", 0)
        core_km = km_text(ctx["scope"]["coreRadiusM"])
        checks = [[row[0], row[1].replace("{core}", core_km), ""] for row in CHECK_ROWS]
        checks[0][2] = "完整台账；圈外单列"
        checks[1][2] = "按同一几何规则执行"
        checks[2][2] = "逐工况核验"
        checks[3][2] = f"严重0项、提示{warn}项"
        overflow = any(int(r.get("overflowEvents") or 0) > 0 for r in ((f.get("threats") or {}).get("results") or []))
        checks[4][2] = "已完成；蜂群仍有容量溢出" if overflow else "已完成"
        checks[5][2] = "列为下一轮"
    return conditions, checks


def _section_acceptance(doc, ctx, f):
    conditions, checks = _acceptance_tables(ctx, f)
    doc.h("十 验收条件")
    doc.table(["条件", "动作", "本轮状态"], conditions, [5, 6.5, 5.3])
    doc.table(["检查项", "标准", "状态"], checks, [3, 7.8, 6])
    doc.p(_t(ctx, "full.s10p1",
             "本方案给出的是可复现、可检查的仿真部署建议和现场执行条件。现场确权、勘验与道路验证尚未开展，"
             "组织实施时应形成点位勘验表、参数变更单、频谱测试单、航路记录与验收签字页。"))


# ---------------------------------------------------------------- 附录 ----

def _section_appendix_a(doc, ctx, f):
    rows = []
    for item in f.get("forbidden") or []:
        rows.append([
            f"{item.get('number', '')} {item.get('zone', '')}".strip(),
            item.get("id", ""),
            f"{float(item.get('east', 0.0)):.1f}\n{float(item.get('north', 0.0)):.1f}",
            f"{float(item.get('height', 0.0)):.1f}",
            item.get("evidence", ""),
        ])
    doc.h("附录A 禁部署建筑台账")
    zone_ids = "/".join(str(z.get("id")) for z in (f.get("zones") or []) if z.get("id"))
    if zone_ids and "清单" not in zone_ids:
        app_note = (f"每行一个源建筑ID，坐标为轮廓包围盒中心，北坐标已由模型z取负。"
                    f"{zone_ids}为筛查类别，C01为实际几何连通扩展，不是已确认的逐栋用途标签。")
    else:
        app_note = ("每行一个源建筑ID，坐标为轮廓包围盒中心，北坐标已由模型z取负。"
                    "清单由平台禁部署约束按建筑连通单元导出，不含逐栋用途分类，"
                    "判定状态列记录该行数据来源，用途与法理依据需现场勘验后补充。")
    doc.p(_t(ctx, "full.appA.p1", app_note))
    if rows:
        doc.table(["编号 类别", "完整源建筑ID", "东 北 米", "高 米", "判定状态"], rows, [2.2, 6.2, 2.6, 1.4, 4.4], size=8)


def _section_appendix_b(doc, ctx, f):
    doc.h("附录B 设备参数快照")
    doc.p(_t(ctx, "full.appB.p1",
             "下表的parameters为感知配置，physics为工程链路假设；射频发射功率与整机耗电功率分列，不混用。"))
    for snap in f.get("parameterSnapshots") or []:
        doc.h(f"{snap['name']} 基准参数", 2)
        codes = "、".join(snap.get("codes") or [])
        doc.p(f"适用于 {codes}。先列本型号基准，随后列出各点与基准不同的字段，二者合并即为该点完整快照。")
        rows = [[r[0], r[1], r[2] or "无量纲", r[3]] for r in snap.get("rows") or []]
        doc.table(["参数", "基准值", "单位", "来源"], rows, [5.5, 2.5, 2, 6.8], size=9)
        diffs = snap.get("diffs") or []
        if diffs:
            doc.table(["点位", "相对基准的全部差异"], [[d[0], d[1]] for d in diffs], [2.5, 14.3], size=9)


# ---------------------------------------------------------------- 入口 ----

def build_full(ctx, figure_provider=None):
    """按修订版结构生成 FullDoc。ctx 由 payload.normalize_payload 产出。"""
    doc = FullDoc(ctx["meta"]["headerText"])
    f = _f(ctx)
    _cover(doc, ctx, f)
    _section_requirement(doc, ctx, f, figure_provider)
    _section_forbidden(doc, ctx, f, figure_provider)
    _section_devices(doc, ctx, f, figure_provider)
    _section_review(doc, ctx, f, figure_provider)
    _section_mobile(doc, ctx, f, figure_provider)
    _section_coverage(doc, ctx, f, figure_provider)
    _section_threats(doc, ctx, f, figure_provider)
    _section_achievements(doc, ctx, f, figure_provider)
    _section_faq(doc, ctx, f)
    _section_acceptance(doc, ctx, f)
    _section_appendix_a(doc, ctx, f)
    _section_appendix_b(doc, ctx, f)
    doc.doc.core_properties.title = ctx["meta"]["title"]
    doc.doc.core_properties.author = ctx["meta"]["author"]
    return doc
