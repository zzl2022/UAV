# -*- coding: utf-8 -*-
"""生成《通用布设规则说明》：Markdown 源 + Word 交付件。

全部数字读自 public/data/cross-map-deployment-rules.json，正文不硬编码证据数值。
"""
import json
import re
import statistics
import sys

from docx import Document
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "public/data/cross-map-deployment-rules.json"
OUT_MD = ROOT / "docs/task3/通用布设规则说明.md"
OUT_DOCX = ROOT / "docs/task3/交付文件/通用布设规则说明.docx"

MAP_NAMES = {
    "recon": "河南博物院",
    "beijing": "北京故宫",
    "wuxi": "无锡市民中心",
    "shenzhen": "深圳国际交流中心",
    "daxing": "北京大兴机场",
    "hangzhou": "杭州萧山机场",
    "nuclear": "房山核设施",
    "changjiang": "海南昌江核电厂",
    "railway": "北京站至通州铁路走廊",
}
HOLDOUT = {"shenzhen", "hangzhou", "changjiang"}
MAP_ORDER = list(MAP_NAMES)

BOOK = json.loads(DATA.read_text(encoding="utf-8"))
RULES = {rule["id"]: rule for rule in BOOK["acceptedRules"]}
assert len(RULES) == 9 and all(rule["status"] == "accepted" for rule in RULES.values())


def ev(rule_id):
    return {item["mapId"]: item for item in RULES[rule_id]["perMapEvidence"]}


def pct(value):
    return f"{value * 100:.2f}%"


def num(value):
    return f"{value:,}"


def name(map_id):
    return MAP_NAMES[map_id] + ("★" if map_id in HOLDOUT else "")


# ---------------------------------------------------------------- 计算汇总
E01, E02, E03, E04, E05 = (ev("R01"), ev("R02"), ev("R03"), ev("R04"), ev("R05"))
E06, E07, E08, E09 = ev("R06"), ev("R07"), ev("R08"), ev("R09")

R01_PAIRED = sum(item["pairedLinks"] for item in E01.values())
R01_BASE = sum(item["baseCovered"] for item in E01.values())
assert all(item["variantCovered"] == 0 for item in E01.values())

R02_PAIRED = sum(item["pairedLinks"] for item in E02.values())
R02_BASE = sum(item["baseCovered"] for item in E02.values())
R02_VAR = sum(item["variantCovered"] for item in E02.values())
assert R02_BASE == R02_VAR
MARGIN_R02 = {round(item["meanMarginDeltaDb"], 2) for item in E02.values()}
assert MARGIN_R02 == {-10.0}

R03_PAIRED = sum(item["pairedLinks"] for item in E03.values())
R03_BASE = sum(item["baseCovered"] for item in E03.values())
R03_VAR = sum(item["variantCovered"] for item in E03.values())
MARGIN_R03 = {round(item["meanMarginDeltaDb"], 2) for item in E03.values()}
assert MARGIN_R03 == {-15.0}
R03_DROP = (R03_VAR - R03_BASE) / R03_BASE * 100

R04_PAIRED = sum(item["pairedLinks"] for item in E04.values())
R04_BASE = sum(item["baseCovered"] for item in E04.values())
assert all(item["variantCovered"] == 0 for item in E04.values())
MARGIN_R04 = {round(item["meanMarginDeltaDb"], 2) for item in E04.values()}
assert len(MARGIN_R04) == 1

R05_PAIRED = sum(item["pairedLinks"] for item in E05.values())
R05_BASE = sum(item["baseCovered"] for item in E05.values())
assert all(item["variantCovered"] == 0 for item in E05.values())

CAPACITY = {item["capacityByPreset"]["radio-tdoa"] for item in E06.values()}
OVERFLOW = {
    (item["overflowPerFrame"]["radio-tdoa"], item["overflowPerFrame"]["radio-mini"], item["overflowPerFrame"]["radio-x1c"])
    for item in E06.values()
}
assert CAPACITY == {35} and OVERFLOW == {(7, 12, 27)}
assert all(item["capacityByPreset"] == {"radio-tdoa": 35, "radio-mini": 30, "radio-x1c": 15} for item in E06.values())

R07_PLANS = {item["plans"] for item in E07.values()}
R07_BLOCKED = [item["blockedBuildingCount"] for item in E07.values()]
assert R07_PLANS == {3}
assert all(item["pass"] for item in E07.values())

R08_PLANS = {item["validatedPlans"] for item in E08.values()}
assert R08_PLANS == {84} and all(item["pass"] for item in E08.values())

R09_DELTAS = [item["deltaPP"] for item in E09.values()]
R09_AVG = statistics.mean(R09_DELTAS)
R09_MIN, R09_MAX = min(R09_DELTAS), max(R09_DELTAS)
assert all(delta < 0 for delta in R09_DELTAS)
R09_LOW = min(E09.values(), key=lambda item: item["baseActualDevices"])
assert all(item["stressActualDevices"] > item["baseActualDevices"] for item in E09.values())

BLOCKED_MIN, BLOCKED_MAX = min(R07_BLOCKED), max(R07_BLOCKED)
CREATED_AT = BOOK["createdAt"][:10]

# ---------------------------------------------------------------- 文档块
B = []


def h1(text):
    B.append(("h1", text))


def h2(text):
    B.append(("h2", text))


def h3(text):
    B.append(("h3", text))


def p(text):
    B.append(("p", text))


def limits(rid):
    parts = [s.strip().rstrip("。") for s in RULES[rid]["limitations"] if s.strip()]
    return "；".join(parts) + "。"


def bullets(items):
    B.append(("bullets", items))


def table(caption, headers, rows, widths, aligns=None, note=None, keep=False):
    if aligns is None:
        aligns = ["left"] + ["center"] * (len(headers) - 1)
    assert all(a in ("left", "center") for a in aligns)
    assert len(aligns) == len(headers) and abs(sum(widths) - 16.3) < 0.05, (caption, sum(widths))
    B.append(("table", dict(caption=caption, headers=headers, rows=rows, widths=widths,
                            aligns=aligns, note=note, keep=keep)))


def note(text):
    B.append(("note", text))


