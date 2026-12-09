import base64
import io
import unittest
from backend.resume_appearance import accent_color, avatar_bytes
from backend import resumegen, resume_docx
from backend.tests.test_resume_professional import complete_fixture


class ResumeAppearanceTests(unittest.TestCase):
    def data(self):
        from PIL import Image
        image = io.BytesIO(); Image.new('RGB', (100, 100), '#1f4e79').save(image, 'PNG')
        return {'personalInfo': {'name': '测试人', 'avatar': 'data:image/png;base64,' + base64.b64encode(image.getvalue()).decode()},
                'career': {'pageMode': 'single'}, 'resumeSetting': {'singleAccent': '#23645A'}, 'projects': [complete_fixture()], 'sectionOrder': ['projects']}

    def test_colors_are_valid_and_readable(self):
        self.assertEqual(accent_color('#23645a'), '#23645A')
        for value in ('red', 'url(https://invalid)', None, '#fff', '#123456"'):
            self.assertEqual(accent_color(value), '#1F4E79')
        self.assertNotEqual(accent_color('#FFFFFF'), '#FFFFFF')

    def test_photo_can_be_hidden_and_only_local_rasters_are_allowed(self):
        data = self.data(); self.assertTrue(avatar_bytes(data))
        data['resumeSetting']['singleShowAvatar'] = False; self.assertIsNone(avatar_bytes(data))
        data['resumeSetting']['singleShowAvatar'] = True
        for value in ('https://invalid/photo.png', 'data:image/svg+xml;base64,PHN2Zz4=', 'data:image/png;base64,AAAA'):
            data['personalInfo']['avatar'] = value; self.assertIsNone(avatar_bytes(data))

    def test_pdf_and_word_share_single_appearance_and_multi_stays_monochrome(self):
        data = self.data(); html = resumegen.render_html(data); doc = resume_docx.build_professional(data)
        self.assertIn('--pro-accent:#23645A', html); self.assertIn('class="pro-avatar"', html)
        self.assertEqual(len(doc.inline_shapes), 1); self.assertIn('23645A', doc._element.xml)
        self.assertEqual(doc.tables[0].cell(0,1).paragraphs[0].paragraph_format.line_spacing, 1.0)
        self.assertIn('23645A', doc.sections[0].header._element.xml)
        data['career']['pageMode'] = 'multi'
        html = resumegen.render_html(data); doc = resume_docx.build_professional(data)
        self.assertNotIn('class="pro-avatar"', html); self.assertNotIn('style="--pro-accent:', html)
        self.assertEqual(len(doc.inline_shapes), 0); self.assertNotIn('23645A', doc._element.xml)

    def test_count_cannot_bypass_screening_or_exceed_four(self):
        data = self.data(); data['projects'] = [{**complete_fixture(), 'id': i} for i in range(6)]
        for count, expected in ((4,4), (3,3), (2,2), (100,4), (-5,2), ('bad',4), (True,4)):
            data['career']['singleProjectCount'] = count
            self.assertEqual(len(resumegen.prepare_output(data)['projects']), expected)
        data['projects'][0]['role'] = ''; data['career']['singleProjectCount'] = 4
        self.assertTrue(all(not resumegen.project_missing(p) for p in resumegen.prepare_output(data)['projects']))
