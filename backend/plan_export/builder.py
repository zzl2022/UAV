# -*- coding: utf-8 -*-
"""完整版和精简版共用的中文文档排版。"""
from pathlib import Path

from docx import Document
from docx.enum.table import WD_ALIGN_VERTICAL
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

SONG = "宋体"
HEI = "黑体"
BODY = 12
BODY_SPACING = 1.5

# 页面：A4，上 2.0 / 下 1.8 / 左右 1.9 cm
PAGE_W, PAGE_H = Cm(21), Cm(29.7)
MARGIN_TOP, MARGIN_BOTTOM = Cm(2.0), Cm(1.8)
MARGIN_LEFT, MARGIN_RIGHT = Cm(1.9), Cm(1.9)

CENTER = WD_ALIGN_PARAGRAPH.CENTER
LEFT = WD_ALIGN_PARAGRAPH.LEFT
MIDDLE = WD_ALIGN_VERTICAL.CENTER


def set_font(run, name=SONG, size=BODY, bold=False):
    run.font.name = name
    run.font.size = Pt(size)
    run.font.bold = bold
    run._element.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), name)


def set_cell_margins(table, l=0.10, r=0.10, t=0.04, b=0.04):
    tblPr = table._tbl.tblPr
    mar = OxmlElement("w:tblCellMar")
    for side, v in (("left", l), ("right", r), ("top", t), ("bottom", b)):
        el = OxmlElement(f"w:{side}")
        el.set(qn("w:w"), str(int(Cm(v).twips)))
        el.set(qn("w:type"), "dxa")
        mar.append(el)
    tblPr.append(mar)


def shade(cell, hexcolor):
    tcPr = cell._tc.get_or_add_tcPr()
    el = OxmlElement("w:shd")
    el.set(qn("w:val"), "clear")
    el.set(qn("w:color"), "auto")
    el.set(qn("w:fill"), hexcolor)
    tcPr.append(el)


def format_data_table(table, header=True):
    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        line = OxmlElement(f"w:{edge}")
        line.set(qn("w:val"), "single")
        line.set(qn("w:sz"), "4")
        line.set(qn("w:color"), "808080")
        borders.append(line)
    table._tbl.tblPr.insert_element_before(borders, "w:shd", "w:tblLayout", "w:tblCellMar", "w:tblLook")
    for index, row in enumerate(table.rows):
        props = row._tr.get_or_add_trPr()
        props.append(OxmlElement("w:cantSplit"))
        if index == 0 and header:
            props.append(OxmlElement("w:tblHeader"))


def page_field(paragraph, instr="PAGE"):
    fld = OxmlElement("w:fldSimple")
    fld.set(qn("w:instr"), instr)
    paragraph._p.append(fld)


def _page_setup(document):
    sec = document.sections[0]
    sec.page_width, sec.page_height = PAGE_W, PAGE_H
    sec.top_margin, sec.bottom_margin = MARGIN_TOP, MARGIN_BOTTOM
    sec.left_margin, sec.right_margin = MARGIN_LEFT, MARGIN_RIGHT
    return sec


class _SideBySideMixin:
    """精简版图1 的"左图右表"双栏（build_2p.py:172-238）。"""

    def side_by_side(self, left_width_cm, right_width_cm, cell_margins=(0.0, 0.05, 0.0, 0.0)):
        side = self.doc.add_table(rows=1, cols=2)
        side.autofit = False
        for ci, w in enumerate([left_width_cm, right_width_cm]):
            side.columns[ci].width = Cm(w)
            side.cell(0, ci).width = Cm(w)
        set_cell_margins(side, *cell_margins)
        lc, rc = side.cell(0, 0), side.cell(0, 1)
        for c in (lc, rc):
            for p in c.paragraphs:
                p.paragraph_format.space_before = Pt(0)
                p.paragraph_format.space_after = Pt(0)
                p.paragraph_format.first_line_indent = Pt(0)
        return lc, rc

    def cell_table(self, cell, rows, widths, header=True, size=9, aligns=None,
                   margins=(0.06, 0.06, 0.04, 0.04)):
        """在单元格内建表格（图1 右侧的表3）。"""
        t = cell.add_table(rows=len(rows), cols=len(rows[0]))
        t.style = "Table Grid"
        t.autofit = False
        for ci, w in enumerate(widths):
            t.columns[ci].width = Cm(w)
            for c in t.columns[ci].cells:
                c.width = Cm(w)
        set_cell_margins(t, *margins)
        format_data_table(t, header)
        for ri, row in enumerate(rows):
            for ci, val in enumerate(row):
                al = aligns[ci] if aligns else CENTER
                self.cell_text(t.cell(ri, ci), val, bold=(header and ri == 0), size=size, align=al)
                if header and ri == 0:
                    shade(t.cell(ri, ci), self.SHADE)
        return t

    def cell_caption(self, cell, text, before=3):
        cap = cell.add_paragraph()
        cap.alignment = CENTER
        cap.paragraph_format.first_line_indent = Pt(0)
        cap.paragraph_format.space_before = Pt(before)
        cap.paragraph_format.space_after = Pt(0)
        cap.paragraph_format.line_spacing = 1.0
        set_font(cap.add_run(text), SONG, 9)
        return cap

    def cell_picture(self, cell, path, width_cm, before=0, after=0):
        p = cell.paragraphs[0]
        p.alignment = CENTER
        p.paragraph_format.first_line_indent = Pt(0)
        p.paragraph_format.space_before = Pt(before)
        p.paragraph_format.space_after = Pt(after)
        p.add_run().add_picture(str(path), width=Cm(width_cm))
        return p


