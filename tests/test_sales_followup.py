import unittest

import sales_care
import sales_followup as follow
import sales_rewards as rewards
import test_quality_lots
import test_sales_rewards
from auth import add_user, login
from quotations import initialize_quotes
from workplace import initialize_workplace


DAY = '2027-01-03'


def seed(db, user, customer=1):
    with db:
        db.execute("""INSERT INTO workplace_tasks(id,title,description,origin,department,due,status)
                      VALUES(71,'Mẫu','','sales','sales','2026-12-30','complete')""")
        db.execute("""INSERT INTO quotations(id,customer_id,requester,state,version)
                      VALUES(71,?,?,'sent',1)""", (customer, user))
        db.execute("""INSERT INTO quotation_versions(quotation_id,version,product,specification,quantity,due,valid_until)
                      VALUES(71,1,'Sản phẩm riêng','','3000','2026-12-30','2027-01-07')""")
        db.execute("""INSERT INTO workplace_events(task_id,action,actor,origin,destination,note,progress,created_at)
                      VALUES(71,'sent',?,'sales','sales','',100,'2026-12-31 17:05:00')""", (user,))


class SalesFollowupTest(unittest.TestCase):
    def setUp(self):
        case = test_sales_rewards.RewardsTest()
        self.addCleanup(case.doCleanups)
        case.setUp()
        self.db = db = case.db
        self.order = case.order
        initialize_workplace(db)
        initialize_quotes(db)
        follow.initialize(db)
        follow.initialize(db)
        seed(db, 'rep')
        self.form = dict(quote='71', version='1', event='0', outcome='wait',
                         note='Chờ duyệt', on_day='2027-02-04')

    def row(self, current=DAY):
        return next(follow.quote_rows(self.db,'own','rep',current))

    def test_vietnam_day_and_reminders_do_not_invent_appointments(self):
        self.assertEqual('2027-01-01', self.row()['sent'])
        self.assertFalse(self.row('2027-01-02')['reminders'])
        self.assertEqual(['Hỏi phản hồi'], self.row()['reminders'])
        self.assertEqual(0, self.db.execute('SELECT count(*) FROM sales_care').fetchone()[0])
        fields = dict(action='care_schedule',kind='quote',source='71',version='1',care_due='2027-01-08')
        sales_care.update(self.db,'own','rep',fields,DAY)
        self.assertFalse(self.row()['reminders'])
        self.assertEqual(['Sắp hết hạn'], self.row('2027-01-04')['reminders'])
        self.assertEqual(['Hết hạn hôm nay'], self.row('2027-01-07')['reminders'])
        self.assertEqual(1, self.db.execute('SELECT count(*) FROM sales_care').fetchone()[0])

    def test_outcomes_revalidate_owner_version_date_and_previous_result(self):
        for who, role in [('helper','own'), ('rep','')]:
            with self.assertRaises(PermissionError):
                follow.record(self.db,role,who,self.form,DAY)
        for invalid in [dict(version='2'),dict(note=' '),dict(on_day='2020-01-01'),dict(outcome='signed'),
                        dict(outcome='open'),dict(outcome='signed',on_day='2026-12-31')]:
            with self.assertRaises(ValueError):
                follow.record(self.db,'own','rep',self.form | invalid,DAY)
        follow.record(self.db,'own','rep',self.form,DAY)
        with self.assertRaises(ValueError):
            follow.record(self.db,'own','rep',self.form,DAY)
        self.assertFalse(self.row()['reminders'])
        self.assertIn('Đến ngày hỏi lại', self.row('2027-02-04')['reminders'])
        follow.record(self.db,'manager','lead',dict(self.form,event='1',outcome='lost',note='Giá'),DAY)
        self.assertTrue(self.row()['lost'])
        self.assertFalse(self.row('2027-01-07')['reminders'])
        follow.record(self.db,'own','rep',dict(self.form,event='2',outcome='open',note='Thay đổi'),DAY)
        follow.record(self.db,'own','rep',dict(self.form,event='3',outcome='signed',note='HĐ01',on_day=DAY),DAY)
        self.assertTrue(self.row()['signed'])
        self.assertEqual(4, len(follow.history(self.db,[71])[71]))
        self.assertEqual('sent',self.db.execute('SELECT state FROM quotations').fetchone()[0])
        with self.db:
            self.db.execute("UPDATE customers SET owner='lead'")
        self.assertFalse(list(follow.quote_rows(self.db,'own','rep',DAY)))
        with self.assertRaises(PermissionError):
            follow.record(self.db,'own','rep',dict(self.form,event='4',outcome='open'),DAY)

    def test_order_and_contract_are_distinct_and_scoped_to_correct_quote(self):
        self.order(1, 1000, 0)
        with self.db:
            self.db.execute("UPDATE customer_po_lines SET source='quote:71:10:1'")
        self.assertFalse(self.row()['so'])
        with self.db:
            self.db.execute("UPDATE customer_po_lines SET source='quote:71:1:1'")
        self.assertTrue(self.row()['so'])
        self.assertFalse(self.row()['signed'])
        self.assertFalse(self.row()['reminders'])
        with self.assertRaises(ValueError):
            follow.record(self.db,'own','rep',dict(self.form,outcome='lost'),DAY)
        with self.db:
            self.db.execute("""INSERT INTO opportunities(customer_id,product,stage,market,order_type)
                              VALUES(1,'Sản phẩm riêng','contracted','domestic','new')""")
            self.db.execute('UPDATE quotations SET opportunity_id=1')
        self.assertTrue(self.row()['signed'])

    def test_paused_crm_preserves_expiry_then_terminal_crm_takes_precedence(self):
        with self.db:
            self.db.execute("""INSERT INTO opportunities(customer_id,product,stage,market,order_type,follow_up)
                              VALUES(1,'Sản phẩm riêng','paused','domestic','new','2027-01-11')""")
            self.db.execute('UPDATE quotations SET opportunity_id=1')
        self.assertFalse(self.row()['reminders'])
        self.assertEqual(['Sắp hết hạn'],self.row('2027-01-04')['reminders'])
        self.assertEqual(['Đến ngày hỏi lại'],self.row('2027-01-11')['reminders'])
        follow.record(self.db,'own','rep',dict(self.form,outcome='signed',note='HĐ02',on_day=DAY),DAY)
        with self.db:
            self.db.execute("UPDATE opportunities SET stage='lost',lost_reason='Dừng dự án'")
        self.assertTrue(self.row()['lost'])
        self.assertFalse(self.row()['signed'])

    def test_reorder_same_spec_different_order_days_and_seven_day_window(self):
        for i,day in enumerate(['01','01','11','14'],1):
            self.order(i, 1000, 0)
            with self.db:
                self.db.execute("""INSERT INTO manufacturing_events(po_id,actor,action,happened,note,changes)
                                VALUES(?,'rep','create',?,'','{}')""",(i,f'2027-01-{day}T10:15:00+07:00'))
        with self.db:
            self.db.execute("UPDATE customer_po_lines SET packaging='Khác' WHERE po_id=4")
        self.assertFalse(follow.forecasts(self.db,'own','rep','2027-01-13'))
        rows = follow.forecasts(self.db,'own','rep','2027-01-14')
        self.assertEqual([(3,2,'2027-01-21')],[(r['line'],r['count'],r['due']) for r in rows])
        self.assertFalse(follow.forecasts(self.db,'own','helper','2027-01-14'))
        fields = dict(action='care_schedule',kind='reorder',source='3',version='0',care_due='2027-01-17')
        sales_care.update(self.db,'own','rep',fields,'2027-01-14')
        self.assertFalse(follow.forecasts(self.db,'manager','lead','2027-01-14'))

    def test_handover_preview_respects_locked_assigned_and_whole_month_rates(self):
        for i,value in enumerate((100,200,100,50,1),1):
            self.order(i,value*rewards.M,value*rewards.M if i!=4 else 0)
        with self.db:
            self.db.execute("""INSERT INTO sales_reward_assignments(po_id,owner,actor,reason)
                              VALUES(2,'rep','lead','Đã giao')""")
            self.db.execute("""INSERT INTO sales_reward_close(period,config,actor) VALUES('2026-12','{}','lead')""")
            self.db.execute("""INSERT INTO sales_reward_orders(po_id,period,owner,number,settled,value)
                              VALUES(3,'2026-12','rep','SO-3','2026-12-31',100000000)""")
            self.db.execute('DELETE FROM so_finance_entries WHERE po_id=5')
        state = rewards.handover_impact(self.db,1,'2027-02-01','lead')
        self.assertEqual((1,2,1,1),tuple(state[k] for k in ('count','fixed','pending','review')))
        self.assertEqual([('2027-01','Lead',100*rewards.M,210000),('2027-01','Rep',-100*rewards.M,-315000)],
                         state['changes'])
        self.assertEqual('rep', self.db.execute('SELECT owner FROM customers').fetchone()[0])
        self.assertFalse(rewards.handover_impact(self.db,1,'2027-02-01','helper')['eligible'])


