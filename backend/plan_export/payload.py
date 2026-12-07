# -*- coding: utf-8 -*-
"""导出 payload 的规范化、校验与派生统计。

前端（或适配脚本）只需提供"当前项目"的原始事实：装备清单、覆盖工况、电磁兼容、
动态推演、图件；两套模板共用的派生量（圈内外台数、分型台数、分区表、合计数）
一律在这里算，模板里不再重复计算，保证两份文档口径一致。
"""
import math
import base64
import csv
import hashlib
from io import BytesIO
from pathlib import Path
from PIL import Image

KIND_ALIASES = {
    "full": "full", "revised": "full", "修订版": "full", "plan": "full",
    "brief": "brief", "simple": "brief", "精简版": "brief",
}

DEFAULT_TYPES = {
    "radar": {"typeLabel": "雷达", "modelLabel": "02C 三坐标雷达", "shortModel": "02C",
              "mobileShort": "02C车载", "task": "全域搜索、航迹跟踪、距离测定"},
    "radio": {"typeLabel": "无线电侦测", "modelLabel": "TDOA-X1B", "shortModel": "TDOA",
              "mobileShort": "TDOA车载", "task": "测向定位、机型与频段识别"},
    "acoustic": {"typeLabel": "声学相机", "modelLabel": "CRY8500", "shortModel": "CRY8500",
                 "mobileShort": "CRY8500车载", "task": "近距离声学探测、低空补盲"},
    "optical": {"typeLabel": "光电", "modelLabel": "NVT-951", "shortModel": "NVT-951",
                "mobileShort": "NVT-951车载", "task": "可见光/红外复核、目标确认"},
    "5g": {"typeLabel": "5G-A", "modelLabel": "5G-A 通感一体", "shortModel": "5G-A",
           "mobileShort": "5G-A车载", "task": "通信感知一体、低空连续覆盖"},
}

DIRECTIONS = ["北", "东北", "东", "东南", "南", "西南", "西", "西北"]
PLATFORM_PANELS = (
    ("parameters", "当前推演输入与参数设置", "截图保留本轮范围、网格、预算、装备与约束输入，应与输入表和运行快照共同核对。"),
    ("comparison", "当前方案对比与量化结果", "截图来自当前方案比较界面；当前主体由 activePlanId 决定，其它方案只作同轮对照。"),
    ("blindspots", "当前工况盲区分析", "截图呈现当前工况的盲区分类、数量与图例，空间结论仅适用于本轮有效采样。"),
    ("mobile", "当前警车补盲与日常调度", "截图记录移动补盲和有限车辆调度的真实界面状态；未启用时明确显示未运行，不虚构车辆成效。"),
    ("emc", "当前方案电磁兼容校核", "截图与当前设备组合、冲突对和处置状态绑定，属于工程代理校核而非频谱合规认证。"),
    ("threats", "当前方案已运行威胁推演", "截图逐场景列出目标数、检出比例、首次发现与容量溢出；未运行的派生方案不收录此图。"),
)
BRIEF_PLATFORM_PANELS = ("comparison", "blindspots")


class PayloadError(ValueError):
    """payload 结构不完整或数值非法。"""


class TemplateUnavailableError(RuntimeError):
    """请求的模板尚未安装。"""


def _capture(item, identity, label="当前图件"):
    if not isinstance(item, dict) or any(k not in item or item[k] != v for k, v in identity.items()):
        raise PayloadError(f"{label}的场景、运行、方案、工况或设备标识不一致")
    try:
        prefix, data = item["image"].split(",", 1)
        if prefix != "data:image/jpeg;base64" or len(data) > 4_000_000:
            raise ValueError()
        blob = base64.b64decode(data, validate=True)
        with Image.open(BytesIO(blob)) as im:
            if im.format != "JPEG" or max(im.size) > 4096 or min(im.size) < 2:
                raise ValueError()
            im.verify()
        return blob
    except (AttributeError, KeyError, ValueError, OSError, Image.DecompressionBombError) as exc:
        raise PayloadError(f"{label}无效，请重新采集") from exc


def _inventory():
    path = Path(__file__).resolve().parents[2] / "交付物" / "附录A_汇报相关文件全量清单.csv"
    if not path.exists():
        return {"status": "missing", "files": [], "digest": None}
    with path.open(encoding="utf-8-sig", newline="") as handle:
        files = [(r["分类名称"], r["相对路径"]) for r in csv.DictReader(handle)]
    return {"status": "available", "files": files, "digest": hashlib.sha256(path.read_bytes()).hexdigest()}


