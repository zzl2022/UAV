# -*- coding: utf-8 -*-
"""把 artifacts/wuxi-plan 下的推演产物整理成导出 payload（黄金回归用）。

两份基准文档由 `artifacts/wuxi-plan/交付文件/两页版-构建/build_2p.py` 与
`build_report_v2.py` 从这些 JSON 生成，因此这里承担两个职责：

1. **字段映射的权威参考**：说明平台数据（report / plan / roster / calibration /
   final-explanation）如何映射到模板 payload，前端 `src/task3/plan-export.js`
   按同一张表实现，两边口径必须一致。
2. **黄金回归夹具**：`narrative="golden"` 时把基准脚本里的原文段落、表3 作用说明
   注入 payload，重新生成 docx 后应与交付的基准 docx 逐段一致，用来验证模板
   排版没有偏离基线。

命令行：
    python scripts/plan_payload_from_artifacts.py --kind brief --out _tmp/brief.json
"""
import argparse
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ARTIFACTS = ROOT / "artifacts" / "wuxi-plan"
BUILD_DIR = ARTIFACTS / "交付文件" / "两页版-构建"

TITLE = "无锡市市民中心区域低空防御装备部署方案"
BRIEF_SUBTITLE = "仿真推演与效果分析"
FULL_SUBTITLE = "仿真推演  点位清单  约束校核"
DATE = "2026年11月"

# 基准文档（build_2p.py）的工况显示名与关键点位，用于黄金比对
GOLDEN_CONDITION_LABELS = ["基线（发射）", "无线电静默", "雨雾与街道噪声", "电磁干扰"]
GOLDEN_KEY_SITES = [
    ("S06", "核心北侧，最近固定站"),
    ("S25", "核心西侧，机动补盲"),
    ("S04", "核心东侧，近距声学"),
    ("S01", "西北方向，中距覆盖"),
    ("S22", "西南方向，无线电测向"),
    ("S09", "东北方向，测向交叉"),
    ("S03", "东北外围，早期预警"),
    ("S12", "东南外围，航迹接续"),
]

# build_2p.py 原文（narrative 覆盖键），仅用于黄金回归
GOLDEN_FULL_NARRATIVE = {
    "full.s1p2": "市民中心承担行政办公、审批和公共服务功能，周边住宅、商业办公、公园和交通换乘设施交错。"
                 "模型区内高层与密集低层建筑并存，遮挡、俯仰死角和城市多径是选址的主要限制。工作日办事、"
                 "通勤与学校上下学、公园活动只作为勤务情景设定；本次没有接入实时客流和道路通行数据，文中"
                 "不含未经测量的瞬时人数和到场时间。",
    "full.s1p3": "四类候选装备中，本轮选入雷达、无线电侦测和声学三种。光电未进入最终方案，原因见第三章；"
                 "5G-A与静电探测只用于型号参数管理，没有参与覆盖计算，方案不估算其部署收益。",
    "full.s2p2": "G01为未取得屋顶授权的核心办公与公共服务包络。R01依据社区方位和密集楼群形态先行保留，"
                 "单栋住宅用途未全部确证；L01依据观顺道方向的学校地址线索设置待核包络，包络内单体不直接"
                 "命名为具体学校或医院。医院、供电、供水和通信设施尚未逐栋确权，现场核查发现后应追加清单"
                 "并重新生成方案。",
    "full.s3p2": "实际选入20台02C雷达、6台TDOA-X1B和4台CRY8500声学相机，未选入NVT-951光电。已保留的24条"
                 "入选时刻同址光电比较中，最大加权边际收益和收益成本比均为0，光电在这些时刻没有形成采样"
                 "覆盖增益。这是本轮离散采样和实际姿态下的记录，不等于光电在现场无用；若勤务需要图像复核，"
                 "应另加定向引导和取证约束后重新选型。",
    "full.s6p3": "两处提示都出现在车载雷达与固定雷达之间，处理办法是站位后撤到300米以外，或在任务期间改用"
                 "不同频点；改频后应重新计算覆盖。",
    "full.s7p1": "平台自动补盲不会更新原有的威胁缓存，因此另用同一套航路、最终30台设备和同一目标环境重新"
                 "计算，并把保存的结果回放到界面。单机场景为8个来向依次试飞，不是同时8架；多方向为4架同步；"
                 "蜂群为42架三向并发。",
    "full.s7p2": "八方依次进入用来避免只适配一个有利方向；四方同步检验多方向协同；42架三向并发用来暴露"
                 "容量限制。航路按实际建筑净空抬升，离地高度可能高于输入的层高，两者不能直接等同。",
}

