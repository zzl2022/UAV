# -*- coding: utf-8 -*-
"""精简版正式入口使用独立五部分正文；旧 build_brief 仅供未版本化调用方。

build_brief 为原有未版本化的文档调用方保留。"""
import math

TEMPLATE_VERSION = "brief-v2.0"


def formal_document(context, toc=None):
    from .formal import render
    from .manifest import BRIEF
    return render(context, BRIEF)

from docx.shared import Cm, Pt

from .builder import BODY, CENTER, HEI, LEFT, SONG, BriefDoc

FIG_KEY = "keySites"
FIG_COVERAGE = "coverage"
TABLE1_WIDTHS = [4.1, 2.9, 1.5, 3.2, 5.5]
TABLE2_WIDTHS = [7.4, 3.2, 3.2, 3.4]
TABLE3_WIDTHS = [0.95, 1.5, 1.05, 3.2]
TABLE4_WIDTHS = [5.2, 3.1, 3.1, 3.1]
TABLE5_WIDTHS = [1.9, 2.1, 3.2, 2.7, 2.7, 2.7, 1.9]
TABLE6_WIDTHS = [1.2, 4.2, 1.5, 1.6, 2.2, 2.3, 2.3, 1.9]
KEY_SITE_COUNT = 8


def _pct(v):
    return f"{v:.1f}"


def _num(v, nd=0):
    return f"{v:.{nd}f}" if nd else f"{v:.0f}"


def _site_label(ctx):
    name = ctx["scene"]["name"]
    return name


def _pick_key_sites(ctx, limit=KEY_SITE_COUNT):
    devices = ctx["devices"]
    picked = []
    pool = sorted(devices, key=lambda d: d["distance"])

    def take(d):
        if d["code"] not in [p["code"] for p in picked]:
            picked.append(d)

    fixed = [d for d in pool if not d["mobile"]]
    mobile = [d for d in pool if d["mobile"]]
    if fixed:
        take(fixed[0])
    if mobile:
        take(mobile[0])
    for key in ctx["types"]:
        cand = [d for d in pool if d["type"] == key]
        if cand:
            take(cand[0])
    while len(picked) < limit:
        rest = [d for d in devices if d["code"] not in [p["code"] for p in picked]]
        if not rest:
            break
        best, best_score = None, -1.0
        for d in rest:
            ang = math.atan2(d["east"], d["north"])
            spread = min(abs((ang - math.atan2(p["east"], p["north"]) + math.pi) % (2 * math.pi) - math.pi)
                         for p in picked)
            score = spread * 100 + min(d["distance"], 6000) / 6000.0
            if score > best_score:
                best, best_score = d, score
        take(best)
    return picked[:limit]


def _resolve_key_sites(ctx):
    """payload 指定了关键点位就按指定顺序使用，否则按"每型最近点 + 方位铺开"自动选。"""
    declared = ctx["keySites"]
    if declared:
        picked = []
        for item in declared:
            code = item if isinstance(item, str) else item.get("code")
            device = next((d for d in ctx["devices"] if d["code"] == code), None)
            if device is None:
                continue
            if isinstance(item, dict) and item.get("roleNote"):
                device = dict(device, roleNote=item["roleNote"])
            picked.append(device)
        if picked:
            return picked
    return _pick_key_sites(ctx)