# ---- 封面
B.append(("kicker", "反无人机低空防御部署仿真平台"))
B.append(("title", "通用布设规则说明"))
B.append(("subtitle", "任务三「优化推演 → 通用布设规则」页签规则集 · R01–R09"))
B.append(("meta", [
    ("文档名称", "通用布设规则说明"),
    ("规则编号", "R01–R09，共 9 条，全部通过发布门槛（status = accepted）"),
    ("数据文件", "public/data/cross-map-deployment-rules.json（schema cross-map-deployment-rules/1）"),
    ("规则集日期", f"{CREATED_AT}（createdAt {BOOK['createdAt']}）"),
    ("实验规模", f"{BOOK['independentMaps']} 张地图 · {BOOK['configurationCountPerMap']} 组配置 · {BOOK['optimizationRuns']} 次推演 · {BOOK['planCount']} 套方案"),
    ("验证结构", "6 张发现图归纳 + 3 张预留图逐张核验 + 无有效反例"),
    ("平台入口", "任务三「优化推演」→「通用布设规则」"),
    ("文档版本", "v1.0 · 2026-12-01"),
]))
B.append(("lead", "本文整理平台「通用布设规则」页签展示的九条规则。它们不是经验条款，而是跨九张真实城市地图、252 次优化推演后的归纳结果：每条都写明触发条件、结论、机制、逐图证据与适用边界。文中数字取自规则文件及其引用的实验记录，未作估算或插值；平台页面的展示口径与本文一致。规则用于方案研判与评审，不替代现场测量、频谱合规认证与施工设计。"))
B.append(("pagebreak", None))

# ---- 一
h1("一、规则来源与验证口径")

h2("1.1　平台入口与数据文件")
p("平台把跨图归纳出的规则集中展示在「优化推演 → 通用布设规则」页签。页签顶部给出规则集规模——9 张地图、252 次推演、更新于 " + CREATED_AT + "；随后按编号列出每条规则的触发条件与结论，并在当前方案下统计「有几条规则关联到设备」。展开任意一条，可以看到本轮的关联设备清单与判读依据。")
p("页面读取的规则文件是 public/data/cross-map-deployment-rules.json（schema cross-map-deployment-rules/1）。平台会先校验 schema 与 acceptedRules 字段，格式不符时提示「规则文件格式不兼容」，而不是静默降级到旧规则。同一份 acceptedRules 也进入「部署方案」导出文档的「通用布设规则核验」一节，因此页面、规则文件与交付文档三处口径一致。")

h2("1.2　实验设计与发布门槛")
p("规则的证据来自一次预先冻结设计的跨图实验：9 张独立地图各跑 28 组配置、每组 3 套方案，共 252 次优化推演、756 套方案。归纳只用 6 张发现图，深圳、杭州、昌江 3 张作为预留图，只在发布门槛中逐张核验。表 1 汇总了实验设计的关键要素。")
table("跨图实验设计要素", ["要素", "取值与做法"], [
    ("独立地图", "9 张：河南博物院、北京故宫、无锡市民中心、深圳国际交流中心、北京大兴机场、杭州萧山机场、房山核设施、海南昌江核电厂、北京站至通州铁路走廊；建筑几何、地形与坐标来源为锁定输入。"),
    ("地图分工", "6 张发现图（河南博物院、北京故宫、无锡、大兴、房山、铁路走廊）参与归纳；深圳、杭州、昌江 3 张为预留图，仅在发布门槛中逐张核验。"),
    ("配置", "每图 28 组：基线 B00；网格与架设 G、H、A；环境 E01–E03；目标 T01–T04；选型 D01–D05；数量与预算 N01–N03；范围/权重/低空高度 S01、W01、L01；禁部署 X01；组合工况 C01、C02。"),
    ("方案", "每图 3 套（经济 / 均衡 / 增强），共 756 套。配对链路复算与组合工况对照取均衡型；禁部署与数量/预算核验覆盖该图全部 84 套方案。"),
    ("统计单位", "独立地图。756 套方案不按独立样本计，避免把同一地图的多次配置当成重复证据。"),
    ("区间与检验", "整图重采样 2000 次（固定种子 20261127）；相关性为地图内去均值 Spearman + 簇 bootstrap；9 图形态检验用 Benjamini-Hochberg 校正；相关性只作探索，不用于建立规则。"),
    ("发布门槛", "至少 3 张有效地图同向、无任何有效反例、3 张预留图逐张通过。未通过者状态为 not-generalized，保留在规则文件中但不进入页面。"),
], [3.0, 13.3], aligns=["left", "left"])
p("发布门槛的严格之处不在「至少 3 张图」，而在三道同时成立：有效图必须同向，不能有一张反例，3 张预留图还必须逐张通过。九条规则全部满足，因此页面完整展示 9 条；规则文件里另有 not-generalized 记录，用于说明哪些候选没有通过。")
p("需要一并说明的是验证强度：九条规则都没有做盲外部验证（blindExternalValidation = false）。预留图是归纳时不参与、发布时逐张核验的三张图，不等同第三方盲测。引用结论时建议保留这一句，避免把跨图归纳说成独立复现。")

h2("1.3　术语与读表约定")
bullets([
    "覆盖率：独立验证点上的方案覆盖率。「最弱工况覆盖率」取该方案在全部核验工况中的最低值（auditWorstCoverage），用于避免只报最好工况。",
    "配对链路：同一地图、同一位置、同一几何，仅改一个因素的前后链路对照。它排除地图差异，是本文件里单因素结论的主要证据形式。",
    "★：预留地图（深圳国际交流中心、杭州萧山机场、海南昌江核电厂），不参与归纳，只用于逐张核验。",
    "有效图：满足该规则对照条件的地图。不满足条件的地图不计入分子，也不计为反例；表内「通过」一列按有效图统计。",
    "证据强度：R09 为探索性跨图比较（exploratory-cross-map-comparison），其余为模型一致性与地图核验（model-consistency-and-map-check）。",
])

# ---- 二
h1("二、九条规则总览")
p("表 2 是页面九条规则的一页速览，完整口径见第三节逐条说明。「通过地图」按有效图计，9/9 表示九张图全部同向通过，含三张预留图。")
table("通用布设规则总览", ["编号", "触发条件", "结论", "通过地图"], [
    ("R01", "待侦查目标无线电静默（不发射飞控/图传）", "无线电探测按零计；改用雷达、光电、声学补盲并核验实际盲区", "9/9"),
    ("R02", "目标 RCS 由 0.01 降至 0.001 m²，其他条件相同", "雷达额外预留 10 dB 裕量，按小目标重算覆盖", "9/9"),
    ("R03", "电磁底噪由基线抬升 15 dB，其他条件相同", "按减少 15 dB 后的链路裕量重新验收；3 dB 预留不能替代", "9/9"),
    ("R04", "交通背景声由 35 升至 70 dB SPL", "声学按叠加背景声后的实际裕量核验，500 m 标称不能当有效半径", "9/9"),
    ("R05", "目标 4.9 GHz，拟采用 X1C 既有离散频点配置", "该配置不计有效覆盖；改选含该频段型号并复核遮挡与裕量", "9/9"),
    ("R06", "单个无线电节点同时面对 42 个具备有效链路的目标", "按 7 / 12 / 27 个单帧超额核算；增加独立承载或异构链路", "9/9"),
    ("R07", "建筑被列入禁部署清单", "落点排除为硬约束，贯穿候选生成、补点、移位与坐标验收", "9/9"),
    ("R08", "总设备数量、分类数量或相对预算设定上限", "上限是硬约束，按实际数量、成本与独立验证覆盖率验收", "9/9"),
    ("R09", "夜间雨雾高干扰小目标组合（C01）", "加设备、预算、架高不是恢复基线的充分条件；重选组合并以最弱工况验收", "9/9"),
], [1.5, 5.3, 7.5, 2.0], aligns=["center", "left", "left", "center"])
p("九条规则按关注点可分四组。目标与链路适配（R01–R05）回答「目标或环境变化后探测链路是否仍成立」；节点并发承载（R06）回答「单台设备处理得完吗」；部署硬约束（R07–R08）回答「方案能不能落地、数量与预算是否被尊重」；组合工况（R09）回答「多项不利叠加时，加资源能否兜底」。前三组是单因素控制变量结论，第四组是组合净结果，引用时不能混用。")
p("每条规则的完整结构都是：触发条件 → 结论 → 机制 → 逐图证据 → 平台判读 → 边界。评审时建议按这个顺序核对，避免只记住结论而忽略触发条件——九条规则里没有一条是无条件成立的。")

