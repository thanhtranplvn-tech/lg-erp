(() => {
    const format = new Intl.NumberFormat('vi-VN', {maximumFractionDigits: 9});
    for (const form of document.querySelectorAll('[data-quote-intake]')) {
        const value = name => form.querySelector(`[name="intake_${name}"]`).value.trim();
        const output = form.querySelector('[data-intake-conversion]');
        const refresh = () => {
            const boxes = value('lot_quantity');
            const size = value('pack_size');
            const mass = value('grams').replace(',', '.');
            const count = Number(boxes) * Number(size);
            if (!/^[1-9]\d{0,9}$/.test(boxes) || !/^[1-9]\d{0,6}$/.test(size) || !Number.isSafeInteger(count)) {
                output.hidden = true;
                return;
            }
            const inner = value('inner_unit') || 'đơn vị trực tiếp';
            const net = /^(?:\d+)(?:\.\d{1,6})?$/.test(mass) && Number(mass) > 0
                ? ` · ${format.format(count * Number(mass) / 1000)} kg tịnh trước hao hụt` : '';
            output.textContent = `Quy đổi lô đầu ${format.format(count)} ${inner}${net}`;
            output.hidden = false;
        };
        form.addEventListener('input', refresh);
        refresh();
    }
})();
