(() => {
  const day = document.querySelector('.leave-day-filter');
  const pay = document.querySelector('.leave-pay-filter');
  const employee = pay.elements.employee;
  const all = employee.options[0];
  const appliedTeam = pay.elements.department.querySelector('option[selected]').value;
  const appliedEmployee = day.elements.employee.defaultValue;
  const notice = document.querySelector('.leave-filter-notice');
  const departments = [day.elements.department, pay.elements.department];
  const groups = new Map();
  for (const root of [employee, document.querySelector('#leave-other-teams').content]) {
    for (const group of root.querySelectorAll('optgroup')) groups.set(group.dataset.team, group);
  }
  const order = Array.from(departments[0].options, option => option.value).filter(Boolean);
  order.push(''); // Unassigned staff appear last when viewing all departments.

  function syncEmployee() {
    day.elements.employee.value = employee.value;
    const team = departments[1].value;
    for (const link of document.querySelectorAll('.leave-pay-modes a, .leave-pay-filter-actions a')) {
      const url = new URL(link.href);
      url.searchParams.set('department', team);
      url.searchParams.set('employee', employee.value);
      link.href = url.href;
    }
    const changed = team !== appliedTeam || employee.value !== appliedEmployee;
    notice.hidden = !changed;
    notice.textContent = changed ? 'Bấm “Lọc kỳ lương” để cập nhật kết quả bên dưới.' : '';
  }

  function selectTeam(team) {
    const previous = employee.value;
    for (const select of departments) select.value = team;
    const visible = (team ? [team] : order).map(key => groups.get(key)).filter(Boolean);
    all.textContent = visible.length ? 'Tất cả nhân viên' : 'Phòng chưa có nhân viên';
    employee.replaceChildren(all, ...visible);
    employee.value = previous;
    if (employee.selectedIndex < 0) employee.value = '';
    syncEmployee();
  }

  for (const select of departments) {
    select.addEventListener('change', () => selectTeam(select.value));
  }
  employee.addEventListener('change', syncEmployee);
})();
