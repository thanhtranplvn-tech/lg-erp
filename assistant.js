(() => {
  const dock = document.querySelector('#assistant-dock');
  const small = matchMedia('(max-width: 600px)');
  if (!dock) return startChat();
  const launcher = document.querySelector('#assistant-launcher');
  const quick = document.querySelector('#assistant-quick');
  const field = quick?.querySelector('input');
  let ask;
  let opener;
  let loading = false;

  function resize(expanded) {
    dock.classList.toggle('expanded', expanded);
    const button = dock.querySelector('#assistant-expand');
    button.title = expanded ? 'Khôi phục kích thước' : 'Phóng to';
    button.setAttribute('aria-label', button.title);
    button.textContent = expanded ? '⧉' : '⛶';
  }

  async function openChat(source) {
    if (loading) return;
    if (!dock.open) opener = source;
    if (!ask) {
      loading = true;
      source.setAttribute('aria-busy', 'true');
      try {
        const response = await fetch('/module/assistant?panel=1', {redirect: 'error'});
        if (!response.ok) throw new Error();
        const panel = await response.json();
        // Only server-rendered controls enter the dialog. Replies use text nodes.
        dock.innerHTML = panel.html;
        dock.querySelector('#assistant-minimize').onclick = () => dock.close();
        dock.querySelector('#assistant-expand').onclick = () => resize(!dock.classList.contains('expanded'));
        ask = startChat();
      } catch {
        window.alert('Chưa mở được trợ lý. Vui lòng kiểm tra kết nối và phiên đăng nhập rồi thử lại.');
        return;
      } finally {
        loading = false;
        source.removeAttribute('aria-busy');
      }
    }
    if (!dock.open) {
      if (small.matches) dock.showModal();
      else dock.show();
      launcher.setAttribute('aria-expanded', 'true');
      launcher.hidden = true;
    }
    if (ask(source === field ? field.value.trim() : '') && field) field.value = '';
  }

  dock.addEventListener('close', () => {
    launcher.hidden = false;
    launcher.setAttribute('aria-expanded', 'false');
    opener?.focus({preventScroll: true});
  });
  dock.addEventListener('keydown', event => {
    if (event.key === 'Escape') {
      event.preventDefault();
      dock.close();
    }
  });
  small.addEventListener('change', () => {
    if (dock.open) dock.close();
    if (ask) resize(false);
  });
  launcher.hidden = false;
  launcher.onclick = () => openChat(launcher);
  if (quick) {
    quick.hidden = false;
    quick.addEventListener('submit', event => {
      event.preventDefault();
      openChat(field);
    });
    window.addEventListener('pagehide', () => { field.value = ''; });
    document.addEventListener('visibilitychange', () => {
      if (document.hidden) field.value = '';
    });
  }

  function startChat() {
    const form = document.querySelector('#assistant-chat-form');
    const log = document.querySelector('#assistant-log');
    const status = document.querySelector('#assistant-status');
    const welcome = document.querySelector('#assistant-welcome');
    const clear = document.querySelector('#assistant-clear');
    const send = document.querySelector('#assistant-send');
    const input = form.elements.question;
    const results = document.querySelector('#assistant-google');
    const inline = form.hasAttribute('data-google-inline');
    const context = [];
    let pending;
    let googleReady;
    function clearGoogle() {
      if (googleReady) window.removeEventListener('message', googleReady);
      googleReady = null;
      results.replaceChildren();
    }
    let sessionCheck = 0;

    function reset() {
      pending?.abort();
      pending = null;
      context.length = 0;
      log.replaceChildren();
      clearGoogle();
      results.hidden = true;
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
      if (google) showGoogle();
      document.querySelector('#assistant-label').textContent =
        google ? 'Từ khóa công khai' : ai ? 'Câu hỏi gửi OpenAI' : 'Câu hỏi trong ERP';
      document.querySelector('#assistant-privacy').textContent = google
        ? (inline ? 'Chỉ gửi từ khóa công khai tới Google. Phạm vi tìm kiếm do công ty cấu hình.'
                  : 'Từ khóa chỉ gửi tới Google khi bạn bấm mở liên kết. Chỉ nhập thông tin công khai.')
        : ai ? 'Câu hỏi và tối đa 3 lượt gần nhất ở chế độ này được gửi tới OpenAI. Chỉ nhập thông tin công khai.'
        : 'Chỉ tra trong ERP. Đoạn chat tạm thời sẽ mất khi rời trang hoặc đổi chế độ.';
      input.placeholder = google ? 'Nhập từ khóa tìm kiếm…' : ai ? 'Nhập câu hỏi về thông tin công khai…'
        : 'Ví dụ, tìm lịch đào tạo hoặc cách trình ký…';
      send.textContent = google ? (inline ? 'Tìm trong khung' : 'Tạo liên kết Google') : ai ? 'Gửi tới AI' : 'Gửi câu hỏi';
      clear.textContent = google ? 'Xóa từ khóa' : 'Xóa chat';
    }

    function showGoogle(question = '') {
      clearGoogle();
      results.hidden = false;
      if (inline && question) {
        const frame = document.createElement('iframe');
        frame.title = 'Kết quả Google';
        frame.sandbox = 'allow-scripts allow-popups';
        frame.referrerPolicy = 'no-referrer';
        frame.src = '/module/assistant/google';
        // Only the isolated child may request the current public query. Never send chat or credentials.
        googleReady = event => {
          if (!frame.isConnected || event.source !== frame.contentWindow || event.origin !== 'null' ||
              event.data !== 'lg-search-ready') return;
          window.removeEventListener('message', googleReady);
          googleReady = null;
          event.source.postMessage({query: question}, '*');
        };
        window.addEventListener('message', googleReady);
        results.append(frame);
        return;
      }
      const title = document.createElement('strong');
      const tip = document.createElement('p');
      title.textContent = inline ? 'Tìm trong khung' : 'Chưa kết nối Google trong khung';
      tip.textContent = inline ? 'Nhập từ khóa để tìm trên các trang đã chọn.'
        : 'Bạn có thể tra tài liệu nội bộ ngay trong Hỏi ERP hoặc tạo liên kết để tự mở Google.';
      results.append(title, tip);
      if (!question) return;
      const url = new URL('https://www.google.com/search');
      url.searchParams.set('q', question);
      const link = document.createElement('a');
      link.className = 'assistant-result';
      link.href = url.href;
      link.rel = 'noreferrer noopener';
      link.textContent = 'Mở Google trong tab này →';
      tip.textContent = 'Hãy lưu việc đang làm trước khi rời ERP để tìm “' + question + '”.';
      results.append(link);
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
          if (dock) {
            link.target = '_blank';
            link.rel = 'noopener noreferrer';
          }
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
      if (dock) {
        sessionCheck++;
        document.removeEventListener('visibilitychange', checkSession);
        if (form.isConnected) {
          const notice = document.createElement('p');
          notice.textContent = 'Không xác minh được phiên. Hãy lưu công việc rồi tải lại trang để mở trợ lý.';
          form.replaceWith(notice);
        }
        return;
      }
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
    document.addEventListener('visibilitychange', checkSession);
    async function checkSession() {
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
    }

    form.addEventListener('change', event => {
      if (event.target.name === 'mode') {
        setMode();
        input.focus();
      }
    });
    clear.addEventListener('click', () => {
      setMode();
      input.focus();
    });
    welcome.addEventListener('click', event => {
      const prompt = event.target.closest('[data-prompt]');
      if (!prompt || pending || form.elements.mode.value !== 'erp') return;
      input.value = prompt.textContent;
      form.requestSubmit();
    });
    input.addEventListener('input', () => {
      if (form.elements.mode.value === 'google' && !inline && results.querySelector('a')) showGoogle();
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
        showGoogle(question);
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
          if (!dock || (dock.open && dock.contains(document.activeElement))) input.focus({preventScroll: true});
        }
      }
    });
    form.elements.mode.value = 'erp';
    setMode();
    return question => {
      if (form.hidden || pending) return false;
      if (question) {
        // The desk shortcut always searches ERP, regardless of the last selected mode.
        if (form.elements.mode.value !== 'erp') {
          form.elements.mode.value = 'erp';
          setMode();
        }
        input.value = question;
        form.requestSubmit();
        return true;
      }
      if (!small.matches) input.focus({preventScroll: true});
      return false;
    };
  }
})();
