(() => {
    const selectors = [
        '[name="customer"]', '[name="customer_id"]', '[name="line_id"]', '[name="plan_id"]', '[name="supplier"]',
        '[name="supplier_ref"]', '[name="supplier_id"]', '[name="material_ref"]', '[name^="material_"]',
        '[name="own_sku_id"]', '[name="owner"]',
        '[data-plan-collaborator]',
    ].map((selector) => 'select' + selector).join(',');
    const normalize = (value) => value.toLowerCase().normalize('NFD')
        .replace(/\p{M}/gu, '').replaceAll('đ', 'd').trim();
    const labels = { customer: 'khách hàng', customer_id: 'khách hàng', supplier: 'nhà cung cấp',
        supplier_ref: 'nhà cung cấp', supplier_id: 'nhà cung cấp', owner: 'nhân viên', line_id: 'đơn bán hàng',
        plan_id: 'kế hoạch', material_case_id: 'lô nguyên liệu', own_sku_id: 'SKU', assignee: 'nhân viên' };

    for (const select of document.querySelectorAll(selectors)) {
        const wrapper = select.closest('label');
        if (!wrapper || select.options.length <= 5) continue;
        const entries = Array.from(select.options, (option) => ({
            option,
            text: normalize(option.textContent),
        }));
        const label = document.createElement('label');
        const input = document.createElement('input');
        const status = document.createElement('small');
        label.textContent = 'Tìm ' + (labels[select.name] || 'vật tư');
        input.type = 'search';
        input.maxLength = 120;
        input.autocomplete = 'off';
        status.setAttribute('aria-live', 'polite');
        label.append(input, status);
        wrapper.before(label);

        input.addEventListener('input', () => {
            const search = normalize(input.value);
            const current = select.selectedOptions[0];
            const visible = entries.filter(({ option, text }) => !option.value || text.includes(search));
            const retained = new Set(visible.map(({ option }) => option));
            if (current) retained.add(current);
            const fragment = document.createDocumentFragment();
            for (const { option } of entries) {
                if (retained.has(option)) fragment.append(option);
            }
            select.replaceChildren(fragment);
            if (current) current.selected = true;
            const hits = visible.filter(({ option }) => option.value).length;
            status.textContent = search ? (hits ? hits + ' kết quả' : 'Không tìm thấy kết quả') : '';
        });
    }
})();
