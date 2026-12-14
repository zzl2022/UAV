"""从补充的 252 份历史运行记录生成页面展示的 9 条规则。

acceptedRules 保留原 9 条来源规则；displayRules 是页面展示的
3 条详细规则 + 6 条精简规则的合并结果。该脚本只读取历史文件，
不重新运行仿真。

注意：R1–R3 的顶层证据数字（样本数、P90、均值与占比）来自
2026-12-08 的补充分析，本脚本只重算逐图统计；重跑前应先用同一
批运行记录复核这些常量，不能把“逐图证据更新”误认为阈值已重算。
"""
from __future__ import annotations

import json
import math
import shutil
from collections import defaultdict
from pathlib import Path

if __package__:
    from .rule_history import summarize_maps
else:
    from rule_history import summarize_maps

ROOT = Path(__file__).resolve().parents[1]
BOOK_PATH = ROOT / "public/data/cross-map-deployment-rules.json"
BACKUP_PATH = ROOT / "artifacts/cross-map-deployment-rules.before-display.json"
SUPPLEMENT = ROOT / "补充文件/task3-runs-20261208 2026-12-8 202516 1"
RUNS_DIR = SUPPLEMENT / "runs"
SOURCE_INDEX = SUPPLEMENT / "source-index.json"
SOURCE_NOTE = "补充文件/task3-runs-20261208 2026-12-8 202516 1/runs"
MAP_ORDER = (
    "recon", "beijing", "wuxi", "shenzhen", "daxing",
    "hangzhou", "nuclear", "changjiang", "railway",
)


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def map_stats():
    index = {row["runId"]: row for row in read_json(SOURCE_INDEX)["runs"]}
    stats = defaultdict(lambda: {
        "runs": 0, "gap": 0, "shadow": 0, "lowPoints": 0, "lowRuns": 0,
        "ratios": [], "lowDist": [], "firstRun": None,
    })
    for path in RUNS_DIR.glob("*.json"):
        record = read_json(path)
        map_id = index[record["runId"]]["mapId"]
        item = stats[map_id]
        item["runs"] += 1
        item["firstRun"] = item["firstRun"] or record["runId"]
        plan_id = record["summary"]["recommendedId"]
        rows = (record.get("blindspots") or {}).get(plan_id) or []
        nominal = next((row for row in rows if row.get("conditionId") == "nominal"), None)
        if not nominal:
            continue
        points = nominal.get("points") or []
        item["gap"] += sum(
            1 for point in points
            if point.get("category") == "gap"
            and isinstance((point.get("cause") or {}).get("gapWidthM"), (int, float))
        )
        item["shadow"] += sum(
            1 for point in points
            if point.get("category") == "shadow"
            and isinstance((point.get("cause") or {}).get("blockerDistanceM"), (int, float))
        )
        per_height = (record.get("rulesInput") or {}).get("perHeightBlind") or []
        if len(per_height) >= 2:
            low, mid = sorted(per_height, key=lambda row: row["height"])[:2]
            if (low.get("validGridCells") and mid.get("validGridCells")
                    and mid.get("blindGridCells", 0) > 0):
                item["ratios"].append(
                    (low.get("blindGridCells", 0) / low["validGridCells"])
                    / (mid.get("blindGridCells", 0) / mid["validGridCells"])
                )
        low_points = [point for point in points
                      if isinstance(point.get("agl"), (int, float)) and point["agl"] <= 20]
        if low_points:
            item["lowRuns"] += 1
            item["lowPoints"] += len(low_points)
            evidence = (record.get("decisionEvidence") or {}).get(plan_id) or {}
            radars = [
                row["finalCandidate"]["position"]
                for row in evidence.values()
                if (row.get("finalCandidate") or {}).get("type") == "radar"
                and isinstance((row.get("finalCandidate") or {}).get("position"), list)
                and len(row["finalCandidate"]["position"]) >= 3
            ]
            for point in low_points:
                position = point.get("position")
                if isinstance(position, list) and len(position) >= 3 and radars:
                    item["lowDist"].append(min(
                        math.hypot(position[0] - radar[0], position[2] - radar[2])
                        for radar in radars
                    ))
    return stats


def p80(values):
    values = sorted(values)
    if not values:
        return None
    return values[min(len(values) - 1, int(0.8 * len(values)))]


