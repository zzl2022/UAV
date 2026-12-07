"""独立复核浏览器真实下载的 1/2/3 方案精简版，并逐页渲染验收。"""
import json
import re
import shutil
from pathlib import Path

import pymupdf
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "artifacts" / "task3" / "brief-modular"
REQUIRED_FIRST = ("一、部署方案概述", "二、装备部署详情", "表1 分区域部署数量",
                  "表2 装备类型、型号、数量与主要任务", "表3 可移动警车补盲详情")
REQUIRED_SECOND = ("三、关键点位展示", "四、方案可行性分析", "（一）工况说明", "（二）盲区分析", "（三）电磁兼容分析")
CONDITIONS = ("理想基线情况", "无人机无线电静默", "环境电磁干扰", "气象与噪声干扰")
HEADERS = ("距核心（m）", "东向坐标（m）", "北向坐标（m）", "高程（m）")


def compact(value):
    return re.sub(r"\s+", "", str(value or ""))


def require(text, items, label):
    missing = [item for item in items if compact(item) not in text]
    assert not missing, f"{label} 缺少 {missing}"


COVERAGE_RGB = ((63, 120, 141), (128, 176, 196), (187, 215, 226), (236, 243, 246))


def coverage_color_pixels(page):
    """统计正文2页面上的连续覆盖色带像素，排除只有图例色块的假通过。"""
    pixmap = page.get_pixmap(matrix=pymupdf.Matrix(1.4, 1.4), alpha=False)
    counts = [0] * len(COVERAGE_RGB)
    teal = 0
    samples = pixmap.samples
    for offset in range(0, len(samples), pixmap.n * 2):
        red, green, blue = samples[offset], samples[offset + 1], samples[offset + 2]
        if blue > green > red and blue > 80 and green > 55 and red < 160:
            teal += 1
        for index, (target_red, target_green, target_blue) in enumerate(COVERAGE_RGB):
            if abs(red - target_red) <= 24 and abs(green - target_green) <= 24 and abs(blue - target_blue) <= 24:
                counts[index] += 1
                break
    return counts, teal


def render_contact_sheet(rendered, target):
    width, height, label_height = 390, 552, 24
    sheet = Image.new("RGB", (width * 3, (height + label_height) * 3), "#d8dde1")
    draw = ImageDraw.Draw(sheet)
    for index, path in enumerate(rendered):
        image = Image.open(path).convert("RGB")
        image.thumbnail((width - 10, height - 10))
        column, row = index % 3, index // 3
        x = column * width + (width - image.width) // 2
        y = row * (height + label_height) + label_height
        sheet.paste(image, (x, y))
        draw.text((column * width + 8, row * (height + label_height) + 4), f"page {index + 1}", fill="#172b38")
    sheet.save(target)


def check_case(case):
    path = OUT / case["path"]
    assert path.name == case["filename"] == case["title"] + ".pdf"
    assert path.read_bytes()[:5] == b"%PDF-"
    assert [item.name for item in path.parent.iterdir()] == [path.name], "下载目录只能有预期 PDF"
    expected_pages = case["count"] * 3
    rendered = []
    render_dir = OUT / "rendered" / f"{case['count']}-plans"
    shutil.rmtree(render_dir, ignore_errors=True)
    render_dir.mkdir(parents=True, exist_ok=True)
    details = []
    with pymupdf.open(path) as document:
        assert document.page_count == expected_pages, f"应为 {expected_pages} 页，实际 {document.page_count} 页"
        texts = [compact(page.get_text(sort=True)) for page in document]
        require(texts[0], [case["title"]], "首页动态标题")
        assert case["title"].endswith("（" + "、".join(module["name"] for module in case["modules"]) + "）")
        for index, page in enumerate(document):
            footer = compact(page.get_text(clip=(0, page.rect.height - 63, page.rect.width, page.rect.height), sort=True))
            assert f"第{index + 1}页" in footer, f"第{index + 1}页页脚不连续"
            output = render_dir / f"page-{index + 1:03d}.png"
            output.write_bytes(page.get_pixmap(matrix=pymupdf.Matrix(1.4, 1.4), alpha=False).tobytes("png"))
            rendered.append(output)
            details.append({"page": index + 1, "images": len(page.get_image_info()), "characters": len(texts[index])})
        for index, module in enumerate(case["modules"]):
            first, second, appendix = texts[index * 3:index * 3 + 3]
            marker = f"方案模块{index + 1}：{module['name']}"
            require(first, [marker, *REQUIRED_FIRST], f"模块{index + 1}正文1")
            require(second, [marker, *REQUIRED_SECOND, *CONDITIONS], f"模块{index + 1}正文2")
            assert len(document[index * 3].get_image_info()) == 0
            assert len(document[index * 3 + 1].get_image_info()) == 2, "每模块正文2必须恰好两台设备覆盖图"
            assert len(document[index * 3 + 2].get_image_info()) == 0
            colors, teal = coverage_color_pixels(document[index * 3 + 1])
            assert teal > 1500, f"模块 {index + 1} 覆盖图缺少连续辐射像素：{teal}"
            assert sum(colors) > 40, f"模块 {index + 1} 覆盖图缺少距离色带像素：{colors}"
            xrefs = [item[0] for item in document[index * 3 + 1].get_images(full=True)]
            assert len(xrefs) == 2 and document.xref_stream(xrefs[0]) != document.xref_stream(xrefs[1]), "两台设备不得复用同一张覆盖图"
            for device_id in module["deviceIds"]:
                assert f"设备ID：{device_id}" in second, f"正文2缺少设备 {device_id} 的真实图题"
            require(appendix, [marker, "附件一 装备部署位置清单", *HEADERS], f"模块{index + 1}附录")
            for other in case["modules"][index + 1:]:
                other_marker = compact(f"方案模块{case['modules'].index(other) + 1}：{other['name']}")
                assert other_marker not in first + second + appendix, "后续模块内容溢入当前模块"
    if case["count"] == 3:
        render_contact_sheet(rendered, OUT / "rendered" / "three-plan-contact.png")
    return {"count": case["count"], "pages": expected_pages, "file": str(path), "title": case["title"],
            "pageDetails": details, "rendered": [str(item) for item in rendered]}


def main():
    manifest = json.loads((OUT / "expected.json").read_text(encoding="utf-8"))
    assert [case["count"] for case in manifest["cases"]] == [1, 2, 3]
    results = [check_case(case) for case in manifest["cases"]]
    print(json.dumps({"ok": True, "scene": manifest["scene"], "results": results}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
