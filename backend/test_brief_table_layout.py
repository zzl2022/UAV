"""长设备名、变化参数及受限页面宽度的排版回归。"""
import pytest

from backend.plan_export.brief_table_layout import prepare_table, text_width, capacity
from backend.plan_export.brief_standard import StandardDoc
from docx.enum.table import WD_ALIGN_VERTICAL
from docx.enum.text import WD_ALIGN_PARAGRAPH


@pytest.mark.parametrize('number,coordinate', [(5, '-1309.7'), (128, '-123456.7'), (1000, '-12345678.9')])
def test_equipment_names_receive_room_without_breaking_numeric_parameters(number, coordinate):
    rows = [
        ['设备名称', '型号与功能名称', '距核心\n（米）', '东向坐标\n（米）', '北向坐标\n（米）', '高程\n（米）'],
        [f'第{number}号无线电侦测设备', '时差定位无线电侦测设备', '1379.3', coordinate, '607.4', '62.0'],
        ['第1号雷达设备', '三坐标雷达（甲型）', '713.7', '174.4', '-809.7', '100.0'],
    ]
    widths, formatted = prepare_table(rows, [3.6, 4.6, 2.2, 2.3, 2.3, 2.2])
    assert sum(widths) == pytest.approx(17.2)
    for old_row, new_row in zip(rows, formatted):
        assert [s.replace('\n', '') for s in old_row] == [s.replace('\n', '') for s in new_row]
    # A constrained page may require two balanced lines; never strand 1-2 characters.
    for row in formatted[1:]:
        for column in (0, 1):
            assert all(text_width(line) <= capacity(widths[column]) for line in row[column].split('\n'))
            assert len(row[column].split('\n')[-1]) >= 3
        for column in range(2, 6):
            assert text_width(row[column]) <= capacity(widths[column])
    if number == 5:
        assert widths[0] > 3.6 and '\n' not in formatted[1][0]


def test_safe_table_preserves_widths_and_explicit_header_lines():
    rows = [['区域', '数量\n（台）'], ['核心区内', '12'], ['核心区外', '3']]
    widths, formatted = prepare_table(rows, [8.6, 8.6])
    assert widths == [8.6, 8.6] and formatted == rows


def test_description_columns_get_surplus_without_changing_font_or_alignment():
    rows = [['名称', '数量', '职责说明'], ['无线电侦测设备', '5', '负责核心区域及周边遮挡区域的目标侦测与连续跟踪定位']]
    doc = StandardDoc()
    table = doc.table(rows, [3.0, 5.0, 9.2])
    assert table.columns[1].width.cm < 5
    assert table.columns[2].width.cm > 9.2
    assert ''.join(c.text.replace('\n', '') for row in table.rows for c in row.cells) == ''.join(s for row in rows for s in row)
    for row in table.rows:
        for cell in row.cells:
            assert cell.vertical_alignment == WD_ALIGN_VERTICAL.CENTER
            assert all(p.alignment == WD_ALIGN_PARAGRAPH.CENTER for p in cell.paragraphs)
            assert all(run.font.size.pt == 10.5 for p in cell.paragraphs for run in p.runs)


def test_native_pdf_keeps_long_ordinal_name_with_three_large_coordinates(tmp_path):
    """实际转换器会在中文和数字之间留白，不能只验证测量函数自身。"""
    from backend.plan_export.convert import _soffice_binary, convert_docx_to_pdf
    import pymupdf

    if not _soffice_binary():
        pytest.skip('本机未安装 LibreOffice，实际转换排版测试不可用')
    doc = StandardDoc()
    table = doc.table([
        ['设备名称', '型号与功能名称', '距核心\n（米）', '东向坐标\n（米）', '北向坐标\n（米）', '高程\n（米）'],
        ['第1000号无线电侦测设备', '时差定位无线电侦测设备', '12345678.9', '-12345678.9', '-12345678.9', '1600.5'],
    ], [3.6, 4.6, 2.2, 2.3, 2.3, 2.3])
    path = tmp_path / 'long-name.docx'
    doc.doc.save(path)
    pdf = tmp_path / 'long-name.pdf'
    convert_docx_to_pdf(path, pdf_path=pdf, prefer='soffice', strict=True)
    with pymupdf.open(pdf) as document:
        assert len(document) == 1
        left = doc.section.left_margin.pt
        clip = (left, 0, left + table.columns[0].width.pt, document[0].rect.height)
        spans = [span for block in document[0].get_text('dict', clip=clip)['blocks'] if block['type'] == 0
                 for line in block['lines'] for span in line['spans'] if span['text'].strip()]
        baselines = []
        for span in sorted(spans, key=lambda s: s['origin'][1]):
            if not baselines or span['origin'][1] - baselines[-1] > 2:
                baselines.append(span['origin'][1])
        assert len(baselines) == 2, '表头和长设备名各占一行，不得将最后的备字挤出'
        assert '第1000号无线电侦测设备' in ''.join(''.join(s['text'].split()) for s in spans)