def _bind_platform_panels(review, identity, scene_name, kind, has_threats):
    raw = review.get("platformViews")
    if not isinstance(raw, dict):
        raise PayloadError("当前报告缺少真实平台截图（review.platformViews）")
    definitions = {key: (title, explanation) for key, title, explanation in PLATFORM_PANELS}
    if not set(raw) <= definitions.keys():
        raise PayloadError("平台截图包含未知界面类型")
    required = {"parameters", "comparison", "blindspots", "mobile", "emc"}
    if has_threats:
        required.add("threats")
    missing = sorted(required - raw.keys())
    if missing:
        raise PayloadError("当前报告缺少必需平台截图：" + "、".join(missing))
    selected = [key for key, _title, _explanation in PLATFORM_PANELS
                if key in raw and (kind == "full" or key in BRIEF_PLATFORM_PANELS)]
    figures, panels = {}, []
    for key in selected:
        capture = raw[key]
        title, explanation = definitions[key]
        if (not isinstance(capture, dict) or capture.get("kind") != "platform"
                or capture.get("panel") != key):
            raise PayloadError(f"平台截图 {key} 的类型或界面标识不一致")
        if "sceneName" in capture and capture["sceneName"] != scene_name:
            raise PayloadError(f"平台截图 {key} 的场景名称不一致")
        figure_key = f"platform:{key}"
        figures[figure_key] = _capture(capture, dict(identity, deviceId=None), f"平台截图 {key}")
        panels.append(dict(id=key, title=title, explanation=explanation, figureKey=figure_key))
    return panels, figures


def document_context(request, plan, kind, version):
    """两个版本在选择方案和工况之后只走这一个标准化入口。"""
    report = request["report"]
    pid, cid = plan["id"], request["conditionId"]
    run = request.get("run") or {}
    scene_id = request.get("sceneId")
    if not scene_id or not run.get("runId"):
        raise PayloadError("正式报告需要 sceneId 和 run.runId")
    if report.get("sceneId") and report["sceneId"] != scene_id:
        raise PayloadError("当前场景与报告的 sceneId 不一致")
    identity = dict(sceneId=scene_id, runId=run["runId"], planId=pid, conditionId=cid)
    review = request.get("review") or {}
    daily = review.get("daily")
    daily_identity = daily.get("identity") if isinstance(daily, dict) and isinstance(daily.get("identity"), dict) else daily
    if daily and (not isinstance(daily_identity, dict)
                  or any(daily_identity.get(k) != identity[k] for k in ("runId","planId","conditionId"))):
        raise PayloadError("日常部署估算不属于当前运行、方案或工况")
    scene = dict(review.get("scene") or {}, id=scene_id, name=request.get("sceneName") or report.get("sceneName") or scene_id)
    devices = plan.get("devices")
    if not isinstance(devices, list):
        raise PayloadError("当前方案缺少设备清单")
    equipment = [{k: d.get(k) for k in ("id", "name", "type", "presetId")} for d in devices]
    figures, representatives, platform_panels, brief_data = {}, [], [], None
    if kind == "full":
        figures["scene"] = _capture(review.get("sceneView"), dict(identity, deviceId=None))
        from .device_views import bind_device_evidence
        representatives, evidence_figures = bind_device_evidence(
            request, plan, devices, scene_id, scene["name"])
        figures.update(evidence_figures)
    else:
        from .brief_coverage import bind_brief_coverage
        brief_data, brief_figures = bind_brief_coverage(request, plan)
        figures.update(brief_figures)
        blind_rows = (report.get("blindspots") or {}).get(pid) or []
        brief_data["blindspotDetail"] = next((row for row in blind_rows
                                              if isinstance(row, dict) and row.get("conditionId") == cid), None)
    metric_lookup = {m["condition"]: m for m in plan.get("metrics", [])}
    conditions = report["conditions"]
    coverage = [dict(metric_lookup.get(c["id"], {}), condition=c["id"], name=c.get("name") or c["id"])
                for c in conditions]
    metric = next(m for m in coverage if m["condition"] == cid)
    sampling = report.get("sampling") or {}
    samples = sampling.get("samples")
    emc = (report.get("emc") or {}).get(pid) or {}
    repair = plan.get("derivation") or {}
    threats = {k: v["summary"] for k, v in ((report.get("threatsByPlan") or {}).get(pid) or {}).items()
               if isinstance(v, dict) and isinstance(v.get("summary"), dict) and v["summary"]}
    if kind == "brief":
        from .brief_metrics import threat_metrics
        threats = threat_metrics((report.get("threatsByPlan") or {}).get(pid))
    if kind == "full":
        platform_panels, platform_figures = _bind_platform_panels(
            review, identity, scene["name"], kind, bool(threats))
        figures.update(platform_figures)
    book = review.get("book") or {}
    settings = report.get("settings") or {}
    active_name = (brief_data or {}).get("planName") or plan.get("name") or pid
    active = {"id": pid, "name": active_name, "deviceCount": len(equipment),
              "siteCount": len(plan["sites"]) if isinstance(plan.get("sites"), list) else None,
              "cost": plan.get("cost"), "metric": metric}
    total, covered = metric.get("total"), metric.get("covered")
    blind = total - covered if isinstance(total, int) and isinstance(covered, int) else None
    return dict(kind=kind, templateVersion=version, sceneName=scene["name"], planName=active_name,
                pdfTitle=brief_data["title"] if brief_data else None, brief=brief_data,
                meta=dict(identity, createdAt=run.get("createdAt"), templateVersion=version),
                scene=scene, settings=settings, sampling=dict(bounds=sampling.get("bounds"),
                count=len(samples) if isinstance(samples, list) else None, candidateCount=report.get("candidateCount"),
                siteCount=report.get("siteCount")), conditions=conditions, activePlan=active,
                planComparison=(report.get("comparison") or {}).get("rows") or [], equipment=equipment,
                coverage=coverage, blindspots={"count": blind}, emc=emc, mobileRepair=repair,
                threats=threats, rules=book, previousInputs=review.get("previousInputs"),
                daily=daily, representativeDevices=representatives, figures=figures,
                platformPanels=platform_panels,
                states={"threats": "evaluated" if threats else
                        ("not_run" if pid in (report.get("threatsByPlan") or {}) else "not_evaluated")},
                projectSnapshot=_inventory(), problems=[k for k, v in
                (("候选变体数", report.get("candidateCount")), ("有效采样清单", samples), ("覆盖率", metric.get("coverageRate")))
                if v is None])


