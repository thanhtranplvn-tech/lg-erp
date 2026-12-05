(() => {
    const normalize = text => text.toLowerCase().normalize('NFD').replace(/\p{M}/gu, '').replaceAll('đ', 'd').trim();

    for (const picker of document.querySelectorAll('[data-training-audience]')) {
        const form = picker.closest('form');
        const department = form.elements.department;
        const search = picker.querySelector('[data-training-search]');
        const entireTeam = form.elements.entire_department;
        const companyChoice = form.elements.company_selected;
        const status = picker.querySelector('[data-training-status]');
        const empty = picker.querySelector('[data-training-empty]');
        const people = Array.from(picker.querySelectorAll('[data-training-person]'), option => ({
            option,
            input: option.querySelector('input'),
            observer: option.querySelector('[data-training-observer]'),
            teams: option.dataset.teams.split(','),
            words: normalize(`${option.querySelector('strong').textContent} ${option.dataset.username}`).split(/\s+/),
        }));
        search.closest('label').hidden = false;
        status.hidden = false;

        function sync() {
            const company = department.value === 'all';
            const choosing = !company || companyChoice.checked;
            const inviteTeam = !company && entireTeam.checked;
            companyChoice.closest('label').hidden = !company;
            companyChoice.disabled = !company;
            entireTeam.closest('label').hidden = company;
            entireTeam.disabled = company;
            picker.querySelector('[data-company-audience]').hidden = choosing;
            picker.querySelector('[data-training-choices]').hidden = !choosing;
            let selected = 0;
            let matches = 0;
            const terms = normalize(search.value.replaceAll('@', ' ')).split(/\s+/);
            for (const { option, input, observer, teams, words } of people) {
                const learner = company || teams.includes(department.value);
                const available = choosing && (learner || option.dataset.lead === '1') && !(learner && inviteTeam);
                input.name = `${learner ? 'attendee_' : 'guest_'}${option.dataset.username}`;
                input.disabled = !available;
                observer.hidden = learner;
                option.hidden = !available || !terms.every(term => words.some(word => word.startsWith(term)));
                if (!option.hidden) matches += 1;
                if (available && input.checked) selected += 1;
            }
            const summary = inviteTeam ? `Đã chọn cả phòng · ${selected} dự thính` : `Đã chọn ${selected} người`;
            if (status.textContent !== summary) status.textContent = summary;
            empty.hidden = matches > 0;
            empty.textContent = terms[0] ? 'Không tìm thấy người phù hợp.' : 'Không có thêm người để chọn.';
            return selected;
        }

        department.addEventListener('change', sync);
        picker.addEventListener('change', sync);
        search.addEventListener('input', sync);
        search.addEventListener('keydown', event => {
            if (event.key !== 'Enter' || event.isComposing) return;
            event.preventDefault();
            const matches = people.filter(({ option }) => !option.hidden);
            if (matches.length === 1) matches[0].input.click();
        });
        form.addEventListener('submit', event => {
            if (sync() > 300) {
                event.preventDefault();
                search.setCustomValidity('Chọn tối đa 300 người trong một lần mời riêng.');
                search.reportValidity();
                search.setCustomValidity('');
            }
        });
        sync();
    }
})();
