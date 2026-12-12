"""精简版固定规范：独立封面、固定字号、中文名称和并排彩色图件。"""
from io import BytesIO
from datetime import datetime
from pathlib import Path
import re

from docx.enum.section import WD_SECTION_START
from docx.enum.table import WD_ALIGN_VERTICAL
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor
from docx.text.run import Run

from .builder import BriefDoc, SONG, page_field
from .brief_content import CONDITION_DEFINITIONS, TYPE_TASKS, _clock, _date, _emc_text, _number, _percent, _valid_daily, _value
from .brief_language import ORGANIZATION, TYPE_NAMES, condition, device_label, model_aliases, model_key, scene_name, state, title
from .brief_table_layout import prepare_table
from .convert import ConvertError

JUSTIFY = WD_ALIGN_PARAGRAPH.JUSTIFY
CENTER = WD_ALIGN_PARAGRAPH.CENTER
SECTIONS = ("一、部署方案概述", "二、装备部署详情", "三、关键点位展示", "四、方案可行性分析")
FIGURE_WIDTH_CM = 8.3
COVER_LOGO = Path(__file__).with_name('assets') / 'university-emblem.png'


def font(run, size=12, bold=False):
    run.font.name = "Times New Roman"
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.color.rgb = RGBColor(0, 0, 0)
    fonts = run._element.get_or_add_rPr().rFonts
    for key, value in (("ascii", "Times New Roman"), ("hAnsi", "Times New Roman"), ("cs", "Times New Roman"), ("eastAsia", SONG)):
        fonts.set(qn("w:" + key), value)
    for key in ("asciiTheme", "hAnsiTheme", "cstheme", "eastAsiaTheme"):
        fonts.attrib.pop(qn("w:" + key), None)


class StandardDoc(BriefDoc):
    SHADE = "F2F2F2"
    TABLE_SIZE = 10.5
    CAPTION_SIZE = 10.5
    HEADING_SIZE = 14

    def __init__(self):
        super().__init__(scale=1)
        for border in list(self.doc.styles.element.iter(qn("w:pBdr"))):
            border.getparent().remove(border)
        for style in self.doc.styles:
            if not hasattr(style, "font"):
                continue
            style.font.name = "Times New Roman"
            style.font.color.rgb = RGBColor(0, 0, 0)
            style._element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), SONG)
            if hasattr(style, "paragraph_format"):
                style.paragraph_format.alignment = JUSTIFY
        for name, size in (("Normal", 12), ("Title", 15), ("Heading 1", 14), ("Heading 2", 12), ("Caption", 10.5), ("Footer", 9)):
            self.doc.styles[name].font.size = Pt(size)
        self.doc.styles["Normal"].paragraph_format.line_spacing = 1.5

    def para(self, text, indent=True, align=None, size=None, bold=False, name=SONG,
             before=0, after=5, spacing=None, keep=False):
        p = self.doc.add_paragraph()
        pf = p.paragraph_format
        pf.first_line_indent = Pt(24 if indent else 0)
        pf.space_before, pf.space_after = Pt(before), Pt(after)
        pf.line_spacing = spacing or 1.5
        pf.keep_with_next = keep
        p.alignment = JUSTIFY if align is None else align
        font(p.add_run(str(text)), size or 12, bold)
        return p

    def heading(self, text):
        p = self.para(text, indent=False, size=14, bold=True, before=9, after=5, keep=True)
        p.style = self.doc.styles["Heading 1"]
        return p

    def caption(self, text, before=2, keep=False):
        return self.para(text, indent=False, size=10.5, spacing=1.15, before=before, after=4, keep=keep)

    def cell_text(self, cell, text, bold=False, size=None, align=None):
        p = cell.paragraphs[0]
        p.alignment = JUSTIFY
        pf = p.paragraph_format
        pf.first_line_indent = Pt(0)
        pf.space_before = pf.space_after = Pt(2)
        pf.line_spacing = 1.15
        font(p.add_run(str(text)), size or 10.5, bold)

    def table(self, rows, widths, header=True, size=None, aligns=None):
        # Fit every table to the same text block; never shrink fonts to force pages.
        fitted, formatted = prepare_table(rows, widths, size or 10.5)
        table = super().table(formatted, fitted, header=header, size=size or 10.5)
        for row in table.rows:
            for cell in row.cells:
                cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
                for paragraph in cell.paragraphs:
                    paragraph.alignment = CENTER
        return table


