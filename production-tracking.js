(() => {
  const top = document.querySelector('.tracking-top-scroll');
  const viewport = document.querySelector('.tracking-scroll');
  if (top && viewport) {
    const table = viewport.querySelector('table');
    const update = () => {
      top.firstElementChild.style.width = `${table.scrollWidth}px`;
      top.hidden = viewport.scrollWidth <= viewport.clientWidth;
      if (!top.hidden) top.scrollLeft = viewport.scrollLeft;
    };
    top.addEventListener('scroll', () => {
      if (viewport.scrollLeft !== top.scrollLeft) viewport.scrollLeft = top.scrollLeft;
    });
    viewport.addEventListener('scroll', () => {
      if (!top.hidden && top.scrollLeft !== viewport.scrollLeft) top.scrollLeft = viewport.scrollLeft;
    });
    const observer = new ResizeObserver(update);
    observer.observe(table);
    observer.observe(viewport);
    update();
  }

  // Show the consequence of a proposed date before saving. These are advisory
  // checks only, so staff can still record a real delay or a historical plan.
  for (const notice of document.querySelectorAll('[data-schedule-check]')) {
    const form = notice.closest('form');
    const value = (key) => form.elements.namedItem(key)?.value || '';
    const closed = (key) => ['done', 'skip'].includes(value(key));
    const update = () => {
      const delivery = value('delivery') || notice.dataset.delivery;
      const response = value('response_due');
      const warnings = [];
      if (response && response < notice.dataset.scheduleCheck) {
        warnings.push('Hạn phản hồi đã qua. Rà lại trước khi trình duyệt.');
      }
      if (delivery) {
        const limit = delivery.split('-').reverse().join('/');
        if (value('result') === 'blocked' && value('expected') > delivery) {
          warnings.push('Ngày dự kiến xử lý sau ngày giao ' + limit + '. Báo KHVT để phối hợp.');
        }
        const conflict = [...form.querySelectorAll('input[name$="_expected_end"],input[name="expected_end"],input[name="finish"]')]
          .some(field => {
            const status = field.name === 'finish' ? 'manufacture_state' :
              field.name === 'expected_end' ? 'state' : field.name.replace(/_expected_end$/, '_state');
            return field.value > delivery && !closed(status);
          });
        if (conflict) warnings.push('Có công đoạn dự kiến xong sau ngày giao ' + limit + '. Kiểm tra lại lịch.');
      }
      const text = warnings.join(' ');
      if (notice.textContent !== text) notice.textContent = text;
      notice.hidden = !text;
    };
    form.addEventListener('change', update);
    form.addEventListener('input', update);
    if (form.closest('.planning-entry') || value('action') === 'revise') update();
  }

  const plan = document.querySelector('.plan-detail');
  if (!plan) return;

  for (const form of plan.querySelectorAll('[data-plan-collaboration-report] > form')) {
    const status = form.elements.status;
    const note = form.elements.note;
    const updateRequirement = () => { note.required = status.value === 'blocked'; };
    status.addEventListener('change', updateRequirement);
    updateRequirement();
  }

  const reveal = () => {
    const id = location.hash.slice(1);
    const target = document.getElementById(id);
    if (!target || !plan.contains(target)) return;

    for (let section = target; section !== plan; section = section.parentElement) {
      if (section instanceof HTMLDetailsElement) section.open = true;
    }

    const nested = id.startsWith('milestone-') ? target.querySelector('.plan-milestone') :
      id.startsWith('team-') ? target.querySelector('.plan-team-reply') :
      id === 'plan-actions' ? target.querySelector('.plan-action-forms > details:first-child') : null;
    if (nested) nested.open = true;
    if (id.startsWith('milestone-') || id.startsWith('team-')) {
      const report = target.querySelector('[data-plan-collaboration-report]');
      if (report) report.open = true;
    }
    target.scrollIntoView({ block: 'start' });
  };
  reveal();
  window.addEventListener('hashchange', reveal);
  plan.addEventListener('click', (event) => {
    const link = event.target.closest('a[href^="#"]');
    if (link && link.hash === location.hash) reveal();
  });
})();
