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
        const picker = input.closest('[data-file-limit]');
        const library = form.querySelector('[data-library-limits]');
        const limits = JSON.parse(library.dataset.libraryLimits);
        const total = form.querySelector('[data-upload-total]');
        const mb = bytes => bytes / (1024 * 1024);
        const validate = () => {
            const files = [...input.files, ...originals.files];
            const size = files.reduce((sum, file) => sum + file.size, 0);
            const limit = Number(picker.dataset.fileSizeLimit);
            const oversized = files.find(file => file.size > limit);
            let error = '';
            if (oversized) error = oversized.name + ' vượt giới hạn ' + mb(limit) + ' MB/tệp.';
            else if (files.length > Number(picker.dataset.fileLimit)) error = 'Tổng số tệp vượt giới hạn, tính cả bản gốc nội bộ.';
            else if (size > Number(picker.dataset.sizeLimit)) error = 'Tổng dung lượng vượt ' + mb(picker.dataset.sizeLimit) + ' MB, tính cả bản gốc nội bộ.';
            originals.setCustomValidity(error);
            total.textContent = error || (files.length ? 'Đã chọn ' + files.length + ' tệp · ' +
                mb(size).toLocaleString('vi-VN', {maximumFractionDigits: 2}) + ' MB gồm cả bản gốc nội bộ.' : '');
            total.classList.toggle('attachment-selection-error', Boolean(error));
        };
        if (category) {
            const updateLimit = () => {
                const limit = limits[category.value];
                if (!limit) return;
                picker.dataset.fileSizeLimit = limit;
                picker.dataset.sizeLimit = Math.min(Number(library.dataset.totalLimit), limit * Number(picker.dataset.fileLimit));
                picker.querySelector('[data-file-size-label]').textContent = mb(limit) + ' MB mỗi tệp';
                picker.querySelector('[data-total-size-label]').textContent = ', tổng ' + mb(picker.dataset.sizeLimit) + ' MB';
                picker.dispatchEvent(new Event('attachmentlimitchange'));
                validate();
            };
            category.addEventListener('change', updateLimit);
            updateLimit();
        }
        originals.addEventListener('change', validate);
        input.addEventListener('change', validate);
        form.addEventListener('attachmentselectionchange', validate);
        const progress = form.querySelector('[data-transfer-progress]');
        form.addEventListener('submit', async event => {
            const files = [...input.files].map(file => ['copies', file])
                .concat([...originals.files].map(file => ['originals', file]));
            const size = files.reduce((sum, [,file]) => sum + file.size, 0);
            const block = Number(library.dataset.partSize);
            if (size <= block || form.elements.section.value !== 'company') return;
            event.preventDefault();
            if (form.inert) return;
            const id = Array.from(crypto.getRandomValues(new Uint8Array(16)), b => b.toString(16).padStart(2, '0')).join('');
            form.inert = true;
            progress.max = size;
            progress.value = 0;
            progress.hidden = false;
            total.classList.remove('attachment-selection-error');
            total.textContent = 'Đang tải lên…';
            let offset = 0;
            try {
                for (const [, file] of files) {
                    for (let start = 0; start < file.size; start += block) {
                        const part = file.slice(start, start + block);
                        const response = await fetch(library.dataset.partUrl, {
                            method: 'POST', body: part, headers: {
                                'X-Library-CSRF': form.elements.csrf.value,
                                'X-Upload-ID': id, 'X-Upload-Offset': String(offset)
                            }
                        });
                        if (!response.ok || response.redirected) throw new Error();
                        offset += part.size;
                        progress.value = offset;
                        total.textContent = 'Đang tải lên · ' + Math.floor(offset * 100 / size) + '%';
                    }
                }
                const manifest = files.map(([kind, file]) => [kind, file.name, file.size]);
                form.addEventListener('formdata', e => {
                    e.formData.delete('attachment');
                    e.formData.delete('original');
                    e.formData.set('upload_id', id);
                    e.formData.set('upload_files', JSON.stringify(manifest));
                }, {once: true});
                total.textContent = 'Đã tải lên · Đang lưu hồ sơ…';
                HTMLFormElement.prototype.submit.call(form);
            } catch {
                form.inert = false;
                progress.hidden = true;
                total.classList.add('attachment-selection-error');
                total.textContent = 'Tải chưa xong. Kiểm tra kết nối rồi bấm lưu lại. Nếu phiên đã hết hạn, hãy đăng nhập lại.';
                total.scrollIntoView({block: 'center'});
            }
        });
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