def plan_title(ctx):
    return f"{title(ctx)}（{ctx['activePlan']['name']}）"


def _subheading(doc, text):
    p = doc.para(text, indent=False, bold=True, before=5, after=3, keep=True)
    p.style = doc.doc.styles['Heading 2']
    return p


def _table(doc, caption, rows, widths):
    doc.caption(caption, keep=True).alignment = CENTER
    table = doc.table(rows, widths)
    if len(rows) <= 5:
        for row in table.rows[:-1]:
            for cell in row.cells:
                for paragraph in cell.paragraphs:
                    paragraph.paragraph_format.keep_with_next = True
    return table


def _cover_date(created_at):
    try:
        value = datetime.fromisoformat(str(created_at).replace('Z', '+00:00'))
        return f'{value.year}年{value.month}月{value.day}日'
    except (TypeError, ValueError):
        return _date(created_at)


def _cover_ornament(doc, before=0, after=0):
    """封面装饰线：两侧短横线夹一个菱形。"""
    return doc.para('————————  ◆  ————————', indent=False, size=10.5, align=CENTER,
                    before=before, after=after, spacing=1.2)


def cover_page_border(section):
    """给封面所在节加双线灰框；正文新节需要调用 clear_page_border 清除。"""
    sectPr = section._sectPr
    for old in sectPr.findall(qn('w:pgBorders')):
        sectPr.remove(old)
    borders = OxmlElement('w:pgBorders')
    borders.set(qn('w:offsetFrom'), 'page')
    for edge in ('top', 'left', 'bottom', 'right'):
        node = OxmlElement(f'w:{edge}')
        node.set(qn('w:val'), 'double')
        node.set(qn('w:sz'), '6')
        node.set(qn('w:space'), '24')
        node.set(qn('w:color'), '808080')
        borders.append(node)
    sectPr.insert_element_before(
        borders, 'w:lnNumType', 'w:pgNumType', 'w:cols', 'w:formProt', 'w:vAlign',
        'w:docGrid', 'w:printerSettings', 'w:sectPrChange')


def clear_page_border(section):
    for old in section._sectPr.findall(qn('w:pgBorders')):
        section._sectPr.remove(old)


def compose_cover(doc, ctx, modules, version, date_text):
    """沿用原居中版式，增加封面双线边框与标题装饰线。"""
    def line(text, size=12, before=0, after=0, bold=False, align=CENTER):
        return doc.para(text, indent=False, size=size, bold=bold, align=align,
                        before=before, after=after, spacing=1.3)

    line(version, 12, after=8, align=WD_ALIGN_PARAGRAPH.RIGHT)
    logo = doc.doc.add_paragraph()
    logo.alignment = CENTER
    logo.paragraph_format.first_line_indent = Pt(0)
    logo.paragraph_format.space_before = Pt(4)
    logo.paragraph_format.space_after = Pt(18)
    logo.add_run().add_picture(str(COVER_LOGO), width=Cm(4.2))
    _cover_ornament(doc, before=0, after=24)
    line(title(ctx), 15, before=0, after=10, bold=True)
    line('部署设计与效果评估', 14, after=52)
    line('部署方案报告', 28, before=0, after=10, bold=True)
    _cover_ornament(doc, before=0, after=36)
    line('反无装备优化部署与仿真推演', 14, before=0, after=16)
    line('收录方案：' + '、'.join(module['activePlan']['name'] for module in modules)
         + f'（共{len(modules)}套）', 12)
    line(ORGANIZATION, 12, before=160, after=14)
    line(date_text, 12)
    cover_page_border(doc.doc.sections[0])


def _cover(doc, ctx, modules):
    compose_cover(doc, ctx, modules, '精简版', _cover_date(ctx['meta'].get('createdAt')))
    section = doc.doc.add_section(WD_SECTION_START.NEW_PAGE)
    clear_page_border(section)
    section.footer.is_linked_to_previous = False
    foot = section.footer.paragraphs[0]
    foot.alignment = CENTER
    foot.paragraph_format.first_line_indent = Pt(0)
    font(foot.add_run("第"), 9)
    field = OxmlElement('w:fldSimple')
    field.set(qn('w:instr'), 'PAGE')
    run = OxmlElement('w:r')
    field.append(run)
    font(Run(run, foot), 9)
    text = OxmlElement('w:t')
    text.text = '1'
    run.append(text)
    foot._p.append(field)
    font(foot.add_run("页"), 9)
    number = OxmlElement("w:pgNumType")
    number.set(qn("w:start"), "1")
    section._sectPr.append(number)


