"""快照隔离、块结构与正式 DOCX 回归。"""
from io import BytesIO
from base64 import b64encode
from pathlib import Path
import math
import re
import tempfile

import pytest
from PIL import Image, ImageColor
from backend.plan_export.brief_coverage import DISTANCE_COLORS
from backend.plan_export.brief_standard import figure_caption

from backend.test_plan_export_api import request
from backend.plan_export.platform_payload import payload_from_platform
from backend.plan_export.payload import PayloadError
from backend.plan_export.report_content import summary
from backend.plan_export.manifest import FULL, BRIEF
from backend.plan_export.formal import render

ROOT=Path(__file__).resolve().parents[1]


def _coverage_rays(plan, device_ids, samples, core):
    """合成与真实 Worker 同形状的连续径向数据，供页面结构与像素测试使用。"""
    devices={}
    for device_id in device_ids:
        device=next(item for item in plan["devices"] if item["id"]==device_id)
        east,north=device["position"][0],-device["position"][2]
        maximum=0.0
        for sample in samples:
            position=sample["position"]
            maximum=max(maximum,((position[0]-east)**2+(-position[2]-north)**2)**0.5)
        radius=max(500.0,math.ceil(maximum/500.0)*500.0)
        declared=(device.get("parameters") or {}).get("maxRange")
        max_range=min(radius,float(declared) if isinstance(declared,(int,float)) else radius)
        rays=[]
        for index in range(200):
            azimuth=round(index*1.8,10)
            start=100.0+index%5*20
            end=max(start+80,max_range*.55)
            gap=max(end+60,start+120)
            segments=[[start,end]]
            if gap<max_range-20:
                segments.append([gap,max_range])
            rays.append({"azimuthDeg":azimuth,"segments":segments})
        devices[device_id]={"deviceId":device_id,"type":device.get("type"),"presetId":device.get("presetId"),
            "heightM":60.0,"maxRangeM":max_range,"azimuthFovDeg":360.0,"headingDeg":0.0,"fullCircle":True,
            "angularStepDeg":1.8,"radialStepM":20.0,"rays":rays}
    return {"method":"evaluate+query.trace+current-emc/1","heightM":60.0,
            "heightLevels":[30.0,60.0,100.0],"heightSource":"采样高度层 60.0 m",
            "angularStepDeg":1.8,"radialStepM":20.0,"bandsM":[1000.0,2000.0,3000.0],"devices":devices}


