"""Consistency checks for the editable paper and its publication outputs."""
import csv
import json
from pathlib import Path
import re
import statistics as stats
import subprocess
import xml.etree.ElementTree as ET

from PIL import Image
from study import HERE, DATA, E, A, B, C, H, RUNS, FAMILY, METHODS, LABELS
from build import NAME, references


def text(*command):
    return subprocess.check_output(command, text=True)


def check_pdf():
    pdf = HERE / (NAME+'.pdf')
    manuscript = (HERE / (NAME+'.md')).read_text()
    pages = text('pdftotext','-layout',str(pdf),'-').rstrip('\f').split('\f')
    assert len(pages)==manuscript.count('@page')+1
    assert f'Pages:           {len(pages)}' in text('pdfinfo',str(pdf))
    for index, page in enumerate(pages,1):
        assert re.search(fr'{index:02d}\s+/\s+{len(pages):02d}',page)
        assert '�' not in page and '??' not in page and 'PRELIMINARY MANUSCRIPT' in page
    doc = '\n'.join(pages)
    for title,count in [('Figure',12),('Table',10)]:
        assert sorted(map(int,re.findall(fr'^{title} (\d+)\.',doc,re.M)))==list(range(1,count+1))
    assert re.findall(r'^\s*\[(\d+)\]',pages[-1],re.M)==[str(i) for i in range(1,14)]
    links = text('pdfinfo','-url',str(pdf))
    assert all(uri in links for _,uri in references())
    assert all(f'({i})' in doc for i in range(1,7))
    assert all(s in doc for s in ['15.1%', '10.8%', '0.717', '0.692', '0.684', '−119.1', '−215.3', '−38.8', '4,245', '5,175'])
    print('Manuscript pages, numbered captions, equations, references and link targets verified.')


def check_data():
    def read_data(n):
        return json.loads((HERE/'figure-data'/f'figure_{n:02d}.json').read_text())
    def medians(t,m):
        return [stats.median(v['score'] for v in RUNS[t,m] if v['family']==f) for f in FAMILY]
    def table(n):
        return list(csv.DictReader((DATA/f'table_{n:02d}.csv').open()))
    for num in range(1,13):
        name=f'figure_{num:02d}'
        folder=HERE/'figures'
        assert len(read_data(num))>0
        ET.parse(folder/(name+'.svg'))
        assert 'Pages:           1' in text('pdfinfo',str(folder/(name+'.pdf')))
        with Image.open(folder/(name+'.png')) as image:
            assert image.width>2500 and image.height>490
            assert abs(image.info['dpi'][0]-400)<1
            image.verify()
    assert read_data(2)==list(E['families'].values())
    for num,table_no,t,methods in [(3,4,'A',A),(5,5,'A',H),(8,6,'B',B),(10,7,'C',C)]:
        for row,graph,m in zip(table(table_no),read_data(num),methods,strict=True):
            vals=medians(t,m)
            assert graph['method']==m and graph['medians']==vals
            assert float(row['Mean'])==stats.mean(vals)==graph['mean_of_family_medians']
            assert float(row['Median'])==stats.median(vals) and float(row['SD'])==stats.stdev(vals)
            assert float(row['Min'])==min(vals) and float(row['Max'])==max(vals)
            assert int(row['Limits'])==sum(v['status']=='time_limit' for v in RUNS[t,m])
            assert int(row['Final'])==sum(v['final'] for v in RUNS[t,m])
    for m,values in read_data(4).items():
        assert list(values.values())==medians('A',m)
    trials={r['run']:r for r in E['trials']}
    for r in read_data(6):
        trace=trials[r['run']]['trace']
        assert all([round(ms*1e6),v,sid] in trace for ms,v,sid in r['improvements'])
        assert r['improvements'][-1][1]==trials[r['run']]['score']
    for r in read_data(7):
        assert r['front']==trials[r['run']]['front']
        assert r['solution_ids']==trials[r['run']]['front_ids']
    sensitivity=read_data(9)
    for i in range(4):
        means=[stats.mean(stats.median(v['hv'][i] for v in RUNS['B',m] if v['family']==f) for f in FAMILY) for m in B]
        assert means==[sensitivity[m][i] for m in B] and means[0]>means[1]>means[2]
    effects=read_data(11)
    diff=[a-b for a,b in zip(medians('C',C[2]),medians('C',C[1]))]
    assert diff==list(effects['family_differences'].values()) and stats.mean(diff)==effects['mean']
    assert effects['interval']==next(x['confidence_interval'] for x in E['ablations']['C'] if x['contrast']=='proxy-vs-feedback')
    for r,row in zip(read_data(12),table(8),strict=True):
        times=[trials[rid]['ms'] for rid in r['runs']]
        assert times==r['wall_ms'] and stats.median(times)==float(row['Median'])
        assert stats.median(trials[rid]['rss'] for rid in r['runs'])==float(row['RSS (MiB)'])
    assert round(100*(1-stats.mean(medians('A',A[1]))/stats.mean(medians('A',A[0]))),1)==15.1
    assert round(-100*stats.mean(diff)/stats.mean(medians('C',C[1])),1)==10.8
    assert [round(stats.mean(medians('B',m)),3) for m in B]==[.717,.692,.684]
    assert [round(stats.median(v['ms'] for v in RUNS['C',m])) for m in C[1:]]==[58,167]
    stress=[r for r in E['trials'] if r['phase']=='stress']
    assert len(stress)==54
    for family in ('41911','41913','41915'):
        def stressed(m):
            return stats.median(r['score'] for r in stress if r['family']==family and r['method']==m)
        assert stressed(A[1])<=min(stressed(A[0]),stressed(H[1]))
        assert stressed(C[2])<stressed(C[1])
    for num in range(1,11):
        assert table(num)
        latex=(HERE/'tables'/f'table_{num:02d}.tex').read_text()
        assert r'\caption{' in latex and r'\label{tab:panel'+str(num)+'}' in latex
        assert latex.count(r'\\')==len(table(num))+1
    for path in HERE.glob('*.md'):
        for link in re.findall(r'\]\(([^)]+)\)',path.read_text()):
            assert (HERE/link).exists(),(path,link)
    print('Data, figures, table files, study headlines, sensitivity and document links verified.')


if __name__=='__main__':
    check_pdf()
    check_data()
