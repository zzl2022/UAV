"""Render only the current export's bound, browser-captured device renders."""
import base64
from io import BytesIO

from docx.shared import Cm
from PIL import Image

from .builder import CENTER
from .payload import PayloadError, _capture


def typical_devices(request, plan, devices, scene_name):
    conditions = request["report"].get("conditions") or []
    condition = request.get("conditionId") or (conditions[0].get("id") if conditions else None)
    contributions = plan.get("coverageContributions") or {}
    ranked = []
    for device in devices:
        row = next((r for r in contributions.get(device["id"], []) if r.get("condition") == condition), None)
        if row is None:
            continue
        counts = [row.get("independentSamples"), row.get("coveredSamples")]
        if any(type(v) not in (int, float) or not 0 <= v <= 2**53 - 1 or int(v) != v
               for v in counts) or counts[0] > counts[1]:
            raise PayloadError("典型设备的独立覆盖或总覆盖采样数无效")
        ranked.append(dict(deviceId=device["id"], modelName=device.get("displayName") or device.get("name") or device.get("presetId") or device["id"], type=device["type"],
                           independentSamples=int(counts[0]), coveredSamples=int(counts[1]), sceneName=scene_name,
                           runId=(request.get("run") or {}).get("runId"), planId=plan["id"], conditionId=condition))
    ranked.sort(key=lambda d: (-d["independentSamples"], -d["coveredSamples"]))
    if len(ranked) <= 1:
        return ranked
    second = next((d for d in ranked[1:] if d["type"] != ranked[0]["type"]), ranked[1])
    return [ranked[0], second]


def typical_summary(devices):
    if not devices:
        return ""
    return "典型设备覆盖贡献（独立覆盖采样数 / 覆盖采样数）　" + "，".join(
        f"{d['deviceId']} {d['modelName']} {d['independentSamples']} / {d['coveredSamples']}" for d in devices)


EVIDENCE_KINDS = (
    ("layout", "当前方案部署平面图"),
    ("coverage", "单设备真实二维覆盖图"),
    ("3d", "真实点位精细三维安装图"),
)


def bind_device_evidence(request, plan, devices, scene_id, scene_name):
    """校验并绑定当前方案每台代表设备的部署、覆盖和三维三张实图。"""
    review = request.get("review") or {}
    if not devices and "deviceEvidence" not in review:
        return [], {}
    raw = review.get("deviceEvidence")
    if not isinstance(raw, dict):
        raise PayloadError("当前方案缺少设备三图证据（review.deviceEvidence）")
    views = raw.get(plan["id"])
    if not isinstance(views, dict):
        raise PayloadError(f"方案 {plan['id']} 缺少按设备编号组织的 deviceEvidence")

    choice = review.get("selection")
    if choice is not None and not isinstance(choice, dict):
        raise PayloadError("代表设备选择无效")
    if choice is None:
        selected = [item["deviceId"] for item in typical_devices(request, plan, devices, scene_name)]
    else:
        selected = choice.get("deviceIds")
        if choice.get("planId") != plan["id"]:
            raise PayloadError("代表设备选择的方案编号与当前 activePlanId 不一致")
    if (not isinstance(selected, list) or not all(isinstance(item, str) and item for item in selected)
            or len(selected) != len(set(selected)) or len(selected) > 2):
        raise PayloadError("代表设备须来自当前方案，按设备编号唯一选择且最多两台")
    inventory = {device.get("id"): device for device in devices}
    if len(inventory) != len(devices) or None in inventory:
        raise PayloadError("当前方案设备编号缺失或重复")
    if set(views) != set(selected) or not set(selected) <= inventory.keys():
        raise PayloadError("三图证据设备与当前方案所选代表设备不一致")
    if devices and not selected:
        raise PayloadError("当前方案缺少代表设备三图证据")

    identity = dict(sceneId=scene_id, runId=(request.get("run") or {}).get("runId"),
                    planId=plan["id"], conditionId=request.get("conditionId"))
    representatives, figures = [], {}
    for device_id in selected:
        evidence = views.get(device_id)
        if not isinstance(evidence, dict):
            raise PayloadError(f"设备 {device_id} 的三图证据需为对象")
        representative = dict(inventory[device_id])
        representative["figureKeys"] = {}
        for kind, title in EVIDENCE_KINDS:
            capture = evidence.get(kind)
            if kind == "layout" and capture is None:
                capture = evidence.get("departure")
            if capture is None:
                raise PayloadError(f"设备 {device_id} 缺少{title}（{kind}），不得复制其他设备或使用占位图")
            if not isinstance(capture, dict):
                raise PayloadError(f"设备 {device_id} 的{title}需为带身份和 image 的对象")
            allowed_kinds = (None, kind, "departure") if kind == "layout" else (None, kind)
            if capture.get("kind") not in allowed_kinds:
                raise PayloadError(f"设备 {device_id} 的图件类型与 {kind} 不符")
            if "sceneName" in capture and capture["sceneName"] != scene_name:
                raise PayloadError(f"设备 {device_id} 的{title}场景名称不一致")
            label = f"设备 {device_id} 的{title}"
            figure_key = f"deviceEvidence:{device_id}:{kind}"
            figures[figure_key] = _capture(capture, dict(identity, deviceId=device_id), label)
            representative["figureKeys"][kind] = figure_key
        representatives.append(representative)
    return representatives, figures


