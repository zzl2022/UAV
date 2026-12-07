# -*- coding: utf-8 -*-
"""完整版 v3：封面 → 目录 → 按方案分章的施工型部署报告。

正文沿用精简版的字体、字号与表格样式；封面单独建立视觉层级。
目录使用 Word Heading 1/2/3 书签，转 PDF 后回填实际正文页码。
"""
from __future__ import annotations

import re
import shutil
import time
from pathlib import Path

from docx.enum.section import WD_SECTION
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT, WD_TAB_LEADER
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

from . import figures
from .brief_content import attachment_data, overview_text
from .builder import (
    BriefDoc,
    CENTER,
    HEI,
    LEFT,
    SONG,
    format_data_table,
    page_field,
    set_cell_margins,
    set_font,
)
from .convert import ConvertError, controlled_tempdir, convert_docx_to_pdf

TEMPLATE_VERSION = "integrated-v3.0"
LOGO_PATH = Path(__file__).resolve().parents[2] / "src" / "assets" / "logo-full.png"
TOC_TAB_CM = 16.8
HEADING_SIZES = {1: 14.0, 2: 11.0, 3: 9.6}
TABLE_FONT_PT = 8.5
MOUNT_LABELS = {
    "roof": "屋顶固定",
    "facade": "立面固定",
    "ground": "地表固定",
    "repair": "补点固定",
}


class FullV3Doc(BriefDoc):
    """完整版 v3 排版：正文沿用精简版 0.8 缩放。"""

    def __init__(self):
        super().__init__(scale=0.8)

    def heading(self, text, level=1):
        paragraph = self.doc.add_paragraph(text, style=f"Heading {level}")
        paragraph.paragraph_format.first_line_indent = Pt(0)
        paragraph.paragraph_format.space_before = Pt(0 if level == 1 else 9 if level == 2 else 6)
        paragraph.paragraph_format.space_after = Pt(4)
        paragraph.paragraph_format.keep_with_next = True
        for run in paragraph.runs:
            set_font(run, HEI, HEADING_SIZES[level], True)
            run.font.color.rgb = RGBColor(0, 0, 0)
        return paragraph


def _num(value, digits=3):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return ""
    return f"{value:.{digits}f}"


def _location_text(device):
    name = device.get("siteName") or device.get("buildingId") or "未记录"
    building_id = device.get("buildingId")
    if building_id and str(building_id) not in str(name):
        return f"{name}（源建筑 {building_id}）"
    return name


def _form(device):
    if device.get("mobile"):
        return "警车车载"
    mount = device.get("mountKind")
    if mount in MOUNT_LABELS:
        return MOUNT_LABELS[mount]
    return device.get("installation") or "未记录"


def _install_phrase(device):
    text = str(device.get("installationText") or "")
    first = text.split("；")[0].strip()
    if "上方" in first:
        return f"安装于{first}"
    if device.get("aboveGroundM") is not None:
        return f"安装高度 {_num(device['aboveGroundM'], 2)} m（相对地面）"
    if device.get("mountHeightM") is not None:
        return f"挂载高度 {_num(device['mountHeightM'], 2)} m（车顶）"
    support, ground = device.get("supportY"), device.get("groundM")
    if isinstance(support, (int, float)) and isinstance(ground, (int, float)):
        return f"安装高度 {_num(support - ground, 2)} m（相对地面）"
    return ""


def _coordinate_text(device):
    east, north = device.get("east"), device.get("north")
    longitude, latitude = device.get("longitude"), device.get("latitude")
    if east is None or north is None:
        text = "设备平面坐标未记录"
    else:
        text = f"设备位于场景局部坐标东向 {_num(east, 3)} m、北向 {_num(north, 3)} m"
        if longitude is not None and latitude is not None:
            text += f"，对应 WGS84 经纬度东经 {_num(longitude, 6)}°、北纬 {_num(latitude, 6)}°"
    text += "。"
    elevation = _num(device.get("up"), 3)
    if elevation:
        text = text[:-1] + f"；传感器高程 {elevation} m。"
    return text