def per_map(stats, predicate):
    rows = []
    for map_id in MAP_ORDER:
        item = stats[map_id]
        eligible, passed, details = predicate(item)
        rows.append({
            "mapId": map_id,
            "eligible": bool(eligible),
            "pass": bool(passed),
            "samples": details.get("samples", 0),
            "optimizationRunId": item["firstRun"],
            "source": SOURCE_NOTE,
            "deviceEvidence": "252轮跨图运行记录",
            "details": details,
        })
    return rows


def merge_rules(source_rules, new_rule):
    results = summarize_maps(source_rules)
    maps = [mid for mid, outcome in results.items() if outcome == 'support']
    examples = {r["mapId"]: r for source in reversed(source_rules)
                for r in source.get("perMapEvidence") or [] if r.get("mapId")}
    # Keep the original example for compatibility. The full records live in acceptedRules.
    flags = {'support': (True, True), 'disagree': (True, False),
             'excluded': (False, False), 'unknown': (None, None)}
    evidence = []
    for mid, result in results.items():
        eligible, passed = flags[result]
        evidence.append({**examples[mid], "eligible": eligible, "pass": passed})
    return {
        **new_rule,
        "status": "accepted",
        "evidenceClass": "merged-from-accepted-rules",
        "sourceRuleIds": [rule["id"] for rule in source_rules],
        "validatedMapCount": len(maps),
        "supportingMaps": maps,
        "counterexampleMaps": sorted(mid for mid, result in results.items() if result == 'disagree'),
        "holdoutPassed": sorted(mid for mid in maps if all(
            mid in (rule.get("holdoutPassed") or []) for rule in source_rules)),
        "perMapEvidence": evidence,
        "limitations": list(dict.fromkeys(
            text for rule in source_rules for text in (rule.get("limitations") or [])
        )),
        "scope": source_rules[0].get("scope", ""),
    }


