import argparse
import secrets
import sqlite3
from contextlib import closing
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from crm import MARKETS, ORDER_TYPES, STAGES, add_customer, add_opportunity, initialize, update_opportunity
from dashboard import MODULES, module_page, overview, workspace


STYLE = Path(__file__).with_name('style.css')
LOGO = Path(__file__).with_name('life-gift-logo.jpg')
POST_ACTIONS = {
    '/customers': add_customer,
    '/opportunities': add_opportunity,
    '/opportunities/stage': update_opportunity,
}


def options(values, selected=None):
    return ''.join(
        f'<option value="{escape(str(value))}"{" selected" if value == selected else ""}>{escape(label)}</option>'
        for value, label in values.items()
    )


def stage_fields(stage='new', follow_up=None, lost_reason=None):
    return f"""
        <label>Trạng thái<select name="stage">{options(STAGES, stage)}</select></label>
        <label>Ngày xem lại<input type="date" name="follow_up" value="{escape(follow_up or '')}"></label>
        <label>Lý do không thành công<input name="lost_reason" maxlength="200" value="{escape(lost_reason or '')}"></label>
    """


def render(db, token, error=''):
    customers = db.execute('SELECT id, name, phone, email, tax_code FROM customers ORDER BY id DESC').fetchall()
    opportunities = db.execute("""
        SELECT o.id, c.id, c.name, o.product, o.market, o.order_type, o.stage, o.follow_up, o.lost_reason
        FROM opportunities o JOIN customers c ON c.id = o.customer_id ORDER BY o.id DESC
    """).fetchall()
    hidden = f'<input type="hidden" name="csrf" value="{token}">'
    customer_options = options({row[0]: f'KH-{row[0]:06d} · {row[1]}' for row in customers})
    customer_cards = ''.join(
        f'<li><small>KH-{identity:06d}</small><strong>{escape(name)}</strong>'
        f'<span>{escape(" · ".join(value for value in (phone, email, tax_code) if value))}</span></li>'
        for identity, name, phone, email, tax_code in customers
    )
    opportunity_cards = ''.join(
        f"""<li><small>KH-{customer_id:06d} · {escape(customer)}</small>
        <strong>{escape(product)}</strong><span>{MARKETS[market]} · {ORDER_TYPES[order_type]}</span>
        <span class="badge">{STAGES[stage]}</span>
        <details><summary>Cập nhật tiến độ</summary>
        <form method="post" action="/opportunities/stage">
        {hidden}<input type="hidden" name="id" value="{identity}">
        {stage_fields(stage, follow_up, reason)}
        <button>Lưu tiến độ</button></form></details></li>"""
        for identity, customer_id, customer, product, market, order_type, stage, follow_up, reason in opportunities
    )
    message = f'<p class="alert" role="alert">{escape(error)}</p>' if error else ''
    disabled = '' if customers else ' disabled'
    return workspace('crm', 'Khách hàng & CRM', f"""
<a class="back-link" href="/">← Tổng quan</a>
<h1>Khách hàng và cơ hội</h1>
{message}
<div class="grid">
<section id="customers"><h2>Khách hàng <small>{len(customers)}</small></h2>
<form method="post" action="/customers">{hidden}
<label>Tên khách hàng<input name="name" required maxlength="200"></label>
<div class="pair"><label>Điện thoại<input type="tel" name="phone" maxlength="200"></label>
<label>Email<input type="email" name="email" maxlength="200"></label></div>
<label>Mã số thuế<input name="tax_code" maxlength="200"></label>
<button>Tạo khách hàng</button></form>
<ul>{customer_cards or '<li>Chưa có khách hàng.</li>'}</ul></section>
<section id="pipeline"><h2>Cơ hội sản phẩm <small>{len(opportunities)}</small></h2>
<form method="post" action="/opportunities">{hidden}<fieldset{disabled}>
<label>Khách hàng<select name="customer" required>
<option value="">Chọn khách hàng</option>{customer_options}</select></label>
<label>Tên sản phẩm<input name="product" required maxlength="200"></label>
<div class="pair"><label>Thị trường<select name="market">{options(MARKETS)}</select></label>
<label>Loại đơn<select name="order_type">{options(ORDER_TYPES)}</select></label></div>
{stage_fields()}<button>Tạo cơ hội</button></fieldset></form>
<ul>{opportunity_cards or '<li>Chưa có cơ hội sản phẩm.</li>'}</ul></section>
</div>""")


class CRMHandler(BaseHTTPRequestHandler):
    def send_content(self, status, content, content_type):
        body = content.encode('utf-8') if isinstance(content, str) else content
        self.send_response(status)
        self.send_header('Content-Type', content_type + ('; charset=utf-8' if isinstance(content, str) else ''))
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Security-Policy', "default-src 'none'; style-src 'self'; img-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)

    def valid_host(self):
        return self.headers.get('Host') == f'127.0.0.1:{self.server.server_port}'

    def do_GET(self):
        url = urlsplit(self.path)
        key = url.path.removeprefix('/module/')
        if not self.valid_host():
            self.send_error(403)
        elif url.path in ('/', '/crm'):
            with closing(sqlite3.connect(self.server.database)) as db:
                page = overview(db) if url.path == '/' else render(db, self.server.csrf)
                self.send_content(200, page, 'text/html')
        elif url.path.startswith('/module/') and key in MODULES and key != 'crm':
            status = parse_qs(url.query).get('status', [''])[0]
            self.send_content(200, module_page(key, status), 'text/html')
        elif url.path == '/style.css':
            self.send_content(200, STYLE.read_text(encoding='utf-8'), 'text/css')
        elif url.path == '/life-gift-logo.jpg':
            self.send_content(200, LOGO.read_bytes(), 'image/jpeg')
        else:
            self.send_error(404)

    def do_POST(self):
        if not self.valid_host():
            self.send_error(403)
            return
        action = POST_ACTIONS.get(self.path)
        if action is None:
            self.send_error(404)
            return
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length <= 16384:
                raise ValueError
            raw = self.rfile.read(length).decode('utf-8')
            fields = {key: values[0] for key, values in parse_qs(raw, max_num_fields=20).items()}
        except ValueError:
            self.send_error(400)
            return
        if not secrets.compare_digest(fields.pop('csrf', '').encode('utf-8'), self.server.csrf.encode('ascii')):
            self.send_error(403)
            return
        with closing(sqlite3.connect(self.server.database)) as db:
            db.execute('PRAGMA foreign_keys = ON')
            try:
                action(db, fields)
            except ValueError as error:
                self.send_content(422, render(db, self.server.csrf, str(error)), 'text/html')
                return
        self.send_response(303)
        self.send_header('Location', '/crm' + ('#customers' if self.path == '/customers' else '#pipeline'))
        self.end_headers()


def create_server(database, port):
    with closing(sqlite3.connect(database)) as db:
        initialize(db)
    server = ThreadingHTTPServer(('127.0.0.1', port), CRMHandler)
    server.database = database
    server.csrf = secrets.token_urlsafe(32)
    return server


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Life Gift ERP CRM local prototype')
    parser.add_argument('--port', type=int, default=8000)
    parser.add_argument('--db', type=Path, default=Path('life-gift.sqlite3'))
    args = parser.parse_args()
    with create_server(args.db, args.port) as server:
        print(f'Life Gift ERP http://127.0.0.1:{server.server_port}', flush=True)
        server.serve_forever()
