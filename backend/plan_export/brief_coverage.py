"""精简版设备对复核与真实逐高度覆盖图；可独立作为 CLI 运行。"""
from __future__ import annotations

import argparse
import json
import math
import re
from functools import lru_cache
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

from .payload import PayloadError

MISSING = "缺失"
# A single blue ramp with distinct lightness steps, including the >3 km band.
DISTANCE_COLORS = ("#3f788d", "#80b0c4", "#bbd7e2", "#ecf3f6")
MONO_DISTANCE_COLORS = ("#454545", "#858585", "#b5b5b5", "#dedede")
DISTANCE_BANDS_M = (1000.0, 2000.0, 3000.0)
RADIAL_ANGULAR_STEP_DEG = 1.8
RADIAL_STEP_RANGE_M = (10.0, 25.0)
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


def coverage_height_layer(samples):
    """与前端一致：真实采样层中优先 60 m，否则取距 60 m 最近的层。"""
    levels = sorted({float(sample["agl"]) for sample in samples
                     if isinstance(sample.get("agl"), (int, float))
                     and not isinstance(sample.get("agl"), bool) and math.isfinite(float(sample["agl"]))})
    if not levels:
        return 60.0, []
    if 60.0 in levels:
        return 60.0, levels
    nearest = min(levels, key=lambda value: (abs(value - 60.0), value))
    return nearest, levels


def _angle_difference(a, b):
    return ((a - b + 540.0) % 360.0) - 180.0


