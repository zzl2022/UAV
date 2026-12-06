"""校验实际下载的精简版 PDF（含无日常对照和日常排班），并幂等渲染全部页面。"""
import json
import re
from pathlib import Path

import pymupdf

ROOT = Path(__file__).resolve().parents[1]
LATEST = ROOT / "artifacts" / "task3" / "brief-latest"
DAILY = ROOT / "artifacts" / "task3" / "brief-latest-daily"
EXPECTATION = ROOT / "artifacts" / "task3" / "brief-latest-daily.expected.json"
VISUAL = ROOT / "artifacts" / "task3" / "brief-visual"
DAILY_VISUAL = ROOT / "artifacts" / "task3" / "brief-visual-daily"
REQUIRED = [
    "一、部署方案概述", "二、装备部署详情", "三、关键点位展示", "四、方案可行性分析", "附件一 装备部署位置清单",
    "表1 分区域部署数量", "表2 装备类型、型号、数量与主要任务", "表3 可移动警车补盲详情",
    "理想基线情况", "无人机无线电静默", "环境电磁干扰", "气象与噪声干扰",
    "距核心（m）", "东向坐标（m）", "北向坐标（m）", "高程（m）",
]
CONDITIONS = REQUIRED[8:12]


def compact(value):
    return re.sub(r"\s+", "", str(value))


def ordered(text, captions):
    positions = [text.find(compact(item)) for item in captions]
    assert all(position >= 0 for position in positions), [item for item in captions if compact(item) not in text]
    assert positions == sorted(positions), captions


def assert_row(text, row, description):
    """按单元格顺序核验真实行，允许 PDF 换行、跨页页眉插入，但不接受仅出现表头。"""
    cursor = 0
    for value in row:
        token = compact(value)
        assert token, f"{description} 存在空单元格"
        position = text.find(token, cursor)
        assert position >= 0, f"{description} 缺少按序单元格 {token}"
        cursor = position + len(token)


def pdf_files(directory):
    files = sorted(directory.iterdir())
    assert files and all(path.is_file() and path.suffix == ".pdf" for path in files), [path.name for path in files]
    return files


def check_pdf(path, visual_root, daily=False, expectation=None):
    assert path.read_bytes()[:5] == b"%PDF-"
    assert "（精简版）" in path.name and "run-" not in path.name
    pages = []
    page_texts = []
    text = ""
    image_count = 0
    target = visual_root / path.stem
    target.mkdir(parents=True, exist_ok=True)
    rendered = set()
    with pymupdf.open(path) as document:
        for index, page in enumerate(document):
            page_text = page.get_text(sort=True)
            page_texts.append(compact(page_text))
            images = len(page.get_image_info())
            image_count += images
            assert compact(page_text) or images, f"{path.name} 第{index + 1}页为空"
            output = target / f"page-{index + 1}.png"
            # write_bytes 明确覆盖已有 PNG，避免 PyMuPDF save 对既有文件的平台差异。
            output.write_bytes(page.get_pixmap(matrix=pymupdf.Matrix(1.2, 1.2), alpha=False).tobytes("png"))
            rendered.add(output.name)
            pages.append({"page": index + 1, "characters": len(compact(page_text)), "images": images,
                          "image": str(output)})
            text += page_text
    assert len(pages)==3, f"单方案精简版必须为 3 页，实际 {len(pages)}"
    assert all(item in page_texts[0] for item in map(compact,REQUIRED[:2])), "概述与装备详情必须在第1页"
    assert all(item in page_texts[1] for item in map(compact,REQUIRED[2:4]+CONDITIONS)), "两图正文与四工况必须在第2页"
    assert compact(REQUIRED[4]) in page_texts[2], "附件一必须在第3页"
    assert [entry["images"] for entry in pages]==[0,2,0], "每模块必须恰好两图且只在第2页"
    for index,page in enumerate(pymupdf.open(path)):
        footer=compact(page.get_text(clip=(0,page.rect.height-63,page.rect.width,page.rect.height),sort=True))
        assert f"第{index+1}页" in footer, f"第{index+1}页页脚不连续"
    for stale in target.glob("page-*.png"):
        if re.fullmatch(r"page-\d+\.png", stale.name) and stale.name not in rendered:
            stale.unlink()
    joined = compact(text)
    missing = [item for item in REQUIRED if compact(item) not in joined]
    assert not missing, f"{path.name} 缺少 {missing}"
    ordered(joined, REQUIRED[:5])
    ordered(joined, CONDITIONS)
    assert image_count == 2, f"{path.name} 图片数为 {image_count}"
    assert len(re.findall(r"图[12].*?可视覆盖", joined)) == 2
    assert "全部点位分布与关键点位标注" not in text and "关键点位及作用" not in text
    if daily:
        captions = REQUIRED[5:8] + ["表4 日常部署逐车排班", "表5 四种工况覆盖与盲区比较"]
        ordered(joined, captions)
        assert "表4四种工况覆盖与盲区比较" not in joined, "启用日常后排班与四工况表号必须顺延"
        table3 = joined.split(compact(REQUIRED[7]), 1)[1].split("表4日常部署逐车排班", 1)[0]
        assert_row(table3, expectation["repairRow"], f"{path.name} 表3真实补盲行")
        assert "未启用" not in table3 and "未运行" not in table3
        table4 = joined.split("表4日常部署逐车排班", 1)[1].split("表5四种工况覆盖与盲区比较", 1)[0]
        assert expectation["scheduleRows"], "有效日常调度必须至少有一条车辆事件行"
        for index, row in enumerate(expectation["scheduleRows"], 1):
            assert_row(table4, row, f"{path.name} 表4第{index}条车辆事件")
    else:
        ordered(joined, REQUIRED[5:8] + ["表4 四种工况覆盖与盲区比较"])
        assert "表4日常部署逐车排班" not in joined and "表5四种工况覆盖与盲区比较" not in joined
        assert "当前方案未启用常规移动补盲" in joined and "未运行" in joined
    return {"file": str(path), "name": path.name, "daily": daily, "pages": len(pages), "images": image_count,
            "pageDetails": pages}


def main():
    controls = pdf_files(LATEST)
    assert len(controls) == 2, [path.name for path in controls]
    expectation = json.loads(EXPECTATION.read_text(encoding="utf-8"))
    daily_files = pdf_files(DAILY)
    assert [path.name for path in daily_files] == [expectation["filename"]], "日常目录只能包含本次动态标题 PDF"
    results = [check_pdf(path, VISUAL) for path in controls]
    results.append(check_pdf(daily_files[0], DAILY_VISUAL, daily=True, expectation=expectation))
    print(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
