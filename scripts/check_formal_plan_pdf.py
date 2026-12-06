"""浏览器下载后，用真实 PDF 单元格、图注、目录和图片核验当前运行。"""
import json
import re
import sys
from collections import Counter

import pymupdf


DEVICE_TITLES = ("当前方案部署平面图", "单设备真实二维覆盖图", "真实点位精细三维安装图")
PANEL_TITLES = {
    "parameters": "当前推演输入与参数设置",
    "comparison": "当前方案对比与量化结果",
    "blindspots": "当前工况盲区分析",
    "mobile": "当前警车补盲与日常调度",
    "emc": "当前方案电磁兼容校核",
    "threats": "当前方案已运行威胁推演",
}
SUMMARY_KEYS = ("设备数量（台）", "有效采样点（个）", "相对成本", "当前工况覆盖率", "核心覆盖率", "核心二重覆盖率")
CHAPTERS = ("第1章 三维地理环境快速仿真建模", "第2章 多元感知装备能力特性建模",
            "第3章 最优装备全域无死角覆盖快速优化", "第4章 跨场景快速迁移与通用部署方法构建",
            "第5章 平台总体方案与平台架构", "第6章 平台工程化实现与部署方案 PDF 生成机制",
            "第7章 结论与展望", "附录A 全项目汇报资料文件清单", "附录B 术语与指标口径表", "附录C 复现与交付说明")


def compact(s):
    return re.sub(r"\s+", "", s or "")


def verify_download(path, expected):
    comparison, metrics = [], {}
    with pymupdf.open(path) as document:
        pages = document.page_count
        toc_pages = {compact(title): page for level, title, page in document.get_toc() if level == 1}
        toc = set(toc_pages)
        image_count = sum(len(page.get_image_info()) for page in document)
        page_text = [page.get_text(sort=True) for page in document]
        for page in document:
            for table in page.find_tables().tables:
                rows = table.extract()
                if not rows:
                    continue
                if len(rows[0]) == 5 and compact(rows[0][1]) == "主体":
                    comparison.extend(rows[1:])
                for row in rows[1:]:
                    if len(row) >= 2 and compact(row[0]) in SUMMARY_KEYS:
                        metrics[compact(row[0])] = compact(row[1])
    joined = compact("".join(page_text))
    inventory_page = toc_pages.get(compact("附录A 全项目汇报资料文件清单"), len(page_text) + 1)
    data_joined = compact("".join(page_text[:inventory_page - 1]))
    assert pages > 0 and image_count > 0
    assert compact(expected["name"]) in joined and compact(expected["runId"]) in joined
    assert compact(expected["sceneName"]) in joined
    if expected["scene"] == "wuxi":
        assert "河南博物院" not in data_joined
    if expected["scene"] == "recon":
        assert "河南博物院" in data_joined and "无锡市市民中心" not in data_joined
    assert "figuredataunavailable" not in joined.lower() and "图件渲染失败，已输出占位图" not in joined
    assert len(joined) >= (1200 if expected["kind"] == "brief" else 3000), len(joined)

    device_ids = expected["deviceIds"]
    assert 1 <= len(device_ids) <= 2
    for title in DEVICE_TITLES:
        assert joined.count(compact(title + "：")) == len(device_ids), (title, device_ids)
    for device_id in device_ids:
        assert joined.count(compact(f"（{device_id}）")) >= 3, device_id
    panel_ids = expected["platformIds"]
    for panel_id in panel_ids:
        caption = compact("当前平台真实界面截图：" + PANEL_TITLES[panel_id])
        assert caption in joined, panel_id
    assert image_count >= 3 + 3 * len(device_ids) + len(panel_ids), image_count

    if expected["kind"] == "brief":
        numbers = {int(value) for value in re.findall(r"表([1-8])(?!\d)", joined)}
        assert numbers == set(range(1, 9)), numbers
        assert len(panel_ids) == 2
    else:
        missing = [title for title in CHAPTERS if compact(title) not in toc]
        assert not missing, missing
    assert Counter(compact(row[0]) for row in comparison) == Counter(map(compact, expected["names"])), comparison
    assert [compact(row[0]) for row in comparison if compact(row[1]) == "当前"] == [compact(expected["name"])], comparison
    assert all(key in metrics for key in SUMMARY_KEYS), metrics
    return {"pages": pages, "images": image_count, "textLength": len(joined),
            "deviceFigures": 3 * len(device_ids), "platformFigures": len(panel_ids), "metrics": metrics}


def render_review(path, outdir, all_pages=False):
    from pathlib import Path
    from PIL import Image, ImageDraw

    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    rendered = []
    with pymupdf.open(path) as document:
        wanted = set(range(document.page_count)) if all_pages else {0}
        if not all_pages:
            for level, title, page in document.get_toc():
                if level == 1:
                    wanted.add(page - 1)
            for index, page in enumerate(document):
                text = compact(page.get_text(sort=True))
                if "当前方案部署平面图" in text or "单设备真实二维覆盖图" in text or "真实点位精细三维安装图" in text or "当前平台真实界面截图" in text:
                    wanted.update((max(0, index - 1), index))
        for index in sorted(wanted):
            pix = document[index].get_pixmap(matrix=pymupdf.Matrix(1.5, 1.5), alpha=False)
            target = out / f"page-{index + 1:03d}.png"
            pix.save(target)
            rendered.append(target)
    thumb_w, thumb_h, label_h = 600, 850, 28
    for group_index in range(0, len(rendered), 4):
        group = rendered[group_index:group_index + 4]
        sheet = Image.new("RGB", (thumb_w * 2, (thumb_h + label_h) * 2), "#d9dee2")
        draw = ImageDraw.Draw(sheet)
        for slot, file in enumerate(group):
            image = Image.open(file).convert("RGB")
            image.thumbnail((thumb_w - 12, thumb_h - 12))
            x = (slot % 2) * thumb_w + (thumb_w - image.width) // 2
            y = (slot // 2) * (thumb_h + label_h) + label_h
            sheet.paste(image, (x, y))
            draw.text(((slot % 2) * thumb_w + 10, y - 21), file.stem, fill="#152b38")
        sheet.save(out / f"contact-{group_index // 4 + 1:02d}.png")
    return [str(file) for file in rendered]


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("path")
    parser.add_argument("--render-dir")
    parser.add_argument("--all-pages", action="store_true")
    parser.add_argument("--render-only", action="store_true")
    args = parser.parse_args()
    result = {} if args.render_only else verify_download(args.path, json.load(sys.stdin))
    if args.render_dir:
        result["rendered"] = render_review(args.path, args.render_dir, args.all_pages)
    print(json.dumps(result, ensure_ascii=False))

