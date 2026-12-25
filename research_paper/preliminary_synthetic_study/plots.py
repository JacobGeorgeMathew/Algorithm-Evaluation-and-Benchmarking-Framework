"""Matplotlib figures drawn directly from the verified study extract."""
import json
from statistics import mean, median
import numpy as np
import matplotlib as mpl
mpl.use('Agg')
from matplotlib.figure import Figure
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.ticker import FuncFormatter
from study import HERE, E, FAMILY, A, H, B, C, METHODS, RUNS, LABELS, case_values, contrast

INK, BLUE, TEAL, GOLD, GREY = '#172e42','#2364a0','#007c73','#ba571e','#64778a'
COLORS = [BLUE,TEAL,GOLD,GREY,'#755197','#3d737c']
MARKS = ['o','s','^','D','v','P']
mpl.rcParams.update({'font.family':'DejaVu Sans','font.size':8.6,'axes.labelcolor':INK,
                     'axes.spines.top':False,'axes.spines.right':False,'axes.spines.left':False,
                     'axes.edgecolor':'#b3c1cf','xtick.color':INK,'ytick.color':INK,
                     'xtick.major.size':0,'ytick.major.size':0,'legend.frameon':False,
                     'pdf.fonttype':42,'svg.fonttype':'none','svg.hashsalt':'panel-study-v1',
                     'axes.axisbelow':True,'axes.titlecolor':INK,'axes.titlesize':9,
                     'axes.titleweight':'bold','legend.fontsize':8})
F = ['S-open','S-cong.','M-open','M-cong.','L-open','L-cong.']
HEIGHTS = [92,155,138,165,120,145,162,126,140,112,134,239]
DATA = {}


def ax_at(fig, rect, left=85, right=15, bottom=30, top=10):
    x,y,w,h = rect
    W,H = fig.get_size_inches()*72
    return fig.add_axes([(x+left)/W,(y+bottom)/H,(w-left-right)/W,(h-top-bottom)/H])


def grid(ax, axis='x'):
    ax.grid(axis=axis, color='#dce5eb',linewidth=.55)


def flow(fig,rect):
    x,y,w,h = rect
    ax = ax_at(fig,rect,0,0,0,0)
    ax.set_axis_off()
    ax.set_xlim(0,1)
    ax.set_ylim(0,1)
    steps = ['PDM + rules','Frozen plan','Timed methods','Checkpoints','Independent audit','Family contrasts']
    detail = ['Shared cases','Seeds, caps','Adapters / stages','SQLite + blobs','Feasibility, score','Reports, replay']
    for i,(title,sub) in enumerate(zip(steps,detail)):
        cx = .0833+i/6
        ax.add_patch(mpl.patches.Rectangle((cx-.074,.29),.148,.48,facecolor='#edf4f6',edgecolor='#99babc',lw=.7))
        ax.text(cx,.59,title,ha='center',va='center',color=INK,weight='bold',fontsize=7.2)
        ax.text(cx,.42,sub,ha='center',va='center',color=TEAL,fontsize=7.1)
        if i:
            ax.annotate('',(cx-.076,.53),(cx-.091,.53),arrowprops=dict(arrowstyle='->',color=INK,lw=.9))
    ax.text(.5,.08,'Three formulations share one physical input per family. The audit uses recorded decisions.',ha='center',fontsize=8,color=GREY)
    DATA[1]=dict(stages=steps,details=detail)


def bars(fig,rect,num,t,methods,label):
    ax = ax_at(fig,rect,106,38,30,7)
    vals = [mean(case_values(t,m)) for m in methods]
    ax.barh(range(len(vals)),vals,color=[COLORS[j] for j in range(len(vals))],height=.59)
    ax.set_yticks(range(len(vals)),[LABELS[m] for m in methods])
    ax.invert_yaxis()
    ax.set_xlim(0,max(vals)*1.15)
    ax.set_xlabel(label)
    grid(ax)
    for i,v in enumerate(vals):
        ax.text(v+max(vals)*.017,i,f'{v:.4f}' if t=='B' else f'{v:,.1f}',va='center',color=INK,fontsize=8.2)
    DATA[num]=[dict(method=m,mean_of_family_medians=v,medians=case_values(t,m)) for m,v in zip(methods,vals)]


