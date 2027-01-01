import json
import os
import re
from threading import BoundedSemaphore
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from assistant_products import product_answer
from auth import user_departments
from crm import search_text
from legal_documents import LEGAL_URL, legal_access, status, visible
from quotations import quote_role
import training


ASSISTANT_URL = '/module/assistant'
MAX_QUESTION = 1200
requests_in_progress = BoundedSemaphore(3)


class AssistantUnavailable(Exception):
    pass


def assistant_enabled():
    return bool(os.environ.get('OPENAI_API_KEY', '').strip())


def google_engine():
    value = os.environ.get('LG_GOOGLE_SEARCH_CX', '').strip()
    return value if re.fullmatch(r'[A-Za-z0-9_-]{4,64}(?::[A-Za-z0-9_-]{1,64})?', value) else ''


def assistant_page(csrf, user, allowed, *, compact=False):
    from home_chrome import home_icon

    suggestions = ['Lịch đào tạo sắp tới', 'Trình ký hồ sơ thế nào?', 'Cách xin nghỉ phép']
    if legal_access(user, allowed):
        suggestions.insert(0, 'Tìm chứng nhận GMP')
    if quote_role(user, allowed):
        suggestions.append('Tra cứu báo giá')
    if 'products' in allowed:
        suggestions.insert(0, 'Sản phẩm Life Gift')
    chips = ''.join(f'<button type="button" data-prompt>{prompt}</button>' for prompt in suggestions)
    ai = ('<label><input type="radio" name="mode" value="ai"><span>AI công ty</span></label>'
          if assistant_enabled() else '')
    inline_google = ' data-google-inline' if google_engine() else ''
    heading = 'h2' if compact else 'h1'
    controls = ("""<button type="button" id="assistant-expand" title="Phóng to" aria-label="Phóng to">⛶</button>
<button type="button" id="assistant-minimize" title="Thu nhỏ" aria-label="Thu nhỏ">−</button>""" if compact else '')
    chat = f"""<section class="assistant-chat" aria-label="Trợ lý thông minh">
<header class="assistant-head"><div>{home_icon('chat')}<{heading}>Trợ lý thông minh</{heading}></div>
<div><button type="button" id="assistant-clear">Xóa chat</button>{controls}</div></header>
<form method="post" action="{ASSISTANT_URL}" id="assistant-chat-form" autocomplete="off"{inline_google}>
<input type="hidden" name="csrf" value="{csrf}">
<fieldset class="assistant-modes" aria-label="Chọn nơi tra cứu">
<label><input type="radio" name="mode" value="erp" checked><span>Hỏi ERP</span></label>
<label><input type="radio" name="mode" value="google"><span>Google</span></label>{ai}</fieldset>
<div class="assistant-welcome" id="assistant-welcome">
<h2>Bạn cần tìm gì?</h2><p>Tra hướng dẫn, lịch học và tài liệu theo quyền của bạn.</p>
<div class="assistant-prompts">{chips}</div></div>
<div id="assistant-google" class="assistant-google" hidden></div>
<ol class="assistant-chat-log" id="assistant-log" aria-live="polite" aria-label="Cuộc trò chuyện"></ol>
<div class="assistant-compose">
<label for="assistant-question" id="assistant-label">Câu hỏi trong ERP</label>
<textarea id="assistant-question" name="question" rows="2" maxlength="{MAX_QUESTION}" required
aria-describedby="assistant-privacy" autocomplete="off" spellcheck="false" placeholder="Ví dụ, tìm lịch đào tạo hoặc cách trình ký…"></textarea>
<p id="assistant-privacy">Chỉ tra trong ERP. Đoạn chat tạm thời sẽ mất khi rời trang hoặc đổi chế độ.</p>
<div class="assistant-actions"><label class="quote-check" id="assistant-web" hidden><input type="checkbox" name="search" value="1"> Tra cứu web qua AI</label>
<button type="submit" id="assistant-send" disabled>Gửi câu hỏi</button></div>
<p id="assistant-status" role="status"></p></div></form>
<noscript>Bật JavaScript để sử dụng trợ lý.</noscript></section>"""
    return chat if compact else chat + '<script defer src="/assistant.js"></script>'


