(() => {
    const main = document.getElementById('main-content');
    if (!main) return;

    const selector = 'input[type="date"], input[type="datetime-local"]';
    const controls = new WeakMap();
    const datePattern = /^([0-9]{2})\/([0-9]{2})\/([0-9]{4})$/;
    const timePattern = /^([0-9]{2})\/([0-9]{2})\/([0-9]{4})\s+([0-9]{2}):([0-9]{2})$/;
    let nextId = 0;

    function displayDate(value) {
        const [date, time] = value.split('T');
        const [year, month, day] = date.split('-');
        return day ? `${day}/${month}/${year}${time ? ' ' + time : ''}` : '';
    }

    function enhance(source) {
        const label = source.parentElement;
        if (controls.has(source) || label.tagName !== 'LABEL' || !source.form) return;

        const withTime = source.type === 'datetime-local';
        const format = withTime ? 'dd/mm/yyyy hh:mm' : 'dd/mm/yyyy';
        const description = label.textContent.trim();
        const wrapper = document.createElement('div');
        wrapper.className = 'erp-date-entry';
        const display = document.createElement('input');
        display.type = 'text';
        display.id = 'erp-date-' + ++nextId;
        display.placeholder = format;
        display.autocomplete = 'off';
        display.spellcheck = false;
        display.maxLength = withTime ? 16 : 10;
        display.value = displayDate(source.value);
        const notice = document.createElement('small');
        notice.id = display.id + '-notice';
        notice.setAttribute('role', 'alert');
        notice.hidden = true;
        const descriptionIds = source.getAttribute('aria-describedby');
        display.setAttribute('aria-describedby', [descriptionIds, notice.id].filter(Boolean).join(' '));

        let updating = false;
        let picker;
        if (typeof source.showPicker === 'function' && !source.readOnly) {
            picker = document.createElement('button');
            picker.type = 'button';
            picker.className = 'secondary erp-date-picker';
            picker.textContent = 'Lịch';
            picker.setAttribute('aria-label', 'Mở lịch · ' + description);
            picker.addEventListener('click', () => {
                try { source.showPicker(); } catch { display.focus(); }
            });
        }

        function updateAvailability() {
            display.disabled = source.disabled;
            display.readOnly = source.readOnly;
            display.setAttribute('aria-required', String(source.required));
            if (picker) picker.disabled = source.disabled || source.readOnly;
        }

        function clearNotice() {
            notice.hidden = true;
            display.removeAttribute('aria-invalid');
        }

        function errorMessage(allowEmpty = false) {
            if (source.matches(':disabled')) return '';
            if (display.value.trim() && !source.value) return 'Nhập ngày hợp lệ theo ' + format + '.';
            if (source.validity.valueMissing && !allowEmpty) return 'Nhập ngày theo ' + format + '.';
            if (source.validity.rangeUnderflow) return 'Chọn từ ' + displayDate(source.min) + ' trở đi.';
            if (source.validity.rangeOverflow) return 'Chọn đến ' + displayDate(source.max) + '.';
            if (source.validity.stepMismatch) return 'Chọn ngày hoặc giờ theo bước cho phép.';
            return '';
        }

        function report(message) {
            const panel = wrapper.closest('[data-cost-panel][hidden]');
            if (panel) source.form.querySelector(`[data-cost-view="${panel.dataset.costPanel}"]`)?.click();
            for (let ancestor = wrapper.parentElement; ancestor && ancestor !== source.form; ancestor = ancestor.parentElement) {
                if (ancestor.tagName === 'DETAILS') ancestor.open = true;
            }
            notice.textContent = message;
            notice.hidden = false;
            display.setAttribute('aria-invalid', 'true');
            display.focus();
        }

        controls.set(source, {errorMessage, report, updateAvailability});
        source.classList.add('erp-date-source');
        source.tabIndex = -1;
        source.setAttribute('aria-hidden', 'true');
        label.before(wrapper);
        wrapper.append(label);
        label.htmlFor = display.id;
        label.append(display);
        wrapper.append(source);
        if (picker) wrapper.append(picker);
        wrapper.append(notice);
        updateAvailability();

        display.addEventListener('input', () => {
            const match = (withTime ? timePattern : datePattern).exec(display.value.trim());
            const [, day, month, year, hours, minutes] = match || [];
            source.value = match && year !== '0000'
                ? `${year}-${month}-${day}${withTime ? 'T' + hours + ':' + minutes : ''}`
                : '';
            clearNotice();
            updating = true;
            source.dispatchEvent(new Event('input', {bubbles: true}));
            updating = false;
        });
        const updateDisplay = () => {
            if (!updating) display.value = displayDate(source.value);
            clearNotice();
        };
        source.addEventListener('input', updateDisplay);
        source.addEventListener('change', updateDisplay);
        source.form.addEventListener('reset', () => setTimeout(updateDisplay, 0));
    }

    function mount(root) {
        if (root.matches(selector)) enhance(root);
        root.querySelectorAll(selector).forEach(enhance);
    }

    mount(main);
    new MutationObserver(records => {
        for (const record of records) {
            if (record.type === 'attributes') controls.get(record.target)?.updateAvailability();
            for (const node of record.addedNodes) {
                if (node.nodeType === Node.ELEMENT_NODE && main.contains(node)) mount(node);
            }
        }
    }).observe(main, {childList: true, subtree: true, attributes: true, attributeFilter: ['disabled', 'readonly', 'required']});

    main.addEventListener('invalid', event => {
        const widget = controls.get(event.target);
        const message = widget?.errorMessage();
        if (!message) return;
        event.preventDefault();
        widget.report(message);
    }, true);

    main.addEventListener('submit', event => {
        const form = event.target;
        const skipRequired = event.submitter?.formNoValidate || form.noValidate;
        if (skipRequired && !(form.matches('[data-costing-form]') && event.submitter?.value === 'preview')) return;
        for (const source of form.querySelectorAll('.erp-date-source')) {
            const widget = controls.get(source);
            const message = widget.errorMessage(skipRequired);
            if (!message) continue;
            event.preventDefault();
            widget.report(message);
            return;
        }
    }, true);
})();