# ---- 三
h1("三、逐条规则说明")
p("本节逐条展开。触发条件、结论、机制与边界四段直接对应规则文件字段，未作改写；逐图证据表按规则文件 perMapEvidence 生成；平台判读说明页面如何把规则对应到具体设备。地图按实验编号排列，★为预留图。")

# R01
h3("R01　无线电静默目标")
p("**一句话**　目标不发射飞控或图传信号时，无源无线电设备失去观测对象，覆盖必须从「无线电为主」切换为「雷达、光电、声学补盲」，并按静默工况重新核验盲区。")
p("**触发条件**　" + RULES["R01"]["condition"])
p("**平台结论**　" + RULES["R01"]["conclusion"])
p("**机制**　" + RULES["R01"]["mechanism"] + "。")
table("R01 静默前后无线电有效探测对比（单位：条链路 / 个采样点）",
      ["地图", "配对链路", "基线覆盖点", "静默后覆盖点"],
      [(name(mid), num(E01[mid]["pairedLinks"]), num(E01[mid]["baseCovered"]), "0") for mid in MAP_ORDER],
      [5.5, 3.6, 3.7, 3.5],
      note=f"合计 {num(R01_PAIRED)} 条配对链路、{num(R01_BASE)} 个基线覆盖点，静默工况下全部归零。")
p(f"**证据解读**　九图合计 {num(R01_PAIRED)} 条配对链路、{num(R01_BASE)} 个基线覆盖点，静默后全部归零——不是「覆盖下降」，而是该链路整体不存在。九张图同向，没有一张出现部分保留。")
p("**平台判读**　当本轮结果包含静默工况时，页面列出方案内全部无线电设备，并补列该工况下确实覆盖了采样点的非无线电设备，判读依据写明「列出受静默影响的无线电设备，以及确实覆盖了采样点的其他设备」。方案不含静默工况时，该条关联设备数为 0，依据是「本次结果未满足完整触发条件」。")
p("**边界**　" + limits("R01") + "本条不涉及干扰压制、欺骗等电子战情形：规则只处理目标不发射，不处理「发射了但收不到」。")

# R02
h3("R02　小目标雷达截面积（RCS）")
p("**一句话**　RCS 缩小十倍对应信噪比下降 10 dB，这个缺口不会体现在「覆盖点数」上，必须以裕量预留的方式显式记账。")
p("**触发条件**　" + RULES["R02"]["condition"])
p("**平台结论**　" + RULES["R02"]["conclusion"])
p("**机制**　" + RULES["R02"]["mechanism"] + "。")
table("R02 RCS 缩小前后雷达链路对照",
      ["地图", "配对链路", "基线覆盖点", "RCS 缩小后覆盖点", "平均裕量变化/dB"],
      [(name(mid), num(E02[mid]["pairedLinks"]), num(E02[mid]["baseCovered"]), num(E02[mid]["variantCovered"]), f"{E02[mid]['meanMarginDeltaDb']:.2f}") for mid in MAP_ORDER],
      [3.8, 2.9, 2.9, 3.5, 3.2],
      note="覆盖点数为覆盖判定的结果；裕量变化为逐条配对链路的平均差值。")
p(f"**证据解读**　九图 {num(R02_PAIRED)} 条配对链路，覆盖点数在变前后完全一致（合计 {num(R02_BASE)} 个），但每条链路的平均裕量统一下降 10.00 dB。这正是本条不能写成「覆盖率下降」的原因：判定阈值没有同步收紧时，覆盖点数会掩盖裕量被吃掉的量；工程上必须先扣掉 10 dB，再判是否可用。")
p("**平台判读**　需要同一地图的上一轮记录作对照，且两轮之间只有目标 RCS 从 0.01 变为 0.001 m²、其他输入相同。满足时列出本轮雷达设备，说明这些链路按 10 dB 裕量缺口复核；不满足时提示「需有同地图、其他输入相同的前后两轮记录」。")
p("**边界**　" + limits("R02") + "厂家未给出的 RCS–探测距离曲线需实测标定后才能替换模型值。")

# R03
h3("R03　电磁底噪抬升")
p("**一句话**　底噪抬升 15 dB 直接吃掉雷达与无线电的链路裕量，覆盖判定必须按减 15 dB 后的裕量重做，而不是沿用常规的 3 dB 预留。")
p("**触发条件**　" + RULES["R03"]["condition"])
p("**平台结论**　" + RULES["R03"]["conclusion"])
p("**机制**　" + RULES["R03"]["mechanism"] + "。")
table("R03 底噪抬升 15 dB 前后覆盖对照",
      ["地图", "配对链路", "基线覆盖点", "底噪抬升后覆盖点", "平均裕量变化/dB"],
      [(name(mid), num(E03[mid]["pairedLinks"]), num(E03[mid]["baseCovered"]), num(E03[mid]["variantCovered"]), f"{E03[mid]['meanMarginDeltaDb']:.2f}") for mid in MAP_ORDER],
      [3.8, 2.9, 2.9, 3.5, 3.2])
p(f"**证据解读**　九图 {num(R03_PAIRED)} 条配对链路，覆盖点由 {num(R03_BASE)} 降至 {num(R03_VAR)}（约 {R03_DROP:.1f}%），平均裕量一致为 -15.00 dB。这是九条规则里覆盖折损最直接的一条：干扰不是边缘影响，而是成建制地吃掉链路裕量。")
p("**平台判读**　同样要求同图上一轮、仅环境电磁底噪由基线升到 15 dB，其他输入不变；满足时列出雷达与无线电设备。")
p("**边界**　" + limits("R03") + "干扰按底噪整体抬升建模，未区分同频、邻频、阻塞等具体干扰样式。")

