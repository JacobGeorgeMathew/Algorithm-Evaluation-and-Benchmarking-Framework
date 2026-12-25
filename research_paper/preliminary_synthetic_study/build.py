"""Render the editable manuscript, numbered citations and vector artwork without TeX."""
import re
import sys
from itertools import accumulate
from matplotlib.lines import Line2D
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.figure import Figure
from matplotlib.font_manager import FontProperties

from study import HERE, TABLES, generate_tables
from plots import INK, TEAL, GREY, BLUE, HEIGHTS, draw, generate_plots

NAME='PanelFlow_Preliminary_Research_Paper'
W,H=595.28,841.89
X=46.64
BODY=502
TOP=778
BOTTOM=54
SERIF='DejaVu Serif'
SANS='DejaVu Sans'
CAPTIONS={}


def references():
    records = (HERE/'references.bib').read_text().strip().split('\n\n')
    for index, entry in enumerate(records,1):
        fields={key: val.replace('{','').replace('}','').replace('--','–')
                for key,val in re.findall(r'^  (\w+) = \{(.+)\},?$',entry,re.M)}
        names=[]
        for name in fields['author'].split(' and '):
            surname, given = name.rsplit(', ',1)
            names.append(' '.join(n[0]+'.' for n in given.split())+' '+surname)
        venue=fields.get('journal',fields.get('booktitle',fields.get('publisher',fields.get('note'))))
        if 'series' in fields:
            venue+=', '+fields['series']
        if 'volume' in fields:
            venue+=', vol. '+fields['volume']
        if 'number' in fields:
            venue+=', no. '+fields['number']
        if 'pages' in fields:
            venue+=', pp. '+fields['pages']
        if 'note' in fields and 'journal' in fields:
            venue+=', online publication'
        if 'eprint' in fields:
            venue+=', '+fields['eprint']
        title=fields['title']
        link='https://doi.org/'+fields['doi'] if 'doi' in fields else fields['url']
        identifier='doi.org/'+fields['doi'] if 'doi' in fields else ('arXiv:'+fields['eprint'] if 'eprint' in fields else 'Book record' if 'publisher' in fields else 'Journal record')
        yield f"[{index}]  {', '.join(names)}. {title}. {venue}, {fields['year']}. {identifier}", link