def _role_note(ctx, device):
    if device.get("roleNote"):
        return device["roleNote"]
    dist = device["distance"]
    if device["mobile"]:
        if dist < 600:
            return f"核心{device['direction']}侧，机动补盲"
        return f"{device['direction']}方向，机动补盲"
    nearest_fixed = min((d for d in ctx["devices"] if not d["mobile"]),
                        key=lambda d: d["distance"], default=None)
    if nearest_fixed is not None and nearest_fixed["code"] == device["code"]:
        return f"核心{device['direction']}侧，最近固定站"
    band = ("近距" if dist <= 1000 else "中距" if dist <= 2000 else "外围")
    if device["type"] == "acoustic":
        return f"核心{device['direction']}侧，近距声学" if dist <= 1200 else f"{device['direction']}方向，声学补盲"
    if device["type"] == "radio":
        tail = "无线电测向" if band != "外围" else "测向交叉"
        return f"核心{device['direction']}侧，{tail}" if band == "近距" else f"{device['direction']}方向，{tail}"
    tail = {"近距": "近距覆盖", "中距": "中距覆盖", "外围": "早期预警"}[band]
    if band == "外围":
        return f"{device['direction']}外围，{tail}"
    return f"核心{device['direction']}侧，{tail}" if band == "近距" else f"{device['direction']}方向，{tail}"


def _text(ctx, key, fallback):
    override = ctx["narrative"].get(key)
    return override if override else fallback


def _legacy_key_sites(doc, ctx, stats, core_m, figure_provider):
    codes = f"S01至S{stats['total']:02d}"
    key_sites = _resolve_key_sites(ctx)
    d5 = (f"点位按{codes}编号，与图中标注一致。图中绿色为固定站，橙色为警车车载站，红色为不宜架设装备的建筑，"
          f"蓝圈为{_km(core_m)}公里统计边界；为便于查看，图上只标出{len(key_sites)}处关键点位，其余仍以圆点示出。"
          "选址优先占用圈内制高点与路口，使核心建筑在各个方向都有两台以上设备可见；圈外点位沿主要来向布置，用于提前发现。")
    doc.para(_text(ctx, "s3p1", d5))

    fig1 = figure_provider(FIG_KEY)
    lc, rc = doc.side_by_side(10.4, 6.8)
    doc.cell_picture(lc, fig1, 10.2)
    doc.cell_caption(lc, "图1  全部点位分布与关键点位标注")
    key_rows = [["点位", "型号", "距核心", "作用"]]
    for d in key_sites:
        key_rows.append([d["code"], d["shortModel"], _num(d["distance"]), _role_note(ctx, d)])
    doc.cell_table(rc, key_rows, TABLE3_WIDTHS, size=8.5,
                   aligns=[CENTER, CENTER, CENTER, LEFT], margins=(0.06, 0.06, 0.04, 0.04))
    for p in list(rc.paragraphs):  # 去掉单元格里的空段落，使表格与图顶对齐
        if not p.text:
            p._element.getparent().remove(p._element)
    doc.cell_caption(rc, "表3  关键点位及作用（距核心，米）")

    focus = key_sites[0] if key_sites else ctx["devices"][0]
    focus = ctx["raw"].get("coverageDevice") or focus
    if isinstance(focus, str):
        focus = next((d for d in ctx["devices"] if d["code"] == focus), key_sites[0])
    # 图2 的单站必须与正文、图题是同一台设备，否则会出现"图题 S06、图上 S01"的错位
    if isinstance(focus, dict) and focus.get("code"):
        ctx["raw"].setdefault("coverageDevice", focus["code"])
    doc.para(_text(ctx, "s3p2", _single_site_text(ctx, focus, core_m)), before=6)

    pic2 = doc.doc.add_paragraph()
    pic2.alignment = CENTER
    pic2.paragraph_format.first_line_indent = Pt(0)
    pic2.paragraph_format.space_before = Pt(2)
    pic2.paragraph_format.space_after = Pt(0)
    pic2.paragraph_format.keep_with_next = True
    pic2.add_run().add_picture(str(figure_provider(FIG_COVERAGE)), width=Cm(8.8))
    doc.caption(f"图2  {_coverage_caption(ctx, focus)}")



