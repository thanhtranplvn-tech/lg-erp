(() => {
    for (const form of document.querySelectorAll('[data-community-compose]')) {
        const body = form.elements.body;
        const input = form.elements.attachment;
        const maxSize = Number(form.dataset.maxSize);
        const controls = form.querySelector('.community-compose-actions');
        const button = controls.querySelector('button');
        const counter = controls.querySelector('[data-community-counter]');
        const preview = form.querySelector('[data-community-preview]');
        const canvas = form.querySelector('[data-community-canvas]');
        const filename = form.querySelector('[data-community-filename]');
        const error = form.querySelector('[data-community-error]');
        let opened = Boolean(body.value);
        let selected;

        function updateControls() {
            const show = opened || Boolean(selected);
            form.toggleAttribute('data-expanded', show);
            controls.hidden = !show;
            counter.textContent = body.value.length + '/' + body.maxLength;
            button.disabled = !body.value.trim() && !selected;
        }

        function clearPhoto(message = '') {
            selected = undefined;
            input.value = '';
            preview.hidden = true;
            canvas.hidden = true;
            error.textContent = message;
            error.hidden = !message;
            updateControls();
        }

        body.addEventListener('focus', () => {
            opened = true;
            updateControls();
        });
        body.addEventListener('input', updateControls);
        input.addEventListener('change', async () => {
            const file = input.files[0];
            if (!file) {
                clearPhoto();
                return;
            }
            opened = true;
            if (file.size > maxSize) {
                clearPhoto(`Ảnh tối đa ${maxSize / (1024 * 1024)} MB. Chọn ảnh nhỏ hơn.`);
                return;
            }
            if (!file.size || (file.type && !['image/jpeg', 'image/png'].includes(file.type))) {
                clearPhoto('Chọn ảnh JPEG hoặc PNG hợp lệ.');
                return;
            }
            selected = file;
            error.hidden = true;
            canvas.hidden = true;
            filename.textContent = file.name;
            preview.hidden = false;
            updateControls();
            if (typeof createImageBitmap !== 'function') return;
            try {
                const bitmap = await createImageBitmap(file);
                try {
                    if (selected !== file) return;
                    const scale = Math.min(1, 600 / Math.max(bitmap.width, bitmap.height));
                    canvas.width = Math.max(1, Math.round(bitmap.width * scale));
                    canvas.height = Math.max(1, Math.round(bitmap.height * scale));
                    canvas.getContext('2d').drawImage(bitmap, 0, 0, canvas.width, canvas.height);
                    canvas.hidden = false;
                } finally {
                    bitmap.close();
                }
            } catch {
                if (selected === file) clearPhoto('Ảnh không mở được. Vui lòng chọn ảnh khác.');
            }
        });
        form.querySelector('[data-community-clear]').addEventListener('click', () => {
            clearPhoto();
            input.focus();
        });
        updateControls();
    }
})();
