(() => {
  const badge = document.getElementById('notification-badge');
  if (!badge) return;

  const link = badge.closest('a');
  const toggle = document.getElementById('notification-sound');
  const status = document.getElementById('notification-sound-status');
  const Audio = window.AudioContext || window.webkitAudioContext;
  const preference = 'erp.notificationSound';
  let sound = false;
  let audio;
  let latest;
  let checking = false;

  try {
    sound = Boolean(Audio && sessionStorage.getItem(preference) === 'on');
  } catch {
    // The preference can still be used for the lifetime of this page.
  }

  async function startAudio() {
    audio ||= new Audio();
    await audio.resume();
  }

  function playSound() {
    if (!audio || audio.state !== 'running') return;
    const note = audio.createOscillator();
    const volume = audio.createGain();
    const now = audio.currentTime;
    note.frequency.setValueAtTime(660, now);
    note.frequency.setValueAtTime(880, now + .11);
    volume.gain.setValueAtTime(.07, now);
    volume.gain.exponentialRampToValueAtTime(.001, now + .25);
    note.connect(volume).connect(audio.destination);
    note.start(now);
    note.stop(now + .25);
  }

  if (Audio) {
    const activate = () => {
      if (sound) startAudio().catch(() => {});
    };
    document.addEventListener('pointerdown', activate, { once: true });
    document.addEventListener('keydown', activate, { once: true });
  }

  if (toggle && Audio) {
    toggle.hidden = false;
    const showSetting = () => {
      toggle.setAttribute('aria-pressed', String(sound));
      status.textContent = sound ? 'Đang bật trên tab này' : 'Đang tắt';
    };
    showSetting();
    toggle.addEventListener('click', async () => {
      toggle.disabled = true;
      if (!sound) {
        try {
          await startAudio();
        } catch {
          status.textContent = 'Trình duyệt chưa cho phép phát âm báo.';
          toggle.disabled = false;
          return;
        }
      }
      sound = !sound;
      try {
        sessionStorage.setItem(preference, sound ? 'on' : 'off');
      } catch {
        // Keep the selection for this page if storage is unavailable.
      }
      showSetting();
      if (sound) playSound();
      toggle.disabled = false;
    });
  }

  async function check() {
    if (document.hidden || checking) return;
    checking = true;
    try {
      const response = await fetch('/notifications/count', { cache: 'no-store', redirect: 'error' });
      if (!response.ok) return;
      const next = await response.json();
      badge.hidden = next.unread === 0;
      badge.textContent = next.unread > 99 ? '99+' : String(next.unread);
      link.setAttribute('aria-label', next.unread ? `Thông báo, ${next.unread} chưa đọc` : 'Thông báo');
      if (sound && latest && (next.unread > latest.unread || next.chat > latest.chat ||
        next.community_comment > latest.community_comment || next.website_lead > (latest.website_lead || 0) ||
        next.production_plan > latest.production_plan || next.plan_collaboration > latest.plan_collaboration ||
        next.task > latest.task || next.meeting > latest.meeting ||
        next.leave > latest.leave || next.leave_unread > latest.leave_unread ||
        next.salary_advance > latest.salary_advance || next.design > latest.design || next.research > latest.research ||
        next.procurement > latest.procurement || next.supplier_payment > latest.supplier_payment ||
        next.research_intake > latest.research_intake ||
        next.manufacturing > latest.manufacturing ||
        next.quality > latest.quality || next.quality_incident > latest.quality_incident ||
        next.training > latest.training ||
        next.document_submission > latest.document_submission ||
        next.customer_handover > latest.customer_handover)) playSound();
      latest = next;
    } catch {
      // Retry on the next check if the network or session is unavailable.
    } finally {
      checking = false;
    }
  }

  check();
  setInterval(check, 30000);
  document.addEventListener('visibilitychange', check);
  window.addEventListener('pageshow', check);
  window.addEventListener('erp:notifications-changed', check);
})();
