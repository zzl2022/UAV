# -*- coding: utf-8 -*-
"""平台导出链路的 pytest：payload 映射 + 端点辅助函数（不启动 HTTP 服务）。

运行：python -m pytest backend/test_plan_export_api.py -q
"""
from __future__ import annotations

import copy
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.plan_export.payload import PayloadError  # noqa: E402
from backend.plan_export.platform_payload import payload_from_platform  # noqa: E402
from backend.server import plan_export_document, plan_export_health  # noqa: E402

KIND_NAMES = {"full": "修订版", "brief": "精简版"}


def _device(device_id, preset_id, type_key, name, east, up, z, preset_parameters):
    return {
        "id": device_id,
        "presetId": preset_id,
        "type": type_key,
        "name": name,
        "position": [east, up, z],
        "parameters": dict(preset_parameters),
        "buildingId": "gba-osm-1",
    }


def _site(index, east, up, z):
    return {
        "id": f"site-{index}",
        "name": f"候选点{index}",
        "buildingId": "gba-osm-1",
        "position": [east, up, z],
        "installation": "固定式",
        "installationProxy": 1.0,
    }


def _plan(plan_id, name, devices, sites, coverage, metrics, cost, budget=100, max_devices=6):
    sample_count = len(coverage[0])
    contributions = {}
    for device in devices:
        contributions[device["id"]] = [
            {"condition": "nominal", "coveredSamples": sample_count // 2,
             "independentSamples": 1},
            {"condition": "silent", "coveredSamples": sample_count // 3,
             "independentSamples": 1},
        ]
    evidence = {}
    for index, device in enumerate(devices):
        evidence[device["id"]] = {
            "schema": "task3-device-decision/1.0",
            "selection": {
                "event": {"type": "select", "step": index + 1, "gain": 1.5,
                          "cost": 12.0, "gainPerCost": 0.125},
                "budgetRemainingBefore": budget - index * 12.0,
            },
        }
    return {
        "id": plan_id,
        "name": name,
        "budget": budget,
        "maxDevices": max_devices,
        "presetSubset": [],
        "devices": devices,
        "sites": sites,
        "cost": cost,
        "installationProxy": 1.0,
        "metrics": metrics,
        "coverage": coverage,
        "coverageContributions": contributions,
        "decisionEvidence": evidence,
        "deployable": True,
        "optimizationTrace": {"policy": {}, "poolSize": 10, "events": []},
    }