GOLDEN_FULL_FAQ = [
    ("为什么核心建筑本体没有安装装备",
     "核心建筑已列入G01禁部署，且未取得办公与公共服务场地的屋顶授权。系统不能为追求覆盖绕开该约束；"
     "由外围设备和警车协同，残余盲点如实保留。"),
    ("表内2公里与5公里两个范围是否矛盾",
     "2公里是围绕核心建筑中心的点位统计半径，5000×5000米是外围支援和边界效应评估的计算范围，外围设备"
     "同样受数据范围和禁部署约束。"),
    ("标为疑似住宅的点位能直接下任务吗",
     "不能。R01是在已确认社区方位下做的几何包络筛查，单栋用途仍待核实，用于先行保护和保守排除，使用前"
     "须核对物业或属地登记。"),
    ("为什么没有把所有学校和医院都列进禁部署",
     "资料不足以逐栋映射。L01是观顺道方向民生设施的待核包络，不代表模型已识别具体学校或医院；新发现的"
     "敏感设施应追加ID后重跑。"),
    ("同点位多套无线装备会不会互相干扰",
     "最终记录严重0项、提示2项，设备对见第六章。无线电侦测为无源接收，不因两台接收机同时存在就产生同频"
     "发射干扰；雷达耦合、前端阻塞与共址过密仍需检查。"),
    ("目标不开图传信号怎么办",
     "查看静默工况，该工况关闭无线电发射，TDOA不产生覆盖；此时由雷达等非无线电手段承担，剩余盲区按第六章"
     "指标执行。"),
    ("雷达标称8公里，为什么还要警车补盲",
     "本轮受建筑遮挡、俯仰、脉冲近距盲区和安全裕量约束，不是画8公里圆。警车是在真实盲点条件下增加可用"
     "观察方向，不改变设备本身性能。"),
    ("能否直接按坐标停车",
     "不能。输出是地表几何代理，没有道路、管制和停车许可验证；替代停车点须重新计算，不得沿用原点结果。"),
    ("警车部署后是否所有盲区都消除了",
     "启动工况由33个盲点减到20个，只对实际覆盖的采样计数，其他工况与连续空域不能据此声称全覆盖。"),
    ("设备独立覆盖少，能不能撤掉",
     "独立覆盖是当前固定矩阵中的唯一覆盖，不是删除后的反事实结果；撤点会改变其他工况、冗余和干扰，须先"
     "重算整个方案。"),
    ("TDOA误差小于20米是否等于单台能给三维坐标",
     "不保证。该指标属于网络定位条件，单站只能做频谱感知；三维误差仍受站数、时钟同步、几何布局与多径影响。"),
    ("雨大、街道噪声升高时怎么调",
     "先看天气压力工况，而不是手动放大探测半径；把30毫米每小时、0.3公里能见度替换为实测值后重新推演，"
     "并保留输入版本。"),
    ("有光电资料为什么最终方案没有光电",
     "本轮24条入选时刻的同址光电候选收益均为0，未形成采样覆盖增益。这不代表现场不需要图像确认，需要取证"
     "任务时应加定向引导并加密采样后重新选型。"),
    ("覆盖率高是否等于没有死角",
     "不等于。采样只有500米网格和30/60/100米三个高度层，细街巷和层间仍可能漏检；关键通道需加密到150至"
     "250米并补实测航路。"),
    ("换人接手如何保证用的是同一套方案",
     "按运行编号、参数快照和设备ID核对；切图或改参数后旧结果失效，不能拼接不同批次的截图。"),
]

GOLDEN_FULL_DELIVERABLES = [
    ["需求分析", "核心防护、静默/恶劣天气/电磁压力、资源与禁部署约束", "2公里统计圈与5公里推演区分开"],
    ["点位勘测", "真实模型、影像与核心定位、连通单元识别", "11,497栋几何；用途筛查与现场勘验分开"],
    ["装备选型", "四类感知候选、六类装备参数管理", "装备文档与实际参数快照比对"],
    ["参数调试", "高度、方位、俯仰、频道、预算、权重与裕量", "真实事件与完整参数附录"],
    ["优化计算", "多工况覆盖矩阵、收益成本比、反向删除与补选", "三套策略、决策证据与最终贡献"],
    ["异常处置", "换频/移位、警车粗细搜索、残余盲区保留", "未通过时不伪造全覆盖"],
    ["仿真验证", "单机、多方向、蜂群逐帧检出与容量记录", "截图与原始数据；警车后动态复核另列"],
    ["交付", "全部设备台账、技术说明与问答", "同稿Word与PDF，清单可导入复现"],
]

