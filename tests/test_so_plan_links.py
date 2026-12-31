import unittest
from datetime import datetime

import auth
import ceo_orders
import manufacturing_orders as mo
import production_plans as plans
import so_plan_links
import test_quality_lots


class LinePlanTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        f = cls.f = test_quality_lots.QualityLotTest()
        cls.addClassCleanup(f.doCleanups)
        f.setUp()
        cls.db = f.db
        cls.ceo = ('director','member','reports','','management','Tổng giám đốc')
        for name,team,modules in [('planner','planning','warehouse,production_plan'),
                                  ('outside','sales','sales,crm')]:
            auth.add_user(f.db,name,'test-links-password',profile=(name,team,'Nhân viên'),modules=modules)
            f.tokens[name] = auth.login(f.db,name,'test-links-password')
        with cls.db:
            cls.db.executemany("INSERT INTO customers(id,name,owner) VALUES(?,?,'sales')",
                               [(1,'Khách mẫu'),(2,'Khách khác')])
        cls.scope = mo.scope_for(('planner','member','warehouse,production_plan','','planning',''),{'warehouse'})

    def setUp(self):
        self.sale,self.page = self.f.request('sales', '/records/customer-pos/new', action='create',customer_id='1',
                delivery='2099-02-20', product='Viên thử', unit='hộp', quantity='100',
                dosage='Nang', packaging='Hộp 30', product_2='Viên thử',unit_2='hộp', quantity_2='200')
        self.po = int(self.sale.split('/')[-1])
        self.line = mo.po_lines(self.db,self.po)[0]['id']
        self.spec = dict(product='Viên thử',quantity='100',unit='Hộp',dosage='Nang',packaging='Hộp 30',
                         customer_id='1',lot='TP',line='01',start='2099-02-11',finish='2099-02-19',
                         delivery='2099-02-21',response_due='2099-02-10')

    def publish(self,**changes):
        identity = plans.create_plan(self.db,'planner',self.spec | changes)
        with self.db:
            self.db.execute("UPDATE production_plans SET published_version=1,state='published' WHERE id=?", (identity,))
        return identity

    def fields(self,plan,**kwargs):
        return dict(action='so_plan_link',line=str(self.line),revision='0',target=f'{plan}:1:0',
                    reason='Đã kiểm tra <hợp đồng>') | kwargs

    def save(self,fields):
        mo.po_save(self.db,self.scope,self.po,fields,None,datetime.now(mo.VIETNAM))

    def report(self):
        return ceo_orders.snapshot(self.db,self.ceo,{'reports'},'2099-02-01')

    def test_draft_from_exact_line_and_manual_publication_link(self):
        request = self.f.request
        new = f'/production-plans/new?so_line={self.line}'
        self.assertIn(new,request('planner',self.sale)[1])
        self.assertNotIn(new,request('warehouse',self.sale)[1])
        request('warehouse',new,expected=403)
        draft = request('planner',new)[1]
        self.assertIn('value="Viên thử"',draft)
        self.assertIn('value="100"',draft)
        self.assertIn('value="2099-02-20"',draft)
        self.assertIn('value="1" selected',draft)
        fields = dict(self.spec,so_line=str(self.line),so_revision='0')
        request('planner','/production-plans/new',expected=422,**dict(fields,quantity='101'))
        path,page = request('planner','/production-plans/new',**fields)
        request('planner','/production-plans/new',expected=422,**dict(fields,so_revision='1'))
        self.assertIn(f'{self.sale}#so-plan-{self.line}',page)
        self.assertNotIn(path,request('warehouse',self.sale)[1])
        self.assertNotIn(path,request('sales',self.sale)[1])
        self.assertIn(path,request('planner',self.sale)[1])
        plan = int(path.split('/')[-1])
        event = self.db.execute('SELECT id FROM so_plan_events WHERE plan_id=?',(plan,)).fetchone()[0]
        payload = self.fields(plan,revision='1',target=f'{plan}:1:{event}')
        request('warehouse',self.sale,expected=422,**payload)
        request('planner',path,action='submit',revision='0')
        request('admin',path,action='approve',revision='1')
        request('planner',path,action='publish',revision='2')
        self.assertNotIn(self.line,so_plan_links.statuses(self.db))
        self.assertIn(f'value="{payload["target"]}"',request('warehouse',self.sale)[1])
        for actor in ('sales','admin','qa-lead'):
            request(actor,self.sale,expected=403,**payload)
        _,page = request('warehouse',self.sale,**payload)
        self.assertIn('Đã kiểm tra &lt;hợp đồng&gt;',page)
        self.assertNotIn('Đã kiểm tra &lt;hợp đồng&gt;',request('sales',self.sale)[1])
        self.assertIn(f'{path}?version=1',page)
        self.assertIn(f'{self.sale}#so-plan-{self.line}',request('sales',path)[1])
        self.assertNotIn(self.sale+'#',request('outside',path)[1])
        self.assertIn(f'new?line={self.line}&amp;plan={plan}',page)
        request('warehouse',self.sale,expected=422,**payload)
        self.assertFalse(self.db.execute("SELECT 1 FROM manufacturing_orders WHERE plan_id=?", (plan,)).fetchone())

    def test_validation_scope_and_pair_identity(self):
        for changes in (dict(customer_id='2'),dict(customer_id=''),dict(product='Tên khác'),dict(unit='Lọ'),
                        dict(quantity='101'),dict(dosage='Bột'),dict(packaging='Khác')):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.save(self.fields(self.publish(**changes)))
        plan = self.publish()
        for changes in (dict(target=f'{plan}:2:0'),dict(line='0'),dict(reason='  '),dict(revision='2'),
                        dict(line=str(self.line+20)),dict(target=f'{plan}:1:9')):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.save(self.fields(plan,**changes))
        self.save(self.fields(plan))
        with self.assertRaises(ValueError):
            self.save(self.fields(plan,line=str(self.line+1),revision='1'))
        self.assertNotIn(self.line+1,so_plan_links.statuses(self.db))
        self.assertEqual(len(so_plan_links.statuses(self.db)[self.line]),1)

    def test_pending_multi_plan_coverage_and_order_protection(self):
        first = self.publish(quantity='70')
        second = self.publish(quantity='30')
        extra = self.publish(quantity='31')
        before = self.report()
        self.save(self.fields(first))
        with self.assertRaises(ValueError):
            self.save(self.fields(extra,revision='1'))
        self.save(self.fields(second,revision='1'))
        report = self.report()
        self.assertEqual(before['total']-2,report['total'])
        row = next(r for r in report['rows'] if r['title'].startswith(mo.sales_order_code(self.po))
                   and any(p.endswith(f'#so-line-{self.line}') for _,p in r['links']))
        self.assertEqual(row['label'],'Lịch sản xuất vượt hạn')
        self.assertFalse(row['complete'])
        self.assertFalse(row['qa_hold'])
        order = dict(action='create',code='MO-TR-01.01',lot='TP-1',quantity='70',line_id=str(self.line),plan_id=str(first))
        for changes in (dict(line_id=''),dict(line_id=str(self.line+1)),dict(plan_id=''),dict(quantity='71')):
            self.f.request('warehouse', mo.ORDER_URL+'/new',expected=422,**(order | changes))
        first_path,_ = self.f.request('warehouse', mo.ORDER_URL+'/new',**dict(order,quantity='45'))
        again = dict(order,code='MO-TR-01.02',lot='TP-2')
        self.f.request('warehouse',mo.ORDER_URL+'/new',expected=422,**dict(again,quantity='26'))
        self.f.request('warehouse',mo.ORDER_URL+'/new',**dict(again,quantity='25'))
        edit = dict(order,action='edit',revision='0')
        self.f.request('warehouse',first_path,expected=422,**dict(edit,quantity='46'))
        self.f.request('warehouse',first_path,**dict(edit,quantity='45',note='Đối chiếu lại'))
        self.assertEqual(self.report()['total'],report['total'])
        selected = so_plan_links.statuses(self.db)[self.line]
        actual = next(e for e in selected if e['ordered'])
        self.assertEqual(actual['plan_id'],first)
        self.assertEqual(so_plan_links.pending(selected),30)
        with self.assertRaises(ValueError):
            self.save(self.fields(first,action='so_plan_unlink',target=f'{first}:1:{actual["id"]}',revision='2'))

    def test_prior_publication_when_draft_exists_and_recheck_after_republish(self):
        plan = self.publish()
        plans.update_plan(self.db,plan,'planner','planning_lead','0',dict(self.spec,action='revise',
                          change_reason='Điều chỉnh',delivery='2099-02-19',note='Ghi chú bản nháp'))
        self.save(self.fields(plan))
        state, = so_plan_links.statuses(self.db)[self.line]
        self.assertEqual(state['issue'],'')
        self.assertNotIn('Ghi chú bản nháp',self.f.request('warehouse',self.sale)[1])
        with self.db:
            self.db.execute("UPDATE production_plans SET published_version=2,state='published' WHERE id=?", (plan,))
        self.assertIn('đổi phiên bản',so_plan_links.statuses(self.db)[self.line][0]['issue'])
        self.assertIn('Đối chiếu liên kết',str(self.report()))
        self.save(self.fields(plan,revision='1',action='so_plan_unlink',target=f'{plan}:1:{state["id"]}'))
        self.assertNotIn(self.line,so_plan_links.statuses(self.db))
        self.f.request('warehouse',mo.ORDER_URL+'/new',expected=422,action='create',code='MO-OLD-01.01',
                       line_id=self.line,plan_id=plan,so_plan_event=state['id'],lot='TP-STALE',quantity=10)
        event = self.db.execute('SELECT max(id) FROM so_plan_events WHERE plan_id=?',(plan,)).fetchone()[0]
        self.save(self.fields(plan,revision='2',target=f'{plan}:2:{event}'))
        self.assertEqual(so_plan_links.statuses(self.db)[self.line][0]['version'],2)
        self.assertEqual(self.db.execute('SELECT count(*) FROM so_plan_events WHERE plan_id=?',(plan,)).fetchone()[0],3)