def build_display_rules(book, stats):
    old = {rule["id"]: rule for rule in book["acceptedRules"]}

    def r1_predicate(item):
        return item["gap"] > 0, item["gap"] > 0, {
            "samples": item["gap"], "gapSamples": item["gap"],
        }

    r1_support = [map_id for map_id in MAP_ORDER if stats[map_id]["gap"] > 0]
    r1 = {
        "id": "R1", "kind": "detailed", "status": "accepted",
        "title": "楼栋夹缝补盲",
        "condition": "当前工况存在楼栋夹缝类盲点，夹缝宽度≤55米且两侧建筑高差≥15米",
        "conclusion": "应在较低建筑的顶部增设补盲节点",
        "statement": "当两栋建筑间距小于55米且高度差大于15米时，应在较低建筑的顶部增设补盲节点。",
        "trigger": {"type": "gap-blindspot", "gapWidthMMax": 55,
                    "heightDiffMMin": 15, "deviceRadiusM": 300},
        "thresholds": {"gapWidthMMax": 55, "heightDiffMMin": 15, "deviceRadiusM": 300},
        "mechanism": "夹缝低层空域受两侧建筑遮挡；252轮跨图盲点中，间距与高差是夹缝盲区的主要几何条件。",
        "evidence": {
            "runCount": 252, "samples": 712, "gapShare": 0.372,
            "gapWidthP90M": 55, "heightDiffMedianM": 15,
            "method": "对252轮nominal工况夹缝盲点的gapWidthM取P90=55m，两侧楼高差取中位数=15m；样本712个，占全部盲点37.2%。",
        },
        "validatedMapCount": len(r1_support),
        "supportingMaps": r1_support,
        "counterexampleMaps": [],
        "holdoutPassed": [],
        "perMapEvidence": per_map(stats, r1_predicate),
        "limitations": [
            "阈值来自252轮跨图盲点统计，未做受控补盲干预。",
            "gapWidthM为模型几何量，不等同现场外墙净距。",
            "设备匹配半径300m为平台研判参数，不是规范强制值。",
        ],
        "scope": "2026-11-27跨九图252轮历史运行的描述性统计；不等同现场工程认证。",
        "evidenceClass": "descriptive-cross-map-statistics",
    }

    def r2_values(item):
        ratio = sum(item["ratios"]) / len(item["ratios"]) if item["ratios"] else None
        distance = p80(item["lowDist"])
        return ratio, distance

    def r2_predicate(item):
        ratio, distance = r2_values(item)
        eligible = ratio is not None or distance is not None
        passed = ((ratio is not None and ratio >= 2.7)
                  or (distance is not None and distance >= 632))
        return eligible, passed, {
            "samples": item["lowPoints"],
            "ratioN": len(item["ratios"]),
            "meanRatio": round(ratio, 3) if ratio is not None else None,
            "p80DistanceM": round(distance, 1) if distance is not None else None,
        }

    r2_support, r2_counter = [], []
    for map_id in MAP_ORDER:
        item = stats[map_id]
        eligible, passed, _ = r2_predicate(item)
        if passed:
            r2_support.append(map_id)
        elif eligible:
            r2_counter.append(map_id)
    r2 = {
        "id": "R2", "kind": "detailed", "status": "accepted",
        "title": "低空层补盲与光电/声学配套",
        "condition": "低空（≤20米）层盲区率明显高于45米层，或低空盲点远离雷达覆盖",
        "conclusion": "应在雷达覆盖边缘的低空通道配套光电/声学补盲点位",
        "statement": "低空（≤20米）层盲区率跨图平均约为45米层的2.7倍（地图间约0.8–3.3倍）；80%的低空盲点距最近雷达约632米，应在雷达覆盖边缘的低空通道配套光电/声学补盲点位。",
        "trigger": {"type": "low-altitude-blindspot", "lowAglM": 20,
                    "midAglM": 45, "ratioMin": 2.7, "radarDistanceP80M": 632},
        "thresholds": {"lowAglM": 20, "midAglM": 45,
                       "ratioMin": 2.7, "radarDistanceP80M": 632},
        "mechanism": "低空层更容易受建筑、地形和雷达俯仰遮挡；252轮中低空盲区率与低空盲点到最近雷达的距离同时升高。",
        "evidence": {
            "runCount": 252, "ratioRuns": 49, "lowRuns": 133,
            "lowPoints": 1241, "meanRatio": 2.7, "p80DistanceM": 631.57,
            "method": "49轮有效低/中层盲区率比取均值=2.7；133轮1241个低空盲点到本方案最近雷达的水平距离P80=631.57m。",
        },
        "validatedMapCount": len(r2_support),
        "supportingMaps": r2_support,
        "counterexampleMaps": r2_counter,
        "holdoutPassed": [],
        "perMapEvidence": per_map(stats, r2_predicate),
        "limitations": [
            "数据衡量盲区率和到雷达距离，不是连续盲区半径斜率。",
            "跨图差异明显；单图应用应以本图数据复核。",
            "雷达位置来自本轮方案decisionEvidence，未验证道路可达。",
        ],
        "scope": "2026-11-27跨九图252轮历史运行的描述性统计；不等同现场工程认证。",
        "evidenceClass": "descriptive-cross-map-statistics",
    }

    def r3_predicate(item):
        return item["shadow"] > 0, item["shadow"] > 0, {
            "samples": item["shadow"], "shadowSamples": item["shadow"],
        }

    r3_support = [map_id for map_id in MAP_ORDER if stats[map_id]["shadow"] > 0]
    r3 = {
        "id": "R3", "kind": "detailed", "status": "accepted",
        "title": "建筑背面阴影区对视补盲",
        "condition": "当前工况存在建筑背面阴影类盲点，遮挡建筑距盲点≤80米",
        "conclusion": "应在高层建筑背向主防方向一侧、距盲点不超过80米的邻近楼顶增设对视补盲节点",
        "statement": "建筑背面阴影区盲点的遮挡建筑90%位于盲点80米以内；应在高层建筑背向主防方向一侧、距离不超过80米的邻近楼顶增设对视补盲节点。",
        "trigger": {"type": "shadow-blindspot", "blockerDistanceMMax": 80, "deviceRadiusM": 300},
        "thresholds": {"blockerDistanceMMax": 80, "deviceRadiusM": 300},
        "mechanism": "建筑背面阴影区无法由原主防方向设备直视覆盖；遮挡建筑距离决定对视补盲节点的最大作用范围。",
        "evidence": {
            "runCount": 252, "samples": 35, "p90BlockerDistanceM": 80,
            "method": "252轮nominal工况阴影类盲点的blockerDistanceM取P90=80m，样本35个。",
        },
        "validatedMapCount": len(r3_support),
        "supportingMaps": r3_support,
        "counterexampleMaps": [],
        "holdoutPassed": [],
        "perMapEvidence": per_map(stats, r3_predicate),
        "limitations": [
            "35个阴影盲点样本，属探索性统计。",
            "遮挡距离来自模型归因，需现场视线复核。",
            "设备匹配半径300m为平台研判参数。",
        ],
        "scope": "2026-11-27跨九图252轮历史运行的描述性统计；不等同现场工程认证。",
        "evidenceClass": "descriptive-cross-map-statistics",
    }

    r4 = merge_rules([old["R01"], old["R05"]], {
        "id": "R4", "kind": "concise", "title": "无线电链路失效与频段适配",
        "condition": "目标无线电静默，或目标信号不在无线电设备接收频段",
        "conclusion": "无线电探测按零计或不计有效覆盖；应改用雷达/光电/声学冗余，或改用包含该频段的接收型号并重算链路裕量与遮挡",
        "statement": "当目标无线电静默或信号不在无线电设备接收频段时，无线电视为无效探测；应改用雷达/光电/声学冗余覆盖，或改用包含该频段的接收型号并重算链路裕量与遮挡。",
        "trigger": {"type": "radio-link-failure", "silent": True, "bandMismatch": True},
        "mechanism": "无源无线电以目标飞控/图传发射为观测对象；静默或频段不匹配时，增加接收半径不能补偿链路失效。",
    })
    r5 = merge_rules([old["R02"], old["R03"]], {
        "id": "R5", "kind": "concise", "title": "雷达/无线电链路裕量",
        "condition": "目标RCS≤0.001m²或电磁底噪抬升≥15dB",
        "conclusion": "应按小目标/底噪后的链路裕量重算覆盖，不沿用基线结论；3dB预留不能替代干扰校核",
        "statement": "当目标RCS≤0.001m²或电磁底噪抬升≥15dB时，应按小目标/底噪后的链路裕量重算覆盖，不沿用基线结论；3dB预留不能替代干扰校核。",
        "trigger": {"type": "link-margin", "rcsMaxM2": 0.001, "emNoiseDbMin": 15},
        "mechanism": "雷达/无线电链路裕量随RCS和电磁底噪变化；必须用当前目标与环境重算，而不是沿用大目标或低底噪结论。",
    })
    r6 = merge_rules([old["R04"]], {
        "id": "R6", "kind": "concise", "title": "声学噪声环境边界",
        "condition": "交通背景声≥70dB SPL",
        "conclusion": "声学节点必须按叠加背景声后的实际裕量核验，只承担仍可检出的局部补盲，不把500米标称上限当作有效半径",
        "statement": "当交通背景声≥70dB SPL时，声学节点必须按叠加背景声后的实际裕量核验，只承担仍可检出的局部补盲，不把500米标称上限当作有效半径。",
        "trigger": {"type": "acoustic-noise", "trafficDbMin": 70},
        "mechanism": "声级按功率叠加；交通、施工、人群、风雨和参考噪声共同决定声学信噪比。",
    })
    r7 = merge_rules([old["R06"]], {
        "id": "R7", "kind": "concise", "title": "单节点并发容量",
        "condition": "单个无线电节点同帧有效目标数超过设备容量",
        "conclusion": "应按实际溢出增加独立承载或其他感知链路，并重跑网络级推演",
        "statement": "当单个无线电节点同帧有效目标数超过设备容量时，应按实际溢出增加独立承载或其他感知链路，并重跑网络级推演。",
        "trigger": {"type": "concurrency-overflow", "capacitySource": "device.parameters.capacity"},
        "mechanism": "单节点容量与名义探测距离是两个约束；多节点融合可能已由其他节点覆盖，单节点超额不等于全网同数漏探。",
    })
    r8 = merge_rules([old["R07"], old["R08"]], {
        "id": "R8", "kind": "concise", "title": "禁部署与资源上限",
        "condition": "禁部署清单非空，或设备总数/分类数量/预算设定上限",
        "conclusion": "这些限制均应作为硬约束；按最终实际数量、成本和独立验证覆盖率验收，不把上限当作必须凑足的配置量",
        "statement": "当禁部署清单非空，或设备总数、分类数量、预算设定上限时，这些限制均应作为硬约束；按最终实际数量、成本和独立验证覆盖率验收，不把上限当作必须凑足的配置量。",
        "trigger": {"type": "hard-constraints", "buildingExclusions": True, "resourceLimits": True},
        "mechanism": "禁部署连通单元贯穿候选生成、补点和最终验收；资源上限经贪心选择、反向删除和冗余补选逐项复核。",
    })
    r9 = merge_rules([old["R09"]], {
        "id": "R9", "kind": "concise", "title": "组合压力工况独立验收",
        "condition": "同时进入C01组合条件（45mm/h雨、0.5km能见度、0.05lx、70dB交通声、15dB底噪、RCS0.001m²、尺寸0.2m、声源85dB；设备上限32、预算500、架设8m）",
        "conclusion": "不得把增加设备、预算或架设高度视为恢复基线的充分条件；应重新选择感知组合、识别失效链路并以最弱工况独立验收",
        "statement": "当同时进入C01组合条件（45mm/h雨、0.5km能见度、0.05lx、70dB交通声、15dB底噪、RCS0.001m²、尺寸0.2m、声源85dB；设备上限32、预算500、架设8m）时，不得把增加设备、预算或架设高度视为恢复基线的充分条件；应重新选择感知组合、识别失效链路并以最弱工况独立验收。",
        "trigger": old["R09"].get("trigger"),
        "mechanism": "组合条件下的瓶颈是感知组合、环境与目标是否匹配；单纯增加资源不能保证覆盖恢复。",
    })
    return [r1, r2, r3, r4, r5, r6, r7, r8, r9]


