import re
import unittest
from urllib.parse import urlencode

from auth import add_user, login
import test_quality_lots


URL = '/records/document-submissions'
LIBRARY = '/records/legal-documents'


class DocumentSubmissionTest(unittest.TestCase):
    def test_signer_can_approve_content_without_claiming_a_signed_file(self):
        fixture = test_quality_lots.QualityLotTest()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        for actor, team, position in (('finance-head', 'finance-hr', 'Trưởng phòng KT-NS'),
                                      ('director', 'management', 'Tổng Giám đốc')):
            add_user(fixture.db, actor, 'document-test-only', profile=(actor, team, position), modules='finance,tasks')
            fixture.tokens[actor] = login(fixture.db, actor, 'document-test-only')
        visit = fixture.request
        files = (('phu-luc.txt', b'Ban trinh'),)
        path, _ = visit('sales', URL + '/new', action='submit', kind='appendix', title='Phụ lục thử',
                        description='Kiểm tra', partner='Đối tác', reviewer='finance-head', signer='director', files=files)
        visit('director', path, action='approve_content', revision='1', expected=403)
        visit('finance-head', path, action='review', revision='1')
        page = visit('director', path)[1]
        form = next(body for body in re.findall(r'<form .*?</form>', page, re.S) if 'value="approve_content"' in body)
        self.assertIn('Duyệt nội dung · Không cần tải tệp',page)
        self.assertIn('Duyệt kèm bản đã ký',page)
        self.assertNotIn('type="file"', form)
        visit('sales', path, action='approve_content', revision='2', expected=403)
        visit('finance-head', path, action='approve_content', revision='2', expected=403)
        visit('director', path, action='approve_content', revision='1', expected=422)
        visit('director', path, action='approve_content', revision='2', files=files, expected=422)
        _, page = visit('director', path, action='approve_content', revision='2', note='OK nội dung')
        self.assertIn('Đã duyệt nội dung · Chưa có bản ký', page)
        self.assertIn('OK nội dung', visit('sales', path)[1])
        self.assertIn('Duyệt nội dung', visit('sales', '/notifications')[1])
        self.assertNotIn(path, visit('director', URL + '?box=review')[1])
        self.assertIn(path, visit('director', URL + '?box=approved_content')[1])
        self.assertNotIn(path, visit('director', '/workplace/queue?module=document-submissions')[1])
        self.assertEqual(fixture.db.execute('SELECT signed FROM document_submission_files').fetchall(), [(0,)])
        visit('director', path, action='attach_signed', revision='3', expected=422)
        visit('sales', path, action='attach_signed', revision='3', files=files, expected=403)
        visit('director', path, action='attach_signed', revision='3', files=(('da-ky.pdf', b'%PDF-1.4'),))
        page = visit('sales', path)[1]
        self.assertIn('Đã ký', page)
        self.assertIn('da-ky.pdf', page)
        self.assertIn('phu-luc.txt', page)
        self.assertEqual(fixture.db.execute('SELECT count(*) FROM document_submission_files WHERE signed=1').fetchone()[0], 1)

    def test_new_assignments_list_managers_and_keep_existing_handlers(self):
        fixture = test_quality_lots.QualityLotTest()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        for name, team, title, modules in (
            ('ra-staff', 'ra', 'Nhân viên pháp lý', 'ra'),
            ('ra-lead', 'ra', 'Trưởng bộ phận RA', 'ra'),
            ('bod-assistant', 'management', 'Trợ lý Tổng Giám đốc', 'reports,document_sign'),
            ('deputy-director', 'management', 'Phó Tổng Giám đốc', 'reports,document_sign'),
        ):
            add_user(fixture.db, name, 'document-test-only', profile=(name, team, title), modules=modules)
            fixture.tokens[name] = login(fixture.db, name, 'document-test-only')
        visit = fixture.request
        page = visit('sales', URL + '/new?kind=contract&origin=sales')[1]
        reviewers = re.search(r'<select name="reviewer">(.*?)</select>', page)[1]
        signers = re.search(r'<select name="signer">(.*?)</select>', page)[1]
        self.assertIn('value="ra-lead" data-contract-only', reviewers)
        self.assertIn('value="deputy-director"', signers)
        for name in ('ra-staff', 'bod-assistant', 'admin'):
            self.assertNotIn(f'value="{name}"', reviewers)
            self.assertNotIn(f'value="{name}"', signers)

        fields = dict(action='submit', kind='contract', title='Hợp đồng thử phân quyền', description='Đề nghị duyệt',
                      partner='Đối tác mẫu', reviewer='ra-lead', signer='deputy-director')
        files = (('hop-dong.txt', b'Hop dong noi bo'),)
        visit('sales', URL + '/new', expected=422, files=files, **dict(fields, reviewer='ra-staff'))
        visit('sales', URL + '/new', expected=422, files=files, **dict(fields, signer='bod-assistant'))
        path, _ = visit('sales', URL + '/new', files=files, **fields)
        options = re.search(r'<select name="assignee" required>(.*?)</select>', visit('admin', path)[1])[1]
        self.assertIn('value="deputy-director"', options)
        self.assertNotIn('value="ra-staff"', options)
        visit('admin', path, expected=422, action='assign', revision='1', assignee='ra-staff', note='Đổi người')
        with fixture.db:
            fixture.db.execute("""UPDATE document_submission_versions SET reviewer='ra-staff',signer='bod-assistant'
                                  WHERE submission=? AND version=1""", (path.rsplit('/', 1)[-1],))
        self.assertIn('Chờ ký', visit('ra-staff', path, action='review', revision='1')[1])
        _, page = visit('bod-assistant', path, action='sign', revision='2', files=(('da-ky.pdf', b'%PDF-1.4'),))
        self.assertIn('Đã ký', page)
        draft, _ = visit('sales', URL + '/new', **dict(fields, action='save'))
        with fixture.db:
            fixture.db.execute("""UPDATE document_submission_versions SET signer='bod-assistant'
                                  WHERE submission=? AND version=1""", (draft.rsplit('/', 1)[-1],))
        self.assertIn('Kiểm tra và chọn lại người duyệt hoặc người ký', visit('sales', draft)[1])

    def test_sales_can_route_a_document_to_the_finance_hr_head(self):
        fixture = test_quality_lots.QualityLotTest()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        for name, team, title, modules in (
            ('finance-head', 'finance-hr', 'Trưởng phòng Kế toán – Nhân sự', 'finance'),
            ('finance-staff', 'finance-hr', 'Nhân viên Kế toán', 'finance'),
            ('director', 'management', 'Tổng Giám đốc', 'reports'),
        ):
            add_user(fixture.db, name, 'document-test-only', profile=(name, team, title), modules=modules)
            fixture.tokens[name] = login(fixture.db, name, 'document-test-only')
        visit = fixture.request
        for url in (URL + '/new', URL + '/new?kind=contract&origin=sales'):
            page = visit('sales', url)[1]
            reviewers = re.search(r'<select name="reviewer">(.*?)</select>', page)[1]
            self.assertIn('value="finance-head">', reviewers)
            self.assertNotIn('value="finance-staff"', reviewers)
        qa_page = visit('qa-lead', URL + '/new?kind=contract')[1]
        self.assertNotIn('value="finance-head"', qa_page)

        fields = dict(action='submit', kind='contract', title='Hợp đồng Kinh doanh mẫu', description='Kiểm tra điều khoản',
                      partner='Đối tác mẫu', reviewer='finance-head', signer='director')
        files = (('hop-dong.txt', b'Noi dung noi bo'),)
        visit('sales', URL + '/new', expected=422, files=files, **dict(fields, reviewer='finance-staff'))
        path, page = visit('sales', URL + '/new', files=files, **fields)
        self.assertIn('Chờ duyệt', page)
        self.assertIn(path, visit('finance-head', URL + '?box=review')[1])
        self.assertIn('Hợp đồng Kinh doanh mẫu', visit('finance-head', '/notifications')[1])
        visit('finance-staff', path, expected=404)
        self.assertIn('Chờ ký', visit('finance-head', path, action='review', revision='1')[1])
        visit('finance-head', path, expected=403, action='sign', revision='2')
        _, page = visit('director', path, action='sign', revision='2',
                        files=(('hop-dong-da-ky.pdf', b'%PDF-1.4'),))
        self.assertIn('Đã ký', page)

    def test_appendix_requires_a_visible_partner_only_when_submitting(self):
        fixture = test_quality_lots.QualityLotTest()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        for name, team, title, modules in (
            ('finance-head', 'finance-hr', 'Trưởng phòng Kế toán – Nhân sự', 'finance'),
            ('director', 'management', 'Tổng Giám đốc', 'reports'),
        ):
            add_user(fixture.db, name, 'document-test-only', profile=(name, team, title), modules=modules)
            fixture.tokens[name] = login(fixture.db, name, 'document-test-only')
        visit = fixture.request
        page = visit('sales', URL + '/new?kind=appendix')[1]
        basics = re.search(r'id="document-form-basics".*?</section>', page, re.S)[0]
        self.assertRegex(basics, r'<input [^>]*name="partner"[^>]* required')
        self.assertIn('formnovalidate', page)
        self.assertEqual(page.count('name="partner"'), 1)

        fields = dict(kind='appendix', title='Phụ lục hợp đồng mẫu', description='Kiểm tra điều khoản',
                      reviewer='finance-head', signer='director', due='2099-12-11')
        files = (('phu-luc.txt', b'Phu luc noi bo'),)
        path, page = visit('sales', URL + '/new', action='save', files=files, **fields)
        self.assertIn('Bản nháp', page)
        self.assertIn('phu-luc.txt', page)
        _, retry = visit('sales', path, expected=422, action='submit', revision='1', **fields)
        self.assertIn('Nhập tên đối tác hoặc bên ký', retry)
        self.assertNotIn('Kiểm tra trường partner', retry)
        self.assertIn('phu-luc.txt', retry)
        _, retry = visit('sales', path, expected=422, action='submit', revision='1', partner='A' * 181, **fields)
        self.assertIn('Tên đối tác hoặc bên ký tối đa 180 ký tự', retry)
        _, page = visit('sales', path, action='submit', revision='1', partner='Đối tác mẫu', **fields)
        self.assertIn('Chờ duyệt', page)
        self.assertIn('phu-luc.txt', page)
        self.assertIn('Phụ lục hợp đồng mẫu', visit('finance-head', '/notifications')[1])
        self.assertIn('Chờ ký', visit('finance-head', path, action='review', revision='2')[1])
        self.assertIn('Phụ lục hợp đồng mẫu', visit('director', '/notifications')[1])

    def test_author_can_add_remove_and_replace_current_attachments(self):
        fixture = test_quality_lots.QualityLotTest()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        add_user(fixture.db, 'director', 'document-test-only',
                 profile=('Giám đốc mẫu', 'management', 'Tổng Giám đốc'), modules='reports')
        visit = fixture.request
        fields = dict(kind='document', title='Hồ sơ tệp mẫu', description='Xin duyệt hồ sơ',
                      reviewer='director', manage_attachments='1')
        path, page = visit('sales', URL + '/new', action='save', **fields,
                           files=(('giu.txt', b'Giu'), ('bo.txt', b'Bo')))
        identity = int(path.rsplit('/', 1)[1])

        def version_files(version):
            return dict(fixture.db.execute('''SELECT name,id FROM document_submission_files
                WHERE submission=? AND version=? AND signed=0 ORDER BY id''', (identity, version)))

        original = version_files(1)
        self.assertIn(f'name="remove_file_{original["bo.txt"]}"', page)
        visit('admin', path, expected=403, action='save', revision='1', **fields)
        visit('sales', path, action='save', revision='1', **fields, files=(('them.txt', b'Them'),))
        added = version_files(2)
        self.assertEqual(list(added), ['giu.txt', 'bo.txt', 'them.txt'])
        visit('sales', path, expected=422, action='save', revision='2', **fields,
              **{f'remove_file_{original["bo.txt"]}': '1'})
        visit('sales', path, expected=422, action='save', revision='2', **fields,
              files=(('a.txt', b'A'), ('b.txt', b'B'), ('c.txt', b'C')))
        visit('sales', path, action='save', revision='2', **fields, **{f'remove_file_{added["bo.txt"]}': '1'})
        retained = version_files(3)
        self.assertEqual(list(retained), ['giu.txt', 'them.txt'])
        removals = {f'remove_file_{file_id}': '1' for file_id in retained.values()}
        _, retry = visit('sales', path, expected=422, action='submit', revision='3', **fields, **removals)
        for field in removals:
            self.assertIn(f'name="{field}" value="1" checked', retry)

        _, page = visit('sales', path, action='submit', revision='3', **fields,
                        files=(('thay.txt', b'Thay'),), **{f'remove_file_{retained["them.txt"]}': '1'})
        self.assertIn('Chờ duyệt', page)
        self.assertNotIn('name="remove_file_', page)
        current = version_files(4)
        self.assertEqual(list(current), ['giu.txt', 'thay.txt'])
        self.assertEqual(version_files(1), original)
        self.assertNotIn('bo.txt', page)
        self.assertNotIn('them.txt', visit('admin', path)[1])
        visit('admin', f'{path}/files/{original["bo.txt"]}', expected=404)
        self.assertEqual(visit('admin', f'{path}/files/{current["thay.txt"]}')[1], 'Thay')
        visit('sales', path, expected=403, action='save', revision='4', **fields)

        legacy = {key: value for key, value in fields.items() if key != 'manage_attachments'}
        legacy_path, _ = visit('sales', URL + '/new', action='save', **legacy, files=(('cu.txt', b'Cu'),))
        identity = int(legacy_path.rsplit('/', 1)[1])
        visit('sales', legacy_path, action='save', revision='1', **legacy, files=(('moi.txt', b'Moi'),))
        self.assertEqual(list(version_files(2)), ['moi.txt'])

    def test_legal_document_review_return_sign_and_private_files(self):
        fixture = test_quality_lots.QualityLotTest()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        for name, team, title in (
            ('sales-lead', 'sales', 'Trưởng phòng Kinh doanh'),
            ('director', 'management', 'Tổng Giám đốc'),
        ):
            add_user(fixture.db, name, 'document-test-only', profile=(name, team, title), modules='tasks')
            fixture.tokens[name] = login(fixture.db, name, 'document-test-only')
        visit = fixture.request
        self.assertIn('Trình hồ sơ', visit('sales', '/workplace/queue')[1])
        self.assertIn(URL + '/new?kind=contract', visit('sales', LIBRARY)[1])
        form = visit('sales', URL + '/new?kind=contract')[1]
        self.assertIn('Số hợp đồng', form)
        self.assertIn('Đối tác hoặc bên ký', form)
        fields = dict(action='submit', kind='contract', title='Hợp đồng dịch vụ mẫu', description='Xem điều khoản mới',
                      partner='Đối tác mẫu', number='HD-MAU-01', due='2099-03-01', effective='2099-03-02',
                      expires='2099-12-31', reviewer='sales-lead', signer='director')
        files = (('ban-thao.txt', b'Ban thao noi bo'), ('phu-luc.txt', b'Phu luc noi bo'))
        visit('sales', URL + '/new', expected=422, files=files, **dict(fields, signer='qa-staff'))
        path, page = visit('sales', URL + '/new', files=files, **fields)
        self.assertIn('Chờ duyệt', page)
        self.assertIn('HD-MAU-01', page)
        attachment = re.search(r'href="(' + path + r'/files/\d+)\?preview=1"', page)[1]
        self.assertIn(path, visit('sales', URL + '?box=mine')[1])
        reviewer_filter = urlencode(dict(box='review', q='hop dong dich vu', status='review'))
        inbox = visit('sales-lead', f'{URL}?{reviewer_filter}')[1]
        self.assertIn(path, inbox)
        self.assertIn('01/03/2099', inbox)
        self.assertNotIn(path, visit('sales-lead', URL + '?box=review&status=signing')[1])
        self.assertNotIn(path, visit('qc-staff', f'{URL}?{reviewer_filter}')[1])
        self.assertIn(path, visit('sales-lead', '/workplace/queue?module=document-submissions')[1])
        self.assertIn('Hợp đồng dịch vụ mẫu', visit('sales-lead', '/notifications')[1])
        visit('qc-staff', path, expected=404)
        visit('qc-staff', attachment, expected=404)
        visit('sales', path, expected=403, action='review', revision='1')
        visit('sales-lead', path, expected=422, action='return', revision='1')
        visit('sales-lead', path, action='return', revision='1', note='Điều chỉnh hiệu lực')
        page = visit('sales', path, **dict(fields, revision='2', effective='2099-03-03'))[1]
        self.assertIn('Phiên bản 2', page)
        self.assertIn('Điều chỉnh hiệu lực', page)
        self.assertIn('ban-thao.txt', page)
        self.assertEqual(visit('sales-lead', attachment)[1], 'Ban thao noi bo')
        _, retry = visit('sales-lead', path, expected=422, action='review', revision='2', note='Ghi chú duyệt của Phòng Kinh doanh')
        self.assertIn('Ghi chú duyệt của Phòng Kinh doanh', retry)
        page = visit('sales-lead', path, action='review', revision='3')[1]
        self.assertIn('Chờ ký', page)
        visit('director', path, expected=422, action='sign', revision='4')
        visit('director', path, action='sign', revision='4', files=(('hop-dong-da-ky.pdf', b'%PDF-1.4'),))
        self.assertIn('Đã ký', visit('sales', path)[1])
        self.assertIn('hop-dong-da-ky.pdf', visit('sales', path)[1])
        self.assertNotIn('Hợp đồng dịch vụ mẫu', visit('sales', LIBRARY)[1])
