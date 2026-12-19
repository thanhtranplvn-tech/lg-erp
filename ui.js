(() => {
    const normalize = text => text.toLowerCase().normalize('NFD').replace(/\p{M}/gu, '').replaceAll('đ', 'd').trim();

    function searchBox(label, className) {
        const input = document.createElement('input');
        input.type = 'search';
        input.className = className;
        input.placeholder = label;
        input.setAttribute('aria-label', label);
        input.autocomplete = 'off';
        return input;
    }

    const synonyms = {
        '/quotations': 'tính giá chi phí gia công báo giá',
        '/records/document-submissions': 'trình ký phê duyệt',
        '/records/legal-documents': 'catalogue catalog sale kit hồ sơ năng lực chứng nhận',
        '/module/ra': 'công bố sản phẩm RA',
        '/module/warehouse': 'KHVT kho',
        '/deliveries': 'giao nhận xuất kho',
        '/crm': 'CRM chăm sóc khách hàng',
    };
    // Index only links rendered for this account. Never load a directory of other modules.
    for (const nav of document.querySelectorAll('.desktop-navigation, .erp-home-drawer-panel')) {
        const links = [...nav.querySelectorAll('a')].map(link => {
            const group = link.closest('details.nav-section')?.querySelector('summary')?.textContent || '';
            return {link, group, text: normalize([group, link.textContent, synonyms[link.pathname]].join(' '))};
        });
        const search = searchBox('Tìm chức năng', 'nav-search');
        const results = document.createElement('div');
        results.className = 'nav-matches';
        results.hidden = true;
        if (nav.classList.contains('desktop-navigation')) {
            const box = document.createElement('div');
            box.className = 'nav-finder';
            const hint = document.createElement('kbd');
            hint.textContent = 'Ctrl K';
            hint.setAttribute('aria-hidden', 'true');
            search.setAttribute('aria-keyshortcuts', 'Control+k Meta+k');
            box.append(search, hint);
            nav.prepend(box, results);
            document.addEventListener('keydown', event => {
                if (!(event.ctrlKey || event.metaKey) || event.key.toLowerCase() !== 'k' ||
                    event.shiftKey || event.altKey || !search.getClientRects().length ||
                    document.querySelector('dialog[open]') ||
                    event.target.closest('textarea, [contenteditable=true]')) return;
                event.preventDefault();
                search.focus();
                search.select();
            });
        } else {
            nav.prepend(search, results);
        }
        search.oninput = () => {
            const term = normalize(search.value);
            results.replaceChildren();
            results.hidden = !term;
            if (!term) return;
            const words = term.split(/\s+/);
            for (const {link, group, text} of links) {
                if (!words.every(word => text.includes(word))) continue;
                const match = document.createElement('a');
                match.href = link.href;
                match.textContent = link.textContent;
                if (group) {
                    const caption = document.createElement('small');
                    caption.textContent = group;
                    match.prepend(caption);
                }
                results.append(match);
            }
            if (!results.childElementCount) results.textContent = 'Chưa tìm thấy chức năng.';
        };
        search.onkeydown = event => {
            if (event.key === 'Enter' && results.childElementCount === 1) results.firstElementChild.click();
        };
    }
    for (const popup of document.querySelectorAll('.erp-home-drawer, .desk-more')) {
        document.addEventListener('click', event => {
            if (popup.open && (!popup.contains(event.target) || event.target.closest('a'))) popup.open = false;
        });
        document.addEventListener('keydown', event => {
            if (event.key !== 'Escape' || !popup.open || event.target.value) return;
            popup.open = false;
            popup.querySelector('summary').focus();
        });
    }
    for (const list of document.querySelectorAll('.record-results')) {
        const rows = [...list.querySelectorAll('.work-row')];
        if (rows.length < 2) continue;
        const search = searchBox('Tìm mã, tên hồ sơ hoặc người phụ trách', 'record-search');
        const empty = document.createElement('p');
        empty.setAttribute('role', 'status');
        empty.hidden = true;
        empty.textContent = 'Không có hồ sơ phù hợp trong bộ lọc này.';
        list.prepend(search, empty);
        const labels = rows.map(row => normalize(row.textContent));
        search.oninput = () => {
            const term = normalize(search.value);
            rows.forEach((row, index) => { row.hidden = !labels[index].includes(term); });
            empty.hidden = rows.some(row => !row.hidden);
        };
    }
    const editor = document.querySelector('details#record-update');
    if (editor) {
        function editRecord() {
            editor.open = true;
            editor.querySelector('summary').focus({preventScroll: true});
            editor.scrollIntoView({block: 'start'});
        }
        document.querySelector('a[href="#record-update"]')?.addEventListener('click', event => {
            if (!event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey) editRecord();
        });
        const followHash = () => {
            if (location.hash === '#record-update') editRecord();
        };
        window.addEventListener('hashchange', followHash);
        followHash();
    }

    // Keep real table headers for assistive technology. Collapse only simple, known tables.
    const tables = '.operations-table, .request-costs table, .procurement-materials table';
    for (const table of document.querySelectorAll(tables)) {
        const headings = [...table.tHead.rows[0].cells].map(cell => cell.textContent.trim());
        table.setAttribute('role', 'table');
        for (const group of table.children) {
            if (!group.rows) continue;
            group.setAttribute('role', 'rowgroup');
            for (const row of group.rows) {
                row.setAttribute('role', 'row');
                let col = 0;
                for (const cell of row.cells) {
                    cell.setAttribute('role', cell.tagName === 'TD' ? 'cell' :
                        group === table.tHead ? 'columnheader' : 'rowheader');
                    if (col && cell.colSpan === 1 && group !== table.tHead) {
                        const label = document.createElement('span');
                        label.className = 'compact-label';
                        label.setAttribute('aria-hidden', 'true');
                        label.textContent = headings[col];
                        cell.prepend(label);
                    }
                    col += cell.colSpan;
                }
            }
        }
        table.classList.add('compact-table');
    }
})();
