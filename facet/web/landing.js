// Landing page: theme, reveal on scroll, the modality-gap picture and the live results chart.
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const STATIC = !!window.FACET_STATIC;   // the hosted copy reads saved numbers instead of the local API

function setTheme(t) {
  document.documentElement.dataset.theme = t;
  localStorage.setItem('facet-theme', t);
  $('#theme').innerHTML = window.icon(t === 'dark' ? 'sun' : 'moon');
  drawGap(true);
}
$('#theme').onclick = () => setTheme(document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark');

const io = new IntersectionObserver((es) => es.forEach((e) => { if (e.isIntersecting) { e.target.classList.add('in'); io.unobserve(e.target); } }), { threshold: 0, rootMargin: '0px 0px -6% 0px' });
$$('.reveal').forEach((el) => io.observe(el));
$$('[data-copy]').forEach((b) => (b.onclick = () => { navigator.clipboard?.writeText(b.dataset.copy); b.innerHTML = window.icon('check', 's'); setTimeout(() => (b.innerHTML = window.icon('copy', 's')), 1200); }));

/* the modality gap: two clouds that come together once scores are compared within each cloud */
const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
let rnd = 7;
const rand = () => ((rnd = (rnd * 16807) % 2147483647) / 2147483647);
const gauss = () => Math.sqrt(-2 * Math.log(rand() + 1e-9)) * Math.cos(2 * Math.PI * rand());
const topics = [[-1, -0.6], [0.9, -0.8], [0.2, 0.9], [-0.9, 0.7], [1.1, 0.5]];
const P = [];
topics.forEach(([tx, ty], t) => {
  for (let i = 0; i < 9; i++) P.push({ kind: 'doc', t, a: [130 + tx * 52 + gauss() * 15, 120 + ty * 40 + gauss() * 13], b: [260 + tx * 120 + gauss() * 20, 190 + ty * 95 + gauss() * 18] });
  for (let i = 0; i < 6; i++) P.push({ kind: 'image', t, a: [390 + tx * 52 + gauss() * 15, 262 + ty * 40 + gauss() * 13], b: [260 + tx * 120 + gauss() * 22, 190 + ty * 95 + gauss() * 20] });
});
const Q = { a: [130 + topics[2][0] * 52 + 4, 120 + topics[2][1] * 40 - 6], b: [260 + topics[2][0] * 120 + 8, 190 + topics[2][1] * 95 - 10] };
let g = 0, gTarget = 0, anim = 0;
function nearest(k) {
  const q = Q.a.map((x, i) => x + (Q.b[i] - x) * k);
  return P.map((p, i) => ({ i, d: Math.hypot(p.a[0] + (p.b[0] - p.a[0]) * k - q[0], p.a[1] + (p.b[1] - p.a[1]) * k - q[1]) })).sort((x, y) => x.d - y.d).slice(0, 6).map((x) => x.i);
}
function drawGap(force) {
  const svg = $('#gap-svg');
  if (!svg) return;
  const e = g < 0.5 ? 4 * g * g * g : 1 - Math.pow(-2 * g + 2, 3) / 2;
  const at = (p) => p.a.map((x, i) => x + (p.b[i] - x) * e);
  const near = nearest(e);
  const q = at(Q);
  const cDoc = css('--doc'), cImg = css('--image'), line = css('--accent2'), ink = css('--text');
  const labels = e < 0.5
    ? `<text x="70" y="40" fill="${cDoc}" font-size="13" font-weight="600" opacity="${1 - e * 2}">words</text><text x="380" y="360" fill="${cImg}" font-size="13" font-weight="600" opacity="${1 - e * 2}">pictures</text>`
    : '';
  svg.innerHTML = `${labels}${near.map((i) => { const p = at(P[i]); return `<line x1="${q[0]}" y1="${q[1]}" x2="${p[0]}" y2="${p[1]}" stroke="${line}" stroke-width="1.3" stroke-opacity=".75"/>`; }).join('')}
    ${P.map((p, i) => { const [x, y] = at(p); const n = near.includes(i); return p.kind === 'image'
      ? `<rect x="${x - 5}" y="${y - 5}" width="10" height="10" rx="2.5" fill="${cImg}" fill-opacity="${n ? 1 : 0.7}" ${n ? `stroke="${ink}" stroke-width="1.5"` : ''}/>`
      : `<circle cx="${x}" cy="${y}" r="${n ? 5.5 : 4.2}" fill="${cDoc}" fill-opacity="${n ? 1 : 0.7}" ${n ? `stroke="${ink}" stroke-width="1.5"` : ''}/>`; }).join('')}
    <circle cx="${q[0]}" cy="${q[1]}" r="14" fill="${line}" fill-opacity=".18"/><circle cx="${q[0]}" cy="${q[1]}" r="6.5" fill="${ink}"/>
    <text x="${q[0] + 12}" y="${q[1] - 12}" fill="${ink}" font-size="12.5" font-weight="600">“a spacesuit test”</text>
    <text x="260" y="374" text-anchor="middle" fill="${css('--dim')}" font-size="12">${e < 0.5 ? 'the six nearest to the question are all words' : 'the six nearest now include pictures'}</text>`;
  if (force) return;
}
function tick() {
  g += (gTarget - g) * 0.08;
  if (Math.abs(gTarget - g) < 0.002) g = gTarget;
  drawGap();
  if (g !== gTarget) anim = requestAnimationFrame(tick);
}
$$('[data-g]').forEach((b) => (b.onclick = () => {
  gTarget = Number(b.dataset.g);
  $$('[data-g]').forEach((x) => x.classList.toggle('on', x === b));
  cancelAnimationFrame(anim); tick();
}));
let autoplayed = false;
new IntersectionObserver((es) => es.forEach((e) => {
  if (e.isIntersecting && !autoplayed) { autoplayed = true; setTimeout(() => $('[data-g="1"]').click(), 1400); }
}), { threshold: 0.6 }).observe($('#gap-svg'));

/* try it: real searches saved from the app (tools/make_examples.py) */
const EX = STATIC ? 'examples/' : '/static/examples/';
const escHtml = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
const boldMarks = (s) => escHtml(s).replace(/\*\*(.+?)\*\*/g, '<b>$1</b>');
const mmss = (t) => `${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, '0')}`;
const KINDS = { image: 'Photo', audio: 'Recording', video: 'Video', doc: 'PDF', note: 'Note' };
const sound = new Audio();
let soundBtn = null;
function playSound(src, btn) {
  if (soundBtn === btn && !sound.paused) { sound.pause(); return; }
  sound.src = src;
  sound.play().catch(() => {});
  soundBtn = btn;
}
const syncSound = () => $$('[data-snd]').forEach((b) => { b.querySelector('.pb').innerHTML = window.icon(b === soundBtn && !sound.paused ? 'pause' : 'play', 's'); });
['play', 'pause', 'ended'].forEach((e) => sound.addEventListener(e, syncSound));

async function tryIt() {
  let examples;
  try { examples = await (await fetch(EX + 'examples.json')).json(); } catch { $('#try-stage').innerHTML = '<p class="soft">The examples could not be loaded.</p>'; return; }
  const icons = { typed: 'search', spoken: 'mic', photo: 'image' };
  $('#try-tabs').innerHTML = examples.map((e, i) => `<button class="try-tab ${i ? '' : 'on'}" data-i="${i}" role="tab">
    <i>${window.icon(icons[e.query.how], 's')}</i><div><b>${escHtml(e.label)}</b>${e.query.picture ? `<img src="${EX}${e.query.picture}" alt="">` : `<span>“${escHtml(e.query.text)}”</span>`}</div></button>`).join('');
  const show = (i) => {
    sound.pause();
    const e = examples[i];
    $$('.try-tab').forEach((t) => t.classList.toggle('on', Number(t.dataset.i) === i));
    const q = e.query;
    let ask = '';
    if (q.how === 'typed') ask = `<div class="ask-label">You typed</div><div class="ask-text">“${escHtml(q.text)}”</div>`;
    if (q.how === 'spoken') ask = `<div class="ask-label">You said out loud</div><button class="say" data-snd="${EX}${q.audio}"><span class="pb">${window.icon('play', 's')}</span>Hear the question</button><div class="ask-text">“${escHtml(q.text)}”</div>`;
    if (q.how === 'photo') ask = `<div class="ask-label">You showed this photo, with no words</div><img class="ask-photo" src="${EX}${q.picture}" alt="The photo used as the question">`;
    const answer = e.answer?.length ? `<div><div class="found-head" style="margin-bottom:8px">The answer, quoted from your files</div><div class="quotes">${e.answer.map((a) => `<p>${escHtml(a.replace(/\s*\[S\d+\]/g, ''))}</p>`).join('')}</div></div>` : '';
    const cards = e.results.map((r, k) => {
      let pic;
      if (r.audio) pic = `<div class="fc-pic audio"><button class="clip" data-snd="${EX}${r.audio}"><span class="pb">${window.icon('play', 's')}</span>Play from ${mmss(r.start)}</button><span class="rk">#${r.rank}</span></div>`;
      else pic = `<div class="fc-pic ${r.kind === 'doc' ? 'page' : ''}"><img loading="lazy" src="${EX}${r.picture}" alt=""><span class="rk">#${r.rank}</span></div>`;
      return `<div class="fc" style="animation-delay:${k * 70}ms">${pic}<div class="fc-body"><span class="tag k-${r.kind}">${KINDS[r.kind]}</span>
        <div class="fc-what">${escHtml(r.what)}</div>${r.text ? `<div class="fc-text">“${boldMarks(r.text)}”</div>` : ''}<div class="fc-name">${escHtml(r.name)}</div></div></div>`;
    }).join('');
    $('#try-stage').innerHTML = `<div class="ask-row">${ask}</div>${answer}<div><div class="found-head" style="margin-bottom:10px">Facet found</div><div class="found">${cards}</div></div>${e.note ? `<div class="try-note">${escHtml(e.note)}</div>` : ''}`;
    $$('#try-stage [data-snd]').forEach((b) => (b.onclick = () => { playSound(b.dataset.snd, b); }));
  };
  $$('.try-tab').forEach((t) => (t.onclick = () => show(Number(t.dataset.i))));
  show(0);
}
tryIt();

/* the demo video plays only while it is on screen */
const video = $('#demo-video');
if (video) new IntersectionObserver((es) => es.forEach((e) => { if (e.isIntersecting) video.play().catch(() => {}); else video.pause(); }), { threshold: 0.4 }).observe(video);

/* results */
const NAMES = { facet: 'Facet', calibrated: 'No keywords', 'nomic raw': 'Raw cosine', 'clip calibrated': 'CLIP', 'text-only': 'Text only', filename: 'File names' };
let metric = 'hit1';
async function results() {
  let res;
  try { res = await (await fetch(STATIC ? 'eval.json' : '/api/eval')).json(); } catch { $('#res-chart').innerHTML = '<p class="soft">Run python -m facet eval --write to measure.</p>'; return; }
  if (!res.table) return;
  const G = res.groups, T = res.table;
  const methods = Object.keys(NAMES).filter((m) => T[m]);
  const avg = (m, k) => { const xs = G.map((x) => T[m][x]?.[k]).filter((x) => x != null); return xs.reduce((a, b) => a + b, 0) / xs.length; };
  const total = Object.values(res.n_queries).reduce((a, b) => a + b, 0);
  $('[data-count="hit1"]').textContent = `${Math.round(avg('facet', 'hit1') * 100)}%`;
  const lib = Object.values(res.library).reduce((a, b) => a + b, 0);
  $('[data-count="library"]').textContent = lib;
  if (res.pieces) $('[data-count="pieces"]').textContent = res.pieces;
  $('#res-sub').textContent = `${total} queries over ${lib} files: typed, spoken, and photos that are not in the library. Written before any search was run; the misses are kept in.`;
  const render = () => {
    $('#res-chart').innerHTML = `<div class="res-top"><h3>${metric === 'hit1' ? 'Share of queries where the first result is right' : 'Mean reciprocal rank (1.00 = always first)'}</h3>
      <div class="gap-toggle" style="margin:0"><button class="pill ${metric === 'hit1' ? 'on' : ''}" data-m="hit1">Right first</button><button class="pill ${metric === 'mrr' ? 'on' : ''}" data-m="mrr">MRR</button></div></div>
      <div class="res-groups">${G.map((grp) => `<div class="rg"><h4>${grp} <span>(${T.facet[grp]?.n ?? 0})</span></h4>${methods.map((m) => {
        const v = T[m][grp]?.[metric];
        return `<div class="rb ${m === 'facet' ? 'us' : ''}"><span>${NAMES[m]}</span><div class="track"><i data-w="${v == null ? 0 : v * 100}"></i></div><b>${v == null ? '–' : metric === 'hit1' ? `${Math.round(v * 100)}%` : v.toFixed(2)}</b></div>`;
      }).join('')}</div>`).join('')}</div>`;
    $$('[data-m]').forEach((b) => (b.onclick = () => { metric = b.dataset.m; render(); grow(); }));
  };
  const grow = () => requestAnimationFrame(() => $$('#res-chart [data-w]').forEach((i) => (i.style.width = `${i.dataset.w}%`)));
  render();
  new IntersectionObserver((es, o) => es.forEach((e) => { if (e.isIntersecting) { grow(); o.disconnect(); } }), { threshold: 0.2 }).observe($('#res-chart'));
  $('#res-caveat').textContent = res.caveat || '';
}

if (!STATIC) fetch('/api/status').then((r) => r.json()).then((s) => { $('[data-count="pieces"]').textContent = s.counts.pieces; }).catch(() => {});
setTheme(document.documentElement.dataset.theme);
results();
