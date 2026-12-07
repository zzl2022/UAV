"""正式模板的有序章节与块白名单。正文与数据来源相互独立。"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Block:
    id: str
    kind: str
    action: str
    source: str
    required: bool = True
    repeatBy: str | None = None
    numbering: str | None = None


def paragraph(key, static=False):
    return Block(key, "paragraph", "keep" if static else "replace", "static" if static else "run")


def table(key, source="run", repeat=None):
    return Block(key, "table", "repeat" if repeat else "generate", source, repeatBy=repeat, numbering="表")


def figure(key, source):
    return Block(key, "figure", "generate", source, numbering="图")


def device_evidence():
    return Block("deviceEvidence", "deviceEvidence", "repeat", "deviceEvidence",
                 repeatBy="representativeDevices", numbering="图")


def platform_views():
    return Block("platformViews", "platformViews", "repeat", "platformViews",
                 repeatBy="platformPanels", numbering="图")


SCENE = figure("sceneView", "scene")
DEVICE = figure("deviceView", "equipment")
DEVICE_EVIDENCE = device_evidence()
PLATFORM_VIEWS = platform_views()
COVER = figure("coverageChart", "run")
TRANSFER = figure("transferChart", "static")
SCENE_TABLE = table("scene", "scene")
COMPARE = table("comparison", repeat="planComparison")
RULES = table("rules", repeat="rules")
METRICS = table("summary")
ARCH = table("architecture", "static")

FULL = (
    ("第1章 三维地理环境快速仿真建模", (paragraph("geography", True), SCENE_TABLE, SCENE, paragraph("spatialBasis", True))),
    ("第2章 多元感知装备能力特性建模", (paragraph("sensors", True), paragraph("observations", True), table("equipment", "equipment", "equipment"), DEVICE_EVIDENCE)),
    ("第3章 最优装备全域无死角覆盖快速优化", (paragraph("scope"), table("settings"), COMPARE,
        table("coverage", repeat="conditions"), COVER, paragraph("metricBasis", True), table("assessment"), paragraph("limits", True))),
    ("第4章 跨场景快速迁移与通用部署方法构建", (paragraph("migration"), TRANSFER, RULES)),
    ("第5章 平台总体方案与平台架构", (paragraph("architectureText", True), ARCH, PLATFORM_VIEWS, paragraph("identity", True))),
    ("第6章 平台工程化实现与部署方案 PDF 生成机制", (paragraph("pipeline", True), table("delivery"), paragraph("publish", True))),
    ("第7章 结论与展望", (paragraph("conclusion"), METRICS)),
    ("附录A 全项目汇报资料文件清单", (paragraph("inventoryText"), table("inventory", "projectSnapshot", "files"))),
    ("附录B 术语与指标口径表", (table("terms", "static"),)),
    ("附录C 复现与交付说明", (paragraph("reproduce", True), table("reproduction"))),
)
# 精简版正文由 brief_content.py 独立生成；这里只登记实际章节供 PDF 书签与页码核验。
BRIEF = (
    ("一、部署方案概述", ()),
    ("二、装备部署详情", ()),
    ("三、关键点位展示", ()),
    ("四、方案可行性分析", ()),
    ("附录1: 装备部署位置清单", ()),
)

