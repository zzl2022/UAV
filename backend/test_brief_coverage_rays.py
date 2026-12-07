# -*- coding: utf-8 -*-
"""精简版连续径向覆盖图：真实色带、遮挡留白、视场与禁部署像素回归。"""
from __future__ import annotations

import hashlib
import math

import pytest
from PIL import Image

from backend.plan_export.brief_coverage import (
    DISTANCE_COLORS,
    PayloadError,
    _validate_rays,
    coverage_height_layer,
    render_coverage,
)
from backend.plan_export.brief_coverage import _display_radius


def device():
    return {"id": "dev-1", "code": "S01", "type": "radar", "name": "02C 三坐标雷达",
            "presetId": "radar-02c", "east": 0.0, "north": 0.0, "up": 60.0,
            "parameters": {"maxRange": 4000.0}}


def rays(angles=None, segments=None, full_circle=True, fov=360.0):
    angles = angles if angles is not None else [index * 1.8 for index in range(200)]
    segments = segments or [[50.0, 3500.0]]
    return {
        "method": "evaluate+query.trace+current-emc/1", "heightM": 60.0,
        "angularStepDeg": 1.8, "radialStepM": 20.0, "bandsM": [1000.0, 2000.0, 3000.0],
        "devices": {"dev-1": {"deviceId": "dev-1", "heightM": 60.0, "maxRangeM": 3500.0,
                              "azimuthFovDeg": fov, "headingDeg": 0.0, "fullCircle": full_circle,
                              "angularStepDeg": 1.8, "radialStepM": 20.0,
                              "rays": [{"azimuthDeg": azimuth, "segments": [list(item) for item in segments]}
                                       for azimuth in angles]}},
    }


def spec(ray_data, forbidden=None, buildings=None):
    return {"device": device(), "samples": [{"position": [0.0, 60.0, 0.0], "agl": 60.0}],
            "mask": [1], "buildings": buildings or [], "origin": [0.0, 0.0, 0.0],
            "core": [0.0, 0.0, 0.0], "coreRadiusM": 200.0, "forbiddenIds": forbidden or [],
            "radiusM": 3500.0, "heights": [60.0], "heightM": 60.0,
            "rayMeta": ray_data["devices"]["dev-1"] | {"rays": ray_data["devices"]["dev-1"]["rays"]}}


def colored_counts(image):
    pixels = list(image.get_flattened_data())
    colors = [tuple(int(color[index:index + 2], 16) for index in (1, 3, 5)) for color in DISTANCE_COLORS]
    return {colors[index]: pixels.count(color) for index, color in enumerate(colors)}


def test_three_distance_bands_have_real_area_and_are_not_scattered():
    image = render_coverage(spec(rays()))
    counts = colored_counts(image)
    names = ["1公里内", "1–2公里", "2–3公里", "3公里以上"]
    for index, name in enumerate(names):
        assert counts[tuple(int(DISTANCE_COLORS[index][j:j + 2], 16) for j in (1, 3, 5))] > 2000, f"{name}色带面积过小"
    # 连续辐射面应填满整圆，不能只留下稀疏点；中环面积远大于图例色块。
    assert sum(counts.values()) > 500000
    assert len(set(counts.values())) > 1


def test_limited_fov_does_not_fill_opposite_sector():
    angles = [index * 1.8 for index in range(51)]
    image = render_coverage(spec(rays(angles=angles, fov=90.0, full_circle=False)))
    center = (700, 610)
    scale = min(1300 / 7000, 1080 / 7000)
    north_east = image.getpixel((round(center[0] + 1000 * scale), round(center[1] - 1000 * scale)))
    south_west = image.getpixel((round(center[0] - 1000 * scale), round(center[1] + 1000 * scale)))
    assert north_east != (255, 255, 255), "真实 0–90° 视场内应有覆盖"
    assert south_west == (255, 255, 255), "视场外不得补成整圆"


def test_building_shadow_gap_stays_blank_and_different_inputs_hash_differently():
    full = render_coverage(spec(rays()))
    shadow = render_coverage(spec(rays(segments=[[50.0, 400.0], [700.0, 3500.0]])))
    center = (700, 610)
    scale = min(1300 / 7000, 1080 / 7000)
    point = (round(center[0] + 550 * scale), center[1])
    assert full.getpixel(point) != (255, 255, 255)
    assert shadow.getpixel(point) == (255, 255, 255), "射线间断必须保留为空白"
    assert hashlib.sha256(full.tobytes()).hexdigest() != hashlib.sha256(shadow.tobytes()).hexdigest()


