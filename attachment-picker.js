for (const picker of document.querySelectorAll('[data-attachment-picker]')) {
    const input = picker.querySelector('input');
    const listing = picker.querySelector('ul');
    const fileLimit = Number(picker.dataset.fileLimit);
    const sizeLimit = Number(picker.dataset.sizeLimit);
    input.addEventListener('change', () => {
        const files = [...input.files];
        const size = files.reduce((total, file) => total + file.size, 0);
        input.setCustomValidity(files.length > fileLimit || size > sizeLimit
            ? `Chọn tối đa ${fileLimit} tệp, tổng dung lượng không quá 4 MB.` : '');
        listing.replaceChildren(...files.slice(0, fileLimit).map(file => {
            const item = document.createElement('li');
            item.textContent = file.name;
            return item;
        }));
        listing.hidden = !files.length;
        if (!input.validity.valid) input.reportValidity();
    });
}