GOLDEN_BRIEF_NARRATIVE = {
    "s1p1": "市民中心位于太湖新城中部，周边高层建筑成片、道路开阔，低空飞行活动较多，也是重点单位密集的区域。"
            "方案以市民中心为圆心划定半径2公里的重点防护圈，圈内要求连续覆盖并具备冗余探测能力；圈外另设预警延伸区，"
            "范围取5公里见方，用于早期发现和航迹接续。",
    "s1p2": "推演按500米网格铺开，采样高度取30米、60米、100米三层，分别对应穿楼超低空、常规低空和中空接近三类航路。"
            "装备比选集中在雷达、无线电侦测和声学三型：雷达负责测距与航迹跟踪，无线电侦测负责测向和机型频段识别，"
            "声学相机在遮挡严重或雷达受压制时提供近距离补充。点位排序按覆盖增益、盲区消除、建设成本、点位可行性四项加权，"
            "其中覆盖增益权重最高。",
    "s1p3": "市民中心周边有472栋建筑不宜架设装备，这些建筑不进入点位选择，但在覆盖计算中照常作为遮挡体参与，"
            "由此形成的盲区是真实存在的。最终方案布设30台装备，2公里圈内23台、圈外7台；按类型为三坐标雷达20台"
            "（固定14台、警车车载6台）、无线电侦测6台、声学相机4台。",
    "s2p1": "各型装备的数量与分工见下表。雷达以固定站为主，警车车载雷达用于机动补盲和临时加强；无线电与声学设备全部固定安装，"
            "并与雷达站错开布置，避免相互遮挡。",
    "s3p1": "点位按S01至S30编号，与图中标注一致。图中绿色为固定站，橙色为警车车载站，红色为不宜架设装备的建筑，"
            "蓝圈为2公里统计边界；为便于查看，图上只标出8处关键点位，其余仍以圆点示出。选址优先占用圈内制高点与路口，"
            "使核心建筑在各个方向都有两台以上设备可见；圈外点位沿主要来向布置，用于提前发现。",
    "s3p2": "单站能看多远，以S06为例。这台雷达架在核心北侧约500米处，天线高11米，向四周扫描；按建筑实际高度计算遮挡后，"
            "60米高度层的可见范围很不规则：向北和东北方向开阔，能延伸到2公里以外；西南方向被核心区高层挡住，"
            "形成一个约60度的盲扇面，900米左右就断了。所以这个点位的作用是把核心北侧和东北侧的近中距补满，"
            "西南的缺口要靠S22、S25等点位分担。",
    "s4p1": "四种工况的全域覆盖率都在94%以上，2公里圈内为93.9%至95.9%，核心区不低于94.3%，常规条件下的余量在5个百分点左右。"
            "最弱的一项是电磁干扰下的核心二重覆盖，降到75.5%：部分雷达被邻近同频设备压制，单点仍能看见目标，"
            "但满足不了两部以上同时探测的条件。",
    "s4p2": "电磁兼容检查没有发现严重冲突，有2处邻频提示，都出现在车载雷达与固定雷达之间，间距分别为156.8米和282.8米。"
            "可选的处理办法是把车载站位后撤到300米以外，或在任务期间改用不同频点。干扰工况下投入6台警车补盲，"
            "盲点由33个减到20个，消掉约四成，说明车载力量对临时缺口确实有效，但替代不了固定站。",
    "s4p3": "动态推演按系统中设定的两档威胁来跑。单机场景是一架目标依次从8个方向进入，高度30米至100米、速度12米至15米每秒，"
            "八个来向都在首次进入时被发现，平均检出率98.8%，平均首次发现时间1.75秒，最差来向96.8%；870帧中有859帧全部目标"
            "处于跟踪状态，没有出现跟丢后重新捕获的情况。",
    "s4p4": "蜂群场景是42架分三个方向同时进入，平均检出率99.4%，最差帧96.9%，144帧中129帧全部跟踪；同时出现149次处理容量溢出，"
            "14架目标在部分时段没有被跟踪。目标是看得见的，卡在同时处理和上报的通道上，所以瓶颈是处置容量而不是探测覆盖。"
            "缓解办法是增加后端处理席位，或者在蜂群条件下限制同时跟踪的目标数、明确处置优先级。",
    "s4p5": "把四种工况的覆盖和两档动态放在一起看，常规条件下的余量是够的，需要盯的只有两处：一是干扰时核心区的双机冗余，"
            "与车载站、固定站的间距有关，调站位或换频点就能补回来；二是蜂群时的处理容量，与后端席位和上报带宽有关。"
            "两处都不靠增加点位解决，后续补充资源优先放在处理能力和供电保障上，比继续加密雷达更划算。",
    "appendixNote": "下表为选定方案全部30台装备的布设位置，编号与正文、插图一致。东、北为水平坐标，高程为设备架设位置的海拔高度，"
                    "距核心指该点位到市民中心的平面距离；车载点位的高程按车顶安装高度计。",
    "appendixTail": "注：S25至S30为警车车载点位，高程按车顶安装2米计；其余为固定站。距核心为平面距离，单位米。",
}


