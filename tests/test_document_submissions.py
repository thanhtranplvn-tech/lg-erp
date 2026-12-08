import re
import unittest
from urllib.parse import urlencode

from auth import add_user, login
import test_quality_lots


URL = '/records/document-submissions'
LIBRARY = '/records/legal-documents'


class DocumentSubmissionTest(unittest.TestCase):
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
        _, retry = visit('sales-lead', path, expected=422, action='review', revision='2', note='Ghi chú duyệt của Phòng Kinh doanh')
        self.assertIn('Ghi chú duyệt của Phòng Kinh doanh', retry)
        page = visit('sales-lead', path, action='review', revision='3')[1]
        self.assertIn('Chờ ký', page)
        visit('director', path, expected=422, action='sign', revision='4')
        visit('director', path, action='sign', revision='4', files=(('hop-dong-da-ky.pdf', b'%PDF-1.4'),))
        self.assertIn('Đã ký', visit('sales', path)[1])
        self.assertIn('hop-dong-da-ky.pdf', visit('sales', path)[1])
        self.assertNotIn('Hợp đồng dịch vụ mẫu', visit('sales', LIBRARY)[1])
