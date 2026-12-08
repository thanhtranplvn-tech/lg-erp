for (const preview of document.querySelectorAll('[data-permission-preview]')) {
    const form = preview.closest('form');
    const department = form.elements.namedItem('department');
    const position = form.elements.namedItem('position');
    const group = form.querySelector('[data-member-modules]');
    const preset = form.querySelector('[data-permission-preset]');
    const role = preset.querySelector('[data-permission-role]');
    const apply = preset.querySelector('[data-permission-apply]');
    const submitPreview = preview.querySelector('[data-permission-check]');
    const status = preview.querySelector('[data-permission-result-status]');
    const result = preview.querySelector('[data-permission-result]');
    const guidance = group.querySelector('[data-permission-summary]');
    const fields = [...form.querySelectorAll('input[type="checkbox"][name^="allow_"]')];
    const modules = fields.filter(field => group.contains(field));
    const extraTeams = fields.filter(field => field.name.startsWith('allow_department_membership_'));
    const extraActions = fields.filter(field => !modules.includes(field) && !extraTeams.includes(field));
    const name = field => field.closest('label').querySelector('.permission-name').textContent;
    const teams = field => field.closest('label').dataset.departments?.split(' ') || [];
    const list = items => items.length ? items.join(' · ') : 'Chưa có';
    let pending;

    function highlight() {
        const team = department.value;
        const recommendations = modules.filter(field => teams(field).includes(team));
        for (const field of modules) {
            field.closest('label').classList.toggle('permission-suggested', recommendations.includes(field));
        }
        for (const field of extraActions) {
            const roleMatches = role.value === 'lead' && team !== 'management'
                || role.value === 'executive' && team === 'management';
            field.closest('label').classList.toggle('permission-suggested', roleMatches && teams(field).includes(team));
        }
        guidance.textContent = recommendations.length ? `Gợi ý tick ${recommendations.map(name).join(' · ')}`
            : 'Chọn phòng ban để xem các phân hệ gợi ý.';
        preset.querySelector('[data-permission-preset-message]').textContent = role.value === 'staff'
            ? 'Chọn các phân hệ nhân viên cần dùng hằng ngày.'
            : 'Các quyền quản lý được đánh dấu gợi ý để anh chị xem xét từng quyền.';
        apply.disabled = recommendations.every(field => field.checked);
    }

    function updateDraft() {
        pending?.abort();
        pending = undefined;
        result.hidden = true;
        submitPreview.disabled = false;
        status.textContent = '';
        highlight();
        preview.querySelector('[data-permission-modules]').textContent = list(modules.filter(field => field.checked).map(name));
        preview.querySelector('[data-permission-memberships]').textContent = list(extraTeams.filter(field => field.checked).map(name));
        preview.querySelector('[data-permission-actions]').textContent = list(extraActions.filter(field => field.checked).map(name));
    }

    role.addEventListener('change', highlight);
    form.addEventListener('change', (event) => {
        if (event.target === department || fields.includes(event.target)) updateDraft();
    });
    position.addEventListener('input', updateDraft);
    apply.addEventListener('click', () => {
        for (const field of modules) {
            if (teams(field).includes(department.value)) field.checked = true;
        }
        updateDraft();
    });
    submitPreview.addEventListener('click', async () => {
        const controller = new AbortController();
        pending = controller;
        submitPreview.disabled = true;
        result.hidden = true;
        status.textContent = 'Đang kiểm tra quyền…';
        const data = new URLSearchParams({
            department: department.value,
            position: position.value,
            csrf: form.elements.namedItem('csrf').value,
        });
        for (const field of fields) {
            if (field.checked) data.set(field.name, field.value);
        }
        try {
            const response = await fetch(preview.dataset.permissionPreview, {
                method: 'POST', body: data, signal: controller.signal,
            });
            const rights = await response.json();
            if (pending !== controller) return;
            if (!response.ok) throw new Error(rights.error || 'Chưa kiểm tra được quyền. Vui lòng thử lại.');
            preview.querySelector('[data-effective-modules]').textContent = list(rights.modules);
            preview.querySelector('[data-effective-departments]').textContent = list(rights.departments);
            preview.querySelector('[data-effective-actions]').textContent = list(rights.actions);
            result.hidden = false;
            status.textContent = 'Kết quả theo lựa chọn hiện tại trong biểu mẫu.';
        } catch (error) {
            if (pending === controller) status.textContent = error instanceof SyntaxError
                ? 'Chưa kiểm tra được quyền. Vui lòng thử lại.' : error.message;
        } finally {
            if (pending === controller) {
                pending = undefined;
                submitPreview.disabled = false;
            }
        }
    });
    preset.hidden = false;
    preview.hidden = false;
    updateDraft();
}