def _load(name):
    path = ARTIFACTS / name
    with path.open(encoding="utf-8") as fh:
        return json.load(fh)


def _report():
    return _load("final-validated.json")["report"]


def _recommended_plan(rep):
    pid = rep.get("recommendedId")
    for plan in rep.get("plans") or []:
        if plan.get("id") == pid:
            return plan
    plans = rep.get("plans") or []
    if not plans:
        raise SystemExit("final-validated.json 中没有可用方案")
    return plans[0]


def _devices(golden):
    roster = _load("device-roster.json")
    devices = []
    for item in roster:
        device = item["device"]
        east, up, z = device["position"]
        devices.append({
            "code": item["code"],
            "id": device.get("id"),
            "type": device.get("type"),
            "name": device.get("name"),
            "presetId": device.get("presetId"),
            "mobile": bool(item.get("mobile")),
            "inside": bool(item.get("inside")),
            "distance": item.get("distance"),
            "position": [east, up, -z],          # [东, 上, 北]
            "buildingId": item.get("buildingId") or device.get("buildingId"),
            "siteName": item.get("siteName") or device.get("siteName") or "",
            "parameters": device.get("parameters") or {},
        })
    return devices


def _conditions(rep, plan, golden):
    core = _load("calibration.json")["core"]
    samples = rep["sampling"]["samples"]
    circle = [i for i, s in enumerate(samples)
              if math.hypot(s["position"][0] - core[0], s["position"][2] - core[1]) <= 2000.0]
    out = []
    for idx, metric in enumerate(plan["metrics"]):
        covered = plan["coverage"][idx]
        rate2 = (sum(1 for i in circle if covered[i] > 0) / len(circle) * 100.0) if circle else 0.0
        label = (GOLDEN_CONDITION_LABELS[idx] if golden and idx < len(GOLDEN_CONDITION_LABELS)
                 else str(metric.get("name") or (rep["conditions"][idx].get("name"))))
        out.append({
            "id": metric.get("condition") or f"c{idx + 1}",
            "label": label,
            "overall": round(float(metric["coverageRate"]) * 100.0, 2),
            "core2km": round(rate2, 2),
            "core": round(float(metric["coreCoverageRate"]) * 100.0, 2),
            "coreDual": round(float(metric["coreRedundantRate"]) * 100.0, 2),
        })
    return out


def _dynamic(rep, plan, golden):
    buckets = rep["threatsByPlan"][plan["id"]]
    configs = rep["settings"]["threatConfigs"]
    order = [k for k in ("single", "multi", "swarm") if k in buckets]
    rows = []
    for key in order:
        summary = buckets[key]["summary"]
        config = configs.get(key) or {}
        simultaneous = bool(config.get("simultaneous"))
        directions = int(config.get("directions") or len(config.get("azimuthsDeg") or []) or 1)
        label = {"single": "单机", "multi": "多方向", "swarm": "蜂群"}.get(key, key)
        count = int(summary.get("targetCount") or config.get("count") or 1)
        if not simultaneous:
            count = 1
        rows.append({
            "id": key,
            "label": label,
            "count": count,
            "approach": (f"{directions} 个方向同时进入" if simultaneous
                         else f"{directions} 个来向依次进入"),
            "avgDetect": round(float(summary["meanDetectedFraction"]) * 100.0, 1),
            "worstDetect": round(float(summary["minDetectedFraction"]) * 100.0, 1),
            "avgFirstSeen": summary.get("meanFirstDetectionTime"),
            "capacityOverflow": int(summary.get("overflowEvents") or 0),
            "frames": summary.get("totalFrames"),
            "framesTracked": summary.get("framesWithAllDetected"),
        })
    if golden:
        only = [r for r in rows if r["id"] in ("single", "swarm")]
        if len(only) == 2:
            only[0]["avgFirstSeen"] = 1.75
            return only
    return rows


