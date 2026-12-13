"""核对历史推演的编号、样本数及逐图引用。只读附件，不执行压缩包里的脚本。"""
import argparse
import json
from pathlib import Path
from zipfile import ZipFile

if __package__:
    from .rule_history import summarize_maps
else:
    from rule_history import summarize_maps


DEFAULT_BOOK = Path(__file__).resolve().parents[1] / 'public/data/cross-map-deployment-rules.json'


def require(condition, message):
    if not condition:
        raise ValueError(message)


def unique(rows, key):
    result = {}
    for row in rows:
        value = row.get(key)
        require(value and value not in result, f'{key} 缺失或重复 {value}')
        result[value] = row
    return result


def audit(book, archive, runs):
    with ZipFile(archive) as z:
        def read(name):
            return json.loads(z.read('originals/artifacts/cross-map-study/' + name))
        manifest = read('manifest.json')
        index = unique(read('run-index.json'), 'runId')
        status = read('execution-status.json')
        errors = sum(n.endswith('.error.json') for n in z.namelist())
    for key in ('engineFingerprint', 'calculationFingerprint'):
        require(manifest[key] == book[key], f'归档与规则库版本不一致 {key}')
    maps = unique(manifest['maps'], 'id')
    if 'studyMapNames' in book:
        require(book['studyMapNames'] == {mid: m['name'] for mid, m in maps.items()}, '归档地图名称不一致')
    cases = unique(manifest['configurations'], 'id')
    require(len(index) == status['done'] == status['planned'] == book['optimizationRuns']
            and not status['failures'], '运行清单未完成或总数不同')
    require(len(maps) == book['independentMaps'] and len(cases) == book['configurationCountPerMap'],
            '地图或配置数量不一致')
    require(len(index) == len(maps) * len(cases) and
            {(r['mapId'], r['caseId']) for r in index.values()} == {(m, c) for m in maps for c in cases},
            '地图和配置有缺漏或重复')
    unique(index.values(), 'inputDigest')
    seen = set()
    plans = 0
    sites = {}
    for path in sorted(runs.glob('*.json')):
        record = json.loads(path.read_bytes())
        rid = record.get('runId')
        require(record.get('schema') == 'task3-run/1.0' and rid in index and rid not in seen,
                f'记录重复、格式不符或不在索引中 {path.name}')
        row = index[rid]
        seen.add(rid)
        # Some archives identify a map by a set of source-file hashes.
        hashes = record['inputHashes']
        require(isinstance(hashes, dict) and hashes and all(hashes.values()), f'缺少地图摘要 {rid}')
        site = tuple(sorted(hashes.values()))
        require(sites.setdefault(row['mapId'], site) == site, f'地图版本不一致 {rid}')
        summary = record['summary']
        for key, field in [('samples', 'sampleCount'), ('candidates', 'candidateCount'),
                           ('sites', 'siteCount'), ('recommendedId', 'planId')]:
            require(summary[key] == row[field], f'摘要与索引不同 {rid} {key}')
        ids = unique(summary['plans'], 'id')
        require(set(ids) == set(row['configuration']['planTypes']), f'方案列表不一致 {rid}')
        plans += len(ids)
    require(seen == set(index) and plans == book['planCount'], '缺少运行记录或方案')
    require(len(set(sites.values())) == len(maps), '多张地图共用同一输入')
    sources = unique(book['acceptedRules'], 'id')
    display = unique(book['displayRules'], 'id')
    for rule in [*sources.values(), *display.values()]:
        records = unique(rule['perMapEvidence'], 'mapId')
        require(set(records) == set(maps), f'逐图记录不完整 {rule["id"]}')
        for mid, item in records.items():
            require(index.get(item.get('optimizationRunId'), {}).get('mapId') == mid,
                    f'引用的运行编号与地图不符 {rule["id"]} {mid}')
    counts = {}
    for name, rule in display.items():
        refs = rule.get('sourceRuleIds') or []
        require(set(refs) <= sources.keys(), f'缺少来源 {name}')
        outcomes = summarize_maps([sources[ref] for ref in refs] if refs else [rule])
        require(set(rule['supportingMaps']) == {mid for mid, v in outcomes.items() if v == 'support'}
                and set(rule['counterexampleMaps']) == {mid for mid, v in outcomes.items() if v == 'disagree'},
                f'逐图结果与汇总不符 {name}')
        breakdown = dict(support=0, disagree=0, excluded=0, unknown=0)
        for key in outcomes.values():
            breakdown[key] += 1
        counts[name] = breakdown
    return dict(maps=len(maps), casesPerMap=len(cases), runs=len(index), plans=plans,
                archivedErrorsNotCounted=errors, rules=counts)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--book', type=Path, default=DEFAULT_BOOK)
    parser.add_argument('--archive', type=Path, required=True)
    parser.add_argument('--runs', type=Path, required=True)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    report = audit(json.loads(args.book.read_bytes()), args.archive, args.runs)
    text = json.dumps(report, indent=2, ensure_ascii=False)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text + '\n', encoding='utf-8')
    print(text)


if __name__ == '__main__':
    main()
