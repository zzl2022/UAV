"""按块渲染正式报告，并在转换后的 PDF 中复核目录。"""
import re
import shutil
import time
from collections import Counter
from io import BytesIO
from pathlib import Path

from docx.enum.section import WD_SECTION
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT, WD_TAB_LEADER
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt
from PIL import Image, ImageDraw

from .builder import CENTER, FullDoc, HEI, SONG, page_field, set_font
from .convert import ConvertError, controlled_tempdir
from .device_views import EVIDENCE_KINDS
from .figures import _font
from .manifest import BRIEF, FULL
from .report_content import paragraph, percent, table_data, value


def graphic(key, ctx):
    if key == "sceneView":
        return BytesIO(ctx["figures"]["scene"]), "当前场景建筑与地表"
    if key == "deviceView" and ctx["representativeDevices"]:
        panels = []
        for device in ctx["representativeDevices"]:
            with Image.open(BytesIO(ctx["figures"][device["id"]])) as view:
                panels.append(view.convert("RGB"))
        canvas = Image.new("RGB", (sum(v.width for v in panels), max(v.height for v in panels)), "white")
        x = 0
        for panel in panels:
            canvas.paste(panel, (x, 0))
            x += panel.width
        title = "代表装备模型（" + "、".join(d["name"] or d["id"] for d in ctx["representativeDevices"]) + "）"
    else:
        if key == "coverageChart":
            rows = [(m["name"], percent(m.get("coverageRate")), m.get("coverageRate")) for m in ctx["coverage"]]
            title = "当前方案各工况的有效样本覆盖率"
        elif key == "transferChart":
            rows = [("01","核对坐标与数据来源",None),("02","载入场景与装备输入",None),("03","评估各工况结果",None),("04","归档新场景运行快照",None)]
            title = "跨场景复核流程"
        else:
            rows = [("设备清单","本次方案设备数为零",None)]
            title = "当前方案装备构成"
        canvas = Image.new("RGB", (1000, 40 + len(rows) * 66), "#f6f8f9")
        draw = ImageDraw.Draw(canvas)
        for i,(name,label,rate) in enumerate(rows):
            y = 20+i*66
            font = _font(22)
            name = str(name)
            while len(name)>1 and draw.textlength(name,font=font)>350:
                name=name[:-2]+"…" if len(name)>2 else name[0]
            draw.text((26,y),name,fill="#244556",font=font)
            if rate is not None:
                draw.rectangle((400,y+4,780,y+28),fill="#dae4e8")
                draw.rectangle((400,y+4,400+380*min(1,max(0,rate)),y+28),fill="#33768b")
            draw.text((800 if key=="coverageChart" else 400,y),label,fill="#163849",font=font)
    fp = BytesIO()
    canvas.save(fp, "PNG")
    fp.seek(0)
    return fp,title


def evidence_caption(ctx, device, kind):
    title = dict(EVIDENCE_KINDS)[kind]
    device_id = device["id"]
    name = device.get("name") or device_id
    metric = ctx["activePlan"]["metric"]
    condition = f"{metric.get('name') or metric['condition']}（{metric['condition']}）"
    return (f"{title}：{name}（{device_id}）\n"
            f"{ctx['sceneName']} · {condition} · 运行 {ctx['meta']['runId']}")


def evidence_graphic(ctx, device, kind):
    key = (device.get("figureKeys") or {}).get(kind)
    if not key or key not in ctx["figures"]:
        title = dict(EVIDENCE_KINDS)[kind]
        raise ConvertError(f"设备 {device['id']} 缺少{title}，导出已停止")
    return BytesIO(ctx["figures"][key]), evidence_caption(ctx, device, kind)


