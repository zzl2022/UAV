# -*- coding: utf-8 -*-
"""部署方案 PDF 图件渲染器：把运行期「优化部署」数据画成与基线文档同款的 PNG。

本模块只依赖标准库 + Pillow + numpy（不使用 matplotlib / cairo / svg），
所有输出都是确定性可复现的 RGB PNG（无随机、无时间戳、无网络）。

移植来源（逐项对齐，配色/尺寸/字号/图层顺序均照抄）：
  * ``artifacts/wuxi-plan/交付文件/两页版-构建/make_figure.py``   → :func:`key_sites_figure`
  * ``artifacts/wuxi-plan/交付文件/两页版-构建/make_coverage.py`` → :func:`coverage_figure`
  * ``artifacts/wuxi-plan/build_report.py`` 的 locator 段           → :func:`layout_figure`
  * ``artifacts/wuxi-plan/01…11-*.png`` 平台截图（1680×1120）      → :func:`panel_figure`

公开函数
--------
``key_sites_figure(spec, out_path) -> str``   关键点位定位图，1450×1500
``coverage_figure(spec, out_path) -> str``    单站可视覆盖渲染图，1100×1220
``layout_figure(spec, out_path) -> str``      全部点位平面定位图，2100×1900
``panel_figure(spec, out_path) -> str``       平台面板风格示意图，1680×1120

四个函数全部返回写出的文件路径字符串；输入为空/不足/异常时不抛异常，而是画
同尺寸、带中文说明的占位图。

坐标约定（重要）
----------------
图件在「世界平面坐标」里作图：``east`` 向东为正、``north`` 向北为正，单位米。
屏幕映射为 ``x = cx + east*scale``、``y = cy - north*scale``（北在上）。

写 spec 的一侧必须注意：Three.js 场景坐标是 ``[east, up, z]``，其中
``north = -z``。本模块为了便于直接喂原始数据，允许两种写法：

* 环坐标为 2 元组 ``[east, north]`` —— 已转换好的世界平面坐标；
* 环坐标为 3 元组 ``[east, up, z]`` —— 视为场景原始坐标，内部按 ``north = -z`` 转换。

两种写法可以在不同建筑之间混用，但**同一个环内必须统一**。点位 ``points`` 建议
直接给 ``east`` / ``north`` 字段；也可给 ``position: [east, up, z]``（同样按
``north = -z`` 处理）。

调用约束（给导出模板）
----------------------
* ``forbidden`` 支持三种写法：轮廓环列表 ``[[[e, n], ...], ...]``（直接描红）；
  禁部署记录列表 ``[{"id": ..., "rings": [...]}, ...]``（按 id 命中建筑后原位上色）；
  以及 ``{"ids": [...], "rings": [...]}`` 混合写法。
* ``size`` 字段可覆盖默认尺寸，但必须与导出模板排版一致；缺省时用各函数规定值。
* 建筑数据量大：无锡场景 13000 余栋。``coverage_figure`` 内部自建 100 m 栅格索引，
  单图约 1~3 秒；四个函数之间**不共享缓存**，一次导出要出多张图时，把同一份
  buildings 列表分别传进去即可（本模块不修改入参）。
* 所有函数同步阻塞，内部有 try/except 兜底；返回值始终可直接交给 Word/PDF 排版。
"""

from __future__ import annotations

import math
import os
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

__all__ = [
    "key_sites_figure",
    "coverage_figure",
    "layout_figure",
    "panel_figure",
]

# --------------------------------------------------------------------------- #
# 配色（与基线图件 / 平台深色主题一致）
# --------------------------------------------------------------------------- #

_BG_SITE = "#f5f7fa"          # 定位图底色
_BLD_SITE = "#c8d0d7"         # 定位图建筑
_BLD_FORBID = "#d86b76"       # 定位图禁部署建筑
_RING_2KM = "#1f6f8b"         # 2 公里统计边界
_FIXED_SITE = "#0b6b4f"       # 固定站
_MOBILE_SITE = "#c27300"      # 车载站
_ORIGIN_DOT = "#101828"       # 统计原点
_INK = "#101828"              # 主文字
_INK_SOFT = "#475467"         # 次文字

_BG_COVER = "#ffffff"                 # 覆盖图底色
_SHADE_COVER = (232, 235, 238, 255)   # 遮挡区
_BLD_COVER = (203, 210, 217, 255)     # 建筑 < 60 m
_BLD_TALL = (178, 187, 197, 255)      # 建筑 >= 60 m
_FORBID_COVER = (219, 118, 128, 255)  # 禁部署建筑
_SEG_COVER = (
    (0.0, 1000.0, (17, 84, 108, 190)),
    (1000.0, 2000.0, (38, 124, 152, 175)),
    (2000.0, 3000.0, (105, 178, 205, 160)),
)

# 平台面板（深色科技风）
_PANEL_BG_TOP = (15, 23, 32)          # #0f1720
_PANEL_BG_BOT = (17, 26, 37)          # #111a24
_PANEL_BAR = (9, 16, 22)              # 标题条
_PANEL_CARD = (21, 32, 43)
_PANEL_EDGE = (33, 49, 64)
_PANEL_INSET = (14, 23, 32)
_PANEL_TEXT = (200, 212, 224)         # #c8d4e0
_PANEL_WHITE = (233, 241, 247)
_PANEL_MUTED = (125, 143, 163)
_PANEL_TEAL = (47, 214, 182)          # #2fd6b6
_PANEL_WARN = (232, 163, 61)          # #e8a33d
_PANEL_DANGER = (224, 92, 106)        # #e05c6a
_PANEL_BLUE = (108, 160, 200)

_KIND_TITLES = {
    "parameters": "推演输入与参数设置",
    "map": "部署平面与覆盖范围",
    "forbidden": "禁部署建筑与约束范围",
    "comparison": "方案对比",
    "blindspots": "盲区分布",
    "mobile": "警车移动补盲",
    "emc": "电磁兼容检查",
    "replay": "推演过程与指标",
}

# 导出管线里的图名 → 面板 kind（调用方可能直接把图名当 kind 传进来）
_KIND_ALIASES = {
    "map": "map", "map-selection": "map", "map-view": "map",
    "parameters": "parameters", "parameter": "parameters", "params": "parameters",
    "forbidden": "forbidden", "forbidden-settings": "forbidden",
    "forbidden-buildings": "forbidden", "forbidden-building": "forbidden",
    "comparison": "comparison", "compare": "comparison",
    "blindspots": "blindspots", "blindspot": "blindspots", "blind": "blindspots",
    "mobile": "mobile", "mobile-fill": "mobile",
    "emc": "emc", "emc-check": "emc",
    "replay": "replay", "replay-single": "replay", "replay-multi": "replay",
    "replay-swarm": "replay",
}


def _norm_kind(kind) -> str:
    """把调用方传入的 kind/图名归一为八种面板 kind（无法识别时按 parameters）。"""
    key = str(kind or "").strip().lower().replace("_", "-")
    return _KIND_ALIASES.get(key, "parameters")


# --------------------------------------------------------------------------- #
# 字体（Windows 系统字体，逐级回退，取不到也有兜底）
# --------------------------------------------------------------------------- #

