"""Read-only archive verification and extraction. Run with the locked journal environment."""
from collections import Counter, defaultdict
import csv
import hashlib
import json
from pathlib import Path
import re
import sqlite3
from statistics import mean, median
from types import SimpleNamespace

import numpy as np
from algorithm_benchmark.catalog import local_catalog
from algorithm_benchmark.metrics import measure_trial
from algorithm_benchmark.planning import derive_seed
from algorithm_benchmark.replication import verify_snapshots
from algorithm_benchmark.serialization import sha256_json
from algorithm_benchmark.statistics import ComparisonSpec, holm, summarize_pairs
from algorithm_benchmark.storage.artifacts import ArtifactStore

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
ARCHIVE = ROOT / '.benchmark/panelflow-journal-20261222'
TRACKS = dict(placement='A', pareto='B', routing='C')
REFS = [(1, 1), (1.25, 1.25), (1.5, 1), (1, 1.5)]
read = lambda p: json.loads(p.read_bytes())
sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()


def check_bundle(folder, replay=None):
    report = folder / 'report'
    manifest = read(report / 'manifest.json')
    for name, info in manifest['files'].items():
        assert sha(report / name) == info['sha256']
        assert (report / name).stat().st_size == info['size_bytes']
        if replay:
            assert sha(replay / name) == info['sha256']
    if replay:
        assert sha(report / 'manifest.json') == sha(replay / 'manifest.json')
    data = read(report / 'inputs.json')
    store = ArtifactStore(report / 'artifacts')
    result = verify_snapshots(data, store, catalog=local_catalog(store))
    return data, result


def front(points):
    out = []
    for x, y in sorted(set(points)):
        if not out or y < out[-1][1]:
            out.append((x, y))
    return out


def hv(points, scale, ref):
    # Integrate vertical slices, independently of the report's horizontal sweep.
    assert all(0 <= x < scale[0] and 0 <= y < scale[1] for x, y in points)
    xs = [x / scale[0] for x, y in points] + [ref[0]]
    return sum((xs[i+1] - xs[i]) * (ref[1] - y / scale[1])
               for i, (x, y) in enumerate(points))


def sql_data(folder, plan):
    db = folder / 'study.sqlite3'
    wal = db.with_name(db.name + '-wal')
    assert not wal.exists() or not wal.stat().st_size
    with sqlite3.connect(db.as_uri() + '?mode=ro&immutable=1', uri=True) as conn:
        assert conn.execute('PRAGMA integrity_check').fetchall() == [('ok',)]
        assert not conn.execute('PRAGMA foreign_key_check').fetchall()
        assert {key: json.loads(body) for key, body in conn.execute(
            'SELECT experiment_id,config_json FROM experiment_config')} == plan
        runs = {key: json.loads(body) for key, body in conn.execute('SELECT run_id,body FROM experiment_run')}
        candidates = {key: json.loads(body) for key, body in conn.execute('SELECT solution_id,body FROM solution')}
        sets = {key: json.loads(body) for key, body in conn.execute('SELECT set_id,body FROM solution_set')}
        audits = {(s, a): (f, json.loads(m)) for s, a, f, m in conn.execute(
            'SELECT solution_id,assessment_id,feasibility,measurements FROM solution_audit')}
        objectives = defaultdict(list)
        for s, a, body in conn.execute('SELECT solution_id,assessment_id,body FROM objective_value ORDER BY ordinal'):
            objectives[s, a].append(json.loads(body))
    return SimpleNamespace(**locals())


def verify_controls():
    controls = ARCHIVE / 'framework-controls'
    out = []
    for item in read(controls / 'validation.json'):
        folder = controls / item['track']
        data, verification = check_bundle(folder, ROOT / '.benchmark/phase7-publication/reports' / item['track'])
        originals = {s['configuration']['experiment_id']: s for s in data if s['configuration']['replicate_index'] == 0}
        replay = read(folder / 'replay.json')['snapshots']
        assert len(data) == item['archived_trials'] and verification['recomputed_audits'] == item['recomputed_audits']
        assert len(replay) == item['replayed_trials'] and {s['configuration']['experiment_id'] for s in replay} == originals.keys()
        for s in replay:
            original = originals[s['configuration']['experiment_id']]
            assert original['configuration'] == s['configuration']
            a, b = map(measure_trial, (original, s))
            for key in ('objective', 'feasibility', 'evaluations'):
                assert a[key] == b[key]
            if item['track'] == 'numerical':
                def trace(snapshot, row):
                    digests = {v['solution_id']: v['decisions']['artifact']['sha256']
                               for v in snapshot['attempts'][0]['csm']['candidates']}
                    return [(v['cost'], v['value'], digests[v['solution_id']]) for v in row['trace']]
                assert trace(original, a) == trace(s, b)
        out.append({**item, 'campaign': read(folder / 'report/campaign.json')})
    return out