def mini_report():
    """2–3 台设备、2 个工况、6 个采样点、单档威胁的手工迷你报告。"""
    samples = [
        {"id": "sample-1", "position": [0.0, 62.0, -50.0], "agl": 60, "weight": 3, "core": True, "kind": "grid"},
        {"id": "sample-2", "position": [100.0, 62.0, 0.0], "agl": 60, "weight": 3, "core": True, "kind": "grid"},
        {"id": "sample-3", "position": [0.0, 62.0, 500.0], "agl": 60, "weight": 1, "core": True, "kind": "grid"},
        {"id": "sample-4", "position": [-300.0, 62.0, 0.0], "agl": 60, "weight": 3, "core": True, "kind": "grid"},
        {"id": "sample-5", "position": [0.0, 62.0, 700.0], "agl": 60, "weight": 1, "core": True, "kind": "grid"},
        {"id": "sample-6", "position": [200.0, 62.0, -200.0], "agl": 60, "weight": 3, "core": True, "kind": "grid"},
    ]
    radar_params = {
        "maxRange": 4000.0, "minRange": 50.0, "heading": 0.0, "pitch": 0.0,
        "azimuthFov": 360.0, "elevationMin": -10.0, "elevationMax": 30.0,
        "thresholdDb": 12.0, "capacity": 35, "updateSeconds": 1.0,
        "referenceSnrDb": 10.0, "frequencyGHz": 9.5, "referenceRcs": 0.01,
        "rainCoefficient": 0.01, "rainExponent": 1.0, "reflection": 0.5,
        "clutterDb": 6.0, "rangeAccuracy": 30.0, "azimuthAccuracy": 1.2,
        "elevationAccuracy": 1.5,
    }
    radio_params = {
        "maxRange": 4000.0, "minRange": 0.0, "capacity": 35, "updateSeconds": 1.0,
        "bandMinGHz": 0.4, "bandMaxGHz": 6.0, "pathExponent": 2.4,
        "wallLossDb": 8.0, "networkAccuracy": 10.0, "bearingAccuracy": 3.0,
        "referenceSnrDb": 6.0,
    }
    plan_a_devices = [
        _device("dev-a1", "radar-02c", "radar", "02C 三坐标雷达", 0.0, 62.0, -20.0, radar_params),
        _device("dev-a2", "radar-03d", "radar", "03D 三坐标雷达", 120.0, 62.0, 40.0, radar_params),
        _device("dev-a3", "radio-tdoa", "radio", "TDOA-X1B 侦测设备", -150.0, 62.0, -60.0, radio_params),
    ]
    plan_a_sites = [_site(1, 0.0, 62.0, -20.0), _site(2, 120.0, 62.0, 40.0), _site(3, -150.0, 62.0, -60.0)]
    plan_b_devices = plan_a_devices[:2]
    plan_b_sites = plan_a_sites[:2]
    plan_c_devices = [plan_a_devices[0], plan_a_devices[2]]
    plan_c_sites = [plan_a_sites[0], plan_a_sites[2]]

    def metrics(rate, core, dual, covered=4):
        return [
            {"condition": "nominal", "name": "基线 · 发射", "covered": covered, "total": 6,
             "coverageRate": rate, "blindRate": 1 - rate, "redundant": 1,
             "coreCoverageRate": core, "coreRedundantRate": dual},
            {"condition": "silent", "name": "无线电静默", "covered": covered, "total": 6,
             "coverageRate": rate, "blindRate": 1 - rate, "redundant": 0,
             "coreCoverageRate": core, "coreRedundantRate": dual},
        ]

    coverage_a = [
        [1, 1, 1, 0, 0, 1],
        [1, 1, 0, 0, 1, 1],
    ]
    coverage_b = [
        [1, 1, 0, 0, 0, 1],
        [1, 0, 0, 0, 0, 1],
    ]
    coverage_c = [
        [1, 0, 1, 1, 0, 0],
        [1, 0, 1, 0, 0, 0],
    ]
    plans = [
        _plan("balanced", "均衡方案", plan_a_devices, plan_a_sites, coverage_a,
              metrics(4 / 6, 4 / 6, 2 / 6), 41.0, budget=100),
        _plan("economy", "经济方案", plan_b_devices, plan_b_sites, coverage_b,
              metrics(3 / 6, 3 / 6, 1 / 6), 24.0, budget=80),
        _plan("coverage", "覆盖优先方案", plan_c_devices, plan_c_sites, coverage_c,
              metrics(4 / 6, 4 / 6, 1 / 6), 20.0, budget=120),
    ]
    threats = {}
    for plan in plans:
        threats[plan["id"]] = {
            "single": {
                "summary": {"targetCount": 1, "meanDetectedFraction": 0.8,
                            "minDetectedFraction": 0.5, "meanFirstDetectionTime": 3.2,
                            "totalFrames": 10, "framesWithAllDetected": 8,
                            "overflowEvents": 0, "overflowedTargets": 0},
                "config": {"count": 1, "directions": 1, "azimuthsDeg": [0],
                           "aglM": [100], "speedMps": 15, "simultaneous": False},
            },
            "multi": {
                "summary": {"targetCount": 4, "meanDetectedFraction": 0.7,
                            "minDetectedFraction": 0.4, "meanFirstDetectionTime": 4.5,
                            "totalFrames": 10, "framesWithAllDetected": 6,
                            "overflowEvents": 1, "overflowedTargets": 1},
                "config": {"count": 4, "directions": 4, "azimuthsDeg": [0, 90, 180, 270],
                           "aglM": [100], "speedMps": 15, "simultaneous": True},
            },
            "swarm": {
                "summary": {"targetCount": 12, "meanDetectedFraction": 0.6,
                            "minDetectedFraction": 0.2, "meanFirstDetectionTime": 5.1,
                            "totalFrames": 10, "framesWithAllDetected": 4,
                            "overflowEvents": 3, "overflowedTargets": 3},
                "config": {"count": 12, "directions": 4, "azimuthsDeg": [0, 90, 180, 270],
                           "aglM": [100], "speedMps": 15, "simultaneous": True},
            },
        }
    return {
        "version": "task3-report/1.0",
        "createdAt": "1700000000000",
        "sceneName": "无锡 · 市民中心",
        "settings": {
            "scope": "custom", "spacing": 500, "heights": [60],
            "scopeWidthM": 2000, "scopeDepthM": 2000,
            "budget": 100, "maxDevices": 6,
            "costs": {"radar": 12, "radio": 5, "optical": 4, "acoustic": 2},
            "threatConfigs": {
                "single": {"count": 1, "directions": 1, "azimuthsDeg": [0],
                           "aglM": [100], "speedMps": 15, "simultaneous": False},
            },
            "buildingExclusions": ["gba-osm-excluded"],
        },
        "scope": {"scope": "custom", "widthM": 2000, "depthM": 2000, "center": [0.0, 0.0, 0.0],
                  "note": "测试范围"},
        "weights": {"coverage": 0.4, "blind": 0.3, "cost": 0.2, "feasibility": 0.1},
        "origin": [120.3, 31.5, 0.0],
        "sampling": {"samples": samples, "bounds": {"west": -1000, "east": 1000,
                                                    "south": -1000, "north": 1000,
                                                    "core": [0.0, 0.0, 0.0]}},
        "conditions": [{"id": "nominal", "name": "基线 · 发射"},
                       {"id": "silent", "name": "无线电静默"}],
        "plans": plans,
        "recommendedId": "balanced",
        "comparison": {
            "columns": [{"key": "rank", "label": "排名"}],
            "rows": [
                {"rank": 1, "id": "balanced", "name": "均衡方案", "deviceCount": 3,
                 "cost": 41.0, "score": 0.82, "coverage": 0.67, "blindRatio": 0.33,
                 "feasibility": 0.8},
                {"rank": 2, "id": "coverage", "name": "覆盖优先方案", "deviceCount": 2,
                 "cost": 20.0, "score": 0.75, "coverage": 0.67, "blindRatio": 0.33,
                 "feasibility": 0.7},
                {"rank": 3, "id": "economy", "name": "经济方案", "deviceCount": 2,
                 "cost": 24.0, "score": 0.61, "coverage": 0.5, "blindRatio": 0.5,
                 "feasibility": 0.9},
            ],
            "weights": {"coverage": 0.4, "blind": 0.3, "cost": 0.2, "feasibility": 0.1},
        },
        "threatsByPlan": threats,
        "emc": {
            "balanced": {"verdict": "通过", "counts": {"fail": 0, "warning": 1},
                         "conflicts": [{"a": "dev-a1", "b": "dev-a2",
                                        "kind": "adjacent-channel", "severity": "warning",
                                        "distanceM": 156.234, "recommendation": "拉距 ≥300 m"}]},
        },
        "siteScreening": {"method": "surface-sites/2",
                          "coreBuildings": [{"id": "gba-osm-1", "presentInModel": True}]},
    }


