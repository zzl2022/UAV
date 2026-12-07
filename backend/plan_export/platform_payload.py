# -*- coding: utf-8 -*-
"""平台运行时请求 → 文档 payload 映射。

平台前端 POST /api/export/plan 时提交的是 task3 流水线的 ``report``（而不是导出脚本
``scripts/plan_payload_from_artifacts.py`` 读取的三份 artifact）。本模块把
``{kind, report, run, activePlanId, conditionId, sceneId, sceneName, review,
buildingExclusions, geometry}`` 映射成 ``backend/plan_export/payload.py`` 需要的 payload，
字段口径逐项对照 ``scripts/plan_payload_from_artifacts.py`` 的 ``brief_payload`` /
``full_payload``。

坐标约定（与 Three.js 一致）：平台设备 ``position = [东, 上, -北]``。文档 payload 使用
``[东, 上, 北]``，所以 ``north = -position[2]``；核心中心同样按 ``[东, ?, -北]`` 读取，
水平距离使用 ``hypot(east - core_east, z - core_z)``。

平台没有 baseline / fixed / explanation 三份 artifact，因此：
- ``full.stages``：用 ``report.comparison.rows`` 派生；不足 3 行时置空（``full.py`` 的
  默认文案会直接取 ``stages[0..2]``，少行会 IndexError）。
- ``full.methods`` / ``full.modelPrinciples``：留空，模板走默认文案。
- ``full.zones``：留空，模板按空处理并只保留 C01 行。
- ``full.forbidden``：由请求的 ``geometry`` / ``buildingExclusions`` 生成，否则为空。
- ``full.parameterSnapshots``：按设备的 ``parameters`` 及 ``src/sensors/presets.js`` 的
  label/unit/来源口径尽力生成，缺失字段以 key 兜底。
- ``narrative`` / ``figures`` 不设置：平台使用模板默认文案，图由后端按数据渲染。
"""
from __future__ import annotations

import datetime as _dt
import math
import re

from .payload import PayloadError, TemplateUnavailableError

# ---------------------------------------------------------------- 常量与映射表

FULL_SUBTITLE = "仿真推演  点位清单  约束校核"
BRIEF_SUBTITLE = "仿真推演与效果分析"
DEFAULT_AUTHOR = "部署仿真组"
DEFAULT_CORE_RADIUS_M = 2000.0
DEFAULT_OUTER_EXTENT_M = 5000.0
DEFAULT_GRID_SPACING_M = 500.0
DEFAULT_HEIGHTS_M = [30, 60, 100]
DEFAULT_BUDGET = 600.0
DEFAULT_MAX_DEVICES = 64
FALLBACK_SITE_NAME = "开阔地表几何代理点"
SCOPE_NOTE = "禁部署建筑不进入点位选择，但照常作为遮挡体参与覆盖计算。"
ROAD_CAVEAT_TOKENS = ("（未验证道路可达）", "(未验证道路可达)", "道路可达性未验证")


def _strip_road_caveat(value):
    """兼容旧运行快照：去掉站点名或说明中已废弃的道路可达括号/提示。"""
    if not isinstance(value, str):
        return value
    text = value
    for token in ROAD_CAVEAT_TOKENS:
        text = text.replace(token, "")
    return re.sub(r"\s{2,}", " ", text).strip(" ，；;")

KIND_ALIASES = {
    "full": "full", "brief": "brief",
    "修订版": "full", "精简版": "brief",
    "已生成方案": "full",
}
DOC_KIND_NAMES = {"full": "修订版", "brief": "精简版"}

TYPE_LABELS = {"radar": "雷达", "radio": "无线电", "optical": "光电", "acoustic": "声学"}
TYPE_TASKS = {
    "radar": "距离/方位/俯仰探测",
    "radio": "频谱侦测与测向",
    "optical": "可见光与热成像识别",
    "acoustic": "声学阵列定位",
}
WEIGHT_LABELS = [
    ("coverage", "覆盖增益"),
    ("blind", "盲区消除"),
    ("cost", "建设成本"),
    ("feasibility", "点位可行性"),
]
THREAT_KEYS = ["single", "multi", "swarm"]
THREAT_LABELS = {"single": "单机多来向", "multi": "多方向同步", "swarm": "蜂群饱和"}
THREAT_ORDER = ["single", "multi", "swarm"]

# presetId → 文档中标注为「文档」来源的参数键（其余为「假设」），口径取自
# src/sensors/presets.js 的 docFields。
DOC_PARAM_FIELDS = {
    "radar-02c": {
        "maxRange", "azimuthFov", "elevationMin", "elevationMax", "capacity",
        "updateSeconds", "rangeAccuracy", "azimuthAccuracy", "elevationAccuracy",
    },
    "radar-03d": {
        "maxRange", "azimuthFov", "elevationMin", "elevationMax", "capacity",
        "updateSeconds", "rangeAccuracy", "azimuthAccuracy", "elevationAccuracy",
    },
    "radio-tdoa": {"bandMinGHz", "bandMaxGHz", "networkAccuracy"},
    "radio-mini": {"bandMinGHz", "bandMaxGHz", "networkAccuracy"},
    "radio-x1c": {"networkAccuracy"},
    "optical-nvt": {"imageWidth", "imageHeight", "thermalWidth", "thermalHeight"},
    "acoustic-cry": {
        "maxRange", "minRange", "azimuthFov", "elevationMin", "elevationMax",
    },
}

# 参数键 → (中文标签, 单位)；键必须与 src/sensors/presets.js 一致。
PARAM_FIELDS = {
    # 通用
    "maxRange": ("标称距离上限", "m"),
    "minRange": ("近距盲区", "m"),
    "heading": ("方位指向（北为 0°）", "°"),
    "pitch": ("俯仰指向", "°"),
    "azimuthFov": ("方位覆盖角", "°"),
    "elevationMin": ("相对最低俯仰", "°"),
    "elevationMax": ("相对最高俯仰", "°"),
    "thresholdDb": ("判定所需信噪比", "dB"),
    "capacity": ("模型并发容量", "个"),
    "updateSeconds": ("更新周期", "s"),
    # 雷达
    "referenceSnrDb": ("标称距离参考信噪比", "dB"),
    "frequencyGHz": ("工作频率", "GHz"),
    "referenceRcs": ("标称距离参考 RCS", "m²"),
    "rainCoefficient": ("雨衰系数 k", "dB/km"),
    "rainExponent": ("雨衰指数 α", "无量纲"),
    "reflection": ("地面反射幅度系数", "无量纲"),
    "clutterDb": ("城市杂波附加损耗", "dB"),
    "rangeAccuracy": ("参考距离误差", "m"),
    "azimuthAccuracy": ("参考方位误差", "°"),
    "elevationAccuracy": ("参考俯仰误差", "°"),
    # 光学
    "wideHfov": ("宽视场水平角", "°"),
    "narrowHfov": ("窄视场水平角", "°"),
    "imageWidth": ("可见光图像宽度", "px"),
    "imageHeight": ("可见光图像高度", "px"),
    "thermalWidth": ("热成像图像宽度", "px"),
    "thermalHeight": ("热成像图像高度", "px"),
    "thermalHfov": ("热成像水平视场", "°"),
    "minLux": ("可见光最低照度", "lux"),
    "requiredPixels": ("识别所需有效像素", "px"),
    "rainDbKm": ("降雨每 mm/h 附加消光", "dB/km"),
    # 无线电
    "bandMinGHz": ("最低接收频率", "GHz"),
    "bandMaxGHz": ("最高接收频率", "GHz"),
    "pathExponent": ("参考路径损耗指数", "无量纲"),
    "wallLossDb": ("每栋建筑穿透损耗", "dB"),
    "referenceEirpDbm": ("标称距离参考发射 EIRP", "dBm"),
    "networkAccuracy": ("参考 TDOA 网络定位误差", "m"),
    "bandToleranceMHz": ("离散频点接收半带宽", "MHz"),
    "bearingAccuracy": ("参考测向误差", "°"),
    # 声学
    "minSoundDb": ("最低输入声压", "dB SPL"),
    "maxSoundDb": ("最高输入声压", "dB SPL"),
    "dynamicRangeDb": ("动态范围", "dB"),
    "referenceNoiseDb": ("参考背景声压", "dB SPL"),
    "absorptionDbKm": ("空气吸收", "dB/km"),
}


