(() => {
    const form = document.querySelector('[data-costing-form]');
    if (!form) return;
    const {initial, books, materials, requested, groups} = JSON.parse(document.querySelector('#cost-data').value);
    const book = document.querySelector('#cost-book');
    const products = document.querySelector('#cost-products');
    const terms = document.querySelector('#cost-terms');
    const error = document.querySelector('#cost-error');
    const productTemplate = document.querySelector('#cost-product');
    const quantityTemplate = document.querySelector('#cost-quantity');
    const lineTemplate = document.querySelector('#cost-line');
    const dialog = document.querySelector('#cost-picker');
    const search = document.querySelector('#cost-search');
    const options = document.querySelector('#cost-options');
    const result = document.querySelector('#cost-results');
    const approvePreview = document.querySelector('button[form="cost-quotation"][value="submit"]');
    const staleMessage = document.querySelector('#cost-preview-stale');
    const view = form.elements.cost_view;
    const tabs = [...form.querySelectorAll('[data-cost-view]')];
    const maxQuantityLevels = Number(form.dataset.maxQuantityLevels);
    const format = new Intl.NumberFormat('vi-VN');
    let selectedProduct;
    const picked = new Set();

    function setFields(scope, values) {
        for (const input of scope.querySelectorAll('[data-field]')) {
            const value = values[input.dataset.field];
            if (input.type === 'checkbox') input.checked = value === true;
            else if (typeof value === 'string') input.value = value;
        }
    }

    function readFields(scope) {
        const material = scope.matches('[data-material-line]') ? scope : null;
        return Object.fromEntries([...scope.querySelectorAll('[data-field]')]
            .filter(input => input.closest('[data-material-line]') === material)
            .map(input => [input.dataset.field, input.type === 'checkbox' ? input.checked : input.value]));
    }

    function showError(message) {
        error.hidden = !message;
        error.textContent = message;
        if (message) error.scrollIntoView({block: 'nearest'});
    }

    function markPreviewStale() {
        if (!approvePreview) return;
        approvePreview.disabled = true;
        staleMessage.hidden = false;
    }

    function showView(name) {
        view.value = name;
        for (const tab of tabs) tab.setAttribute('aria-pressed', String(tab.dataset.costView === name));
        for (const panel of form.querySelectorAll('[data-cost-panel]')) panel.hidden = panel.dataset.costPanel !== name;
    }

    function updateQuantityButtons(product) {
        const rows = [...product.querySelectorAll('[data-quantity-option]')];
        const locked = Boolean(requestFor(product));
        rows.forEach((row, index) => {
            const remove = row.querySelector('[data-remove-quantity]');
            remove.disabled = locked || rows.length === 1;
            remove.setAttribute('aria-label', `Bỏ mức số lượng ${index + 1}`);
        });
        product.querySelector('[data-add-quantity]').disabled = locked || rows.length >= maxQuantityLevels;
    }

    function addQuantity(product, values = {}) {
        const row = quantityTemplate.content.firstElementChild.cloneNode(true);
        row.querySelector('[data-quantity]').value = values.quantity ?? '';
        row.querySelector('[data-quantity]').readOnly = Boolean(requestFor(product));
        row.querySelector('[data-quantity-note]').value = values.note ?? '';
        row.querySelector('[data-remove-quantity]').addEventListener('click', () => {
            row.remove();
            updateQuantityButtons(product);
            markPreviewStale();
        });
        product.querySelector('[data-quantity-options]').append(row);
        updateQuantityButtons(product);
        return row;
    }

    function refreshProfiles(product, current) {
        const select = product.querySelector('[data-field="profile"]');
        const profiles = books[book.value]?.profiles ?? [];
        select.replaceChildren(new Option('Chọn dạng gia công', ''));
        profiles.forEach((profile, index) => select.add(new Option(`${profile.form} · ${profile.pack}`, String(index))));
        select.add(new Option('Nhập chi phí gia công riêng', 'manual'));
        select.value = current || (profiles.length ? '' : 'manual');
        refreshLaborBasis(product);
    }

    function requestFor(product) {
        return requested[Number(product.querySelector('[data-field="intake_line"]').value) - 1];
    }

    function bases(request, sale) {
        const labels = {piece: request?.piece_unit || 'Đơn vị gia công', pack: sale || 'Thành phẩm', lot: 'lô'};
        if (request) labels.package = 'Bao bì trực tiếp · ' + request.package_unit;
        if (request?.net_per_sale) labels.net = request.net_unit + ' tịnh';
        return labels;
    }

    function refreshLaborBasis(product) {
        const request = requestFor(product);
        const select = product.querySelector('[data-field="labor_basis"]');
        const profile = product.querySelector('[data-field="profile"]').value;
        select.disabled = !request || profile !== 'manual';
        if (select.disabled) select.value = 'piece';
    }

    function placeMaterial(product, line, group) {
        const current = line.parentElement;
        const target = product.querySelector(`[data-material-group="${group}"]`);
        if (current === target) return;
        target.append(line);
        target.hidden = false;
        if (current && !current.querySelector('[data-material-line]')) current.hidden = true;
    }

    function addMaterial(product, values) {
        const material = materials[values.material];
        if (!material) return;
        const line = lineTemplate.content.firstElementChild.cloneNode(true);
        const price = material.price === null ? 'Chưa có giá vốn' : `${format.format(material.price)} đ/${material.unit}`;
        line.querySelector('[data-material-label]').textContent = `${material.code} · ${material.name} · ${price}`;
        const packaging = material.kind === 'packaging';
        const request = requestFor(product);
        const actual = request && material.unit.trim().toLowerCase() === request.package_unit;
        const defaultBasis = packaging ? (actual ? 'package' : 'pack') : 'piece';
        const group = line.querySelector('[data-field="group"]');
        const allowedGroups = Object.entries(groups).filter(([, [, kind]]) => !kind || kind === material.kind);
        group.replaceChildren(...allowedGroups.map(([key, [label]]) => new Option(label, key)));
        const basisSelect = line.querySelector('[data-field="basis"]');
        const labels = bases(request, product.querySelector('[data-field="unit"]').value);
        basisSelect.replaceChildren(...Object.entries(labels).map(([value, label]) => new Option(label, value)));
        const defaults = {per: '1', unit: material.unit, basis: defaultBasis};
        setFields(line, {...defaults, ...values});
        if (!allowedGroups.some(([key]) => key === values.group)) group.value = packaging ? 'packaging' : 'ingredient';
        line.open = !values.quantity;
        group.addEventListener('change', () => {
            placeMaterial(product, line, group.value);
            group.focus();
            markPreviewStale();
        });
        line.querySelector('[data-delete-material]').addEventListener('click', () => {
            const container = line.parentElement;
            line.remove();
            container.hidden = !container.querySelector('[data-material-line]');
            markPreviewStale();
        });
        placeMaterial(product, line, group.value);
        return line;
    }

    function addRequestedMaterials(product, request) {
        const rows = request?.values.material_requests || [];
        if (!rows.length) return;
        const button = product.querySelector('[data-import-request-materials]');
        const status = product.querySelector('[data-request-material-status]');
        const ids = [...new Set(rows.filter(row => row.material_id && materials[row.material_id]?.kind === row.kind)
            .map(row => row.material_id))];
        status.hidden = false;
        if (rows.some(row => !ids.includes(row.material_id))) {
            status.textContent = 'Đối chiếu các dòng chỉ có tên hoặc mã đã ngừng dùng trong Phiếu đầu vào Kinh doanh.';
        } else {
            status.textContent = 'Có ' + ids.length + ' mã vật tư từ phiếu Kinh doanh.';
        }
        button.hidden = !ids.length;
        button.addEventListener('click', () => {
            const present = new Set([...product.querySelectorAll('[data-field="material"]')].map(field => field.value));
            const next = ids.filter(id => !present.has(id));
            if (form.querySelectorAll('[data-material-line]').length + next.length > 50) {
                status.textContent = 'Bảng tính hỗ trợ tối đa 50 dòng vật tư.';
                return;
            }
            if (!next.length) {
                status.textContent = 'Các mã vật tư đã có trên dòng sản phẩm này.';
                return;
            }
            const lines = next.map(id => addMaterial(product, {material: id, quantity: ''}));
            status.textContent = 'Đã thêm ' + next.length + ' mã. Nhập định mức và xác nhận tồn, bên cấp trước khi tính.';
            markPreviewStale();
            lines[0].querySelector('[data-field="quantity"]').focus();
        });
    }

    function renumber() {
        const current = [...products.children];
        current.forEach((product, index) => {
            const name = product.querySelector('[data-field="name"]').value.trim();
            product.querySelector('[data-product-title]').textContent = `Sản phẩm ${index + 1}` + (name ? ' · ' + name : '');
            product.querySelector('[data-delete-product]').disabled = Boolean(requestFor(product)) || current.length === 1;
        });
    }

    function addProduct(values = {}) {
        const product = productTemplate.content.firstElementChild.cloneNode(true);
        product.querySelector('[data-field="intake_line"]').value = values.intake_line || '';
        const request = requestFor(product);
        const labor = product.querySelector('[data-field="labor_basis"]');
        labor.replaceChildren(...Object.entries(bases(request, values.unit)).map(([value, label]) => new Option(label, value)));
        product.querySelector('[data-labor-unit]').hidden = !request;
        product.querySelector('[data-mold-fields]').hidden = !request?.mold;
        refreshProfiles(product, values.profile);
        setFields(product, {rounding: '1', material_markup: '40', packaging_markup: '20', labor_margin: '28', ...values});
        refreshLaborBasis(product);
        if (request) {
            for (const key of ['name', 'specification', 'unit', 'pack_size']) product.querySelector('[data-field="' + key + '"]').readOnly = true;
        }
        product.querySelector('[data-field="profile"]').addEventListener('change', () => refreshLaborBasis(product));
        const saved = Array.isArray(values.quantity_options)
            ? values.quantity_options.filter(option => option && typeof option === 'object')
            : String(values.quantities ?? '').trim().split(/\s+/).filter(Boolean).map(quantity => ({quantity}));
        for (const option of saved.length ? saved.slice(0, maxQuantityLevels) : [{}]) addQuantity(product, option);
        product.querySelector('[data-add-quantity]').addEventListener('click', () => {
            addQuantity(product).querySelector('[data-quantity]').focus();
            markPreviewStale();
        });
        const lines = product.querySelector('[data-material-lines]');
        for (const [key, [label]] of Object.entries(groups)) {
            const section = document.createElement('section');
            section.dataset.materialGroup = key;
            section.hidden = true;
            const title = document.createElement('h4');
            title.textContent = label;
            section.append(title);
            lines.append(section);
        }
        for (const material of values.components ?? []) addMaterial(product, material);
        addRequestedMaterials(product, request);
        product.querySelector('[data-delete-product]').addEventListener('click', () => {
            product.remove();
            renumber();
            markPreviewStale();
        });
        product.querySelector('[data-pick-material]').addEventListener('click', () => {
            selectedProduct = product;
            picked.clear();
            search.value = '';
            listMaterials();
            dialog.showModal();
            search.focus();
        });
        products.append(product);
        renumber();
    }

    function searchable(value) {
        return value.toLowerCase().normalize('NFD').replace(/\p{M}/gu, '').replaceAll('đ', 'd');
    }

    function listMaterials() {
        const query = searchable(search.value.trim());
        const added = new Set([...selectedProduct.querySelectorAll('[data-field="material"]')].map(input => input.value));
        const matches = Object.entries(materials).filter(([id, item]) => !added.has(id) &&
            searchable(`${item.code} ${item.name} ${item.pack}`).includes(query));
        options.replaceChildren();
        for (const [id, item] of matches.slice(0, 80)) {
            const label = document.createElement('label');
            label.className = 'quote-check';
            const check = document.createElement('input');
            check.type = 'checkbox';
            check.checked = picked.has(id);
            check.addEventListener('change', () => {
                if (check.checked) picked.add(id);
                else picked.delete(id);
                result.textContent = `${picked.size} đã chọn · ${matches.length} vật tư tìm thấy`;
            });
            label.append(check, `${item.code} · ${item.name} (${item.unit})`);
            options.append(label);
        }
        result.textContent = `${picked.size} đã chọn · ${matches.length} vật tư tìm thấy${matches.length > 80 ? ' · Tìm tên để thu hẹp' : ''}`;
    }

    function insertNote(editor) {
        const textarea = editor.querySelector('[data-note-text]');
        const select = editor.querySelector('[data-note-template]');
        const status = editor.querySelector('[data-note-status]');
        const phrase = select.value;
        const group = select.selectedOptions[0].dataset.noteGroup;
        const lines = textarea.value.split('\n').map(line => line.trim());
        const next = [textarea.value.trimEnd(), phrase].filter(Boolean).join('\n');
        status.hidden = false;
        if (!phrase) {
            status.textContent = 'Chọn câu mẫu trước khi chèn.';
        } else if (lines.includes(phrase)) {
            status.textContent = 'Câu này đã có trong ghi chú.';
        } else if ([...select.options].some(option => option.dataset.noteGroup === group && lines.includes(option.value))) {
            status.textContent = `Ghi chú đã có câu mẫu về ${group}. Sửa hoặc bỏ câu cũ trước khi chèn câu khác.`;
        } else if (next.length > textarea.maxLength) {
            status.textContent = 'Ghi chú đã gần đầy. Rút gọn nội dung rồi chèn thêm.';
        } else {
            textarea.value = next;
            select.value = '';
            status.textContent = 'Đã chèn câu mẫu.';
            markPreviewStale();
        }
    }

    book.value = initial.book ?? '';
    terms.value = initial.terms ?? '';
    initial.products.forEach(addProduct);
    showView(view.value);
    for (const tab of tabs) tab.addEventListener('click', () => showView(tab.dataset.costView));
    book.addEventListener('change', () => [...products.children].forEach(product => refreshProfiles(product)));
    document.querySelector('#cost-add-product').addEventListener('click', () => {
        if (products.children.length < 10) {
            addProduct();
            showView(view.value);
            markPreviewStale();
        } else showError('Bảng tính hỗ trợ tối đa 10 sản phẩm.');
    });
    search.addEventListener('input', listMaterials);
    document.querySelector('#cost-close-picker').addEventListener('click', () => dialog.close());
    document.querySelector('#cost-confirm-materials').addEventListener('click', () => {
        if (form.querySelectorAll('[data-material-line]').length + picked.size > 50) {
            result.textContent = 'Bảng tính hỗ trợ tối đa 50 dòng vật tư.';
            return;
        }
        for (const id of picked) addMaterial(selectedProduct, {material: id});
        if (picked.size) markPreviewStale();
        dialog.close();
    });
    form.addEventListener('click', event => {
        const insert = event.target.closest('[data-insert-note]');
        if (insert) insertNote(insert.closest('[data-note-editor]'));
    });
    form.addEventListener('input', event => {
        if (event.target.matches('[data-field="name"]')) renumber();
        if (event.target.matches('[data-field], [data-quantity], [data-quantity-note], #cost-terms, #cost-book, [name="valid_until"], [name="lead_time"]')) {
            markPreviewStale();
        }
    });
    form.addEventListener('invalid', event => {
        const panel = event.target.closest('[data-cost-panel]');
        if (panel?.hidden) showView(panel.dataset.costPanel);
    }, true);
    form.addEventListener('submit', event => {
        const calculation = JSON.stringify({book: book.value, terms: terms.value,
            products: [...products.children].map(product => ({...readFields(product),
                quantity_options: [...product.querySelectorAll('[data-quantity-option]')].map(row => ({
                    quantity: row.querySelector('[data-quantity]').value,
                    note: row.querySelector('[data-quantity-note]').value,
                })),
                components: [...product.querySelectorAll('[data-material-line]')].map(readFields),
            })),
        });
        if (new TextEncoder().encode(calculation).length > Number(form.dataset.maxInput)) {
            event.preventDefault();
            showError('Bảng tính quá dài. Rút gọn ghi chú hoặc dùng hồ sơ riêng cho một số sản phẩm.');
            return;
        }
        form.elements.calculation.value = calculation;
    });
})();