def _threat_text(ctx):
    records = ctx.get("threats") or {}
    parts = []
    for key, label in (("single", "单机单点"), ("multi", "多方向同步"), ("swarm", "蜂群饱和")):
        record = records.get(key)
        if not record:
            parts.append(f"{label}场景未评估")
            continue
        parts.append(f"{label}目标检出率{_percent(record.get('targetDetectionRate')) if record.get('targetDetectionRate') is not None else '未记录'}")
    return "。".join(parts) + "。目标检出率按至少被有效检出一次的目标数与目标总数之比计算。"


def overview(ctx):
    devices, settings, metric = ctx["brief"]["devices"], ctx["settings"], ctx["activePlan"]["metric"]
    fixed = sum(not item["mobile"] for item in devices)
    heights = "、".join(_number(value, 0) for value in settings.get("heights") or []) or "未记录"
    verdict = (ctx.get("emc") or {}).get("verdict")
    plan = ctx['activePlan']
    score = next((row.get('score') for row in ctx.get('planComparison',[]) if row.get('id')==plan['id']),None)
    cost_text = f"相对建设成本为{_value(plan['cost'])}" if plan.get('cost') is not None else "相对建设成本尚未记录"
    score_text = f"综合评价得分为{_value(score)}" if score is not None else "综合评价得分尚未记录"
    emc = {"pass": "当前设备组合未发现需处置的电磁兼容冲突", "degraded": "当前设备组合存在需复核的干扰提示或性能降额", "fail": "当前设备组合仍存在未消除的电磁干扰冲突"}.get(verdict, "当前设备组合尚未完成电磁兼容评估")
    first = (f"本报告针对{scene_name(ctx['sceneName'])}的{ctx['activePlan']['name']}部署方案，共配置{len(devices)}台设备，其中固定部署{fixed}台、车载部署{len(devices)-fixed}台。"
             f"核心区半径为{_number(ctx['brief']['coreRadiusM'], 0)}米，网格间距为{_number(settings.get('spacing'), 0)}米，采样高度层为{heights}米，"
             f"有效采样点共{_value(ctx['sampling'].get('count'))}个。当前工况全域覆盖率为{_percent(metric.get('coverageRate'))}，"
             f"核心区覆盖率为{_percent(metric.get('coreCoverageRate'))}，未覆盖采样点为{_value(ctx['blindspots'].get('count'))}个。{cost_text}，{score_text}。{emc}。")
    second = ("部署设计综合考虑设备类型、空间点位、安装高程和姿态参数。覆盖推演针对建筑间隙、转角、贴楼航段及遮挡区域开展逐点校核。"
              "方案选择综合比较各方案的覆盖率、未覆盖区域、建设成本和现场安装条件。不同威胁下的检出效果按本方案的逐目标记录评估。"
              + _threat_text(ctx))
    return first, second


def _repair_result(ctx):
    repair = ctx.get("mobileRepair") or {}
    if not repair:
        return "未启用"
    if repair.get("status") == "covered" and repair.get("afterBlindCount") != 0:
        return "补盲状态与数量记录不一致"
    return state(repair.get("status"))