# ---------------------------------------------------------------- 基础小工具

def _require(mapping, key, where):
    if not isinstance(mapping, dict):
        raise PayloadError(f"{where} 需为对象，缺少字段 {key}")
    if key not in mapping or mapping[key] in (None, ""):
        raise PayloadError(f"{where} 缺少字段 {key}")
    return mapping[key]


def _number(value, where):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise PayloadError(f"{where} 需为数值，实际为 {value!r}")
    if not math.isfinite(float(value)):
        raise PayloadError(f"{where} 不能为 NaN/Inf")
    return float(value)


def _number_or(value, where, default):
    if value is None or value == "":
        return default
    return _number(value, where)


def _round2(value):
    return round(float(value) + 0.0, 2)


def _as_list(value, where):
    if not isinstance(value, list):
        raise PayloadError(f"{where} 需为数组")
    return value


def _pct(rate):
    """覆盖率（0-1）→ 已乘 100 的两位小数。"""
    return _round2(float(rate) * 100.0)


def _rate_pct(metric, key, where, default=0.0):
    if not isinstance(metric, dict) or key not in metric or metric.get(key) is None:
        return _round2(default * 100.0)
    return _pct(_number(metric.get(key), f"{where}.{key}"))


def _clean_text(value):
    return re.sub(r"\s+", " ", str(value or "")).strip()


SCENE_GENERIC_WORDS = (
    "复杂城市", "简单城市", "三维城市", "城市", "城区", "核心区域", "场景", "自定义场景",
    "仿真场景", "默认场景", "内置场景",
)


def _site_label(scene_name):
    """场景名 → 地点名。

    ``'无锡 · 市民中心'`` → ``'无锡市市民中心'``；``'复杂城市——无锡市市民中心'`` →
    ``'无锡市市民中心'``（城市类型前缀不属于地名，必须去掉，否则标题会变成
    “复杂城市无锡市市民中心”）；已是地名则原样保留。
    """
    text = _clean_text(scene_name)
    if not text:
        return "当前场景"
    parts = None
    for sep in ("——", "—", "·", "・", "|", "/", "：", ":"):
        if sep in text:
            parts = [_clean_text(p) for p in text.split(sep)]
            break
    if parts is None:
        return text
    parts = [p for p in parts if p]
    parts = [p for p in parts if p not in SCENE_GENERIC_WORDS]
    if not parts:
        return text
    if len(parts) == 1:
        return parts[0]
    head, tail = parts[0], "".join(parts[1:])
    if head.endswith(("市", "区", "县")):
        return head + tail
    return head + "市" + tail


def _short_name(label):
    text = _clean_text(label) or "当前场景"
    if "市" in text:
        tail = text.split("市", 1)[1]
        if tail:
            return tail
    return text


def _short_model(name):
    text = _clean_text(name)
    match = re.match(r"^([A-Za-z0-9][A-Za-z0-9\-_.]*)", text)
    if match:
        return match.group(1)
    return text[:16] or "—"


def _horizon_distance(a_east, a_z, b_east, b_z):
    return math.hypot(float(a_east) - float(b_east), float(a_z) - float(b_z))


def _as_float_sequence(value):
    if not isinstance(value, (list, tuple)) or len(value) < 2:
        return None
    try:
        values = [_number(v, "坐标") for v in value]
    except PayloadError:
        return None
    return values


# ---------------------------------------------------------------- 核心中心

def _core_east_z(report):
    """返回 (east, z)，z = -north；兼容 [东,上,北?] 与 [东,北] 两种写法。"""
    candidates = []
    scope = report.get("scope")
    if isinstance(scope, dict):
        candidates.extend([scope.get("core"), scope.get("center")])
    sampling = report.get("sampling")
    if isinstance(sampling, dict):
        bounds = sampling.get("bounds")
        if isinstance(bounds, dict):
            candidates.append(bounds.get("core"))
    candidates.append(report.get("core"))
    target = report.get("target")
    if isinstance(target, dict):
        candidates.append(target.get("center"))
    for value in candidates:
        if isinstance(value, dict):
            east = value.get("east", value.get("x"))
            if east is None:
                continue
            east = _number(east, "核心中心 east")
            z = value.get("z")
            if z is not None:
                z = _number(z, "核心中心 z")
            else:
                z = -_number_or(value.get("north"), "核心中心 north", 0.0)
            return east, z
        seq = _as_float_sequence(value)
        if seq is None:
            continue
        if len(seq) >= 3:
            # 平台 scope.center / bounds.core 是 [东, 上, -北] 三元数组
            return seq[0], seq[2]
        # [东, -北] 二元数组
        return seq[0], seq[1]
    raise PayloadError("report 缺少核心中心坐标（scope.center / scope.core / sampling.bounds.core / target.center）")


# ---------------------------------------------------------------- meta / scene / scope

def _meta(kind, label, request, report):
    date = _clean_text(request.get("date"))
    if not date:
        now = _dt.date.today()
        date = f"{now.year}年{now.month}月"
    title = f"{label}区域低空防御装备部署方案"
    return {
        "title": title,
        "subtitle": FULL_SUBTITLE if kind == "full" else BRIEF_SUBTITLE,
        "date": date,
        "author": _clean_text(request.get("author")) or DEFAULT_AUTHOR,
        "headerText": title,
    }


def _scene(label, short, request, report, origin):
    review = request.get("review") if isinstance(request.get("review"), dict) else {}
    location = _clean_text(request.get("locationDesc") or review.get("locationDesc") or "")
    return {
        "name": label,
        "shortName": short,
        "locationDesc": location,
        "analysisOrigin": list(origin) if isinstance(origin, (list, tuple)) else [0.0, 0.0, 0.0],
        "origin": list(origin) if isinstance(origin, (list, tuple)) else [0.0, 0.0, 0.0],
    }


