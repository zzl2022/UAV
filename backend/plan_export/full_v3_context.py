# -*- coding: utf-8 -*-
"""完整版 v3 上下文：按勾选方案生成“封面→目录→分章”的施工型报告数据。

与旧 ``document_context`` 的差异：
- 一个请求可包含 1–N 个方案，每个方案独立成章，禁止跨方案复用设备、覆盖或调度；
- 逐台设备补齐站点名称、安装形式、安装高度、高程、坐标与已保存布设说明；
- 方案总览直接复用精简版 ``brief_standard.overview`` 与 ``brief_content.attachment_data``；
- 车辆排程优先读取 ``review.dailyByPlan``，没有匹配记录时明确返回未排程状态。
"""
from __future__ import annotations

import datetime as _dt
import math
import re

from . import scene as scene_mod
from .brief_coverage import brief_plan_name, brief_title
from .brief_language import MODELS, model_aliases, model_key
from .payload import PayloadError
from .platform_payload import (
    _clean_text,
    _core_east_z,
    _devices,
    _emc,
    _exclusion_ids,
    _origin,
    _scope,
    _settings,
    _site_label,
    _short_name,
)

TEMPLATE_VERSION = "integrated-v3.0"


def _report_number(run_id, created_at):
    """报告编号只保留 RPT-日期-运行时刻；不使用外部流水号，避免伪造发号。"""
    match = re.match(r"^run-(\d{8})-(\d{6})-([a-z0-9]+)$", str(run_id or ""))
    if match:
        date, clock = match.group(1), match.group(2)
    else:
        try:
            moment = _dt.datetime.fromisoformat(str(created_at or "").replace("Z", "+00:00"))
        except ValueError:
            moment = _dt.datetime.now(_dt.timezone.utc)
        date, clock = moment.strftime("%Y%m%d"), moment.strftime("%H%M%S")
    return f"RPT-{date}-{clock}"

# 与平台六类装备定义一致：雷达、光电、无线电、声学、5G-A、静电。
TYPE_ORDER = ("radar", "optical", "radio", "acoustic", "fivega", "electrostatic")
TYPE_LABELS = {
    "radar": "雷达",
    "optical": "光电",
    "radio": "无线电侦测",
    "acoustic": "声学",
    "fivega": "5G-A",
    "electrostatic": "静电",
}
TYPE_SUFFIX = {
    "radar": "设备",
    "optical": "设备",
    "radio": "设备",
    "acoustic": "设备",
    "fivega": "设备",
    "electrostatic": "设备",
}
MOUNT_LABELS = {
    "roof": "屋顶固定",
    "facade": "立面固定",
    "ground": "地表固定",
    "repair": "补点固定",
}
PLAN_SHORT_NAMES = {"economy": "经济型", "balanced": "均衡型", "enhanced": "增强型"}
_CN_DIGITS = "零一二三四五六七八九"


def _zh_number(value):
    value = int(value)
    if value <= 0:
        return str(value)
    if value < 10:
        return _CN_DIGITS[value]
    if value == 10:
        return "十"
    if value < 20:
        return "十" + _CN_DIGITS[value % 10]
    return str(value)


def _plan_short_name(plan):
    name = PLAN_SHORT_NAMES.get(plan.get("id"))
    if not name:
        name = _clean_text(plan.get("name") or plan.get("id") or "未命名方案")
        name = re.split(r"\s*[·・|｜]\s*", name)[0].strip() or name
    return name


def _chapter_title(index, plan):
    return f"第{_zh_number(index)}章　{_plan_short_name(plan)}方案"


def _selected_plan_ids(report, request):
    plans = report.get("plans")
    if not isinstance(plans, list) or not plans:
        raise PayloadError("report.plans 为空，无法生成部署方案文档")
    ids = [item.get("id") for item in plans if isinstance(item, dict) and item.get("id")]
    if not ids:
        raise PayloadError("report.plans 缺少方案 ID")
    raw = request.get("selectedPlanIds")
    if raw is None:
        raw = [request.get("activePlanId")]
    if not isinstance(raw, list) or not raw:
        raise PayloadError("完整版 selectedPlanIds 必须为至少 1 个方案 ID")
    selected = []
    for pid in raw:
        if not isinstance(pid, str) or not pid.strip():
            raise PayloadError("完整版 selectedPlanIds 含非法方案 ID")
        pid = pid.strip()
        if pid not in ids:
            raise PayloadError(f"report.plans 中找不到方案 {pid!r}")
        if pid not in selected:
            selected.append(pid)
    comparison_order = [
        row.get("id") for row in (report.get("comparison") or {}).get("rows", [])
        if isinstance(row, dict) and row.get("id") in selected
    ]
    order = comparison_order + [pid for pid in ids if pid in selected and pid not in comparison_order]
    return order


