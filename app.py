import attachment_store
import argparse
import public_assets
import storage_views
import json
import re
import secrets
import sqlite3
from collections import defaultdict
from contextlib import closing, nullcontext
import library_uploads
from datetime import date, datetime
from email import policy
from email.parser import BytesParser
from getpass import getpass
from html import escape
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from json import dumps
from pathlib import Path
from urllib.parse import parse_qs, quote, urlencode, urlsplit

import account_removal
from account_access_views import ACCESS_URL, account_access_page
from account_home_views import account_home
from account_member_views import DIRECTORY_URL, member_page
import executive_reports
import ceo_brief
import factory_controls
import factory_views
import executive_report_views
import home_views
import priority_alerts
import priority_views
import document_submissions
import document_submission_views
import quality
import deliveries
import delivery_views
import delivery_requests
import quality_incidents
import quality_incident_views
import quality_views
import quotation_costing
import customer_materials
import customer_material_views
import quote_intake
import quotation_cost_views
import quote_demo
import quotation_briefs
import quotation_products
import work_desk
import work_desk_views
import workplace_updates
import order_updates
import desk_revenue
import sales_rewards
import research_rewards
import research_reward_views
import sales_reward_views
import revenue_sources
import sales_care
import sales_care_views
import sales_followup
import sales_followup_views
import daily_brief
import operations_review
import product_catalogue
import web_leads
import web_lead_intake
import web_lead_views
import web_lead_report
import so_tracking

from crm import (
    MARKETS, ORDER_TYPES, STAGES, add_customer, add_opportunity, customer_list, handover_customer,
    initialize, update_customer, update_opportunity, update_opportunity_market,
)
from customer_handover_views import HANDOVER_URL, handover_detail, handover_list, handover_notice_panel
from legal_documents import Access as LibraryAccess, LEGAL_PATH, LEGAL_URL, LARGE_FILE_LIMIT, initialize_legal_documents, legal_access, legal_file, bundle as legal_bundle, save_legal_document
from legal_documents import YOUTUBE_PLAYER, expiry_notices as legal_expiry_notices, read_expiry
from legal_library_views import legal_page, expiry_panel
import chat_storage
import chat_storage_views
from community_chat import (
    CHAT_BACKGROUND_ACTIONS, CHAT_PATH, CHAT_URL, change_chat, chat_file, chat_notice_summary, chat_unread,
    initialize_chat, read_all_chat, sync_stamp,
)
from community_chat_views import chat_notice_panel, chat_page
from member_permission_views import PERMISSION_PREVIEW_URL, permissions_preview
from dashboard import MODULES, employee_directory, module_page, overview, record_page, workspace
from home_chrome import SLOGAN
from import_drive import import_data
from file_views import document_preview, inline_type
from quote_file_views import attachment_viewer, preview_page as quote_file_preview
from records import (
    MAX_ATTACHMENTS, MAX_FILE, add_update, create_record, initialize_records,
    open_research_notice, research_notice_summary, research_notices,
)
from auth import (
    DEPARTMENTS, DEPARTMENT_PERMISSION, SESSION_SECONDS, PendingApproval, add_user, change_password, fingerprint,
    has_department_membership, initialize_auth, is_ceo, login, logout, session_user, update_member,
    set_account_lock, user_departments, validate_profile,
)
from product_views import product_page
from avatars import initialize_avatars, save_avatar
from community import (
    COMMUNITY_NAME, POST_LIMIT, comment_notice_inbox, comment_notice_summary, feed_markup, initialize_community,
    post_image, profile_image, read_comment_notices, save_cover, update_feed, visible_post_author,
)
from assistant_chat import ASSISTANT_URL, AssistantUnavailable, ask_assistant, assistant_page, google_engine, local_answer
from assistant_search import send_search_frame
from leave_requests import decide_leave, initialize_leave, leave_page, submit_leave
from leave_requests import leave_notice_inbox, leave_notice_summary, leave_schedule, leave_schedule_scope, leave_today_count, read_leave_notices
from salary_advances import (
    ADVANCE_URL, advance_notice_inbox, advance_notice_summary, advance_page, advance_scope,
    initialize_advances, read_advance_notices, save_advance,
)
from design_requests import (
    DESIGN_URL, create_design, design_notice_summary, design_scope, initialize_design,
    read_design_notices, update_design, visible_designs,
)
from design_views import design_detail, design_form, design_index, design_notice_inbox
from dashboard import GROUPS
from dashboard import department_directory
from operations import operations_csv
from products import add_lot, add_sku, cancel_order, confirm_lot, fill_lot_manufactured, initialize_products, integer, reserve_order, ship_order, today
from workplace import (
    WORKPLACE_FILE_COUNT,
    comment_on_task, create_task, edit_task, incoming_notice_summary, initialize_workplace, mark_all_task_notices_read,
    mark_notice_read, move_task, task_list,
)
from workplace_views import board, my_work, sent_work, task_detail, task_inbox, workplace_tabs
from quotations import (
    QUOTE_FINANCE_PERMISSION, approval_pdf_visible, costing_available, create_quote, delete_quote, finance_draft_file, finance_feedback_file, finance_version_visible,
    get_quote, initialize_quotes, is_finance_reviewer, numeric_id, pricing_terms, quote_details_visible, quote_role, quote_visible, repeat_fields, result_visible, set_finance_enabled,
    signed_files, update_quote,
)
from quotation_views import quote_detail, quote_form, quote_index, saved_attachment_editor
import quotation_drafts
import sop_training
from dashboard_actions import action_panel, home_pipeline, personal_actions, production_pipeline, production_risks
from daily_queue_views import QUEUE_URL, queue_filters, queue_link, queue_summary
import production_collaboration
from production_plans import (
    PLAN_EDITORS, company_plans_available, create_plan, initialize_plans, plan_actions,
    plan_delegated_teams, plan_read_role, plan_role, production_plan_notices, read_production_plan_notices,
    report_readiness, save_milestone, tracked_plan, update_plan,
)
from production_plan_views import PLAN_URL, collaboration_notice_panel, plan_detail, plan_form, plan_index, plan_notice_panel
from qc import QC_FILE_COUNT, QC_FILE_LIMIT, initialize_qc, qc_record, save_qc
from qc_views import QC_URL, qc_detail, qc_index
from purchase_budgets import (
    PLANNING_RECORD_MODULES, budget_has_receivable_items, can_edit_purchase, change_planning_record, delete_budget,
    enroll_material_lot, receive_budget_item,
    receive_material_lot,
    create_budget, initialize_purchase_budgets, purchase_access, save_directory_supplier, save_material, update_budget,
)
from purchase_budget_views import (
    BUDGET_URL, MATERIAL_URL, SUPPLIER_URL, budget_detail, budget_form, budget_index, directory_detail,
    directory_form, material_detail, material_index, material_new, planning_record_controls, supplier_directory,
)
from meetings import MEETING_URL, create_meeting, get_meeting, initialize_meetings, update_meeting
from personal_plans import (
    PATH as PERSONAL_PLAN_URL, initialize_personal_plans, personal_plan_page, plan_counts, plan_invite_inbox,
    save_personal_plan, unread_invitations,
)
from procurement_requests import (
    URL as PROCUREMENT_URL, POST_URL as PROCUREMENT_POST_URL, identifier as procurement_id,
    initialize_procurement, notice_rows as procurement_notices, request_row as procurement_row,
    notice_summary as procurement_notice_summary, read_notices as read_procurement_notices,
    save_request as save_procurement, visible as procurement_visible,
)
from procurement_views import request_detail as procurement_detail, request_form as procurement_form, request_index as procurement_index
from supplier_payments import (
    URL as PAYMENT_URL, payment_scope, payment_rows, save_payment, can_view as payment_visible,
    initialize_supplier_payments, payment_notices, read_payment_notices,
)
from supplier_payment_views import payment_index, payment_detail, payment_form, notice_panel as payment_notice_panel
from research_intakes import (
    FORM_FIELDS as INTAKE_FORM_FIELDS, PATH as INTAKE_PATH, URL as INTAKE_URL,
    can_create as can_create_intake, can_open as can_open_intake,
    crm_choices as intake_crm_choices, crm_source as intake_crm_source, initialize_research_intakes,
    intake_notice_summary, intake_notices, intake_rows, intake_scope, read_id as intake_id,
    read_intake_notice, save_intake,
)
from research_intake_views import intake_detail, intake_form, intake_index, intake_notice_panel, product_list as intake_product_list
import manufacturing_orders as manufacturing
import manufacturing_views as manufacturing_ui
from meeting_views import meeting_detail, meeting_form, meeting_inbox, meeting_index
import drive_links
import training
import training_views as training_ui
from order_views import detail_view, list_view
from orders import ORDER_STEPS, advance_order, create_order, initialize_orders, order_by_id, set_schedule


