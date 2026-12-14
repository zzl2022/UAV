# -*- coding: utf-8 -*-
"""完整版 v3：多方案上下文、施工字段、目录结构与车辆排程回归。"""
from __future__ import annotations

import copy
import re
from pathlib import Path

import pytest
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn

from backend.test_plan_export_api import request
from backend.plan_export.brief_content import attachment_data, overview_text
from backend.plan_export.brief_language import ORGANIZATION
from backend.plan_export.brief_standard import overview as brief_overview
from backend.plan_export.full_v3 import render_full_v3
from backend.plan_export.platform_payload import payload_from_platform
from backend.server import plan_export_health

GEOMETRY = {
    "buildings": [
        {"id": "b-north", "height": 35, "rings": [[[-220, 0, -220], [220, 0, -220],
                                                    [220, 0, 220], [-220, 0, 220]]]},
        {"id": "b-east", "height": 50, "rings": [[[320, 0, 320], [520, 0, 320],
                                                  [520, 0, 520], [320, 0, 520]]]},
    ],
    "forbidden": {"ids": ["b-east"], "rings": [[[320, 0, 320], [520, 0, 320],
                                                 [520, 0, 520], [320, 0, 520]]]},
    "origin": [0.0, 0.0, 0.0],
}


def v3_request(plan_ids=("balanced", "economy")):
    req = request("full")
    req.update(
        schemaVersion="plan-export/2.0",
        templateVersion="integrated-v3.0",
        selectedPlanIds=list(plan_ids),
        geometry=copy.deepcopy(GEOMETRY),
    )
    return req


def add_mobile_schedule(req):
    plan = next(item for item in req["report"]["plans"] if item["id"] == "balanced")
    device = copy.deepcopy(plan["devices"][0])
    device.update(
        id="mobile-1",
        position=[-10.0, 2.0, -10.0],
        mobileRepair={"platform": "police-car", "deployment": "警车移动部署",
                      "mountHeightM": 2.0, "mountHeightSource": "模型假设",
                      "roadReachabilityVerified": False},
    )
    site = {
        "id": "mobile-site-1", "name": "开阔地表几何代理点",
        "position": [-10.0, 2.0, -10.0], "buildingId": None, "mountKind": "ground",
        "groundM": 0.0, "mountHeightM": 2.0, "aboveGroundM": 2.0,
        "installation": "警车移动部署（可移动雷达）；挂载高度 2 m",
        "deployment": "police-car", "roadReachabilityVerified": False,
    }
    plan["devices"].append(device)
    plan["sites"].append(site)
    daily = {
        "schema": "fleet-schedule/1",
        "identity": {"siteId": "wuxi", "runId": "run-test", "planId": "balanced",
                     "conditionId": "nominal"},
        "availableVehicleCount": 1,
        "usedVehicleCount": 1,
        "durationSeconds": 3600,
        "parameters": {"startMinute": 480, "speedMps": 8.333},
        "vehicles": [{
            "id": "fleet-vehicle-1", "sourceDeviceId": "mobile-1", "presetId": "radar-02c",
            "events": [
                {"kind": "dwell", "startSecond": 0, "endSecond": 1800,
                 "siteId": "mobile-site-1", "blindSampleIds": ["sample-1"]},
                {"kind": "dwell", "startSecond": 1800, "endSecond": 3600,
                 "siteId": "mobile-site-1", "blindSampleIds": ["sample-2"]},
            ],
        }],
    }
    req["review"]["dailyByPlan"] = {"balanced": daily}
    return req, daily