def _exclusion_ids(value):
    """兼容三种来源：数组、``{"buildingIds": [...]}``、``{"ids": [...]}``。"""
    if isinstance(value, dict):
        value = value.get("buildingIds") or value.get("ids") or []
    if not isinstance(value, (list, tuple)):
        return []
    out = []
    for item in value:
        if isinstance(item, dict):
            item = item.get("id") or item.get("buildingId")
        text = str(item).strip() if item is not None else ""
        if text and text not in out:
            out.append(text)
    return out


def _settings(report):
    settings = report.get("settings")
    return settings if isinstance(settings, dict) else {}


def _scope(report, request):
    settings = _settings(report)
    scope_meta = report.get("scope") if isinstance(report.get("scope"), dict) else {}
    exclusions = _exclusion_ids(request.get("buildingExclusions"))
    if not exclusions:
        exclusions = _exclusion_ids(settings.get("buildingExclusions"))
    outer = settings.get("scopeWidthM") or scope_meta.get("widthM") or DEFAULT_OUTER_EXTENT_M
    spacing = settings.get("spacing") or DEFAULT_GRID_SPACING_M
    heights = settings.get("heights") or DEFAULT_HEIGHTS_M
    if not isinstance(heights, list) or not heights:
        heights = list(DEFAULT_HEIGHTS_M)
    weights_raw = report.get("weights") if isinstance(report.get("weights"), dict) else {}
    weights = []
    for key, label in WEIGHT_LABELS:
        if key in weights_raw and weights_raw[key] is not None:
            weights.append({"weight": key, "label": label,
                            "value": _round2(_number(weights_raw[key], f"report.weights.{key}"))})
    core_radius = request.get("coreRadiusM", DEFAULT_CORE_RADIUS_M)
    return {
        "coreRadiusM": _number_or(core_radius, "coreRadiusM", DEFAULT_CORE_RADIUS_M),
        "outerExtentM": _number(outer, "report.settings.scopeWidthM"),
        "gridSpacingM": _number(spacing, "report.settings.spacing"),
        "heightsM": [int(_number(h, "report.settings.heights[]")) for h in heights],
        "forbiddenBuildings": len(exclusions),
        "weights": weights,
        "note": SCOPE_NOTE,
    }


def _origin(request, report, geometry):
    for value in (request.get("origin"), report.get("origin"),
                  geometry.get("origin") if isinstance(geometry, dict) else None):
        if isinstance(value, (list, tuple)) and len(value) >= 2:
            try:
                return [_number(v, "origin[]") for v in value]
            except PayloadError:
                continue
    return [0.0, 0.0, 0.0]


# ---------------------------------------------------------------- 设备

def _active_plan(report, request):
    plans = _as_list(_require(report, "plans", "report"), "report.plans")
    if not plans:
        raise PayloadError("report.plans 为空，无法生成部署方案文档")
    plan_id = _require(request, "activePlanId", "请求")
    plan = next((p for p in plans if isinstance(p, dict) and p.get("id") == plan_id), None)
    if plan is None:
        raise PayloadError(f"report.plans 中找不到方案 {plan_id!r}（activePlanId）")
    return plans, plan


def _device_type(device, index):
    type_key = _clean_text(device.get("type"))
    if not type_key:
        raise PayloadError(f"report.plans[].devices[{index}] 缺少字段 type")
    return type_key


def _installation_text(value):
    return _clean_text(value)


def _is_mobile(device, site, mobile_ids):
    if device.get("id") in mobile_ids:
        return True
    if device.get("mobileRepair"):
        return True
    for raw in (device.get("installation"), device.get("deployment"),
                (site or {}).get("installation"), (site or {}).get("deployment")):
        text = _installation_text(raw)
        if "车载" in text or "police" in text.lower() or "mobile" in text.lower():
            return True
    return False


def _site_for(plan, index):
    sites = plan.get("sites")
    if isinstance(sites, list) and index < len(sites) and isinstance(sites[index], dict):
        return sites[index]
    return {}