def _work_parameters(device):
    params = device.get("parameters") if isinstance(device.get("parameters"), dict) else {}
    parts = []
    for key, label, unit in (("frequencyGHz", "频点", "GHz"), ("heading", "方位", "°"), ("pitch", "俯仰", "°")):
        value = params.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            parts.append(f"{label} {value:g}{unit}")
    return "工作时" + "、".join(parts) + "。" if parts else ""


def _saved_notes(device):
    parts = []
    for key in ("roleNote", "notes"):
        value = device.get(key)
        if value:
            parts.append(str(value))
    return "布设说明：" + "；".join(dict.fromkeys(parts)) + "。" if parts else ""


def _device_paragraph(doc, device):
    label = f"{device.get('code') or ''}　{device.get('name') or ''}："
    text = f"布设于{_location_text(device)}，采用{_form(device)}方式"
    install = _install_phrase(device)
    if install:
        text += f"，{install}"
    text += "。"
    text += _coordinate_text(device)
    text += _work_parameters(device)
    text += _saved_notes(device)
    paragraph = doc.doc.add_paragraph()
    paragraph.paragraph_format.first_line_indent = Pt(0)
    paragraph.paragraph_format.space_before = Pt(2)
    paragraph.paragraph_format.space_after = Pt(3)
    paragraph.paragraph_format.line_spacing = 1.35
    paragraph.paragraph_format.keep_together = True
    set_font(paragraph.add_run(label), HEI, doc.BODY_SIZE, True)
    set_font(paragraph.add_run(text), SONG, doc.BODY_SIZE, False)
    return paragraph


def _subheading(doc, text):
    return doc.para(text, indent=False, bold=True, name=HEI, size=10.5, before=6, after=3, keep=True)


def _picture(doc, path, width_cm=15.0):
    paragraph = doc.doc.add_paragraph()
    paragraph.alignment = CENTER
    paragraph.paragraph_format.first_line_indent = Pt(0)
    paragraph.paragraph_format.keep_with_next = True
    paragraph.add_run().add_picture(str(path), width=Cm(width_cm))
    return paragraph


def _border_paragraph(paragraph):
    pPr = paragraph._p.get_or_add_pPr()
    borders = OxmlElement("w:pBdr")
    for edge in ("top", "left", "bottom", "right"):
        element = OxmlElement(f"w:{edge}")
        element.set(qn("w:val"), "single")
        element.set(qn("w:sz"), "8")
        element.set(qn("w:space"), "4")
        element.set(qn("w:color"), "000000")
        borders.append(element)
    pPr.append(borders)


def _cover(doc, ctx):
    meta, scene = ctx["meta"], ctx["scene"]
    top = doc.doc.add_table(rows=1, cols=2)
    top.autofit = False
    top.columns[0].width = Cm(12.4)
    top.columns[1].width = Cm(4.8)
    left, right = top.cell(0, 0), top.cell(0, 1)
    left.width = Cm(12.4)
    right.width = Cm(4.8)
    for cell in (left, right):
        for paragraph in cell.paragraphs:
            paragraph.clear()

    logo_paragraph = left.paragraphs[0]
    logo_paragraph.alignment = LEFT
    logo_paragraph.paragraph_format.first_line_indent = Pt(0)
    if LOGO_PATH.exists():
        logo_paragraph.add_run().add_picture(str(LOGO_PATH), width=Cm(9.2))
    else:
        set_font(logo_paragraph.add_run("反无装备优化部署与仿真推演平台"), HEI, 10, True)
    name_paragraph = left.add_paragraph()
    name_paragraph.paragraph_format.first_line_indent = Pt(0)
    set_font(name_paragraph.add_run("反无装备优化部署与仿真推演平台"), HEI, 9.5, True)

    badge = right.paragraphs[0]
    badge.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    badge.paragraph_format.first_line_indent = Pt(0)
    _border_paragraph(badge)
    set_font(badge.add_run("详细版"), HEI, 11, True)

    doc.para(ctx["sceneName"], indent=False, align=CENTER, size=14, bold=True, name=HEI,
             before=22, after=4)
    doc.para("区域反无装备优化部署方案", indent=False, align=CENTER, size=26, bold=True,
             name=HEI, before=0, after=8)
    if ctx.get("coverFigure"):
        _picture(doc, ctx["coverFigure"], width_cm=15.4)

    doc.para("", indent=False, before=110, after=0)
    rows = [
        ["收录方案", "、".join(meta.get("planNames") or [])],
        ["方案数量", f"{meta.get('planCount', 0)} 套"],
        ["生成日期", meta.get("date") or ""],
    ]
    if meta.get("reportNumber"):
        rows.append(["报告编号", meta["reportNumber"]])
    if meta.get("reportVersion"):
        rows.append(["版本号", meta["reportVersion"]])
    doc.table(rows, [4.2, 12.4], header=False, size=TABLE_FONT_PT, aligns=[CENTER, CENTER])