def test_v3_multi_plan_context_isolated():
    req = v3_request(["balanced", "economy"])
    ctx = payload_from_platform(req)
    assert ctx["kind"] == "full"
    assert ctx["templateVersion"] == "integrated-v3.0"
    assert ctx["selectedPlanIds"] == ["balanced", "economy"]
    assert [module["planId"] for module in ctx["modules"]] == ["balanced", "economy"]
    assert [module["chapterTitle"] for module in ctx["modules"]] == [
        "第一章　均衡型方案", "第二章　经济型方案"]
    for module in ctx["modules"]:
        plan = next(item for item in req["report"]["plans"] if item["id"] == module["planId"])
        assert [device["id"] for device in module["devices"]] == [
            device["id"] for device in plan["devices"]]
        assert module["sceneId"] == "wuxi"
        assert module["devices"][0]["longitude"] is not None
        assert module["devices"][0]["latitude"] is not None
        assert len(overview_text(module)) == 2
        intro, rows, widths, _size = attachment_data(module)
        assert "本方案" in intro or "逐项列出" in intro
        assert len(rows) == len(module["devices"]) + 1
        assert widths == [1.4, 4.4, 2.4, 3.0, 3.0, 2.4]


def test_v3_docx_cover_toc_device_paragraphs():
    req = v3_request(["balanced", "economy"])
    ctx = payload_from_platform(req)
    document, headings = render_full_v3(ctx, {})
    paragraphs = [paragraph.text for paragraph in document.paragraphs]
    assert document.core_properties.title == "无锡市市民中心区域反无装备优化部署方案"
    assert document.core_properties.author == ORGANIZATION
    assert any("区域反无装备优化部署方案" in text for text in paragraphs)
    assert brief_overview(ctx["modules"][0])[0] in paragraphs
    assert "详细版" in paragraphs
    assert "部署方案报告" in paragraphs
    assert re.match(r"^RPT-\d{8}-\d{6}$", ctx["meta"]["reportNumber"])
    assert "报告编号" not in paragraphs
    assert "目录" in paragraphs
    assert document.styles["Normal"].font.size.pt == 12
    assert document.styles["Title"].font.size.pt == 15
    assert document.styles["Footer"].font.size.pt == 9
    assert document.styles["Heading 1"].font.size.pt == 14
    assert document.styles["Heading 2"].font.size.pt == 12
    assert document.styles["Heading 3"].font.size.pt == 12
    badge = next(paragraph for paragraph in document.paragraphs if paragraph.text == "详细版")
    assert badge.alignment == WD_ALIGN_PARAGRAPH.RIGHT
    assert badge.runs[0].font.size.pt == 12
    assert [heading["text"] for heading in headings] == [
        "第一章　均衡型方案", "1.1　方案总览", "1.1.1　部署方案概述",
        "1.1.2　场景俯视图", "1.1.3　装备清单", "1.2　装备布设",
        "1.2.1　雷达设备", "1.2.2　无线电侦测设备", "1.3　警车部署与排程",
        "第二章　经济型方案", "2.1　方案总览", "2.1.1　部署方案概述",
        "2.1.2　场景俯视图", "2.1.3　装备清单", "2.2　装备布设", "2.2.1　雷达设备",
        "2.3　警车部署与排程",
    ]
    assert sum(p.text.startswith("普通设备计入原方案") for p in document.paragraphs) == 2
    assert sum(p.text.startswith("本方案未记录车载设备") for p in document.paragraphs) == 2
    assert len(document.sections) == 3
    assert document.sections[2].footer.paragraphs[0].text.startswith("第")

    attachment_tables = [
        table for table in document.tables
        if [cell.text for cell in table.rows[0].cells] == [
            "编号", "型号", "距核心（m）", "东向坐标（m）", "北向坐标（m）", "高程（m）"]
    ]
    assert len(attachment_tables) == 2
    first = attachment_tables[0]
    _intro, expected_rows, _widths, _size = attachment_data(ctx["modules"][0])
    compact = lambda value: re.sub(r"\s+", "", str(value))
    assert [[compact(cell.text) for cell in row.cells] for row in first.rows] == [
        [compact(value) for value in row] for row in expected_rows]

    device_paragraphs = [text for text in paragraphs if re.match(r"^S\d+　", text)]
    assert len(device_paragraphs) == sum(len(module["devices"]) for module in ctx["modules"])
    for text in device_paragraphs:
        assert "布设于" in text and "采用" in text
        assert "设备位于场景局部坐标" in text
        assert "传感器高程" in text

    device = next(paragraph for paragraph in document.paragraphs
                  if re.match(r"^S\d+　", paragraph.text))
    assert device.alignment == WD_ALIGN_PARAGRAPH.JUSTIFY
    assert device.paragraph_format.first_line_indent.pt == 24
    assert device.paragraph_format.line_spacing == 1.5
    for run in device.runs:
        if not run.text:
            continue
        assert run.font.size.pt == 12
        fonts = run._r.rPr.rFonts
        assert fonts.get(qn("w:eastAsia")) == "宋体"
        assert fonts.get(qn("w:ascii")) == "Times New Roman"
        assert fonts.get(qn("w:hAnsi")) == "Times New Roman"

    heading = next(paragraph for paragraph in document.paragraphs
                   if paragraph.style.name == "Heading 1" and paragraph.text.startswith("第一章"))
    assert heading.runs[0].font.size.pt == 14
    fonts = heading.runs[0]._r.rPr.rFonts
    assert fonts.get(qn("w:eastAsia")) == "宋体"
    assert fonts.get(qn("w:ascii")) == "Times New Roman"

    for table in document.tables:
        for row in table.rows:
            for cell in row.cells:
                for paragraph in cell.paragraphs:
                    assert paragraph.alignment == WD_ALIGN_PARAGRAPH.CENTER
                    for run in paragraph.runs:
                        if run.text:
                            assert run.font.size.pt == 10.5

    for paragraph in document.paragraphs:
        if re.match(r"^[图表] \d+-\d+", paragraph.text):
            assert paragraph.alignment == WD_ALIGN_PARAGRAPH.CENTER

    joined = "\n".join(paragraphs)
    assert "类型构成为" not in joined
    assert "当前方案「" not in joined
    assert "1.1.1　部署方案概述" in joined
    assert "1.1.2　场景俯视图" in joined
    assert "1.1.3　装备清单" in joined
    assert "核心中心位于场景局部坐标" in joined
    assert "对应赛题任务三" not in joined


