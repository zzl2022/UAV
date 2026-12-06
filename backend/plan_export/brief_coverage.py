"""精简版设备对复核与真实逐高度覆盖图；可独立作为 CLI 运行。"""
from __future__ import annotations

import argparse
import json
import math
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .payload import PayloadError

MISSING = "缺失"
DISTANCE_COLORS = ("#17637d", "#378ba2", "#78b7c9", "#8b72ad")
BRIEF_PLAN_NAMES = {"economy": "经济型", "balanced": "均衡型", "enhanced": "增强型"}


def _number(value, label):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        raise PayloadError(f"{label}需为有限数值")
    return float(value)


def _position(value, label):
    if not isinstance(value, (list, tuple)) or len(value) < 3:
        raise PayloadError(f"{label}需为 [东, 上, -北] 三元数组")
    return [_number(value[0], label), _number(value[1], label), _number(value[2], label)]


def _compare_ids(a, b):
    return (a > b) - (a < b)


def _normalized_device(device, index, core, sites):
    if not isinstance(device, dict) or not device.get("id") or not device.get("type"):
        raise PayloadError("当前方案设备缺少 ID 或类型")
    position = _position(device.get("position"), f"设备 {device.get('id')} 位置")
    site = sites[index] if isinstance(sites, list) and index < len(sites) and isinstance(sites[index], dict) else {}
    installation = device.get("installation") or site.get("installation") or device.get("deployment") or site.get("deployment")
    mobile = bool(device.get("mobileRepair") or device.get("mobile") or
                  (isinstance(installation, str) and ("车载" in installation or "mobile" in installation.lower())))
    east, up, z = position
    return {
        "id": str(device["id"]), "code": str(device.get("code") or f"S{index + 1:02d}"),
        "type": str(device["type"]), "name": str(device.get("name") or device.get("presetId") or device["id"]),
        "presetId": device.get("presetId"), "position": position, "east": east, "north": -z, "up": up,
        "distance": math.hypot(east - core[0], -z + core[2]), "mobile": mobile,
        "installation": "车载" if mobile else "固定", "siteName": site.get("name"),
        "mountKind": site.get("mountKind"), "parameters": device.get("parameters") or {},
    }


def inventory_for_brief(plan, core):
    """附件与设备对共用同一份当前方案坐标，不使用其它方案或用户代表设备选择。"""
    core = _position(core, "核心中心")
    devices = plan.get("devices")
    if not isinstance(devices, list):
        raise PayloadError("当前方案缺少设备清单")
    sites = plan.get("sites") or []
    return [_normalized_device(device, index, core, sites) for index, device in enumerate(devices)]


def select_device_pair(devices, core):
    """独立复核：类型不同、核心夹角严格大于60°，再按最大距离、距离和、ID排序。"""
    core = _position(core, "核心中心")
    inventory = inventory_for_brief({"devices": devices}, core)
    if len(inventory) < 2:
        raise PayloadError("精简版需要当前方案至少两台设备")
    pairs = []
    for i, first in enumerate(inventory):
        for second in inventory[i + 1:]:
            a, b = sorted((first, second), key=lambda item: item["id"])
            if a["type"] == b["type"] or not (a["distance"] > 0 and b["distance"] > 0):
                continue
            ax, ay = a["east"] - core[0], a["north"] + core[2]
            bx, by = b["east"] - core[0], b["north"] + core[2]
            angle = math.atan2(abs(ax * by - ay * bx), ax * bx + ay * by)
            if not angle > math.pi / 3 + 1e-12:
                continue
            pairs.append((max(a["distance"], b["distance"]), a["distance"] + b["distance"],
                          a["id"], b["id"], a, b, math.degrees(angle)))
    if not pairs:
        raise PayloadError("当前方案不存在不同类型且核心水平夹角严格大于60°的合法设备对")
    pairs.sort(key=lambda row: (row[0], row[1], row[2], row[3]))
    maximum, total, _aid, _bid, a, b, angle = pairs[0]
    return {"deviceIds": [a["id"], b["id"]], "devices": [a, b], "angleDeg": angle,
            "maxDistance": maximum, "distanceSum": total}


def brief_title(scene_name):
    """与前端 briefPlanTitle 同口径，文件名只含动态标题和精简版后缀。"""
    text = " ".join(str(scene_name or "").split()) or "当前场景"
    generic = {"复杂城市", "简单城市", "三维城市", "城市", "城区", "场景", "自定义场景", "仿真场景", "默认场景", "内置场景"}
    parts = None
    for separator in ("——", "—", "·", "・", "|", "/", "：", ":"):
        if separator in text:
            parts = [part.strip() for part in text.split(separator) if part.strip()]
            break
    if parts is None:
        label = text
    else:
        parts = [part for part in parts if part not in generic]
        if not parts:
            label = text
        elif len(parts) == 1:
            label = parts[0]
        else:
            head, tail = parts[0], "".join(parts[1:])
            label = head + tail if head.endswith(("市", "区", "县")) else head + "市" + tail
    return f"{label}区域反无装备优化部署方案"