def _plan_metric(plan, condition_id):
    metrics = plan.get("metrics")
    if not isinstance(metrics, list):
        raise PayloadError(f"方案 {plan.get('id')!r} 缺少覆盖指标 metrics")
    metric = next((row for row in metrics if isinstance(row, dict) and row.get("condition") == condition_id), None)
    if metric is None:
        raise PayloadError(f"方案 {plan.get('id')!r} 缺少工况 {condition_id!r} 的覆盖指标")
    return metric


def _coverage(plan, report):
    metric_lookup = {
        row.get("condition"): row for row in plan.get("metrics") or [] if isinstance(row, dict)
    }
    rows = []
    for condition in report.get("conditions") or []:
        if not isinstance(condition, dict):
            continue
        cid = condition.get("id")
        metric = dict(metric_lookup.get(cid) or {})
        metric.update(condition=cid, name=condition.get("name") or cid)
        rows.append(metric)
    return rows


def _blind_count(report, plan_id, condition_id):
    rows = (report.get("blindspots") or {}).get(plan_id)
    if not isinstance(rows, list):
        return None
    for row in rows:
        if not isinstance(row, dict) or row.get("conditionId") != condition_id:
            continue
        stats = row.get("stats") if isinstance(row.get("stats"), dict) else {}
        total = stats.get("total")
        if isinstance(total, int) and not isinstance(total, bool):
            return total
        points = row.get("points")
        if isinstance(points, list):
            return len(points)
    return None


def _plan_mobile_repair(report, plan):
    derivation = plan.get("derivation") if isinstance(plan.get("derivation"), dict) else {}
    if derivation:
        return derivation
    summary = report.get("mobileRepair") if isinstance(report.get("mobileRepair"), dict) else {}
    if summary and (summary.get("basePlanId") == plan.get("id") or summary.get("planId") == plan.get("id")):
        return summary
    return {}


def _plan_emc(report, plan):
    emc = _emc(report, plan)
    if not emc.get("verdict") and isinstance(plan.get("emc"), dict):
        emc = plan["emc"]
    return emc


def _threats(report, plan_id):
    rows = (report.get("threatsByPlan") or {}).get(plan_id)
    if not isinstance(rows, dict):
        return {}
    result = {}
    for key, value in rows.items():
        summary = value.get("summary") if isinstance(value, dict) else None
        if isinstance(summary, dict) and summary:
            result[key] = summary
    return result


def _daily_for_plan(review, run_id, plan_id, condition_id, scene_id):
    if not isinstance(review, dict):
        return None
    by_plan = review.get("dailyByPlan") if isinstance(review.get("dailyByPlan"), dict) else {}
    candidates = [by_plan.get(plan_id)]
    if isinstance(review.get("daily"), dict):
        candidates.append(review["daily"])
    for daily in candidates:
        if not isinstance(daily, dict):
            continue
        identity = daily.get("identity") if isinstance(daily.get("identity"), dict) else daily
        if identity.get("runId") != run_id or identity.get("planId") != plan_id:
            continue
        if identity.get("conditionId") != condition_id:
            continue
        if identity.get("siteId") not in (None, scene_id):
            continue
        if daily.get("schema") != "fleet-schedule/1":
            continue
        if not isinstance(daily.get("vehicles"), list):
            continue
        return daily
    return None


def _clock(start_minute, second):
    if not isinstance(second, (int, float)) or not math.isfinite(float(second)):
        return "—"
    if not isinstance(start_minute, int):
        return "—"
    total = start_minute * 60 + int(second)
    day = total // 86400
    minute = total % 86400 // 60
    return ("次日" if day else "") + f"{minute // 60:02d}:{minute % 60:02d}"