def evidence_explanation(device, kind):
    device_id = device["id"]
    if kind == "layout":
        return (f"本图属于设备 {device_id}。底图保留当前方案全部点位、建筑边界、固定／车载与禁部署图例，"
                "并以强调标记识别该设备；比例尺和指北针用于核对真实平面位置，不得与其它设备的部署图混用。")
    if kind == "coverage":
        return (f"本图只呈现设备 {device_id} 在当前工况的逐采样真实覆盖结果，距离分带、建筑与禁部署信息用于解释空间差异。"
                "未覆盖样本和模型限制如实保留；本图不是通用扇形，也不能证明采样之间连续区域均被覆盖。")
    return (f"本图在实际点位展示设备 {device_id} 的可辨识外观、安装基座与支架、方位／俯仰朝向和当前覆盖状态，"
            "地面及立体建筑取自本次场景。细节用于安装与方向复核，不替代设备厂家的施工深化设计。")


def platform_caption(ctx, panel):
    metric = ctx["activePlan"]["metric"]
    return (f"当前平台真实界面截图：{panel['title']}\n{ctx['sceneName']} · {ctx['activePlan']['name']} · "
            f"{metric.get('name') or metric['condition']}（{metric['condition']}） · 运行 {ctx['meta']['runId']}")


def platform_graphic(ctx, panel):
    key = panel["figureKey"]
    if key not in ctx["figures"]:
        raise ConvertError(f"平台截图 {panel['id']} 缺失，导出已停止")
    return BytesIO(ctx["figures"][key]), platform_caption(ctx, panel)


def foot(section, fmt, brief=False):
    section.footer.is_linked_to_previous = False
    p = section.footer.paragraphs[0]
    p.clear()
    p.alignment = CENTER
    p.paragraph_format.first_line_indent = Pt(0)
    if brief:
        p.add_run("第")
    page_field(p)
    if brief:
        p.add_run("页")
    prop = section._sectPr
    num = prop.find(qn("w:pgNumType"))
    if num is None:
        num = OxmlElement("w:pgNumType")
        prop.insert_element_before(num,"w:cols","w:docGrid")
    num.set(qn("w:fmt"),fmt)
    num.set(qn("w:start"),"1")


def centered(doc, text, size, *, bold=False, keep=False):
    p = doc.add_paragraph()
    p.alignment = CENTER
    p.paragraph_format.first_line_indent = Pt(0)
    p.paragraph_format.keep_with_next = keep
    set_font(p.add_run(text), HEI if bold else SONG, size, bold)
    return p