class FollowupHttpTest(unittest.TestCase):
    def test_queue_outcome_history_and_handover_preview(self):
        f = test_quality_lots.QualityLotTest()
        self.addCleanup(f.doCleanups)
        f.setUp()
        add_user(f.db,'director','internal-sample-only',profile=('Director','management','Tổng Giám đốc'),modules='tasks')
        f.tokens['director'] = login(f.db,'director','internal-sample-only')
        with f.db:
            f.db.execute("INSERT INTO customers(id,name,owner) VALUES(17,'KH & Co','sales')")
        seed(f.db,'sales',17)
        f.request('qc-staff',follow.URL,expected=403)
        fields = dict(quote='71',version='1',event='0',outcome='lost',note='Giá <x>')
        f.request('qc-staff',follow.URL,expected=403,**fields)
        desk = f.request('sales','/workplace/queue')[1]
        self.assertIn('Theo dõi sau báo giá',desk)
        html = f.request('sales',follow.URL+'?tab=all')[1]
        self.assertIn('KH &amp; Co',html)
        self.assertIn('/sales-followup.css?v=',html)
        f.request('sales',follow.URL,expected=422,**dict(fields,note=''))
        f.request('sales',follow.URL,**fields)
        f.request('sales',follow.URL,expected=422,**fields)
        self.assertIn('Giá &lt;x&gt;',f.request('director',follow.URL+'?tab=lost')[1])
        path = '/customers/handover/17'
        with f.db:
            f.db.execute("UPDATE customers SET owner='' WHERE id=17")
        preview = dict(action='preview',owner='sales',current_owner='',note='test')
        f.request('sales',path,expected=403,**preview)
        self.assertIn('Ảnh hưởng dự kiến',f.request('director',path,**preview)[1])
        f.request('director',path,expected=422,**dict(preview,action='save',preview_owner='other'))
        self.assertEqual(0,f.db.execute('SELECT count(*) FROM customer_owner_events').fetchone()[0])