def _devices(kind, plan, report, request, core_east, core_z, scope):
    devices_raw = _as_list(_require(plan, "devices", "report.plans[]"), "report.plans[].devices")
    if not devices_raw:
        raise PayloadError("report.plans[].devices 为空，无法生成部署方案文档")
    mobile_summary = report.get("mobileRepair") if isinstance(report.get("mobileRepair"), dict) else {}
    mobile_ids = set()
    for item in mobile_summary.get("selected") or []:
        if isinstance(item, dict) and item.get("deviceId"):
            mobile_ids.add(item["deviceId"])
    decision = plan.get("decisionEvidence") if isinstance(plan.get("decisionEvidence"), dict) else {}
    contributions = plan.get("coverageContributions") if isinstance(plan.get("coverageContributions"), dict) else {}
    sites = plan.get("sites") or []

    devices = []
    for index, device in enumerate(devices_raw):
        if not isinstance(device, dict):
            raise PayloadError(f"report.plans[].devices[{index}] 需为对象")
        where = f"report.plans[].devices[{index}]"
        site = _site_for(plan, index)
        position = device.get("position")
        if isinstance(position, (list, tuple)) and len(position) >= 3:
            east = _number(position[0], f"{where}.position[0]")
            up = _number(position[1], f"{where}.position[1]")
            z = _number(position[2], f"{where}.position[2]")
        elif isinstance(position, dict):
            east = _number(_require(position, "east", f"{where}.position"), f"{where}.position.east")
            up = _number(position.get("up", position.get("height", 0)), f"{where}.position.up")
            z = -_number(_require(position, "north", f"{where}.position"), f"{where}.position.north")
        else:
            raise PayloadError(f"{where}.position 需为 [东, 上, -北] 三元数组或含 east/north 的对象")
        mobile = _is_mobile(device, site, mobile_ids)
        distance = _number_or(device.get("distance"), f"{where}.distance",
                              _horizon_distance(east, z, core_east, core_z))
        inside = device.get("inside")
        if inside is None:
            inside = distance <= scope["coreRadiusM"]
        name = _clean_text(device.get("displayName") or device.get("name") or device.get("presetId")
                           or device.get("id"))
        code = _clean_text(device.get("code")) or f"S{index + 1:02d}"
        parameters = device.get("parameters") if isinstance(device.get("parameters"), dict) else {}
        mobile_meta = device.get("mobileRepair") if isinstance(device.get("mobileRepair"), dict) else {}
        array_sources = (device, site, parameters)

        def array_value(key):
            for source in array_sources:
                value = source.get(key) if isinstance(source, dict) else None
                if value not in (None, ""):
                    return value
            return None

        def number_or_none(value):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                return None
            return float(value) if math.isfinite(float(value)) else None

        array_members = array_value("arrayMembers") or array_value("members")
        if isinstance(array_members, (list, tuple)):
            array_members = "、".join(_clean_text(item) for item in array_members if _clean_text(item))
        entry = {
            "code": code,
            "id": _clean_text(device.get("id")) or code,
            "type": _device_type(device, index),
            "name": name or f"设备{index + 1}",
            "presetId": _clean_text(device.get("presetId")),
            "mobile": bool(mobile),
            "installation": "车载" if mobile else "固定",
            "inside": bool(inside),
            "distance": distance,
            "position": [east, up, -z],   # payload 使用 [东, 上, 北]
            "east": east,
            "up": up,
            "north": -z,
            "buildingId": (site.get("buildingId") if mobile
                           else (device.get("buildingId") or site.get("buildingId"))) or None,
            "siteName": _strip_road_caveat(_clean_text(site.get("name"))) or FALLBACK_SITE_NAME,
            "parameters": parameters,
            # 施工与布设字段：有则原样保留，缺失保持 None，不补 0、不推算。
            "siteId": _clean_text(site.get("id")) or None,
            "mountKind": _clean_text(site.get("mountKind")) or None,
            "supportY": number_or_none(site.get("supportY")),
            "aboveGroundM": number_or_none(site.get("aboveGroundM")),
            "mountHeightM": number_or_none(site.get("mountHeightM") or mobile_meta.get("mountHeightM")),
            "groundM": number_or_none(site.get("groundM")),
            "surfaceM": number_or_none(site.get("surfaceM")),
            "installationProxy": number_or_none(site.get("installationProxy")),
            "roadReachabilityVerified": site.get("roadReachabilityVerified")
                if isinstance(site.get("roadReachabilityVerified"), bool)
                else mobile_meta.get("roadReachabilityVerified") if isinstance(mobile_meta.get("roadReachabilityVerified"), bool)
                else None,
            "deployment": _clean_text(site.get("deployment") or mobile_meta.get("deployment")) or None,
            "installationText": _strip_road_caveat(_clean_text(site.get("installation") or device.get("installation"))) or None,
            "roleNote": _strip_road_caveat(_clean_text(device.get("roleNote") or site.get("roleNote"))) or None,
            "notes": _strip_road_caveat(_clean_text(device.get("notes") or site.get("notes"))) or None,
            "arrayId": _clean_text(array_value("arrayId") or array_value("array")) or None,
            "arrayGroup": _clean_text(array_value("arrayGroup") or array_value("group")) or None,
            "arrayMembers": _clean_text(array_members) or None,
        }
        if kind == "full":
            selection = None
            evidence = decision.get(entry["id"]) if isinstance(decision.get(entry["id"]), dict) else {}
            if isinstance(evidence.get("selection"), dict):
                selection = evidence["selection"]
            entry["evidence"] = {
                "event": selection.get("event") if selection and isinstance(selection.get("event"), dict) else {},
                "budgetRemainingBefore": selection.get("budgetRemainingBefore") if selection else None,
            }
            entry["coverageContribution"] = contributions.get(entry["id"]) or []
        devices.append(entry)
    return devices


def _types(devices):
    groups = {}
    for device in devices:
        groups.setdefault(device["type"], []).append(device)
    types = []
    for type_key, items in groups.items():
        label = TYPE_LABELS.get(type_key, type_key)
        short = _short_model(items[0]["name"])
        types.append({
            "type": type_key,
            "typeLabel": label,
            "modelLabel": items[0]["name"],
            "shortModel": short,
            "mobileShort": f"{short}车载",
            "task": TYPE_TASKS.get(type_key, "—"),
        })
    return types


# ---------------------------------------------------------------- 工况

def _coverage_row(coverage, index, sample_count):
    if not isinstance(coverage, list) or index >= len(coverage):
        raise PayloadError(f"report.plans[].coverage 缺少第 {index + 1} 个工况的覆盖矩阵")
    row = coverage[index]
    if isinstance(row, dict):
        return [1 if row.get(str(i)) or row.get(i) else 0 for i in range(sample_count)]
    if not isinstance(row, (list, tuple)):
        raise PayloadError(f"report.plans[].coverage[{index}] 需为数组")
    return list(row)


def _conditions(report, plan, core_east, core_z, scope):
    sampling = report.get("sampling")
    samples = sampling.get("samples") if isinstance(sampling, dict) else None
    samples = _as_list(samples, "report.sampling.samples")
    if not samples:
        raise PayloadError("report.sampling.samples 为空，无法计算核心圈覆盖")
    circle = []
    for index, sample in enumerate(samples):
        position = sample.get("position") if isinstance(sample, dict) else None
        if not isinstance(position, (list, tuple)) or len(position) < 3:
            raise PayloadError(f"report.sampling.samples[{index}].position 需为 [东, 上, -北] 三元数组")
        if _horizon_distance(position[0], position[2], core_east, core_z) <= scope["coreRadiusM"]:
            circle.append(index)
    metrics = _as_list(_require(plan, "metrics", "report.plans[]"), "report.plans[].metrics")
    if not metrics:
        raise PayloadError("report.plans[].metrics 为空，无法生成覆盖工况")
    coverage = plan.get("coverage")
    if not isinstance(coverage, list):
        raise PayloadError("report.plans[].coverage 缺少覆盖矩阵（4×N）")
    conditions = []
    for index, metric in enumerate(metrics):
        if not isinstance(metric, dict):
            raise PayloadError(f"report.plans[].metrics[{index}] 需为对象")
        where = f"report.plans[].metrics[{index}]"
        row = _coverage_row(coverage, index, len(samples))
        covered_circle = sum(1 for i in circle if i < len(row) and row[i])
        core2km = _round2(100.0 * covered_circle / len(circle)) if circle else 0.0
        if metric.get("coverageRate") is not None:
            overall = _rate_pct(metric, "coverageRate", where)
        else:
            covered = sum(1 for value in row if value)
            overall = _round2(100.0 * covered / len(samples)) if samples else 0.0
        conditions.append({
            "id": _clean_text(metric.get("condition")) or f"c{index + 1}",
            "label": _clean_text(metric.get("name")) or _clean_text(metric.get("condition")) or f"工况{index + 1}",
            "overall": overall,
            "core2km": core2km,
            "core": _rate_pct(metric, "coreCoverageRate", where),
            "coreDual": _rate_pct(metric, "coreRedundantRate", where),
        })
    return conditions


# ---------------------------------------------------------------- 动态推演