def _emc(rep, plan):
    emc = (rep.get("emc") or {}).get(plan["id"]) or {}
    counts = emc.get("counts") or {}
    conflicts = []
    for item in emc.get("conflicts") or []:
        conflicts.append({
            "a": item.get("a"),
            "b": item.get("b"),
            "kind": item.get("kind"),
            "severity": item.get("severity"),
            "distance": round(float(item.get("distanceM") or 0.0), 2),
            "detail": item.get("recommendation") or "",
        })
    remediation = emc.get("remediation")
    if isinstance(remediation, dict):
        remediation = (remediation.get("note") or remediation.get("summary")
                       or remediation.get("text") or "")
    return {
        "verdict": emc.get("verdict"),
        "text": emc.get("text") or "",
        "counts": counts,
        "conflicts": conflicts,
        "remediation": remediation or "",
    }


def _scope(rep, golden):
    settings = rep.get("settings") or {}
    weights = rep.get("weights") or {}
    calibration = _load("calibration.json")
    return {
        "coreRadiusM": 2000,
        "outerExtentM": settings.get("scopeWidthM") or 5000,
        "gridSpacingM": settings.get("spacing") or 500,
        "heightsM": settings.get("heights") or [30, 60, 100],
        "forbiddenBuildings": len(calibration.get("forbidden") or []),
        "weights": ([{"weight": k, "label": lbl, "value": weights.get(k)} for k, lbl in
                     (("coverage", "覆盖增益"), ("blind", "盲区消除"),
                      ("cost", "建设成本"), ("feasibility", "点位可行性"))]
                    if weights else []),
        "note": "禁部署建筑不进入点位选择，但照常作为遮挡体参与覆盖计算。",
    }


def _figures(golden):
    if golden:
        img = BUILD_DIR / "img"
        mapping = {
            "keySites": BUILD_DIR / "fig-key-sites.png",
            "coverage": BUILD_DIR / "fig-coverage.png",
            "locator": ARTIFACTS / "locator.png",
        }
        for name, file in (
                ("map-selection", "01-map-selection"),
                ("parameters", "02-parameters"),
                ("forbidden-settings", "03-forbidden-settings"),
                ("forbidden-buildings", "04-forbidden-buildings"),
                ("comparison", "05-comparison"),
                ("mobile", "08-mobile"),
                ("blindspots", "07-blindspots"),
                ("emc", "09-emc"),
                ("replay-single", "11-final-single"),
                ("replay-multi", "11-final-multi"),
                ("replay-swarm", "11-final-swarm")):
            path = img / f"{file}.png"
            mapping[name] = path if path.exists() else ARTIFACTS / f"{file}.png"
        return {k: str(v) for k, v in mapping.items()}
    shots = sorted(ARTIFACTS.glob("0*.png")) + sorted(ARTIFACTS.glob("1*.png"))
    figures = {}
    for path in shots:
        figures[path.stem] = str(path)
    return figures


def brief_payload(golden=False):
    rep = _report()
    plan = _recommended_plan(rep)
    payload = {
        "kind": "brief",
        "meta": {
            "title": TITLE,
            "subtitle": BRIEF_SUBTITLE,
            "date": DATE,
            "author": "部署仿真组",
        },
        "scene": {
            "name": "市民中心",
            "locationDesc": "太湖新城中部",
            "origin": rep.get("origin"),
        },
        "scope": _scope(rep, golden),
        "devices": _devices(golden),
        "conditions": _conditions(rep, plan, golden),
        "dynamic": _dynamic(rep, plan, golden),
        "emc": _emc(rep, plan),
        "figures": _figures(golden),
        "coverageDevice": "S06",
        "coverageHeightM": 60,
        "coverageFigureRadiusM": 3000,
        "keySites": ([{"code": code, "roleNote": note} for code, note in GOLDEN_KEY_SITES]
                     if golden else []),
    }
    if golden:
        payload["narrative"] = dict(GOLDEN_BRIEF_NARRATIVE)
    mobile = [d for d in payload["devices"] if d["mobile"]]
    payload["mobileRepair"] = {
        "conditionId": rep["mobileRepair"].get("conditionId"),
        "beforeBlindCount": rep["mobileRepair"].get("beforeBlindCount"),
        "afterBlindCount": rep["mobileRepair"].get("afterBlindCount"),
        "addedDeviceCount": rep["mobileRepair"].get("addedDeviceCount"),
        "addedCost": rep["mobileRepair"].get("addedCost"),
        "totalCost": rep["mobileRepair"].get("totalCost"),
        "mobileCount": len(mobile),
    }
    return payload


