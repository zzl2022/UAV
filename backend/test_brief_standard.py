"""固定版式、中文展示和检出率语义的精简版回归。"""
from copy import deepcopy
from io import BytesIO
import re

from docx.oxml.ns import qn
from docx.enum.table import WD_ALIGN_VERTICAL
from docx.enum.text import WD_ALIGN_PARAGRAPH
from PIL import Image
import pytest

from backend.test_formal_reports import fixture
from backend.plan_export.platform_payload import payload_from_platform
from backend.plan_export.brief_standard import render_brief, overview, verify_brief_pdf
from backend.plan_export.brief_language import MODELS, ORGANIZATION, scene_name
from backend.plan_export.brief_metrics import threat_metrics
from backend.plan_export.payload import PayloadError


def test_fixed_fonts_cover_alignment_and_independent_colored_figures():
    ctx = payload_from_platform(fixture(scene="复杂城市——无锡市市民中心"))
    ctx['briefScale'] = .65  # Old saved page-fitting hints must never shrink fonts.
    doc = render_brief(ctx)
    assert doc.core_properties.author == ORGANIZATION
    assert doc.core_properties.title == "无锡市市民中心区域反无装备优化部署方案"
    assert len(doc.sections) == 2
    assert sum(p.text == doc.core_properties.title for p in doc.paragraphs) == 1, '封面主标题不得在正文开头重复'
    assert not next(p for p in doc.paragraphs if p.text == '四、方案可行性分析').paragraph_format.page_break_before
    assert not doc._element.xpath('.//w:br[@w:type="page"]'), '表格后的单独分页段落可能制造空白页'
    assert doc.styles['Normal'].font.size.pt == 12
    assert doc.styles['Title'].font.size.pt == 15
    assert len(doc.inline_shapes)==3
    assert sum(abs(shape.width.cm - 8.3) < .01 for shape in doc.inline_shapes)==2
    assert doc.styles['Footer'].font.size.pt==9
    paragraphs = list(doc.paragraphs) + [p for table in doc.tables for row in table.rows for cell in row.cells for p in cell.paragraphs]
    picture_paragraphs = [p for table in doc.tables for row in table.rows for cell in row.cells for p in cell.paragraphs if p._p.findall('.//' + qn('w:drawing'))]
    assert len(picture_paragraphs) == 2
    captions = [p for p in paragraphs if re.match(r'^图[12] ',p.text)]
    assert len(captions) == 2
    layout = next(table for table in doc.tables if table._tbl.findall('.//' + qn('w:drawing')))
    assert not layout._tbl.getprevious().xpath('./w:pPr/w:pageBreakBefore'), '图片前不得强制分页'
    assert layout._tbl.getprevious().getprevious().xpath('./w:pPr/w:keepNext'), '图前说明与图片须保持连接'
    assert len(layout.rows) == 1 and len(layout.columns) == 2
    assert all(cell._tc.findall('.//' + qn('w:drawing')) for cell in layout.rows[0].cells)
    for table in doc.tables:
        if table.rows[0]._tr.xpath('./w:trPr/w:tblHeader'):
            assert all(cell.vertical_alignment == WD_ALIGN_VERTICAL.CENTER for cell in table.rows[0].cells)
            assert all(p.alignment == WD_ALIGN_PARAGRAPH.CENTER for cell in table.rows[0].cells for p in cell.paragraphs)
            assert all(cell.vertical_alignment == WD_ALIGN_VERTICAL.CENTER for row in table.rows for cell in row.cells)
            assert all(p.alignment == WD_ALIGN_PARAGRAPH.CENTER for row in table.rows for cell in row.cells for p in cell.paragraphs)
    for p in paragraphs:
        if p.style.name == 'Normal' and p.text and p.paragraph_format.first_line_indent and p.paragraph_format.first_line_indent.pt == 24:
            assert all(run.font.size.pt == 12 for run in p.runs if run.text)
        for run in p.runs:
            if not run.text:
                continue
            fonts = run._r.rPr.rFonts
            assert fonts.get(qn('w:eastAsia')) == '宋体'
            assert fonts.get(qn('w:ascii')) == fonts.get(qn('w:hAnsi')) == 'Times New Roman'
            assert str(run.font.color.rgb) == '000000'
    for image in ctx['figures'].values():
        pixels=Image.open(BytesIO(image)).convert('RGB')
        assert any(r!=g or g!=b for r,g,b in pixels.get_flattened_data())