def fixture(kind="brief", scene="合成街区", pid="balanced", device_count=None, selected_ids=None, plan_ids=None):
    req=request(kind)
    req.update(sceneId="fixture", sceneName=scene, activePlanId=pid, schemaVersion="plan-export/2.0",
               templateVersion="brief-v2.0" if kind=="brief" else "integrated-v2.0")
    if kind=="brief":
        req["selectedPlanIds"]=plan_ids or [pid]
    plan=next(p for p in req["report"]["plans"] if p["id"]==pid)
    if device_count is not None:
        plan["devices"]=plan["devices"][:device_count]
    def jpeg(color):
        image=BytesIO()
        Image.new("RGB",(80,40),color).save(image,"JPEG")
        return "data:image/jpeg;base64,"+b64encode(image.getvalue()).decode()
    identity=dict(runId=req["run"]["runId"],sceneId=req["sceneId"],planId=pid,conditionId=req["conditionId"])
    if kind=="full":
        ids=selected_ids if selected_ids is not None else [d["id"] for d in plan["devices"][:2]]
        evidence={}
        for device_id in ids:
            evidence[device_id]={figure_kind:dict(identity,deviceId=device_id,kind=figure_kind,
                                                  image=jpeg(("#224477","#337766","#774455")[figure_index]))
                                 for figure_index,figure_kind in enumerate(("layout","coverage","3d"))}
        platform_views={key:dict(identity,deviceId=None,kind="platform",panel=key,image=jpeg(color))
                        for key,color in zip(("parameters","comparison","blindspots","mobile","emc","threats"),
                                             ("#223344","#334455","#445566","#556677","#667788","#778899"))}
        req["review"].update(sceneView=dict(identity,deviceId=None,image=jpeg("#224477")),
                             deviceEvidence={pid:evidence},platformViews=platform_views,
                             selection=dict(planId=pid,deviceIds=ids))
        return req
    from backend.plan_export.brief_coverage import select_device_pair
    req["report"]["settings"]["coreRadius"]=700
    req["report"]["requestId"]="report-fixture"
    if plan_ids and "economy" in plan_ids:
        # 三方案固定页数 fixture：使用报告内已有的真实雷达与无线电设备组成合法异构设备对。
        economic=next(item for item in req["report"]["plans"] if item["id"]=="economy")
        balanced=next(item for item in req["report"]["plans"] if item["id"]=="balanced")
        economic["devices"]=[balanced["devices"][0],balanced["devices"][2]]
        economic["sites"]=[balanced["sites"][0],balanced["sites"][2]]
    core=req["report"]["sampling"]["bounds"]["core"]
    samples=req["report"]["sampling"]["samples"]
    buildings=[
        {"id":"gba-osm-1","height":35,"rings":[[[-45,0,-45],[45,0,-45],[45,0,45],[-45,0,45]]]},
        {"id":"gba-osm-excluded","height":50,"rings":[[[170,0,70],[220,0,70],[220,0,120],[170,0,120]]]},
    ]
    coverage_by_plan={}
    for plan_offset,plan_id in enumerate(req["selectedPlanIds"]):
        module_plan=next(item for item in req["report"]["plans"] if item["id"]==plan_id)
        try:
            ids=select_device_pair(module_plan["devices"],core)["deviceIds"]
        except PayloadError:
            ids=[]
        masks={device_id:[1 if (index+offset+plan_offset)%3 else 0 for index in range(len(samples))]
               for offset,device_id in enumerate(ids)}
        rays=_coverage_rays(module_plan,ids,samples,core)
        module_identity=dict(identity,planId=plan_id)
        coverage_by_plan[plan_id]=dict(module_identity,sceneName=scene,
            reportRequestId="report-fixture",deviceIds=ids,sampleCount=len(samples),masks=masks,rays=rays,
            coveredCounts={device_id:sum(mask) for device_id,mask in masks.items()},buildings=buildings,origin=list(core))
    req["review"].update(sceneName=scene,daily=None,briefCoverageByPlan=coverage_by_plan,
                         briefCoverage=coverage_by_plan[pid])
    return req


@pytest.mark.parametrize(("scene","spacing","levels","budget","limit"),
                         [("河南",300,[25],0,1),("无锡 · 市民中心",400,[30,65],60,8),("合成街区",850,[100,160,240],200,20)])
def test_brief_context_structure_and_dynamic_inputs(scene,spacing,levels,budget,limit):
    req=fixture(scene=scene)
    req["report"]["settings"].update(spacing=spacing,heights=levels,budget=budget,maxDevices=limit)
    ctx=payload_from_platform(req)
    assert ctx["settings"]["budget"]==budget
    assert ctx["settings"]["spacing"]==spacing and ctx["settings"]["heights"]==levels
    assert ctx["settings"]["maxDevices"]==limit
    assert len(ctx["brief"]["pair"]["devices"])==2
    assert ctx["brief"]["pair"]["devices"][0]["type"]!=ctx["brief"]["pair"]["devices"][1]["type"]
    assert ctx["brief"]["pair"]["angleDeg"]>60
    doc=render(ctx,BRIEF)
    titles=[p.text for p in doc.paragraphs if p.style.name=="Heading 1"]
    assert titles==[title for title,_ in BRIEF]
    assert len(doc.tables)==6 and len(doc.inline_shapes)==3
    texts=[p.text for p in doc.paragraphs]
    overview=texts.index("一、部署方案概述")
    first,second=texts[overview+1:overview+3]
    assert ctx["activePlan"]["name"] in first and str(spacing) in first
    assert "贪心" not in first and "反删" not in first and "候选迭代" not in first
    assert all(item in second for item in ("部署设计","覆盖推演","方案选择综合比较","不同威胁下的检出效果","目标检出率"))
    captions=[p.text for p in doc.paragraphs if re.match(r"^表\d+ ",p.text)]
    assert captions[:4]==["表1 分区域部署数量","表2 装备类型、型号、数量与主要任务","表3 可移动警车补盲详情","表4 四种工况覆盖与盲区比较"]
    assert "见表1，表2，表3" in texts[texts.index("二、装备部署详情")+1]
    assert all(p.alignment==1 for p in doc.paragraphs if re.match(r'^表\d+ ',p.text))
    assert sum(cell.text.count('覆盖示意图') for table in doc.tables for row in table.rows for cell in row.cells)==2