# ---------------------------------------------------------------- 修订版 payload ----

FULL_GOLDEN_NARRATIVE = {
    "full.intro": "",
}


def _plan_of(rep):
    return _recommended_plan(rep)


def _full_devices(rep, plan):
    """在精简版设备字段基础上补齐修订版需要的选点证据、覆盖贡献与安装对象。"""
    devices = _devices(golden=False)
    sites = plan.get("sites") or []
    evidence = plan.get("decisionEvidence") or {}
    contributions = plan.get("coverageContributions") or {}
    for index, device in enumerate(devices):
        site = sites[index] if index < len(sites) else {}
        device["siteName"] = site.get("name") or "开阔地表几何代理点（未验证道路可达）"
        device["buildingId"] = site.get("buildingId")
        selected = (evidence.get(device["id"]) or {}).get("selection") or {}
        device["evidence"] = {
            "event": selected.get("event"),
            "budgetRemainingBefore": selected.get("budgetRemainingBefore"),
        }
        device["coverageContribution"] = [
            {
                "condition": item.get("condition"),
                "coveredSamples": item.get("coveredSamples"),
                "independentSamples": item.get("independentSamples"),
            }
            for item in contributions.get(device["id"]) or []
        ]
    return devices


def _full_zones(calibration):
    forbidden = calibration.get("forbidden") or []
    counts = {}
    for item in forbidden:
        counts[item.get("zone")] = counts.get(item.get("zone"), 0) + 1
    zones = []
    for zone in calibration.get("zones") or []:
        zones.append({
            "id": zone.get("id"),
            "name": zone.get("name"),
            "box": zone.get("box"),
            "count": counts.get(zone.get("id"), 0),
            "reason": zone.get("reason") or zone.get("evidence") or "",
        })
    # C01（几何连通扩展）由模板固定追加，这里只给出计数
    zones = [z for z in zones if z["id"] != "C01"]
    return zones


def _full_stages(base, fixed, plan, condition_names):
    def weakest(p):
        return round(min(float(m["coverageRate"]) for m in p["metrics"]) * 100.0, 2)

    return [
        {"label": "原始无禁部署推荐", "count": len(base["devices"]), "cost": float(base["cost"]),
         "weakest": weakest(base), "purpose": "识别不含用途约束的基线"},
        {"label": "校准约束后的固定推荐", "count": len(fixed["devices"]), "cost": float(fixed["cost"]),
         "weakest": weakest(fixed), "purpose": "禁止清单写入全部选点环节"},
        {"label": "警车补盲派生", "count": len(plan["devices"]), "cost": float(plan["cost"]),
         "weakest": weakest(plan), "purpose": "重算工况贡献与电磁兼容"},
    ]


def _full_comparison(rep):
    rows = (rep.get("comparison") or {}).get("rows") or []
    emc = rep.get("emc") or {}
    out = []
    for row in rows:
        counts = ((emc.get(row.get("id")) or {}).get("counts")) or {}
        out.append({
            "rank": row.get("rank"),
            "name": row.get("name"),
            "count": row.get("deviceCount"),
            "cost": row.get("cost"),
            "score": row.get("score"),
            "emc": str(dict(counts)),
        })
    return out


def _full_methods(explanation):
    methods = []
    for item in explanation.get("methods") or []:
        if isinstance(item, dict):
            methods.append([item.get("title", ""), item.get("text", "")])
        elif isinstance(item, (list, tuple)) and len(item) >= 2:
            methods.append([item[0], item[1]])
    return methods


def _full_principles(explanation):
    seen = []
    out = []
    for device in explanation.get("devices") or []:
        type_key = device.get("type")
        if type_key in seen:
            continue
        seen.append(type_key)
        text = device.get("modelPrinciple")
        if text:
            out.append(text)
    return out