def build_brief(ctx, figure_provider):
    meta, scene, scope, stats = ctx["meta"], ctx["scene"], ctx["scope"], ctx["stats"]
    types = ctx["types"]
    site = _site_label(ctx)
    doc = BriefDoc()

    doc.para(meta["title"], indent=False, align=CENTER, size=18, bold=True, name=HEI,
             before=0, after=3, spacing=1.0)
    doc.para(meta["subtitle"], indent=False, align=CENTER, size=11, before=0, after=2, spacing=1.0)
    doc.para(meta["date"], indent=False, align=CENTER, size=9, before=0, after=6, spacing=1.0)

    # ---------------- 一、部署方案概述 ----------------
    doc.heading("一、部署方案概述")
    loc = scene["locationDesc"] or "所在片区中部"
    core_m = scope["coreRadiusM"]
    core_km = core_m / 1000.0
    outer_km = scope["outerExtentM"] / 1000.0
    d1 = (f"{site}位于{loc}，周边高层建筑成片、道路开阔，低空飞行活动较多，也是重点单位密集的区域。"
          f"方案以{site}为圆心划定半径{_num(core_km, 0) if core_km == int(core_km) else _num(core_km, 1)}公里的重点防护圈，"
          f"圈内要求连续覆盖并具备冗余探测能力；圈外另设预警延伸区，范围取{_num(outer_km, 0) if outer_km == int(outer_km) else _num(outer_km, 1)}公里见方，"
          "用于早期发现和航迹接续。")
    doc.para(_text(ctx, "s1p1", d1))

    grid = scope["gridSpacingM"]
    heights = scope["heightsM"]
    height_text = "、".join(f"{h}米" for h in heights)
    type_roles = "；".join({
        "radar": "雷达负责测距与航迹跟踪",
        "radio": "无线电侦测负责测向和机型频段识别",
        "acoustic": "声学相机在遮挡严重或雷达受压制时提供近距离补充",
        "optical": "光电负责目标复核与确认",
        "5g": "5G-A 负责低空通信感知连续覆盖",
    }.get(k, f"{types[k]['typeLabel']}负责{types[k].get('task', '补充探测')}")
        for k in [p["type"] for p in stats["perType"]])
    weight_keys = scope["weights"]
    if weight_keys:
        weight_text = "、".join(str(w.get("label", w)) if isinstance(w, dict) else str(w) for w in weight_keys[:4])
        weight_text = f"点位排序按{weight_text}四项加权，其中覆盖增益权重最高。"
    else:
        weight_text = "点位排序按覆盖增益、盲区消除、建设成本、点位可行性四项加权，其中覆盖增益权重最高。"
    d2 = (f"推演按{_num(grid)}米网格铺开，采样高度取{height_text}三层，分别对应穿楼超低空、常规低空和中空接近三类航路。"
          f"装备比选集中在{_type_family_text(stats)}：{type_roles}。{weight_text}")
    doc.para(_text(ctx, "s1p2", d2))

    forbidden = scope["forbiddenBuildings"]
    per = "；".join(_type_breakdown(p) for p in stats["perType"])
    d3 = (f"{site}周边有{forbidden}栋建筑不宜架设装备，这些建筑不进入点位选择，但在覆盖计算中照常作为遮挡体参与，"
          f"由此形成的盲区是真实存在的。最终方案布设{stats['total']}台装备，"
          f"{_num(core_km, 0) if core_km == int(core_km) else _num(core_km, 1)}公里圈内{stats['inside']}台、圈外{stats['outside']}台；"
          f"按类型为{per}。")
    doc.para(_text(ctx, "s1p3", d3))

    # ---------------- 二、装备部署清单 ----------------
    doc.heading("二、装备部署清单")
    fixed_desc = f"雷达以固定站为主" if any(p["type"] == "radar" and p["fixed"] for p in stats["perType"]) else "装备以固定站为主"
    d4 = (f"各型装备的数量与分工见下表。{fixed_desc}，警车车载雷达用于机动补盲和临时加强；"
          "无线电与声学设备全部固定安装，并与雷达站错开布置，避免相互遮挡。")
    doc.para(_text(ctx, "s2p1", d4))
    doc.caption("表1  装备类型、数量与任务", keep=True)
    rows = [["型号", "类型", "数量", "部署方式", "主要任务"]]
    for p in stats["perType"]:
        mode = "固定" if p["mobile"] == 0 else ("车载" if p["fixed"] == 0 else f"固定{p['fixed']}、车载{p['mobile']}")
        rows.append([p["model"], p["label"], str(p["total"]), mode, types[p["type"]].get("task", "—")])
    total_mode = "固定" if stats["mobile"] == 0 else (
        "车载" if stats["fixed"] == 0 else f"固定{stats['fixed']}、车载{stats['mobile']}")
    rows.append(["合计", "—", str(stats["total"]), total_mode, "—"])
    doc.table(rows, TABLE1_WIDTHS, aligns=[LEFT, CENTER, CENTER, CENTER, LEFT])

    doc.caption("表2  分区部署数量", keep=True)
    doc.table([
        ["区域", "固定", "车载", "合计"],
        [f"{_km(core_m)}公里重点圈内", str(stats["insideFixed"]), str(stats["insideMobile"]), str(stats["inside"])],
        [f"{_km(core_m)}公里圈外", str(stats["outsideFixed"]), str(stats["outsideMobile"]), str(stats["outside"])],
        ["合计", str(stats["fixed"]), str(stats["mobile"]), str(stats["total"])],
    ], TABLE2_WIDTHS)

    # ---------------- 三、关键点位展示 ----------------
    doc.heading("三、关键点位展示")
    from .device_views import typical_summary
    if summary := typical_summary(ctx["raw"].get("typicalDevices", [])):
        doc.para(summary)
    if ctx["raw"].get("devicePlates"):
        from .device_views import add_device_views
        add_device_views(doc, ctx["raw"]["devicePlates"])
    else:
        _legacy_key_sites(doc, ctx, stats, core_m, figure_provider)

    # ---------------- 四、推演效果分析 ----------------
    doc.heading("四、推演效果分析")
    conds = ctx["conditions"]
    doc.caption("表4  各工况覆盖情况（%）", keep=True)
    rows4 = [["工况", "全域覆盖率", "2公里覆盖率", "核心区覆盖", "核心二重覆盖"]]
    for c in conds:
        rows4.append([c["label"], _pct(c["overall"]), _pct(c["core2km"]), _pct(c["core"]), _pct(c["coreDual"])])
    doc.table(rows4, TABLE4_WIDTHS)

    overall_min = min(c["overall"] for c in conds)
    overall_max = max(c["overall"] for c in conds)
    c2_min = min(c["core2km"] for c in conds)
    c2_max = max(c["core2km"] for c in conds)
    core_min = min(c["core"] for c in conds)
    weakest = min(conds, key=lambda c: c["coreDual"])
    d6 = (f"{len(conds)}种工况的全域覆盖率在{_pct(overall_min)}%至{_pct(overall_max)}%之间，"
          f"{_km(core_m)}公里圈内为{_pct(c2_min)}%至{_pct(c2_max)}%，核心区不低于{_pct(core_min)}%，"
          f"常规条件下的余量在{max(0, round(overall_min - 90))}个百分点左右。"
          f"最弱的一项是{weakest['label']}下的核心二重覆盖，降到{_pct(weakest['coreDual'])}%："
          "部分雷达被邻近同频设备压制，单点仍能看见目标，但满足不了两部以上同时探测的条件。")
    doc.para(_text(ctx, "s4p1", d6), before=6)

    emc = ctx["emc"]
    conflicts = emc.get("conflicts") or []
    doc.para(_text(ctx, "s4p2", _emc_text(ctx, conflicts, emc)), before=0)

    dyn = ctx["dynamic"]
    first = dyn[0]
    d8 = (f"动态推演按系统中设定的{len(dyn)}档威胁来跑。{first['label']}场景是{_threat_entry(first['count'])}"
          f"{first['approach']}，平均检出率{_pct(first['avgDetect'])}%，"
          f"{('平均首次发现时间' + _sec(first['avgFirstSeen']) + '，') if first['avgFirstSeen'] is not None else ''}"
          f"最差{_pct(first['worstDetect'])}%。")
    if first["frames"] and first["framesTracked"] is not None:
        d8 += f"{first['frames']}帧中有{first['framesTracked']}帧目标处于跟踪状态。"
    doc.para(_text(ctx, "s4p3", d8), before=0)

    if len(dyn) > 1:
        dr = dyn[-1]
        d9 = (f"{dr['label']}场景是{_threat_entry(dr['count'])}{dr['approach']}，"
              f"平均检出率{_pct(dr['avgDetect'])}%，最差{_pct(dr['worstDetect'])}%")
        if dr["frames"] and dr["framesTracked"] is not None:
            d9 += f"，{dr['frames']}帧中{dr['framesTracked']}帧全部跟踪"
        if dr["capacityOverflow"]:
            d9 += (f"；同时出现{dr['capacityOverflow']}次处理容量溢出，说明目标的可见性与处置容量已经脱节，"
                   "瓶颈是处置容量而不是探测覆盖。缓解办法是增加后端处理席位，或者在蜂群条件下限制同时跟踪的目标数、"
                   "明确处置优先级。")
        else:
            d9 += "；未出现处理容量溢出。"
        doc.para(_text(ctx, "s4p4", d9), before=0)

    doc.caption("表5  动态推演结果", before=8, keep=True)
    rows5 = [["场景", "目标规模", "进入方式", "平均检出率", "最差检出率", "平均首次发现", "容量溢出"]]
    for d in dyn:
        rows5.append([d["label"], f"{d['count']} 架", d["approach"],
                      f"{_pct(d['avgDetect'])}%", f"{_pct(d['worstDetect'])}%",
                      _sec(d["avgFirstSeen"]) if d["avgFirstSeen"] else "—",
                      f"{d['capacityOverflow']} 次"])
    doc.table(rows5, TABLE5_WIDTHS, size=8.5)

    d10 = (f"把{len(conds)}种工况的覆盖和{len(dyn)}档动态放在一起看，常规条件下的余量是"
           f"{'够的' if overall_min >= 93 else '偏紧的'}，需要盯的只有两处：一是干扰时核心区的双机冗余，"
           "与车载站、固定站的间距有关，调站位或换频点就能补回来；二是大机群时的处理容量，与后端席位和上报带宽有关。"
           "两处都不靠增加点位解决，后续补充资源优先放在处理能力和供电保障上，比继续加密雷达更划算。")
    doc.para(_text(ctx, "s4p5", d10), before=6)

    # ---------------- 附件 ----------------
    doc.doc.add_page_break()
    doc.heading("附件  装备部署位置清单")
    doc.para(_text(ctx, "appendixNote", (
        f"下表为选定方案全部{stats['total']}台装备的布设位置，编号与正文、插图一致。"
        "东、北为水平坐标，高程为设备架设位置的海拔高度，距核心指该点位到市民中心的平面距离；"
        "车载点位的高程按车顶安装高度计。")))
    rows6 = [["编号", "型号", "方式", "区域", "距核心", "东", "北", "高程"]]
    for d in ctx["devices"]:
        rows6.append([
            d["code"], d["name"], "车载" if d["mobile"] else "固定",
            "圈内" if d["inside"] else "圈外",
            f"{d['distance']:.1f}", f"{d['east']:.1f}", f"{d['north']:.1f}", f"{d['up']:.1f}",
        ])
    doc.table(rows6, TABLE6_WIDTHS,
              aligns=[CENTER, LEFT, CENTER, CENTER, CENTER, CENTER, CENTER, CENTER], size=8.5)
    mobiles = [d for d in ctx["devices"] if d["mobile"]]
    if mobiles:
        note = (f"注：{mobiles[0]['code']}至{mobiles[-1]['code']}为警车车载点位，"
                f"高程按车顶安装{_num(mobiles[0]['up'])}米计；其余为固定站。距核心为平面距离，单位米。")
    else:
        note = "注：全部点位为固定站，高程为架设位置海拔高度。距核心为平面距离，单位米。"
    doc.para(_text(ctx, "appendixTail", note), indent=False, size=8.5, before=4)

    doc.footer_page_number()
    return doc