def _fleet(devices, daily, equipment=()):
    mobile = [device for device in devices if device.get("mobile")]
    if not mobile and not daily:
        return {"configured": False}

    aliases = model_aliases(devices)
    locations = {}

    def location(value):
        if value is None or value == "":
            return "未登记点位"
        key = str(value)
        locations.setdefault(key, f"调度点位{len(locations) + 1}")
        return locations[key]

    if daily:
        # 与精简版一致：按逐车事件的首次出现顺序给点位编号。
        for vehicle in daily.get("vehicles") or []:
            if not isinstance(vehicle, dict):
                continue
            for event in vehicle.get("events") or []:
                if not isinstance(event, dict):
                    continue
                if event.get("kind") == "dwell":
                    location(event.get("siteId"))
                else:
                    location(event.get("fromSiteId"))
                    location(event.get("toSiteId"))

    model_names = {item["id"]: item["name"] for item in equipment or []
                   if isinstance(item, dict) and item.get("id") and item.get("name")}
    by_device = {device.get("id"): device for device in devices if device.get("id")}
    vehicles = []
    events = []
    if daily:
        for index, vehicle in enumerate(daily.get("vehicles") or []):
            if not isinstance(vehicle, dict):
                continue
            source_id = vehicle.get("sourceDeviceId") or vehicle.get("deviceId")
            device = by_device.get(source_id)
            preset = vehicle.get("presetId")
            fallback_name = model_names.get(preset) or MODELS.get(preset) or "型号未记录"
            description_parts = []
            if device:
                for key in ("installationText", "roleNote", "notes"):
                    value = device.get(key)
                    if value:
                        description_parts.append(str(value))
            display_name = f"第{index + 1}辆补盲警车"
            area_key = (device or {}).get("siteId") or (device or {}).get("siteName")
            area = location(area_key) if area_key else "未记录"
            description = "；".join(dict.fromkeys(description_parts)) or "已保存调度未附部署说明"
            if device and device.get("siteName"):
                description = description.replace(str(device["siteName"]), area)
            vehicles.append({
                "id": vehicle.get("id") or f"车辆{index + 1}",
                "displayName": display_name,
                "sourceDeviceId": source_id,
                "deviceCode": (device or {}).get("code") or "未记录",
                "area": area,
                "equipment": (device or {}).get("name") or fallback_name,
                "equipmentName": aliases.get(model_key(device)) if device else fallback_name,
                "description": description,
                "provisional": False,
            })
            for event in vehicle.get("events") or []:
                if not isinstance(event, dict):
                    continue
                kind = event.get("kind")
                if kind == "dwell":
                    target = location(event.get("siteId"))
                    blind_count = len(event.get("blindSampleIds") or [])
                else:
                    from_id, to_id = event.get("fromSiteId"), event.get("toSiteId")
                    target = f"{location(from_id)} → {location(to_id)}"
                    blind_count = 0
                events.append({
                    "vehicleId": vehicle.get("id") or f"车辆{index + 1}",
                    "vehicleName": display_name,
                    "start": _clock((daily.get("parameters") or {}).get("startMinute"), event.get("startSecond")),
                    "end": _clock((daily.get("parameters") or {}).get("startMinute"), event.get("endSecond")),
                    "state": "停留" if kind == "dwell" else "转移",
                    "target": target,
                    "blindCount": blind_count,
                })
    if not vehicles:
        for index, device in enumerate(mobile):
            description_parts = []
            for key in ("installationText", "roleNote", "notes"):
                value = device.get(key)
                if value:
                    description_parts.append(str(value))
            area_key = device.get("siteId") or device.get("siteName")
            area = location(area_key) if area_key else "未记录"
            vehicles.append({
                "id": f"待排程 {device.get('code') or device.get('id')}",
                "displayName": f"第{index + 1}辆补盲警车",
                "sourceDeviceId": device.get("id"),
                "deviceCode": device.get("code") or device.get("id") or "未记录",
                "area": area,
                "equipment": device.get("name") or "未记录",
                "equipmentName": aliases.get(model_key(device)) or device.get("name") or "未记录",
                "description": "；".join(dict.fromkeys(description_parts)) or "未附部署说明",
                "provisional": True,
            })

    duration_seconds = daily.get("durationSeconds") if daily else None
    task_slots = None
    if daily:
        task_slots = sum(
            1 for vehicle in daily.get("vehicles") or []
            for event in vehicle.get("events") or []
            if isinstance(event, dict) and event.get("kind") == "dwell"
        )
    return {
        "configured": True,
        "hasSchedule": bool(daily),
        "schedule": daily,
        "vehicleCount": daily.get("usedVehicleCount") if daily else None,
        "mobileDeviceCount": len(mobile),
        "durationSeconds": duration_seconds,
        "durationHours": (duration_seconds / 3600.0) if isinstance(duration_seconds, (int, float)) else None,
        "taskSlots": task_slots,
        "locationLabels": locations,
        "vehicles": vehicles,
        "events": events,
    }


