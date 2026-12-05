(() => {
    for (const editor of document.querySelectorAll('[data-manufacturing-rows]')) {
        const list = editor.querySelector('[data-row-list]');
        const add = editor.querySelector('[data-row-add]');
        const template = editor.querySelector('template');
        const limit = Number(editor.dataset.manufacturingRows);

        function refresh() {
            const size = list.children.length;
            for (const [index, row] of Array.from(list.children).entries()) {
                const suffix = index ? '_' + (index + 1) : '';
                const legend = row.querySelector('legend');
                legend.textContent = legend.textContent.replace(/\d+$/, index + 1);
                row.querySelector('[data-row-remove]').hidden = size === 1;
                for (const input of row.querySelectorAll('[name]')) input.name = input.name.replace(/_\d+$/, '') + suffix;
            }
            add.hidden = false;
            add.disabled = size >= limit;
        }

        add.addEventListener('click', () => {
            if (list.children.length >= limit) return;
            list.append(template.content.cloneNode(true));
            refresh();
            list.lastElementChild.querySelector('select, input').focus();
        });
        list.addEventListener('click', event => {
            const button = event.target.closest('[data-row-remove]');
            if (!button || list.children.length === 1) return;
            const row = button.closest('[data-row]');
            const remaining = row.nextElementSibling || row.previousElementSibling;
            row.remove();
            refresh();
            remaining.querySelector('select, input').focus();
        });
        list.addEventListener('change', event => {
            const select = event.target.closest('[data-po-source]');
            const data = select?.selectedOptions[0].dataset.product;
            if (!data) return;
            const row = select.closest('[data-row]');
            const inputs = ['product', 'dosage', 'packaging', 'unit'];
            JSON.parse(data).forEach((value, index) => {
                row.querySelector('[name^="' + inputs[index] + '"]').value = value;
            });
        });
        refresh();
    }
})();
