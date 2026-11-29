import argparse
import re
import secrets
import sqlite3
from contextlib import closing
from getpass import getpass
from html import escape
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from crm import MARKETS, ORDER_TYPES, STAGES, add_customer, add_opportunity, initialize, update_opportunity
from dashboard import MODULES, module_page, overview, workspace
from auth import (
    SESSION_SECONDS, PendingApproval, add_user, approve_member, fingerprint,
    initialize_auth, login, logout, pending_members, session_user,
)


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
    customers = db.execute('SELECT id, name, phone, email, tax_code, address FROM customers ORDER BY id DESC').fetchall()
    opportunities = db.execute("""
        SELECT o.id, c.id, c.name, o.product, o.market, o.order_type, o.stage, o.follow_up, o.lost_reason
        FROM opportunities o JOIN customers c ON c.id = o.customer_id ORDER BY o.id DESC
    """).fetchall()
    hidden = f'<input type="hidden" name="csrf" value="{token}">'
    customer_options = options({row[0]: f'KH-{row[0]:06d} · {row[1]}' for row in customers})
    customer_cards = ''.join(
        f'<li><small>KH-{identity:06d}</small><strong>{escape(name)}</strong>'
        f'<span>{escape(" · ".join(value for value in (phone, email, tax_code) if value))}</span>'
        + (f'<span>Địa chỉ: {escape(address)}</span>' if address else '')
        + '</li>'
        for identity, name, phone, email, tax_code, address in customers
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
<label>Địa chỉ<input name="address" maxlength="200" autocomplete="street-address"></label>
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
    def send_content(self, status, content, content_type, cookie=None):
        body = content.encode('utf-8') if isinstance(content, str) else content
        self.send_response(status)
        self.send_header('Content-Type', content_type + ('; charset=utf-8' if isinstance(content, str) else ''))
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        if cookie:
            self.send_header('Set-Cookie', cookie)
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Security-Policy', "default-src 'none'; style-src 'self'; img-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)

    def valid_host(self):
        return self.headers.get('Host') == f'127.0.0.1:{self.server.server_port}'

    def cookie_value(self, key):
        try:
            cookie = SimpleCookie(self.headers.get('Cookie', '')).get(key)
        except CookieError:
            return ''
        return cookie.value if cookie else ''

    def cookie(self, key, value, age):
        secure = '; Secure' if self.headers.get('X-Forwarded-Proto') == 'https' else ''
        return f'{key}={value}; Path=/; HttpOnly; SameSite=Strict; Max-Age={age}{secure}'

    def redirect(self, path, cookie=None):
        self.send_response(303)
        self.send_header('Location', path)
        self.send_header('Cache-Control', 'no-store')
        if cookie:
            self.send_header('Set-Cookie', cookie)
        self.end_headers()

    def show_login(self, message='', status=200, *, registering=False):
        nonce = self.cookie_value('erp_login')
        if not re.fullmatch(r'[A-Za-z0-9_-]{43}', nonce):
            nonce = secrets.token_urlsafe(32)
        notice = f'<p role="status">{escape(message)}</p>' if message else ''
        title = 'Đăng ký thành viên' if registering else 'Đăng nhập ERP'
        intent = 'register' if registering else 'login'
        password_mode = 'new-password' if registering else 'current-password'
        minimum = ' minlength="12"' if registering else ''
        alternate = '<a href="/login">Quay lại đăng nhập</a>' if registering else '<a href="/register">Đăng ký thành viên</a>'
        self.send_content(status, f"""<!doctype html><html lang="vi"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} · Life Gift ERP</title><link rel="stylesheet" href="/style.css">
<main class="login-shell"><section><span class="brand-logo"><img src="/life-gift-logo.jpg" alt="Life Gift"></span>
<h1>{title}</h1>{notice}<form method="post" action="/login">
<input type="hidden" name="csrf" value="{nonce}">
<input type="hidden" name="intent" value="{intent}">
<label>Tên đăng nhập<input name="username" autocomplete="username" required maxlength="40"></label>
<label>Mật khẩu<input type="password" name="password" autocomplete="{password_mode}" required maxlength="200"{minimum}></label>
<button>{'Gửi đăng ký' if registering else 'Đăng nhập'}</button></form><p>{alternate}</p>
</section></main></html>""", 'text/html', self.cookie('erp_login', nonce, 600))

    def show_account(self, db, user, csrf, message='', status=200):
        username, role = user
        member_form = ''
        if role == 'admin':
            pending = ''.join(
                f"""<li><form method="post" action="/account/approve">
<input type="hidden" name="csrf" value="{csrf}">
<input type="hidden" name="username" value="{escape(name)}">
<strong>{escape(name)}</strong><button>Duyệt tài khoản</button></form></li>"""
                for (name,) in pending_members(db)
            )
            member_form = f"""<h2>Đăng ký chờ duyệt</h2>
<ul>{pending or '<li>Không có đăng ký chờ duyệt.</li>'}</ul>
<h2>Tạo tài khoản thành viên</h2>
<form method="post" action="/account/members" autocomplete="off">
<input type="hidden" name="csrf" value="{csrf}">
<label>Tên đăng nhập<input name="username" required maxlength="40"></label>
<label>Mật khẩu ban đầu<input type="password" name="password" required minlength="12" maxlength="200" autocomplete="new-password"></label>
<button>Tạo thành viên</button></form>"""
        role_label = 'Quản trị viên' if role == 'admin' else 'Thành viên'
        notice = f'<p role="status">{escape(message)}</p>' if message else ''
        self.send_content(status, workspace('account', 'Tài khoản', f"""
<h1>Tài khoản</h1><section><p><strong>{escape(username)}</strong> · {role_label}</p>{notice}
{member_form}<form class="account-logout" method="post" action="/logout">
<input type="hidden" name="csrf" value="{csrf}"><button>Đăng xuất</button></form></section>"""), 'text/html')

    def do_GET(self):
        url = urlsplit(self.path)
        key = url.path.removeprefix('/module/')
        if not self.valid_host():
            self.send_error(403)
        elif url.path in ('/login', '/register'):
            self.show_login(registering=url.path == '/register')
        elif url.path == '/style.css':
            self.send_content(200, STYLE.read_text(encoding='utf-8'), 'text/css')
        elif url.path == '/life-gift-logo.jpg':
            self.send_content(200, LOGO.read_bytes(), 'image/jpeg')
        else:
            token = self.cookie_value('erp_session')
            with closing(sqlite3.connect(self.server.database)) as db:
                user = session_user(db, token)
                if not user:
                    self.redirect('/login')
                elif url.path == '/account':
                    self.show_account(db, user, fingerprint(token))
                elif url.path in ('/', '/crm'):
                    page = overview(db) if url.path == '/' else render(db, fingerprint(token))
                    self.send_content(200, page, 'text/html')
                elif url.path.startswith('/module/') and key in MODULES and key != 'crm':
                    status = parse_qs(url.query).get('status', [''])[0]
                    self.send_content(200, module_page(key, status), 'text/html')
                else:
                    self.send_error(404)

    def do_POST(self):
        if not self.valid_host():
            self.send_error(403)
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
        with closing(sqlite3.connect(self.server.database)) as db:
            db.execute('PRAGMA foreign_keys = ON')
            submitted = fields.pop('csrf', '').encode()
            if self.path == '/login':
                nonce = self.cookie_value('erp_login')
                registering = fields.get('intent') == 'register'
                if not re.fullmatch(r'[A-Za-z0-9_-]{43}', nonce) or not secrets.compare_digest(submitted, nonce.encode()):
                    self.show_login('Biểu mẫu đã hết hạn hoặc trình duyệt chưa lưu cookie. Vui lòng nhập lại và gửi lại.', 422, registering=registering)
                    return
                username, password = fields.get('username', ''), fields.get('password', '')
                if registering:
                    try:
                        add_user(db, username, password, active=False)
                    except ValueError as error:
                        self.show_login(str(error), 422, registering=True)
                    else:
                        self.show_login('Đã gửi đăng ký. Tài khoản đang chờ quản trị viên duyệt.', 201)
                    return
                try:
                    token = login(db, username, password)
                except PendingApproval:
                    self.show_login('Tài khoản đang chờ quản trị viên duyệt.')
                    return
                if token:
                    self.redirect('/', self.cookie('erp_session', token, SESSION_SECONDS))
                else:
                    self.show_login('Tên đăng nhập hoặc mật khẩu chưa đúng.', 401)
                return
            token = self.cookie_value('erp_session')
            user = session_user(db, token)
            csrf = fingerprint(token)
            if not user or not secrets.compare_digest(submitted, csrf.encode()):
                self.send_error(403)
                return
            if self.path == '/logout':
                logout(db, token)
                self.redirect('/login', self.cookie('erp_session', '', 0))
                return
            if self.path in ('/account/members', '/account/approve'):
                if user[1] != 'admin':
                    self.send_error(403)
                    return
                try:
                    if self.path == '/account/approve':
                        approve_member(db, fields.get('username', ''))
                        self.show_account(db, user, csrf, 'Đã kích hoạt tài khoản thành viên.')
                    else:
                        add_user(db, fields.get('username', ''), fields.get('password', ''))
                        self.show_account(db, user, csrf, 'Đã tạo tài khoản thành viên.', 201)
                except ValueError as error:
                    self.show_account(db, user, csrf, str(error), 422)
                return
            action = POST_ACTIONS.get(self.path)
            if action is None:
                self.send_error(404)
                return
            try:
                action(db, fields)
            except ValueError as error:
                self.send_content(422, render(db, csrf, str(error)), 'text/html')
                return
        self.redirect('/crm' + ('#customers' if self.path == '/customers' else '#pipeline'))


def create_server(database, port):
    with closing(sqlite3.connect(database)) as db:
        initialize(db)
        initialize_auth(db)
    server = ThreadingHTTPServer(('127.0.0.1', port), CRMHandler)
    server.database = database
    return server


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Life Gift ERP CRM local prototype')
    parser.add_argument('--port', type=int, default=8000)
    parser.add_argument('--db', type=Path, default=Path('life-gift.sqlite3'))
    parser.add_argument('--create-admin', metavar='USERNAME')
    args = parser.parse_args()
    if args.create_admin:
        password = getpass('Mật khẩu quản trị viên: ')
        if password != getpass('Nhập lại mật khẩu: '):
            parser.error('Hai mật khẩu không khớp.')
        with closing(sqlite3.connect(args.db)) as db:
            initialize_auth(db)
            try:
                add_user(db, args.create_admin, password, 'admin')
            except ValueError as error:
                parser.error(str(error))
        print('Đã tạo tài khoản quản trị viên.')
        raise SystemExit(0)
    with create_server(args.db, args.port) as server:
        print(f'Life Gift ERP http://127.0.0.1:{server.server_port}', flush=True)
        server.serve_forever()
