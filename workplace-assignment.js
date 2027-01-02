const assignment = document.querySelector('details#assign-task');
if (assignment) {
  function openAssignmentFromLink() {
    if (window.location.hash === '#assign-task') assignment.open = true;
  }

  window.addEventListener('hashchange', openAssignmentFromLink);
  document.querySelectorAll('a[href="/workplace#assign-task"]').forEach(link => {
    link.addEventListener('click', event => {
      if (!event.altKey && !event.ctrlKey && !event.metaKey && !event.shiftKey) openAssignmentFromLink();
    });
  });
  openAssignmentFromLink();
}

document.querySelectorAll('select[data-assignee]').forEach(people => {
  const teams = people.form.elements.department;
  function update() {
    for (const option of people.options) {
      const available = !option.dataset.team || option.dataset.team === teams.value;
      option.disabled = !available;
      option.hidden = !available;
    }
    if (people.selectedOptions[0]?.disabled) people.value = '';
    people.disabled = !Array.from(people.options).some(option => option.value && !option.disabled);
    if (people.form.hasAttribute('data-named-scope')) {
      people.required = !people.disabled;
      people.closest('label').hidden = people.disabled;
    }
  }
  teams.addEventListener('change', update);
  window.addEventListener('pageshow', update);
  update();
});

document.querySelectorAll('[data-response-default]').forEach(response => {
  const due = response.form.elements.due;
  const suggested = response.dataset.responseDefault;
  const bounded = () => due.value && due.value >= response.min && due.value < suggested ? due.value : suggested;
  let automatic = response.value === bounded();
  function updateBounds() {
    response.max = due.value >= response.min ? due.value : '';
    if (automatic && response.value !== bounded()) {
      response.value = bounded();
      // erp-dates.js renders a separate dd/mm/yyyy field for this native input.
      response.dispatchEvent(new Event('change', {bubbles: true}));
    }
  }
  response.addEventListener('input', () => { automatic = false; });
  due.addEventListener('input', updateBounds);
  due.addEventListener('change', updateBounds);
  updateBounds();
});

document.querySelectorAll('[data-workplace-participants]').forEach(picker => {
  const form = picker.closest('form');
  const destination = form.elements.namedItem('department');
  const assignee = form.elements.namedItem('assignee');
  const people = Array.from(picker.querySelectorAll('[data-workplace-person]'));
  const search = picker.querySelector('input[type="search"]');
  const counter = picker.querySelector('[data-participant-count]');
  const error = picker.querySelector('[data-participant-error]');
  const choosingPrimary = picker.hasAttribute('data-require-primary');
  search.closest('label').hidden = false;

  function normalize(text) {
    return text.toLowerCase().normalize('NFD').replace(/\p{M}/gu, '').replaceAll('đ', 'd').trim();
  }

  function namedPrimary() {
    if (!choosingPrimary) return '';
    return destination.value.startsWith('person:') ? destination.value.replace(/^person:/, '') : assignee?.value || '';
  }

  function sync() {
    const name = namedPrimary();
    const query = normalize(search.value);
    let selected = 0;
    for (const person of people) {
      const isPrimary = person.dataset.workplacePerson === name;
      const searchText = normalize(person.textContent + ' ' + person.dataset.workplacePerson);
      for (const choice of person.querySelectorAll('input[type="checkbox"]')) {
        if (isPrimary) choice.checked = false;
        choice.disabled = isPrimary;
        if (choice.checked) selected += 1;
      }
      person.hidden = isPrimary || !searchText.includes(query);
    }
    counter.textContent = selected ? ' · ' + selected + ' đã chọn' : '';
    return selected;
  }

  search.addEventListener('input', sync);
  form.addEventListener('change', event => {
    if (event.target.matches('[data-workplace-person] input:checked')) {
      for (const choice of event.target.closest('[data-workplace-person]').querySelectorAll('input')) {
        if (choice !== event.target) choice.checked = false;
      }
    }
    error.hidden = true;
    sync();
  });
  form.addEventListener('submit', event => {
    const selected = sync();
    const message = selected > 30 ? 'Mỗi công việc có tối đa 30 người phối hợp và theo dõi.'
      : selected && choosingPrimary && !namedPrimary() ? 'Chọn người chịu trách nhiệm chính trước khi giao việc.' : '';
    if (message) {
      event.preventDefault();
      picker.open = true;
      error.hidden = false;
      error.textContent = message;
      picker.querySelector('summary').focus();
    }
  });
  sync();
});

// Reflect the same eligible options and participant roles that will be submitted.
document.querySelectorAll('.recipient-summary').forEach(summary => {
  const form = summary.closest('form');
  const {department, assignee, due, response_due: responseDue} = form.elements;
  function preview() {
    const direct = department.value.startsWith('person:') || (assignee?.value && !assignee.disabled);
    const target = assignee?.value && !assignee.disabled ? assignee : department;
    const roles = [...form.querySelectorAll('[data-workplace-person] input:checked:enabled')];
    const parts = [];
    if (target.value) {
      parts.push((direct ? 'Phụ trách · ' : 'Phòng tiếp nhận · ') + target.selectedOptions[0].textContent.trim());
    } else {
      parts.push('Chọn nơi nhận để gửi thông báo.');
    }
    const scope = form.dataset.namedScope;
    if (scope !== undefined && department.value && !direct) {
      if (scope === '*' || department.value === scope) {
        parts.push(!assignee || assignee.disabled
          ? 'Chưa có tài khoản đủ quyền nhận việc. Liên hệ quản trị viên để kiểm tra.'
          : 'Chọn một người chịu trách nhiệm chính.');
      } else {
        parts.push('Chờ phòng tiếp nhận và phân công. Theo dõi trong Việc tôi giao.');
      }
    } else if (roles.length && !direct) parts.push('Cần chọn người phụ trách chính khi có người tham gia.');
    for (const [role, label] of [['collaborator_', 'Phối hợp'], ['watcher_', 'Theo dõi']]) {
      const names = roles.filter(input => input.name.startsWith(role))
        .map(input => input.closest('[data-workplace-person]').querySelector('strong').textContent);
      if (names.length) parts.push(label + ' · ' + names.join(', '));
    }
    if (responseDue?.value) parts.push('Hạn phản hồi lần đầu · ' + responseDue.value.split('-').reverse().join('/'));
    if (due.value) parts.push('Hạn xử lý · ' + due.value.split('-').reverse().join('/'));
    summary.hidden = false;
    summary.textContent = parts.join('\n');
  }
  form.addEventListener('change', preview);
  due.addEventListener('input', preview);
  responseDue?.addEventListener('input', preview);
  window.addEventListener('pageshow', preview);
  preview();
});
