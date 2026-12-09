"""Editable Word export using the same A4 typography as resume-professional.css."""
import io
import os
import re
import shutil
import subprocess
from .external_programs import run_program
import tempfile
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

from .resumegen import TITLES, blocks_of, date_range, lines, month, prepare_output
from .resume_appearance import accent_color, avatar_bytes


def build_professional(data, variant='standard'):
    if variant == 'reference':
        from .resume_reference import build_word
        return build_word(data)
    data = prepare_output(data)
    compact, project_style = variant == 'compact', variant == 'project'
    single = (data.get('career') or {}).get('pageMode') == 'single'
    accent = accent_color((data.get('resumeSetting') or {}).get('singleAccent'))[1:]
    portrait = avatar_bytes({**data, 'resumeSetting': {**(data.get('resumeSetting') or {}), 'currentTemplate':f'pro-{variant}'}})
    top, side = {'standard': (46, 52), 'project': (38, 48), 'compact': (34, 44)}[variant]
    doc = Document()
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Cm(21), Cm(29.7)
    sec.top_margin = sec.bottom_margin = Pt(top * .75)
    sec.left_margin = sec.right_margin = Pt(side * .75)
    sec.header_distance = sec.footer_distance = Pt(0)
    width = sec.page_width - sec.left_margin - sec.right_margin
    if single:
        for container in (sec.header, sec.footer):
            p = container.paragraphs[0]
            p.paragraph_format.left_indent = -sec.left_margin
            p.paragraph_format.right_indent = -sec.right_margin
            p.paragraph_format.space_before = p.paragraph_format.space_after = Pt(0)
            p.paragraph_format.line_spacing = Pt(6)
            shade = OxmlElement('w:shd'); shade.set(qn('w:fill'), accent); p._p.get_or_add_pPr().append(shade)
            p.add_run(' ').font.size = Pt(1)
    normal = doc.styles['Normal']
    normal.font.name = 'Microsoft YaHei'
    normal.font.size = Pt(10.5)
    normal.font.color.rgb = RGBColor.from_string('252525')
    normal._element.get_or_add_rPr().rFonts.set(qn('w:eastAsia'), 'Microsoft YaHei')
    normal.paragraph_format.space_before = normal.paragraph_format.space_after = Pt(0)
    normal.paragraph_format.line_spacing = Pt(14 * (1.45 if compact else 1.55) * .75)
    normal.paragraph_format.widow_control = False
    # Explicit custom numbering gives wrapped bullet lines a real hanging indent.
    numbering = doc.part.numbering_part.element
    aid = max([int(x.get(qn('w:abstractNumId'))) for x in numbering.findall(qn('w:abstractNum'))] + [-1]) + 1
    nid = max([int(x.get(qn('w:numId'))) for x in numbering.findall(qn('w:num'))] + [0]) + 1
    abstract = OxmlElement('w:abstractNum'); abstract.set(qn('w:abstractNumId'), str(aid))
    level = OxmlElement('w:lvl'); level.set(qn('w:ilvl'), '0')
    for tag, value in (('start', '1'), ('numFmt', 'bullet'), ('lvlText', '•'), ('lvlJc', 'left')):
        el = OxmlElement('w:' + tag); el.set(qn('w:val'), value); level.append(el)
    abstract.append(level); numbering.append(abstract)
    num = OxmlElement('w:num'); num.set(qn('w:numId'), str(nid))
    el = OxmlElement('w:abstractNumId'); el.set(qn('w:val'), str(aid)); num.append(el); numbering.append(num)

    def run(p, text, size=10.5, bold=False, color='252525'):
        r = p.add_run(str(text or '')); r.bold = bold; r.font.size = Pt(size); r.font.color.rgb = RGBColor.from_string(color)
        return r

    current = doc
    def paragraph(before=0, after=0, keep=False, container=None):
        container = container if container is not None else current
        p = container.paragraphs[0] if container is not doc and len(container.paragraphs) == 1 and not container.paragraphs[0].text else container.add_paragraph()
        pf = p.paragraph_format
        pf.space_before, pf.space_after = Pt(before), Pt(after)
        pf.keep_with_next = keep
        return p

    def rule(p, color='D5D5D5', size=6, space=3, side='bottom'):
        borders = p._p.get_or_add_pPr().find(qn('w:pBdr'))
        if borders is None: borders = OxmlElement('w:pBdr'); p._p.get_or_add_pPr().append(borders)
        edge = OxmlElement('w:' + side)
        for key, value in (('val','single'),('sz',str(size)),('space',str(space)),('color',color)):
            edge.set(qn('w:' + key), value)
        borders.append(edge)

    def bullet(text, project=False, numeric=False, split=True):
        for line in lines(text) if split else [str(text or '')]:
            p = paragraph(before=.75 if compact else 1.5)
            p.paragraph_format.keep_together = True
            left = 0
            p.paragraph_format.left_indent = Pt(14.25 + left)
            p.paragraph_format.first_line_indent = Pt(-12.75)
            p.paragraph_format.tab_stops.add_tab_stop(Pt(14.25 + left))
            props = OxmlElement('w:numPr')
            for tag, value in (('ilvl','0'),('numId',str(nid))):
                el = OxmlElement('w:' + tag); el.set(qn('w:val'), value); props.append(el)
            p._p.get_or_add_pPr().append(props)
            if numeric:
                for part in re.split(r'(\d+(?:\.\d+)?(?:%|％|ms|秒|个|条|倍|万|GB|MB)?)', line):
                    if part: run(p, part, bold=bool(re.match(r'^\d', part)))
            else: run(p, line)

    pi = data.get('personalInfo') or {}
    position = pi.get('applicationPosition') or ('算法工程' if (data.get('career') or {}).get('direction') == 'algorithm' else 'AI 应用开发')
    contacts = [str(v) for v in (pi.get('phone'),pi.get('email'),pi.get('website'),' · '.join(str(v) for v in (pi.get('university'),pi.get('major')) if v)) if v]
    if single:
        table = doc.add_table(rows=1, cols=2 if portrait else 1); table.autofit = False
        table.columns[0].width = width - Pt(60) if portrait else width
        if portrait: table.columns[1].width = Pt(60)
        for i, cell in enumerate(table.rows[0].cells):
            cell.width = table.columns[i].width
            margins = OxmlElement('w:tcMar')
            for edge in ('top','left','bottom','right'):
                el = OxmlElement('w:' + edge); el.set(qn('w:w'),'0'); el.set(qn('w:type'),'dxa'); margins.append(el)
            cell._tc.get_or_add_tcPr().append(margins)
        left = table.cell(0,0)
        p = left.paragraphs[0]; p.paragraph_format.line_spacing = Pt((29 if compact else 32) * 1.2 * .75)
        run(p,pi.get('name') or '姓名',21.75 if compact else 24,True,'111111')
        p = paragraph(before=4.5,container=left); p.paragraph_format.line_spacing = Pt(14 * (1.45 if compact else 1.55) * .75)
        run(p,position,10.5,color='333333')
        p = paragraph(before=5.25,container=left); p.paragraph_format.line_spacing = Pt(12 * (1.45 if compact else 1.55) * .75)
        run(p,'    '.join(contacts),9,color='555555')
        if portrait:
            p = table.cell(0,1).paragraphs[0]; p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
            # Exact body line spacing clips inline pictures to one text line.
            p.paragraph_format.line_spacing = 1.0
            p.add_run().add_picture(io.BytesIO(portrait),width=Pt(45),height=Pt(60))
        p = paragraph(after=(13 if compact else 14 if project_style else 20) * .75)
        p.paragraph_format.line_spacing = Pt(1); run(p,'',1); rule(p,accent,9,8 if compact else 12)
    elif project_style:
        # Two fixed columns match the compact page header in the project template.
        table = doc.add_table(rows=1, cols=2); table.autofit = False
        for cell in table.rows[0].cells:
            cell.width = int(width / 2)
            margins = OxmlElement('w:tcMar')
            for edge in ('top','left','bottom','right'):
                el=OxmlElement('w:' + edge); el.set(qn('w:w'), '0'); el.set(qn('w:type'),'dxa'); margins.append(el)
            cell._tc.get_or_add_tcPr().append(margins)
        left,right = table.rows[0].cells
        p=left.paragraphs[0]; p.paragraph_format.line_spacing=Pt(28.8); run(p,pi.get('name') or '姓名',24,True,'111111')
        p=paragraph(before=4.5,container=left); run(p,position,10.5,color='333333')
        p=right.paragraphs[0]; p.alignment=WD_ALIGN_PARAGRAPH.RIGHT; p.paragraph_format.line_spacing=Pt(13.95)
        # Combine contact values when they fit the 337px column; otherwise wrap naturally.
        contact_lines=[]; contact_line=''
        available = width / 12700 / 2 - 15  # EMU to points.
        for value in contacts:
            proposed = contact_line + ('    ' if contact_line else '') + value
            estimated = sum(9 if ord(c)>127 else 4.5 for c in proposed)
            if contact_line and estimated>available: contact_lines.append(contact_line); contact_line=value
            else: contact_line=proposed
        if contact_line: contact_lines.append(contact_line)
        run(p,'\n'.join(contact_lines),9,color='555555')
        p=paragraph(after=10.5); p.paragraph_format.line_spacing=Pt(1); run(p,'',1); rule(p,'222222',9,9)
    else:
        p=paragraph(keep=True); p.paragraph_format.line_spacing=Pt((29 if compact else 32)*1.2*.75)
        p.paragraph_format.tab_stops.add_tab_stop(width, WD_TAB_ALIGNMENT.RIGHT)
        run(p,pi.get('name') or '姓名',21.75 if compact else 24,True,'111111'); run(p,'\t' + position,11.25,color='333333')
        p=paragraph(before=5.25 if compact else 8.25,after=9.75 if compact else 15,keep=True)
        p.paragraph_format.line_spacing=Pt(12*(1.45 if compact else 1.55)*.75)
        run(p,'    '.join(contacts),9,color='555555'); rule(p,'222222',9,8 if compact else 13)

    def heading(text):
        p=paragraph(before=(11 if compact else 14 if project_style else 15)*.75,after=(5 if compact else 8)*.75,keep=True)
        size=12 if compact else 12.75
        p.paragraph_format.line_spacing=Pt(size*(1.45 if compact else 1.55))
        run(p,text,size,True,accent if single else '111111'); rule(p,accent if single else '333333' if project_style and text == TITLES['projects'] else 'D5D5D5',9 if single and compact else 6,3)

    def entry(title, role='', date='', project=False):
        p=paragraph(before=(12 if project and project_style else 7 if compact else 10)*.75,after=3,keep=True)
        p.paragraph_format.tab_stops.add_tab_stop(width - Pt(9) if project and project_style else width,WD_TAB_ALIGNMENT.RIGHT)
        p.paragraph_format.line_spacing=Pt((15 if project and project_style else 14)*1.45*.75)
        run(p,title,11.25 if project and project_style else 10.5,True,accent if single and project else '171717')
        if role: run(p,'   ' + role,9,color='555555')
        if date: run(p,'\t' + date,9,color='666666')

    seen=set()
    from .resume_layout import custom_sections, section_order, section_options
    custom = custom_sections(data)
    for key in section_order(data):
        if key not in TITLES and key not in custom or key in seen: continue
        seen.add(key)
        title, visible = section_options(data, key, TITLES.get(key, '补充经历'))
        if not visible: continue
        if key in custom:
            items = [i for i in custom[key].get('items') or [] if i.get('title') or i.get('description')]
            if items:
                heading(title)
                for item in items:
                    if item.get('title') or item.get('date'): entry(item.get('title'), date=month(item.get('date')))
                    bullet(item.get('description'))
            continue
        if key == 'summary':
            if str(data.get(key) or '').strip(): heading(title); run(paragraph(),data[key])
            continue
        field={'education':'school','projects':'projectName','workExperience':'company','skills':'skillName','honors':'honorName'}[key]
        items=[i for i in data.get(key,[]) if str(i.get(field) or '').strip()]
        if not items: continue
        heading(title)
        for item in items:
            if key == 'skills': bullet(item[field],split=False); continue
            if key == 'projects' and project_style:
                table=doc.add_table(rows=1,cols=1); table.autofit=False
                cell=table.cell(0,0); cell.width=width
                props=cell._tc.get_or_add_tcPr()
                borders=OxmlElement('w:tcBorders'); edge=OxmlElement('w:left')
                for k,v in (('val','single'),('sz','12'),('color',accent if single else 'DDDDDD')): edge.set(qn('w:'+k),v)
                borders.append(edge); props.append(borders)
                margins=OxmlElement('w:tcMar')
                for side_name,value in (('top','0'),('left','180'),('bottom','105'),('right','0')):
                    el=OxmlElement('w:'+side_name); el.set(qn('w:w'),value); el.set(qn('w:type'),'dxa'); margins.append(el)
                props.append(margins); current=cell
            role=' · '.join(str(v) for v in (item.get('degree'),item.get('major')) if v) if key == 'education' else item.get('role') if key == 'projects' else item.get('position') if key == 'workExperience' else ''
            entry(item[field],role,month(item.get('date')) if key == 'honors' else date_range(item),key == 'projects')
            if key == 'projects':
                for b in blocks_of(item):
                    if not b['visible'] or not b['text'].strip(): continue
                    inline=b['key'] in ('intro','stack')
                    p=paragraph(before=(3 if compact else 4)*.75 if inline else 4.5,after=1.5 if not inline else 0,keep=not inline)
                    p.paragraph_format.line_spacing=Pt((12 if not inline or b['key']=='stack' and not single else 14)*(1.45 if compact else 1.55)*.75)
                    run(p,b['label'] + ('：' if inline else ''),9 if not inline else 9.75,True,'555555' if not inline else '353535')
                    if inline: run(p,b['text'],9 if b['key']=='stack' and not single else 10.5,color='555555')
                    else: bullet(b['text'],True,True)
                current=doc
            elif key == 'workExperience': bullet(item.get('description'))
            elif key == 'education' and item.get('description'): bullet(item['description'])
            elif key == 'honors' and item.get('description'): run(paragraph(),item['description'])
    return doc


