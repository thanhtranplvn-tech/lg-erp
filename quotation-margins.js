(() => {
    const panel = document.querySelector('[data-margin-editor]');
    if (!panel) return;
    const form = panel.closest('form');
    const submit = form.querySelector('[value="approve_final"]');
    const note = form.querySelector('[data-margin-dirty]');
    const fields = [...panel.querySelectorAll('input[data-saved]')];
    const read = value => Number(value.trim().replace(',', '.'));
    function refresh() {
        const dirty = fields.some(input => {
            if (input.type === 'checkbox') return input.checked !== (input.dataset.saved === '1');
            const value = input.value.trim();
            const saved = input.dataset.saved;
            return !value || !saved ? value !== saved : read(value) !== read(saved);
        });
        submit.disabled = dirty;
        note.hidden = !dirty;
        for (const button of panel.querySelectorAll('[data-margin]')) {
            const input = button.parentElement.parentElement.querySelector('input');
            button.setAttribute('aria-pressed', String(read(input.value) === Number(button.dataset.margin)));
        }
    }
    panel.addEventListener('click', event => {
        const button = event.target.closest('[data-margin]');
        if (!button) return;
        button.parentElement.parentElement.querySelector('input').value = button.dataset.margin;
        refresh();
    });
    panel.addEventListener('input', refresh);
    refresh();
})();
