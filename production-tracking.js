(() => {
  const top = document.querySelector('.tracking-top-scroll');
  const viewport = document.querySelector('.tracking-scroll');
  if (top && viewport) {
    const table = viewport.querySelector('table');
    const update = () => {
      top.firstElementChild.style.width = `${table.scrollWidth}px`;
      top.hidden = viewport.scrollWidth <= viewport.clientWidth;
      if (!top.hidden) top.scrollLeft = viewport.scrollLeft;
    };
    top.addEventListener('scroll', () => {
      if (viewport.scrollLeft !== top.scrollLeft) viewport.scrollLeft = top.scrollLeft;
    });
    viewport.addEventListener('scroll', () => {
      if (!top.hidden && top.scrollLeft !== viewport.scrollLeft) top.scrollLeft = viewport.scrollLeft;
    });
    const observer = new ResizeObserver(update);
    observer.observe(table);
    observer.observe(viewport);
    update();
  }

  const openMilestone = () => {
    if (!location.hash.startsWith('#milestone-')) return;
    const target = document.getElementById(location.hash.slice(1));
    const details = target?.querySelector('details');
    if (details) {
      details.open = true;
      target.scrollIntoView({ block: 'start' });
    }
  };
  openMilestone();
  window.addEventListener('hashchange', openMilestone);
})();
