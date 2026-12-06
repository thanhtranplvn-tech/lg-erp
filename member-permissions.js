for (const group of document.querySelectorAll('[data-member-modules]')) {
    const department = group.form.elements.namedItem('department');
    const options = group.querySelectorAll('[data-departments]');
    const summary = group.querySelector('[data-permission-summary]');
    const highlight = () => {
        const suggested = [];
        for (const option of options) {
            const matches = option.dataset.departments.split(' ').includes(department.value);
            option.classList.toggle('permission-suggested', matches);
            if (matches) suggested.push(option.querySelector('.permission-name').textContent);
        }
        summary.textContent = suggested.length ? `Gợi ý tick ${suggested.join(' · ')}` : 'Chọn phòng ban để xem các phân hệ gợi ý.';
    };
    department.addEventListener('change', highlight);
    highlight();
}