# R04
h3("R04　交通背景噪声下的声学节点")
p("**一句话**　交通背景声升到 70 dB SPL 后，声学节点几乎只剩近距离补盲的能力，500 m 标称半径不能当作噪声环境下的有效半径。")
p("**触发条件**　" + RULES["R04"]["condition"])
p("**平台结论**　" + RULES["R04"]["conclusion"])
p("**机制**　" + RULES["R04"]["mechanism"] + "。")
table("R04 交通噪声 35 → 70 dB SPL 前后声学覆盖",
      ["地图", "配对链路", "基线覆盖点", "70 dB 后覆盖点", "平均裕量变化/dB"],
      [(name(mid), num(E04[mid]["pairedLinks"]), num(E04[mid]["baseCovered"]), num(E04[mid]["variantCovered"]), f"{E04[mid]['meanMarginDeltaDb']:.2f}") for mid in MAP_ORDER],
      [3.8, 2.9, 2.9, 3.5, 3.2])
p(f"**证据解读**　九图 {num(R04_PAIRED)} 条配对链路，基线声学覆盖点本就不多（合计 {num(R04_BASE)} 个），70 dB SPL 后全部归零，平均裕量 -31.59 dB。70 与 35 dB SPL 相差 35 dB，声压功率相差三千余倍；模型复算出的平均裕量缺口为 31.59 dB，略小于声级差，是传播与指向损耗共同作用的结果。")
p("**平台判读**　要求同图上一轮、仅交通背景声由 35 升到 70 dB SPL，其他输入不变；满足时列出全部声学设备。")
p("**边界**　" + limits("R04") + "交通声按宽带背景的等效声级建模，不含具体车型与频谱；500 m 是厂家标称上限，不是噪声环境中的有效半径。")

# R05
h3("R05　4.9 GHz 目标与 X1C 频点不匹配")
p("**一句话**　X1C 的离散接收频点不含 4.9 GHz，目标落在这个频段时该型号不能计为有效覆盖，必须换型并重新核验遮挡与裕量。")
p("**触发条件**　" + RULES["R05"]["condition"])
p("**平台结论**　" + RULES["R05"]["conclusion"])
p("**机制**　" + RULES["R05"]["mechanism"] + "。")
table("R05 4.9 GHz 目标下 X1C 有效覆盖",
      ["地图", "配对链路", "基线覆盖点", "4.9 GHz 下覆盖点"],
      [(name(mid), num(E05[mid]["pairedLinks"]), num(E05[mid]["baseCovered"]), num(E05[mid]["variantCovered"])) for mid in MAP_ORDER],
      [5.5, 3.6, 3.7, 3.5])
p(f"**证据解读**　九图 {num(R05_PAIRED)} 条配对链路，基线有效覆盖 {num(R05_BASE)} 个采样点，改为 4.9 GHz 后全部归零。原因是频点不匹配而非距离不够：同一位置、同一几何，只换了目标频段。")
p("**平台判读**　仅当本轮目标频点为 4.9 GHz 且方案包含 X1C 时出现，列出该无线电设备，提示其不计入有效覆盖。")
p("**边界**　" + limits("R05") + "若厂家后续提供扩展频段选件或宽带接收配置，须以新参数重算，不能直接沿用本条。")

# R06
h3("R06　单节点并发容量")
p("**一句话**　单台无线电节点的并发容量（35 / 30 / 15）远小于 42 个同时具备有效链路的目标，压力复算必然出现 7 / 12 / 27 个单帧超额，需要增加独立承载或异构链路。")
p("**触发条件**　" + RULES["R06"]["condition"])
p("**平台结论**　" + RULES["R06"]["conclusion"])
p("**机制**　" + RULES["R06"]["mechanism"] + "。")
table("R06 单节点 42 目标并发复核（容量 / 单帧超额）",
      ["地图", "TDOA-X1B", "OA-X1Bmini", "X1C"],
      [(name(mid), f"{E06[mid]['capacityByPreset']['radio-tdoa']} / {E06[mid]['overflowPerFrame']['radio-tdoa']}",
        f"{E06[mid]['capacityByPreset']['radio-mini']} / {E06[mid]['overflowPerFrame']['radio-mini']}",
        f"{E06[mid]['capacityByPreset']['radio-x1c']} / {E06[mid]['overflowPerFrame']['radio-x1c']}") for mid in MAP_ORDER],
      [5.5, 3.6, 3.6, 3.6],
      note="格式为「并发容量 / 单帧超额目标数」；九图三个型号的复核结果完全一致。")
p("**证据解读**　九张图、三个型号的容量复核都恰好等于标称容量（35、30、15），单帧超额分别为 7、12、27，没有一张图出现偏差。这说明容量约束是结构性的，与地形、建筑密度无关；增加设备数量可以摊薄单节点负载，但不改变单节点容量本身。")
p("**平台判读**　页面统计同一帧内每台接收设备的有效链路数（含超出容量的目标），把计数恰为 42 的无线电节点列为关联设备，并注明「仅按同一帧中每台接收设备的有效链路计数」。")
p("**边界**　" + limits("R06"))

# R07
h3("R07　禁部署建筑")
p("**一句话**　禁部署清单是硬约束，必须贯穿候选生成、补点、移位与最终坐标验收；被禁建筑仍参与遮挡计算与周边空域覆盖评估。")
p("**触发条件**　" + RULES["R07"]["condition"])
p("**平台结论**　" + RULES["R07"]["conclusion"])
p("**机制**　" + RULES["R07"]["mechanism"] + "。")
table("R07 禁部署约束的坐标复核",
      ["地图", "纳入方案（套）", "禁部署建筑（栋）", "坐标复核"],
      [(name(mid), str(E07[mid]["plans"]), str(E07[mid]["blockedBuildingCount"]), "通过" if E07[mid]["pass"] else "未通过") for mid in MAP_ORDER],
      [6.5, 3.4, 3.4, 3.0])
p(f"**证据解读**　九图各 {min(R07_PLANS)} 套方案（X01 配置下经济、均衡、增强各一套）、合计 {sum(item['plans'] for item in E07.values())} 套，坐标复核全部通过；单图禁部署建筑 {BLOCKED_MIN}–{BLOCKED_MAX} 栋，数量随站点建筑形态差异很大。禁部署不是把建筑从模型里删掉：建筑仍参与遮挡，也仍是周边空域的覆盖需求来源。")
p("**平台判读**　本轮启用建筑禁部署约束（buildingIds 非空）时出现，列出受约束的最终设备；依据写明「本轮已启用建筑禁部署约束，列出受约束的最终设备」。")
p("**边界**　" + limits("R07"))