def check_single_page(doc, data, variant):
    """Verify Word's own pagination with LibreOffice if installed, PDF otherwise."""
    if (data.get('career') or {}).get('pageMode') != 'single': return 'multi'
    from pypdf import PdfReader
    executable = shutil.which('soffice')
    bundled = Path(__file__).resolve().parents[1] / 'tools' / 'LibreOffice' / 'program' / 'soffice.com'
    if bundled.is_file():
        executable = str(bundled)
    if not executable:
        executable = next((str(p) for p in [Path(os.environ.get('PROGRAMFILES','')) / 'LibreOffice/program/soffice.com', Path('/Applications/LibreOffice.app/Contents/MacOS/soffice')] if p.is_file()),None)
    if not executable:
        from .resumegen import export_pdf
        export_pdf(data,variant)
        return 'pdf-preflight'
    with tempfile.TemporaryDirectory(prefix='pm-resume-word-') as folder:
        root=Path(folder); source=root/'resume.docx'; doc.save(source)
        result=run_program([executable, '-env:UserInstallation=' + (root/'profile').as_uri(), '--headless','--convert-to','pdf','--outdir',str(root),str(source)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=50,creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
        pdf=root/'resume.pdf'
        if result.returncode or not pdf.is_file(): raise RuntimeError('Word 分页检查失败，请重试或使用多页模式')
        if len(PdfReader(io.BytesIO(pdf.read_bytes())).pages) != 1: raise ValueError('Word 内容仍超过一页，请减少要点或项目、选择紧凑版式，或切换多页模式')
    return 'word-rendered'
