"""Shared data for the paper, CSV and LaTeX tables, and figure exports."""
import csv
import json
from pathlib import Path
from statistics import mean, median, stdev
import numpy as np

HERE = Path(__file__).resolve().parent
DATA = HERE / 'table-data'
E = json.loads((DATA / 'verified.json').read_text())
FAMILY = list(E['families'])
LABELS = {'panel-bottom-left':'Bottom-Left', 'panel-greedy':'Greedy',
          'panel-sa':'SA', 'panel-ga':'GA', 'panel-cp-sat':'CP-SAT',
          'panel-milp':'MILP', 'panel-bl-sa':'BL → SA', 'panel-bl-control':'BL → zero moves',
          'panel-ga-cp':'GA → CP-SAT', 'panel-greedy-cp':'Greedy → CP-SAT',
          'panel-nsga2':'NSGA-II', 'panel-channel-once':'Route-once',
          'panel-channel-proxy':'Proxy SA', 'panel-channel-feedback':'Feedback SA'}
A = ['panel-'+k for k in ('greedy','cp-sat','milp','sa','ga','bottom-left')]
H = ['panel-'+k for k in ('ga-cp','greedy-cp','bl-sa','bl-control')]
B = ['panel-'+k for k in ('cp-sat','nsga2','greedy')]
C = ['panel-channel-'+k for k in ('once','proxy','feedback')]
METHODS = {'A':A+H, 'B':B, 'C':C}
RUNS = {(t,m):[r for r in E['trials'] if r['phase']=='main' and r['track']==t and r['method']==m]
        for t in METHODS for m in METHODS[t]}
for key, rows in RUNS.items():
    assert len(rows)==24 and all(len([r for r in rows if r['family']==f])==4 for f in FAMILY)


def case_values(t, m, field='score', index=None):
    def value(r):
        return r[field] if index is None else r[field][index]
    return [median(value(r) for r in RUNS[t,m] if r['family']==f) for f in FAMILY]


def describe(xs):
    return [mean(xs),median(xs),stdev(xs),np.ptp(np.percentile(xs,[25,75])),min(xs),max(xs)]


def contrast(t, first, second, ablation=None):
    if ablation:
        r = next(x for x in E['ablations'][t] if x['contrast']==ablation)
        assert r['variant']==first and r['baseline']==second
        return r['variant_minus_baseline'],*r['confidence_interval']
    for pair in E['comparisons'][t]['pairs']:
        keys = [s.split('@')[0] for s in pair['methods']]
        if set(keys)=={first,second}:
            v, (lo,hi) = pair['effect'],pair['interval']
            return (v,lo,hi) if keys[0]==first else (-v,-hi,-lo)
    raise KeyError((t,first,second))


def csv_file(path, header, rows):
    with path.open('w',encoding='utf-8',newline='') as out:
        writer = csv.writer(out)
        writer.writerow(header)
        writer.writerows(rows)


def tex(text):
    return (str(text).replace('&',r'\&').replace('%',r'\%').replace('_',r'\_')
            .replace('→',r'$\to$').replace('×',r'$\times$').replace('↓',r'$\downarrow$')
            .replace('↑',r'$\uparrow$').replace('−',r'$-$').replace('–','--')
            .replace('±',r'$\pm$').replace('≤',r'$\leq$'))


TABLES = {}


def table(num, caption, header, rows, widths, note, precision=1):
    assert len(header)==len(widths) and all(len(row)==len(header) for row in rows)
    def show(x):
        if isinstance(x,(float,np.floating)):
            return f'{x:.{precision}f}'.replace('-','−')
        return str(x)
    display = [[show(x) for x in row] for row in rows]
    TABLES[num] = (caption,header,display,widths,note)
    filename = f'table_{num:02d}'
    csv_file(DATA/(filename+'.csv'),header,rows)
    # The first column wraps. Remaining columns use their natural width.
    cols = '@{}X'+'r'*(len(header)-1)+'@{}'
    body = [' & '.join(tex(x) for x in row)+r' \\' for row in [header]+display]
    lines = [r'\begin{table*}[htbp]',r'\centering\footnotesize',r'\setlength{\tabcolsep}{3pt}',
             r'\caption{'+tex(caption)+'}',r'\label{tab:panel'+str(num)+'}',
             r'\begin{tabularx}{\linewidth}{'+cols+'}',r'\toprule',body[0],r'\midrule',
             *body[1:],r'\bottomrule',r'\end{tabularx}',r'\par\smallskip\footnotesize '+tex(note),r'\end{table*}']
    (HERE/'tables'/(filename+'.tex')).write_text('\n'.join(lines)+'\n')