class Page:
    def __init__(self,number):
        self.number=number
        self.fig=Figure(figsize=(W/72,H/72),dpi=72,facecolor='white')
        self.canvas=FigureCanvasAgg(self.fig)
        self.renderer=self.canvas.get_renderer()
        self.y=TOP
        self.size=10.25
        self.leading=14.25
        self.layout=True
        self.min_space=0

    def width(self,text,size,font=SANS,weight='normal'):
        prop=FontProperties(family=font,size=size,weight=weight)
        return self.renderer.get_text_width_height_descent(text,prop,False)[0]

    def text(self,x,y,s,size,font=SANS,weight='normal',color=INK,align='left',url=None):
        if self.layout:
            return
        self.fig.text(x/W,y/H,s,ha=align,va='baseline',family=font,weight=weight,
                      fontsize=size,color=color,url=url,parse_math=False)

    def line(self,x0,x1,y,color='#b7cad1',lw=.65):
        if self.layout:
            return
        self.fig.add_artist(Line2D([x0/W,x1/W],[y/H,y/H],
                            transform=self.fig.transFigure,color=color,lw=lw))

    def wrap(self,s,size,font,weight,width):
        lines=[]
        current=''
        for word in s.split():
            attempt=(current+' '+word).strip()
            if current and self.width(attempt,size,font,weight)>width:
                lines.append(current)
                current=word
            else:
                current=attempt
        if current:
            lines.append(current)
        return lines

    def paragraph(self,s,size=None,font=SERIF,weight='normal',color=INK,lead=None,after=7,uri=None):
        size=size or self.size
        lead=lead or self.leading
        for row in self.wrap(s,size,font,weight,BODY-1):
            self.y-=lead
            self.text(X,self.y,row,size,font,weight,color,url=uri)
        self.y-=after

    def table(self,n):
        caption,header,rows,widths,note=TABLES[n]
        self.paragraph(f'Table {n}. '+caption,9.2,SANS,'bold',INK,12,7)
        xs=[X+BODY*v/sum(widths) for v in [0,*accumulate(widths)]]
        size=8.6
        while any(self.width(value,size,SANS,'bold' if r==0 else 'normal')>xs[i+1]-xs[i]-6
                  for r,row in enumerate([header,*rows]) for i,value in enumerate(row)):
            size-=.1
        assert size>=7.3,(n,size)
        height=14.5 if len(rows)<12 else 13.6
        self.line(X,X+BODY,self.y,TEAL,1.1)
        for r,row in enumerate([header,*rows]):
            self.y-=height
            for i,value in enumerate(row):
                if i==0 or n==1:
                    pos,align=xs[i]+2,'left'
                else:
                    pos,align=xs[i+1]-3,'right'
                self.text(pos,self.y+4.3,value,size,SANS,'bold' if not r else 'normal',
                          TEAL if not r else INK,align)
            if r==0 or r==len(rows):
                self.line(X,X+BODY,self.y,TEAL if r==len(rows) else GREY,.7)
            elif r%2==0:
                self.line(X,X+BODY,self.y,'#dce6eb',.35)
        self.paragraph(note,8.2,SANS,'normal',GREY,11,9)

    def picture(self,n,caption):
        self.y-=HEIGHTS[n-1]
        if not self.layout:
            draw(self.fig,n,(X,self.y,BODY,HEIGHTS[n-1]))
        self.paragraph(f'Figure {n}. '+caption,8.6,SANS,'normal',GREY,11.5,10)

    def show(self,blocks):
        self.y=TOP
        for block in blocks:
            if block.startswith('# '):
                self.paragraph(block[2:],20.5,SERIF,'bold',INK,25,12)
            elif block.startswith('## '):
                self.paragraph(block[3:],15.5,SANS,'bold',INK,21,6)
            elif block.startswith('### '):
                self.paragraph(block[4:],11.3,SANS,'bold',TEAL,16,4)
            elif block.startswith('@subtitle '):
                self.paragraph(block[10:],9.6,SANS,'bold',TEAL,13,11)
            elif block.startswith('@keywords '):
                self.paragraph(block[10:],8.4,SANS,'normal',TEAL,11,10)
            elif block.startswith('@table '):
                self.table(int(block.split()[1]))
            elif block.startswith('@fig '):
                _,n,caption=block.split(' ',2)
                self.picture(int(n),caption)
            elif block.startswith('@eq '):
                _,num,formula=block.split(' ',2)
                self.y-=22
                if not self.layout:
                    self.fig.text((W/2)/W,self.y/H,'$'+formula+'$',ha='center',va='center',fontsize=12,color=INK)
                self.text(X+BODY,self.y-3,'('+num+')',9,align='right')
                self.y-=16
            elif block=='@references':
                for ref,link in references():
                    self.paragraph(ref,9.5,SANS,'normal',INK,13.8,11,link)
            else:
                self.paragraph(block)
        return self.y-BOTTOM

    def render(self,blocks,pages):
        available=self.show(blocks)
        while available<0 and self.size>9.25:
            self.size-=.1
            self.leading-=.21
            available=self.show(blocks)
        assert available>=0, (self.number,available)
        self.layout=False
        self.text(X,805,'PANELFLOW     /     SYNTHETIC BENCHMARK STUDY',8.2,SANS,'bold',TEAL)
        self.text(X+BODY,805,'PRELIMINARY MANUSCRIPT',8.1,SANS,'normal',GREY,'right')
        self.line(X,X+BODY,794)
        self.line(X,X+BODY,40)
        self.text(X,24,'Electrical control panel layout design    •    Academic review copy',8.1,SANS,'normal',GREY)
        self.text(X+BODY,24,f'{self.number:02d}   /   {pages:02d}',8.4,SANS,'bold',INK,'right')
        self.show(blocks)
        self.canvas.draw()
        for a in self.fig.axes:
            bounds=a.get_tightbbox(self.renderer)
            assert bounds.xmin>=X-2 and bounds.xmax<=X+BODY+2,(self.number,bounds)
        print(f'page {self.number:02d}  body {self.size:.2f} pt  free {available:.1f} pt')
        return self.fig


def build():
    generate_tables()
    if '--layout' not in sys.argv:
        generate_plots()
    text=(HERE/(NAME+'.md')).read_text()
    pages=[p.strip().split('\n\n') for p in text.split('\n@page\n')]
    assert sorted(map(int,re.findall(r'^@fig (\d+)',text,re.M)))==list(range(1,13))
    assert sorted(map(int,re.findall(r'^@table (\d+)',text,re.M)))==list(range(1,11))
    assert set(map(int,re.findall(r'\[(\d+)\]',text)))==set(range(1,len(list(references()))+1))
    meta={'Title':text.splitlines()[0][2:],'Subject':'PanelFlow preliminary research manuscript',
          'CreationDate':None,'ModDate':None}
    path=HERE/(NAME+'.pdf')
    if '--check' in sys.argv:
        for n,blocks in enumerate(pages,1):
            print(n,Page(n).show(blocks))
        return
    with PdfPages(path,metadata=meta) as pdf:
        for n,blocks in enumerate(pages,1):
            pdf.savefig(Page(n).render(blocks,len(pages)))


if __name__=='__main__':
    build()