def draw(fig,num,rect):
    x,y,w,h=rect
    if num==1:
        return flow(fig,rect)
    if num==2:
        data = list(E['families'].values())
        for i,(key,title) in enumerate([('choices','Eligible assignments'),('nets','Terminal pairs'),('edges','Channel edges')]):
            ax=ax_at(fig,(x+i*w/3,y,w/3,h),44,10,23,25)
            ax.barh(range(6),[v[key] for v in data],color=[BLUE,TEAL]*3,height=.6)
            ax.set_yticks(range(6),F if not i else ['']*6)
            ax.invert_yaxis()
            ax.set_title(title)
            grid(ax)
        DATA[2]=data
    if num in (3,5,8,10):
        t,methods,label={3:('A',A,'Terminal proxy (mm)  ↓'),5:('A',H,'Terminal proxy (mm)  ↓'),
                         8:('B',B,'Normalized hypervolume  ↑'),10:('C',C,'Channel length (mm)  ↓')}[num]
        return bars(fig,rect,num,t,methods,label)
    if num==4:
        ax = ax_at(fig,rect,54,17,25,30)
        DATA[num]={}
        for i,m in enumerate([A[0],A[1],H[0]]):
            vals = case_values('A',m)
            ax.plot(range(6), vals, marker=MARKS[i], color=COLORS[i], lw=1.5,ms=5,label=LABELS[m])
            DATA[num][m]=dict(zip(FAMILY,vals))
        ax.set_xticks(range(6),F)
        ax.set_ylabel('Proxy (mm)  ↓')
        grid(ax,'y')
        ax.legend(ncol=3,loc='lower center',bbox_to_anchor=(.5,1.01))
    if num==7:
        ax = ax_at(fig,rect,51,18,34,28)
        DATA[num]=[]
        for i,m in enumerate(B):
            r = next(r for r in RUNS['B',m] if r['family']=='41915' and r['replicate']==0)
            points=np.asarray(r['front'])
            ax.plot(*points.T,color=COLORS[i],lw=1.2,marker=MARKS[i],ms=5, label=LABELS[m])
            DATA[num].append(dict(run=r['run'],method=m,front=r['front'],solution_ids=r['front_ids']))
        ax.set_xlabel('Terminal proxy (mm)  ↓')
        ax.set_ylabel('Zone misses (count)  ↓')
        ax.set_yticks(range(4,10))
        grid(ax,'both')
        ax.legend(ncol=3,loc='lower center',bbox_to_anchor=(.5,1.01))
    if num==9:
        ax=ax_at(fig,rect,62,14,29,29)
        DATA[num]={}
        for i,m in enumerate(B):
            vals=[mean(case_values('B',m,'hv',j)) for j in range(4)]
            ax.plot(range(4),vals,marker=MARKS[i],color=COLORS[i],lw=1.4,ms=4.7,label=LABELS[m])
            DATA[num][m]=vals
        ax.set_xticks(range(4),['(1, 1)','(1.25, 1.25)','(1.5, 1)','(1, 1.5)'])
        ax.set_ylabel('Dominated area  ↑')
        ax.set_xlabel('Reference coordinates in scaled objective space')
        grid(ax,'y')
        ax.legend(ncol=3,loc='lower center',bbox_to_anchor=(.5,1))
        DATA[num]['references']=[[1,1],[1.25,1.25],[1.5,1],[1,1.5]]
    if num==11:
        ax=ax_at(fig,rect,75,17,29,8)
        diff=np.subtract(case_values('C',C[2]),case_values('C',C[1]))
        eff,lo,hi=contrast('C',C[2],C[1],'proxy-vs-feedback')
        ax.axvline(0,color=GREY,lw=.9,ls='--')
        ax.scatter(diff,range(6),color=BLUE,s=25,zorder=3)
        ax.errorbar(eff,6.4,xerr=[[eff-lo],[hi-eff]],fmt='D',color=GOLD,lw=1.6,ms=5,capsize=3)
        ax.set_yticks([*range(6),6.4],F+['Mean / CI'])
        ax.set_ylim(7,-.6)
        ax.set_xlim(-325,30)
        grid(ax)
        ax.set_xlabel('Feedback minus proxy (mm)  ← shorter with feedback')
        DATA[num]=dict(family_differences=dict(zip(FAMILY,diff.tolist())),mean=eff,interval=[lo,hi])
    if num==12:
        ax=ax_at(fig,rect,112,15,32,10)
        DATA[num]=[]
        samples=[]
        for t,methods in METHODS.items():
            for m in methods:
                values=[r['ms'] for r in RUNS[t,m]]
                samples.append(values)
                DATA[num].append(dict(track=t,method=m,runs=[r['run'] for r in RUNS[t,m]],wall_ms=values))
        bp=ax.boxplot(samples,orientation='horizontal',patch_artist=True,widths=.62,showfliers=True,
                      medianprops={'color':INK,'linewidth':1.1},whiskerprops={'color':GREY},
                      capprops={'color':GREY},flierprops={'markersize':2.2,'markeredgecolor':GREY})
        for patch,item in zip(bp['boxes'],DATA[num]):
            patch.set_facecolor({'A':'#9ac4e2','B':'#8acfc2','C':'#edb78b'}[item['track']])
            patch.set_edgecolor(GREY)
        ax.set_yticks(range(1,len(samples)+1),[r['track']+'  '+LABELS[r['method']] for r in DATA[num]],fontsize=7.6)
        ax.set_xscale('log')
        ax.set_xticks([3,10,30,100,300,1000])
        ax.xaxis.set_major_formatter(FuncFormatter(lambda v,_: f'{v:g}'))
        ax.set_xlim(2,2000)
        ax.invert_yaxis()
        ax.set_xlabel('Method wall time (ms, logarithmic)  ↓')
        grid(ax)
    if num==6:
        ax=ax_at(fig,rect,52,18,32,28)
        DATA[num]=[]
        for i,m in enumerate([A[1],H[0],A[0]]):
            r=next(r for r in RUNS['A',m] if r['family']=='41915' and r['replicate']==0)
            curve=[]
            for ns,v,sid in r['trace']:
                if not curve or v<curve[-1][1]:
                    curve.append((ns/1e6,v,sid))
            assert curve[-1][1]==r['score']
            xs=[q[0] for q in curve]
            ys=[q[1] for q in curve]
            ax.step(xs+[r['cap_ms']],ys+[ys[-1]],where='post',color=COLORS[i],lw=1.5,label=LABELS[m])
            ax.scatter(xs,ys,color=COLORS[i],s=9,marker=MARKS[i])
            DATA[num].append(dict(method=m,run=r['run'],improvements=curve,cap_ms=r['cap_ms']))
        ax.set_ylabel('Proxy (mm)  ↓')
        ax.set_xlabel('Elapsed method time (ms)')
        ax.set_xlim(0,1500)
        ax.legend(ncol=3,loc='lower center',bbox_to_anchor=(.5,1))
        grid(ax,'both')


def generate_plots():
    for i,h in enumerate(HEIGHTS,1):
        fig=Figure(figsize=(502/72,h/72),facecolor='white')
        FigureCanvasAgg(fig)
        draw(fig,i,(0,0,502,h))
        name=f'figure_{i:02d}'
        for ext in ('pdf','svg','png'):
            meta={'CreationDate':None,'ModDate':None} if ext=='pdf' else {'Date':None} if ext=='svg' else None
            fig.savefig(HERE/'figures'/(name+'.'+ext),dpi=400,metadata=meta)
        (HERE/'figure-data'/(name+'.json')).write_text(json.dumps(DATA[i],indent=2,ensure_ascii=False)+'\n')


if __name__=='__main__':
    generate_plots()