def equipment(ctx, doc, index):
    devices = ctx["brief"]["devices"]
    radius = ctx["brief"]["coreRadiusM"]
    daily = _valid_daily(ctx)
    doc.heading(SECTIONS[1])
    doc.para("本节按防护分区、设备类型、主要功能和部署方式，分别统计本方案的装备配置。"
             f"每台装备单独计数，同型号装备也分别计数。区域构成、型号配置及移动补盲结果见表1，表2，表3。"
             f"逐设备空间坐标与安装高程见附录{index + 1}。" + ("有效日常调度另列逐车排班。" if daily else "本方案未提供有效日常调度记录，相关结果不纳入排班统计。"))
    inside = [d for d in devices if d["distance"] <= radius]
    outside = [d for d in devices if d["distance"] > radius]
    def row(label, items):
        fixed = sum(not d["mobile"] for d in items)
        return [label, str(fixed), str(len(items)-fixed), str(len(items))]
    doc.para(f"以核心目标中心为基准，将水平距离不超过{_number(radius, 0)}米的设备归入核心区内，其余归入核心区外。"
             f"本方案核心区内{len(inside)}台、核心区外{len(outside)}台。禁部署建筑共{len(ctx['brief'].get('forbiddenIds') or [])}栋。"
             "禁部署约束只限制安装点位，相关建筑仍按实际几何参与遮挡计算。")
    mount_names={'roof':'屋顶','facade':'外立面','ground':'地面'}
    mounts={}
    for device in devices:
        label=mount_names.get(device.get('mountKind'),'未标注安装表面')
        mounts[label]=mounts.get(label,0)+1
    doc.para('安装表面构成为'+ '、'.join(f'{label}{count}台' for label,count in mounts.items())+'。各设备安装高程以附录中的实际记录为准。')
    _table(doc, "表1 分区域部署数量", [["区域", "固定部署", "车载部署", "合计"], row("核心区内", inside), row("核心区外", outside), row("合计", devices)], [6.2, 3.4, 3.4, 3.4])
    grouped = {}
    aliases = model_aliases(devices)
    for device in devices:
        grouped.setdefault((device["type"], device.get("presetId") or device["name"]), []).append(device)
    rows = [["类型", "型号与功能名称", "数量", "部署方式", "主要任务"]]
    for (kind, _model), items in grouped.items():
        fixed = sum(not d["mobile"] for d in items)
        mode = "、".join(text for text in (f"固定{fixed}台" if fixed else "", f"车载{len(items)-fixed}台" if len(items)>fixed else "") if text)
        rows.append([TYPE_NAMES.get(kind, "其他感知"), aliases[model_key(items[0])], str(len(items)), mode, TYPE_TASKS.get(kind, "补充目标感知")])
    _table(doc, "表2 装备类型、型号、数量与主要任务", rows, [2.8, 4, 1.3, 3, 6.1])
    repair = ctx.get("mobileRepair") or {}
    doc.para("常规移动补盲根据本次部署方案和对应工况的计算结果记录，补盲效果与日常车辆调度分别统计。"
             + (f"补盲评估工况为{condition(repair.get('conditionId'))}，新增设备已纳入本方案装备清单。" if repair else "本方案未启用常规移动补盲，未运行项目不以零值替代。"))
    rows = [["补盲评估工况", "补盲前盲点数", "新增车载设备数", "补盲后盲点数", "结果"]]
    rows.append([condition(repair.get("conditionId")), _value(repair.get("beforeBlindCount")), _value(repair.get("addedDeviceCount")), _value(repair.get("afterBlindCount")), _repair_result(ctx)] if repair else ["未启用", "未评估", "未评估", "未评估", "未运行"])
    _table(doc, "表3 可移动警车补盲详情", rows, [3.5, 2.7, 3, 2.7, 5.3])
    if daily:
        speed=((daily.get('parameters') or {}).get('speedMps'))
        locations = {}
        def location(value):
            if value is None:
                return "未登记点位"
            locations.setdefault(str(value), f"调度点位{len(locations)+1}")
            return locations[str(value)]
        doc.para(f"当前日常调度使用{len(daily['vehicles'])}辆补盲警车，排班状态为{state(daily.get('status'))}。"
                 "停留与转移事件按实际时间顺序列示。转移时间依据几何距离和设定车速估算，尚不构成现实道路通行证明。"
                 + (f'本次估算车速为{_number(speed,3)}米/秒。' if speed is not None else '本次估算车速未记录。'))
        rows = [["车辆", "开始时间", "结束时间", "任务", "服务点位或去向", "服务盲点数"]]
        for vehicle_index, vehicle in enumerate(daily["vehicles"]):
            for event in vehicle["events"]:
                dwell = event.get("kind") == "dwell"
                target = location(event.get("siteId")) if dwell else location(event.get("fromSiteId")) + "至" + location(event.get("toSiteId"))
                rows.append([f"第{vehicle_index+1}辆补盲警车", _clock(daily, event.get("startSecond")), _clock(daily, event.get("endSecond")), "定点停留" if dwell else "点位转移", target, str(len(event.get("blindSampleIds") or []) if dwell else 0)])
        _table(doc, "表4 日常部署逐车排班", rows, [3, 2, 2, 2, 5.7, 2.5])


def device_text(device, index, devices, aliases=None):
    name = (aliases or model_aliases(devices))[model_key(device)]
    return f"{device_label(device, index)}（{name}）"


