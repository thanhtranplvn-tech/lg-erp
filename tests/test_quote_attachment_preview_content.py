import unittest
from io import BytesIO
from zipfile import ZipFile

from file_views import document_preview


def office_file(**members):
    content = BytesIO()
    with ZipFile(content, 'w') as package:
        for name, xml in members.items():
            package.writestr(name, xml)
    return content.getvalue()


class QuoteAttachmentPreviewContentTests(unittest.TestCase):
    def test_excel_retains_coordinates_rich_text_and_cached_values(self):
        data = office_file(**{
            'xl/worksheets/sheet1.xml': '''<worksheet><sheetData>
            <row r="4"><c r="B4" t="inlineStr"><is><r><t>Bao</t></r><r><t> bì</t></r></is></c>
            <c r="D4"><f>UNTRUSTED_FUNCTION()</f><v>700</v></c></row>
            <row><c r="B9" t="s"><v>0</v></c><c r="M9"><v>Ngoài vùng xem trước</v></c></row>
            </sheetData></worksheet>''',
            'xl/sharedStrings.xml': '<sst><si><t>&lt;script&gt;</t></si></sst>',
        })
        page = document_preview('ket-qua.xlsx', data, polished=True)
        self.assertIn('class="quote-preview-grid" tabindex="0"', page)
        self.assertIn('<th scope="col">D</th>', page)
        self.assertIn('<th scope="row">4</th><td></td><td>Bao bì</td>', page)
        self.assertIn('<th scope="row">9</th><td></td><td>&lt;script&gt;</td>', page)
        self.assertIn('<td>700</td>', page)
        self.assertNotIn('UNTRUSTED_FUNCTION', page)
        self.assertNotIn('Ngoài vùng xem trước', page)

    def test_csv_renders_bounded_cells_with_escaped_text(self):
        data = 'Vật tư;Ghi chú\n"Hộp, nhãn";<a>\n'.encode('utf-8-sig')
        page = document_preview('danh-muc.csv', data, polished=True)
        self.assertIn('<td>Hộp, nhãn</td><td>&lt;a&gt;</td>', page)
        self.assertIn('<th scope="row">2</th>', page)

    def test_word_has_readable_paragraphs_and_invalid_file_has_fallback(self):
        data = office_file(**{
            'word/document.xml': '''<document><body><p><r><t>Điều khoản</t></r></p>
            <p><r><t>&lt;script&gt;</t></r></p></body></document>''',
        })
        page = document_preview('hop-dong.docx', data, polished=True)
        self.assertIn('<article class="quote-preview-paper"><p>Điều khoản</p><p>&lt;script&gt;</p></article>', page)
        self.assertIn('class="quote-preview-empty"', document_preview('hop-dong.docx', b'Invalid', polished=True))

    def test_existing_plain_text_preview_markup_is_preserved(self):
        data = b'<script>text</script>'
        self.assertEqual(document_preview('tep.txt', data), '<pre class="record-text">&lt;script&gt;text&lt;/script&gt;</pre>')
        self.assertEqual(document_preview('tep.txt', data, polished=True),
                         '<pre class="quote-preview-text">&lt;script&gt;text&lt;/script&gt;</pre>')
