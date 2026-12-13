(() => {
    for (const form of document.querySelectorAll('.library-upload form')) {
        const fields = form.querySelector('.library-upload-fields');
        const input = form.elements.attachment;
        const upload = form.closest('.library-upload');
        const trigger = document.querySelector('[data-open-upload]');
        if (trigger && typeof HTMLDialogElement !== 'undefined' && HTMLDialogElement.prototype.showModal) {
            const dialog = document.createElement('dialog');
            dialog.className = 'vault-dialog';
            dialog.setAttribute('aria-labelledby', 'upload-title');
            upload.before(dialog);
            dialog.append(upload);
            const close = document.createElement('button');
            close.type = 'button';
            close.className = 'vault-close';
            close.setAttribute('aria-label', 'Đóng cửa sổ tải hồ sơ');
            close.textContent = '×';
            upload.querySelector('header').append(close);
            close.addEventListener('click', () => dialog.close());
            const open = () => {
                dialog.showModal();
                (form.elements.namedItem('title') || input).focus();
            };
            trigger.addEventListener('click', event => {
                event.preventDefault();
                open();
            });
            dialog.addEventListener('close', () => trigger.focus());
            if (fields.hasAttribute('data-keep-open') || location.hash === '#tai-ho-so') open();
        }
        const {sharing, recipient, category} = form.elements;
        if (recipient) {
            const refresh = () => {
                recipient.closest('label').hidden = sharing.value !== 'customer';
                recipient.required = sharing.value === 'customer';
            };
            sharing.addEventListener('change', refresh);
            refresh();
        }
        if (category) {
            const examples = {
                'Hồ sơ năng lực': 'Hồ sơ năng lực Life Gift · Tiếng Việt',
                'Catalogue': 'Catalogue sản phẩm · Tiếng Anh',
                'Sale kit': 'Sale kit tư vấn gia công',
                'Video giới thiệu': 'Tham quan nhà máy Life Gift',
            };
            const suggest = () => {
                form.elements.namedItem('title').placeholder = examples[category.value] || 'Nhập tên dễ tìm';
            };
            category.addEventListener('change', suggest);
            suggest();
        }
        const originals = form.elements.original;
        const validate = () => {
            const maxFiles = Number(input.closest('[data-file-limit]').dataset.fileLimit);
            originals.setCustomValidity(originals.files.length + input.files.length > maxFiles
                ? 'Tổng số tệp vượt giới hạn, tính cả bản gốc nội bộ.' : '');
        };
        originals.addEventListener('change', validate);
        input.addEventListener('change', validate);
        form.addEventListener('attachmentselectionchange', validate);
        form.addEventListener('invalid', event => {
            for (let el = event.target.parentElement; el && el !== form; el = el.parentElement) {
                if (el.tagName === 'DETAILS') el.open = true;
            }
        }, true);
    }
    for (const form of document.querySelectorAll('[data-vault-bundle]')) {
        const update = () => {
            const count = form.querySelectorAll('input[name=v]:checked').length;
            form.querySelector('footer span').textContent = 'Đã chọn ' + count + ' / 40 hồ sơ';
            form.querySelector('footer button').disabled = !count || count > 40;
        };
        form.addEventListener('change', update);
        window.addEventListener('pageshow', update);
        update();
    }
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
