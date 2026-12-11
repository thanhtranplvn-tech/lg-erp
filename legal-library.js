(() => {
    const normalize = (value) => value.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase().replace(/đ/g, 'd');
    for (const input of document.querySelectorAll('[data-legal-product-search]')) {
        const select = input.form.elements.product;
        const choices = Array.from(select.options);
        input.addEventListener('input', () => {
            const selected = select.value;
            const term = normalize(input.value.trim());
            select.replaceChildren(...choices.filter(option => !option.value || option.value === selected ||
                normalize(option.textContent).includes(term)));
            select.value = selected;
        });
    }
    for (const button of document.querySelectorAll('[data-copy-video]')) {
        if (!navigator.clipboard) continue;
        button.hidden = false;
        button.addEventListener('click', async () => {
            try {
                await navigator.clipboard.writeText(button.dataset.copyVideo);
                button.textContent = 'Đã sao chép';
            } catch {
                button.textContent = 'Bấm phải vào liên kết để sao chép';
            }
        });
    }
})();
