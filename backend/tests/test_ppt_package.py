import tempfile
import unittest
import zipfile
from pathlib import Path
from backend.pptgen.package import repair_phantom_masters


class PackageTests(unittest.TestCase):
    def make_package(self, path, target='slideMaster1.xml'):
        with zipfile.ZipFile(path,'w') as z:
            z.writestr('[Content_Types].xml','<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Override PartName="/ppt/slideMasters/slideMaster1.xml" ContentType="master"/><Override PartName="/ppt/slideMasters/slideMaster2.xml" ContentType="master"/><Override PartName="/ppt/slides/slide1.xml" ContentType="slide"/></Types>')
            z.writestr('ppt/slideMasters/slideMaster1.xml','existing master')
            z.writestr('ppt/slides/slide1.xml','editable content')
            z.writestr('ppt/_rels/presentation.xml.rels',f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="r1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster" Target="slideMasters/{target}"/></Relationships>')

    def test_remove_only_phantom_declaration_preserving_objects(self):
        with tempfile.TemporaryDirectory() as temp:
            p=Path(temp)/'deck.pptx';self.make_package(p)
            self.assertEqual(repair_phantom_masters(p),['/ppt/slideMasters/slideMaster2.xml'])
            with zipfile.ZipFile(p) as z:
                self.assertEqual(z.read('ppt/slides/slide1.xml'),b'editable content')
                self.assertNotIn(b'slideMaster2.xml',z.read('[Content_Types].xml'))
                self.assertIn(b'slideMaster1.xml',z.read('[Content_Types].xml'))
            self.assertEqual(repair_phantom_masters(p),[])

    def test_real_missing_master_reference_is_never_hidden(self):
        with tempfile.TemporaryDirectory() as temp:
            p=Path(temp)/'deck.pptx';self.make_package(p,'slideMaster2.xml')
            original=p.read_bytes()
            with self.assertRaises(RuntimeError): repair_phantom_masters(p)
            self.assertEqual(p.read_bytes(),original)