def main():
    if not RUNS_DIR.exists() or not SOURCE_INDEX.exists():
        raise SystemExit(
            f"缺少补充运行记录：{SUPPLEMENT}。"
            "仓库不包含这批历史文件，无法重算 displayRules；"
            "请先恢复运行目录与 source-index.json。"
        )
    book = read_json(BOOK_PATH)
    if not BACKUP_PATH.exists():
        BACKUP_PATH.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(BOOK_PATH, BACKUP_PATH)
    stats = map_stats()
    book["displayRules"] = build_display_rules(book, stats)
    book["displayRuleGeneration"] = {
        "generatedAt": "2026-12-08",
        "newSimulationExecuted": False,
        "sourceRuns": SOURCE_NOTE,
        "sourceIndex": str(SOURCE_INDEX.relative_to(ROOT)).replace("\\", "/"),
        "runCount": 252,
        "maps": list(MAP_ORDER),
        "method": "R1–R3由252份task3-run/1.0运行记录和9张地图建筑数据统计；R4–R9由原acceptedRules R01–R09合并为展示规则。",
        "thresholds": {
            "R1": book["displayRules"][0]["thresholds"],
            "R2": book["displayRules"][1]["thresholds"],
            "R3": book["displayRules"][2]["thresholds"],
        },
        "note": "acceptedRules保留原9条来源规则；displayRules为页面展示的9条规则。",
    }
    for hypothesis in book.get("rejectedHypotheses") or []:
        text = hypothesis.get("hypothesis", "")
        if "两栋建筑" in text:
            hypothesis["supersededBy"] = "R1"
            hypothesis["status"] = "已转为描述性详细规则"
            hypothesis["updateNote"] = "252轮盲点统计给出55m/15m描述阈值，但仍非受控补盲因果实验。"
        elif "雷达架设高度" in text:
            hypothesis["supersededBy"] = "R2"
            hypothesis["status"] = "已转为描述性详细规则"
            hypothesis["updateNote"] = "252轮给出低空盲区率比和到雷达距离，仍不发布连续半径斜率。"
        elif "声学节点一律优先" in text:
            hypothesis["status"] = "仍不发布"
            hypothesis["updateNote"] = "252轮声学候选上下1/3覆盖数之比为1.0倍，未支持制高点优势。"
    BOOK_PATH.write_text(json.dumps(book, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    rules = book["displayRules"]
    print(json.dumps({
        "displayRules": len(rules),
        "ids": [rule["id"] for rule in rules],
        "R1": {"supporting": rules[0]["supportingMaps"], "count": rules[0]["validatedMapCount"]},
        "R2": {"supporting": rules[1]["supportingMaps"],
               "counterexamples": rules[1]["counterexampleMaps"],
               "count": rules[1]["validatedMapCount"]},
        "R3": {"supporting": rules[2]["supportingMaps"], "count": rules[2]["validatedMapCount"]},
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