def test_human_names_no_technical_identifiers_and_no_appendix_introduction():
    req=fixture(scene='复杂城市——无锡市市民中心')
    req['report']['plans'][0]['derivation']={'conditionId':'nominal','beforeBlindCount':3,'afterBlindCount':1,'addedDeviceCount':2,'status':'partial'}
    req['review']['daily']={'schema':'fleet-schedule/1','status':'partial','identity':{'runId':req['run']['runId'],'planId':'balanced','conditionId':'nominal'},'availableVehicleCount':1,'usedVehicleCount':1,'parameters':{'startMinute':480},'vehicles':[{'id':'fleet-vehicle-x','events':[{'kind':'dwell','siteId':'private-site-uuid','startSecond':0,'endSecond':120,'blindSampleIds':['id-1']}]}]}
    doc=render_brief(payload_from_platform(req))
    text='\n'.join(p.text for p in doc.paragraphs)+'\n'+'\n'.join(c.text for t in doc.tables for row in t.rows for c in row.cells)
    for token in ('复杂城市','赛题','方案模块','圈内','圈外','设备ID','dev-a','nominal','fleet-vehicle','private-site','EMC','中国人民公安大学科研团队',
                  '多维择优','分层归纳','快照','平均有效','时段占比','；',';','同频、邻频、接收机耦合和共址结果'):
        assert token not in text
    assert '本报告针对无锡市市民中心' in text
    assert '相对建设成本为41' in text and '综合评价得分为0.82' in text
    assert '安装表面构成为' in text and '核心水平夹角为' in text
    assert '无锡市市民中心区域反无装备优化部署方案（均衡型）' in text
    assert '第1辆补盲警车' in text and '调度点位1' in text
    for table in doc.tables:
        # 设备编号统一使用详细版的 S01–S99；资料中的正式型号除外，其余英文技术标识不得进入表格。
        cells='\n'.join(cell.text for row in table.rows for cell in row.cells)
        for name in MODELS.values():
            cells = cells.replace(name, '')
        assert not re.search(r'[A-Za-z]', re.sub(r'\bS\d{2}\b','',cells))
    heading=next(p for p in doc.paragraphs if p.text.startswith('附录1:'))
    assert heading._p.getnext().tag == qn('w:tbl')


@pytest.mark.parametrize('fraction',[.78,.86])
def test_time_fraction_is_not_misreported_as_target_detection_rate(fraction):
    records={'single':{'summary':{'targetCount':1,'meanDetectedFraction':fraction},'perTarget':[{'id':'target-1','firstDetectionTime':2,'detectedFraction':fraction}]}}
    result=threat_metrics(records)['single']
    assert result['targetDetectionRate']==1 and result['detectedTargetCount']==1
    assert result['meanDetectedFraction']==fraction
    ctx=payload_from_platform(fixture())
    ctx['threats']={'single':result}
    text=''.join(overview(ctx))
    assert '单机单点目标检出率100.0%' in text
    assert '时段' not in text and '平均有效' not in text


def test_real_missed_targets_and_legacy_missing_evidence_are_not_inflated():
    records={'multi':{'summary':{'targetCount':2,'meanDetectedFraction':.4},'perTarget':[{'id':'seen','firstDetectionTime':0,'detectedFraction':.8},{'id':'missed','firstDetectionTime':None,'detectedFraction':0}]}}
    assert threat_metrics(records)['multi']['targetDetectionRate']==.5
    assert threat_metrics({'single':{'summary':{'targetCount':1,'meanDetectedFraction':.78}}})['single']['targetDetectionRate'] is None
    forged=deepcopy(records)
    forged['multi']['summary']['targetDetectionRate']=1
    with pytest.raises(PayloadError,match='目标检出率'):
        threat_metrics(forged)