def brief_plan_name(plan):
    name = BRIEF_PLAN_NAMES.get(plan.get("id")) or str(plan.get("name") or plan.get("id") or "").strip()
    if not name:
        raise PayloadError("精简版方案缺少明确名称")
    return name


def brief_document_title(scene_name, plans):
    names = [brief_plan_name(plan) for plan in plans]
    return f"{brief_title(scene_name)}（精简版）（{'、'.join(names)}）"


def _validate_mask(mask, sample_count, device_id):
    if not isinstance(mask, list) or len(mask) != sample_count:
        raise PayloadError(f"设备 {device_id} 的真实覆盖掩膜必须与采样清单等长")
    if any(type(value) not in (int, bool) or value not in (0, 1) for value in mask):
        raise PayloadError(f"设备 {device_id} 的覆盖掩膜只能包含 0/1 实判结果")
    return [int(value) for value in mask]


def _display_radius(device, samples):
    maximum = 0.0
    for sample in samples:
        position = _position(sample.get("position"), "覆盖采样位置")
        maximum = max(maximum, math.hypot(position[0] - device["east"], -position[2] - device["north"]))
    return max(500.0, math.ceil(maximum / 500.0) * 500.0)


def bind_brief_coverage(request, plan):
    """复核身份、设备对、掩膜和几何，并生成两幅独立 PNG 字节。"""
    report = request["report"]
    sampling = report.get("sampling") or {}
    samples = sampling.get("samples")
    if not isinstance(samples, list) or not samples:
        raise PayloadError("精简版覆盖图缺少有效采样清单")
    bounds = sampling.get("bounds") or {}
    core = _position(bounds.get("core"), "核心中心")
    inventory = inventory_for_brief(plan, core)
    selected = select_device_pair(plan.get("devices"), core)
    selected["devices"] = [next(device for device in inventory if device["id"] == device_id)
                           for device_id in selected["deviceIds"]]
    raw = (request.get("review") or {}).get("briefCoverage")
    if not isinstance(raw, dict):
        raise PayloadError("精简版缺少 review.briefCoverage 真实覆盖数据")
    identity = {"sceneId": request.get("sceneId"), "runId": (request.get("run") or {}).get("runId"),
                "planId": plan["id"], "conditionId": request.get("conditionId")}
    for key, expected in identity.items():
        if raw.get(key) != expected:
            raise PayloadError(f"精简版覆盖数据的 {key} 与当前导出身份不一致")
    scene_name = request.get("sceneName") or report.get("sceneName")
    if "sceneName" in raw and raw["sceneName"] != scene_name:
        raise PayloadError("精简版覆盖数据的场景名称不一致")
    if raw.get("deviceIds") != selected["deviceIds"]:
        raise PayloadError("前端设备对与后端按类型、核心夹角和距离独立复核的结果不一致")
    if raw.get("sampleCount") != len(samples):
        raise PayloadError("精简版覆盖数据 sampleCount 与当前采样清单不一致")
    if report.get("requestId") is not None and raw.get("reportRequestId") != report.get("requestId"):
        raise PayloadError("精简版覆盖数据不属于当前 report.requestId")
    masks = raw.get("masks")
    if not isinstance(masks, dict) or set(masks) != set(selected["deviceIds"]):
        raise PayloadError("精简版真实掩膜必须恰好覆盖所选两台设备")
    buildings = raw.get("buildings")
    if not isinstance(buildings, list):
        raise PayloadError("精简版覆盖图缺少当前 coverage buildings 白模数据")
    origin = _position(raw.get("origin"), "覆盖图原点")
    core_radius = _number((report.get("settings") or {}).get("coreRadius"), "核心半径")
    if core_radius <= 0:
        raise PayloadError("核心半径必须为正数")
    exclusions = request.get("buildingExclusions")
    if not isinstance(exclusions, list):
        exclusions = (report.get("settings") or {}).get("buildingExclusions") or {}
        exclusions = exclusions.get("buildingIds", []) if isinstance(exclusions, dict) else exclusions
    forbidden_ids = [str(item) for item in exclusions or []]

    figures = {}
    for device in selected["devices"]:
        mask = _validate_mask(masks.get(device["id"]), len(samples), device["id"])
        declared_count = (raw.get("coveredCounts") or {}).get(device["id"])
        if declared_count is not None and declared_count != sum(mask):
            raise PayloadError(f"设备 {device['id']} 的 coveredCounts 与真实掩膜不一致")
        radius = _display_radius(device, samples)
        heights = sorted({float(sample["agl"]) for sample in samples
                          if isinstance(sample.get("agl"), (int, float)) and math.isfinite(float(sample["agl"]))})
        figure_key = f"briefCoverage:{device['id']}"
        spec = {"device": device, "samples": samples, "mask": mask, "buildings": buildings,
                "origin": origin, "core": core, "coreRadiusM": core_radius,
                "forbiddenIds": forbidden_ids, "radiusM": radius, "heights": heights}
        image = render_coverage(spec)
        stream = BytesIO()
        image.save(stream, "PNG", optimize=True)
        figures[figure_key] = stream.getvalue()
        device.update(mask=mask, coveredCount=sum(mask), sampleCount=len(samples), heights=heights,
                      figureKey=figure_key, radiusM=radius)
    data = {"title": brief_title(scene_name), "planName": brief_plan_name(plan), "pair": selected, "devices": inventory,
            "core": core, "coreRadiusM": core_radius, "buildingCount": len(buildings),
            "forbiddenIds": forbidden_ids, "reportRequestId": raw.get("reportRequestId")}
    return data, figures