def _toc(doc, headings, toc):
    doc.para("目录", indent=False, align=CENTER, size=16, bold=True, name=HEI, before=4, after=10)
    for heading in headings:
        level = heading["level"]
        paragraph = doc.doc.add_paragraph()
        paragraph.paragraph_format.first_line_indent = Pt(0)
        paragraph.paragraph_format.left_indent = Cm(0.0 if level == 1 else 0.75 if level == 2 else 1.5)
        paragraph.paragraph_format.space_before = Pt(0)
        paragraph.paragraph_format.space_after = Pt(2)
        paragraph.paragraph_format.line_spacing = 1.15
        paragraph.paragraph_format.tab_stops.add_tab_stop(
            Cm(TOC_TAB_CM), WD_TAB_ALIGNMENT.RIGHT, WD_TAB_LEADER.DOTS)
        page = toc.get(heading["key"], "")
        set_font(paragraph.add_run(f"{heading['text']}\t{page}"), SONG, 10.5, level == 1)


def _empty_footer(section):
    section.footer.is_linked_to_previous = False
    for paragraph in section.footer.paragraphs:
        paragraph.clear()


def _body_footer(section):
    section.footer.is_linked_to_previous = False
    paragraph = section.footer.paragraphs[0]
    paragraph.clear()
    paragraph.alignment = CENTER
    paragraph.paragraph_format.first_line_indent = Pt(0)
    paragraph.add_run("第 ")
    page_field(paragraph, "PAGE")
    paragraph.add_run(" 页")
    for run in paragraph.runs:
        set_font(run, SONG, 8)
    sectPr = section._sectPr
    for old in list(sectPr.findall(qn("w:pgNumType"))):
        sectPr.remove(old)
    number = OxmlElement("w:pgNumType")
    number.set(qn("w:fmt"), "decimal")
    number.set(qn("w:start"), "1")
    sectPr.append(number)


def _coordinate_note(doc, ctx):
    scene = ctx.get("scene") or {}
    origin = scene.get("origin") or []
    if len(origin) >= 2:
        try:
            origin_text = f"东经 {float(origin[0]):.6f}°、北纬 {float(origin[1]):.6f}°"
        except (TypeError, ValueError):
            origin_text = "未记录"
    else:
        origin_text = "未记录"
    origin_clause = "，原点未记录" if origin_text == "未记录" else f"，原点为{origin_text}"
    doc.para(
        "本章坐标均为场景局部 ENU 坐标，X 为东向、Y 为北向，单位 m"
        + origin_clause + "；经纬度为 WGS84。",
        indent=False, size=doc.BODY_SIZE, before=2, after=2,
    )
    core = scene.get("core") or {}
    if core.get("east") is not None and core.get("north") is not None:
        core_text = (f"核心中心位于场景局部坐标东向 {float(core['east']):.3f} m、"
                     f"北向 {float(core['north']):.3f} m")
        if core.get("longitude") is not None and core.get("latitude") is not None:
            core_text += (f"，对应 WGS84 经纬度东经 {float(core['longitude']):.6f}°、"
                          f"北纬 {float(core['latitude']):.6f}°")
        core_text += "；距核心均以该点为起点。"
        doc.para(core_text, indent=False, size=doc.BODY_SIZE, before=0, after=4)