# ---------------- 文案与格式辅助 ----------------
def _km(value_m):
    km = value_m / 1000.0
    return f"{km:.0f}" if abs(km - round(km)) < 1e-9 else f"{km:.1f}"


def _sec(v):
    return f"{v:.2f} 秒"


def _type_family_text(stats):
    labels = [p["label"] for p in stats["perType"]]
    if len(labels) == 1:
        return labels[0]
    return "、".join(labels[:-1]) + "和" + labels[-1]


def _type_breakdown(p):
    if p["mobile"] and p["fixed"]:
        return f"{p['label']}{p['total']}台（固定{p['fixed']}台、警车车载{p['mobile']}台）"
    if p["mobile"]:
        return f"{p['label']}{p['total']}台（警车车载）"
    return f"{p['label']}{p['total']}台"


def _threat_entry(count):
    return f"{count}架目标从" if count > 1 else f"{count}架目标从"


def _emc_text(ctx, conflicts, emc):
    if not conflicts:
        verdict = emc.get("verdict") or "未发现频段冲突"
        return (f"电磁兼容检查{verdict}，各设备工作频点互不重叠，同址架设间距满足隔离要求，"
                "推演中未出现同频干扰导致的漏探。")
    parts = []
    for c in conflicts[:3]:
        gap = c.get("distance") if c.get("distance") is not None else c.get("gap")
        parts.append(f"间距{_num(gap, 1)}米" if gap is not None else str(c.get("text") or ""))
    gap_text = "，间距分别为" + "、".join(p for p in parts if p) if any(parts) else ""
    tail = emc.get("remediation") or "可选的处理办法是把车载站位后撤到300米以外，或在任务期间改用不同频点。"
    return (f"电磁兼容检查没有发现严重冲突，有{len(conflicts)}处邻频提示，都出现在车载雷达与固定雷达之间{gap_text}。{tail}")