def local_answer(db, user, allowed, fields):
    """Only return links to ERP screens and records visible to this employee."""
    question = fields.get('question', '').strip()
    if not 1 <= len(question) <= MAX_QUESTION:
        raise ValueError(f'Nhập câu hỏi từ 1 đến {MAX_QUESTION} ký tự.')
    words = ' ' + ' '.join(re.findall(r'[a-z0-9]+', search_text(question))) + ' '

    def matches(*phrases):
        return any(f' {phrase} ' in words for phrase in phrases)

    def link(title, url):
        return {'title': title, 'url': url}

    def answer(text, *links):
        return [{'text': text, 'links': list(links)}]

    if matches('dao tao', 'lich hoc', 'bai giang', 'slide', 'khoa hoc'):
        sessions = training.upcoming_sessions(db, training.scope_for(user), training.local_now(), 4)
        links = [link(f"{row['start'][8:10]}/{row['start'][5:7]} {row['start'][11:16]} · {row['title']}",
                      f"{training.URL}/{row['id']}") for row in sessions]
        return answer('Các buổi đào tạo gần nhất bạn có quyền xem. Mở từng buổi để xem tài liệu và slide.'
                      if links else 'Chưa có buổi đào tạo sắp tới trong phạm vi của bạn.',
                      *links, link('Lịch đào tạo', training.URL))
    if matches('trinh ky', 'trinh ho so', 'trinh duyet', 'ky duyet', 'duyet ho so'):
        return answer('Chọn loại hồ sơ, nhập nội dung, chọn người duyệt và người ký. Kiểm tra tệp đính kèm trước khi trình.',
                      link('Trình hồ sơ mới', '/records/document-submissions/new'),
                      link('Hồ sơ đã trình', '/records/document-submissions'))
    if matches('nghi phep', 'xin nghi', 'don nghi', 'nghi nua ngay', 'nghi viec rieng'):
        return answer('Chọn loại nghỉ, ngày bắt đầu, ngày kết thúc và thời gian nghỉ. Kiểm tra số ngày trước khi gửi.',
                      link('Mở đơn nghỉ phép', '/leave'))
    if matches('mat khau', 'tai khoan'):
        return answer('Mở Cài đặt tài khoản, chọn Đổi mật khẩu. Chỉ nhập mật khẩu trong biểu mẫu đổi mật khẩu.',
                      link('Cài đặt tài khoản', '/account#account-settings'))
    if matches('thong bao'):
        return answer('Mở từng thông báo để xem hồ sơ liên quan.', link('Thông báo', '/notifications'))
    if matches('bao gia', 'gia gia cong', 'khvt', 'moq'):
        role = quote_role(user, allowed)
        if role in ('admin', 'sales'):
            return answer('Chọn khách từ CRM, nhập quy cách và cỡ lô cho từng sản phẩm. Kiểm tra bên cấp vật tư trước khi chuyển KHVT – Kho.',
                          link('Tạo yêu cầu báo giá', '/quotations/new'), link('Danh sách báo giá', '/quotations'))
        if role:
            return answer('Mở báo giá theo quyền của bạn. Để chỉnh giá từng lô, KHVT chọn Số lượng và điều kiện rồi mở Giá vật tư.',
                          link('Danh sách báo giá', '/quotations'))
    if 'tasks' in allowed and (user[1] == 'admin' or user_departments(user)) and matches('cong viec', 'viec duoc giao', 'giao viec', 'viec cua toi'):
        return answer('Xem người giao, hạn xử lý và cập nhật tiến độ trong từng công việc.',
                      link('Việc được giao', '/workplace/mine'), link('Bàn làm việc', '/workplace/queue'))
    if 'crm' in allowed and matches('crm', 'khach hang'):
        return answer('Tìm theo tên hoặc mã khách hàng trong CRM.', link('Quản lý khách hàng', '/crm'))
    if 'quality-incidents' in allowed and matches('su co', 'khieu nai', 'sai lech'):
        return answer('Mở hồ sơ chất lượng để ghi nhận nội dung và đính kèm bằng chứng.',
                      link('Sự cố và khiếu nại', '/records/quality-incidents'))

    product = product_answer(db, allowed, words)
    if product:
        return product

    access = legal_access(user, allowed)
    if access:
        aliases = {'hsnl': 'ho so nang luc', 'catalog': 'catalogue', 'gpkd': 'dang ky doanh nghiep'}
        terms = {term for term in words.split() if len(term) > 1}
        terms -= set('tim cho toi xin xem o dau co nao giup can tai lieu ho so chung nhan thu vien cong ty ve cua la gi'.split())
        terms = {aliases.get(term, term) for term in terms}
        links = []
        if 0 < len(terms) <= 10:
            for row in visible(db, access):
                if status(row) not in ('Đang sử dụng', 'Sắp hết hiệu lực'):
                    continue
                index = search_text(' '.join(row[k] or '' for k in ('title', 'category', 'reference')))
                if all(term in index for term in terms):
                    links.append(link(row['title'], f"{LEGAL_URL}/{row['document']}"))
                    if len(links) == 5:
                        break
        if links or matches('ho so', 'chung nhan', 'thu vien', 'catalogue', 'hsnl', 'gmp', 'iso', 'tai lieu'):
            return answer('Hồ sơ còn hiệu lực bạn có thể xem.' if links else 'Mở thư viện để lọc theo nhóm hoặc tìm bằng tên ngắn hơn.',
                          *links, link('Thư viện hồ sơ', LEGAL_URL))
    return answer('Chưa tìm thấy hướng dẫn phù hợp. Thử “nghỉ phép”, “trình ký” hoặc “lịch đào tạo”. '
                  'Để tra thông tin công khai, chọn Google và nhập từ khóa mới.')