def _vehicle_paragraphs(doc, fleet):
    vehicles = fleet.get("vehicles") or []
    if not vehicles:
        doc.para("当前方案没有可列出的车辆或车载设备。")
        return
    has_schedule = bool(fleet.get("hasSchedule"))
    for vehicle in vehicles:
        label = f"{vehicle.get('id') or '未记录车辆'}："
        area = vehicle.get("area")
        equipment = vehicle.get("equipment") or "未记录装备"
        code = vehicle.get("deviceCode") or vehicle.get("sourceDeviceId")
        equipment_text = f"搭载设备编号{code}（{equipment}）" if code and code != "未记录" else f"搭载{equipment}"
        if area and area != "未记录":
            text = f"该车归属{area}，{equipment_text}；"
        else:
            text = f"当前排程未记录固定所属区域，{equipment_text}；"
        if has_schedule:
            text += "该车按已保存的日常排程执行移动补盲"
        else:
            text += "尚未生成车辆排程，该车仅作为已配置车辆保留"
        description = vehicle.get("description")
        if description and description != "已保存调度未附部署说明":
            text += "，" + description.rstrip("。；;")
        else:
            text += "，部署说明未随排程保存"
        text += "。"
        paragraph = doc.doc.add_paragraph()
        paragraph.paragraph_format.first_line_indent = Pt(0)
        paragraph.paragraph_format.space_before = Pt(2)
        paragraph.paragraph_format.space_after = Pt(3)
        paragraph.paragraph_format.line_spacing = 1.35
        paragraph.paragraph_format.keep_together = True
        set_font(paragraph.add_run(label), HEI, doc.BODY_SIZE, True)
        set_font(paragraph.add_run(text), SONG, doc.BODY_SIZE, False)


def _summary_table(doc, fleet):
    rows = [
        ["参与车辆数", "车载设备数", "排程总时长", "任务时段数"],
        [
            str(fleet.get("vehicleCount") if fleet.get("vehicleCount") is not None else "—"),
            str(fleet.get("mobileDeviceCount") or 0),
            (f"{fleet['durationHours']:.1f} h" if fleet.get("durationHours") is not None else "—"),
            str(fleet.get("taskSlots") if fleet.get("taskSlots") is not None else "—"),
        ],
    ]
    doc.table(rows, [4.3, 4.3, 4.3, 4.3], header=True, size=TABLE_FONT_PT,
              aligns=[CENTER, CENTER, CENTER, CENTER])


def _time_table(doc, fleet):
    rows = [["车辆", "开始", "结束", "任务状态", "点位/去向", "服务盲点数"]]
    for event in fleet.get("events") or []:
        rows.append([
            event.get("vehicleId") or "—",
            event.get("start") or "—",
            event.get("end") or "—",
            event.get("state") or "—",
            event.get("target") or "—",
            str(event.get("blindCount") or 0),
        ])
    doc.table(rows, [2.7, 2.7, 2.7, 1.5, 5.3, 2.1], header=True, size=TABLE_FONT_PT,
              aligns=[CENTER, CENTER, CENTER, CENTER, CENTER, CENTER])


