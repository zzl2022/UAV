"""Compare both report engines against a saved platform export and typeset the checked rows."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.plan_export.builder import BriefDoc
from backend.plan_export.convert import convert_docx_to_pdf
from backend.plan_export.device_views import typical_summary
from backend.plan_export.platform_payload import payload_from_platform


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("payload", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--check-only", action="store_true", help="保存核验数据和 DOCX，不启动排版转换器")
    args = parser.parse_args()
    req = json.loads(args.payload.read_text(encoding="utf-8-sig"))
    req["kind"] = "full"
    groups = payload_from_platform(req)["typicalDeviceGroups"]
    js = """
      import {readFileSync} from 'node:fs';
      import {createDeploymentDocumentAll} from './src/task3/deployment-doc.js';
      const r=JSON.parse(readFileSync(process.argv[1],'utf8').replace(/^\\uFEFF/,''));
      const doc=createDeploymentDocumentAll({...r,review:{...r.review,sceneName:r.sceneName}});
      process.stdout.write(JSON.stringify(doc.plans.map(m=>m.typicalDevices)));
    """
    result = subprocess.run(["node", "--input-type=module", "-e", js, str(args.payload.resolve())],
                            cwd=ROOT, capture_output=True, encoding="utf-8", check=True)
    browser = json.loads(result.stdout)
    if len(groups) != len(browser) or not groups:
        raise ValueError("两条链路的方案数不一致或没有可核验方案")
    keys = ("sceneName", "runId", "planId", "deviceId", "conditionId", "independentSamples", "coveredSamples")
    doc = BriefDoc()
    doc.heading("典型设备覆盖贡献核验摘页")
    doc.para("依据已保存的平台运行报告，逐项比较浏览器与后端的设备选择和覆盖计数。")
    for group, rows in zip(groups, browser):
        expected = [{k: row[k] for k in keys} for row in rows]
        actual = [{k: row[k] for k in keys} for row in group["devices"]]
        if not expected or actual != expected:
            raise ValueError(f"方案 {group['planId']} 的典型设备或覆盖计数不一致")
        doc.heading(group["name"])
        doc.para(typical_summary(group["devices"]))
    doc.para(f"场景　{req['sceneName']}　工况　{req['conditionId']}　运行编号　{req['run']['runId']}")
    args.output.mkdir(parents=True, exist_ok=True)
    docx = args.output / "typical-selection-check.docx"
    doc.doc.save(docx)
    (args.output / "typical-selection-check.json").write_text(json.dumps(browser, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{len(groups)} plans matched", flush=True)
    if args.check_only:
        return
    pdf, pages = convert_docx_to_pdf(docx)
    print(f"{pages} pages: {pdf.name}")


if __name__ == "__main__":
    main()