class BriefDoc(_SideBySideMixin):
    """精简版排版。"""

    SHADE = "EDF1F5"
    NORMAL_SPACING = BODY_SPACING
    NORMAL_AFTER = 5
    HEADING_SIZE = 16
    CAPTION_SIZE = 9
    TABLE_SIZE = 9

    def __init__(self, scale=1.0):
        self.scale = float(scale)
        self.BODY_SIZE = BODY * self.scale
        self.NORMAL_SPACING = BODY_SPACING if self.scale == 1.0 else max(1.0, BODY_SPACING * self.scale)
        self.HEADING_SIZE = self.HEADING_SIZE * self.scale
        self.CAPTION_SIZE = self.CAPTION_SIZE * self.scale
        self.TABLE_SIZE = self.TABLE_SIZE * self.scale
        self.doc = Document()
        self.section = _page_setup(self.doc)
        st = self.doc.styles["Normal"]
        st.font.name = SONG
        st.font.size = Pt(self.BODY_SIZE)
        st._element.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), SONG)
        pf = st.paragraph_format
        pf.line_spacing = self.NORMAL_SPACING
        pf.space_before = Pt(0)
        pf.space_after = Pt(self.NORMAL_AFTER)
        pf.first_line_indent = Pt(BODY * 2)

    # ---- 段落 ----
    def para(self, text, indent=True, align=None, size=None, bold=False, name=SONG,
             before=0, after=4, spacing=None, keep=False):
        size = self.BODY_SIZE if size is None else size
        spacing = self.NORMAL_SPACING if spacing is None else spacing
        p = self.doc.add_paragraph()
        p.paragraph_format.first_line_indent = Pt(size * 2) if indent else Pt(0)
        p.paragraph_format.space_before = Pt(before * self.scale)
        p.paragraph_format.space_after = Pt(after * self.scale)
        p.paragraph_format.line_spacing = spacing
        p.paragraph_format.keep_with_next = keep
        if align is not None:
            p.alignment = align
        set_font(p.add_run(text), name, size, bold)
        return p

    def heading(self, text):
        return self.para(text, indent=False, size=self.HEADING_SIZE, bold=True,
                         name=HEI, before=11, after=5, keep=True)

    def caption(self, text, before=3, keep=False):
        """居中图/表题。``keep=True`` 时与后续表格同页（表题不会孤立在页底）。"""
        return self.para(text, indent=False, align=CENTER, size=self.CAPTION_SIZE,
                         before=before, after=3, spacing=1.0, keep=keep)

    # ---- 单元格与表格 ----
    def cell_text(self, cell, text, bold=False, size=None, align=CENTER):
        size = self.TABLE_SIZE if size is None else size
        cell.vertical_alignment = MIDDLE
        p = cell.paragraphs[0]
        p.alignment = align
        p.paragraph_format.first_line_indent = Pt(0)
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.space_after = Pt(0)
        p.paragraph_format.line_spacing = 1.0
        set_font(p.add_run(text), SONG, size, bold)

    def table(self, rows, widths, header=True, size=None, aligns=None):
        size = self.TABLE_SIZE if size is None else size
        t = self.doc.add_table(rows=len(rows), cols=len(rows[0]))
        t.style = "Table Grid"
        t.autofit = False
        for ci, w in enumerate(widths):
            t.columns[ci].width = Cm(w)
            for cell in t.columns[ci].cells:
                cell.width = Cm(w)
        set_cell_margins(t, 0.12, 0.12, 0.05, 0.05)
        format_data_table(t, header)
        for ri, row in enumerate(rows):
            for ci, val in enumerate(row):
                al = aligns[ci] if aligns else CENTER
                self.cell_text(t.cell(ri, ci), val, bold=(header and ri == 0), size=size, align=al)
                if header and ri == 0:
                    shade(t.cell(ri, ci), self.SHADE)
        return t

    # ---- 页脚 ----
    def footer_page_number(self):
        foot = self.section.footer.paragraphs[0]
        foot.alignment = CENTER
        foot.paragraph_format.first_line_indent = Pt(0)
        foot.add_run("第")
        page_field(foot, "PAGE")
        foot.add_run("页")
        for r in foot.runs:
            set_font(r, SONG, 9 * self.scale)


