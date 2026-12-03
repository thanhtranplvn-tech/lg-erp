(() => {
    const feed = document.querySelector('[data-chat-latest]');
    if (!feed) return;
    let pending = false;

    async function refresh() {
        if (document.hidden || pending) return;
        pending = true;
        try {
            const response = await fetch(location.pathname, { cache: 'no-store', redirect: 'error' });
            if (!response.ok) return;
            const html = new DOMParser().parseFromString(await response.text(), 'text/html');
            const incoming = html.querySelector('[data-chat-latest]');
            if (!incoming || incoming.dataset.chatLatest === feed.dataset.chatLatest) return;
            if (feed.contains(document.activeElement)) return;
            feed.replaceChildren(...incoming.childNodes);
            feed.dataset.chatLatest = incoming.dataset.chatLatest;
        } catch {
            // The next check can retry after a temporary network interruption.
        } finally {
            pending = false;
        }
    }

    setInterval(refresh, 12000);
    document.addEventListener('visibilitychange', refresh);
})();
