(() => {
    document.querySelectorAll('[data-fill-month]').forEach(button => {
        button.addEventListener('click', () => {
            const field = button.form.elements.namedItem('actual_' + button.dataset.fillMonth);
            field.value = button.dataset.net;
            button.form.elements.confirm.checked = false;
            field.focus();
        });
    });
    const form = document.querySelector('[data-statement]');
    if (form) {
        const picker = form.querySelector('[data-import-statement]');
        const note = form.querySelector('[data-import-note]');
        picker.addEventListener('change', async () => {
            const file = picker.files[0];
            form.elements.confirm.checked = false;
            if (!file) return;
            try {
                if (file.size > 4096) throw new Error();
                const data = JSON.parse(await file.text());
                if (picker.files[0] !== file) return;
                const valid = n => Number.isSafeInteger(n) && n >= 0 && n <= 999999999999999;
                if (data.type !== 'LG-B02-10' || !valid(data.net) || !valid(data.prior) ||
                    ![...form.elements.period.options].some(o => o.value && o.value === data.period)) {
                    throw new Error();
                }
                form.elements.period.value = data.period;
                form.elements.net.value = data.net.toLocaleString('vi-VN');
                form.elements.prior.value = data.prior.toLocaleString('vi-VN');
                note.textContent = 'Đã điền số liệu. Kiểm tra kỳ và số tiền trước khi công bố.';
            } catch {
                form.elements.period.value = form.elements.net.value = form.elements.prior.value = '';
                note.textContent = 'Không đọc được tệp B02-DN đã trích xuất. Kiểm tra lại hoặc nhập mã 10.';
            }
        });
    }
    const screen = document.querySelector('[data-trend]');
    if (!screen) return;
    const score = screen.querySelector('.trend-score');
    const months = screen.querySelector('.trend-months');
    months.addEventListener('click', event => {
        const button = event.target.closest('button');
        if (!button) return;
        const index = [...months.children].indexOf(button);
        for (const item of months.querySelectorAll('button')) {
            item.setAttribute('aria-pressed', String(item === button));
        }
        for (const dot of screen.querySelectorAll('[data-point]')) {
            dot.classList.toggle('chosen', Number(dot.dataset.point) === index);
        }
        score.querySelector('[data-label]').textContent = button.dataset.periodLabel;
        for (const key of ['amount', 'unit', 'achieved']) {
            score.querySelector('[data-' + key + ']').textContent = button.dataset[key];
        }
    });
})();
