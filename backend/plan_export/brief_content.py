"""仅用于精简版的五部分论文式正文；不得被完整版 manifest 或段落复用。"""
from __future__ import annotations

import math
import re
from collections import Counter
from datetime import datetime
from io import BytesIO

from docx.shared import Cm, Pt

from .builder import BriefDoc, CENTER, HEI, LEFT, SONG, set_font
from .convert import ConvertError

MISSING = "缺失"
SECTION_TITLES = (
    "一、部署方案概述",
    "二、装备部署详情",
    "三、关键点位展示",
    "四、方案可行性分析",
    "附件一 装备部署位置清单",
)
CONDITION_DEFINITIONS = (
    ("nominal", "理想基线情况"),
    ("silent", "无人机无线电静默"),
    ("interference", "环境电磁干扰"),
    ("weather", "气象与噪声干扰"),
)
TYPE_LABELS = {"radar": "雷达", "radio": "无线电侦测", "optical": "光电", "acoustic": "声学", "5g": "5G-A"}
TYPE_TASKS = {
    "radar": "全域搜索、航迹跟踪、距离／方位／俯仰测定",
    "radio": "频谱侦测、信号识别、测向与组网定位",
    "optical": "可见光／热成像复核、目标确认与定向跟踪",
    "acoustic": "声阵列测向、近距低空探测与遮挡补充",
    "5g": "通信感知一体化、低空连续覆盖与航迹接续",
}
EXPRESSION_MATRIX = {
    "deployment": {"fixed": "固定部署", "repair": "常规移动补盲", "daily": "有效日常调度"},
    "blind": {"zero": "当前工况无采样盲点", "partial": "仍保留未覆盖采样盲点", "missing": "盲点统计缺失"},
    "emc": {"pass": "通过", "degraded": "存在提示／降额", "fail": "未通过", "missing": "未评估"},
    "repair": {"covered": "当前采样盲点已消除", "partial": "部分补盲", "missing": "未启用"},
}


def _value(value):
    if value is None or value == "":
        return MISSING
    if isinstance(value, float) and math.isfinite(value):
        return f"{value:.2f}".rstrip("0").rstrip(".")
    return str(value)


def _number(value, digits=1):
    return MISSING if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) else f"{value:.{digits}f}"


def _integer(value):
    return MISSING if isinstance(value, bool) or not isinstance(value, int) else str(value)


def _percent(value):
    return MISSING if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value) else f"{value * 100:.1f}%"


def _percent_or_derived(metric, key, blind=False):
    value = metric.get(key)
    if value is not None:
        return _percent(value)
    total, covered = metric.get("total"), metric.get("covered")
    if blind and isinstance(total, int) and isinstance(covered, int) and total >= 0 and 0 <= covered <= total and total:
        return _percent((total - covered) / total)
    return MISSING


def _date(created_at):
    if not created_at:
        return MISSING
    try:
        parsed = datetime.fromisoformat(str(created_at).replace("Z", "+00:00"))
        return f"{parsed.year}年{parsed.month}月"
    except ValueError:
        return _value(created_at)


def _heading(doc, text):
    paragraph = doc.heading(text)
    paragraph.style = doc.doc.styles["Heading 1"]
    paragraph.paragraph_format.space_before = Pt(7 * doc.scale)
    paragraph.paragraph_format.space_after = Pt(3 * doc.scale)
    paragraph.paragraph_format.keep_with_next = True
    for run in paragraph.runs:
        set_font(run, HEI, 13 * doc.scale, True)
    return paragraph


def _subheading(doc, text):
    return doc.para(text, indent=False, bold=True, name=HEI, before=3, after=1, keep=True)


def _emc_key(emc):
    if not emc or not emc.get("verdict"):
        return "missing"
    return emc["verdict"] if emc["verdict"] in ("pass", "degraded", "fail") else "missing"


