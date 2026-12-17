/* ProspectIQ app shell: theme, nav, toasts, confirm dialogs, loading states, kanban, polling, charts. */
(function () {
  'use strict';
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
  const csrf = () => (document.cookie.match(/csrftoken=([^;]+)/) || [])[1] || '';
  const icons = () => window.lucide && window.lucide.createIcons();
  window.piq = { icons, csrf };

  /* ---------- theme ---------- */
  function applyTheme(mode) {
    const dark = mode === 'dark' || (mode === 'system' && matchMedia('(prefers-color-scheme: dark)').matches);
    document.documentElement.dataset.theme = dark ? 'dark' : 'light';
    document.dispatchEvent(new CustomEvent('piq:theme', { detail: { dark } }));
  }
  const tt = $('#theme-toggle');
  if (tt) tt.addEventListener('click', () => {
    const next = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
    try { localStorage.setItem('piq-theme', next); } catch (e) {}
    applyTheme(next);
  });

  /* ---------- mobile nav ---------- */
  const sb = $('#sidebar'), scrim = $('#scrim');
  function nav(open) {
    if (!sb) return;
    sb.classList.toggle('open', open); scrim.classList.toggle('show', open);
    document.body.style.overflow = open ? 'hidden' : '';
    if (open) { const first = $('a', sb); first && first.focus(); } else { const b = $('[data-nav-open]'); b && b.focus(); }
  }
  $$('[data-nav-open]').forEach(b => b.addEventListener('click', () => nav(true)));
  $$('[data-nav-close]').forEach(b => b.addEventListener('click', () => nav(false)));
  document.addEventListener('keydown', e => { if (e.key === 'Escape') { nav(false); closePop(); } });

  /* ---------- notifications popover ---------- */
  const nb = $('#notif-btn'), np = $('#notif-pop');
  function closePop() { if (np && !np.hidden) { np.hidden = true; nb.setAttribute('aria-expanded', 'false'); } }
  if (nb) {
    nb.addEventListener('click', e => { e.stopPropagation(); np.hidden = !np.hidden; nb.setAttribute('aria-expanded', String(!np.hidden)); });
    document.addEventListener('click', e => { if (!$('#notif-wrap').contains(e.target)) closePop(); });
  }

  /* ---------- toasts (Django messages + JS) ---------- */
  const ICON = { success: 'check', error: 'octagon-alert', warning: 'triangle-alert', info: 'info' };
  function toast(level, text, sticky) {
    level = { debug: 'info', warning: 'warning', error: 'error', success: 'success', info: 'info' }[level] || 'info';
    const box = $('#toasts'); if (!box) return;
    const el = document.createElement('div');
    el.className = 'toast ' + level; el.setAttribute('role', level === 'error' ? 'alert' : 'status');
    el.innerHTML = '<span class="ti"><i data-lucide="' + ICON[level] + '"></i></span><p class="text-sm flex-1 pt-0.5"></p><button class="btn btn-ghost btn-sm" style="min-height:28px;padding:0 .4rem" aria-label="Dismiss"><i data-lucide="x"></i></button>';
    el.querySelector('p').textContent = text;
    const close = () => { el.classList.add('out'); setTimeout(() => el.remove(), 300); };
    el.querySelector('button').addEventListener('click', close);
    box.appendChild(el); icons();
    if (!sticky && level !== 'error') setTimeout(close, 6500);
  }
  window.piq.toast = toast;
  const flash = $('#flash');
  if (flash) { try { JSON.parse(flash.textContent).forEach(m => toast(m.level, m.text)); } catch (e) {} }

  /* ---------- confirm dialogs: <form data-confirm="Body text" data-confirm-label="Delete"> ---------- */
  const dlg = $('#confirm-dlg');
  document.addEventListener('submit', e => {
    const f = e.target;
    const cs = f.matches('form[data-confirm]') ? f : (e.submitter && e.submitter.dataset && e.submitter.dataset.confirm ? e.submitter : null);
    if (cs && !f.dataset.confirmed && dlg && dlg.showModal) {
      e.preventDefault();
      $('#cd-title').textContent = cs.dataset.confirmTitle || 'Are you sure?';
      $('#cd-body').textContent = cs.dataset.confirm;
      const ok = $('#cd-ok'); ok.textContent = cs.dataset.confirmLabel || 'Confirm';
      ok.className = 'btn ' + (cs.dataset.confirmTone === 'primary' ? 'btn-primary' : 'btn-danger');
      dlg.returnValue = ''; dlg.showModal();
      dlg.addEventListener('close', function once() {
        dlg.removeEventListener('close', once);
        if (dlg.returnValue === 'ok') { f.dataset.confirmed = '1'; (e.submitter ? f.requestSubmit(e.submitter) : f.requestSubmit()); setTimeout(() => delete f.dataset.confirmed, 500); }
      });
      return;
    }
    // loading state + double-submit guard
    const btn = e.submitter || $('button[type=submit], button:not([type])', f);
    if (btn && !f.hasAttribute('data-no-loading') && !f.matches('[method=dialog]')) {
      if (f.dataset.submitting) { e.preventDefault(); return; }
      f.dataset.submitting = '1';
      setTimeout(() => { btn.classList.add('is-loading'); if (btn.dataset.loadingText) btn.textContent = btn.dataset.loadingText; }, 0);
    }
  });
  window.addEventListener('pageshow', e => { if (e.persisted) $$('form[data-submitting]').forEach(f => { delete f.dataset.submitting; $$('.is-loading', f).forEach(b => b.classList.remove('is-loading')); }); });

  /* ---------- copy ---------- */
  document.addEventListener('click', async e => {
    const b = e.target.closest('[data-copy]'); if (!b) return;
    const src = $(b.dataset.copy); const text = src ? (src.value !== undefined ? src.value : src.textContent) : '';
    try { await navigator.clipboard.writeText(text); toast('success', 'Copied to clipboard.'); }
    catch (err) { if (src && src.select) { src.select(); document.execCommand('copy'); toast('success', 'Copied to clipboard.'); } else toast('error', 'Copy failed. Select the text and copy it manually.'); }
  });

  /* ---------- bulk selection ---------- */
  const master = $('[data-select-all]');
  if (master) {
    const rows = () => $$('input[name=ids]');
    const bar = $('#bulk-bar');
    const sync = () => { const n = rows().filter(r => r.checked).length; if (bar) { bar.hidden = n === 0; $('#bulk-count').textContent = n + ' selected'; } master.checked = n && n === rows().length; master.indeterminate = n > 0 && n < rows().length; };
    master.addEventListener('change', () => { rows().forEach(r => r.checked = master.checked); sync(); });
    document.addEventListener('change', e => { if (e.target.name === 'ids') sync(); });
    sync();
  }

  /* ---------- kanban drag & drop (keyboard fallback: status menu on each card) ---------- */
  let dragged = null;
  $$('.kcard[draggable]').forEach(c => {
    c.addEventListener('dragstart', e => { dragged = c; c.classList.add('dragging'); e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', c.dataset.id); });
    c.addEventListener('dragend', () => { c.classList.remove('dragging'); $$('.kcol').forEach(k => k.classList.remove('over')); });
  });
  $$('.kcol').forEach(col => {
    col.addEventListener('dragover', e => { e.preventDefault(); col.classList.add('over'); });
    col.addEventListener('dragleave', () => col.classList.remove('over'));
    col.addEventListener('drop', async e => {
      e.preventDefault(); col.classList.remove('over'); if (!dragged) return;
      const card = dragged, from = card.parentElement, body = $('.kbody', col);
      const fs = window.Flip ? Flip.getState('.kcard') : null; body.appendChild(card); if (fs) Flip.from(fs, { duration: .45, ease: 'power3.out', absolute: true });
      try {
        const r = await fetch('/prospects/move/', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf(), 'x-requested-with': 'fetch' }, body: JSON.stringify({ id: card.dataset.id, status: col.dataset.status }) });
        const j = await r.json(); if (!r.ok) throw new Error(j.error || 'Move failed');
        toast('success', 'Moved to ' + j.label + '.'); updateCounts();
      } catch (err) { from.appendChild(card); toast('error', err.message); }
    });
  });
  function updateCounts() { $$('.kcol').forEach(c => { const n = $$('.kcard', c).length; $('.kcount', c).textContent = n; }); }
  document.addEventListener('change', async e => {
    const s = e.target.closest('select[data-move]'); if (!s) return;
    const card = s.closest('.kcard'); const col = $('.kcol[data-status="' + s.value + '"]'); if (!col) return;
    const from = card.parentElement;
    try {
      const r = await fetch('/prospects/move/', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf() }, body: JSON.stringify({ id: card.dataset.id, status: s.value }) });
      const j = await r.json(); if (!r.ok) throw new Error(j.error);
      $('.kbody', col).appendChild(card); updateCounts(); toast('success', 'Moved to ' + j.label + '.');
    } catch (err) { s.value = from.closest('.kcol').dataset.status; toast('error', err.message || 'Move failed'); }
  });

  /* ---------- scroll reveal ---------- */
  const io = 'IntersectionObserver' in window ? new IntersectionObserver(es => es.forEach(x => { if (x.isIntersecting) { x.target.classList.add('in'); io.unobserve(x.target); } }), { threshold: .12 }) : null;
  $$('.reveal').forEach(el => io ? io.observe(el) : el.classList.add('in'));
  $$('[data-bar]').forEach(b => { const w = b.dataset.bar; b.style.width = '0'; requestAnimationFrame(() => setTimeout(() => b.style.width = w + '%', 80)); });

  /* ---------- count-up ---------- */
  $$('[data-count]').forEach(el => {
    const end = parseInt(el.dataset.count, 10); if (isNaN(end) || matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    const t0 = performance.now(), d = 700; const tick = t => { const p = Math.min(1, (t - t0) / d); el.textContent = Math.round(end * (1 - Math.pow(1 - p, 3))); if (p < 1) requestAnimationFrame(tick); }; requestAnimationFrame(tick);
  });

  /* ---------- charts: Chart.js with a table fallback toggle ---------- */
  $$('.chart-box').forEach(b => b.classList.add('loading'));
  const css = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
  const charts = [];
  window.piq.chart = function (id, cfg, opts) {
    const cv = document.getElementById(id); if (!cv || !window.Chart) return;
    const palette = () => [css('--brand'), css('--sky'), '#7C93C4', '#12B886', '#F59F00', '#A9B8D8', '#3A4F8F', '#9CC3FF'];
    const style = () => {
      Chart.defaults.font.family = 'Geist, system-ui, sans-serif'; Chart.defaults.color = css('--text-2'); Chart.defaults.borderColor = css('--border');
    };
    const build = () => {
      style(); const p = palette();
      cfg.data.datasets.forEach((d, i) => {
        if (cfg.type === 'doughnut') { d.backgroundColor = opts && opts.colors ? opts.colors.map(css) : p; d.borderWidth = 2; d.borderColor = css('--surface-solid'); }
        else if (cfg.type === 'bar') { d.backgroundColor = p[i % p.length]; d.borderRadius = 8; d.maxBarThickness = 38; }
        else { d.borderColor = p[i % p.length]; d.backgroundColor = p[i % p.length] + '1F'; d.fill = true; d.tension = .35; d.pointRadius = 0; d.pointHoverRadius = 4; d.borderWidth = 2.25; }
      });
      return new Chart(cv, cfg);
    };
    cfg.options = Object.assign({ responsive: true, maintainAspectRatio: false, animation: { duration: matchMedia('(prefers-reduced-motion: reduce)').matches ? 0 : 900, easing: 'easeOutQuart' },
      plugins: { legend: { display: cfg.type === 'doughnut' || cfg.data.datasets.length > 1, position: 'bottom', labels: { usePointStyle: true, boxWidth: 8 } } } }, cfg.options || {});
    let ch = build(); cv.closest('.chart-box') && cv.closest('.chart-box').classList.remove('loading'); charts.push({ id, get: () => ch, rebuild: () => { ch.destroy(); ch = build(); } });
    return ch;
  };
  document.addEventListener('piq:theme', () => charts.forEach(c => c.rebuild()));
  $$('[data-chart-toggle]').forEach(b => b.addEventListener('click', () => {
    const wrap = b.closest('[data-chart-card]'); const t = $('.chart-table', wrap), c = $('.chart-box', wrap); const show = t.hidden;
    t.hidden = !show; c.hidden = show; b.textContent = show ? 'Show chart' : 'View as table'; b.setAttribute('aria-pressed', String(show));
  }));

  /* ---------- tab keyboard nav (arrow keys across link tabs) ---------- */
  $$('[role=tablist]').forEach(list => list.addEventListener('keydown', e => {
    if (!['ArrowRight', 'ArrowLeft', 'Home', 'End'].includes(e.key)) return;
    const tabs = $$('[role=tab]', list); let i = tabs.indexOf(document.activeElement); if (i < 0) return;
    i = e.key === 'Home' ? 0 : e.key === 'End' ? tabs.length - 1 : (i + (e.key === 'ArrowRight' ? 1 : -1) + tabs.length) % tabs.length;
    tabs[i].focus(); e.preventDefault();
  }));

  /* ---------- job polling ---------- */
  const jp = $('[data-job-poll]');
  if (jp) {
    const url = jp.dataset.jobPoll; let timer, lastSig = '';
    const BADGE = { queued: 'b-neutral', running: 'b-info', completed: 'b-ok', failed: 'b-danger', review: 'b-warn', cancelled: 'b-neutral', skipped: 'b-neutral' };
    const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
    const ms = v => v == null ? '—' : v < 1000 ? v + 'ms' : (v / 1000).toFixed(1) + 's';
    function render(d) {
      $('#job-bar').style.width = d.progress + '%'; $('#job-pct').textContent = d.progress + '%'; $('#job-step').textContent = d.step || '';
      const b = $('#job-status'); b.className = 'badge ' + (BADGE[d.status] || 'b-neutral'); b.innerHTML = (d.active ? '<span class="dot pulse"></span>' : '') + esc(d.status_label);
      $('#job-tokens').textContent = (d.tokens_in + d.tokens_out) ? (d.tokens_in + d.tokens_out).toLocaleString() + ' tokens' : 'No token data (provider reported none)';
      const er = $('#job-error'); er.hidden = !d.error; er.querySelector('pre').textContent = d.error || '';
      const sig = JSON.stringify(d.executions.map(e => [e.id, e.status, e.summary, e.attempts]));
      if (sig !== lastSig) {
        lastSig = sig;
        $('#timeline').innerHTML = d.executions.length ? d.executions.map(e =>
          '<li class="tl-item ' + esc(e.status) + '"><span class="node"></span><div class="flex flex-wrap items-center gap-2"><strong class="font-display text-sm">' + esc(e.agent) + ' Agent</strong>' +
          '<span class="badge ' + (BADGE[e.status] || 'b-neutral') + '">' + esc(e.status_label) + '</span>' + (e.ai ? '<span class="badge b-info"><i data-lucide="sparkles"></i>AI</span>' : '<span class="badge b-neutral">Basic rules</span>') +
          (e.attempts > 1 ? '<span class="badge b-warn">' + e.attempts + ' attempts</span>' : '') + '<span class="text-xs faint ml-auto">' + esc(e.started) + ' · ' + ms(e.ms) + (e.tokens ? ' · ' + e.tokens + ' tok' : '') + '</span></div>' +
          (e.prospect ? '<div class="text-xs faint mt-0.5">' + (e.prospect_id ? '<a href="/prospects/' + e.prospect_id + '/">' + esc(e.prospect) + '</a>' : esc(e.prospect)) + '</div>' : '') +
          '<p class="text-sm muted mt-1">' + esc(e.summary || (e.status === 'running' ? 'Working…' : '')) + '</p>' + (e.error ? '<p class="text-sm mt-1" style="color:var(--danger)">' + esc(e.error) + '</p>' : '') + '</li>').join('')
          : '<li class="text-sm muted">Waiting for the first agent to start…</li>';
        icons();
      }
      jp.dataset.active = d.active ? '1' : '';
      $('#job-actions-active').hidden = !d.active; $('#job-actions-retry').hidden = d.active || !['failed', 'review', 'cancelled'].includes(d.status);
    }
    async function poll() {
      try { const r = await fetch(url, { headers: { 'x-requested-with': 'fetch' } }); if (r.ok) { const d = await r.json(); render(d); if (!d.active) { if (jp.dataset.wasActive) { toast(d.status === 'completed' ? 'success' : 'warning', 'Research ' + d.status_label.toLowerCase() + '.'); jp.dataset.wasActive = ''; } return; } jp.dataset.wasActive = '1'; } }
      catch (e) { /* transient network error: keep polling */ }
      timer = setTimeout(poll, 1800);
    }
    poll();
  }

  /* ---------- range output for ICP weights ---------- */
  $$('input[type=range][data-weight]').forEach(r => {
    const out = document.getElementById(r.dataset.weight);
    const total = () => { const sum = $$('input[type=range][data-weight]').reduce((a, x) => a + (+x.value), 0); const t = $('#weight-total'); if (t) t.textContent = sum; };
    const upd = () => { out.textContent = r.value; total(); }; r.addEventListener('input', upd); upd();
  });


  /* ---------- v2 polish: progress bar, collapsible sidebar, command palette, spotlight, stagger, rings ---------- */
  const prog = $('#nprog'); let pt;
  const startProg = () => { if (!prog) return; clearTimeout(pt); prog.classList.add('on'); prog.style.width = '28%'; pt = setTimeout(() => prog.style.width = '72%', 380); };
  document.addEventListener('click', e => { const a = e.target.closest('a[href]'); if (!a || a.target || e.metaKey || e.ctrlKey || e.shiftKey) return; const u = new URL(a.href, location.href); if (u.origin === location.origin && u.pathname !== location.pathname + '#' && !a.hash && !a.hasAttribute('download') && !a.dataset.copy) startProg(); });
  document.addEventListener('submit', e => { if (!e.defaultPrevented) startProg(); }, true);
  window.addEventListener('pageshow', () => { if (prog) { prog.style.width = '0'; prog.classList.remove('on'); } });

  try { if (localStorage.getItem('piq-sb') === '1') document.body.classList.add('sb-collapsed'); } catch (e) {}
  const sbt = $('#sb-toggle');
  if (sbt) sbt.addEventListener('click', () => { const c = document.body.classList.toggle('sb-collapsed'); try { localStorage.setItem('piq-sb', c ? '1' : '0'); } catch (e) {} });

  const cmd = $('#cmd');
  if (cmd && cmd.showModal) {
    const q = $('#cmd-q'), items = () => $$('#cmd-list li').filter(li => !li.hidden); let idx = 0;
    const mark = () => items().forEach((li, i) => li.firstElementChild.setAttribute('aria-selected', i === idx));
    const open = () => { cmd.showModal(); q.value = ''; $$('#cmd-list li').forEach(li => li.hidden = false); idx = 0; mark(); q.focus(); icons(); };
    $('#cmd-open') && $('#cmd-open').addEventListener('click', open);
    document.addEventListener('keydown', e => { if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); cmd.open ? cmd.close() : open(); } });
    q.addEventListener('input', () => { const t = q.value.trim().toLowerCase(); $$('#cmd-list li').forEach(li => li.hidden = t && !li.textContent.toLowerCase().includes(t)); idx = 0; mark(); });
    cmd.addEventListener('keydown', e => { const n = items().length; if (!n) return; if (e.key === 'ArrowDown') { idx = (idx + 1) % n; mark(); e.preventDefault(); } else if (e.key === 'ArrowUp') { idx = (idx - 1 + n) % n; mark(); e.preventDefault(); } else if (e.key === 'Enter') { const a = items()[idx]; if (a) location.href = a.firstElementChild.href; } });
    cmd.addEventListener('click', e => { if (e.target === cmd) cmd.close(); });
  }

  $$('[data-stagger]').forEach(c => Array.from(c.children).forEach((el, i) => el.style.setProperty('--i', Math.min(i, 12))));
  if (matchMedia('(pointer: fine)').matches) document.addEventListener('pointermove', e => { const el = e.target.closest && e.target.closest('.spot'); if (!el) return; const r = el.getBoundingClientRect(); el.style.setProperty('--mx', (e.clientX - r.left) + 'px'); el.style.setProperty('--my', (e.clientY - r.top) + 'px'); }, { passive: true });
  $$('.score-ring[style*="--p"]').forEach(r => { const v = parseFloat(r.style.getPropertyValue('--p')); if (isNaN(v) || matchMedia('(prefers-reduced-motion: reduce)').matches) return; r.style.setProperty('--p', 0); requestAnimationFrame(() => requestAnimationFrame(() => r.style.setProperty('--p', v))); });

  document.addEventListener('DOMContentLoaded', icons); icons();
})();
