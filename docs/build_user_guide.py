from pathlib import Path
import re
from docx import Document
from docx.shared import Inches, Pt, RGBColor
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_CELL_VERTICAL_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'dist/docs'
OUT.mkdir(parents=True,exist_ok=True)
doc=Document()
section=doc.sections[0]
section.page_width=Inches(8.5); section.page_height=Inches(11)
section.top_margin=Inches(.64); section.bottom_margin=Inches(.62)
section.left_margin=section.right_margin=Inches(.77)
section.header_distance=section.footer_distance=Inches(.28)

for name in ['Normal','Title','Subtitle','Heading 1','Heading 2','Heading 3','List Bullet','List Number']:
    s=doc.styles[name]; s.font.name='Microsoft YaHei'; s.font.color.rgb=RGBColor(0,0,0)
    s.element.get_or_add_rPr().rFonts.set(qn('w:eastAsia'),'Microsoft YaHei')
    s.font.size=Pt(11)
    s.paragraph_format.space_after=Pt(6)
    s.paragraph_format.line_spacing=1.23
    s.paragraph_format.widow_control=True
doc.styles['Title'].font.size=Pt(28)
doc.styles['Title'].font.bold=True
doc.styles['Title'].paragraph_format.space_after=Pt(12)
for name,size in [('Heading 1',20),('Heading 2',14),('Heading 3',12)]:
    s=doc.styles[name]; s.font.size=Pt(size); s.font.bold=True
    s.paragraph_format.space_before=Pt(10); s.paragraph_format.space_after=Pt(7)
    s.paragraph_format.keep_with_next=True
doc.styles['Heading 1'].paragraph_format.space_before=Pt(4)
for name in ['List Bullet','List Number']:
    doc.styles[name].paragraph_format.space_after=Pt(5)
header=section.header.paragraphs[0]
header.text='个人记忆助手  |  使用说明'
header.style=doc.styles['Normal']; header.runs[0].font.size=Pt(8)
header.paragraph_format.space_after=Pt(0)
footer=section.footer.paragraphs[0]
footer.alignment=WD_ALIGN_PARAGRAPH.RIGHT
r=footer.add_run('Windows 1.0.26  ·  '); r.font.size=Pt(8)
f=OxmlElement('w:fldSimple'); f.set(qn('w:instr'),'PAGE'); footer._p.append(f)

def inline(p,text):
    for chunk in re.split(r'(\*\*.*?\*\*|`.*?`)',text):
        if not chunk: continue
        if chunk.startswith('**'):
            r=p.add_run(chunk[2:-2]); r.bold=True
        elif chunk.startswith('`'):
            r=p.add_run(chunk[1:-1]); r.font.name='Consolas'; r.font.size=Pt(9.5)
        else: p.add_run(chunk)

def table(lines):
    rows=[[v.strip() for v in line.strip().strip('|').split('|')] for line in lines]
    rows=[r for r in rows if not all(re.fullmatch('[: -]+',v) for v in r)]
    t=doc.add_table(rows=0,cols=len(rows[0])); t.alignment=WD_TABLE_ALIGNMENT.CENTER; t.autofit=False
    widths=[5.58,1.38] if rows[0][1]=='页码' else [1.45,5.51]
    for c,w in zip(t.columns,widths): c.width=Inches(w)
    borders=OxmlElement('w:tblBorders')
    for edge in ['top','left','bottom','right','insideH','insideV']:
        el=OxmlElement('w:'+edge); el.set(qn('w:val'),'single'); el.set(qn('w:sz'),'5'); el.set(qn('w:color'),'D9D9D9'); borders.append(el)
    t._tbl.tblPr.append(borders)
    for i,values in enumerate(rows):
        cells=t.add_row().cells
        trpr=cells[0]._tc.getparent().get_or_add_trPr()
        cant=OxmlElement('w:cantSplit'); trpr.append(cant)
        if i==0: trpr.append(OxmlElement('w:tblHeader'))
        for j,(cell,value) in enumerate(zip(cells,values)):
            cell.width=Inches(widths[j]); cell.vertical_alignment=WD_CELL_VERTICAL_ALIGNMENT.CENTER
            pr=cell._tc.get_or_add_tcPr(); m=OxmlElement('w:tcMar')
            for edge,num in [('top',45),('bottom',45),('left',110),('right',110)]:
                e=OxmlElement('w:'+edge); e.set(qn('w:w'),str(num)); e.set(qn('w:type'),'dxa'); m.append(e)
            pr.append(m)
            shade=OxmlElement('w:shd'); shade.set(qn('w:fill'),'25364A' if i==0 else ('F2F5F8' if i%2 else 'FFFFFF')); pr.append(shade)
            p=cell.paragraphs[0]; p.paragraph_format.space_after=Pt(0); p.paragraph_format.line_spacing=1.12
            if (j==1 and rows[0][1]=='页码') or (j==0 and rows[0][0]=='角色'): p.alignment=WD_ALIGN_PARAGRAPH.CENTER
            inline(p,value)
            for r in p.runs:
                r.font.size=Pt(10)
                if i==0: r.bold=True; r.font.color.rgb=RGBColor(255,255,255)

lines=(ROOT/'docs/USER_GUIDE_1.0.26.md').read_text(encoding='utf-8').splitlines()
i=0
break_before=False
while i<len(lines):
    line=lines[i].strip()
    if line=='<!-- pagebreak -->': break_before=True
    elif not line: pass
    elif line.startswith('|'):
        block=[]
        while i<len(lines) and lines[i].strip().startswith('|'):
            block.append(lines[i]); i+=1
        table(block); continue
    elif line.startswith('# '): inline(doc.add_paragraph(style='Title'),line[2:])
    elif line.startswith('## '):
        p=doc.add_paragraph(style='Heading 1' if i>40 else 'Heading 2')
        if break_before: p.paragraph_format.page_break_before=True; break_before=False
        inline(p,line[3:])
    elif line.startswith('### '): inline(doc.add_paragraph(style='Heading 3'),line[4:])
    elif line.startswith('- '): inline(doc.add_paragraph(style='List Bullet'),line[2:])
    elif re.match(r'^\d+\. ',line):
        # Keep visible numbering scoped to each sequence rather than Word's global list counter.
        p=doc.add_paragraph(); p.paragraph_format.left_indent=Inches(.14); p.paragraph_format.first_line_indent=Inches(-.14); inline(p,line)
    else: inline(doc.add_paragraph(),line)
    i+=1
doc.core_properties.title='个人记忆助手使用说明'
doc.core_properties.subject='Windows 1.0.26 功能与操作指南'
doc.core_properties.author='Personal Memory'
doc.core_properties.keywords='记忆 待办 Agent 学术PPT 使用说明'
for tree in [doc._element,doc.styles.element]:
    for border in list(tree.iter(qn('w:pBdr'))): border.getparent().remove(border)
target=OUT/'个人记忆助手使用说明-1.0.26.docx'
doc.save(target)
print(target)
