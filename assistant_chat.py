import json
import os
from threading import BoundedSemaphore
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


ASSISTANT_URL = '/module/assistant'
MAX_QUESTION = 1200
requests_in_progress = BoundedSemaphore(3)


class AssistantUnavailable(Exception):
    pass


def assistant_enabled():
    return bool(os.environ.get('OPENAI_API_KEY', '').strip())


def assistant_page(csrf):
    form = f"""<ol class="assistant-chat-log" id="assistant-log" aria-live="polite" aria-label="Cuộc trò chuyện"></ol>
<form method="post" action="{ASSISTANT_URL}" id="assistant-chat-form">
<input type="hidden" name="csrf" value="{csrf}">
<label>Câu hỏi<textarea name="question" rows="3" maxlength="{MAX_QUESTION}" required
aria-describedby="assistant-privacy" placeholder="Bạn muốn hỏi gì?"></textarea></label>
<p id="assistant-privacy" class="subtle">Câu hỏi được gửi đến OpenAI. Chỉ nhập thông tin có thể chia sẻ.</p>
<div class="assistant-actions"><label class="quote-check"><input type="checkbox" name="search" value="1"> Tra cứu web</label>
<button type="submit">Gửi câu hỏi</button></div>
<p id="assistant-status" role="status"></p></form><script defer src="/assistant.js"></script>""" if assistant_enabled() else (
        '<p>Chat trong ERP chưa được kết nối. Bạn có thể hỏi đáp và tra cứu trực tiếp trên ChatGPT.</p>'
    )
    return f"""<header class="page-intro"><h1>Trợ lý thông minh</h1>
<p>Hỏi đáp và tra cứu thông tin công khai.</p></header>
<section class="panel assistant-chat">{form}
<a href="https://chatgpt.com/" target="_blank" rel="noopener noreferrer">Mở ChatGPT ↗</a></section>"""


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
        raise AssistantUnavailable('Chat trong ERP chưa được kết nối. Bạn có thể mở ChatGPT để hỏi trực tiếp.')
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