@pytest.mark.parametrize('bad',[{'firstDetectionTime':None,'detectedFraction':.8},{'firstDetectionTime':-1,'detectedFraction':.8},{'firstDetectionTime':0,'detectedFraction':1.2}])
def test_invalid_target_records_are_rejected(bad):
    with pytest.raises(PayloadError):
        threat_metrics({'single':{'summary':{'targetCount':1,'meanDetectedFraction':.8},'perTarget':[dict(id='t',**bad)]}})


@pytest.mark.parametrize('value,expected',[('复杂城市——无锡市市民中心','无锡市市民中心'),('深圳 · 国际交流中心','深圳国际交流中心'),('郑州市河南博物院','郑州市河南博物院'),('杭州萧山机场航站楼','杭州萧山机场航站楼'),('机场区域——杭州萧山机场','杭州萧山机场'),('深圳国际交流中心(APEC举办地)','深圳国际交流中心')])
def test_scene_names_are_normalized_without_changing_the_place(value,expected):
    assert scene_name(value)==expected


def test_different_custom_models_keep_distinct_chinese_aliases():
    from backend.plan_export.brief_language import model_aliases
    aliases=model_aliases([{'type':'radar','presetId':'custom-a','name':'Model-A'},
                           {'type':'radar','presetId':'custom-b','name':'Model-B'}])
    assert len(set(aliases.values()))==2
    assert not any(re.search('[A-Za-z]',name) for name in aliases.values())


@pytest.mark.parametrize('scene,spacing,budget,heights',[
    ('复杂城市——无锡市市民中心',400,200,[30,60]),
    ('郑州市河南博物院',300,0,[25]),
    ('深圳 · 国际交流中心',850,600,[40,90,160]),
    ('机场区域——杭州萧山机场',500,450,[100]),
])
def test_cover_and_reader_language_adapt_to_scene_parameters_and_date(scene,spacing,budget,heights):
    req=fixture(scene=scene)
    req['report']['settings'].update(spacing=spacing,budget=budget,heights=heights)
    ctx=payload_from_platform(req)
    ctx['meta']['createdAt']='2027-03-04T10:00:00Z'
    doc=render_brief(ctx)
    text=''.join(p.text for p in doc.paragraphs)
    assert '2027年3月4日' in text and '2026年11月' not in text
    assert scene_name(scene)+'区域反无装备优化部署方案' in text
    assert '部署方案报告' in text and '收录方案：均衡型（共1套）' in text
    assert '智网杯' not in text and '挑战赛' not in text and 'CY-2' not in text
    assert '平均有效' not in text and '快照' not in text and '；' not in text
    assert str(spacing)+'米' in text
    assert not doc._element.xpath('.//w:background'), '封面使用白底'
    assert all(p.alignment==WD_ALIGN_PARAGRAPH.CENTER for p in doc.paragraphs if re.match(r'^表\d+ ',p.text))


def test_brief_pdf_allows_body_last_line_at_footer_margin(tmp_path):
    """正文末行可落在底边距内；页码字号校验只应检查页码所在行。"""
    from backend.plan_export.convert import _soffice_binary, convert_docx_to_pdf

    if not _soffice_binary():
        pytest.skip('本机未安装 LibreOffice，实际 PDF 验收不可用')
    ctx = payload_from_platform(fixture(scene='复杂城市——无锡市市民中心'))
    docx = tmp_path / 'brief.docx'
    pdf = tmp_path / 'brief.pdf'
    render_brief(ctx).save(docx)
    convert_docx_to_pdf(docx, pdf_path=pdf, prefer='soffice', strict=True)
    verify_brief_pdf(pdf, ctx)