def request(kind="full"):
    return {"kind": kind, "report": copy.deepcopy(mini_report()),
            "run": {"runId": "run-test", "createdAt": "2026-11-20T10:00:00Z"},
            "activePlanId": "balanced", "conditionId": "nominal",
            "sceneId": "wuxi", "sceneName": "无锡 · 市民中心",
            "review": {"book": {"name": "测试规则书"}},
            "buildingExclusions": ["gba-osm-excluded"]}


# ---------------------------------------------------------------- payload 映射

@pytest.mark.parametrize("kind", ["brief", "full"])
def test_typical_devices_are_ranked_independently_of_screenshots(kind):
    req = request(kind)
    plan = next(p for p in req["report"]["plans"] if p["id"] == req["activePlanId"])
    last = plan["devices"][-1]
    row = next(r for r in plan["coverageContributions"][last["id"]] if r["condition"] == req["conditionId"])
    row.update(independentSamples=3, coveredSamples=3)
    req["review"]["selection"] = {"planId": plan["id"], "deviceIds": [plan["devices"][0]["id"]]}
    payload = payload_from_platform(req)
    typical = payload["typicalDevices"]
    if kind == "full":
        assert [g["planId"] for g in payload["typicalDeviceGroups"]] == [p["id"] for p in req["report"]["plans"]]
        for group in payload["typicalDeviceGroups"]:
            assert all(d["planId"] == group["planId"] for d in group["devices"])
    assert typical[0]["deviceId"] == last["id"] and len(typical) == 2
    assert typical[1]["type"] != typical[0]["type"]
    assert all(d["runId"] == req["run"]["runId"] and d["conditionId"] == req["conditionId"]
               and d["planId"] == plan["id"] and d["sceneName"] == req["sceneName"] for d in typical)


