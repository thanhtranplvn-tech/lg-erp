(() => {
    for (const viewer of document.querySelectorAll('[data-drive-viewer]')) {
        const button = viewer.querySelector('[data-present]');
        const expanded = () => document.fullscreenElement === viewer || viewer.classList.contains('drive-expanded');
        const sync = () => {
            button.textContent = expanded() ? 'Thu nhỏ' : 'Toàn màn hình';
            button.setAttribute('aria-pressed', String(expanded()));
        };
        const fallback = active => {
            viewer.classList.toggle('drive-expanded', active);
            document.body.classList.toggle('drive-presenting', active);
            sync();
        };
        button.addEventListener('click', async () => {
            if (document.fullscreenElement === viewer) {
                await document.exitFullscreen();
            } else if (expanded()) {
                fallback(false);
            } else {
                try {
                    await viewer.requestFullscreen();
                } catch {
                    fallback(true);
                }
            }
        });
        document.addEventListener('fullscreenchange', sync);
        document.addEventListener('keydown', event => {
            if (event.key === 'Escape' && viewer.classList.contains('drive-expanded')) {
                fallback(false);
                button.focus();
            }
        });
        sync();
        button.hidden = false;
    }
})();
