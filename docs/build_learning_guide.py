"""Build the learning guide DOCX and explanatory diagrams from its Markdown.

Run with Python plus python-docx and Pillow. Render the result separately for QA.
This command reads only the guide, not application accounts, settings or data.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_CELL_VERTICAL_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor
from PIL import Image, ImageDraw, ImageFont

GUIDE_DIR = Path(__file__).resolve().parent
FONT_NAME = "Microsoft YaHei"
REGULAR = Path("C:/Windows/Fonts/msyh.ttc")
BOLD = Path("C:/Windows/Fonts/msyhbd.ttc")
INK = "000000"
TABLE_BLUE = "22465F"
PAGE_WIDTH_CM = 16.8


def font(size: int, bold: bool = False):
    return ImageFont.truetype(str(BOLD if bold else REGULAR), size)


def draw_center(draw, value, box, size=37, bold=False, color="#172C3C"):
    x, y, w, h = box
    f = font(size, bold)
    rows = value.split("\n")
    line_height = size * 1.55
    first = y + (h - len(rows) * line_height) / 2
    for i, row in enumerate(rows):
        width = draw.textlength(row, font=f)
        draw.text((x + (w - width) / 2, first + i * line_height), row, font=f, fill=color)


def diagram_box(draw, box, title, subtitle="", fill="#EFF4F7", title_size=42):
    x, y, w, h = box
    draw.rounded_rectangle((x, y, x + w, y + h), 18, fill=fill, outline="#90A4B0", width=3)
    if subtitle:
        draw_center(draw, title, (x, y + 16, w, h * .43), title_size, True)
        draw_center(draw, subtitle, (x + 12, y + h * .48, w - 24, h * .40), 31)
    else:
        draw_center(draw, title, box, title_size, True)


def arrow(draw, start, end, width=6):
    x1, y1 = start
    x2, y2 = end
    draw.line((x1, y1, x2, y2), fill="#58798E", width=width)
    if abs(x2 - x1) > abs(y2 - y1):
        draw.polygon([(x2, y2), (x2 - 15, y2 - 10), (x2 - 15, y2 + 10)], fill="#58798E")
    else:
        draw.polygon([(x2, y2), (x2 - 10, y2 - 15), (x2 + 10, y2 - 15)], fill="#58798E")


def build_diagrams():
    image_dir = GUIDE_DIR / "images"
    image_dir.mkdir(exist_ok=True)
    im = Image.new("RGB", (1800, 1120), "white")
    draw = ImageDraw.Draw(im)
    diagram_box(draw, (30, 290, 235, 360), "Windows\n启动器", "启动服务\n打开窗口\n托盘管理", "#F9F2E7", 38)
    diagram_box(draw, (340, 40, 1400, 180), "浏览器界面", "原生主界面    Vue 简历工作台")
    diagram_box(draw, (340, 295, 1400, 170), "本地 FastAPI 服务", "账号验证    请求校验    API")
    diagram_box(draw, (340, 540, 1400, 170), "业务处理", "记忆检索    待办    简历    学术 PPT    备份")
    diagram_box(draw, (340, 810, 675, 205), "本机资料", "JSONL JSON 向量索引 附件", "#F4F6F7", 39)
    diagram_box(draw, (1065, 810, 675, 205), "模型与文档工具", "文字 Embedding 生图\nNode LibreOffice Poppler", "#F9F2E7", 39)
    arrow(draw, (1040, 228), (1040, 285))
    arrow(draw, (1040, 473), (1040, 530))
    draw.line((677, 752, 1402, 752), fill="#58798E", width=6)
    draw.line((1040, 718, 1040, 752), fill="#58798E", width=6)
    arrow(draw, (677, 752), (677, 800))
    arrow(draw, (1402, 752), (1402, 800))
    arrow(draw, (273, 380), (329, 380))
    draw_center(draw, "个人数据保存在本机   相关输入可发送给所配置的模型服务", (340, 1040, 1400, 58), 30)
    im.save(image_dir / "learning-architecture.png")

    im = Image.new("RGB", (1800, 720), "white")
    draw = ImageDraw.Draw(im)
    draw.text((40, 15), "资料写入", font=font(40, True), fill="#172C3C")
    write = ["对话与文档", "抽取与校验", "分类与更新", "文件持久化", "需要时建向量"]
    read = ["用户提问", "查询与召回", "挑选相关材料", "模型组织回答", "保存回答"]
    for i, title in enumerate(write):
        x = 35 + i * 352
        diagram_box(draw, (x, 90, 302, 145), title, fill="#EFF4F7", title_size=36)
        if i < 4:
            arrow(draw, (x + 310, 162), (x + 342, 162), 5)
    draw.text((40, 285), "问题查询", font=font(40, True), fill="#172C3C")
    for i, title in enumerate(read):
        x = 35 + i * 352
        diagram_box(draw, (x, 360, 302, 145), title, fill="#F9F2E7", title_size=36)
        if i < 4:
            arrow(draw, (x + 310, 432), (x + 342, 432), 5)
    draw_center(draw, "回答后还可增量抽取记忆与生成摘要   RAG 不会训练模型权重", (30, 545, 1730, 55), 32)
    draw_center(draw, "查询向量不可用时可走关键词   索引不匹配等故障仍有回退边界", (30, 615, 1730, 55), 30)
    im.save(image_dir / "learning-memory-flow.png")


def set_font(style, size, bold=False):
    style.font.name = FONT_NAME
    style.font.size = Pt(size)
    style.font.bold = bold
    style.font.color.rgb = RGBColor.from_string(INK)
    rpr = style.element.get_or_add_rPr()
    fonts = rpr.find(qn("w:rFonts"))
    if fonts is None:
        fonts = OxmlElement("w:rFonts")
        rpr.append(fonts)
    for key in ("ascii", "hAnsi", "eastAsia", "cs"):
        fonts.set(qn("w:" + key), FONT_NAME)
    for key in ("asciiTheme", "hAnsiTheme", "eastAsiaTheme", "cstheme"):
        fonts.attrib.pop(qn("w:" + key), None)


def add_hyperlink(paragraph, label, url):
    rel_id = paragraph.part.relate_to(url, "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink", is_external=True)
    element = OxmlElement("w:hyperlink")
    element.set(qn("r:id"), rel_id)
    run = OxmlElement("w:r")
    props = OxmlElement("w:rPr")
    color = OxmlElement("w:color")
    color.set(qn("w:val"), TABLE_BLUE)
    props.append(color)
    run.append(props)
    content = OxmlElement("w:t")
    content.text = label
    run.append(content)
    element.append(run)
    paragraph._p.append(element)


def add_inline(paragraph, value):
    tokens = re.split(r"(\*\*.*?\*\*|\[[^\]]+\]\([^)]+\)|`[^`]+`)", value)
    for token in tokens:
        if not token:
            continue
        link = re.fullmatch(r"\[([^\]]+)\]\(([^)]+)\)", token)
        if link:
            add_hyperlink(paragraph, *link.groups())
        elif token.startswith("**") and token.endswith("**"):
            paragraph.add_run(token[2:-2]).bold = True
        else:
            paragraph.add_run(token.strip("`") if token.startswith("`") else token)


def table_cell_properties(cell, shade):
    cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
    props = cell._tc.get_or_add_tcPr()
    background = OxmlElement("w:shd")
    background.set(qn("w:fill"), shade)
    props.append(background)
    margins = OxmlElement("w:tcMar")
    for name, value in (("top", 95), ("bottom", 95), ("start", 105), ("end", 105)):
        element = OxmlElement("w:" + name)
        element.set(qn("w:w"), str(value))
        element.set(qn("w:type"), "dxa")
        margins.append(element)
    props.append(margins)


def add_table(doc, rows):
    cols = len(rows[0])
    table = doc.add_table(rows=len(rows), cols=cols)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False
    widths = {2: [3.3, 13.5], 3: [3.0, 5.5, 8.3], 4: [2.8, 4.5, 4.5, 5.0]}[cols]
    for col, width in zip(table.columns, widths):
        col.width = Cm(width)
    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        line = OxmlElement("w:" + edge)
        for key, value in (("val", "single"), ("sz", "4"), ("color", "D9D9D9")):
            line.set(qn("w:" + key), value)
        borders.append(line)
    table._tbl.tblPr.append(borders)
    for i, (row, content) in enumerate(zip(table.rows, rows)):
        props = row._tr.get_or_add_trPr()
        props.append(OxmlElement("w:cantSplit"))
        if i == 0:
            props.append(OxmlElement("w:tblHeader"))
        for j, (cell, value) in enumerate(zip(row.cells, content)):
            cell.width = Cm(widths[j])
            table_cell_properties(cell, TABLE_BLUE if i == 0 else ("F2F6F9" if i % 2 == 0 else "FFFFFF"))
            paragraph = cell.paragraphs[0]
            paragraph.style = doc.styles["Table Body"]
            paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER if j == 0 else WD_ALIGN_PARAGRAPH.LEFT
            paragraph.paragraph_format.keep_with_next = False
            add_inline(paragraph, value)
            if i == 0:
                for run in paragraph.runs:
                    run.bold = True
                    run.font.color.rgb = RGBColor(255, 255, 255)
    separator = doc.add_paragraph()
    separator.paragraph_format.space_after = Pt(3)
    separator.paragraph_format.space_before = Pt(0)
    separator.paragraph_format.line_spacing = Pt(3)


def configure_document(doc):
    section = doc.sections[0]
    section.page_width = Cm(21)
    section.page_height = Cm(29.7)
    section.left_margin = section.right_margin = Cm(2.1)
    section.top_margin = Cm(1.9)
    section.bottom_margin = Cm(1.9)
    section.footer_distance = Cm(.8)
    normal = doc.styles["Normal"]
    set_font(normal, 10.5)
    normal.paragraph_format.line_spacing = 1.3
    normal.paragraph_format.space_after = Pt(6)
    normal.paragraph_format.widow_control = True
    normal.paragraph_format.keep_together = False
    for name, size, before, after in (("Title", 22, 0, 12), ("Subtitle", 11, 0, 8), ("Heading 1", 16, 14, 8), ("Heading 2", 12.5, 10, 6)):
        style = doc.styles[name]
        set_font(style, size, name != "Subtitle")
        for border in style.element.findall(".//" + qn("w:pBdr")):
            border.getparent().remove(border)
        style.paragraph_format.space_before = Pt(before)
        style.paragraph_format.space_after = Pt(after)
        style.paragraph_format.keep_with_next = True
        style.paragraph_format.line_spacing = 1.2
    if "Table Body" not in doc.styles:
        doc.styles.add_style("Table Body", 1)
    table_style = doc.styles["Table Body"]
    set_font(table_style, 9)
    table_style.paragraph_format.line_spacing = 1.25
    table_style.paragraph_format.space_after = Pt(1)
    table_style.paragraph_format.space_before = Pt(1)
    footer = section.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = footer.add_run()
    field = OxmlElement("w:fldSimple")
    field.set(qn("w:instr"), "PAGE")
    run._r.addnext(field)
    footer.style = doc.styles["Normal"]
    footer.paragraph_format.space_after = Pt(0)
    doc.core_properties.title = "个人记忆助手项目开发学习指南"
    doc.core_properties.subject = "AI 应用开发学习 技术栈 工程难点与实践路线"
    doc.core_properties.author = ""
    doc.core_properties.keywords = "Python FastAPI RAG Agent 简历 学术PPT"
    doc.core_properties.comments = ""


def build(output: Path):
    build_diagrams()
    markdown = (GUIDE_DIR / "PROJECT_LEARNING_GUIDE.md").read_text(encoding="utf-8")
    doc = Document()
    configure_document(doc)
    lines = markdown.splitlines()
    paragraphs = []
    i = 0

    def flush():
        if paragraphs:
            p = doc.add_paragraph()
            add_inline(p, " ".join(paragraphs))
            paragraphs.clear()

    while i < len(lines):
        value = lines[i].strip()
        if not value:
            flush()
        elif value.startswith("# "):
            flush()
            doc.add_paragraph(value[2:], style="Title")
        elif value.startswith("## "):
            flush()
            doc.add_paragraph(value[3:], style="Heading 1")
        elif value.startswith("### "):
            flush()
            doc.add_paragraph(value[4:], style="Heading 2")
        elif re.fullmatch(r"!\[[^\]]*\]\([^)]+\)", value):
            flush()
            alt, source = re.fullmatch(r"!\[([^\]]*)\]\(([^)]+)\)", value).groups()
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.paragraph_format.keep_together = True
            shape = p.add_run().add_picture(str(GUIDE_DIR / source), width=Cm(PAGE_WIDTH_CM))
            shape._inline.docPr.set("descr", alt)
        elif value.startswith("|"):
            flush()
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                cells = [cell.strip() for cell in lines[i].strip().strip("|").split("|")]
                if not all(re.fullmatch(r":?-{3,}:?", cell) for cell in cells):
                    rows.append(cells)
                i += 1
            add_table(doc, rows)
            continue
        else:
            paragraphs.append(value)
        i += 1
    flush()
    output.parent.mkdir(parents=True, exist_ok=True)
    doc.save(output)
    print(json.dumps({"output": str(output), "bytes": output.stat().st_size, "paragraphs": len(doc.paragraphs), "tables": len(doc.tables), "images": len(doc.inline_shapes), "markdown_characters": len(markdown)}, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=GUIDE_DIR.parent / "dist/learning/个人记忆助手项目开发学习指南.docx")
    build(parser.parse_args().output)