def _single_site_text(ctx, device, core_m):
    contrib = device.get("coverageContribution") or {}
    height = device["up"]
    if contrib.get("openText"):
        return (f"单站能看多远，以{device['code']}为例。这台设备架在{device['direction']}侧约"
                f"{_num(device['distance'])}米处，天线高{_num(height)}米，向四周扫描；"
                f"按建筑实际高度计算遮挡后，60米高度层的可见范围很不规则：{contrib['openText']}。"
                f"所以这个点位的作用是{contrib.get('roleText', '把近中距补满')}。")
    return (f"单站能看多远，以{device['code']}为例。这台{device['typeLabel']}架在{device['direction']}侧约"
            f"{_num(device['distance'])}米处，天线高{_num(height)}米，向四周扫描；按建筑实际高度计算遮挡后，"
            f"可见范围在{_km(core_m)}圈内基本连续，圈外在主要来向上仍有延伸，被核心区高层挡住的方向由相邻点位分担。"
            "所以这个点位的作用是把核心周边的近中距补满，剩余缺口靠相邻点位互相分担。")


def _coverage_caption(ctx, device):
    radius = ctx["raw"].get("coverageFigureRadiusM") or 3000
    height = device.get("coverageHeightM") or 60
    return (f"{device['code']}雷达{_num(height)}米高度层可视覆盖"
            f"（含建筑遮挡，显示半径{_num(float(radius) / 1000, 0) if float(radius) % 1000 == 0 else float(radius) / 1000}公里）")