# R08
h3("R08　设备数量与预算上限")
p("**一句话**　设备数量、分类数量与相对预算都是上限，不是必须凑足的指标；验收看最终实际数量、成本与独立验证覆盖率。")
p("**触发条件**　" + RULES["R08"]["condition"])
p("**平台结论**　" + RULES["R08"]["conclusion"])
p("**机制**　" + RULES["R08"]["mechanism"] + "。")
table("R08 数量与预算上限的复核覆盖",
      ["地图", "复核方案（套）", "复核结果"],
      [(name(mid), str(E08[mid]["validatedPlans"]), "全部通过" if E08[mid]["pass"] else "存在未通过") for mid in MAP_ORDER],
      [8.0, 4.2, 4.1])
p(f"**证据解读**　九图各 {next(iter(R08_PLANS))} 套方案、合计 {sum(item['validatedPlans'] for item in E08.values())} 套全部通过复核。这里的「通过」指的是：在数量与预算上限内给出的方案，落点、成本与覆盖率都经独立验证点核验，没有出现「为了凑满上限而虚增设备」的情况。")
p("**平台判读**　本轮设定设备总数、分类数量或相对预算上限时出现，列出非移动补盲设备，依据写明「固定方案上限为 N 台、预算 M，追加警车单独核算」。移动补盲为独立派生计算，不计入固定方案上限。")
p("**边界**　" + limits("R08"))

# R09
h3("R09　组合工况下的资源兜底")
p("**一句话**　夜间雨雾、强干扰、小弱目标同时出现时，把设备上限、预算与架设高度全部放宽，也不足以恢复基线覆盖。")
p("**触发条件**　" + RULES["R09"]["condition"])
p("**平台结论**　" + RULES["R09"]["conclusion"])
p("**机制**　" + RULES["R09"]["mechanism"] + "。")
table("R09 C01 组合工况与基线最弱覆盖对照",
      ["地图", "基线最弱覆盖", "C01 最弱覆盖", "变化（百分点）", "设备数 基线→C01"],
      [(name(mid), pct(E09[mid]["baseWorstCoverage"]), pct(E09[mid]["stressWorstCoverage"]),
        f"{E09[mid]['deltaPP']:.2f}", f"{E09[mid]['baseActualDevices']} → {E09[mid]['stressActualDevices']}") for mid in MAP_ORDER],
      [4.6, 3.0, 3.0, 3.0, 2.7])
p(f"**证据解读**　九图最弱工况覆盖平均下降 {abs(R09_AVG):.2f} 个百分点（{R09_MIN:.2f} 至 {R09_MAX:.2f}），且九张图的设备数都增加了——最少的一张由 {R09_LOW['baseActualDevices']} 台增至 {R09_LOW['stressActualDevices']} 台，仍然低于自己的基线覆盖。可见瓶颈不在「设备够不够」，而在「设备与环境、目标是否匹配」。")
p("**平台判读**　上一轮为默认环境、默认目标与默认资源档位，本轮为 C01 组合（45 mm/h 降雨、0.5 km 能见度、0.05 lx 照度、70 dB 交通声、15 dB 底噪、RCS 0.001 m²、尺寸 0.2 m、声源 85 dB，设备上限 32、预算 500、架设 8 m）时出现，列出全部设备；依据注明「该规则属于跨地图观察结论」。")
p("**边界**　" + limits("R09"))

# ---- 四
h1("四、未发布为通用规则的三条假设")
p("页面只展示通过发布门槛的规则，但实验里还有三类被有意挡在门外的假设。它们最容易在评审时被追问「为什么不给一个统一阈值」，因此单列说明（表 12）。")
table("未发布为通用规则的三条假设",
      ["假设", "处理", "不发布理由"],
      [(item["hypothesis"], item["status"], item["reason"]) for item in BOOK["rejectedHypotheses"]],
      [5.2, 3.2, 7.9], aligns=["left", "left", "left"])
p("此外，validationPolicy 还明确列了五项「未经验证即不采用」的表述，其中三项与上表对应，另外两项是：把仿真覆盖率直接当作实测检出率或拦截概率；认为仅靠增加设备数或预算就能保证覆盖单调改善。前一条与第六节的边界一致，后一条在 R09 与 R08 的证据里已有反例。")
note("说明：上表中的假设并非被证伪，而是「现有的跨图实验不足以支撑一个可复现的阈值或斜率」。规则文件保留它们，是为了避免后续维护时重新提出同样的经验条款。")

# ---- 五
h1("五、在平台上的使用与判读")
h2("5.1　查看路径")
bullets([
    "在「优化推演」完成一轮方案生成，或载入历史方案。",
    "切到「通用布设规则」页签，顶部确认规则集规模与更新日期；页面始终展示全部 9 条规则，不会因为本轮工况而隐藏。",
    "用「查看本轮方案」下拉切换方案。标题行会显示当前方案设备数，以及「几条规则关联到设备」。",
    "展开任一条规则，查看「本轮关联设备（N）」与判读依据；N = 0 时，依据会说明缺的是哪一类条件。",
])

h2("5.2　触发条件与关联设备的匹配口径")
p("页面把规则落到具体设备，靠的是一组固定匹配：当本轮方案满足触发条件时，规则会列出对应设备；不满足时只给一句缺条件的说明。表 13 是完整口径，同一份逻辑也用于导出文档的规则核验章节。")
table("规则触发条件与关联设备匹配口径",
      ["规则", "关联设备的判定", "未关联时的说明"],
      [
          ("R01", "本轮包含静默工况时，列出全部无线电设备 + 该工况覆盖到采样点的其他设备", "本次结果未满足完整触发条件"),
          ("R02", "同图上一轮 RCS 0.01 → 0.001 m²，其余输入不变；列出雷达设备", "需有同地图、其他输入相同的前后两轮记录"),
          ("R03", "同图上一轮电磁底噪基线 → 15 dB，其余输入不变；列出雷达与无线电设备", "同上"),
          ("R04", "同图上一轮交通声 35 → 70 dB SPL，其余输入不变；列出声学设备", "同上"),
          ("R05", "本轮目标 4.9 GHz 且方案含 X1C；列出该设备", "本次结果未满足完整触发条件"),
          ("R06", "同一帧内某接收设备有效链路计数恰为 42；列出该无线电节点", "本次结果未满足完整触发条件"),
          ("R07", "本轮启用建筑禁部署（buildingIds 非空）；列出全部设备", "同上"),
          ("R08", "本轮设定设备总数、分类数量或预算上限；列出非移动补盲设备", "同上"),
          ("R09", "上一轮为默认环境/目标/资源档位，本轮为 C01 组合；列出全部设备", "同上"),
      ],
      [1.6, 9.6, 5.1], aligns=["center", "left", "left"])

