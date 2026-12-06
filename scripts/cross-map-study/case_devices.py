"""Attach archived device identities to the rule cases without copying positions or frames."""
import gzip
import json
from pathlib import Path


def attach_case_devices(book, root):
    study = root / "artifacts/cross-map-study"
    read = lambda path: json.loads(path.read_text(encoding="utf-8"))
    index = {row["runId"]: row for row in read(study / "run-index.json")}
    capacity = {row["mapId"]: row for row in read(study / "capacity-validation.json")["results"]}
    factors = dict(R01="emitting", R02="rcs", R03="emNoiseDb", R04="trafficDb", R05="frequencyGHz")
    for rule in book["acceptedRules"]:
        for case in rule["perMapEvidence"]:
            key, site = rule["id"], case["mapId"]
            if key in factors:
                probe = read(root / case["source"])
                examples = [row for row in probe["examples"] if row["factor"] == factors[key]
                            and (key != "R05" or row["presetId"] == "radio-x1c")]
                ids = {row["device"]["id"] for row in examples}
                models = {row["presetId"] for row in probe["sensitivity"] if row["factor"] == factors[key]
                          and (key != "R05" or row["presetId"] == "radio-x1c")}
                case["deviceEvidence"] = "留存的单设备试验样例"
                case["testedPresets"] = sorted(models)
                case["testedSites"] = sorted({row["siteId"] + " / " + row["presetId"]
                                              for row in probe["sensitivity"] if row["factor"] == factors[key]
                                              and row["presetId"] in models})
            elif key == "R06":
                ids = {link["id"] for rec in capacity[site]["records"] for frame in rec["frames"]
                       for target in frame["targets"] for link in target["detectedBy"]}
                case["deviceEvidence"] = "容量试验逐帧检出记录"
            else:
                entry = index[case["optimizationRunId"]]
                path = study / "runs" / site / (entry["caseId"] + ".json.gz")
                with gzip.open(path, "rt", encoding="utf-8") as stream:
                    archive = json.load(stream)
                assert archive["mapId"] == site and archive["run"]["runId"] == entry["runId"]
                plan = next(plan for plan in archive["report"]["plans"] if plan["id"] == entry["planId"])
                ids = {device["id"] for device in plan["devices"]}
                case["deviceEvidence"] = "归档方案 " + plan["name"]
                case["deviceSource"] = path.relative_to(root).as_posix()
            case["deviceIds"] = sorted(ids)


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[2]
    path = root / "public/data/cross-map-deployment-rules.json"
    book = json.loads(path.read_text(encoding="utf-8"))
    attach_case_devices(book, root)
    path.write_text(json.dumps(book, ensure_ascii=False, indent=2), encoding="utf-8")