def _emc_text(ctx):
    emc = ctx.get("emc") or {}
    state = _emc_key(emc)
    if state == "missing":
        return "电磁兼容分析：当前运行未提供有效 EMC 评估，状态记为未评估；不得把缺少记录解释为零冲突或通过。设备组合变化后需重新校核。"
    counts = emc.get("counts") if isinstance(emc.get("counts"), dict) else {}
    fail = counts.get("fail") if isinstance(counts.get("fail"), int) else None
    warning = counts.get("warning") if isinstance(counts.get("warning"), int) else None
    conflicts = emc.get("conflicts") if isinstance(emc.get("conflicts"), list) else []
    remediation = emc.get("remediation") if isinstance(emc.get("remediation"), dict) else {}
    actions = remediation.get("actions") if isinstance(remediation.get("actions"), list) else []
    review = "已有提示复核记录" if remediation.get("warningReview") else "未记录单独提示复核"
    return (f"电磁兼容分析：当前设备组合校核结果为{EXPRESSION_MATRIX['emc'][state]}，严重冲突{_value(fail)}项、"
            f"提示／降额{_value(warning)}项，冲突明细{_integer(len(conflicts))}条。已执行处置动作{_integer(len(actions))}条，{review}。"
            "同频、邻频、接收机耦合和共址结果只代表当前工程代理模型；严重冲突未消除时不得宣称部署可行，未评估也不得写成零冲突。")


def _repair_result(repair):
    status, after = repair.get("status"), repair.get("afterBlindCount")
    if status == "covered" and after == 0:
        return EXPRESSION_MATRIX["repair"]["covered"]
    if status == "partial":
        return EXPRESSION_MATRIX["repair"]["partial"]
    if status == "covered":
        return "状态记录不一致"
    return _value(status)


def _repair_text(ctx):
    repair = ctx.get("mobileRepair") or {}
    if not repair:
        return "当前方案未启用常规移动补盲，不新增车载设备，也不把固定站结果描述成补盲成效。"
    before, after = repair.get("beforeBlindCount"), repair.get("afterBlindCount")
    added = repair.get("addedDeviceCount")
    result = _repair_result(repair)
    return (f"常规移动补盲在工况{_value(repair.get('conditionId'))}下记录启动前盲点{_value(before)}个、"
            f"新增车载设备{_value(added)}台、处理后盲点{_value(after)}个，状态为{result}。"
            "该结论只适用于本轮采样与工况，不延伸为连续空间无死角或日常道路可达证明。")


def _valid_daily(ctx):
    daily = ctx.get("daily")
    if not isinstance(daily, dict) or daily.get("status") not in ("scheduled", "partial"):
        return None
    vehicles = daily.get("vehicles")
    if daily.get("schema") != "fleet-schedule/1" or not isinstance(vehicles, list) or not vehicles:
        return None
    if daily.get("usedVehicleCount") != len(vehicles):
        return None
    if not all(isinstance(vehicle, dict) and isinstance(vehicle.get("events"), list) for vehicle in vehicles):
        return None
    return daily