def test_payload_full_core_fields():
    payload = payload_from_platform(request("full"))
    assert payload["kind"] == "full"
    assert payload["meta"]["title"] == "无锡市市民中心区域低空防御装备部署方案"
    assert payload["meta"]["subtitle"] == "仿真推演  点位清单  约束校核"
    assert re.fullmatch(r"\d{4}年\d{1,2}月", payload["meta"]["date"])
    assert payload["meta"]["headerText"] == payload["meta"]["title"]
    assert payload["scene"]["name"] == "无锡市市民中心"
    assert payload["scene"]["shortName"] == "市民中心"
    assert payload["scope"]["coreRadiusM"] == 2000.0
    assert payload["scope"]["outerExtentM"] == 2000.0
    assert payload["scope"]["gridSpacingM"] == 500.0
    assert payload["scope"]["forbiddenBuildings"] == 1
    assert [item["weight"] for item in payload["scope"]["weights"]] == [
        "coverage", "blind", "cost", "feasibility"]
    devices = payload["devices"]
    assert [d["code"] for d in devices] == ["S01", "S02", "S03"]
    assert devices[0]["position"] == [0.0, 62.0, 20.0]   # north = -position[2]
    assert devices[0]["inside"] is True
    assert devices[0]["installation"] == "固定"
    assert devices[0]["siteName"] == "候选点1"
    assert devices[0]["coverageContribution"]
    assert devices[0]["evidence"]["event"]["step"] == 1
    assert devices[0]["evidence"]["budgetRemainingBefore"] == 100.0
    conditions = payload["conditions"]
    assert [c["id"] for c in conditions] == ["nominal", "silent"]
    assert conditions[0]["overall"] == 66.67
    assert conditions[0]["core2km"] == 66.67
    assert conditions[0]["core"] == 66.67
    assert conditions[0]["coreDual"] == 33.33
    assert payload["dynamic"][0]["id"] == "single"
    assert payload["dynamic"][0]["avgDetect"] == 80.0
    assert payload["dynamic"][0]["worstDetect"] == 50.0
    assert payload["dynamic"][0]["capacityOverflow"] == 0
    emc = payload["emc"]
    assert emc["verdict"] == "通过"
    assert emc["conflicts"][0]["distance"] == 156.23
    full = payload["full"]
    assert full["planCount"] == 3
    assert len(full["stages"]) == 3
    assert full["comparison"][0]["name"] == "均衡方案"
    assert full["sampleTotal"] == 6
    assert len(full["coverage"]) == 2
    assert full["coverage"][0][1] == "4/6"
    assert full["coverage"][0][2] == "66.67%"
    assert full["threats"]["results"][0]["meanDetected"] == 80.0
    assert full["parameterSnapshots"]
    assert len(full["parameterSnapshots"]) == 3   # radar-02c / radar-03d / radio-tdoa 各一组
    assert full["parameterSnapshots"][0]["codes"] == ["S01"]
    assert full["core"]["modelId"] == "gba-osm-1"
    assert full["fixedBudget"] == 100.0


def test_payload_brief_omits_full_only_sections():
    payload = payload_from_platform(request("brief"))
    assert payload["kind"] == "brief"
    assert payload["meta"]["subtitle"] == "仿真推演与效果分析"
    assert "full" not in payload
    assert "coverageContribution" not in payload["devices"][0]
    assert "evidence" not in payload["devices"][0]
    assert payload["coverageHeightM"] == 60
    assert len(payload["dynamic"]) >= 1
    assert len(payload["conditions"]) >= 1


def test_payload_missing_report_raises_chinese_error():
    with pytest.raises(PayloadError) as exc_info:
        payload_from_platform({"kind": "full"})
    assert "report" in str(exc_info.value)


def test_payload_unknown_plan_raises():
    req = request("full")
    req["activePlanId"] = "missing-plan"
    with pytest.raises(PayloadError) as exc_info:
        payload_from_platform(req)
    assert "missing-plan" in str(exc_info.value)


# ---------------------------------------------------------------- 端点辅助函数