def _dynamic(report, plan, request):
    threats_by_plan = report.get("threatsByPlan")
    threats = threats_by_plan.get(plan.get("id")) if isinstance(threats_by_plan, dict) else None
    threats = threats if isinstance(threats, dict) else {}
    settings = _settings(report)
    configs = settings.get("threatConfigs") if isinstance(settings.get("threatConfigs"), dict) else {}
    dynamic = []
    for key in THREAT_ORDER:
        item = threats.get(key)
        config = item.get("config") if isinstance(item, dict) else None
        config = config if isinstance(config, dict) else (configs.get(key) if isinstance(configs.get(key), dict) else {})
        if not isinstance(item, dict) and not config:
            continue
        summary = item.get("summary") if isinstance(item, dict) else None
        summary = summary if isinstance(summary, dict) else {}
        target_count = summary.get("targetCount")
        if target_count is None:
            target_count = config.get("count")
        if target_count is None:
            target_count = 1
        azimuths = config.get("azimuthsDeg") or []
        directions = config.get("directions")
        if directions is None:
            directions = len(azimuths) if isinstance(azimuths, list) else 1
        simultaneous = bool(config.get("simultaneous"))
        approach = (f"{directions} 个方向同时进入" if simultaneous
                    else f"{directions} 个来向依次进入")
        dynamic.append({
            "id": key,
            "label": THREAT_LABELS.get(key, key),
            "count": int(_number(target_count, f"threatsByPlan.{key}.targetCount")),
            "approach": approach,
            "avgDetect": round(float(summary.get("meanDetectedFraction") or 0.0) * 100.0, 1),
            "worstDetect": round(float(summary.get("minDetectedFraction") or 0.0) * 100.0, 1),
            "avgFirstSeen": (None if summary.get("meanFirstDetectionTime") is None
                             else round(float(summary["meanFirstDetectionTime"]), 2)),
            "capacityOverflow": int(summary.get("overflowEvents") or 0),
            "frames": summary.get("totalFrames"),
            "framesTracked": summary.get("framesWithAllDetected"),
        })
    return dynamic


# ---------------------------------------------------------------- 电磁兼容 / 移动补盲

def _emc(report, plan):
    emc_by_plan = report.get("emc")
    emc = emc_by_plan.get(plan.get("id")) if isinstance(emc_by_plan, dict) else None
    emc = emc if isinstance(emc, dict) else {}
    conflicts = []
    for item in emc.get("conflicts") or []:
        if not isinstance(item, dict):
            continue
        distance = item.get("distanceM")
        if distance is None:
            distance = item.get("distance", 0.0)
        conflicts.append({
            "a": item.get("a") or item.get("first") or "",
            "b": item.get("b") or item.get("second") or "",
            "kind": item.get("kind") or "",
            "severity": item.get("severity") or "",
            "distance": _round2(_number_or(distance, "emc.conflicts[].distanceM", 0.0)),
            "detail": item.get("recommendation") or item.get("detail") or "",
        })
    counts = emc.get("counts") if isinstance(emc.get("counts"), dict) else {}
    text = emc.get("text")
    if not text:
        text = emc.get("verdict") or ""
    return {
        "verdict": emc.get("verdict") or "",
        "text": text,
        "counts": counts,
        "conflicts": conflicts,
        "remediation": emc.get("remediation") if isinstance(emc.get("remediation"), dict) else {},
    }


def _condition_label(report, condition_id):
    for src in (report.get("conditions"), (report.get("metrics") if isinstance(report.get("metrics"), list) else [])):
        if not isinstance(src, list):
            continue
        for item in src:
            if isinstance(item, dict) and item.get("id") == condition_id:
                return _clean_text(item.get("name") or item.get("label")) or condition_id
    return _clean_text(condition_id) or "基线 · 发射"


def _mobile_repair(report, plan):
    summary = report.get("mobileRepair")
    if not isinstance(summary, dict) or not summary:
        summary = plan.get("derivation") if isinstance(plan.get("derivation"), dict) else {}
    if not summary:
        return {}
    selected_raw = summary.get("selected") if isinstance(summary.get("selected"), list) else []
    selected = []
    for item in selected_raw:
        if not isinstance(item, dict):
            continue
        position = item.get("position") if isinstance(item.get("position"), (list, tuple)) else [0.0, 0.0, 0.0]
        try:
            east = _number(position[0], "mobileRepair.selected[].position[0]")
            up = _number(position[1], "mobileRepair.selected[].position[1]")
            z = _number(position[2], "mobileRepair.selected[].position[2]")
        except (IndexError, PayloadError):
            east, up, z = 0.0, 0.0, 0.0
        selected.append({
            "deviceId": item.get("deviceId") or item.get("siteId") or "",
            "east": east,
            "up": up,
            "north": -z,
            "searchPhase": item.get("searchPhase") or "",
            "newlyCoveredSampleIds": item.get("newlyCoveredSampleIds") or [],
        })
    condition_id = _clean_text(summary.get("conditionId")) or "nominal"
    return {
        "conditionId": condition_id,
        "conditionLabel": _condition_label(report, condition_id),
        "beforeBlindCount": summary.get("beforeBlindCount", 0),
        "afterBlindCount": summary.get("afterBlindCount", 0),
        "addedDeviceCount": summary.get("addedDeviceCount", len(selected)),
        "addedCost": summary.get("addedCost", 0),
        "totalCost": summary.get("totalCost", 0),
        "mobileCount": len(selected),
        "selected": selected,
    }


# ---------------------------------------------------------------- full 段

def _comparison(report):
    comparison = report.get("comparison") if isinstance(report.get("comparison"), dict) else {}
    rows = comparison.get("rows") if isinstance(comparison.get("rows"), list) else []
    plans = {p.get("id"): p for p in (report.get("plans") or []) if isinstance(p, dict)}
    emc_by_plan = report.get("emc") if isinstance(report.get("emc"), dict) else {}
    rows_out = []
    if rows:
        for row in rows:
            if not isinstance(row, dict):
                continue
            plan_id = row.get("id")
            emc = emc_by_plan.get(plan_id) if isinstance(emc_by_plan.get(plan_id), dict) else {}
            rows_out.append({
                "rank": int(row.get("rank") or 0),
                "name": _clean_text(row.get("name")) or _clean_text(plan_id),
                "count": int(row.get("deviceCount") or len((plans.get(plan_id) or {}).get("devices") or [])),
                "cost": _round2(_number_or(row.get("cost"), "comparison.rows[].cost", 0.0)),
                "score": _round2(_number_or(row.get("score"), "comparison.rows[].score", 0.0)),
                "emc": str(emc.get("counts") or {}),
            })
        return rows_out
    for index, plan in enumerate(report.get("plans") or []):
        if not isinstance(plan, dict):
            continue
        emc = emc_by_plan.get(plan.get("id")) if isinstance(emc_by_plan.get(plan.get("id")), dict) else {}
        rows_out.append({
            "rank": index + 1,
            "name": _clean_text(plan.get("name")) or _clean_text(plan.get("id")),
            "count": len(plan.get("devices") or []),
            "cost": _round2(_number_or(plan.get("cost"), "report.plans[].cost", 0.0)),
            "score": 0.0,
            "emc": str(emc.get("counts") or {}),
        })
    return rows_out