def _coordinate_converter(meta, scene_id):
    """按场景保存的投影参数把局部坐标转换为经纬度；缺参数时返回 None。"""
    if not isinstance(meta, dict):
        return None, None
    center = meta.get("center")
    if meta.get("metricProjection") == "local_tmerc" and isinstance(center, (list, tuple)) and len(center) >= 2:
        try:
            from pyproj import Transformer
            lon0, lat0 = float(center[0]), float(center[1])
            transformer = Transformer.from_crs(
                f"+proj=tmerc +lat_0={lat0} +lon_0={lon0} +k=1 +x_0=0 +y_0=0 "
                "+datum=WGS84 +units=m +no_defs",
                "EPSG:4326", always_xy=True,
            )
        except Exception:
            return None, None

        def convert(east, up, z):
            lon, lat = transformer.transform(float(east), -float(z))
            return float(lon), float(lat)

        return convert, f"局部横轴墨卡托（中心 {lon0:.6f}, {lat0:.6f}）"

    matrix = meta.get("ecefTransform")
    if isinstance(matrix, (list, tuple)) and len(matrix) == 16:
        try:
            import numpy as np
            from pyproj import Transformer
            mat = np.array([float(value) for value in matrix], dtype=float).reshape(4, 4)
            rotation = mat[:3, :3]
            translation = mat[3, :3]
            to_geo = Transformer.from_crs("EPSG:4978", "EPSG:4979", always_xy=True)
        except Exception:
            return None, None

        def convert(east, up, z):
            enu = np.array([float(east), -float(z), float(up)], dtype=float)
            ecef = rotation @ enu + translation
            lon, lat, _height = to_geo.transform(float(ecef[0]), float(ecef[1]), float(ecef[2]))
            return float(lon), float(lat)

        origin = meta.get("origin") if isinstance(meta.get("origin"), (list, tuple)) else None
        if origin and len(origin) >= 2:
            try:
                description = f"局部 ENU→ECEF（原点 {float(origin[0]):.6f}, {float(origin[1]):.6f}）"
            except (TypeError, ValueError):
                description = "局部 ENU→ECEF"
        else:
            description = "局部 ENU→ECEF"
        return convert, description

    return None, None


def _with_geo(devices, converter):
    for device in devices:
        device["longitude"] = None
        device["latitude"] = None
        device["coordinateSource"] = None
        if converter is None:
            continue
        try:
            lon, lat = converter(device["east"], device["up"], -device["north"])
        except Exception:
            continue
        device["longitude"] = lon
        device["latitude"] = lat
        device["coordinateSource"] = "由场景保存的投影/ENU 参数换算"
    return devices


def _model_summary(devices):
    models = []
    for device in devices:
        name = device.get("name") or device.get("presetId") or "未命名型号"
        if name not in models:
            models.append(name)
    return models


def _type_sections(devices):
    groups = {}
    for device in devices:
        groups.setdefault(device.get("type"), []).append(device)
    sections = []
    for index, type_key in enumerate(TYPE_ORDER):
        items = groups.pop(type_key, None)
        if not items:
            continue
        sections.append({
            "type": type_key,
            "typeLabel": TYPE_LABELS.get(type_key, type_key),
            "suffix": TYPE_SUFFIX.get(type_key, "设备"),
            "devices": items,
            "models": _model_summary(items),
        })
    # 未登记类型也按数据顺序保留，避免静默丢设备。
    for type_key, items in groups.items():
        sections.append({
            "type": type_key,
            "typeLabel": TYPE_LABELS.get(type_key, type_key),
            "suffix": TYPE_SUFFIX.get(type_key, "设备"),
            "devices": items,
            "models": _model_summary(items),
        })
    return sections


def _scene_meta(scene_id, scene_name):
    resolved = scene_mod.resolve_scene_id(scene_id, scene_name)
    meta = scene_mod._load_meta(resolved) if resolved else {}
    return resolved, meta


