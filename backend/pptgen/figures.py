"""Extract complete paper figures, including vector labels and multi-panel artwork.

Captions and page coordinates stay attached to assets. A page image is never
silently labelled as a figure when a reliable figure region cannot be found.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

CAPTION = re.compile(r"^\s*(Fig(?:ure)?\.?|图)\s*(\d+)\s*[:：.]", re.I)


def extract_pdf_figures(pdf_path: Path, out_dir: Path, limit: int = 40) -> list[dict[str, Any]]:
    import fitz

    out_dir.mkdir(parents=True, exist_ok=True)
    prefix = hashlib.sha256(pdf_path.read_bytes()).hexdigest()[:10]
    found: list[dict[str, Any]] = []
    with fitz.open(pdf_path) as doc:
        for page_no, page in enumerate(doc, 1):
            blocks = page.get_text("dict")["blocks"]
            captions = []
            for block in blocks:
                if block.get("type") != 0:
                    continue
                lines = block.get("lines", [])
                for j, line in enumerate(lines):
                    text = "".join(s["text"] for s in line["spans"])
                    match = CAPTION.match(text)
                    if match:
                        caption = " ".join("".join(s["text"] for s in ln["spans"]) for ln in lines[j:])
                        captions.append((match.group(2), fitz.Rect(line["bbox"]), caption[:1400], block))
                        break
            image_boxes = [fitz.Rect(im["bbox"]) for im in page.get_image_info()]
            drawings = [fitz.Rect(d["rect"]) for d in page.get_drawings()]
            clusters = page.cluster_drawings()
            for number, cap, text, caption_block in captions:
                if len(found) >= limit:
                    return found
                # Respect a two-column paper without cutting a full-width figure.
                mid = page.rect.width / 2
                full = cap.x0 < mid and cap.x1 > mid + 12
                x0 = 24 if full or cap.x0 < mid else mid + 3
                x1 = page.rect.width - 24 if full or cap.x0 > mid else mid - 3
                top = 24.0
                for other in blocks:
                    if other.get("type") != 0 or other is caption_block:
                        continue
                    r = fitz.Rect(other["bbox"])
                    ls = other.get("lines", [])
                    body = " ".join("".join(s["text"] for s in ln["spans"]) for ln in ls)
                    # Long prose before a figure is a reliable boundary; short
                    # diagram labels remain part of the rendered figure.
                    sizes = [s.get("size", 0) for ln in ls for s in ln["spans"]]
                    mean_size = sum(sizes) / max(len(sizes), 1)
                    if r.y1 < cap.y0 - 8 and r.x0 < x1 and r.x1 > x0 and len(ls) >= 4 and len(body) > 320 and mean_size >= 9.2 and not CAPTION.match(body):
                        top = max(top, r.y1 + 3)
                    if body.startswith("TABLE") and r.y1 < cap.y0:
                        for table_box in clusters:
                            if table_box.width > page.rect.width * 0.75 and table_box.height > 40 and table_box.y0 >= r.y1 and table_box.y1 < cap.y0 - 20:
                                top = max(top, table_box.y1 + 6)
                region = fitz.Rect(x0, top, x1, cap.y0 - 3)
                parts = []
                for r in image_boxes + drawings:
                    if r.width < 5 and r.height < 5:
                        continue
                    r = fitz.Rect(r.x0 - 0.3, r.y0 - 0.3, r.x1 + 0.3, r.y1 + 0.3)
                    clipped = r & region
                    if not clipped.is_empty and (clipped.width > 8 or clipped.height > 8):
                        parts.append(clipped)
                for block in blocks:
                    if block.get("type") != 0 or block is caption_block:
                        continue
                    sizes = [s.get("size", 0) for ln in block.get("lines", []) for s in ln["spans"]]
                    r = fitz.Rect(block["bbox"])
                    if sizes and max(sizes) < 9.2 and r.y0 >= top and r.y1 < cap.y0 and r.x0 >= x0 and r.x1 <= x1:
                        parts.append(r)
                if not parts:
                    continue
                bounds = fitz.Rect(parts[0])
                for r in parts[1:]:
                    bounds |= r
                # Include surrounding vector text and subfigure labels.
                clip = fitz.Rect(max(x0, bounds.x0 - 7), max(top, bounds.y0 - 9),
                                 min(x1, bounds.x1 + 7), cap.y0 - 3)
                if clip.width < 65 or clip.height < 35:
                    continue
                name = f"{prefix}-p{page_no:02d}-fig{number}.png"
                pix = page.get_pixmap(matrix=fitz.Matrix(6, 6), clip=clip, alpha=False)
                pix.save(out_dir / name)
                found.append({"file": name, "source": pdf_path.name, "page": page_no,
                              "figure_number": number, "caption": text,
                              "width": pix.width, "height": pix.height,
                              "bbox": [round(v, 2) for v in clip], "kind": "paper_figure"})
                # Long multi-method figures are unreadable when fitted onto a
                # single slide. Offer their labelled panels as separate assets.
                if clip.height / clip.width > 1.2:
                    labels = []
                    for block in blocks:
                        if block.get('type') != 0:
                            continue
                        for line in block.get('lines', []):
                            label = ''.join(s['text'] for s in line['spans']).strip()
                            match = re.match(r'^\(([a-h])\)\s*(.{3,})', label)
                            r = fitz.Rect(line['bbox'])
                            if match and r.x0 >= clip.x0 and r.x1 <= clip.x1 and clip.y0 < r.y0 < cap.y0:
                                labels.append((match.group(1), r, label))
                    labels = sorted({(k, round(r.y1, 2)): (k, r, t) for k, r, t in labels}.values(), key=lambda v: v[1].y1)
                    if len(labels) >= 3:
                        panel_top = clip.y0
                        for letter, r, label in labels:
                            panel = fitz.Rect(clip.x0, panel_top, clip.x1, min(r.y1 + 1, clip.y1))
                            panel_top = r.y1 + 2
                            if panel.height < 25 or len(found) >= limit:
                                continue
                            panel_name = name.replace('.png', f'-{letter}.png')
                            panel_pix = page.get_pixmap(matrix=fitz.Matrix(6, 6), clip=panel, alpha=False)
                            panel_pix.save(out_dir / panel_name)
                            found.append({'file': panel_name, 'source': pdf_path.name, 'page': page_no,
                                          'figure_number': f'{number}({letter})', 'parent_figure': name,
                                          'caption': f'Fig. {number}({letter}): {label}. ' + text,
                                          'width': panel_pix.width, 'height': panel_pix.height,
                                          'bbox': [round(v, 2) for v in panel], 'kind': 'paper_panel'})
    return found
