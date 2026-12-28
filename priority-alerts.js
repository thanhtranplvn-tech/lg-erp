// Keep the native disclosure usable on browsers without modal dialogs.
(() => {
  const panel = document.getElementById('priority-list');
  if (!panel) return;
  panel.querySelectorAll('.pa-form').forEach(form => {
    const {assignee, partner} = form.elements;
    if (!partner) return;
    function sync() {
      partner.disabled = !assignee.value;
      if (partner.disabled || partner.value === assignee.value) partner.value = '';
      for (const option of partner.options) {
        option.disabled = !!option.value && option.value === assignee.value;
      }
    }
    sync();
    assignee.addEventListener('change', sync);
  });
  if (!window.HTMLDialogElement || !HTMLDialogElement.prototype.showModal) return;
  const modal = document.createElement('dialog');
  modal.className = 'pa-modal';
  modal.setAttribute('aria-labelledby', 'pa-modal-title');
  const close = document.createElement('button');
  close.type = 'button';
  close.className = 'pa-close';
  close.setAttribute('aria-label', 'Đóng chi tiết cảnh báo');
  close.textContent = '×';
  close.addEventListener('click', () => modal.close());
  modal.append(close);
  panel.append(modal);
  panel.addEventListener('click', event => {
    const summary = event.target.closest('.pa-item > summary');
    if (!summary) return;
    event.preventDefault();
    const body = summary.nextElementSibling;
    const title = body.querySelector('h3');
    title.id = 'pa-modal-title';
    modal.append(body);
    modal.addEventListener('close', () => {
      title.removeAttribute('id');
      summary.after(body);
      summary.focus({preventScroll: true});
    }, {once:true});
    modal.showModal();
    modal.scrollTop = 0;
  });
})();