def _build_module(report, plan, request, *, run_id, condition_id, scene_id, scene_name,
                  core_east, core_z, scope, exclusions, converter, plan_comparison):
    devices = _devices("full", plan, report, request, core_east, core_z, scope)
    devices = _with_geo(devices, converter)
    coverage = _coverage(plan, report)
    metric = _plan_metric(plan, condition_id)
    metric = dict(metric, condition=condition_id,
                  name=next((row.get("name") for row in coverage if row.get("condition") == condition_id), condition_id))
    daily = _daily_for_plan(request.get("review") or {}, run_id, plan["id"], condition_id, scene_id)
    mobile_repair = _plan_mobile_repair(report, plan)
    blindspots = {"count": _blind_count(report, plan["id"], condition_id)}
    brief = {
        "devices": devices,
        "coreRadiusM": scope["coreRadiusM"],
        "forbiddenIds": exclusions,
    }
    return {
        "planId": plan["id"],
        "planName": _clean_text(plan.get("name") or plan["id"]),
        "planShortName": _plan_short_name(plan),
        "chapterTitle": "",
        "activePlan": {
            "id": plan["id"],
            "name": brief_plan_name(plan),
            "deviceCount": len(devices),
            "cost": plan.get("cost"),
            "metric": metric,
        },
        "settings": _settings(report),
        "scope": scope,
        "sampling": {
            "count": len((report.get("sampling") or {}).get("samples") or []),
            "bounds": (report.get("sampling") or {}).get("bounds"),
        },
        "conditions": coverage,
        "coverage": coverage,
        "blindspots": blindspots,
        "emc": _plan_emc(report, plan),
        "mobileRepair": mobile_repair,
        "threats": _threats(report, plan["id"]),
        "planComparison": plan_comparison,
        "brief": brief,
        "devices": devices,
        "types": _type_sections(devices),
        "daily": daily,
        "fleet": _fleet(devices, daily, report.get("equipment")),
        "sceneName": scene_name,
        "sceneId": scene_id,
        "runId": run_id,
        "conditionId": condition_id,
    }