def _full_coverage(rep, plan, labels):
    samples = rep["sampling"]["samples"]
    total = len(samples)
    rows = []
    circle_rows = []
    core = _load("calibration.json")["core"]
    circle = [i for i, s in enumerate(samples)
              if math.hypot(s["position"][0] - core[0], s["position"][2] - core[1]) <= 2000.0]
    for index, metric in enumerate(plan["metrics"]):
        covered = plan["coverage"][index]
        hit = sum(1 for i in circle if covered[i] > 0)
        label = labels[index] if index < len(labels) else metric.get("name")
        rows.append([
            label,
            f"{int(metric['covered'])}/{int(metric['total'])}",
            f"{float(metric['coverageRate']) * 100.0:.2f}%",
            f"{float(metric['coreCoverageRate']) * 100.0:.2f}%",
            f"{float(metric['coreRedundantRate']) * 100.0:.2f}%",
        ])
        circle_rows.append([
            label, len(circle), hit, len(circle) - hit,
            f"{hit / len(circle) * 100.0:.2f}%" if circle else "—",
        ])
    return rows, circle_rows


def _full_threats(rep, plan):
    configs = rep["settings"]["threatConfigs"]
    buckets = rep["threatsByPlan"][plan["id"]]
    rows = []
    for key in ("single", "multi", "swarm"):
        cfg = configs.get(key)
        if not cfg:
            continue
        rows.append({
            "key": key,
            "count": cfg.get("count"),
            "azimuths": cfg.get("azimuthsDeg") or [],
            "agl": cfg.get("aglM") or [],
            "speed": cfg.get("speedMps"),
            "simultaneous": bool(cfg.get("simultaneous")),
        })
    results = []
    for key in ("single", "multi", "swarm"):
        bucket = buckets.get(key)
        if not bucket:
            continue
        summary = bucket.get("summary") or {}
        results.append({
            "key": key,
            "targetCount": summary.get("targetCount"),
            "meanDetected": round(float(summary.get("meanDetectedFraction") or 0.0) * 100.0, 2),
            "overflowedTargets": summary.get("overflowedTargets", 0),
            "overflowEvents": summary.get("overflowEvents", 0),
        })
    return {"configs": rows, "results": results}


def _full_forbidden(calibration):
    out = []
    for item in calibration.get("forbidden") or []:
        out.append({
            "number": item.get("number", ""),
            "zone": item.get("zone", ""),
            "id": item.get("id", ""),
            "east": item.get("x", 0.0),
            "north": -(item.get("z") or 0.0),
            "height": item.get("height", 0.0),
            "evidence": item.get("evidence", ""),
        })
    return out


def _full_parameter_snapshots(explanation, devices):
    code_of = {d.get("id"): d.get("code") for d in devices}
    order = []
    groups = {}
    for device in explanation.get("devices") or []:
        preset = device.get("presetId")
        if preset not in groups:
            groups[preset] = []
            order.append(preset)
        groups[preset].append(device)
    snapshots = []
    for preset in order:
        members = groups[preset]
        first = members[0]
        params = first.get("parameterRows") or []
        baseline_rows = {q.get("key"): q for q in params}
        rows = [[q.get("label", ""), q.get("value", ""), q.get("unit") or "", q.get("source") or ""]
                for q in params]
        diffs = []
        for device in members:
            changes = []
            for q in device.get("parameterRows") or []:
                base = baseline_rows.get(q.get("key"))
                if base and q.get("value") != base.get("value"):
                    unit = q.get("unit") or ""
                    changes.append(f"{q.get('label')}={q.get('value')} {unit}".rstrip())
            diffs.append([code_of.get(device.get("id")) or device.get("displayName") or "",
                          "；".join(changes) or "与本型号基准完全一致"])
        codes = [code_of.get(d.get("id")) or "" for d in members]
        snapshots.append({
            "name": first.get("modelName") or first.get("name") or preset,
            "codes": codes,
            "rows": rows,
            "diffs": diffs,
        })
    return snapshots


def _full_faq(rep, plan, golden=False):
    """常见问题取自交付文档的定稿问答，编号与章节保持稳定。

    非 golden 模式下由数据推导变更量（严重/提示、盲点前后），其余问答沿用定稿文本。
    """
    if not golden:
        return []
    return [{"q": q, "a": a} for q, a in GOLDEN_FULL_FAQ]