def test_v3_each_device_appears_once_in_paragraphs():
    req = v3_request(["balanced"])
    ctx = payload_from_platform(req)
    document, _headings = render_full_v3(ctx, {})
    codes = [match.group(1) for match in (
        re.match(r"^(S\d+)　", paragraph.text) for paragraph in document.paragraphs) if match]
    assert len(codes) == len(set(codes))
    assert sorted(codes) == sorted(device["code"] for device in ctx["modules"][0]["devices"])


def test_v3_fleet_vehicle_list_summary_and_time_table():
    req, daily = add_mobile_schedule(v3_request(["balanced", "economy"]))
    ctx = payload_from_platform(req)
    balanced = next(module for module in ctx["modules"] if module["planId"] == "balanced")
    assert balanced["fleet"]["configured"] is True
    assert balanced["fleet"]["hasSchedule"] is True
    assert balanced["fleet"]["vehicleCount"] == 1
    assert balanced["fleet"]["mobileDeviceCount"] == 1
    assert balanced["fleet"]["taskSlots"] == 2
    assert balanced["fleet"]["vehicles"][0]["equipment"] == "02C 三坐标雷达"
    assert balanced["fleet"]["vehicles"][0]["equipmentName"] == "02C 三坐标雷达"
    assert balanced["fleet"]["vehicles"][0]["displayName"] == "第1辆补盲警车"
    assert balanced["fleet"]["vehicles"][0]["area"] == "调度点位1"
    assert balanced["fleet"]["events"][0]["vehicleName"] == "第1辆补盲警车"
    assert balanced["fleet"]["events"][0]["target"] == "调度点位1"
    assert len(balanced["fleet"]["events"]) == 2

    document, headings = render_full_v3(ctx, {})
    assert {"1.3　警车部署与排程", "1.3.1　车辆部署清单", "1.3.2　车辆排程汇总",
            "1.3.3　时间安排"}.issubset({heading["text"] for heading in headings})
    joined = "\n".join(paragraph.text for paragraph in document.paragraphs)
    assert "1.3.1　车辆部署清单" in joined
    assert "1.3.2　车辆排程汇总" in joined
    assert "1.3.3　时间安排" in joined
    vehicle_paragraph = next(
        paragraph.text for paragraph in document.paragraphs
        if paragraph.text.startswith("第1辆补盲警车：")
    )
    assert "归属调度点位1" in vehicle_paragraph and re.search(r"搭载设备编号S\d+（02C 三坐标雷达）", vehicle_paragraph)
    assert "该车按已保存的日常排程执行移动补盲" in vehicle_paragraph
    assert "警车移动部署" in vehicle_paragraph
    summary = next(
        table for table in document.tables
        if [cell.text for cell in table.rows[0].cells] == [
            "参与车辆数", "车载设备数", "排程总时长", "任务时段数"]
    )
    assert [cell.text for cell in summary.rows[1].cells] == ["1", "1", "1.0 h", "2"]
    time_table = next(
        table for table in document.tables
        if [cell.text for cell in table.rows[0].cells] == [
            "车辆", "开始", "结束", "任务状态", "点位/去向", "服务盲点数"]
    )
    assert len(time_table.rows) == 3
    assert time_table.rows[1].cells[0].text == "第1辆补盲警车"
    assert time_table.rows[1].cells[3].text == "停留"
    assert time_table.rows[1].cells[4].text == "调度点位1"


