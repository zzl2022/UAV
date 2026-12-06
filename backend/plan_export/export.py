# -*- coding: utf-8 -*-
"""导出编排。版本化平台快照通过正式模板生成 DOCX、转换 PDF 并校验；原有离线 payload 仍使用其对应渲染器。"""
import base64
import io
import re
import time
from contextlib import ExitStack
from pathlib import Path

from .payload import PayloadError, normalize_payload
from .convert import controlled_tempdir

DOC_KIND_NAMES = {"full": "修订版", "brief": "精简版"}

PANEL_NAMES = {
    "map-selection": "推演区域选择",
    "parameters": "推演输入与参数设置",
    "forbidden-settings": "禁部署清单载入",
    "forbidden-buildings": "禁部署建筑高亮",
    "comparison": "方案对比结果",
    "mobile": "警车补盲搜索结果",
    "blindspots": "压力工况盲区分布",
    "emc": "电磁兼容检查",
    "replay-single": "单机多来向依次试飞",
    "replay-multi": "多方向同步",
    "replay-swarm": "蜂群饱和",
}


def _decode_data_uri(value, workdir, name):
    match = re.match(r"^data:image/(png|jpe?g);base64,(.*)$", value, re.S)
    if not match:
        return None
    suffix = "jpg" if match.group(1).startswith("jpe") else match.group(1)
    path = Path(workdir) / f"{name}.{suffix}"
    path.write_bytes(base64.b64decode(match.group(2)))
    return path