def _stages(report):
    """full.py 的默认文案会直接取 stages[0..2]，少于 3 行时置空以避免 IndexError。"""
    comparison = report.get("comparison") if isinstance(report.get("comparison"), dict) else {}
    raw_rows = comparison.get("rows") if isinstance(comparison.get("rows"), list) else []
    if len(raw_rows) < 3:
        return []
    plans_by_name = {_clean_text(p.get("name")): p for p in (report.get("plans") or [])
                     if isinstance(p, dict)}
    plans_by_id = {p.get("id"): p for p in (report.get("plans") or []) if isinstance(p, dict)}
    rows = _comparison(report)
    stages = []
    for index, row in enumerate(rows):
        raw = raw_rows[index] if index < len(raw_rows) and isinstance(raw_rows[index], dict) else {}
        plan = plans_by_id.get(raw.get("id")) or plans_by_name.get(_clean_text(raw.get("name"))) or {}
        rates = [float(m.get("coverageRate") or 0.0) for m in plan.get("metrics") or []
                 if isinstance(m, dict)]
        weakest = min(rates) if rates else 0.0
        stages.append({
            "label": f"{row.get('rank')}. {row.get('name')}",
            "count": row["count"],
            "cost": row["cost"],
            "weakest": _round2(weakest * 100.0),
            "purpose": f"综合得分 {row.get('score', 0.0):.2f}",
        })
    return stages


def _coverage_rows(conditions, metrics, samples_total):
    rows = []
    for index, condition in enumerate(conditions):
        metric = metrics[index] if index < len(metrics) and isinstance(metrics[index], dict) else {}
        total = metric.get("total") or samples_total
        covered = metric.get("covered")
        if covered is None and total:
            covered = int(round(total * float(condition["overall"]) / 100.0))
        rows.append([
            condition["label"],
            f"{int(covered or 0)}/{int(total or 0)}",
            f"{condition['overall']:.2f}%",
            f"{condition['core']:.2f}%",
            f"{condition['coreDual']:.2f}%",
        ])
    return rows


def _circle_rows(report, conditions):
    sampling = report.get("sampling") if isinstance(report.get("sampling"), dict) else {}
    samples = sampling.get("samples") if isinstance(sampling.get("samples"), list) else []
    total = len(samples)
    rows = []
    for condition in conditions:
        hit = int(round(total * float(condition["core2km"]) / 100.0))
        rows.append([condition["label"], total, hit, max(0, total - hit), f"{condition['core2km']:.2f}%"])
    return rows


def _threats(report, plan):
    threats_by_plan = report.get("threatsByPlan")
    threats = threats_by_plan.get(plan.get("id")) if isinstance(threats_by_plan, dict) else None
    threats = threats if isinstance(threats, dict) else {}
    settings = _settings(report)
    configs_raw = settings.get("threatConfigs") if isinstance(settings.get("threatConfigs"), dict) else {}
    configs, results = [], []
    for key in THREAT_ORDER:
        item = threats.get(key)
        item = item if isinstance(item, dict) else {}
        config = item.get("config") if isinstance(item.get("config"), dict) else {}
        if not config:
            config = configs_raw.get(key) if isinstance(configs_raw.get(key), dict) else {}
        summary = item.get("summary") if isinstance(item.get("summary"), dict) else {}
        if not config and not summary:
            continue
        azimuths = config.get("azimuthsDeg")
        configs.append({
            "key": key,
            "count": int(config.get("count") or summary.get("targetCount") or 1),
            "azimuths": "/".join(str(int(a)) for a in azimuths) if isinstance(azimuths, list) else str(azimuths or "—"),
            "agl": config.get("aglM"),
            "speed": config.get("speedMps"),
            "simultaneous": bool(config.get("simultaneous")),
        })
        results.append({
            "key": key,
            "targetCount": int(summary.get("targetCount") or config.get("count") or 0),
            "meanDetected": _round2(float(summary.get("meanDetectedFraction") or 0.0) * 100.0),
            "overflowedTargets": int(summary.get("overflowedTargets") or 0),
            "overflowEvents": int(summary.get("overflowEvents") or 0),
        })
    return {"configs": configs, "results": results}


def _exclusion_ids(value):
    """兼容三种来源：数组、``{"buildingIds": [...]}``、``{"buildingIds": ...}``。"""
    if isinstance(value, dict):
        value = value.get("buildingIds") or value.get("ids") or []
    if not isinstance(value, (list, tuple)):
        return []
    out = []
    for item in value:
        if isinstance(item, dict):
            item = item.get("id") or item.get("buildingId")
        text = str(item).strip() if item is not None else ""
        if text and text not in out:
            out.append(text)
    return out


def _model_core_id(report):
    """核心建筑源 ID：优先流水线的 siteScreening，其次站点 meta 的 coreBuilding.id。"""
    screening = report.get("siteScreening") if isinstance(report.get("siteScreening"), dict) else {}
    for item in screening.get("coreBuildings") or []:
        if isinstance(item, dict) and item.get("id"):
            return _clean_text(item["id"])
    scene_id = report.get("sceneId") or ""
    if scene_id:
        try:
            from . import scene as scene_mod
            core_id = scene_mod.load_scene(scene_id).get("coreId")
            if core_id:
                return _clean_text(core_id)
        except Exception:
            pass
    return "未提供"


def _forbidden_rows(geometry, exclusions):
    rows = []
    if not isinstance(geometry, dict):
        return rows
    forbidden = geometry.get("forbidden")
    if isinstance(forbidden, list) and forbidden:
        for index, item in enumerate(forbidden):
            if not isinstance(item, dict):
                continue
            east = item.get("east", item.get("x"))
            north = item.get("north")
            if north is None and item.get("z") is not None:
                north = -_number(item["z"], "geometry.forbidden[].z")
            if east is None or north is None:
                continue
            try:
                east = _number(east, "geometry.forbidden[].east")
                north = _number(north, "geometry.forbidden[].north")
            except PayloadError:
                continue
            rows.append({
                "number": item.get("number") or index + 1,
                "zone": item.get("zone") or "C01",
                "id": _clean_text(item.get("id")) or "—",
                "east": round(east, 2),
                "north": round(north, 2),
                "height": _number_or(item.get("height"), "geometry.forbidden[].height", 0.0),
                "evidence": item.get("evidence") or "前端载入的禁部署清单",
            })
        if rows:
            return rows
    buildings = geometry.get("buildings")
    exclusions = set(exclusions or [])
    if isinstance(buildings, list) and buildings and exclusions:
        for building in buildings:
            if not isinstance(building, dict) or building.get("id") not in exclusions:
                continue
            rings = building.get("rings")
            points = rings[0] if isinstance(rings, list) and rings and isinstance(rings[0], list) else []
            if not points:
                continue
            try:
                east = sum(_number(p[0], "geometry.buildings[].rings[0][0]") for p in points) / len(points)
                z = sum(_number(p[2], "geometry.buildings[].rings[0][2]") for p in points) / len(points)
            except (IndexError, TypeError, PayloadError):
                continue
            rows.append({
                "number": len(rows) + 1,
                "zone": str(building.get("zone") or ""),
                "id": _clean_text(building.get("id")),
                "east": round(east, 2),
                "north": round(-z, 2),
                "height": _number_or(building.get("height"), "geometry.buildings[].height", 0.0),
                "evidence": str(building.get("evidence") or "平台禁部署清单成员；用途分类需现场勘验"),
            })
    return rows