def test_v3_missing_schedule_keeps_vehicle_list():
    req = v3_request(["balanced"])
    req, _daily = add_mobile_schedule(req)
    req["review"].pop("dailyByPlan")
    ctx = payload_from_platform(req)
    module = ctx["modules"][0]
    assert module["fleet"]["configured"] is True
    assert module["fleet"]["hasSchedule"] is False
    assert module["fleet"]["vehicles"][0]["provisional"] is True
    document, _headings = render_full_v3(ctx, {})
    joined = "\n".join(paragraph.text for paragraph in document.paragraphs)
    assert "本方案已配置警车，尚未生成车辆排程" in joined


@pytest.mark.parametrize("plan_ids", [("balanced",), ("balanced", "economy")])
def test_v3_real_pdf_single_and_multi(plan_ids, tmp_path):
    if not plan_export_health().get("converters"):
        pytest.skip("未安装 Word 或 LibreOffice，跳过真实 PDF 转换")
    from backend.plan_export.full_v3 import export_formal

    req = v3_request(plan_ids)
    ctx = payload_from_platform(req)
    outcome = export_formal(ctx, tmp_path, f"v3-{len(plan_ids)}", convert=True)
    assert outcome["pdf"] and Path(outcome["pdf"]).exists()
    assert outcome["pages"] and outcome["pages"] >= 3
    assert outcome["docx"] and Path(outcome["docx"]).exists()


def test_daily_schedule_without_appended_devices_keeps_counts_separate():
    req, _ = add_mobile_schedule(v3_request(["balanced"]))
    plan = next(p for p in req["report"]["plans"] if p["id"] == "balanced")
    plan["devices"].pop()
    plan["sites"].pop()
    ctx = payload_from_platform(req)
    fleet = ctx["modules"][0]["fleet"]
    assert fleet["vehicleCount"] == 1 and fleet["mobileDeviceCount"] == 0
    assert fleet["vehicles"][0]["equipmentName"] == "02C 三坐标雷达"
    assert fleet["vehicles"][0]["sourceDeviceId"] == "mobile-1"
    document, _ = render_full_v3(ctx, {})
    joined = "".join(p.text for p in document.paragraphs)
    assert "车辆数来自日常排程" in joined and "搭载02C 三坐标雷达" in joined
    assert "mobile-1" not in joined