def _fleet_section(doc, module, chapter):
    fleet = module.get("fleet") or {}
    if not fleet.get("configured"):
        return
    doc.heading(f"{chapter}.3　警车部署与排程", 2)
    doc.heading(f"{chapter}.3.1　车辆部署清单", 3)
    if fleet.get("hasSchedule"):
        intro = (f"本方案配置车载设备 {fleet.get('mobileDeviceCount', 0)} 台，"
                 f"已保存排程使用车辆 {fleet.get('vehicleCount', 0)} 辆。")
    else:
        intro = (f"本方案配置车载设备 {fleet.get('mobileDeviceCount', 0)} 台。"
                 "本方案已配置警车，尚未生成车辆排程；以下保留已配置车辆/车载设备清单。")
    doc.para(intro)
    _vehicle_paragraphs(doc, fleet)

    if fleet.get("hasSchedule"):
        doc.heading(f"{chapter}.3.2　车辆排程汇总", 3)
        _summary_table(doc, fleet)
        if fleet.get("vehicleCount") != fleet.get("mobileDeviceCount"):
            doc.para(
                f"说明：车载设备 {fleet.get('mobileDeviceCount', 0)} 台，本次排程使用车辆 "
                f"{fleet.get('vehicleCount', 0)} 辆；未进入排程的车载设备仍按配置清单保留。",
                indent=False, size=8, before=2, after=2,
            )
        doc.heading(f"{chapter}.3.3　时间安排", 3)
        if fleet.get("events"):
            _time_table(doc, fleet)
        else:
            doc.para("已保存排程没有可展示的停留或转移事件。", indent=False, size=8)
    else:
        doc.para("本方案已配置警车，尚未生成车辆排程。", indent=False, size=9, before=2, after=2)


def _heading_plan(ctx):
    headings = []
    for index, module in enumerate(ctx.get("modules") or []):
        chapter = index + 1
        headings.append({"key": f"ch:{index}", "text": module["chapterTitle"], "level": 1})
        headings.append({"key": f"sec:{index}:1", "text": f"{chapter}.1　方案总览", "level": 2})
        headings.append({"key": f"sec:{index}:1:1", "text": f"{chapter}.1.1　部署方案概述", "level": 3})
        headings.append({"key": f"sec:{index}:1:2", "text": f"{chapter}.1.2　场景俯视图", "level": 3})
        headings.append({"key": f"sec:{index}:1:3", "text": f"{chapter}.1.3　装备清单", "level": 3})
        headings.append({"key": f"sec:{index}:2", "text": f"{chapter}.2　装备布设", "level": 2})
        for type_index, section in enumerate(module.get("types") or []):
            number = type_index + 1
            headings.append({
                "key": f"type:{index}:{number}",
                "text": f"{chapter}.2.{number}　{section['typeLabel']}{section.get('suffix', '设备')}",
                "level": 3,
            })
        fleet = module.get("fleet") or {}
        if fleet.get("configured"):
            headings.append({"key": f"sec:{index}:3", "text": f"{chapter}.3　警车部署与排程", "level": 2})
            headings.append({"key": f"sec:{index}:3:1", "text": f"{chapter}.3.1　车辆部署清单", "level": 3})
            if fleet.get("hasSchedule"):
                headings.append({"key": f"sec:{index}:3:2", "text": f"{chapter}.3.2　车辆排程汇总", "level": 3})
                headings.append({"key": f"sec:{index}:3:3", "text": f"{chapter}.3.3　时间安排", "level": 3})
    return headings


def render_full_v3(ctx, toc=None):
    """生成完整版 v3 文档；返回 (docx document, headings 列表)。"""
    toc = toc or {}
    doc = FullV3Doc()
    doc._v3_scene = ctx.get("scene") or {}
    headings = _heading_plan(ctx)

    _cover(doc, ctx)
    toc_section = doc.doc.add_section(WD_SECTION.NEW_PAGE)
    _empty_footer(toc_section)
    _toc(doc, headings, toc)
    body_section = doc.doc.add_section(WD_SECTION.NEW_PAGE)
    _body_footer(body_section)
    _render_body(doc, ctx)
    return doc.doc, headings


