// Everything that came from the database or the AI goes in as text. Only the chart is markup, and chart.py escaped it.
const $ = (s, r = document) => r.querySelector(s), $$ = (s, r = document) => [...r.querySelectorAll(s)];
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text !== undefined) e.textContent = text; return e; };
const post = (u, b) => fetch(u, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(b)})
  .then(async r => { const j = await r.json(); if (!r.ok) throw new Error(j.error || 'That did not work.'); return j; },
        () => { throw new Error('The app is not running. Start it again and reload.'); });

// ---- ask ----
const form = $('#ask');
if (form) {
  const state = $('#state'), out = $('#out'), go = $('.go', form);
  form.onsubmit = async e => {
    e.preventDefault();
    const t0 = Date.now(), say = () => { state.textContent = `Looking it up (${Math.round((Date.now() - t0) / 1000)} s)`; };
    go.disabled = true; state.className = ''; say(); out.style.opacity = .5;
    const timer = setInterval(say, 1000);
    try {
      const inner = out.parentNode.clientWidth - (innerWidth <= 560 ? 34 : 50) - (innerWidth <= 560 ? 32 : 48);
      show(await post('/api/ask', {question: form.q.value, width: Math.round(inner)}));
      state.textContent = '';
      const ex = $('.examples'); if (ex) ex.hidden = true;
    } catch (x) { out.hidden = true; state.className = 'bad'; state.textContent = x.message; }
    clearInterval(timer); go.disabled = false; out.style.opacity = '';
  };
  $$('.examples button').forEach(b => b.onclick = () => { form.q.value = b.textContent; form.requestSubmit(); });

  const show = a => {
    const s = a.show, card = el('div', 'card');
    const answer = el('p', 'answer', a.answer);
    out.replaceChildren(); out.hidden = false;
    if (a.said_only) return out.append(answer, el('p', 'soft', a.said_only));
    if (s.kind !== 'table' || s.note) {
      card.append(el('h2', '', s.title));
      if (s.kind === 'number') {
        if (s.name) card.append(el('p', 'soft', s.name));
        const tiles = el('div', 'tiles');
        s.tiles.forEach(t => { const d = el('div'); d.append(el('div', 'big', t.value)); if (t.label) d.append(el('div', 'soft', t.label)); tiles.append(d); });
        card.append(tiles);
      }
      if (s.charts.length) {
        const box = el('div', 'charts' + (s.small ? ' small' : ''));
        s.charts.forEach(c => { const d = el('div'); if (c.title) d.append(el('h3', '', c.title)); const pic = el('div'); pic.innerHTML = c.svg; d.append(pic); box.append(d); });
        card.append(box);
      }
      if (s.note) card.append(el('p', 'soft note', s.note));
      out.append(card);
    }
    const src = el('p', 'source ' + (a.source.kind === 'ai' ? 'ai-sql' : a.source.kind));
    src.append(el('b', '', {certified: 'Certified metric', draft: 'Draft metric', ai: 'SQL written by the AI'}[a.source.kind]), el('span', '', a.source.text));
    out.append(src, answer);
    const sql = el('details'); sql.append(el('summary', '', 'The SQL behind it'), el('pre', '', a.sql)); out.append(sql);
    if (a.table.rows.length) {
      const d = el('details'), wrap = el('div', 'scroll'), t = el('table'), head = el('tr'), body = el('tbody'), thead = el('thead');
      a.table.cols.forEach((c, i) => head.append(el('th', a.table.numeric[i] ? 'n' : '', c)));
      a.table.rows.forEach(r => { const tr = el('tr'); r.forEach((v, i) => tr.append(el('td', a.table.numeric[i] ? 'n' : '', v))); body.append(tr); });
      thead.append(head); t.append(thead, body); wrap.tabIndex = 0; wrap.append(t);
      const n = a.table.total, shown = a.table.rows.length;
      d.append(el('summary', '', n === shown ? `The rows (${n.toLocaleString('en')})` : `The rows (the first ${shown} of ${n.toLocaleString('en')})`), wrap);
      d.open = s.kind === 'table'; out.append(d);
    }
  };

  // ---- what the pointer or the keyboard is on ----
  const tip = $('#tip');
  const point = (hit, x, y) => {
    const [head, lines] = JSON.parse(hit.dataset.tip);
    tip.replaceChildren(el('div', 'head', head), ...lines.map(([color, name, value]) => {
      const row = el('div', 'val');
      if (lines.length > 1) { const k = document.createElementNS('http://www.w3.org/2000/svg', 'svg'), r = document.createElementNS(k.namespaceURI, 'rect');
        k.setAttribute('width', 14); k.setAttribute('height', 3); r.setAttribute('width', 14); r.setAttribute('height', 3); r.setAttribute('fill', color); k.append(r); row.append(k); }
      row.append(el('b', '', value)); if (name) row.append(el('span', 'soft', name));
      return row;
    }));
    tip.hidden = false;
    tip.style.left = Math.max(8, Math.min(x + 14, innerWidth - tip.offsetWidth - 8)) + 'px';
    tip.style.top = (y + 18 + tip.offsetHeight > innerHeight ? y - tip.offsetHeight - 12 : y + 18) + 'px';
  };
  out.addEventListener('pointermove', e => { const h = e.target.closest('.hit'); if (h) point(h, e.clientX, e.clientY); else tip.hidden = true; });
  out.addEventListener('pointerleave', () => tip.hidden = true);
  out.addEventListener('focusin', e => { const h = e.target.closest('.hit'); if (h && h.matches(':focus-visible')) { const b = h.getBoundingClientRect(); point(h, b.left + b.width / 2, b.top + b.height / 2); } });
  out.addEventListener('focusout', () => tip.hidden = true);
}

// ---- connect ----
$$('form.ai').forEach(f => f.onsubmit = async e => {
  e.preventDefault();
  const b = $('button', f), old = b.textContent, err = $('.err', f);
  b.disabled = true; b.textContent = 'Connecting'; err.textContent = '';
  try { await post('/api/connect', Object.fromEntries(new FormData(f))); location.href = '/'; }
  catch (x) { err.textContent = x.message; b.disabled = false; b.textContent = old; }
});
$$('[data-copy]').forEach(b => b.onclick = async () => {
  const code = $('#' + b.dataset.copy);
  try { await navigator.clipboard.writeText(code.textContent); b.textContent = 'Copied'; setTimeout(() => b.textContent = 'Copy', 1500); }
  catch (x) { getSelection().selectAllChildren(code); }
});
