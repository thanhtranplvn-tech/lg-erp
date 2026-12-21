(() => {
    const form = document.querySelector('[data-costing-form]');
    if (!form) return;
    const {initial, books, materials, requested, groups, recipes = []} = JSON.parse(document.querySelector('#cost-data').value);
    const book = document.querySelector('#cost-book');
    const products = document.querySelector('#cost-products');
    const mode = form.elements.namedItem('cost_scope');
    const language = document.querySelector('#cost-language');
    const termsEn = document.querySelector('#cost-terms-en');
    const deliveryEn = document.querySelector('#cost-delivery-en');
    function showEnglishFields(root) {
        for (const field of root.querySelectorAll('[data-letter-english]')) field.hidden = language.value === 'vi';
    }
    const terms = document.querySelector('#cost-terms');
    const error = document.querySelector('#cost-error');
    const productTemplate = document.querySelector('#cost-product');
    const quantityTemplate = document.querySelector('#cost-quantity');
    const lotRowTemplate = document.querySelector('#cost-lot-row');
    const lineTemplate = document.querySelector('#cost-line');
    const dialog = document.querySelector('#cost-picker');
    const search = document.querySelector('#cost-search');
    const kind = document.querySelector('#cost-kind');
    const options = document.querySelector('#cost-options');
    const result = document.querySelector('#cost-results');
    const confirmMaterials = document.querySelector('#cost-confirm-materials');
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

    let ready = false, dirty = false, saving = null, timer, editNumber = 0;
    const saveButton = document.querySelector('#cost-save-draft');
    const saveStatus = document.querySelector('#cost-save-status');
    const clarify = document.querySelector('#cost-clarify');
    const clarifyButton = document.querySelector('#cost-clarify-link');
    function syncClarify() {
        clarify.hidden = !clarify.open;
        clarifyButton.setAttribute('aria-expanded', String(clarify.open));
        clarifyButton.textContent = clarify.open ? 'Đóng yêu cầu sửa' : 'Trả Kinh doanh sửa';
    }
    clarifyButton.hidden = false;
    syncClarify();
    clarify.addEventListener('toggle', syncClarify);
    clarifyButton.addEventListener('click', () => {
        clarify.open = !clarify.open;
        syncClarify();
        if (clarify.open) form.elements.clarify_note.focus();
    });
    function status(message, failed = false) {
        saveStatus.textContent = message;
        saveStatus.toggleAttribute('data-error', failed);
    }
    function scheduleDraft() {
        if (!ready) return;
        editNumber++;
        dirty = true;
        status('Có thay đổi chưa lưu');
        clearTimeout(timer);
        timer = setTimeout(saveDraft, 1800);
    }
    async function saveDraft() {
        clearTimeout(timer);
        if (saving) return saving;
        const at = editNumber;
        saveButton.disabled = true;
        status('Đang lưu nháp…');
        saving = (async () => {
            const data = new FormData(form);
            data.set('action', 'save_draft');
            data.set('calculation', serialize());
            const response = await fetch(form.getAttribute('action'), {method:'POST', body:data, redirect:'error',
                signal: AbortSignal.timeout(25000)});
            const result = await response.json();
            if (!response.ok || !result.saved) {
                status(result.error || 'Chưa lưu được. Kiểm tra phiên đăng nhập.', true);
                return false;
            }
            form.elements.draft_token.value = result.token;
            if (at === editNumber) {
                dirty = false;
                status('Đã lưu nháp · ' + new Date().toLocaleTimeString('vi-VN', {timeZone:'Asia/Ho_Chi_Minh'}));
            }
            return true;
        })().catch(err => {
            status(err instanceof RangeError ? err.message : 'Chưa lưu được. Kiểm tra kết nối rồi bấm Lưu nháp.', true);
            return false;
        }).finally(() => {
            saving = null;
            saveButton.disabled = false;
            if (at !== editNumber) {
                clearTimeout(timer);
                timer = setTimeout(saveDraft, 900);
            }
        });
        return saving;
    }
    saveButton.addEventListener('click', saveDraft);
    window.addEventListener('beforeunload', event => {
        if (dirty) {
            event.preventDefault();
            event.returnValue = true;
        }
    });
    document.addEventListener('visibilitychange', () => {
        if (document.hidden && dirty && !saving) saveDraft();
    });
    function markPreviewStale() {
        scheduleDraft();
        if (!approvePreview) return;
        approvePreview.disabled = true;
        staleMessage.hidden = false;
    }

    function showView(name) {
        const onlyFee = mode.value === 'fee';
        if (onlyFee && name === 'materials') name = 'labor';
        form.querySelector('[data-fee-exclusions]').hidden = !onlyFee;
        tabs.find(tab => tab.dataset.costView === 'materials').hidden = onlyFee;
        for (const field of form.querySelectorAll('[data-full-only]')) field.hidden = onlyFee;
        // One editor per product, shared across both tabs so a charge cannot be posted twice.
        for (const fees of form.querySelectorAll('[data-additional-fees]')) {
            fees.hidden = !(name === 'commercial' || (onlyFee && name === 'labor'));
        }
        view.value = name;
        for (const tab of tabs) tab.setAttribute('aria-pressed', String(tab.dataset.costView === name));
        for (const panel of form.querySelectorAll('[data-cost-panel]')) panel.hidden = panel.dataset.costPanel !== name;
        if (!onlyFee && name === 'commercial') {
            for (const product of products.children) renderLotPrices(product);
        }
    }

    function updateQuantityButtons(product) {
        const rows = [...product.querySelectorAll('[data-quantity-option]')];
        rows.forEach((row, index) => {
            const remove = row.querySelector('[data-remove-quantity]');
            remove.disabled = row.querySelector('[data-quantity]').readOnly || rows.length === 1;
            remove.setAttribute('aria-label', `Bỏ mức số lượng ${index + 1}`);
        });
        product.querySelector('[data-add-quantity]').disabled = rows.length >= maxQuantityLevels;
    }

    function addQuantity(product, values = {}) {
        const row = quantityTemplate.content.firstElementChild.cloneNode(true);
        if (values.new_size) {
            const badge = document.createElement('strong');
            badge.className = 'cost-new-size';
            badge.textContent = 'Mức mới · Kiểm tra đơn giá và lượng mua';
            row.prepend(badge);
        }
        row.querySelector('[data-quantity]').value = values.quantity ?? '';
        const request = requestFor(product);
        const requested = request?.quantities.some(n => String(n) === values.quantity);
        row.querySelector('[data-quantity]').readOnly = Boolean(requested);
        if (request) {
            row.querySelector('[data-origin]').textContent = requested ? 'Kinh doanh yêu cầu' : 'KHVT đề xuất';
        }
        const rate = row.querySelector('[data-lot-rate]');
        const reason = row.querySelector('[data-lot-reason]');
        const actual = row.querySelector('[data-labor-cost-total]');
        const hint = row.querySelector('[data-labor-cost-hint]');
        actual.value = values.labor_cost_total ?? '';
        rate.value = values.labor_rate || '';
        reason.value = values.labor_reason || '';
        const sync = () => {
            reason.closest('label').hidden = !rate.value;
            reason.required = Boolean(rate.value);
            row.querySelector('[data-reset-rate]').disabled = !rate.value;
            if (actual.value.trim()) {
                hint.textContent = 'Dùng vốn thực tế cả lô đã nhập. Lãi gia công bằng phí bán cả lô trừ số tiền này.';
            } else {
                hint.textContent = rate.value.trim()
                    ? 'Vốn ước tính bằng 72% phí riêng của lô, lãi dự kiến 28%. Nếu biết vốn thực tế, nhập tổng tiền cả lô.'
                    : 'Vốn ước tính bằng 72% phí bán theo giá chung. Nếu biết vốn thực tế, nhập tổng tiền cả lô.';
            }
        };
        rate.addEventListener('input', sync);
        actual.addEventListener('input', sync);
        row.querySelector('[data-reset-rate]').addEventListener('click', () => {
            rate.value = reason.value = '';
            sync();
            markPreviewStale();
        });
        sync();
        const breakdown = request?.tier_readouts?.[values.quantity];
        if (breakdown) {
            const readout = row.querySelector('[data-quantity-readout]');
            readout.textContent = 'Quy đổi từ phiếu Kinh doanh · ' + breakdown;
            readout.hidden = false;
        }
        showEnglishFields(row);
        row.querySelector('[data-labor-cost-field]').hidden = !fixedLabor();
        row.querySelector('[data-quantity-note-en]').value = values.note_en ?? '';
        row.querySelector('[data-quantity-note]').value = values.note ?? '';
        row.querySelector('[data-material-moq]').value = values.material_moq ?? 'stored';
        row.querySelector('[data-packaging-moq]').value = values.packaging_moq ?? 'stored';
        row.querySelector('[data-remove-quantity]').addEventListener('click', () => {
            row.remove();
            refreshAllPrices(product);
            updateQuantityButtons(product);
            markPreviewStale();
        });
        product.querySelector('[data-quantity-options]').append(row);
        updateQuantityButtons(product);
        return row;
    }

    // Compare scaled integers at the two inclusive boundaries, including decimal densities.
    function micros(value) {
        const parts = /^([0-9]{1,10})(?:[.,]([0-9]{1,6}))?$/.exec(String(value || ''));
        return parts ? BigInt(parts[1] + (parts[2] || '').padEnd(6, '0')) : 0n;
    }

    function tariffMatch(request, profiles, density, grams) {
        const {kind, coating, net, pill_mg, package: pack, measure_unit} = request.values;
        const pill = kind === 'tablet' || kind === 'capsule';
        const unit = measure_unit || (pill ? 'mg' : ['water', 'drink', 'syrup'].includes(kind) ? 'ml' : 'g');
        const volume = u => u === 'ml' || u === 'lít';
        const scale = u => u === 'mg' ? 1n : u === 'lít' ? 1000000n : 1000n;
        const amount = micros(pill ? pill_mg : net) * scale(unit);
        const target = kind === 'tablet' ? coating : kind;
        const matches = p => p.kind === target && (pill || ['flask', 'sachet', 'filter'].includes(pack));
        const within = (p, n, denominator = 1n) => {
            const factor = scale(p.unit) * denominator;
            return micros(p.low) * factor <= n && n <= micros(p.high) * factor;
        };
        let index = profiles.findIndex(p => matches(p) && volume(p.unit) === volume(unit) && within(p, amount));
        const cross = index < 0 && profiles.some(p => matches(p) && volume(p.unit) !== volume(unit));
        const confirmed = cross && kind === 'water' && volume(unit);
        let conversion = '';
        if (cross) {
            const ratio = micros(density);
            const weight = confirmed && grams.match(/^([0-9]+(?:[.,][0-9]+)?)\s*(?:g|gr|gam|gram)?$/i);
            const number = new Intl.NumberFormat('vi-VN', {maximumFractionDigits: 12});
            const original = number.format(Number(amount) / 1e9);
            if (weight) {
                conversion = original + ' ml/gói · Đã cân ' + number.format(Number(micros(weight[1])) / 1e6) + ' g/gói';
            } else if (ratio) {
                const factor = number.format(Number(ratio) / 1e6);
                conversion = volume(unit)
                    ? original + ' ml × ' + factor + ' g/ml = ' + number.format(Number(amount * ratio) / 1e15) + ' g/gói'
                    : original + ' g ÷ ' + factor + ' g/ml ≈ ' + number.format(Number(amount) / Number(ratio) / 1000) + ' ml/gói';
            }
            index = profiles.findIndex(p => {
                if (!matches(p) || volume(p.unit) === volume(unit)) return false;
                if (weight) return within(p, micros(weight[1]) * 1000n);
                if (!ratio) return false;
                return volume(unit) ? within(p, amount * ratio, 1000000n) : within(p, amount * 1000000n, ratio);
            });
        }
        return {index, cross, confirmed, conversion, ranges: profiles.filter(matches).map(p => p.pack).join(' · ')};
    }

    function refreshProfiles(product, current) {
        const select = product.querySelector('[data-field="profile"]');
        const profiles = books[book.value]?.profiles ?? [];
        select.replaceChildren(new Option('Chọn dạng gia công', ''));
        const request = requestFor(product);
        const published = Boolean(profiles[0]?.published);
        const grams = product.querySelector('[data-field="water_grams"]');
        const density = product.querySelector('[data-field="density"]');
        const match = published && request
            ? tariffMatch(request, profiles, density.value.trim(), grams.value.trim())
            : {index: -1};
        product.querySelector('[data-density]').hidden = !match.cross;
        product.querySelector('[data-water-weight]').hidden = !match.confirmed;
        if (!match.cross) density.value = '';
        if (!match.confirmed) grams.value = '';
        const tiers = profiles[match.index]?.tiers;
        product.querySelector('[data-published-rule]').hidden = !published || Boolean(request && (!tiers ||
            !request.quantities.some(qty => qty * request.pack_size > tiers[0][0] &&
                !tiers.some(([cut]) => cut === qty * request.pack_size))));
        for (const [index, profile] of profiles.entries()) {
            if (!published || !request || index === match.index) {
                select.add(new Option(profile.form + ' · ' + profile.pack, String(index)));
            }
        }
        select.add(new Option('Nhập chi phí gia công riêng', 'manual'));
        const valid = [...select.options].some(option => option.value === current);
        select.value = current && valid ? current : match.index >= 0 ? String(match.index) :
            published || !profiles.length ? 'manual' : '';
        const hint = product.querySelector('[data-rate-hint]');
        if (published && request && match.index < 0) {
            const need = match.cross && !density.value && !grams.value;
            hint.textContent = need
                ? 'Khác đơn vị. Nhập tỷ trọng' + (match.confirmed ? ' hoặc số gam đã cân' : '') + ' để tra giá. Nếu chưa có, nhập đơn giá riêng và lý do.'
                : 'Chưa có khung phù hợp. Nhập đơn giá riêng và lý do.';
            if (match.ranges) hint.textContent += '\nKhung hiện có · ' + match.ranges;
        } else if (select.value === 'manual') {
            hint.textContent = 'Nhập đơn giá riêng trước VAT và lý do áp dụng.';
        } else {
            hint.textContent = fixedLabor() ? 'Phí bán trước VAT đã bao gồm lãi. Giá vốn chuẩn 72%, lãi 28%.' : 'Đơn giá vốn nội bộ. Kiểm tra tỷ lệ lãi gia công.';
            if (match.index >= 0) {
                const summaries = request.quantities.map(qty => {
                    const count = qty * request.pack_size;
                    const label = format.format(count) + ' ' + request.piece_unit;
                    if (count < tiers[0][0]) {
                        return label + ' dưới mốc ' + format.format(tiers[0][0]) + ' ' + request.piece_unit + '. Nhập đơn giá riêng và lý do.';
                    }
                    const exact = tiers.find(([cut]) => cut === count);
                    return label + ' · ' + (exact ? format.format(exact[1]) + ' đ/' + request.piece_unit : 'cần xác nhận mốc giá');
                });
                hint.textContent += '\n' + summaries.join('\n');
            }
        }
        if (match.conversion) hint.textContent = match.conversion + '\n' + hint.textContent;
        refreshLaborBasis(product);
    }

    function requestFor(product) {
        return requested[Number(product.querySelector('[data-field="intake_line"]').value) - 1];
    }

    function bases(request, sale) {
        const labels = {piece: request?.piece_unit || 'Đơn vị gia công', pack: sale || 'Thành phẩm', lot: 'lô'};
        if (request) labels.package = 'Bao bì trực tiếp · ' + request.package_unit;
        if (request?.net_per_sale) labels.net = request.net_unit + ' tịnh';
        (request?.packaging_layers || []).forEach((layer, index) => {
            labels[`layer${index + 1}`] = `Lớp ${index + 1} · ${layer.name}`;
        });
        if (request?.values.outer_quantity) labels.outer = `Bao bì ngoài · ${request.values.outer_packaging}`;
        return labels;
    }

    function fixedLabor() {
        const profile = books[book.value]?.profiles[0];
        return mode.value === 'fee' || Boolean(profile && profile.labor_kind !== 'cost');
    }

    function refreshLaborBasis(product) {
        const request = requestFor(product);
        const select = product.querySelector('[data-field="labor_basis"]');
        const profile = product.querySelector('[data-field="profile"]').value;
        select.disabled = !request || profile !== 'manual';
        if (select.disabled) select.value = 'piece';
        const fixedPrice = fixedLabor();
        for (const label of product.querySelectorAll('[data-rate-title]')) {
            label.textContent = (fixedPrice ? 'Phí bán gia công' : 'Giá vốn gia công') + ' riêng (đ/' +
                (select.selectedOptions[0]?.textContent || 'đơn vị') + ')';
        }
        for (const field of product.querySelectorAll('[data-labor-cost-field]')) field.hidden = !fixedPrice;
        const margin = product.querySelector('[data-field="labor_margin"]');
        margin.disabled = fixedPrice;
        margin.closest('label').hidden = fixedPrice;
        product.querySelector('[data-mold-fields]').hidden = !request?.mold || mode.value === 'fee';
    }

    function placeMaterial(product, line, group) {
        const current = line.parentElement;
        const target = product.querySelector(`[data-material-group="${group}"]`);
        if (current === target) return;
        target.append(line);
        target.hidden = false;
        if (current && !current.querySelector('[data-material-line]')) current.hidden = true;
    }

    function materialStatus(product, message = '') {
        const count = product.querySelectorAll('[data-material-line]').length;
        product.querySelector('[data-material-status]').textContent = message + (count
            ? 'Đang tính ' + count + ' dòng vật tư cho sản phẩm này.'
            : 'Chọn một hoặc nhiều vật tư để nhập định mức.');
    }

    function materialHints(line, material, film) {
        const unit = material.unit;
        const hints = {
            group: 'Theo loại vật tư trong danh mục.',
            basis: film ? 'Chọn Viên nếu phiếu ghi mg/viên.' : 'Vật tư dùng cho viên, vỉ, hộp hay cả lô?',
            quantity: film ? 'Ví dụ 45 mg/viên thì nhập 45.' : 'Lượng dùng trước hao hụt.',
            unit: film ? 'Ví dụ mg, g hoặc kg. Mua theo ' + unit + '.' : 'Đơn vị của lượng vừa nhập.',
            per: 'Nhập 1 cho mỗi đơn vị, 1000 cho mỗi nghìn.',
            loss: 'Ví dụ 7 nghĩa là cộng 7%. Chỉ tính một lần.',
            available: 'Chỉ nhập tồn của Life Gift. Không cộng lại vật tư khách đã thanh toán.',
            moq: 'Số ' + unit + ' tối thiểu mỗi lần mua từ NCC.',
            order_multiple: 'Ví dụ mỗi cuộn 5 ' + unit + ' thì nhập 5.',
            supply: 'Chọn bên thực tế cấp vật tư.',
            customer_quantity: 'Nhập theo ' + unit + ' khách cấp.',
            markup_override: 'Để trống dùng mức nhóm. Nhập 0 nếu bán bằng giá vốn.',
            estimate_price: 'Đơn giá chưa VAT cho 1 ' + unit + '.',
        };
        for (const [key, text] of Object.entries(hints)) {
            const input = line.querySelector('[data-field="' + key + '"]');
            const hint = document.createElement('small');
            hint.className = 'cost-input-hint';
            hint.textContent = text;
            input.after(hint);
        }
    }

    function filmInputs(line, request, material, values) {
        const guide = line.querySelector('[data-film-guide]');
        const lots = guide.querySelector('[data-film-lots]');
        const field = key => line.querySelector('[data-field="' + key + '"]');
        const basis = field('basis');
        const unit = field('unit');
        const qty = field('quantity');
        const weight = {mg: 0.000001, g: 0.001, gram: 0.001, gam: 0.001, gr: 0.001, kg: 1};
        const purchase = material.unit.trim().toLowerCase();
        const read = key => Number(field(key).value.trim().replace(',', '.'));
        const show = new Intl.NumberFormat('vi-VN', {maximumSignificantDigits: 9});
        guide.hidden = false;
        const pieceButton = guide.querySelector('[data-film-piece]');
        pieceButton.addEventListener('click', () => {
            basis.value = 'piece';
            basis.dispatchEvent(new Event('input', {bubbles:true}));
            qty.focus();
        });
        for (const amount of request.quantities) {
            const label = document.createElement('label');
            label.textContent = format.format(amount) + ' ' + request.unit + ' · ' + material.unit + ' cả lô';
            const input = document.createElement('input');
            input.dataset.filmLot = String(amount);
            input.inputMode = 'decimal';
            input.maxLength = 16;
            input.value = values.film_lots?.[amount] ?? '';
            label.append(input);
            lots.append(label);
        }
        function update() {
            const byLot = basis.value === 'film_lot';
            qty.required = !byLot;
            unit.required = !byLot;
            for (const input of [qty, unit, field('per'), field('loss')]) {
                input.closest('label').hidden = byLot;
                input.disabled = byLot;
            }
            lots.hidden = !byLot;
            for (const input of lots.querySelectorAll('input')) input.required = byLot;
            const help = guide.querySelector('[data-film-help]');
            const preview = guide.querySelector('[data-film-preview]');
            preview.textContent = '';
            pieceButton.hidden = byLot || basis.value === 'piece';
            line.querySelector('[data-film-label]').textContent = byLot ? ' · Định mức riêng từng lô'
                : ' · ' + (pieceButton.hidden ? 'Theo viên' : 'Kiểm tra định mức theo ' + (basis.selectedOptions[0]?.text || 'đơn vị'));
            guide.classList.toggle('film-check', !pieceButton.hidden);
            help.textContent = byLot
                ? 'Nhập lượng sử dụng đã gồm hao hụt cho từng lô, chưa cộng phần mua dư. ERP không nhân lại theo số vỉ.'
                : 'Mỗi ' + request.unit.toLowerCase() + ' có ' + format.format(request.pack_size) + ' viên trong '
                    + format.format(request.package_size) + ' vỉ. ' + (pieceButton.hidden
                        ? 'ERP tự nhân số viên và cộng hao hụt.'
                        : 'Kiểm tra cơ sở tính. Nếu định mức trên mỗi viên, hãy chọn Viên.');
            if (byLot) return;
            const scales = {piece:request.pack_size, package:request.package_size, pack:1, lot:1};
            if (!Object.hasOwn(scales, basis.value)) return;
            const perText = field('per').value.trim() || '1';
            const per = Number(/^[1-9]\d{0,2}(\.\d{3})+$/.test(perText) ? perText.replaceAll('.', '') : perText);
            const usage = unit.value.trim().toLowerCase();
            const factor = usage === purchase ? 1 : weight[usage] / weight[purchase];
            const loss = read('loss');
            if (!(read('quantity') > 0 && factor > 0 && Number.isInteger(per) && per > 0 && loss >= 0 && loss <= 100)) return;
            const label = {piece:'viên', package:'vỉ', pack:request.unit, lot:'lô'}[basis.value];
            const amounts = request.quantities.map(n => {
                const count = basis.value === 'lot' ? 1 : n * scales[basis.value];
                const used = read('quantity') * factor * count / per * (1 + loss / 100);
                const base = basis.value === 'pack' ? '' : format.format(count) + ' ' + label.toLowerCase() + ' → ';
                return format.format(n) + ' ' + request.unit.toLowerCase() + ' → '
                    + base + show.format(used) + ' ' + material.unit;
            });
            preview.textContent = show.format(read('quantity')) + ' ' + usage + ' cho ' + format.format(per)
                + ' ' + label.toLowerCase() + ' · Hao hụt ' + show.format(loss) + '%\n' + amounts.join('\n');
        }
        line.addEventListener('input', update);
        update();
    }

    function refreshTierPrices(product, line, initial, initialPurchases) {
        const list = line.querySelector('[data-tier-inputs]');
        const prices = initial ?? Object.fromEntries([...list.querySelectorAll('[data-tier-price]')].map(i => [i.dataset.tierPrice, i.value]));
        const purchases = initialPurchases ?? Object.fromEntries([...list.querySelectorAll('[data-tier-purchase]')].map(i => [i.dataset.tierPurchase, i.value]));
        const unit = product.querySelector('[data-field="unit"]').value;
        const amounts = [...product.querySelectorAll('[data-quantity]')].map(i => i.value).filter(n => /^[1-9]\d{0,9}$/.test(n));
        list.replaceChildren();
        for (const amount of new Set(amounts)) {
            const label = document.createElement('label');
            label.textContent = format.format(amount) + ' ' + unit + ' · đ/' + list.dataset.purchaseUnit;
            const input = document.createElement('input');
            input.dataset.tierPrice = amount;
            input.inputMode = 'numeric';
            input.maxLength = 13;
            input.placeholder = 'Dùng giá chung';
            input.value = prices[amount] ?? '';
            label.append(input);
            const purchase = document.createElement('label');
            purchase.textContent = 'Mua cho ' + format.format(amount) + ' ' + unit + ' (' + list.dataset.purchaseUnit + ')';
            const quantity = document.createElement('input');
            quantity.dataset.tierPurchase = amount;
            quantity.inputMode = 'decimal';
            quantity.maxLength = 16;
            quantity.placeholder = 'Tự tính theo tồn và MOQ';
            quantity.value = purchases[amount] ?? '';
            purchase.append(quantity);
            list.append(label,purchase);
        }
        if (!list.children.length) list.textContent = 'Nhập mức số lượng trước khi đặt giá theo lô.';
        if (amounts.length > 1 || Object.values(prices).some(Boolean) || Object.values(purchases).some(Boolean))
            line.querySelector('[data-tier-editor]').open = true;
    }

    function refreshAllPrices(product) {
        for (const line of product.querySelectorAll('[data-material-line]')) refreshTierPrices(product, line);
        if (mode.value !== 'fee') renderLotPrices(product);
    }

    // Each material line owns its prices, even when a code occurs twice in one product.
    // The quantity tab edits those same inputs, never a second set of submitted prices.
    function renderLotPrices(product) {
        const unit = product.querySelector('[data-field="unit"]').value;
        const lines = [...product.querySelectorAll('[data-material-line]')]
            .filter(line => !line.querySelector('[data-tier-editor]').hidden);
        for (const option of product.querySelectorAll('[data-quantity-option]')) {
            const amount = option.querySelector('[data-quantity]').value;
            const valid = /^[1-9]\d{0,9}$/.test(amount);
            const lot = valid ? format.format(amount) + ' ' + unit : '';
            const panel = option.querySelector('[data-lot-prices]');
            const rows = panel.querySelector('[data-lot-rows]');
            const count = panel.querySelector('[data-lot-count]');
            const hint = panel.querySelector('[data-lot-hint]');
            panel.querySelector('[data-lot-title]').textContent = lot ? '· ' + lot : '';
            rows.replaceChildren();
            hint.hidden = !valid || !lines.length;
            if (hint.hidden) {
                count.textContent = '';
                rows.textContent = !valid ? 'Nhập số lượng trước khi chỉnh giá.'
                    : 'Chọn vật tư ở mục Giá vật tư. Vật tư do khách cấp toàn bộ không cần nhập giá.';
                continue;
            }
            function updateCount() {
                const edited = rows.querySelectorAll('.has-lot-price').length;
                count.textContent = edited ? edited + '/' + lines.length + ' giá riêng' : lines.length + ' giá chung';
            }
            for (const line of lines) {
                const original = line.querySelector('[data-tier-price="' + amount + '"]');
                const field = key => line.querySelector('[data-field="' + key + '"]');
                const material = materials[field('material').value];
                const estimate = field('supplier_estimate').checked;
                const override = field('override_price').value.trim();
                const raw = estimate ? field('estimate_price').value.trim() : override || material.price;
                const price = raw == null || raw === '' ? '' : /^[0-9]+$/.test(raw) ? format.format(raw) : raw;
                const row = lotRowTemplate.content.firstElementChild.cloneNode(true);
                const editor = row.querySelector('[data-lot-price]');
                const reset = row.querySelector('[data-reset-lot-price]');
                const name = [material.name, material.pack].filter(Boolean).join(' · ');
                row.querySelector('[data-lot-name]').textContent = name;
                row.querySelector('[data-lot-code]').textContent = material.code + ' · ' + field('group').selectedOptions[0].text;
                row.querySelector('[data-lot-source]').textContent = estimate ? 'Giá tạm NCC' : override ? 'Giá chung đã chỉnh' : 'Giá chuẩn';
                row.querySelector('[data-lot-base]').textContent = price ? price + ' đ/' + material.unit : 'Chưa có giá';
                row.querySelector('[data-lot-unit]').textContent = 'Giá lô này (đ/' + material.unit + ')';
                editor.setAttribute('aria-label', 'Giá ' + name + ' cho ' + lot + ' (đ/' + material.unit + ')');
                editor.placeholder = price || 'Chưa có giá';
                editor.value = original.value;
                reset.setAttribute('aria-label', 'Dùng giá chung cho ' + name + ' · ' + lot);
                function highlight() {
                    reset.disabled = !editor.value.trim();
                    row.classList.toggle('has-lot-price', !reset.disabled);
                }
                editor.addEventListener('input', () => {
                    original.value = editor.value;
                    highlight();
                    updateCount();
                    markPreviewStale();
                });
                reset.addEventListener('click', () => {
                    editor.value = '';
                    editor.dispatchEvent(new Event('input', {bubbles: true}));
                    editor.focus();
                });
                highlight();
                rows.append(row);
            }
            updateCount();
        }
    }

    function prepaidLots(line, material, values) {
        const panel = line.querySelector('[data-paid-stock]');
        const lots = material.paid_lots || [];
        const saved = Array.isArray(values.paid_lots) ? values.paid_lots : [];
        if (!lots.length && !saved.length) return;
        const heading = document.createElement('strong');
        heading.textContent = 'Khách còn vật tư đã thanh toán · ' + material.name;
        panel.append(heading);
        const hint = document.createElement('p');
        hint.textContent = 'Chọn đúng lô và phiên bản. ERP ưu tiên lô gần hết hạn, chỉ trừ đến mức cần dùng. Không nhập lại vào tồn Life Gift hay lượng khách cấp.';
        panel.append(hint);
        if (saved.some(id => !lots.some(lot => lot.id === id))) {
            heading.textContent = 'Lô đã chọn không còn khả dụng. Kiểm tra lại với Kho.';
        }
        for (const lot of lots) {
            const label = document.createElement('label');
            label.className = 'quote-check';
            const input = document.createElement('input');
            input.type = 'checkbox';
            input.dataset.paidLot = lot.id;
            input.dataset.expiry = lot.expires || '';
            input.checked = saved.includes(lot.id);
            const expiry = lot.expires ? ' · Hạn ' + lot.expires.split('-').reverse().join('/') : '';
            label.append(input, document.createTextNode(' Dùng tối đa ' + lot.available.replace('.', ',') + ' ' +
                material.unit + ' · Lô ' + lot.batch + ' · ' + lot.spec + expiry +
                (lot.matched ? ' · Đã khớp lô kho' : ' · Chỉ dự toán, chờ Kho đối chiếu lô thực tế')));
            const warning = document.createElement('small');
            warning.className = 'alert';
            warning.hidden = true;
            label.append(warning);
            panel.append(label);
        }
        const skip = document.createElement('label');
        skip.textContent = 'Nếu không dùng tồn, ghi lý do';
        const reason = document.createElement('input');
        reason.dataset.field = 'paid_skip';
        reason.maxLength = 160;
        reason.placeholder = 'Ví dụ khác phiên bản bao bì';
        reason.value = values.paid_skip || '';
        skip.append(reason);
        panel.append(skip);
        const update = () => {
            skip.hidden = Boolean(panel.querySelector('input:checked')) || !lots.length;
        };
        panel.addEventListener('change', update);
        update();
        panel.hidden = false;
    }

    function addMaterial(product, values) {
        const material = materials[values.material];
        if (!material) return;
        const line = lineTemplate.content.firstElementChild.cloneNode(true);
        const price = material.price === null ? 'Chưa có giá vốn' : `Giá chuẩn ${format.format(material.price)} đ/${material.unit}`;
        const packaging = material.kind === 'packaging';
        const request = requestFor(product);
        const actual = request && material.unit.trim().toLowerCase() === request.package_unit;
        const needsBasis = request && request.package_size > 1 && !actual && packaging;
        const hasMultiplePackages = request?.packaging_layers?.length || request?.values.outer_quantity;
        const defaultBasis = packaging ? (hasMultiplePackages || needsBasis ? '' : actual ? 'package' : 'pack') : 'piece';
        const group = line.querySelector('[data-field="group"]');
        const allowedGroups = Object.entries(groups).filter(([, [, kind]]) => !kind || kind === material.kind);
        group.replaceChildren();
        for (const section of kind.querySelectorAll('optgroup')) {
            if (section.dataset.family === material.kind) group.append(section.cloneNode(true));
        }
        const catalogKeys = new Set([...group.options].map(option => option.value));
        for (const [key, [label]] of allowedGroups) {
            if (!catalogKeys.has(key)) group.add(new Option(label, key));
        }
        const basisSelect = line.querySelector('[data-field="basis"]');
        const labels = bases(request, product.querySelector('[data-field="unit"]').value);
        const film = request?.package_unit === 'vỉ' && packaging && material.blister_film
            && ['kg', 'g', 'gr', 'gram', 'gam', 'mg'].includes(material.unit.trim().toLowerCase());
        if (film) {
            labels.package = 'Vỉ · ' + request.package_size + ' vỉ/' + request.unit;
            labels.film_lot = 'Nhập riêng từng lô (đã gồm hao hụt)';
        }
        const basisPrompt = needsBasis ? `Chọn theo ${request.package_unit} hay ${request.unit.toLowerCase()}…` : 'Chọn cơ sở tính';
        basisSelect.replaceChildren(new Option(basisPrompt, ''), ...Object.entries(labels).map(([value, label]) => new Option(label, value)));
        const defaults = {per: '1', unit: material.unit, basis: defaultBasis, supply: values.supplied ? '' : 'life-gift',
            supplier_estimate: material.price == null && !values.override_price && !material.paid_lots?.length};
        if (film && !values.quantity && !values.basis) {
            defaults.basis = 'piece';
            defaults.unit = 'mg';
        }
        const link = line.querySelector('[data-field="request_line"]');
        const rows = request?.values.material_requests || [];
        link.add(new Option('Vật tư bổ sung', ''));
        rows.forEach((row, index) => {
            if (row.kind === material.kind && (!materials[row.material_id] || row.material_id === values.material)) {
                link.add(new Option(row.label, String(index + 1)));
            }
        });
        line.querySelector('[data-link-request]').hidden = link.options.length === 1;
        line.querySelector('[data-legacy-supply]').hidden = values.supplied !== true;
        setFields(line, {...defaults, ...values});
        prepaidLots(line, material, values);
        line.querySelector('[data-tier-inputs]').dataset.purchaseUnit = material.unit;
        refreshTierPrices(product, line, values.tier_prices, values.tier_purchases);
        materialHints(line, material, film);
        if (film) filmInputs(line, request, material, values);
        const supply = line.querySelector('[data-field="supply"]');
        const customerQuantity = line.querySelector('[data-field="customer_quantity"]');
        const reason = line.querySelector('[data-field="supply_reason"]');
        const override = line.querySelector('[data-field="override_price"]');
        const priceSource = line.querySelector('[data-price-source]');
        const estimate = line.querySelector('[data-field="supplier_estimate"]');
        const estimatePrice = line.querySelector('[data-field="estimate_price"]');
        const refreshDetails = () => {
            const freeSupply = supply.value === 'customer' || (!supply.value && values.supplied);
            const temporary = estimate.checked && !freeSupply;
            line.querySelector('[data-estimate-choice]').hidden = freeSupply;
            line.querySelector('[data-estimate-fields]').hidden = !temporary;
            line.querySelector('[data-standard-price]').hidden = temporary || freeSupply;
            line.querySelector('[data-tier-editor]').hidden = freeSupply;
            const prepaid = line.querySelector('[data-paid-stock]');
            prepaid.hidden = freeSupply || !prepaid.children.length;
            const shownPrice = freeSupply ? 'Khách cấp' : temporary
                ? (estimatePrice.value ? `Giá tạm NCC · ${estimatePrice.value} đ/${material.unit}` : 'Chờ nhập giá tạm NCC')
                : override.value ? `${override.value} đ/${material.unit} · Giá riêng` : price;
            line.querySelector('[data-material-label]').textContent = [material.code, material.name, material.pack, shownPrice].filter(Boolean).join(' · ');
            const row = rows[Number(link.value) - 1];
            customerQuantity.closest('label').hidden = !['customer', 'mixed'].includes(supply.value);
            reason.closest('label').hidden = !(row && row.supplier !== 'pending' && row.supplier !== supply.value);
            priceSource.textContent = override.value
                ? 'Đang dùng đơn giá nhập riêng.'
                : supply.value === 'customer' || (!supply.value && values.supplied)
                    ? 'Khách cấp toàn bộ theo phương án này.'
                    : ['Danh mục', price, material.price_reference,
                        material.price_valid_until && 'Hạn giá ' + material.price_valid_until.split('-').reverse().join('/'),
                        material.price_updated_at && 'Cập nhật ' + material.price_updated_at.slice(0, 10).split('-').reverse().join('/')
                      ].filter(Boolean).join(' · ');
        };
        supply.addEventListener('change', () => {
            if (!['customer', 'mixed'].includes(supply.value)) customerQuantity.value = '';
            refreshDetails();
        });
        estimate.addEventListener('change', refreshDetails);
        estimatePrice.addEventListener('input', refreshDetails);
        override.addEventListener('input', refreshDetails);
        link.addEventListener('change', () => {
            refreshDetails();
            refreshRequestedMaterials(product);
        });
        refreshDetails();
        if (!allowedGroups.some(([key]) => key === values.group)) group.value = material.group || (packaging ? 'packaging' : 'ingredient');
        line.open = !values.quantity || (film && basisSelect.value === 'pack') || !line.querySelector('[data-paid-stock]').hidden;
        group.addEventListener('change', () => {
            placeMaterial(product, line, group.value);
            group.focus();
            markPreviewStale();
        });
        line.querySelector('[data-delete-material]').addEventListener('click', () => {
            if (line.querySelector('[data-field="quantity"]').value.trim()
                && !window.confirm('Bỏ ' + material.name + ' và các giá riêng của dòng này khỏi sản phẩm?')) return;
            const container = line.parentElement;
            line.remove();
            container.hidden = !container.querySelector('[data-material-line]');
            refreshRequestedMaterials(product);
            materialStatus(product, 'Đã bỏ ' + material.code + '. ');
            renderLotPrices(product);
            (container.hidden ? product : container).querySelector('[data-pick-material]').focus();
            markPreviewStale();
        });
        placeMaterial(product, line, group.value);
        checkLotDates(product);
        materialStatus(product);
        refreshRequestedMaterials(product);
        return line;
    }

    function refreshRequestedMaterials(product) {
        for (const row of product.querySelectorAll('[data-request-material-row]')) {
            const linked = [...product.querySelectorAll('[data-field="request_line"]')]
                .filter(select => select.value === row.dataset.requestMaterialRow);
            const omitted = row.querySelector('[data-request-omit]').checked;
            row.querySelector('[data-request-check]').textContent = linked.length > 1 || (linked.length && omitted)
                ? 'Kiểm tra liên kết trùng'
                : linked.length === 1 ? 'Đã liên kết' : omitted ? 'Đã ghi bỏ' : 'Chờ đối chiếu';
        }
    }

    function addRequestedMaterials(product, request, decisions) {
        const rows = request?.values.material_requests || [];
        if (!rows.length) return;
        const button = product.querySelector('[data-import-request-materials]');
        const status = product.querySelector('[data-request-material-status]');
        const checklist = product.querySelector('[data-request-materials]');
        checklist.hidden = false;
        checklist.open = [...product.querySelectorAll('[data-field="request_line"]')].filter(field => field.value).length !== rows.length;
        const list = checklist.querySelector('[data-request-lines]');
        const supplyLabels = {'life-gift': 'Life Gift cấp', customer: 'Khách cấp', mixed: 'Hai bên cấp', pending: 'Chờ xác nhận'};
        const known = [];
        rows.forEach((row, index) => {
            const number = String(index + 1);
            if (materials[row.material_id]?.kind === row.kind) known.push({row, number});
            const entry = document.createElement('div');
            entry.dataset.requestMaterialRow = number;
            const title = document.createElement('strong');
            title.textContent = row.label;
            const brief = document.createElement('p');
            brief.className = 'subtle';
            brief.textContent = [supplyLabels[row.supplier], row.amount && `Dự kiến ${row.amount} ${row.unit}`, row.requirement,
                row.expected_date && `Ngày dự kiến ${row.expected_date.split('-').reverse().join('/')}`, row.evidence].filter(Boolean).join(' · ');
            const check = document.createElement('p');
            check.className = 'subtle';
            check.dataset.requestCheck = '';
            const omit = document.createElement('input');
            omit.type = 'checkbox';
            omit.dataset.requestOmit = '';
            const omitLabel = document.createElement('label');
            omitLabel.className = 'quote-check';
            omitLabel.append(omit, 'Bỏ dòng này');
            const reason = document.createElement('input');
            reason.maxLength = 160;
            reason.dataset.requestReason = '';
            const reasonLabel = document.createElement('label');
            reasonLabel.append('Lý do bỏ', reason);
            const saved = (Array.isArray(decisions) ? decisions : [])
                .find(entry => entry?.line === number && entry.decision === 'omit');
            omit.checked = Boolean(saved);
            reason.value = saved?.reason ?? '';
            reasonLabel.hidden = !omit.checked;
            omit.addEventListener('change', () => {
                reasonLabel.hidden = !omit.checked;
                refreshRequestedMaterials(product);
                if (omit.checked) reason.focus();
            });
            entry.append(title, brief);
            const pending = request.material_pending?.[index];
            if (pending?.length) {
                const notice = document.createElement('p');
                notice.className = 'quote-intake-note';
                notice.textContent = `Chờ Kinh doanh xác nhận với khách ${pending.join(' và ')}.`;
                entry.append(notice);
            }
            entry.append(check, omitLabel, reasonLabel);
            list.append(entry);
        });
        refreshRequestedMaterials(product);
        button.hidden = !known.length;
        button.addEventListener('click', () => {
            const present = new Set([...product.querySelectorAll('[data-field="request_line"]')].map(field => field.value));
            const next = known.filter(({number}) => !present.has(number) &&
                !list.querySelector(`[data-request-material-row="${number}"] [data-request-omit]`).checked);
            status.hidden = false;
            if (form.querySelectorAll('[data-material-line]').length + next.length > 50) {
                status.textContent = 'Bảng tính hỗ trợ tối đa 50 dòng vật tư.';
                return;
            }
            if (!next.length) {
                status.textContent = 'Các mã vật tư đã được đối chiếu.';
                return;
            }
            const lines = next.map(({row, number}) => addMaterial(product, {
                material: row.material_id, request_line: number, supply: row.supplier === 'pending' ? '' : row.supplier,
            }));
            status.textContent = `Đã thêm ${next.length} dòng. Kiểm tra bên cấp, nhập định mức và tồn xác nhận.`;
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

    function setFees(product, values, requestedServices) {
        const savedFees = new Map((Array.isArray(values) ? values : []).map(fee => [fee?.kind, fee]));
        const requestedFees = new Map((requestedServices ?? []).map(fee => [fee.kind, fee]));
        const panel = product.querySelector('[data-additional-fees]');
        panel.open = Boolean(savedFees.size || requestedFees.size);
        function updateCount() {
            const count = [...panel.querySelectorAll('[data-fee-state]')].filter(state => state.value).length;
            panel.querySelector('[data-fee-count]').textContent = count ? count + ' dịch vụ' : 'Tùy chọn';
        }
        panel.addEventListener('change', updateCount);
        for (const row of product.querySelectorAll('[data-fee-kind]')) {
            const saved = savedFees.get(row.dataset.feeKind);
            const requested = requestedFees.get(row.dataset.feeKind);
            const state = row.querySelector('[data-fee-state]');
            const amount = row.querySelector('[data-fee-amount]');
            if (requested) {
                state.options[0].disabled = true;
                state.required = true;
                const label = [...state.options].find(option => option.value === requested.state).textContent;
                const hint = row.querySelector('[data-fee-request]');
                hint.textContent = 'Kinh doanh đề nghị · ' + label;
                hint.hidden = false;
            }
            state.value = saved?.state ?? requested?.state ?? '';
            amount.value = saved?.amount ?? '';
            const refresh = () => {
                const separate = ['separate', 'allocate'].includes(state.value);
                row.classList.toggle('has-fee', Boolean(state.value));
                amount.closest('label').hidden = !separate;
                amount.required = separate;
                if (!separate) amount.value = '';
            };
            state.addEventListener('change', refresh);
            refresh();
        }
        updateCount();
    }

    function restoreRecipe(product) {
        if (!recipes.length) return;
        const panel = product.querySelector('[data-restore-recipe]');
        const select = panel.querySelector('[data-recipe-source]');
        const preview = panel.querySelector('[data-recipe-preview]');
        const button = panel.querySelector('[data-copy-recipe]');
        panel.hidden = false;
        select.add(new Option('Chọn dòng để đối chiếu…', ''));
        recipes.forEach((recipe, i) => select.add(new Option(recipe.label, String(i))));
        button.disabled = true;
        select.addEventListener('change', () => {
            const recipe = recipes[select.value];
            button.disabled = !recipe;
            preview.textContent = recipe ? recipe.label + ' · ' + recipe.components.map(c =>
                (materials[c.material]?.name || 'Mã không còn trong danh mục') + ' ' + (c.quantity || '') + ' ' + (c.unit || '')
            ).join(', ') : '';
        });
        button.addEventListener('click', () => {
            const lines = recipes[select.value].components;
            const present = new Set([...product.querySelectorAll('[data-field="material"]')].map(el => el.value));
            const next = lines.filter(c => materials[c.material] && !present.has(c.material));
            if (!next.length) {
                preview.textContent = 'Các mã đã có trong sản phẩm hoặc không còn trong danh mục.';
                return;
            }
            if (form.querySelectorAll('[data-material-line]').length + next.length > 50) {
                preview.textContent = 'Bảng tính hỗ trợ tối đa 50 dòng vật tư.';
                return;
            }
            if (!window.confirm('Đã đối chiếu công thức? Thêm ' + next.length + ' dòng vào ' +
                    product.querySelector('[data-product-title]').textContent + '?')) return;
            for (const line of next) addMaterial(product, line);
            renderLotPrices(product);
            materialStatus(product, 'Đã thêm ' + next.length + ' dòng. ');
            preview.textContent = 'Đã lấy ' + next.length + '/' + lines.length +
                ' dòng. Bỏ qua mã đã có hoặc không còn trong danh mục. Kiểm tra lại định mức và nguồn cấp.';
            markPreviewStale();
        });
    }

    function checkLotDates(product) {
        const day = product.querySelector('[data-field="use_on"]').value;
        for (const input of product.querySelectorAll('[data-paid-lot]')) {
            const warning = input.parentElement.querySelector('small');
            const expiry = input.dataset.expiry;
            warning.textContent = !expiry ? 'Chưa có hạn dùng. Đối chiếu với Kho.'
                : day && day > expiry ? 'Hết hạn trước ngày dùng. Chọn lô khác.' : '';
            warning.hidden = !warning.textContent;
        }
    }

    function addProduct(values = {}) {
        const product = productTemplate.content.firstElementChild.cloneNode(true);
        product.querySelector('[data-field="use_on"]').addEventListener('input', () => checkLotDates(product));
        product.querySelector('[data-field="intake_line"]').value = values.intake_line || '';
        const request = requestFor(product);
        const labor = product.querySelector('[data-field="labor_basis"]');
        labor.addEventListener('change', () => refreshLaborBasis(product));
        labor.replaceChildren(...Object.entries(bases(request, values.unit)).map(([value, label]) => new Option(label, value)));
        product.querySelector('[data-labor-unit]').hidden = !request;
        product.querySelector('[data-mold-fields]').hidden = !request?.mold;
        setFields(product, {rounding: '100', material_markup: '40', packaging_markup: '20', labor_margin: '28', ...values});
        refreshProfiles(product, values.profile);
        const grams = product.querySelector('[data-field="water_grams"]');
        const density = product.querySelector('[data-field="density"]');
        for (const field of [grams, density]) {
            field.addEventListener('input', () => {
                if (field.value) (field === density ? grams : density).value = '';
                refreshProfiles(product);
            });
        }
        setFees(product, values.additional_fees, request?.values?.services);
        refreshLaborBasis(product);
        if (request) {
            const context = product.querySelector('[data-request-context]');
            const levels = request.quantities.map(amount => format.format(amount)).join(' / ');
            context.textContent = [values.specification, levels && `Mức yêu cầu: ${levels} ${values.unit}`].filter(Boolean).join(' · ');
            context.hidden = !context.textContent;
            for (const key of ['name', 'specification', 'unit', 'pack_size']) product.querySelector('[data-field="' + key + '"]').readOnly = true;
        } else {
            product.querySelector('[data-field="specification"]').maxLength = 220;
        }
        product.querySelector('[data-field="profile"]').addEventListener('change', event => refreshProfiles(product, event.target.value));
        const saved = Array.isArray(values.quantity_options)
            ? values.quantity_options.filter(option => option && typeof option === 'object')
            : String(values.quantities ?? '').trim().split(/\s+/).filter(Boolean).map(quantity => ({quantity}));
        for (const option of saved.length ? saved.slice(0, maxQuantityLevels) : [{}]) addQuantity(product, option);
        refreshLaborBasis(product);
        product.querySelector('[data-add-quantity]').addEventListener('click', () => {
            const added = addQuantity(product);
            for (const field of added.querySelectorAll('[data-full-only]')) field.hidden = mode.value === 'fee';
            added.querySelector('[data-quantity]').focus();
            refreshLaborBasis(product);
            if (mode.value !== 'fee') renderLotPrices(product);
            markPreviewStale();
        });
        product.querySelector('[data-jump-lot-prices]').addEventListener('click', () => {
            showView('commercial');
            const panel = product.querySelector('[data-lot-prices]');
            panel.open = true;
            panel.querySelector('summary').focus();
            panel.scrollIntoView({block: 'center'});
        });
        const lines = product.querySelector('[data-material-lines]');
        for (const [key, [label]] of Object.entries(groups)) {
            const section = document.createElement('section');
            section.dataset.materialGroup = key;
            section.hidden = true;
            const title = document.createElement('h4');
            title.textContent = label;
            const add = document.createElement('button');
            add.type = 'button';
            add.className = 'secondary';
            add.dataset.pickMaterial = key;
            add.textContent = '+ Thêm';
            add.setAttribute('aria-label', 'Thêm vật tư nhóm ' + label);
            title.append(add);
            section.append(title);
            lines.append(section);
        }
        for (const material of values.components ?? []) addMaterial(product, material);
        addRequestedMaterials(product, request, values.request_materials);
        restoreRecipe(product);
        product.querySelector('[data-delete-product]').addEventListener('click', () => {
            product.remove();
            renumber();
            markPreviewStale();
        });
        materialStatus(product);
        product.addEventListener('click', event => {
            const button = event.target.closest('[data-pick-material]');
            if (!button) return;
            selectedProduct = product;
            picked.clear();
            search.value = '';
            kind.value = button.dataset.pickMaterial || '';
            if (kind.selectedIndex < 0) kind.value = '';
            document.querySelector('#cost-picker-title').textContent =
                'Thêm vật tư · ' + product.querySelector('[data-product-title]').textContent;
            listMaterials();
            dialog.showModal();
            search.focus();
        });
        showEnglishFields(product);
        products.append(product);
        renumber();
    }

    function searchable(value) {
        return value.toLowerCase().normalize('NFD').replace(/\p{M}/gu, '').replaceAll('đ', 'd');
    }

    function updatePicked(count) {
        confirmMaterials.disabled = picked.size === 0;
        confirmMaterials.textContent = picked.size ? 'Thêm ' + picked.size + ' vật tư đã chọn' : 'Thêm vật tư đã chọn';
        result.textContent = picked.size + ' đã chọn · ' + count + ' vật tư tìm thấy'
            + (count > 80 ? ' · Tìm tên để thu hẹp' : !count ? ' · Thử chọn tất cả nhóm hoặc đổi từ khóa.' : '');
    }

    function listMaterials() {
        const query = searchable(search.value.trim());
        const added = new Set([...selectedProduct.querySelectorAll('[data-field="material"]')].map(input => input.value));
        const matches = Object.entries(materials).filter(([, item]) =>
            (!kind.value || item.kind === kind.value || item.group === kind.value) && searchable(`${item.code} ${item.name} ${item.pack} ${groups[item.group]?.[0] || ''} ${item.keywords || ''}`).includes(query));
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
                updatePicked(matches.length);
            });
            const used = added.has(id) ? ' · Đã dùng trong sản phẩm này' : '';
            const price = item.price == null ? 'Chưa có đơn giá' : `${format.format(item.price)} đ/${item.unit}`;
            const description = document.createElement('span');
            const rate = document.createElement('small');
            description.textContent = [item.code, item.name, item.pack].filter(Boolean).join(' · ') + used;
            rate.textContent = [groups[item.group]?.[0], price].filter(Boolean).join(' · ');
            description.append(rate);
            label.append(check, description);
            options.append(label);
        }
        updatePicked(matches.length);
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

    form.addEventListener('change', event => {
        if (event.target.name !== 'cost_scope') return;
        showView(mode.value === 'fee' ? 'labor' : 'materials');
        for (const product of products.children) refreshLaborBasis(product);
        markPreviewStale();
    });
    book.value = initial.book ?? '';
    terms.value = initial.terms ?? '';
    language.value = initial.letter_language || 'vi';
    termsEn.value = initial.terms_en || '';
    deliveryEn.value = initial.lead_time_en || '';
    initial.products.forEach(addProduct);
    showEnglishFields(form);
    language.addEventListener('change', () => {
        showEnglishFields(form);
        markPreviewStale();
    });
    showView(view.value);
    ready = true;
    for (const tab of tabs) tab.addEventListener('click', () => showView(tab.dataset.costView));
    book.addEventListener('change', () => [...products.children].forEach(product => refreshProfiles(product)));
    document.querySelector('#cost-add-product').addEventListener('click', () => {
        if (products.children.length < 10) {
            addProduct();
            showView(view.value);
            markPreviewStale();
        } else showError('Bảng tính hỗ trợ tối đa 10 sản phẩm.');
    });
    const refreshMaterials = document.querySelector('#cost-refresh-materials');
    refreshMaterials.addEventListener('click', async () => {
        refreshMaterials.disabled = true;
        try {
            const url = new URL(form.getAttribute('action'), document.baseURI);
            url.searchParams.set('catalog', '1');
            const response = await fetch(url);
            if (!response.ok) throw new Error();
            const catalog = await response.json();
            let added = 0;
            for (const [key, item] of Object.entries(catalog)) {
                if (!materials[key]) {
                    materials[key] = item;
                    added++;
                }
            }
            listMaterials();
            result.textContent += added ? ` · Đã nạp ${added} mã mới` : ' · Danh mục đã có đủ các mã';
        } catch {
            result.textContent = 'Chưa nạp được danh mục. Anh/chị có thể bấm nạp lại.';
        } finally {
            refreshMaterials.disabled = false;
        }
    });
    search.addEventListener('input', listMaterials);
    kind.addEventListener('change', listMaterials);
    document.querySelector('#cost-close-picker').addEventListener('click', () => dialog.close());
    confirmMaterials.addEventListener('click', () => {
        if (form.querySelectorAll('[data-material-line]').length + picked.size > 50) {
            result.textContent = 'Bảng tính hỗ trợ tối đa 50 dòng vật tư.';
            return;
        }
        const present = new Set([...selectedProduct.querySelectorAll('[data-field="material"]')].map(input => input.value));
        const repeated = [...picked].filter(id => present.has(id)).map(id => materials[id].code);
        if (repeated.length && !window.confirm(`Đã có ${repeated.join(', ')} trong sản phẩm. Thêm lần nữa sẽ tính thêm chi phí. Anh/chị vẫn muốn thêm?`)) return;
        const added = Array.from(picked, id => addMaterial(selectedProduct, {material: id}));
        materialStatus(selectedProduct, 'Đã thêm ' + added.length + ' dòng. ');
        renderLotPrices(selectedProduct);
        markPreviewStale();
        dialog.close();
        const quantity = added[0].querySelector('[data-field="quantity"]');
        quantity.focus({preventScroll: true});
        quantity.scrollIntoView({block: 'center'});
    });
    form.addEventListener('click', event => {
        const insert = event.target.closest('[data-insert-note]');
        if (insert) insertNote(insert.closest('[data-note-editor]'));
    });
    form.addEventListener('input', event => {
        if (!event.target.closest('[data-restore-recipe]')) scheduleDraft();
        if (event.target.matches('[data-field="vat"]')) event.target.setCustomValidity('');
        if (event.target.matches('[data-field="name"]')) renumber();
        if (event.target.matches('[data-quantity]') || (event.target.matches('[data-field="unit"]') && !event.target.closest('[data-material-line]'))) {
            refreshAllPrices(event.target.closest('[data-product]'));
        }
        if (event.target.matches('[data-lot-rate], [data-lot-reason], [data-field], [data-paid-lot], [data-tier-price], [data-tier-purchase], [data-film-lot], [data-labor-cost-total], [data-quantity], [data-quantity-note], [data-quantity-note-en], #cost-terms-en, #cost-delivery-en, [data-material-moq], [data-packaging-moq], '
            + '[data-request-omit], [data-request-reason], [data-fee-state], [data-fee-amount], #cost-terms, #cost-book, '
            + '[name="valid_until"], [name="lead_time"]')) {
            markPreviewStale();
        }
    });
    form.addEventListener('invalid', event => {
        const fees = event.target.closest('[data-additional-fees]');
        if (fees) {
            if (fees.hidden) showView('commercial');
            fees.open = true;
        }
        const panel = event.target.closest('[data-cost-panel]');
        if (panel?.hidden) showView(panel.dataset.costPanel);
    }, true);
    form.addEventListener('submit', async event => {
        const submitter = event.submitter;
        const returning = submitter?.value === 'clarify';
        const pdf = submitter?.value === 'preview_pdf';
        if (returning && !form.elements.clarify_note.value.trim()) {
            event.preventDefault();
            clarify.open = true;
            showError('Ghi rõ thông tin cần Kinh doanh sửa hoặc bổ sung.');
            form.elements.clarify_note.focus();
            return;
        }
        if (saving || (pdf && dirty)) {
            event.preventDefault();
            if (await (saving || saveDraft())) form.requestSubmit(submitter);
            return;
        }
        if (returning && !window.confirm('Lưu nháp riêng và chuyển yêu cầu sửa cho Kinh doanh?')) {
            event.preventDefault();
            return;
        }
        for (const product of products.children) {
            if (returning) break;
            const vat = product.querySelector('[data-field="vat"]');
            const number = Number(vat.value.trim().replace(',', '.'));
            if (!vat.value.trim() || !Number.isFinite(number) || number < 0 || number > 100) {
                event.preventDefault();
                showView('commercial');
                showError('Nhập thuế suất của sản phẩm từ 0 đến 100, ví dụ 0, 8 hoặc 10.');
                vat.setCustomValidity('Nhập thuế suất từ 0 đến 100, ví dụ 0, 8 hoặc 10.');
                vat.focus();
                vat.reportValidity();
                return;
            }
            for (const amount of product.querySelectorAll('[data-fee-amount]:required')) {
                if (/^(?:0|[1-9][0-9]{0,9}|[1-9][0-9]{0,2}(?:\.[0-9]{3}){1,3})$/.test(amount.value.trim())
                    && amount.value.replaceAll('.', '').trim().length <= 10) continue;
                event.preventDefault();
                const fees = amount.closest('[data-additional-fees]');
                if (fees.hidden) showView('commercial');
                fees.open = true;
                amount.setCustomValidity('Nhập tổng phí đã gồm VAT, ví dụ 500.000.');
                amount.focus();
                amount.reportValidity();
                amount.setCustomValidity('');
                return;
            }
        }
        try {
            form.elements.calculation.value = serialize();
        } catch (err) {
            event.preventDefault();
            showError(err.message);
            return;
        }
        clearTimeout(timer);
        dirty = false;
    });
    function serialize() {
        const calculation = JSON.stringify({book: book.value, quote_mode: mode.value, terms: terms.value,
            letter_language: language.value, terms_en: termsEn.value, lead_time_en: deliveryEn.value,
            products: [...products.children].map(product => ({...readFields(product),
                review_moq: true,
                quantity_options: [...product.querySelectorAll('[data-quantity-option]')].map(row => ({
                    quantity: row.querySelector('[data-quantity]').value,
                    ...(requestFor(product) && !row.querySelector('[data-quantity]').readOnly ? {khvt: true} : {}),
                    labor_rate: row.querySelector('[data-lot-rate]').value,
                    labor_reason: row.querySelector('[data-lot-rate]').value ? row.querySelector('[data-lot-reason]').value : '',
                    labor_cost_total: fixedLabor() ? row.querySelector('[data-labor-cost-total]').value : '',
                    note: row.querySelector('[data-quantity-note]').value,
                    note_en: row.querySelector('[data-quantity-note-en]').value,
                    material_moq: row.querySelector('[data-material-moq]').value,
                    packaging_moq: row.querySelector('[data-packaging-moq]').value,
                })),
                request_materials: [...product.querySelectorAll('[data-request-material-row]')]
                    .filter(row => row.querySelector('[data-request-omit]').checked)
                    .map(row => ({line: row.dataset.requestMaterialRow, decision: 'omit',
                        reason: row.querySelector('[data-request-reason]').value})),
                additional_fees: [...product.querySelectorAll('[data-fee-kind]')]
                    .map(row => ({kind: row.dataset.feeKind, state: row.querySelector('[data-fee-state]').value,
                        amount: row.querySelector('[data-fee-amount]').value}))
                    .filter(fee => fee.state),
                components: [...product.querySelectorAll('[data-material-line]')].map(line => {
                    const component = readFields(line);
                    if (!line.querySelector('[data-paid-stock]').hidden) {
                        component.paid_lots = [...line.querySelectorAll('[data-paid-lot]:checked')].map(i => i.dataset.paidLot);
                    }
                    if (!component.paid_skip || component.paid_lots?.length) delete component.paid_skip;
                    const prices = [...line.querySelectorAll('[data-tier-price]')].filter(i => i.value.trim());
                    const purchases = [...line.querySelectorAll('[data-tier-purchase]')].filter(i => i.value.trim());
                    if (purchases.length && !line.querySelector('[data-tier-editor]').hidden) {
                        component.tier_purchases = Object.fromEntries(purchases.map(i => [i.dataset.tierPurchase, i.value]));
                    }
                    if (prices.length && !line.querySelector('[data-tier-editor]').hidden) {
                        component.tier_prices = Object.fromEntries(prices.map(i => [i.dataset.tierPrice, i.value]));
                    }
                    if (component.basis === 'film_lot') {
                        component.film_lots = Object.fromEntries([...line.querySelectorAll('[data-film-lot]')]
                            .map(input => [input.dataset.filmLot, input.value]));
                    }
                    return component;
                }),
            })),
        });
        if (new TextEncoder().encode(calculation).length > Number(form.dataset.maxInput)) {
            throw new RangeError('Bảng tính quá dài. Rút gọn ghi chú hoặc dùng hồ sơ riêng cho một số sản phẩm.');
        }
        return calculation;
    }
})();