def _clock(daily, seconds):
    if not isinstance(seconds, (int, float)) or not math.isfinite(seconds):
        return MISSING
    start = ((daily.get("parameters") or {}).get("startMinute"))
    if not isinstance(start, int):
        return MISSING
    total = start * 60 + seconds
    day = int(total // 86400)
    minute = int(total % 86400 // 60)
    return ("次日" if day else "") + f"{minute // 60:02d}:{minute % 60:02d}"


def _overview(ctx):
    brief, plan, settings = ctx["brief"], ctx["activePlan"], ctx["settings"]
    devices = brief["devices"]
    fixed = sum(not device["mobile"] for device in devices)
    mobile = len(devices) - fixed
    types = "、".join(f"{TYPE_LABELS.get(type_key, type_key)}{count}台"
                     for type_key, count in Counter(device["type"] for device in devices).items()) or MISSING
    heights = settings.get("heights") if isinstance(settings.get("heights"), list) else None
    height_text = "、".join(_number(value, 0) for value in heights) if heights else MISSING
    metric = plan["metric"]
    repair = ctx.get("mobileRepair") or {}
    repair_state = "未启用" if not repair else _repair_result(repair)
    first = (f"本报告针对{ctx['sceneName']}的当前方案「{plan['name']}」，共部署{len(devices)}台设备，其中固定{fixed}台、车载{mobile}台；"
             f"类型构成为{types}。当前核心半径{_number(brief['coreRadiusM'], 0)} m，网格间距{_number(settings.get('spacing'), 0)} m，"
             f"高度层{height_text} m，有效采样{_value(ctx['sampling'].get('count'))}个。当前工况全域覆盖率{_percent(metric.get('coverageRate'))}、"
             f"核心区覆盖率{_percent(metric.get('coreCoverageRate'))}，采样盲点{_value(ctx['blindspots'].get('count'))}个，"
             f"相对成本{_value(plan.get('cost'))}；常规补盲为{repair_state}，EMC 状态为{EXPRESSION_MATRIX['emc'][_emc_key(ctx.get('emc'))]}。")
    current_score = next((row.get("score") for row in ctx.get("planComparison", []) if row.get("id") == plan["id"]), None)
    threats = ctx.get("threats") or {}
    if threats:
        threat_parts = []
        for key, label in (("single", "单机单点"), ("multi", "多方向同步"), ("swarm", "蜂群饱和")):
            summary = threats.get(key)
            if isinstance(summary, dict):
                threat_parts.append(f"{label}平均检出{_percent(summary.get('meanDetectedFraction'))}")
        threat_text = "；".join(threat_parts) if threat_parts else "已运行项目缺少汇总指标"
    else:
        threat_text = "未评估"
    second = (f"对应赛题任务三，部署设计已落实当前核心目标周围的设备点位、类型组合、安装高程与姿态参数；覆盖推演以{_value(ctx['sampling'].get('count'))}个有效样本检查建筑夹缝、边角、贴楼和遮挡盲点。"
              f"多维择优采用本轮{len(ctx.get('planComparison') or [])}套方案的覆盖、盲区、成本和施工可行性记录，当前方案综合评分{_value(current_score)}；"
              f"多威胁鲁棒性记录为{threat_text}。电磁兼容部分按当前设备组合报告同频、互扰和共址校核结果，未运行或未提供的项目均如实标为未评估，不作超出模型证据的承诺。")
    return first, second


def overview_text(ctx):
    """公共入口：完整版复用精简版“部署方案概述”的生成逻辑与文字口径。"""
    return _overview(ctx)


def _add_table(doc, caption, rows, widths, aligns=None, size=None):
    doc.caption(caption, keep=True)
    table = doc.table(rows, widths, aligns=aligns, size=size * doc.scale if size is not None else None)
    if len(rows) <= 8:
        for row in table.rows[:-1]:
            for cell in row.cells:
                for paragraph in cell.paragraphs:
                    paragraph.paragraph_format.keep_with_next = True
    return table


def _equipment_section(ctx, doc):
    brief, settings = ctx["brief"], ctx["settings"]
    devices, core_radius = brief["devices"], brief["coreRadiusM"]
    daily = _valid_daily(ctx)
    _heading(doc, SECTION_TITLES[1])
    intro = (f"本节只读取当前方案「{ctx['activePlan']['name']}」的设备、点位、补盲和调度记录。分区域数量见表1，类型、型号与任务见表2，"
             f"常规可移动警车补盲见表3，即见表1、2、3；每台设备的编号、平面距离和局部坐标另见附件一。"
             f"{'当前存在有效日常部署，逐车排班追加为表4。' if daily else '当前没有有效日常部署排班，不混入历史或其它工况班次。'}"
             "所有数量均按设备实例计数，同型号多台不会被合并成一台。")
    doc.para(intro)
    inside = [device for device in devices if device["distance"] <= core_radius]
    outside = [device for device in devices if device["distance"] > core_radius]
    fixed = [device for device in devices if not device["mobile"]]
    mobile = [device for device in devices if device["mobile"]]
    forbidden_count = len(brief.get("forbiddenIds") or [])
    doc.para(f"表1以当前核心中心为基准，按水平距离是否大于{_number(core_radius, 0)} m 划分圈内与圈外。圈内{len(inside)}台、圈外{len(outside)}台；"
             f"固定{len(fixed)}台、车载{len(mobile)}台，总计{len(devices)}台。禁部署建筑记录{forbidden_count}栋，只影响部署合法性，仍作为遮挡体参与覆盖判断。"
             "分区只描述平面位置，不代表装备高度、施工许可或覆盖能力相同。")
    def zone_rows(items, label):
        return [label, str(sum(not item["mobile"] for item in items)), str(sum(item["mobile"] for item in items)), str(len(items))]
    _add_table(doc, "表1 分区域部署数量", [["区域", "固定", "车载", "合计"],
        zone_rows(inside, f"{core_radius / 1000:g}公里重点圈内"), zone_rows(outside, f"{core_radius / 1000:g}公里圈外"),
        zone_rows(devices, "合计")], [6.2, 3.4, 3.4, 3.4])

    grouped = {}
    for device in devices:
        key = (device["type"], device["name"])
        grouped.setdefault(key, []).append(device)
    mount_counts = Counter(device.get("mountKind") or "未标注" for device in devices)
    mount_names = {"roof": "屋顶", "facade": "立面", "ground": "地表", "未标注": "未标注"}
    mount_text = "、".join(f"{mount_names.get(key, key)}{value}台" for key, value in mount_counts.items())
    heights = settings.get("heights") if isinstance(settings.get("heights"), list) else None
    heights_text = "、".join(_number(value, 0) for value in heights) if heights else MISSING
    doc.para(f"表2按真实类型与型号分组，当前共有{len(grouped)}个类型／型号组合。安装表面记录为{mount_text}；"
             f"同一型号的固定与车载实例在部署方式列分别计数。主要任务依据设备观测量细化，雷达不只写“探测”，无线电、光电与声学也分别保留测向、成像复核和声阵列职责。"
             f"当前高度层为{heights_text} m，具体每台高程不在本表重复，统一见附件一。")
    type_rows = [["类型", "型号", "数量", "部署方式", "主要任务"]]
    for (type_key, model), items in grouped.items():
        fixed_count = sum(not item["mobile"] for item in items)
        mobile_count = len(items) - fixed_count
        mode = "、".join(part for part in (f"固定{fixed_count}" if fixed_count else "",
                                            f"车载{mobile_count}" if mobile_count else "") if part)
        type_rows.append([TYPE_LABELS.get(type_key, type_key), model, str(len(items)), mode,
                          TYPE_TASKS.get(type_key, "按当前型号登记任务；缺失时需补充装备资料")])
    _add_table(doc, "表2 装备类型、型号、数量与主要任务", type_rows, [2.1, 3.8, 1.3, 2.5, 6.8],
               aligns=[CENTER, LEFT, CENTER, CENTER, LEFT], size=8.5)

    repair = ctx.get("mobileRepair") or {}
    doc.para("表3只记录常规移动补盲，不与日常车辆时间调度混用。" + _repair_text(ctx) +
             (f"补盲工况为{_value(repair.get('conditionId'))}，新增设备的坐标和车载属性已并入附件一。"
              if repair else "因此表内数量和盲点差值均为空，不以零新增冒充已经执行搜索。"))
    repair_rows = [["补盲工况", "启动前盲点（个）", "新增警车（台）", "处理后盲点（个）", "结果"]]
    if repair:
        result = _repair_result(repair)
        repair_rows.append([_value(repair.get("conditionId")), _value(repair.get("beforeBlindCount")),
                            _value(repair.get("addedDeviceCount")), _value(repair.get("afterBlindCount")), result])
    else:
        repair_rows.append(["未启用", MISSING, MISSING, MISSING, "未运行"])
    _add_table(doc, "表3 可移动警车补盲详情", repair_rows, [3.0, 3.2, 3.0, 3.4, 3.6], size=8.5)

    if daily:
        parameters = daily.get("parameters") or {}
        doc.para(f"表4来自当前运行、方案与工况一致的有效日常调度，共使用{len(daily['vehicles'])}辆车，可用车辆{_value(daily.get('availableVehicleCount'))}辆，"
                 f"状态为{_value(daily.get('status'))}。排班按开始时分、停留与转移事件逐车展开；转移时间由当前几何距离和通用车速{_number(parameters.get('speedMps'), 3)} m/s 计算。"
                 "当前没有道路网实测或许可数据，路线只作排班几何代理，不能据此声称现实道路可达。")
        schedule_rows = [["车辆", "开始", "结束", "事件", "点位／去向", "服务盲点数"]]
        for vehicle in daily["vehicles"]:
            for event in vehicle["events"]:
                dwell = event.get("kind") == "dwell"
                target = event.get("siteId") if dwell else f"{_value(event.get('fromSiteId'))}→{_value(event.get('toSiteId'))}"
                blind_count = len(event.get("blindSampleIds") or []) if dwell else 0
                schedule_rows.append([vehicle.get("id") or MISSING, _clock(daily, event.get("startSecond")),
                                      _clock(daily, event.get("endSecond")), "停留" if dwell else "转移", _value(target), str(blind_count)])
        _add_table(doc, "表4 日常部署逐车排班", schedule_rows, [2.6, 1.6, 1.6, 1.4, 6.5, 2.4], size=8)


def _height_label(device):
    if device.get("heightM") is not None:
        return f"{float(device['heightM']):g}米高度层"
    heights = device.get("heights") or []
    return "、".join(f"{value:g}" for value in heights) + "米高度层" if heights else "高度缺失层"


def _coverage_section(ctx, doc):
    _heading(doc, SECTION_TITLES[2])
    pair = ctx["brief"]["pair"]
    devices = pair["devices"]
    details = []
    for index, device in enumerate(devices):
        other = devices[1 - index]
        relation = "圈内" if device["distance"] <= ctx["brief"]["coreRadiusM"] else "圈外"
        details.append(f"图{index + 1}设备{device['id']}（{device['name']}）位于核心{relation}，距核心{_number(device['distance'])} m，"
                       f"坐标东{_number(device['east'])}／北{_number(device['north'])}／高程{_number(device['up'])} m，"
                       f"承担{TYPE_TASKS.get(device['type'], '当前型号登记任务')}，逐高度实判覆盖{device['coveredCount']}/{device['sampleCount']}个采样；"
                       f"与{other['id']}类型不同，核心水平夹角{_number(pair['angleDeg'])}°")
    doc.para("；".join(details) + "。两图的连续径向边界与同口径掩膜均来自本设备真实实判，未覆盖和建筑遮挡如实留白，互不替代。", after=2)
    picture = doc.doc.add_paragraph()
    picture.alignment = CENTER
    picture.paragraph_format.first_line_indent = Pt(0)
    picture.paragraph_format.space_before = Pt(0)
    picture.paragraph_format.space_after = Pt(0)
    picture.paragraph_format.keep_with_next = True
    for device in devices:
        picture.add_run().add_picture(BytesIO(ctx["figures"][device["figureKey"]]), width=Cm(7.55 * doc.scale))
        if device is not devices[-1]:
            picture.add_run(" ")
    for index, device in enumerate(devices):
        caption = (f"图{index + 1} {device['name']}{_height_label(device)}连续辐射覆盖"
                   f"（含建筑遮挡，显示半径{device['radiusM'] / 1000:g}公里）；设备ID：{device['id']}")
        doc.caption(caption, before=1)


def _feasibility_section(ctx, doc, daily):
    _heading(doc, SECTION_TITLES[3])
    _subheading(doc, "（一）工况说明")
    doc.para("四种工况采用单机单点入侵的控制变量口径：核心目标、设备点位、类型组合、安装高度、覆盖角度、采样网格和其它输入保持不变，"
             "只改变当前工况对应的目标发射或环境变量。理想基线情况保留默认发射与环境；无人机无线电静默关闭目标无线电发射；"
             "环境电磁干扰只增加对应电磁环境压力；气象与噪声干扰只改变雨雾、能见度或声学噪声等记录参数。各工况数值直接来自当前 report，不套用参考样例。")
    lookup = {row.get("condition"): row for row in ctx.get("coverage", [])}
    rows = [["工况", "全域覆盖率", "核心区覆盖率", "盲区占比"]]
    for condition_id, label in CONDITION_DEFINITIONS:
        metric = lookup.get(condition_id) or {}
        rows.append([label, _percent_or_derived(metric, "coverageRate"),
                     _percent_or_derived(metric, "coreCoverageRate"), _percent_or_derived(metric, "blindRate", blind=True)])
    table_number = 5 if daily else 4
    _add_table(doc, f"表{table_number} 四种工况覆盖与盲区比较", rows, [5.0, 3.8, 3.8, 3.8])

    _subheading(doc, "（二）盲区分析")
    count = ctx["blindspots"].get("count")
    detail = ctx["brief"].get("blindspotDetail")
    if count == 0:
        blind_text = "当前工况无采样盲点；这仅说明本轮有效离散样本均被覆盖，不代表网格之间或未采样高度连续无死角。"
    elif count is None:
        blind_text = EXPRESSION_MATRIX["blind"]["missing"] + "，不能用覆盖率缺失推算零点或任意比例。"
    else:
        blind_text = f"当前工况仍有{count}个未覆盖采样盲点，需要结合建筑遮挡、点位几何和感知模型复核。"
    if isinstance(detail, dict) and isinstance((detail.get("stats") or {}).get("byCategory"), dict):
        names = {"gap": "楼栋夹缝", "corner": "建筑／围墙边角", "lowFacade": "低空贴楼", "shadow": "建筑背面阴影", "other": "其它几何原因"}
        categories = detail["stats"]["byCategory"]
        blind_text += "当前分类为" + "、".join(f"{names.get(key, key)}{_value(value)}个" for key, value in categories.items()) + "。"
    else:
        blind_text += "逐点分类明细缺失，不虚构各类别数量。"
    doc.para(blind_text)
    _subheading(doc, "（三）电磁兼容分析")
    doc.para(_emc_text(ctx))


def attachment_data(ctx, intro=None):
    """返回附件装备表的说明、行、列宽与字号；完整版直接复用同一口径。"""
    brief = ctx["brief"]
    if intro is None:
        intro = (
            f"附件一逐项列出当前方案{len(brief['devices'])}台设备，编号与正文图件及设备ID一一对应，"
            "型号后的“（车载）”表示该实例来自当前移动补盲或车载部署记录。"
            f"距核心为设备与当前核心中心的水平直线距离，核心半径为{_number(brief['coreRadiusM'], 0)} m；"
            "东向、北向坐标采用本次场景局部米制坐标，北向由场景 z 坐标取反得到。"
            "高程列读取设备传感器的实际上坐标，不混淆地表高程、建筑高度或海拔。"
            "车载点位的高程同样是传感器安装位置，不另套固定样例安装高度；固定与车载的施工许可和现场支承条件仍需复核。"
        )
    rows = [["编号", "型号", "距核心（m）", "东向坐标（m）", "北向坐标（m）", "高程（m）"]]
    for device in brief["devices"]:
        model = device["name"] + ("（车载）" if device["mobile"] else "")
        rows.append([device["code"], model, _number(device["distance"]), _number(device["east"]),
                     _number(device["north"]), _number(device["up"])])
    attachment_size = min(8.0, max(6.0, 10.0 - max(0, len(rows) - 10) * 0.08))
    return intro, rows, [1.4, 4.4, 2.4, 3.0, 3.0, 2.4], attachment_size


def _attachment(ctx, doc):
    _heading(doc, SECTION_TITLES[4])
    intro, rows, widths, attachment_size = attachment_data(ctx)
    doc.para(intro)
    doc.table(rows, widths, size=attachment_size * doc.scale)


def _module_marker(doc, module, index, part):
    name = module["activePlan"]["name"]
    return doc.para(f"方案模块{index + 1}：{name} · {part}", indent=False, size=10.5 * doc.scale,
                    bold=True, name=HEI, after=2, spacing=1.0, keep=True)


def render_brief(ctx):
    """每个勾选方案固定两页正文和一页附录，所有模块共用连续页码。"""
    modules = ctx.get("briefModules") or [ctx]
    if not 1 <= len(modules) <= 3:
        raise ConvertError("精简版必须包含 1–3 个方案模块")
    if any(not module.get("brief") or len(module["brief"]["pair"]["devices"]) != 2 for module in modules):
        raise ConvertError("精简版缺少经复核的两台设备覆盖图")
    doc = BriefDoc(scale=ctx.get("briefScale", 0.8))
    heading = doc.doc.styles["Heading 1"]
    heading.font.name = HEI
    heading.font.size = Pt(13 * doc.scale)
    heading.font.bold = True
    doc.footer_page_number()
    doc.doc.core_properties.title = ctx["pdfTitle"]
    for index, module in enumerate(modules):
        if index:
            doc.doc.add_page_break()
        if index == 0:
            doc.para(ctx["pdfTitle"], indent=False, align=CENTER, size=16 * doc.scale,
                     bold=True, name=HEI, after=3, spacing=1.0)
            doc.para("中国人民公安大学科研团队", indent=False, align=CENTER, size=10 * doc.scale, after=1, spacing=1.0)
            doc.para(_date(module["meta"].get("createdAt")), indent=False, align=CENTER, size=8.5 * doc.scale, after=3, spacing=1.0)
        _module_marker(doc, module, index, "正文1（概述与装备部署）")
        _heading(doc, SECTION_TITLES[0])
        for text in _overview(module):
            doc.para(text, after=2)
        _equipment_section(module, doc)

        doc.doc.add_page_break()
        _module_marker(doc, module, index, "正文2（真实覆盖与可行性）")
        _coverage_section(module, doc)
        _feasibility_section(module, doc, _valid_daily(module))

        doc.doc.add_page_break()
        _module_marker(doc, module, index, "附录")
        _attachment(module, doc)
    return doc.doc


def verify_brief_pdf(pdf, ctx):
    """逐物理页验证 3N 页、模块边界、图件、附件、标题和连续页脚。"""
    import pymupdf
    modules = ctx.get("briefModules") or [ctx]
    expected_pages = 3 * len(modules)

    def require(text, items, label):
        for item in items:
            if re.sub(r"\s+", "", str(item)) not in text:
                raise ConvertError(f"精简版{label}缺少必需文本：{item}")

    def ordered(text, items, label):
        positions = [text.find(re.sub(r"\s+", "", item)) for item in items]
        if any(position < 0 for position in positions) or positions != sorted(positions):
            raise ConvertError(f"精简版{label}内容顺序错误")

    with pymupdf.open(pdf) as document:
        if document.page_count != expected_pages:
            raise ConvertError(f"精简版应为 {expected_pages} 页（每方案三页），实际为 {document.page_count} 页")
        pages = [re.sub(r"\s+", "", page.get_text(sort=True)) for page in document]
        image_counts = [len(page.get_image_info()) for page in document]
        for index, page in enumerate(document):
            footer = re.sub(r"\s+", "", page.get_text(
                clip=(0, page.rect.height - 63, page.rect.width, page.rect.height), sort=True))
            if f"第{index + 1}页" not in footer:
                raise ConvertError(f"精简版第 {index + 1} 页缺少实际连续页脚“第{index + 1}页”")
        title = ctx.get("pdfTitle") or ""
        names = [module["activePlan"]["name"] for module in modules]
        expected_suffix = f"（{'、'.join(names)}）"
        if not title.endswith(expected_suffix):
            raise ConvertError("精简版内部标题末尾与所选方案名不一致")
        require(pages[0], [title], "首页")
        if "（精简版）" not in title:
            raise ConvertError("精简版标题缺少版本标识")

        for index, module in enumerate(modules):
            first, second, appendix = pages[3 * index:3 * index + 3]
            name = module["activePlan"]["name"]
            marker = f"方案模块{index + 1}：{name}"
            first_captions = ["表1 分区域部署数量", "表2 装备类型、型号、数量与主要任务", "表3 可移动警车补盲详情"]
            require(first, [marker, SECTION_TITLES[0], SECTION_TITLES[1], *_overview(module), *first_captions],
                    f"模块 {index + 1} 正文1")
            daily = _valid_daily(module)
            if daily:
                first_captions.append("表4 日常部署逐车排班")
            ordered(first, [marker, SECTION_TITLES[0], SECTION_TITLES[1], *first_captions], f"模块 {index + 1} 表序")
            if daily:
                require(first, ["表4 日常部署逐车排班"], f"模块 {index + 1} 正文1")
            elif "表4日常部署逐车排班" in first:
                raise ConvertError(f"精简版模块 {index + 1} 混入了其它方案的日常排班")
            require(second, [marker, SECTION_TITLES[2], SECTION_TITLES[3],
                             f"表{5 if daily else 4} 四种工况覆盖与盲区比较",
                             "（一）工况说明", "（二）盲区分析", "（三）电磁兼容分析"],
                    f"模块 {index + 1} 正文2")
            ordered(second, ["理想基线情况", "无人机无线电静默", "环境电磁干扰", "气象与噪声干扰"],
                    f"模块 {index + 1} 四工况")
            if image_counts[3 * index + 1] != 2:
                raise ConvertError(f"精简版模块 {index + 1} 正文2 应恰好包含两图，实际为 {image_counts[3 * index + 1]}")
            if image_counts[3 * index] or image_counts[3 * index + 2]:
                raise ConvertError(f"精简版模块 {index + 1} 的覆盖图溢出到正文1或附录")
            figure_captions = []
            for figure_index, device in enumerate(module["brief"]["pair"]["devices"], 1):
                caption = (f"图{figure_index}{device['name']}{_height_label(device)}连续辐射覆盖"
                           f"（含建筑遮挡，显示半径{device['radiusM'] / 1000:g}公里）；设备ID：{device['id']}")
                figure_captions.append(caption)
                require(second, [caption], f"模块 {index + 1} 图件")
            ordered(second, [marker, SECTION_TITLES[2], *figure_captions, SECTION_TITLES[3], "（一）工况说明",
                             f"表{5 if daily else 4} 四种工况覆盖与盲区比较", "（二）盲区分析", "（三）电磁兼容分析"],
                    f"模块 {index + 1} 正文2")
            require(appendix, [marker, SECTION_TITLES[4], "距核心（m）", "东向坐标（m）", "北向坐标（m）", "高程（m）"],
                    f"模块 {index + 1} 附录")
            for page_index, text in enumerate((first, second, appendix)):
                if not text:
                    raise ConvertError(f"精简版模块 {index + 1} 第 {page_index + 1} 页为空")
        joined = "".join(pages)
        if sum(image_counts) != 2 * len(modules):
            raise ConvertError("精简版实际图片总数与方案模块数不符")
        for forbidden in ("全部点位分布与关键点位标注", "关键点位及作用", "平台真实界面截图", "三维安装图"):
            if forbidden in joined:
                raise ConvertError(f"精简版仍包含已删除内容：{forbidden}")
    return expected_pages