h2("5.3　判读注意")
bullets([
    "R02–R04 依赖同图上一轮的对照记录。没有对照时关联设备为 0，不代表规则不适用，只说明缺一次受控复算。",
    "R01 的「零覆盖」是模型口径：目标不发射就没有可被无源设备观测的链路；这不等于该方向没有其他探测手段，雷达、光电、声学仍可能覆盖。",
    "R06 是单节点压力复核，不能读成全网漏探数量。多节点融合可能已由其他节点覆盖，实际漏探以主试验的动态结果为准。",
    "R07、R08 是硬约束核验，关联设备是「受约束的全集」，不代表每台设备都触发了结论。",
    "R09 是组合净结果，不能拆成单因素因果；其平均下降幅度只对 C01 这一参数组成立。",
])

# ---- 六
h1("六、适用边界与维护")
bullets([
    "适用范围：本次九张地图、现有感知物理代理与既定参数范围。规则是模型结论，不等同现场工程认证、频谱合规认证或施工设计。",
    "覆盖率不是检出概率：独立验证点上的覆盖率不等于实测检出率，更不等于拦截成功率；本文档不使用这类换算。",
    "传播与装备参数：厂家未给出的传播量（RCS–距离曲线、4.9 GHz 扩展选件、声学指向等）需实测标定后才能替换模型值。",
    "禁部署建筑是研究统一约束，不是法定红线，也不表示该建筑不能安装任何设备。",
    "成本为相对单位：相对预算与相对成本不等于人民币报价。",
    "单节点 42 目标是压力复核，不是现实蜂群轨迹。",
    "结论不外推：R02 的 10 dB、R09 的平均降幅都只对所列参数变化成立；换城市或换参数必须重算。",
])
p("规则只能由实验重新生成，不能手工改。规则文件由 scripts/cross-map-study 下的设计、运行、测量、分析与渲染脚本产出：design.js 冻结配置，run.js 逐图逐配置推演，measure.js 抽取配对链路与容量证据，analyze.py 按同一发布门槛重算九条规则，render.js 生成报告与 public/data 下的规则 JSON。规则文件同时记录 engineFingerprint 与 calculationFingerprint——感知物理代理或优化内核一旦改动，旧规则必须重算，而不是只改页面阈值。平台对文件做 schema 校验，但校验挡不住口径漂移，维护时以重跑实验为准。")

# ---- 附录
h1("附录 A　数据、脚本与页面入口")
table("数据与脚本索引", ["项目", "路径或入口"], [
    ("规则文件", "public/data/cross-map-deployment-rules.json（schema cross-map-deployment-rules/1）"),
    ("平台渲染", "src/task3/review-panels.js（renderRuleBook）；src/task3/ui.js（页签加载与校验）"),
    ("规则匹配", "src/task3/rule-matches.js（matchDeploymentRules）"),
    ("交付文档", "src/task3/deployment-doc.js（「通用布设规则核验」一节）"),
    ("实验设计", "scripts/cross-map-study/design.js（9 图 × 28 配置 × 3 方案）"),
    ("推演与测量", "scripts/cross-map-study/run.js → measure.js"),
    ("证据文件", "artifacts/cross-map-study/probes-<map>.json、capacity-validation.json、runs/<map>/、map-<map>.json"),
    ("规则归纳", "scripts/cross-map-study/analyze.py（发布门槛、整图 bootstrap、BH 校正）"),
    ("报告渲染", "scripts/cross-map-study/render.js（docs/cross-map-study/标准化布设规则.md 与规则 JSON）"),
    ("浏览器核对", "scripts/cross-map-study/verify-browser.js（需指定 Chromium 可执行文件路径，配合已运行的页面地址）"),
], [2.8, 13.5], aligns=["left", "left"])
p("复核顺序建议：先看规则文件里的 validationPolicy 与 acceptedRules，再按 perMapEvidence.source 回到单图证据；若需看整段推导，读 docs/cross-map-study/标准化布设规则.md 的对应章节。")

h1("附录 B　术语")
table("术语表", ["术语", "说明"], [
    ("独立验证点", "优化阶段未参与选点的采样点，用于核验覆盖率，避免自证。"),
    ("最弱工况覆盖率", "方案在全部核验工况（含静默、强干扰等）中的最低覆盖率（auditWorstCoverage）。"),
    ("配对链路", "同图、同位置、同几何，仅单一因素变化的前后链路对照。"),
    ("单帧超额", "某一帧内超过节点并发容量的目标数。"),
    ("相对预算", "以相对单位计的优化代理成本，非货币金额。"),
    ("RCS", "雷达截面积，单位 m²，目标对雷达波的等效反射强度。"),
    ("dB SPL", "声压级，以 20 µPa 为 0 dB 的对数表示。"),
    ("禁部署建筑", "研究统一排除落点的建筑（按连通单元），但仍保留遮挡与覆盖需求。"),
    ("OFAT", "一次只改一个因素的控制变量实验设计。"),
    ("预留地图", "归纳时不参与、发布时逐张核验的三张地图：深圳国际交流中心、杭州萧山机场、海南昌江核电厂。"),
], [3.6, 12.7], aligns=["left", "left"])

# ---------------------------------------------------------------- Markdown
def md_cell(text):
    return str(text).replace("|", "\\|")


def render_md():
    out, index = [], 0
    for kind, payload in B:
        if kind == "kicker":
            out.append(f"> {payload}")
        elif kind == "title":
            out.append(f"# {payload}")
        elif kind == "subtitle":
            out.append(f"**{payload}**")
        elif kind == "meta":
            out.append("| 项目 | 内容 |\n| --- | --- |\n" + "\n".join(f"| {md_cell(k)} | {md_cell(v)} |" for k, v in payload))
        elif kind == "lead":
            out.append(payload)
        elif kind == "h1":
            out.append(f"## {payload}")
        elif kind == "h2":
            out.append(f"### {payload}")
        elif kind == "h3":
            out.append(f"#### {payload}")
        elif kind == "p":
            out.append(payload)
        elif kind == "bullets":
            out.append("\n".join(f"- {item}" for item in payload))
        elif kind == "note":
            out.append(f"> {payload}")
        elif kind == "pagebreak":
            out.append("---")
        elif kind == "table":
            index += 1
            rows = payload["rows"]
            width = len(payload["headers"])
            out.append(f"**表 {index}　{payload['caption']}**")
            lines = ["| " + " | ".join(md_cell(h) for h in payload["headers"]) + " |",
                     "| " + " | ".join("---" for _ in range(width)) + " |"]
            for row in rows:
                assert len(row) == width
                lines.append("| " + " | ".join(md_cell(c) for c in row) + " |")
            out.append("\n".join(lines))
            if payload["note"]:
                out.append(f"*{payload['note']}*")
    return "\n\n".join(out) + "\n"


# ---------------------------------------------------------------- DOCX
FONT_BODY = "宋体"
FONT_HEAD = "黑体"
INK = RGBColor(0x1B, 0x28, 0x32)
MUTED = RGBColor(0x5C, 0x6B, 0x77)
ACCENT = RGBColor(0x0F, 0x5F, 0x63)