def render(ctx, chapters, toc=None):
    if chapters is BRIEF:
        from .brief_content import render_brief
        return render_brief(ctx)
    full = chapters is FULL
    p = ctx["activePlan"]
    style = FullDoc(ctx["sceneName"] + "  ·  " + p["name"])
    doc = style.doc
    doc.core_properties.title = f"{ctx['sceneName']} · {p['name']}部署方案"
    foot(style.section, "lowerRoman" if full else "decimal", not full)
    title = centered(doc,"反无装备优化部署与仿真推演技术方案报告",22,bold=True,keep=True)
    title.paragraph_format.space_before=Pt(125 if full else 6)
    centered(doc,ctx["sceneName"]+" · "+p["name"],16,keep=True)
    centered(doc,"完整版" if full else "精简版",14)
    if full:
        centered(doc,value(ctx["meta"].get("createdAt")),10)
        doc.add_page_break()
        centered(doc,"摘要",16,bold=True)
        style.p(paragraph("scope",ctx))
        style.p(paragraph("conclusion",ctx))
        style.p(paragraph("limits",ctx))
        doc.add_page_break()
        centered(doc,"目录",16,bold=True)
        for heading,_ in chapters:
            line=doc.add_paragraph()
            line.paragraph_format.first_line_indent=Pt(0)
            line.paragraph_format.tab_stops.add_tab_stop(Cm(16.8),WD_TAB_ALIGNMENT.RIGHT,WD_TAB_LEADER.DOTS)
            line.add_run(heading+"\t"+str((toc or {}).get(heading,"")))
        foot(doc.add_section(WD_SECTION.NEW_PAGE),"decimal")
    counts=Counter()
    references={}

    def insert_figure(stream, caption, number, explanation=None, max_height=10.0):
        image=doc.add_paragraph()
        image.alignment=CENTER
        image.paragraph_format.first_line_indent=Pt(0)
        image.paragraph_format.keep_with_next=True
        with Image.open(stream) as img:
            width=min(15.4,max_height*img.width/img.height)
        stream.seek(0)
        image.add_run().add_picture(stream,width=Cm(width))
        centered(doc,"图"+number+"  "+caption,9)
        if explanation:
            note=style.p(explanation)
            note.paragraph_format.first_line_indent=Pt(18)

    for ch,(heading,blocks) in enumerate(chapters,1):
        h=style.h(heading)
        if full:
            h.paragraph_format.page_break_before=ch>1
            counts.clear()
        chapter=str(ch) if ch<=7 else chr(65+ch-8)
        for b in blocks:
            if b.kind=="paragraph":
                message=paragraph(b.id,ctx)
                cited={"spatialBasis":("scene","sceneView"),"metricBasis":("coverage","coverageChart"),
                       "publish":("delivery",)}.get(b.id,())
                if cited:
                    message+="参见"+"、".join(references[block_id] for block_id in cited)+"。"
                style.p(message)
                continue
            if b.kind=="platformViews":
                for panel in ctx["platformPanels"]:
                    counts["figure"]+=1
                    number=(chapter+"-" if full else "")+str(counts["figure"])
                    stream,caption=platform_graphic(ctx,panel)
                    references[f"platformViews:{panel['id']}"]="图"+number
                    insert_figure(stream,caption,number,panel["explanation"],max_height=20.0)
                continue
            if b.kind=="deviceEvidence":
                for device in ctx["representativeDevices"]:
                    for kind,_title in EVIDENCE_KINDS:
                        counts["figure"]+=1
                        number=(chapter+"-" if full else "")+str(counts["figure"])
                        stream,caption=evidence_graphic(ctx,device,kind)
                        references[f"deviceEvidence:{device['id']}:{kind}"]="图"+number
                        insert_figure(stream,caption,number,evidence_explanation(device,kind))
                continue
            counts[b.kind]+=1
            number=(chapter+"-" if full else "")+str(counts[b.kind])
            references[b.id]=b.numbering+number
            if b.kind=="table":
                caption,headers,rows=table_data(b.id,ctx)
                centered(doc,"表"+number+"  "+caption,9,keep=True)
                rows=rows or [("无记录",)+("",)*(len(headers)-1)]
                table=style.table(headers,[[value(v) for v in row] for row in rows])
                if len(headers)==2:
                    for col,width in zip(table.columns,(5.5,11.7)):
                        col.width=Cm(width)
                        for cell in col.cells:
                            cell.width=Cm(width)
                # FullDoc inserts a spacer after each table. Use paragraph spacing instead.
                spacer=doc.paragraphs[-1]
                if not spacer.text:
                    spacer._p.getparent().remove(spacer._p)
            else:
                stream,caption=graphic(b.id,ctx)
                insert_figure(stream,caption,number)
    return doc


def compact(text):
    return re.sub(r"\s+","",text)


