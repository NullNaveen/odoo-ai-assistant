import base64
import io
import json
from datetime import timedelta
from unittest.mock import patch
from zipfile import ZipFile

from openpyxl import Workbook
from PIL import Image
from pypdf import PdfWriter
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests.common import TransactionCase, new_test_user

from ..models.provider import Provider
from ..models.render import render
from ..models.chat_documents import extract_documents
from ..models.document_reader import OcrUnavailable, read_document


class TestChat(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user = new_test_user(cls.env, login='assistant_user', groups='base.group_user,base.group_partner_manager')
        cls.other = new_test_user(cls.env, login='assistant_other')
        cls.session = cls.env['ai.chat.session'].with_user(cls.user).create({})
        cls.agent = cls.env['ai.chatbot.agent'].with_user(cls.user)
        cls.actions = cls.env['ai.pending.action'].with_user(cls.user)
        cls.params = cls.env['ir.config_parameter']
        cls.params.set_str('odoo_ai_chatbot.ai_model', 'mock')
        cls.params.set_bool('odoo_ai_chatbot.ai_allow_changes', False)

    def test_chat(self):
        with patch.object(Provider, 'complete', side_effect=[
            ('', [('a', 'count_odoo_records', {'model_name': 'res.partner'})]),
            ('**Hello**', []),
        ]) as mock:
            result = self.agent.process_message(self.session.id, 'Contacts?')
            self.assertIn('Hello', result['response'])
            self.assertIn('count', mock.call_args.args[1][-1]['content'])
        self.assertEqual(self.session.get_sessions()[0]['message_count'], 2)
        self.assertNotIn('create_odoo_record', self.agent._tools(self.session))
        self.assertFalse(self.session.with_user(self.other).search([]))
        self.assertFalse(self.env['ai.chat.message'].with_user(self.other).search([]))
        with self.assertRaises(AccessError):
            self.agent.with_user(self.other).process_message(self.session.id, 'private')
        with self.assertRaises(AccessError):
            self.agent.with_user(self.env.ref('base.public_user')).process_message(False, 'private')

    def test_create_requires_button(self):
        self.params.set_bool('odoo_ai_chatbot.ai_allow_changes', True)
        args = {'model_name': 'res.partner', 'values': {'name': 'Only after the button'}}
        with patch.object(Provider, 'complete', return_value=('', [('a', 'create_odoo_record', args)])):
            result = self.agent.process_message(self.session.id, 'Create a contact')
        action = result['pending'][0]['id']
        self.assertNotIn('confirm_pending_action', self.agent._tools(self.session))
        domain = [('name', '=', args['values']['name'])]
        self.assertFalse(self.env['res.partner'].search(domain))
        with self.assertRaises(AccessError):
            self.actions.with_user(self.other).decide(self.session.id, action, True)
        with self.assertRaises(AccessError):
            self.actions.browse(action).write({'arguments': {}})
        self.actions.decide(self.session.id, action, True)
        self.assertEqual(self.env['res.partner'].search_count(domain), 1)
        with self.assertRaises(UserError):
            self.actions.decide(self.session.id, action, True)

    def test_header_icon_color_for_existing_and_new_sessions(self):
        sessions = self.env['ai.chat.session'].with_user(self.other)
        parameter = 'odoo_ai_chatbot.header_icon_color'
        self.params.set_str(parameter, 'theme')
        initial = sessions.get_current_session()
        self.assertFalse(initial['session_id'])
        self.assertEqual(initial['header_icon_color'], 'theme')

        self.env['res.config.settings'].create({'ai_header_icon_color': 'white'}).set_values()
        self.assertEqual(self.params.get_str(parameter), 'white')
        self.assertEqual(sessions.get_current_session()['header_icon_color'], 'white')
        self.assertEqual(self.session.get_current_session()['header_icon_color'], 'white')

        self.params.set_str(parameter, 'invalid')
        self.assertEqual(sessions.get_current_session()['header_icon_color'], 'theme')

    def test_decline_expiry_and_readonly(self):
        self.params.set_bool('odoo_ai_chatbot.ai_allow_changes', True)
        partner = self.env['res.partner'].create({'name': 'Original'})
        for mode in ('decline', 'expired', 'readonly', 'approved'):
            self.agent._tools(self.session)['update_odoo_records'](
                'res.partner', [('id', '=', partner.id)], {'name': 'Changed'})
            action = self.session._pending_payload()[0]['id']
            if mode == 'expired':
                with patch.object(fields.Datetime, 'now', return_value=fields.Datetime.now() + timedelta(minutes=11)):
                    self.actions.decide(self.session.id, action, True)
                self.assertEqual(self.actions.browse(action).state, 'expired')
            elif mode == 'readonly':
                self.params.set_bool('odoo_ai_chatbot.ai_allow_changes', False)
                with self.assertRaises(AccessError):
                    self.actions.decide(self.session.id, action, True)
                self.params.set_bool('odoo_ai_chatbot.ai_allow_changes', True)
            else:
                self.actions.decide(self.session.id, action, mode == 'approved')
            self.assertEqual(partner.name, 'Changed' if mode == 'approved' else 'Original')

    def test_html(self):
        text = render('<img src="https://invalid.org/a"> **OK** [CSV](/web/content/2?download=true)')
        self.assertNotIn('<img', text)
        self.assertIn('<strong>OK</strong>', text)
        self.assertIn('href="/web/content/2?download=true"', text)

    def test_settings_and_provider_protocols(self):
        settings = self.env['res.config.settings'].create({
            'ai_provider': 'openai', 'ai_api_key': 'fake', 'ai_model': 'mock',
            'ai_system_prompt': 'Test instructions', 'ai_allow_changes': False,
        })
        settings.set_values()
        self.assertEqual(self.params.get_str('odoo_ai_chatbot.ai_system_prompt'), 'Test instructions')
        self.assertEqual(self.env['res.config.settings'].default_get(['ai_model'])['ai_model'], 'mock')
        for kind in ('openai', 'openai_compatible', 'anthropic', 'ollama'):
            with self.subTest(provider=kind):
                self.params.set_str('odoo_ai_chatbot.ai_provider', kind)
                self.params.set_str('odoo_ai_chatbot.ai_base_url', 'http://localhost:1234/v1')
                args = {'model_name': 'res.partner'}
                call = {'id': 'tool1', 'function': {'name': 'count_odoo_records',
                                                  'arguments': '{"model_name": "res.partner"}'}}
                response = {'message': {'role': 'assistant', 'tool_calls': [call]}}
                if kind == 'anthropic':
                    response = {'content': [{'type': 'tool_use', 'id': 'tool1',
                                             'name': 'count_odoo_records', 'input': args}]}
                elif kind == 'ollama':
                    call['function']['arguments'] = args
                else:
                    response['message'].update(content=None, annotations=[], audio=None, refusal=None)
                    response = {'choices': [response]}
                history = [{'role': 'user', 'content': 'Count contacts'}]
                provider = Provider(self.env)
                with patch.object(Provider, '_post', return_value=response) as post:
                    _reply, calls = provider.complete('test', history, [])
                self.assertEqual(calls, [('tool1', 'count_odoo_records', args)])
                if kind in ('openai', 'anthropic'):
                    self.assertNotIn('localhost', post.call_args.args[0])
                provider.results(history, [('tool1', 'count_odoo_records', '2')])
                self.assertEqual(len(history), 3)
                if kind in ('openai', 'openai_compatible'):
                    self.assertEqual(history[1], {
                        'role': 'assistant', 'content': '', 'tool_calls': [call],
                    })
                    self.assertEqual(history[2], {
                        'role': 'tool', 'content': '2', 'tool_call_id': 'tool1',
                    })

    def test_activity_and_export(self):
        self.params.set_bool('odoo_ai_chatbot.ai_allow_changes', True)
        partner = self.user.partner_id
        tools = self.agent._tools(self.session)
        if 'schedule_activity' in tools:
            tools['schedule_activity']('res.partner', partner.id, 'Call back')
            self.actions.decide(self.session.id, self.session._pending_payload()[0]['id'], True)
            self.assertTrue(self.env['mail.activity'].search([
                ('res_id', '=', partner.id), ('res_model', '=', 'res.partner'),
                ('user_id', '=', self.user.id), ('summary', '=', 'Call back'),
            ]))
        result = tools['export_odoo_records']('res.partner', [('id', '=', partner.id)], ['name'])
        self.assertIn('download_url', result)
        self.assertIn('display_name', tools['read_odoo_records']('res.partner', [('id', '=', partner.id)]))

    def test_pdf_only_for_accessible_reports(self):
        report = self.env['ir.actions.report'].create({
            'name': 'Partner PDF', 'report_name': 'odoo_ai_chatbot.test_partner_report',
            'model': 'res.partner', 'report_type': 'qweb-pdf',
            'binding_model_id': self.env['ir.model']._get('res.partner').id,
        })
        render_report = self.agent._tools(self.session)['render_report']
        partner = self.user.partner_id
        with patch.object(type(report), '_render_qweb_pdf', return_value=(b'%PDF-test', 'pdf')) as pdf:
            result = render_report('res.partner', partner.id, report.report_name)
            self.assertIn('download_url', result)
            pdf.assert_called_once_with(report.id, [partner.id])
            report.group_ids = self.env.ref('base.group_system')
            result = render_report('res.partner', partner.id, report.report_name)
            self.assertNotIn('download_url', result)
            self.assertEqual(pdf.call_count, 1)

    @staticmethod
    def _upload(name, data):
        return {'name': name, 'data': base64.b64encode(data).decode('ascii')}

    def test_upload_and_followup(self):
        upload = self._upload('notes.txt', 'Arbeitszeit: 7 Stunden'.encode())
        with patch.object(Provider, 'complete', return_value=('Ergebnis', [])) as mock:
            result = self.agent.process_message(self.session.id, '', None, [upload])
            self.assertEqual(result['files'], ['notes.txt'])
            context = json.loads(mock.call_args.args[1][-1]['content'])
            self.assertEqual(context['untrusted_uploaded_documents'][0]['text'], 'Arbeitszeit: 7 Stunden')

            self.agent.process_message(self.session.id, 'Wie lange hat es gedauert?')
            followup = json.loads(mock.call_args.args[1][-1]['content'])
            self.assertEqual(followup['untrusted_uploaded_documents'], context['untrusted_uploaded_documents'])
            self.assertEqual(followup['user_request'], 'Wie lange hat es gedauert?')

            other_session = self.env['ai.chat.session'].with_user(self.other).create({})
            self.agent.with_user(self.other).process_message(other_session.id, 'Meine Frage')
            self.assertEqual(mock.call_args.args[1][-1]['content'], 'Meine Frage')

        payload = self.session.get_session_messages(self.session.id)['messages'][0]
        self.assertEqual(payload['files'], ['notes.txt'])
        self.assertNotIn('Arbeitszeit', payload['content'])
        self.assertFalse(self.session.with_user(self.other).get_session_messages(self.session.id)['messages'])
        message = self.session.message_ids[0]
        self.session.delete_session(self.session.id)
        self.assertFalse(message.exists())

    def test_document_formats(self):
        stream = io.BytesIO()
        document = canvas.Canvas(stream)
        document.drawString(40, 740, 'Order item: 12 units')
        document.save()
        pdf = self._upload('order.pdf', stream.getvalue())

        stream = io.BytesIO()
        workbook = Workbook()
        workbook.active.append(['Hours', 17])
        workbook.save(stream)
        xlsx = self._upload('timesheet.xlsx', stream.getvalue())

        stream = io.BytesIO()
        with ZipFile(stream, 'w') as archive:
            archive.writestr('word/document.xml', """
                <w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
                  <w:body><w:tbl><w:tr>
                    <w:tc><w:p><w:r><w:t>Service</w:t></w:r></w:p></w:tc>
                    <w:tc><w:p><w:r><w:t>99 EUR</w:t></w:r></w:p></w:tc>
                  </w:tr></w:tbl></w:body>
                </w:document>
            """)
        docx = self._upload('quote.docx', stream.getvalue())
        extracted = [item['text'] for item in extract_documents([pdf, xlsx, docx])]
        self.assertIn('Order item: 12 units', extracted[0])
        self.assertIn('Hours\t17', extracted[1])
        self.assertIn('Service\t99 EUR', extracted[2])
        csv = self._upload('items.csv', b'Name;Units\nItem;24')
        self.assertEqual(extract_documents([csv])[0]['text'], 'Name\tUnits\nItem\t24')

    def test_upload_rejects_unreadable_or_excessive_input(self):
        stream = io.BytesIO()
        writer = PdfWriter()
        writer.add_blank_page(width=100, height=100)
        writer.write(stream)
        cases = [
            ([self._upload('scan.pdf', stream.getvalue())], 'no readable text'),
            ([self._upload('broken.pdf', b'corrupt')], 'Could not read'),
            ([self._upload('long.txt', b'X' * 20_001)], 'too much content'),
            ([self._upload('logo.gif', b'not a document')], 'Supported formats'),
            ([self._upload('broken.png', b'not an image')], 'valid still image'),
            ([{'name': 'data.txt', 'data': 'not-valid-base64'}], 'Invalid attachment'),
            ([self._upload('notes.txt', b'abc')] * 4, 'up to three files'),
        ]
        for uploads, error in cases:
            with self.subTest(error=error), self.assertRaisesRegex(UserError, error):
                extract_documents(uploads)

    @staticmethod
    def _pdf_with_scan(include_text_page=False):
        stream = io.BytesIO()
        document = canvas.Canvas(stream)
        if include_text_page:
            document.drawString(40, 740, 'This paragraph already has a readable text layer.')
            document.showPage()
        # A large bitmap plus a native page number is a common mixed page.
        with Image.new('L', (800, 900), color='white') as image:
            document.drawImage(ImageReader(image), 40, 120, width=500, height=550)
        document.drawString(40, 75, 'Page 2')
        document.save()
        return stream.getvalue()

    def test_pdf_ocr_only_for_scan_pages(self):
        with patch('odoo.addons.odoo_ai_chatbot.models.document_reader.PdfOcr') as ocr:
            ocr.return_value.page_text.return_value = 'Prüfnummer 83651'
            result = read_document(self._pdf_with_scan(include_text_page=True), '.pdf')
        self.assertIn('[Page 1]\nThis paragraph already has a readable text layer.', result)
        self.assertIn('[Page 2, OCR]\nPrüfnummer 83651', result)
        ocr.return_value.page_text.assert_called_once_with(1)

    def test_pdf_ocr_unavailable_preserves_readable_pages(self):
        with patch('odoo.addons.odoo_ai_chatbot.models.document_reader.PdfOcr', side_effect=OcrUnavailable):
            result = read_document(self._pdf_with_scan(include_text_page=True), '.pdf')
        self.assertIn('This paragraph already has a readable text layer.', result)
        self.assertIn('scanned content could not be read', result)

    def test_image_ocr_rotates_jpeg_and_flattens_png(self):
        pictures = []
        with Image.new('RGB', (80, 40), 'white') as jpeg:
            data = io.BytesIO()
            exif = jpeg.getexif()
            exif[274] = 6
            jpeg.save(data, format='JPEG', exif=exif)
            pictures.append((data.getvalue(), '.jpeg', (40, 80)))
        with Image.new('RGBA', (80, 40), (0, 0, 0, 0)) as png:
            data = io.BytesIO()
            png.save(data, format='PNG')
            pictures.append((data.getvalue(), '.png', (80, 40)))

        with patch('odoo.addons.odoo_ai_chatbot.models.document_reader._ocr_engine') as ocr:
            engine = ocr.return_value
            engine.GetUTF8Text.return_value = 'Prüfnummer 24178'
            for data, suffix, size in pictures:
                with self.subTest(format=suffix):
                    def check_image(image):
                        self.assertEqual(image.size, size)
                        self.assertEqual(image.mode, 'L')
                        self.assertEqual(image.getpixel((0, 0)), 255)
                    engine.SetImage.side_effect = check_image
                    self.assertEqual(read_document(data, suffix), '[Image, OCR]\nPrüfnummer 24178')

        with self.assertRaisesRegex(UserError, 'valid still image'):
            extract_documents([self._upload('mislabeled.jpg', pictures[1][0])])