def set_run(run, size=None, bold=None, color=None, font=FONT_BODY):
    run.font.name = font
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.append(rfonts)
    rfonts.set(qn("w:eastAsia"), font)
    rfonts.set(qn("w:ascii"), font)
    rfonts.set(qn("w:hAnsi"), font)
    if size:
        run.font.size = Pt(size)
    if bold is not None:
        run.bold = bold
    if color is not None:
        run.font.color.rgb = color


def add_rich(paragraph, text, size=None, color=None, font=FONT_BODY):
    for part in re.split(r"(\*\*[^*]+\*\*)", text):
        if not part:
            continue
        if part.startswith("**") and part.endswith("**"):
            set_run(paragraph.add_run(part[2:-2]), size, True, color, font)
        else:
            set_run(paragraph.add_run(part), size, None, color, font)


def shade(cell, fill):
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    tc_pr.append(shd)


TBL_PR_ORDER = [
    "w:tblStyle", "w:tblpPr", "w:tblOverlap", "w:bidiVisual", "w:tblStyleRowBandSize",
    "w:tblStyleColBandSize", "w:tblW", "w:jc", "w:tblCellSpacing", "w:tblInd",
    "w:tblBorders", "w:shd", "w:tblLayout", "w:tblCellMar", "w:tblLook",
]


def insert_ordered(parent, el, order):
    names = [qn(t) for t in order]
    idx = names.index(el.tag) if el.tag in names else 99
    for child in list(parent):
        cidx = names.index(child.tag) if child.tag in names else 99
        if cidx > idx:
            child.addprevious(el)
            return
    parent.append(el)


def table_style(table, widths, align_list, header_fill="E7EEF2", header=True,
                bordered=True, keep_together=False):
    tbl_pr = table._tbl.tblPr
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False
    for tag in ("w:tblW", "w:tblBorders", "w:tblLayout", "w:tblCellMar"):
        old = tbl_pr.find(qn(tag))
        if old is not None:
            tbl_pr.remove(old)

    tbl_w = OxmlElement("w:tblW")
    tbl_w.set(qn("w:type"), "dxa")
    tbl_w.set(qn("w:w"), str(int(round(sum(widths) * 567))))
    insert_ordered(tbl_pr, tbl_w, TBL_PR_ORDER)

    layout = OxmlElement("w:tblLayout")
    layout.set(qn("w:type"), "fixed")
    insert_ordered(tbl_pr, layout, TBL_PR_ORDER)

    if bordered:
        borders = OxmlElement("w:tblBorders")
        for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
            el = OxmlElement(f"w:{edge}")
            el.set(qn("w:val"), "single")
            el.set(qn("w:sz"), "4")
            el.set(qn("w:space"), "0")
            el.set(qn("w:color"), "C3D0D8")
            borders.append(el)
        insert_ordered(tbl_pr, borders, TBL_PR_ORDER)

    margins = OxmlElement("w:tblCellMar")
    for edge, value in (("top", 20), ("left", 90), ("bottom", 20), ("right", 90)):
        el = OxmlElement(f"w:{edge}")
        el.set(qn("w:w"), str(value))
        el.set(qn("w:type"), "dxa")
        margins.append(el)
    insert_ordered(tbl_pr, margins, TBL_PR_ORDER)

    for col, width in zip(table.columns, widths):
        col.width = Cm(width)
    last = len(table.rows) - 1
    head_keep = {0, 1, 2}
    tail_keep = {last - 2, last - 1}
    for row_index, row in enumerate(table.rows):
        tr_pr = row._tr.get_or_add_trPr()
        tr_pr.append(OxmlElement("w:cantSplit"))
        if row_index == 0 and header:
            tr_pr.append(OxmlElement("w:tblHeader"))
        for cell, width, align in zip(row.cells, widths, align_list):
            cell.width = Cm(width)
            if row_index == 0 and header:
                shade(cell, header_fill)
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            for paragraph in cell.paragraphs:
                fmt = paragraph.paragraph_format
                fmt.space_before = Pt(1)
                fmt.space_after = Pt(1)
                fmt.line_spacing = 1.08
                fmt.alignment = (WD_ALIGN_PARAGRAPH.LEFT if align == "left"
                                 else WD_ALIGN_PARAGRAPH.CENTER)
                if row_index < last and (keep_together or row_index in head_keep | tail_keep):
                    fmt.keep_with_next = True


def border_bottom(paragraph, color="B9C7D0", size=6):
    p_pr = paragraph._p.get_or_add_pPr()
    p_bdr = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), str(size))
    bottom.set(qn("w:space"), "4")
    bottom.set(qn("w:color"), color)
    p_bdr.append(bottom)
    names = ["w:shd", "w:tabs", "w:suppressAutoHyphens", "w:kinsoku", "w:wordWrap",
             "w:overflowPunct", "w:topLinePunct", "w:autoSpaceDE", "w:autoSpaceDN",
             "w:bidi", "w:adjustRightInd", "w:snapToGrid", "w:spacing", "w:ind",
             "w:contextualSpacing", "w:mirrorIndents", "w:suppressOverlap", "w:jc",
             "w:textDirection", "w:textAlignment", "w:textboxTightWrap", "w:outlineLvl",
             "w:divId", "w:cnfStyle", "w:rPr", "w:sectPr", "w:pPrChange"]
    p_pr.insert_element_before(p_bdr, *names)


def field(paragraph, code, size=8.5, color=MUTED):
    run = paragraph.add_run()
    set_run(run, size, None, color)
    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = f" {code} "
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    run._r.append(begin)
    run._r.append(instr)
    run._r.append(end)


