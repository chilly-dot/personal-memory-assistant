"""Normalize a PptxGenJS 4.0.1 content-types defect in newly exported files."""
from pathlib import Path
import re
import zipfile
from xml.etree import ElementTree as ET

CT = 'http://schemas.openxmlformats.org/package/2006/content-types'


def repair_phantom_masters(path: Path) -> list[str]:
    """Remove only unreferenced declarations of nonexistent slide masters.

    A real missing relationship target remains an error; this never creates a
    substitute master, changes slide objects, or touches user input files.
    """
    with zipfile.ZipFile(path) as source:
        names = set(source.namelist())
        root = ET.fromstring(source.read('[Content_Types].xml'))
        phantom = [n for n in root if re.fullmatch(r'/ppt/slideMasters/slideMaster\d+\.xml', n.get('PartName',''))
                   and n.get('PartName','').lstrip('/') not in names]
        if not phantom:
            return []
        removed = [n.attrib['PartName'] for n in phantom]
        for name in names:
            if name.endswith('.rels'):
                for rel in ET.fromstring(source.read(name)):
                    if rel.get('Type','').endswith('/slideMaster') and any(
                            rel.get('Target','').endswith(Path(p).name) for p in removed):
                        raise RuntimeError('PPTX 引用了不存在的母版，无法自动修复。')
        for n in phantom:
            root.remove(n)
        ET.register_namespace('', CT)
        content = ET.tostring(root, encoding='utf-8', xml_declaration=True)
        tmp = path.with_suffix('.normalized.tmp')
        try:
            with zipfile.ZipFile(tmp, 'w') as target:
                for item in source.infolist():
                    target.writestr(item, content if item.filename == '[Content_Types].xml' else source.read(item.filename))
        except Exception:
            tmp.unlink(missing_ok=True)
            raise
    tmp.replace(path)
    return removed
