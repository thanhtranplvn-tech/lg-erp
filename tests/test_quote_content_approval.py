import re
import unittest

import test_quote_manufacturing_workflow as workflow


class QuoteContentApprovalTest(unittest.TestCase):
    def setUp(self):
        f = self.workflow = workflow.QuoteManufacturingWorkflowTest()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.visit, self.db = f.visit, f.fixture.db

    def prepare(self, name='noi-bo.xlsx', data=b'workbook', versions=1):
        f = self.workflow
        path, _ = f.visit('sales','/quotations/new',customer_id=f.customer, due='2099-06-01',
                          quotation_products='[{"name":"Sản phẩm mẫu","kind":"granules","package":"sachet",'
                          '"sale":"box","scope":"full","net":"3","per_box":"20","lot":"3000"}]')
        f.visit('planner',path,action='receive',revision='0')
        for n in range(versions):
            f.visit('planner',path,action='return',revision=str(1+2*n),finance_reviewer='finance',
                    files=((name,data),))
            if n+1 < versions:
                f.visit('finance',path,action='finance_return',revision=str(2+2*n),note='Cập nhật')
        f.visit('finance',path,action='finance_approve',revision=str(2*versions),signer='director',
                files=(('kiem-tra.xlsx',b'private'),),note='Ghi chú riêng của kế toán')
        return path

    def test_version_three_approval_hands_off_without_a_signature_or_exposing_the_workbook(self):
        path = self.prepare(versions=3)
        view = self.visit('director',path)[1]
        form = next(x for x in re.findall('<form .*?</form>',view,re.S) if 'value="approve_content"' in x)
        self.assertNotIn('type="file"',form)
        self.assertNotIn('share_pdf',form)
        self.assertIn('Duyệt kèm bản đã ký',view)
        data = dict(action='approve_content',revision='7',note='Đồng ý phương án này')
        for who in ('sales','admin','planner','finance'):
            self.visit(who,path,expected=403,**data)
        self.visit('director',path,expected=422,**dict(data,revision='5'))
        self.visit('director',path,expected=422,share_pdf='yes',**data)
        self.visit('director',path,expected=422,files=(('extra.pdf',b'%PDF-1.4'),),**data)
        self.visit('director',path,**data)
        self.visit('director',path,expected=403,**data)
        self.assertEqual(self.db.execute('SELECT version,approver,published_pdf FROM quotation_content_approvals').fetchall(),
                         [(3,'director',0)])
        self.assertEqual(self.db.execute('SELECT count(*) FROM quotation_signatures').fetchone()[0],0)
        self.assertEqual(self.visit('director',path+'/result-files/3')[1],'workbook')
        page = self.visit('sales',path)[1]
        self.assertIn('Đã duyệt nội dung · Chưa có bản gửi khách',page)
        self.assertIn('Đồng ý phương án này',page)
        for hidden in ('noi-bo.xlsx','kiem-tra.xlsx','Ghi chú riêng của kế toán','value="sent"','Đã ký · Chờ gửi khách'):
            self.assertNotIn(hidden,page)
        self.assertIn(path,self.visit('sales','/notifications')[1])
        self.assertIn(path,self.visit('sales','/workplace/queue?module=quotations')[1])
        for route in ('result-files','signed-files','finance-draft','finance-files'):
            self.visit('sales',f'{path}/{route}/3',expected=404)
        self.visit('sales',path,action='sent',revision='8',expected=403)
        self.visit('sales',path,action='attach_signed',revision='8',expected=403)
        for name in ('renamed.pdf','private.xlsx'):
            self.visit('director',path,action='attach_signed',revision='8',expected=422,files=((name,b'workbook'),))
        self.visit('director',path,action='attach_signed',revision='8',files=(('customer.pdf',b'%PDF-1.4 signed'),))
        self.assertEqual(self.visit('sales',path+'/signed-files/3')[1],'%PDF-1.4 signed')
        self.visit('sales-other',path+'/signed-files/3',expected=404)
        self.visit('sales',path,action='sent',revision='9')

    def test_pdf_release_requires_opt_in_and_matches_the_reviewed_file(self):
        path = self.prepare('approved.PDF',b'%PDF-1.4 original')
        self.visit('director',path,action='approve_content',revision='3')
        self.visit('sales',path+'/signed-files/1',expected=404)
        self.visit('director',path,action='publish_existing',revision='4',expected=422)
        self.visit('director',path,action='publish_existing',revision='4',share_pdf='yes')
        self.assertIn('PDF đã duyệt · Chưa ký',self.visit('sales',path)[1])
        self.assertEqual(self.visit('sales',path+'/signed-files/1')[1],'%PDF-1.4 original')
        self.visit('sales',path,action='hold',revision='5',note='Đối chiếu')
        self.visit('sales',path+'/signed-files/1',expected=404)
        self.visit('director',path,action='release_hold',revision='6')
        self.visit('sales',path,action='sent',revision='7')

    def test_mislabeled_workbook_cannot_be_released_as_an_existing_pdf(self):
        path = self.prepare('workbook.pdf',b'PK\x03\x04not-a-pdf')
        self.visit('director',path,action='approve_content',revision='3',share_pdf='yes',expected=422)
        self.visit('director',path,action='approve_content',revision='3')
        self.visit('director',path,action='publish_existing',revision='4',share_pdf='yes',expected=422)
        self.visit('sales',path+'/signed-files/1',expected=404)

    def test_sales_requests_external_copy_and_preserves_internal_version(self):
        path = self.prepare()
        self.visit('director',path,action='approve_content',revision='3')
        self.visit('sales-other',path,action='request_pdf',revision='4',note='Làm bản gửi',expected=403)
        self.visit('sales',path,action='request_pdf',revision='4',note='Làm bản gửi')
        self.assertIn('Làm bản gửi',self.visit('planner',path)[1])
        self.visit('planner',path,action='return',revision='5',finance_reviewer='finance',
                   files=(('for-customer.pdf',b'%PDF-1.4 clean'),))
        self.visit('finance',path,action='finance_approve',revision='6',signer='director')
        with self.db:
            self.db.execute("UPDATE quotation_versions SET result_data=? WHERE version=2",(b'%PDF-1.4 changed',))
        self.visit('director',path,action='approve_content',revision='7',share_pdf='yes',expected=422)
        with self.db:
            self.db.execute("UPDATE quotation_versions SET result_data=? WHERE version=2",(b'%PDF-1.4 clean',))
        self.visit('director',path,action='approve_content',revision='7',share_pdf='yes')
        self.assertEqual(self.visit('sales',path+'/signed-files/2')[1],'%PDF-1.4 clean')
        self.visit('sales',path+'/result-files/1',expected=404)
        self.visit('sales',path+'/signed-files/1',expected=404)
        self.assertEqual(self.db.execute('SELECT version,published_pdf FROM quotation_content_approvals ORDER BY version').fetchall(),
                         [(1,0),(2,1)])
