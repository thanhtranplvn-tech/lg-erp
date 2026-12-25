(() => {
  const panel = document.querySelector('.rw-sim')
  if (!panel) return
  const {levels, personal} = JSON.parse(panel.dataset.policy)
  const input = panel.querySelector('input')
  const quick = panel.querySelectorAll('[data-sales]')
  const write = (key, text) => { panel.querySelector('[data-' + key + ']').textContent = text }
  const money = x => x.toLocaleString('vi-VN') + ' đ'

  function simulate() {
    const millions = input.valueAsNumber
    const value = Math.round(millions * 1e6)
    for (const b of quick) b.setAttribute('aria-pressed', String(Number(b.dataset.sales) === millions))
    if (!Number.isFinite(millions) || millions < 0 || value > levels[levels.length - 1][0]) {
      write('rate', millions > 0 ? 'Vượt mốc đã duyệt. Chờ bổ sung tỷ lệ.' : 'Nhập doanh số từ 0.')
      write('own', '—')
      write('fund', '—')
      write('change', '')
      return
    }
    const rate = levels.filter(([min]) => min <= value).pop()[1]
    const gross = Number((BigInt(value) * BigInt(rate) + 5000n) / 10000n)
    const own = Number((BigInt(gross) * BigInt(personal) + 50n) / 100n)
    const delta = own - Number(panel.dataset.base)
    write('rate', (rate / 100).toFixed(2).replace('.', ',') + '% trên toàn bộ doanh số đủ điều kiện')
    write('own', money(own))
    write('fund', money(gross - own))
    write('change', !panel.dataset.base ? '' : delta === 0 ? 'Bằng mức thưởng kỳ này' :
      (delta > 0 ? 'Tăng ' : 'Giảm ') + money(Math.abs(delta)) + ' so với kỳ này')
  }
  for (const b of quick) b.addEventListener('click', () => {
    input.value = b.dataset.sales
    simulate()
  })
  input.addEventListener('input', simulate)
  simulate()
})()
