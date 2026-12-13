(() => {
    const screen = document.querySelector('[data-trend]');
    if (!screen) return;
    const score = screen.querySelector('.trend-score');
    const months = screen.querySelector('.trend-months');
    months.addEventListener('click', event => {
        const button = event.target.closest('button');
        if (!button) return;
        const index = [...months.children].indexOf(button);
        for (const item of months.querySelectorAll('button')) {
            item.setAttribute('aria-pressed', String(item === button));
        }
        for (const dot of screen.querySelectorAll('[data-point]')) {
            dot.classList.toggle('chosen', Number(dot.dataset.point) === index);
        }
        score.querySelector('[data-label]').textContent = button.dataset.periodLabel;
        for (const key of ['amount', 'unit', 'achieved']) {
            score.querySelector('[data-' + key + ']').textContent = button.dataset[key];
        }
    });
})();
