(() => {
    const integerText = value => /^[1-9][0-9]{0,2}(?:\.[0-9]{3})+$/.test(value) ? value.replaceAll('.', '') : value;
    const suffixes = {g: /\s*(?:gram|gam|gr|g)$/i, ml: /\s*ml$/i, mg: /\s*mg$/i, 'lít': /\s*(?:lít|lit|l)$/i};
    const measureText = (value = '', unit) => value.replace(suffixes[unit], '');

    for (const form of document.querySelectorAll('.quote-request-form')) {
        const customer = form.querySelector('select[name="customer_id"]');
        if (!customer) continue;
        const contact = form.elements.namedItem('intake_contact');
        const channels = form.querySelector('#quote-crm-channels');
        let selectedId = customer.value;
        customer.addEventListener('change', () => {
            if (customer.value === selectedId) return;
            const option = customer.selectedOptions[0];
            if (selectedId || !contact.value.trim()) contact.value = option?.dataset.crmContact || '';
            selectedId = customer.value;
            const available = option?.dataset.crmChannels;
            channels.textContent = available ? 'Liên hệ lưu trong CRM: ' + available : '';
            channels.hidden = !available;
        });
    }

    const conversionFormat = new Intl.NumberFormat('vi-VN', {maximumFractionDigits: 9});
    for (const form of document.querySelectorAll('[data-quote-intake]')) {
        const value = name => form.querySelector(`[name="intake_${name}"]`).value.trim();
        const output = form.querySelector('[data-intake-conversion]');
        const refresh = () => {
            const boxes = integerText(value('lot_quantity'));
            const size = integerText(value('pack_size'));
            const mass = measureText(value('grams'), 'g').replace(',', '.');
            const count = Number(boxes) * Number(size);
            if (!/^[1-9]\d{0,9}$/.test(boxes) || !/^[1-9]\d{0,6}$/.test(size) || !Number.isSafeInteger(count)) {
                output.hidden = true;
                return;
            }
            const inner = value('inner_unit') || 'đơn vị trực tiếp';
            const net = /^(?:\d+)(?:\.\d{1,6})?$/.test(mass) && Number(mass) > 0
                ? ` · ${conversionFormat.format(count * Number(mass) / 1000)} kg tịnh trước hao hụt` : '';
            output.textContent = `Quy đổi lô đầu ${conversionFormat.format(count)} ${inner}${net}`;
            output.hidden = false;
        };
        form.addEventListener('input', refresh);
        refresh();
    }
    const format = new Intl.NumberFormat('vi-VN');
    let hintId = 0;
    let fieldErrorId = 0;
    let fieldError;

    function clearFieldError() {
        if (!fieldError) return;
        const {control, message, description} = fieldError;
        message.remove();
        control.removeAttribute('aria-invalid');
        if (description) control.setAttribute('aria-describedby', description);
        else control.removeAttribute('aria-describedby');
        fieldError = null;
    }

    function showFieldError(control, message, fromServer = false) {
        if (!(control instanceof HTMLElement) || control.matches(':disabled, [type="hidden"]')) return false;
        if (control.matches('.erp-date-source')) {
            control = control.closest('.erp-date-entry').querySelector('input[type="text"]');
        }
        const label = control.closest('label');
        const container = control.closest('.quote-request-field, .erp-date-entry');
        if ((!container && !label) || control.closest('[hidden]')) return false;
        for (let panel = control.closest('details'); panel; panel = panel.parentElement.closest('details')) {
            panel.open = true;
        }
        clearFieldError();
        const description = control.getAttribute('aria-describedby');
        message.id = 'quote-request-error-' + ++fieldErrorId;
        message.className = 'quote-request-field-error';
        message.setAttribute('role', 'alert');
        if (container) container.insertBefore(message, container.querySelector(':scope > .quote-request-hint'));
        else label.after(message);
        control.setAttribute('aria-invalid', 'true');
        control.setAttribute('aria-describedby', [message.id, description].filter(Boolean).join(' '));
        fieldError = {control, message, description, fromServer};
        control.focus();
        return true;
    }

    const requestForms = document.querySelectorAll('[data-quote-request-form]');
    for (const form of requestForms) {
        let checkingFields = false;
        form.addEventListener('invalid', event => {
            const first = !checkingFields;
            if (first) {
                checkingFields = true;
                setTimeout(() => { checkingFields = false; }, 0);
            }
            const control = event.target;
            if (control.matches('.erp-date-source')) return;
            if (!first) {
                event.preventDefault();
                return;
            }
            const message = document.createElement('small');
            message.textContent = control.validity.valueMissing
                ? (control.tagName === 'SELECT' ? 'Chọn một giá trị.' : 'Nhập thông tin này.')
                : control.validationMessage;
            if (showFieldError(control, message)) event.preventDefault();
        }, true);

        const clearResolvedError = event => {
            if (fieldError?.control === event.target && (fieldError.fromServer || fieldError.control.validity.valid)) {
                clearFieldError();
            }
        };
        form.addEventListener('input', clearResolvedError);
        form.addEventListener('change', clearResolvedError);
    }

    const notice = document.querySelector('[data-quote-invalid-product], [data-quote-invalid-field]');
    const invalidField = notice?.dataset.quoteInvalidField;
    const whole = (value, limit) => {
        const digits = integerText(value);
        return /^[1-9][0-9]{0,9}$/.test(digits) && Number(digits) <= limit ? BigInt(digits) : null;
    };

    function describeFields(container) {
        for (const hint of container.querySelectorAll('[data-request-hint]')) {
            const input = hint.previousElementSibling.querySelector('input, select, textarea');
            hint.id = 'quote-intake-example-' + ++hintId;
            input.setAttribute('aria-describedby', hint.id);
        }
    }

    function microUnits(value, unit) {
        const match = /^([0-9]{1,7})(?:[.,]([0-9]{1,6}))?$/.exec(measureText(value, unit));
        if (!match) return null;
        const amount = BigInt(match[1]) * 1000000n + BigInt((match[2] || '').padEnd(6, '0'));
        return amount > 0n && amount <= 1000000000000n ? amount : null;
    }

    function scaledText(amount, places) {
        const divisor = 10n ** BigInt(places);
        const fraction = String(amount % divisor).padStart(places, '0').replace(/0+$/, '');
        return format.format(amount / divisor) + (fraction ? ',' + fraction : '');
    }

    for (const root of document.querySelectorAll('[data-request-editor]')) {
        const editor = root.querySelector('[data-quote-products]');
        const items = editor.querySelector('[data-request-items]');
        const template = editor.querySelector('[data-request-template]');
        const output = editor.querySelector('[name="quotation_products"]');
        const config = JSON.parse(editor.querySelector('[data-request-config]').value);
        const switcher = root.querySelector('[data-request-switch]');
        const mode = root.querySelector('[data-request-mode]');
        const legacy = root.querySelector('[data-request-legacy]');
        const add = editor.querySelector('[data-request-add]');
        const error = editor.querySelector('[data-request-error]');
        const materialTemplate = editor.querySelector('[data-request-material-template]');
        const layerTemplate = editor.querySelector('[data-request-layer-template]');
        const quantitySeparator = new RegExp(config.quantity_separator, 'u');
        const materialOptions = editor.querySelector('#quote-request-material-options');
        const requestForm = root.closest('form');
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
            return row.querySelector('[data-request-field="' + CSS.escape(key) + '"]');
        }

        const picker = requestForm.querySelector('[data-attachment-picker]');
        const upload = picker.querySelector('input[name="attachment"]');
        const savedNames = () => [...requestForm.querySelectorAll('[data-quote-file]:not(:checked)')]
            .map(input => input.dataset.quoteFile);
        const inlineFiles = new WeakSet();

        function documentMessage(select, text) {
            const status = select.parentElement.querySelector('[role="status"]');
            status.textContent = text;
            status.hidden = !text;
        }

        function refreshDocuments(row = editor) {
            const names = [...savedNames(), ...[...upload.files].map(file => file.name)];
            const available = [...new Set(names)];
            for (const select of row.querySelectorAll('[data-request-document]')) {
                const selected = select.value;
                const missing = selected && !available.includes(selected);
                const duplicate = selected && names.indexOf(selected) !== names.lastIndexOf(selected);
                select.replaceChildren(new Option(selected ? 'Không gắn tệp' : 'Dùng tệp đã chọn…', ''),
                    ...available.map(name => new Option(name, name)));
                if (missing) select.add(new Option(selected, selected));
                select.value = selected;
                select.hidden = !selected && !available.length;
                select.title = selected;
                const message = missing ? 'Chọn lại tệp này hoặc chọn “Không gắn tệp”.'
                    : duplicate ? 'Có hai tệp cùng tên. Bỏ bớt một tệp trong Tài liệu yêu cầu.' : '';
                select.setCustomValidity(message);
                documentMessage(select, message);
                const button = select.parentElement.querySelector('[data-document-add]');
                button.textContent = selected && !missing ? 'Chọn tệp khác' : 'Chọn từ máy';
                button.setAttribute('aria-label', button.textContent + ' · ' + select.parentElement.querySelector('[data-request-label]').textContent);
            }
        }

        // Only discard new inline uploads when their last product link is removed.
        // Saved files and general attachments stay under the user's explicit control.
        function linkedNames(except) {
            return new Set([...items.querySelectorAll('[data-request-document]')]
                .filter(select => select !== except).map(select => select.value));
        }

        function updateLinks() {
            const used = linkedNames();
            const keep = [...upload.files].filter(file => !inlineFiles.has(file) || used.has(file.name));
            if (keep.length !== upload.files.length) picker.setAttachmentFiles(keep);
            else refreshDocuments();
        }

        function attachDocument(select, file) {
            const used = linkedNames(select);
            const keep = [...upload.files].filter(f => f.name !== select.value || !inlineFiles.has(f) || used.has(f.name));
            const saved = savedNames();
            let error = '';
            if (!file.size) {
                error = 'Tệp trống. Chọn tệp có nội dung.';
            } else if (file.name.length > 160 || file.name.trim() !== file.name) {
                error = 'Đặt tên tệp tối đa 160 ký tự, bỏ khoảng trắng ở đầu và cuối tên.';
            } else if (!upload.accept.split(',').includes(file.name.slice(file.name.lastIndexOf('.')).toLowerCase())) {
                error = 'Chọn tệp có định dạng ' + upload.accept.split(',').join(', ') + '.';
            } else if (file.size > Number(picker.dataset.fileSizeLimit)) {
                error = 'Mỗi tệp tối đa ' + Number(picker.dataset.fileSizeLimit) / 1048576 + ' MB.';
            } else if (saved.includes(file.name) || keep.some(f => f.name === file.name)) {
                error = 'Tên tệp đã có. Chọn tệp trong danh sách hoặc đổi tên tệp mới.';
            } else if (saved.length + keep.length >= Number(picker.dataset.fileLimit)) {
                error = 'Đã đủ ' + picker.dataset.fileLimit + ' tệp. Bỏ bớt trong Tài liệu yêu cầu.';
            }
            if (error) {
                documentMessage(select, error);
                return;
            }
            inlineFiles.add(file);
            picker.setAttachmentFiles([...keep, file]);
            select.value = file.name;
            select.dispatchEvent(new Event('change', {bubbles: true}));
        }

        items.addEventListener('click', event => {
            const button = event.target.closest('[data-document-add]');
            if (!button) return;
            const select = button.parentElement.querySelector('[data-request-document]');
            if (!picker.setAttachmentFiles) {
                // Older browsers can only submit files through the native batch input.
                documentMessage(select, 'Chọn tất cả tệp của phiếu cùng lúc, rồi chọn tên tệp trong danh sách.');
                upload.click();
                return;
            }
            const chooser = document.createElement('input');
            chooser.type = 'file';
            chooser.accept = upload.accept;
            chooser.onchange = () => {
                if (chooser.files.length) attachDocument(select, chooser.files[0]);
            };
            chooser.click();
        });
        items.addEventListener('change', event => {
            if (event.target.matches('[data-request-document]')) updateLinks();
        });
        requestForm.addEventListener('attachmentselectionchange', () => refreshDocuments());
        requestForm.addEventListener('change', event => {
            if (event.target.matches('[data-quote-file], input[type="file"][name="attachment"]')) refreshDocuments();
        });

        function read(row, draft = false) {
            const scalars = [...row.querySelectorAll('[data-request-field]')].filter(input => draft || !input.disabled);
            return {
                ...Object.fromEntries(scalars.map(input => [input.dataset.requestField, input.value.trim()])),
                extras: [...row.querySelectorAll('[data-request-extra]:checked')].filter(input => draft || !input.disabled)
                    .map(input => input.value),
                packaging_layers: [...row.querySelectorAll('[data-request-layer]')]
                    .filter(layer => draft || !layer.querySelector('input').disabled)
                    .map(layer => Object.fromEntries([...layer.querySelectorAll('[data-layer-field]')]
                        .map(input => [input.dataset.layerField, input.value.trim()]))),
                services: [...row.querySelectorAll('[data-request-service]')].filter(select => select.value)
                    .map(select => ({kind: select.dataset.requestService, state: select.value})),
                material_requests: [...row.querySelectorAll('[data-request-material]')].map(material => {
                    const fields = Object.fromEntries([...material.querySelectorAll('[data-material-field]')]
                        .map(input => [input.dataset.materialField, input.value.trim()]));
                    const savedId = material.dataset.savedLabel === fields.label ? material.dataset.savedId : '';
                    return {...fields, material_id: lookup(fields.label)?.id || savedId};
                }),
            };
        }

        function appendLayer(row, values = {}) {
            const layer = layerTemplate.content.firstElementChild.cloneNode(true);
            describeFields(layer);
            for (const input of layer.querySelectorAll('[data-layer-field]')) {
                input.value = values[input.dataset.layerField] || '';
            }
            layer.querySelector('[data-request-layer-remove]').addEventListener('click', () => {
                const dependent = layer.nextElementSibling?.querySelector('[data-layer-field="per_parent"]')
                    || field(row, 'direct_per_layer');
                if (fieldError && layer.contains(fieldError.control)) clearFieldError();
                dependent.value = '';
                layer.remove();
                if (!row.querySelector('[data-request-layer]')) {
                    for (const key of ['per_box', 'blisters_box', 'tablets_box']) field(row, key).value = '';
                }
                updateShape(row);
                row.querySelector('[data-request-layer-add]').focus();
            });
            row.querySelector('[data-request-layers]').append(layer);
            return layer;
        }

        function layerCounts(value) {
            let cumulative = 1n;
            return value.packaging_layers.map(layer => {
                cumulative *= whole(layer.per_parent, 1000000) || 0n;
                return {name: layer.name, count: cumulative <= 1000000n ? cumulative : 0n};
            });
        }

        function directPackages(value, intermediate) {
            if (value.sale !== 'box') return 1n;
            if (intermediate.length) {
                const quantity = whole(value.direct_per_layer, 1000000) || 0n;
                const total = quantity * intermediate.at(-1).count;
                return total <= 1000000n ? total : 0n;
            }
            return whole(value.package === 'blister' ? value.blisters_box : value.per_box, 1000000);
        }

        function appendMaterial(row, value = {}, focus = false) {
            const line = materialTemplate.content.firstElementChild.cloneNode(true);
            describeFields(line);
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

        function updateExamples(row, kind, packKey, saleUnit) {
            const examples = {
                jelly: '15', water: '8', drink: '500', syrup: '100', tea: '2', granules: '4', powder: packKey === 'sachet' ? '10' : '180',
            };
            const netUnit = field(row, 'measure_unit').value || 'g';
            const netExample = netUnit === 'lít' ? '0,5' : netUnit === 'mg' ? '500' : examples[kind] || '10';
            const form = config.forms[kind];
            const pack = config.packages[packKey] || 'bao bì';
            const allowedPackages = form?.[1].map(key => config.packages[key]).join(', ');
            const unitsPerBox = {sachet: '15', filter: '20', pouch: '2', jar: '2', bottle: '2'};
            const perBox = unitsPerBox[packKey] || '2';
            const sellingUnit = saleUnit || 'đơn vị bán';
            const hints = {
                pill_mg: netUnit === 'g' ? 'Ví dụ nhập 0,5 cho viên 0,5 g.' : 'Ví dụ nhập 500 cho viên 500 mg.',
                package: allowedPackages ? `Bao bì trực tiếp phù hợp: ${allowedPackages}.` : 'Chọn dạng sản phẩm để xem loại bao bì phù hợp.',
                sale: packKey ? `Chọn Hộp nếu báo giá theo hộp, hoặc chọn ${pack} nếu báo giá theo từng ${pack}.` :
                    'Chọn đơn vị tính giá gửi khách, ví dụ Hộp nếu báo giá theo hộp.',
                net: `Ví dụ nhập ${netExample} hoặc ${netExample} ${netUnit} mỗi ${pack}.`,
                per_pack: packKey === 'blister' ? 'Ví dụ nhập 10 cho vỉ 10 viên.' : `Ví dụ nhập 60 cho ${pack} 60 viên.`,
                per_box: `Ví dụ nhập ${perBox} cho ${perBox} ${pack} mỗi hộp.`,
                lot: `Nếu lô đầu có 1.000 ${sellingUnit}, nhập 1000 hoặc 1.000.`,
                outer_quantity: `Ví dụ nhập 24 nếu một thùng có 24 ${sellingUnit}.`,
            };
            for (const [key, caption] of Object.entries(hints)) {
                field(row, key).closest('.quote-request-field').querySelector('[data-request-hint]').textContent = caption;
            }
        }

        function pillsPerPackage(value) {
            if (value.package === 'piece') return 1;
            if (value.kind === 'capsule' && value.package === 'blister' && ['5', '10'].includes(value.strip)) {
                return BigInt(value.strip);
            }
            return whole(value.per_pack, 1000000);
        }

        function summarize(row, value, form, pack) {
            const summary = [value.variant, form?.[0]].filter(Boolean);
            if (form && value.package) {
                const unit = value.measure_unit || form[2] || 'mg';
                const mass = microUnits(form[2] ? value.net : value.pill_mg, unit);
                if (mass) summary.push(scaledText(mass, 6) + ' ' + unit + '/' + (form[2] ? pack : 'viên'));
                const pills = !form[2] && pillsPerPackage(value);
                if (pills) summary.push(`${format.format(pills)} viên/${pack}`);
                if (value.sale === 'box') {
                    const count = directPackages(value, layerCounts(value));
                    if (count) summary.push(`${format.format(count)} ${pack}/hộp`);
                }
                const lot = whole(value.lot, 1000000000);
                if (lot && value.sale) summary.push(`${format.format(lot)} ${value.sale === 'box' ? 'hộp' : pack} lô đầu`);
            }
            row.querySelector('[data-request-meta]').textContent = summary.join(' · ') || 'Chưa nhập quy cách';
        }

        function preview(row, form, pack) {
            const output = row.querySelector('[data-request-total]');
            const perBox = row.querySelector('[data-request-blister-total]');
            const tiers = row.querySelector('[data-request-tier-preview]');
            tiers.replaceChildren();
            tiers.hidden = true;
            output.textContent = '';
            perBox.hidden = true;
            const value = read(row);
            summarize(row, value, form, pack);
            if (!form || !value.package) return;
            const lot = whole(value.lot, 1000000000);
            const blister = value.package === 'blister';
            const capsule = value.kind === 'capsule';
            const pills = !form[2];
            const stockMold = capsule && blister && ['5', '10'].includes(value.strip);
            const count = pills ? pillsPerPackage(value) : 1n;
            const intermediate = layerCounts(value);
            const packs = directPackages(value, intermediate);
            let mold = '';
            if (stockMold) mold = ' · KHVT xác nhận khuôn theo cỡ nang';
            else if (blister && (!capsule || value.strip === 'custom')) mold = ' · Cần báo phí khuôn ép vỉ';
            if (blister && value.sale === 'box') {
                if (packs && count) {
                    perBox.textContent = format.format(packs) + ' vỉ/hộp × ' + format.format(count) + ' viên/vỉ = '
                        + format.format(packs * count) + ' viên/hộp';
                    perBox.hidden = false;
                } else if (field(row, 'tablets_box').value) {
                    perBox.textContent = 'Kiểm tra số viên/vỉ và nhập số vỉ/hộp để quy đổi thông tin đã lưu.';
                    perBox.hidden = false;
                }
            }
            if (!value.sale || !lot || !count || !packs) {
                output.textContent = mold ? mold.slice(3) : '';
                return;
            }
            const measure = value.measure_unit || form[2] || 'mg';
            const net = microUnits(pills ? value.pill_mg : value.net, measure);
            const places = measure === 'mg' ? 12 : measure === 'lít' ? 6 : 9;
            function conversion(amount) {
                const direct = amount * packs;
                const parts = intermediate.map(layer => `${format.format(amount * layer.count)} ${layer.name}`);
                parts.push(`${format.format(direct)} ${pack}`);
                if (pills) parts.push(`${format.format(direct * count)} viên`);
                if (net) parts.push(`${scaledText(direct * net * count, places)} ${['ml', 'lít'].includes(measure) ? 'lít' : 'kg'} tịnh`);
                const capacity = whole(value.outer_quantity, 1000000);
                if (capacity && value.outer_packaging) parts.push(`${format.format((amount + capacity - 1n) / capacity)} ${value.outer_packaging}`);
                return parts.join(' · ');
            }
            output.textContent = conversion(lot) + mold;
            const unit = value.sale === 'box' ? 'hộp' : pack;
            const suffix = unit.replace(/[.*+?^${}()|[\]\\]/g, '\\$&').split(/\s+/).join('\\s+');
            const alternatives = value.alternatives.replace(new RegExp(`(?<=[0-9])\\s*${suffix}(?=$|[\\s,;])`, 'giu'), ' ');
            const quantities = [...new Set(alternatives.split(quantitySeparator).filter(Boolean)
                .map(amount => whole(amount, 1000000000)))].filter(amount => amount !== lot);
            if (quantities.some(amount => !amount) || quantities.length >= config.quantity_levels) return;
            for (const amount of quantities) {
                const tier = document.createElement('li');
                const heading = document.createElement('strong');
                const detail = document.createElement('span');
                heading.textContent = `${format.format(amount)} ${unit}`;
                detail.textContent = conversion(amount);
                tier.append(heading, detail);
                tiers.append(tier);
            }
            tiers.hidden = !quantities.length;
        }

        function assign(row, value) {
            for (const input of row.querySelectorAll('[data-request-field]')) {
                const key = input.dataset.requestField;
                if (key !== 'package' && typeof value[key] === 'string') {
                    if (input.hasAttribute('data-request-document') && value[key] && ![...input.options].some(option => option.value === value[key])) {
                        input.add(new Option(value[key], value[key]));
                    }
                    input.value = value[key];
                }
            }
            if ('extras' in value) {
                for (const check of row.querySelectorAll('[data-request-extra]')) {
                    check.checked = Array.isArray(value.extras) && value.extras.includes(check.value);
                }
            }
            if (Array.isArray(value.packaging_layers)) {
                row.querySelector('[data-request-layers]').replaceChildren();
                value.packaging_layers.slice(0, config.layer_limit).forEach(layer => appendLayer(row, layer));
            }
            if (Array.isArray(value.services)) {
                for (const select of row.querySelectorAll('[data-request-service]')) {
                    select.value = value.services.find(service => service.kind === select.dataset.requestService)?.state || '';
                }
            }
            refreshDocuments(row);
            updateShape(row, value.package, value.measure_unit);
        }

        function updateShape(row, preferred, preferredUnit) {
            const kind = field(row, 'kind').value;
            const form = config.forms[kind];
            const packSelect = field(row, 'package');
            const selected = preferred ?? packSelect.value;
            const choices = form?.[1] || [];
            packSelect.replaceChildren(new Option('Chọn', ''), ...choices.map(key => new Option(config.packages[key], key)));
            packSelect.value = choices.includes(selected) ? selected : '';
            const pack = config.packages[packSelect.value] || 'bao bì';
            const sale = field(row, 'sale');
            sale.querySelector('[value=pack]').textContent = config.packages[packSelect.value] || 'Bao bì trực tiếp';
            const box = sale.value === 'box';
            const blister = packSelect.value === 'blister';
            const hasPack = Boolean(packSelect.value);
            const pills = Boolean(form && !form[2]);
            const measure = field(row, 'measure_unit');
            const choicesUnit = config.measures[kind] || [];
            const chosen = preferredUnit ?? measure.value;
            measure.replaceChildren(...choicesUnit.map(unit => new Option(unit, unit)));
            measure.value = choicesUnit.includes(chosen) ? chosen : choicesUnit[0] || '';
            visible(row, 'measure_unit', hasPack && choicesUnit.length > 1, true);
            const layerSection = row.querySelector('[data-request-layer-section]');
            const layerRows = layerSection.querySelectorAll('[data-request-layer]');
            const nested = box && hasPack && layerRows.length > 0;
            layerSection.hidden = !box || !hasPack;
            layerSection.querySelector('[data-request-layer-add]').disabled = layerRows.length >= config.layer_limit;
            layerSection.querySelectorAll('input').forEach(input => { input.disabled = layerSection.hidden; });
            layerRows.forEach((layer, index) => {
                const outer = layerRows[index - 1]?.querySelector('[data-layer-field="name"]').value.trim() || (index ? 'lớp bên ngoài' : 'hộp');
                layer.querySelector('[data-layer-field="per_parent"]').parentElement.querySelector('[data-request-label]').textContent = `Số lượng mỗi ${outer}`;
            });
            visible(row, 'capsule', kind === 'capsule', true);
            visible(row, 'shape', kind === 'tablet', true);
            visible(row, 'coating', kind === 'tablet', true);
            visible(row, 'strip', kind === 'capsule' && blister, true);
            visible(row, 'per_pack', pills && hasPack && field(row, 'package').value !== 'piece' && !(kind === 'capsule' && blister && field(row, 'strip').value !== 'custom'), true);
            visible(row, 'blisters_box', pills && blister && box && !nested, true);
            visible(row, 'per_box', hasPack && box && !blister && !nested, true);
            visible(row, 'direct_per_layer', nested, true);
            const lastLayer = layerRows[layerRows.length - 1]?.querySelector('[data-layer-field="name"]').value.trim();
            label(row, 'direct_per_layer', `Số ${pack} mỗi ${lastLayer || 'lớp cuối'}`);
            visible(row, 'net', hasPack && Boolean(form?.[2]), true);
            visible(row, 'pill_mg', pills);
            visible(row, 'extras', kind === 'tea');
            visible(row, 'bulk', field(row, 'scope').value === 'pack');
            label(row, 'net', 'Định lượng mỗi ' + pack);
            label(row, 'pill_mg', 'Khối lượng mỗi viên');
            label(row, 'per_pack', 'Số viên/' + pack);
            label(row, 'per_box', 'Số ' + pack + '/hộp');
            const saleName = box ? 'hộp' : sale.value === 'pack' ? config.packages[packSelect.value] : '';
            label(row, 'lot', 'Số lượng lô đầu' + (saleName ? ' (' + saleName + ')' : ''));
            updateExamples(row, kind, packSelect.value, saleName);
            const blisters = field(row, 'blisters_box');
            const legacyPills = field(row, 'tablets_box');
            if (blister && box && !nested && !blisters.value && legacyPills.value) {
                const count = pillsPerPackage({kind, package: 'blister', strip: field(row, 'strip').value,
                    per_pack: field(row, 'per_pack').value});
                const total = whole(legacyPills.value, 1000000);
                if (count && total && total % count === 0n) {
                    blisters.value = String(total / count);
                    legacyPills.value = '';
                }
            }
            preview(row, form, pack);
        }

        const shapeKeys = ['kind', 'package', 'sale', 'strip'];

        function applyShapeChange(row, changes, selectedKey = '') {
            const previous = read(row, true);
            const next = {...previous, ...changes};
            const form = config.forms[next.kind];
            if (!form?.[1].includes(next.package)) next.package = '';
            const updated = {};
            if (previous.kind && previous.kind !== next.kind) {
                Object.assign(updated, {capsule: '', shape: '', coating: '', pill_mg: '', extras: []});
                if (previous.measure_unit !== config.measures[next.kind]?.[0]) updated.net = '';
            }
            if (previous.kind !== next.kind || 'label' in changes) updated.measure_unit = config.measures[next.kind]?.[0] || '';
            if (previous.package && previous.package !== next.package) {
                Object.assign(updated, {net: '', per_pack: '', per_box: '', blisters_box: '', tablets_box: '', strip: '', direct_per_layer: ''});
            }
            if (previous.sale === 'box' && next.sale !== 'box') {
                Object.assign(updated, {per_box: '', blisters_box: '', tablets_box: '', packaging_layers: [], direct_per_layer: ''});
            }
            if ('tablets_box' in changes && !('blisters_box' in changes)) {
                updated.blisters_box = '';
            } else if ('blisters_box' in changes || (previous.strip && previous.strip !== next.strip)) {
                updated.tablets_box = '';
            }
            const sellingUnit = data => data.sale === 'pack' ? data.package : data.sale;
            if (sellingUnit(previous) && sellingUnit(previous) !== sellingUnit(next)) {
                Object.assign(updated, {lot: '', alternatives: '', outer_quantity: ''});
            }
            Object.assign(updated, changes, {package: next.package});
            const changed = Object.keys(updated).filter(key => {
                if (key === selectedKey || key === 'label' || key === 'measure_unit') return false;
                if (Array.isArray(previous[key])) {
                    return previous[key].length && JSON.stringify(previous[key]) !== JSON.stringify(updated[key]);
                }
                return previous[key] && previous[key] !== updated[key];
            });
            if (changed.length) {
                const captions = {extras: 'Phụ kiện túi lọc', tablets_box: 'Số viên/hộp đã lưu', packaging_layers: 'Lớp bao bì trung gian'};
                const names = changed.map(key => captions[key] || field(row, key).parentElement.querySelector('[data-request-label]').textContent);
                if (!window.confirm('Đổi quy cách sẽ thay hoặc bỏ các thông tin đã nhập sau: ' + names.join(', ') + '. Tiếp tục?')) return;
            }
            assign(row, updated);
        }

        function renumber() {
            [...items.children].forEach((row, index) => {
                const name = field(row, 'name').value.trim() || 'Sản phẩm chưa đặt tên';
                row.querySelector('[data-request-title]').textContent = `Dòng ${index + 1} · ${name}`;
                row.querySelector('[data-request-remove]').disabled = items.children.length === 1;
                row.querySelector('[data-request-copy]').disabled = items.children.length >= config.maximum;
            });
            add.disabled = items.children.length >= config.maximum;
        }

        function append(data = {}, after = null, focus = '') {
            if (items.children.length >= config.maximum) return;
            const row = template.content.firstElementChild.cloneNode(true);
            describeFields(row);
            for (const key of ['name', 'kind', 'package', 'sale', 'scope', 'lot']) field(row, key).required = true;
            assign(row, {materials: 'pending', packaging: 'pending', formula_source: 'pending', ...data});
            for (const details of row.querySelectorAll('[data-request-details]')) {
                details.open = [...details.querySelectorAll('[data-request-field]')]
                    .some(input => input.value && input.value !== 'pending');
            }
            let previous = Object.fromEntries(shapeKeys.map(key => [key, field(row, key).value]));
            const materials = Array.isArray(data.material_requests) ? data.material_requests : [];
            for (const value of materials) appendMaterial(row, value);
            row.querySelector('[data-request-layer-add]').addEventListener('click', () => {
                field(row, 'direct_per_layer').value = '';
                const layer = appendLayer(row);
                updateShape(row);
                layer.querySelector('[data-layer-field="name"]').focus();
            });
            row.querySelector('[data-request-add-material]').addEventListener('click', () => {
                if (fitsMaterials(1)) appendMaterial(row, {}, true);
            });
            row.addEventListener('change', event => {
                const target = event.target;
                const key = target.dataset.requestField;
                if (target.matches('[data-request-preset]') && config.presets[target.value]) {
                    applyShapeChange(row, config.presets[target.value]);
                    target.value = '';
                } else if (shapeKeys.includes(key)) {
                    const selected = target.value;
                    target.value = previous[key];
                    applyShapeChange(row, {[key]: selected}, key);
                } else {
                    updateShape(row);
                }
                previous = Object.fromEntries(shapeKeys.map(name => [name, field(row, name).value]));
            });
            row.addEventListener('input', event => {
                if (event.target.matches('[data-layer-field]')) {
                    updateShape(row);
                    return;
                }
                const key = event.target.dataset.requestField;
                if (key === 'name') renumber();
                if (key === 'blisters_box') field(row, 'tablets_box').value = '';
                const form = config.forms[field(row, 'kind').value];
                preview(row, form, config.packages[field(row, 'package').value]);
            });
            row.querySelector('[data-request-remove]').addEventListener('click', () => {
                if (fieldError && row.contains(fieldError.control)) clearFieldError();
                row.remove();
                updateLinks();
                renumber();
                add.focus();
            });
            row.querySelector('[data-request-copy]').addEventListener('click', () => {
                const data = read(row);
                if (fitsMaterials(data.material_requests.length)) append({...data, variant: ''}, row, 'variant');
            });
            if (after) after.after(row);
            else items.append(row);
            renumber();
            if (focus) {
                row.open = true;
                field(row, focus).focus();
            }
        }

        let saved = [];
        try { saved = JSON.parse(output.value || '[]'); } catch {}
        for (const row of (Array.isArray(saved) ? saved : []).slice(0, config.maximum)) {
            if (row && typeof row === 'object') append(row);
        }
        if (!items.children.length) append({ name: config.seed });
        if (items.children.length === 1) items.firstElementChild.open = true;
        let active = root.dataset.startProducts === 'true';
        function setMode() {
            if (mode) mode.value = active ? 'structured' : 'legacy';
            editor.disabled = !active;
            editor.hidden = !active;
            legacy.disabled = active;
            legacy.hidden = active;
            switcher.hidden = false;
            switcher.textContent = active ? 'Nhập một sản phẩm dạng chữ' : 'Nhập danh sách theo quy cách';
        }
        switcher.addEventListener('click', () => {
            active = !active;
            setMode();
            requestForm.dispatchEvent(new Event('change'));
            if (active) {
                const first = items.firstElementChild;
                first.querySelector('summary').focus();
            } else {
                legacy.querySelector('input[name="product"]').focus();
            }
        });
        add.addEventListener('click', () => append({}, null, 'name'));
        requestForm.prepareQuote = draft => {
            if (!active) return true;
            const value = JSON.stringify([...items.children].map(row => read(row, draft)));
            if (new TextEncoder().encode(value).length > config.max_input) {
                setError('Phiếu dài quá giới hạn. Rút gọn ghi chú để tiếp tục.');
                return false;
            }
            output.value = value;
            return true;
        };
        requestForm.addEventListener('submit', event => {
            if (!requestForm.prepareQuote(Boolean(event.submitter?.formNoValidate))) event.preventDefault();
        });
        setMode();

        const invalidRow = items.children[Number(notice?.dataset.quoteInvalidProduct) - 1];
        if (active && invalidRow) {
            if (invalidField) {
                const [group, index, key] = invalidField.split('.');
                let control = field(invalidRow, invalidField);
                if (group === 'material_requests' && key) {
                    control = invalidRow.querySelectorAll('[data-request-material]')[Number(index) - 1]
                        ?.querySelector(`[data-material-field="${CSS.escape(key)}"]`);
                } else if (group === 'packaging_layers' && key) {
                    control = invalidRow.querySelectorAll('[data-request-layer]')[Number(index) - 1]
                        ?.querySelector(`[data-layer-field="${CSS.escape(key)}"]`);
                }
                if (showFieldError(control, notice, true)) continue;
            }
            invalidRow.open = true;
            invalidRow.querySelector('.quote-request-item-body').prepend(notice);
            notice.tabIndex = -1;
            notice.focus();
        }
    }

    if (invalidField && !notice.dataset.quoteInvalidProduct) {
        for (const form of requestForms) {
            const control = [...form.elements].find(input => input.name === invalidField && !input.matches(':disabled'));
            if (showFieldError(control, notice, true)) break;
        }
    }

    // Only the sales intake has three cards. Keep the original form, file inputs
    // and draft serializer mounted while changing steps.
    for (const form of document.querySelectorAll('form.quote-request-form')) {
        const cards = [...form.querySelectorAll(':scope > .quote-request-card')];
        const send = form.querySelector('button[value="send_request"]');
        const save = form.querySelector('button[value="save_draft"]');
        if (cards.length !== 3 || !send || !save) continue;
        const steps = document.createElement('nav');
        steps.className = 'quote-steps';
        steps.setAttribute('aria-label', 'Các bước yêu cầu báo giá');
        const review = document.createElement('div');
        review.className = 'quote-review';
        cards[2].append(review);
        cards[0].before(steps);
        let current = 0;

        function button(label, action) {
            const control = document.createElement('button');
            control.type = 'button';
            control.textContent = label;
            control.onclick = action;
            return control;
        }
        const tabs = ['Khách hàng', 'Sản phẩm', 'Kiểm tra'].map((label, i) => {
            const tab = button((i + 1) + '. ' + label, () => move(i));
            steps.append(tab);
            return tab;
        });
        const back = button('Quay lại', () => move(current - 1));
        const next = button('Tiếp tục', () => move(current + 1));
        back.className = 'secondary';
        send.before(back, save, next);
        const changes = document.createElement('span');
        changes.className = 'request-changes';
        changes.setAttribute('role', 'status');
        steps.after(changes);
        function warnOnExit(event) {
            event.preventDefault();
            event.returnValue = true;
        }
        const picker = form.querySelector('[data-attachment-picker]');
        const upload = picker.querySelector('input[name="attachment"]');
        const saved = form.querySelector('[data-saved-attachments]');
        let timer, submitting, saving = false, dirty = false, updating = false;
        changes.dataset.state = 'saved';
        changes.textContent = 'Tự lưu nháp riêng khi nhập, gồm cả tệp đính kèm.';
        function markEdited() {
            if (updating) return;
            dirty = true;
            changes.dataset.state = 'dirty';
            changes.textContent = 'Có thay đổi chưa lưu';
            window.addEventListener('beforeunload', warnOnExit);
            clearTimeout(timer);
            timer = setTimeout(autosave, 2500);
        }
        async function autosave() {
            if (saving || !dirty || !form.prepareQuote?.(true)) return;
            saving = true;
            dirty = false;
            changes.textContent = 'Đang lưu nháp…';
            const pending = [...upload.files];
            const retained = [...saved.querySelectorAll('[data-quote-file]:not(:checked)')];
            const controller = new AbortController();
            const timeout = setTimeout(() => controller.abort(), 60000);
            try {
                const data = new FormData(form);
                data.set('action', 'autosave');
                saved.inert = true;
                const response = await fetch(form.getAttribute('action'), {method: 'POST', body: data, signal: controller.signal, redirect: 'error'});
                const result = await response.json();
                if (!response.ok || !result.id) {
                    changes.textContent = result.error || 'Chưa lưu được. Kiểm tra phiếu rồi lưu lại.';
                    return;
                }
                form.elements.draft_id.value = result.id;
                form.elements.draft_revision.value = result.revision;
                history.replaceState(history.state, '', '/quotations/new?draft=' + result.id);
                // Reconcile only the files in this request. Keep edits made during the upload.
                updating = true;
                const currentFiles = [...upload.files];
                const removed = new Set([...saved.querySelectorAll('[data-quote-file]:checked')]);
                saved.innerHTML = result.files;
                const boxes = saved.querySelectorAll('[data-quote-file]');
                retained.forEach((input, index) => { boxes[index].checked = removed.has(input); });
                pending.forEach((file, index) => { boxes[retained.length + index].checked = !currentFiles.includes(file); });
                if (picker.setAttachmentFiles) picker.setAttachmentFiles(currentFiles.filter(f => !pending.includes(f)));
                else if (currentFiles.every(f => pending.includes(f))) upload.value = '';
                form.dispatchEvent(new Event('attachmentselectionchange'));
                if (!dirty) {
                    changes.dataset.state = 'saved';
                    changes.textContent = 'Đã lưu nháp · ' + new Date().toLocaleTimeString('vi-VN');
                    window.removeEventListener('beforeunload', warnOnExit);
                }
            } catch {
                changes.textContent = 'Chưa xác nhận lưu nháp. Kiểm tra kết nối và mở lại danh sách nháp trước khi đóng.';
            } finally {
                clearTimeout(timeout);
                saved.inert = false;
                saving = updating = false;
                if (submitting) {
                    const button = submitting;
                    submitting = null;
                    form.requestSubmit(button);
                } else if (dirty) markEdited();
            }
        }
        for (const event of ['input', 'change', 'attachmentselectionchange']) form.addEventListener(event, markEdited);
        document.addEventListener('visibilitychange', () => {
            if (document.hidden && dirty && !saving) autosave();
        });
        const productList = cards[1].querySelector('[data-request-items]');
        if (productList) new MutationObserver(records => {
            if (records.some(record => [...record.addedNodes, ...record.removedNodes]
                .some(n => n.matches?.('[data-request-material],[data-request-layer],.quote-request-item') ||
                    record.target === productList))) markEdited();
        }).observe(productList, {childList: true, subtree: true});
        form.addEventListener('submit', event => {
            if (event.defaultPrevented || (event.submitter !== save && current !== 2)) return;
            clearTimeout(timer);
            if (saving) {
                event.preventDefault();
                submitting = event.submitter || send;
                return;
            }
            queueMicrotask(() => {
                if (!event.defaultPrevented) {
                    dirty = false;
                    window.removeEventListener('beforeunload', warnOnExit);
                }
            });
        });

        function summarize() {
            const customer = form.elements.namedItem('customer_id');
            const client = customer.selectedOptions?.[0]?.textContent || customer.parentElement.querySelector('div')?.textContent;
            const due = form.elements.namedItem('due').value.split('-').reverse().join('/');
            const heading = document.createElement('strong');
            heading.textContent = client + ' · Hạn báo giá ' + due;
            const list = document.createElement('ul');
            function line(text) {
                const item = document.createElement('li');
                item.textContent = text;
                list.append(item);
            }
            if (form.elements.namedItem('intake_mode').value === 'structured') {
                for (const row of form.querySelector('[data-request-items]').children) {
                    const field = key => row.querySelector('[data-request-field="' + key + '"]');
                    const unit = field('sale').value === 'pack' ? field('package') : field('sale');
                    const lots = [field('lot').value, field('alternatives').value.trim()].filter(Boolean);
                    const amounts = lots.map(value => {
                        const amount = whole(value.trim(), 1000000000);
                        return amount ? format.format(amount) : value;
                    });
                    line(field('name').value + ' · ' + amounts.join(' / ') + ' ' + (unit.selectedOptions[0]?.textContent || ''));
                }
            } else {
                line([form.elements.namedItem('product').value, form.elements.namedItem('quantity').value].filter(Boolean).join(' · '));
            }
            review.replaceChildren(heading, list);
        }
        function show(index) {
            current = index;
            cards.forEach((card, i) => {
                card.hidden = index !== i;
                if (i === index) tabs[i].setAttribute('aria-current', 'step');
                else tabs[i].removeAttribute('aria-current');
            });
            back.hidden = index === 0;
            next.hidden = index === 2;
            send.hidden = send.disabled = index !== 2;
            if (index === 2) summarize();
        }
        function move(index) {
            for (let i = current; i < index; i++) {
                const invalid = cards[i].querySelector(':is(input,select,textarea):invalid');
                if (invalid) {
                    show(i);
                    invalid.reportValidity();
                    return;
                }
            }
            show(index);
            tabs[index].focus({preventScroll: true});
            steps.scrollIntoView({block: 'start'});
        }
        // Reveal the first invalid field before the existing date and product
        // handlers focus it. A draft may still be saved with incomplete fields.
        let revealing = false;
        form.addEventListener('invalid', event => {
            if (revealing) return;
            revealing = true;
            setTimeout(() => { revealing = false; }, 0);
            const i = cards.findIndex(card => card.contains(event.target));
            if (i !== -1 && current !== i) show(i);
        }, true);
        form.addEventListener('submit', event => {
            if (event.submitter === save) return;
            if (current !== 2) event.preventDefault();
            if (event.defaultPrevented && cards[1].querySelector('[data-request-error]:not([hidden])')) {
                show(1);
                cards[1].querySelector('[data-request-error]').scrollIntoView({block: 'center'});
            }
        });
        const errorStep = cards.findIndex(card => card.contains(notice));
        show(Math.max(0, errorStep));
    }
})();
