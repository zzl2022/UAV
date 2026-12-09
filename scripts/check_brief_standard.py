"""对给定真实请求与下载文件核验精简版固定模板。"""
import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import pymupdf
from docx import Document
from docx.enum.table import WD_ALIGN_VERTICAL
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from backend.plan_export.platform_payload import payload_from_platform
from backend.plan_export.brief_standard import verify_brief_pdf, figure_caption, plan_title


def check(request_path, pdf_path, docx_path=None, render_dir=None):
    request = json.loads(Path(request_path).read_text(encoding='utf-8'))
    ctx = payload_from_platform(request)
    pages = verify_brief_pdf(pdf_path, ctx)
    modules = ctx.get('briefModules') or [ctx]
    with pymupdf.open(pdf_path) as document:
        page_texts=[re.sub(r'\s+','',page.get_text(sort=True)) for page in document]
        starts=[next(i for i,t in enumerate(page_texts) if re.sub(r'\s+','',plan_title(module)) in t) for module in modules]
        for module_index,module in enumerate(modules):
            end=starts[module_index+1] if module_index+1<len(starts) else len(document)
            for number, device in enumerate(module['brief']['pair']['devices'], 1):
                caption = re.sub(r'\s+', '', figure_caption(module,device,number))
                matches=[]
                for page_index in range(starts[module_index],end):
                    page=document[page_index]
                    images=sorted(page.get_image_info(),key=lambda item:item['bbox'][0])
                    if len(images)!=2:
                        continue
                    image=images[number-1]['bbox']
                    clip=(image[0]-2,image[3]-1,image[2]+2,min(page.rect.height-55,image[3]+100))
                    if caption in re.sub(r'\s+', '', page.get_text(clip=clip)):
                        matches.append(page_index)
                assert len(matches)==1, ('图题必须独立且唯一',caption)
        pixel_checks=[]
        for index,page in enumerate(document):
            pixmap=page.get_pixmap(matrix=pymupdf.Matrix(.5,.5),alpha=False)
            data=memoryview(pixmap.samples)
            monochrome=all(data[i]==data[i+1]==data[i+2] for i in range(0,len(data),pixmap.n))
            image_count=len(page.get_image_info())
            assert monochrome == (image_count==0), '仅覆盖图使用原有配色，其他页面保持黑白'
            pixel_checks.append({'page':index+1,'images':image_count,'monochrome':monochrome})
    if docx_path:
        doc=Document(docx_path)
        assert doc.styles['Normal'].font.size.pt==12 and doc.styles['Title'].font.size.pt==15
        paragraphs=list(doc.paragraphs)
        for p in doc.paragraphs:
            if re.match(r'^表\d+ ',p.text):
                assert p.alignment==WD_ALIGN_PARAGRAPH.CENTER,'表题须居中'
        for table in doc.tables:
            if table.rows[0]._tr.xpath('./w:trPr/w:tblHeader'):
                assert all(cell.vertical_alignment==WD_ALIGN_VERTICAL.CENTER for row in table.rows for cell in row.cells),'数据表所有单元格须垂直居中'
                assert all(p.alignment==WD_ALIGN_PARAGRAPH.CENTER for row in table.rows for cell in row.cells for p in cell.paragraphs),'数据表所有单元格须水平居中'
            for row in table.rows:
                for cell in row.cells:
                    # 设备编号 S01–S99 是有意的详细版编号，其余英文仍视为未翻译。
                    text=re.sub(r'\bS\d{2}\b','',cell.text)
                    assert not re.search('[A-Za-z]',text),'表格中存在未翻译的英文内容'
                    paragraphs.extend(cell.paragraphs)
        for p in paragraphs:
            for run in p.runs:
                if not run.text:
                    continue
                fonts=run._r.rPr.rFonts
                assert fonts.get(qn('w:eastAsia'))=='宋体'
                assert fonts.get(qn('w:ascii'))==fonts.get(qn('w:hAnsi'))=='Times New Roman'
                assert str(run.font.color.rgb)=='000000'
            if p.paragraph_format.first_line_indent and p.paragraph_format.first_line_indent.pt==24:
                assert all(run.font.size.pt==12 for run in p.runs if run.text),'正文不得缩小到小四以下'
    if render_dir:
        target=Path(render_dir)
        target.mkdir(parents=True,exist_ok=True)
        binary=shutil.which('pdftoppm')
        if not binary:
            raise RuntimeError('缺少 PDF 页面渲染器 pdftoppm')
        subprocess.run([binary,'-r','130','-png',str(Path(pdf_path).resolve()),str(target/'page')],check=True)
    return {'pdf':str(pdf_path),'pages':pages,'plans':len(modules),'pageChecks':pixel_checks,
            'metrics':{module['activePlan']['id']:module.get('threats') for module in modules},
            'bodyFont':'宋体12磅','titleFont':'宋体15磅','westernFont':'Times New Roman'}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('request')
    parser.add_argument('pdf')
    parser.add_argument('--docx')
    parser.add_argument('--render')
    args=parser.parse_args()
    print(json.dumps(check(args.request,args.pdf,args.docx,args.render),ensure_ascii=False,indent=2))


if __name__=='__main__':
    main()
