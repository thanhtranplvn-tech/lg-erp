(() => {
    const form = document.querySelector('[data-costing-form]');
    if (!form) return;
    const {initial, books, materials} = JSON.parse(document.querySelector('#cost-data').value);
    const book = document.querySelector('#cost-book');
    const products = document.querySelector('#cost-products');
    const terms = document.querySelector('#cost-terms');
    const error = document.querySelector('#cost-error');
    const productTemplate = document.querySelector('#cost-product');
    const lineTemplate = document.querySelector('#cost-line');
    const dialog = document.querySelector('#cost-picker');
    const search = document.querySelector('#cost-search');
    const options = document.querySelector('#cost-options');
    const result = document.querySelector('#cost-results');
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

    function refreshProfiles(product, current) {
        const select = product.querySelector('[data-field="profile"]');
        const profiles = books[book.value]?.profiles ?? [];
        select.replaceChildren(new Option('Chọn dạng gia công', ''));
        profiles.forEach((profile, index) => select.add(new Option(`${profile.form} · ${profile.pack}`, String(index))));
        select.add(new Option('Nhập chi phí gia công riêng', 'manual'));
        select.value = current || (profiles.length ? '' : 'manual');
    }

    function addMaterial(product, values) {
        const material = materials[values.material];
        if (!material) return;
        const line = lineTemplate.content.firstElementChild.cloneNode(true);
        const price = material.price === null ? 'Chưa có giá vốn' : `${format.format(material.price)} đ/${material.unit}`;
        line.querySelector('[data-material-label]').textContent = `${material.code} · ${material.name} · ${price}`;
        const packaging = material.kind === 'packaging';
        const defaults = {quantity: packaging ? '1' : '', per: '1', unit: material.unit, basis: packaging ? 'pack' : 'piece'};
        setFields(line, {...defaults, ...values});
        line.open = !Object.hasOwn(values, 'quantity');
        line.querySelector('[data-delete-material]').addEventListener('click', () => line.remove());
        product.querySelector('[data-material-lines]').append(line);
    }

    function renumber() {
        const current = [...products.children];
        current.forEach((product, index) => {
            product.querySelector('[data-product-title]').textContent = `Sản phẩm ${index + 1}`;
            product.querySelector('[data-delete-product]').disabled = current.length === 1;
        });
    }

    function addProduct(values = {}) {
        const product = productTemplate.content.firstElementChild.cloneNode(true);
        refreshProfiles(product, values.profile);
        setFields(product, {rounding: '1', material_markup: '40', packaging_markup: '20', labor_margin: '28', ...values});
        for (const material of values.components ?? []) addMaterial(product, material);
        product.querySelector('[data-delete-product]').addEventListener('click', () => {
            product.remove();
            renumber();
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

    book.value = initial.book ?? '';
    terms.value = initial.terms ?? '';
    initial.products.forEach(addProduct);
    book.addEventListener('change', () => [...products.children].forEach(product => refreshProfiles(product)));
    document.querySelector('#cost-add-product').addEventListener('click', () => {
        if (products.children.length < 10) addProduct();
        else showError('Bảng tính hỗ trợ tối đa 10 sản phẩm.');
    });
    search.addEventListener('input', listMaterials);
    document.querySelector('#cost-close-picker').addEventListener('click', () => dialog.close());
    document.querySelector('#cost-confirm-materials').addEventListener('click', () => {
        if (form.querySelectorAll('[data-material-line]').length + picked.size > 50) {
            result.textContent = 'Bảng tính hỗ trợ tối đa 50 dòng vật tư.';
            return;
        }
        for (const id of picked) addMaterial(selectedProduct, {material: id});
        dialog.close();
    });
    form.addEventListener('submit', event => {
        const calculation = JSON.stringify({book: book.value, terms: terms.value,
            products: [...products.children].map(product => ({...readFields(product),
                components: [...product.querySelectorAll('[data-material-line]')].map(readFields),
            })),
        });
        if (new TextEncoder().encode(calculation).length > 16000) {
            event.preventDefault();
            showError('Bảng tính quá dài. Rút gọn ghi chú hoặc dùng hồ sơ riêng cho một số sản phẩm.');
            return;
        }
        form.elements.calculation.value = calculation;
    });
})();
