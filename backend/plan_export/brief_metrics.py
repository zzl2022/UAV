"""区分目标检出率与时间占比，不以覆盖率或旧百分比替代目标实判。"""
import math
from .payload import PayloadError


def threat_metrics(records):
    result = {}
    for key, record in (records or {}).items():
        if not isinstance(record, dict) or not isinstance(record.get("summary"), dict):
            continue
        summary = dict(record["summary"])
        total = summary.get("targetCount")
        if type(total) is not int or total < 0:
            raise PayloadError("威胁推演的目标总数必须为非负整数")
        targets = record.get("perTarget")
        detected = None
        if isinstance(targets, list):
            if len(targets) != total:
                raise PayloadError("威胁逐目标检出记录与目标总数不一致")
            ids = [row.get("routeId") or row.get("id") for row in targets if isinstance(row, dict)]
            if len(ids) != total or any(not value for value in ids) or len(set(ids)) != total:
                raise PayloadError("威胁逐目标检出记录缺失或标识重复")
            detected = 0
            for row in targets:
                first, fraction = row.get("firstDetectionTime"), row.get("detectedFraction")
                if first is not None and (isinstance(first, bool) or not isinstance(first, (int, float)) or not math.isfinite(first) or first < 0):
                    raise PayloadError("目标首次检出时间无效")
                if isinstance(fraction, bool) or not isinstance(fraction, (int, float)) or not math.isfinite(fraction) or not 0 <= fraction <= 1:
                    raise PayloadError("目标有效检出时段占比无效")
                if (first is None) != (fraction == 0):
                    raise PayloadError("目标首次检出记录与有效检出时段占比不一致")
                detected += first is not None
            mean = summary.get("meanDetectedFraction")
            if total and (isinstance(mean, bool) or not isinstance(mean, (int, float)) or not math.isfinite(mean) or
                          not math.isclose(sum(row["detectedFraction"] for row in targets) / total, mean, abs_tol=1e-9)):
                raise PayloadError("平均有效检出时段占比与逐目标记录不一致")
        elif summary.get("detectedTargetCount") is not None:
            detected = summary["detectedTargetCount"]
            if type(detected) is not int or not 0 <= detected <= total:
                raise PayloadError("已检出目标数量无效")
        rate = detected / total if detected is not None and total else None
        declared = summary.get("targetDetectionRate")
        if declared is not None and (rate is None or isinstance(declared, bool) or not isinstance(declared, (int, float)) or not math.isclose(declared, rate, abs_tol=1e-9)):
            raise PayloadError("目标检出率与实际检出目标数量不一致")
        if targets is not None and summary.get("detectedTargetCount") is not None and detected != summary["detectedTargetCount"]:
            raise PayloadError("已检出目标数量与逐目标记录不一致")
        summary.update(detectedTargetCount=detected, targetDetectionRate=rate,
                       detectionRateSource="逐目标实判" if isinstance(targets, list) else "目标数量汇总" if detected is not None else "缺少逐目标记录")
        result[key] = summary
    return result
