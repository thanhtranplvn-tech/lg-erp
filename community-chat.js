(() => {
    const layout = document.querySelector('[data-chat-layout]');
    if (!layout) return;
    const normalize = text => text.toLowerCase().normalize('NFD').replace(/\p{M}/gu, '').replaceAll('đ', 'd').trim();
    const matches = (key, query) => key.replace(/\s+/g, '').includes(query.replace(/\s+/g, ''));
    const tabs = layout.querySelector('[data-chat-tabs]');
    const sidebarForm = layout.querySelector('[data-chat-sidebar-search]');
    const search = sidebarForm.querySelector('input');
    const panes = [...layout.querySelectorAll('[data-chat-pane]')];
    const unreadCount = tabs.querySelector('[data-chat-count]');
    const list = layout.querySelector('.chat-sidebar-list');
    let tab = 'inbox';
    tabs.hidden = false;

    function filterSidebar() {
        const query = normalize(search.value);
        const searchAll = tab === 'inbox' && Boolean(query);
        list.classList.toggle('chat-combined', searchAll);
        const unread = list.querySelectorAll('.chat-badge').length;
        unreadCount.hidden = !unread;
        unreadCount.textContent = unread > 99 ? '99+' : String(unread);
        for (const button of tabs.querySelectorAll('[data-chat-tab]')) {
            button.setAttribute('aria-pressed', String(button.dataset.chatTab === tab));
        }
        for (const pane of panes) {
            pane.hidden = !searchAll && pane.dataset.chatPane !== (tab === 'people' ? 'people' : 'inbox');
            let visible = 0;
            for (const row of pane.querySelectorAll('[data-chat-match]')) {
                row.hidden = !matches(row.dataset.chatMatch, query) || (tab === 'unread' && !row.querySelector('.chat-badge'));
                if (!row.hidden) visible++;
            }
            const empty = pane.querySelector('[data-chat-empty]');
            empty.hidden = visible > 0;
            if (pane.dataset.chatPane === 'inbox') {
                empty.textContent = query ? 'Không tìm thấy cuộc trò chuyện.' :
                    tab === 'unread' ? 'Bạn đã đọc hết tin nhắn.' : 'Chưa có cuộc trò chuyện.';
            }
        }
    }

    tabs.addEventListener('click', event => {
        const selected = event.target.closest('[data-chat-tab]');
        if (!selected) return;
        tab = selected.dataset.chatTab;
        list.scrollTop = 0;
        filterSidebar();
    });
    search.addEventListener('input', () => {
        list.scrollTop = 0;
        filterSidebar();
    });
    sidebarForm.addEventListener('submit', event => {
        event.preventDefault();
        list.scrollTop = 0;
        filterSidebar();
        search.focus();
    });
    filterSidebar();

    layout.querySelector('[data-chat-start]')?.addEventListener('click', event => {
        event.preventDefault();
        tabs.querySelector('[data-chat-tab="people"]').click();
        search.focus();
    });

    // Keep a single floating panel open, including the roster replaced during refresh.
    document.addEventListener('pointerdown', event => {
        for (const panel of layout.querySelectorAll('details[open]')) {
            if (!panel.contains(event.target)) panel.open = false;
        }
    });
    layout.addEventListener('keydown', event => {
        if (event.key !== 'Escape') return;
        const panel = event.target.closest('details[open]');
        if (panel) {
            event.preventDefault();
            panel.open = false;
            panel.querySelector('summary').focus();
        }
    });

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
            person.hidden = !checked && !matches(person.dataset.chatPerson, query);
        }
        selectedCount.textContent = 'Đã chọn ' + selected + ' đồng nghiệp';
    }
    group.addEventListener('input', filterGroup);
    filterGroup();

    const compose = layout.querySelector('[data-chat-compose]');
    if (compose) {
        const body = compose.elements.body;
        const file = compose.elements.attachment;
        const fileState = compose.querySelector('[data-chat-file-state]');
        const fileLabel = compose.querySelector('[data-chat-filename]');
        const maxSize = Number(compose.dataset.maxSize);
        const original = compose.querySelector('[data-chat-original]');
        const send = compose.querySelector('.chat-send');
        let compressed, processing = false;
        const size = bytes => bytes >= 1048576 ? (bytes / 1048576).toFixed(1) + ' MB' : Math.ceil(bytes / 1024) + ' KB';

        function showFile() {
            const selected = file.files[0];
            const active = original.checked ? selected : compressed || selected;
            const error = active?.size > maxSize ? `Tệp tối đa ${maxSize / 1048576} MB.` : '';
            file.setCustomValidity(error);
            fileState.hidden = !selected;
            send.disabled = processing && !original.checked;
            const info = send.disabled ? 'Đang nén ảnh…' : error || (selected ? size(active.size) : '');
            fileLabel.textContent = selected ? selected.name + ' · ' + info : '';
        }

        async function prepareImage() {
            const selected = file.files[0];
            compressed = null;
            original.checked = false;
            processing = Boolean(window.createImageBitmap && window.FormDataEvent && selected &&
                selected.size >= 300 * 1024 && selected.size <= maxSize &&
                /^(image\/jpeg|image\/png)$/.test(selected.type) && /\.(jpe?g|png)$/i.test(selected.name));
            original.parentElement.hidden = !processing;
            showFile();
            if (!processing) return;
            let bitmap;
            try {
                bitmap = await createImageBitmap(selected);
                if (file.files[0] !== selected) return;
                const scale = Math.min(1, 1600 / Math.max(bitmap.width, bitmap.height));
                const canvas = document.createElement('canvas');
                canvas.width = Math.max(1, Math.round(bitmap.width * scale));
                canvas.height = Math.max(1, Math.round(bitmap.height * scale));
                canvas.getContext('2d').drawImage(bitmap, 0, 0, canvas.width, canvas.height);
                const blob = await new Promise(resolve => canvas.toBlob(resolve, selected.type, 0.84));
                if (file.files[0] === selected && blob?.size && blob.size < selected.size && blob.type === selected.type) {
                    compressed = blob;
                }
            } catch {
                // Keep the original when the browser cannot decode or encode this image.
            } finally {
                bitmap?.close();
                if (file.files[0] === selected) {
                    processing = false;
                    original.parentElement.hidden = !compressed;
                    showFile();
                }
            }
        }
        file.addEventListener('change', prepareImage);
        original.addEventListener('change', showFile);
        compose.addEventListener('submit', event => {
            if (send.disabled) event.preventDefault();
        });
        compose.addEventListener('formdata', event => {
            if (compressed && !original.checked && file.files[0]) {
                event.formData.set('attachment', compressed, file.files[0].name);
            }
        });
        compose.querySelector('[data-chat-file-clear]').addEventListener('click', () => {
            file.value = '';
            void prepareImage();
            file.focus();
        });
        const emojiPicker = compose.querySelector('[data-chat-emoji-picker]');
        const emojiStatus = emojiPicker.querySelector('[data-chat-emoji-status]');
        emojiPicker.hidden = false;
        emojiPicker.addEventListener('click', event => {
            const choice = event.target.closest('[data-chat-emoji]');
            if (!choice) return;
            const symbol = choice.textContent;
            const start = body.selectionStart;
            const end = body.selectionEnd;
            if (body.value.length - (end - start) + symbol.length > body.maxLength) {
                emojiStatus.textContent = 'Tin nhắn đã đạt giới hạn ký tự.';
                return;
            }
            body.setRangeText(symbol, start, end, 'end');
            emojiPicker.open = false;
            body.focus();
        });
        emojiPicker.addEventListener('toggle', () => {
            if (!emojiPicker.open) emojiStatus.textContent = '';
        });

        body.addEventListener('keydown', event => {
            if (event.key !== 'Enter' || event.shiftKey || event.altKey || event.ctrlKey || event.metaKey ||
                    event.isComposing || event.keyCode === 229 || matchMedia('(pointer: coarse)').matches) return;
            event.preventDefault();
            if (body.value.trim() || file.files.length || compose.elements.work_link.value.trim()) {
                compose.requestSubmit();
            }
        });
    }

    const scroll = layout.querySelector('[data-chat-scroll]');
    const feed = layout.querySelector('[data-chat-latest]');
    const jump = layout.querySelector('[data-chat-jump]');
    const status = layout.querySelector('[data-chat-action-status]');
    const isAtEnd = () => scroll.scrollHeight - scroll.scrollTop - scroll.clientHeight <= 24;
    let reading = false;
    let pendingRefresh;
    let mutating = false;

    async function markRead() {
        const form = feed?.querySelector('[data-chat-read]');
        if (!form || form.hidden || document.hidden || !isAtEnd() || reading) return;
        reading = true;
        try {
            const data = new URLSearchParams(new FormData(form));
            data.set('background', '1');
            const response = await fetch(form.getAttribute('action'), { method: 'POST', body: data, redirect: 'error' });
            if (response.status === 204) {
                form.hidden = true;
                if (feed.contains(form)) {
                    const current = list.querySelector('.chat-row[aria-current]');
                    current?.querySelector('.chat-badge')?.remove();
                    current?.querySelector('.chat-sr-only')?.remove();
                    filterSidebar();
                }
                window.dispatchEvent(new Event('erp:notifications-changed'));
            }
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
        if (!feed || !incoming || (feed.dataset.chatLatest === incoming.dataset.chatLatest &&
                feed.dataset.chatVersion === incoming.dataset.chatVersion)) return;
        const atEnd = isAtEnd();
        const top = scroll.getBoundingClientRect().top;
        const anchor = [...feed.querySelectorAll('[data-chat-message]')]
            .find(message => message.getBoundingClientRect().bottom > top);
        const offset = anchor?.getBoundingClientRect().top;
        const focusMessage = feed.contains(document.activeElement)
            ? document.activeElement.closest('[data-chat-message]')?.dataset.chatMessage : '';
        feed.replaceChildren(...incoming.childNodes);
        feed.dataset.chatLatest = incoming.dataset.chatLatest;
        feed.dataset.chatVersion = incoming.dataset.chatVersion;
        if (atEnd) {
            showLatest();
        } else {
            const matching = anchor && feed.querySelector('[data-chat-message="' + anchor.dataset.chatMessage + '"]');
            if (matching) scroll.scrollTop += matching.getBoundingClientRect().top - offset;
            jump.hidden = false;
        }
        if (focusMessage) {
            const target = feed.querySelector('[data-chat-message="' + focusMessage + '"] .chat-message-menu > summary');
            (target || scroll).focus({ preventScroll: true });
        }
    }

    let syncStamp = '';
    async function fetchUpdates() {
        try {
            const url = new URL(location.href);
            url.searchParams.set('refresh', '1');
            if (syncStamp) url.searchParams.set('since', syncStamp);
            const response = await fetch(url, { cache: 'no-store', redirect: 'error' });
            if (response.status === 404 && scroll) {
                location.replace(layout.querySelector('.chat-back').href);
                return;
            }
            if (response.status === 204) {
                void markRead();
                return;
            }
            if (!response.ok) return;
            const html = new DOMParser().parseFromString(await response.text(), 'text/html');
            const current = layout.querySelector('[data-chat-inbox]');
            const incoming = html.querySelector('[data-chat-inbox]');
            if (incoming && !current.contains(document.activeElement)) {
                current.replaceChildren(...incoming.childNodes);
                filterSidebar();
            }
            const roster = layout.querySelector('[data-chat-roster]');
            const otherRoster = html.querySelector('[data-chat-roster]');
            if (roster && otherRoster && !roster.open && !roster.contains(document.activeElement) &&
                    roster.dataset.chatRoster !== otherRoster.dataset.chatRoster) {
                roster.replaceWith(otherRoster);
            }
            syncStamp = current.contains(document.activeElement) || roster?.open || roster?.contains(document.activeElement)
                ? '' : html.querySelector('[data-chat-sync]')?.dataset.chatSync || '';
            updateFeed(html.querySelector('[data-chat-latest]'));
            void markRead();
        } catch {
            // Retry on the next visibility change or poll.
        }
    }

    function refresh() {
        if (document.hidden) return;
        pendingRefresh ||= fetchUpdates().finally(() => { pendingRefresh = undefined; });
        return pendingRefresh;
    }

    layout.addEventListener('submit', async event => {
        const form = event.target;
        if (form.matches('[data-chat-remove-member]')) {
            if (!window.confirm('Gỡ thành viên này khỏi nhóm?')) event.preventDefault();
            return;
        }
        if (!form.matches('[data-chat-mutation]')) return;
        const action = event.submitter?.value;
        const prompt = { recall: 'Thu hồi tin nhắn này với mọi người?', delete: 'Xóa tin nhắn này phía bạn?' }[action];
        if (prompt && !window.confirm(prompt)) {
            event.preventDefault();
            return;
        }
        if (!feed) return;
        event.preventDefault();
        if (mutating) return;
        mutating = true;
        const data = new URLSearchParams(new FormData(form));
        if (event.submitter?.name) data.set(event.submitter.name, event.submitter.value);
        data.set('background', '1');
        status.textContent = '';
        try {
            const response = await fetch(form.getAttribute('action'), { method: 'POST', body: data, redirect: 'error' });
            if (response.status !== 204) throw new Error('Chat action unavailable');
        } catch {
            status.textContent = 'Chưa lưu được thao tác. Vui lòng thử lại.';
        } finally {
            await pendingRefresh;
            await refresh();
            mutating = false;
        }
    });

    setInterval(refresh, 12000);
    document.addEventListener('visibilitychange', refresh);
    window.addEventListener('online', refresh);
    window.addEventListener('pageshow', event => { if (event.persisted) refresh(); });
})();