def _parameter_snapshots(devices):
    snapshots, order = {}, []
    for device in devices:
        key = device.get("presetId") or device["name"]
        if key not in snapshots:
            snapshots[key] = {"name": device["name"], "codes": [],
                              "rows": [], "diffs": [], "_first": device}
            order.append(key)
        snapshot = snapshots[key]
        snapshot["codes"].append(device["code"])
        if len(snapshot["codes"]) == 1:
            for param_key, value in (device.get("parameters") or {}).items():
                label, unit = PARAM_FIELDS.get(param_key, (param_key, ""))
                doc_keys = DOC_PARAM_FIELDS.get(device.get("presetId"), set())
                source = "文档" if param_key in doc_keys else "假设"
                snapshot["rows"].append([label, _format_param_value(value), unit, source])
    for key in order:
        snapshot = snapshots[key]
        first_params = snapshot["_first"].get("parameters") or {}
        for device in devices:
            if (device.get("presetId") or device["name"]) != key:
                continue
            changes = []
            for param_key, value in (device.get("parameters") or {}).items():
                base = first_params.get(param_key)
                if base is not None and value != base:
                    label = PARAM_FIELDS.get(param_key, (param_key, ""))[0]
                    changes.append(f"{label} {_format_param_value(base)}→{_format_param_value(value)}")
            snapshot["diffs"].append([device["code"], "；".join(changes) if changes else "与本型号基准完全一致"])
        snapshot.pop("_first", None)
    return [snapshots[key] for key in order]


def _format_param_value(value):
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, float):
        return f"{value:g}"
    return str(value)


def _full(report, plan, devices, conditions, comparison_rows, forbidden_rows, short):
    settings = _settings(report)
    plans = report.get("plans") or []
    plans_by_id = {p.get("id"): p for p in plans if isinstance(p, dict)}
    sampling = report.get("sampling") if isinstance(report.get("sampling"), dict) else {}
    samples = sampling.get("samples") if isinstance(sampling.get("samples"), list) else []
    sample_total = len(samples)

    screening = report.get("siteScreening") if isinstance(report.get("siteScreening"), dict) else {}
    core_buildings = screening.get("coreBuildings") if isinstance(screening.get("coreBuildings"), list) else []
    model_id = _clean_text((core_buildings[0] or {}).get("id")) if core_buildings and isinstance(core_buildings[0], dict) else "未提供"
    if model_id in ("", "未提供"):
        model_id = _model_core_id(report)

    # 平台侧不保留 G01/R01/L01 用途分类台账；有禁部署清单时给一条聚合行，避免类别表只剩表头。
    zones = []
    zone_ids = [str(row.get("zone") or "") for row in forbidden_rows]
    if any(zid and zid not in ("C01",) for zid in zone_ids):
        zones = []
    elif forbidden_rows:
        zones = [{
            "id": "清单",
            "name": "平台禁部署建筑",
            "box": "按建筑连通单元展开",
            "count": len(forbidden_rows),
            "reason": "平台按约束连通单元冻结清单，未保留 G01/R01/L01 用途分类；逐栋台账见附录A",
        }]

    metrics = plan.get("metrics") if isinstance(plan.get("metrics"), list) else []
    core_plan = plans_by_id.get((plan.get("derivation") or {}).get("basePlanId") if isinstance(plan.get("derivation"), dict) else None) or plan
    fixed_budget = _number_or(core_plan.get("budget"), "report.plans[].budget", settings.get("budget", DEFAULT_BUDGET))
    fixed_max = int(_number_or(core_plan.get("maxDevices"), "report.plans[].maxDevices", settings.get("maxDevices", DEFAULT_MAX_DEVICES)))
    budget = _number_or(settings.get("budget"), "report.settings.budget", fixed_budget)
    max_devices = int(_number_or(settings.get("maxDevices"), "report.settings.maxDevices", DEFAULT_MAX_DEVICES))
    total_cost = _number_or(plan.get("cost"), "report.plans[].cost", 0.0)

    candidate_types = len({d.get("type") for p in plans if isinstance(p, dict)
                           for d in (p.get("devices") or []) if isinstance(d, dict)})

    return {
        "core": {
            "name": short,
            "modelId": model_id,
            "east": 0.0,
            "north": 0.0,
            "distance": 0.0,
        },
        "zones": zones,
        "c01Count": sum(1 for zid in zone_ids if zid.startswith("C01")),
        "candidateTypes": candidate_types,
        "planCount": len(plans),
        "exclusion": {"baselineForbidden": 0, "finalHits": 0},
        "stages": _stages(report),
        "comparison": comparison_rows,
        "methods": [],
        "modelPrinciples": [],
        "coverage": _coverage_rows(conditions, metrics, sample_total),
        "circle": _circle_rows(report, conditions),
        "sampleTotal": sample_total,
        "threats": _threats(report, plan),
        "forbidden": forbidden_rows,
        "parameterSnapshots": _parameter_snapshots(devices),
        "fixedBudget": fixed_budget,
        "fixedMaxDevices": fixed_max,
        "totalCost": total_cost,
        "budget": budget,
        "maxDevices": max_devices,
        "comparisonCaption": f"{_short_name(report.get('sceneName') or '') or '各套'}方案覆盖与成本对比",
        "faq": [],
        "deliverables": [],
    }


# ---------------------------------------------------------------- 对外入口

