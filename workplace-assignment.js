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
