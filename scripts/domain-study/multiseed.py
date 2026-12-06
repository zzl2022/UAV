"""Run the fixed three-training-seed study sequentially and aggregate every result."""
import hashlib
import json
import os
import statistics
import subprocess
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASE_OUT = ROOT / 'artifacts/domain-study'
OUT = BASE_OUT / 'multiseed'
SEEDS = (734, 735, 736)
CANDIDATES = {'search':'paired-benchmark', 'compiled':'paired-benchmark', 'calibrated':'confirmation'}
METHODS = ('economy', 'balanced', 'enhanced', *CANDIDATES)
PREDICTORS = ('raw', 'erm', 'dann', 'residual_ensemble', 'tabm')
METRICS = ('cost', 'elapsedMs', 'coverage', 'error')


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8'))


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sample_stats(values):
    return {'n':len(values), 'mean':statistics.mean(values),
            'sampleStd':statistics.stdev(values) if len(values)>1 else None,
            'min':min(values), 'max':max(values)}


def run(command, log, env, allowed=(0,)):
    with log.open('w', encoding='utf-8') as output:
        completed = subprocess.run(command, cwd=ROOT, env=env, stdout=output, stderr=subprocess.STDOUT)
    if completed.returncode not in allowed:
        raise RuntimeError(f'Command failed ({completed.returncode}): {command}; see {log}')
    return {'command':command, 'log':str(log.relative_to(ROOT)), 'exitCode':completed.returncode,
            'trainingSeed':int(env['DOMAIN_STUDY_SEED']), 'output':str(Path(env['DOMAIN_STUDY_OUT']).relative_to(ROOT))}


def execute_seed(seed):
    directory = OUT / str(seed)
    directory.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env['DOMAIN_STUDY_SEED'] = str(seed)
    env['DOMAIN_STUDY_OUT'] = str(directory)
    records = []
    stages = [
        ('study', [sys.executable, 'scripts/domain-study/study.py'], 'study.log', (0,)),
        ('tabm', [sys.executable, 'scripts/domain-study/tabm_reference.py'], 'tabm.log', (0,)),
        ('paired', ['node', 'scripts/domain-study/benchmark.mjs'], 'paired-benchmark.log', (0,)),
        ('confirmation', ['node', 'scripts/domain-study/benchmark.mjs', '--confirm'], 'confirmation.log', (0,)),
    ]
    for name, command, log, allowed in stages:
        print(f'[seed {seed}] {name}', flush=True)
        records.append({'stage':name, **run(command, directory/log, env, allowed)})
    for candidate, benchmark in CANDIDATES.items():
        print(f'[seed {seed}] gate {candidate}', flush=True)
        output = directory/f'release-gate-{candidate}.json'
        command = ['node', 'scripts/domain-study/release-gate.mjs', '--input', str(directory/f'{benchmark}.json'),
                   '--candidate', candidate, '--output', str(output)]
        record = {'stage':f'gate-{candidate}', **run(command, directory/f'release-gate-{candidate}.log', env, (0, 1))}
        result = read_json(output)
        if result['trainingSeed'] != seed or result['candidate'] != candidate or result['released'] != (record['exitCode']==0):
            raise RuntimeError(f'Gate identity/status mismatch: {output}')
        records.append(record)
    return records


def split_signature(result):
    fields = ('domain', 'sourceDomains', 'calibrationCases', 'holdoutCases', 'source', 'unlabelled', 'test')
    return [{key:fold[key] for key in fields} for fold in result['folds']]


def baseline_signature(benchmark):
    fields = ('method', 'seed', 'repeat', 'profile', 'feasible', 'cost', 'prediction', 'coverage', 'error', 'auditPoints')
    return sorted(({key:row[key] for key in fields} for row in benchmark['rows'] if row['method'] in METHODS[:3]),
                  key=lambda row:(row['method'], row['seed'], row['repeat']))


def protocol_signature(protocol):
    return {key:value for key, value in protocol.items() if key not in ('trainingSeed', 'modelSha256')}


def selected_profiles(benchmark):
    return {candidate:dict(Counter(row['profile'] for row in benchmark['rows'] if row['method']==candidate))
            for candidate in CANDIDATES if any(row['method']==candidate for row in benchmark['rows'])}