def test_full_manifest_and_body_snapshot():
    import hashlib
    ctx=payload_from_platform(fixture("full"))
    ctx["projectSnapshot"]={"status":"missing","files":[],"digest":None}
    doc=render(ctx,FULL)
    text="\n".join([p.text for p in doc.paragraphs]+["|".join(cell.text for cell in row.cells) for table in doc.tables for row in table.rows])
    assert hashlib.sha256(repr(FULL).encode()).hexdigest()=="086a2c0dffc43b1d06b742f0165aa631a6acbe12d483ec3283b7a82fe3931668"
    assert hashlib.sha256(text.encode()).hexdigest()=="0a3f9b957365d774a6edafe40f3fcaac086e0c487a29267c53a9cbb92b9172ea"
    assert len(doc.tables)==13 and len(doc.inline_shapes)==15


def test_selected_plan_and_missing_states():
    req=fixture("full",pid="economy")
    req["report"]["threatsByPlan"].pop("economy")
    ctx=payload_from_platform(req)
    assert ctx["activePlan"]["name"]=="经济方案"
    assert {d["id"] for d in ctx["equipment"]}=={"dev-a1","dev-a2"}
    assert len(ctx["planComparison"])==3
    result=dict(summary(ctx))
    assert result["威胁推演"]==result["电磁兼容校核"]=="未评估"
    assert result["移动补盲"]=="未启用"
    assert result["相对成本"]==24


@pytest.mark.parametrize("field",["runId","sceneId","planId","conditionId","deviceId"])
def test_capture_identity(field):
    req=fixture("full")
    image=req["review"]["deviceEvidence"]["balanced"]["dev-a1"]["3d"]
    image[field]="unrelated"
    with pytest.raises(PayloadError,match="标识"):
        payload_from_platform(req)


@pytest.mark.parametrize("kind",["layout","coverage","3d"])
def test_required_device_evidence_cannot_be_omitted(kind):
    req=fixture("full")
    del req["review"]["deviceEvidence"]["balanced"]["dev-a2"][kind]
    with pytest.raises(PayloadError,match=f"dev-a2.*{kind}"):
        payload_from_platform(req)


def test_departure_alias_and_contribution_based_selection():
    req=fixture("full",selected_ids=["dev-a3","dev-a1"])
    first=req["review"]["deviceEvidence"]["balanced"]["dev-a1"]
    first["departure"]=first.pop("layout")
    first["departure"]["kind"]="departure"
    contribution=req["report"]["plans"][0]["coverageContributions"]["dev-a3"][0]
    contribution.update(independentSamples=3,coveredSamples=3)
    del req["review"]["selection"]
    ctx=payload_from_platform(req)
    assert [device["id"] for device in ctx["representativeDevices"]]==["dev-a3","dev-a1"]
    assert set(ctx["representativeDevices"][1]["figureKeys"])=={"layout","coverage","3d"}


def test_platform_screenshots_require_identity_and_current_panels():
    req=fixture("full")
    req["review"]["platformViews"]["emc"]["runId"]="old-run"
    with pytest.raises(PayloadError,match="平台截图 emc.*标识"):
        payload_from_platform(req)
    req=fixture("full")
    del req["review"]["platformViews"]["mobile"]
    with pytest.raises(PayloadError,match="必需平台截图.*mobile"):
        payload_from_platform(req)


def test_unrun_derived_threats_do_not_create_fake_screenshot():
    req=fixture("full")
    req["report"]["threatsByPlan"].pop("balanced")
    req["review"]["platformViews"].pop("threats")
    ctx=payload_from_platform(req)
    assert "threats" not in [panel["id"] for panel in ctx["platformPanels"]]


@pytest.mark.parametrize(("device_count","expected"),[(2,6),(1,3)])
def test_full_representative_devices_remain_unchanged(device_count,expected):
    ctx=payload_from_platform(fixture("full",device_count=device_count))
    doc=render(ctx,FULL)
    captions=[p.text for p in doc.paragraphs if p.text.startswith("图") and "运行 run-test" in p.text and "当前平台真实界面截图" not in p.text]
    assert len(ctx["representativeDevices"])==device_count
    assert len(captions)==expected
    for device in ctx["representativeDevices"]:
        own=[caption for caption in captions if f"（{device['id']}）" in caption]
        assert len(own)==3