def payload_from_platform(request):
    """平台运行时请求 → 文档 payload（供 export_plan_document 使用）。

    缺必需字段时抛 :class:`PayloadError`（中文错误信息，指出缺哪个字段）。
    """
    if not isinstance(request, dict):
        raise PayloadError("请求体必须是 JSON 对象")
    kind_raw = str(request.get("kind") or "full").strip().lower()
    kind = KIND_ALIASES.get(kind_raw)
    if kind is None:
        raise PayloadError(f"未知文档类型 kind={kind_raw!r}，应为 full（修订版）或 brief（精简版）")

    report = _require(request, "report", "请求")
    if not isinstance(report, dict):
        raise PayloadError("请求字段 report 需为平台流水线报告对象")

    # 完整版 v3：多方案分章，逐台施工字段，不依赖平台截图/设备证据。
    if kind == "full" and request.get("templateVersion") == "integrated-v3.0":
        from .full_v3_context import build_full_v3_payload
        return build_full_v3_payload(request)

    if kind == "brief" and ("schemaVersion" in request or "templateVersion" in request):
        plans = _as_list(_require(report, "plans", "report"), "report.plans")
        if not plans:
            raise PayloadError("report.plans 为空，无法生成部署方案文档")
        _require(request, "activePlanId", "请求")  # 当前方案可不在精简版勾选集合中。
        plan = next((item for item in plans if isinstance(item, dict) and item.get("id") == request.get("activePlanId")), None)
    else:
        plans, plan = _active_plan(report, request)
    condition_id = _require(request, "conditionId", "请求")
    conditions = _as_list(_require(report, "conditions", "report"), "report.conditions")
    if not any(isinstance(row, dict) and row.get("id") == condition_id for row in conditions):
        raise PayloadError(f"report.conditions 中找不到工况 {condition_id!r}（conditionId）")

    template_version = None
    if "schemaVersion" in request or "templateVersion" in request:
        if request.get("schemaVersion") != "plan-export/2.0":
            raise PayloadError("不支持的导出请求版本（schemaVersion）")
        expected = {"full": "integrated-v2.0", "brief": "brief-v2.0"}[kind]
        if request.get("templateVersion") != expected:
            raise PayloadError(f"所选报告需要模板 {expected}（templateVersion）")
        from . import brief, full
        renderer = brief if kind == "brief" else full
        template_version = getattr(renderer, "TEMPLATE_VERSION", None)
        if template_version != expected:
            raise TemplateUnavailableError(f"后端尚未安装所需的报告模板 {expected}。")
        from .payload import document_context
        if kind == "full":
            return document_context(request, plan, kind, template_version)
        selected_ids = request.get("selectedPlanIds")
        if (not isinstance(selected_ids, list) or not 1 <= len(selected_ids) <= 3
                or any(not isinstance(pid, str) or not pid for pid in selected_ids)
                or len(set(selected_ids)) != len(selected_ids)):
            raise PayloadError("精简版 selectedPlanIds 必须为 1–3 个唯一方案 ID")
        plans_by_id = {item.get("id"): item for item in plans if isinstance(item, dict)}
        missing = [pid for pid in selected_ids if pid not in plans_by_id]
        if missing:
            raise PayloadError("report.plans 中找不到精简版方案：" + "、".join(missing))
        comparison_order = [row.get("id") for row in (report.get("comparison") or {}).get("rows", [])
                            if isinstance(row, dict) and row.get("id") in selected_ids]
        if comparison_order and selected_ids != comparison_order:
            raise PayloadError("精简版 selectedPlanIds 必须按方案对比表顺序排列")
        review = request.get("review") or {}
        coverage_by_plan = review.get("briefCoverageByPlan")
        if not isinstance(coverage_by_plan, dict) or set(coverage_by_plan) != set(selected_ids):
            raise PayloadError("review.briefCoverageByPlan 必须恰好包含全部所选方案的真实覆盖数据")
        daily = review.get("daily")
        if daily:
            identity = daily.get("identity") if isinstance(daily, dict) else None
            expected_identity = {"runId": (request.get("run") or {}).get("runId"),
                                 "planId": request.get("activePlanId"), "conditionId": request.get("conditionId")}
            if not isinstance(identity, dict) or any(identity.get(key) != value for key, value in expected_identity.items()):
                raise PayloadError("日常部署估算不属于当前运行、当前方案或工况")
        modules = []
        for pid in selected_ids:
            module_plan = plans_by_id[pid]
            module_review = dict(review, briefCoverage=coverage_by_plan[pid],
                                 daily=daily if daily and pid == request.get("activePlanId") else None)
            module_request = dict(request, activePlanId=pid, review=module_review)
            modules.append(document_context(module_request, module_plan, kind, template_version))
        from .brief_coverage import brief_document_title
        from .brief_language import scene_name as brief_scene_name
        master = dict(modules[0], briefModules=modules, selectedPlanIds=list(selected_ids))
        master["pdfTitle"] = brief_document_title(brief_scene_name(master["sceneName"]), [plans_by_id[pid] for pid in selected_ids])
        return master

    geometry = request.get("geometry") if isinstance(request.get("geometry"), dict) else {}
    exclusions = request.get("buildingExclusions")
    if not isinstance(exclusions, list):
        settings = _settings(report)
        exclusions = settings.get("buildingExclusions") if isinstance(settings.get("buildingExclusions"), list) else []

    scene_id = request.get("sceneId") or report.get("sceneId")
    scene_name = _clean_text(request.get("sceneName") or report.get("sceneName")
                             or request.get("sceneId") or "当前场景")
    # 请求里没有几何时，从站点数据读建筑轮廓：附录A 台账与平面图都依赖它
    if not geometry.get("buildings") and exclusions:
        try:
            from . import scene as scene_mod
            geometry = scene_mod.geometry_for(scene_id=scene_id, scene_name=scene_name,
                                              forbidden_ids=exclusions)
        except Exception:  # 场景缺失不算致命：台账退化为空，其余章节照常生成
            geometry = geometry or {}
    label = _site_label(scene_name)
    short = _short_name(label)
    origin = _origin(request, report, geometry)
    core_east, core_z = _core_east_z(report)
    scope = _scope(report, request)
    devices = _devices(kind, plan, report, request, core_east, core_z, scope)
    conditions = _conditions(report, plan, core_east, core_z, scope)
    dynamic = _dynamic(report, plan, request)
    emc = _emc(report, plan)
    mobile_repair = _mobile_repair(report, plan)
    forbidden_rows = _forbidden_rows(geometry, exclusions)

    payload = {
        "kind": kind,
        "meta": _meta(kind, label, request, report),
        "scene": _scene(label, short, request, report, origin),
        "types": _types(devices),
        "scope": scope,
        "devices": devices,
        "conditions": conditions,
        "dynamic": dynamic,
        "emc": emc,
        "forbidden": forbidden_rows,
        "buildingExclusions": [str(item) for item in exclusions],
        "sceneId": request.get("sceneId") or report.get("sceneId"),
        # 供 FigureProvider 直接使用，避免重复读盘；缺省时回退 plan_export/scene.py。
        "geometry": geometry,
        "review": request.get("review") if isinstance(request.get("review"), dict) else {},
    }
    from .device_views import bind_device_views, typical_devices
    payload["typicalDevices"] = typical_devices(request, plan, devices, scene_name)
    if kind == "full":
        payload["typicalDeviceGroups"] = [
            {"name": p.get("name") or p["id"], "planId": p["id"],
             "devices": payload["typicalDevices"] if p is plan else typical_devices(
                 request, p, p.get("devices", []), scene_name)}
            for p in plans
        ]
    if "deviceViews" in payload["review"]:
        payload["devicePlates"] = bind_device_views(request, plan, devices, scene_name)
    if mobile_repair:
        payload["mobileRepair"] = mobile_repair
    if kind == "full":
        payload["full"] = _full(report, plan, devices, conditions, _comparison(report),
                                forbidden_rows, short)
        payload["full"]["core"].update({
            "east": round(core_east, 2),
            "north": round(-core_z, 2) or 0.0,
            "distance": _round2(math.hypot(core_east, core_z)),
        })
    else:
        payload["coverageHeightM"] = 60
    if not payload.get("coverageDevice"):
        first_key = (payload.get("keySites") or [None])[0]
        if isinstance(first_key, str):
            payload["coverageDevice"] = first_key
        elif isinstance(first_key, dict) and first_key.get("code"):
            payload["coverageDevice"] = first_key["code"]
        payload["coverageFigureRadiusM"] = 3000
    return payload


__all__ = ["payload_from_platform", "PayloadError"]