def bind_device_views(request, plan, devices, scene_name):
    review = request.get("review") or {}
    if "deviceViews" not in review:
        return []
    plan_id = plan["id"]
    if not isinstance(review["deviceViews"], dict):
        raise PayloadError("设备截图库需按方案编号组织")
    views = review["deviceViews"].get(plan_id, {})
    if not isinstance(views, dict):
        raise PayloadError("设备截图需按设备编号组织")
    choice = review.get("selection")
    if choice is not None and not isinstance(choice, dict):
        raise PayloadError("设备选择无效")
    ids = choice.get("deviceIds") if choice else list(views)
    if (choice and choice.get("planId") != plan_id) or not isinstance(ids, list) or not all(isinstance(i, str) for i in ids) or set(ids) != set(views):
        raise PayloadError("截图设备与当前方案所选设备不一致")
    inventory = {device["id"]: device for device in devices}
    run_id = (request.get("run") or {}).get("runId")
    condition = request.get("conditionId")
    plates = []
    for device_id in dict.fromkeys(ids):
        view = views[device_id]
        expected = dict(sceneName=scene_name, planId=plan_id, runId=run_id, conditionId=condition, deviceId=device_id)
        if device_id not in inventory or not all(expected.values()) or not isinstance(view, dict) or any(
                view.get(k) != v for k, v in expected.items()):
            raise PayloadError("设备截图的场景、运行、方案、工况或设备编号不一致")
        device = inventory[device_id]
        condition_name = next((c.get("name") for c in request["report"].get("conditions", [])
                               if c.get("id") == condition), condition)
        caption = f"{scene_name} · {device['code']} {device['name']} · {condition_name} · {run_id}"
        for field, title in (("top", "安装点俯视图，圆标为方案登记位置"), ("image", "三维安装视图，建筑取自当前地图，设备外形按类别绘制")):
            data = view.get(field)
            if not isinstance(data, str) or not data.startswith("data:image/jpeg;base64,"):
                raise PayloadError("设备视图需要 JPEG 截图")
            try:
                blob = base64.b64decode(data.split(",", 1)[1], validate=True)
                with Image.open(BytesIO(blob)) as img:
                    if img.format != "JPEG" or not (0 < img.width <= 4096 and 0 < img.height <= 4096):
                        raise ValueError()
                    img.verify()
            except (ValueError, OSError, Image.DecompressionBombError) as exc:
                raise PayloadError("设备截图无效") from exc
            plates.append((blob, f"{caption}。{title}。"))
    return plates


def add_device_views(doc, plates):
    for blob, caption in plates:
        picture = doc.doc.add_paragraph()
        picture.alignment = CENTER
        picture.paragraph_format.keep_with_next = True
        picture.add_run().add_picture(BytesIO(blob), width=Cm(13))
        paragraph = doc.doc.add_paragraph(caption)
        paragraph.alignment = CENTER