def test_brief_pair_angle_and_tiebreak_match_frontend_rule():
    from backend.plan_export.brief_coverage import select_device_pair
    core=[0,0,0]
    devices=[{"id":"A","type":"radar","position":[100,60,0]},
             {"id":"B","type":"radio","position":[0,60,-120]},
             {"id":"C","type":"optical","position":[-120,60,0]}]
    pair=select_device_pair(devices,core)
    assert pair["deviceIds"]==["A","B"] and pair["maxDistance"]==120 and pair["distanceSum"]==220
    exact60=[devices[0],{"id":"D","type":"radio","position":[50,60,-50*3**0.5]}]
    with pytest.raises(PayloadError,match="严格大于60"):
        select_device_pair(exact60,core)


@pytest.mark.parametrize("device_count",[0,1,2])
def test_brief_rejects_missing_or_illegal_device_pair(device_count):
    with pytest.raises(PayloadError,match="至少两台|合法设备对"):
        payload_from_platform(fixture(device_count=device_count))


@pytest.mark.parametrize("field",["sceneId","runId","planId","conditionId"])
def test_brief_coverage_identity_is_strict(field):
    req=fixture()
    req["review"]["briefCoverage"][field]="unrelated"
    with pytest.raises(PayloadError,match=field):
        payload_from_platform(req)


def test_brief_masks_counts_and_report_identity_are_checked():
    req=fixture()
    device_id=req["review"]["briefCoverage"]["deviceIds"][0]
    req["review"]["briefCoverage"]["masks"][device_id].pop()
    with pytest.raises(PayloadError,match="等长"):
        payload_from_platform(req)
    req=fixture()
    req["review"]["briefCoverage"]["coveredCounts"][device_id]+=1
    with pytest.raises(PayloadError,match="coveredCounts"):
        payload_from_platform(req)
    req=fixture()
    req["review"]["briefCoverage"]["reportRequestId"]="stale"
    with pytest.raises(PayloadError,match="requestId"):
        payload_from_platform(req)


def test_brief_pair_recheck_rejects_frontend_substitution():
    req=fixture()
    req["review"]["briefCoverage"]["deviceIds"].reverse()
    with pytest.raises(PayloadError,match="独立复核"):
        payload_from_platform(req)


def test_brief_figures_are_current_multi_height_pngs_and_honor_exclusions():
    req=fixture()
    for index,sample in enumerate(req["report"]["sampling"]["samples"]):
        sample["agl"]=(30,60,100)[index%3]
    ctx=payload_from_platform(req)
    images=[]
    for figure_index,device in enumerate(ctx["brief"]["pair"]["devices"],1):
        assert device["heights"]==[30.0,60.0,100.0]
        assert device["heightM"]==60.0 and device["rayMeta"]["radialStepM"]==20.0
        image=Image.open(BytesIO(ctx["figures"][device["figureKey"]]))
        assert image.format=="PNG" and image.size==(1400,1400)
        images.append(image.tobytes())
        pixels=list(image.get_flattened_data())
        assert pixels.count(ImageColor.getrgb(DISTANCE_COLORS[0]))>500, "1 公里内连续覆盖区域必须真实着色"
        assert any(r!=g or g!=b for r,g,b in image.get_flattened_data())
        caption=figure_caption(ctx,device,figure_index)
        doc=render(ctx,BRIEF)
        assert caption in [p.text for table in doc.tables for row in table.rows for cell in row.cells for p in cell.paragraphs]
        assert "60米高度层" in caption and device['id'] not in caption
        assert '显示半径' not in caption
        assert f"图{figure_index}的显示半径为{device['radiusM']/1000:g}公里" in ''.join(p.text for p in doc.paragraphs)
    assert images[0]!=images[1]
    before=ctx["figures"][ctx["brief"]["pair"]["devices"][0]["figureKey"]]
    req["buildingExclusions"]=[]
    ctx=payload_from_platform(req)
    image=Image.open(BytesIO(ctx["figures"][ctx["brief"]["pair"]["devices"][0]["figureKey"]]))
    assert before!=ctx["figures"][ctx["brief"]["pair"]["devices"][0]["figureKey"]]


