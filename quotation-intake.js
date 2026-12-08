(() => {
    const format = new Intl.NumberFormat('vi-VN', {maximumFractionDigits: 9});
    for (const form of document.querySelectorAll('[data-quote-intake]')) {
        const value = name => form.querySelector(`[name="intake_${name}"]`).value.trim();
        const output = form.querySelector('[data-intake-conversion]');
        const refresh = () => {
            const boxes = value('lot_quantity');
            const size = value('pack_size');
            const mass = value('grams').replace(',', '.');
            const count = Number(boxes) * Number(size);
            if (!/^[1-9]\d{0,9}$/.test(boxes) || !/^[1-9]\d{0,6}$/.test(size) || !Number.isSafeInteger(count)) {
                output.hidden = true;
                return;
            }
            const inner = value('inner_unit') || 'đơn vị trực tiếp';
            const net = /^(?:\d+)(?:\.\d{1,6})?$/.test(mass) && Number(mass) > 0
                ? ` · ${format.format(count * Number(mass) / 1000)} kg tịnh trước hao hụt` : '';
            output.textContent = `Quy đổi lô đầu ${format.format(count)} ${inner}${net}`;
            output.hidden = false;
        };
        form.addEventListener('input', refresh);
        refresh();
    }
})();

(() => {
    const format = new Intl.NumberFormat('vi-VN');
    const whole = (value, limit) => /^[0-9]{1,10}$/.test(value) && Number(value) > 0 && Number(value) <= limit
        ? BigInt(value) : null;

    function grams(value) {
        const match = /^([0-9]{1,7})(?:[.,]([0-9]{1,6}))?$/.exec(value);
        if (!match) return null;
        const amount = BigInt(match[1]) * 1000000n + BigInt((match[2] || '').padEnd(6, '0'));
        return amount > 0n && amount <= 1000000000000n ? amount : null;
    }

    function kiloText(micro) {
        const fraction = String(micro % 1000000000n).padStart(9, '0').replace(/0+$/, '');
        return format.format(micro / 1000000000n) + (fraction ? ',' + fraction : '');
    }

    for (const root of document.querySelectorAll('[data-request-editor]')) {
        const editor = root.querySelector('[data-quote-products]');
        const items = editor.querySelector('[data-request-items]');
        const template = editor.querySelector('[data-request-template]');
        const output = editor.querySelector('[name="quotation_products"]');
        const config = JSON.parse(editor.querySelector('[data-request-config]').value);
        const switcher = root.querySelector('[data-request-switch]');
        const legacy = root.querySelector('[data-request-legacy]');
        const add = editor.querySelector('[data-request-add]');
        const error = editor.querySelector('[data-request-error]');
        const materialTemplate = editor.querySelector('[data-request-material-template]');
        const materialOptions = editor.querySelector('#quote-request-material-options');
        const catalog = new Map();
        let catalogRequest;
        const lookup = value => catalog.get(value.trim().toLocaleLowerCase('vi'));

        function loadCatalog() {
            catalogRequest ??= fetch(config.catalog_url)
                .then(response => {
                    if (!response.ok) throw new Error('Material lookup failed');
                    return response.json();
                })
                .then(data => {
                    const options = document.createDocumentFragment();
                    for (const [id, item] of Object.entries(data)) {
                        const entry = {...item, id};
                        catalog.set(item.label.toLocaleLowerCase('vi'), entry);
                        catalog.set(item.code.toLocaleLowerCase('vi'), entry);
                        options.append(new Option('', item.label));
                    }
                    materialOptions.replaceChildren(options);
                })
                .catch(() => { catalogRequest = null; });
        }

        function setError(message) {
            error.textContent = message;
            error.hidden = !message;
            if (message) error.scrollIntoView({block: 'nearest'});
        }

        function field(row, key) {
            return row.querySelector('[data-request-field="' + key + '"]');
        }

        function read(row) {
            const scalars = [...row.querySelectorAll('[data-request-field]')].filter(input => !input.disabled);
            return {
                ...Object.fromEntries(scalars.map(input => [input.dataset.requestField, input.value.trim()])),
                extras: [...row.querySelectorAll('[data-request-extra]:checked')].filter(input => !input.disabled).map(input => input.value),
                material_requests: [...row.querySelectorAll('[data-request-material]')].map(material => {
                    const fields = Object.fromEntries([...material.querySelectorAll('[data-material-field]')]
                        .map(input => [input.dataset.materialField, input.value.trim()]));
                    const savedId = material.dataset.savedLabel === fields.label ? material.dataset.savedId : '';
                    return {...fields, material_id: lookup(fields.label)?.id || savedId};
                }),
            };
        }

        function appendMaterial(row, value = {}, focus = false) {
            const line = materialTemplate.content.firstElementChild.cloneNode(true);
            const name = line.querySelector('[data-material-field="label"]');
            const kind = line.querySelector('[data-material-field="kind"]');
            const unit = line.querySelector('[data-material-field="unit"]');
            for (const input of line.querySelectorAll('[data-material-field]')) {
                const key = input.dataset.materialField;
                if (typeof value[key] === 'string') input.value = value[key];
            }
            if (value.code && value.material_id) name.value = value.code + ' · ' + name.value;
            line.dataset.savedId = value.material_id || '';
            line.dataset.savedLabel = name.value.trim();
            if (!value.supplier) line.querySelector('[data-material-field="supplier"]').value = 'pending';
            name.addEventListener('focus', loadCatalog);
            name.addEventListener('change', () => {
                const item = lookup(name.value);
                if (!item) return;
                name.value = item.label;
                kind.value = item.kind;
                if (!unit.value.trim()) unit.value = item.unit;
            });
            const addMaterial = row.querySelector('[data-request-add-material]');
            line.querySelector('[data-request-remove-material]').addEventListener('click', () => {
                line.remove();
                setError('');
                addMaterial.focus();
            });
            row.querySelector('[data-request-materials]').append(line);
            if (focus) name.focus();
        }

        function fitsMaterials(additions) {
            if (items.querySelectorAll('[data-request-material]').length + additions <= config.material_limit) return true;
            setError('Phiếu hỗ trợ tối đa ' + config.material_limit + ' dòng vật tư.');
            return false;
        }

        function visible(row, name, show, required = false) {
            const group = row.querySelector('[data-request-group="' + name + '"]');
            group.hidden = !show;
            for (const input of group.querySelectorAll('input, select, textarea')) {
                input.disabled = !show;
                input.required = show && required;
            }
        }

        function label(row, key, caption) {
            field(row, key).parentElement.querySelector('[data-request-label]').textContent = caption;
        }

        function preview(row, form, pack) {
            const output = row.querySelector('[data-request-total]');
            output.textContent = '';
            if (!form) return;
            const value = read(row);
            const lot = whole(value.lot, 1000000000);
            const blister = value.package === 'blister';
            const capsule = value.kind === 'capsule';
            const pills = !form[2];
            const stockMold = capsule && blister && value.strip !== 'custom';
            const count = pills ? whole(stockMold ? value.strip : value.per_pack, 1000000) : 1n;
            const packs = value.sale === 'box' ? whole(blister ? value.tablets_box : value.per_box, 1000000) : 1n;
            const mold = blister ? (stockMold ? ' · KHVT xác nhận khuôn theo cỡ nang' : ' · Cần báo phí khuôn ép vỉ') : '';
            if (blister && value.sale === 'box' && packs && count && packs % count !== 0n) {
                output.textContent = 'Số viên/hộp phải chia hết cho số viên/vỉ.';
                return;
            }
            if (!value.sale || !lot || !count || !packs) {
                output.textContent = mold ? mold.slice(3) : '';
                return;
            }
            const direct = lot * (blister && value.sale === 'box' ? packs / count : packs);
            const net = form[2] ? grams(value.net) : null;
            const countText = pills ? ' · ' + format.format(direct * count) + ' viên' : '';
            const netText = net ? ' · ' + kiloText(direct * net) + ' ' + (form[2] === 'ml' ? 'lít' : 'kg') + ' tịnh' : '';
            output.textContent = format.format(direct) + ' ' + pack + countText + netText + mold;
        }

        function assign(row, value) {
            for (const input of row.querySelectorAll('[data-request-field]')) {
                const key = input.dataset.requestField;
                if (key !== 'package' && typeof value[key] === 'string') input.value = value[key];
            }
            for (const check of row.querySelectorAll('[data-request-extra]')) {
                check.checked = Array.isArray(value.extras) && value.extras.includes(check.value);
            }
            updateShape(row, value.package);
        }

        function updateShape(row, preferred) {
            const kind = field(row, 'kind').value;
            const form = config.forms[kind];
            const packSelect = field(row, 'package');
            const selected = preferred || packSelect.value;
            const choices = form?.[1] || [];
            packSelect.replaceChildren(...choices.map(key => new Option(config.packages[key], key)));
            packSelect.value = choices.includes(selected) ? selected : choices[0] || '';
            const pack = config.packages[packSelect.value] || 'bao bì';
            const sale = field(row, 'sale');
            sale.querySelector('[value=pack]').textContent = pack;
            const sellingUnit = sale.value === 'pack' ? packSelect.value : sale.value;
            const lot = field(row, 'lot');
            const alternatives = field(row, 'alternatives');
            const changedUnit = row.dataset.sellingUnit && row.dataset.sellingUnit !== sellingUnit && (lot.value || alternatives.value);
            if (changedUnit) {
                lot.value = '';
                alternatives.value = '';
            }
            row.dataset.sellingUnit = sellingUnit;
            const box = sale.value === 'box';
            const blister = packSelect.value === 'blister';
            const pills = Boolean(form && !form[2]);
            visible(row, 'capsule', kind === 'capsule', true);
            visible(row, 'shape', kind === 'tablet', true);
            visible(row, 'coating', kind === 'tablet', true);
            visible(row, 'strip', kind === 'capsule' && blister, true);
            visible(row, 'per_pack', pills && !(kind === 'capsule' && blister && field(row, 'strip').value !== 'custom'), true);
            visible(row, 'tablets_box', pills && blister && box, true);
            visible(row, 'per_box', Boolean(form) && box && !blister, true);
            visible(row, 'net', Boolean(form?.[2]), true);
            visible(row, 'extras', kind === 'tea');
            visible(row, 'bulk', field(row, 'scope').value === 'pack');
            label(row, 'net', 'Định lượng (' + (form?.[2] || 'g') + '/' + pack + ')');
            label(row, 'per_pack', 'Số viên/' + pack);
            label(row, 'per_box', 'Số ' + pack + '/hộp');
            preview(row, form, pack);
            if (changedUnit) row.querySelector('[data-request-total]').textContent = 'Đơn vị bán đã đổi. Nhập lại số lượng theo đơn vị mới.';
        }

        function renumber() {
            [...items.children].forEach((row, index) => {
                row.querySelector('[data-request-title]').textContent = 'Sản phẩm ' + (index + 1);
                row.querySelector('[data-request-remove]').disabled = items.children.length === 1;
                row.querySelector('[data-request-copy]').disabled = items.children.length >= config.maximum;
            });
            add.disabled = items.children.length >= config.maximum;
        }

        function append(data = {}, after = null, focus = false) {
            if (items.children.length >= config.maximum) return;
            const row = template.content.firstElementChild.cloneNode(true);
            for (const key of ['name', 'kind', 'package', 'sale', 'scope', 'lot']) field(row, key).required = true;
            assign(row, { scope: 'full', materials: 'pending', packaging: 'pending', formula_source: 'pending', ...data });
            const materials = Array.isArray(data.material_requests) ? data.material_requests : [];
            for (const value of materials) appendMaterial(row, value);
            row.querySelector('[data-request-add-material]').addEventListener('click', () => {
                if (fitsMaterials(1)) appendMaterial(row, {}, true);
            });
            row.addEventListener('change', event => {
                const target = event.target;
                const key = target.dataset.requestField;
                if (target.matches('[data-request-preset]') && config.presets[target.value]) {
                    const preset = config.presets[target.value];
                    for (const key of ['net', 'per_box', 'per_pack', 'tablets_box', 'capsule', 'strip', 'shape', 'coating']) {
                        field(row, key).value = '';
                    }
                    assign(row, { scope: 'full', ...preset });
                    target.value = '';
                } else {
                    if (key === 'kind' || key === 'package') {
                        for (const name of ['per_pack', 'per_box', 'tablets_box', 'strip']) field(row, name).value = '';
                        if (key === 'kind') field(row, 'net').value = '';
                    }
                    if (key === 'kind') field(row, 'scope').value = target.value === 'jelly' ? 'pack' : 'full';
                    updateShape(row);
                }
            });
            row.addEventListener('input', () => {
                const form = config.forms[field(row, 'kind').value];
                preview(row, form, config.packages[field(row, 'package').value]);
            });
            row.querySelector('[data-request-remove]').addEventListener('click', () => {
                row.remove();
                renumber();
                add.focus();
            });
            row.querySelector('[data-request-copy]').addEventListener('click', () => {
                const data = read(row);
                if (fitsMaterials(data.material_requests.length)) append(data, row, true);
            });
            if (after) after.after(row);
            else items.append(row);
            renumber();
            if (focus) field(row, 'name').focus();
        }

        let saved = [];
        try { saved = JSON.parse(output.value || '[]'); } catch {}
        for (const row of (Array.isArray(saved) ? saved : []).slice(0, config.maximum)) {
            if (row && typeof row === 'object') append(row);
        }
        if (!items.children.length) append({ name: config.seed });
        let active = root.dataset.startProducts === 'true';
        function setMode() {
            editor.disabled = !active;
            editor.hidden = !active;
            legacy.disabled = active;
            legacy.hidden = active;
            switcher.hidden = false;
            switcher.textContent = active ? 'Nhập một sản phẩm dạng chữ' : 'Nhập danh sách theo quy cách';
        }
        switcher.addEventListener('click', () => { active = !active; setMode(); });
        add.addEventListener('click', () => append({}, null, true));
        root.closest('form').addEventListener('submit', event => {
            if (!active) return;
            const value = JSON.stringify([...items.children].map(read));
            if (new TextEncoder().encode(value).length > config.max_input) {
                event.preventDefault();
                setError('Phiếu dài quá giới hạn. Rút gọn ghi chú để tiếp tục.');
                return;
            }
            output.value = value;
        });
        setMode();
    }
})();