_FONT_CANDIDATES = {
    False: (
        "C:/Windows/Fonts/msyh.ttc",
        "C:/Windows/Fonts/msyhbd.ttc",
        "simhei.ttf",
        "simsun.ttc",
        "C:/Windows/Fonts/NotoSansSC-VF.ttf",
        "/usr/share/fonts/google-noto-cjk/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/google-noto-cjk/NotoSansCJK-DemiLight.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    ),
    True: (
        "C:/Windows/Fonts/msyhbd.ttc",
        "C:/Windows/Fonts/msyh.ttc",
        "simhei.ttf",
        "simsun.ttc",
        "C:/Windows/Fonts/NotoSansSC-VF.ttf",
        "/usr/share/fonts/google-noto-cjk/NotoSansCJK-Bold.ttc",
        "/usr/share/fonts/google-noto-cjk/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    ),
}
_FONT_DIR = "C:/Windows/Fonts"
_FONT_PATH_CACHE: dict = {}
_FONT_CACHE: dict = {}


def _resolve_font_path(name: str):
    """把字体名解析成实际存在的文件路径（找不到返回 None）。"""
    if name in _FONT_PATH_CACHE:
        return _FONT_PATH_CACHE[name]
    found = None
    try:
        base = os.path.basename(name.replace("\\", "/"))
        candidates = [name, os.path.join(_FONT_DIR, base)]
        if not os.path.isabs(name):
            candidates.append(base)
        for path in candidates:
            try:
                if os.path.isfile(path) and os.path.getsize(path) > 0:
                    found = path
                    break
            except OSError:
                continue
    except Exception:
        found = None
    _FONT_PATH_CACHE[name] = found
    return found


def _font(size, bold: bool = False):
    """取指定字号的中文字体；全部缺失时退回 ``ImageFont.load_default()``。"""
    try:
        key = (max(1, int(round(float(size)))), bool(bold))
    except Exception:
        key = (20, False)
    cached = _FONT_CACHE.get(key)
    if cached is not None:
        return cached
    px = key[0]
    font = None
    for name in _FONT_CANDIDATES[key[1]]:
        path = _resolve_font_path(name)
        if not path:
            continue
        try:
            font = ImageFont.truetype(path, px)
            if font is not None:
                break
        except Exception:
            font = None
    if font is None:
        try:  # Pillow >= 10.1 支持按字号缩放的默认字体
            font = ImageFont.load_default(size=px)
        except Exception:
            try:
                font = ImageFont.load_default()
            except Exception:
                font = None
    _FONT_CACHE[key] = font
    return font


def _font_report() -> dict:
    """自测用：返回各档位实际命中的字体文件（不参与出图逻辑）。"""
    report = {}
    for bold in (False, True):
        report["bold" if bold else "regular"] = "<ImageFont.load_default>"
        for name in _FONT_CANDIDATES[bold]:
            path = _resolve_font_path(name)
            if path:
                report["bold" if bold else "regular"] = path
                break
    return report


# --------------------------------------------------------------------------- #
# 绘图笔：以「最终像素坐标」作图，内部按 scale 倍超采样，最后 LANCZOS 缩回
# --------------------------------------------------------------------------- #


class _Pen:
    """最终像素坐标的绘图封装。

    基线脚本用手工 ``K`` 倍超采样 + ``LANCZOS`` 回缩来获得平滑边缘，这里把
    同一套做法封装成笔：所有坐标、线宽、字号都按**最终像素**给，内部统一乘
    ``scale`` 后绘制，:meth:`resized` 再缩回目标尺寸。
    """

    def __init__(self, size, bg="#ffffff", scale: int = 2):
        self.w = max(1, int(size[0]))
        self.h = max(1, int(size[1]))
        self.S = max(1, int(scale))
        self.im = Image.new("RGB", (self.w * self.S, self.h * self.S), bg)
        self.d = ImageDraw.Draw(self.im)

    # -- 坐标/尺寸换算 ------------------------------------------------------
    def _p(self, x, y):
        return (x * self.S, y * self.S)

    def _b(self, box):
        return [box[0] * self.S, box[1] * self.S, box[2] * self.S, box[3] * self.S]

    def _w(self, width):
        return max(1, int(round(float(width) * self.S)))

    # -- 基本图元 ----------------------------------------------------------
    def rect(self, box, fill=None, outline=None, width: float = 1):
        self.d.rectangle(self._b(box), fill=fill, outline=outline, width=self._w(width))

    def line(self, pts, fill, width: float = 1):
        self.d.line([self._p(x, y) for x, y in pts], fill=fill, width=self._w(width))

    def polygon(self, pts, fill=None, outline=None, width: float = 1):
        self.d.polygon([self._p(x, y) for x, y in pts], fill=fill,
                       outline=outline, width=self._w(width))

    def ellipse(self, box, fill=None, outline=None, width: float = 1):
        self.d.ellipse(self._b(box), fill=fill, outline=outline, width=self._w(width))

    def arc(self, box, start, end, fill, width: float = 1):
        self.d.arc(self._b(box), start, end, fill=fill, width=self._w(width))

    # -- 文字 --------------------------------------------------------------
    def font(self, size, bold: bool = False):
        return _font(float(size) * self.S, bold)

    def measure(self, text, font):
        """文字墨迹宽度（最终像素）。"""
        try:
            return float(self.d.textbbox((0, 0), str(text), font=font)[2]) / self.S
        except Exception:
            return 0.0

    def text(self, xy, text, font, fill, align: str = "left"):
        """画一行文字；``align`` 取 left/center/right（相对给定 x 对齐）。"""
        text = "" if text is None else str(text)
        if not text:
            return
        x, y = float(xy[0]), float(xy[1])
        try:
            w = self.measure(text, font)
        except Exception:
            w = 0.0
        if align == "right":
            x -= w
        elif align == "center":
            x -= w / 2.0
        try:
            self.d.text(self._p(x, y), text, font=font, fill=fill)
        except Exception:  # 默认位图字体不支持某些参数时再兜一次
            try:
                self.d.text(self._p(x, y), text, fill=fill)
            except Exception:
                pass

    def fit(self, text, font, max_w: float) -> str:
        """把文字截断到 ``max_w`` 宽度以内，超出加省略号。"""
        text = "" if text is None else str(text)
        if not text:
            return text
        if self.measure(text, font) <= max_w:
            return text
        for cut in range(len(text) - 1, 0, -1):
            trial = text[:cut] + "…"
            if self.measure(trial, font) <= max_w:
                return trial
        return "…"

    # -- 合成/输出 ---------------------------------------------------------
    def composite_array(self, layer: np.ndarray):
        """把超采样尺寸的 RGBA numpy 蒙版合成到画面上。"""
        self.composite_image(Image.fromarray(layer, "RGBA"))

    def composite_image(self, layer):
        if layer.size != self.im.size:
            layer = layer.resize(self.im.size, Image.LANCZOS)
        merged = Image.alpha_composite(self.im.convert("RGBA"), layer.convert("RGBA"))
        self.im = merged.convert("RGB")
        self.d = ImageDraw.Draw(self.im)

    def paste(self, image: Image.Image, xy):
        """贴一张超采样尺寸的位图（xy 按最终像素给）。"""
        self.im.paste(image, (int(round(xy[0] * self.S)), int(round(xy[1] * self.S))))
        self.d = ImageDraw.Draw(self.im)

    def resized(self) -> Image.Image:
        if self.S == 1:
            return self.im.copy()
        return self.im.resize((self.w, self.h), Image.LANCZOS)

    def save(self, out_path) -> str:
        return _save_image(self.resized(), out_path)


# --------------------------------------------------------------------------- #
# 通用小工具
# --------------------------------------------------------------------------- #


def _ensure_parent(path) -> None:
    """尽最大努力创建输出目录（失败不抛异常，交给 save 报错）。"""
    try:
        Path(os.fspath(path)).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)
    except Exception:
        pass


def _save_image(im: Image.Image, out_path) -> str:
    """统一保存为 RGB PNG，返回路径字符串。"""
    path = os.fspath(out_path)
    _ensure_parent(path)
    try:
        if im.mode != "RGB":
            im = im.convert("RGB")
    except Exception:
        pass
    try:
        im.save(path, format="PNG", optimize=True)
    except Exception:
        im.save(path, format="PNG")
    return str(path)


def _brief(exc, limit: int = 80) -> str:
    """异常 → 一行短说明（用于占位图文字）。"""
    try:
        text = f"{type(exc).__name__}: {exc}"
    except Exception:
        text = "未知错误"
    text = " ".join(str(text).split())
    return text[:limit]


def _size_of(spec, default):
    """读取并校验 ``spec["size"]``，非法则用默认尺寸。"""
    try:
        size = spec.get("size")
        w, h = int(size[0]), int(size[1])
        if w >= 64 and h >= 64:
            return (w, h)
    except Exception:
        pass
    return (int(default[0]), int(default[1]))


def _as_float(value, default=0.0) -> float:
    try:
        v = float(value)
        return v if math.isfinite(v) else float(default)
    except Exception:
        return float(default)


def _fmt_num(value, unit: str = "") -> str:
    """数值 → 紧凑文字（百分比/整数/两位小数自适应）。"""
    if isinstance(value, str):
        return value if value.endswith(unit or "\0") else value + unit
    try:
        v = float(value)
    except Exception:
        return str(value)
    if not math.isfinite(v):
        return "—"
    if unit == "%":
        text = f"{v:.2f}"
        if text.endswith(".00"):
            text = text[:-3]
        return text + "%"
    if unit:
        return f"{v:g}{unit}"
    if abs(v - round(v)) < 1e-9:
        return str(int(round(v)))
    return f"{v:.2f}"


def _first_number(value):
    """从 "96.71%" / "5000×5000 m" 之类字符串里取第一个数（取不到返回 None）。"""
    try:
        if isinstance(value, (int, float)):
            return float(value)
        buf = []
        for ch in str(value):
            if ch.isdigit() or ch in "+-.":
                buf.append(ch)
            elif buf:
                break
        return float("".join(buf)) if buf else None
    except Exception:
        return None


def _rows_of(spec):
    """把 ``spec["rows"]`` 规范成 ``[[label, value], ...]``（跳过非法项）。"""
    out = []
    for row in (spec or {}).get("rows") or ():
        try:
            if isinstance(row, dict):
                out.append([row.get("label", ""), row.get("value", "")])
            elif isinstance(row, (list, tuple)) and len(row) >= 2:
                out.append([row[0], row[1]])
        except Exception:
            continue
    return out


def _series_of(spec):
    """把 ``spec["series"]`` 规范成 ``[{"label": str, "value": float}, ...]``。"""
    out = []
    for item in (spec or {}).get("series") or ():
        try:
            if isinstance(item, dict):
                out.append({"label": str(item.get("label") or ""),
                            "value": _as_float(item.get("value"), 0.0)})
            elif isinstance(item, (list, tuple)) and len(item) >= 2:
                out.append({"label": str(item[0]), "value": _as_float(item[1], 0.0)})
            else:
                out.append({"label": str(item), "value": _as_float(item, 0.0)})
        except Exception:
            continue
    return out


def _metrics_of(spec):
    """把 ``spec["metrics"]`` 规范成 ``[{"label","value","state"}, ...]``。"""
    out = []
    for item in (spec or {}).get("metrics") or ():
        if not isinstance(item, dict):
            continue
        out.append({
            "label": str(item.get("label") or ""),
            "value": str(item.get("value") if item.get("value") is not None else "—"),
            "state": str(item.get("state") or "ok").lower(),
        })
    return out


# --------------------------------------------------------------------------- #
# 数据规范化
# --------------------------------------------------------------------------- #


def _to_en(ring):
    """环坐标 → ``[(east, north), ...]``。

    2 元组按 ``(east, north)``；3 元组按场景坐标 ``(east, up, z)`` 处理，
    ``north = -z``（与 ``public/data/sites/wuxi/wuxi-gba.json`` 一致）。
    """
    out = []
    for p in ring or ():
        try:
            if p is None or len(p) < 2:
                continue
            east = float(p[0])
            north = -float(p[2]) if len(p) >= 3 else float(p[1])
            if not (math.isfinite(east) and math.isfinite(north)):
                continue
            out.append((east, north))
        except Exception:
            continue
    return out


def _rings_of(item):
    """取出建筑/记录里的环列表（兼容 ``rings`` 与单数 ``ring``）。"""
    rings = item.get("rings")
    if rings:
        return rings
    ring = item.get("ring")
    if ring:
        return [ring]
    return []


def _scene(spec) -> dict:
    """把 spec 里的建筑/禁部署/原点/半径规范化成作图用的结构。"""
    if not isinstance(spec, dict):
        spec = {}

    buildings = []
    for item in spec.get("buildings") or ():
        try:
            if not isinstance(item, dict):
                continue
            rings = _rings_of(item)
            if not rings:
                continue
            pts = _to_en(rings[0])
            if len(pts) < 3:
                continue
            height = _as_float(item.get("height")) + _as_float(item.get("ground"))
            buildings.append((pts, height, item.get("id")))
        except Exception:
            continue

    forbid_ids = set()
    forbid_rings = []
    raw_forbid = spec.get("forbidden") or ()
    try:
        if isinstance(raw_forbid, dict):
            for bid in raw_forbid.get("ids") or ():
                if bid is not None:
                    forbid_ids.add(bid)
            for ring in raw_forbid.get("rings") or ():
                pts = _to_en(ring)
                if len(pts) >= 3:
                    forbid_rings.append(pts)
        else:
            for item in raw_forbid:
                if isinstance(item, dict):
                    bid = item.get("id")
                    if bid is not None:
                        forbid_ids.add(bid)
                    for ring in _rings_of(item):
                        pts = _to_en(ring)
                        if len(pts) >= 3:
                            forbid_rings.append(pts)
                    continue
                if not isinstance(item, (list, tuple)) or not item:
                    continue
                head = item[0]
                nested = (isinstance(head, (list, tuple)) and head
                          and isinstance(head[0], (list, tuple)))
                if nested:  # 多环
                    for ring in item:
                        pts = _to_en(ring)
                        if len(pts) >= 3:
                            forbid_rings.append(pts)
                else:       # 单环
                    pts = _to_en(item)
                    if len(pts) >= 3:
                        forbid_rings.append(pts)
    except Exception:
        pass

    origin = spec.get("origin") or (0.0, 0.0)
    try:
        if len(origin) >= 3:                       # 场景坐标 [east, up, z]
            ox, oy = float(origin[0]), -float(origin[2])
        else:
            ox, oy = float(origin[0]), float(origin[1])
    except Exception:
        ox, oy = 0.0, 0.0
    if not (math.isfinite(ox) and math.isfinite(oy)):
        ox, oy = 0.0, 0.0

    core = _as_float(spec.get("coreRadiusM"), 2000.0)
    extent = _as_float(spec.get("outerExtentM"), 5000.0)
    if core <= 0:
        core = 2000.0
    if extent <= 0:
        extent = 5000.0

    return {
        "buildings": buildings,
        "forbid_ids": forbid_ids,
        "forbid_rings": forbid_rings,
        "origin": (ox, oy),
        "core": core,
        "extent": extent,
    }


def _points(spec):
    """点位列表 → ``[{code, east, north, mobile, label, up}, ...]``。"""
    out = []
    for i, p in enumerate((spec or {}).get("points") or ()):
        if not isinstance(p, dict):
            continue
        east, north = p.get("east"), p.get("north")
        if east is None or north is None:
            pos = p.get("position")
            if pos and len(pos) >= 3:
                east, north = pos[0], -_as_float(pos[2])
            elif pos and len(pos) >= 2:
                east, north = pos[0], pos[1]
        try:
            east = float(east)
            north = float(north)
        except Exception:
            continue
        if not (math.isfinite(east) and math.isfinite(north)):
            continue
        code = str(p.get("code") or f"P{i + 1:02d}")
        out.append({
            "code": code,
            "east": east,
            "north": north,
            "mobile": bool(p.get("mobile")),
            "label": str(p.get("label") or code),
            "up": _as_float(p.get("up"), 0.0),
        })
    return out


def _device(spec):
    """设备记录（覆盖图用），兼容 ``east/north/up`` 与 ``position`` 两种写法。"""
    dev = (spec or {}).get("device")
    if not isinstance(dev, dict):
        return None
    east, north = dev.get("east"), dev.get("north")
    if east is None or north is None:
        pos = dev.get("position")
        if not (pos and len(pos) >= 3):
            if pos and len(pos) >= 2:
                return {
                    "east": _as_float(pos[0]),
                    "north": _as_float(pos[1]),
                    "up": _as_float(dev.get("up"), 10.0),
                    "code": str(dev.get("code") or "S01"),
                    "name": str(dev.get("name") or ""),
                    "mobile": bool(dev.get("mobile")),
                }
            return None
        return {
            "east": _as_float(pos[0]),
            "north": -_as_float(pos[2]),
            "up": _as_float(pos[1], 10.0),
            "code": str(dev.get("code") or "S01"),
            "name": str(dev.get("name") or ""),
            "mobile": bool(dev.get("mobile")),
        }
    return {
        "east": _as_float(east),
        "north": _as_float(north),
        "up": _as_float(dev.get("up", dev.get("height")), 10.0),
        "code": str(dev.get("code") or "S01"),
        "name": str(dev.get("name") or ""),
        "mobile": bool(dev.get("mobile")),
    }


def _label_codes(spec, points):
    """需要加标签的点位 code 列表（缺省为全部点位）。"""
    if not points:
        return []
    by_code = {p["code"] for p in points}
    wanted = (spec or {}).get("keyCodes")
    if not wanted:
        return [p["code"] for p in points]
    codes = []
    for code in wanted:
        code = str(code)
        if code in by_code and code not in codes:
            codes.append(code)
    return codes


def _box_hit(box, boxes) -> bool:
    """矩形是否与已占用的标签框相交。"""
    for b in boxes:
        if not (box[2] < b[0] or box[0] > b[2] or box[3] < b[1] or box[1] > b[3]):
            return True
    return False


# --------------------------------------------------------------------------- #
# 图 1 / 图 3：平面定位图（关键点位图与全点位定位图共用同一套绘制）
# --------------------------------------------------------------------------- #


def _draw_notice(pen: _Pen, center, lines, wide: float = 760.0):
    """在画面中央画一个白底说明框（数据不足时用）。"""
    lines = [str(t) for t in lines if t]
    if not lines:
        return
    font = pen.font(24)
    line_h = 40.0
    height = line_h * len(lines) + 44
    width = max([pen.measure(t, font) for t in lines] + [320.0]) + 64
    width = max(320.0, min(width, wide))
    x, y = center
    box = (x - width / 2, y - height / 2, x + width / 2, y + height / 2)
    pen.rect(box, fill="white", outline="#c7ced7", width=2)
    ty = box[1] + 22
    for text in lines:
        pen.text((x, ty), pen.fit(text, font, width - 48), font=font, fill=_INK_SOFT, align="center")
        ty += line_h


def _sites_figure(spec, out_path, size, leg_h: float = 96.0,
                  label_px: float = 34.0, legend_px: float = 29.0) -> str:
    """平面定位图主绘制（图 1 与图 3 共用，参数化尺寸与标签密度）。"""
    W, H = size
    scene = _scene(spec)
    points = _points(spec)
    origin_e, origin_n = scene["origin"]

    # 底图跨度：基线 5600 = outerExtentM(5000) × 1.12（四周留边）；
    # 完整版 v3 通过 viewFactor 再向外扩一圈，显示更多周边建筑。
    span = max(scene["extent"] * _as_float(spec.get("viewFactor"), 1.12), 1.0)
    if spec.get("fitPoints") and points:
        max_offset = max(max(abs(p["east"] - origin_e), abs(p["north"] - origin_n)) for p in points)
        span = max(span, max_offset * 2.3)
    scale = (H - leg_h) / span
    cx, cy = W / 2.0, (H - leg_h) / 2.0

    def xy(east, north):
        return (cx + (east - origin_e) * scale, cy - (north - origin_n) * scale)

    pen = _Pen((W, H), _BG_SITE, 2)
    forbid_ids = scene["forbid_ids"]

    # -- 建筑（禁部署按 id 命中则同层描红，与基线一致）------------------------
    for pts, _height, bid in scene["buildings"]:
        fill = _BLD_FORBID if (bid is not None and bid in forbid_ids) else _BLD_SITE
        pen.polygon([xy(e, n) for e, n in pts], fill=fill)
    for pts in scene["forbid_rings"]:
        pen.polygon([xy(e, n) for e, n in pts], fill=_BLD_FORBID)

    # -- 2 公里统计边界 + 统计原点 ------------------------------------------
    rr = scene["core"] * scale
    ring_width = 6 if _as_float(spec.get("viewFactor"), 1.12) > 1.2 else 4
    pen.ellipse((cx - rr, cy - rr, cx + rr, cy + rr), outline=_RING_2KM, width=ring_width)
    pen.ellipse((cx - 7, cy - 7, cx + 7, cy + 7), fill=_ORIGIN_DOT)

    # -- 点位圆点 ----------------------------------------------------------
    dots = []
    for p in points:
        x, y = xy(p["east"], p["north"])
        color = _MOBILE_SITE if p["mobile"] else _FIXED_SITE
        pen.ellipse((x - 9, y - 9, x + 9, y + 9), fill=color, outline="white", width=2)
        dots.append(((x, y), 12.0))

    # -- 关键点位：白底标签 + 引线，8 方位 / 多档距离 / 碰撞检测 ------------
    label_font = pen.font(label_px, bold=True)
    by_code = {p["code"]: p for p in points}
    boxes = []
    map_bottom = H - leg_h
    for code in _label_codes(spec, points):
        p = by_code.get(code)
        if p is None:
            continue
        x, y = xy(p["east"], p["north"])
        text = p["label"]
        tw = pen.measure(text, label_font)
        th = label_px
        pad = 6.0
        bw, bh = tw + 2 * pad, th + 2 * pad
        best = None
        # 第一轮：5 档距离 × 8 方位，同时避开已占标签框与其它点位圆点
        # 第二轮（放宽）：更远距离，允许压到点位圆点但仍避开标签框
        for round_no in (0, 1):
            dists = (70, 95, 120, 150, 185) if round_no == 0 else (235, 290, 350, 430)
            for dist in dists:
                for k in range(8):
                    ang = math.radians(k * 45 + 22.5)
                    bx = x + math.cos(ang) * dist
                    by = y + math.sin(ang) * dist
                    box = (bx - bw / 2, by - bh / 2, bx + bw / 2, by + bh / 2)
                    if box[0] < 10 or box[1] < 10 or box[2] > W - 10 or box[3] > map_bottom - 10:
                        continue
                    if _box_hit(box, boxes):
                        continue
                    if round_no == 0:
                        hit = False
                        for (dx, dy), dr in dots:
                            if (box[0] - dr < dx < box[2] + dr) and (box[1] - dr < dy < box[3] + dr):
                                hit = True
                                break
                        if hit:
                            continue
                    best = box
                    break
                if best:
                    break
            if best:
                break
        if best is None:  # 兜底：右上偏移后强制夹进画幅
            bx = min(max(x + 40, 10 + bw / 2), W - 10 - bw / 2)
            by = min(max(y - 100, 10 + bh / 2), map_bottom - 10 - bh / 2)
            best = (bx - bw / 2, by - bh / 2, bx + bw / 2, by + bh / 2)
        boxes.append(best)

        # 引线：标签中心 → 点位，止于标签边缘（先画线再画白底，线尾被盖住）
        lx, ly = (best[0] + best[2]) / 2, (best[1] + best[3]) / 2
        vx, vy = x - lx, y - ly
        norm = math.hypot(vx, vy)
        if norm > 1e-6:
            t = min((bw / 2) / abs(vx / norm), (bh / 2) / abs(vy / norm))
            pen.line([(x, y), (lx + vx / norm * t, ly + vy / norm * t)], fill="#1f2937", width=2)
        pen.rect(best, fill="white", outline="#1f2937", width=2)
        pen.text((best[0] + pad, best[1] + pad - 2), text, font=label_font, fill="#111827")

    # -- 底部图例条 --------------------------------------------------------
    lg = H - leg_h
    pen.rect((0, lg, W, H), fill="white")
    pen.line([(0, lg), (W, lg)], fill="#d0d5dd", width=2)
    legend_font = pen.font(legend_px)
    items = (
        (_FIXED_SITE, "固定站"),
        (_MOBILE_SITE, "车载站"),
        (_BLD_FORBID, "禁部署建筑"),
        (_RING_2KM, "2公里边界"),
        (_ORIGIN_DOT, "核心中心"),
    )
    xx = 22.0
    for color, name in items:
        pen.ellipse((xx, lg + 30, xx + 17, lg + 47), fill=color)
        pen.text((xx + 25, lg + 24), name, font=legend_font, fill="#1f2937")
        xx += 25 + pen.measure(name, legend_font) + 30

    # -- 右上指北针 --------------------------------------------------------
    pen.text((W - 120, 44), "北", font=legend_font, fill="#1f2937")
    pen.line([(W - 62, 70), (W - 62, 26)], fill="#1f2937", width=2)
    pen.polygon([(W - 62, 18), (W - 71, 34), (W - 53, 34)], fill="#1f2937")

    # -- 左上 1 公里比例尺 -------------------------------------------------
    bar = 1000.0 * scale
    sb_x, sb_y = 30.0, 46.0
    pen.line([(sb_x, sb_y), (sb_x + bar, sb_y)], fill="#1f2937", width=3)
    for t in (0.0, bar):
        pen.line([(sb_x + t, sb_y - 6), (sb_x + t, sb_y + 6)], fill="#1f2937", width=3)
    pen.text((sb_x + bar + 10, sb_y - 18), "1 km", font=legend_font, fill="#1f2937")

    # -- 数据缺失说明（保持同尺寸与版式）-----------------------------------
    notes = []
    if not scene["buildings"]:
        notes.append("未提供建筑轮廓数据，底图为空白示意。")
    if not points:
        notes.append("未提供可用点位数据，本页仅示意统计范围与图例。")
    if notes:
        _draw_notice(pen, (W / 2.0, (H - leg_h) / 2.0 + 110), notes, wide=W - 80)

    return pen.save(out_path)


def key_sites_figure(spec: dict, out_path) -> str:
    """关键点位定位图（1450×1500）。

    精确移植 ``make_figure.py``：``K=2`` 超采样 + LANCZOS、底部图例条高 96、
    ``scale = (H-96)/5600``、建筑/禁部署/2 公里圈/固定站/车载站配色与线宽、
    关键点位 8 方位引线避让标签（圆点 r=9、白边 2）、右上指北针、左上 1 km
    比例尺（字号 34 / 29）。

    spec::

        {"buildings": [{"rings": [[east, north], ...], "height": 45.3}],
         "forbidden": [[[east, north], ...], ...],
         "origin": [east, north],
         "coreRadiusM": 2000.0, "outerExtentM": 5000.0,
         "points": [{"code": "S06", "east": 12.0, "north": 497.0, "mobile": False}],
         "keyCodes": ["S06", "S25", ...],
         "size": [1450, 1500]}
    """
    size = _size_of(spec, (1450, 1500))
    try:
        return _sites_figure(spec, out_path, size, leg_h=96.0, label_px=34.0, legend_px=29.0)
    except Exception as exc:  # 任何异常都退回占位图，绝不向上抛
        return _placeholder(out_path, size, "关键点位定位图",
                            ("图件渲染失败，已输出占位图。", _brief(exc)))


def layout_figure(spec: dict, out_path) -> str:
    """全部装备点位 + 禁部署建筑平面定位图（2100×1900）。

    基线对应 ``artifacts/wuxi-plan/locator.png``：底图 5000 米见方、四周留边，
    全部点位的 S 编号都带标签。复用图 1 的绘制流程，仅尺寸、标签字号与标签密度
    不同（30 个标签时字号降到 30 px，避让允许两轮）。
    """
    size = _size_of(spec, (2100, 1900))
    try:
        return _sites_figure(spec, out_path, size, leg_h=96.0, label_px=30.0, legend_px=29.0)
    except Exception as exc:
        return _placeholder(out_path, size, "全部点位平面定位图",
                            ("图件渲染失败，已输出占位图。", _brief(exc)))


def cover_scene_figure(spec: dict, out_path) -> str:
    """封面低对比度建筑轮廓图：只画建筑与核心边界，不标点位、不带图例。"""
    size = _size_of(spec, (2000, 1100))
    W, H = size
    try:
        scene = _scene(spec)
        origin_e, origin_n = scene["origin"]
        span = max(scene["extent"] * 1.15, 1.0)
        scale = min((W - 100) / span, (H - 100) / span)
        cx, cy = W / 2.0, H / 2.0

        def xy(east, north):
            return (cx + (east - origin_e) * scale, cy - (north - origin_n) * scale)

        pen = _Pen((W, H), "#ffffff", 2)
        forbid_ids = scene["forbid_ids"]
        for pts, _height, bid in scene["buildings"]:
            forbidden = bid is not None and bid in forbid_ids
            pen.polygon([xy(e, n) for e, n in pts],
                        fill="#e6dddd" if forbidden else "#e9edf0",
                        outline="#c2cbd2", width=2)
        for pts in scene["forbid_rings"]:
            pen.polygon([xy(e, n) for e, n in pts], fill="#e6dddd", outline="#c2cbd2", width=2)
        rr = scene["core"] * scale
        pen.ellipse((cx - rr, cy - rr, cx + rr, cy + rr), outline="#dde3e8", width=3)
        return pen.save(out_path)
    except Exception as exc:
        return _placeholder(out_path, size, "场景俯视底图",
                            ("图件渲染失败，已输出占位图。", _brief(exc)))


# --------------------------------------------------------------------------- #
# 图 2：单站可视覆盖渲染图
# --------------------------------------------------------------------------- #

_AZ = 1440          # 方位扫描条数（0.25°/条）
_COV_STEP = 5.0     # 距离步长（米）
_COV_K = 2          # 超采样倍数
_COV_LEG = 120      # 底部图例条高度


def _points_in_ring(verts: np.ndarray, xs: np.ndarray, ys: np.ndarray) -> np.ndarray:
    """奇偶射线法（向量化）：点是否在环内，公式与基线 ``inside`` 完全一致。"""
    inside = np.zeros(xs.shape, dtype=bool)
    n = int(verts.shape[0])
    if n < 3:
        return inside
    j = n - 1
    for i in range(n):
        xi, yi = verts[i, 0], verts[i, 1]
        xj, yj = verts[j, 0], verts[j, 1]
        cond = ((yi > ys) != (yj > ys)) & (xs < (xj - xi) * (ys - yi) / (yj - yi + 1e-12) + xi)
        inside ^= cond
        j = i
    return inside


def _cell_index(boxes, cell: float = 100.0):
    """建筑 100 m 栅格索引（与基线同粒度）：包围盒覆盖到的格子都登记。"""
    bins = {}
    for idx, (minx, maxx, miny, maxy) in enumerate(boxes):
        gx0, gx1 = int(math.floor(minx / cell)), int(math.floor(maxx / cell))
        gy0, gy1 = int(math.floor(miny / cell)), int(math.floor(maxy / cell))
        for gx in range(gx0, gx1 + 1):
            base = gx * 1000003
            for gy in range(gy0, gy1 + 1):
                bins.setdefault(base + gy, []).append(idx)
    return bins


def _ground_heights(sample_e, sample_n, verts, boxes, heights, bins, cell: float = 100.0):
    """采样点建筑高度表（取覆盖该点建筑的最高高度）。

    性能优化（相对基线）：基线按「每个方位 × 每个步长」调用 ``ground_height``，
    共 1440×600 = 86.4 万次 Python 调用，每次都要做一次 dict 查找 + 若干次纯
    Python 的点在多边形内判定。这里把同一件事向量化，结果与基线逐点一致：

    1. 建筑按 100 m 栅格建索引（与基线同粒度，包围盒覆盖到的格子都登记）；
    2. 采样点按自身所在格子分桶（一次 ``argsort`` + ``unique`` 完成）；
    3. 只对「格子内确实有采样点」的建筑做 numpy 包围盒预筛，再向量化做点在
       多边形内判定，最后对命中的采样点取 ``max(高度)``。

    Python 层循环量从 86 万次降到约 2 万次（格子数 × 格内建筑数）。
    """
    flat_e = np.ascontiguousarray(sample_e.ravel(), dtype=np.float64)
    flat_n = np.ascontiguousarray(sample_n.ravel(), dtype=np.float64)
    best = np.zeros(flat_e.size, dtype=np.float32)
    if flat_e.size == 0:
        return best.reshape(np.shape(sample_e))

    cell_x = np.floor(flat_e / cell).astype(np.int64)
    cell_y = np.floor(flat_n / cell).astype(np.int64)
    key = cell_x * 1000003 + cell_y
    order = np.argsort(key, kind="stable")
    sorted_key = key[order]
    uniq, starts = np.unique(sorted_key, return_index=True)
    bounds = [int(v) for v in starts] + [int(sorted_key.size)]

    for gi in range(uniq.size):
        cand = bins.get(int(uniq[gi]))
        if not cand:
            continue
        idxs = order[bounds[gi]:bounds[gi + 1]]
        pe = flat_e[idxs]
        pn = flat_n[idxs]
        pe_min, pe_max = float(pe.min()), float(pe.max())
        pn_min, pn_max = float(pn.min()), float(pn.max())
        local = np.arange(idxs.size)
        for bi in cand:
            minx, maxx, miny, maxy = boxes[bi]
            if maxx < pe_min or minx > pe_max or maxy < pn_min or miny > pn_max:
                continue
            mask = (pe >= minx) & (pe <= maxx) & (pn >= miny) & (pn <= maxy)
            if not mask.any():
                continue
            ii = local[mask]
            ins = _points_in_ring(verts[bi], pe[ii], pn[ii])
            if not ins.any():
                continue
            jj = idxs[ii[ins]]
            best[jj] = np.maximum(best[jj], heights[bi])
    return best.reshape(np.shape(sample_e))


def _coverage_angles(scene, device, ext: float, target: float):
    """方位 × 距离的「最大仰角 run」表 + 15 点方位向滑动平均。

    与 ``make_coverage.py`` 的 ``ang`` 表逐格一致：``run`` 是沿射线自近及远
    的最大 ``(地面高 - 站高)/距离``，再对方位向做 15 格滑动平均。
    """
    verts, boxes, heights = [], [], []
    for pts, h, _bid in scene["buildings"]:
        arr = np.asarray(pts, dtype=np.float64)
        if arr.ndim != 2 or arr.shape[0] < 3:
            continue
        verts.append(arr)
        xs, ys = arr[:, 0], arr[:, 1]
        boxes.append((float(xs.min()), float(xs.max()), float(ys.min()), float(ys.max())))
        heights.append(float(h))
    bins = _cell_index(boxes)

    na = max(1, int(ext / _COV_STEP))
    ds = np.arange(1, na + 1, dtype=np.float64) * _COV_STEP
    angles = 2.0 * math.pi * np.arange(_AZ, dtype=np.float64) / _AZ
    sample_e = device["east"] + np.cos(angles)[:, None] * ds[None, :]
    sample_n = device["north"] + np.sin(angles)[:, None] * ds[None, :]
    ground = _ground_heights(sample_e, sample_n, verts, boxes, heights, bins)

    slope = (ground.astype(np.float64) - device["up"]) / ds[None, :]
    ang = np.maximum.accumulate(slope, axis=1).astype(np.float32)

    # 方位向 15 点循环滑动平均（等价基线 pad + roll 写法）
    pad = np.concatenate([ang[-7:], ang, ang[:7]], axis=0)
    acc = np.zeros_like(pad)
    for k in range(15):
        acc += np.roll(pad, k, axis=0)
    ang = (acc[7:-7] / 15.0).astype(np.float32)
    return ang, na


def _shadow_sector(ang, na: int, target: float, station_up: float):
    """最宽的「射程不足 900 m」扇区（度），用于标注高层遮挡。"""
    ds = np.arange(1, na + 1, dtype=np.float64) * _COV_STEP
    good = (target - station_up) / ds[None, :] >= ang
    idx = np.where(good.any(axis=1), na - 1 - np.argmax(good[:, ::-1], axis=1), -1)
    reach = np.where(idx >= 0, ds[np.clip(idx, 0, na - 1)], 0.0)
    short = reach < 900.0
    if not short.any():
        return 0.0, 0.0
    ext2 = np.concatenate([short, short])
    best_width, best_start = 0, 0
    for i in range(_AZ):
        if short[i] and (i == 0 or not short[i - 1]):
            j = i
            guard = 0
            while ext2[j] and guard < ext2.size:
                j += 1
                guard += 1
            if j - i > best_width:
                best_width, best_start = j - i, i
    width = min(best_width, _AZ)
    mid = (best_start + width / 2.0) / _AZ * 360.0
    return float(width / 4.0), float(mid)


def _coverage_map(scene, device, ext: float, target: float, side: int) -> Image.Image:
    """覆盖图主图（side × side，含 K 倍超采样），返回 RGB 位图。"""
    k = _COV_K
    pen = _Pen((side, side), _BG_COVER, k)

    if device is None:
        for g in range(0, side, 100):
            pen.line([(g, 0), (g, side)], fill=(238, 241, 244), width=1)
            pen.line([(0, g), (side, g)], fill=(238, 241, 244), width=1)
        _draw_notice(pen, (side / 2.0, side / 2.0),
                     ("未提供设备站位数据，覆盖范围未计算。",), wide=side - 80)
        return pen.resized()

    ang, na = _coverage_angles(scene, device, ext, target)
    width_deg, mid = _shadow_sector(ang, na, target, device["up"])

    px = side * k
    mpp = ext * 2.0 / px
    xs = ((np.arange(px, dtype=np.float32) + 0.5) * mpp - ext).astype(np.float32)
    dist = np.hypot(xs[None, :], xs[:, None]).astype(np.float32)
    theta = np.mod(np.arctan2(xs[:, None], xs[None, :]), 2.0 * np.pi).astype(np.float32)
    a_idx = (theta / (2.0 * np.pi) * _AZ).astype(np.int32) % _AZ
    d_idx = np.clip((dist / _COV_STEP - 1).astype(np.int32), 0, na - 1)
    need = np.divide(target - device["up"], dist, out=np.zeros_like(dist), where=dist > 1.0)
    vis = (need >= ang[a_idx, d_idx]) & (dist > 55.0) & (dist <= ext)
    del theta, a_idx, d_idx, need

    # -- 建筑遮挡区 --------------------------------------------------------
    layer = np.zeros((px, px, 4), dtype=np.uint8)
    layer[(~vis) & (dist <= ext)] = _SHADE_COVER
    pen.composite_array(layer)

    # -- 建筑（<60 m / >=60 m 两档灰，禁部署描红）--------------------------
    forbid_ids = scene["forbid_ids"]
    for pts, height, bid in scene["buildings"]:
        fill = _FORBID_COVER if (bid is not None and bid in forbid_ids) else (
            _BLD_TALL if height >= 60.0 else _BLD_COVER)
        pen.polygon([((e + ext) / mpp / k, (ext - n) / mpp / k) for e, n in pts], fill=fill)

    # -- 距离分段着色 ------------------------------------------------------
    for lo, hi, col in _SEG_COVER:
        layer[:] = 0
        layer[vis & (dist >= lo) & (dist < hi)] = col
        pen.composite_array(layer)
    del layer, vis

    # -- 叠加层：2 公里虚线圈 / 核心方块 / 设备三角 / 白底标签 --------------
    overlay = Image.new("RGBA", (px, px), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    origin_e, origin_n = scene["origin"]
    scale_px = side / 1100.0  # 只有默认尺寸时等于 1，非默认尺寸下同比例缩放标注
    f_lab = _font(34 * k)
    f_small = _font(29 * k)

    def to_ss(east, north):
        return ((east + ext) / mpp, (ext - north) / mpp)

    cx, cy = to_ss(origin_e, origin_n)
    r2 = scene["core"] / mpp
    for deg in range(0, 360, 4):
        a1, a2 = math.radians(deg), math.radians(deg + 2)
        od.line([(cx + r2 * math.cos(a1), cy - r2 * math.sin(a1)),
                 (cx + r2 * math.cos(a2), cy - r2 * math.sin(a2))],
                fill=(24, 96, 122, 200), width=3 * k)

    od.rectangle((cx - 10 * k, cy - 10 * k, cx + 10 * k, cy + 10 * k), fill=(16, 24, 40, 255))
    sx, sy = to_ss(device["east"], device["north"])
    od.polygon([(sx, sy - 18 * k), (sx - 16 * k, sy + 13 * k), (sx + 16 * k, sy + 13 * k)],
               fill=(198, 40, 40, 255), outline=(255, 255, 255, 255), width=3 * k)

    def tag(text, x, y, color="#101828", size=None, anchor="lm", leader=None):
        """白底标签 + 引线（基线 tag 的等价实现，超采样坐标）。"""
        font = size or f_lab
        try:
            tw = od.textbbox((0, 0), text, font=font)[2]
        except Exception:
            tw = 0
        hh = 40 * k
        if anchor == "mm":
            box = (x - tw / 2 - 8 * k, y - hh / 2, x + tw / 2 + 8 * k, y + hh / 2)
            od.rectangle(box, fill=(255, 255, 255, 240), outline=(110, 122, 136, 220),
                         width=3 * k)
            od.text((x - tw / 2, y - 15 * k), text, font=font, fill=color)
            return
        box = (x, y - hh / 2, x + tw + 16 * k, y + hh / 2)
        if leader:
            tx, ty = leader
            ex = box[2] if tx > box[2] else (box[0] if tx < box[0] else (box[0] + box[2]) / 2)
            od.line([(ex, y), (tx, ty)], fill=(90, 100, 112, 235), width=3 * k)
            od.ellipse((tx - 5 * k, ty - 5 * k, tx + 5 * k, ty + 5 * k), fill=(90, 100, 112, 255))
        od.rectangle(box, fill=(255, 255, 255, 240), outline=(110, 122, 136, 220), width=3 * k)
        od.text((x + 8 * k, y - 15 * k), text, font=font, fill=color)

    # 设备标签：S06 02C 三坐标雷达 高11米
    name = " ".join(str(device.get("name") or "").split())[:14]
    dev_text = " ".join(t for t in (device["code"], name,
                                    f"高{device['up']:.0f}米" if device["up"] else "") if t)
    tag(dev_text, sx + 40 * k * scale_px, sy - 34 * k * scale_px, color="#a61b1b",
        size=f_small, leader=(sx + 16 * k, sy - 16 * k))

    # 市民中心（统计原点）
    core_label = "市民中心"
    tag(core_label, cx - 300 * k * scale_px, cy + 96 * k * scale_px, size=f_small,
        leader=(cx - 16 * k, cy + 10 * k))
    # 2 公里统计圈
    c2y = cy + r2
    ring_text = f"{scene['core'] / 1000.0:g}公里统计圈"
    tag(ring_text, cx - 120 * k * scale_px, c2y - 54 * k * scale_px, color="#184e63",
        size=f_small, leader=(cx - 26 * k, c2y - 12 * k))
    # 高层遮挡（最宽阴影扇区中点方向）
    if width_deg >= 1.0:
        ang_mid = math.radians(mid)
        tag("高层遮挡",
            cx + math.cos(ang_mid) * 2450.0 / mpp + 110 * k * scale_px,
            cy - math.sin(ang_mid) * 2450.0 / mpp + 60 * k * scale_px,
            size=f_small, color="#5b6470",
            leader=(cx + math.cos(ang_mid) * 1650.0 / mpp,
                    cy - math.sin(ang_mid) * 1650.0 / mpp))

    # 指北针 & 比例尺
    od.text((px - 130 * k, 20 * k), "北", font=f_lab, fill="#101828")
    od.line([(px - 100 * k, 100 * k), (px - 100 * k, 44 * k)], fill="#101828", width=4 * k)
    od.polygon([(px - 100 * k, 30 * k), (px - 109 * k, 54 * k), (px - 91 * k, 54 * k)],
               fill="#101828")
    bar = 1000.0 / mpp
    od.line([(54 * k, px - 54 * k), (54 * k + bar, px - 54 * k)], fill="#101828", width=5 * k)
    od.line([(54 * k, px - 66 * k), (54 * k, px - 42 * k)], fill="#101828", width=4 * k)
    od.line([(54 * k + bar, px - 66 * k), (54 * k + bar, px - 42 * k)],
            fill="#101828", width=4 * k)
    od.text((54 * k + bar + 12 * k, px - 74 * k), "1 公里", font=f_small, fill="#101828")

    pen.composite_image(overlay)

    if not scene["buildings"]:
        notes = pen.font(26)
        pen.text((side / 2.0, side - 110), "未提供建筑轮廓，遮挡未计算（图示为自由空间）",
                 font=notes, fill=_INK_SOFT, align="center")
    return pen.resized()


def _coverage_canvas(main: Image.Image, size, ext: float) -> Image.Image:
    """把主图贴到底图上，并补下方图例条（高 120）与说明文字。"""
    w, h = size
    side = main.size[0]
    canvas = Image.new("RGB", (w, h), "white")
    canvas.paste(main, ((w - side) // 2, 0))
    dd = ImageDraw.Draw(canvas)
    f_l = _font(30)
    ly = side + 16
    items = (
        ((17, 84, 108), "1公里内"),
        ((38, 124, 152), "1—2公里"),
        ((105, 178, 205), "2—3公里"),
        ((232, 235, 238), "建筑遮挡"),
        ((219, 118, 128), "禁部署建筑"),
    )
    x0 = 22.0
    for col, name in items:
        if x0 > w - 60:
            break
        dd.rectangle((x0, ly, x0 + 26, ly + 24), fill=col, outline=(120, 132, 145))
        dd.text((x0 + 32, ly - 3), name, font=f_l, fill="#1f2937")
        try:
            tw = dd.textbbox((0, 0), name, font=f_l)[2]
        except Exception:
            tw = len(name) * 30
        x0 += 32 + tw + 24
    note = (f"半径 {ext / 1000.0:g} 公里显示范围，遮挡按模型建筑高度计算，"
            f"方位按 1.8 度平滑。")
    dd.text((22, side + 64), note, font=f_l, fill="#475467")
    return canvas


def coverage_figure(spec: dict, out_path) -> str:
    """单站可视覆盖渲染图（1100×1220）。

    精确移植 ``make_coverage.py``：``AZ=1440 / STEP=5.0 / RMAX=3000`` 方位扫描、
    100 m 网格建筑索引、点在多边形内、仰角 run 最大值表（15 点滑动平均）、
    ``K=2`` 超采样、``EXT=3000``、``TARGET=60``、
    ``vis = (need >= ang) & (D > 55) & (D <= EXT)``；遮挡区 ``#e8ebee``、
    建筑 ``#cbd2d9``(<60 m) / ``#b2bbc5``(>=60 m)、禁部署 ``#db7680``、
    距离分段三段着色、2 公里虚线圈、核心方块、设备红色三角、白底标签 + 引线、
    指北针、1 公里比例尺、下方图例高 120 + 说明文字。

    spec::

        {"device": {"code": "S06", "east": 12.0, "north": 497.0, "mobile": False, "up": 11.0},
         "buildings": [{"rings": [[e, n], ...], "height": 45.3}],
         "forbidden": [[[e, n], ...], ...],
         "origin": [e, n], "coreRadiusM": 2000.0, "radiusM": 3000.0,
         "targetHeightM": 60.0, "size": [1100, 1220]}
    """
    size = _size_of(spec, (1100, 1220))
    try:
        w, h = size
        side = int(min(w, h - _COV_LEG))
        if side < 64:
            side = max(64, int(min(w, h) - 1))
        spec = spec if isinstance(spec, dict) else {}
        ext = _as_float(spec.get("radiusM"), 3000.0)
        if ext <= 0:
            ext = 3000.0
        target = _as_float(spec.get("targetHeightM"), 60.0)
        if target <= 0:
            target = 60.0
        scene = _scene(spec)
        device = _device(spec)
        main = _coverage_map(scene, device, ext, target, side)
        return _save_image(_coverage_canvas(main, (w, h), ext), out_path)
    except Exception as exc:
        return _placeholder(out_path, size, "单站可视覆盖图",
                            ("图件渲染失败，已输出占位图。", _brief(exc)))


# --------------------------------------------------------------------------- #
# 图 4：平台面板风格示意图（1680×1120）
# --------------------------------------------------------------------------- #


def _panel_backdrop(pen: _Pen, w: float, h: float):
    """深色渐变底 + 细密科技网格线。"""
    steps = max(1, int(h / 4))
    for i in range(steps):
        y0 = i * 4.0
        t = y0 / max(1.0, h - 1.0)
        col = tuple(int(round(a + (b - a) * t))
                    for a, b in zip(_PANEL_BG_TOP, _PANEL_BG_BOT))
        pen.rect((0, y0, w, y0 + 4.0), fill=col)
    grid = (24, 35, 46)
    for x in range(0, int(w) + 1, 40):
        pen.line([(x, 56), (x, h)], fill=grid, width=1)
    for y in range(56, int(h) + 1, 40):
        pen.line([(0, y), (w, y)], fill=grid, width=1)


def _panel_topbar(pen: _Pen, w: float, spec: dict):
    """顶部标题条：蜂窝/雷达图标 + 白色 26 px 标题 + 右侧副标题。"""
    bar_h = 56.0
    pen.rect((0, 0, w, bar_h), fill=_PANEL_BAR)
    pen.rect((0, 0, w, 2), fill=(20, 40, 52))
    pen.rect((0, bar_h - 2, w, bar_h), fill=(24, 54, 68))

    # 左侧图标：六边形 + 雷达弧（简单几何图形代替平台 logo）
    icx, icy, r = 40.0, 28.0, 13.0
    hex_pts = [(icx + r * math.cos(math.radians(60 * i - 30)),
                icy + r * math.sin(math.radians(60 * i - 30))) for i in range(6)]
    pen.polygon(hex_pts, fill=(13, 32, 40), outline=_PANEL_TEAL, width=2)
    pen.arc((icx - 6, icy - 6, icx + 6, icy + 6), 200, 340, fill=(64, 176, 154), width=1)
    pen.arc((icx - 9.5, icy - 9.5, icx + 9.5, icy + 9.5), 200, 340, fill=(38, 116, 106), width=1)
    pen.line([(icx, icy), (icx + 8, icy - 5)], fill=_PANEL_TEAL, width=2)

    title = str(spec.get("title") or "优化部署推演")
    pen.text((72, 12), pen.fit(title, pen.font(26, True), w * 0.62),
             font=pen.font(26, True), fill=_PANEL_WHITE)
    subtitle = str(spec.get("subtitle") or "")
    if subtitle:
        pen.text((w - 24, 20), pen.fit(subtitle, pen.font(18), w * 0.3),
                 font=pen.font(18), fill=(118, 148, 164), align="right")
    pen.line([(24, bar_h + 2), (24 + 56, bar_h + 2)], fill=_PANEL_TEAL, width=2)


def _panel_sidebar(pen: _Pen, box, spec: dict):
    """左侧 320 px 侧栏：参数键值对。"""
    x0, y0, x1, y1 = box
    pen.rect((x0, y0, x1, y1), fill=_PANEL_CARD, outline=_PANEL_EDGE, width=1)
    pen.rect((x0, y0, x0 + 3, y0 + 44), fill=_PANEL_TEAL)
    pen.text((x0 + 16, y0 + 13), "参数与数据", font=pen.font(20, True), fill=_PANEL_TEAL)
    pen.text((x1 - 16, y0 + 17), f"{len(_rows_of(spec))} 项",
             font=pen.font(15), fill=_PANEL_MUTED, align="right")

    rows = _rows_of(spec)
    y = y0 + 56
    row_h = 52.0
    f_lab, f_val = pen.font(17), pen.font(19, True)
    if not rows:
        pen.text((x0 + 16, y + 6), "未提供参数键值", font=pen.font(17), fill=_PANEL_MUTED)
        return
    max_rows = max(1, int((y1 - y - 10) // row_h))
    shown = rows[:max_rows]
    for i, (label, value) in enumerate(shown):
        pen.text((x0 + 16, y + 8), pen.fit(str(label), f_lab, x1 - x0 - 32),
                 font=f_lab, fill=_PANEL_MUTED)
        pen.text((x0 + 16, y + 26), pen.fit(str(value), f_val, x1 - x0 - 32),
                 font=f_val, fill=(214, 224, 234))
        if i < len(shown) - 1:
            pen.line([(x0 + 16, y + row_h - 1), (x1 - 16, y + row_h - 1)],
                     fill=(28, 41, 55), width=1)
        y += row_h
    if len(shown) < len(rows):
        pen.text((x0 + 16, y + 2), f"… 其余 {len(rows) - len(shown)} 项未显示",
                 font=pen.font(15), fill=(96, 112, 128))


def _panel_metrics(pen: _Pen, box, metrics) -> float:
    """指标卡（右上角）；返回内容区的起始 y。"""
    x0, y0, x1 = box
    items = [m for m in metrics if m.get("label") or m.get("value")][:4]
    if not items:
        return y0
    mw, mh, gap = 196.0, 74.0, 12.0
    n = len(items)
    x = x1 - n * mw - (n - 1) * gap
    for m in items:
        state = m.get("state") or "ok"
        color = {"ok": _PANEL_TEAL, "warn": _PANEL_WARN, "fail": _PANEL_DANGER}.get(
            state, _PANEL_TEAL)
        pen.rect((x, y0, x + mw, y0 + mh), fill=_PANEL_INSET, outline=(32, 47, 62), width=1)
        pen.rect((x, y0 + 10, x + 3, y0 + mh - 10), fill=color)
        pen.text((x + 14, y0 + 11), pen.fit(m["label"], pen.font(16), mw - 28),
                 font=pen.font(16), fill=_PANEL_MUTED)
        pen.text((x + 14, y0 + 33), pen.fit(m["value"], pen.font(28, True), mw - 28),
                 font=pen.font(28, True), fill=color)
        x += mw + gap
    return y0 + mh


def _panel_legend(pen: _Pen, box, names):
    """主区底部图例条。"""
    x0, y0, x1 = box
    pen.line([(x0, y0 - 16), (x1, y0 - 16)], fill=(30, 44, 58), width=1)
    palette = (_PANEL_TEAL, _PANEL_WARN, _PANEL_DANGER, _PANEL_BLUE, (150, 168, 184))
    f = pen.font(17)
    x = x0
    for i, name in enumerate(names):
        if x > x1 - 40:
            break
        # 按名称语义取色（盲区/禁部署→危险色、车载→警告色、覆盖→teal），
        # 使图例顺序由调用方决定时颜色依然自洽
        if any(k in name for k in ("盲区", "禁部署", "禁飞", "冲突", "失效")):
            col = _PANEL_DANGER
        elif any(k in name for k in ("车载", "警告", "补盲", "降额")):
            col = _PANEL_WARN
        elif any(k in name for k in ("覆盖", "固定", "统计", "核心")):
            col = _PANEL_TEAL
        elif any(k in name for k in ("建筑", "其它", "范围")):
            col = (150, 168, 184)
        else:
            col = palette[i % len(palette)]
        pen.rect((x, y0 + 4, x + 14, y0 + 18), fill=col)
        text = pen.fit(name, f, 200)
        pen.text((x + 22, y0 + 2), text, font=f, fill=_PANEL_TEXT)
        x += 22 + pen.measure(text, f) + 28


def _panel_hint(pen: _Pen, box, text: str):
    """主区无数据时的居中提示。"""
    x0, y0, x1, y1 = box
    f = pen.font(20)
    pen.text(((x0 + x1) / 2.0, (y0 + y1) / 2.0 - 12), pen.fit(text, f, x1 - x0 - 80),
             font=f, fill=_PANEL_MUTED, align="center")


def _panel_parameters(pen: _Pen, box, spec: dict):
    """kind=parameters：两列「标签 + 值框」参数表。"""
    x0, y0, x1, y1 = box
    rows = _rows_of(spec)
    if not rows:
        _panel_hint(pen, box, "未提供参数键值，未渲染参数区。")
        return
    gap = 20.0
    avail_h = max(1.0, y1 - y0 - 8.0)
    base_row = 78.0
    max_per_col = max(1, int(avail_h // base_row))
    # 列数按条数平衡：≥4 条走两列，避免「左列满、右列空」的半屏留白
    cols = 2 if len(rows) >= 4 else 1
    per_col = min(max_per_col, max(1, math.ceil(len(rows) / float(cols))))
    cw = (x1 - x0 - gap * (cols - 1)) / cols
    capacity = per_col * cols
    shown = rows[:capacity]
    # 行距在 78～112 px 之间自适应，把表格撑满可用高度（更像整幅面板截图）
    row_h = max(base_row, min(150.0, avail_h / float(per_col)))
    f_lab, f_val = pen.font(17), pen.font(20)
    box_h = min(38.0, row_h - 40.0)
    for i, (label, value) in enumerate(shown):
        col, row = divmod(i, per_col)
        cx = x0 + col * (cw + gap)
        cy = y0 + row * row_h
        pen.text((cx, cy + 4), pen.fit(str(label), f_lab, cw), font=f_lab, fill=_PANEL_MUTED)
        pen.rect((cx, cy + 28, cx + cw, cy + 28 + box_h), fill=_PANEL_INSET,
                 outline=(34, 50, 66), width=1)
        pen.rect((cx, cy + 28, cx + 2, cy + 28 + box_h), fill=(52, 90, 102))
        pen.text((cx + 12, cy + 37), pen.fit(str(value), f_val, cw - 24),
                 font=f_val, fill=_PANEL_TEXT)
    if len(shown) < len(rows):
        pen.text((x1, y1 - 22), f"其余 {len(rows) - len(shown)} 项未显示",
                 font=pen.font(16), fill=(96, 112, 128), align="right")


def _panel_bars(pen: _Pen, box, spec: dict):
    """kind=comparison：横向条形对比（series）。"""
    x0, y0, x1, y1 = box
    series = _series_of(spec)
    if not series:
        _panel_hint(pen, box, "未提供对比序列，未渲染条形图。")
        return
    unit = str(spec.get("unit") or "")
    if not unit and series and all(0.0 <= s["value"] <= 100.0 for s in series):
        unit = "%"
    values = [s["value"] for s in series]
    vmax = max((abs(v) for v in values), default=0.0) or 1.0
    peak = max(range(len(values)), key=lambda i: abs(values[i]))
    label_w = min(260.0, (x1 - x0) * 0.32)
    bar_x0 = x0 + label_w
    bar_x1 = x1 - 110.0
    n = len(series)
    # 行距随条数自适应（上限 96），整块靠上排布并留出顶部刻度带
    row_h = max(52.0, min(168.0, (y1 - y0 - 40.0) / float(n))) if n else 96.0
    bar_h = max(14.0, min(34.0, row_h * 0.30))
    y_start = y0 + 34.0
    f_lab, f_val = pen.font(18), pen.font(18, True)
    # 顶部 0/50/100 刻度带 + 纵向网格，读起来才像图表而不像进度条列表
    grid_top, grid_bottom = y_start - 12.0, min(y1 - 6.0, y_start + row_h * n)
    for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
        gx = bar_x0 + 2 + (bar_x1 - bar_x0 - 5) * frac
        pen.line([(gx, grid_top), (gx, grid_bottom)], fill=(26, 38, 51), width=1)
        pen.text((gx, y0 + 8), _fmt_num(vmax * frac, unit), font=pen.font(14),
                 fill=(92, 108, 124), align="center")
    for i, item in enumerate(series):
        cy = y_start + i * row_h + row_h / 2.0
        if cy > y1 - 26:
            break
        pen.text((x0, cy - 11), pen.fit(item["label"], f_lab, label_w - 16),
                 font=f_lab, fill=_PANEL_TEXT)
        pen.rect((bar_x0, cy - bar_h / 2.0 - 2, bar_x1, cy + bar_h / 2.0 + 2),
                 fill=(16, 26, 35), outline=(30, 45, 60), width=1)
        ratio = min(1.0, abs(item["value"]) / vmax)
        width = max(2.0, (bar_x1 - bar_x0 - 3) * ratio)
        color = _PANEL_TEAL if i == peak else (86, 140, 178) if i % 2 else _PANEL_BLUE
        pen.rect((bar_x0 + 2, cy - bar_h / 2.0, bar_x0 + 2 + width, cy + bar_h / 2.0),
                 fill=color)
        pen.text((bar_x1 + 12, cy - 11), _fmt_num(item["value"], unit),
                 font=f_val, fill=_PANEL_WHITE)


def _panel_lines(pen: _Pen, box, spec: dict):
    """kind=replay：折线走势图（series）。"""
    x0, y0, x1, y1 = box
    series = _series_of(spec)
    if len(series) < 2:
        _panel_bars(pen, box, spec)
        return
    unit = str(spec.get("unit") or "")
    if not unit and all(0.0 <= s["value"] <= 100.0 for s in series):
        unit = "%"
    values = [s["value"] for s in series]
    # 纵轴取「数据区间上下各留 25%」而不是永远从 0 起：覆盖率这类 95%~100%
    # 的点位挤在顶部会被压成一条直线，读不出差异。
    data_min, data_max = min(values), max(values)
    spread = data_max - data_min
    if spread <= 1e-9:
        spread = max(1.0, abs(data_max) * 0.1)
    vmin = data_min - spread * 0.25
    vmax = data_max + spread * 0.25
    if data_min >= 0.0 and vmin < 0.0:
        vmin = 0.0
    if vmax <= vmin:
        vmax = vmin + 1.0
    left, right = x0 + 78.0, x1 - 24.0
    top, bottom = y0 + 34.0, y1 - 54.0
    f_axis, f_lab = pen.font(15), pen.font(16)

    def py(v):
        return bottom - (v - vmin) / (vmax - vmin) * (bottom - top)

    for i in range(5):
        gy = top + i * (bottom - top) / 4.0
        pen.line([(left, gy), (right, gy)], fill=(28, 41, 55), width=1)
        val = vmax - i * (vmax - vmin) / 4.0
        pen.text((left - 10, gy - 8), _fmt_num(val, unit), font=f_axis,
                 fill=_PANEL_MUTED, align="right")
    step = (right - left) / max(1, len(values) - 1)
    pts = [(left + i * step, py(v)) for i, v in enumerate(values)]
    for i in range(len(pts) - 1):
        pen.line([pts[i], pts[i + 1]], fill=_PANEL_TEAL, width=3)
    for i, (px_, py_) in enumerate(pts):
        pen.ellipse((px_ - 5, py_ - 5, px_ + 5, py_ + 5), fill=(12, 20, 28),
                    outline=_PANEL_TEAL, width=2)
        label = pen.fit(series[i]["label"], f_lab, max(40.0, step - 10))
        lx = min(max(px_, x0 + 40), x1 - 40)
        pen.text((lx, bottom + 12), label, font=f_lab, fill=_PANEL_MUTED, align="center")
        pen.text((px_, py_ - 26), _fmt_num(values[i], unit), font=pen.font(15, True),
                 fill=_PANEL_WHITE, align="center")


def _emc_sidebar_rows(spec: dict):
    """emc 面板侧栏：把表格的「判定」列汇总成键值对（无判定列时退化为记录数）。"""
    raw_rows = [list(r) for r in ((spec or {}).get("rows") or ())
                if isinstance(r, (list, tuple))]
    if not raw_rows:
        return []
    columns = [str(c) for c in (spec.get("columns") or ())]
    idx = 2
    for i, name in enumerate(columns):
        if "判定" in name or "结论" in name or "状态" in name:
            idx = i
            break
    counts = {}
    for row in raw_rows:
        cell = str(row[idx]) if idx < len(row) else ""
        for key in ("冲突", "警告", "降额", "通过"):
            if key in cell:
                counts[key] = counts.get(key, 0) + 1
                break
    out = [("检查记录", f"{len(raw_rows)} 条")]
    for key in ("通过", "警告", "降额", "冲突"):
        if key in counts:
            out.append((f"{key}记录", f"{counts[key]} 条"))
    return out


def _panel_table(pen: _Pen, box, spec: dict):
    """kind=emc：表格状冲突列表。"""
    x0, y0, x1, y1 = box
    raw_rows = [list(r) for r in ((spec or {}).get("rows") or ())
                if isinstance(r, (list, tuple))]
    # 表格必须保留全部列：_rows_of 会把行压成 (label, value) 两列，这里只作兜底
    rows = raw_rows or [[str(k), str(v)] for k, v in _rows_of(spec)]
    ncols = 3
    for row in raw_rows:
        if isinstance(row, (list, tuple)):
            ncols = max(ncols, len(row))
    ncols = min(5, ncols)
    columns = spec.get("columns")
    if not (isinstance(columns, (list, tuple)) and len(columns) >= ncols):
        columns = ["项目", "对象", "结论", "备注", "依据"][:ncols]
    if not rows:
        _panel_hint(pen, box, "未提供冲突检查结果，未渲染表格。")
        return
    widths = [0.26, 0.22, 0.18, 0.34, 0.2][:ncols]
    total = sum(widths)
    widths = [w / total for w in widths]
    header_h, row_h = 40.0, 40.0
    f_head, f_cell = pen.font(17, True), pen.font(17)
    # 表头
    pen.rect((x0, y0, x1, y0 + header_h), fill=(26, 40, 52))
    cx = x0
    for i in range(ncols):
        cw = (x1 - x0) * widths[i]
        pen.text((cx + 12, y0 + 10), pen.fit(str(columns[i] if i < len(columns) else ""),
                                             f_head, cw - 20),
                 font=f_head, fill=_PANEL_TEAL)
        cx += cw
    # 数据行
    max_rows = max(1, int((y1 - y0 - header_h) // row_h))
    shown = rows[:max_rows]
    for r, row in enumerate(shown):
        ry = y0 + header_h + r * row_h
        if r % 2:
            pen.rect((x0, ry, x1, ry + row_h), fill=(19, 29, 39))
        pen.line([(x0, ry), (x1, ry)], fill=(30, 44, 58), width=1)
        cx = x0
        for i in range(ncols):
            cw = (x1 - x0) * widths[i]
            text = str(row[i]) if i < len(row) else ""
            color = _PANEL_TEXT
            if any(k in text for k in ("冲突", "不通过", "失败", "超限", "禁用")):
                color = _PANEL_DANGER
            elif any(k in text for k in ("降额", "警告", "注意", "待核")):
                color = _PANEL_WARN
            elif any(k in text for k in ("通过", "正常", "合格", "满足")):
                color = _PANEL_TEAL
            pen.text((cx + 12, ry + 10), pen.fit(text, f_cell, cw - 20),
                     font=f_cell, fill=color)
            cx += cw
    if len(shown) < len(rows):
        pen.text((x1, y1 - 22), f"其余 {len(rows) - len(shown)} 行未显示",
                 font=pen.font(16), fill=(96, 112, 128), align="right")


def _blind_ratio(spec: dict) -> float:
    """从指标卡里取「盲区」占比（取不到时用 0.06 兜底）。"""
    for m in _metrics_of(spec):
        if "盲区" in m["label"] or "盲区" in m["value"]:
            num = _first_number(m["value"])
            if num is not None:
                v = num / 100.0 if num > 1.5 else num
                return max(0.0, min(0.5, v))
    return 0.06


def _panel_map_stats(spec: dict, scene: dict, mode: str):
    """小平面图右侧的统计栏内容（键值对，全部来自运行期数据）。"""
    points = _points(spec)
    n_mobile = sum(1 for p in points if p["mobile"])
    rows = [("点位合计", f"{len(points)} 个"),
            ("固定站", f"{len(points) - n_mobile} 个"),
            ("车载站", f"{n_mobile} 个"),
            ("禁部署建筑", f"{len(scene['forbid_ids'])} 栋")]
    if mode == "blindspots":
        rows.append(("采样盲区占比", f"{_blind_ratio(spec) * 100:.1f}%"))
    if mode == "forbidden":
        rows.append(("禁部署占比", f"{len(scene['forbid_ids'])} / {len(scene['buildings'])}"))
    rows.append(("核心统计半径", f"{scene['core'] / 1000.0:g} 公里"))
    rows.append(("推演范围", f"{scene['extent'] / 1000.0:g}×{scene['extent'] / 1000.0:g} 公里"))
    return rows


def _panel_map(pen: _Pen, box, spec: dict, scene: dict, mode: str):
    """小平面图（建筑 + 点位 + 核心圈），用于 map/forbidden/blindspots/mobile。

    画幅比目标框更宽时，右侧留出一列统计栏，避免平面图被压在中间、两侧大片空黑。
    """
    bx0, by0, bx1, by1 = [int(round(v)) for v in box]
    bw, bh = max(64, bx1 - bx0), max(64, by1 - by0)
    s_k = pen.S
    stats = _panel_map_stats(spec, scene, mode)
    stats_w = 0
    if bw > bh * 1.18:
        stats_w = int(min(300.0, bw * 0.26))
        bw -= stats_w + 16
    mi = Image.new("RGB", (bw * s_k, bh * s_k), (12, 20, 28))
    md = ImageDraw.Draw(mi)

    for gx in range(0, bw * s_k, 40 * s_k):
        md.line([(gx, 0), (gx, bh * s_k)], fill=(21, 32, 43))
    for gy in range(0, bh * s_k, 40 * s_k):
        md.line([(0, gy), (bw * s_k, gy)], fill=(21, 32, 43))

    points = _points(spec)
    ox, oy = scene["origin"]
    # span 是画面横向/纵向覆盖的世界尺寸（米），不是半宽
    span = max(scene["extent"], scene["core"] * 2.0, 500.0)
    for p in points:
        span = max(span, 2.0 * max(abs(p["east"] - ox), abs(p["north"] - oy)))
    # 禁部署面板聚焦核心区：画布缩到 1.4 倍核心半径，建筑轮廓才看得清
    if mode == "forbidden" and scene["core"] > 0:
        span = max(scene["core"] * 2.8, 500.0)
    if mode == "mobile" and scene["core"] > 0:
        span = min(max(span, scene["core"] * 2.0), scene["core"] * 6.0)
    half = span / 2.0
    scale = min(bw, bh) / span * s_k * 0.94
    cxp, cyp = bw * s_k / 2.0, bh * s_k / 2.0

    def to_map(east, north):
        return (cxp + (east - ox) * scale, cyp - (north - oy) * scale)

    # 建筑（禁部署红色；其余按 mode 分灰蓝两档，深色底上保持可辨）
    forbid_ids = scene["forbid_ids"]
    if mode == "forbidden":
        fill_normal, fill_forbid = (32, 45, 58), (226, 92, 106)
    else:
        fill_normal, fill_forbid = (50, 68, 86), (168, 74, 84)
    for pts, _height, bid in scene["buildings"]:
        if bid is not None and bid in forbid_ids:
            fill = fill_forbid
        else:
            fill = fill_normal
        md.polygon([to_map(e, n) for e, n in pts], fill=fill)
    # 只给了禁部署轮廓环（没有 id 或 id 对不上建筑）时，直接按环高亮，
    # 保证 forbidden 面板在任何数据形态下都有红色高亮。
    if scene["forbid_rings"]:
        for ring in scene["forbid_rings"]:
            md.polygon([to_map(e, n) for e, n in ring], fill=fill_forbid)

    # 盲区网格块：按「到最近点位的距离」排序取前 ratio 比例的网格作为盲区，
    # 再叠加一点确定性起伏（哈希，非随机数）让成片盲区出现团块状边界。
    if mode == "blindspots":
        ratio = max(1e-3, _blind_ratio(spec))
        cells = 52
        cw, ch = bw * s_k / cells, bh * s_k / cells
        pe = np.array([p["east"] for p in points], dtype=np.float64)
        pn = np.array([p["north"] for p in points], dtype=np.float64)
        scores = np.zeros((cells, cells), dtype=np.float64)
        for i in range(cells):
            for j in range(cells):
                e = ox - half + (j + 0.5) / cells * span
                n = oy + half - (i + 0.5) / cells * span
                if pe.size:
                    dmin = float(np.min(np.hypot(pe - e, pn - n)))
                else:
                    dmin = span
                hsh = ((i * 73856093) ^ (j * 19349663)) & 0xFFFF
                scores[i, j] = dmin * (0.72 + 0.56 * hsh / 65535.0)
        cut = np.quantile(scores, 1.0 - ratio)
        for i in range(cells):
            for j in range(cells):
                if scores[i, j] < cut:
                    continue
                heat = min(1.0, (scores[i, j] - cut) / max(1.0, scores.max() - cut))
                fill = (int(96 + 74 * heat), int(34 + 18 * heat), int(44 + 22 * heat))
                md.rectangle((j * cw, i * ch, (j + 1) * cw - 1, (i + 1) * ch - 1),
                             fill=fill)

    # 核心统计圈（青色虚线）
    ccx, ccy = to_map(ox, oy)
    r_app = scene["core"] * scale
    for deg in range(0, 360, 6):
        a1, a2 = math.radians(deg), math.radians(deg + 3)
        md.line([(ccx + r_app * math.cos(a1), ccy - r_app * math.sin(a1)),
                 (ccx + r_app * math.cos(a2), ccy - r_app * math.sin(a2))],
                fill=(38, 150, 132), width=s_k)
    md.rectangle((ccx - 5 * s_k, ccy - 5 * s_k, ccx + 5 * s_k, ccy + 5 * s_k),
                 fill=(47, 214, 182))

    # 点位
    for p in points:
        x, y = to_map(p["east"], p["north"])
        col = _PANEL_WARN if p["mobile"] else _PANEL_TEAL
        rr = 5 * s_k
        if mode == "mobile" and p["mobile"]:
            md.ellipse((x - 12 * s_k, y - 12 * s_k, x + 12 * s_k, y + 12 * s_k),
                       outline=_PANEL_WARN, width=2 * s_k)
            rr = 7 * s_k
        md.ellipse((x - rr, y - rr, x + rr, y + rr), fill=col,
                   outline=(10, 18, 26), width=s_k)

    pen.paste(mi, (bx0, by0))
    mx1 = bx0 + bw

    # 边框 + 四角装饰 + 指北针 + 比例尺 + 角标说明
    pen.rect((bx0, by0, mx1, by1), outline=(44, 62, 78), width=1)
    for (ax, ay, dx, dy) in ((bx0, by0, 1, 1), (mx1, by0, -1, 1),
                             (bx0, by1, 1, -1), (mx1, by1, -1, -1)):
        pen.line([(ax, ay), (ax + 16 * dx, ay)], fill=_PANEL_TEAL, width=2)
        pen.line([(ax, ay), (ax, ay + 16 * dy)], fill=_PANEL_TEAL, width=2)
    pen.text((mx1 - 26, by0 + 14), "N", font=pen.font(15, True),
             fill=(180, 200, 214), align="center")
    pen.line([(mx1 - 26, by0 + 56), (mx1 - 26, by0 + 34)], fill=(180, 200, 214), width=2)
    pen.polygon([(mx1 - 26, by0 + 28), (mx1 - 31, by0 + 40), (mx1 - 21, by0 + 40)],
                fill=(180, 200, 214))
    bar_px = 1000.0 * scale / s_k
    sx0, sy0 = bx0 + 18, by1 - 20
    pen.line([(sx0, sy0), (sx0 + bar_px, sy0)], fill=(190, 208, 222), width=2)
    for t in (0.0, bar_px):
        pen.line([(sx0 + t, sy0 - 5), (sx0 + t, sy0 + 5)], fill=(190, 208, 222), width=2)
    pen.text((sx0 + bar_px + 8, sy0 - 13), "1 公里", font=pen.font(15),
             fill=(190, 208, 222))
    corner = f"平面示意 · 跨度约 {span / 1000.0:.1f} 公里"
    corner_f = pen.font(14)
    corner_w = pen.measure(corner, corner_f)
    pen.rect((mx1 - 24 - corner_w, by1 - 26, mx1 - 8, by1 - 4), fill=(12, 20, 28))
    pen.text((mx1 - 14, by1 - 24), corner, font=corner_f, fill=(122, 140, 156),
             align="right")

    # 右侧统计栏（画幅比目标框更宽时才有）
    if stats_w:
        sx = mx1 + 16
        pen.rect((sx, by0, sx + stats_w, by1), fill=_PANEL_INSET,
                 outline=(32, 47, 62), width=1)
        pen.rect((sx, by0, sx + stats_w, by0 + 2), fill=(36, 60, 74))
        pen.text((sx + 14, by0 + 12), "点位与范围", font=pen.font(18, True),
                 fill=_PANEL_WHITE)
        ry = by0 + 48
        f_lab, f_val = pen.font(15), pen.font(17, True)
        step = max(46.0, min(64.0, (by1 - by0 - 60.0) / max(1, len(stats))))
        for label, value in stats:
            if ry + step > by1 - 8:
                break
            pen.text((sx + 14, ry), label, font=f_lab, fill=_PANEL_MUTED)
            pen.text((sx + 14, ry + 18), pen.fit(value, f_val, stats_w - 28),
                     font=f_val, fill=_PANEL_TEXT)
            pen.line([(sx + 14, ry + step - 6), (sx + stats_w - 14, ry + step - 6)],
                     fill=(28, 41, 55), width=1)
            ry += step


def _panel_chip(spec: dict, kind: str) -> str:
    """主区标题右侧的计数小标（画面里不出现任何英文/内部枚举名）。"""
    if kind in ("comparison", "replay"):
        n = len(_series_of(spec))
        return f"{n} 个序列" if n else "无序列数据"
    if kind == "emc":
        n = len(_rows_of(spec))
        return f"{n} 条记录" if n else "无记录"
    if kind in ("map", "forbidden", "blindspots", "mobile"):
        n = len((spec or {}).get("points") or ())
        return f"{n} 个点位" if n else "无点位数据"
    n = len(_rows_of(spec))
    return f"{n} 项参数" if n else "无参数数据"


def _panel_main(pen: _Pen, box, spec: dict, scene: dict, kind: str):
    """主区卡片：标题 + 指标卡 + 按 kind 分派的内容 + 图例 + 说明。"""
    x0, y0, x1, y1 = box
    pen.rect((x0, y0, x1, y1), fill=_PANEL_CARD, outline=_PANEL_EDGE, width=1)
    pen.rect((x0, y0, x1, y0 + 2), fill=(36, 60, 74))
    title = str(spec.get("sectionTitle") or _KIND_TITLES.get(
        kind, _KIND_TITLES["parameters"]))
    pen.text((x0 + 20, y0 + 13), pen.fit(title, pen.font(22, True), (x1 - x0) * 0.6),
             font=pen.font(22, True), fill=_PANEL_WHITE)
    pen.text((x1 - 20, y0 + 17), _panel_chip(spec, kind), font=pen.font(15),
             fill=(96, 112, 128), align="right")

    metrics_bottom = _panel_metrics(pen, (x0 + 20, y0 + 56, x1 - 20), _metrics_of(spec))
    body_top = (metrics_bottom + 14) if metrics_bottom > y0 + 56 else (y0 + 58)
    body = (x0 + 20, body_top, x1 - 20, y1 - 74)

    if kind in ("map", "forbidden", "blindspots", "mobile"):
        _panel_map(pen, body, spec, scene, kind)
    elif kind == "comparison":
        _panel_bars(pen, body, spec)
    elif kind == "emc":
        _panel_table(pen, body, spec)
    elif kind == "replay":
        _panel_lines(pen, body, spec)
    else:
        _panel_parameters(pen, body, spec)

    legend = [str(v) for v in (spec.get("legend") or ()) if str(v).strip()]
    if not legend:
        legend = {
            "map": ["固定站", "车载站", "核心统计圈", "禁部署建筑"],
            "forbidden": ["禁部署建筑", "其它建筑", "核心统计圈"],
            "blindspots": ["盲区网格", "已覆盖", "核心统计圈"],
            "mobile": ["车载补盲点", "固定站", "核心统计圈"],
        }.get(kind, [])
    if legend:
        _panel_legend(pen, (x0 + 20, y1 - 52, x1 - 20), legend)

    note = spec.get("note")
    if note:
        pen.text((x0 + 20, y1 - 24), pen.fit(str(note), pen.font(17), x1 - x0 - 40),
                 font=pen.font(17), fill=_PANEL_MUTED)


def panel_figure(spec: dict, out_path) -> str:
    """平台面板风格示意图（1680×1120）。

    基线里这类图是平台界面截图（1680×1120），无法截屏时用 PIL 画出同尺寸、
    同风格的「深色科技风仿真面板」：``#0f1720``→``#111a24`` 渐变底 + 40 px 网格、
    56 px 标题条（左侧蜂窝/雷达图标 + 白色 26 px 标题）、左侧 320 px 参数侧栏、
    右侧主区（指标卡 + 按 kind 的内容）、底部图例与说明行。
    强调色 teal ``#2fd6b6`` / warning ``#e8a33d`` / danger ``#e05c6a``。

    spec::

        {"kind": "parameters"|"map"|"forbidden"|"comparison"|"blindspots"
                |"mobile"|"emc"|"replay",
         "title": "推演输入与参数设置", "subtitle": "无锡市市民中心",
         "rows": [["推演范围", "5000×5000 m"], ...],
         "metrics": [{"label": "全域覆盖率", "value": "96.71%", "state": "ok"}],
         "series": [{"label": "基线", "value": 96.7}, ...],
         "legend": ["覆盖", "盲区"], "note": "…",
         "buildings": [...], "forbidden": [...], "points": [...], "origin": [e, n],
         "size": [1680, 1120]}
    """
    size = _size_of(spec, (1680, 1120))
    try:
        spec = spec if isinstance(spec, dict) else {}
        kind = _norm_kind(spec.get("kind"))
        w, h = size
        pen = _Pen((w, h), _PANEL_BG_TOP, 2)
        _panel_backdrop(pen, w, h)
        _panel_topbar(pen, w, spec)

        body_top = 76.0
        body_bot = h - 30.0
        side_spec = spec
        if kind == "emc":
            # emc 的 rows 是表格记录，侧栏改用判定列汇总，避免横读串列
            side_spec = dict(spec, rows=_emc_sidebar_rows(spec))
        _panel_sidebar(pen, (24.0, body_top, 344.0, body_bot), side_spec)
        _panel_main(pen, (364.0, body_top, w - 24.0, body_bot), spec, _scene(spec), kind)

        pen.line([(24, h - 26), (w - 24, h - 26)], fill=(30, 44, 58), width=1)
        f_foot = pen.font(15)
        pen.text((24, h - 22), "无人机目标侦测红蓝攻防仿真推演系统 · 自动生成图件",
                 font=f_foot, fill=(92, 108, 124))
        pen.text((w - 24, h - 22), f"{w} × {h} · 确定性渲染",
                 font=f_foot, fill=(92, 108, 124), align="right")
        return pen.save(out_path)
    except Exception as exc:
        return _placeholder(out_path, size, "平台面板示意图",
                            ("图件渲染失败，已输出占位图。", _brief(exc)), dark=True)


# --------------------------------------------------------------------------- #
# 占位图（数据缺失 / 渲染异常时的最后兜底）
# --------------------------------------------------------------------------- #


def _placeholder(out_path, size, title: str, lines=(), dark: bool = False) -> str:
    """画一张同尺寸、带中文说明的占位图；本函数自身也不会抛异常。"""
    try:
        w = max(64, int(size[0]))
        h = max(64, int(size[1]))
    except Exception:
        w, h = 1450, 1500
    bg = _PANEL_BG_TOP if dark else _BG_SITE
    fg = _PANEL_WHITE if dark else _INK
    soft = _PANEL_MUTED if dark else _INK_SOFT
    edge = _PANEL_EDGE if dark else "#cbd3dc"
    try:
        pen = _Pen((w, h), bg, 1)
        pen.rect((40, 40, w - 40, h - 40), outline=edge, width=2)
        pen.rect((w / 2 - 60, 40, w / 2 + 60, 42), fill=edge)
        pen.text((w / 2, h / 2 - 96), title, font=pen.font(40, True), fill=fg, align="center")
        y = h / 2 - 24
        for line in list(lines)[:4]:
            pen.text((w / 2, y), pen.fit(str(line), pen.font(24), w - 160),
                     font=pen.font(24), fill=soft, align="center")
            y += 40
        return pen.save(out_path)
    except Exception:
        try:
            path = os.fspath(out_path)
            _ensure_parent(path)
            Image.new("RGB", (w, h), bg).save(path, format="PNG")
            return str(path)
        except Exception:
            return str(out_path)