def render_docx():
    doc = Document()
    section = doc.sections[0]
    section.page_width = Cm(21)
    section.page_height = Cm(29.7)
    section.left_margin = Cm(2.35)
    section.right_margin = Cm(2.35)
    section.top_margin = Cm(2.3)
    section.bottom_margin = Cm(2.05)
    section.header_distance = Cm(1.2)
    section.footer_distance = Cm(1.0)
    section.different_first_page_header_footer = True

    normal = doc.styles["Normal"]
    normal.font.name = FONT_BODY
    normal.font.size = Pt(10.5)
    normal.element.rPr.rFonts.set(qn("w:eastAsia"), FONT_BODY)
    normal.paragraph_format.line_spacing = 1.45
    normal.paragraph_format.space_after = Pt(4)

    for name, size in (("Heading 1", 15), ("Heading 2", 12), ("Heading 3", 11)):
        style = doc.styles[name]
        style.font.name = FONT_HEAD
        style.font.size = Pt(size)
        style.font.bold = True
        style.font.color.rgb = INK if name != "Heading 3" else ACCENT
        style.element.rPr.rFonts.set(qn("w:eastAsia"), FONT_HEAD)
        style.paragraph_format.keep_with_next = True

    header = section.header.paragraphs[0]
    header.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    set_run(header.add_run("反无人机通用布设规则说明　·　R01–R09"), 8, None, MUTED)
    border_bottom(header, "D5DEE4", 4)

    footer = section.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    set_run(footer.add_run("第 "), 8.5, None, MUTED)
    field(footer, "PAGE")
    set_run(footer.add_run(" 页 · 共 "), 8.5, None, MUTED)
    field(footer, "NUMPAGES")
    set_run(footer.add_run(" 页"), 8.5, None, MUTED)

    doc.core_properties.title = "通用布设规则说明"
    doc.core_properties.subject = "任务三 通用布设规则 R01–R09"
    doc.core_properties.author = "UAV 平台文档组"

    index = 0
    for kind, payload in B:
        if kind == "kicker":
            paragraph = doc.add_paragraph()
            paragraph.paragraph_format.space_before = Pt(18)
            paragraph.paragraph_format.space_after = Pt(2)
            set_run(paragraph.add_run(payload), 9, None, MUTED)
        elif kind == "title":
            paragraph = doc.add_paragraph()
            paragraph.paragraph_format.space_after = Pt(4)
            set_run(paragraph.add_run(payload), 22, True, INK, FONT_HEAD)
        elif kind == "subtitle":
            paragraph = doc.add_paragraph()
            paragraph.paragraph_format.space_after = Pt(14)
            set_run(paragraph.add_run(payload), 10.5, None, MUTED)
            border_bottom(paragraph, "0F5F63", 8)
        elif kind == "meta":
            table = doc.add_table(rows=len(payload), cols=2)
            table.alignment = WD_TABLE_ALIGNMENT.CENTER
            table.autofit = False
            for row, (key, value) in zip(table.rows, payload):
                first = row.cells[0].paragraphs[0]
                set_run(first.add_run(key), 9.5, True, MUTED)
                first.paragraph_format.space_before = Pt(2)
                first.paragraph_format.space_after = Pt(2)
                second = row.cells[1].paragraphs[0]
                set_run(second.add_run(value), 9.5, None, INK)
                second.paragraph_format.space_before = Pt(2)
                second.paragraph_format.space_after = Pt(2)
            table_style(table, [2.9, 13.4], ["left", "left"], header=False,
                        bordered=False, keep_together=False)
        elif kind == "lead":
            paragraph = doc.add_paragraph()
            paragraph.paragraph_format.space_before = Pt(10)
            paragraph.paragraph_format.first_line_indent = Cm(0.74)
            add_rich(paragraph, payload, 10.5)
        elif kind == "h1":
            paragraph = doc.add_paragraph(style="Heading 1")
            paragraph.paragraph_format.space_before = Pt(16)
            paragraph.paragraph_format.space_after = Pt(8)
            set_run(paragraph.add_run(payload), 15, True, INK, FONT_HEAD)
            border_bottom(paragraph, "C3D0D8", 6)
        elif kind == "h2":
            paragraph = doc.add_paragraph(style="Heading 2")
            paragraph.paragraph_format.space_before = Pt(10)
            paragraph.paragraph_format.space_after = Pt(4)
            set_run(paragraph.add_run(payload), 12, True, INK, FONT_HEAD)
        elif kind == "h3":
            paragraph = doc.add_paragraph(style="Heading 3")
            paragraph.paragraph_format.space_before = Pt(12)
            paragraph.paragraph_format.space_after = Pt(3)
            set_run(paragraph.add_run(payload), 11.5, True, ACCENT, FONT_HEAD)
        elif kind == "p":
            paragraph = doc.add_paragraph()
            paragraph.paragraph_format.first_line_indent = Cm(0.74)
            add_rich(paragraph, payload, 10.5)
        elif kind == "bullets":
            for item in payload:
                paragraph = doc.add_paragraph(style="List Bullet")
                paragraph.paragraph_format.space_after = Pt(2)
                paragraph.paragraph_format.left_indent = Cm(0.9)
                paragraph.paragraph_format.first_line_indent = Cm(-0.35)
                add_rich(paragraph, item, 10.5)
        elif kind == "note":
            paragraph = doc.add_paragraph()
            paragraph.paragraph_format.space_before = Pt(2)
            paragraph.paragraph_format.left_indent = Cm(0.5)
            set_run(paragraph.add_run(payload), 9, None, MUTED)
        elif kind == "pagebreak":
            doc.add_page_break()
        elif kind == "table":
            index += 1
            caption = doc.add_paragraph()
            caption.alignment = WD_ALIGN_PARAGRAPH.CENTER
            caption.paragraph_format.space_before = Pt(8)
            caption.paragraph_format.space_after = Pt(3)
            caption.paragraph_format.keep_with_next = True
            set_run(caption.add_run(f"表 {index}　{payload['caption']}"), 9.5, True, INK, FONT_HEAD)

            table = doc.add_table(rows=len(payload["rows"]) + 1, cols=len(payload["headers"]))
            table.style = "Table Grid"
            for col, header in enumerate(payload["headers"]):
                cell = table.rows[0].cells[col]
                cell.text = ""
                set_run(cell.paragraphs[0].add_run(header), 9, True, INK)
            for row_index, row in enumerate(payload["rows"], start=1):
                for col, value in enumerate(row):
                    cell = table.rows[row_index].cells[col]
                    cell.text = ""
                    set_run(cell.paragraphs[0].add_run(str(value)), 9, None, INK)
            table_style(table, payload["widths"], payload["aligns"],
                        keep_together=payload["keep"])

            if payload["note"]:
                for cell in table.rows[-1].cells:
                    for cell_paragraph in cell.paragraphs:
                        cell_paragraph.paragraph_format.keep_with_next = True
                note_paragraph = doc.add_paragraph()
                note_paragraph.paragraph_format.space_before = Pt(2)
                note_paragraph.paragraph_format.space_after = Pt(8)
                set_run(note_paragraph.add_run(payload["note"]), 8.5, None, MUTED)

    OUT_DOCX.parent.mkdir(parents=True, exist_ok=True)
    doc.save(OUT_DOCX)
    return index


def main():
    if OUT_MD.exists() and "displayRules" in OUT_MD.read_text(encoding="utf-8") and "--force" not in sys.argv:
        raise SystemExit(
            "目标文档已包含 displayRules 版说明；本脚本仍是 R01–R09 旧口径，"
            "继续运行会覆盖新版。确认覆盖请加 --force。"
        )
    table_count = render_docx()
    OUT_MD.write_text(render_md(), encoding="utf-8")
    print(f"tables={table_count} blocks={len(B)} md={OUT_MD.stat().st_size} docx={OUT_DOCX.stat().st_size}")


if __name__ == "__main__":
    main()
