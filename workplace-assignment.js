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
  }
  teams.addEventListener('change', update);
  update();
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