def verify(pdf, chapters, ctx):
    if chapters is BRIEF:
        from .brief_content import verify_brief_pdf
        return verify_brief_pdf(pdf, ctx), {}, ""
    import pymupdf
    with pymupdf.open(pdf) as doc:
        texts=[page.get_text(sort=True) for page in doc]
        if any(not compact(page.get_text(clip=(40,54,page.rect.width-40,page.rect.height-53)))
               and not page.get_image_info() for page in doc):
            raise ConvertError("PDF 出现空白页")
        joined=compact("".join(texts))
        if compact(ctx["activePlan"]["name"]) not in joined or "错误!未定义书签" in joined:
            raise ConvertError("PDF 中文内容或书签校验失败")
        bookmarks={compact(title):page for level,title,page in doc.get_toc() if level==1}
        physical=[]
        for title,_ in chapters:
            page=bookmarks.get(compact(title))
            if not page or compact(title) not in compact(texts[page-1]):
                raise ConvertError("PDF 无法核实章节所在页："+title)
            physical.append(page)
        expected_figures=0
        for _title,blocks in chapters:
            for block in blocks:
                if block.kind=="platformViews":
                    expected_figures+=len(ctx["platformPanels"])
                    for panel in ctx["platformPanels"]:
                        if compact(platform_caption(ctx,panel)) not in joined:
                            raise ConvertError(f"PDF 缺少平台截图 {panel['id']} 的图注或身份信息")
                elif block.kind=="deviceEvidence":
                    expected_figures+=len(ctx["representativeDevices"])*len(EVIDENCE_KINDS)
                    for device in ctx["representativeDevices"]:
                        for kind,_kind_title in EVIDENCE_KINDS:
                            if compact(evidence_caption(ctx,device,kind)) not in joined:
                                raise ConvertError(f"PDF 缺少设备 {device['id']} 的 {kind} 图注或身份信息")
                elif block.kind=="figure":
                    expected_figures+=1
        if sum(len(page.get_image_info()) for page in doc)<expected_figures:
            raise ConvertError("PDF 中缺少实际绘制的图件")
        full=chapters is FULL
        start=physical[0] if full else 1
        for i in range(len(texts)):
            if i < start-1:
                # 前置部分为封面、摘要及目录。附长目录时同样按实际物理页计数。
                n=i+1
                expected="x"*(n//10)+("","i","ii","iii","iv","v","vi","vii","viii","ix")[n%10]
            else:
                expected=str(i-start+2)
                if not full:
                    expected="第"+expected+"页"
            page=doc[i]
            footer=page.get_text(clip=(0,page.rect.height-63,page.rect.width,page.rect.height),sort=True)
            if expected not in [compact(line) for line in footer.splitlines()]:
                raise ConvertError(f"PDF 第 {i+1} 页的页脚与正文页序不一致")
        mapping={title:page-start+1 for (title,_),page in zip(chapters,physical)}
        toc_text=compact("".join(texts[2:start-1])) if full else ""
        return len(texts),mapping,toc_text


def export_formal(ctx, target, stem, convert=True):
    # 完整版 v3 使用独立的封面/目录/分章排版；精简版与旧版完整版保持原路径。
    if ctx.get("templateVersion") == "integrated-v3.0":
        from .full_v3 import export_formal as export_full_v3
        return export_full_v3(ctx, target, stem, convert)
    from .convert import _soffice_binary, convert_docx_to_pdf
    from . import brief, full
    started=time.monotonic()
    chapters=FULL if ctx["kind"]=="full" else BRIEF
    build=full.formal_document if chapters is FULL else brief.formal_document
    target.mkdir(parents=True,exist_ok=True)
    with controlled_tempdir("plan-export-") as scratch:
        docx=Path(scratch)/"report.docx"
        pages=None
        converter="soffice" if _soffice_binary() else "word"
        ctx["meta"].update(converter={"soffice":"LibreOffice","word":"Microsoft Word"}[converter] if convert else "未转换",
                           validation="中文、章节、图件及页码核验通过" if convert else "未校验 PDF")
        toc={}
        brief_scales=[0.8,0.72,0.65] if chapters is BRIEF else []
        attempts=len(brief_scales) if chapters is BRIEF else 4
        for attempt in range(attempts):
            if chapters is BRIEF:
                ctx["briefScale"]=brief_scales[attempt]
            build(ctx,toc).save(docx)
            if not convert:
                break
            pdf,_=convert_docx_to_pdf(docx,prefer=converter,strict=True)
            try:
                pages,found,printed=verify(pdf,chapters,ctx)
            except ConvertError:
                if chapters is BRIEF and attempt+1<attempts:
                    continue
                raise
            if chapters is BRIEF:
                break
            if toc==found:
                for title,n in found.items():
                    if not re.search(re.escape(compact(title))+r"[.．·…]*"+str(n)+r"(?!\d)",printed):
                        raise ConvertError("目录印刷页码与标题位置不符："+title)
                break
            toc=found
        else:
            raise ConvertError("目录页码在四次排版后仍不稳定")
        final=target/(stem+".docx")
        shutil.move(str(docx),str(final))
        if convert:
            dest=target/(stem+".pdf")
            shutil.move(str(pdf),str(dest))
    return dict(kind=ctx["kind"],docx=str(final),pdf=str(dest) if convert else None,pages=pages,problems=ctx["problems"],elapsed=round(time.monotonic()-started,2))

