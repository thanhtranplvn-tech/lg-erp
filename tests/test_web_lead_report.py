import sqlite3
import unittest
from datetime import datetime, timedelta, timezone

import manufacturing_orders
import quotations
import revenue_sources
import sales_followup
import so_tracking
import web_lead_report as report
import web_leads as leads
import workplace
from test_web_leads import prepare, roster, submission


NOW = datetime.fromisoformat('2027-02-05T09:45:00+07:00')


class WebsiteReportTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        prepare(self.db)
        workplace.initialize_workplace(self.db)
        quotations.initialize_quotes(self.db)
        manufacturing_orders.initialize_manufacturing(self.db)
        so_tracking.initialize(self.db)
        sales_followup.initialize(self.db)
        leads.act(self.db, 'manager', 'boss', roster(['alpha']), NOW)

    def request(self, key='client', *, when=NOW - timedelta(hours=2), **fields):
        data = submission(key, submitted_at=when.astimezone(timezone.utc).isoformat(), **fields)
        return leads.ingest(self.db, data, when)

    def opportunity(self, key='client', *, product='A', market='domestic', **fields):
        lead = self.request(key, **fields)
        leads.act(self.db, 'sales', 'alpha', dict(action='contact', id=str(lead), note='Đã gọi'),
                  NOW - timedelta(minutes=110))
        leads.act(self.db, 'sales', 'alpha',
                  dict(action='convert', id=str(lead), product=product, market=market, country='Lào', confirm_need='1'), NOW)
        return self.db.execute('SELECT opportunity_id FROM web_leads WHERE id=?', (lead,)).fetchone()[0]

    def quote(self, opportunity, state='sent', event='V1 · Đã gửi khách'):
        with self.db:
            identity = self.db.execute("""INSERT INTO workplace_tasks(title,description,origin,department,due,status)
                     VALUES('A','','sales','sales','2027-02-05','complete')""").lastrowid
            self.db.execute("""INSERT INTO quotations(id,customer_id,opportunity_id,requester,state,version)
                               VALUES(?,1,?,'alpha',?,1)""", (identity, opportunity, state))
            self.db.execute("""INSERT INTO quotation_versions(quotation_id,version,product,specification,quantity,due)
                               VALUES(?,1,'A','','1000','2027-02-05')""", (identity,))
            if event is not None:
                self.db.execute("""INSERT INTO workplace_events(task_id,action,actor,origin,destination,note,progress)
                                   VALUES(?,'sent','alpha','sales','sales',?,100)""", (identity, event))
        return identity

    def order(self, *sources, customer=1):
        with self.db:
            number = self.db.execute('SELECT count(*)+1 FROM customer_pos').fetchone()[0]
            order = self.db.execute("""INSERT INTO customer_pos(customer_id,number,delivery,creator)
                                       VALUES (?,?,'2027-02-28','alpha')""", (customer, f'SO-{number}')).lastrowid
            self.db.executemany("""INSERT INTO customer_po_lines(po_id,source,product,dosage,packaging,unit,quantity)
                                   VALUES (?,?,'A','','','box',1)""", [(order, value) for value in sources])
            basis = so_tracking.pricing_basis(self.db, order)[0]
            self.db.execute("""INSERT INTO so_finance_entries(po_id,kind,amount,reference,day,actor,basis)
                               VALUES(?,'value',9000000,'HĐ','2027-02-01','ceo',?)""", (order, basis))
        return order

    def confirm(self, order, net, month='2027-01'):
        with self.db:
            revenue_sources.confirm_order(self.db, order,
                                          dict(period=month, confirmed='1', reference='Đã đối chiếu', net=str(net)),
                                          '2027-02-05', 'ceo', 9000000, so_tracking.pricing_basis(self.db, order)[0])

    def page(self, who='boss', *, financial=False, **query):
        return report.page(self.db, 'manager', who, NOW, {k: [v] for k, v in query.items()}, financial=financial)

    def test_scope_revalidated_on_read_and_empty_range_is_not_zero_revenue(self):
        for role, actor in (('sales', 'alpha'), ('manager', 'alpha'), ('manager', 'marketing'),
                            ('manager', 'disabled'), ('', 'admin')):
            with self.assertRaises(PermissionError):
                report.page(self.db, role, actor, NOW, {}, financial=True)
        self.assertIn('Chưa ghi nhận yêu cầu', self.page('admin', financial=True))
        self.assertNotIn('0 đ', self.page('admin', financial=True))
        with self.db:
            self.db.execute("UPDATE users SET locked=1 WHERE username='boss'")
        with self.assertRaises(PermissionError):
            self.page()

    def test_site_group_keeps_totals_for_shared_source_campaign_and_event_id(self):
        first, second = leads.SITES
        event_id = submission()['event_id']
        self.opportunity(site=first, event_id=event_id)
        self.request('waiting', site=second, event_id=event_id)
        self.request('new', site=second, when=NOW)
        page = self.page(group='site', range='7', financial=True)
        self.assertIn('range=7&amp;group=site" aria-current="page">Website', page)
        self.assertIn('nguồn cho 3/3 yêu cầu và chiến dịch cho 3/3', page)
        self.assertNotIn('Doanh thu thuần', page)
        self.assertNotIn('@example.invalid', page)
        self.assertNotIn('Đã gọi', page)
        total, groups = page.split('<div class="wl-report-groups">')
        self.assertIn('Đã liên hệ</dt><dd>1/3', total)
        self.assertIn('Liên hệ trước 15 phút</dt><dd>1/2', total)
        for site, contacted, on_time, opportunities in ((first, '1/1', '1/1', 1), (second, '0/2', '0/1', 0)):
            section = groups.split(f'<h2>{site}</h2>')[1].split('</article>')[0]
            self.assertIn(f'Đã liên hệ</dt><dd>{contacted}', section)
            self.assertIn(f'Liên hệ trước 15 phút</dt><dd>{on_time}', section)
            self.assertIn(f'Cơ hội</dt><dd>{opportunities}', section)
        for group, key in (('source', 'search'), ('campaign', 'campaign A')):
            section = self.page(group=group).split(f'<h2>{key}</h2>')[1].split('</article>')[0]
            self.assertIn('Đã liên hệ</dt><dd>1/3', section)
            self.assertIn('Liên hệ trước 15 phút</dt><dd>1/2', section)
            self.assertIn(first, section)
            self.assertIn(second, section)

    def test_scopes_by_local_submission_day_and_groups_without_contact_information(self):
        edge = NOW.replace(hour=0, minute=0) - timedelta(days=6)
        self.request('old', when=edge - timedelta(seconds=1), source='Ngoài kỳ')
        lead = self.request(when=edge, source='<script> & tìm kiếm', campaign='<Khuyến mãi>')
        self.request('recent', source='', campaign='', when=NOW)
        page = self.page(range='7')
        self.assertIn('Từ 30/01/2027', page)
        self.assertNotIn('Ngoài kỳ', page)
        self.assertIn('Ngoài kỳ', self.page(range='all'))
        self.assertIn('&lt;script&gt; &amp; tìm kiếm', page)
        self.assertIn('Chưa xác định', page)
        self.assertNotIn('client@example', page)
        self.assertNotIn('Tư vấn sản phẩm', page)
        self.assertIn(f'href="/crm/web-leads?id={lead}"', page)
        self.assertIn('&lt;Khuyến mãi&gt;', self.page(range='7', group='campaign'))
        self.assertIn('nguồn cho 1/2', page)
        self.assertIn('Chờ từ 15 phút</dt><dd>1', page)
        self.assertIn('Liên hệ trước 15 phút</dt><dd>0/1', page)
        self.assertNotIn('<script>', self.page(range='<script>', group='<script>'))

    def test_one_submission_one_opportunity_and_current_crm_market(self):
        self.opportunity(market='export')
        self.request()
        self.request('new', when=NOW - timedelta(minutes=10))
        page = self.page(group='market')
        self.assertIn('Quốc tế', page)
        self.assertIn('Trong nước', page)
        self.assertIn('1 yêu cầu tạo khách mới · 1 khớp khách đã có · 1 chưa nối CRM', page)
        self.assertIn('Đã liên hệ</dt><dd>1/3', page)
        self.assertIn('Liên hệ trước 15 phút</dt><dd>1/2', page)
        self.assertIn('Cơ hội</dt><dd>1', page)

    def test_quote_needs_matching_sent_event_and_signature_is_not_a_contract(self):
        self.quote(self.opportunity(), state='final_approved')
        self.quote(self.opportunity(product='B'), event=None)
        self.quote(self.opportunity(product='C'), event='V10 · Đã gửi khách')
        valid = self.quote(self.opportunity(product='D'))
        with self.db:
            self.db.execute("""INSERT INTO quotation_signatures(quotation_id,version,signer,name,data)
                               VALUES(?,1,'ceo','file',X'01')""", (valid,))
        page = self.page()
        self.assertIn('Báo giá đã gửi</dt><dd>1', page)
        self.assertIn('2 báo giá thiếu căn cứ gửi', page)
        self.assertIn('Đã ký hợp đồng</dt><dd>0', page)
        with self.db:
            self.db.execute("""INSERT INTO sales_followup_events(quote_id,version,outcome,note,actor)
                               VALUES(?,1,'signed','HĐ','alpha')""", (valid,))
        self.assertIn('Đã ký hợp đồng</dt><dd>1', self.page())
        with self.db:
            self.db.execute("UPDATE opportunities SET stage='lost'")
        self.assertIn('Đã ký hợp đồng</dt><dd>0', self.page())

    def test_orders_follow_all_exact_lines_without_cross_customer_or_mixed_credit(self):
        first = self.opportunity()
        quote = self.quote(first)
        other = self.opportunity(product='B')
        self.opportunity('another')
        with self.db:
            self.db.execute("UPDATE opportunities SET stage='contracted' WHERE customer_id=1")
        valid = f'quote:{quote}:1:1'
        self.order(valid, f'quote:{quote}:1:2')
        self.order(f'op:{other}')
        self.order(valid, 'manual')
        self.order(valid, f'op:{other}')
        self.order(f'quote:{quote}:10:1')
        self.order(valid, customer=2)
        self.order('po:1', 'rnd:4:1', '')
        page = self.page()
        self.assertIn('Đơn bán hàng</dt><dd>2', page)
        self.assertIn('Đã loại 3 đơn', page)
        self.assertIn('Đã ký hợp đồng</dt><dd>2', page)

    def test_financial_totals_are_opt_in_authorized_reconfirmed_net_only(self):
        q = self.quote(self.opportunity())
        source = f'quote:{q}:1:1'
        valid = self.order(source, f'quote:{q}:1:2')
        self.confirm(valid, 8000000)
        self.confirm(valid, 1000000)
        self.confirm(valid, 234567, '2027-02')
        stale = self.order(source)
        self.confirm(stale, 3456789)
        with self.db:
            self.db.execute('UPDATE customer_po_lines SET quantity=2 WHERE po_id=?', (stale,))
        self.order(source)
        self.confirm(self.order(source, 'manual'), 7654321)
        self.db.execute('PRAGMA query_only = ON')
        before = self.db.total_changes
        for actor in ('ceo', 'admin'):
            page = self.page(actor, financial=True)
            self.assertIn('Doanh thu thuần · 1/3 đơn', page)
            self.assertIn('1.234.567 đ', page)
            self.assertNotIn('9.000.000', page)
        self.assertEqual(before, self.db.total_changes)
        sql = []
        self.db.set_trace_callback(sql.append)
        for actor, flag in (('boss', True), ('admin', False), ('ceo', False)):
            page = self.page(actor, financial=flag)
            self.assertNotIn('Doanh thu', page)
            self.assertNotIn('1.234.567', page)
        self.assertFalse(any('so_monthly_revenue' in q or 'so_finance_entries' in q for q in sql))

    def test_confirmed_zero_differs_from_missing_and_future_month(self):
        q = self.quote(self.opportunity())
        order = self.order(f'quote:{q}:1:1')
        self.assertIn('Chưa có số xác nhận', self.page('ceo', financial=True))
        self.confirm(order, 0)
        self.assertIn('<dd>0 đ</dd>', self.page('ceo', financial=True))
        with self.db:
            self.db.execute("UPDATE so_monthly_revenue SET period='2027-03',net=1000")
        self.assertIn('Chưa có số xác nhận', self.page('ceo', financial=True))