@pytest.mark.parametrize(("verdict","expected"),[("pass","通过"),("degraded","存在提示／降额"),("fail","未通过"),(None,"未评估")])
def test_brief_emc_expression_matrix(verdict,expected):
    req=fixture()
    if verdict is None:
        req["report"]["emc"]={}
    else:
        req["report"]["emc"]["balanced"].update(verdict=verdict,counts={"fail":int(verdict=="fail"),"warning":int(verdict=="degraded")})
    doc=render(payload_from_platform(req),BRIEF)
    text="\n".join(p.text for p in doc.paragraphs)
    assert expected in text
    if verdict is None:
        assert "不得把缺少记录解释为零冲突" in text


def test_full_daily_schedule_accepts_identity_bound_to_active_plan():
    req=fixture("full")
    identity={"runId":req["run"]["runId"],"planId":"balanced","conditionId":"nominal"}
    req["review"]["daily"]={"schema":"fleet-schedule/1","status":"scheduled","identity":identity,
        "availableVehicleCount":1,"usedVehicleCount":1,"vehicles":[]}
    ctx=payload_from_platform(req)
    assert ctx["daily"]["identity"]==identity
    req["review"]["daily"]["identity"]["planId"]="coverage"
    with pytest.raises(PayloadError,match="日常部署估算"):
        payload_from_platform(req)


def test_brief_daily_schedule_is_conditional_and_ordered():
    req=fixture()
    doc=render(payload_from_platform(req),BRIEF)
    assert len(doc.tables)==6
    assert not any("逐车排班" in p.text for p in doc.paragraphs)
    identity={"runId":req["run"]["runId"],"planId":"balanced","conditionId":"nominal"}
    req["review"]["daily"]={"schema":"fleet-schedule/1","status":"scheduled","identity":identity,
        "availableVehicleCount":1,"usedVehicleCount":1,"parameters":{"startMinute":480,"speedMps":8.333},
        "vehicles":[{"id":"fleet-vehicle-1","events":[
            {"kind":"dwell","siteId":"site-a","startSecond":0,"endSecond":600,"blindSampleIds":["s1"]},
            {"kind":"transfer","fromSiteId":"site-a","toSiteId":"site-b","startSecond":600,"endSecond":900,"blindSampleIds":[]},
        ]}]}
    doc=render(payload_from_platform(req),BRIEF)
    captions=[p.text for p in doc.paragraphs if re.match(r"^表\d+ ",p.text)]
    assert len(doc.tables)==7
    assert captions[3]=="表4 日常部署逐车排班" and captions[4]=="表5 四种工况覆盖与盲区比较"
    schedule=doc.tables[3]
    assert [cell.text for cell in schedule.rows[0].cells]==["车辆","开始时间","结束时间","任务","服务点位或去向","服务盲点数"]
    assert schedule.rows[2].cells[3].text=="点位转移"


def test_brief_conditions_blindness_and_attachment_expression_matrix():
    req=fixture()
    req["report"]["plans"][0]["devices"][0]["mobileRepair"]=True
    req["report"]["plans"][0]["sites"][0]["installation"]="警车移动部署"
    ctx=payload_from_platform(req)
    doc=render(ctx,BRIEF)
    coverage=doc.tables[4]
    assert [cell.text for cell in coverage.rows[0].cells]==["评估工况","全域覆盖率","核心区覆盖率","采样盲区占比"]
    assert [row.cells[0].text for row in coverage.rows[1:]]==["理想基线情况","无人机无线电静默","环境电磁干扰","气象与噪声干扰"]
    assert coverage.rows[3].cells[1].text=="缺失" and coverage.rows[4].cells[1].text=="缺失"
    attachment=doc.tables[-1]
    assert [cell.text.replace('\n','') for cell in attachment.rows[0].cells]==["设备编号","型号与功能名称","距核心（米）","东向坐标（米）","北向坐标（米）","高程（米）"]
    assert "（车载）" in attachment.rows[1].cells[1].text
    assert not any(p.text.startswith("注：") for p in doc.paragraphs)
    text="\n".join(p.text for p in doc.paragraphs)
    assert text.index("（一）工况说明")<text.index("（二）盲区分析")<text.index("（三）电磁兼容分析")
    assert "控制变量方法" in text


@pytest.mark.parametrize(("repair","expected"),[
    (None,"未运行"),
    ({"conditionId":"nominal","beforeBlindCount":3,"afterBlindCount":1,"addedDeviceCount":2,"status":"partial"},"部分完成"),
    ({"conditionId":"nominal","beforeBlindCount":3,"afterBlindCount":0,"addedDeviceCount":2,"status":"covered"},"当前采样盲点已消除"),
])
def test_brief_repair_expression_matrix(repair,expected):
    req=fixture()
    req["report"]["plans"][0]["derivation"]=repair or {}
    doc=render(payload_from_platform(req),BRIEF)
    assert doc.tables[2].rows[1].cells[-1].text==expected