def aggregate(seeds, command_records):
    loaded = {}
    for seed in seeds:
        directory = OUT/str(seed)
        loaded[seed] = {
            'results':read_json(directory/'results.json'),
            'tabm':read_json(directory/'tabm.json'),
            'paired':read_json(directory/'paired-benchmark.json'),
            'confirmation':read_json(directory/'confirmation.json'),
            'gates':{candidate:read_json(directory/f'release-gate-{candidate}.json') for candidate in CANDIDATES},
        }
    reference = loaded[seeds[0]]
    for seed in seeds[1:]:
        current = loaded[seed]
        if current['results']['archive_sha256'] != reference['results']['archive_sha256']:
            raise RuntimeError('Archive changed between training seeds')
        if split_signature(current['results']) != split_signature(reference['results']):
            raise RuntimeError('Leave-map-out split changed between training seeds')
        for name in ('paired', 'confirmation'):
            if protocol_signature(current[name]['protocol']) != protocol_signature(reference[name]['protocol']):
                raise RuntimeError(f'{name} protocol changed between training seeds')
            if baseline_signature(current[name]) != baseline_signature(reference[name]):
                raise RuntimeError(f'{name} deterministic baseline outcome changed between training seeds')
    for seed, data in loaded.items():
        if data['results']['seed'] != seed or data['tabm']['seed'] != seed:
            raise RuntimeError(f'Training seed identity mismatch for {seed}')
        if data['results']['predictionCount'] != 486 or data['tabm']['predictionCount'] != 486:
            raise RuntimeError(f'Expected 486 held-out predictions per seed, found seed {seed}')
        for name in ('paired', 'confirmation'):
            if data[name]['protocol']['trainingSeed'] != seed:
                raise RuntimeError(f'{name} seed identity mismatch for {seed}')

    prediction_mae = {}
    for predictor in PREDICTORS:
        series = []
        for seed in seeds:
            value = loaded[seed]['tabm']['mean_mae'] if predictor=='tabm' else loaded[seed]['results']['mean_mae'][predictor]
            series.append({'trainingSeed':seed, 'value':value})
        prediction_mae[predictor] = {'bySeed':series, 'uncertainty':sample_stats([row['value'] for row in series])}
    residual_delta = [loaded[seed]['results']['mean_mae']['residual_ensemble']-loaded[seed]['results']['mean_mae']['raw'] for seed in seeds]

    benchmark_summary = {}
    for name in ('paired', 'confirmation'):
        benchmark_summary[name] = {}
        for method in METHODS:
            if method not in reference[name]['summary']:
                continue
            benchmark_summary[name][method] = {}
            for metric in METRICS:
                series = [{'trainingSeed':seed, 'value':loaded[seed][name]['summary'][method][metric]} for seed in seeds]
                benchmark_summary[name][method][metric] = {'bySeed':series, 'uncertainty':sample_stats([row['value'] for row in series])}

    by_seed = []
    for seed in seeds:
        data = loaded[seed]
        by_seed.append({
            'trainingSeed':seed,
            'selection':data['results']['fixture'],
            'selectedProfiles':{'paired':selected_profiles(data['paired']), 'confirmation':selected_profiles(data['confirmation'])},
            'predictionMae':{**data['results']['mean_mae'], 'tabm':data['tabm']['mean_mae']},
            'benchmarkSummary':{'paired':data['paired']['summary'], 'confirmation':data['confirmation']['summary']},
            'gates':{candidate:{'released':gate['released'], 'failureCodes':dict(Counter(row['code'] for row in gate['failures']))}
                     for candidate, gate in data['gates'].items()},
        })

    release = {}
    for candidate in CANDIDATES:
        gates = [loaded[seed]['gates'][candidate] for seed in seeds]
        release[candidate] = {
            'released':all(gate['released'] for gate in gates),
            'passedSeeds':[seed for seed, gate in zip(seeds, gates) if gate['released']],
            'failedSeeds':[seed for seed, gate in zip(seeds, gates) if not gate['released']],
            'failureCodeCounts':dict(Counter(row['code'] for gate in gates for row in gate['failures'])),
        }

    files = {}
    for seed in seeds:
        directory = OUT/str(seed)
        names = ('results.json', 'predictions.json', 'calibrator.json', 'tabm.json', 'tabm-predictions.json',
                 'paired-benchmark.json', 'confirmation.json', *(f'release-gate-{candidate}.json' for candidate in CANDIDATES))
        files[str(seed)] = {name:sha256(directory/name) for name in names}
    source_names = ('study.py', 'tabm_reference.py', 'benchmark.mjs', 'release-gate.mjs', 'multiseed.py')
    summary = {
        'schema':'domain-study-multiseed/1',
        'createdAt':datetime.now(timezone.utc).isoformat(),
        'trainingSeeds':list(seeds),
        'design':'固定顺序串行运行全部种子；留图拆分、开发/留出布局、三基准与门控不变；不按最好种子筛选。',
        'completed':{'training':True, 'tabm':True, 'pairedGenerationBenchmark':True, 'confirmationGenerationBenchmark':True, 'releaseGates':True},
        'protocolChecks':{'archiveSha256':reference['results']['archive_sha256'], 'leaveMapOutSplitInvariant':True,
                          'benchmarkProtocolInvariant':True, 'deterministicBaselineOutcomesInvariant':True,
                          'heldOutPredictionsPerSeed':486, 'timingExecution':'sequential'},
        'predictionMae':prediction_mae,
        'residualMinusRawMae':{'bySeed':[{'trainingSeed':seed, 'value':value} for seed, value in zip(seeds, residual_delta)],
                               'uncertainty':sample_stats(residual_delta)},
        'benchmarks':benchmark_summary,
        'bySeed':by_seed,
        'release':release,
        'released':any(result['released'] for result in release.values()),
        'uncertaintyNote':'uncertainty 为三个训练种子的均值、样本标准差和极值；n=3，不是种群置信区间，耗时还受本机负载影响。',
        'commands':command_records,
        'sourceSha256':{name:sha256(ROOT/'scripts/domain-study'/name) for name in source_names},
        'fileSha256':files,
    }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT/'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'trainingSeeds':list(seeds), 'predictionMae':prediction_mae, 'release':release,
                      'released':summary['released'], 'output':str(OUT/'summary.json')}, ensure_ascii=False, indent=2))
    return summary


def main():
    started = datetime.now(timezone.utc).isoformat()
    command_records = {}
    for seed in SEEDS:
        command_records[str(seed)] = execute_seed(seed)
    summary = aggregate(SEEDS, command_records)
    manifest = {'startedAt':started, 'completedAt':datetime.now(timezone.utc).isoformat(),
                'trainingSeeds':list(SEEDS), 'released':summary['released']}
    (OUT/'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()
