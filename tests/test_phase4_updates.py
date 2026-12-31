import unittest
from unittest.mock import patch
from datetime import date,timedelta
from html import unescape

import auth
import ceo_brief
import manufacturing_orders as orders
import order_updates
import quality
import so_tracking
import test_quality_lots


class UpdateFlows(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        f = cls.f = test_quality_lots.QualityLotTest()
        cls.addClassCleanup(f.doCleanups)
        f.setUp()
        for name,team,position in [('accountant','finance-hr','Nhân viên'),('executive','management','Tổng Giám đốc')]:
            auth.add_user(f.db,name,'test-tracking-password',profile=(name,team,position),
                          modules='tasks,finance,products,reports')
            f.tokens[name] = auth.login(f.db,name,'test-tracking-password')
        with f.db:
            customer = f.db.execute("INSERT INTO customers(name,owner) VALUES ('Khách <thử>','sales')").lastrowid
        cls.current = quality.today()
        cls.path, _ = f.request('sales',orders.PO_URL+'/new',action='create',customer_id=customer,
                                delivery='2099-12-20',product='Hộp <A>',unit='hộp',quantity='50',
                                product_2='Hộp B',unit_2='hộp',quantity_2='80')
        f.request('accountant',cls.path,action='so_value',revision='0',amount='15000000',reference='HĐ-11')
        f.request('accountant',cls.path,action='so_collections',revision='1',reference='Đợt riêng hợp đồng',
                  due_on=cls.current,planned_amount='10000000',due_on_2='2099-12-01',planned_amount_2='5000000')
        f.request('accountant',cls.path,action='so_cash',revision='2',amount='3000000',
                  kind='deposit',reference='Cọc A',day=cls.current)

    def test_scoped_desk_to_sales_order(self):
        f = self.f
        finance = order_updates.url('finance')
        planning = order_updates.url('planning')
        desk = '/workplace/queue'
        for actor,path,other in [('warehouse',planning,finance),('accountant',finance,planning)]:
            for start in (desk,orders.PO_URL):
                page = f.request(actor,start)[1]
                self.assertIn(path,page)
                self.assertNotIn(other,page)
                self.assertNotIn('đã xử lý hết việc cần làm',page)
            f.request(actor,other,expected=403)
        for actor in ('sales','qa-staff','executive'):
            f.request(actor,finance,expected=403)
            f.request(actor,planning,expected=403)
        f.request('accountant',orders.PO_URL+'?update=unknown',expected=403)
        views = f.request('warehouse',unescape(order_updates.url('planning','plan')))[1]
        self.assertIn('Hộp &lt;A&gt;',views)
        self.assertIn('2/2 dòng sản phẩm',views)
        self.assertIn(self.path+'#so-plan-1',views)
        self.assertIn('id="so-plan-1"', f.request('warehouse',self.path)[1])
        self.assertNotIn('7.000.000',views)
        pay = f.request('accountant',unescape(order_updates.url('finance','due')))[1]
        self.assertIn('1/1 đơn',pay)
        self.assertIn(self.path+'#so-collections',pay)
        self.assertIn('id="so-collections"', f.request('accountant',self.path)[1])

    def test_ceo_day_drilldown_reports_unpaid_installment_not_contract(self):
        url = ceo_brief.URL+'&tab=cash'
        today = self.current
        page = self.f.request('executive',url)[1]
        self.assertIn('br-calendar',page)
        self.assertIn('filter='+today,page)
        selected = self.f.request('executive',url+'&filter='+today)[1].split('id="brief-rows"')[1]
        self.assertIn('Dự thu '+ceo_brief.day(today)+' · 7.000.000 đ',selected)
        self.assertIn(self.path+'#so-finance',selected)
        self.f.request('accountant',url+'&filter='+today,expected=403)
        self.assertIn('Còn thu',self.f.request('executive',url+'&filter=%3Ctest%3E')[1])

    def test_same_day_both_directions_and_date_bounds(self):
        today = date.fromisoformat(self.current)
        days = [(today+timedelta(days=i)).isoformat() for i in (-1,0,6,7)]
        rows = [dict(payment_days={days[0]:100, days[1]:20, days[3]:50}),
                dict(collection_days={days[1]:200,days[2]:500}),dict(collection_days={days[1]:30})]
        self.assertEqual(ceo_brief.cash_week(rows,self.current),{days[1]:[230,20],days[2]:[500,0]})

    def test_queues_preserve_read_only_and_own_denominators(self):
        db = self.f.db
        before = db.total_changes
        db.execute('PRAGMA query_only=ON')
        try:
            for name,topic,size in [('warehouse','planning',2),('accountant','finance',1)]:
                user = auth.session_user(db,self.f.tokens[name])
                scope = orders.scope_for(user,{'finance','warehouse'})
                rows = order_updates.records(db,scope,topic,self.current)
                self.assertEqual(len(rows),size)
            self.assertEqual(so_tracking.financials(db,1)['received'],3000000)
        finally:
            db.execute('PRAGMA query_only=OFF')
        self.assertEqual(db.total_changes,before)

    def test_planning_keeps_partial_connections_actionable(self):
        planned = dict(quantity=30, used=0, issue='')
        with patch('order_updates.so_plan_links.statuses',return_value={1:[planned]}):
            def signal():
                rows = order_updates.planning(self.f.db,self.current)
                return next(row for row in rows if row['target']=='so-line-1')['reasons']['plan']
            self.assertIn('Còn 20 hộp',signal())
            planned['quantity'] = 50
            self.assertIn('chờ lập lệnh',signal())
            planned['issue'] = 'Cập nhật phiên bản'
            self.assertIn('Đối chiếu',signal())