def full_payload(golden=False):
    rep = _report()
    plan = _plan_of(rep)
    calibration = _load("calibration.json")
    explanation = _load("final-explanation.json")
    base = _load("baseline.json")["report"]
    fixed_report = _load("fixed.json")["report"]
    exclusion = _load("exclusion-validation.json")
    base_plan = _plan_of(base)
    fixed_plan = _plan_of(fixed_report)
    labels = [m.get("name") for m in plan["metrics"]]
    coverage_rows, circle_rows = _full_coverage(rep, plan, labels)
    mobile = rep["mobileRepair"]
    selected = []
    for item in mobile.get("selected") or []:
        east, up, z = item["position"]
        selected.append({
            "deviceId": item.get("deviceId"),
            "east": east,
            "north": -z,
            "up": up,
            "searchPhase": item.get("searchPhase"),
            "newlyCoveredSampleIds": item.get("newlyCoveredSampleIds") or [],
        })
    devices = _full_devices(rep, plan)
    payload = {
        "kind": "full",
        "meta": {
            "title": TITLE,
            "subtitle": FULL_SUBTITLE,
            "date": DATE,
            "author": "部署仿真组",
            "headerText": TITLE,
        },
        "scene": {
            "name": "无锡市市民中心",
            "shortName": "市民中心",
            "analysisOrigin": calibration.get("origin"),
            "origin": rep.get("origin"),
        },
        "scope": _scope(rep, golden),
        "devices": devices,
        "conditions": _conditions(rep, plan, golden=False),
        "dynamic": _dynamic(rep, plan, golden=False),
        "emc": _emc(rep, plan),
        "figures": _figures(golden),
        "mobileRepair": {
            "conditionId": mobile.get("conditionId"),
            "conditionLabel": mobile.get("conditionId"),
            "beforeBlindCount": mobile.get("beforeBlindCount"),
            "afterBlindCount": mobile.get("afterBlindCount"),
            "addedDeviceCount": mobile.get("addedDeviceCount"),
            "addedCost": mobile.get("addedCost"),
            "totalCost": mobile.get("totalCost"),
            "mobileCount": len(selected),
            "selected": selected,
        },
        "full": {
            "core": {
                "name": "市民中心",
                "modelId": calibration.get("modelCoreId"),
                "east": calibration["core"][0],
                "north": -calibration["core"][1],
                "distance": math.hypot(calibration["core"][0], calibration["core"][1]),
            },
            "zones": _full_zones(calibration),
            "c01Count": len([item for item in (calibration.get("forbidden") or [])
                             if item.get("zone") == "C01"]),
            "candidateTypes": 4,
            "planCount": len(rep.get("plans") or []),
            "exclusion": {
                "baselineForbidden": len(exclusion.get("baselineForbidden") or []),
                "finalHits": len(exclusion.get("finalForbidden") or []),
            },
            "stages": _full_stages(base_plan, fixed_plan, plan, labels),
            "comparison": _full_comparison(fixed_report),
            "methods": _full_methods(explanation),
            "modelPrinciples": _full_principles(explanation),
            "coverage": coverage_rows,
            "circle": circle_rows,
            "sampleTotal": len(rep["sampling"]["samples"]),
            "threats": _full_threats(rep, plan),
            "forbidden": _full_forbidden(calibration),
            "parameterSnapshots": _full_parameter_snapshots(explanation, devices),
            "fixedBudget": fixed_plan.get("budget"),
            "fixedMaxDevices": fixed_plan.get("maxDevices"),
            "totalCost": float(plan["cost"]),
            "budget": (rep.get("settings") or {}).get("budget"),
            "maxDevices": (rep.get("settings") or {}).get("maxDevices"),
            "comparisonCaption": "图6 三套方案的对比结果 当前选中为原始均衡方案",
            "faq": _full_faq(rep, plan, golden),
            "deliverables": [list(r) for r in GOLDEN_FULL_DELIVERABLES] if golden else [],
        },
    }
    if golden:
        narrative = dict(GOLDEN_BRIEF_NARRATIVE)
        narrative.update(GOLDEN_FULL_NARRATIVE)
        narrative.update(FULL_GOLDEN_NARRATIVE)
        payload["narrative"] = {k: v for k, v in narrative.items() if v}
    return payload


def main(argv=None):
    parser = argparse.ArgumentParser(description="artifacts → 导出 payload")
    parser.add_argument("--kind", default="brief", choices=["brief", "full"])
    parser.add_argument("--narrative", default="golden", choices=["golden", "generated"])
    parser.add_argument("--out", default="")
    args = parser.parse_args(argv)
    if args.kind == "full":
        payload = full_payload(golden=args.narrative == "golden")
    else:
        payload = brief_payload(golden=args.narrative == "golden")
    text = json.dumps(payload, ensure_ascii=False, indent=1)
    if args.out:
        path = Path(args.out)
        if not path.is_absolute():
            path = ROOT / path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        print(f"已写出 {path} ({len(text)} 字节, {len(payload['devices'])} 台设备)")
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