def test_forbidden_buildings_are_red_only_when_present():
    building = {"id": "b1", "height": 30, "rings": [[[-200, 0, -200], [200, 0, -200],
                                                     [200, 0, 200], [-200, 0, 200]]]}
    absent = list(render_coverage(spec(rays(), buildings=[building])).get_flattened_data())
    assert (216, 107, 118) not in absent
    present = list(render_coverage(spec(rays(), buildings=[building], forbidden=["b1"])).get_flattened_data())
    assert (216, 107, 118) in present


def test_height_layer_prefers_60_and_ray_validation_rejects_wrong_steps():
    assert coverage_height_layer([{"agl": 30}, {"agl": 100}])[0] == 30.0
    assert coverage_height_layer([{"agl": 30}, {"agl": 60}, {"agl": 100}])[0] == 60.0
    assert coverage_height_layer([])[0] == 60.0
    normalized = device() | {"position": [0.0, 60.0, 0.0],
                             "distance": 0.0}
    radius = _display_radius(normalized, [{"position": [0.0, 60.0, -3500.0], "agl": 60.0}])
    data = rays()
    data["angularStepDeg"] = 2.4
    with pytest.raises(PayloadError, match="角步长"):
        _validate_rays({"rays": data}, normalized, radius, 60.0, [{"agl": 60.0}])
    data = rays()
    data["devices"]["dev-1"]["rays"][0]["segments"] = [[500.0, 100.0]]
    with pytest.raises(PayloadError, match="无序或越界"):
        _validate_rays({"rays": data}, normalized, radius, 60.0, [{"agl": 60.0}])


def test_distance_bands_have_distinct_perceived_lightness_and_correct_radii():
    def lightness(color):
        rgb = [int(color[index:index + 2], 16) / 255 for index in (1, 3, 5)]
        linear = [value / 12.92 if value <= .04045 else ((value + .055) / 1.055) ** 2.4 for value in rgb]
        luminance = sum(value * weight for value, weight in zip(linear, (.2126, .7152, .0722)))
        return 116 * luminance ** (1 / 3) - 16

    levels = [lightness(color) for color in DISTANCE_COLORS]
    assert all(b - a >= 10 for a, b in zip(levels, levels[1:])), "相邻距离色带需有明确明度差"
    image = render_coverage(spec(rays()))
    scale = 1080 / 7000
    for distance, color in zip((900, 1500, 2500, 3250), DISTANCE_COLORS):
        # Sample well inside each physical band, away from labels and boundaries.
        angle = math.radians(40)
        pixel = (round(700 + math.sin(angle) * distance * scale),
                 round(610 - math.cos(angle) * distance * scale))
        assert image.getpixel(pixel) == tuple(int(color[j:j + 2], 16) for j in (1, 3, 5))


def test_subpixel_edges_are_antialiased_without_changing_input_or_output_size():
    import copy

    data = spec(rays())
    original = copy.deepcopy(data)
    image = render_coverage(data)
    assert data == original, "图像润色不得改写覆盖实判或几何输入"
    assert image.size == (1400, 1400) and image.mode == "RGB", "PDF图片占位尺寸保持不变"
    color = tuple(int(DISTANCE_COLORS[-1][j:j + 2], 16) for j in (1, 3, 5))
    edge_colors = set(image.crop((1100, 280, 1170, 330)).get_flattened_data())
    interpolated = []
    for pixel in edge_colors:
        fractions = [(255 - value) / (255 - channel) for value, channel in zip(pixel, color)]
        if all(.05 < value < .95 for value in fractions) and max(fractions) - min(fractions) < .08:
            interpolated.append(pixel)
    assert len(interpolated) >= 5, "曲线边缘需有多个亚像素过渡，不能直接以整数像素硬描边"


def test_dense_building_outlines_do_not_allocate_a_full_canvas_mask_per_building(monkeypatch):
    original_new = Image.new
    large_masks = []
    def new_image(mode, size, *args, **kwargs):
        if mode == "1" and size[0] >= 1400 and size[1] >= 1400:
            large_masks.append(size)
        return original_new(mode, size, *args, **kwargs)
    monkeypatch.setattr(Image, "new", new_image)
    buildings = [{"id": str(index), "rings": [[[index * 40, 0, 800], [index * 40 + 30, 0, 800],
                                               [index * 40 + 30, 0, 830], [index * 40, 0, 830]]]}
                 for index in range(24)]
    render_coverage(spec(rays(), buildings=buildings))
    assert large_masks == [], "高分辨率建筑描边不得为每栋建筑分配整幅图片大小的遮罩"
