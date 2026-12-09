"""浏览器下载后核验完整版 v3：封面、目录、分章、逐台表和车辆章节。"""
import json
import re
import sys

import pymupdf


def compact(value):
    return re.sub(r"\s+", "", value or "")


def verify(path, expected):
    with pymupdf.open(path) as document:
        pages = document.page_count
        toc = document.get_toc()
        page_text = [page.get_text(sort=True) for page in document]
        joined = compact("".join(page_text))
        image_count = sum(len(page.get_image_info()) for page in document)
        cover = compact(page_text[0]) if page_text else ""
        if re.search(r"第\d+页", cover):
            raise AssertionError("封面不应显示页码")
        if "详细版" not in cover:
            raise AssertionError("封面缺少详细版标识")
        if "报告编号" in cover:
            raise AssertionError("封面不应显示报告编号")

    if pages < 3:
        raise AssertionError("完整版至少应包含封面、目录和正文")
    if "区域反无装备优化部署方案" not in joined:
        raise AssertionError("缺少封面主标题")
    for text in ("目录", "1.1.1　部署方案概述", "1.1.2　场景俯视图", "1.1.3　装备清单"):
        if compact(text) not in joined:
            raise AssertionError("缺少正文结构：" + text)
    if "对应赛题任务三" in joined:
        raise AssertionError("完整版不应包含部署方案概述第二段")
    if "布设于" not in joined or "采用" not in joined or "方式" not in joined:
        raise AssertionError("缺少逐台布设段落")
    if "设备位于场景局部坐标" not in joined and "设备平面坐标未记录" not in joined:
        raise AssertionError("缺少逐台平面坐标")
    if "传感器高程" not in joined:
        raise AssertionError("缺少逐台传感器高程")
    if "核心中心位于" not in joined:
        raise AssertionError("缺少核心中心坐标")
    if "编号" not in joined or "距核心（m）" not in joined:
        raise AssertionError("缺少精简版附件装备表")
    # 正文逐台表使用 S01… 设备编号，不是内部 deviceId；按数量逐个核对。
    # PDF 表格文本会把相邻单元格连在一起，不能对编号后缀加数字边界断言。
    for index in range(1, len(expected.get("deviceIds") or []) + 1):
        code = f"S{index:02d}"
        if code not in joined:
            raise AssertionError("缺少设备编号：" + code)
    levels = {level for level, _title, _page in toc}
    if not {1, 2, 3}.issubset(levels):
        raise AssertionError(f"目录应包含章/节/装备类型三级书签，实际层级：{sorted(levels)}")
    if image_count < 1 + len(expected.get("selectedPlanIds") or []):
        raise AssertionError("缺少封面或分章俯视图")
    if "警车部署与排程" in joined and "车辆部署清单" not in joined:
        raise AssertionError("警车章节缺少车辆部署清单")
    return {
        "pages": pages,
        "images": image_count,
        "tocEntries": len(toc),
        "textLength": len(joined),
        "chapters": sum(1 for level, _title, _page in toc if level == 1),
    }


if __name__ == "__main__":
    payload = json.load(sys.stdin)
    print(json.dumps(verify(payload["path"], payload), ensure_ascii=False))