def figure_caption(ctx, device, number):
    inventory = ctx["brief"]["devices"]
    index = next(i for i, item in enumerate(inventory) if item["id"] == device["id"])
    return f"图{number} {device_text(device, index, inventory)}的{device['heightM']:g}米高度层覆盖示意图"


def figures(ctx, doc):
    doc.heading(SECTIONS[2])
    inventory = ctx["brief"]["devices"]
    aliases = model_aliases(inventory)
    for number, device in enumerate(ctx["brief"]["pair"]["devices"], 1):
        index = next(i for i, item in enumerate(inventory) if item["id"] == device["id"])
        relation = "核心区内" if device["distance"] <= ctx["brief"]["coreRadiusM"] else "核心区外"
        doc.para(f"图{number}展示{device_text(device, index, inventory, aliases)}的覆盖范围。该设备位于{relation}，距核心目标{_number(device['distance'])}米，"
                 f"安装高程为{_number(device['up'])}米，承担{TYPE_TASKS.get(device['type'], '目标感知')}任务。"
                 f"各高度层合计有效覆盖{device['coveredCount']}/{device['sampleCount']}个采样点。图{number}的显示半径为{device['radiusM']/1000:g}公里。")
    doc.para(f"两台设备类型不同，核心水平夹角为{_number(ctx['brief']['pair']['angleDeg'])}度。"
             "两幅图分别使用对应设备的实际径向检出结果，颜色深浅表示距离分层，建筑遮挡与未覆盖区域保留空白。图中覆盖面积不替代离散采样覆盖率。", keep=True)
    anchor = doc.doc.add_paragraph()
    anchor.paragraph_format.keep_with_next = True
    anchor.paragraph_format.space_before = anchor.paragraph_format.space_after = Pt(0)
    anchor.paragraph_format.line_spacing = Pt(1)
    font(anchor.add_run(), 1)
    table = doc.doc.add_table(rows=1, cols=2)
    table.autofit = False
    borders = OxmlElement('w:tblBorders')
    for side in ('top', 'left', 'bottom', 'right', 'insideH', 'insideV'):
        border = OxmlElement('w:' + side)
        border.set(qn('w:val'), 'nil')
        borders.append(border)
    table._tbl.tblPr.append(borders)
    table.rows[0]._tr.get_or_add_trPr().append(OxmlElement('w:cantSplit'))
    for number, (device, cell) in enumerate(zip(ctx["brief"]["pair"]["devices"], table.rows[0].cells), 1):
        table.columns[number-1].width = cell.width = Cm(8.6)
        p = cell.paragraphs[0]
        p.alignment = CENTER
        p.paragraph_format.first_line_indent = Pt(0)
        p.paragraph_format.space_before = p.paragraph_format.space_after = Pt(0)
        p.paragraph_format.line_spacing = 1
        p.paragraph_format.keep_with_next = True
        p.add_run().add_picture(BytesIO(ctx["figures"][device["figureKey"]]), width=Cm(FIGURE_WIDTH_CM))
        caption = cell.add_paragraph()
        caption.alignment = JUSTIFY
        caption.paragraph_format.first_line_indent = Pt(0)
        caption.paragraph_format.space_before = Pt(0)
        caption.paragraph_format.space_after = Pt(4)
        caption.paragraph_format.line_spacing = 1.15
        font(caption.add_run(figure_caption(ctx, device, number)), 10.5)
    # Keep the following page's existing paragraph-spacing behavior after a table.
    tail = doc.para('', indent=False, size=1, after=4)
    tail.paragraph_format.line_spacing = Pt(1)


