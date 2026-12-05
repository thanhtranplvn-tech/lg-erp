for (const picker of document.querySelectorAll('[data-attachment-picker]')) {
    const input = picker.querySelector('input');
    const listing = picker.querySelector('ul');
    const fileLimit = Number(picker.dataset.fileLimit);
    const sizeLimit = Number(picker.dataset.sizeLimit);
    const fileSizeLimit = Number(picker.dataset.fileSizeLimit ?? sizeLimit);
    const megabytes = bytes => bytes / (1024 * 1024);
    input.addEventListener('change', () => {
        const files = [...input.files];
        const size = files.reduce((total, file) => total + file.size, 0);
        let error = '';
        if (files.length > fileLimit || size > sizeLimit) {
            error = `Chọn tối đa ${fileLimit} tệp, tổng dung lượng không quá ${megabytes(sizeLimit)} MB.`;
        } else if (files.some(file => file.size > fileSizeLimit)) {
            error = `Chọn tài liệu tối đa ${megabytes(fileSizeLimit)} MB mỗi tệp.`;
        }
        input.setCustomValidity(error);
        listing.replaceChildren(...files.slice(0, fileLimit).map(file => {
            const item = document.createElement('li');
            item.textContent = file.name;
            return item;
        }));
        listing.hidden = !files.length;
        if (!input.validity.valid) input.reportValidity();
    });
}