def _need(obj, key, where):
    if not isinstance(obj, dict) or key not in obj:
        raise PayloadError(f"{where} 缺少字段 {key}")
    return obj[key]


def _as_float(v, where):
    try:
        f = float(v)
    except (TypeError, ValueError):
        raise PayloadError(f"{where} 需为数值，实际为 {v!r}")
    if math.isnan(f) or math.isinf(f):
        raise PayloadError(f"{where} 不能为 NaN/Inf")
    return f


def _as_int(v, where):
    f = _as_float(v, where)
    if abs(f - round(f)) > 1e-9:
        raise PayloadError(f"{where} 需为整数，实际为 {v!r}")
    return int(round(f))


def _as_list(v, where):
    if not isinstance(v, list):
        raise PayloadError(f"{where} 需为数组")
    return v


def direction_of(east, north):
    """由东/北偏移给出八方位，正北为 0°，顺时针。"""
    if abs(east) < 1e-6 and abs(north) < 1e-6:
        return "核心"
    ang = math.degrees(math.atan2(east, north)) % 360.0
    return DIRECTIONS[int(((ang + 22.5) % 360) // 45)]


def _type_registry(raw_types):
    reg = {}
    for key, val in DEFAULT_TYPES.items():
        reg[key] = dict(val)
    for item in raw_types or []:
        key = str(_need(item, "type", "types[]")).strip()
        if not key:
            raise PayloadError("types[].type 不能为空")
        base = reg.get(key, {"typeLabel": key, "modelLabel": key, "shortModel": key,
                            "mobileShort": key + "车载", "task": "—"})
        base.update({k: v for k, v in item.items() if v not in (None, "")})
        base["type"] = key
        reg[key] = base
    return reg


def _normalize_devices(raw, core, reg):
    devices = []
    for i, item in enumerate(_as_list(raw, "devices")):
        where = f"devices[{i}]"
        pos = item.get("position") or {}
        if isinstance(pos, (list, tuple)):
            if len(pos) != 3:
                raise PayloadError(f"{where}.position 需为 [东, 上, 北] 三元数组")
            east, up, north = (_as_float(pos[0], where + ".position[0]"),
                               _as_float(pos[1], where + ".position[1]"),
                               _as_float(pos[2], where + ".position[2]"))
        else:
            east = _as_float(_need(pos, "east", where + ".position"), where + ".position.east")
            up = _as_float(pos.get("up", pos.get("height", 0)), where + ".position.up")
            north = _as_float(_need(pos, "north", where + ".position"), where + ".position.north")
        type_key = str(_need(item, "type", where)).strip()
        if type_key not in reg:
            reg[type_key] = dict(DEFAULT_TYPES.get(type_key, {
                "typeLabel": item.get("typeName", type_key), "modelLabel": item.get("modelName", type_key),
                "shortModel": item.get("modelName", type_key), "mobileShort": type_key + "车载",
                "task": "—"}))
            reg[type_key]["type"] = type_key
        mobile = bool(item.get("mobile"))
        entry = reg[type_key]
        distance = item.get("distance")
        if distance is None:
            distance = math.hypot(east, north)
        code = str(item.get("code") or f"S{len(devices) + 1:02d}")
        devices.append({
            "code": code,
            "id": str(item.get("id") or code),
            "type": type_key,
            "typeLabel": entry["typeLabel"],
            "name": str(item.get("name") or entry["modelLabel"]),
            "modelLabel": str(item.get("name") or entry["modelLabel"]),
            "shortModel": entry["shortModel"] if not mobile else entry.get("mobileShort", entry["shortModel"]),
            "task": entry.get("task", "—"),
            "mobile": mobile,
            "installation": "车载" if mobile else "固定",
            "inside": bool(item.get("inside", math.hypot(east, north) <= core)),
            "distance": _as_float(distance, where + ".distance"),
            "east": east,
            "up": up,
            "north": north,
            "buildingId": item.get("buildingId"),
            "siteName": item.get("siteName") or "",
            "direction": direction_of(east, north),
            "roleNote": item.get("roleNote"),
            "parameters": item.get("parameters") or {},
            "evidence": item.get("evidence") or {},
            "coverageContribution": item.get("coverageContribution") or {},
            "notes": item.get("notes") or "",
        })
    if not devices:
        raise PayloadError("devices 为空，无法生成部署方案文档")
    return devices


def _stats(devices, core, reg):
    per_type = {}
    for d in devices:
        slot = per_type.setdefault(d["type"], {"type": d["type"], "total": 0, "fixed": 0, "mobile": 0,
                                              "inside": 0, "outside": 0})
        slot["total"] += 1
        slot["mobile" if d["mobile"] else "fixed"] += 1
        slot["inside" if d["inside"] else "outside"] += 1
    order = [k for k in reg if k in per_type]
    order += [k for k in per_type if k not in order]
    fixed = sum(1 for d in devices if not d["mobile"])
    mobile = sum(1 for d in devices if d["mobile"])
    inside = sum(1 for d in devices if d["inside"])
    outside = len(devices) - inside
    inside_fixed = sum(1 for d in devices if d["inside"] and not d["mobile"])
    inside_mobile = inside - inside_fixed
    outside_fixed = sum(1 for d in devices if not d["inside"] and not d["mobile"])
    return {
        "total": len(devices), "fixed": fixed, "mobile": mobile,
        "inside": inside, "outside": outside,
        "insideFixed": inside_fixed, "insideMobile": inside_mobile,
        "outsideFixed": outside_fixed, "outsideMobile": outside - outside_fixed,
        "perType": [dict(per_type[k], **{"label": reg[k]["typeLabel"], "model": reg[k]["modelLabel"]})
                    for k in order],
    }


def _conditions(raw):
    out = []
    for i, item in enumerate(raw or []):
        where = f"conditions[{i}]"
        out.append({
            "id": str(item.get("id") or f"c{i + 1}"),
            "label": str(_need(item, "label", where)),
            "overall": _as_float(_need(item, "overall", where), where + ".overall"),
            "core2km": _as_float(_need(item, "core2km", where), where + ".core2km"),
            "core": _as_float(_need(item, "core", where), where + ".core"),
            "coreDual": _as_float(_need(item, "coreDual", where), where + ".coreDual"),
        })
    return out


def _dynamic(raw):
    out = []
    for i, item in enumerate(raw or []):
        where = f"dynamic[{i}]"
        out.append({
            "id": str(item.get("id") or f"d{i + 1}"),
            "label": str(_need(item, "label", where)),
            "count": _as_int(_need(item, "count", where), where + ".count"),
            "approach": str(_need(item, "approach", where)),
            "avgDetect": _as_float(_need(item, "avgDetect", where), where + ".avgDetect"),
            "worstDetect": _as_float(_need(item, "worstDetect", where), where + ".worstDetect"),
            "avgFirstSeen": (None if item.get("avgFirstSeen") in (None, "")
                             else _as_float(item["avgFirstSeen"], where + ".avgFirstSeen")),
            "capacityOverflow": _as_int(item.get("capacityOverflow", 0), where + ".capacityOverflow"),
            "frames": item.get("frames"),
            "framesTracked": item.get("framesTracked"),
            "notes": item.get("notes") or "",
        })
    return out


def _normalize_emc(emc):
    """电磁兼容段：把 remediation/verdict/text 收敛成字符串，避免 dict 被 str() 打进正文。"""
    if not isinstance(emc, dict):
        return {}
    out = dict(emc)
    for key in ("verdict", "text", "remediation"):
        value = out.get(key)
        if isinstance(value, dict):
            value = value.get("note") or value.get("summary") or value.get("text") or ""
        elif value is None:
            value = ""
        elif not isinstance(value, str):
            value = str(value)
        out[key] = value
    return out


def _figures(raw):
    figs = raw or {}
    if not isinstance(figs, dict):
        raise PayloadError("figures 需为对象")
    return {str(k): v for k, v in figs.items() if v}


def normalize_payload(raw):
    """校验并返回模板可直接使用的上下文。"""
    if not isinstance(raw, dict):
        raise PayloadError("payload 必须为 JSON 对象")
    kind_raw = str(raw.get("kind") or raw.get("documentKind") or "full")
    kind = KIND_ALIASES.get(kind_raw)
    if kind is None:
        raise PayloadError(f"未知文档类型 kind={kind_raw!r}，应为 full（已生成方案）或 brief（精简版）")

    meta_raw = raw.get("meta") or {}
    meta = {
        "title": str(meta_raw.get("title") or "低空防御装备部署方案"),
        "subtitle": str(meta_raw.get("subtitle") or "仿真推演与效果分析"),
        "date": str(meta_raw.get("date") or ""),
        "headerText": str(meta_raw.get("headerText") or meta_raw.get("title") or "低空防御装备部署方案"),
        "author": str(meta_raw.get("author") or "部署仿真组"),
    }

    scene_raw = raw.get("scene") or {}
    scene = {
        "name": str(scene_raw.get("name") or meta["title"]),
        "locationDesc": str(scene_raw.get("locationDesc") or ""),
        "analysisOrigin": scene_raw.get("origin") or [0.0, 0.0, 0.0],
    }

    scope_raw = raw.get("scope") or {}
    core = _as_float(scope_raw.get("coreRadiusM", 2000.0), "scope.coreRadiusM")
    scope = {
        "coreRadiusM": core,
        "outerExtentM": _as_float(scope_raw.get("outerExtentM", 5000.0), "scope.outerExtentM"),
        "gridSpacingM": _as_float(scope_raw.get("gridSpacingM", 500.0), "scope.gridSpacingM"),
        "heightsM": [int(h) for h in (scope_raw.get("heightsM") or [30, 60, 100])],
        "forbiddenBuildings": _as_int(scope_raw.get("forbiddenBuildings", 0), "scope.forbiddenBuildings"),
        "weights": scope_raw.get("weights") or [],
        "note": scope_raw.get("note") or "",
    }

    reg = _type_registry(raw.get("types"))
    devices = _normalize_devices(raw.get("devices"), core, reg)
    stats = _stats(devices, core, reg)
    conditions = _conditions(raw.get("conditions"))
    dynamic = _dynamic(raw.get("dynamic"))
    emc = raw.get("emc") or {}
    if emc and not isinstance(emc, dict):
        raise PayloadError("emc 需为对象")

    ctx = {
        "kind": kind,
        "meta": meta,
        "scene": scene,
        "scope": scope,
        "types": reg,
        "devices": devices,
        "stats": stats,
        "conditions": conditions,
        "dynamic": dynamic,
        "emc": _normalize_emc(emc),
        "figures": _figures(raw.get("figures")),
        "narrative": {str(k): str(v) for k, v in (raw.get("narrative") or {}).items()},
        "keySites": raw.get("keySites") or [],
        "forbidden": raw.get("forbidden") or [],
        "methods": raw.get("methods") or [],
        "parameterRows": raw.get("parameterRows") or [],
        "requirements": raw.get("requirements") or [],
        "review": raw.get("review") or {},
        "rules": raw.get("rules") or [],
        "cases": raw.get("cases") or [],
        "mobileRepair": raw.get("mobileRepair") or {},
        "deliverables": raw.get("deliverables") or [],
        "faq": raw.get("faq") or [],
        "acceptance": raw.get("acceptance") or [],
        "raw": raw,
    }
    _validate_common(ctx)
    return ctx


def _validate_common(ctx):
    if ctx["kind"] == "brief":
        if len(ctx["conditions"]) < 1:
            raise PayloadError("精简版至少需要 1 个覆盖工况（conditions）")
        if len(ctx["dynamic"]) < 1:
            raise PayloadError("精简版至少需要 1 档动态推演（dynamic）")
    if not ctx["meta"]["date"]:
        raise PayloadError("meta.date 不能为空（文档落款日期）")
