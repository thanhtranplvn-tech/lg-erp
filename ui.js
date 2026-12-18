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
        nav.prepend(search, results);
        search.oninput = () => {
            const term = normalize(search.value);
            results.replaceChildren();
            results.hidden = !term;
            if (!term) return;
            for (const {link, group, text} of links) {
                if (!text.includes(term)) continue;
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
})();
