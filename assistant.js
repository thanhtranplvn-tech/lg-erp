(() => {
  const form = document.querySelector('#assistant-chat-form');
  const log = document.querySelector('#assistant-log');
  const status = document.querySelector('#assistant-status');
  const welcome = document.querySelector('#assistant-welcome');
  const clear = document.querySelector('#assistant-clear');
  const send = document.querySelector('#assistant-send');
  const input = form.elements.question;
  const context = [];
  let pending;
  let sessionCheck = 0;

  function reset() {
    pending?.abort();
    pending = null;
    context.length = 0;
    log.replaceChildren();
    input.value = '';
    input.readOnly = false;
    send.disabled = false;
    status.textContent = '';
    form.elements.search.checked = false;
    welcome.hidden = form.elements.mode.value !== 'erp';
  }

  function setMode() {
    reset();
    const mode = form.elements.mode.value;
    const google = mode === 'google';
    const ai = mode === 'ai';
    document.querySelector('#assistant-web').hidden = !ai;
    document.querySelector('#assistant-label').textContent =
      google ? 'Từ khóa công khai' : ai ? 'Câu hỏi gửi OpenAI' : 'Câu hỏi trong ERP';
    document.querySelector('#assistant-privacy').textContent = google
      ? 'Mở Google trong tab mới. Từ khóa có thể lưu trong lịch sử Google và trình duyệt. Không nhập dữ liệu nội bộ.'
      : ai ? 'Câu hỏi và tối đa 3 lượt gần nhất ở chế độ này được gửi tới OpenAI. Chỉ nhập thông tin công khai.'
      : 'Chỉ tra trong ERP. Đoạn chat tạm thời sẽ mất khi rời trang hoặc đổi chế độ.';
    input.placeholder = google ? 'Nhập từ khóa tìm kiếm…' : ai ? 'Nhập câu hỏi về thông tin công khai…'
      : 'Ví dụ, tìm lịch đào tạo hoặc cách trình ký…';
    send.textContent = google ? 'Tìm trên Google ↗' : ai ? 'Gửi tới AI' : 'Gửi câu hỏi';
    clear.textContent = google ? 'Xóa từ khóa' : 'Xóa chat';
  }

  function addMessage(label, parts, mine = false) {
    const message = document.createElement('li');
    if (mine) message.className = 'assistant-mine';
    const heading = document.createElement('strong');
    heading.textContent = label;
    message.append(heading);
    let number = 0;
    for (const {text, citations = [], links = []} of parts) {
      const paragraph = document.createElement('p');
      const chars = Array.from(text);
      let position = 0;
      for (const source of citations) {
        const url = new URL(source.url);
        if (!['http:', 'https:'].includes(url.protocol)) continue;
        paragraph.append(chars.slice(position, source.end).join(''));
        const link = document.createElement('a');
        link.href = url.href;
        link.target = '_blank';
        link.rel = 'noopener noreferrer';
        link.textContent = ' [' + (++number) + ']';
        link.setAttribute('aria-label', source.title);
        paragraph.append(link);
        position = source.end;
      }
      paragraph.append(chars.slice(position).join(''));
      message.append(paragraph);
      for (const item of links) {
        const url = new URL(item.url, location.origin);
        if (url.origin !== location.origin) continue;
        const link = document.createElement('a');
        link.className = 'assistant-result';
        link.href = url.href;
        link.textContent = item.title + ' →';
        message.append(link);
      }
    }
    welcome.hidden = true;
    log.append(message);
    log.scrollTop = Math.min(log.scrollHeight, message.offsetTop);
  }

  function invalidate() {
    reset();
    form.hidden = true;
    clear.disabled = true;
    location.replace(form.action);
  }

  // Never restore an old conversation from a previous browser session or another ERP account.
  window.addEventListener('pagehide', () => {
    sessionCheck++;
    reset();
  });
  window.addEventListener('pageshow', event => {
    if (event.persisted) invalidate();
  });
  document.addEventListener('visibilitychange', async () => {
    const revision = ++sessionCheck;
    form.hidden = true;
    clear.disabled = true;
    if (document.hidden) return;
    try {
      const body = new URLSearchParams({csrf: form.elements.csrf.value, mode: 'check'});
      const response = await fetch(form.action, {method: 'POST', body, redirect: 'error'});
      const valid = response.ok && (await response.json()).ok;
      if (revision !== sessionCheck) return;
      if (!valid) return invalidate();
      form.hidden = false;
      clear.disabled = false;
    } catch {
      if (revision === sessionCheck) invalidate();
    }
  });

  form.addEventListener('change', event => {
    if (event.target.name === 'mode') {
      setMode();
      input.focus();
    }
  });
  clear.addEventListener('click', () => {
    reset();
    input.focus();
  });
  welcome.addEventListener('click', event => {
    const prompt = event.target.closest('[data-prompt]');
    if (!prompt || pending || form.elements.mode.value !== 'erp') return;
    input.value = prompt.textContent;
    form.requestSubmit();
  });
  input.addEventListener('keydown', event => {
    if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      form.requestSubmit();
    }
  });

  form.addEventListener('submit', async event => {
    event.preventDefault();
    const question = input.value.trim();
    if (!question || pending || form.hidden) return;
    const mode = form.elements.mode.value;
    if (mode === 'google') {
      const url = new URL('https://www.google.com/search');
      url.searchParams.set('q', question);
      window.open(url.href, '_blank', 'noopener,noreferrer');
      input.value = '';
      return;
    }

    const body = new URLSearchParams({csrf: form.elements.csrf.value, question, mode});
    if (mode === 'ai') {
      if (form.elements.search.checked) body.set('search', '1');
      const recent = context.slice(-6);
      body.set('history', JSON.stringify(recent));
      while (body.toString().length > 15000 && recent.length) {
        recent.splice(0, 2);
        body.set('history', JSON.stringify(recent));
      }
    }

    const request = new AbortController();
    pending = request;
    send.disabled = true;
    input.readOnly = true;
    status.textContent = 'Đang tìm câu trả lời…';
    try {
      const response = await fetch(form.action, {method: 'POST', body, signal: request.signal, redirect: 'error'});
      if (pending !== request) return;
      if (response.status === 403) return invalidate();
      const result = await response.json();
      if (pending !== request) return;
      if (!response.ok) {
        status.textContent = result.error || 'Chưa gửi được câu hỏi. Vui lòng thử lại.';
        return;
      }
      addMessage('Bạn', [{text: question}], true);
      addMessage(mode === 'ai' ? 'AI công ty' : 'Trợ lý ERP', result.parts);
      if (mode === 'ai') {
        context.push(question, Array.from(result.parts.map(part => part.text).join('\n')).slice(0, 2400).join(''));
        if (context.length > 6) context.splice(0, 2);
      }
      input.value = '';
      status.textContent = '';
    } catch {
      if (pending === request) status.textContent = 'Chưa nhận được phản hồi. Vui lòng thử lại.';
    } finally {
      if (pending === request) {
        pending = null;
        send.disabled = input.readOnly = false;
        input.focus({preventScroll: true});
      }
    }
  });
  form.elements.mode.value = 'erp';
  setMode();
})();
