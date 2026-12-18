/* Scroll film: the page position picks the frame. Scrolling back rewinds it. */
(function () {
  'use strict';
  const film = document.getElementById('film'), canvas = document.getElementById('film-canvas');
  if (!film || !canvas) return;
  const TOTAL = 288, base = film.dataset.base, ctx = canvas.getContext('2d');
  const still = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const step = innerWidth < 700 ? 2 : 1;           // phones download half the frames
  const imgs = new Array(TOTAL), cue = document.getElementById('film-cue'), end = document.getElementById('film-end'), bar = document.getElementById('film-bar');
  let want = 0, cur = 0, drawn = null, raf = 0;

  function load(i, done) {
    if (imgs[i]) return done && done();
    const im = imgs[i] = new Image();
    im.onload = () => { kick(); done && done(); };
    im.onerror = () => { imgs[i] = null; done && done(); };
    im.src = base + String(i + 1).padStart(3, '0') + '.webp';
  }
  // coarse pass first (whole film scrubbable quickly), then fill the gaps
  const queue = [];
  [16, 8, 4, 2, 1].filter(s => s >= step).forEach(s => { for (let i = 0; i < TOTAL; i += s) if (!queue.includes(i)) queue.push(i); });
  queue.push(TOTAL - 1);
  const next = () => { if (queue.length) load(queue.shift(), next); };

  function nearest(i) {
    for (let d = 0; d < TOTAL; d++) for (const j of [i - d, i + d]) { const m = imgs[j]; if (m && m.complete && m.naturalWidth) return m; }
    return null;
  }
  function draw(force) {
    const im = nearest(Math.round(cur));
    if (!im || (im === drawn && !force)) return;
    drawn = im;
    const w = canvas.width, h = canvas.height;
    // wide screens fill the frame; tall screens show the whole picture so no words are cut off
    const k = (w / h > 1.45 ? Math.max : Math.min)(w / im.naturalWidth, h / im.naturalHeight);
    const dw = im.naturalWidth * k, dh = im.naturalHeight * k;
    ctx.clearRect(0, 0, w, h);
    ctx.drawImage(im, (w - dw) / 2, (h - dh) / 2, dw, dh);
  }
  function tick() {
    raf = 0;
    cur += (want - cur) * 0.22;
    if (Math.abs(want - cur) < 0.3) cur = want;
    draw();
    if (cur !== want) kick();
  }
  function kick() { if (!raf) raf = requestAnimationFrame(tick); }
  function scroll() {
    const r = film.getBoundingClientRect(), p = Math.min(1, Math.max(0, -r.top / Math.max(1, r.height - innerHeight)));
    want = still ? [95, 191, 287][Math.min(2, Math.floor(p * 3))] : p * (TOTAL - 1);
    if (still) { cur = want; load(want); }
    cue.classList.toggle('gone', p > 0.02);
    end.classList.toggle('show', p > 0.96);
    bar.style.width = (p * 100) + '%';
    kick();
  }
  function size() {
    const d = Math.min(2, devicePixelRatio || 1);
    canvas.width = Math.round(canvas.clientWidth * d); canvas.height = Math.round(canvas.clientHeight * d);
    draw(true);
  }
  addEventListener('scroll', scroll, { passive: true });
  addEventListener('resize', () => { size(); scroll(); });
  size();
  if (!still) { load(0); for (let n = 0; n < 6; n++) next(); }
  scroll();
})();