def feasibility(ctx, doc):
    doc.heading(SECTIONS[3])
    _subheading(doc, "（一）工况说明")
    doc.para("四种工况采用控制变量方法评估，核心目标、装备点位、安装高程、覆盖角度和采样网格保持一致。"
             "理想基线情况采用默认环境与目标发射参数。无人机无线电静默工况关闭目标无线电发射。环境电磁干扰工况提高电磁干扰水平。"
             "气象与噪声干扰工况调整雨雾、能见度及声学背景噪声。各工况指标均依据相同方案独立计算，用于比较单类因素变化对覆盖效果的影响。")
    lookup = {m.get("condition"): m for m in ctx.get("coverage", [])}
    rows = [["评估工况", "全域覆盖率", "核心区覆盖率", "采样盲区占比"]]
    for key, label in CONDITION_DEFINITIONS:
        m = lookup.get(key) or {}
        blind = m.get("blindRate")
        if blind is None and m.get("total") and isinstance(m.get("covered"), int):
            blind = (m["total"]-m["covered"])/m["total"]
        rows.append([label, _percent(m.get("coverageRate")), _percent(m.get("coreCoverageRate")), _percent(blind)])
    _table(doc, f"表{5 if _valid_daily(ctx) else 4} 四种工况覆盖与盲区比较", rows, [5, 4, 4, 4.2])
    _subheading(doc, "（二）盲区分析")
    count = ctx["blindspots"].get("count")
    text = "当前工况无未覆盖采样点。" if count == 0 else f"当前工况仍有{count}个未覆盖采样点。" if count is not None else "当前工况未提供有效盲点统计。"
    categories = ((ctx["brief"].get("blindspotDetail") or {}).get("stats") or {}).get("byCategory")
    if isinstance(categories, dict):
        names = {"gap": "建筑间隙", "corner": "建筑或围墙转角", "lowFacade": "低空贴楼区域", "shadow": "建筑背面阴影", "other": "其他几何原因"}
        text += "分类结果为" + "、".join(f"{names.get(k, '其他几何原因')}{_value(v)}个" for k,v in categories.items()) + "。"
    doc.para(text + "上述结论适用于当前离散采样与环境条件，不等同于未采样空间连续无盲区。")
    _subheading(doc, "（三）电磁兼容分析")
    emc_text = _emc_text(ctx).replace("EMC", "电磁兼容")
    doc.para(emc_text.partition('同频、邻频、接收机耦合和共址结果')[0].replace('；', '。'))


def appendix(ctx, doc, index):
    doc.heading(f"附录{index+1}: 装备部署位置清单").paragraph_format.page_break_before = True
    rows = [["设备编号", "型号与功能名称", "距核心\n（米）", "东向坐标\n（米）", "北向坐标\n（米）", "高程\n（米）"]]
    aliases = model_aliases(ctx['brief']['devices'])
    for number, device in enumerate(ctx["brief"]["devices"]):
        rows.append([device_label(device, number), aliases[model_key(device)] + ("（车载）" if device["mobile"] else ""),
                     _number(device["distance"]), _number(device["east"]), _number(device["north"]), _number(device["up"])])
    doc.table(rows, [3.6, 4.6, 2.2, 2.3, 2.3, 2.2])


def render_brief(ctx):
    modules = ctx.get("briefModules") or [ctx]
    if not 1 <= len(modules) <= 3:
        raise ConvertError("精简版必须包含1至3个方案")
    doc = StandardDoc()
    doc.doc.core_properties.title = title(ctx)
    doc.doc.core_properties.author = ORGANIZATION
    _cover(doc, ctx, modules)
    for index, module in enumerate(modules):
        p = doc.para(plan_title(module), indent=False, size=15, bold=True, before=3, after=8, keep=True)
        p.style = doc.doc.styles["Title"]
        p.paragraph_format.page_break_before = bool(index)
        doc.heading(SECTIONS[0])
        for text in overview(module):
            doc.para(text)
        equipment(module, doc, index)
        figures(module, doc)
        feasibility(module, doc)
        appendix(module, doc, index)
    return doc.doc