def build_full_v3_payload(request):
    """平台完整版请求 → v3 多方案上下文。"""
    if not isinstance(request, dict):
        raise PayloadError("请求体必须是 JSON 对象")
    if request.get("schemaVersion") != "plan-export/2.0":
        raise PayloadError("不支持的导出请求版本（schemaVersion）")
    if request.get("templateVersion") != TEMPLATE_VERSION:
        raise PayloadError(f"所选报告需要模板 {TEMPLATE_VERSION}（templateVersion）")

    report = request.get("report")
    if not isinstance(report, dict):
        raise PayloadError("请求字段 report 需为平台流水线报告对象")
    run = request.get("run") if isinstance(request.get("run"), dict) else {}
    run_id = _clean_text(run.get("runId"))
    if not run_id:
        raise PayloadError("正式报告需要 run.runId")
    condition_id = _clean_text(request.get("conditionId"))
    if not condition_id:
        raise PayloadError("请求缺少 conditionId")
    if not any(isinstance(row, dict) and row.get("id") == condition_id for row in report.get("conditions") or []):
        raise PayloadError(f"report.conditions 中找不到工况 {condition_id!r}")

    scene_id = _clean_text(request.get("sceneId") or report.get("sceneId") or "recon")
    scene_name = _site_label(request.get("sceneName") or report.get("sceneName") or scene_id)
    plans = report.get("plans") if isinstance(report.get("plans"), list) else []
    plans_by_id = {plan.get("id"): plan for plan in plans if isinstance(plan, dict) and plan.get("id")}
    selected_ids = _selected_plan_ids(report, request)

    exclusions = _exclusion_ids(request.get("buildingExclusions"))
    if not exclusions:
        exclusions = _exclusion_ids((report.get("settings") or {}).get("buildingExclusions"))
    core_east, core_z = _core_east_z(report)
    scope = _scope(report, request)
    resolved_scene, scene_meta = _scene_meta(scene_id, scene_name)
    origin = _origin(request, report, request.get("geometry"))
    try:
        zero_origin = (not isinstance(origin, (list, tuple)) or len(origin) < 2
                       or (abs(float(origin[0])) < 1e-9 and abs(float(origin[1])) < 1e-9))
    except (TypeError, ValueError):
        zero_origin = True
    if zero_origin:
        # 浏览器 report.origin 有时是 [0,0,0]；优先用场景元数据里的真实地理原点。
        meta_origin = scene_meta.get("origin") or scene_meta.get("center")
        if isinstance(meta_origin, (list, tuple)) and len(meta_origin) >= 2:
            try:
                origin = [float(meta_origin[0]), float(meta_origin[1]),
                          float(meta_origin[2]) if len(meta_origin) > 2 else 0.0]
            except (TypeError, ValueError):
                pass
    converter, projection = _coordinate_converter(scene_meta, resolved_scene or scene_id)

    geometry = request.get("geometry") if isinstance(request.get("geometry"), dict) else {}
    if not geometry.get("buildings"):
        try:
            geometry = scene_mod.geometry_for(
                scene_id=resolved_scene or scene_id,
                scene_name=scene_name,
                forbidden_ids=exclusions,
                payload_geometry={"origin": [core_east, 0.0, core_z]},
            )
        except Exception:
            geometry = {
                "buildings": [],
                "forbidden": {"ids": exclusions, "rings": []},
                "origin": [core_east, 0.0, core_z],
            }
    geometry = dict(geometry)
    geometry.setdefault("origin", [core_east, 0.0, core_z])

    plan_comparison = (report.get("comparison") or {}).get("rows") or []
    modules = []
    for index, plan_id in enumerate(selected_ids):
        plan = plans_by_id[plan_id]
        module = _build_module(
            report, plan, request,
            run_id=run_id, condition_id=condition_id, scene_id=scene_id, scene_name=scene_name,
            core_east=core_east, core_z=core_z, scope=scope, exclusions=exclusions,
            converter=converter, plan_comparison=plan_comparison,
        )
        module["chapterIndex"] = index + 1
        module["chapterTitle"] = _chapter_title(index + 1, plan)
        if converter is None:
            module["coordinateWarning"] = "当前场景未保存可用于换算经纬度的投影参数；逐台表只列局部坐标，不推算经纬度。"
        modules.append(module)

    problems = []
    if not geometry.get("buildings"):
        problems.append("场景建筑轮廓不可用，俯视图将使用占位说明")
    if converter is None:
        problems.append("场景缺少投影参数，逐台表不推算经纬度")

    today = _dt.date.today()
    meta = {
        "title": f"{scene_name}区域反无装备优化部署方案",
        "sceneName": scene_name,
        "planNames": [module["planName"] for module in modules],
        "planCount": len(modules),
        "date": f"{today.year}年{today.month}月{today.day}日",
        "runId": run_id,
        "reportNumber": _report_number(run_id, run.get("createdAt")),
        "reportVersion": _clean_text(report.get("version")),
        "templateVersion": TEMPLATE_VERSION,
        "author": _clean_text(request.get("author")) or "部署仿真组",
    }
    core_up = 0.0
    core_value = (report.get("sampling") or {}).get("bounds", {}).get("core")
    if isinstance(core_value, (list, tuple)) and len(core_value) >= 3:
        try:
            core_up = float(core_value[1])
        except (TypeError, ValueError):
            core_up = 0.0
    core_longitude = core_latitude = None
    if converter is not None:
        try:
            core_longitude, core_latitude = converter(core_east, core_up, core_z)
        except Exception:
            core_longitude = core_latitude = None
    scene = {
        "id": resolved_scene or scene_id,
        "name": scene_name,
        "shortName": _short_name(scene_name),
        "origin": origin,
        "coordinateSystem": _clean_text(scene_meta.get("coordinateSystem")) or "local metric [east, up, -north]",
        "projection": projection,
        "core": {
            "east": core_east,
            "north": -core_z,
            "up": core_up,
            "longitude": core_longitude,
            "latitude": core_latitude,
        },
        "locationDesc": _clean_text((request.get("review") or {}).get("locationDesc")
                                    or (request.get("review") or {}).get("scene", {}).get("locationDesc")),
    }
    return {
        "kind": "full",
        "templateVersion": TEMPLATE_VERSION,
        "sceneId": scene_id,
        "sceneName": scene_name,
        "planName": modules[0]["planName"] if modules else "当前方案",
        "pdfTitle": f"{brief_title(scene_name)}（详细版）（"
                    + "、".join(brief_plan_name({"id": module["planId"], "name": module["planName"]})
                               for module in modules)
                    + "）",
        "scene": scene,
        "meta": meta,
        "settings": _settings(report),
        "scope": scope,
        "sampling": {
            "count": len((report.get("sampling") or {}).get("samples") or []),
            "bounds": (report.get("sampling") or {}).get("bounds"),
        },
        "conditions": report.get("conditions") or [],
        "geometry": geometry,
        "modules": modules,
        "selectedPlanIds": selected_ids,
        "problems": problems,
        "coverFigure": None,
    }


__all__ = ["TEMPLATE_VERSION", "build_full_v3_payload"]
