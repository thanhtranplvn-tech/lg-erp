(() => {
  const launcher = document.querySelector('.sd-launch');
  const dialog = document.getElementById('sd-dialog');
  if (!launcher || !dialog || !dialog.showModal || !window.fetch) return;

  const calendar = new Intl.DateTimeFormat('vi-VN', {timeZone: 'Asia/Ho_Chi_Minh'});
  let attemptedDay;
  let mode = '';
  let manualPending = false;
  let opener;
  let onBackdrop = false;

  function canOpen(manual) {
    if (document.hidden || !dialog.isConnected ||
        document.querySelector('dialog[open], [aria-modal="true"]:not([hidden]), .erp-home-drawer[open]')) return false;
    const active = document.activeElement;
    if (active?.isContentEditable || active?.matches('input, textarea, select, [role="textbox"]')) return false;
    return manual || (!location.hash && !location.search && (!active || active === document.body));
  }

  function message(text) {
    let notice = document.getElementById('sd-error');
    if (!notice) {
      notice = document.createElement('p');
      notice.id = 'sd-error';
      notice.setAttribute('role', 'alert');
      launcher.after(notice);
    }
    notice.textContent = text;
  }

  async function openBrief(manual) {
    if (!canOpen(manual)) return;
    if (mode) {
      if (manual && mode === 'auto') manualPending = true;
      return;
    }
    mode = manual ? 'manual' : 'auto';
    launcher.setAttribute('aria-busy', 'true');
    document.getElementById('sd-error')?.remove();
    try {
      const response = await fetch('/workplace/today', {
        method: 'POST', cache: 'no-store', credentials: 'same-origin', redirect: 'error',
        body: new URLSearchParams({csrf: launcher.dataset.csrf, mode}),
      });
      if (response.status === 204) {
        if (manual) message('Hôm nay chưa có gợi ý mới.');
        return;
      }
      if (response.status !== 200 || !response.headers.get('content-type')?.startsWith('text/html')) throw new Error();
      // Only the server-rendered dialog fragment belongs here, never a redirected sign-in page.
      const template = document.createElement('template');
      template.innerHTML = await response.text();
      const body = template.content.querySelector('.sd-body');
      if (!body || !template.content.querySelector('#sd-title') || !template.content.querySelector('[data-sd-close]')) {
        throw new Error();
      }
      // The user may have begun editing or opened another dialog while the request was in flight.
      if (manualPending || !canOpen(manual)) return;
      opener = manual ? launcher : document.activeElement;
      dialog.replaceChildren(template.content);
      dialog.showModal();
      if (body.scrollHeight > body.clientHeight) body.tabIndex = 0;
    } catch {
      if (!dialog.open) dialog.replaceChildren();
      if (manual) message('Chưa mở được gợi ý. Vui lòng kiểm tra kết nối và phiên đăng nhập rồi thử lại.');
    } finally {
      mode = '';
      launcher.removeAttribute('aria-busy');
      if (manualPending) {
        manualPending = false;
        openBrief(true);
      }
    }
  }

  function outside(event) {
    const box = dialog.getBoundingClientRect();
    return event.target === dialog && (event.clientX < box.left || event.clientX > box.right ||
      event.clientY < box.top || event.clientY > box.bottom);
  }

  dialog.addEventListener('pointerdown', event => { onBackdrop = outside(event); });
  dialog.addEventListener('click', event => {
    if (event.target.closest('[data-sd-close]') || (onBackdrop && outside(event))) {
      dialog.close();
    } else if (event.target.closest('a[href]') && !(event.ctrlKey || event.metaKey || event.shiftKey || event.altKey)) {
      // A work desk anchor may stay on this page. Allow it to receive focus after the dialog closes.
      opener = null;
      dialog.close();
    }
    onBackdrop = false;
  });
  // Native Escape, close buttons and backdrop all use the same cleanup.
  dialog.addEventListener('close', () => {
    dialog.replaceChildren();
    if (opener?.isConnected && opener !== document.body) opener.focus({preventScroll: true});
    opener = null;
  });

  function auto() {
    if (document.hidden) return;
    const day = calendar.format(new Date());
    if (attemptedDay === day) return;
    attemptedDay = day;
    openBrief(false);
  }

  function start() {
    document.addEventListener('visibilitychange', auto);
    auto();
  }

  launcher.hidden = false;
  launcher.addEventListener('click', () => {
    attemptedDay = calendar.format(new Date());
    openBrief(true);
  });
  if (document.readyState === 'complete') start();
  else window.addEventListener('load', start, {once: true});
})();
