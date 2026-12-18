/* ProspectIQ landing: intro curtain, hero choreography, scroll-driven frame→video chapters, agent tabs. */
(function () {
  'use strict';
  const $ = (s, r = document) => r.querySelector(s), $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
  const clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x));
  const smooth = (x, a, b) => { x = clamp((x - a) / (b - a)); return x * x * (3 - 2 * x); };
  const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const yr = $('#yr'); if (yr) yr.textContent = new Date().getFullYear();

  /* ---------- hero choreography ---------- */
  let heroDone = false;
  function heroIn() {
    if (heroDone) return; heroDone = true;
    if (!window.gsap || reduce) return;
    const tl = gsap.timeline({ defaults: { ease: 'power4.out' } });
    tl.to('.hero-h1 .line > span', { y: 0, duration: 1.15, stagger: .12 }, 0.05)
      .to('.hero-reveal', { opacity: 1, y: 0, duration: .9, stagger: .12 }, 0.35);
  }
  const intro = $('#intro');
  let seen = false; try { seen = sessionStorage.getItem('piq-intro') === '1'; } catch (e) {}
  function endIntro() { if (!intro) return heroIn(); intro.classList.add('done'); setTimeout(() => intro.remove(), 1000); try { sessionStorage.setItem('piq-intro', '1'); } catch (e) {} setTimeout(heroIn, 250); }
  if (!intro || seen || reduce) { intro && intro.remove(); heroIn(); if (reduce) { $$('.hero-h1 .line > span').forEach(s => s.style.transform = 'none'); $$('.hero-reveal').forEach(s => { s.style.opacity = 1; s.style.transform = 'none'; }); } }
  else { const t0 = performance.now(); const go = () => setTimeout(endIntro, Math.max(0, 1700 - (performance.now() - t0))); document.readyState === 'complete' ? go() : addEventListener('load', go); setTimeout(endIntro, 4200); }
  // safety net: never leave hero text hidden
  setTimeout(() => { $$('.hero-h1 .line > span').forEach(s => { if (getComputedStyle(s).transform !== 'none' && !window.gsap) s.style.transform = 'none'; }); if (!window.gsap) $$('.hero-reveal').forEach(s => { s.style.opacity = 1; s.style.transform = 'none'; }); }, 800);

  /* ---------- nav ---------- */
  const nav = $('#nav'), burger = $('#burger'), links = $('#lp-links');
  const film = $("#film");
  const onScrollNav = () => nav.classList.toggle("scrolled", film ? film.getBoundingClientRect().bottom < 80 : scrollY > 40);
  addEventListener('scroll', onScrollNav, { passive: true }); onScrollNav();
  if (burger) {
    burger.addEventListener('click', () => { const o = links.classList.toggle('open'); burger.setAttribute('aria-expanded', String(o)); });
    $$('a', links).forEach(a => a.addEventListener('click', () => { links.classList.remove('open'); burger.setAttribute('aria-expanded', 'false'); }));
  }

  /* ---------- hero: pointer spotlight, parallax, pause when offscreen ---------- */
  const hero = $('.hero'), spot = $('#spot'), hv = $('.hero-video');
  if (hero && matchMedia('(pointer: fine)').matches) hero.addEventListener('pointermove', e => { const r = hero.getBoundingClientRect(); spot.style.setProperty('--mx', (e.clientX - r.left) + 'px'); spot.style.setProperty('--my', (e.clientY - r.top) + 'px'); });
  if (hv) {
    if ('IntersectionObserver' in window) new IntersectionObserver(es => es.forEach(x => x.isIntersecting ? hv.play().catch(() => {}) : hv.pause()), { threshold: .05 }).observe(hero);
    if (reduce) { hv.removeAttribute('autoplay'); hv.pause(); }
  }
  if (window.gsap && window.ScrollTrigger && !reduce) {
    gsap.registerPlugin(ScrollTrigger);
    if (window.SplitText) { gsap.registerPlugin(SplitText); $$('.lp-h2, .story-intro h2, .cta h2').forEach(h => { const sp = SplitText.create(h, { type: 'words' }); gsap.from(sp.words, { opacity: 0, y: 18, filter: 'blur(6px)', duration: .7, ease: 'power3.out', stagger: .05, scrollTrigger: { trigger: h, start: 'top 85%', once: true } }); }); }
    gsap.to('.hero-video', { yPercent: -9, ease: 'none', scrollTrigger: { trigger: '.hero', start: 'top top', end: 'bottom top', scrub: true } });
    gsap.to('.hero-inner', { yPercent: -10, opacity: .2, ease: 'none', scrollTrigger: { trigger: '.hero', start: '20% top', end: 'bottom top', scrub: true } });
  }

  /* ---------- magnetic buttons ---------- */
  if (matchMedia('(pointer: fine)').matches && !reduce) $$('.magnetic').forEach(b => {
    b.addEventListener('pointermove', e => { const r = b.getBoundingClientRect(); b.style.transform = `translate(${(e.clientX - r.left - r.width / 2) * .18}px,${(e.clientY - r.top - r.height / 2) * .28}px)`; });
    b.addEventListener('pointerleave', () => { b.style.transform = ''; });
  });

  /* ---------- agent tabs (roving tabindex, arrow keys) ---------- */
  const list = $('.agent-list');
  if (list) {
    const tabs = $$('[role=tab]', list), panels = $$('.agent-panel');
    const select = (i, focus) => { tabs.forEach((t, j) => { const on = i === j; t.setAttribute('aria-selected', on); t.tabIndex = on ? 0 : -1; panels[j].hidden = !on; }); if (focus) tabs[i].focus(); window.piq && piq.icons(); };
    tabs.forEach((t, i) => t.addEventListener('click', () => select(i)));
    list.addEventListener('keydown', e => {
      const i = tabs.indexOf(document.activeElement); if (i < 0) return; let n = null;
      if (e.key === 'ArrowDown' || e.key === 'ArrowRight') n = (i + 1) % tabs.length; else if (e.key === 'ArrowUp' || e.key === 'ArrowLeft') n = (i - 1 + tabs.length) % tabs.length; else if (e.key === 'Home') n = 0; else if (e.key === 'End') n = tabs.length - 1;
      if (n !== null) { e.preventDefault(); select(n, true); }
    });
  }

  /* ---------- lazy CTA video ---------- */
  const cv = $('.cta-video');
  if (cv && 'IntersectionObserver' in window) new IntersectionObserver((es, o) => es.forEach(x => { if (x.isIntersecting) { cv.src = cv.dataset.lazySrc; cv.play().catch(() => {}); o.disconnect(); } }), { rootMargin: '400px' }).observe(cv);

  /* ---------- chapters: frame → video, scrubbed by scroll ---------- */
  const pinMode = () => matchMedia('(min-width: 900px)').matches && !reduce;
  const fmt = t => { const s = Math.max(0, t); return String(Math.floor(s / 60)).padStart(2, '0') + ':' + (s % 60).toFixed(1).padStart(4, '0'); };
  const chaps = $$('.chapter').map(el => {
    const c = { el, key: el.dataset.chapter, dur: parseFloat(el.dataset.duration) || 6, video: $('.film-video', el), frame: $('.film-frame', el), film: $('.film', el), rec: $('.rec', el),
      recText: $('.rec em', el), tc: $('[data-tc]', el), prog: $('.film-progress i', el), pts: $$('.chap-points li', el), btn: $('.play-toggle', el), cur: 0, target: 0, playing: false, n: $('.chap-n b', el).textContent };
    c.video.addEventListener('loadedmetadata', () => { c.dur = c.video.duration || c.dur; });
    return c;
  });
  const rail = $('#rail'), railLinks = $$('[data-rail]');
  function setRec(c, state) { if (c.rec.dataset.state === state) return; c.rec.dataset.state = state; c.recText.textContent = 'FRAME ' + c.n + ' · ' + (state === 'paused' ? 'PAUSED' : state === 'playing' ? 'PLAYING' : 'COMPLETE'); }
  function setPoints(c, t) { c.pts.forEach(li => li.classList.toggle('on', t >= parseFloat(li.dataset.at))); }
  function frameVideoMix(c, v) { c.video.style.opacity = v; c.frame.style.opacity = 1 - v; }

  let ticking = false;
  function update() {
    ticking = false;
    const pin = pinMode(), vh = innerHeight; let activeKey = null;
    chaps.forEach(c => {
      const r = c.el.getBoundingClientRect(); const total = Math.max(1, r.height - vh); const p = clamp(-r.top / total);
      const near = r.bottom > -vh * .2 && r.top < vh * 1.2; if (r.top < vh * .5 && r.bottom > vh * .5) activeKey = c.key;
      if (!pin || !near) return;
      c.film.style.setProperty('--ry', (-9 * (1 - smooth(p, 0, .22))).toFixed(2) + 'deg');
      c.film.style.setProperty('--rx', (4 * (1 - smooth(p, 0, .22))).toFixed(2) + 'deg');
      c.film.style.setProperty('--sc', (.88 + .12 * smooth(p, 0, .22) - .03 * smooth(p, .92, 1)).toFixed(3));
      c.film.style.setProperty('--sp', p.toFixed(3));
      if (c.playing) return;
      const mix = smooth(p, .12, .22); frameVideoMix(c, mix);
      c.target = clamp((p - .2) / .74) * (c.dur - .05);
      setRec(c, p < .14 ? 'paused' : p > .96 ? 'done' : 'playing');
      c.prog.style.width = (clamp((p - .2) / .74) * 100) + '%';
    });
    if (rail && activeKey) railLinks.forEach(a => { const i = chaps.findIndex(c => c.key === a.dataset.rail), ai = chaps.findIndex(c => c.key === activeKey); a.classList.toggle('active', i === ai); a.classList.toggle('done', i < ai); });
    rail && rail.classList.toggle('show', !!activeKey);
  }
  const req = () => { if (!ticking) { ticking = true; requestAnimationFrame(update); } };
  addEventListener('scroll', req, { passive: true }); addEventListener('resize', req); update();

  // smooth scrubbing loop (eases the video toward the scroll-derived target time)
  (function loop() {
    if (pinMode()) chaps.forEach(c => {
      if (c.playing) { c.tc.textContent = fmt(c.video.currentTime); setPoints(c, c.video.currentTime); c.prog.style.width = (c.video.currentTime / c.dur * 100) + '%'; return; }
      c.cur += (c.target - c.cur) * .16;
      if (Math.abs(c.cur - c.target) < .004) c.cur = c.target;
      if (c.video.readyState >= 1 && Math.abs(c.video.currentTime - c.cur) > .02 && parseFloat(c.video.style.opacity || 0) > .01) c.video.currentTime = c.cur;
      c.tc.textContent = fmt(c.cur); setPoints(c, c.cur);
    });
    requestAnimationFrame(loop);
  })();
  // warm up each chapter's video shortly before it nears the viewport so scrubbing is instant
  if ('IntersectionObserver' in window) chaps.forEach(c => new IntersectionObserver((es, o) => es.forEach(x => { if (x.isIntersecting) { c.video.preload = 'auto'; c.video.load(); o.disconnect(); } }), { rootMargin: '150% 0px' }).observe(c.el));

  // "Play this frame": plays the clip in place; scrolling takes control back
  chaps.forEach(c => {
    if (!c.btn) return;
    const stop = () => { if (!c.playing) return; c.playing = false; c.video.pause(); c.btn.setAttribute('aria-pressed', 'false'); $('span', c.btn).textContent = 'Play this frame'; $('i,svg', c.btn).outerHTML = '<i data-lucide="play"></i>'; window.piq && piq.icons(); c.cur = c.video.currentTime; };
    c.btn.addEventListener('click', () => {
      if (c.playing) return stop();
      c.playing = true; frameVideoMix(c, 1); setRec(c, 'playing'); c.video.muted = true; if (c.video.ended || c.video.currentTime > c.dur - .2) c.video.currentTime = 0; c.video.play().catch(() => stop());
      c.btn.setAttribute('aria-pressed', 'true'); $('span', c.btn).textContent = 'Pause'; $('i,svg', c.btn).outerHTML = '<i data-lucide="pause"></i>'; window.piq && piq.icons();
    });
    c.video.addEventListener('ended', () => { setRec(c, 'done'); c.playing = false; c.btn.setAttribute('aria-pressed', 'false'); $('span', c.btn).textContent = 'Replay'; $('i,svg', c.btn).outerHTML = '<i data-lucide="rotate-ccw"></i>'; window.piq && piq.icons(); });
    ['wheel', 'touchmove'].forEach(ev => addEventListener(ev, stop, { passive: true }));
    addEventListener('keydown', e => { if (['ArrowDown', 'ArrowUp', 'PageDown', 'PageUp', ' ', 'Home', 'End'].includes(e.key)) stop(); });
  });

  // stacked mode (mobile / reduced motion): clips autoplay when visible, or expose controls
  function stackedMode() {
    chaps.forEach(c => {
      c.film.removeAttribute('style'); c.video.style.opacity = 1; c.frame.style.opacity = 0;
      if (reduce) { c.video.controls = true; c.frame.style.opacity = 1; c.video.style.opacity = 0; c.video.addEventListener('play', () => { c.video.style.opacity = 1; c.frame.style.opacity = 0; }); return; }
      c.video.loop = true; c.video.preload = 'metadata';
      new IntersectionObserver(es => es.forEach(x => { if (x.isIntersecting) { c.video.play().then(() => setRec(c, 'playing')).catch(() => {}); } else c.video.pause(); }), { threshold: .45 }).observe(c.film);
    });
  }
  if (!pinMode()) stackedMode();
  let wasPin = pinMode(); addEventListener('resize', () => { const now = pinMode(); if (now !== wasPin) location.reload(); wasPin = now; });
  window.piq && piq.icons();
})();
