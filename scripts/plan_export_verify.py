# -*- coding: utf-8 -*-
"""导出模板黄金回归：payload → docx → 与交付基准 docx 逐段比对 → PDF 渲染抽样。

用法（系统 Python 3.10，需 python-docx / pywin32）：
    python scripts/plan_export_verify.py --kind brief
    python scripts/plan_export_verify.py --kind brief --pdf        # 另外转 PDF 并比对页数
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

sys.path.insert(0, str(ROOT / "scripts"))

from docx import Document                                    # noqa: E402
from docx.table import Table                                 # noqa: E402
from docx.text.paragraph import Paragraph                    # noqa: E402

from backend.plan_export import export_plan_document         # noqa: E402
from backend.plan_export.payload import normalize_payload    # noqa: E402
import plan_payload_from_artifacts as fixtures               # noqa: E402

BASELINE = {
    "brief": ROOT / "artifacts" / "wuxi-plan" / "交付文件" / "无锡市市民中心仿真部署方案（精简版）.docx",
    "full": ROOT / "artifacts" / "wuxi-plan" / "交付文件" / "无锡市市民中心仿真部署方案（修订版）.docx",
}


# 基准文档自身的已知瑕疵：比对前先把基准侧改正成"数据驱动"的应有值，
# 否则会把模板的正确输出误判为偏差。每条都必须写明基准的具体问题。
BASELINE_FIXES = {
    "brief": [
        # build_2p.py:161 把"2公里重点圈内"的固定/车载硬编码成 17/6，
        # 而同一份文档附件清单里 S26（2150.6 米）标为"圈外"，两处自相矛盾。
        # 按 device-roster.json 的 inside 统计应为固定 18、车载 5（合计 23 不变）。
        (("2公里重点圈内", "17", "6", "23"), ("2公里重点圈内", "18", "5", "23")),
        (("2公里圈外", "7", "0", "7"), ("2公里圈外", "6", "1", "7")),
    ],
}


def fix_baseline(kind, expected):
    for old, new in BASELINE_FIXES.get(kind, []):
        for index, item in enumerate(expected):
            if item[0] != "T":
                continue
            rows = tuple(tuple(new if row == old else row) for row in item[3])
            if rows != item[3]:
                expected[index] = (item[0], item[1], item[2], rows)
    return expected


def body_signature(path):
    doc = Document(str(path))
    out = []
    for child in doc.element.body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            p = Paragraph(child, doc)
            out.append(("P", p.style.name, p.text))
        elif tag == "tbl":
            t = Table(child, doc)
            rows = tuple(tuple(cell.text.strip() for cell in row.cells) for row in t.rows)
            out.append(("T", len(t.rows), len(t.columns), rows))
    return out


def compare(expected, actual, limit=40):
    diffs = []
    total = max(len(expected), len(actual))
    for i in range(total):
        left = expected[i] if i < len(expected) else None
        right = actual[i] if i < len(actual) else None
        if left == right:
            continue
        if left is None:
            diffs.append(f"[{i}] 多出 {right[0]} {right[1:]!r}"[:400])
        elif right is None:
            diffs.append(f"[{i}] 缺少 {left[0]} {left[1:]!r}"[:400])
        elif left[0] != right[0]:
            diffs.append(f"[{i}] 元素类型不同 基准={left[0]} 实际={right[0]}"[:400])
        elif left[0] == "P":
            diffs.append(f"[{i}] 段落不同\n      基准: style={left[1]!r} text={left[2]!r}\n"
                         f"      实际: style={right[1]!r} text={right[2]!r}"[:1200])
        else:
            detail = [f"[{i}] 表格不同 {left[1]}x{left[2]} vs {right[1]}x{right[2]}"]
            for r, (row_a, row_b) in enumerate(zip(left[3], right[3])):
                if row_a != row_b:
                    detail.append(f"      第{r}行 基准={row_a!r}")
                    detail.append(f"           实际={row_b!r}")
                    break
            diffs.append("\n".join(detail)[:1200])
        if len(diffs) >= limit:
            diffs.append("…（差异过多，已截断）")
            break
    return diffs


def run(kind, narrative, pdf, outdir):
    builder = fixtures.full_payload if kind == "full" else fixtures.brief_payload
    payload = builder(golden=(narrative == "golden"))
    normalize_payload(payload)  # 提前暴露字段错误
    result = export_plan_document(payload, outdir=str(outdir), basename=None, convert=pdf)
    print(f"docx: {result['docx']}")
    if result.get("pdf"):
        print(f"pdf : {result['pdf']} ({result.get('pages')} 页)")
    for problem in result.get("problems") or []:
        print(f"[warn] {problem}")

    baseline = BASELINE[kind]
    expected = fix_baseline(kind, body_signature(baseline))
    actual = body_signature(Path(result["docx"]))
    print(f"基准元素 {len(expected)} 个，生成元素 {len(actual)} 个")
    diffs = compare(expected, actual)
    report = outdir / f"diff-{kind}.txt"
    if diffs:
        report.write_text("\n".join(diffs), encoding="utf-8")
        print(f"[NG] 结构/文字差异 {len(diffs)} 处，详见 {report}")
        return 1
    report.write_text("no difference", encoding="utf-8")
    print("[OK] 与基准 docx 逐段一致（段落样式、正文、表格行列与单元格文字全部相同）")
    if pdf:
        hits = pdf_pages(baseline.with_suffix(".pdf"), Path(result["pdf"]))
        print(f"  页数：基准 PDF {hits[0]} 页，生成 PDF {hits[1]} 页")
    return 0


def pdf_pages(reference, produced):
    try:
        import fitz  # pymupdf
    except ImportError:
        return ("未知", "未知")
    with fitz.open(str(reference)) as doc:
        left = doc.page_count
    with fitz.open(str(produced)) as doc:
        right = doc.page_count
    return left, right


def main(argv=None):
    parser = argparse.ArgumentParser(description="导出模板黄金回归")
    parser.add_argument("--kind", default="brief", choices=["brief", "full"])
    parser.add_argument("--narrative", default="golden", choices=["golden", "generated"])
    parser.add_argument("--pdf", action="store_true", help="同时转 PDF（需要 Word）")
    parser.add_argument("--outdir", default="_tmp/plan-export")
    args = parser.parse_args(argv)
    outdir = Path(args.outdir)
    if not outdir.is_absolute():
        outdir = ROOT / outdir
    outdir.mkdir(parents=True, exist_ok=True)
    return run(args.kind, args.narrative, args.pdf, outdir)


if __name__ == "__main__":
    raise SystemExit(main())