@pytest.fixture()
def fast_figures(monkeypatch):
    """跳过 matplotlib 图件渲染（模板图件由 scripts/plan_export_verify.py 覆盖），
    用 PIL 占位图验证文档装配与端点序列化，避免 API 测试被渲染耗时拖垮。"""
    from backend.plan_export import export as export_mod

    monkeypatch.setattr(export_mod.FigureProvider, "_generate",
                        lambda self, name: None, raising=True)


def test_endpoint_helper_writes_docx(tmp_path, fast_figures):
    outcome = plan_export_document(request("full"), outdir=tmp_path, convert=False)
    docx = Path(outcome["docx"])
    assert docx.exists() and docx.suffix == ".docx"
    assert outcome["data"] is None
    assert outcome["filename"] == "无锡市市民中心-部署方案-修订版.pdf"
    assert docx.name == "无锡市市民中心-部署方案-修订版.docx"


def test_endpoint_helper_returns_pdf_bytes(tmp_path, fast_figures, monkeypatch):
    def fake_convert(docx_path, pdf_path=None, prefer=None):
        pdf = Path(pdf_path) if pdf_path else Path(docx_path).with_suffix(".pdf")
        pdf.write_bytes(b"%PDF-1.4\n% fake pdf for endpoint serialization test\n")
        return pdf, 3

    monkeypatch.setattr("backend.plan_export.convert.convert_docx_to_pdf", fake_convert)
    outcome = plan_export_document(request("brief"), outdir=tmp_path)
    assert outcome["data"][:5] == b"%PDF-"
    assert outcome["pages"] == 3
    assert outcome["filename"] == "无锡市市民中心-部署方案-精简版.pdf"
    assert (tmp_path / "无锡市市民中心-部署方案-精简版.pdf").read_bytes()[:5] == b"%PDF-"


def test_endpoint_explains_missing_converter(tmp_path, fast_figures, monkeypatch):
    from backend.plan_export.convert import ConvertError

    def broken_convert(docx_path, pdf_path=None, prefer=None):
        raise ConvertError("未找到 LibreOffice（soffice）")

    monkeypatch.setattr("backend.plan_export.convert.convert_docx_to_pdf", broken_convert)
    outcome = plan_export_document(request("brief"), outdir=tmp_path)
    assert outcome["data"] is None
    assert any("PDF 转换不可用" in item for item in outcome["problems"])


def test_export_health_shape():
    health = plan_export_health()
    assert health["ok"] is True
    assert health["docx"] is True
    assert isinstance(health["converters"], list)
    assert health["templateVersions"] == {"full": "integrated-v2.0", "brief": "brief-v2.0"}
    assert isinstance(health["time"], int)


def test_request_must_be_json_object():
    with pytest.raises(PayloadError):
        payload_from_platform([1, 2, 3])


@pytest.mark.parametrize("scene", ["河南", "无锡", "合成场景"])
@pytest.mark.parametrize(("field", "value"), [
    ("activePlanId", None), ("activePlanId", "missing"),
    ("conditionId", ""), ("conditionId", "missing"),
])
def test_selected_ids_must_belong_to_snapshot(scene, field, value):
    req = request()
    req.update(sceneName=scene)
    req[field] = value
    with pytest.raises(PayloadError, match=field):
        payload_from_platform(req)


@pytest.mark.parametrize(("kind", "version"), [("full", "integrated-v2.0"), ("brief", "brief-v2.0")])
def test_formal_http_request_does_not_use_another_template(kind, version, monkeypatch):
    from http.client import HTTPConnection
    from http.server import ThreadingHTTPServer
    from threading import Thread
    from backend.server import make_handler
    from backend.plan_export import brief, full

    monkeypatch.setattr(brief if kind == "brief" else full, "TEMPLATE_VERSION", "other", raising=False)
    handler = make_handler(None)
    monkeypatch.setattr(handler, "require_auth", lambda self: True)
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        thread.start()
        conn = HTTPConnection(*server.server_address, timeout=5)
        try:
            req = dict(request(kind), schemaVersion="plan-export/2.0", templateVersion=version)
            for update, status, message in [({}, 503, version), ({"activePlanId": ""}, 422, "activePlanId")]:
                conn.request("POST", "/api/export/plan", json.dumps({**req, **update}),
                             {"Content-Type": "application/json"})
                response = conn.getresponse()
                assert response.status == status
                assert response.getheader("Content-Disposition") is None
                assert message in json.loads(response.read())["error"]
        finally:
            conn.close()
            server.shutdown()
            thread.join()