def generate_tables():
    rows = []
    for t, title in zip('ABC',('Placement','Pareto layout','Routing')):
        q = next(v for v in E['campaigns'] if v['phase']=='main' and v['track']==t)
        rows.append([t+'  '+title, q['cases'],q['methods'],q['repeats'],int(q['cap_ms']),q['trials'],q['limited'],q['audits']])
    table(2,'Main comparisons by formulation and wall-clock limit.',
          ['Track','Families','Arms','Repeats','Cap (ms)','Trials','Limits','Audits'],rows,
          [1.85,1,0.7,0.9,1,0.8,0.8,0.9],
          'All tracks use the same six families. Repeats are per arm and family. Limits count time-limit terminations. Audits count stored candidates. Counts describe the design.')
    configs = E['configs']
    sa = configs['A/panel-sa']
    ga = configs['A/panel-ga']
    cp = configs['A/panel-cp-sat']
    assert ga==configs['B/panel-nsga2']==configs['A/panel-ga-cp']['stages']['construct']
    assert cp==configs['B/panel-cp-sat']==configs['A/panel-ga-cp']['stages']['refine']
    assert sa==configs['A/panel-bl-sa']['stages']['refine']
    for m in C:
        assert {k:v for k,v in configs['C/'+m]['stages']['refine'].items() if k!='policy'}==sa
    rows = [
        ['Greedy','A, B','Constrained order. In B, two priority orders.'],
        ['Bottom-Left','A, C prefix','Fewest choices, descending area, lowest y then x.'],
        ['Cold CP-SAT','A, B',f"{cp['workers']} worker. B uses two opposite lexicographic orders."],
        ['MILP','A',f"HiGHS, one thread, requested relative gap {configs['A/panel-milp']['relative_gap']:.0f}."],
        ['SA','A, C',f"{sa['steps']} proposals, initial temperature {sa['temperature_mm']:.0f} mm, decay {sa['cooling']:.2f}."],
        ['GA / NSGA-II','A / B',f"Population {ga['population']}, {ga['generations']} generations, {ga['mutation_attempts']} mutation attempts."],
        ['BL → SA / control','A','100 ms prefix. SA or zero proposals.'],
        ['Greedy → CP-SAT','A','160 ms prefix, then slot hints to CP-SAT.'],
        ['GA → CP-SAT','A','180 ms prefix, then slot hints to CP-SAT.'],
        ['Route-once / SA','C','140 ms BL prefix. Once, proxy or feedback policy.']]
    table(1,'Frozen algorithm and pipeline configurations.',
          ['Method','Track','Settings and stopping limits'],rows,[2.1,1.3,5.9],
          'BL denotes Bottom-Left. Prefix limits are upper bounds. All pipeline work shares the root deadline, with 30 ms reserved for finalization. The SA settings apply to both routing refiners.')
    rows = [[f,v['scenario'].capitalize(),v['n'],f"{v['W']} × {v['H']}",v['rails'],v['slots'],v['choices'],v['nets'],v['obstacles'],v['nodes'],v['edges']]
            for f,v in E['families'].items()]
    table(3,'Independent synthetic families and input complexity.',
          ['Seed','Regime','Parts','W × H (mm)','Rails','Slots','Choices','Nets','Blocks','Nodes','Edges'],rows,
          [1,1.5,.75,1.6,.75,.75,1,.7,.9,.9,.9],
          'Choices sum individually eligible component–slot pairs before pair checks. Blocks are keep-outs. Each family has two zones. Nodes and edges describe the routing graph.')
    for num,t,methods,title in [(4,'A',A,'Standalone placement'),(5,'A',H,'Placement pipelines and control'),
                                 (6,'B',B,'Multi-objective layout'),(7,'C',C,'Routing-aware layout')]:
        unit = {'A':'terminal proxy (mm, ↓)','B':'normalized hypervolume (↑)','C':'channel length (mm, ↓)'}[t]
        rows = []
        for m in methods:
            r = RUNS[t,m]
            rows.append([LABELS[m],*describe(case_values(t,m)),sum(v['final'] for v in r),sum(v['status']=='time_limit' for v in r)])
        table(num,title+' using '+unit+'.',['Method','Mean','Median','SD','IQR','Min','Max','Final','Limits'],
              rows,[2.05,1,.97,.87,.86,.9,.95,.63,.7],
              'Six family medians per method. All 24 attempts per arm had feasible candidates. Final counts explicit final sets or, in B, explicit Pareto sets. Limits count time-limit stops.',
              4 if t=='B' else 1)
    rows = []
    for t,methods in METHODS.items():
        for m in methods:
            r = RUNS[t,m]
            stats = describe([v['ms'] for v in r])
            rows.append([t+'  '+LABELS[m],*stats,median(v['rss'] for v in r)])
    table(8,'Computational trade-offs across the 24 main attempts per arm.',
          ['Track and method','Mean','Median','SD','IQR','Min','Max','RSS (MiB)'],rows,
          [2.3,1,1,1,.97,.97,1,1.18],
          'Time statistics use method wall time in ms (↓). RSS is the median sampled peak resident memory (↓). Host startup and offline validation are timed separately.')
    rows = []
    for t,i,j,ab in [('A',A[1],A[0],None),('A',A[1],A[2],None),('A',H[0],A[1],'cold-vs-ga-hinted-cp'),
                     ('A',H[0],A[4],'ga-plus-cp'),('A',H[1],A[0],'greedy-plus-cp'),
                     ('A',H[2],H[3],'charged-bottom-left-prefix'),('A',H[2],A[3],'standalone-sa-vs-seeded-sa'),
                     ('B',B[0],B[1],None),('B',B[0],B[2],None),('B',B[1],B[2],None),
                     ('C',C[2],C[1],'proxy-vs-feedback'),('C',C[2],C[0],'route-once-vs-feedback'),
                     ('C',C[2],C[1],'matched-start-feedback')]:
        effect,lo,hi = contrast(t,i,j,ab)
        digits = 4 if t=='B' else 1
        label = LABELS[i]+' vs '+LABELS[j]+(' (paired starts)' if ab=='matched-start-feedback' else '')
        rows.append([t+'  '+label,f'{effect:+.{digits}f}',f'[{lo:.{digits}f}, {hi:.{digits}f}]','Ablation' if ab else 'Pair'])
        raw = [a-b for a,b in zip(case_values(t,i),case_values(t,j))]
        if ab!='matched-start-feedback':
            assert np.isclose(mean(raw),effect,rtol=0,atol=1e-12)
    table(9,'Paired effects and exploratory 95% bootstrap intervals.',
          ['First vs second','Difference','95% interval','Source'],rows,[4.9,1.15,2.2,1.1],
          'First minus second. Negative favors the first method in A and C (mm), positive in B (HV). Paired starts use within-family medians of replicate differences. Other rows use differences of medians. Intervals are pointwise.')
    rows = []
    for phase in ['pilot','main','stress']:
        for t in 'ABC':
            q = next((v for v in E['campaigns'] if v['phase']==phase and v['track']==t),None)
            if q:
                rows.append([phase.capitalize()+' '+t,q['cases'],q['repeats'],q['trials'],q['completed'],q['limited'],q['audits']])
    rows.append(['Application total','33*','—',*[sum(row[i] for row in rows) for i in range(3,7)]])
    table(10,'Application campaign accounting and independent reevaluation.',
          ['Campaign','Cases','Repeats','Trials','Completed','Limits','Audits'],rows,[2,1,.97,.85,1.2,.85,.95],
          '* Track-specific instance IDs, including perturbations. Repeats are per case and arm. The dash indicates no common repetition count. Each trial has one attempt. The three main replays cover 4,245 candidate audits.')
    assert rows[-1][3:]==[486,420,66,5175]
    assert sum(r['audits'] for r in E['campaigns'] if r['phase']=='main')==4245
    assert E['counts']==dict(instances=33,pdms=15,distinct_decisions=3474,seeds=486)
    assert sum(v['proof'] for v in RUNS['A',A[1]])==16
    assert sum(v['audits'] for v in RUNS['A',A[1]] if not v['final'])==177
    assert all(v['hard_stop'] for v in RUNS['A',A[1]] if not v['final'])
    assert all(v['final_best'] for m in C for v in RUNS['C',m])
    assert all(v['final'] for m in C for v in RUNS['C',m])
    csv_file(DATA/'family_medians.csv',['track','method','family','median','unit'],
             [[t,m,f,v,'HV' if t=='B' else 'mm'] for t,methods in METHODS.items() for m in methods
              for f,v in zip(FAMILY,case_values(t,m))])
    csv_file(DATA/'omnibus.csv',['track','blocks','statistic','p','Kendall W','Holm p'],
             [[t,*[E['comparisons'][t]['omnibus'][key] for key in ['blocks','statistic','p_value','kendall_w']],E['holm'][t]] for t in 'ABC'])


if __name__=='__main__':
    generate_tables()
