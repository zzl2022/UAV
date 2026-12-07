# -*- coding: utf-8 -*-
"""场景几何加载。

导出文档里的平面图（点位分布图、定位图、覆盖图）需要建筑轮廓与禁部署建筑。
浏览器端只提交少量字段（场景标识 + 禁部署建筑 id），后端直接从
``public/data/sites/<scene>/<scene>-gba.json`` 读取几何，避免把十几兆的
建筑数据放进请求体。

坐标约定：``public/data/sites/*`` 里的环是场景坐标 ``[east, up, z]``，
``north = -z``；图件模块 ``figures.py`` 按同样约定绘图。
"""

from __future__ import annotations

import json
import math
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SITES_DIR = ROOT / "public" / "data" / "sites"
RECON_ID = "recon"
RECON_META = ROOT / "public" / "data" / "city.json"

_CACHE: dict[str, dict] = {}


def _custom_dirs():
    dirs = [ROOT / "public" / "data" / "custom-sites"]
    configured = os.environ.get("UAV_CUSTOM_SITES_DIR")
    if configured:
        dirs.append(Path(configured))
    return dirs


def _custom_folder(scene_id):
    for base in _custom_dirs():
        folder = base / str(scene_id)
        if folder.is_dir() and list(folder.glob("*-gba.json")):
            return folder
    return None


class SceneError(RuntimeError):
    """场景数据不可用。"""


def _read_json(path: Path):
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def _parse_rings(value):
    """``rings`` 既可能是数组，也可能是 JSON 字符串（站点数据里是字符串）。"""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError):
            return []
    if not isinstance(value, (list, tuple)):
        return []
    rings = []
    for ring in value:
        if not isinstance(ring, (list, tuple)) or len(ring) < 3:
            continue
        points = []
        for point in ring:
            if not isinstance(point, (list, tuple)) or len(point) < 2:
                continue
            try:
                east = float(point[0])
                up = float(point[1]) if len(point) > 1 else 0.0
                z = float(point[2]) if len(point) > 2 else 0.0
            except (TypeError, ValueError):
                continue
            if not (math.isfinite(east) and math.isfinite(z) and math.isfinite(up)):
                continue
            points.append([east, up, z])
        if len(points) >= 3:
            rings.append(points)
    return rings


def _as_float(value, default=0.0):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default


def list_scenes():
    """列出可用的场景目录（``public/data/sites/<id>``）。"""
    if not SITES_DIR.is_dir():
        return []
    ids = []
    for child in sorted(SITES_DIR.iterdir()):
        if child.is_dir() and list(child.glob("*-gba.json")):
            ids.append(child.name)
    return ids


def resolve_scene_id(scene_id=None, scene_name=None):
    """把前端给的场景标识/名称匹配到站点目录名。

    ``recon`` 对应仓库内的郑州重建场景（``public/data/city.json``）；自定义区域
    按 ``public/data/custom-sites/<slug>`` 或 ``UAV_CUSTOM_SITES_DIR`` 查找。
    """
    if scene_id and str(scene_id).strip().lower() == RECON_ID:
        return RECON_ID
    if scene_name and any(word in str(scene_name) for word in ("河南博物院", "郑州")):
        return RECON_ID
    scenes = list_scenes()
    if scene_id and str(scene_id) in scenes:
        return str(scene_id)
    if scene_id:
        lowered = str(scene_id).strip().lower()
        for candidate in scenes:
            if candidate.lower() == lowered:
                return candidate
        if _custom_folder(str(scene_id).strip()):
            return str(scene_id).strip()
    if scene_name:
        name = str(scene_name)
        for candidate in scenes:
            meta = _load_meta(candidate)
            title = str(meta.get("name") or "")
            if title and title == name:
                return candidate
        for candidate in scenes:
            meta = _load_meta(candidate)
            title = str(meta.get("name") or "")
            if title and name and (name in title or title.split(" ")[0] in name):
                return candidate
        if any(word in name for word in ("河南博物院", "郑州")):
            return RECON_ID
    return None


def _paths(scene_id):
    if str(scene_id) == RECON_ID:
        if not RECON_META.exists():
            raise SceneError("缺少郑州重建场景数据 public/data/city.json")
        return RECON_META, None
    folder = SITES_DIR / scene_id
    if not folder.is_dir():
        custom = _custom_folder(scene_id)
        if custom is None:
            raise SceneError(f"场景 {scene_id} 缺少几何数据")
        folder = custom
    geometry = folder / f"{scene_id}-gba.json"
    meta = folder / f"{scene_id}-gba-meta.json"
    if not geometry.exists():
        candidates = sorted(folder.glob("*-gba.json"))
        if not candidates:
            raise SceneError(f"场景 {scene_id} 缺少几何数据")
        geometry = candidates[0]
    if not meta.exists():
        candidates = sorted(folder.glob("*-gba-meta.json"))
        meta = candidates[0] if candidates else None
    return geometry, meta


