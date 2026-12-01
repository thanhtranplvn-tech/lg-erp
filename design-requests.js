(() => {
  const kind = document.querySelector('select[name="kind"]');
  const category = document.querySelector('select[name="category"]');
  function update() {
    document.querySelectorAll('[data-design-kind], [data-design-category]').forEach(group => {
      const enabled = group.dataset.designKind ? group.dataset.designKind === kind.value :
        group.dataset.designCategory === category.value;
      group.hidden = !enabled;
      group.querySelectorAll('input, select, textarea').forEach(input => input.disabled = !enabled);
    });
  }
  if (kind && category) {
    kind.addEventListener('change', update);
    category.addEventListener('change', update);
    update();
  }
})();
