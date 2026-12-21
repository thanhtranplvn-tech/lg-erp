for (const picker of document.querySelectorAll('[data-attachment-picker]')) {
    const input = picker.querySelector('input');
    const listing = picker.querySelector('ul');
    const fileLimit = Number(picker.dataset.fileLimit);
    const removable = picker.hasAttribute('data-attachment-removal') && typeof DataTransfer === 'function';
    const feedback = removable ? document.createElement('p') : null;
    const megabytes = bytes => bytes / (1024 * 1024);
    let queued = [];

    if (feedback) {
        feedback.className = 'attachment-selection-error';
        feedback.setAttribute('role', 'status');
        listing.before(feedback);
    }

    function setFiles(files) {
        const selection = new DataTransfer();
        files.forEach(file => selection.items.add(file));
        input.files = selection.files;
        queued = files;
    }

    function renderSelection() {
        const sizeLimit = Number(picker.dataset.sizeLimit);
        const fileSizeLimit = Number(picker.dataset.fileSizeLimit ?? sizeLimit);
        const files = [...input.files];
        const size = files.reduce((total, file) => total + file.size, 0);
        let error = '';
        if (files.length > fileLimit || size > sizeLimit) {
            error = `Chọn tối đa ${fileLimit} tệp, tổng dung lượng không quá ${megabytes(sizeLimit)} MB.`;
        } else if (files.some(file => file.size > fileSizeLimit)) {
            error = `Chọn tài liệu tối đa ${megabytes(fileSizeLimit)} MB mỗi tệp.`;
        }
        input.setCustomValidity(error);
        if (feedback) feedback.textContent = error;

        const visibleFiles = removable ? files : files.slice(0, fileLimit);
        listing.replaceChildren(...visibleFiles.map((file, index) => {
            const item = document.createElement('li');
            if (!removable) {
                item.textContent = file.name;
                return item;
            }

            item.className = 'attachment-selection-item';
            const name = document.createElement('span');
            name.textContent = file.name;
            const remove = document.createElement('button');
            remove.type = 'button';
            remove.className = 'secondary attachment-selection-remove';
            remove.textContent = 'Bỏ tệp';
            remove.setAttribute('aria-label', `Bỏ tệp ${file.name}`);
            remove.addEventListener('click', () => {
                picker.setAttachmentFiles(files.filter((_, position) => position !== index));
                const buttons = listing.querySelectorAll('button');
                const nextFocus = buttons[index] ?? buttons[buttons.length - 1] ?? input;
                nextFocus.focus();
            });
            item.append(name, remove);
            return item;
        }));
        listing.hidden = !files.length;
    }

    // Keep inline document choices and the shared attachment list in one queue.
    if (removable) {
        picker.setAttachmentFiles = files => {
            setFiles(files);
            renderSelection();
            picker.dispatchEvent(new Event('attachmentselectionchange', {bubbles: true}));
        };
    }
    picker.addEventListener('attachmentlimitchange', renderSelection);
    input.addEventListener('change', () => {
        if (removable) setFiles([...queued, ...input.files]);
        renderSelection();
        if (!input.validity.valid) input.reportValidity();
    });
}