class FigureProvider:
    """按图名给出图片路径：payload 自带 → 按数据生成 → 占位图。"""

    def __init__(self, ctx, workdir):
        self.ctx = ctx
        self.workdir = Path(workdir)
        self.workdir.mkdir(parents=True, exist_ok=True)
        self._cache = {}
        self.problems = []

    # ---- 对外 ----
    def get(self, name):
        if name in self._cache:
            return self._cache[name]
        path = self._from_payload(name) or self._generate(name) or self._placeholder(name)
        self._cache[name] = path
        return path

    def __call__(self, name):
        return self.get(name)

    # ---- payload 直接提供 ----
    def _from_payload(self, name):
        declared = self.ctx["figures"].get(name)
        if not declared:
            return None
        if isinstance(declared, dict):
            declared = declared.get("path") or declared.get("dataUri") or declared.get("data")
        if not isinstance(declared, str):
            return None
        if declared.startswith("data:"):
            return _decode_data_uri(declared, self.workdir, name)
        candidate = Path(declared)
        if candidate.exists():
            return candidate
        self.problems.append(f"图 {name} 指定的文件不存在：{declared}")
        return None

    # ---- 数据生成 ----
    def _generate(self, name):
        try:
            from . import figures
        except Exception as exc:  # 图件模块缺失时不阻塞文档生成
            self.problems.append(f"图件模块不可用：{type(exc).__name__}: {exc}")
            return None
        spec = self._spec(name)
        if spec is None:
            return None
        out = self.workdir / f"{name}.png"
        try:
            if name == "keySites":
                return Path(figures.key_sites_figure(spec, out))
            if name == "coverage":
                return Path(figures.coverage_figure(spec, out))
            if name == "layout":
                return Path(figures.layout_figure(spec, out))
            return Path(figures.panel_figure(spec, out))
        except Exception as exc:
            self.problems.append(f"图 {name} 生成失败：{type(exc).__name__}: {exc}")
            return None

    def _geometry(self):
        """几何数据：payload 自带优先，否则按场景标识从 public/data/sites 读取。"""
        raw = self.ctx["raw"].get("geometry") or {}
        buildings = raw.get("buildings") or []
        forbidden = raw.get("forbidden") or []
        origin = raw.get("origin")
        if not buildings:
            try:
                from . import scene as scene_mod
                full_raw = self.ctx["raw"].get("full") or {}
                geo = scene_mod.geometry_for(
                    scene_id=self.ctx["raw"].get("sceneId"),
                    scene_name=self.ctx["scene"].get("name"),
                    forbidden_ids=self.ctx["raw"].get("buildingExclusions") or [],
                    forbidden_meta=full_raw.get("forbidden") or self.ctx.get("forbidden") or [],
                    payload_geometry=None,
                )
                buildings = geo["buildings"] or buildings
                forbidden = geo["forbidden"] or forbidden
                origin = origin or geo["origin"]
            except Exception as exc:  # 几何缺失时不阻塞文档，图件退化为占位图
                self.problems.append(f"场景几何不可用：{type(exc).__name__}: {exc}")
        return {
            "buildings": buildings,
            "forbidden": forbidden,
            # 原点必须是平面坐标 [东, 上, z]（北 = -z）；analysisOrigin 是经纬度，不能当平面原点用
            "origin": origin or [0.0, 0.0, 0.0],
        }

    # 文档模板里的图名 → 本模块的图件种类（历史命名兼容）
    FIGURE_ALIASES = {"locator": "layout", "key": "keySites", "keysites": "keySites"}

    def _spec(self, name):
        name = self.FIGURE_ALIASES.get(str(name), name)
        ctx = self.ctx
        geo = self._geometry()
        scope = ctx["scope"]
        base = {
            "buildings": geo["buildings"],
            "forbidden": geo["forbidden"],
            "origin": geo["origin"],
            "coreRadiusM": scope["coreRadiusM"],
            "outerExtentM": scope["outerExtentM"],
        }
        points = [{"code": d["code"], "east": d["east"], "north": d["north"], "mobile": d["mobile"]}
                  for d in ctx["devices"]]
        if name == "keySites":
            keys = [k if isinstance(k, str) else k.get("code") for k in ctx["keySites"]] or None
            return dict(base, points=points, keyCodes=keys, size=[1450, 1500], rootLabel=ctx["scene"]["name"])
        if name == "layout":
            return dict(base, points=points, keyCodes=[p["code"] for p in points], size=[2100, 1900],
                        rootLabel=ctx["scene"]["name"])
        if name == "coverage":
            device = ctx["raw"].get("coverageDevice")
            dev = next((d for d in ctx["devices"] if d["code"] == device), None) or ctx["devices"][0]
            return dict(base, points=points, device={"code": dev["code"], "east": dev["east"],
                                                     "north": dev["north"], "up": dev["up"],
                                                     "mobile": dev["mobile"]},
                        targetHeightM=ctx["raw"].get("coverageHeightM") or 60,
                        radiusM=ctx["raw"].get("coverageFigureRadiusM") or 3000,
                        size=[1100, 1220], rootLabel=ctx["scene"]["name"])
        if name in PANEL_NAMES:
            return dict(base, kind=self._panel_kind(name), title=PANEL_NAMES[name],
                        subtitle=ctx["scene"]["name"], size=[1680, 1120], points=points,
                        **self._panel_body(name))
        return None

    @staticmethod
    def _weights_text(items):
        """把 [{weight,label,value}] 渲染成 ``{'coverage': 0.4, ...}``。"""
        items = items or []
        if not items:
            return "—"
        pairs = []
        for item in items:
            if not isinstance(item, dict):
                return str(items)
            value = item.get("value")
            if value is None:
                return str(items)
            pairs.append(f"'{item.get('weight')}': {float(value):g}")
        return "{" + ", ".join(pairs) + "}"

    @staticmethod
    def _panel_kind(name):
        return {"map-selection": "map", "parameters": "parameters", "forbidden-settings": "forbidden",
                "forbidden-buildings": "forbidden", "comparison": "comparison", "mobile": "mobile",
                "blindspots": "blindspots", "emc": "emc", "replay-single": "replay",
                "replay-multi": "replay", "replay-swarm": "replay"}.get(name, "parameters")

    def _panel_body(self, name):
        ctx = self.ctx
        scope = ctx["scope"]
        if name == "parameters":
            weights_text = self._weights_text(scope.get("weights"))
            return {"rows": [
                ["推演范围", f"{scope['outerExtentM']:.0f}×{scope['outerExtentM']:.0f} m"],
                ["采样与高度", f"{scope['gridSpacingM']:.0f} m；" + "/".join(str(h) for h in scope["heightsM"]) + " m"],
                ["核心权重", "半径 700 m；权重 3"],
                ["预算与数量", "360相对单位；32台上限"],
                ["安全裕量", "≥3 dB且within-model"],
                ["择优权重", weights_text],
                ["地形", "平面基底 y=0"],
                ["警车挂载", "离地2 m"],
            ], "note": "所有参数为可复现的仿真输入，不是采购金额或实测值"}
        if name in ("comparison",):
            series = ctx["raw"].get("comparisonSeries") or []
            if not series:
                rows = ((ctx["raw"].get("full") or {}).get("comparison") or [])
                series = [{"label": f"{r.get('rank')}. {r.get('name')}", "value": r.get("score") or 0}
                          for r in rows if isinstance(r, dict)]
            legend = ["综合分"]
            return {"series": series,
                    "rows": [[s.get("label", ""), f"{s.get('value', 0):.2f}"] for s in series],
                    "legend": legend}
        if name == "emc":
            emc = ctx["emc"] or {}
            rows = [[c.get("a", ""), c.get("b", ""), str(c.get("distanceM", ""))]
                    for c in (emc.get("conflicts") or [])]
            return {"rows": rows,
                    "metrics": [{"label": "严重", "value": str((emc.get("counts") or {}).get("fail", 0)),
                                 "state": "fail"},
                                {"label": "提示", "value": str((emc.get("counts") or {}).get("warning", 0)),
                                 "state": "warn"}],
                    "note": emc.get("verdict", "")}
        if name == "mobile":
            rep = ctx["mobileRepair"] or {}
            return {"rows": [["启动工况", str(rep.get("conditionId", "—"))],
                             ["启动盲点", str(rep.get("beforeBlindCount", "—"))],
                             ["新增警车", str(rep.get("addedDeviceCount", "—"))],
                             ["处理后盲点", str(rep.get("afterBlindCount", "—"))]],
                    "note": "车载只把雷达送到缺口位置，不改变设备物理参数"}
        if name == "blindspots":
            total = (ctx["raw"].get("full") or {}).get("sampleTotal") or 0
            series, counts = [], []
            for item in ctx["conditions"]:
                blind = item.get("blindCount")
                if blind is None and total:
                    blind = int(round(total * (100.0 - float(item.get("overall") or 0)) / 100.0))
                blind = int(blind or 0)
                counts.append(blind)
                series.append({"label": item["label"], "value": blind})
            return {"series": series, "legend": ["盲点采样"],
                    "note": f"压力工况盲点合计 {sum(counts)} 个采样点"}
        if name.startswith("replay"):
            key = name.split("-")[-1]
            items = ctx["dynamic"] or []
            d = next((x for x in items if x["id"] == key), None)
            if d is None and items:
                index = {"single": 0, "multi": 1, "swarm": -1}.get(key, 0)
                # 平台只跑过一两档推演时，索引可能越界，按可用数据回退
                d = items[min(index, len(items) - 1)] if index >= 0 else items[-1]
            if d is None:
                return {}
            return {"metrics": [{"label": "目标数", "value": str(d["count"]), "state": "ok"},
                                {"label": "平均检出", "value": f"{d['avgDetect']:.2f}%", "state": "ok"},
                                {"label": "最差帧", "value": f"{d['worstDetect']:.2f}%", "state": "warn"}],
                    "rows": [["进入方式", d["approach"]], ["容量溢出", f"{d['capacityOverflow']} 次"]],
                    "note": d.get("notes", "")}
        return {}

    def _placeholder(self, name):
        out = self.workdir / f"{name}-placeholder.png"
        try:
            from PIL import Image, ImageDraw
            img = Image.new("RGB", (1200, 800), (245, 247, 250))
            draw = ImageDraw.Draw(img)
            draw.rectangle([20, 20, 1179, 779], outline=(200, 208, 215), width=3)
            draw.text((60, 380), f"[{name}] figure data unavailable", fill=(120, 132, 145))
            img.save(out)
            return out
        except Exception:
            return None