def _font(size, bold=False):
    candidates = ("C:/Windows/Fonts/msyhbd.ttc", "C:/Windows/Fonts/msyh.ttc") if bold else (
        "C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/simsun.ttc")
    for path in candidates:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _ring_points(ring):
    points = []
    for point in ring or []:
        try:
            position = _position(point, "建筑轮廓")
            points.append((position[0], -position[2]))
        except PayloadError:
            continue
    return points


def render_coverage(spec):
    """使用当前建筑和逐高度真实 0/1 掩膜绘制白模俯视投影，不生成任何扇形。"""
    device = spec["device"]
    samples = spec["samples"]
    mask = _validate_mask(spec["mask"], len(samples), device["id"])
    radius = _number(spec["radiusM"], "显示半径")
    if radius <= 0:
        raise PayloadError("显示半径必须为正数")
    core = _position(spec["core"], "核心中心")
    core_radius = _number(spec["coreRadiusM"], "核心半径")
    forbidden = {str(item) for item in spec.get("forbiddenIds") or []}
    width, map_height, legend_height = 1400, 1180, 220
    height = map_height + legend_height
    image = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(image)
    center_x, center_y = width / 2, map_height / 2 + 20
    scale = min((width - 100) / (2 * radius), (map_height - 100) / (2 * radius))

    def project(east, north):
        return center_x + (east - device["east"]) * scale, center_y - (north - device["north"]) * scale

    grid_step = 500 if radius <= 3000 else 1000
    for offset in range(-int(radius), int(radius) + 1, grid_step):
        x1, y1 = project(device["east"] + offset, device["north"] - radius)
        x2, y2 = project(device["east"] + offset, device["north"] + radius)
        draw.line((x1, y1, x2, y2), fill="#f0f2f4", width=1)
        x1, y1 = project(device["east"] - radius, device["north"] + offset)
        x2, y2 = project(device["east"] + radius, device["north"] + offset)
        draw.line((x1, y1, x2, y2), fill="#f0f2f4", width=1)
    for building in spec["buildings"]:
        if not isinstance(building, dict):
            continue
        rings = building.get("rings") or []
        points = _ring_points(rings[0] if rings else [])
        if len(points) < 3:
            continue
        forbidden_building = str(building.get("id")) in forbidden
        fill = "#d86b76" if forbidden_building else "#eef0f2"
        outline = "#b94f5b" if forbidden_building else "#c2c9cf"
        draw.polygon([project(east, north) for east, north in points], fill=fill, outline=outline)

    core_x, core_y = project(core[0], -core[2])
    core_pixels = core_radius * scale
    for degree in range(0, 360, 4):
        start, end = math.radians(degree), math.radians(degree + 2)
        draw.line((core_x + core_pixels * math.cos(start), core_y - core_pixels * math.sin(start),
                   core_x + core_pixels * math.cos(end), core_y - core_pixels * math.sin(end)),
                  fill="#1f6f8b", width=3)
    draw.rectangle((core_x - 6, core_y - 6, core_x + 6, core_y + 6), fill="#1f6f8b")

    heights = list(spec.get("heights") or [])
    groups = {}
    visible_total = 0
    for index, sample in enumerate(samples):
        position = _position(sample.get("position"), "覆盖采样位置")
        east, north = position[0], -position[2]
        distance = math.hypot(east - device["east"], north - device["north"])
        if distance > radius:
            continue
        visible_total += 1
        key = (east, north)
        groups.setdefault(key, []).append((sample, index, distance))
    for (east, north), entries in groups.items():
        entries.sort(key=lambda entry: heights.index(float(entry[0]["agl"]))
                     if entry[0].get("agl") in heights else len(heights))
        x, y = project(east, north)
        for sample, index, distance in entries:
            try:
                layer = heights.index(float(sample["agl"]))
            except (KeyError, ValueError):
                layer = 0
            covered = bool(mask[index])
            color = DISTANCE_COLORS[min(3, int(distance // 1000))] if covered else "#7d858c"
            ring = 5 + layer * 3
            draw.ellipse((x - ring, y - ring, x + ring, y + ring), outline=color, width=3)
            if layer == 0:
                draw.ellipse((x - 2, y - 2, x + 2, y + 2), fill=color)
            if not covered and layer == 0:
                draw.line((x - 4, y - 4, x + 4, y + 4), fill=color, width=2)
                draw.line((x + 4, y - 4, x - 4, y + 4), fill=color, width=2)

    device_x, device_y = project(device["east"], device["north"])
    draw.polygon(((device_x, device_y - 15), (device_x - 13, device_y + 11),
                  (device_x + 13, device_y + 11)), fill="#0b6b4f", outline="white")
    label = f"{device['name']} · {device['id']} · 高程 {device['up']:g} m"
    label_font = _font(23, True)
    label_width = draw.textlength(label, font=label_font)
    label_x = min(max(20, device_x + 24), width - label_width - 50)
    label_y = min(max(20, device_y - 42), map_height - 60)
    draw.rectangle((label_x - 9, label_y - 5, label_x + label_width + 9, label_y + 34),
                   fill="white", outline="#0b6b4f", width=2)
    draw.text((label_x, label_y), label, font=label_font, fill="#124b3b")

    arrow_x = width - 75
    draw.text((arrow_x - 12, 24), "北", font=_font(25, True), fill="#142b38")
    draw.line((arrow_x, 102, arrow_x, 59), fill="#142b38", width=3)
    draw.polygon(((arrow_x, 48), (arrow_x - 9, 65), (arrow_x + 9, 65)), fill="#142b38")
    bar_m = 1000 if radius >= 2000 else 500
    bar = bar_m * scale
    bar_x, bar_y = 35, map_height - 38
    draw.line((bar_x, bar_y, bar_x + bar, bar_y), fill="#142b38", width=3)
    for x in (bar_x, bar_x + bar):
        draw.line((x, bar_y - 7, x, bar_y + 7), fill="#142b38", width=3)
    draw.text((bar_x + bar + 12, bar_y - 14), f"{bar_m / 1000:g} 公里", font=_font(21), fill="#142b38")

    draw.rectangle((0, map_height, width, height), fill="white")
    draw.line((0, map_height, width, map_height), fill="#c8ced4", width=2)
    legend = [(DISTANCE_COLORS[0], "1公里内"), (DISTANCE_COLORS[1], "1–2公里"),
              (DISTANCE_COLORS[2], "2–3公里"), ("#7d858c", "未覆盖／建筑遮挡"),
              ("#1f6f8b", "核心边界"), ("#0b6b4f", "当前设备")]
    if radius > 3000:
        legend.insert(3, (DISTANCE_COLORS[3], "3公里以上"))
    if forbidden:
        legend.append(("#d86b76", "禁部署建筑"))
    x, y = 30, map_height + 24
    for color, text in legend:
        text_width = draw.textlength(text, font=_font(21))
        if x + text_width + 70 > width:
            x, y = 30, y + 45
        draw.rectangle((x, y, x + 24, y + 19), fill=color)
        draw.text((x + 34, y - 5), text, font=_font(21), fill="#243943")
        x += 34 + text_width + 35
    height_text = "、".join(f"{value:g}" for value in heights) if heights else MISSING
    visible_covered = 0
    for entries in groups.values():
        visible_covered += sum(mask[index] for _sample, index, _distance in entries)
    note = (f"实际高度层：{height_text} m；同心环由内向外对应高度层。显示范围内逐高度实判 "
            f"{visible_covered}/{visible_total}；白色建筑为当前白模，未覆盖包含遮挡及其它模型判定。")
    draw.text((30, height - 52), note, font=_font(20), fill="#475467")
    return image


def write_coverage_figure(spec, out_path):
    path = Path(out_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    render_coverage(spec).save(path, "PNG", optimize=True)
    return str(path)


def main(argv=None):
    parser = argparse.ArgumentParser(description="生成精简版单设备真实二维覆盖图")
    parser.add_argument("spec", help="包含 device/samples/mask/buildings/core 等当前数据的 JSON 文件")
    parser.add_argument("output", help="输出 PNG 路径")
    args = parser.parse_args(argv)
    with Path(args.spec).open(encoding="utf-8") as handle:
        spec = json.load(handle)
    print(write_coverage_figure(spec, args.output))


if __name__ == "__main__":
    main()
