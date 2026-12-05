(() => {
    for (const editor of document.querySelectorAll('[data-research-products]')) {
        const list = editor.querySelector('[data-product-lines]');
        const template = editor.querySelector('template');
        const add = editor.querySelector('[data-add-product]');
        const limit = Number(editor.dataset.researchProducts);

        function updateRows() {
            const count = list.children.length;
            Array.from(list.children).forEach((row, index) => {
                const number = index + 1;
                const suffix = index ? '_' + number : '';
                const [product, dosage] = row.querySelectorAll('input');
                const remove = row.querySelector('[data-remove-product]');
                row.querySelector('legend').textContent = 'Sản phẩm ' + number;
                product.name = 'product' + suffix;
                dosage.name = 'dosage' + suffix;
                remove.hidden = count === 1;
                remove.setAttribute('aria-label', 'Xóa dòng sản phẩm ' + number);
            });
            add.hidden = false;
            add.disabled = count >= limit;
        }

        add.addEventListener('click', () => {
            if (list.children.length >= limit) return;
            list.append(template.content.cloneNode(true));
            updateRows();
            list.lastElementChild.querySelector('input').focus();
        });
        list.addEventListener('click', (event) => {
            const button = event.target.closest('[data-remove-product]');
            if (!button || list.children.length === 1) return;
            const row = button.closest('[data-research-product]');
            const neighbor = row.nextElementSibling || row.previousElementSibling;
            row.remove();
            updateRows();
            neighbor.querySelector('input').focus();
        });
        updateRows();
    }
})();