def audit():
    result = dict(trials=[], campaigns=[], families={}, comparisons={}, controls=[], configs={})
    seeds, pdms, instances, digests = set(), set(), set(), set()
    for folder in sorted(p for p in ARCHIVE.iterdir() if p.name.startswith(('main-', 'pilot-', 'stress-'))):
        phase, name = folder.name.split('-')
        track = TRACKS[name]
        plan = read(folder / 'plan.json')
        campaign = read(folder / 'campaign.json')
        assert plan['campaign'] == campaign == read(folder / 'report/campaign.json')
        planned = {e['experiment_id']: e for e in plan['experiments']}
        profile = ComparisonSpec.model_validate_json((folder / 'analysis-profile.json').read_bytes())
        analysis = read(folder / 'report/analysis.json')['analysis']
        rows = {r['experiment_id']: r for r in analysis['rows']}
        data, checked = check_bundle(folder, ARCHIVE / ('verified-' + name) if phase == 'main' else None)
        raw = read(folder / 'runs.json')['snapshots']
        assert {s['configuration']['experiment_id']: s for s in data} == {s['configuration']['experiment_id']: s for s in raw}
        assert len(data) == len(raw) == len(planned) == len(rows)
        db = sql_data(folder, planned)
        assert len(db.runs) == len(data)
        if (folder / 'run.log').exists():
            log = re.findall(r'Audited attempt (run-[a-f0-9]+)', (folder / 'run.log').read_text())
            assert len(log) == len(data) and set(log) == db.runs.keys()
        cells, groups, prefixes = Counter(), defaultdict(lambda: defaultdict(list)), {}
        statuses = Counter()
        for s in data:
            e = s['configuration']
            eid, method, instance = e['experiment_id'], e['method']['id'], e['instance_ref']['id']
            row = rows[eid]
            assert planned[eid] == e and len(s['attempts']) == 1
            assert campaign['root_seed']=='410226' and e['seed']['root_decimal']=='410226'
            assert e['method']['version']=='1' and e['controls']['record_checkpoints']
            assert e['parameters']==next(v['parameters'] for v in campaign['methods'] if v['method']['id']==method)
            if 'pipeline' in e:
                pipeline=e['pipeline']
                assert pipeline['allocation']['finalization_reserve_ns']==30_000_000
                prefix=method.removeprefix('panel-').split('-')[0]
                assert pipeline['stages'][0]['wall_cap_ns']==dict(bl=100,greedy=160,ga=180,channel=140)[prefix]*1_000_000
            bundle = s['attempts'][0]
            run, csm = bundle['attempt'], bundle['csm']
            rid = run['run_id']
            assert db.runs[rid] == run and row['run_id'] == rid
            assert run['audit_state'] == 'complete' and run['termination_reason'] == row['status']
            statuses[row['status']] += 1
            seed = e['seed']['named_streams']['algorithm']
            identity = {k:v for k,v in e.items() if k not in ('seed','experiment_id')}
            assert seed == derive_seed(campaign['root_seed'], identity, 'algorithm') and seed not in seeds
            seeds.add(seed)
            for stage in bundle.get('stages', []):
                assert stage['seed'] == derive_seed(seed, {'stage':stage['stage_id'],'ordinal':stage['ordinal']}, 'pipeline-stage')
            assert e['budget'] == campaign['budgets'][0] and e['budget']['axis'] == 'wall_time_ns'
            cap = e['budget']['limit']
            definition = s['definitions']['benchmark_instance']
            pdm = definition['input']['value']['pdm']
            prov = pdm['provenance']
            assert prov['kind'] == 'synthetic' and len(pdm['zones'])==2
            rules=definition['input']['value']['rules']
            assert (rules['component_clearance']['mm'],rules['keepout_clearance']['mm'])==(2,1)
            assert bundle['environment']['cpu_count']==4 and s['definitions']['execution_profile']['threads']==1
            assert s['definitions']['execution_profile']['workers']==1
            assert run['diagnostics']['rss_sample_interval_ns']==20_000_000
            family = str(prov['generator_seed'])
            digest = sha256_json(pdm)
            assert digest == definition['provenance']['pdm_sha256']
            pdms.add(digest)
            instances.add(instance)
            cells[instance, method, e['replicate_index']] += 1
            candidates = {x['solution_id']: x for x in csm['candidates']}
            final = set()
            for group in csm['sets']:
                assert db.sets.pop(group['set_id']) == group
                assert group['checkpoint']['elapsed_ns'] <= cap
                if group['role'] in ('final', 'pareto_front'):
                    final.update(group['solution_ids'])
            points, trace, ids = [], [], []
            for audit in csm['audits']:
                sid, key = audit['solution_id'], (audit['solution_id'], audit['assessment_id'])
                a = audit['result']
                candidate = candidates[sid]
                assert db.candidates.pop(sid) == candidate
                assert db.audits.pop(key) == (a['feasibility'], a['measurements'])
                assert db.objectives.pop(key) == a['objectives']
                assert a['feasibility'] == 'feasible' and row['feasibility'] == 'feasible'
                assert all(v['outcome'] == 'satisfied' for v in a['constraint_results'] if v['hardness'] == 'hard')
                digests.add(candidate['decisions']['artifact']['sha256'])
                cost = candidate['available_at']['elapsed_ns']
                assert cost <= cap
                vector = tuple(v['value'] for v in a['objectives'])
                ids.append(sid)
                points.append(vector)
                trace.append((cost, vector[0], sid))
            assert points and len(points) == len(candidates)
            trial = dict(phase=phase, track=track, family=family, method=method, instance=instance,
                         replicate=e['replicate_index'], run=rid, experiment=eid, seed=seed,
                         status=row['status'], final=bool(final), audits=len(points), cap_ms=cap/1e6,
                         ms=run['budget_used']['wall_time_ns']/1e6, rss=row['peak_rss_bytes']/2**20,
                         proof=False, hard_stop=run['diagnostics']['hard_deadline_stop'],
                         stage_calls=None, pdm_hash=digest)
            assert np.isclose(trial['ms'], row['elapsed_seconds']*1000)
            if track == 'B':
                scale = profile.pareto_scales[instance]
                assert scale == (len(pdm['nets'])*(pdm['width']+pdm['height'])+1, len(pdm['components'])+1)
                f = front(points)
                assert f == sorted((v['objectives']['wire_proxy_mm'],v['objectives']['preferred_zone_misses']) for v in row['pareto_front'])
                trial['hv'] = [hv(f, scale, ref) for ref in REFS]
                trial['score'] = trial['hv'][0]
                trial['front'] = f
                trial['front_ids'] = [ids[points.index(v)] for v in f]
                assert abs(trial['score']-row['hypervolume']) < 1e-12
            else:
                trial['score'] = min(v[0] for v in points)
                assert trial['score'] == row['objective']
                trial['best_id'] = row['trace'][-1]['solution_id']
                trial['trace'] = sorted(trace)
                trial['final_best'] = any(v[0] == trial['score'] and sid in final for sid,v in zip(ids,points))
            if method == 'panel-cp-sat':
                d = run['diagnostics']
                trial['proof'] = bool(d.get('passes')) and all(t['native_status']=='OPTIMAL' and t['proof_within_deadline'] for t in d['passes'])
                trial['native_status'] = d.get('native_status')
                if not final and track=='A':
                    assert d['hard_deadline_stop'] and d['worker_exitcode']==-9 and not d.get('native_status')
                    assert all(x['role']=='incumbent' for x in csm['sets'])
            if bundle.get('stages'):
                a,b = bundle['stages']
                trial['prefix'] = candidates[a['output_solution_id']]['decisions']['artifact']['sha256']
                trial['stage_calls'] = b['diagnostics'].get('shortest_path_calls')
                prefixes[instance,method,trial['replicate']] = trial['prefix']
            groups[row['method']][instance].append(trial['score'])
            result['trials'].append(trial)
            if phase == 'main':
                result['configs'][track,method] = e['parameters']
                c = definition['complexity']
                values = dict(seed=family, tier=prov['tier'], scenario=prov['scenario'], n=len(pdm['components']),
                              W=pdm['width'], H=pdm['height'], rails=len(pdm['rails']), slots=len(pdm['slots']),
                              choices=c['extra_descriptors']['eligible_slots'], nets=len(pdm['nets']),
                              obstacles=len(pdm['keepouts']), nodes=len(pdm['routing']['nodes']),
                              edges=len(pdm['routing']['links']), hash=digest)
                assert result['families'].setdefault(family,values)==values
                assert result.setdefault('environment',bundle['environment']) == bundle['environment']
        assert not any([db.candidates, db.sets, db.audits, db.objectives])
        assert len(cells)==len(campaign['instance_refs'])*len(campaign['methods'])*campaign['replicates']
        assert set(cells)=={(i['id'],m['method']['id'],rep) for i in campaign['instance_refs']
                            for m in campaign['methods'] for rep in range(campaign['replicates'])}
        assert set(int(v) for v in campaign['local_suite']['provenance']['case_seeds'])=={
            'pilot':{41201,41202,41203},'main':set(range(41910,41916)),'stress':{41911,41913,41915}}[phase]
        with (folder/'report/instances.csv').open() as stream:
            for record in csv.DictReader(stream):
                values=groups[record['method']][record['instance']]
                assert np.isclose(median(values),float(record[profile.endpoint+'.median']),rtol=0,atol=1e-12)
        with (folder/'report/trials.csv').open() as stream:
            for record in csv.DictReader(stream):
                row=rows[record['experiment_id']]
                assert record['run_id']==row['run_id'] and record['status']==row['status']
                assert np.isclose(float(record['elapsed_seconds']),row['elapsed_seconds'],rtol=0,atol=1e-12)
        assert all(v==1 for v in cells.values())
        assert set(statuses) <= {'time_limit','completed'}
        result['campaigns'].append(dict(phase=phase, track=track, cases=len(campaign['instance_refs']),
                                        methods=len(campaign['methods']), repeats=campaign['replicates'],
                                        cap_ms=cap/1e6, trials=len(data), limited=statuses['time_limit'],
                                        completed=statuses['completed'], audits=checked['recomputed_audits']))
        if phase=='main':
            # Use the frozen snapshot ordering and reported values after independent endpoint checks.
            for method, cases in groups.items():
                for case, values in cases.items():
                    report_values = [r[profile.endpoint] for r in analysis['rows'] if r['method']==method and r['instance']==case]
                    assert np.allclose(values, report_values, atol=1e-12,rtol=0)
                    cases[case] = report_values
            comparisons = summarize_pairs(groups,profile)
            assert comparisons == analysis['comparisons']
            result['comparisons'][track] = comparisons
            for ab in analysis['ablations']:
                by_rep = {(r['instance'],r['algorithm'],r['replicate']):r['objective'] for r in analysis['rows']}
                left, right = [{case: [by_rep[case,ab[k],i] for i in range(4)] for case in sorted({r['instance'] for r in analysis['rows']})} for k in ('baseline','variant')]
                if ab['design']=='matched_prefix':
                    for case in left:
                        for rep in range(4):
                            assert prefixes[case,ab['baseline'],rep]==prefixes[case,ab['variant'],rep]
                    assert ab['matched_prefixes']==24
                    by_rep = {(r['instance'],r['algorithm'],r['replicate']):r['objective'] for r in analysis['rows']}
                    right = {case:[by_rep[case,ab['variant'],i]-by_rep[case,ab['baseline'],i] for i in range(4)] for case in left}
                    left = {case:[0.]*4 for case in left}
                pair = summarize_pairs({'0':right,'1':left},profile.model_copy(update={'test':'descriptive'}))['pairs'][0]
                assert pair['interval']==ab['confidence_interval'] and pair['effect']==ab['variant_minus_baseline'], (ab, pair)
            result.setdefault('ablations',{})[track] = analysis['ablations']
            assert checked['recomputed_audits']==read(folder/'verification.json')['recomputed_audits']
            assert profile.resamples==3000 and profile.confidence==.95 and profile.seed=='410226'
            assert profile.test=='friedman' and profile.difference_assumption=='unspecified'
        print('Verified',folder.name,checked,flush=True)
    result['configs'] = {a+'/'+b:v for (a,b),v in result['configs'].items()}
    result['counts'] = dict(instances=len(instances), pdms=len(pdms), distinct_decisions=len(digests), seeds=len(seeds))
    result['controls'] = verify_controls()
    assert [v['campaign']['budgets'][0]['limit'] for v in result['controls']]==[61,3000000000]
    assert result['controls'][0]['campaign']['controls']['runtime_limit_ns']==10_000_000_000
    assert len(result['controls'][0]['campaign']['instance_refs'])==6
    with (ARCHIVE/'instance_characteristics.csv').open() as stream:
        for record in csv.DictReader(stream):
            if record['campaign'].startswith('main-'):
                v=result['families'][record['generator_seed']]
                assert v['hash']==record['pdm_sha256']
                for key,column in [('choices','eligible_slots'),('n','components'),('rails','rails'),('slots','slots'),
                                   ('nets','nets'),('obstacles','keepouts'),('nodes','routing_nodes'),('edges','routing_edges')]:
                    assert v[key]==int(record[column])
    tests = [result['comparisons'][t]['omnibus']['p_value'] for t in 'ABC']
    adjusted = holm(tests)
    with (ARCHIVE/'omnibus_by_track.csv').open() as f:
        omnibus = {TRACKS[x['campaign'].split('-')[1]]:x for x in csv.DictReader(f)}
    assert all(np.isclose(a,float(omnibus[t]['holm_across_track_omnibus_sensitivity'])) for t,a in zip('ABC',adjusted))
    result['holm'] = dict(zip('ABC',adjusted))
    return result


if __name__ == '__main__':
    evidence = audit()
    (HERE/'table-data/verified.json').write_text(json.dumps(evidence,sort_keys=True,indent=2)+'\n')
    print(evidence['counts'])