def test_formal_attachment_filename():
    from backend.server import _export_filename

    brief = dict(kind="brief", templateVersion="brief-v2.0", planName="不得出现",
                 pdfTitle="无锡市市民中心区域反无装备优化部署方案（精简版）（经济型）")
    assert _export_filename(dict(brief, sceneName="不得影响标题")) == "无锡市市民中心区域反无装备优化部署方案（精简版）（经济型）.pdf"
    assert _export_filename(dict(brief, pdfTitle="深圳/南山:核心*区?\"<>|（精简版）（均衡型）")) == "深圳南山核心区（精简版）（均衡型）.pdf"
    full = dict(kind="full", templateVersion="integrated-v2.0", planName="评/审..")
    assert _export_filename(dict(full, sceneName="深圳/南山:核心*区?\"<>|")) == "深圳南山核心区-评审-部署方案-完整版.pdf"
    assert _export_filename(dict(full, sceneName="🌍" * 40)) == "🌍" * 28 + "-评审-部署方案-完整版.pdf"
    assert _export_filename(dict(full, sceneName="NUL.txt")).startswith("_NUL.txt-")


@pytest.mark.parametrize("kind", ["full", "brief"])
def test_common_document_layout(kind):
    from docx.oxml.ns import qn
    from backend.plan_export.builder import BriefDoc, FullDoc

    doc = FullDoc("样式检查") if kind == "full" else BriefDoc()
    section = doc.section
    assert [round(v.cm, 1) for v in (section.page_width, section.page_height,
            section.top_margin, section.bottom_margin, section.left_margin, section.right_margin)] == [
            21, 29.7, 2, 1.8, 1.9, 1.9]
    normal = doc.doc.styles["Normal"]
    assert normal.font.size.pt == 12 and normal.font.name == "宋体"
    assert normal.paragraph_format.first_line_indent.pt == 24
    assert normal.paragraph_format.line_spacing == 1.5
    if kind == "full":
        assert [doc.doc.styles[f"Heading {i}"].font.size.pt for i in (1, 2, 3)] == [16, 14, 12]
        table = doc.table(["名称"], [["示例"]])
    else:
        assert doc.para("正文").paragraph_format.line_spacing == 1.5
        table = doc.table([["名称"], ["示例"]], [10])
        doc.footer_page_number()
        assert section.footer.paragraphs[0].text == "第页"
        assert section.footer._element.xpath(".//w:fldSimple")[0].get(qn("w:instr")) == "PAGE"
    assert all(row._tr.xpath("./w:trPr/w:cantSplit") for row in table.rows)
    assert table.rows[0]._tr.xpath("./w:trPr/w:tblHeader")
    edges = table._tbl.xpath("./w:tblPr/w:tblBorders/*")
    assert len(edges) == 6
    assert all(edge.get(qn("w:val")) == "single" and edge.get(qn("w:color")) == "808080" for edge in edges)


@pytest.mark.parametrize("kind", ["brief", "full"])
def test_selected_device_views_require_matching_run_and_condition(kind):
    from base64 import b64encode
    from io import BytesIO
    from PIL import Image

    req = request(kind)
    plan = next(p for p in req["report"]["plans"] if p["id"] == req["activePlanId"])
    device = plan["devices"][-1]
    buf = BytesIO()
    Image.new("RGB", (12, 8), "#345678").save(buf, "JPEG")
    image = "data:image/jpeg;base64," + b64encode(buf.getvalue()).decode()
    view = dict(image=image, top=image, deviceId=device["id"], runId=req["run"]["runId"],
                planId=plan["id"], sceneName=req["sceneName"], conditionId=req["conditionId"])
    req["review"].update(deviceViews={plan["id"]: {device["id"]: view}},
                         selection={"planId": plan["id"], "deviceIds": [device["id"]]})
    plates = payload_from_platform(req)["devicePlates"]
    assert len(plates) == 2 and all(blob == buf.getvalue() for blob, caption in plates)
    assert "俯视图" in plates[0][1] and "三维安装视图" in plates[1][1]
    for field in ("runId", "sceneName", "planId", "deviceId", "conditionId"):
        original = view[field]
        view[field] = "old"
        with pytest.raises(PayloadError):
            payload_from_platform(req)
        view[field] = original


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