def verify_brief_pdf(pdf, ctx):
    """按内容边界验收自然分页，不再靠缩小字号凑固定页数。"""
    import pymupdf
    compact = lambda value: re.sub(r"\s+", "", str(value))
    modules = ctx.get("briefModules") or [ctx]
    with pymupdf.open(pdf) as document:
        texts = [compact(page.get_text(sort=True)) for page in document]
        if len(texts) < 1 + len(modules):
            raise ConvertError("精简版缺少独立封面或方案内容页")
        if "精简版" not in texts[0] or compact(ORGANIZATION) not in texts[0] or "报告编号" in texts[0]:
            raise ConvertError("精简版封面内容不符合固定规范")
        if any("精简版" in text for text in texts[1:]):
            raise ConvertError("版本信息不得重复出现在精简版正文标题中")
        for index, page in enumerate(document):
            if not texts[index]:
                raise ConvertError("精简版存在空白页")
            if index and not compact(page.get_text(clip=(0,0,page.rect.width,page.rect.height-55))) and not page.get_image_info():
                raise ConvertError("精简版存在只有页码的空白页")
            if index and f"第{index}页" not in compact(page.get_text(clip=(0, page.rect.height-55, page.rect.width, page.rect.height))):
                raise ConvertError("精简版正文页码不连续")
            if index:
                footer = page.get_text('dict', clip=(0, page.rect.height-55, page.rect.width, page.rect.height))
                label = f"第{index}页"
                # 正文末行可以落在底边距内并进入 55pt 检查区；只核对页码所在行，
                # 避免把 12 磅正文误判成页码字号错误。
                footer_lines = [line for block in footer['blocks'] if block['type'] == 0
                                for line in block['lines']
                                if label in compact(''.join(span['text'] for span in line['spans']))]
                if not footer_lines:
                    raise ConvertError("精简版正文页码不连续")
                if any(abs(span['size']-9)>0.05 for line in footer_lines
                       for span in line['spans'] if span['text'].strip()):
                    raise ConvertError('精简版页码文字和数字必须统一为9磅')
        joined = "".join(texts)
        for word in ("方案模块", "赛题", "圈内", "圈外", "中国人民公安大学科研团队", "设备ID", "task3-", "fleet-vehicle-", "EMC",
                     '平均有效', '时段占比', '多维择优', '分层归纳', '快照', '；', ';', '同频、邻频、接收机耦合和共址结果'):
            if word in joined:
                raise ConvertError("精简版仍包含需移除的内容：" + word)
        starts = []
        for module in modules:
            name = compact(plan_title(module))
            found = [i for i, text in enumerate(texts) if name in text]
            if len(found) != 1:
                raise ConvertError("精简版方案标题缺失、重复或跨方案混入")
            starts.append(found[0])
        if starts != sorted(starts):
            raise ConvertError("精简版方案顺序错误")
        for index, module in enumerate(modules):
            end = starts[index+1] if index+1 < len(starts) else len(texts)
            part = "".join(texts[starts[index]:end])
            required = [*SECTIONS, f"附录{index+1}: 装备部署位置清单", "表1 分区域部署数量", "表2 装备类型、型号、数量与主要任务", "表3 可移动警车补盲详情", *[label for _,label in CONDITION_DEFINITIONS]]
            if any(compact(item) not in part for item in required):
                raise ConvertError("精简版方案章节或数据表不完整")
            images = [(page_index, info) for page_index in range(starts[index],end) for info in document[page_index].get_image_info()]
            if len(images) != 2 or images[0][0] != images[1][0]:
                raise ConvertError("精简版两幅覆盖图须并排放置在同一图件页")
            images.sort(key=lambda item: item[1]['bbox'][0])
            left, right = (item[1]['bbox'] for item in images)
            if abs(left[1]-right[1]) > 2 or left[2] > right[0]+1:
                raise ConvertError("精简版两幅覆盖图未水平并排对齐")
            for number, (page_index, info) in enumerate(images, 1):
                if info['bbox'][2]-info['bbox'][0] < 230 or info['bbox'][3]-info['bbox'][1] < 230:
                    raise ConvertError("精简版覆盖图尺寸小于并排版式规定")
                x0, y0, x1, y1 = info['bbox']
                caption_text = document[page_index].get_text(clip=(x0-2, y1-1, x1+2, min(document[page_index].rect.height-55, y1+100)))
                if compact(figure_caption(module, module['brief']['pair']['devices'][number-1], number)) not in compact(caption_text):
                    raise ConvertError("精简版每幅覆盖图必须具有独立图题")
        for page_index, page in enumerate(document):
            for drawing in page.get_drawings():
                for color in (drawing.get('color'), drawing.get('fill')):
                    # Word 的 PDF 色彩管理会把灰色底纹轻微偏移（实测约 1.5e-4），
                    # 用 1/255 容差排除这种舍入，仍能拦截真正有色的线条或底纹。
                    if color is not None and len(color) >= 3 and max(color)-min(color)>1/255:
                        raise ConvertError("精简版线条或表格中仍有彩色内容")
            for block in page.get_text('dict')['blocks']:
                if block['type'] == 0:
                    for line in block['lines']:
                        for span in line['spans']:
                            if span['color'] != 0:
                                raise ConvertError("精简版正文中仍有彩色文字")
            for image in page.get_images(full=True):
                pixmap = pymupdf.Pixmap(document, image[0])
                if pixmap.n >= 3:
                    data = memoryview(pixmap.samples)
                    if not any(data[i] != data[i+1] or data[i] != data[i+2] for i in range(0,len(data),pixmap.n)):
                        raise ConvertError("精简版覆盖图未恢复彩色")
        return len(texts)
