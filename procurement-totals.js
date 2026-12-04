(() => {
    const format = new Intl.NumberFormat('vi-VN');
    const quantityPattern = /^([0-9]{1,10})(?:[.,]([0-9]{1,4}))?$/;
    const groupedPrice = /^[0-9]{1,3}(?:\.[0-9]{3}){1,4}$/;

    for (const form of document.querySelectorAll('.procurement-form')) {
        const output = form.querySelector('[data-procurement-total]');
        const vat = form.querySelector('[data-procurement-tax]');
        const gross = form.querySelector('[data-procurement-gross]');
        const rows = [...form.querySelectorAll('[data-procurement-line]')].map(row => ({
            controls: [...row.querySelectorAll('input,select')],
            quantity: row.querySelector('[name^="quantity_"]'),
            price: row.querySelector('[name^="price_"]'),
            rate: row.querySelector('[name^="vat_rate_"]'),
        }));
        function calculate() {
            let total = 0n;
            let tax = 0n;
            let found = false;
            let missingRate = false;
            for (const { controls, quantity, price, rate } of rows) {
                if (!controls.some(control => control.value.trim())) continue;
                const pieces = quantity.value.trim().match(quantityPattern);
                const raw = price.value.trim();
                const digits = groupedPrice.test(raw) ? raw.replaceAll('.', '') : raw;
                if (!pieces || !/^[0-9]{1,14}$/.test(digits)) return { message: 'Nhập đủ số lượng và đơn giá' };
                const scaled = BigInt(pieces[1]) * 10000n + BigInt((pieces[2] || '').padEnd(4, '0'));
                if (scaled === 0n) return { message: 'Số lượng phải lớn hơn 0' };
                const subtotal = (scaled * BigInt(digits) + 5000n) / 10000n;
                total += subtotal;
                if (rate.value === '') {
                    missingRate = true;
                } else {
                    tax += (subtotal * BigInt(rate.value) + 50n) / 100n;
                }
                found = true;
            }
            return found ? { total, tax, missingRate } : { message: 'Tính theo số lượng và đơn giá' };
        }
        function render() {
            const result = calculate();
            output.value = result.message || format.format(result.total) + ' ₫';
            const showTax = !result.message && !result.missingRate;
            vat.value = showTax ? format.format(result.tax) + ' ₫' : 'Chọn VAT từng dòng';
            gross.value = showTax ? format.format(result.total + result.tax) + ' ₫' : '—';
        }
        form.addEventListener('input', render);
        form.addEventListener('change', render);
        render();
    }
})();