def chat_input(fields):
    question = fields.get('question', '').strip()
    if not 1 <= len(question) <= MAX_QUESTION:
        raise ValueError(f'Nhập câu hỏi từ 1 đến {MAX_QUESTION} ký tự.')
    try:
        history = json.loads(fields.get('history', '[]'))
    except (ValueError, RecursionError):
        raise ValueError('Nội dung cuộc trò chuyện không hợp lệ.') from None
    if not isinstance(history, list) or len(history) > 6 or len(history) % 2:
        raise ValueError('Nội dung cuộc trò chuyện không hợp lệ.')
    messages = []
    for index, entry in enumerate(history):
        if not isinstance(entry, str) or len(entry) > 2400:
            raise ValueError('Nội dung cuộc trò chuyện không hợp lệ.')
        messages.append({'role': 'assistant' if index % 2 else 'user', 'content': entry})
    return messages + [{'role': 'user', 'content': question}]


def answer_parts(result):
    parts = []
    for message in result.get('output', []):
        if message.get('type') != 'message':
            continue
        for part in message.get('content', []):
            value = part.get('text') or part.get('refusal')
            if not isinstance(value, str) or not value.strip():
                continue
            citations = []
            for source in part.get('annotations', []):
                if source.get('type') != 'url_citation':
                    continue
                url, index = source.get('url'), source.get('end_index')
                if not isinstance(url, str) or type(index) is not int or not 0 <= index <= len(value):
                    continue
                try:
                    parsed = urlsplit(url)
                except ValueError:
                    continue
                if parsed.scheme in ('http', 'https') and parsed.hostname:
                    citations.append({'url': url, 'end': index, 'title': source.get('title') or parsed.hostname})
            parts.append({'text': value, 'citations': sorted(citations, key=lambda source: source['end'])})
    return parts


def ask_assistant(fields):
    messages = chat_input(fields)
    key = os.environ.get('OPENAI_API_KEY', '').strip()
    if not key:
        raise AssistantUnavailable('AI công ty chưa được kết nối. Hãy dùng Hỏi ERP hoặc Tìm trên Google.')
    payload = {
        'model': os.environ.get('OPENAI_ASSISTANT_MODEL', 'gpt-5-mini'),
        'instructions': ('Trả lời rõ ràng bằng ngôn ngữ của người hỏi. Khi tra cứu, ưu tiên nguồn chính thức. '
                         'Bạn chỉ có câu hỏi và thông tin công khai, không có quyền truy cập dữ liệu ERP.'),
        'input': messages,
        'store': False,
        'max_output_tokens': 2000,
        'reasoning': {'effort': 'low'},
    }
    if fields.get('search') == '1':
        payload.update(tools=[{'type': 'web_search', 'search_context_size': 'low'}], tool_choice='required', max_tool_calls=2)
    request = Request('https://api.openai.com/v1/responses', json.dumps(payload).encode(),
                      {'Authorization': f'Bearer {key}', 'Content-Type': 'application/json'})
    if not requests_in_progress.acquire(blocking=False):
        raise AssistantUnavailable('Trợ lý đang bận. Vui lòng thử lại sau.')
    try:
        with urlopen(request, timeout=24) as response:
            parts = answer_parts(json.load(response))
    except (OSError, ValueError):
        raise AssistantUnavailable('Chưa nhận được phản hồi từ OpenAI. Vui lòng thử lại.') from None
    finally:
        requests_in_progress.release()
    if not parts:
        raise AssistantUnavailable('Chưa có câu trả lời. Hãy thử hỏi ngắn hơn.')
    return parts
