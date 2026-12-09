import io
import unittest
from docx import Document
from backend.agent_documents import document_bytes


class DocumentMarkdownTests(unittest.TestCase):
    def doc(self, content):
        return Document(io.BytesIO(document_bytes({'title': '验收文档', 'content': content, 'format': 'docx'})))

    def test_real_table_retains_cells_escaped_pipes_and_header(self):
        doc = self.doc('| 技术 | 工作 |\n| --- | :---: |\n| Python | 数据校验 |\n| A\\|B | **保留原文** |')
        self.assertEqual(len(doc.tables), 1)
        table = doc.tables[0]
        self.assertEqual(len(table.rows), 3)
        self.assertEqual(table.cell(2, 0).text, 'A|B')
        self.assertEqual(table.cell(2, 1).text, '保留原文')
        self.assertTrue(table.cell(0, 0).paragraphs[0].runs[0].bold)

    def test_bold_and_code_are_formatted_in_lists_and_paragraphs(self):
        doc = self.doc('- 使用 **Python** 完成校验\n命令：`pip list`。')
        self.assertEqual(doc.paragraphs[1].text, '使用 Python 完成校验')
        self.assertTrue(any(r.bold and r.text == 'Python' for r in doc.paragraphs[1].runs))
        self.assertTrue(any(r.font.name == 'Consolas' and r.text == 'pip list' for r in doc.paragraphs[2].runs))

    def test_malformed_table_rows_are_not_silently_lost(self):
        doc = self.doc('| A | B |\n| --- | --- |\n| one | two |\n| mismatched |\n尾部内容')
        self.assertEqual(len(doc.tables[0].rows), 2)
        self.assertIn('| mismatched |', [p.text for p in doc.paragraphs])
        self.assertIn('尾部内容', [p.text for p in doc.paragraphs])

    def test_plaintext_format_is_unchanged(self):
        content = '| A | B |\n**原始文本**'
        self.assertEqual(document_bytes({'title': '文档', 'content': content, 'format': 'md'}).decode(), '文档\n\n' + content)