def export_plan_document(raw_payload, *, outdir=None, basename=None, convert=True, workdir=None,
                         prefer_converter=None):
    """生成文档；显式 outdir 保留交付物，否则整个导出只在系统临时目录存续。"""
    if outdir is not None:
        return _export_at(raw_payload, Path(outdir), basename, convert, workdir, prefer_converter)
    with controlled_tempdir("plan-export-") as scratch:
        return _export_at(raw_payload, Path(scratch), basename, convert, workdir, prefer_converter)


def _export_at(raw_payload, target, basename, convert, workdir, prefer_converter):
    started = time.time()
    if raw_payload.get("templateVersion") in ("integrated-v2.0", "integrated-v3.0", "brief-v2.0"):
        from .formal import export_formal
        return export_formal(raw_payload, target, basename or _safe(raw_payload["planName"]), convert)
    ctx = normalize_payload(raw_payload)
    target.mkdir(parents=True, exist_ok=True)
    with ExitStack() as stack:
        work = Path(workdir) if workdir else Path(stack.enter_context(
            controlled_tempdir("plan-export-figures-")))
        work.mkdir(parents=True, exist_ok=True)
        provider = FigureProvider(ctx, work)
        if ctx["kind"] == "brief":
            from .brief import build_brief
            document = build_brief(ctx, provider)
        else:
            from .full import build_full
            document = build_full(ctx, provider)

        stem = basename or f"{_safe(ctx['scene']['name'])}-部署方案-{DOC_KIND_NAMES[ctx['kind']]}"
        docx_path = target / f"{stem}.docx"
        doc = getattr(document, "doc", document)
        doc.core_properties.title = ctx["meta"]["title"]
        doc.core_properties.author = ctx["meta"]["author"]
        if hasattr(document, "save"):
            document.save(docx_path)
        else:
            doc.save(str(docx_path))

        result = {"kind": ctx["kind"], "docx": str(docx_path), "pdf": None, "pages": None,
                  "problems": list(provider.problems), "elapsed": None}
        if convert:
            from .convert import convert_docx_to_pdf
            pdf_path, pages = convert_docx_to_pdf(docx_path, docx_path.with_suffix(".pdf"),
                                                  prefer=prefer_converter)
            result["pdf"] = str(pdf_path)
            result["pages"] = pages
        result["elapsed"] = round(time.time() - started, 2)
        return result


def _safe(text):
    return re.sub(r'[\\/:*?"<>|\s]+', "_", str(text)).strip("_") or "部署方案"
