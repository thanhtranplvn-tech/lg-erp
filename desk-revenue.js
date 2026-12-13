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
        const publish = form.querySelector('[value="publish_statement"]');
        form.addEventListener('input', e => {
            if (e.target !== form.elements.confirm) form.elements.confirm.checked = false;
        });
        picker.addEventListener('change', async () => {
            const file = picker.files[0];
            form.elements.confirm.checked = false;
            form.elements.period.value = form.elements.net.value = form.elements.prior.value = '';
            note.textContent = '';
            if (!file) return;
            const pdf = /\.pdf$/i.test(file.name);
            if (file.size > (pdf ? 10 * 1024 * 1024 : 4096)) {
                note.textContent = pdf ? 'Tệp PDF vượt 10 MB.' : 'Chọn PDF báo cáo tài chính hoặc tệp JSON tối đa 4 KB.';
                return;
            }
            note.textContent = 'Đang đọc số liệu trên máy…';
            publish.disabled = picker.disabled = true;
            try {
                const data = pdf ? await (await import('/statement-pdf.mjs')).readStatement(file)
                                 : JSON.parse(await file.text());
                if (picker.files[0] !== file) return;
                const valid = n => Number.isSafeInteger(n) && n >= 0 && n <= 999999999999999;
                if (data.type !== 'LG-B02-10' || !valid(data.net) || !valid(data.prior) ||
                    ![...form.elements.period.options].some(o => o.value && o.value === data.period)) {
                    throw new Error();
                }
                form.elements.period.value = data.period;
                form.elements.net.value = data.net.toLocaleString('vi-VN');
                form.elements.prior.value = data.prior.toLocaleString('vi-VN');
                note.textContent = (pdf ? 'Đã đối chiếu mã 01, 02 và 10 tại trang ' + data.pageNumber + '. ' : 'Đã điền số liệu. ') +
                    'Kiểm tra kỳ và số tiền, sau đó tích xác nhận để công bố.';
            } catch {
                form.elements.period.value = form.elements.net.value = form.elements.prior.value = '';
                note.textContent = pdf
                    ? 'Chưa đối chiếu được B02-DN. Dùng PDF có chữ, đơn vị đồng, lũy kế từ 01/01/2026 đến cuối tháng đã qua hoặc nhập tay mã 10.'
                    : 'Chọn tệp JSON đã trích xuất, PDF gốc hoặc nhập tay mã 10.';
            } finally {
                publish.disabled = picker.disabled = false;
                form.elements.confirm.checked = false;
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