def _validate_rays(raw, device, radius, height, samples):
    """复核径向射线身份、步长、视场和连续区间；只用于绘图，不改写原掩膜统计。"""
    rays = raw.get("rays")
    if not isinstance(rays, dict):
        raise PayloadError("精简版缺少连续径向覆盖数据")
    if not isinstance(rays.get("method"), str) or "query.trace" not in rays["method"] or "evaluate" not in rays["method"]:
        raise PayloadError("连续径向覆盖必须来自 evaluate 与 query.trace 实判")
    if not math.isclose(_number(rays.get("heightM"), "径向高度层"), height, abs_tol=1e-9):
        raise PayloadError(f"设备 {device['id']} 的径向高度层与当前采样高度层不一致")
    if not math.isclose(_number(rays.get("angularStepDeg"), "角步长"), RADIAL_ANGULAR_STEP_DEG, abs_tol=1e-6):
        raise PayloadError(f"设备 {device['id']} 的径向角步长必须为 {RADIAL_ANGULAR_STEP_DEG}°")
    radial_step = _number(rays.get("radialStepM"), "径向步长")
    if not RADIAL_STEP_RANGE_M[0] <= radial_step <= RADIAL_STEP_RANGE_M[1]:
        raise PayloadError("径向步长必须为 10–25 m")
    if rays.get("bandsM") != list(DISTANCE_BANDS_M):
        raise PayloadError("距离色带必须为 1/2/3 公里")
    devices = rays.get("devices")
    if not isinstance(devices, dict):
        raise PayloadError("连续径向覆盖缺少逐设备数据")
    meta = devices.get(device["id"])
    if not isinstance(meta, dict) or meta.get("deviceId") != device["id"]:
        raise PayloadError(f"设备 {device['id']} 缺少匹配的连续径向数据")
    if not math.isclose(_number(meta.get("heightM"), "设备径向高度层"), height, abs_tol=1e-9):
        raise PayloadError(f"设备 {device['id']} 的径向高度层与图题不一致")
    if not math.isclose(_number(meta.get("radialStepM"), "设备径向步长"), radial_step, abs_tol=1e-9):
        raise PayloadError(f"设备 {device['id']} 的径向步长不一致")
    if not math.isclose(_number(meta.get("angularStepDeg"), "设备径向角步长"),
                        RADIAL_ANGULAR_STEP_DEG, abs_tol=1e-6):
        raise PayloadError(f"设备 {device['id']} 的径向角步长不一致")
    maximum = _number(meta.get("maxRangeM"), "径向最大距离")
    if maximum <= 0:
        raise PayloadError(f"设备 {device['id']} 的径向最大距离必须为正")
    if maximum > radius + 0.5:
        raise PayloadError(f"设备 {device['id']} 的径向范围超过当前显示半径")
    declared = device.get("parameters", {}).get("maxRange")
    if isinstance(declared, (int, float)) and math.isfinite(float(declared)) and maximum > float(declared) + 0.5:
        raise PayloadError(f"设备 {device['id']} 的径向范围超过设备真实最大距离")
    fov = _number(meta.get("azimuthFovDeg"), "方位视场")
    heading = _number(meta.get("headingDeg"), "方位指向")
    if not 0.1 <= fov <= 360 or not 0 <= heading <= 360:
        raise PayloadError(f"设备 {device['id']} 的视场或指向无效")
    if bool(meta.get("fullCircle")) != (fov >= 359.999999):
        raise PayloadError(f"设备 {device['id']} 的全圆标记与视场不一致")
    rows = meta.get("rays")
    if not isinstance(rows, list) or not rows or len(rows) > 400:
        raise PayloadError(f"设备 {device['id']} 的径向射线数量无效")
    normalized = []
    for index, ray in enumerate(rows):
        if not isinstance(ray, dict):
            raise PayloadError(f"设备 {device['id']} 第 {index + 1} 条射线格式无效")
        azimuth = _number(ray.get("azimuthDeg"), "射线方位")
        if abs(_angle_difference(azimuth, heading)) > fov / 2 + RADIAL_ANGULAR_STEP_DEG + 1e-6:
            raise PayloadError(f"设备 {device['id']} 第 {index + 1} 条射线超出真实视场")
        segments = ray.get("segments")
        if not isinstance(segments, list):
            raise PayloadError(f"设备 {device['id']} 第 {index + 1} 条射线缺少连续区间")
        previous_end = 0.0
        clean = []
        for segment in segments:
            if not isinstance(segment, list) or len(segment) != 2:
                raise PayloadError(f"设备 {device['id']} 第 {index + 1} 条射线区间格式无效")
            start = _number(segment[0], "射线区间起点")
            end = _number(segment[1], "射线区间终点")
            if start < previous_end - 1e-6 or not start < end <= maximum + 0.1:
                raise PayloadError(f"设备 {device['id']} 第 {index + 1} 条射线区间无序或越界")
            previous_end = end
            clean.append([start, end])
        normalized.append({"azimuthDeg": azimuth, "segments": clean})
    levels = sorted({float(sample["agl"]) for sample in samples
                     if isinstance(sample.get("agl"), (int, float))
                     and not isinstance(sample.get("agl"), bool) and math.isfinite(float(sample["agl"]))})
    return {"heightM": height, "heightLevels": levels,
            "maxRangeM": maximum, "angularStepDeg": RADIAL_ANGULAR_STEP_DEG,
            "radialStepM": radial_step, "bandsM": list(DISTANCE_BANDS_M),
            "azimuthFovDeg": fov, "headingDeg": heading, "fullCircle": fov >= 359.999999,
            "rays": normalized}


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

    raw_rays = raw.get("rays")
    if not isinstance(raw_rays, dict) or not isinstance(raw_rays.get("devices"), dict):
        raise PayloadError("精简版缺少连续径向覆盖数据")
    if set(raw_rays["devices"]) != set(selected["deviceIds"]):
        raise PayloadError("连续径向覆盖必须恰好包含所选两台设备")
    height, height_levels = coverage_height_layer(samples)
    figures = {}
    for device in selected["devices"]:
        mask = _validate_mask(masks.get(device["id"]), len(samples), device["id"])
        declared_count = (raw.get("coveredCounts") or {}).get(device["id"])
        if declared_count is not None and declared_count != sum(mask):
            raise PayloadError(f"设备 {device['id']} 的 coveredCounts 与真实掩膜不一致")
        radius = _display_radius(device, samples)
        ray_meta = _validate_rays(raw, device, radius, height, samples)
        figure_key = f"briefCoverage:{device['id']}"
        spec = {"device": device, "samples": samples, "mask": mask, "buildings": buildings,
                "origin": origin, "core": core, "coreRadiusM": core_radius,
                "forbiddenIds": forbidden_ids, "radiusM": radius, "heights": height_levels,
                "heightM": height, "rayMeta": ray_meta}
        from .brief_language import device_label
        display_index = next(i for i, item in enumerate(inventory) if item["id"] == device["id"])
        spec.update(printStyle=True, device=dict(device, displayLabel=device_label(device, display_index)))
        image = render_coverage(spec)
        stream = BytesIO()
        image.save(stream, "PNG", optimize=True)
        figures[figure_key] = stream.getvalue()
        device.update(mask=mask, coveredCount=sum(mask), sampleCount=len(samples), heights=height_levels,
                      heightM=height, rayMeta=ray_meta, figureKey=figure_key, radiusM=radius)
    data = {"title": brief_title(scene_name), "planName": brief_plan_name(plan), "pair": selected, "devices": inventory,
            "core": core, "coreRadiusM": core_radius, "buildingCount": len(buildings),
            "forbiddenIds": forbidden_ids, "reportRequestId": raw.get("reportRequestId")}
    return data, figures