def _render_body(doc, ctx):
    scene_name = ctx["sceneName"]
    for index, module in enumerate(ctx.get("modules") or []):
        chapter = index + 1
        paragraph = doc.heading(module["chapterTitle"], 1)
        if index > 0:
            paragraph.paragraph_format.page_break_before = True
        doc.heading(f"{chapter}.1　方案总览", 2)
        doc.heading(f"{chapter}.1.1　部署方案概述", 3)
        overview = overview_text(module)
        if overview:
            doc.para(overview[0])

        doc.heading(f"{chapter}.1.2　场景俯视图", 3)
        figure_path = module.get("figure")
        if figure_path and Path(figure_path).exists():
            _picture(doc, figure_path, width_cm=17.0)
            doc.caption(
                f"图 {chapter}-1  {scene_name} · {module['planName']} 场景俯视图（固定站/车载站/禁部署建筑/2公里边界）",
                before=2,
            )
        else:
            doc.para("当前记录未附场景俯视图，未以示意位置替代实际点位。", indent=False, size=8)
        if module.get("coordinateWarning"):
            doc.para(module["coordinateWarning"], indent=False, size=7.5)

        doc.heading(f"{chapter}.1.3　装备清单", 3)
        intro, rows, widths, _attachment_size = attachment_data(
            module,
            intro=(
                f"下表逐项列出本方案 {len(module['devices'])} 台设备，编号与正文图件及设备ID一一对应；"
                "型号后的“（车载）”表示该实例来自当前移动补盲或车载部署记录。"
                f"距核心为核心水平距离，核心半径 {module['brief']['coreRadiusM'] / 1000:g} 公里；"
                "东向、北向坐标为场景局部米制坐标，北向由 z 坐标取反；高程为传感器上坐标。"
            ),
        )
        doc.para(intro)
        doc.caption(f"表 {chapter}-1  装备部署位置清单", keep=True)
        doc.table(rows, widths, header=True, size=TABLE_FONT_PT)

        doc.heading(f"{chapter}.2　装备布设", 2)
        _coordinate_note(doc, ctx)
        for type_index, section in enumerate(module.get("types") or []):
            number = type_index + 1
            doc.heading(
                f"{chapter}.2.{number}　{section['typeLabel']}{section.get('suffix', '设备')}",
                3,
            )
            devices = section.get("devices") or []
            models = "、".join(section.get("models") or []) or "未记录"
            fixed = sum(1 for device in devices if not device.get("mobile"))
            mobile = len(devices) - fixed
            doc.para(
                f"本方案配置{section['typeLabel']}{section.get('suffix', '设备')}共 {len(devices)} 台，"
                f"涉及型号 {models}；其中固定 {fixed} 台、车载 {mobile} 台。"
                + ("车载设备同时列入本章警车部署与排程。" if mobile else ""),
                keep=True,
            )
            for device in devices:
                _device_paragraph(doc, device)

        _fleet_section(doc, module, chapter)


def _compact(text):
    return re.sub(r"\s+", "", str(text or ""))


def verify_full_v3(pdf, ctx, headings, check_toc=True):
    """校验目录页码、正文页脚、章节标题与图件数量。返回 (页数, {key: 正文页码})。"""
    import pymupdf

    with pymupdf.open(pdf) as document:
        if not document.page_count:
            raise ConvertError("PDF 没有页面")
        texts = [_compact(page.get_text(sort=True)) for page in document]
        bookmarks = {_compact(title): page for _level, title, page in document.get_toc()}
        first = next((item for item in headings if item["level"] == 1), None)
        if first is None:
            raise ConvertError("PDF 无法定位第一章")
        body_start = bookmarks.get(_compact(first["text"]))
        if not body_start:
            raise ConvertError("PDF 无法定位第一章：" + first["text"])
        found = {}
        for heading in headings:
            page = bookmarks.get(_compact(heading["text"]))
            if not page:
                raise ConvertError("PDF 无法定位章节：" + heading["text"])
            found[heading["key"]] = page - body_start + 1

        for index, page in enumerate(document):
            footer = _compact(page.get_text(
                clip=(0, page.rect.height - 63, page.rect.width, page.rect.height), sort=True))
            if index < body_start - 1:
                if re.search(r"第\d+页", footer):
                    raise ConvertError(f"PDF 前置第 {index + 1} 页不应显示页码")
            else:
                body_page = index - body_start + 2
                if f"第{body_page}页" not in footer:
                    raise ConvertError(f"PDF 第 {index + 1} 页页脚应为“第{body_page}页”")

        if check_toc:
            # 保留换行、去掉行内空白，避免页码与下一条目录项粘在一起。
            raw_toc = "".join(document[index].get_text(sort=True)
                              for index in range(1, body_start - 1))
            toc_text = re.sub(r"[^\S\n]+", "", raw_toc).replace("　", "")
            for heading in headings:
                page = found[heading["key"]]
                pattern = (re.escape(_compact(heading["text"])) + r"[.．·…]*"
                           + str(page) + r"(?=\n|$)")
                if not re.search(pattern, toc_text):
                    raise ConvertError("目录页码与正文不一致：" + heading["text"])

        joined = "".join(texts)
        for heading in headings:
            if _compact(heading["text"]) not in joined:
                raise ConvertError("PDF 缺少章节标题：" + heading["text"])
        expected_images = 1 + len(ctx.get("modules") or [])
        if sum(len(page.get_image_info()) for page in document) < expected_images:
            raise ConvertError("PDF 缺少封面或分章俯视图")
        return document.page_count, found