def _load_meta(scene_id):
    try:
        _, meta_path = _paths(scene_id)
    except SceneError:
        return {}
    if str(scene_id) == RECON_ID:
        try:
            return _read_json(RECON_META).get("metadata") or {}
        except (OSError, ValueError):
            return {}
    if not meta_path or not meta_path.exists():
        return {}
    try:
        return _read_json(meta_path)
    except (OSError, ValueError):
        return {}


def load_scene(scene_id):
    """读取并缓存一个场景的建筑轮廓。"""
    key = str(scene_id)
    cached = _CACHE.get(key)
    if cached is not None:
        return cached
    geometry_path, meta_path = _paths(key)
    meta = _load_meta(key)
    try:
        raw = _read_json(geometry_path)
    except (OSError, ValueError) as exc:
        raise SceneError(f"场景 {key} 几何数据读取失败：{exc}") from exc
    items = raw.get("buildings") if isinstance(raw, dict) else raw
    buildings = []
    index = {}
    for item in items or ():
        if not isinstance(item, dict):
            continue
        rings = _parse_rings(item.get("rings") or item.get("ring"))
        if not rings:
            continue
        record = {
            "id": item.get("id"),
            "name": item.get("name"),
            "rings": rings,
            "height": _as_float(item.get("height")),
            "ground": _as_float(item.get("ground"), 0.0),
        }
        buildings.append(record)
        if record["id"] is not None:
            index[str(record["id"])] = record
    core = meta.get("coreBuilding") or {}
    center = meta.get("center") or [0.0, 0.0]
    scene = {
        "id": key,
        "name": meta.get("name") or key,
        "center": [float(center[0]), float(center[1])],
        "radiusMeters": _as_float(meta.get("radiusMeters"), 3000.0),
        "core": core,
        "coreCenter": [float(core.get("center", [0.0, 0.0])[0]), float(core.get("center", [0.0, 0.0])[1])]
        if core.get("center")
        else [0.0, 0.0],
        "coreName": core.get("name") or core.get("shortName"),
        "coreId": core.get("id"),
        "buildings": buildings,
        "index": index,
    }
    _CACHE[key] = scene
    return scene


def _rings_by_id(scene, ids):
    rings = []
    for raw_id in ids or ():
        record = scene["index"].get(str(raw_id))
        if record:
            rings.extend(record["rings"])
    return rings


def geometry_for(scene_id=None, scene_name=None, forbidden_ids=None, forbidden_meta=None,
                 payload_geometry=None, radii=None):
    """组装图件需要的几何：建筑、禁部署建筑（轮廓 + id）、原点。

    ``payload_geometry`` 若已提供 ``buildings`` 则优先使用（前端自己算好的场景）。
    ``forbidden_meta`` 可以是 ``[{id/east/north/...}]`` 或纯 id 列表。

    ``origin`` 统一输出为场景坐标三元组 ``[东, 上, z]``（北 = -z）：图件模块按三元组
    自动换算成 ``[东, 北]``，避免把核心中心当成 ``[东, 北]`` 造成南北反向偏移。
    """
    payload_geometry = payload_geometry or {}
    buildings = payload_geometry.get("buildings") or []
    forbidden = payload_geometry.get("forbidden") or []
    origin = payload_geometry.get("origin")
    resolved_id = resolve_scene_id(scene_id, scene_name)
    core_origin = None
    if resolved_id:
        try:
            core_center = load_scene(resolved_id)["coreCenter"]
            core_origin = [float(core_center[0]), 0.0, float(core_center[1])]
        except SceneError:
            core_origin = None
    if origin is None:
        origin = core_origin
    if not buildings and resolved_id:
        scene = load_scene(resolved_id)
        buildings = [{"id": b["id"], "rings": b["rings"], "height": b["height"], "ground": b["ground"]}
                     for b in scene["buildings"]]
        ids = []
        for item in forbidden_meta or ():
            if isinstance(item, dict):
                value = item.get("id")
            else:
                value = item
            if value is not None:
                ids.append(value)
        for value in forbidden_ids or ():
            if value is not None:
                ids.append(value)
        seen = []
        for value in ids:
            if value not in seen:
                seen.append(value)
        if not forbidden and seen:
            forbid_rings = _rings_by_id(scene, seen)
            forbidden = {"ids": seen, "rings": forbid_rings}
    return {"buildings": buildings, "forbidden": forbidden,
            "origin": origin or [0.0, 0.0, 0.0],
            "sceneId": resolved_id}


def scene_summary(scene_id):
    """给健康检查/调试用的轻量摘要。"""
    scene = load_scene(scene_id)
    return {"id": scene["id"], "name": scene["name"], "buildings": len(scene["buildings"]),
            "core": scene["coreName"], "radiusMeters": scene["radiusMeters"]}
