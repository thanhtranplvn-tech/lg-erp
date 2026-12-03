(() => {
    const layout = document.querySelector('[data-chat-layout]');
    if (!layout) return;
    const normalize = text => text.toLowerCase().normalize('NFD').replace(/\p{M}/gu, '').replaceAll('đ', 'd').trim();
    const tabs = layout.querySelector('[data-chat-tabs]');
    const sidebarForm = layout.querySelector('[data-chat-sidebar-search]');
    const search = sidebarForm.querySelector('input');
    const panes = [...layout.querySelectorAll('[data-chat-pane]')];
    let tab = 'inbox';
    let searchAll = Boolean(search.value);
    tabs.hidden = false;

    function filterSidebar() {
        const query = normalize(search.value);
        for (const button of tabs.querySelectorAll('[data-chat-tab]')) {
            button.setAttribute('aria-pressed', String(!searchAll && button.dataset.chatTab === tab));
        }
        for (const pane of panes) {
            pane.hidden = !searchAll && pane.dataset.chatPane !== tab;
            let matches = 0;
            for (const row of pane.querySelectorAll('[data-chat-match]')) {
                row.hidden = Boolean(query) && !row.dataset.chatMatch.includes(query);
                if (!row.hidden) matches++;
            }
            const empty = pane.querySelector('[data-chat-empty]');
            empty.hidden = matches > 0;
            if (pane.dataset.chatPane === 'inbox') {
                empty.textContent = query ? 'Không tìm thấy cuộc trò chuyện.' : 'Chưa có cuộc trò chuyện.';
            }
        }
    }

    tabs.addEventListener('click', event => {
        const selected = event.target.closest('[data-chat-tab]');
        if (!selected) return;
        tab = selected.dataset.chatTab;
        searchAll = false;
        filterSidebar();
    });
    search.addEventListener('input', () => {
        searchAll = Boolean(normalize(search.value));
        filterSidebar();
    });
    sidebarForm.addEventListener('submit', event => {
        event.preventDefault();
        searchAll = Boolean(normalize(search.value));
        filterSidebar();
        search.focus();
    });
    filterSidebar();

    const group = layout.querySelector('[data-chat-group]');
    const groupSearch = group.querySelector('[data-chat-group-search]');
    const groupPeople = group.querySelectorAll('[data-chat-person]');
    const selectedCount = group.querySelector('[data-chat-selected]');
    groupSearch.hidden = false;
    selectedCount.hidden = false;
    function filterGroup() {
        const query = normalize(groupSearch.querySelector('input').value);
        let selected = 0;
        for (const person of groupPeople) {
            const checked = person.querySelector('input').checked;
            if (checked) selected++;
            person.hidden = !checked && Boolean(query) && !person.dataset.chatPerson.includes(query);
        }
        selectedCount.textContent = 'Đã chọn ' + selected + ' đồng nghiệp';
    }
    group.addEventListener('input', filterGroup);
    filterGroup();

    const compose = layout.querySelector('[data-chat-compose]');
    if (compose) {
        const file = compose.elements.attachment;
        const fileState = compose.querySelector('[data-chat-file-state]');
        const fileLabel = compose.querySelector('[data-chat-filename]');
        file.addEventListener('change', () => {
            fileState.hidden = !file.files.length;
            fileLabel.textContent = file.files[0]?.name || '';
        });
        compose.querySelector('[data-chat-file-clear]').addEventListener('click', () => {
            file.value = '';
            fileState.hidden = true;
            file.focus();
        });
        compose.elements.body.addEventListener('keydown', event => {
            if (event.key !== 'Enter' || event.shiftKey || event.altKey || event.ctrlKey || event.metaKey ||
                    event.isComposing || event.keyCode === 229 || matchMedia('(pointer: coarse)').matches) return;
            event.preventDefault();
            if (compose.elements.body.value.trim() || file.files.length || compose.elements.work_link.value.trim()) {
                compose.requestSubmit();
            }
        });
    }

    const scroll = layout.querySelector('[data-chat-scroll]');
    const feed = layout.querySelector('[data-chat-latest]');
    const jump = layout.querySelector('[data-chat-jump]');
    const isAtEnd = () => scroll.scrollHeight - scroll.scrollTop - scroll.clientHeight <= 24;
    let reading = false;
    let refreshing = false;

    async function markRead() {
        const form = feed?.querySelector('[data-chat-read]');
        if (!form || form.hidden || document.hidden || !isAtEnd() || reading) return;
        reading = true;
        try {
            const data = new URLSearchParams(new FormData(form));
            data.set('background', '1');
            const response = await fetch(form.getAttribute('action'), { method: 'POST', body: data, redirect: 'error' });
            if (response.status === 204) form.hidden = true;
        } catch {
            // The manual read control remains available after an interrupted request.
        } finally {
            reading = false;
        }
    }

    function showLatest() {
        if (!feed) return;
        scroll.scrollTop = scroll.scrollHeight;
        jump.hidden = true;
        void markRead();
    }

    if (feed) {
        scroll.addEventListener('scroll', () => {
            if (isAtEnd()) {
                jump.hidden = true;
                void markRead();
            }
        }, { passive: true });
        jump.addEventListener('click', () => {
            showLatest();
            scroll.focus({ preventScroll: true });
        });
        showLatest();
    }

    function updateFeed(incoming) {
        if (!feed || !incoming || feed.dataset.chatLatest === incoming.dataset.chatLatest ||
                feed.contains(document.activeElement)) return;
        const atEnd = isAtEnd();
        const top = scroll.getBoundingClientRect().top;
        const anchor = [...feed.querySelectorAll('[data-chat-message]')]
            .find(message => message.getBoundingClientRect().bottom > top);
        const offset = anchor?.getBoundingClientRect().top;
        feed.replaceChildren(...incoming.childNodes);
        feed.dataset.chatLatest = incoming.dataset.chatLatest;
        if (atEnd) {
            showLatest();
        } else {
            const matching = anchor && feed.querySelector('[data-chat-message="' + anchor.dataset.chatMessage + '"]');
            if (matching) scroll.scrollTop += matching.getBoundingClientRect().top - offset;
            jump.hidden = false;
        }
    }

    async function refresh() {
        if (document.hidden || refreshing) return;
        refreshing = true;
        try {
            const url = new URL(location.href);
            url.searchParams.set('refresh', '1');
            const response = await fetch(url, { cache: 'no-store', redirect: 'error' });
            if (!response.ok) return;
            const html = new DOMParser().parseFromString(await response.text(), 'text/html');
            const current = layout.querySelector('[data-chat-inbox]');
            const incoming = html.querySelector('[data-chat-inbox]');
            if (incoming && !current.contains(document.activeElement)) {
                current.replaceChildren(...incoming.childNodes);
                filterSidebar();
            }
            updateFeed(html.querySelector('[data-chat-latest]'));
            void markRead();
        } catch {
            // Retry on the next visibility change or poll.
        } finally {
            refreshing = false;
        }
    }

    setInterval(refresh, 12000);
    document.addEventListener('visibilitychange', refresh);
})();