def _figure_spec(ctx, module):
    geometry = ctx.get("geometry") or {}
    return {
        "buildings": geometry.get("buildings") or [],
        "forbidden": geometry.get("forbidden") or {"ids": [], "rings": []},
        "origin": geometry.get("origin") or [0.0, 0.0, 0.0],
        "coreRadiusM": ctx["scope"]["coreRadiusM"],
        "outerExtentM": ctx["scope"]["outerExtentM"],
        "points": [
            {"code": device.get("code"), "east": device.get("east"),
             "north": device.get("north"), "mobile": device.get("mobile")}
            for device in module.get("devices") or []
        ],
        "keyCodes": [device.get("code") for device in module.get("devices") or []],
        "size": [2100, 1900],
        "viewFactor": 1.32,
        "fitPoints": True,
        "rootLabel": ctx["sceneName"],
    }


def _cover_spec(ctx):
    geometry = ctx.get("geometry") or {}
    return {
        "buildings": geometry.get("buildings") or [],
        "forbidden": geometry.get("forbidden") or {"ids": [], "rings": []},
        "origin": geometry.get("origin") or [0.0, 0.0, 0.0],
        "coreRadiusM": ctx["scope"]["coreRadiusM"],
        "outerExtentM": ctx["scope"]["outerExtentM"],
        "size": [2000, 1100],
    }


def export_formal(ctx, target, stem, convert=True):
    """生成完整版 v3 DOCX/PDF；目录页码最多迭代四次直至稳定。"""
    from .convert import _soffice_binary

    started = time.monotonic()
    target = Path(target)
    target.mkdir(parents=True, exist_ok=True)
    with controlled_tempdir("plan-export-v3-") as scratch:
        work = Path(scratch)
        ctx["coverFigure"] = figures.cover_scene_figure(_cover_spec(ctx), work / "cover.png")
        for index, module in enumerate(ctx.get("modules") or []):
            module["figure"] = figures.layout_figure(
                _figure_spec(ctx, module), work / f"layout-{index + 1}.png")

        docx = work / "report.docx"
        converter = "soffice" if _soffice_binary() else "word"
        toc = {}
        pages = None
        pdf = None
        for _attempt in range(4):
            document, headings = render_full_v3(ctx, toc)
            document.save(str(docx))
            if not convert:
                break
            pdf, _ = convert_docx_to_pdf(docx, prefer=converter, strict=True)
            pages, found = verify_full_v3(pdf, ctx, headings, check_toc=bool(toc))
            if toc == found:
                break
            toc = found
        else:
            raise ConvertError("目录页码在四次排版后仍不稳定")

        final = target / f"{stem}.docx"
        shutil.move(str(docx), str(final))
        dest = None
        if convert:
            dest = target / f"{stem}.pdf"
            shutil.move(str(pdf), str(dest))
    return {
        "kind": "full",
        "docx": str(final),
        "pdf": str(dest) if dest else None,
        "pages": pages,
        "problems": list(ctx.get("problems") or []),
        "elapsed": round(time.monotonic() - started, 2),
    }


__all__ = ["TEMPLATE_VERSION", "render_full_v3", "verify_full_v3", "export_formal"]
