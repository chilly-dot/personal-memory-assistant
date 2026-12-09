"""Real Node renderer coverage for the patched image-size runtime."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
import zipfile

from PIL import Image

ASSETS = Path(__file__).resolve().parents[1] / 'pptgen/assets'
NODE = shutil.which('node')


@unittest.skipUnless(NODE and (ASSETS / 'node_modules/image-size').exists(),
                     'Node and local PPT dependencies are required')
class PptImageRuntimeTests(unittest.TestCase):
    def test_zero_length_icns_entry_is_rejected_without_hanging(self):
        program = """
const { imageSize } = require('image-size');
const buf = Buffer.alloc(16);
buf.write('icns', 0); buf.writeUInt32BE(16, 4); buf.write('ic07', 8);
try { imageSize(buf); process.exit(2); }
catch (error) { console.log('rejected'); }
"""
        result = subprocess.run([NODE, '-e', program], cwd=ASSETS,
                                capture_output=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors='replace'))
        self.assertIn(b'rejected', result.stdout)

    def test_classic_and_editorial_ppt_keep_images_and_editable_text(self):
        with tempfile.TemporaryDirectory(prefix='ppt-image-runtime-') as temp:
            folder = Path(temp)
            Image.new('RGB', (320, 180), '#ffb547').save(folder / 'figure.png')
            for style in ('classic', 'editorial'):
                with self.subTest(style=style):
                    spec = {'title': 'Image runtime check', 'theme': 'ivory',
                            'design_style': style, 'scenario': 'literature',
                            'slides': [{'layout': 'figureRight', 'title': 'Editable evidence',
                                        'figure': 'figure.png', 'caption': 'Synthetic figure',
                                        'bullets': ['An image and a native text shape.']}]}
                    source, output = folder / 'spec.json', folder / (style + '.pptx')
                    source.write_text(json.dumps(spec), encoding='utf-8')
                    result = subprocess.run([NODE, str(ASSETS / 'deck_renderer.js'),
                                             str(source), str(output), str(folder)],
                                            cwd=ASSETS, capture_output=True, timeout=30)
                    self.assertEqual(result.returncode, 0, result.stderr.decode(errors='replace'))
                    with zipfile.ZipFile(output) as package:
                        self.assertIn(b'Editable evidence', package.read('ppt/slides/slide1.xml'))
                        self.assertTrue(any(p.startswith('ppt/media/') and p.endswith('.png')
                                            for p in package.namelist()))
