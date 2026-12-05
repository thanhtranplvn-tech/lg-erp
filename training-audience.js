(() => {
    const normalize = text => text.toLowerCase().normalize('NFD').replace(/\p{M}/gu, '').replaceAll('đ', 'd').trim();

    for (const picker of document.querySelectorAll('[data-training-audience]')) {
        const form = picker.closest('form');
        const department = form.elements.department;
        const search = picker.querySelector('[data-training-search]');
        const entireTeam = form.elements.entire_department;
        const people = Array.from(picker.querySelectorAll('[data-training-person]'));
        search.closest('label').hidden = false;

        function sync() {
            const company = department.value === 'all';
            picker.querySelector('[data-company-audience]').hidden = !company;
            picker.querySelector('[data-department-audience]').hidden = company;
            entireTeam.disabled = company;
            let eligible = 0;
            let selected = 0;
            const query = normalize(search.value);
            for (const person of people) {
                const colleague = person.dataset.teams.split(',').includes(department.value);
                const attendee = person.dataset.trainingPerson === 'attendee_';
                const available = !company && (attendee ? colleague : !colleague);
                const choice = person.querySelector('input');
                choice.disabled = !available || (attendee && entireTeam.checked);
                person.hidden = !available || !normalize(person.textContent).includes(query);
                if (available && attendee) eligible += 1;
                if (!choice.disabled && choice.checked) selected += 1;
            }
            return selected + (entireTeam.checked && !company ? eligible : 0);
        }

        department.addEventListener('change', sync);
        entireTeam.addEventListener('change', sync);
        search.addEventListener('input', sync);
        form.addEventListener('submit', event => {
            if (sync() > 300 && !entireTeam.checked) {
                event.preventDefault();
                search.setCustomValidity('Chọn tối đa 300 người trong một lần mời riêng.');
                search.reportValidity();
                search.setCustomValidity('');
            }
        });
        sync();
    }
})();