POST_ACTIONS = {
    '/customers': add_customer,
    '/opportunities': add_opportunity,
    '/opportunities/stage': update_opportunity,
    '/opportunities/market': update_opportunity_market,
}
WORKPLACE_PATH = re.compile(r'/workplace(?:/([0-9]{1,18}))?')
DESIGN_PATH = re.compile(r'/records/design/requests/(new|[1-9][0-9]{0,17})(?:/files/([0-9]{1,9}))?')
WORKPLACE_FILE_PATH = re.compile(r'/workplace/([0-9]{1,18})/(?:file|updates/files/([0-9]{1,18}))')
WORKPLACE_UPLOAD_PATH = re.compile(r'/records/workplace-upload/(new|[0-9]{1,18})')
PROCUREMENT_PATH = re.compile(r'/procurement-requests(?:/(new|[0-9]{1,18})(?:/files/([0-9]{1,18}))?)?')
PROCUREMENT_POST = re.compile(r'/records/procurement-requests/(new|[0-9]{1,18})')
PAYMENT_PATH = re.compile(r'/supplier-payments(?:/(new|[0-9]{1,18})(?:/files/([0-9]{1,18}))?)?')
PAYMENT_POST = re.compile(r'/records/supplier-payments/(new|[0-9]{1,18})')
QUOTATION_PATH = re.compile(r'/quotations/(new|[0-9]{1,18})(?:/files/([0-9]{1,9}))?')
QUOTE_RESULT_PATH = re.compile(r'/quotations/([0-9]{1,18})/result-files/([0-9]{1,9})')
QUOTE_SIGNED_PATH = re.compile(r'/quotations/([0-9]{1,18})/signed-files/([0-9]{1,9})')
QUOTE_EXTRA_FILE = re.compile(r'/quotations/([0-9]{1,18})/files/([0-9]{1,9})/([2-5])')
QUOTE_FINANCE_FILE = re.compile(r'/quotations/([0-9]{1,18})/(finance-files|finance-draft)/([0-9]{1,9})')
PLAN_PATH = re.compile(r'/production-plans(?:/(new|[0-9]{1,18}))?')
BUDGET_PATH = re.compile(r'/purchase-budgets(?:/(new|[0-9]{1,18}))?')
SUPPLIER_PATH = re.compile(r'/suppliers(?:/(new|[0-9]{1,18}))?')
MATERIAL_PATH = re.compile(r'/purchase-materials(?:/(new|[0-9]{1,18}))?')
MEETING_PATH = re.compile(r'/meetings(?:/(new|[0-9]{1,18}))?')
ORDER_PATH = re.compile(r'/orders(?:/([0-9]{1,18}))?')
RECORD_EXTRA_FILE = re.compile(r'/records/(rnd|sales|ra)/([0-9]{1,18})/attachments/([0-9]{1,18})')
RECORD_PATH = re.compile(r'/records/([a-z]+)(?:/([0-9]{1,18})(?:/files/([0-9]{1,18}))?)?')
QC_FILE_PATH = re.compile(r'/qc-files/([0-9]{1,18})')
PRODUCT_ACTIONS = {
    '/products/sku': 'sales',
    '/products/lot': 'warehouse',
    '/products/lot-date': 'warehouse',
    '/products/quality': 'qc',
    '/products/reserve': 'sales',
    '/products/ship': 'delivery',
    '/products/cancel': 'sales',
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


def market_fields(market='domestic', country=None):
    return f"""<div class="pair">
<label>Thị trường<select name="market">{options(MARKETS, market)}</select></label>
<label>Quốc gia / vùng lãnh thổ<input name="country" value="{escape(country or '')}" maxlength="200" placeholder="Bắt buộc khi chọn Quốc tế"></label></div>"""


def profile_inputs(full_name='', department='', position=''):
    choices = {'': 'Chọn phòng ban', **DEPARTMENTS}
    return f"""<div class="profile-fields">
<label>Họ và tên<input name="full_name" value="{escape(full_name)}" required maxlength="120" autocomplete="name"></label>
<label>Phòng ban<select name="department" required>{options(choices, department)}</select></label>
<label>Chức danh<input name="position" value="{escape(position)}" required maxlength="120"></label></div>"""


def get_profile(fields):
    return validate_profile(*(fields.get(key, '') for key in ('full_name', 'department', 'position')))


def member_modules(modules, department):
    if modules is None:
        return set(MODULES)
    keys = set(modules.split(','))
    if 'quality' in keys:
        keys.update((department,) if department in ('qa', 'qc') else ('qa', 'qc'))
    return keys & MODULES.keys()


def allowed_modules(user):
    allowed = set(MODULES) if user[1] == 'admin' else member_modules(user[2], user[4])
    if has_department_membership(user[2]) or is_finance_reviewer(user):
        allowed.add('tasks')
    if quality.can_view(quality.scope_for(user, allowed)):
        allowed.add('quality-lots')
    if 'qa' in allowed or 'quality-lots' in allowed:
        allowed.add('quality-incidents')
    if plan_read_role(user, allowed):
        allowed.add('plan-tracker')
    order_scope = manufacturing.scope_for(user, allowed)
    delivery_scope = deliveries.scope_for(user, allowed)
    if deliveries.permitted(delivery_scope) or can_request_delivery(user, allowed, delivery_scope):
        allowed.add('delivery-approval')
    if manufacturing.can_open(order_scope):
        allowed.add('manufacturing-orders')
    if manufacturing.can_track_po(order_scope, None):
        allowed.add('customer-pos')
    if executive_reports.sections_for(user, allowed):
        allowed.add('executive-reports')
    if quote_role(user, allowed):
        allowed.add('quote-register')
    if legal_access(user, allowed):
        allowed.add('legal-library')
    if sales_rewards.access(user, allowed):
        allowed.add('sales-rewards')
    if sales_care.access(user, allowed):
        allowed.add('sales-followup')
    if web_leads.access(user, allowed):
        allowed.add('web-leads')
    if research_rewards.eligible(user, allowed):
        allowed.add('research-rewards')
    return allowed


def workplace_available(user, allowed):
    return 'tasks' in allowed and (user[1] == 'admin' or bool(user_departments(user)))


def can_request_delivery(user, allowed, scope):
    return workplace_available(user, allowed) and (
        'delivery' in allowed or scope['sales'] or scope['warehouse'] or scope['admin']
        or ('planning' in user_departments(user) and 'purchasing' in allowed))


ASSIGNMENT_PERMISSIONS = ('executive_assignment', 'department_assignment')
EXTRA_PERMISSIONS = (
    *(DEPARTMENT_PERMISSION + key for key in DEPARTMENTS),
    *manufacturing.PERMISSIONS,
    *quality.PERMISSIONS,
    *quality_incidents.PERMISSIONS,
    training.ASSIGNED_PERMISSION,
    document_submissions.SIGN_PERMISSION,
    *ASSIGNMENT_PERMISSIONS, 'rnd_plan', 'production_plan', 'production_plan_view', 'quote_final_approval', 'qc_assignment', QUOTE_FINANCE_PERMISSION,
)


def member_permissions(fields):
    return ','.join(key for key in (*MODULES, *EXTRA_PERMISSIONS) if fields.get('allow_' + key) == '1')


def research_permissions(user, allowed):
    if 'rnd' not in allowed:
        return ()
    if user[1] == 'admin' or user[4] == 'management':
        return ('plan', 'request')
    if 'rnd_plan' in (user[2] or '').split(','):
        return ('plan',)
    return ()


def assignment_scope(user, *, creating=False):
    permissions = (user[2] or '').split(',')
    if creating and 'sales' in user_departments(user) and 'sales' in allowed_modules(user):
        return '*'
    if user[1] == 'admin' or 'executive_assignment' in permissions:
        return '*'
    if 'department_assignment' in permissions:
        return user[4]
    return ''


def render(db, token, error='', allowed=None, *, quotations=False, customer_query='', can_handover=False,
           research_scope=None, production_scope=None, actor='', own_customers=False, legal_library=False):
    customers = customer_list(db)
    visible_customers = customer_list(db, customer_query) if customer_query else customers
    if own_customers:
        visible_customers = [row for row in visible_customers if row[7] == actor]
    visible_ids = {row[0] for row in visible_customers}
    sources = defaultdict(list)
    for identity, contact, company, product, channel, state, note, request, url in db.execute("""
        SELECT customer_id, contact, company, product, channel, status, note, request, source_url
        FROM crm_source_rows ORDER BY source_key
    """):
        details = ''.join(
            f'<div><dt>{label}</dt><dd class="record-text">{escape(value)}</dd></div>'
            for label, value in (
                ('Người liên hệ', contact), ('Doanh nghiệp', company), ('Sản phẩm quan tâm', product),
                ('Nguồn khách', channel), ('Trạng thái nguồn', state), ('Mong muốn', request), ('Ghi chú', note),
            )
            if value
        )
        sources[identity].append(
            f'<details><summary>Dữ liệu nhập từ CRM Google Sheets</summary><dl class="profile-fields">{details}</dl>'
            f'<a href="{escape(url)}">Mở dòng nguồn</a></details>'
        )
    opportunities = db.execute("""
        SELECT o.id, c.id, c.name, o.product, o.market, o.order_type, o.stage, o.follow_up, o.lost_reason, o.country
        FROM opportunities o JOIN customers c ON c.id = o.customer_id ORDER BY o.id DESC
    """).fetchall()
    if own_customers or customer_query:
        opportunities = [row for row in opportunities if row[1] in visible_ids]
    hidden = f'<input type="hidden" name="csrf" value="{token}">'
    linked_quotes = dict(db.execute('SELECT opportunity_id,id FROM quotations WHERE opportunity_id IS NOT NULL')) if quotations else {}
    research_customers = set()
    research_links = {}
    research_existing = set()
    if research_scope and can_create_intake(research_scope):
        research_customers = {identity for identity, _ in intake_crm_choices(db, research_scope)}
        for request in intake_rows(db, research_scope):
            research_existing.add(request['customer_id'])
            if request['opportunity_id']:
                research_links[request['opportunity_id']] = request['id']
    customer_options = options({row[0]: f'KH-{row[0]:06d} · {row[1]}' for row in customers})
    po_customers = {row[0] for row in customers if production_scope and manufacturing.po_rights(production_scope, row[7])}
    customer_cards = ''.join(
        f'<li id="customer-{identity}"><small>KH-{identity:06d}</small><strong>{escape(name)}</strong>'
        f'<span>{escape(" · ".join(value for value in (phone, email, tax_code) if value))}</span>'
        + (f'<span>Địa chỉ: {escape(address)}</span>' if address else '')
        + f'<span>Kinh doanh phụ trách: {escape(owner or "Chưa phân công")}</span>'
        + '<details><summary>Mở hồ sơ khách hàng</summary><div class="filters">'
          f'<a href="/meetings?customer={identity}">Lịch họp</a>'
        + (f'<a href="{LEGAL_URL}?customer={identity}">Thư viện hồ sơ</a>' if legal_library else '')
        + (f'<a href="/quotations?q=KH-{identity:06d}">Báo giá</a>' if quotations else '')
        + (f'<a href="{INTAKE_URL}?customer={identity}">Hồ sơ nghiên cứu</a>' if identity in research_existing else '')
        + (f'<a href="{manufacturing.PO_URL}?customer={identity}">Đơn bán hàng</a>' if identity in po_customers else '')
        + f'</div><div class="filters"><a href="/customers/{identity}/edit">Sửa khách hàng</a>'
          f'<a href="/meetings/new?customer={identity}">Đặt lịch họp</a>'
        + (f'<a href="/quotations/new?customer={identity}">Tạo yêu cầu báo giá</a>' if quotations else '')
        + (f'<a href="{INTAKE_URL}/new?customer={identity}">Yêu cầu nghiên cứu</a>' if identity in research_customers else '')
        + (f'<a href="{manufacturing.PO_URL}/new?customer={identity}">Tạo đơn bán hàng</a>' if identity in po_customers else '')
        + (f'<a href="{HANDOVER_URL}/{identity}">Bàn giao</a>' if can_handover else '')
        + '</div>'
        + ''.join(sources[identity])
        + '</details></li>'
        for identity, name, phone, email, tax_code, address, owner, _ in visible_customers
    )
    opportunity_cards = ''.join(
        f"""<li id="opportunity-{identity}"><small>KH-{customer_id:06d} · {escape(customer)}</small>
        <strong>{escape(product)}</strong><span>{MARKETS[market]}{(' · ' + escape(country or 'Chưa ghi quốc gia')) if market == 'export' else ''} · {ORDER_TYPES[order_type]}</span>
        <span class="badge">{STAGES[stage]}</span>
        {quotation_opportunity_link(identity, linked_quotes) if quotations else ''}
        {intake_opportunity_link(identity, research_links, customer_id in research_customers)}
        {f'<a href="{manufacturing.PO_URL}/new?opportunity={identity}">Tạo đơn bán hàng</a>' if customer_id in po_customers and stage == 'contracted' else ''}
        <div class="filters"><a href="/meetings/new?opportunity={identity}">Đặt lịch họp</a>
        <a href="/meetings?opportunity={identity}">Xem lịch họp</a>
        {f'<a href="{LEGAL_URL}?customer={customer_id}&amp;product={identity}">Hồ sơ sản phẩm</a>' if legal_library else ''}</div>
        <details><summary>Cập nhật tiến độ</summary>
        <form method="post" action="/opportunities/stage">
        {hidden}<input type="hidden" name="id" value="{identity}">
        {stage_fields(stage, follow_up, reason)}
        <button>Lưu tiến độ</button></form></details>
        <details><summary>Cập nhật thị trường</summary><form method="post" action="/opportunities/market">
        {hidden}<input type="hidden" name="id" value="{identity}">{market_fields(market, country)}
        <button>Lưu thị trường</button></form></details></li>"""
        for identity, customer_id, customer, product, market, order_type, stage, follow_up, reason, country in opportunities
    )
    message = f'<p class="alert" role="alert">{escape(error)}</p>' if error else ''
    disabled = '' if customers else ' disabled'
    owner_filter = ('<label class="choice"><input type="checkbox" name="mine" value="1"'
                    f'{" checked" if own_customers else ""}> Khách tôi phụ trách</label>') if actor else ''
    reset = '<a href="/crm#customer-list">Xóa bộ lọc</a>' if own_customers or customer_query else ''
    return workspace('crm', 'Khách hàng & CRM', f"""<div class="crm-workspace">
<header class="page-intro"><h1>Khách hàng và cơ hội</h1>
{'<a href="/crm/web-leads">Khách từ website →</a>' if allowed and 'web-leads' in allowed else ''}</header>
{message}<nav class="decision-grid crm-counts" aria-label="Đi đến danh sách">
<a class="decision-card" href="#customer-list"><span>Khách hàng</span><strong>{len(visible_customers)}</strong></a>
<a class="decision-card" href="#pipeline"><span>Cơ hội sản phẩm</span><strong>{len(opportunities)}</strong></a></nav>
<div class="grid crm-grid">
<section id="customers"><h2 id="customer-list" tabindex="-1">Danh sách khách hàng</h2>
<details class="action-panel"{' open' if error else ''}><summary>Tạo khách hàng</summary>
<form method="post" action="/customers">{hidden}
<label>Tên khách hàng<input name="name" required maxlength="200"></label>
<div class="pair"><label>Điện thoại<input type="tel" name="phone" maxlength="200"></label>
<label>Email<input type="email" name="email" maxlength="200"></label></div>
<label>Mã số thuế<input name="tax_code" maxlength="200"></label>
<label>Địa chỉ<input name="address" maxlength="200" autocomplete="street-address"></label>
<button>Lưu khách hàng</button></form></details>
<form class="crm-search" method="get" action="/crm#customer-list">
<label>Tìm khách hàng
<input type="search" name="q" value="{escape(customer_query)}" placeholder="Mã, tên hoặc người phụ trách" maxlength="160"></label>
<button>Tìm</button>{owner_filter}{reset}</form>
<ul aria-labelledby="customer-list">{customer_cards or '<li>Không tìm thấy khách hàng.</li>'}</ul></section>
<section id="pipeline"><h2>Cơ hội sản phẩm</h2>
<details class="action-panel"{' open' if error else ''}><summary>Tạo cơ hội</summary>
<form method="post" action="/opportunities">{hidden}<fieldset{disabled}>
<label>Khách hàng<select name="customer" required>
<option value="">Chọn khách hàng</option>{customer_options}</select></label>
<label>Tên sản phẩm<input name="product" required maxlength="200"></label>
{market_fields()}<label>Loại đơn<select name="order_type">{options(ORDER_TYPES)}</select></label>
{stage_fields()}<button>Lưu cơ hội</button></fieldset></form></details>
<ul>{opportunity_cards or '<li>Chưa có cơ hội sản phẩm.</li>'}</ul></section>
</div></div>""", allowed)


def intake_opportunity_link(identity, linked, can_create):
    if identity in linked:
        return f'<a href="{INTAKE_URL}/{linked[identity]}">Xem yêu cầu nghiên cứu</a>'
    if can_create:
        return f'<a href="{INTAKE_URL}/new?opportunity={identity}">Yêu cầu nghiên cứu</a>'
    return ''


def quotation_opportunity_link(identity, linked_quotes):
    if identity in linked_quotes:
        quote = linked_quotes[identity]
        return f'<a href="/quotations/{quote}">Mở báo giá BG-{quote:06d}</a>'
    return f'<a href="/quotations/new?opportunity={identity}">Tạo yêu cầu báo giá</a>'


CUSTOMER_EDIT_PATH = re.compile(r'/customers/([1-9][0-9]{0,17})/edit')


def customer_editor(identity, name, csrf, values, error):
    notice = f'<p class="alert" role="alert">{escape(error)}</p>' if error else ''
    controls = ''.join(
        f'<label>{label}<input type="{kind}" name="{key}" value="{escape(values.get(key) or "")}" '
        f'maxlength="200"{" required" if key == "name" else ""}></label>'
        for key, label, kind in (
            ('name', 'Tên khách hàng', 'text'), ('phone', 'Điện thoại', 'tel'),
            ('email', 'Email', 'email'), ('tax_code', 'Mã số thuế', 'text'), ('address', 'Địa chỉ', 'text'),
        )
    )
    return f"""<a class="back-link" href="/crm#customer-{identity}">← Danh sách khách hàng</a>
<header class="page-intro"><h1>Sửa thông tin khách hàng</h1><p>KH-{identity:06d} · {escape(name)}</p></header>
<section class="panel">{notice}<form method="post" action="/customers/{identity}/edit">
<input type="hidden" name="csrf" value="{csrf}"><div class="profile-fields">{controls}</div>
<div class="filters"><button>Lưu thay đổi</button><a class="back-link" href="/crm#customer-{identity}">Hủy</a></div></form></section>"""


class CRMHandler(BaseHTTPRequestHandler):
    def show_design(self, db, user, csrf, identity=None, number=None, *, draft=None, error=''):
        allowed = allowed_modules(user)
        scope = design_scope(user, allowed)
        if identity == 'new':
            if number is not None:
                self.send_error(404)
                return
            page = design_form(db, scope, csrf, draft or {})
        elif identity is None:
            page = design_index(db, scope)
        else:
            record = visible_designs(db, scope, identity).fetchone()
            if not record:
                self.send_error(404)
                return
            if number is not None:
                file = db.execute(
                    'SELECT reference_name,reference_data FROM design_requests WHERE id=?' if number == '0' else
                    'SELECT filename,data FROM design_versions WHERE request_id=? AND number=?',
                    (identity,) if number == '0' else (identity, number),
                ).fetchone()
                if file and file[0] and file[1] is not None:
                    self.send_content(200, attachment_store.load(db, file[1]), 'application/octet-stream', filename=file[0])
                else:
                    self.send_error(404)
                return
            page = design_detail(db, scope, record, csrf, draft=draft)
        if error:
            page = f'<p class="alert" role="alert">{escape(error)}</p>' + page
        self.send_content(422 if error else 200, workspace('design', 'Yêu cầu thiết kế', page, allowed), 'text/html')

    def show_customer_edit(self, db, allowed, csrf, identity, *, draft=None, error=''):
        if 'crm' not in allowed:
            self.send_error(403)
            return
        record = db.execute('SELECT name,phone,email,tax_code,address FROM customers WHERE id=?', (identity,)).fetchone()
        if not record:
            self.send_error(404)
            return
        values = draft if draft is not None else dict(zip(('name','phone','email','tax_code','address'), record))
        page = customer_editor(identity, record[0], csrf, values, error)
        self.send_content(422 if error else 200, workspace('crm', 'Sửa thông tin khách hàng', page, allowed), 'text/html')

    def send_content(self, status, content, content_type, cookie=None, filename=None, *, inline=False, pdf_frame=False, frame_sources=()):
        if content_type == 'text/html' and isinstance(content, str) and not filename:
            content = public_assets.versioned(content)
        body = content.encode('utf-8') if isinstance(content, str) else content
        self.send_response(status)
        self.send_header('Content-Type', content_type + ('; charset=utf-8' if isinstance(content, str) else ''))
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        if cookie:
            self.send_header('Set-Cookie', cookie)
        if filename:
            disposition = 'inline' if inline else 'attachment'
            self.send_header('Content-Disposition', disposition + "; filename*=UTF-8''" + quote(filename, safe=''))
        self.send_header('X-Content-Type-Options', 'nosniff')
        policy = "default-src 'none'; style-src 'self'; img-src 'self'; script-src 'self'; connect-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
        frames = ['blob:'] if pdf_frame else list(frame_sources)
        if (content_type == 'text/html' and isinstance(content, str) and google_engine()
                and ('id="assistant-dock"' in content or 'id="assistant-chat-form"' in content)):
            frames.append("'self'")
        if frames:
            policy += '; frame-src ' + ' '.join(frames)
        self.send_header('Content-Security-Policy', policy)
        self.end_headers()
        self.wfile.write(body)

    def send_attachment(self, db, attachment, back, allowed, *, max_size=MAX_FILE):
        name, data = attachment_store.resolve(db, attachment)
        url = urlsplit(self.path)
        if parse_qs(url.query).get('preview') != ['1']:
            self.send_content(200, data, 'application/octet-stream', filename=name)
            return
        mime = inline_type(name, data, max_size=max_size)
        if mime:
            self.send_content(200, data, mime, filename=name, inline=True)
            return
        page = (
            f'<a class="back-link" href="{escape(back)}">← Hồ sơ</a>'
            f'<section class="panel"><div class="panel-heading"><h1>{escape(name)}</h1>'
            f'<a class="button" href="{escape(url.path)}" download>Tải xuống</a></div>'
            f'{document_preview(name, data)}</section>'
        )
        self.send_content(200, workspace('account', 'Xem tệp', page, allowed), 'text/html')

    def send_quote_attachment(self, db, attachment, identity, version, kind, allowed):
        name, data = attachment_store.resolve(db, attachment)
        url = urlsplit(self.path)
        query = parse_qs(url.query)
        preview = query.get('preview')
        viewer = query.get('viewer') == ['1'] or (kind in ('request', 'result') and preview == ['1'])
        if viewer or preview == ['inline']:
            mime = inline_type(name, data, max_size=quote_intake.REQUEST_FILE_LIMIT if kind == 'request' else MAX_FILE)
            if viewer:
                page = quote_file_preview(identity, version, kind, url.path, name, data, mime)
                self.send_content(200, page, 'text/html', pdf_frame=mime == 'application/pdf')
                return
            if mime:
                self.send_content(200, data, mime, filename=name, inline=True)
                return
        if not preview and inline_type(name, data) == 'application/pdf':
            self.send_content(200, data, 'application/pdf', filename=name)
            return
        self.send_attachment(db, (name, data), f'/quotations/{identity}', allowed)

    def valid_host(self):
        return self.headers.get('Host') == f'127.0.0.1:{self.server.server_port}'

    def show_orders(self, db, user, identity, csrf, query='', focus='all', error='', status=200):
        allowed = allowed_modules(user)
        if 'orders' not in allowed:
            self.send_error(403)
            return
        if identity:
            order = order_by_id(db, identity)
            if not order:
                self.send_error(404)
                return
            page = detail_view(db, order, allowed, csrf, error)
        else:
            page = list_view(db, allowed, csrf, query, focus, error)
        self.send_content(status, workspace('orders', 'Hồ sơ đơn gia công', page, allowed), 'text/html')

    def update_order(self, db, user, identity, csrf, fields):
        allowed = allowed_modules(user)
        if 'orders' not in allowed:
            self.send_error(403)
            return
        try:
            if not identity and {'crm', 'sales'} <= allowed:
                identity = create_order(db, user[0], fields)
            elif identity and fields.get('action') == 'schedule' and 'sales' in allowed:
                set_schedule(db, identity, user[0], fields.get('promised', ''))
            elif identity and fields.get('action') == 'advance':
                step = integer(fields, 'step', 'Mốc xử lý', len(ORDER_STEPS) - 1, 0)
                advance_order(db, identity, step, user[0], allowed, fields.get('evidence', ''), fields.get('note', ''))
            else:
                raise PermissionError
        except PermissionError:
            self.send_error(403)
            return
        except ValueError as error:
            self.show_orders(db, user, identity, csrf, error=str(error), status=422)
            return
        self.redirect(f'/orders/{identity}')

    def workplace_scope(self, user, allowed):
        if not workplace_available(user, allowed):
            raise PermissionError
        return None if user[1] == 'admin' else user_departments(user)

    def show_quotation(self, db, user, csrf, identity, file_id=None, *, values=None, error='', invalid_product=None,
                       invalid_field='', result_file=False, signed_file=False, finance_file='', ordinal=None, query=None):
        allowed = allowed_modules(user)
        role = quote_role(user, allowed)
        if not role or (identity == 'new' and role not in ('sales', 'admin')):
            self.send_error(403)
            return
        if identity == 'new':
            values = values or {}
            draft = numeric_id(values.get('draft_id', ''))
            attachments = quotation_drafts.file_names(db, user[0], draft) if draft else ()
            page = quote_form(db, csrf, values, attachments=attachments, can_view_crm='crm' in allowed)
        elif identity:
            quote = get_quote(db, identity)
            if not quote or not quote_visible(quote, user, role):
                self.send_error(404)
                return
            if file_id:
                version = int(file_id)
                if not quote_details_visible(quote, user, role):
                    self.send_error(404)
                    return
                if role == 'finance' and not finance_version_visible(db, identity, version, user[0]):
                    self.send_error(404)
                    return
                if signed_file:
                    proof = signed_files(db, identity, user, role, version).fetchone()
                    attachment = (proof[1], proof[4]) if proof else None
                elif finance_file == 'finance-draft':
                    attachment = finance_draft_file(db, identity, version) if role != 'sales' else None
                    if (not attachment and quote['costed'] and version == quote['version']
                            and quote['state'] == 'finance_review' and role in ('admin', 'planning', 'finance')):
                        terms = db.execute('SELECT valid_until,lead_time FROM quotation_finance_reviews '
                                           'WHERE quotation_id=? AND version=?', (identity, version)).fetchone()
                        from quotation_pdf import render as render_quote_pdf
                        try:
                            data = render_quote_pdf(int(identity), version, quotation_costing.get_estimate(db, identity, version),
                                                    *terms, draft=True)
                        except ValueError as problem:
                            self.send_content(422, str(problem), 'text/plain')
                            return
                        attachment = (f'BG-{int(identity):06d}-V{version}-du-thao.pdf', data)
                elif finance_file == 'finance-files':
                    approved = role != 'sales' or (not quote['signature_required'] and db.execute("""
                        SELECT 1 FROM quotation_finance_reviews f WHERE quotation_id=? AND version=? AND decision='approved'
                        AND NOT EXISTS (SELECT 1 FROM quotation_cost_estimates e WHERE e.quotation_id=f.quotation_id AND e.version=f.version)
                        """,
                        (identity, version),
                    ).fetchone())
                    attachment = finance_feedback_file(db, identity, version) if approved else None
                elif ordinal:
                    attachment = db.execute("""
                        SELECT name,data FROM quotation_requirement_files
                        WHERE quotation_id=? AND version=? AND ordinal=?
                    """, (identity, version, ordinal)).fetchone()
                elif result_file:
                    attachment = db.execute("""
                        SELECT result_name,result_data FROM quotation_versions
                        WHERE quotation_id=? AND version=? AND result_data IS NOT NULL
                    """, (identity, file_id)).fetchone() if (
                        result_visible(quote, int(file_id), role) and (role != 'sales' or not quote['signature_required'])
                    ) else None
                else:
                    attachment = db.execute("""
                        SELECT file_name,file_data FROM quotation_versions
                        WHERE quotation_id=? AND version=? AND file_data IS NOT NULL
                    """, (identity, file_id)).fetchone()
                if attachment and finance_file == 'finance-draft':
                    self.send_quote_attachment(db, attachment, identity, version, finance_file, allowed)
                elif attachment and finance_file:
                    self.send_attachment(db, attachment, f'/quotations/{identity}', allowed)
                elif attachment:
                    kind = 'signed' if signed_file else 'result' if result_file else 'request'
                    self.send_quote_attachment(db, attachment, identity, version, kind, allowed)
                else:
                    self.send_error(404)
                return
            page = quote_detail(db, quote, user, role, csrf, values, order_scope=manufacturing.scope_for(user, allowed),
                                already_sent=bool(query and query.get('already_sent') == ['1']))
            if quote['state'] == 'sent':
                page += sales_care_views.schedule_form(db, sales_care.access(user, allowed), user[0], csrf,
                                                      'quote', identity, quote['version'], quote['product'])
        else:
            page = quote_index(db, role, user=user, csrf=csrf, query=query, settings_open=bool(error))
        if error:
            product = f' data-quote-invalid-product="{invalid_product}"' if invalid_product else ''
            field = f' data-quote-invalid-field="{escape(invalid_field)}"' if invalid_field else ''
            page = f'<p class="alert" role="alert"{product}{field}>{escape(error)}</p>' + page
        self.send_content(422 if error else 200, workspace('quote-register', 'Yêu cầu báo giá', page, allowed), 'text/html')

    def post_quotation(self, db, user, csrf, identity, fields, attachment):
        role = quote_role(user, allowed_modules(user))
        creating = identity == 'new'
        if not role or (creating and role not in ('sales', 'admin')):
            self.send_error(403)
            return
        try:
            if not creating and fields.get('action') == 'delete_quote':
                delete_quote(db, identity, user, fields)
                self.redirect('/quotations')
                return
            if creating:
                if fields.get('action') == 'autosave':
                    try:
                        draft, version, files = quotation_drafts.save(db, user[0], fields, attachment, receipt=True)
                    except (LookupError, ValueError) as error:
                        self.send_content(422, json.dumps(dict(error=str(error))), 'application/json')
                        return
                    editor = saved_attachment_editor({}, files, 'Tệp trong bản nháp', f'/quotations/drafts/{draft}/files')
                    self.send_content(200, json.dumps(dict(id=str(draft), revision=str(version), files=editor)), 'application/json')
                    return
                if fields.get('action') == 'save_draft':
                    draft = quotation_drafts.save(db, user[0], fields, attachment)
                    self.redirect(f'/quotations/new?draft={draft}')
                    return
                identity = create_quote(db, user, fields, attachment)
            else:
                if fields.get('action') != 'revise' and isinstance(attachment, list):
                    if len(attachment) > 1:
                        raise ValueError('Chỉ đính kèm một tệp ở bước này.')
                    attachment = attachment[0] if attachment else None
                update_quote(db, identity, user, fields.get('revision', ''), fields, attachment)
        except quotation_drafts.DraftAlreadySent as sent:
            self.redirect(f'/quotations/{sent.quote_id}?already_sent=1')
            return
        except PermissionError:
            self.send_error(403)
            return
        except LookupError:
            self.send_error(404)
            return
        except ValueError as error:
            editing_request = creating or fields.get('action') == 'revise'
            invalid_product = error.ordinal if editing_request and isinstance(error, quotation_products.ProductInputError) else None
            invalid_field = getattr(error, 'field', '') if editing_request else ''
            message = str(error)
            if attachment and editing_request:
                message += ' Chọn lại tệp mới trước khi lưu hoặc gửi.'
            self.show_quotation(db, user, csrf, identity, values=fields, error=message,
                                invalid_product=invalid_product, invalid_field=invalid_field)
            return
        self.redirect(f'/quotations/{identity}')

    def quote_demo_page(self, db, user, csrf, *, step='', fields=None, pdf=False, file_ordinal=None):
        if not quote_demo.allowed(user):
            self.send_error(403)
            return
        allowed = allowed_modules(user)
        if pdf or file_ordinal is not None:
            sample = (quote_demo.attachment(db, user[0]) if pdf
                      else quote_demo.request_file(db, user[0], file_ordinal))
            if sample:
                back = '?step=approval' if pdf else '?step=sales'
                self.send_attachment(db, sample, quote_demo.URL + back, allowed)
            else:
                self.send_error(404)
            return
        error = ''
        if fields is not None:
            step = quote_demo.RESULT_STEPS.get(fields.get('action'), '')
            try:
                quote_demo.change(db, user, fields)
            except LookupError:
                self.send_error(404)
                return
            except ValueError as exception:
                error = str(exception)
            else:
                suffix = f'?step={step}' if step else ''
                self.redirect(quote_demo.URL + suffix)
                return
        message = f'<p class="alert" role="alert">{escape(error)}</p>' if error else ''
        page = message + quote_demo.page(quote_demo.case(db, user[0]), csrf, step)
        self.send_content(422 if error else 200, workspace('sales', 'Ví dụ đã điền', page, allowed), 'text/html')

    def quote_cost_library(self, db, user, csrf, fields=None, attachment=None, *, labor=False, selection=None):
        allowed = allowed_modules(user)
        role = quote_role(user, allowed)
        if role not in ('admin', 'planning') or (fields is not None and not can_edit_purchase(user)):
            self.send_error(403)
            return
        error = ''
        if fields is not None:
            labor = fields.get('action') in ('import', 'range')
            if fields.get('action') == 'range':
                selection = {'profile': fields.get('profile', '')}
            try:
                book_id = quotation_costing.save_library(db, user, fields, attachment)
            except ValueError as invalid:
                error = str(invalid)
            else:
                if fields.get('action') == 'range':
                    self.redirect(f'{quotation_costing.LABOR_LIBRARY_URL}&profile={book_id}#labor-rates')
                else:
                    self.redirect(f'{quotation_costing.LABOR_LIBRARY_URL}&book={book_id}' if labor else quotation_costing.LIBRARY_URL)
                return
        message = f'<p class="alert" role="alert">{escape(error)}</p>' if error else ''
        content = message + quotation_cost_views.library(db, csrf, can_edit_purchase(user), labor=labor,
                                                         selection=selection, import_fields=fields if labor else None)
        title = 'Bảng chi phí gia công' if labor else 'Danh mục giá vật tư'
        self.send_content(422 if error else 200, workspace('purchasing', title, content, allowed), 'text/html')

    def quote_costing(self, db, user, csrf, identity, fields=None, *, catalog_only=False, fresh=False):
        allowed = allowed_modules(user)
        quote = get_quote(db, identity)
        if not quote:
            self.send_error(404)
            return
        if quote_role(user, allowed) not in ('admin', 'planning') or not costing_available(quote, user):
            self.send_error(403)
            return
        if catalog_only:
            self.send_content(200, json.dumps(quotation_costing.material_choices(db, quote['customer_id']), ensure_ascii=False), 'application/json')
            return
        if fields and fields.get('action') == 'save_draft':
            try:
                fields.setdefault('draft_token', '')
                if fields.get('revision') != str(quote['revision']):
                    raise ValueError('Phiếu đã thay đổi. Mở lại báo giá để kiểm tra.')
                token = quotation_costing.save_partial(db, quote, user[0], fields)
            except ValueError as invalid:
                self.send_content(422, json.dumps(dict(error=str(invalid))), 'application/json')
            else:
                self.send_content(200, json.dumps(dict(saved=True, token=token)), 'application/json')
            return
        snapshot = initial = None
        digest = error = ''
        recovery = ''
        if fields is None:
            fields = {}
            source_version, previous, draft = quotation_costing.previous_calculation(db, quote, user[0])
            if previous:
                same = source_version == quote['version']
                reused = []
                if same:
                    initial = previous['inputs']
                else:
                    intake = quote_intake.load(db, identity, quote['version'])
                    prior = quote_intake.load(db, identity, source_version)
                    initial, reused = quotation_costing.reuse_inputs(previous, prior, intake)
                    if quote['sales_price'] and not (intake or {}).get('products') and source_version == quote['version'] - 1:
                        initial = previous['inputs']
                source_fields = previous.get('draft_fields', {})
                if not draft:
                    review = db.execute("""SELECT reviewer,valid_until,lead_time,result_recipient
                        FROM quotation_finance_reviews WHERE quotation_id=? AND version=?""",
                        (identity, source_version)).fetchone()
                    if review:
                        source_fields = dict(zip(('finance_reviewer', 'valid_until', 'lead_time', 'result_recipient'), review))
                if not fresh and initial:
                    fields = source_fields.copy()
                    if same:
                        fields['draft_token'] = previous.get('draft_token', '')
                    if not same or previous.get('auto_validity'):
                        fields['valid_until'] = ''
                    if not same:
                        fields['lead_time'] = ''
                        fields.pop('clarify_note', None)
                if fresh:
                    initial = None
                recovery = quotation_cost_views.recovery_panel(quote, source_version, previous, draft, reused, fresh,
                                                               source_fields)
                if not same:
                    recovery += quotation_cost_views.revision_comparison(prior, intake)
            elif quote['version'] > 1:
                recovery = ('<p class="panel cost-recovery">Chưa có bảng tính ERP để lấy lại cho phiếu này. '
                            'Nếu báo giá cũ chỉ có tệp đính kèm, hãy mở phiên bản trước để đối chiếu.</p>')
        else:
            try:
                initial = quotation_costing.parse(fields.get('calculation', ''))
                if fields.get('revision') != str(quote['revision']):
                    raise ValueError('Yêu cầu vừa thay đổi. Tải lại trước khi tính giá.')
                if fields.get('action') == 'clarify':
                    fields['draft_token'] = quotation_costing.save_partial(db, quote, user[0], fields)
                    note = fields.get('clarify_note', '').strip()
                    if not note:
                        raise ValueError('Ghi rõ thông tin cần Kinh doanh sửa hoặc bổ sung.')
                    update_quote(db, identity, user, fields['revision'], dict(action='clarify', note=note))
                    self.redirect(f'/quotations/{identity}')
                    return
                if fields.get('action') == 'submit':
                    update_quote(db, identity, user, fields.get('revision', ''), fields | {'action': 'return'}, costing=True)
                    self.redirect(f'/quotations/{identity}')
                    return
                if fields.get('action') not in ('preview', 'preview_pdf'):
                    raise ValueError('Yêu cầu vừa thay đổi. Tải lại trước khi tính giá.')
                expiry, lead = pricing_terms(fields, automatic_validity=True)
                snapshot = quotation_costing.estimate(db, quote, fields['calculation'])
                if fields.get('action') == 'preview_pdf':
                    from quotation_pdf import render as render_quote_pdf
                    pdf = render_quote_pdf(int(identity), quote['version'], snapshot, expiry, lead, draft=True)
                    quotation_costing.save_preview(db, quote, user[0], snapshot, fields)
                    self.send_content(200, pdf, 'application/pdf', filename=f'BG-{int(identity):06d}-nhap.pdf', inline=True)
                    return
                fields['draft_token'] = quotation_costing.save_preview(db, quote, user[0], snapshot, fields)
                digest = quotation_costing.estimate_digest(snapshot, expiry, lead)
            except PermissionError:
                self.send_error(403)
                return
            except ValueError as invalid:
                error = str(invalid)
                if (initial and fields.get('revision') == str(quote['revision'])
                        and fields.get('action') in ('preview', 'preview_pdf', 'submit')):
                    try:
                        fields['draft_token'] = quotation_costing.save_partial(db, quote, user[0], fields)
                        error += ' Đã lưu nháp riêng cho anh/chị.'
                    except ValueError as failed:
                        error += f' Chưa lưu nháp. {failed}'
        message = f'<p class="alert" role="alert">{escape(error)}</p>' if error else ''
        if quote['sales_price']:
            message += ('<section class="panel"><h2>Đề xuất giá của Kinh doanh</h2>'
                        f'<p class="record-text">{escape(quote["sales_price"])}</p>'
                        f'<p class="record-text">{escape(quote["market_comparison"])}</p></section>')
        content = message + quotation_cost_views.page(db, quote, user, csrf, fields, initial, recovery=recovery, snapshot=snapshot,
                                                      digest=digest, can_create_material=purchase_access(allowed) == 'edit')
        self.send_content(422 if error else 200, workspace('quote-register', 'Bảng tính báo giá', content, allowed), 'text/html')

    def quote_approval_pdf(self, db, user, identity, version):
        allowed = allowed_modules(user)
        role = quote_role(user, allowed)
        quote = get_quote(db, identity)
        can_read = (quote and quote_details_visible(quote, user, role)
                    and approval_pdf_visible(db, quote, role, user[0], int(version)))
        artifact = db.execute('''SELECT filename,pdf FROM quotation_cost_estimates
            WHERE quotation_id=? AND version=? AND pdf IS NOT NULL''', (identity, version)).fetchone() if can_read else None
        if can_read and parse_qs(urlsplit(self.path).query).get('baseline') == ['1']:
            artifact = db.execute('SELECT filename,pdf FROM quotation_margin_base WHERE quotation_id=? AND version=?',
                                  (identity, version)).fetchone()
            if artifact:
                self.send_content(200, attachment_store.load(db, artifact[1]), 'application/pdf', filename=artifact[0], inline=True)
                return
        if not artifact:
            self.send_error(404)
        else:
            self.send_quote_attachment(db, artifact, identity, version, 'approval', allowed)

    def show_research_intake(self, db, user, csrf, identity=None, file_id=None, *, query=None, values=None, error=''):
        allowed = allowed_modules(user)
        scope = intake_scope(user, allowed)
        query = query or {}
        if not can_open_intake(scope) or (identity == 'new' and not can_create_intake(scope)):
            self.send_error(403)
            return
        if identity == 'new':
            if file_id:
                self.send_error(404)
                return
            if values is None:
                fields = {'customer_id': query.get('customer', [''])[0], 'opportunity_id': query.get('opportunity', [''])[0]}
                try:
                    customer, opportunity, product = intake_crm_source(db, scope, fields)
                except PermissionError:
                    self.send_error(403)
                    return
                except ValueError as invalid:
                    values, error = {}, str(invalid)
                else:
                    values = dict(customer_id=customer, opportunity_id=opportunity, product=product)
            page = intake_form(db, scope, csrf, values)
        elif identity:
            row = intake_rows(db, scope, identity)
            if not row:
                self.send_error(404)
                return
            if file_id:
                file = db.execute('SELECT name,data FROM research_intake_files WHERE request_id=? AND id=?',
                                  (identity, file_id)).fetchone()
                if file:
                    self.send_attachment(db, file, f'{INTAKE_URL}/{identity}', allowed)
                else:
                    self.send_error(404)
                return
            page = intake_detail(db, scope, row, csrf, values or {})
            if row['state']=='released':
                page += research_reward_views.links(db,user,allowed,f'n{row["id"]}-')
        else:
            try:
                customer = intake_id(query.get('customer', [''])[0])
            except ValueError:
                self.send_error(400)
                return
            page = intake_index(db, scope, customer)
        if error:
            page = f'<p class="alert" role="alert">{escape(error)}</p>' + page
        active = 'crm' if 'crm' in allowed and scope['sales'] else 'rnd' if scope['rnd'] else 'finance' if scope['finance'] else 'reports'
        self.send_content(422 if error else 200, workspace(active, 'Yêu cầu nghiên cứu sản phẩm', page, allowed), 'text/html')

    def show_manufacturing(self, db, user, csrf, route, *, query=None, values=None, error=''):
        base, identity, document = route
        allowed = allowed_modules(user)
        scope = manufacturing.scope_for(user, allowed)
        is_po = base == manufacturing.PO_URL
        title = manufacturing.SALES_ORDER_TITLE if is_po else 'Lệnh sản xuất'
        query = query or {}
        try:
            if not manufacturing.can_open(scope):
                raise PermissionError
            if document and identity in ('new', 'calendar'):
                raise LookupError
            if identity == 'calendar':
                if is_po:
                    raise LookupError
                page = manufacturing_ui.calendar_page(db, scope, csrf)
            elif identity == 'new':
                if is_po:
                    draft = manufacturing_ui.po_defaults(db, scope, query) if values is None else values
                    page = manufacturing_ui.po_form(db, scope, csrf, draft)
                else:
                    draft = manufacturing_ui.order_defaults(db, scope, query) if values is None else values
                    page = manufacturing_ui.order_form(db, scope, csrf, draft)
            elif identity:
                if is_po:
                    row = manufacturing.po_rows(db, identity).fetchone()
                    visible = row and manufacturing.can_track_po(scope, row['owner'])
                    if document and visible:
                        visible = manufacturing.can_read_po(scope, row['owner'])
                    column, view = 'po_id', manufacturing_ui.po_detail
                else:
                    row = manufacturing.order_rows(db, identity).fetchone()
                    visible = manufacturing.can_read_order(scope, row)
                    column, view = 'order_id', manufacturing_ui.order_detail
                if not visible:
                    raise LookupError
                if document:
                    file = db.execute(f"""SELECT d.name,d.data FROM manufacturing_documents d JOIN manufacturing_events e
                                      ON e.id=d.event_id WHERE e.{column}=? AND e.id=?""", (identity, document)).fetchone()
                    if not file:
                        raise LookupError
                    self.send_attachment(db, file, f'{base}/{identity}', allowed)
                    return
                if is_po:
                    page = view(db, scope, row, csrf, values or {}, care_role=sales_care.access(user, allowed))
                else:
                    page = view(db, scope, row, csrf, values or {})
            elif is_po:
                if query.get('update'):
                    page = order_updates.page(db, scope, quality.today(), query)
                else:
                    customer = manufacturing.read_id(query.get('customer', [''])[0])
                    page = manufacturing_ui.po_index(db, scope, customer)
                    if not customer:
                        page = order_updates.panel(db, scope, quality.today()) + page
            else:
                page = manufacturing_ui.order_index(db, scope, manufacturing.read_id(query.get('plan', [''])[0]))
        except PermissionError:
            self.send_error(403)
            return
        except LookupError:
            self.send_error(404)
            return
        except ValueError as invalid:
            error = error or str(invalid)
            page = f'<p><a href="{base}">← {title}</a></p>'
        if error:
            page = f'<p class="alert" role="alert">{escape(error)}</p>' + page
        active = 'customer-pos' if is_po else 'manufacturing-orders'
        self.send_content(422 if error else 200, workspace(active, title, page, allowed), 'text/html')

    def post_manufacturing(self, db, user, csrf, route, fields, attachment):
        base, identity, _ = route
        scope = manufacturing.scope_for(user, allowed_modules(user))
        try:
            if base == manufacturing.PO_URL and identity and identity.isdecimal() and fields.get('action') in (
                    'so_forecast', 'so_value', 'so_cash', 'so_void', 'so_margin', 'so_revenue', 'so_collections'):
                saved = so_tracking.save_tracking(db, scope, identity, fields, quality.today())
            elif identity == 'calendar' and base == manufacturing.ORDER_URL:
                manufacturing.change_calendar(db, scope, fields)
                saved = identity
            elif identity == 'calendar':
                self.send_error(404)
                return
            else:
                save = manufacturing.po_save if base == manufacturing.PO_URL else manufacturing.order_save
                saved = save(db, scope, None if identity == 'new' else identity, fields, attachment,
                             datetime.now(manufacturing.VIETNAM))
        except PermissionError:
            self.send_error(403)
        except ValueError as error:
            self.show_manufacturing(db, user, csrf, route, values=fields, error=str(error))
        else:
            anchor = ''
            if base == manufacturing.PO_URL:
                if fields.get('action') == 'so_forecast':
                    anchor = f'#so-line-{int(fields["line"])}'
                elif fields.get('action') in ('so_plan_link', 'so_plan_unlink'):
                    anchor = f'#so-plan-{int(fields["line"])}'
                elif fields.get('action') in ('so_cash', 'so_value', 'so_void', 'so_margin', 'so_revenue', 'so_collections'):
                    anchor = '#so-finance'
            self.redirect(f'{base}/{saved}{anchor}')

    def show_research_rewards(self, db, user, csrf, query, fields=None):
        allowed, current = allowed_modules(user), today()
        period = fields.get('period','') if fields is not None else query.get('period',[current[:7]])[0]
        error = ''
        try:
            if fields is not None:
                try:
                    period = research_rewards.update(db,user,allowed,current,fields)
                except ValueError as exc:
                    error = str(exc)
                else:
                    self.redirect(f'{research_rewards.URL}?period={period}&saved=1')
                    return
            with db:
                db.execute('BEGIN')
                page = research_reward_views.page(db,user,allowed,current,csrf,period,
                         focus=fields.get('source','') if fields else query.get('focus',[''])[0],
                         error=error,saved=query.get('saved')==['1'])
        except PermissionError:
            self.send_error(403)
            return
        except ValueError:
            self.send_error(400)
            return
        self.send_content(422 if error else 200, workspace('research-rewards','KPI nghiên cứu',page,allowed),'text/html')

    def show_web_leads(self, db, user, csrf, query, fields=None, *, report=False):
        allowed = allowed_modules(user)
        role = web_leads.access(user, allowed)
        if not role or (report and role != 'manager'):
            self.send_error(403)
            return
        now = web_lead_intake.clock()
        error = ''
        try:
            if fields is not None:
                try:
                    identity = web_leads.act(db, role, user[0], fields, now)
                except ValueError as exc:
                    error = str(exc)
                else:
                    destination = f'id={identity}' if identity else 'settings=1'
                    self.redirect(f'{web_leads.URL}?{destination}&saved=1')
                    return
            with db:
                db.execute('BEGIN')
                if report:
                    content = web_lead_report.page(db, role, user[0], now, query,
                                                   financial=is_ceo(user) or user[1] == 'admin')
                else:
                    linked = None
                    if quote_role(user, allowed) in ('sales', 'admin'):
                        linked = dict(db.execute('SELECT opportunity_id,id FROM quotations WHERE opportunity_id IS NOT NULL'))
                    content = web_lead_views.page(db, role, user[0], now, csrf, query, error=error, draft=fields,
                                                  connected=web_lead_intake.configured_sites(), linked_quotes=linked)
        except PermissionError:
            self.send_error(403)
            return
        except LookupError:
            self.send_error(404)
            return
        title = 'Hiệu quả nguồn khách' if report else 'Khách từ website'
        self.send_content(422 if error else 200, workspace('web-leads', title, content, allowed), 'text/html')

    def show_followup(self, db, user, csrf, query, fields=None):
        allowed, current = allowed_modules(user), today()
        role = sales_care.access(user, allowed)
        if not role:
            self.send_error(403)
            return
        error = ''
        if fields is not None:
            try:
                saved_id = sales_followup.record(db, role, user[0], fields, current)
            except PermissionError:
                self.send_error(403)
                return
            except ValueError as exc:
                error = str(exc)
            else:
                self.redirect(f'{sales_followup.URL}?saved=1&focus={saved_id}')
                return
        with db:
            db.execute('BEGIN')
            content = sales_followup_views.page(db, role, user[0], allowed, current, csrf, query,
                                               draft=fields, error=error, user=user)
        self.send_content(422 if error else 200, workspace('sales-followup', 'Theo dõi sau báo giá',
                          content, allowed), 'text/html')

    def show_rewards(self, db, user, csrf, query, fields=None):
        allowed, current = allowed_modules(user), today()
        period = fields.get('period','') if fields is not None else query.get('period',[current[:7]])[0]
        error = ''
        try:
            if fields is not None:
                try:
                    sales_rewards.update(db,user,allowed,current,fields)
                except ValueError as exc:
                    error = str(exc)
                else:
                    self.redirect(f'{sales_rewards.URL}?period={period}&view=fund&saved=1')
                    return
            db.execute('BEGIN')
            page = sales_reward_views.page(db,user,allowed,current,csrf,period,
                       fund=fields is not None or query.get('view')==['fund'],
                       error=error,saved=query.get('saved')==['1'])
            db.commit()
        except PermissionError:
            self.send_error(403)
            return
        except ValueError:
            self.send_error(400)
            return
        self.send_content(422 if error else 200,workspace('sales-rewards','KPI và thu nhập',page,allowed),'text/html')

    def show_revenue(self, db, user, csrf, *, fields=None, saved=False):
        current = today()
        error = ''
        if fields is not None:
            try:
                desk_revenue.publish(db, user, current, fields)
            except PermissionError:
                self.send_error(403)
                return
            except ValueError as exception:
                error = str(exception)
            else:
                self.redirect(desk_revenue.URL + '?saved=1')
                return
        page = desk_revenue.page(db, user, current, csrf, error=error, draft=fields, saved=saved)
        self.send_content(422 if error else 200, workspace('tasks', 'Doanh thu toàn công ty', page,
                          allowed_modules(user), assignment_navigation=False), 'text/html')

    def show_work_desk(self, db, user, csrf, query, *, draft=None, error='', care_draft=None):
        allowed = allowed_modules(user)
        actor = user[0]
        current = today()
        recent = numeric_id(query.get('saved', [''])[0])
        recent = int(recent) if recent else None
        has_tasks = workplace_available(user, allowed)
        assignment = assignment_scope(user)
        updates = operations_review.desk(db,user,allowed,current,assignment) if has_tasks else ''
        updates += workplace_updates.desk(db,user,allowed,current,assignment) if has_tasks else ''
        updates += order_updates.panel(db,manufacturing.scope_for(user,allowed),current)
        updates += web_lead_views.desk(db, web_leads.access(user, allowed), actor, web_lead_intake.clock())
        if user[1] == 'admin':
            updates += work_desk_views.ready_lot_review(deliveries.ready_owner_gaps(db, user, allowed_modules, current))
        page = work_desk_views.desk_page(
            user, csrf, current, queue_filters(query), personal_actions(db, user, allowed), work_desk.pins(db, actor),
            work_desk.plans(db, actor, recent), work_desk.agenda(db, user, training.local_now()),
            trend=desk_revenue.desk_panel(desk_revenue.series(db, current), desk_revenue.can_publish(user),
                                          revenue_sources.statement(db)),
            has_library=bool(legal_access(user, allowed)), can_assign=has_tasks and bool(assignment), has_tasks=has_tasks,
            has_assistant='assistant' in allowed, updates=updates,
            waiting=workplace_updates.waiting_on_others(db, user, allowed) if has_tasks else None,
            brief=daily_brief.launcher(csrf, compact=True),
            reports=executive_reports.sections_for(user, allowed) if 'management' in user_departments(user) else (),
            team_board=has_tasks and assignment in DEPARTMENTS, avatar=work_desk.avatar_for(db, actor),
            unread=chat_unread(db, actor), draft=draft, error=error, quick=bool(draft) or query.get('new') == ['1'],
            reward_panel=sales_reward_views.desk(db,user,allowed,current)+research_reward_views.desk(db,user,allowed,current),
            recent=recent, care_panel=sales_care_views.desk(db, sales_care.access(user, allowed), actor, csrf,
                                                            current, query.get('care', [''])[0], care_draft,
                                                            query.get('care_page', ['1'])[0], query.get('care_tab') == ['upcoming'],
                                                            reminders=sales_followup_views.desk(db, sales_care.access(user, allowed),
                                                                                              actor, current, user=user, allowed=allowed)),
        )
        page = storage_views.indicator(db, user) + page
        shell = workspace('tasks', 'Bàn làm việc', page, allowed, assignment_navigation=False)
        self.send_content(422 if error else 200, shell, 'text/html')

    def post_work_desk(self, db, user, csrf, fields):
        actor = user[0]
        action = fields.get('action')
        query = {key: [fields[key]] for key in ('period', 'module', 'work', 'q', 'page') if key in fields}
        filters = queue_filters(query)
        try:
            if action == 'start_review':
                operations_review.start(db, user, allowed_modules(user), today(), assignment_scope(user), fields)
                destination = operations_review.URL
            elif action == 'set_avatar':
                work_desk.set_avatar(db, actor, fields.get('avatar'))
                destination = queue_link(filters)
            elif action in ('care_schedule', 'care_result'):
                sales_care.update(db, sales_care.access(user, allowed_modules(user)), actor, fields, today())
                destination = '/workplace/queue#desk-care'
            elif action in ('pin', 'unpin'):
                pin = action == 'pin'
                entries = personal_actions(db, user, allowed_modules(user)) if pin else ()
                work_desk.change_pin(db, actor, fields.get('target', ''), entries, pin=pin)
                destination = queue_link(filters, page=1 if pin else filters['page']) + '#desk-queue'
            elif action == 'quick_plan':
                current = today()
                saved = save_personal_plan(db, actor, dict(action='create', title=fields.get('title', ''),
                                                           description=fields.get('description', ''), starts=current,
                                                           due=fields.get('due') or current))
                destination = queue_link(filters, saved=saved) + '#desk-personal'
            elif action == 'complete_plan':
                save_personal_plan(db, actor, dict(action='complete', plan=fields.get('plan', '')))
                destination = queue_link(filters) + '#desk-personal'
            else:
                self.send_error(400)
                return
        except PermissionError:
            self.send_error(403)
        except ValueError as invalid:
            if action == 'care_result':
                query['care'] = [fields.get('appointment', '')]
            self.show_work_desk(db, user, csrf, query, draft=fields if action == 'quick_plan' else None,
                                error=str(invalid), care_draft=fields if action == 'care_result' else None)
        else:
            self.redirect(destination)

    def show_workplace(self, db, user, identity, csrf, error='', status=200, *,
                       mine=False, sent=False, values=None, query=None):
        allowed = allowed_modules(user)
        try:
            department = self.workplace_scope(user, allowed)
        except PermissionError:
            self.send_error(403)
            return
        if mine:
            page = my_work(db, user[0], department, query=query)
        elif sent:
            page = sent_work(db, user[0], department, query=query)
        elif identity:
            matches = task_list(db, department, identity, actor=user[0])
            if not matches:
                self.send_error(404)
                return
            if db.execute('SELECT 1 FROM quotations WHERE id=?', (identity,)).fetchone():
                self.redirect(f'/quotations/{identity}')
                return
            coordination = db.execute("""
                SELECT plan_id,version,department FROM production_coordination WHERE task_id=?
            """, (identity,)).fetchone()
            if coordination:
                plan, version, team = coordination
                self.redirect(f'{PLAN_URL}/{plan}?version={version}#team-{team}')
                return
            linked = db.execute('SELECT id FROM research_intakes WHERE task_id=?', (identity,)).fetchone()
            intake = intake_rows(db, intake_scope(user, allowed), linked[0]) if linked else None
            context = delivery_views.task_context(db, identity, allowed)
            access = priority_alerts.task_access(db, identity, user, allowed_modules, details=True)
            if access:
                if access.notice:
                    context += f'<p>{escape(access.notice)}</p>'
                if access.path:
                    context += f'<p><a href="{escape(access.path)}">Mở hồ sơ cần đối chiếu</a></p>'
                else:
                    context += '<p>Người xử lý chính cần có quyền xem hồ sơ nguồn.</p>'
            if intake:
                context = (intake_product_list(db, intake)
                           + f'<p><a href="{INTAKE_URL}/{linked[0]}">Mở yêu cầu nghiên cứu từ CRM</a></p>')
                context += research_reward_views.links(db,user,allowed,f'n{linked[0]}-')
            page = task_detail(db, matches[0], user[0], department, csrf, error,
                               direct_scope=assignment_scope(user), values=values, linked_context=context, access=access)
        elif (query or {}).get('review'):
            try:
                if query['review'] == ['standup']:
                    page = operations_review.page(db, user, allowed, today(), assignment_scope(user), csrf)
                else:
                    page = workplace_updates.page(db,user,allowed,today(),query,assignment_scope(user))
            except PermissionError:
                self.send_error(403)
                return
        else:
            page = board(db, department, csrf, error, direct_scope=assignment_scope(user, creating=True), actor=user[0],
                         query=query, values=values)
        if not identity:
            tab = 'mine' if mine else 'sent' if sent else 'review' if (query or {}).get('review') else 'board'
            page = workplace_tabs(tab) + page
        title = 'Việc được giao' if mine else 'Việc tôi giao' if sent else 'Giao và theo dõi việc'
        self.send_content(status, workspace('tasks', title, page, allowed), 'text/html')

    def show_procurement(self, db, user, csrf, identity=None, *, query=None, values=None, error=''):
        query = query or {}
        values = values or {}
        if identity == 'new':
            plan = procurement_id(values.get('plan') or query.get('plan', [''])[0])
            kind = values.get('kind') or query.get('kind', ['purchase'])[0]
            heading = 'Tạo đề xuất chi trực tiếp' if kind == 'expense' else 'Tạo đề xuất mua/sửa'
            content = (f'<header class="page-intro"><a class="back-link" href="{PROCUREMENT_URL}">← Danh sách đề xuất</a>'
                       f'<h1>{heading}</h1></header><section class="panel">')
            content += procurement_form(db, user, csrf, values=values, plan=plan, kind=kind) + '</section>'
        elif identity:
            row = procurement_row(db, identity)
            if not row or not procurement_visible(user, row):
                self.send_error(404)
                return
            payment_link = ''
            if (row['route'] == 'standard' and row['supplier']
                    and row['state'] in ('approved', 'execution', 'acceptance', 'settlement', 'closed')
                    and payment_scope(user, allowed_modules(user))['finance']):
                payment_link = (f'<a href="{PAYMENT_URL}/new?procurement={row["id"]}&amp;supplier={row["supplier"]}">'
                                'Lập đề nghị thanh toán NCC</a>')
            content = procurement_detail(db, user, row, csrf, values, payment_link=payment_link)
        else:
            content = procurement_index(db, user, query)
        if error:
            content = f'<p class="alert" role="alert">{escape(error)}</p>' + content
        allowed = allowed_modules(user)
        content = workplace_tabs('procurement', has_tasks=workplace_available(user, allowed)) + content
        self.send_content(422 if error else 200, workspace('tasks', 'Đề xuất mua sắm và sửa chữa', content, allowed), 'text/html')

    def show_payment(self, db, user, csrf, identity=None, event=None, *, query=None, values=None, error=''):
        allowed = allowed_modules(user)
        scope = payment_scope(user, allowed)
        if not payment_visible(scope) or (identity == 'new' and not scope['finance']):
            self.send_error(403)
            return
        query = query or {}
        if identity == 'new':
            fields = values if values is not None else {key: query.get(key, [''])[0] for key in ('supplier','budget','procurement','obligation')}
            try:
                page = payment_form(db, csrf, fields)
            except ValueError as invalid:
                error = error or str(invalid)
                page = payment_form(db, csrf, {key: fields[key] for key in ('amount','due','reason','doc_ref','total') if key in fields})
        elif identity:
            row = payment_rows(db, identity)
            if not row:
                self.send_error(404)
                return
            if event:
                attachment = db.execute('SELECT name,data FROM supplier_payment_events WHERE request=? AND id=? AND data IS NOT NULL',
                                        (identity, event)).fetchone()
                if attachment:
                    self.send_attachment(db, attachment, f'{PAYMENT_URL}/{identity}', allowed)
                else:
                    self.send_error(404)
                return
            page = payment_detail(db, scope, row, csrf, values)
        else:
            page = payment_index(db, scope, query)
        if error:
            page = f'<p class="alert" role="alert">{escape(error)}</p>' + page
        self.send_content(422 if error else 200, workspace('finance', 'Đề nghị thanh toán NCC', page, allowed), 'text/html')

    def show_personal_plan(self, db, user, csrf, error='', *, history=False, values=None):
        page = personal_plan_page(db, user[0], csrf, error, history=history, values=values)
        allowed = allowed_modules(user)
        page = workplace_tabs('plans', has_tasks=workplace_available(user, allowed)) + page
        self.send_content(422 if error else 200, workspace('tasks', 'Kế hoạch của tôi', page, allowed), 'text/html')

    def update_workplace(self, db, user, identity, csrf, fields, *, attachments=()):
        try:
            department = self.workplace_scope(user, allowed_modules(user))
            if identity:
                if db.execute('SELECT 1 FROM quotations WHERE id=?', (identity,)).fetchone():
                    raise PermissionError
                if db.execute('SELECT 1 FROM production_coordination WHERE task_id=?', (identity,)).fetchone():
                    raise PermissionError
                if fields.get('action') == 'comment':
                    comment_on_task(db, identity, user[0], department, fields, attachments=attachments)
                    self.redirect(f'/workplace/{identity}#discussion')
                    return
                revision = integer(fields, 'revision', 'Phiên bản công việc', 1_000_000_000, 0)
                if fields.get('action') == 'edit':
                    edit_task(db, identity, user[0], department, revision, fields)
                else:
                    move_task(db, identity, user[0], department, revision, fields, direct_scope=assignment_scope(user),
                              attachments=attachments, access_for_task=lambda: priority_alerts.task_access(
                                  db, identity, user, allowed_modules))
            else:
                identity = create_task(db, user[0], user[4] if user[4] in DEPARTMENTS else next(iter(department or ()), None),
                                       fields, direct_scope=assignment_scope(user, creating=True), attachment=list(attachments), standard=True)
        except PermissionError:
            self.send_error(403)
            return
        except ValueError as error:
            self.show_workplace(db, user, identity, csrf, str(error), 422, values=fields)
            return
        self.redirect(f'/workplace/{identity}')

    def show_training(self, db, user, csrf, identity=None, file_id=None, *, query=None, values=None, error=''):
        scope = training.scope_for(user)
        allowed = allowed_modules(user)
        values, query = values or {}, query or {}
        try:
            if identity in ('new', 'propose'):
                if file_id:
                    raise LookupError
                proposal = training.read_id(values.get('proposal_id', query.get('proposal', [''])[0])) if identity == 'new' else None
                source = training.training_rows(db, scope, proposal).fetchone() if proposal else None
                if proposal and not source:
                    raise LookupError
                page = training_ui.new_page(db, scope, csrf, identity, values, source)
            elif identity:
                record = training.training_rows(db, scope, identity).fetchone()
                if not record:
                    raise LookupError
                if file_id:
                    file = db.execute('SELECT name,data FROM training_materials WHERE id=? AND record_id IN (?,?)',
                                      (file_id, identity, record['source_id'])).fetchone()
                    if not file:
                        raise LookupError
                    self.send_attachment(db, file, f'{training.URL}/{identity}', allowed)
                    return
                page = training_ui.training_detail(db, scope, record, csrf, values)
            else:
                page = sop_training.inbox(db, user[0]) + training_ui.training_index(db, scope)
        except PermissionError:
            self.send_error(403)
            return
        except LookupError:
            self.send_error(404)
            return
        except ValueError as invalid:
            error = error or str(invalid)
            page = f'<a href="{training.URL}">← Lịch đào tạo</a>'
        if error:
            page = f'<p class="alert" role="alert">{escape(error)}</p>' + page
        if not identity:
            page = workplace_tabs('training', has_tasks=workplace_available(user, allowed)) + page
        page, sources = drive_links.enable_viewers(page)
        self.send_content(422 if error else 200, workspace('training', 'Lịch đào tạo', page, allowed), 'text/html',
                          frame_sources=sources)

    def post_training(self, db, user, csrf, identity, fields, attachments):
        scope = training.scope_for(user)
        try:
            if identity in ('new', 'propose'):
                saved = training.new_training(db, scope, identity, fields, attachments)
            else:
                training.update_training(db, scope, identity, fields, attachments)
                saved = identity
        except PermissionError:
            self.send_error(403)
        except ValueError as invalid:
            self.show_training(db, user, csrf, identity, values=fields, error=str(invalid))
        else:
            self.redirect(f'{training.URL}/{saved}')

    def show_meeting(self, db, user, csrf, identity, *, values=None, error='', notice=''):
        allowed = allowed_modules(user)
        admin = user[1] == 'admin'
        values = values or {}
        if identity == 'new':
            default_kind = 'customer' if 'crm' in allowed else 'internal'
            kind = values.get('kind') or default_kind
            if kind != 'internal' and 'crm' not in allowed:
                self.send_error(403)
                return
            page = meeting_form(db, user[0], csrf, values, kind=kind, can_create_customer='crm' in allowed)
        elif identity:
            meeting = get_meeting(db, identity, user[0], admin=admin)
            if not meeting:
                self.send_error(404)
                return
            page = meeting_detail(db, meeting, user[0], csrf, admin=admin, values=values)
        else:
            page = meeting_index(db, user[0], 'crm' in allowed, numeric_id(values.get('customer', '')),
                                 numeric_id(values.get('opportunity', '')), admin=admin,
                                 all_meetings=values.get('scope') == 'all')
            if not any(values.get(key) for key in ('customer', 'opportunity', 'scope')):
                page += training_ui.my_calendar(db, training.scope_for(user))
        if error:
            page = f'<p class="alert" role="alert">{escape(error)}</p>' + page
        if notice:
            page = f'<p role="status">{escape(notice)}</p>' + page
        page = workplace_tabs('meetings', has_tasks=workplace_available(user, allowed)) + page
        self.send_content(422 if error else 200, workspace('meetings', 'Lịch của tôi', page, allowed), 'text/html')

    def post_meeting(self, db, user, csrf, identity, fields):
        try:
            if identity == 'new':
                internal = fields.get('kind') == 'internal'
                if not internal and 'crm' not in allowed_modules(user):
                    raise PermissionError
                if fields.get('action') == 'create_customer':
                    if internal or fields.get('opportunity'):
                        raise ValueError('Chỉ tạo khách mới khi đặt lịch họp khách hàng độc lập.')
                    customer_fields = {key: fields.get(f'new_{key}', '') for key in ('name', 'phone', 'email', 'tax_code', 'address')}
                    fields['customer'] = str(add_customer(db, customer_fields, actor=user[0]))
                    draft = {key: value for key, value in fields.items() if not key.startswith('new_') and key != 'action'}
                    self.show_meeting(db, user, csrf, identity, values=draft, notice='Đã tạo và chọn khách hàng mới.')
                    return
                identity = create_meeting(db, user[0], fields)
            else:
                update_meeting(db, identity, user[0], fields, admin=user[1] == 'admin')
                if fields.get('action') == 'delete':
                    self.redirect('/meetings?scope=all')
                    return
        except PermissionError:
            self.send_error(403)
            return
        except ValueError as error:
            self.show_meeting(db, user, csrf, identity, values=fields, error=str(error))
            return
        self.redirect(f'{MEETING_URL}/{identity}')

    def show_supplier(self, db, user, csrf, identity, *, query='', values=None, error=''):
        allowed = allowed_modules(user)
        access = purchase_access(allowed)
        if not access or (identity == 'new' and access != 'edit'):
            self.send_error(403)
            return
        if identity == 'new':
            page = directory_form(csrf, values or {})
        elif identity:
            supplier = db.execute('SELECT id,name,tax_code,phone,email,address FROM suppliers WHERE id=?',
                                  (identity,)).fetchone()
            if not supplier:
                self.send_error(404)
                return
            page = directory_detail(db, supplier, access == 'edit', csrf, values)
        else:
            page = supplier_directory(db, access == 'edit', query)
        if error:
            page = f'<p class="alert" role="alert">{escape(error)}</p>' + page
        self.send_content(422 if error else 200, workspace('purchasing' if access == 'edit' else 'finance',
                          'Danh mục nhà cung cấp', page, allowed), 'text/html')

    def post_supplier(self, db, user, csrf, identity, fields):
        if purchase_access(allowed_modules(user)) != 'edit':
            self.send_error(403)
            return
        creating = identity == 'new'
        try:
            saved = save_directory_supplier(db, None if creating else identity, fields)
        except PermissionError:
            self.send_error(404)
            return
        except ValueError as error:
            self.show_supplier(db, user, csrf, identity, values=fields, error=str(error))
            return
        budget = numeric_id(fields.get('budget', '')) if creating else None
        if budget and db.execute('SELECT 1 FROM purchase_budgets WHERE id=?', (budget,)).fetchone():
            self.redirect(f'{BUDGET_URL}/{budget}?supplier={saved}')
        else:
            self.redirect(f'{SUPPLIER_URL}/{saved}')

    def customer_stock(self, db, user, csrf, *, customer='', fields=None):
        allowed = allowed_modules(user)
        edit = user[1]=='admin' or 'warehouse' in allowed
        if not edit and (fields is not None or not (purchase_access(allowed) or quote_role(user,allowed)=='planning')):
            self.send_error(403)
            return
        error = ''
        if fields is not None:
            customer = fields.get('customer','')
            try:
                lot = customer_materials.record(db,user[0],fields)
            except ValueError as invalid:
                error = str(invalid)
            else:
                owner = db.execute('SELECT customer FROM customer_material_lots WHERE id=?',(lot,)).fetchone()[0]
                self.redirect(f'{customer_materials.URL}?customer={owner}#lot-{lot}')
                return
        body = customer_material_views.page(db,csrf,customer,edit,error,fields or {})
        active = 'warehouse' if edit else 'finance' if 'finance' in allowed else 'purchasing'
        self.send_content(422 if error else 200,workspace(active,'Vật tư khách lưu kho',body,allowed),'text/html')

    def show_material(self, db, user, csrf, identity, *, query='', values=None, error=''):
        allowed = allowed_modules(user)
        access = purchase_access(allowed)
        warehouse = 'warehouse' in allowed
        if (not access and not warehouse) or (identity == 'new' and access != 'edit'):
            self.send_error(403)
            return
        if identity == 'new':
            page = material_new(csrf, values or {})
        elif identity:
            record = db.execute('SELECT id,kind,name,unit,pack,catalog_group FROM purchase_materials WHERE id=?', (identity,)).fetchone()
            if not record:
                self.send_error(404)
                return
            page = material_detail(db, record, access == 'edit', csrf, values, warehouse=warehouse,
                                   show_purchases=bool(access), quality_visible='quality-lots' in allowed)
        else:
            page = material_index(db, access == 'edit', query)
        if error:
            page = f'<p class="alert" role="alert">{escape(error)}</p>' + page
        active = 'purchasing' if access == 'edit' else 'finance' if access else 'warehouse'
        self.send_content(422 if error else 200, workspace(active, 'Danh mục vật tư', page, allowed), 'text/html')

    def post_material(self, db, user, csrf, identity, fields):
        allowed = allowed_modules(user)
        action = fields.get('action')
        receiving = action in ('receive', 'enroll_existing_lot')
        if (receiving and (identity == 'new' or 'warehouse' not in allowed or
                           (fields.get('supplier_id') and purchase_access(allowed) != 'edit'))) or (
            not receiving and purchase_access(allowed) != 'edit'
        ):
            self.send_error(403)
            return
        try:
            if receiving:
                receive = enroll_material_lot if action == 'enroll_existing_lot' else receive_material_lot
                receive(db, identity, fields, user[0])
                saved = identity
            else:
                saved = save_material(db, None if identity == 'new' else identity, fields, user[0])
        except PermissionError:
            self.send_error(404)
            return
        except ValueError as error:
            self.show_material(db, user, csrf, identity, values=fields, error=str(error))
            return
        self.redirect(f'{MATERIAL_URL}/{saved}')

    def show_budget(self, db, user, csrf, identity, *, values=None, error=''):
        allowed = allowed_modules(user)
        access = purchase_access(allowed)
        receiving = quality.scope_for(user, allowed)['warehouse']
        if (not access and not receiving) or (identity == 'new' and access != 'edit'):
            self.send_error(403)
            return
        if identity == 'new':
            page = budget_form(csrf, values or {})
        elif identity:
            budget = db.execute('SELECT id,product,note,author,created_at FROM purchase_budgets WHERE id=?',
                                (identity,)).fetchone()
            if not budget or (not access and not budget_has_receivable_items(db, identity)):
                self.send_error(404)
                return
            page = budget_detail(db, budget, csrf, access == 'edit', values or {},
                                 editable=access == 'edit' and can_edit_purchase(user), deletable=user[1] == 'admin',
                                 receive=receiving, show_costs=bool(access))
            if payment_scope(user, allowed)['finance'] and db.execute(
                'SELECT 1 FROM purchase_budget_suppliers WHERE budget_id=? AND supplier_ref IS NOT NULL', (identity,)
            ).fetchone():
                page = f'<p><a class="crm-list-link" href="{PAYMENT_URL}/new?budget={identity}">Lập đề nghị thanh toán NCC</a></p>' + page
        else:
            page = budget_index(db, access == 'edit', show_costs=bool(access))
        if error:
            page = f'<p class="alert" role="alert">{escape(error)}</p>' + page
        active = 'purchasing' if access == 'edit' else 'finance' if access else 'warehouse'
        title = 'Dự chi mua hàng' if access else 'Nhận hàng theo dự chi'
        self.send_content(422 if error else 200, workspace(active, title, page, allowed), 'text/html')

    def post_budget(self, db, user, csrf, identity, fields):
        allowed = allowed_modules(user)
        action = fields.get('action')
        receiving = action == 'receive_item'
        if (receiving and (identity == 'new' or not quality.scope_for(user, allowed)['warehouse'])) or (
            not receiving and purchase_access(allowed) != 'edit'
        ):
            self.send_error(403)
            return
        try:
            if receiving:
                receive_budget_item(db, identity, fields, user[0])
            elif identity == 'new':
                identity = create_budget(db, user[0], fields)
            elif action == 'delete':
                if user[1] != 'admin':
                    raise PermissionError
                if fields.get('confirm_delete') != '1':
                    raise ValueError('Xác nhận trước khi xóa hồ sơ.')
                delete_budget(db, identity, user[0])
                self.redirect(BUDGET_URL)
                return
            else:
                replacing = action == 'details' or (action in ('item', 'supplier') and fields.get(action))
                if replacing and not can_edit_purchase(user):
                    raise PermissionError
                update_budget(db, identity, fields, user[0])
        except PermissionError:
            self.send_error(403)
            return
        except ValueError as error:
            self.show_budget(db, user, csrf, identity, values=fields, error=str(error))
            return
        self.redirect(f'{BUDGET_URL}/{identity}')

    def show_plan(self, db, user, csrf, identity, *, version=None, values=None, error=''):
        allowed = allowed_modules(user)
        role = plan_read_role(user, allowed)
        if not role and identity != 'new' and company_plans_available(db):
            role = 'company'
        if not role or (identity == 'new' and role not in PLAN_EDITORS):
            self.send_error(403)
            return
        if identity == 'new':
            page = plan_form(db, csrf, values or {}, order_scope=manufacturing.scope_for(user, allowed))
        elif identity:
            plan = tracked_plan(db, identity, role, version)
            if not plan:
                self.send_error(404)
                return
            actions = plan_actions(plan['state'], role) if plan['version'] == plan['working_version'] else ()
            scope = manufacturing.scope_for(user, allowed)
            collaboration = production_collaboration.assignments(db, plan)
            can_assign = plan['version'] == plan['published_version'] and production_collaboration.may_assign(user)
            page = plan_detail(db, plan, role, csrf, actions, draft=values if error else None,
                               delegated=plan_delegated_teams(user), can_handover=is_ceo(user),
                               manufacturing_access=manufacturing.can_open(scope), manufacturing_create=scope['planning'],
                               quality_access=quality.can_view(quality.scope_for(user, allowed)),
                               collaboration_rows=collaboration, collaboration_actor=user[0],
                               collaboration_people=production_collaboration.eligible_people(db, plan) if can_assign else (),
                               can_assign_collaboration=can_assign, order_scope=scope)
        else:
            page = plan_index(db, role, values.get('q', ''), values.get('state', ''), values.get('view', ''))
        if error:
            page = f'<p class="alert" role="alert">{escape(error)}</p>' + page
        allowed.add('plan-tracker')
        active = 'new-plan' if identity == 'new' else 'plan-tracker'
        self.send_content(422 if error else 200, workspace(active, 'Kế hoạch sản xuất liên phòng', page, allowed,
                                                           planning_navigation=role in ('planning_lead', 'admin'),
                                                           executive_planning=role == 'management'), 'text/html')

    def post_plan(self, db, user, csrf, identity, fields, attachment=None):
        role = plan_role(user, allowed_modules(user))
        revision = fields.get('revision', '')
        action = fields.get('action')
        is_collaboration = action in ('assign_collaborator', 'report_collaboration')
        try:
            if identity == 'new':
                if role not in PLAN_EDITORS:
                    raise PermissionError
                identity = create_plan(db, user[0], fields, order_scope=manufacturing.scope_for(user, allowed_modules(user)))
            elif is_collaboration:
                version, target = production_collaboration.post_collaboration(db, identity, user, fields)
                self.redirect(f'{PLAN_URL}/{identity}?version={version}#{target}')
                return
            elif action == 'report':
                task = fields.get('task', '')
                assigned_team = db.execute('SELECT department,version FROM production_coordination WHERE task_id=? AND plan_id=?',
                                           (task, identity)).fetchone()
                reporting_role = assigned_team[0] if assigned_team and assigned_team[0] in plan_delegated_teams(user) else role
                report_readiness(db, identity, user[0], reporting_role, task, revision, fields)
                team = 'planning' if reporting_role == 'planning_lead' else reporting_role
                self.redirect(f'{PLAN_URL}/{identity}?version={assigned_team[1]}#team-{team}')
                return
            elif action == 'milestone':
                save_milestone(db, identity, role, user[0], fields, delegated=plan_delegated_teams(user), attachment=attachment)
                self.redirect(f'{PLAN_URL}/{identity}#milestone-{fields["milestone"]}')
                return
            else:
                update_plan(db, identity, user[0], role, revision, fields)
        except PermissionError:
            self.send_error(403)
            return
        except ValueError as error:
            version = numeric_id(fields.get('version', '')) if is_collaboration else None
            self.show_plan(db, user, csrf, identity, version=version, values=fields, error=str(error))
            return
        self.redirect(f'{PLAN_URL}/{identity}')

    def show_products(self, db, selected, allowed, csrf, error='', status=200, *, search=''):
        content = product_page(db, selected, allowed, csrf, error, search=search)
        self.send_content(status, workspace('products', 'Sản phẩm Life Gift', content, allowed), 'text/html')

    def update_product(self, db, user, csrf, fields):
        allowed = allowed_modules(user)
        decision = fields.get('decision', '')
        permission = PRODUCT_ACTIONS[self.path]
        if self.path == '/products/quality' and decision == 'release':
            permission = 'qa'
        if 'products' not in allowed or permission not in allowed:
            self.send_error(403)
            return
        selected = ''
        try:
            if self.path == '/products/sku':
                selected = add_sku(db, fields)
            else:
                selected = integer(fields, 'sku_id', 'Mã SKU nội bộ', 1_000_000_000)
                if self.path == '/products/lot':
                    add_lot(db, fields, user[0])
                elif self.path == '/products/lot-date':
                    identity = integer(fields, 'id', 'Mã lô nội bộ', 1_000_000_000)
                    fill_lot_manufactured(db, selected, identity, fields.get('manufactured', ''))
                elif self.path == '/products/quality':
                    identity = integer(fields, 'id', 'Mã lô nội bộ', 1_000_000_000)
                    confirm_lot(db, identity, decision, user[0], sku=selected)
                elif self.path == '/products/reserve':
                    reserve_order(db, fields, user[0])
                else:
                    identity = integer(fields, 'id', 'Mã đơn nội bộ', 1_000_000_000)
                    action = ship_order if self.path == '/products/ship' else cancel_order
                    action(db, identity, user[0], sku=selected)
        except ValueError as error:
            self.show_products(db, selected, allowed, csrf, str(error), 422)
            return
        self.redirect(f'/module/products?sku={selected}')

    def record_for(self, db, key, identity, allowed):
        if key not in allowed or key in ('crm', 'hr', 'products', 'orders'):
            self.send_error(403)
            return None
        record = db.execute("""
            SELECT id, code, title, description, stage, status, progress, owner, due_date, kind, project, source_url, attributes
            FROM work_records WHERE id = ? AND module = ?
        """, (identity, key)).fetchone()
        if not record:
            self.send_error(404)
        return record

    def show_qc(self, db, user, csrf, identity=None, *, selected='', values=None, error=''):
        allowed = allowed_modules(user)
        if 'qc' not in allowed:
            self.send_error(403)
            return
        if identity:
            record = qc_record(db, identity)
            if not record:
                self.send_error(404)
                return
            if record['linked']:
                linked = quality.linked_qc_case(db, identity)
                if linked and 'quality-lots' in allowed:
                    self.redirect(f'{quality.URL}/{linked[0]}')
                else:
                    self.send_error(403)
                return
            page = qc_detail(db, record, user, csrf, values)
        else:
            page = qc_index(db, user, csrf, title=MODULES['qc'][0], selected=selected, values=values,
                            plan_visible=bool(plan_read_role(user, allowed)), quality_visible='quality-lots' in allowed)
        if error:
            page = f'<p class="alert" role="alert">{escape(error)}</p>' + page
        self.send_content(422 if error else 200, workspace('qc', 'Kiểm tra chất lượng', page, allowed), 'text/html')

    def post_qc(self, db, user, csrf, identity, fields, attachments):
        try:
            saved = save_qc(db, identity, user, fields, attachments or [])
        except PermissionError:
            self.send_error(403)
            return
        except LookupError:
            self.send_error(404)
            return
        except ValueError as error:
            self.show_qc(db, user, csrf, identity, values=fields, error=str(error))
            return
        self.redirect(f'/records/qc/{saved}')

    def delivery_request(self, db, user, csrf, record='', fields=None, attachment=None):
        allowed = allowed_modules(user)
        if not can_request_delivery(user, allowed, deliveries.scope_for(user, allowed)):
            self.send_error(403)
            return
        direct = assignment_scope(user, creating=True)
        error = ''
        try:
            if fields is None:
                fields = delivery_requests.source(db, record, allowed)
                if record and (task := delivery_requests.linked_task(db, record)):
                    if not task_list(db, self.workplace_scope(user, allowed), task, actor=user[0]):
                        raise PermissionError
                    self.redirect(f'/workplace/{task}')
                    return
            else:
                try:
                    task = delivery_requests.create(db, user[0], next(iter(user_departments(user)), 'management'),
                                                    allowed, direct, fields, attachment)
                except ValueError as invalid:
                    error = str(invalid)
                else:
                    self.redirect(f'/workplace/{task}')
                    return
        except PermissionError:
            self.send_error(403)
            return
        except LookupError:
            self.send_error(404)
            return
        content = delivery_views.request_form(db, user[0], direct, csrf, fields, error, deliveries.URL)
        page = workspace('delivery-approval', 'Yêu cầu giao nhận', content, allowed)
        self.send_content(422 if error else 200, page, 'text/html')

    def delivery_page(self, db, user, csrf, route, fields=None, attachment=None):
        allowed = allowed_modules(user)
        scope = deliveries.scope_for(user, allowed)
        new, identity, proof = route.groups()
        can_create = can_request_delivery(user, allowed, scope)
        if not deliveries.permitted(scope):
            if can_create and not identity and fields is None:
                panel = delivery_views.request_panel(db, user[0], self.workplace_scope(user, allowed), True)
                panel = delivery_views.delivery_header('delivery' in allowed) + panel
                page = workspace('delivery-approval', 'Điều phối giao hàng', panel, allowed)
                self.send_content(200, page, 'text/html')
                return
            self.send_error(403)
            return
        error = ''
        try:
            if proof:
                if fields is not None or new or not deliveries.rows(db, scope, identity).fetchone():
                    raise LookupError
                file = db.execute('SELECT filename,data FROM delivery_history WHERE delivery=? AND id=? AND filename IS NOT NULL',
                                  (identity, proof)).fetchone()
                if not file:
                    raise LookupError
                self.send_attachment(db, file, f'{deliveries.URL}/{identity}', allowed)
                return
            if fields is not None:
                if not identity:
                    raise LookupError
                try:
                    number = deliveries.save(db, scope, new, identity, fields, attachment)
                except ValueError as invalid:
                    error = str(invalid)
                else:
                    self.redirect(f'{deliveries.URL}/{number}')
                    return
            if not identity:
                panel = ''
                if workplace_available(user, allowed):
                    panel = delivery_views.request_panel(db, user[0], self.workplace_scope(user, allowed), can_create)
                elif scope['sales'] or scope['warehouse'] or scope['transport']:
                    panel = ('<p class="delivery-note">Để yêu cầu nhận vật tư hoặc chuyển mẫu, '
                             'liên hệ quản trị viên cấp quyền Bàn làm việc.</p>')
                content = delivery_views.index(db, scope, panel, history='delivery' in allowed)
            else:
                content = delivery_views.page(db, scope, new, identity, csrf, fields or {}, error)
        except PermissionError:
            self.send_error(403)
            return
        except LookupError:
            self.send_error(404)
            return
        self.send_content(422 if error else 200, workspace('delivery-approval', 'Điều phối giao hàng', content, allowed), 'text/html')

    def show_quality(self, db, user, csrf, identity=None, file=None, *, query=None, fields=None, error=''):
        allowed = allowed_modules(user)
        scope = quality.scope_for(user, allowed)
        if not quality.can_view(scope):
            self.send_error(403)
            return
        if file:
            attachment = quality.evidence(db, identity, file)
            if attachment:
                self.send_attachment(db, attachment, f'{quality.URL}/{identity}', allowed)
            else:
                self.send_error(404)
            return
        if identity:
            row = quality.record_rows(db, identity).fetchone()
            if not row:
                self.send_error(404)
                return
            page = quality_views.lot_detail(db, row, scope, csrf, fields or {})
        else:
            page = quality_views.lot_index(db, scope, query or {})
        if error:
            page = f'<p class="alert" role="alert">{escape(error)}</p>' + page
        self.send_content(422 if error else 200, workspace('quality-lots', quality.TITLE, page, allowed), 'text/html')

    def post_quality(self, db, user, csrf, identity, fields, attachments):
        try:
            quality.change_lot(db, quality.scope_for(user, allowed_modules(user)), identity, fields, attachments or [])
        except PermissionError:
            self.send_error(403)
        except LookupError:
            self.send_error(404)
        except ValueError as error:
            self.show_quality(db, user, csrf, identity, fields=fields, error=str(error))
        else:
            self.redirect(f'{quality.URL}/{identity}')

    def show_quality_incident(self, db, user, csrf, identity, *, query=None, values=None, error=''):
        allowed = allowed_modules(user)
        has_tasks = workplace_available(user, allowed)
        if identity == 'new':
            page = quality_incident_views.form(csrf, user, values=values, error=error)
        elif identity:
            rows = quality_incidents.rows(db, user, int(identity))
            if not rows:
                self.send_error(404)
                return
            page = quality_incident_views.detail(
                db, user, rows[0], csrf, values=values, error=error,
                workplace_department=self.workplace_scope(user, allowed) if has_tasks else (),
            )
        else:
            page = quality_incident_views.index(quality_incidents.rows(db, user), user, query=query)
        page = workplace_tabs('quality-incidents', has_tasks=has_tasks) + page
        self.send_content(422 if error else 200, workspace(
            'quality-incidents', quality_incidents.TITLE, page, allowed), 'text/html')

    def post_quality_incident(self, db, user, csrf, identity, fields, attachments):
        try:
            saved = quality_incidents.save(db, user, None if identity == 'new' else int(identity), fields, attachments=attachments)
        except PermissionError:
            self.send_error(403)
        except LookupError:
            self.send_error(404)
        except ValueError as error:
            message = str(error) + (' Chọn lại tệp mới trước khi lưu.' if attachments else '')
            self.show_quality_incident(db, user, csrf, identity, values=fields, error=message)
        else:
            self.redirect(f'{quality_incidents.URL}/{saved}')

    def read_form(self, multipart_allowed, *, max_fields=40, qc_upload=False, workplace_upload=False,
                  batch_upload=False, legal_upload=False, multipart_fields=20, field_limits=None, text_limit=16384):
        length = int(self.headers.get('Content-Length', '0'))
        content_type = self.headers.get('Content-Type', '')
        file_limit = QC_FILE_COUNT if qc_upload else WORKPLACE_FILE_COUNT if workplace_upload else MAX_ATTACHMENTS if batch_upload else 1
        upload_limit = QC_FILE_LIMIT if qc_upload else file_limit * MAX_FILE
        max_length = upload_limit + 65536 if multipart_allowed else text_limit
        if not 0 < length <= max_length:
            raise ValueError('Yêu cầu vượt giới hạn dung lượng hoặc thiếu dữ liệu.')
        raw = self.rfile.read(length)
        if not multipart_allowed or not content_type.startswith('multipart/form-data;'):
            parsed = parse_qs(raw.decode(), max_num_fields=max_fields, keep_blank_values=self.path == desk_revenue.URL)
            return {key: values[0] for key, values in parsed.items()}, None
        if '\r' in content_type or '\n' in content_type:
            raise ValueError('Kiểu dữ liệu không hợp lệ.')
        envelope = BytesParser(policy=policy.default).parsebytes(
            b'Content-Type: ' + content_type.encode('ascii') + b'\r\n\r\n' + raw
        )
        if not envelope.is_multipart() or envelope.defects:
            raise ValueError('Biểu mẫu đính kèm không hợp lệ.')
        fields, attachments, originals = {}, [], []
        for part in envelope.iter_parts():
            key = part.get_param('name', header='content-disposition')
            if legal_upload and key == 'coverage' and key in fields and part.get_filename() is None:
                data = part.get_payload(decode=True)
                if not re.fullmatch(rb'[0-9]{1,18}', data) or len(fields[key]) > 2048:
                    raise ValueError('Danh sách sản phẩm không hợp lệ.')
                fields[key] += ',' + data.decode('ascii')
                continue
            if not key or part.is_multipart() or key in fields or len(fields) >= multipart_fields:
                raise ValueError('Biểu mẫu đính kèm không hợp lệ.')
            data = part.get_payload(decode=True)
            filename = part.get_filename()
            if filename is not None:
                is_original = legal_upload and key == 'original'
                if key != 'attachment' and not is_original or (filename and len(attachments) + len(originals) >= file_limit):
                    raise ValueError('Vượt số tệp đính kèm cho phép.')
                if filename:
                    (originals if is_original else attachments).append((filename, data))
            else:
                if len(data) > (field_limits or {}).get(key, 16000):
                    raise ValueError('Nội dung biểu mẫu quá dài.')
                fields[key] = data.decode('utf-8')
        if legal_upload:
            return fields, {'copies': attachments, 'originals': originals}
        if qc_upload or workplace_upload or batch_upload:
            return fields, attachments
        return fields, attachments[0] if attachments else None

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

    def show_login(self, message='', status=200, *, registering=False, values=None):
        nonce = self.cookie_value('erp_login')
        if not re.fullmatch(r'[A-Za-z0-9_-]{43}', nonce):
            nonce = secrets.token_urlsafe(32)
        notice = f'<p role="status">{escape(message)}</p>' if message else ''
        title = 'Đăng ký thành viên' if registering else 'Đăng nhập ERP'
        intent = 'register' if registering else 'login'
        password_mode = 'new-password' if registering else 'current-password'
        minimum = ' minlength="12"' if registering else ''
        alternate = '<a href="/login">Quay lại đăng nhập</a>' if registering else '<a href="/register">Đăng ký thành viên</a>'
        values = values or {}
        profile = profile_inputs(*(values.get(key, '')[:120] for key in ('full_name', 'department', 'position'))) if registering else ''
        self.send_content(status, f"""<!doctype html><html lang="vi"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} · Life Gift ERP</title>
<link rel="icon" type="image/svg+xml" sizes="any" href="/life-gift-icon.svg">
<link rel="stylesheet" href="/style.css">
<main class="login-shell"><div class="login-brand">
<div><img src="/life-gift-icon.svg" alt="" width="54" height="54"><strong>LIFE GIFT <span>ERP</span></strong></div>
<p>{SLOGAN}</p></div><section>
<h1>{title}</h1>{notice}<form method="post" action="/login">
<input type="hidden" name="csrf" value="{nonce}">
<input type="hidden" name="intent" value="{intent}">
{profile}<label>Tên đăng nhập<input name="username" value="{escape(values.get('username', '')[:40])}" autocomplete="username" required maxlength="40"></label>
<label>Mật khẩu<input type="password" name="password" autocomplete="{password_mode}" required maxlength="200"{minimum}></label>
<small>{'Dùng ít nhất 12 ký tự. Sau khi đăng ký, tài khoản cần quản trị viên duyệt.' if registering else 'Quên mật khẩu? Liên hệ quản trị viên ERP để đặt lại.'}</small>
<button>{'Gửi đăng ký' if registering else 'Đăng nhập'}</button></form><p>{alternate}</p>
</section></main></html>""", 'text/html', self.cookie('erp_login', nonce, 600))

    def show_account(self, db, user, csrf, message='', status=200, *, password_error=None, community_error='', draft=''):
        page = account_home(db, user, csrf, message=message, status=status, password_error=password_error,
                            community_error=community_error, draft=draft)
        self.send_content(status, workspace('account', 'Tài khoản', page, allowed_modules(user)), 'text/html')

    def show_account_members(self, db, user, csrf, message='', status=200, *, query=None,
                             mode='', selected_member='', draft=None):
        if user[1] != 'admin':
            self.send_error(403)
            return
        page = member_page(db, csrf, profile_fields=profile_inputs, modules_for=member_modules,
                           extra_permissions=EXTRA_PERMISSIONS, query=query, message=message, status=status,
                           mode=mode, selected_member=selected_member, draft=draft)
        self.send_content(status, workspace('account', 'Quản lý nhân sự', page, allowed_modules(user)), 'text/html')

    def account_delete(self, db, user, csrf, username, fields=None):
        if user[1] != 'admin':
            self.send_error(403)
            return
        try:
            error = ''
            if fields is not None:
                try:
                    view = account_removal.remove(db, user[0], fields)
                except ValueError as exc:
                    error = str(exc)
                else:
                    path = ACCESS_URL if view == 'locked' else DIRECTORY_URL
                    self.redirect(f'{path}?view={view}&deleted=1')
                    return
            page = account_removal.review_page(db, user[0], username, csrf, error)
        except (PermissionError, LookupError):
            self.send_error(404)
            return
        self.send_content(422 if error else 200, workspace('account', 'Xóa tài khoản', page, allowed_modules(user)), 'text/html')

    def show_account_access(self, db, user, csrf, *, view='active', query='', message='', status=200):
        if user[1] != 'admin':
            self.send_error(403)
            return
        page = account_access_page(db, user, csrf, view=view, query=query, message=message, status=status)
        self.send_content(status, workspace('account', 'Khóa tài khoản', page, allowed_modules(user)), 'text/html')

    def show_community(self, db, user, csrf, *, person=None, before=None, post_id=None, error='', draft='',
                       comment_draft=None):
        try:
            page = feed_markup(db, user[0], csrf, person=person, before=before, post_id=post_id, error=error,
                               draft=draft, comment_draft=comment_draft)
        except LookupError:
            self.send_error(404)
            return
        if not person and post_id is None:
            unread = chat_unread(db, user[0])
            message_link = f'<p><a href="{CHAT_URL}">Tin nhắn nội bộ{" · " + str(unread) + " cuộc trò chuyện có tin mới" if unread else ""}</a></p>'
            page = message_link + page
        title = 'Hồ sơ cá nhân' if person else COMMUNITY_NAME
        self.send_content(422 if error else 200, workspace('account', title, page,
                                                           allowed_modules(user)), 'text/html')

    def show_leave(self, db, user, csrf, *, error='', values=None):
        page = leave_page(db, user, csrf, error=error, values=values)
        self.send_content(422 if error else 200, workspace('account', 'Đơn nghỉ phép', page, allowed_modules(user)), 'text/html')

    def show_advances(self, db, user, csrf, *, error='', draft=None):
        allowed = allowed_modules(user)
        page = advance_page(db, advance_scope(user, allowed), csrf, error=error, draft=draft)
        self.send_content(422 if error else 200, workspace('account', 'Đề xuất ứng lương', page, allowed), 'text/html')

    def show_handover(self, db, user, csrf, identity, *, query='', values=None, error=''):
        if not is_ceo(user):
            self.send_error(403)
            return
        try:
            page = (handover_detail(db, identity, csrf, values=values, error=error) if identity else
                    handover_list(db, query))
        except LookupError:
            self.send_error(404)
            return
        self.send_content(422 if error else 200, workspace('crm', 'Phân công khách hàng', page,
                                                           allowed_modules(user)), 'text/html')

    def show_legal_documents(self, db, user, csrf, identity, number=None, extra=None, *, query=None, error='', values=None):
        allowed = allowed_modules(user)
        access = legal_access(user, allowed)
        if not access and identity and sop_training.assigned(db, user[0], pending=False, document=identity):
            access = LibraryAccess(user[0], frozenset(), False)
        if not access:
            self.send_error(403)
            return
        if number:
            document = legal_file(db, identity, number, access, extra)
            if document:
                name, data = document
                preview = (query or {}).get('preview')
                if preview == ['1']:
                    version, title = db.execute('SELECT v.version,coalesce(l.title,d.title) FROM legal_document_versions v '
                        'JOIN legal_documents d ON d.id=v.document LEFT JOIN legal_version_labels l ON l.revision=v.id WHERE v.id=? AND d.id=?',
                        (number, identity)).fetchone()
                    mime = inline_type(name, data, max_size=LARGE_FILE_LIMIT)
                    page = attachment_viewer(urlsplit(self.path).path, name, data, mime,
                        code=f'HS-{int(identity):06d}', file_kind=f'Tệp gốc · {name}', document_title=title, version=version,
                        back=f'{LEGAL_URL}/{identity}', back_label='Quay lại hồ sơ')
                    self.send_content(200, page, 'text/html', pdf_frame=mime == 'application/pdf')
                elif preview == ['inline']:
                    mime = inline_type(name, data, max_size=LARGE_FILE_LIMIT)
                    if mime:
                        self.send_content(200, data, mime, filename=name, inline=True)
                    else:
                        self.send_error(415)
                else:
                    self.send_attachment(db, document, f'{LEGAL_URL}/{identity}', allowed)
            else:
                self.send_error(404)
            return
        try:
            page = legal_page(db, identity, csrf, access, query, values=values, error=error)
        except LookupError:
            self.send_error(404)
            return
        if identity and not error:
            with db:
                read_expiry(db, access, identity)
        page, sources = drive_links.enable_viewers(page)
        if '<iframe class="vault-video"' in page:
            sources.append(YOUTUBE_PLAYER)
        self.send_content(422 if error else 200, workspace('legal-library', 'Thư viện hồ sơ doanh nghiệp',
                          '<div class="legal-library">' + page + '</div><script defer src="/legal-library.js"></script>', allowed),
                          'text/html', frame_sources=sources)

    def show_document_submission(self, db, user, csrf, identity=None, file_id=None, *, query=None, values=None, error=''):
        allowed = allowed_modules(user)
        access = legal_access(user, allowed)
        query = query or {}
        origin = ''
        if identity == 'new' and not file_id:
            from_sales = query.get('origin') == ['sales'] or (values and values.get('origin') == 'sales')
            if from_sales and 'sales' in allowed:
                origin = 'sales'
            if values is None:
                values = {'kind': query.get('kind', ['document'])[0]}
                reference = document_submissions.read_id(query.get('legal', [''])[0])
                if reference and reference in document_submissions.legal_choices(db, access):
                    values['legal'] = reference
                if query.get('sales_record'):
                    if origin != 'sales':
                        self.send_error(403)
                        return
                    record = db.execute('''SELECT title,description,due_date FROM work_records
                        WHERE id=? AND module='sales' AND kind='live' ''',
                        (document_submissions.read_id(query['sales_record'][0]),)).fetchone()
                    if record is None:
                        self.send_error(404)
                        return
                    title, description, due = record
                    values.update(title=title[:160], description=description, due=due or '')
            page = document_submission_views.new_page(db, user, csrf, values, access, origin=origin)
        elif identity:
            row = document_submissions.rows(db, user, identity).fetchone()
            if not row:
                self.send_error(404)
                return
            if file_id:
                document = document_submissions.file_data(db, row, file_id)
                if not document:
                    self.send_error(404)
                    return
                self.send_attachment(db, document, f'{document_submissions.URL}/{identity}', allowed)
                return
            page = document_submission_views.detail(db, user, row, csrf, access, values)
        else:
            page = document_submission_views.index(db, user, query.get('box', ['mine'])[0], access, query=query)
        if error:
            page = f'<p class="alert" role="alert">{escape(error)}</p>' + page
        self.send_content(422 if error else 200, workspace(origin or 'submissions', 'Trình hồ sơ', page, allowed), 'text/html')

    def post_document_submission(self, db, user, csrf, identity, fields, attachments):
        access = legal_access(user, allowed_modules(user))
        try:
            saved = document_submissions.save(db, user, None if identity == 'new' else identity, fields, attachments, access)
        except PermissionError:
            self.send_error(403)
        except LookupError:
            self.send_error(404)
        except ValueError as invalid:
            message = str(invalid)
            if attachments:
                message += ' Chọn lại các tệp mới trước khi lưu hoặc trình lại.'
            self.show_document_submission(db, user, csrf, identity, values=fields, error=message)
        else:
            self.redirect(f'{document_submissions.URL}/{saved}')

    def chat_library(self, db, user, csrf, path, *, fields=None, before=None):
        allowed = allowed_modules(user)
        try:
            if path == chat_storage.STORAGE:
                if not chat_storage.manages_storage(user):
                    raise PermissionError
                if fields is not None:
                    chat_storage.configure(db, user[0], fields)
                    self.redirect(path)
                    return
                page = chat_storage_views.storage_page(db, csrf)
            elif path == chat_storage.SAVED and fields is None:
                page = chat_storage_views.saved_page(db, user[0], before)
            elif match := chat_storage.ARCHIVE.fullmatch(path):
                department = self.workplace_scope(user, allowed)
                thread, message = map(int, match.groups())
                if fields is not None:
                    task = chat_storage.archive(db, user[0], department, thread, message, fields)
                    self.redirect(f'/workplace/{task}#discussion')
                    return
                page = chat_storage_views.archive_page(db, user[0], department, thread, message, csrf)
            else:
                raise LookupError
        except PermissionError:
            self.send_error(403)
        except LookupError:
            self.send_error(404)
        except ValueError as error:
            page = f'<p class="alert" role="alert">{escape(str(error))}</p><a href="{path}">Quay lại</a>'
            self.send_content(422, workspace('chat', 'Tin nhắn nội bộ', page, allowed), 'text/html')
        else:
            self.send_content(200, workspace('chat', 'Tin nhắn nội bộ', page, allowed), 'text/html')

    def show_chat(self, db, user, csrf, thread, identity=None, *, query='', before=None, error='',
                  values=None, refresh=False, since=''):
        if identity:
            document = chat_file(db, thread, identity, user[0])
            if document:
                self.send_content(200, document[1], 'application/octet-stream', filename=document[0])
            else:
                self.send_error(404)
            return
        try:
            allowed = allowed_modules(user)
            if refresh:
                if thread and not db.execute('SELECT 1 FROM community_thread_members WHERE thread=? AND username=?',
                                             (thread, user[0])).fetchone():
                    raise LookupError
                stamp = sync_stamp(db, user[0])
                if since == stamp:
                    self.send_content(204, b'', 'text/plain')
                    return
            page = chat_page(db, user[0], csrf, thread, query, before, error=error, values=values, refresh=refresh,
                             manage=chat_storage.manages_storage(user), can_archive=workplace_available(user, allowed))
            if refresh:
                page = f'<span hidden data-chat-sync="{stamp}"></span>' + page
        except LookupError:
            self.send_error(404)
            return
        if not refresh:
            page = workspace('chat', 'Tin nhắn nội bộ', page, allowed_modules(user))
        self.send_content(422 if error else 200, page, 'text/html')

    def do_GET(self):
        try:
            self.handle_get()
        except sqlite3.DataError:
            self.log_error('Storage read failed integrity checks')
            self.send_content(500, 'Không thể kiểm tra tính toàn vẹn của dữ liệu. Vui lòng báo quản trị viên.', 'text/plain')

    def handle_get(self):
        url = urlsplit(self.path)
        key = url.path.removeprefix('/module/')
        if not self.valid_host():
            self.send_error(403)
        elif url.path in ('/login', '/register'):
            registering = url.path == '/register'
            changed = not registering and parse_qs(url.query).get('password') == ['changed']
            self.show_login('Đã đổi mật khẩu. Đăng nhập lại bằng mật khẩu mới.' if changed else '', registering=registering)
        elif url.path in public_assets.ASSETS:
            public_assets.serve(self, url)
        else:
            token = self.cookie_value('erp_session')
            with closing(sqlite3.connect(self.server.database)) as db:
                user = session_user(db, token)
                if not user:
                    self.redirect('/login')
                elif url.path == '/account':
                    self.show_account(db, user, fingerprint(token))
                elif url.path == account_removal.URL:
                    self.account_delete(db, user, fingerprint(token), parse_qs(url.query).get('username', [''])[0])
                elif url.path == DIRECTORY_URL:
                    query = parse_qs(url.query)
                    saved = query.get('view') == ['active'] and query.get('saved') == ['1']
                    message = 'Đã lưu thông tin và quyền.' if saved else ''
                    if query.get('deleted') == ['1']:
                        message = 'Đã xóa vĩnh viễn tài khoản nhân viên.'
                    self.show_account_members(db, user, fingerprint(token), message, query=query)
                elif url.path == ACCESS_URL:
                    query = parse_qs(url.query)
                    self.show_account_access(db, user, fingerprint(token), view=query.get('view', ['active'])[0],
                                             message='Đã xóa vĩnh viễn tài khoản nhân viên.' if query.get('deleted') == ['1'] else '',
                                             query=query.get('q', [''])[0])
                elif image_route := re.fullmatch(r'/community/images/([0-9]{1,18})', url.path):
                    image = post_image(db, image_route[1])
                    if image:
                        self.send_content(200, attachment_store.load(db, image[1]), image[0])
                    else:
                        self.send_error(404)
                elif community_post := re.fullmatch(r'/community/posts/([1-9][0-9]{0,17})', url.path):
                    self.show_community(db, user, fingerprint(token), post_id=int(community_post[1]))
                elif url.path == '/community' or (profile := re.fullmatch(r'/people/([a-z0-9][a-z0-9_.-]{2,39})', url.path)):
                    before = parse_qs(url.query).get('before', [''])[0]
                    if before and not re.fullmatch(r'[0-9]{1,18}', before):
                        self.send_error(400)
                    else:
                        person = None if url.path == '/community' else profile[1]
                        self.show_community(db, user, fingerprint(token), person=person, before=int(before) if before else None)
                elif profile := re.fullmatch(r'/people/([a-z0-9][a-z0-9_.-]{2,39})/(avatar|cover)', url.path):
                    image = profile_image(db, *profile.groups())
                    if image:
                        self.send_content(200, attachment_store.load(db, image[1]), image[0])
                    else:
                        self.send_error(404)
                elif url.path == '/account/avatar':
                    avatar = db.execute('SELECT mime, image FROM account_avatars WHERE username = ?', (user[0],)).fetchone()
                    if avatar:
                        self.send_content(200, attachment_store.load(db, avatar[1]), avatar[0])
                    else:
                        self.send_error(404)
                elif url.path == '/module/design':
                    self.show_design(db, user, fingerprint(token))
                elif design_match := DESIGN_PATH.fullmatch(url.path):
                    self.show_design(db, user, fingerprint(token), *design_match.groups())
                elif url.path == ADVANCE_URL:
                    self.show_advances(db, user, fingerprint(token))
                elif url.path == '/leave':
                    self.show_leave(db, user, fingerprint(token))
                elif url.path == '/leave/schedule':
                    scope = leave_schedule_scope(user)
                    if scope is None:
                        self.send_error(403)
                    else:
                        query = parse_qs(url.query)
                        try:
                            page = leave_schedule(db, scope, query.get('date', [''])[0], query.get('department', [''])[0],
                                                  query.get('year', [''])[0], start=query.get('start', [''])[0],
                                                  end=query.get('end', [''])[0], employee=query.get('employee', [''])[0],
                                                  period=query.get('period', ['range'])[0], month=query.get('month', [''])[0],
                                                  pay_year=query.get('pay_year', [''])[0])
                            status = 200
                        except ValueError as error:
                            page = (f'<p class="alert" role="alert">{escape(str(error))}</p>'
                                    + leave_schedule(db, scope, '', ''))
                            status = 422
                        allowed = allowed_modules(user)
                        self.send_content(status, workspace('hr' if 'hr' in allowed else 'account',
                                          'Ai đang nghỉ phép', page, allowed), 'text/html')
                elif url.path in (ASSISTANT_URL, ASSISTANT_URL + '/google'):
                    allowed = allowed_modules(user)
                    if 'assistant' not in allowed:
                        self.send_error(403)
                    elif url.path.endswith('/google'):
                        send_search_frame(self)
                    elif parse_qs(url.query).get('panel') == ['1']:
                        panel = assistant_page(fingerprint(token), user, allowed, compact=True)
                        self.send_content(200, json.dumps({'html': panel}, ensure_ascii=False), 'application/json')
                    else:
                        page = assistant_page(fingerprint(token), user, allowed)
                        self.send_content(200, workspace('assistant', 'Trợ lý thông minh', page, allowed), 'text/html')
                elif url.path == '/departments':
                    self.send_content(200, department_directory(allowed_modules(user)), 'text/html')
                elif url.path == factory_controls.URL:
                    self.show_factory_controls(db, user, fingerprint(token), parse_qs(url.query))
                elif url.path == executive_reports.URL:
                    allowed = allowed_modules(user)
                    sections = executive_reports.sections_for(user, allowed)
                    query = parse_qs(url.query)
                    if query.get('view') == ['saved']:
                        if 'reports' not in allowed:
                            self.send_error(403)
                            return
                        page = module_page(db, 'reports', query.get('status', [''])[0], allowed,
                                           fingerprint(token), show_examples=False)
                        self.send_content(200, page, 'text/html')
                        return
                    section = query.get('section', [''])[0] or (sections[0] if sections else '')
                    if section == 'morning':
                        if not is_ceo(user):
                            self.send_error(403)
                            return
                        try:
                            with db:
                                db.execute('BEGIN')
                                page = ceo_brief.page(db,user,allowed,training.local_now(),query)
                        except PermissionError:
                            self.send_error(403)
                            return
                        self.send_content(200, workspace('executive-reports', ceo_brief.TITLE, page, allowed), 'text/html')
                        return
                    if section not in sections:
                        self.send_error(403)
                        return
                    try:
                        filters = executive_reports.selection(query, section)
                    except ValueError as invalid:
                        error = str(invalid)
                        filters = executive_reports.selection({}, section)
                    else:
                        error = ''
                    rows = executive_reports.entries_for(db, user, allowed, section, today())
                    saved = 'reports' in allowed and db.execute(
                        "SELECT 1 FROM work_records WHERE module='reports' AND kind<>'demo' LIMIT 1"
                    ).fetchone() is not None
                    page = executive_report_views.report_page(rows, sections, section, filters, query, error,
                                                              saved=saved, morning=is_ceo(user))
                    self.send_content(422 if error else 200, workspace('executive-reports', executive_reports.TITLE, page, allowed), 'text/html')
                elif url.path in ('/', '/reports/operations.csv'):
                    query = parse_qs(url.query)
                    scope = query.get('scope', [''])[0]
                    focus = query.get('focus', ['active'])[0]
                    allowed = allowed_modules(user)
                    if url.path == '/':
                        role = plan_read_role(user, allowed)
                        current = today()
                        entries = personal_actions(db, user, allowed)
                        due, pending = plan_counts(db, user[0], current)
                        shortcuts = f'<a class="dashboard-plan-link" href="{PERSONAL_PLAN_URL}"><strong>Kế hoạch của tôi</strong><span>{due} đến hạn hôm nay · {pending} lời mời đang chờ</span></a>'
                        if leave_schedule_scope(user) == '':
                            count = leave_today_count(db, current)
                            shortcuts += f'<a class="dashboard-plan-link" href="/leave/schedule"><strong>Nghỉ phép hôm nay</strong><span>{count} người nghỉ · Xem thống kê năm</span></a>'
                        if is_ceo(user):
                            shortcuts += f'<a class="dashboard-plan-link" href="{HANDOVER_URL}"><strong>Phân công khách hàng</strong></a>'
                        if factory_controls.scope(user,allowed)['tabs']:
                            shortcuts = ('<a class="dashboard-plan-link" href="/factory-controls"><strong>Kiểm soát vận hành</strong>'
                                         '<span>Lịch máy, hồ sơ và cảnh báo theo quyền</span></a>') + shortcuts
                        if legal_access(user, allowed):
                            shortcuts += f'<a class="dashboard-plan-link" href="{LEGAL_URL}"><strong>Thư viện hồ sơ doanh nghiệp</strong></a>'
                        if unread := chat_unread(db, user[0]):
                            shortcuts += f'<a class="dashboard-plan-link" href="{CHAT_URL}"><strong>Tin nhắn nội bộ</strong><span>{unread} cuộc trò chuyện có tin mới</span></a>'
                        training_scope = training.scope_for(user)
                        now = training.local_now()
                        can_create = role in ('planning_lead', 'admin')
                        company_plans = not role and company_plans_available(db)
                        if company_plans:
                            shortcuts += f'<a class="dashboard-plan-link" href="{PLAN_URL}"><strong>Kế hoạch sản xuất liên phòng</strong><span>Xem kế hoạch đã phát hành cho toàn công ty</span></a>'
                        if not scope and 'focus' not in query and query.get('view') != ['phong-ban']:
                            calendar = home_views.agenda(db, user, now, training_scope)
                            pipeline = home_pipeline(db, role, can_create=can_create)
                            sections = executive_reports.sections_for(user, allowed)
                            day = date.fromisoformat(current)
                            if sections and executive_reports.management(user):
                                board = priority_views.board(db, user, allowed_modules, assignment_scope(user, creating=True),
                                                             fingerprint(token), current, query)
                                content = home_views.executive_home(db, allowed, sections, entries, day, calendar,
                                                                    pipeline, shortcuts, board=board, morning=is_ceo(user))
                            else:
                                quality_risks = quality.risks(db) if quality.scope_for(user, allowed)['management'] else []
                                content = home_views.personal_home(user, entries, day, calendar, pipeline, shortcuts,
                                                                   production_risks(db, role, current), quality_risks)
                            content = storage_views.indicator(db, user) + daily_brief.launcher(fingerprint(token)) + content
                            home = workspace('home', 'Tổng quan điều hành', content, allowed,
                                             planning_navigation=can_create, executive_planning=role == 'management',
                                             assignment_navigation=workplace_available(user, allowed))
                            self.send_content(200, home, 'text/html')
                            return
                        calendar = training_ui.dashboard_calendar(db, training_scope, now)
                        panels = action_panel('personal-actions', 'Việc ưu tiên', entries[:5],
                                              'Không có hồ sơ hoặc công việc đang chờ bạn xử lý.') + shortcuts
                        if role:
                            panels += action_panel('production-risks', 'Nguy cơ ảnh hưởng tiến độ',
                                                   production_risks(db, role, current), 'Chưa có mốc hoặc phản hồi cần cảnh báo.')
                        if quality.scope_for(user, allowed)['management']:
                            risks = quality.risks(db)
                            if risks:
                                panels += action_panel('quality-risks', 'Lô cần chú ý', risks, '')
                        home = overview(db, allowed, scope, focus, decision_panels=panels,
                                        daily_cards=queue_summary(entries, current),
                                        training_panel=calendar,
                                        pipeline_panel=production_pipeline(db, role, can_create=can_create),
                                        planning_navigation=can_create, executive_planning=role == 'management')
                        self.send_content(200, home, 'text/html')
                    else:
                        report = operations_csv(db, GROUPS, MODULES, allowed, scope, focus)
                        self.send_content(200, report, 'text/csv', filename='bao-cao-van-hanh.csv')
                elif file := quality_incidents.FILE_ROUTE.fullmatch(url.path):
                    identity, file_id = map(int, file.groups())
                    attachment = None
                    if quality_incidents.rows(db, user, identity):
                        attachment = db.execute("""SELECT name,data FROM quality_incident_files
                            WHERE incident_id=? AND id=?""", (identity, file_id)).fetchone()
                    if attachment is None:
                        self.send_error(404)
                    else:
                        self.send_attachment(db, attachment, f'{quality_incidents.URL}/{identity}', allowed_modules(user))
                elif incident := quality_incidents.ROUTE.fullmatch(url.path):
                    self.show_quality_incident(db, user, fingerprint(token), incident[1], query=parse_qs(url.query))
                elif document := document_submissions.ROUTE.fullmatch(url.path):
                    self.show_document_submission(db, user, fingerprint(token), *document.groups(), query=parse_qs(url.query))
                elif url.path == LEGAL_URL + '/bundle':
                    query = parse_qs(url.query)
                    try:
                        with db:
                            db.execute('BEGIN')
                            packet = legal_bundle(db, legal_access(user, allowed_modules(user)), query.get('v', []),
                                                  query.get('customer', [''])[0], query.get('product', [''])[0])
                    except PermissionError:
                        self.send_error(403)
                    except ValueError as error:
                        self.show_legal_documents(db, user, fingerprint(token), None, query=query, error=str(error))
                    else:
                        self.send_content(200, packet, 'application/zip', filename='Ho-so-Life-Gift.zip')
                elif legal := LEGAL_PATH.fullmatch(url.path):
                    query = parse_qs(url.query)
                    self.show_legal_documents(db, user, fingerprint(token), *legal.groups(), query=query)
                elif url.path in (chat_storage.STORAGE, chat_storage.SAVED) or chat_storage.ARCHIVE.fullmatch(url.path):
                    self.chat_library(db, user, fingerprint(token), url.path,
                                      before=numeric_id(parse_qs(url.query).get('before', [''])[0]))
                elif chat := CHAT_PATH.fullmatch(url.path):
                    query = parse_qs(url.query)
                    self.show_chat(db, user, fingerprint(token), *chat.groups(), query=query.get('q', [''])[0][:160],
                                   before=numeric_id(query.get('before', [''])[0]), refresh=query.get('refresh') == ['1'],
                                   since=query.get('since', [''])[0])
                elif handover := re.fullmatch(HANDOVER_URL + r'(?:/([1-9][0-9]{0,17}))?', url.path):
                    query = parse_qs(url.query).get('q', [''])[0][:160]
                    self.show_handover(db, user, fingerprint(token), int(handover[1]) if handover[1] else None, query=query)
                elif customer_edit := CUSTOMER_EDIT_PATH.fullmatch(url.path):
                    self.show_customer_edit(db, allowed_modules(user), fingerprint(token), int(customer_edit[1]))
                elif intake := INTAKE_PATH.fullmatch(url.path):
                    self.show_research_intake(db, user, fingerprint(token), *intake.groups(), query=parse_qs(url.query))
                elif manufacturing_route := manufacturing.ROUTE.fullmatch(url.path):
                    self.show_manufacturing(db, user, fingerprint(token), manufacturing_route.groups(), query=parse_qs(url.query))
                elif training_route := training.ROUTE.fullmatch(url.path):
                    self.show_training(db, user, fingerprint(token), *training_route.groups(), query=parse_qs(url.query))
                elif url.path == '/crm':
                    allowed = allowed_modules(user)
                    if 'crm' not in allowed:
                        self.send_error(403)
                    else:
                        links = quote_role(user, allowed) in ('sales', 'admin')
                        filters = parse_qs(url.query)
                        query = filters.get('q', [''])[0][:160]
                        self.send_content(200, render(db, fingerprint(token), allowed=allowed, quotations=links,
                                                      customer_query=query, can_handover=is_ceo(user),
                                                      research_scope=intake_scope(user, allowed),
                                                      production_scope=manufacturing.scope_for(user, allowed), actor=user[0],
                                                      own_customers=filters.get('mine') == ['1'], legal_library=bool(legal_access(user, allowed))), 'text/html')
                elif meeting := MEETING_PATH.fullmatch(url.path):
                    query = parse_qs(url.query)
                    values = {key: query.get(key, [''])[0] for key in ('customer', 'opportunity', 'kind', 'scope')}
                    if meeting[1] == 'new' and values['opportunity'] and 'crm' in allowed_modules(user):
                        row = db.execute('SELECT customer_id FROM opportunities WHERE id=?', (values['opportunity'],)).fetchone()
                        if row:
                            values['customer'] = str(row[0])
                    self.show_meeting(db, user, fingerprint(token), meeting[1], values=values)
                elif url.path == customer_materials.URL:
                    self.customer_stock(db,user,fingerprint(token),customer=parse_qs(url.query).get('customer',[''])[0])
                elif material := MATERIAL_PATH.fullmatch(url.path):
                    query = parse_qs(url.query).get('q', [''])[0]
                    self.show_material(db, user, fingerprint(token), material[1], query=query)
                elif supplier := SUPPLIER_PATH.fullmatch(url.path):
                    query = parse_qs(url.query)
                    self.show_supplier(db, user, fingerprint(token), supplier[1], query=query.get('q', [''])[0],
                                       values={'budget': query.get('budget', [''])[0][:18]} if supplier[1] == 'new' else None)
                elif budget := BUDGET_PATH.fullmatch(url.path):
                    supplier_ref = numeric_id(parse_qs(url.query).get('supplier', [''])[0])
                    values = {'action': 'supplier', 'supplier_ref': str(supplier_ref)} if supplier_ref and budget[1] != 'new' else None
                    self.show_budget(db, user, fingerprint(token), budget[1], values=values)
                elif proof := re.fullmatch(r'/production-plans/([0-9]{1,18})/proof/([0-9]{1,18})', url.path):
                    allowed = allowed_modules(user)
                    role = plan_read_role(user, allowed)
                    if role and (role in (*PLAN_EDITORS, 'management', 'ra') or 'ra' in plan_delegated_teams(user)) and tracked_plan(db, proof[1], role):
                        file = db.execute('SELECT name,data FROM production_ra_files WHERE plan_id=? AND id=?', proof.groups()).fetchone()
                        if file:
                            self.send_attachment(db, file, f'{PLAN_URL}/{proof[1]}', allowed)
                            return
                    self.send_error(404)
                elif plan := PLAN_PATH.fullmatch(url.path):
                    query = parse_qs(url.query)
                    version = numeric_id(query.get('version', [''])[0])
                    filters = {key: query.get(key, [''])[0] for key in ('q', 'state', 'view', 'so_line')}
                    self.show_plan(db, user, fingerprint(token), plan[1], version=version, values=filters)
                elif url.path in ('/quotations', '/quotations/'):
                    self.show_quotation(db, user, fingerprint(token), None, query=parse_qs(url.query))
                elif draft := quotation_drafts.FILE_ROUTE.fullmatch(url.path):
                    allowed = allowed_modules(user)
                    attachment = (quotation_drafts.file_data(db, user[0], *draft.groups())
                                  if quote_role(user, allowed) in ('sales', 'admin') else None)
                    if attachment:
                        self.send_attachment(db, attachment, f'/quotations/new?draft={draft[1]}', allowed,
                                             max_size=quote_intake.REQUEST_FILE_LIMIT)
                    else:
                        self.send_error(404)
                elif url.path == quotation_briefs.CATALOG_URL:
                    if quote_role(user, allowed_modules(user)) in ('sales', 'admin'):
                        self.send_content(200, dumps(quotation_briefs.catalog(db)), 'application/json')
                    else:
                        self.send_error(403)
                elif url.path in (quote_demo.URL, quote_demo.PDF_URL):
                    self.quote_demo_page(db, user, fingerprint(token), step=parse_qs(url.query).get('step', [''])[0],
                                         pdf=url.path == quote_demo.PDF_URL)
                elif demo_file := quote_demo.FILE_ROUTE.fullmatch(url.path):
                    self.quote_demo_page(db, user, fingerprint(token), file_ordinal=int(demo_file[1] or '1'))
                elif url.path == quotation_costing.LIBRARY_URL:
                    selection = {key: values[0] for key, values in parse_qs(url.query).items()}
                    self.quote_cost_library(db, user, fingerprint(token), labor=selection.get('view') == 'labor',
                                            selection=selection)
                elif costing := quotation_costing.COSTING_ROUTE.fullmatch(url.path):
                    self.quote_costing(db, user, fingerprint(token), costing[1],
                                       catalog_only=parse_qs(url.query).get('catalog') == ['1'],
                                       fresh=parse_qs(url.query).get('fresh') == ['1'])
                elif approval := quotation_costing.PDF_ROUTE.fullmatch(url.path):
                    self.quote_approval_pdf(db, user, *approval.groups())
                elif files := QUOTE_EXTRA_FILE.fullmatch(url.path):
                    self.show_quotation(db, user, fingerprint(token), files[1], files[2], ordinal=files[3])
                elif finance := QUOTE_FINANCE_FILE.fullmatch(url.path):
                    self.show_quotation(db, user, fingerprint(token), finance[1], finance[3], finance_file=finance[2])
                elif signed := QUOTE_SIGNED_PATH.fullmatch(url.path):
                    self.show_quotation(db, user, fingerprint(token), signed[1], signed[2], signed_file=True)
                elif result := QUOTE_RESULT_PATH.fullmatch(url.path):
                    self.show_quotation(db, user, fingerprint(token), result[1], result[2], result_file=True)
                elif quotation := QUOTATION_PATH.fullmatch(url.path):
                    identity, file_id = quotation.groups()
                    values = {}
                    query = parse_qs(url.query)
                    if identity == 'new':
                        if file_id:
                            self.send_error(404)
                            return
                        customer = numeric_id(query.get('customer', [''])[0])
                        opportunity = numeric_id(query.get('opportunity', [''])[0])
                        draft = numeric_id(query.get('draft', [''])[0])
                        source = numeric_id(query.get('source', [''])[0])
                        if customer:
                            values['customer_id'] = str(customer)
                        if opportunity and quote_role(user, allowed_modules(user)) in ('sales', 'admin'):
                            row = db.execute('SELECT customer_id,product FROM opportunities WHERE id=?', (opportunity,)).fetchone()
                            if row:
                                values = dict(opportunity_id=str(opportunity), customer_id=str(row[0]), product=row[1])
                        if draft or source:
                            if quote_role(user, allowed_modules(user)) not in ('sales', 'admin'):
                                self.send_error(404)
                                return
                            try:
                                values = quotation_drafts.load(db, user[0], draft) if draft else repeat_fields(db, source, user)
                            except LookupError:
                                sent = quotation_drafts.submitted_quote(db, user[0], draft) if draft else None
                                if sent:
                                    self.redirect(f'/quotations/{sent[0]}?already_sent=1')
                                    return
                                self.send_error(404)
                                return
                    self.show_quotation(db, user, fingerprint(token), identity, file_id, values=values, query=query)
                elif url.path == delivery_requests.URL:
                    self.delivery_request(db, user, fingerprint(token), parse_qs(url.query).get('record', [''])[0])
                elif delivery := deliveries.ROUTE.fullmatch(url.path):
                    self.delivery_page(db, user, fingerprint(token), delivery)
                elif match := quality.ROUTE.fullmatch(url.path):
                    self.show_quality(db, user, fingerprint(token), *match.groups(), query=parse_qs(url.query))
                elif url.path == '/module/quality':
                    allowed = allowed_modules(user)
                    if 'qa' in allowed:
                        self.redirect('/module/qa')
                    elif 'qc' in allowed:
                        self.redirect('/module/qc')
                    else:
                        self.send_error(403)
                elif url.path == QC_URL:
                    selected = parse_qs(url.query).get('status', [''])[0]
                    self.show_qc(db, user, fingerprint(token), selected=selected)
                elif file := QC_FILE_PATH.fullmatch(url.path):
                    allowed = allowed_modules(user)
                    if 'qc' not in allowed:
                        self.send_error(403)
                        return
                    attachment = db.execute("""SELECT f.name,f.data,q.id FROM qc_files f
                                               LEFT JOIN quality_lots q ON q.qc_record_id=f.record_id WHERE f.id=?""",
                                            (file[1],)).fetchone()
                    if not attachment:
                        self.send_error(404)
                    elif attachment[2]:
                        if 'quality-lots' in allowed:
                            self.redirect(f'{quality.URL}/{attachment[2]}/files/{file[1]}?preview=1')
                        else:
                            self.send_error(403)
                    else:
                        self.send_content(200, attachment_store.load(db, attachment[1]), 'application/octet-stream', filename=attachment[0])
                elif file := RECORD_EXTRA_FILE.fullmatch(url.path):
                    module, identity, file_id = file.groups()
                    allowed = allowed_modules(user)
                    if not self.record_for(db, module, identity, allowed):
                        return
                    attachment = db.execute('''
                        SELECT f.name,f.data FROM work_update_files f
                        JOIN work_updates u ON u.id=f.update_id WHERE u.record_id=? AND f.id=?
                    ''', (identity, file_id)).fetchone()
                    if attachment:
                        self.send_attachment(db, attachment, f'/records/{module}/{identity}', allowed)
                    else:
                        self.send_error(404)
                elif match := RECORD_PATH.fullmatch(url.path):
                    module, identity, file_id = match.groups()
                    if module == 'qc' and identity and not file_id:
                        self.show_qc(db, user, fingerprint(token), identity)
                        return
                    allowed = allowed_modules(user)
                    record = self.record_for(db, module, identity, allowed)
                    if not record:
                        return
                    if file_id:
                        attachment = db.execute(
                            'SELECT file_name, file_data FROM work_updates WHERE id = ? AND record_id = ? AND file_data IS NOT NULL',
                            (file_id, identity),
                        ).fetchone()
                        if attachment:
                            self.send_attachment(db, attachment, f'/records/{module}/{identity}', allowed)
                        else:
                            self.send_error(404)
                    else:
                        csrf = fingerprint(token)
                        controls = ''
                        if module in PLANNING_RECORD_MODULES:
                            controls = planning_record_controls(module, record, csrf, can_edit_purchase(user), user[1] == 'admin')
                        if module=='rnd':
                            controls += research_reward_views.links(db,user,allowed,f'r{identity}')
                        self.send_content(200, record_page(db, module, record, csrf, allowed, controls=controls, user=user), 'text/html')
                elif file := WORKPLACE_FILE_PATH.fullmatch(url.path):
                    try:
                        department = self.workplace_scope(user, allowed_modules(user))
                    except PermissionError:
                        self.send_error(403)
                        return
                    if not task_list(db, department, file[1], actor=user[0]):
                        self.send_error(404)
                        return
                    if file[2]:
                        attachment = db.execute('''SELECT f.file_name,f.file_data FROM workplace_event_files f
                            JOIN workplace_events e ON e.id=f.event_id WHERE e.task_id=? AND f.id=?''', file.groups()).fetchone()
                    else:
                        attachment = db.execute('SELECT file_name,file_data FROM workplace_task_files WHERE task_id=?', (file[1],)).fetchone()
                    if attachment:
                        self.send_attachment(db, attachment, f'/workplace/{file[1]}', allowed_modules(user))
                    else:
                        self.send_error(404)
                elif url.path == '/notifications/count':
                    actor = user[0]
                    meeting_count, meeting_latest = db.execute("""
                        SELECT count(*),coalesce(max(id),0) FROM meeting_notifications WHERE recipient=? AND seen=0
                    """, (actor,)).fetchone()
                    try:
                        department = self.workplace_scope(user, allowed_modules(user))
                    except PermissionError:
                        task_count, task_latest = 0, 0
                    else:
                        task_count, task_latest = incoming_notice_summary(db, actor, department)
                    leave_count, leave_latest = leave_notice_summary(db, user)
                    allowed = allowed_modules(user)
                    advance_count, advance_latest = advance_notice_summary(db, advance_scope(user, allowed))
                    design_count, design_latest = design_notice_summary(db, design_scope(user, allowed))
                    payments = payment_notices(db, payment_scope(user, allowed))
                    handover_count, handover_latest = db.execute('''
                        SELECT count(*),coalesce(max(id),0) FROM customer_owner_events WHERE next_owner=? AND seen=0
                    ''', (actor,)).fetchone()
                    research_count, research_latest = research_notice_summary(db, actor) if 'rnd' in allowed else (0, 0)
                    if 'ra' in allowed:
                        ra_count, ra_latest = research_notice_summary(db, actor, 'ra')
                        research_count += ra_count
                        research_latest = max(research_latest, ra_latest)
                    procurement_count, procurement_latest = procurement_notice_summary(db, user)
                    intake_count, intake_latest = intake_notice_summary(db, intake_scope(user, allowed))
                    manufacturing_notices = list(manufacturing.order_notices(db, manufacturing.scope_for(user, allowed)))
                    quality_notices = list(quality.notices(db, quality.scope_for(user, allowed)))
                    training_count, training_latest = training.notice_summary(db, training.scope_for(user))
                    chat_count, chat_latest = chat_notice_summary(db, actor)
                    comment_count, comment_latest = comment_notice_summary(db, actor)
                    document_notices = document_submissions.notices(db, user)
                    incident_notices = quality_incidents.notices(db, user)
                    plan_alerts = production_plan_notices(db, actor, plan_role(user, allowed))
                    plan_collaboration_alerts = production_collaboration.notices(db, actor)
                    legal_notices = legal_expiry_notices(db, legal_access(user, allowed))
                    sop_due = sop_training.assigned(db, actor)
                    web_count, web_latest = web_lead_views.notice_summary(
                        db, web_leads.access(user, allowed), actor, web_lead_intake.clock())
                    unread = (web_count + len(sop_due) + len(legal_notices) + meeting_count + task_count + leave_count + advance_count + design_count + handover_count + research_count
                              + unread_invitations(db, actor) + procurement_count + intake_count + len(payments)
                              + len(manufacturing_notices) + len(quality_notices) + training_count + chat_count + len(plan_alerts)
                              + len(document_notices) + len(incident_notices) + comment_count + len(plan_collaboration_alerts))
                    payload = dict(unread=unread, sop_pending=len(sop_due), legal_expiry=len(legal_notices), customer_handover=handover_latest, research=research_latest,
                                   meeting=meeting_latest, task=task_latest, leave=leave_latest, leave_unread=leave_count,
                                   salary_advance=advance_latest, design=design_latest,
                                   procurement=procurement_latest, research_intake=intake_latest, supplier_payment=payments[0][0] if payments else 0,
                                   manufacturing=manufacturing_notices[0][0] if manufacturing_notices else 0, training=training_latest,
                                   quality=quality_notices[0][0] if quality_notices else 0,
                                   quality_incident=incident_notices[0][0] if incident_notices else 0,
                                   document_submission=document_notices[0][0] if document_notices else 0,
                                   chat=chat_latest, chat_unread=chat_count, community_comment=comment_latest,
                                   production_plan=plan_alerts[0][0] if plan_alerts else 0,
                                   plan_collaboration=plan_collaboration_alerts[0][0] if plan_collaboration_alerts else 0)
                    if web_latest:
                        payload['website_lead'] = web_latest
                    self.send_content(200, dumps(payload), 'application/json')
                elif url.path == '/notifications':
                    allowed = allowed_modules(user)
                    csrf = fingerprint(token)
                    tasks = ''
                    try:
                        department = self.workplace_scope(user, allowed)
                    except PermissionError:
                        pass
                    else:
                        tasks = task_inbox(db, user[0], department, csrf)
                    requests = ''.join(
                        f'<li><form method="post" action="/notifications"><input type="hidden" name="csrf" value="{csrf}">'
                        f'<input type="hidden" name="procurement_event" value="{event}">'
                        f'<button class="notice-open" name="action" value="open_procurement">{escape(title)}</button></form></li>'
                        for _, title, event in procurement_notices(db, user)
                    )
                    assignments = ''.join(
                        f'<li><form method="post" action="/notifications"><input type="hidden" name="csrf" value="{csrf}">'
                        f'<input type="hidden" name="research_event" value="{event}">'
                        f'<button class="notice-open" name="action" value="open_research">{escape(title)}</button></form></li>'
                        for event,title in (research_notices(db, user[0]) if 'rnd' in allowed else ())
                    )
                    research_inbox = f'<section class="panel"><h2>Hồ sơ nghiên cứu được giao</h2><ul>{assignments}</ul></section>' if assignments else ''
                    if 'ra' in allowed:
                        ra_notices = ''.join(
                            f'<li><form method="post" action="/notifications"><input type="hidden" name="csrf" value="{csrf}">'
                            f'<input type="hidden" name="research_event" value="{event}">'
                            f'<button class="notice-open" name="action" value="open_ra">{escape(title)}</button></form></li>'
                            for event, title in research_notices(db, user[0], 'ra'))
                        if ra_notices:
                            research_inbox += f'<section class="panel"><h2>Hồ sơ RA được giao</h2><ul>{ra_notices}</ul></section>'
                    request_inbox = f'<section class="panel"><h2>Đề xuất mua, sửa và chi trực tiếp</h2><ul>{requests}</ul></section>' if requests else ''
                    notices = (meeting_inbox(db, user[0], csrf)
                            + sop_training.inbox(db, user[0])
                            + expiry_panel(db, legal_access(user, allowed))
                            + document_submission_views.notice_panel(db, user, csrf)
                            + training_ui.notice_panel(db, training.scope_for(user), csrf)
                            + plan_invite_inbox(db, user[0], csrf) + tasks
                            + plan_notice_panel(production_plan_notices(db, user[0], plan_role(user, allowed)), csrf)
                            + collaboration_notice_panel(production_collaboration.notices(db, user[0]), csrf)
                            + design_notice_inbox(db, design_scope(user, allowed), csrf)
                            + advance_notice_inbox(db, advance_scope(user, allowed), csrf)
                            + payment_notice_panel(payment_notices(db, payment_scope(user, allowed)), csrf)
                            + intake_notice_panel(intake_notices(db, intake_scope(user, allowed)), csrf)
                            + manufacturing_ui.notice_panel(manufacturing.order_notices(db, manufacturing.scope_for(user, allowed)), csrf)
                            + quality_views.notice_panel(quality.notices(db, quality.scope_for(user, allowed)), csrf)
                            + quality_incident_views.notice_panel(quality_incidents.notices(db, user), csrf)
                            + web_lead_views.notifications(db, web_leads.access(user, allowed), user[0], web_lead_intake.clock())
                            + request_inbox + research_inbox + handover_notice_panel(db, user[0], csrf)
                            + leave_notice_inbox(db, user, csrf)
                            + comment_notice_inbox(db, user[0], csrf) + chat_notice_panel(db, user[0]))
                    attention = personal_actions(db, user, allowed)
                    action_list = action_panel('notifications-work', 'Cần xử lý', attention[:5],
                                               'Chưa có hồ sơ cần xử lý.')
                    clear = (f'<form method="post" action="/notifications"><input type="hidden" name="csrf" value="{csrf}">'
                             '<button name="action" value="read_all">Đánh dấu tất cả đã đọc</button></form>') if notices else ''
                    page = ('<header class="page-intro notice-heading"><h1>Thông báo</h1><div class="filters">'
                            f'<a href="{QUEUE_URL}#desk-queue">Bàn làm việc · {len(attention)} việc</a>'
                            '<button type="button" id="notification-sound" hidden aria-pressed="false">Âm báo</button>'
                            '<span id="notification-sound-status" role="status"></span></div></header>'
                            + action_list + '<section id="notification-updates" tabindex="-1" aria-labelledby="updates-heading">'
                            + '<div class="panel-heading"><h2 id="updates-heading">Tin cập nhật</h2>' + clear + '</div>'
                            + ('<p class="subtle">Đánh dấu đã đọc chỉ ẩn tin khỏi danh sách này. Tiến độ công việc giữ nguyên.</p>' if notices else '')
                            + (notices or '<p class="panel">Không có thông báo chưa đọc.</p>') + '</section>')
                    self.send_content(200, workspace('notifications', 'Thông báo', page, allowed), 'text/html')
                elif payment := PAYMENT_PATH.fullmatch(url.path):
                    self.show_payment(db, user, fingerprint(token), *payment.groups(), query=parse_qs(url.query))
                elif procurement := PROCUREMENT_PATH.fullmatch(url.path):
                    identity, event = procurement.groups()
                    if event:
                        row = procurement_row(db, identity)
                        file = db.execute('SELECT name,data FROM procurement_events WHERE request=? AND id=?', (identity,event)).fetchone()
                        if not row or not procurement_visible(user, row) or not file or not file[0]:
                            self.send_error(404)
                        else:
                            self.send_content(200, attachment_store.load(db, file[1]), 'application/octet-stream', filename=file[0])
                    else:
                        try:
                            self.show_procurement(db, user, fingerprint(token), identity, query=parse_qs(url.query))
                        except ValueError:
                            self.send_error(400)
                elif url.path == research_rewards.URL:
                    self.show_research_rewards(db, user, fingerprint(token), parse_qs(url.query))
                elif url.path == sales_rewards.URL:
                    self.show_rewards(db, user, fingerprint(token), parse_qs(url.query))
                elif url.path in (web_leads.URL, web_leads.URL + '/report'):
                    self.show_web_leads(db, user, fingerprint(token), parse_qs(url.query),
                                        report=url.path.endswith('/report'))
                elif url.path == sales_followup.URL:
                    self.show_followup(db, user, fingerprint(token), parse_qs(url.query))
                elif url.path == desk_revenue.URL:
                    self.show_revenue(db, user, fingerprint(token), saved=parse_qs(url.query).get('saved') == ['1'])
                elif url.path == QUEUE_URL:
                    self.show_work_desk(db, user, fingerprint(token), parse_qs(url.query))
                elif url.path == PERSONAL_PLAN_URL:
                    history = parse_qs(url.query).get('history') == ['1']
                    self.show_personal_plan(db, user, fingerprint(token), history=history)
                elif url.path == '/workplace/mine':
                    self.show_workplace(db, user, None, fingerprint(token), mine=True, query=parse_qs(url.query))
                elif url.path == '/workplace/sent':
                    self.show_workplace(db, user, None, fingerprint(token), sent=True, query=parse_qs(url.query))
                elif match := WORKPLACE_PATH.fullmatch(url.path):
                    self.show_workplace(db, user, match[1], fingerprint(token), query=parse_qs(url.query))
                elif url.path == '/module/orders' or ORDER_PATH.fullmatch(url.path):
                    match = ORDER_PATH.fullmatch(url.path)
                    query = parse_qs(url.query)
                    self.show_orders(db, user, match[1] if match else None, fingerprint(token),
                                     query.get('q', [''])[0], query.get('focus', ['all'])[0])
                elif image := re.fullmatch(r'/products/catalogue/([0-9]{1,10})/(thumb|page)\.jpg', url.path):
                    try:
                        content = product_catalogue.picture(db, allowed_modules(user), int(image[1]), image[2]=='page')
                    except PermissionError:
                        self.send_error(403)
                    else:
                        if content:
                            self.send_content(200, content, 'image/jpeg')
                        else:
                            self.send_error(404)
                elif url.path == '/module/products':
                    allowed = allowed_modules(user)
                    if 'products' not in allowed:
                        self.send_error(403)
                    else:
                        selected = parse_qs(url.query).get('sku', [''])[0]
                        search = parse_qs(url.query).get('search', [''])[0][:120]
                        self.show_products(db, selected[:10], allowed, fingerprint(token), search=search)
                elif url.path.startswith('/module/') and key in MODULES and key != 'crm':
                    allowed = allowed_modules(user)
                    if key not in allowed:
                        self.send_error(403)
                    else:
                        query = parse_qs(url.query)
                        if key == 'hr':
                            page = employee_directory(db, query.get('q', [''])[0], query.get('department', [''])[0],
                                                      allowed, leave_visible=leave_schedule_scope(user) is not None)
                        else:
                            page = module_page(db, key, query.get('status', [''])[0], allowed, fingerprint(token),
                                               quotation_role=quote_role(user, allowed), production_plan_role=plan_read_role(user, allowed),
                                               research=research_permissions(user, allowed),
                                               crm_research=can_open_intake(intake_scope(user, allowed)))
                        self.send_content(200, page, 'text/html')
                else:
                    self.send_error(404)

    def library_part(self, user, token):
        access = legal_access(user, allowed_modules(user))
        session = fingerprint(token)
        if (not access or 'company' not in access.sections or
                not secrets.compare_digest(self.headers.get('X-Library-CSRF','').encode(),session.encode())):
            self.send_error(403)
            return
        try:
            length = int(self.headers.get('Content-Length','0'))
            offset = int(self.headers.get('X-Upload-Offset','-1'))
            if not 0 < length <= library_uploads.PART_SIZE:
                raise ValueError
            data = self.rfile.read(length)
            if len(data) != length:
                raise ValueError
            self.server.library_transfers.append(user[0],session,self.headers.get('X-Upload-ID',''),offset,data)
        except ValueError:
            self.send_error(400)
            return
        except OSError:
            self.send_error(507)
            return
        self.send_content(200,'{}','application/json')

    def show_factory_controls(self, db, user, csrf, query, fields=None):
        allowed = allowed_modules(user)
        access = factory_controls.scope(user, allowed)
        error = ''
        try:
            if fields is not None:
                query = {'tab': [fields.get('tab','')]}
                try:
                    tab = factory_controls.save(db, access, fields)
                except ValueError as exc:
                    error = str(exc)
                else:
                    self.redirect(f'{factory_controls.URL}?tab={tab}&saved=1')
                    return
            page = factory_views.page(db, access, csrf, query, error, fields)
        except PermissionError:
            self.send_error(403)
            return
        self.send_content(422 if error else 200, workspace('factory-controls','Kiểm soát vận hành',page,allowed),'text/html')

    def do_POST(self):
        if not self.valid_host():
            self.send_error(403)
            return
        with closing(sqlite3.connect(self.server.database)) as db:
            db.execute('PRAGMA foreign_keys = ON')
            if self.path in (web_lead_intake.LEADS, web_lead_intake.CHECK):
                self.connection.settimeout(5)
                status, result = web_lead_intake.receive(db, self)
                self.send_content(status, dumps(result), 'application/json')
                return
            training_route = training.ROUTE.fullmatch(self.path)
            training_post = bool(training_route and training_route[1] and not training_route[2])
            document = document_submissions.ROUTE.fullmatch(self.path)
            document_post = bool(document and document[1] and not document[2])
            match = None if training_route else RECORD_PATH.fullmatch(self.path)
            quotation = QUOTATION_PATH.fullmatch(self.path)
            costing = quotation_costing.COSTING_ROUTE.fullmatch(self.path)
            cost_library = self.path == quotation_costing.LIBRARY_URL
            intake = INTAKE_PATH.fullmatch(self.path)
            intake_post = bool(intake and intake[1] and not intake[2])
            manufacturing_route = manufacturing.ROUTE.fullmatch(self.path)
            manufacturing_post = bool(manufacturing_route and manufacturing_route[2] and not manufacturing_route[3])
            incident = quality_incidents.ROUTE.fullmatch(self.path)
            incident_post = bool(incident and incident[1])
            quality_match = quality.ROUTE.fullmatch(self.path)
            delivery = deliveries.ROUTE.fullmatch(self.path)
            quality_post = bool(quality_match and quality_match[1] and not quality_match[2])
            design_match = DESIGN_PATH.fullmatch(self.path)
            legal = LEGAL_PATH.fullmatch(self.path)
            chat = CHAT_PATH.fullmatch(self.path)
            token = self.cookie_value('erp_session')
            user = session_user(db, token) if self.path != '/login' else None
            if self.path != '/login' and not user:
                self.send_error(403)
                return
            if self.path == library_uploads.URL:
                self.library_part(user, token)
                return
            importing = self.path == '/records/import-drive'
            if importing and user[1] != 'admin':
                self.send_error(403)
                return
            if quality_post and 'quality-lots' not in allowed_modules(user):
                self.send_error(403)
                return
            if match and (match[1] not in allowed_modules(user) or match[1] in ('crm', 'hr', 'products', 'orders', 'assistant') or match[3]):
                self.send_error(403)
                return
            try:
                record_batch = bool(match and match[1] in ('rnd', 'sales', 'ra'))
                incident_upload = incident_post and self.headers.get('Content-Type', '').startswith('multipart/form-data;')
                batch_upload = bool(legal) or incident_upload or training_post or document_post or intake_post or record_batch or bool(quotation and quotation[1] and not quotation[2])
                qc_upload = quality_post or bool(match and match[1] == 'qc' and not match[3])
                workplace = WORKPLACE_PATH.fullmatch(self.path)
                workplace_upload = WORKPLACE_UPLOAD_PATH.fullmatch(self.path)
                workplace_create = bool(workplace_upload and workplace_upload[1] == 'new')
                receiving = self.path == delivery_requests.URL
                procurement = PROCUREMENT_POST.fullmatch(self.path)
                payment = PAYMENT_POST.fullmatch(self.path)
                fields, attachment = self.read_form(importing or bool(delivery or PLAN_PATH.fullmatch(self.path)) or self.path == "/account/avatar" or bool(design_match and not design_match[2]) or bool(qc_upload or workplace_upload or procurement or payment or legal or chat or intake_post or
                    receiving or incident_upload or training_post or document_post or manufacturing_post or costing or cost_library or record_batch or (match and match[2]) or (quotation and quotation[1] and not quotation[2])
                ), max_fields=250 if self.path == web_leads.URL else 100 if self.path in ('/production-plans/new', '/account/members', '/account/approve',
                                                '/account/edit', PERMISSION_PREVIEW_URL)
                    else (training.FORM_FIELDS if training_post else manufacturing.FORM_FIELDS if manufacturing_post else 80 if workplace or procurement or workplace_create or receiving
                          else 60 if self.path == PERSONAL_PLAN_URL or chat else INTAKE_FORM_FIELDS if intake_post
                          else 170 if quotation and quotation[1] != 'new' else 40),
                    qc_upload=qc_upload,
                    text_limit=49152 if incident_post else 16384,
                    workplace_upload=bool(workplace_upload), batch_upload=batch_upload, legal_upload=bool(legal),
                    field_limits={'calculation': quotation_costing.MAX_INPUT} if costing
                    else {'quotation_products': quotation_products.MAX_INPUT} if quotation else None,
                    multipart_fields=training.FORM_FIELDS if training_post else manufacturing.FORM_FIELDS if manufacturing_post
                    else 80 if procurement or workplace_create or receiving else INTAKE_FORM_FIELDS if intake_post
                    else 170 if quotation and quotation[1] != 'new' else 36 if quotation or legal else 30 if document_post else 20)
            except ValueError:
                self.send_error(400)
                return
            submitted = fields.pop('csrf', '').encode()
            if self.path == '/login':
                nonce = self.cookie_value('erp_login')
                registering = fields.get('intent') == 'register'
                if not re.fullmatch(r'[A-Za-z0-9_-]{43}', nonce) or not secrets.compare_digest(submitted, nonce.encode()):
                    self.show_login('Biểu mẫu đã hết hạn hoặc trình duyệt chưa lưu cookie. Vui lòng nhập lại và gửi lại.', 422, registering=registering, values=fields)
                    return
                username, password = fields.get('username', ''), fields.get('password', '')
                if registering:
                    try:
                        add_user(db, username, password, active=False, profile=get_profile(fields), modules='')
                    except ValueError as error:
                        self.show_login(str(error), 422, registering=True, values=fields)
                    else:
                        self.show_login('Đã gửi đăng ký. Tài khoản đang chờ quản trị viên duyệt.', 201)
                    return
                try:
                    token = login(db, username, password)
                except sqlite3.OperationalError as error:
                    self.log_error('Login storage error: %s', getattr(error, 'sqlite_errorname', 'SQLite'))
                    self.show_login('Máy chủ chưa thể tạo phiên đăng nhập. Vui lòng báo quản trị viên kiểm tra dung lượng và cơ sở dữ liệu.', 503)
                    return
                except PendingApproval:
                    self.show_login('Tài khoản đang chờ quản trị viên duyệt.')
                    return
                if token:
                    self.redirect('/', self.cookie('erp_session', token, SESSION_SECONDS))
                else:
                    self.show_login('Tên đăng nhập hoặc mật khẩu chưa đúng.', 401)
                return
            csrf = fingerprint(token)
            if not user or not secrets.compare_digest(submitted, csrf.encode()):
                self.send_error(403)
                return
            if self.path == priority_alerts.ASSIGN_URL:
                try:
                    task = priority_alerts.assign(db, user, allowed_modules,
                                                  assignment_scope(user, creating=True), fields)
                except PermissionError:
                    self.send_error(403)
                except ValueError as error:
                    page = (f'<p class="alert" role="alert">{escape(str(error))}</p>'
                            '<a href="/#priority-list">Quay lại cảnh báo ưu tiên</a>')
                    self.send_content(422, workspace('home', 'Giao kiểm tra', page, allowed_modules(user)), 'text/html')
                else:
                    self.redirect(f'/workplace/{task}')
                return
            if self.path == sop_training.ACK:
                try:
                    doc = sop_training.confirm(db, user[0], fields)
                except PermissionError:
                    self.send_error(403)
                else:
                    self.redirect(f'{LEGAL_URL}/{doc}')
                return
            if self.path == factory_controls.URL:
                self.show_factory_controls(db, user, csrf, {}, fields)
                return
            if receiving:
                self.delivery_request(db, user, csrf, fields=fields, attachment=attachment)
                return
            if delivery:
                self.delivery_page(db, user, csrf, delivery, fields, attachment)
                return
            if self.path == chat_storage.STORAGE or chat_storage.ARCHIVE.fullmatch(self.path):
                self.chat_library(db, user, csrf, self.path, fields=fields)
                return
            if cost_library:
                self.quote_cost_library(db, user, csrf, fields, attachment)
                return
            if self.path == quote_demo.URL:
                self.quote_demo_page(db, user, csrf, fields=fields)
                return
            if costing:
                if attachment:
                    self.send_error(400)
                else:
                    self.quote_costing(db, user, csrf, costing[1], fields)
                return
            if self.path == research_rewards.URL:
                self.show_research_rewards(db,user,csrf,{},fields)
                return
            if self.path == sales_rewards.URL:
                self.show_rewards(db, user, csrf, {}, fields)
                return
            if self.path == daily_brief.URL:
                mode = fields.get('mode')
                if mode not in ('auto', 'manual'):
                    self.send_error(400)
                    return
                try:
                    content = daily_brief.open_for(db, user, allowed_modules(user), assignment_scope(user),
                                                   mode, daily_brief.clock())
                except PermissionError:
                    self.send_error(403)
                    return
                self.send_content(200 if content else 204, content, 'text/html')
                return
            if self.path == web_leads.URL:
                self.show_web_leads(db, user, csrf, {}, fields)
                return
            if self.path == sales_followup.URL:
                self.show_followup(db, user, csrf, {}, fields)
                return
            if self.path == desk_revenue.URL:
                self.show_revenue(db, user, csrf, fields=fields)
                return
            if self.path == QUEUE_URL:
                self.post_work_desk(db, user, csrf, fields)
                return
            if incident_post:
                self.post_quality_incident(db, user, csrf, incident[1], fields, attachment)
                return
            if self.path == '/notifications/quality-incident':
                event = numeric_id(fields.get('event', ''))
                with db:
                    opened = quality_incidents.mark_notices(db, user, int(event)) if event else None
                if opened:
                    self.redirect(f'{quality_incidents.URL}/{opened}')
                else:
                    self.send_error(404)
                return
            if document_post:
                self.post_document_submission(db, user, csrf, document[1], fields, attachment)
                return
            if manufacturing_post:
                self.post_manufacturing(db, user, csrf, manufacturing_route.groups(), fields, attachment)
                return
            if quality_post:
                self.post_quality(db, user, csrf, quality_match[1], fields, attachment)
                return
            if training_post:
                self.post_training(db, user, csrf, training_route[1], fields, attachment)
                return
            if self.path == ASSISTANT_URL:
                allowed = allowed_modules(user)
                if 'assistant' not in allowed:
                    self.send_error(403)
                    return
                try:
                    mode = fields.get('mode', 'erp')
                    if mode == 'check':
                        result = {'ok': True}
                    elif mode == 'erp':
                        result = {'parts': local_answer(db, user, allowed, fields)}
                    elif mode == 'ai':
                        result = {'parts': ask_assistant(fields)}
                    else:
                        raise ValueError('Chọn chế độ tra cứu hợp lệ.')
                    status = 200
                except ValueError as error:
                    result, status = {'error': str(error)}, 422
                except AssistantUnavailable as error:
                    result, status = {'error': str(error)}, 503
                self.send_content(status, dumps(result), 'application/json')
                return
            action = re.fullmatch(r'/community/(post|heart|unheart|delete|comment|comment_edit|comment_delete)', self.path)
            photo_post = self.path == '/account/avatar' and fields.get('image_kind') == 'post'
            if action or photo_post:
                embedded = fields.get('surface') == 'account'
                activity = 'post' if photo_post else action[1]
                comment_action = activity.startswith('comment')
                post = numeric_id(fields.get('post', ''))
                try:
                    update_feed(db, user[0], activity, fields, attachment)
                except ValueError as error:
                    draft = fields.get('body', '')[:POST_LIMIT]
                    if (comment_action or fields.get('surface') == 'post') and post:
                        self.show_community(db, user, csrf, post_id=int(post), error=str(error), comment_draft=fields)
                    elif embedded:
                        self.show_account(db, user, csrf, status=422, community_error=str(error), draft=draft)
                    else:
                        self.show_community(db, user, csrf, error=str(error), draft=draft)
                except PermissionError:
                    self.send_error(403)
                else:
                    if comment_action:
                        self.redirect(f'/community/posts/{post}#comments')
                        return
                    if fields.get('surface') == 'post' and activity in ('heart', 'unheart'):
                        self.redirect(f'/community/posts/{post}#post-{post}')
                        return
                    person = fields.get('person', '')
                    target = '/community'
                    if re.fullmatch(r'[a-z0-9][a-z0-9_.-]{2,39}', person):
                        target = f'/people/{person}'
                        before = numeric_id(fields.get('before', ''))
                        if before:
                            target += f'?before={before}'
                        if action and action[1] in ('heart', 'unheart'):
                            target += f'#post-{int(fields["post"])}'
                    self.redirect('/account#community' if embedded else target)
                return
            if self.path == '/account/avatar':
                save = save_cover if fields.get('image_kind') == 'cover' else save_avatar
                on_profile = fields.get('surface') == 'profile'
                try:
                    save(db, user[0], attachment)
                except ValueError as error:
                    if on_profile:
                        self.show_community(db, user, csrf, person=user[0], error=str(error))
                    else:
                        self.show_account(db, user, csrf, str(error), 422)
                else:
                    self.redirect(f'/people/{user[0]}' if on_profile else '/account')
                return
            if design_match and not design_match[2]:
                identity = design_match[1]
                allowed = allowed_modules(user)
                scope = design_scope(user, allowed)
                try:
                    if identity == 'new':
                        identity = create_design(db, user, allowed, scope, fields, attachment)
                    else:
                        update_design(db, scope, int(identity), fields, attachment)
                except PermissionError:
                    self.send_error(403)
                except ValueError as error:
                    self.show_design(db, user, csrf, identity, draft=fields, error=str(error))
                else:
                    self.redirect(f'{DESIGN_URL}/{identity}')
                return
            if self.path == ADVANCE_URL:
                try:
                    advance = save_advance(db, advance_scope(user, allowed_modules(user)), fields)
                except PermissionError:
                    self.send_error(403)
                except ValueError as error:
                    self.show_advances(db, user, csrf, error=str(error), draft=fields)
                else:
                    self.redirect(f'{ADVANCE_URL}#advance-{advance}')
                return
            if self.path == '/leave':
                try:
                    if fields.get('action') == 'apply':
                        submit_leave(db, user, fields)
                    else:
                        decide_leave(db, user, fields)
                except PermissionError:
                    self.send_error(403)
                except ValueError as error:
                    self.show_leave(db, user, csrf, error=str(error), values=fields)
                else:
                    self.redirect('/leave')
                return
            if self.path == '/quotations/finance-settings':
                if user[1] != 'admin':
                    self.send_error(403)
                    return
                if fields.get('enabled') not in ('0', '1'):
                    self.send_error(400)
                    return
                try:
                    set_finance_enabled(db, fields['enabled'] == '1')
                except ValueError as error:
                    self.show_quotation(db, user, csrf, None, error=str(error))
                else:
                    self.redirect('/quotations')
                return
            if quotation and quotation[1] and not quotation[2]:
                self.post_quotation(db, user, csrf, quotation[1], fields, attachment)
                return
            if self.path == customer_materials.URL:
                self.customer_stock(db,user,csrf,fields=fields)
                return
            if (material := MATERIAL_PATH.fullmatch(self.path)) and material[1]:
                self.post_material(db, user, csrf, material[1], fields)
                return
            if (supplier := SUPPLIER_PATH.fullmatch(self.path)) and supplier[1]:
                self.post_supplier(db, user, csrf, supplier[1], fields)
                return
            if (budget := BUDGET_PATH.fullmatch(self.path)) and budget[1]:
                self.post_budget(db, user, csrf, budget[1], fields)
                return
            if (plan := PLAN_PATH.fullmatch(self.path)) and plan[1]:
                self.post_plan(db, user, csrf, plan[1], fields, attachment)
                return
            if importing:
                try:
                    if not attachment or not attachment[0].lower().endswith('.json') or len(attachment[1]) > MAX_FILE:
                        raise ValueError('Chọn tệp dữ liệu JSON, tối đa 10 MB.')
                    try:
                        data = json.loads(attachment[1])
                    except (ValueError, RecursionError) as error:
                        raise ValueError('Không đọc được tệp dữ liệu JSON.') from error
                    counts = import_data(db, data)
                except ValueError as error:
                    self.show_account_members(db, user, csrf, str(error), 422, mode='import')
                    return
                self.show_account_members(db, user, csrf, (
                    f"Khách mới: {counts['customers']} · Dòng CRM đã lưu: {counts['sources']} · "
                    f"Mốc roadmap mới: {counts['roadmap']} · "
                    f"Dòng CRM đã nhập trước: {counts['duplicates']} · Cần đối chiếu trùng tên: {counts['conflicts']}"
                ), mode='import')
                return
            if (meeting := MEETING_PATH.fullmatch(self.path)) and meeting[1]:
                self.post_meeting(db, user, csrf, meeting[1], fields)
                return
            if self.path == '/notifications/design':
                event = numeric_id(fields.get('event', ''))
                identity = read_design_notices(db, design_scope(user, allowed_modules(user)), event) if event else None
                if identity:
                    self.redirect(f'{DESIGN_URL}/{identity}')
                else:
                    self.send_error(404)
                return
            if self.path == '/notifications/salary-advance':
                event = numeric_id(fields.get('event', ''))
                advance = read_advance_notices(db, advance_scope(user, allowed_modules(user)), event) if event else None
                if advance:
                    self.redirect(f'{ADVANCE_URL}#advance-{advance}')
                else:
                    self.send_error(404)
                return
            if self.path == '/notifications/leave':
                identity = numeric_id(fields.get('request_id', ''))
                if not identity or not read_leave_notices(db, user, identity, fields.get('stage', '')):
                    self.send_error(404)
                else:
                    self.redirect(f'/leave#leave-{identity}')
                return
            if self.path == '/notifications':
                if fields.get('action') == 'community_comment_open':
                    post = numeric_id(fields.get('community_post', ''))
                    with db:
                        if not post or not visible_post_author(db, int(post)):
                            self.send_error(404)
                            return
                        read_comment_notices(db, user[0], post_id=int(post))
                    self.redirect(f'/community/posts/{post}#comments')
                    return
                if fields.get('action') == 'open_personal_plan':
                    identity = numeric_id(fields.get('plan', ''))
                    with db:
                        invitation = db.execute("""UPDATE personal_plan_invites SET seen=1
                            WHERE plan=? AND username=? AND response='pending' AND EXISTS (
                                SELECT 1 FROM personal_plans p WHERE p.id=plan AND p.status='active'
                            )""", (identity, user[0])).rowcount if identity else 0
                    if invitation:
                        self.redirect(f'{PERSONAL_PLAN_URL}#personal-plan-{identity}')
                    else:
                        self.send_error(404)
                    return
                if fields.get('action') == 'open_production_plan':
                    event = numeric_id(fields.get('event', ''))
                    with db:
                        identity = read_production_plan_notices(db, user[0], plan_role(user, allowed_modules(user)), event) if event else None
                    if identity:
                        self.redirect(f'{PLAN_URL}/{identity}')
                    else:
                        self.send_error(404)
                    return
                if fields.get('action') == 'open_plan_collaboration':
                    event = numeric_id(fields.get('event', ''))
                    with db:
                        destination = production_collaboration.read_notices(db, user[0], event) if event else None
                    if destination:
                        identity, version, target = destination
                        self.redirect(f'{PLAN_URL}/{identity}?version={version}#{target}')
                    else:
                        self.send_error(404)
                    return
                if fields.get('action') == 'open_quality':
                    event = numeric_id(fields.get('quality_event', ''))
                    scope = quality.scope_for(user, allowed_modules(user))
                    with db:
                        identity = quality.mark_notices(db, scope, int(event)) if event else None
                    if identity:
                        self.redirect(f'{quality.URL}/{identity}')
                    else:
                        self.send_error(404)
                    return
                if fields.get('action') == 'open_manufacturing':
                    event = numeric_id(fields.get('manufacturing_event', ''))
                    scope = manufacturing.scope_for(user, allowed_modules(user))
                    identity = manufacturing.mark_order_notices(db, scope, int(event)) if event else None
                    if identity:
                        self.redirect(f'{manufacturing.ORDER_URL}/{identity}')
                    else:
                        self.send_error(404)
                    return
                if fields.get('action') == 'open_intake':
                    event = numeric_id(fields.get('intake_event', ''))
                    opened = read_intake_notice(db, intake_scope(user, allowed_modules(user)), event) if event else None
                    if opened:
                        self.redirect(f'{INTAKE_URL}/{opened}')
                    else:
                        self.send_error(404)
                    return
                if fields.get('action') in ('open_research', 'open_ra'):
                    module = 'ra' if fields['action'] == 'open_ra' else 'rnd'
                    if module not in allowed_modules(user):
                        self.send_error(403)
                        return
                    identity = open_research_notice(db, user[0], numeric_id(fields.get('research_event', '')), module)
                    if identity:
                        self.redirect(f'/records/{module}/{identity}')
                    else:
                        self.send_error(404)
                    return
                if fields.get('action') == 'open_document':
                    event = numeric_id(fields.get('document_event', ''))
                    opened = document_submissions.read_notices(db, user, int(event)) if event else None
                    if opened:
                        self.redirect(f'{document_submissions.URL}/{opened}')
                    else:
                        self.send_error(404)
                    return
                if fields.get('action') == 'open_handover':
                    event = numeric_id(fields.get('handover_event', ''))
                    with db:
                        item = db.execute('''
                            UPDATE customer_owner_events SET seen=1 WHERE id=? AND next_owner=?
                            RETURNING customer_id
                        ''', (event, user[0])).fetchone()
                    if not item:
                        self.send_error(404)
                    else:
                        target = f'/crm?q=KH-{item[0]:06d}#customer-list' if 'crm' in allowed_modules(user) else '/notifications'
                        self.redirect(target)
                    return
                if fields.get('action') == 'open_payment':
                    event = numeric_id(fields.get('payment_event', ''))
                    identity = read_payment_notices(db, payment_scope(user, allowed_modules(user)), event) if event else None
                    if identity:
                        self.redirect(f'{PAYMENT_URL}/{identity}')
                    else:
                        self.send_error(404)
                    return
                if fields.get('action') == 'open_procurement':
                    event = numeric_id(fields.get('procurement_event', ''))
                    identity = read_procurement_notices(db, user, event) if event else None
                    if identity:
                        self.redirect(f'{PROCUREMENT_URL}/{identity}')
                    else:
                        self.send_error(404)
                    return
                if fields.get('action') == 'read_all':
                    with db:
                        db.execute('UPDATE meeting_notifications SET seen=1 WHERE recipient=? AND seen=0', (user[0],))
                        db.execute('UPDATE training_notices SET seen=1 WHERE recipient=? AND seen=0', (user[0],))
                        read_expiry(db,legal_access(user, allowed_modules(user)))
                        read_all_chat(db, user[0])
                        read_comment_notices(db, user[0])
                        read_production_plan_notices(db, user[0], plan_role(user, allowed_modules(user)))
                        production_collaboration.read_notices(db, user[0])
                        try:
                            department = self.workplace_scope(user, allowed_modules(user))
                        except PermissionError:
                            pass
                        else:
                            mark_all_task_notices_read(db, user[0], department)
                        read_procurement_notices(db, user)
                        document_submissions.read_notices(db, user)
                        read_intake_notice(db, intake_scope(user, allowed_modules(user)))
                        manufacturing.mark_order_notices(db, manufacturing.scope_for(user, allowed_modules(user)))
                        quality.mark_notices(db, quality.scope_for(user, allowed_modules(user)))
                        quality_incidents.mark_notices(db, user)
                        db.execute('UPDATE personal_plan_invites SET seen=1 WHERE username=? AND seen=0', (user[0],))
                        db.execute('UPDATE customer_owner_events SET seen=1 WHERE next_owner=? AND seen=0', (user[0],))
                        read_payment_notices(db, payment_scope(user, allowed_modules(user)))
                        read_leave_notices(db, user)
                        read_advance_notices(db, advance_scope(user, allowed_modules(user)))
                        read_design_notices(db, design_scope(user, allowed_modules(user)))
                        db.execute('UPDATE research_assignments SET seen=1 WHERE recipient=? AND seen=0', (user[0],))
                    self.redirect('/notifications')
                    return
                try:
                    department = self.workplace_scope(user, allowed_modules(user))
                except PermissionError:
                    self.send_error(403)
                    return
                event = numeric_id(fields.get('event', ''))
                if event is None:
                    self.send_error(400)
                    return
                task = mark_notice_read(db, user[0], department, event)
                self.redirect(f'/workplace/{task}' if task and fields.get('action') == 'open' else '/notifications')
                return
            if intake_post:
                try:
                    saved = save_intake(db, intake_scope(user, allowed_modules(user)), None if intake[1] == 'new' else intake[1],
                                        fields, attachment, today())
                except PermissionError:
                    self.send_error(403)
                except ValueError as error:
                    self.show_research_intake(db, user, csrf, intake[1], values=fields, error=str(error))
                else:
                    self.redirect(f'{INTAKE_URL}/{saved}')
                return
            if self.path == '/records/rnd':
                allowed = allowed_modules(user)
                research = research_permissions(user, allowed)
                if fields.get('action') == 'research_request':
                    if 'request' not in research:
                        self.send_error(403)
                        return
                    try:
                        task = create_task(db, user[0], 'management', {**fields, 'department': 'rnd'}, attachment=attachment)
                    except ValueError as error:
                        page = module_page(db, 'rnd', '', allowed, csrf, str(error), research=research)
                        self.send_content(422, page, 'text/html')
                        return
                    if 'tasks' in allowed:
                        self.redirect(f'/workplace/{task}')
                    else:
                        page = module_page(db, 'rnd', '', allowed, csrf, research=research, request_created=True)
                        self.send_content(201, page, 'text/html')
                    return
                if 'plan' not in research:
                    self.send_error(403)
                    return
            if qc_upload:
                self.post_qc(db, user, csrf, match[2], fields, attachment)
                return
            if match:
                key, identity, _ = match.groups()
                allowed = allowed_modules(user)
                record = self.record_for(db, key, identity, allowed) if identity else None
                if identity and not record:
                    return
                planning_record = record and key in PLANNING_RECORD_MODULES
                controls = planning_record_controls(key, record, csrf, can_edit_purchase(user), user[1] == 'admin') if planning_record else ''
                action = fields.get('action')
                try:
                    if planning_record and action in ('edit_purchase', 'delete_purchase'):
                        if not (user[1] == 'admin' if action == 'delete_purchase' else can_edit_purchase(user)):
                            raise PermissionError
                        if action == 'delete_purchase' and fields.get('confirm_delete') != '1':
                            raise ValueError('Xác nhận trước khi xóa hồ sơ.')
                        change_planning_record(db, key, record[0], user[0], fields)
                        if action == 'delete_purchase':
                            self.redirect(f'/module/{key}')
                            return
                    elif record:
                        add_update(db, key, record[0], user[0], fields, attachment)
                    elif key == 'delivery' and workplace_available(user, allowed):
                        fields = fields | {'due': fields.get('due_date', ''), 'quantity': fields.get('extra_1', ''),
                                           'record': '', 'token': secrets.token_hex(16), 'department': 'planning'}
                        content = delivery_views.request_form(
                            db, user[0], assignment_scope(user, creating=True), csrf, fields,
                            'Kiểm tra lại thông tin và chọn nơi nhận để gửi yêu cầu.', '/module/delivery')
                        self.send_content(422, workspace(key, 'Yêu cầu giao nhận', content, allowed), 'text/html')
                        return
                    else:
                        identity = create_record(db, key, fields, author=user[0], attachment=attachment)
                except PermissionError:
                    self.send_error(403)
                    return
                except ValueError as error:
                    page = (record_page(db, key, record, csrf, allowed, str(error), controls=controls, user=user) if record else
                            module_page(db, key, '', allowed, csrf, str(error), research=research_permissions(user, allowed),
                                        values=fields, show_examples=key != 'reports'))
                    self.send_content(422, page, 'text/html')
                    return
                self.redirect(f'/records/{key}/{identity}')
                return
            if self.path in PRODUCT_ACTIONS:
                self.update_product(db, user, csrf, fields)
                return
            if payment:
                identity = payment[1]
                try:
                    saved = save_payment(db, payment_scope(user, allowed_modules(user)), None if identity == 'new' else identity,
                                         fields, attachment, today())
                except PermissionError:
                    self.send_error(403)
                except ValueError as error:
                    self.show_payment(db, user, csrf, identity, values=fields, error=str(error))
                else:
                    self.redirect(f'{PAYMENT_URL}/{saved}')
                return
            if procurement:
                identity = procurement[1]
                try:
                    saved = save_procurement(db, user, None if identity == 'new' else identity, fields, attachment)
                except PermissionError:
                    self.send_error(403)
                except ValueError as error:
                    if identity == 'new':
                        try:
                            procurement_id(fields.get('plan'))
                        except ValueError:
                            fields.pop('plan', None)
                    self.show_procurement(db, user, csrf, identity, values=fields, error=str(error))
                else:
                    self.redirect(f'{PROCUREMENT_URL}/{saved}')
                return
            if self.path == PERSONAL_PLAN_URL:
                try:
                    identity = save_personal_plan(db, user[0], fields)
                except ValueError as error:
                    self.show_personal_plan(db, user, csrf, str(error), values=fields)
                except PermissionError:
                    self.send_error(403)
                else:
                    finished = fields.get('action') in ('complete', 'close') or (
                        fields.get('action') == 'progress' and fields.get('progress') == '100'
                    )
                    history = '?history=1' if finished else ''
                    self.redirect(f'{PERSONAL_PLAN_URL}{history}#personal-plan-{identity}')
                return
            if workplace_upload:
                if workplace_create:
                    self.update_workplace(db, user, None, csrf, fields, attachments=attachment or ())
                    return
                if fields.get('action') not in ('comment', 'update', 'complete', 'forward', 'collaborator_update'):
                    self.send_error(400)
                    return
                self.update_workplace(db, user, workplace_upload[1], csrf, fields, attachments=attachment or ())
                return
            if workplace:
                self.update_workplace(db, user, workplace[1], csrf, fields)
                return
            if match := ORDER_PATH.fullmatch(self.path):
                self.update_order(db, user, match[1], csrf, fields)
                return
            if self.path == '/logout':
                logout(db, token)
                self.redirect('/login', self.cookie('erp_session', '', 0))
                return
            if self.path in ('/account/password', '/account/password/reset'):
                resetting = self.path.endswith('/reset')
                if resetting and user[1] != 'admin':
                    self.send_error(403)
                    return
                target = fields.get('username', '') if resetting else user[0]
                current = None if resetting else fields.get('current_password', '')
                try:
                    change_password(db, target, fields.get('new_password', ''), fields.get('confirm_password', ''),
                                    current_password=current)
                except ValueError as error:
                    if resetting:
                        self.show_account_members(db, user, csrf, str(error), 422, mode='reset', selected_member=target)
                    else:
                        self.show_account(db, user, csrf, str(error), 422, password_error=target)
                    return
                if resetting:
                    self.show_account_members(db, user, csrf, f'Đã đặt lại mật khẩu cho {target}.',
                                              mode='active', selected_member=target)
                else:
                    self.redirect('/login?password=changed', self.cookie('erp_session', '', 0))
                return
            if self.path == PERMISSION_PREVIEW_URL:
                if user[1] != 'admin':
                    self.send_error(403)
                    return
                department, position = fields.get('department', ''), fields.get('position', '').strip()
                if department not in DEPARTMENTS or len(position) > 120:
                    self.send_content(422, dumps({'error': 'Chọn phòng ban và nhập chức danh hợp lệ.'}), 'application/json')
                    return
                candidate = ('preview', 'member', member_permissions(fields), '', department, position)
                preview = permissions_preview(candidate, allowed_modules(candidate), assignment_scope(candidate))
                self.send_content(200, dumps(preview), 'application/json')
                return
            if self.path == account_removal.URL:
                self.account_delete(db, user, csrf, fields.get('username', ''), fields)
                return
            if self.path == ACCESS_URL:
                action = fields.get('action', '')
                view = 'locked' if action == 'restore' else 'active'
                try:
                    set_account_lock(db, user[0], fields.get('username', ''), action, fields.get('reason', ''))
                except PermissionError:
                    self.send_error(403)
                except ValueError as error:
                    self.show_account_access(db, user, csrf, view=view, message=str(error), status=422)
                else:
                    self.redirect(f'{ACCESS_URL}?view={"locked" if action == "lock" else "active"}')
                return
            if self.path in ('/account/members', '/account/approve', '/account/edit'):
                if user[1] != 'admin':
                    self.send_error(403)
                    return
                creating = self.path == '/account/members'
                approving = self.path == '/account/approve'
                target = fields.get('username', '')
                try:
                    profile = get_profile(fields)
                    modules = member_permissions(fields)
                    if creating:
                        add_user(db, target, fields.get('password', ''), profile=profile, modules=modules)
                        self.show_account_members(db, user, csrf, 'Đã tạo tài khoản thành viên.', 201, mode='active',
                                                  selected_member=target.strip().lower())
                    else:
                        update_member(db, target, profile, modules, approve=approving)
                        if approving:
                            self.show_account_members(db, user, csrf, 'Đã kích hoạt tài khoản thành viên.',
                                                      mode='active', selected_member=target)
                        else:
                            query = {'view': 'active', 'saved': '1'}
                            phrase = fields.get('return_q', '')[:120].strip()
                            division = fields.get('return_department', '')
                            if phrase:
                                query['q'] = phrase
                            if division in DEPARTMENTS:
                                query['department'] = division
                            self.redirect(f'{DIRECTORY_URL}?{urlencode(query)}')
                except ValueError as error:
                    mode = 'create' if creating else 'pending' if approving else 'active'
                    self.show_account_members(db, user, csrf, str(error), 422, mode=mode, selected_member=target,
                                              draft=fields)
                return
            if legal and not legal[2]:
                access = legal_access(user, allowed_modules(user))
                if not access or not access.sections:
                    self.send_error(403)
                    return
                identity = int(legal[1]) if legal[1] else None
                try:
                    uploads = nullcontext(attachment)
                    if 'upload_id' in fields:
                        if ('company' not in access.sections or fields.get('section') != 'company'
                                or fields.get('action') not in ('upload','revise') or any((attachment or {}).values())):
                            raise ValueError('Kiểm tra loại hồ sơ và tệp đã chọn.')
                        uploads = self.server.library_transfers.take(user[0],csrf,fields['upload_id'],fields.get('upload_files',''))
                    with uploads as files:
                        saved = save_legal_document(db, access, identity, fields, files)
                except PermissionError:
                    self.send_error(403)
                except LookupError:
                    self.send_error(404)
                except ValueError as error:
                    self.show_legal_documents(db, user, csrf, identity, error=str(error), values=fields)
                else:
                    target = f'{LEGAL_URL}/{saved}'
                    if fields.get('action') in ('correct_expiry', 'correct_title'):
                        field = 'title' if fields['action'] == 'correct_title' else 'expiry'
                        version = int(fields['version'])
                        target += f'?{field}_saved={version}#phien-ban-{version}'
                    self.redirect(target)
                return
            if chat and not chat[2]:
                try:
                    thread = change_chat(db, chat[1], user[0], fields, attachment)
                except LookupError:
                    self.send_error(404)
                except PermissionError:
                    self.send_error(403)
                except ValueError as error:
                    self.show_chat(db, user, csrf, chat[1], error=str(error), values=fields)
                else:
                    if fields.get('action') in CHAT_BACKGROUND_ACTIONS and fields.get('background') == '1':
                        self.send_content(204, b'', 'text/plain')
                    else:
                        self.redirect(f'{CHAT_URL}/{thread}')
                return
            if handover := re.fullmatch(HANDOVER_URL + r'/([1-9][0-9]{0,17})', self.path):
                if not is_ceo(user):
                    self.send_error(403)
                    return
                identity = int(handover[1])
                if fields.get('action') == 'preview':
                    self.show_handover(db, user, csrf, identity, values=fields)
                    return
                if fields.get('preview_owner') and fields['preview_owner'] != fields.get('owner'):
                    self.show_handover(db, user, csrf, identity, values=fields,
                                       error='Đã đổi người nhận. Xem lại ảnh hưởng trước khi lưu bàn giao.')
                    return
                try:
                    handover_customer(db, identity, user[0], fields)
                except LookupError:
                    self.send_error(404)
                except ValueError as error:
                    self.show_handover(db, user, csrf, identity, values=fields, error=str(error))
                else:
                    self.redirect(f'{HANDOVER_URL}/{identity}')
                return
            if customer_edit := CUSTOMER_EDIT_PATH.fullmatch(self.path):
                allowed = allowed_modules(user)
                if 'crm' not in allowed:
                    self.send_error(403)
                    return
                identity = int(customer_edit[1])
                try:
                    update_customer(db, identity, fields)
                except LookupError:
                    self.send_error(404)
                except ValueError as error:
                    self.show_customer_edit(db, allowed, csrf, identity, draft=fields, error=str(error))
                else:
                    self.redirect(f'/crm#customer-{identity}')
                return
            action = POST_ACTIONS.get(self.path)
            if action is None:
                self.send_error(404)
                return
            allowed = allowed_modules(user)
            if 'crm' not in allowed:
                self.send_error(403)
                return
            try:
                if self.path == '/opportunities/stage' and fields.get('stage') == 'quoted':
                    with db:
                        db.execute('BEGIN IMMEDIATE')
                        quote = db.execute('SELECT state FROM quotations WHERE opportunity_id=?', (fields.get('id', ''),)).fetchone()
                        if quote and quote[0] != 'sent':
                            raise ValueError('Mở yêu cầu báo giá để trình duyệt cuối và xác nhận đã gửi khách.')
                        action(db, fields)
                elif self.path == '/customers':
                    add_customer(db, fields, actor=user[0])
                else:
                    action(db, fields)
            except ValueError as error:
                self.send_content(422, render(db, csrf, str(error), allowed), 'text/html')
                return
        self.redirect('/crm' + ('#customers' if self.path == '/customers' else '#pipeline'))


def create_server(database, port):
    with closing(sqlite3.connect(database)) as db:
        initialize(db)
        initialize_auth(db)
        initialize_avatars(db)
        initialize_community(db)
        initialize_chat(db)
        initialize_legal_documents(db)
        initialize_leave(db)
        initialize_advances(db)
        initialize_records(db, MODULES)
        initialize_qc(db)
        initialize_products(db)
        initialize_workplace(db)
        priority_alerts.initialize(db)
        delivery_requests.initialize(db)
        work_desk.initialize_work_desk(db)
        desk_revenue.initialize(db)
        initialize_research_intakes(db)
        initialize_personal_plans(db)
        initialize_procurement(db)
        document_submissions.initialize(db)
        initialize_quotes(db)
        quote_demo.initialize(db)
        initialize_orders(db)
        initialize_plans(db)
        production_collaboration.initialize(db)
        manufacturing.initialize_manufacturing(db)
        so_tracking.initialize(db)
        sales_rewards.initialize(db)
        sales_followup.initialize(db)
        web_leads.initialize(db)
        daily_brief.initialize(db)
        operations_review.initialize(db)
        research_rewards.initialize(db)
        initialize_design(db)
        initialize_purchase_budgets(db)
        quality.initialize_quality(db)
        quality_incidents.initialize(db)
        factory_controls.initialize(db)
        initialize_supplier_payments(db)
        initialize_meetings(db)
        training.initialize_training(db)
        with db:
            attachment_store.initialize(db)
    server = ThreadingHTTPServer(('127.0.0.1', port), CRMHandler)
    server.database = database
    server.library_transfers = library_uploads.Transfers()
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
        stop_chat_worker = chat_storage.start_worker(server.database)
        try:
            server.serve_forever()
        finally:
            stop_chat_worker.set()
