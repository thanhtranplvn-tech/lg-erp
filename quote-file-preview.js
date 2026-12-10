(() => {
    const viewer = document.querySelector('[data-quote-pdf]');
    if (!viewer || navigator.pdfViewerEnabled === false) return;

    const frame = viewer.querySelector('[data-pdf-frame]');
    const status = viewer.querySelector('[data-pdf-status]');
    status.textContent = 'Đang tải bản xem trước…';
    fetch(viewer.dataset.pdfSource, {credentials: 'same-origin', redirect: 'error'})
        .then(response => {
            const type = response.headers.get('Content-Type')?.split(';')[0];
            if (!response.ok || type !== 'application/pdf') throw new Error('PDF unavailable');
            return response.blob();
        })
        .then(blob => {
            const source = URL.createObjectURL(blob);
            frame.addEventListener('load', () => { status.hidden = true; }, {once: true});
            frame.src = source;
            frame.hidden = false;
            window.addEventListener('pagehide', event => {
                if (!event.persisted) URL.revokeObjectURL(source);
            });
        })
        .catch(() => {
            status.textContent = 'Chưa hiển thị được bản xem trước. Anh/chị có thể dùng nút Mở PDF.';
        });
})();