class FullDoc:
    """完整版排版。"""

    SHADE = "EAF0F4"
    NORMAL_SPACING = BODY_SPACING
    NORMAL_AFTER = 5
    INDENT = BODY * 2
    HEADING_SIZES = [("Title", 22), ("Heading 1", 16), ("Heading 2", 14), ("Heading 3", 12)]
    TABLE_SIZE = 9
    FIG_WIDTH_CM = 15.2
    CAPTION_SIZE = 9

    def __init__(self, header_text):
        self.doc = Document()
        self.section = _page_setup(self.doc)
        for border in list(self.doc.styles.element.iter(qn("w:pBdr"))):
            border.getparent().remove(border)
        for name in ["Normal", "Title", "Subtitle", "Heading 1", "Heading 2", "Heading 3"]:
            st = self.doc.styles[name]
            st.font.name = SONG
            st._element.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), SONG)
            st.font.color.rgb = RGBColor(0, 0, 0)
        st = self.doc.styles["Normal"]
        st.font.size = Pt(BODY)
        st.paragraph_format.line_spacing = self.NORMAL_SPACING
        st.paragraph_format.space_before = Pt(0)
        st.paragraph_format.space_after = Pt(self.NORMAL_AFTER)
        st.paragraph_format.first_line_indent = Pt(self.INDENT)
        for name, size in self.HEADING_SIZES:
            st = self.doc.styles[name]
            st.font.name = HEI
            st._element.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), HEI)
            st.font.size = Pt(size)
            st.font.bold = True
            st.paragraph_format.space_before = Pt(11)
            st.paragraph_format.space_after = Pt(6)
            st.paragraph_format.first_line_indent = Pt(0)
        header = self.section.header.paragraphs[0]
        header.text = header_text
        header.style = self.doc.styles["Normal"]
        header.paragraph_format.first_line_indent = Pt(0)
        header.runs[0].font.size = Pt(8)
        foot = self.section.footer.paragraphs[0]
        foot.alignment = CENTER
        foot.paragraph_format.first_line_indent = Pt(0)
        foot.add_run("第 ")
        page_field(foot, "PAGE")
        foot.add_run(" 页")

    # ---- 段落与标题 ----
    def p(self, text, style=None):
        para = self.doc.add_paragraph(str(text), style)
        if style is None:
            para.paragraph_format.first_line_indent = Pt(self.INDENT)
        return para

    def h(self, text, level=1):
        return self.doc.add_heading(text, level)

    def table(self, headers, data, widths=None, size=None):
        size = self.TABLE_SIZE if size is None else size
        t = self.doc.add_table(rows=1, cols=len(headers))
        t.style = "Table Grid"
        t.autofit = False
        for cell, text in zip(t.rows[0].cells, headers):
            cell.text = str(text)
            sh = OxmlElement("w:shd")
            sh.set(qn("w:fill"), self.SHADE)
            cell._tc.get_or_add_tcPr().append(sh)
            for para in cell.paragraphs:
                para.paragraph_format.keep_with_next = True
        for row in data:
            cells = t.add_row().cells
            for cell, text in zip(cells, row):
                cell.text = str(text)
        format_data_table(t)
        for row in t.rows:
            for i, cell in enumerate(row.cells):
                if widths:
                    cell.width = Cm(widths[i])
                for para in cell.paragraphs:
                    para.paragraph_format.first_line_indent = Pt(0)
                    para.paragraph_format.space_after = Pt(3)
                    para.paragraph_format.space_before = Pt(3)
                    para.paragraph_format.line_spacing = 1.1
                    for run in para.runs:
                        run.font.size = Pt(size)
        self.p("")
        return t

    def fig(self, path, caption, width=None):
        width = self.FIG_WIDTH_CM if width is None else width
        path = Path(path)
        assert path.exists(), path
        para = self.doc.add_paragraph()
        para.alignment = CENTER
        para.paragraph_format.first_line_indent = Pt(0)
        para.paragraph_format.keep_with_next = True
        para.add_run().add_picture(str(path), width=Cm(width))
        cap = self.p(caption)
        cap.alignment = CENTER
        cap.paragraph_format.first_line_indent = Pt(0)
        for r in cap.runs:
            r.font.size = Pt(self.CAPTION_SIZE)

    def side_by_side(self, *a, **kw):
        raise NotImplementedError("修订版不使用双栏排版")

    def save(self, path):
        self.doc.save(str(path))
        return path
