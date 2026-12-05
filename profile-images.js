(() => {
    const feedback = document.querySelector('[data-profile-image-error]');
    if (!feedback) return;

    for (const form of document.querySelectorAll('[data-profile-image-picker]')) {
        const input = form.elements.attachment;
        const maxSize = Number(form.dataset.maxSize);
        input.addEventListener('change', () => {
            const file = input.files[0];
            feedback.hidden = true;
            if (!file) return;

            let error = '';
            if (file.size > maxSize) {
                error = `Ảnh tối đa ${maxSize / (1024 * 1024)} MB. Vui lòng chọn ảnh nhỏ hơn.`;
            } else if (!file.size || (file.type && !['image/jpeg', 'image/png'].includes(file.type))) {
                error = 'Vui lòng chọn ảnh JPEG hoặc PNG.';
            }
            if (error) {
                input.value = '';
                feedback.textContent = error;
                feedback.hidden = false;
            } else {
                form.requestSubmit();
            }
        });
    }
})();