def test_brief_zero_and_missing_blindspots_are_not_conflated():
    req=fixture()
    metric=req["report"]["plans"][0]["metrics"][0]
    metric.update(covered=metric["total"],coverageRate=1.0,coreCoverageRate=1.0,blindRate=0.0)
    doc=render(payload_from_platform(req),BRIEF)
    assert "当前工况无未覆盖采样点" in "\n".join(p.text for p in doc.paragraphs)
    req=fixture()
    req["report"]["plans"][0]["metrics"][0]["covered"]=None
    doc=render(payload_from_platform(req),BRIEF)
    assert "未提供有效盲点统计" in "\n".join(p.text for p in doc.paragraphs)


@pytest.mark.parametrize("ids",[None,[],["balanced","balanced"],["balanced","coverage","economy","balanced"],["missing"]])
def test_brief_selected_plan_ids_are_strict(ids):
    req=fixture()
    if ids is None:
        req.pop("selectedPlanIds")
    else:
        req["selectedPlanIds"]=ids
        if ids==["balanced","balanced"]:
            req["review"]["briefCoverageByPlan"].pop("balanced")
    with pytest.raises(PayloadError,match="selectedPlanIds|方案"):
        payload_from_platform(req)


def test_brief_active_plan_may_be_unselected_after_transport_pruning():
    req=fixture()
    req["activePlanId"]="enhanced"
    req["report"]["plans"]=[item for item in req["report"]["plans"] if item["id"]=="balanced"]
    ctx=payload_from_platform(req)
    assert ctx["selectedPlanIds"]==["balanced"] and ctx["activePlan"]["id"]=="balanced"
    assert ctx["briefModules"][0]["meta"]["planId"]=="balanced"


def test_brief_daily_only_belongs_to_identity_matching_active_module():
    req=fixture(plan_ids=["balanced","coverage","economy"])
    identity={"runId":req["run"]["runId"],"planId":"balanced","conditionId":"nominal"}
    req["review"]["daily"]={"schema":"fleet-schedule/1","status":"scheduled","identity":identity,
        "availableVehicleCount":1,"usedVehicleCount":1,"parameters":{"startMinute":480,"speedMps":8.333},
        "vehicles":[{"id":"fleet-vehicle-1","events":[{"kind":"dwell","siteId":"site-a",
            "startSecond":0,"endSecond":600,"blindSampleIds":["s1"]}]}]}
    ctx=payload_from_platform(req)
    assert [module["daily"] for module in ctx["briefModules"]]==[req["review"]["daily"],None,None]
    req["review"]["daily"]["identity"]["planId"]="coverage"
    with pytest.raises(PayloadError,match="日常部署估算"):
        payload_from_platform(req)


@pytest.mark.parametrize("count",[1,2,3])
def test_brief_modular_real_pdf_has_cover_and_naturally_paginated_modules(count,tmp_path):
    from backend.server import plan_export_document, plan_export_health
    if not plan_export_health().get("converters"):
        pytest.skip("未安装 Word 或 LibreOffice，跳过真实 PDF 转换")
    ids=["balanced","coverage","economy"][:count]
    req=fixture(plan_ids=ids)
    outcome=plan_export_document(req,outdir=tmp_path/str(count))
    assert outcome["data"] and outcome["pages"]>=1+count
    assert outcome["payload"]["selectedPlanIds"]==ids
    assert [module["activePlan"]["id"] for module in outcome["payload"]["briefModules"]]==ids
    expected_title="合成街区区域反无装备优化部署方案（精简版）（"+"、".join(
        ["均衡型","覆盖优先方案","经济型"][:count])+"）"
    assert outcome["payload"]["pdfTitle"]==expected_title
    assert outcome["filename"]==expected_title+".pdf"
    assert Path(outcome["docx"]).with_suffix(".pdf").name==outcome["filename"]


def _track_temporary_directories(monkeypatch):
    created=[]
    real=tempfile.TemporaryDirectory
    class Tracked:
        def __init__(self,*args,**kwargs):
            self.context=real(*args,**kwargs)
        def __enter__(self):
            path=self.context.__enter__()
            created.append(Path(path))
            return path
        def __exit__(self,*args):
            return self.context.__exit__(*args)
    monkeypatch.setattr(tempfile,"TemporaryDirectory",Tracked)
    return created