def _font(size, bold=False):
    candidates = (
        "C:/Windows/Fonts/msyhbd.ttc",
        "C:/Windows/Fonts/msyh.ttc",
        "/usr/share/fonts/google-noto-cjk/NotoSansCJK-Bold.ttc",
        "/usr/share/fonts/google-noto-cjk/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    ) if bold else (
        "C:/Windows/Fonts/msyh.ttc",
        "C:/Windows/Fonts/simsun.ttc",
        "/usr/share/fonts/google-noto-cjk/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/google-noto-cjk/NotoSansCJK-DemiLight.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    )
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


def _band_color(distance, colors=DISTANCE_COLORS):
    if distance < DISTANCE_BANDS_M[0]:
        return colors[0]
    if distance < DISTANCE_BANDS_M[1]:
        return colors[1]
    if distance < DISTANCE_BANDS_M[2]:
        return colors[2]
    return colors[3]


@lru_cache(maxsize=64)
def _print_font(size, western=False):
    paths = (("C:/Windows/Fonts/times.ttf", "/usr/share/fonts/truetype/liberation2/LiberationSerif-Regular.ttf") if western else
             ("C:/Windows/Fonts/simsun.ttc", "/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc"))
    for path in paths:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            pass
    return _font(size)


class _CoverageDraw:
    """Draw in the existing logical coordinates on a supersampled RGB canvas."""

    def __init__(self, image, scale, print_style=False):
        self.draw = ImageDraw.Draw(image, "RGBA")
        self.scale = scale
        self.fonts = {}
        self.print_style = print_style

    def _parts(self, text, font, scale=1):
        size = round(font.size * 1.25 * scale)
        return [(part, _print_font(size, bool(re.match(r"[A-Za-z0-9]", part))))
                for part in re.findall(r"[A-Za-z0-9.%/]+|[^A-Za-z0-9.%/]+", text)]

    def _xy(self, xy):
        if isinstance(xy[0], (tuple, list)):
            return [tuple(value * self.scale for value in point) for point in xy]
        return tuple(value * self.scale for value in xy)

    def _shape(self, method, xy, **kwargs):
        kwargs["width"] = max(1, round(kwargs.get("width", 1) * self.scale))
        return getattr(self.draw, method)(self._xy(xy), **kwargs)

    def polygon(self, xy, **kwargs):
        points = self._xy(xy)
        fill, outline = kwargs.get("fill"), kwargs.get("outline")
        self.draw.polygon(points, fill=fill)
        if outline is not None:
            # Pillow's wide polygon outline allocates a full-canvas mask for
            # every building. A closed stroke needs no such per-building mask.
            self.draw.line([*points, points[0]], fill=outline,
                           width=max(1, round(kwargs.get("width", 1) * self.scale)), joint="curve")

    def rectangle(self, xy, **kwargs):
        return self._shape("rectangle", xy, **kwargs)

    def line(self, xy, **kwargs):
        return self._shape("line", xy, **kwargs)

    def arc(self, xy, **kwargs):
        return self._shape("arc", xy, **kwargs)

    def textlength(self, text, **kwargs):
        if self.print_style:
            return sum(self.draw.textlength(part, font=face) for part, face in self._parts(text, kwargs['font']))
        return self.draw.textlength(text, **kwargs)

    def text(self, xy, text, *, font, **kwargs):
        if self.print_style:
            x, y = self._xy(xy)
            for part, face in self._parts(text, font, self.scale):
                self.draw.text((x, y), part, font=face, **kwargs)
                x += self.draw.textlength(part, font=face)
            return
        key = (font.getname(), font.size)
        if key not in self.fonts:
            self.fonts[key] = font.font_variant(size=font.size * self.scale)
        return self.draw.text(self._xy(xy), text, font=self.fonts[key], **kwargs)


def render_coverage(spec):
    """用真实径向连续区间绘制辐射面；建筑轮廓、遮挡留白和禁部署均来自当前数据。"""
    device = spec["device"]
    samples = spec["samples"]
    mask = _validate_mask(spec["mask"], len(samples), device["id"])
    radius = _number(spec["radiusM"], "显示半径")
    if radius <= 0:
        raise PayloadError("显示半径必须为正数")
    ray_meta = spec.get("rayMeta")
    if not isinstance(ray_meta, dict) or not isinstance(ray_meta.get("rays"), list):
        raise PayloadError("精简版覆盖图缺少连续径向射线数据")
    rays = ray_meta["rays"]
    if not rays:
        raise PayloadError("精简版覆盖图径向射线为空")
    height_m = _number(ray_meta.get("heightM", spec.get("heightM")), "实际高度层")
    angular_step = _number(ray_meta.get("angularStepDeg"), "角步长")
    radial_step = _number(ray_meta.get("radialStepM"), "径向步长")
    full_circle = bool(ray_meta.get("fullCircle"))
    core = _position(spec["core"], "核心中心")
    core_radius = _number(spec["coreRadiusM"], "核心半径")
    forbidden = {str(item) for item in spec.get("forbiddenIds") or []}
    width, map_height, legend_height = 1400, 1180, 220
    height = map_height + legend_height
    # Supersample rasterization only; keep ray geometry, gaps and figure size.
    supersample = 3
    image = Image.new("RGB", (width * supersample, height * supersample), "white")
    monochrome = bool(spec.get("monochrome"))
    print_style = bool(spec.get("printStyle", monochrome))
    colors = MONO_DISTANCE_COLORS if monochrome else DISTANCE_COLORS
    draw = _CoverageDraw(image, supersample, print_style)
    center_x, center_y = width / 2, map_height / 2 + 20
    scale = min((width - 100) / (2 * radius), (map_height - 100) / (2 * radius))

    def project(east, north):
        return center_x + (east - device["east"]) * scale, center_y - (north - device["north"]) * scale

    def polar(distance, azimuth_deg):
        rad = math.radians(azimuth_deg)
        return project(device["east"] + math.sin(rad) * distance,
                       device["north"] + math.cos(rad) * distance)

    grid_step = 500 if radius <= 3000 else 1000
    for offset in range(-int(radius), int(radius) + 1, grid_step):
        x1, y1 = project(device["east"] + offset, device["north"] - radius)
        x2, y2 = project(device["east"] + offset, device["north"] + radius)
        draw.line((x1, y1, x2, y2), fill="#f4f6f8", width=1)
        x1, y1 = project(device["east"] - radius, device["north"] + offset)
        x2, y2 = project(device["east"] + radius, device["north"] + offset)
        draw.line((x1, y1, x2, y2), fill="#f4f6f8", width=1)

    buildings = [building for building in spec["buildings"] if isinstance(building, dict)]
    building_rings = []
    for building in buildings:
        rings = building.get("rings") or []
        points = _ring_points(rings[0] if rings else [])
        if len(points) >= 3:
            building_rings.append((building, points))
    # 建筑先铺底；覆盖面上补轻描边与半透明底色，避免密集轮廓压过距离色带。
    for _building, points in building_rings:
        draw.polygon([project(east, north) for east, north in points], fill="#edf1f4", outline="#d1dbe2")

    # 真实径向区间：每条射线按距离色带切分，建筑造成的间断保留为空白。
    for index, ray in enumerate(rays):
        azimuth = _number(ray.get("azimuthDeg"), "射线方位")
        if full_circle:
            previous = rays[index - 1]["azimuthDeg"] if index else azimuth - angular_step
            following = rays[index + 1]["azimuthDeg"] if index + 1 < len(rays) else azimuth + angular_step
            low = (float(previous) + azimuth) / 2
            high = (azimuth + float(following)) / 2
        else:
            low = azimuth if index == 0 else (float(rays[index - 1]["azimuthDeg"]) + azimuth) / 2
            high = azimuth if index + 1 == len(rays) else (azimuth + float(rays[index + 1]["azimuthDeg"])) / 2
        if high - low <= 1e-9:
            continue
        for segment in ray.get("segments") or []:
            start = _number(segment[0], "连续区间起点")
            end = _number(segment[1], "连续区间终点")
            if not start < end:
                continue
            cuts = [start, *[value for value in DISTANCE_BANDS_M if start < value < end], end]
            for left, right in zip(cuts, cuts[1:]):
                if right - left <= 1e-9:
                    continue
                color = _band_color((left + right) / 2, colors)
                draw.polygon([polar(left, low), polar(right, low), polar(right, high), polar(left, high)],
                             fill=color)

    forbidden_present = False
    for building, points in building_rings:
        is_forbidden = str(building.get("id")) in forbidden
        outline = "#b94f5b" if is_forbidden else "#aab4bc"
        if is_forbidden:
            forbidden_present = True
            draw.polygon([project(east, north) for east, north in points], fill="#666666" if monochrome else "#d86b76", outline=outline)
        else:
            draw.polygon([project(east, north) for east, north in points],
                         fill=(162, 179, 191, 45), outline=(158, 176, 188, 110), width=1)

    # 距离分层界线：只画当前显示半径内真实存在的 1/2/3 km 分界，并标注公里数。
    boundary_font = _font(26, True)
    for band in DISTANCE_BANDS_M:
        if band > radius - 20:
            continue
        boundary_pixels = band * scale
        for degree in range(0, 360, 8):
            draw.arc((center_x - boundary_pixels, center_y - boundary_pixels,
                      center_x + boundary_pixels, center_y + boundary_pixels),
                     start=-degree - 4, end=-degree, fill="#5d8496", width=1.5)
        label_angle = math.radians(210)
        label_x = center_x + boundary_pixels * math.cos(label_angle)
        label_y = center_y - boundary_pixels * math.sin(label_angle)
        text = f"{band / 1000:g} 公里"
        text_width = draw.textlength(text, font=boundary_font)
        draw.rectangle((label_x - 6, label_y - (35 if print_style else 27), label_x + text_width + 6, label_y + 6),
                       fill="white", outline="#0b3b4a", width=2)
        draw.text((label_x, label_y - (32 if print_style else 24)), text, font=boundary_font, fill="#0b3b4a")

    core_x, core_y = project(core[0], -core[2])
    core_pixels = core_radius * scale
    for degree in range(0, 360, 4):
        draw.arc((core_x - core_pixels, core_y - core_pixels,
                  core_x + core_pixels, core_y + core_pixels),
                 start=-degree - 2, end=-degree, fill="#1f6f8b", width=2)
    draw.rectangle((core_x - 6, core_y - 6, core_x + 6, core_y + 6), fill="#1f6f8b")
    draw.text((core_x + 10, core_y - 26), "核心", font=_font(21, True), fill="#1f6f8b")

    device_x, device_y = project(device["east"], device["north"])
    draw.polygon(((device_x, device_y - 15), (device_x - 13, device_y + 11),
                  (device_x + 13, device_y + 11)), fill="#0b6b4f", outline="white")
    label = (f"{device['displayLabel']} · 高程{device['up']:g}米" if device.get('displayLabel') else
             f"{device['name']} · {device['id']} · 高程 {device['up']:g} m")
    label_font = _font(23, True)
    label_width = draw.textlength(label, font=label_font)
    label_x = min(max(20, device_x + 24), width - label_width - 50)
    label_y = min(max(20, device_y - 42), map_height - 60)
    draw.rectangle((label_x - 9, label_y - 5, label_x + label_width + 9, label_y + (44 if print_style else 34)),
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
    legend = [(colors[0], "1公里内"), (colors[1], "1–2公里"),
              (colors[2], "2–3公里"), ("#ffffff" if monochrome else "#7d858c", "未覆盖／建筑遮挡"),
              ("#1f6f8b", "核心边界"), ("#5d8496", "距离分层界线"), ("#0b6b4f", "当前设备")]
    if radius > 3000:
        legend.insert(3, (colors[3], "3公里以上"))
    if forbidden_present:
        legend.append(("#666666" if monochrome else "#d86b76", "禁部署建筑"))
    x, y = 30, map_height + 24
    for color, text in legend:
        text_width = draw.textlength(text, font=_font(21))
        if x + text_width + 70 > width:
            x, y = 30, y + 45
        draw.rectangle((x, y, x + 24, y + (24 if print_style else 19)), fill=color,
                       outline="#888888" if monochrome and color=="#ffffff" else None)
        draw.text((x + 34, y - 5), text, font=_font(21), fill="#243943")
        x += 34 + text_width + 35
    # LANCZOS smooths subpixel edges without interpolating new coverage rays.
    result = image.resize((width, height), Image.Resampling.LANCZOS)
    return ImageOps.grayscale(result).convert("RGB") if monochrome else result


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
