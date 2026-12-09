"""Editable A4 Word layout matching the reference preview and searchable PDF."""
import io
import re
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor
from .resume_layout import personal_fields, custom_sections, section_order, section_options, reference_blocks
from .resume_appearance import accent_color, avatar_bytes
from .resumegen import prepare_output, TITLES, date_range, month, lines


def build_word(source):
    data = prepare_output(source)
    doc = Document()
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Cm(21), Cm(29.7)
    sec.top_margin = sec.bottom_margin = Pt(25.5)
    sec.left_margin = sec.right_margin = Pt(19.5)
    sec.header_distance = sec.footer_distance = Pt(0)
    width = sec.page_width - sec.left_margin - sec.right_margin
    accent = accent_color((data.get('resumeSetting') or {}).get('singleAccent'))[1:]
    style = doc.styles['Normal']
    style.font.name = 'Microsoft YaHei'; style.font.size = Pt(10.5)
    style._element.get_or_add_rPr().rFonts.set(qn('w:eastAsia'), 'Microsoft YaHei')
    pf = style.paragraph_format
    pf.space_before = pf.space_after = Pt(0); pf.line_spacing = Pt(14.7)
    pf.widow_control = False

    def text(p, value, size=10.5, bold=False, color='202020'):
        r = p.add_run(str(value or '')); r.bold = bold
        r.font.size = Pt(size); r.font.color.rgb = RGBColor.from_string(color)
        return r

    def para(container=doc, before=0, after=0, keep=False):
        p = container.add_paragraph()
        p.paragraph_format.space_before = Pt(before)
        p.paragraph_format.space_after = Pt(after)
        p.paragraph_format.keep_with_next = keep
        return p

    def table(container, widths):
        t = container.add_table(rows=1, cols=len(widths)); t.autofit = False
        for column, cell, w in zip(t.columns, t.rows[0].cells, widths):
            column.width = cell.width = w
            cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.TOP
            props = cell._tc.get_or_add_tcPr(); margins = OxmlElement('w:tcMar')
            for edge in ('top', 'left', 'bottom', 'right'):
                el = OxmlElement('w:' + edge); el.set(qn('w:w'), '0'); el.set(qn('w:type'), 'dxa'); margins.append(el)
            props.append(margins)
        return t

    def heading(container, title):
        p = para(container, before=7, after=5, keep=True)
        p.paragraph_format.line_spacing = Pt(22)
        r = text(p, '  ' + title + '  ', 12, True, 'FFFFFF')
        shade = OxmlElement('w:shd'); shade.set(qn('w:fill'), accent); r._r.get_or_add_rPr().append(shade)
        borders = OxmlElement('w:pBdr'); edge = OxmlElement('w:bottom')
        for k, v in (('val', 'single'), ('sz', '6'), ('color', accent), ('space', '3')): edge.set(qn('w:' + k), v)
        borders.append(edge); p._p.get_or_add_pPr().append(borders)
        return p

    def bullets(value, size=10.5, marker='•', bold_numbers=False):
        for line in lines(value):
            p = para(before=1)
            p.paragraph_format.line_spacing = Pt(size * 1.4)
            p.paragraph_format.left_indent = Pt(12)
            p.paragraph_format.first_line_indent = Pt(-12)
            p.paragraph_format.keep_together = True
            text(p, marker + '  ', size)
            for part in re.split(r'(\d+(?:\.\d+)?(?:%|％|ms|秒|个|条|倍|万|GB|MB)?)', line) if bold_numbers else [line]:
                text(p, part, size, bold_numbers and bool(re.match(r'^\d', part)))

    def entry(title, role='', date='', project=False):
        p = para(before=4, after=2, keep=True)
        p.paragraph_format.line_spacing = Pt(15.225)
        p.paragraph_format.tab_stops.add_tab_stop(width, WD_TAB_ALIGNMENT.RIGHT)
        text(p, ('•  ' if project else '') + str(title or ''), 10.5, True, '202020' if project else accent)
        if role: text(p, '   ' + role, 10.5, True, '202020' if project else accent)
        if date: text(p, '\t' + date, 10.5, True, '202020' if project else accent)

    info = data.get('personalInfo') or {}
    # A centered name plaque; keep it in the normal document flow.
    name_width = Pt(142)
    plaque = table(doc, [(width - name_width) // 2, name_width, (width - name_width) // 2])
    name_cell = plaque.cell(0, 1)
    shade = OxmlElement('w:shd'); shade.set(qn('w:fill'), accent); name_cell._tc.get_or_add_tcPr().append(shade)
    p = name_cell.paragraphs[0]; p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.line_spacing = Pt(30.8)
    p.paragraph_format.space_before = p.paragraph_format.space_after = Pt(6)
    text(p, info.get('name') or '姓名', 22, True, 'FFFFFF')
    gap = para(after=0); gap.paragraph_format.line_spacing = Pt(4); text(gap, '', 1)
    fields = personal_fields(data)
    info_title, info_visible = section_options(data, 'personalInfo', '基本信息')
    portrait = avatar_bytes({**data, 'resumeSetting':{**(data.get('resumeSetting') or {}), 'currentTemplate':'pro-reference'}})
    if fields and info_visible or portrait:
        photo_width = Pt(98) if portrait else 0
        head = table(doc, [width - photo_width, photo_width] if portrait else [width])
        cell = head.cell(0, 0)
        cell.paragraphs[0].paragraph_format.line_spacing = Pt(1)
        if fields and info_visible:
            heading(cell, info_title)
            for i in range(0, len(fields), 2):
                p = para(cell); p.paragraph_format.line_spacing = Pt(20)
                p.paragraph_format.tab_stops.add_tab_stop(int((width - photo_width) / 2))
                for j, (_, label, value) in enumerate(fields[i:i + 2]):
                    if j: text(p, '\t')
                    text(p, label + '：', bold=True); text(p, value)
        if portrait:
            p = head.cell(0, 1).paragraphs[0]; p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
            p.paragraph_format.space_before = Pt(12)
            p.paragraph_format.line_spacing = 1.0
            p.add_run().add_picture(io.BytesIO(portrait), width=Pt(78), height=Pt(104))
    custom = custom_sections(data)
    for key in section_order(data):
        if key == 'personalInfo': continue
        title, visible = section_options(data, key, TITLES.get(key, '补充经历'))
        if not visible: continue
        if key == 'summary':
            if str(data.get(key) or '').strip(): heading(doc, title); text(para(), data[key])
            continue
        if key in custom:
            items = [i for i in custom[key].get('items') or [] if i.get('title') or i.get('description')]
            if items:
                heading(doc, title)
                for item in items:
                    if item.get('title') or item.get('date'): entry(item.get('title'), date=month(item.get('date')))
                    bullets(item.get('description'))
            continue
        field = {'education':'school', 'projects':'projectName', 'workExperience':'company', 'skills':'skillName', 'honors':'honorName'}.get(key)
        if not field: continue
        items = [i for i in data.get(key) or [] if str(i.get(field) or '').strip()]
        if not items: continue
        heading(doc, title)
        for item in items:
            if key == 'skills': bullets(item[field]); continue
            role = ' · '.join(str(v) for v in (item.get('degree'), item.get('major')) if v) if key == 'education' else item.get('role') if key == 'projects' else item.get('position') if key == 'workExperience' else ''
            entry(item[field], role, month(item.get('date')) if key == 'honors' else date_range(item), key == 'projects')
            if key == 'projects':
                for block in reference_blocks(item):
                    if not block['visible'] or not block['text'].strip(): continue
                    inline = block['key'] in ('intro', 'stack', 'results')
                    p = para(before=2, keep=not inline)
                    p.paragraph_format.line_spacing = Pt(13.3)
                    text(p, '—' + block['label'] + '：', 9.5, True)
                    if inline: text(p, block['text'], 9.5)
                    else: bullets(block['text'], 9.5, '›', True)
            elif key in ('education', 'workExperience'): bullets(item.get('description'))
            elif item.get('description'): bullets(item['description'])
    return doc