def test_export_temporary_directories_cleaned_after_success(monkeypatch):
    from backend.server import plan_export_document
    created=_track_temporary_directories(monkeypatch)
    outcome=plan_export_document(fixture(),convert=False)
    assert outcome["filename"]=="合成街区区域反无装备优化部署方案（精简版）（均衡型）.pdf"
    assert created and all(not path.exists() for path in created)


def test_export_temporary_directory_cleaned_after_failure(monkeypatch):
    from backend.server import plan_export_document
    created=_track_temporary_directories(monkeypatch)
    def fail(*args,**kwargs):
        raise RuntimeError("模拟取消或转换进程失败")
    monkeypatch.setattr("backend.plan_export.export.export_plan_document",fail)
    with pytest.raises(RuntimeError,match="模拟取消"):
        plan_export_document(fixture())
    assert created and all(not path.exists() for path in created)


def test_explicit_outdir_keeps_delivery_without_scratch(monkeypatch,tmp_path):
    from backend.server import plan_export_document
    created=_track_temporary_directories(monkeypatch)
    outcome=plan_export_document(fixture(),outdir=tmp_path,convert=False)
    docx=Path(outcome["docx"])
    assert docx.exists() and docx.parent==tmp_path
    assert list(tmp_path.iterdir())==[docx]
    assert created and all(not path.exists() for path in created)


def test_temp_root_environment_override_is_used_and_cleaned(monkeypatch,tmp_path):
    from backend.plan_export.convert import controlled_tempdir
    root=tmp_path/"controlled-root"
    monkeypatch.setenv("PLAN_EXPORT_TEMP_DIR",str(root))
    with controlled_tempdir("plan-export-probe-") as scratch:
        path=Path(scratch)
        assert path.parent==root and path.is_dir()
    assert not path.exists()
    assert root.is_dir() and not list(root.iterdir())


def test_all_export_tempdirs_stay_out_of_repository_root(monkeypatch,tmp_path):
    from backend.plan_export import convert as convert_module
    from backend.plan_export import export as export_module
    from backend.server import plan_export_document
    monkeypatch.delenv("PLAN_EXPORT_TEMP_DIR",raising=False)
    monkeypatch.setattr(tempfile,"gettempdir",lambda:str(ROOT))
    monkeypatch.setattr(export_module.FigureProvider,"_generate",lambda self,name:None)
    before=set(ROOT.glob("plan-export-*"))
    created=_track_temporary_directories(monkeypatch)

    # 旧导出：API 根、export 根及 figures 工作目录。
    plan_export_document(request("brief"),convert=False)
    # 正式精简版：formal 的排版/转换工作目录。
    plan_export_document(fixture(),convert=False)

    # LibreOffice 路线：由假转换器写实际输出，不启动外部程序或修改 PDF 内容。
    docx=tmp_path/"input.docx"
    docx.write_bytes(b"fixture")
    monkeypatch.setattr(convert_module,"_soffice_binary",lambda:"soffice")
    def fake_run(command,**kwargs):
        outdir=Path(command[command.index("--outdir")+1])
        (outdir/"input.pdf").write_bytes(b"%PDF-fixture")
        return convert_module.subprocess.CompletedProcess(command,0,stdout=b"",stderr=b"")
    monkeypatch.setattr(convert_module.subprocess,"run",fake_run)
    output=tmp_path/"output.pdf"
    convert_module.convert_with_soffice(docx,output)
    assert output.read_bytes()==b"%PDF-fixture"

    def fail_run(*args,**kwargs):
        raise RuntimeError("模拟转换失败")
    monkeypatch.setattr(convert_module.subprocess,"run",fail_run)
    with pytest.raises(RuntimeError,match="模拟转换失败"):
        convert_module.convert_with_soffice(docx,tmp_path/"failed.pdf")

    controlled_root=ROOT/"artifacts"/".plan-export-tmp"
    names=[path.name for path in created]
    assert any(name.startswith("plan-export-api-") for name in names)
    assert any(name.startswith("plan-export-figures-") for name in names)
    assert any(name.startswith("plan-export-soffice-") for name in names)
    assert all(path.parent==controlled_root for path in created)
    assert all(not path.exists() for path in created)
    assert set(ROOT.glob("plan-export-*"))==before

