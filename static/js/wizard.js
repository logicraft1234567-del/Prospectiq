/* One question at a time for every multi-field form. Without JS the normal form still works. */
(function () {
  'use strict';
  const el = (t, c, x) => { const n = document.createElement(t); if (c) n.className = c; if (x) n.textContent = x; return n; };
  const COMMON = /^(password|qwerty|letmein|welcome|iloveyou|admin|abc)[0-9!@#]*$|^1234567890?$|^qwertyuiop$/i;

  function meter(input, form) {
    const list = el('ul', 'pw-checks'); list.setAttribute('aria-live', 'polite');
    const value = n => ((form.querySelector('[name=' + n + ']') || {}).value || '').toLowerCase();
    const rules = [
      ['At least 10 characters', v => v.length >= 10],
      ['Not only numbers', v => /\D/.test(v)],
      ['Not your name, email or company', v => !['first_name', 'email', 'company_name'].some(n => { const p = value(n).split('@')[0]; return p.length > 2 && v.toLowerCase().includes(p); })],
      ['Not an easy-to-guess password', v => !COMMON.test(v)]
    ];
    rules.forEach(r => list.appendChild(el('li', '', r[0])));
    input.closest('div').querySelectorAll('.help').forEach(h => h.remove());
    input.after(list);
    input.addEventListener('input', () => {
      const v = input.value; let ok = true;
      rules.forEach((r, i) => { const pass = !!v && r[1](v); ok = ok && pass; list.children[i].classList.toggle('ok', pass); });
      input.setCustomValidity(ok || !v ? '' : 'Finish the checks below to continue.');
    });
  }

  document.querySelectorAll('form.form[method=post]').forEach(form => {
    const news = form.querySelectorAll('input[autocomplete=new-password]');
    if (news.length) {
      meter(news[0], form);
      if (news[1]) news[1].closest('div').querySelectorAll('.help').forEach(h => h.remove());
      if (news[1]) form.addEventListener('input', () => news[1].setCustomValidity(news[1].value && news[1].value !== news[0].value ? 'The passwords don’t match yet.' : ''));
    }
    if (form.classList.contains('flex') || form.hasAttribute('data-no-wizard')) return;
    const all = Array.from(form.elements).filter(c => c.name && !['hidden', 'submit', 'button', 'range'].includes(c.type));
    const names = [...new Set(all.map(c => c.name))];
    if (names.length < 2) return;

    const steps = names.map(name => {
      const group = all.filter(c => c.name === name);
      let box = group[0];
      while (box.parentElement !== form && all.every(c => c.name === name || !box.parentElement.contains(c))) box = box.parentElement;
      if (box === group[0]) { const w = el('div'); box.before(w); const l = box.labels && box.labels[0]; if (l) w.appendChild(l); w.appendChild(box); box = w; }
      return { box, group };
    });
    const submit = form.querySelector('button[type=submit], button:not([type])');
    if (!submit) return;
    const extra = form.querySelector('aside details');
    const review = names.length > 2;
    const bar = el('div', 'wz-bar'), fill = el('i'), count = el('p', 'wz-count'), stage = el('div', 'wz-stage'), error = el('p', 'errorlist wz-error'),
      summary = el('div', 'wz-step wz-review'), nav = el('div', 'wz-nav'), back = el('button', 'btn btn-ghost', 'Back'), next = el('button', 'btn btn-primary', 'Next');
    const finish = el('button', 'btn btn-ghost', 'Finish now'); finish.type = 'button';
    back.type = next.type = 'button'; error.setAttribute('role', 'alert'); count.setAttribute('aria-live', 'polite'); bar.appendChild(fill);
    steps.forEach(s => { s.box.classList.add('wz-step'); s.box.classList.remove('md:col-span-2'); stage.appendChild(s.box); });
    if (review) stage.appendChild(summary);
    // hide the old layout (headings, grids, side column); keep hidden inputs and form-wide errors
    Array.from(form.children).forEach(c => { if (c.tagName !== 'INPUT' && c.tagName !== 'P' && !c.matches('.alert') && !c.contains(submit)) c.hidden = true; });
    let keep = submit; while (keep.parentElement !== form) keep = keep.parentElement;
    keep.hidden = true;
    nav.append(back, finish, next, submit); submit.classList.remove('w-full', 'flex-1');
    form.append(bar, count, stage, error, nav);
    form.classList.add('wizard');

    const total = steps.length + (review ? 1 : 0);
    let at = 0;
    const filled = s => s.group.some(c => c.type === 'checkbox' || c.type === 'radio' ? c.checked : c.value.trim());
    const label = s => { const l = s.box.querySelector('label'); return l ? l.textContent.replace('*', '').trim() : s.group[0].name; };
    const answer = s => {
      const c = s.group[0];
      if (!filled(s)) return 'Skipped';
      if (c.type === 'password') return '••••••••';
      if (c.type === 'checkbox') return 'Yes';
      if (c.type === 'file') return c.files[0].name;
      if (c.tagName === 'SELECT') return Array.from(c.selectedOptions, o => o.text).join(', ');
      return c.value;
    };
    function paintNext() {
      const s = steps[at];
      if (s) next.textContent = !filled(s) && !s.group[0].required ? 'Skip' : 'Next';
    }
    function show(i, focus) {
      const dir = i < at ? 'wz-from-left' : 'wz-from-right'; at = i; error.textContent = '';
      const last = at === total - 1;
      steps.forEach((s, n) => { s.box.hidden = n !== at; });
      summary.hidden = !(review && last);
      if (review && last) {
        summary.replaceChildren(el('h2', 'wz-title', 'Check your answers'));
        steps.forEach((s, n) => {
          const row = el('button', 'wz-row'); row.type = 'button'; row.append(el('span', '', label(s)), el('strong', '', answer(s)));
          row.addEventListener('click', () => show(n, true)); summary.appendChild(row);
        });
        if (extra) summary.appendChild(extra);
      }
      const view = steps[at] ? steps[at].box : summary;
      view.classList.remove('wz-from-left', 'wz-from-right'); void view.offsetWidth; view.classList.add(dir);
      // offered once nothing compulsory is left to answer
      finish.hidden = !review || at >= total - 2 || steps.slice(at).some(s => s.group[0].required);
      back.hidden = at === 0; next.hidden = last; submit.hidden = !last;
      fill.style.width = ((at + 1) / total * 100) + '%';
      count.textContent = steps[at] ? 'Question ' + (at + 1) + ' of ' + steps.length : 'Last step';
      paintNext();
      if (focus && steps[at]) steps[at].group[0].focus({ preventScroll: true });
    }
    function valid(s) {
      const bad = s.group.find(c => !c.checkValidity() || (c.required && !filled(s)));
      if (!bad) return true;
      error.textContent = bad.required && !filled(s) ? 'Please answer this one to continue.' : bad.validationMessage;
      bad.focus(); return false;
    }
    const forward = () => { if (valid(steps[at])) show(at + 1, true); };
    next.addEventListener('click', forward);
    finish.addEventListener('click', () => { if (valid(steps[at])) show(total - 1); });
    back.addEventListener('click', () => show(at - 1, true));
    form.addEventListener('input', paintNext);
    form.addEventListener('keydown', e => {
      if (e.key !== 'Enter' || e.isComposing || e.target.tagName === 'BUTTON' || e.target.tagName === 'SUMMARY') return;
      if (e.target.tagName === 'TEXTAREA' && !(e.ctrlKey || e.metaKey)) return;
      e.preventDefault();
      if (at < total - 1) forward(); else form.requestSubmit(submit);
    });
    form.addEventListener('submit', e => {
      const n = steps.findIndex(s => !s.group.every(c => c.checkValidity()));
      if (at < total - 1) { e.preventDefault(); e.stopPropagation(); forward(); }
      else if (n > -1) { e.preventDefault(); e.stopPropagation(); show(n, true); valid(steps[n]); }
    });
    const failed = steps.findIndex(s => s.box.matches('.field-error') || s.box.querySelector('.field-error, .errorlist'));
    show(failed > -1 ? failed : 0, false);
  });
})();
