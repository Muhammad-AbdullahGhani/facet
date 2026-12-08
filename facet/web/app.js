// Facet app. Plain modules, no build step.
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
const bold = (s) => esc(s).replace(/\*\*(.+?)\*\*/g, '<b>$1</b>');
const clock = (t) => (t == null ? '' : `${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, '0')}`);
const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
const ic = window.icon;

async function getJSON(url) {
  const r = await fetch(url);
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || j.detail || `${r.status}`);
  return j;
}
async function postForm(url, fd) {
  const r = await fetch(url, { method: 'POST', body: fd });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || j.detail || `${r.status}`);
  return j;
}
function toast(msg, ms = 2600) {
  const t = $('#toast');
  t.textContent = msg; t.hidden = false;
  clearTimeout(toast.t); toast.t = setTimeout(() => (t.hidden = true), ms);
}

const KIND = {
  image: { label: 'Photo', plural: 'Photos', icon: 'image' },
  audio: { label: 'Recording', plural: 'Recordings', icon: 'audio' },
  video: { label: 'Video', plural: 'Videos', icon: 'video' },
  doc: { label: 'Document', plural: 'Documents', icon: 'doc' },
  note: { label: 'Note', plural: 'Notes', icon: 'note' },
};
const VIA = { text: 'your words', voice: 'your voice', image: 'your photo', 'image-text': 'text in your photo', keywords: 'exact words' };

const S = { status: null, kind: '', mode: 'search', image: null, imageItem: null, imageUrl: null, voice: null, voiceName: '', peaks: {}, items: null, credits: null, version: -1 };
window.__facet = S;

/* theme */
function setTheme(t) {
  document.documentElement.dataset.theme = t;
  localStorage.setItem('facet-theme', t);
  $('#theme').innerHTML = ic(t === 'dark' ? 'sun' : 'moon');
  $$('canvas[data-wave]').forEach((c) => c._draw && c._draw());
  window.dispatchEvent(new Event('facet-theme'));
}
$('#theme').onclick = () => setTheme(document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark');
setTheme(document.documentElement.dataset.theme);

/* router */
const views = ['search', 'library', 'map', 'eval', 'privacy', 'setup'];
const inited = {};
function route() {
  const v = views.includes(location.hash.slice(1)) ? location.hash.slice(1) : 'search';
  views.forEach((k) => ($(`#v-${k}`).hidden = k !== v));
  $$('[data-view]').forEach((a) => a.classList.toggle('on', a.dataset.view === v));
  closeDrawer();
  const init = { library: loadLibrary, map: initMap, eval: loadEval, privacy: loadPrivacy, setup: loadSetup };
  if (init[v] && (!inited[v] || v === 'library' || v === 'privacy')) { inited[v] = true; init[v](); }
  window.dispatchEvent(new CustomEvent('facet-view', { detail: v }));
}
window.addEventListener('hashchange', route);

/* status */
async function pollStatus() {
  try {
    const st = await getJSON('/api/status');
    const changed = S.status && st.version !== S.status.version;
    S.status = st;
    renderStatus(st);
    if (changed && !$('#v-library').hidden) loadLibrary();
    setTimeout(pollStatus, st.indexing.running ? 1500 : 8000);
  } catch {
    setTimeout(pollStatus, 5000);
  }
}
function renderStatus(st) {
  const c = st.counts;
  $('#stat-kinds').innerHTML = ['image', 'audio', 'video', 'doc'].map((k) => `<span><i class="dot k-${k}"></i>${KIND[k].plural}<b>${c[k] || 0}</b></span>`).join('');
  const ix = st.indexing;
  $('#live-dot').classList.toggle('busy', ix.running);
  $('#stat-bar').hidden = !ix.running;
  if (ix.running) {
    $('#stat-title').textContent = `Reading ${ix.done + 1} of ${ix.total}`;
    $('#stat-bar i').style.width = `${(100 * ix.done) / Math.max(ix.total, 1)}%`;
    $('#stat-note').textContent = ix.current;
  } else {
    $('#stat-title').textContent = 'Library';
    $('#stat-note').textContent = `${c.pieces || 0} searchable pieces`;
  }
}

/* audio */
const player = $('#player');
let playing = { id: null };
function playAt(id, t = 0) {
  const src = `/api/file/${id}`;
  if (playing.id === id && !player.paused && Math.abs(player.currentTime - t) < 0.5) { player.pause(); return; }
  if (playing.id !== id) { player.src = src; playing.id = id; }
  const go = () => { player.currentTime = t || 0; player.play().catch(() => {}); };
  if (player.readyState >= 1) go();
  else { player.addEventListener('loadedmetadata', go, { once: true }); player.load(); }  // preload is off, so start loading here
}
function syncPlayButtons() {
  $$('[data-play]').forEach((b) => {
    const on = Number(b.dataset.play) === playing.id && !player.paused;
    b.innerHTML = ic(on ? 'pause' : 'play');
  });
  $$('canvas[data-wave]').forEach((c) => c._draw && c._draw());
}
['play', 'pause', 'ended'].forEach((e) => player.addEventListener(e, syncPlayButtons));
player.addEventListener('timeupdate', () => $$(`canvas[data-wave="${playing.id}"]`).forEach((c) => c._draw && c._draw()));

async function peaksOf(id) {
  if (!S.peaks[id]) S.peaks[id] = getJSON(`/api/peaks/${id}`).catch(() => []);
  return S.peaks[id];
}
async function wave(canvas, id, { from = null, to = null, duration = 1, seek = false } = {}) {
  const peaks = await peaksOf(id);
  canvas.dataset.wave = id;
  const draw = () => {
    const dpr = devicePixelRatio || 1, w = canvas.clientWidth || 200, h = canvas.clientHeight || 50;
    canvas.width = w * dpr; canvas.height = h * dpr;
    const g = canvas.getContext('2d');
    g.scale(dpr, dpr);
    const n = peaks.length || 1, bw = w / n;
    const hi = css('--audio'), lo = css('--line2'), done = css('--soft');
    const prog = playing.id === id ? player.currentTime / duration : -1;
    peaks.forEach((p, i) => {
      const x = i * bw, t = (i / n) * duration;
      const inside = from != null && t >= from - duration / n && t <= (to ?? from + 30);
      g.fillStyle = inside ? hi : (prog >= 0 && i / n < prog ? done : lo);
      const bh = Math.max(2, p * h * 0.92);
      g.beginPath();
      g.roundRect ? g.roundRect(x + bw * 0.18, (h - bh) / 2, Math.max(1, bw * 0.64), bh, 2) : g.rect(x + bw * 0.18, (h - bh) / 2, Math.max(1, bw * 0.64), bh);
      g.fill();
    });
    if (prog >= 0) { g.fillStyle = css('--text'); g.fillRect(prog * w, 0, 1.5, h); }
  };
  canvas._draw = draw;
  draw();
  if (seek) canvas.onclick = (e) => { const r = canvas.getBoundingClientRect(); playAt(id, ((e.clientX - r.left) / r.width) * duration); };
}
new ResizeObserver(() => $$('canvas[data-wave]').forEach((c) => c._draw && c._draw())).observe(document.body);

/* search bar */
const qbar = $('#qbar'), qin = $('#q');
$$('#filters .pill').forEach((b) => (b.onclick = () => {
  $$('#filters .pill').forEach((x) => x.classList.toggle('on', x === b));
  S.kind = b.dataset.kind;
  if (S.last) run();
}));
$$('.mode button').forEach((b) => (b.onclick = () => setMode(b.dataset.mode)));
function setMode(m) {
  S.mode = m;
  $$('.mode button').forEach((x) => x.classList.toggle('on', x.dataset.mode === m));
  qin.placeholder = m === 'ask' ? 'Ask a question about your files…' : 'Describe what you\'re looking for…';
}
function renderAttach() {
  const a = [];
  if (S.image || S.imageItem) a.push(`<span class="att"><img src="${S.imageUrl}" alt=""><span>${esc(S.image?.name || 'Photo from the library')}</span><button type="button" data-x="image" aria-label="Remove">${ic('x', 's')}</button></span>`);
  if (S.voice) a.push(`<span class="att">${ic('mic', 's')}<span>${esc(S.voiceName)}</span><button type="button" data-x="voice" aria-label="Remove">${ic('x', 's')}</button></span>`);
  $('#attach').innerHTML = a.join('');
  $$('#attach [data-x]').forEach((b) => (b.onclick = () => { if (b.dataset.x === 'image') clearImage(); else S.voice = null; renderAttach(); }));
}
function clearImage() { if (S.image && S.imageUrl) URL.revokeObjectURL(S.imageUrl); S.image = null; S.imageItem = null; S.imageUrl = null; }
function setImage(file) { clearImage(); S.image = file; S.imageUrl = URL.createObjectURL(file); renderAttach(); }
function setVoice(blob, name) { S.voice = blob; S.voiceName = name; renderAttach(); }
$('#img-btn').onclick = () => $('#img-in').click();
$('#img-in').onchange = (e) => { const f = e.target.files[0]; if (f) { setImage(f); run(); } e.target.value = ''; };
$('#voice-in').onchange = (e) => { const f = e.target.files[0]; if (f) { setVoice(f, f.name); run(); } e.target.value = ''; };
qbar.onsubmit = (e) => { e.preventDefault(); run(); };
document.addEventListener('paste', (e) => {
  if ($('#v-search').hidden) return;
  const f = [...(e.clipboardData?.files || [])].find((x) => x.type.startsWith('image/'));
  if (f) { e.preventDefault(); setImage(f); run(); }
});
let dragDepth = 0;
document.addEventListener('dragenter', (e) => { if ($('#v-search').hidden || !e.dataTransfer?.types.includes('Files')) return; dragDepth++; $('#drop-hint').hidden = false; });
document.addEventListener('dragleave', () => { if (--dragDepth <= 0) { dragDepth = 0; $('#drop-hint').hidden = true; } });
document.addEventListener('dragover', (e) => e.preventDefault());
document.addEventListener('drop', (e) => {
  e.preventDefault(); dragDepth = 0; $('#drop-hint').hidden = true;
  if ($('#v-search').hidden) return;
  const f = e.dataTransfer?.files?.[0];
  if (!f) return;
  if (f.type.startsWith('image/')) { setImage(f); run(); } else if (f.type.startsWith('audio/') || f.type.startsWith('video/')) { setVoice(f, f.name); run(); }
});

/* voice */
let rec = null;
$('#mic-btn').onclick = () => (rec ? stopRec() : startRec());
$('#rec-stop').onclick = () => stopRec();
async function startRec() {
  if (!navigator.mediaDevices?.getUserMedia) { $('#voice-in').click(); return; }
  let stream;
  try { stream = await navigator.mediaDevices.getUserMedia({ audio: true }); } catch { toast('The microphone is blocked. You can pick a recording instead.'); $('#voice-in').click(); return; }
  const chunks = [], mr = new MediaRecorder(stream);
  const ac = new AudioContext(), an = ac.createAnalyser();
  ac.createMediaStreamSource(stream).connect(an);
  an.fftSize = 512;
  const buf = new Uint8Array(an.fftSize), cv = $('#rec-wave'), g = cv.getContext('2d'), t0 = performance.now(), hist = [];
  rec = { mr, stream, ac, raf: 0 };
  mr.ondataavailable = (e) => e.data.size && chunks.push(e.data);
  mr.onstop = () => {
    stream.getTracks().forEach((t) => t.stop()); ac.close(); cancelAnimationFrame(rec.raf);
    $('#rec').hidden = true; $('#mic-btn').classList.remove('on');
    const blob = new Blob(chunks, { type: mr.mimeType || 'audio/webm' });
    rec = null;
    if (blob.size > 2000) { setVoice(blob, `Voice question · ${clock((performance.now() - t0) / 1000)}`); run(); }
  };
  mr.start();
  $('#rec').hidden = false; $('#mic-btn').classList.add('on');
  const tick = () => {
    an.getByteTimeDomainData(buf);
    let peak = 0; for (const v of buf) peak = Math.max(peak, Math.abs(v - 128) / 128);
    hist.push(peak); if (hist.length > 80) hist.shift();
    const w = (cv.width = cv.clientWidth * 2), h = (cv.height = 72);
    g.fillStyle = css('--audio');
    hist.forEach((p, i) => { const bh = Math.max(3, p * h * 1.6); g.fillRect(w - (hist.length - i) * (w / 80), (h - bh) / 2, w / 80 - 3, bh); });
    const s = (performance.now() - t0) / 1000;
    $('#rec-time').textContent = clock(s);
    if (s > 20) { stopRec(); return; }
    rec.raf = requestAnimationFrame(tick);
  };
  tick();
}
function stopRec() { if (rec && rec.mr.state !== 'inactive') rec.mr.stop(); }

/* examples */
async function renderExamples() {
  const ex = [
    ['search', 'astronaut working outside the station'],
    ['ask', 'Why is getting to Mars so hard?'],
    ['search', 'a storm with a clear eye, seen from orbit'],
    ['search', 'wheels of a vehicle for the Moon'],
    ['ask', 'What do the Artemis II astronauts say about their training?'],
  ];
  let html = ex.map(([m, q]) => `<button class="ex" data-m="${m}" data-q="${esc(q)}"><i>${ic(m === 'ask' ? 'spark' : 'search', 's')}</i>${esc(q)}</button>`).join('');
  try {
    const items = await getJSON('/api/items?kind=image');
    const pick = items.find((i) => i.status === 'ready' && /IMG_4/.test(i.name)) || items[0];
    if (pick) html += `<button class="ex" data-item="${pick.id}"><img src="/api/thumb/${pick.id}" alt="">Photos like this one</button>`;
  } catch {}
  $('#examples').innerHTML = html;
  $$('#examples .ex').forEach((b) => (b.onclick = () => {
    if (b.dataset.item) { clearImage(); S.imageItem = Number(b.dataset.item); S.imageUrl = `/api/thumb/${b.dataset.item}`; qin.value = ''; renderAttach(); run(); return; }
    setMode(b.dataset.m); qin.value = b.dataset.q; run();
  }));
}

/* run a search (and an answer) */
let runId = 0;
async function run() {
  const text = qin.value.trim();
  if (!text && !S.image && !S.imageItem && !S.voice) { qin.focus(); return; }
  const id = ++runId;
  S.last = true;
  $('#search-top').classList.add('compact');
  $('#go').classList.add('busy');
  const fd = new FormData();
  fd.append('text', text);
  fd.append('kinds', S.kind);
  if (S.image) fd.append('image', S.image, S.image.name || 'photo.jpg');
  if (S.imageItem) fd.append('item', S.imageItem);
  if (S.voice) fd.append('voice', S.voice, S.voice.name || 'voice.webm');
  $('#results').innerHTML = Array.from({ length: 6 }, () => '<div class="res" style="pointer-events:none"><div class="res-media"></div><div class="res-body"><div class="skeleton"></div><div class="skeleton" style="width:70%"></div></div></div>').join('');
  const ans = $('#answer');
  ans.hidden = S.mode !== 'ask';
  if (S.mode === 'ask') ans.innerHTML = `<div class="ans-head">${ic('spark')}Reading your files…</div><div class="skeleton"></div><div class="skeleton" style="width:82%"></div><div class="skeleton" style="width:64%"></div>`;
  try {
    const out = await postForm('/api/search', fd);
    if (id !== runId) return;
    renderUnderstood(out, text);
    renderResults(out.results, S.kind ? [] : out.best_by_kind);
    if (S.mode === 'ask') {
      const question = [text, out.notes?.heard].filter(Boolean).join(' ').trim();
      if (!question) { ans.innerHTML = '<div class="ans-head">Ask needs words: type or say a question.</div>'; }
      else {
        const af = new FormData(); af.append('question', question); af.append('kinds', S.kind);
        postForm('/api/ask', af).then((a) => id === runId && renderAnswer(a)).catch((e) => { if (id === runId) ans.innerHTML = `<div class="ans-head">${ic('spark')}No answer</div><p class="soft">${esc(e.message)}</p>`; });
      }
    }
  } catch (e) {
    $('#results').innerHTML = `<div class="empty">Search failed: ${esc(e.message)}</div>`;
    ans.hidden = true;
  } finally {
    if (id === runId) $('#go').classList.remove('busy');
  }
}

function renderUnderstood(out, text) {
  const bits = [];
  if (out.notes?.heard !== undefined) bits.push(`<span class="how">${ic('mic', 's')}Heard <b>“${esc(out.notes.heard || 'nothing clear')}”</b></span>`);
  if (out.probes.some((p) => p.from === 'image')) bits.push(`<span class="how">${ic('image', 's')}Searching with your photo</span>`);
  if (out.notes?.read) bits.push(`<span class="how">${ic('eye', 's')}Read in it <b>“${esc(out.notes.read.slice(0, 80))}”</b></span>`);
  if (text) bits.push(`<span class="how">${ic('search', 's')}<b>${esc(text)}</b></span>`);
  bits.push(`<span class="muted">${out.results.length} matches · ${out.ms} ms · on this computer</span>`);
  const u = $('#understood');
  u.innerHTML = bits.join('<i class="sep"></i>');
  u.hidden = false;
}

function cardMedia(r, m) {
  const k = r.kind;
  if (k === 'image') {
    return `<div class="res-media"><img loading="lazy" src="/api/thumb/${r.id}" alt=""><span class="badge">${ic('image', 's')}${m?.source === 'ocr' ? 'Text in the photo' : 'Photo'}</span></div>`;
  }
  if (k === 'video') {
    const src = m?.source === 'frame' ? `/api/thumb/p${m.piece}` : `/api/thumb/${r.id}`;
    const label = m?.source === 'frame' ? `Frame at ${clock(m.start)}` : m?.source === 'speech' ? `Said at ${clock(m.start)}` : m?.where || 'Video';
    return `<div class="res-media"><img loading="lazy" src="${src}" alt=""><span class="badge">${ic('video', 's')}${esc(label)}</span><span class="badge r">${clock(r.info.duration)}</span></div>`;
  }
  if (k === 'doc') {
    const page = m?.page || 1;
    return `<div class="res-media page"><img loading="lazy" src="/api/thumb/${r.id}-page${page}" onerror="this.src='/api/thumb/${r.id}'" alt=""><span class="badge">${ic('doc', 's')}Page ${page}${r.info.pages ? ` of ${r.info.pages}` : ''}</span></div>`;
  }
  return '';
}
function whyText(r, m) {
  if (!m) return '';
  if (m.kind === 'image') return r.kind === 'video' ? 'This frame looks like what you described.' : m.source === 'page-image' ? 'The pictures on this page match.' : 'The picture itself matches; it has no words that do.';
  return bold(m.text);
}
function card(r, i, compact = false, order = i) {
  const delay = Math.min(order, 12) * 25;
  const m = r.matches[0];
  const via = [...new Set(r.matches.map((x) => VIA[x.via]).filter(Boolean))];
  const head = `<div class="res-top"><span class="tag k-${r.kind}">${ic(KIND[r.kind].icon, 's')}${KIND[r.kind].label}</span><span class="res-name" title="${esc(r.name)}">${esc(r.name)}</span><span class="res-rank">#${i + 1}</span></div>`;
  const viaHtml = via.length && !compact ? `<div class="res-via">${via.map((v) => `<span class="via">matched ${esc(v)}</span>`).join('')}</div>` : '';
  const cls = compact ? ' compact' : '';
  if (r.kind === 'audio') {
    return `<article class="res audio-card${cls}" data-id="${r.id}" data-start="${m?.start ?? ''}" style="animation-delay:${delay}ms"><div class="res-body">${head}
      <div class="wavebox"><button class="playbtn" data-play="${r.id}" data-at="${m?.start ?? 0}" aria-label="Play from ${clock(m?.start)}">${ic('play')}</button><canvas data-w="${r.id}" data-from="${m?.start ?? ''}" data-to="${m?.end ?? ''}" data-dur="${r.info.duration || 1}"></canvas></div>
      <div><span class="time">${esc(m?.where || '')}</span></div><div class="res-why">${whyText(r, m)}</div>${viaHtml}</div></article>`;
  }
  return `<article class="res${cls}" data-id="${r.id}" data-start="${m?.start ?? ''}" data-page="${m?.page ?? ''}" data-piece="${m?.piece ?? ''}" style="animation-delay:${delay}ms">${cardMedia(r, m)}<div class="res-body">${head}<div class="res-why">${whyText(r, m)}</div>${viaHtml}</div></article>`;
}
function renderResults(results, bestByKind = []) {
  const box = $('#results');
  if (!results.length) { box.innerHTML = '<div class="empty">Nothing matches. Try other words, or another kind of file.</div>'; return; }
  // when the top of the list is all one kind, also show the best file of every other kind
  const top = results.slice(0, 8);
  const missing = bestByKind.filter((b) => !top.some((r) => r.kind === b.kind));
  const across = bestByKind.length > 1 && missing.length
    ? `<section class="across"><div class="across-head"><b>Best match of each kind</b><span class="muted">The same query reaches every kind of file, not only the kind at the top.</span></div>
       <div class="across-row">${bestByKind.map((r, k) => card(r, r.rank - 1, true, k)).join('')}</div></section><div class="all-head"><b>All matches</b></div>`
    : '';
  const shown = new Set(across ? bestByKind.map((r) => r.id) : []);
  box.innerHTML = across + results.map((r, i) => (shown.has(r.id) ? '' : card(r, i))).join('');
  $$('#results canvas[data-w]').forEach((c) => wave(c, Number(c.dataset.w), { from: c.dataset.from === '' ? null : +c.dataset.from, to: c.dataset.to === '' ? null : +c.dataset.to, duration: +c.dataset.dur }));
  $$('#results [data-play]').forEach((b) => (b.onclick = (e) => { e.stopPropagation(); playAt(Number(b.dataset.play), Number(b.dataset.at)); }));
  $$('#results .res').forEach((el) => (el.onclick = () => openItem(Number(el.dataset.id), { start: el.dataset.start === '' ? null : +el.dataset.start, page: +el.dataset.page || null, piece: +el.dataset.piece || null })));
  syncPlayButtons();
}

/* answers */
function renderAnswer(a) {
  const ans = $('#answer');
  ans.hidden = false;
  if (a.error) { ans.innerHTML = `<div class="ans-head">${ic('spark')}No answer</div><p class="soft">${esc(a.error)}</p>`; return; }
  const srcBy = Object.fromEntries(a.sources.map((s) => [s.id, s]));
  const body = esc(a.answer).split(/\n{2,}/).map((p) => `<p>${p.replace(/\n/g, '<br>')}</p>`).join('')
    .replace(/\[(S\d+)\]/g, (_, id) => (srcBy[id] ? `<button class="cite" data-s="${id}" title="${esc(srcBy[id].name)} ${esc(srcBy[id].where)}">${id.slice(1)}</button>` : ''));
  const local = a.mode === 'local';
  const head = local
    ? `${ic('quote')}Quoted from your files <span class="muted">· nothing left this computer · ${a.seconds}s</span>`
    : `${ic('spark')}Answer by ${esc(a.model)} <span class="muted">· ${a.seconds}s · $${a.cost_usd.toFixed(4)}</span>`;
  const sent = !local && a.sent?.length
    ? `<div class="ans-sent">${ic('cloud', 's')}Sent: ${a.sent.reduce((n, s) => n + s.chars, 0).toLocaleString()} characters of your files, ${a.sent.reduce((n, s) => n + s.images, 0)} pictures, in ${a.sent.length} requests${a.sent.some((s) => s.masked) ? `, ${Math.max(...a.sent.map((s) => s.masked))} details masked` : ''}. <a href="#privacy"><u>See the log</u></a></div>`
    : '';
  const trace = !local && a.trace?.length ? `<div class="ans-trace">${a.trace.map((t) => `<span class="step">${t.step === 'search' ? `searched “${esc(t.query)}”` : t.step === 'look' ? `looked at ${esc(t.name || t.source)}` : `read around ${esc(t.source)}`}</span>`).join('')}</div>` : '';
  ans.innerHTML = `<div class="ans-head">${head}</div><div class="ans-body">${body}</div>
    <div class="ans-sources">${a.sources.map((s) => `<button class="src" data-s="${s.id}"><b>${s.id.slice(1)}</b><span class="k-${s.kind}">${ic(KIND[s.kind].icon, 's')}</span><span>${esc(s.name)}${s.where ? ` · ${esc(s.where)}` : ''}</span></button>`).join('')}</div>${trace}${sent}`;
  $$('#answer [data-s]').forEach((b) => (b.onclick = () => {
    const s = srcBy[b.dataset.s];
    if (s.kind === 'audio' && s.start != null) playAt(s.item, s.start);
    openItem(s.item, { start: s.start, page: s.page, piece: s.piece });
  }));
}

/* the details drawer */
function closeDrawer() { $('#drawer').classList.remove('open'); $('#scrim').hidden = true; const v = $('#drawer video'); if (v) v.pause(); }
$('#scrim').onclick = closeDrawer;
document.addEventListener('keydown', (e) => e.key === 'Escape' && closeDrawer());
async function credits() { if (!S.credits) S.credits = getJSON('/api/credits').catch(() => ({})); return S.credits; }

async function openItem(id, at = {}) {
  const d = $('#drawer');
  d.innerHTML = `<div class="dr-head"><h3>Loading…</h3><button class="iconbtn" id="dr-x">${ic('x')}</button></div>`;
  d.classList.add('open'); $('#scrim').hidden = false;
  $('#dr-x').onclick = closeDrawer;
  const [it, cr] = await Promise.all([getJSON(`/api/item/${id}`), credits()]);
  const info = it.info || {};
  const meta = [`<span class="tag k-${it.kind}">${ic(KIND[it.kind].icon, 's')}${KIND[it.kind].label}</span>`];
  if (info.duration) meta.push(`<span class="tag soft">${clock(info.duration)}</span>`);
  if (info.pages) meta.push(`<span class="tag soft">${info.pages} pages</span>`);
  if (info.width) meta.push(`<span class="tag soft">${info.width}×${info.height}</span>`);
  if (info.words) meta.push(`<span class="tag soft">${info.words} words heard</span>`);
  meta.push(`<span class="tag soft">${(it.size / 1048576).toFixed(it.size > 1e6 ? 1 : 2)} MB</span>`);
  let media = '';
  if (it.kind === 'image') media = `<div class="dr-media"><img src="/api/file/${id}" alt=""></div>`;
  if (it.kind === 'video') media = `<div class="dr-media"><video src="/api/file/${id}" controls playsinline preload="metadata"></video></div>`;
  if (it.kind === 'audio') media = `<div class="dr-media audio"><button class="playbtn" data-play="${id}" data-at="${at.start ?? 0}">${ic('play')}</button><canvas id="dr-wave"></canvas></div>`;
  if (it.kind === 'doc') media = `<div class="dr-media" style="background:#fff"><img id="dr-page" src="/api/thumb/${id}-page${at.page || 1}" alt=""></div>`;
  const pcs = it.pieces;
  const speech = pcs.filter((p) => p.source === 'speech');
  const ocr = pcs.filter((p) => p.source === 'ocr');
  const frames = pcs.filter((p) => p.source === 'frame');
  const pages = pcs.filter((p) => p.source === 'page' || (it.kind === 'doc' && p.kind === 'text'));
  const hit = (p) => (at.piece && p.id === at.piece) || (at.start != null && p.start != null && Math.abs(p.start - at.start) < 0.01);
  const sec = [];
  if (frames.length) sec.push(`<div class="sees"><h4>${ic('video', 's')}Key frames Facet looked at</h4><div class="frames">${frames.map((p) => `<button class="${hit(p) ? 'hit' : ''}" data-seek="${p.start}"><img loading="lazy" src="/api/thumb/p${p.id}" alt=""><span>${clock(p.start)}</span></button>`).join('')}</div></div>`);
  if (speech.length) sec.push(`<div class="sees"><h4>${ic('mic', 's')}What was said <span class="muted small">(Whisper transcript, may mishear names)</span></h4><div class="pieces">${speech.map((p) => `<div class="piece ${hit(p) ? 'hit' : ''}"><div class="piece-where"><button data-seek="${p.start}">${clock(p.start)}</button></div><div class="piece-text">${esc(p.text)}</div></div>`).join('')}</div></div>`);
  if (ocr.length) sec.push(`<div class="sees"><h4>${ic('eye', 's')}Text read off the picture</h4><div class="pieces">${ocr.map((p) => `<div class="piece ${hit(p) ? 'hit' : ''}"><div class="piece-where">${p.start != null ? clock(p.start) : 'OCR'}</div><div class="piece-text">${esc(p.text)}</div></div>`).join('')}</div></div>`);
  if (it.kind === 'doc') {
    const n = info.pages || 1;
    sec.push(`<div class="sees"><h4>${ic('doc', 's')}Pages</h4><div class="pages">${Array.from({ length: n }, (_, i) => `<button class="${(at.page || 1) === i + 1 ? 'hit' : ''}" data-page="${i + 1}"><img loading="lazy" src="/api/thumb/${id}-page${i + 1}" alt=""><span>${i + 1}</span></button>`).join('')}</div></div>`);
    sec.push(`<div class="sees"><h4>${ic('quote', 's')}Passages</h4><div class="pieces">${pages.map((p) => `<div class="piece ${hit(p) ? 'hit' : ''}" data-pp="${p.page}"><div class="piece-where">page ${p.page}</div><div class="piece-text">${esc(p.text)}</div></div>`).join('')}</div></div>`);
  }
  if (it.kind === 'image' && !ocr.length) sec.push(`<div class="sees"><h4>${ic('eye', 's')}What Facet sees</h4><p class="soft small">No words in this photo. It is found by what it shows: the picture itself is a point in the shared space, next to sentences that describe it.</p></div>`);
  if (it.kind === 'audio' && !speech.length) sec.push('<p class="soft small">No speech was found in this recording.</p>');
  const c = cr[it.name];
  const credit = c ? `<p class="credit">Sample file: “${esc(c.title)}”, ${esc(c.credit)}${c.date ? `, ${esc(c.date)}` : ''}. Public domain, from <a href="${esc(c.source.startsWith('http') ? c.source : '#')}" target="_blank" rel="noopener">NASA</a>. Facet did not read this title.</p>` : '';
  const actions = [`<a class="btn ghost s" href="/api/file/${id}" target="_blank" rel="noopener">${ic('eye', 's')}Open the file</a>`];
  if (it.kind === 'image' || it.kind === 'video') actions.unshift(`<button class="btn ink s" id="like">${ic('layers', 's')}More like this</button>`);
  d.innerHTML = `<div class="dr-head"><h3 title="${esc(it.name)}">${esc(it.name)}</h3><button class="iconbtn" id="dr-x" aria-label="Close">${ic('x')}</button></div>
    <div class="dr-body">${media}<div class="dr-meta">${meta.join('')}</div><div class="dr-actions">${actions.join('')}</div>${sec.join('')}${credit}</div>`;
  $('#dr-x').onclick = closeDrawer;
  const v = $('video', d);
  if (v && at.start != null) v.addEventListener('loadedmetadata', () => { v.currentTime = at.start; }, { once: true });
  if (it.kind === 'audio') wave($('#dr-wave'), id, { from: at.start, to: speech.find((p) => p.start === at.start)?.end, duration: info.duration || 1, seek: true });
  $$('[data-play]', d).forEach((b) => (b.onclick = () => playAt(id, Number(b.dataset.at))));
  $$('[data-seek]', d).forEach((b) => (b.onclick = () => { const t = Number(b.dataset.seek); if (v) { v.currentTime = t; v.play(); } else playAt(id, t); }));
  $$('[data-page]', d).forEach((b) => (b.onclick = () => { $('#dr-page').src = `/api/thumb/${id}-page${b.dataset.page}`; $$('.pages button', d).forEach((x) => x.classList.toggle('hit', x === b)); $('.dr-body', d).scrollTo({ top: 0, behavior: 'smooth' }); }));
  const like = $('#like');
  if (like) like.onclick = () => { clearImage(); S.imageItem = id; S.imageUrl = `/api/thumb/${id}`; qin.value = ''; setMode('search'); renderAttach(); closeDrawer(); location.hash = '#search'; run(); };
  const h = $('.piece.hit', d) || $('.frames .hit', d);
  if (h) setTimeout(() => h.scrollIntoView({ block: 'center', behavior: 'smooth' }), 250);
  syncPlayButtons();
}

/* library */
let libKind = '';
$$('#lib-filters .pill').forEach((b) => (b.onclick = () => { libKind = b.dataset.kind; $$('#lib-filters .pill').forEach((x) => x.classList.toggle('on', x === b)); loadLibrary(); }));
async function loadLibrary() {
  const items = await getJSON('/api/items');
  const shown = items.filter((i) => !libKind || i.kind === libKind);
  const ready = items.filter((i) => i.status === 'ready').length;
  $('#lib-sub').textContent = `${ready} files read, ${S.status?.counts?.pieces ?? '…'} searchable pieces. Click one to see what Facet found in it.`;
  $('#lib-grid').innerHTML = shown.map((i) => {
    let m = `<span class="k-${i.kind}">${ic(KIND[i.kind].icon, 'l')}</span>`;
    if (i.status === 'ready' && i.kind !== 'audio') m = `<img loading="lazy" src="/api/thumb/${i.id}" alt="" onerror="this.remove()">`;
    if (i.status === 'ready' && i.kind === 'audio') m = `<canvas data-lw="${i.id}" data-dur="${i.info.duration || 1}"></canvas>`;
    const sub = i.status === 'failed' ? 'Could not read' : i.status !== 'ready' ? 'Reading…'
      : i.kind === 'audio' ? `${clock(i.info.duration)} · ${i.info.words || 0} words` : i.kind === 'video' ? `${clock(i.info.duration)} · ${i.info.frames} frames`
      : i.kind === 'doc' ? `${i.info.pages} pages` : i.info.ocr_words ? `${i.info.ocr_words} words read` : `${i.info.width}×${i.info.height}`;
    return `<div class="lib ${i.status}" data-id="${i.id}" title="${esc(i.error || i.name)}"><div class="lib-media ${i.kind}">${m}</div><div class="lib-body"><div class="lib-name">${esc(i.name)}</div><div class="lib-meta"><i class="dot k-${i.kind}"></i>${esc(sub)}</div></div></div>`;
  }).join('') || '<div class="empty">Nothing here yet. Add some files.</div>';
  $$('#lib-grid canvas[data-lw]').forEach((c) => wave(c, Number(c.dataset.lw), { duration: +c.dataset.dur }));
  $$('#lib-grid .lib.ready').forEach((el) => (el.onclick = () => openItem(Number(el.dataset.id))));
}
async function upload(files) {
  if (!files.length) return;
  const fd = new FormData();
  [...files].forEach((f) => fd.append('files', f, f.name));
  toast(`Adding ${files.length} file${files.length > 1 ? 's' : ''}…`);
  try {
    const r = await postForm('/api/upload', fd);
    toast(`${r.saved.length} added and being read${r.skipped.length ? `; skipped ${r.skipped.join(', ')}` : ''}.`, 4000);
    setTimeout(pollStatus, 300); setTimeout(loadLibrary, 600);
  } catch (e) { toast(`Upload failed: ${e.message}`); }
}
$('#up-in').onchange = (e) => { upload(e.target.files); e.target.value = ''; };
const dz = $('#dropzone');
['dragenter', 'dragover'].forEach((ev) => dz.addEventListener(ev, (e) => { e.preventDefault(); e.stopPropagation(); dz.classList.add('drag'); }));
['dragleave', 'drop'].forEach((ev) => dz.addEventListener(ev, (e) => { e.preventDefault(); e.stopPropagation(); dz.classList.remove('drag'); }));
dz.addEventListener('drop', (e) => upload(e.dataTransfer.files));
$('#reindex').onclick = async () => { const r = await fetch('/api/reindex', { method: 'POST' }).then((x) => x.json()); toast(r.started ? 'Looking for new or changed files…' : 'Already reading files.'); setTimeout(pollStatus, 300); };

/* map */
async function initMap() {
  const m = await import('/static/map.js');
  m.start($('#map-canvas'), { openItem, getJSON, postForm, KIND });
}

/* evaluation */
const METHOD_NOTE = {
  filename: 'File names only, like a file search', 'text-only': 'Passages only: PDF text, transcripts, OCR (text RAG)',
  'clip raw': 'CLIP space, plain similarity', 'clip calibrated': 'CLIP space, scores standardised', 'nomic raw': 'Nomic space, plain similarity',
  'nomic rrf': 'Nomic space, rank fusion', calibrated: 'Nomic space, scores standardised', facet: 'Standardised + exact words (default)',
};
let evalMetric = 'mrr';
// plain statements read off the table, so they stay true when the numbers change
function findings(T) {
  const v = (m, g, k) => T[m]?.[g]?.[k];
  const f2 = (x) => (x == null ? '–' : x.toFixed(2));
  const pc = (x) => (x == null ? '–' : `${Math.round(x * 100)}%`);
  const out = [];
  const g = 'text → any';
  if (T['nomic raw'] && T.calibrated) out.push(`<b>Comparing within each kind of piece is the biggest single gain.</b> For typed queries, the share of right files in the first five goes from ${f2(v('nomic raw', g, 'p5'))} with plain similarity to ${f2(v('calibrated', g, 'p5'))} once picture scores and passage scores are standardised separately${T['clip raw'] ? ` (CLIP: ${f2(v('clip raw', g, 'p5'))} to ${f2(v('clip calibrated', g, 'p5'))})` : ''}.`);
  if (T['text-only']) out.push(`<b>Text-only search misses what has no words.</b> It does well on typed questions (${pc(v('text-only', g, 'hit1'))} right first) because transcripts and PDFs carry most answers, but a photo query reaches the right file first only ${pc(v('text-only', 'photo → any', 'hit1'))} of the time, through the few photos with text in them.`);
  if (T['clip calibrated']) {
    const clipBetter = (v('clip calibrated', 'photo → any', 'p5') ?? 0) > (v('facet', 'photo → any', 'p5') ?? 0);
    out.push(`<b>No model wins everywhere.</b> CLIP ${clipBetter ? 'is better at photo-to-photo search' : 'is close on photo-to-photo search'} (P@5 ${f2(v('clip calibrated', 'photo → any', 'p5'))} against ${f2(v('facet', 'photo → any', 'p5'))}); Nomic is better when a question must cross into recordings and documents (MRR ${f2(v('facet', 'text → one kind', 'mrr'))} against ${f2(v('clip calibrated', 'text → one kind', 'mrr'))}), because its text model reads whole passages where CLIP reads 77 tokens.`);
  }
  if (T.calibrated && T.facet) out.push(`<b>Exact-word matching is a mixed result here.</b> It lifts spoken questions (MRR ${f2(v('calibrated', 'voice → any', 'mrr'))} to ${f2(v('facet', 'voice → any', 'mrr'))}) but lowers right-first for typed ones (${pc(v('calibrated', g, 'hit1'))} to ${pc(v('facet', g, 'hit1'))}). It stays on because it is what finds exact names, codes and numbers, which these queries hardly test. The weight was not tuned on these queries.`);
  out.push(`<b>The hardest direction is a photo looking for words</b>: right first ${pc(v('facet', 'photo → words', 'hit1'))} of the time. A photo of a person in a spacesuit can match a habitat log as easily as the spacesuit interview.`);
  return out;
}
async function loadEval() {
  let res;
  try { res = await getJSON('/api/eval'); } catch (e) { $('#eval-body').innerHTML = `<div class="card eval-card"><p>${esc(e.message)}</p></div>`; return; }
  const T = res.table, G = res.groups;
  const val = (m, g, k = evalMetric) => T[m]?.[g]?.[k];
  const avgOver = (m, k) => { const xs = G.map((g) => val(m, g, k)).filter((x) => x != null); return xs.reduce((a, b) => a + b, 0) / xs.length; };
  const best = 'facet';
  const kpi = (title, big, sub, feature = false) => `<div class="card kpi ${feature ? 'feature' : ''}"><div class="eyebrow" style="${feature ? 'color:#fff' : ''}">${title}</div><div class="big">${big}</div><p>${sub}</p></div>`;
  const pct = (x) => `${Math.round(x * 100)}<small>%</small>`;
  const hit1 = avgOver(best, 'hit1'), hitText = avgOver('text-only', 'hit1'), hitName = avgOver('filename', 'hit1');
  const photoWords = val(best, 'photo → words', 'hit1');
  $('#eval-sub').textContent = `${Object.values(res.n_queries).reduce((a, b) => a + b, 0)} queries over ${Object.entries(res.library).filter(([, n]) => n).map(([k, n]) => `${n} ${KIND[k].plural.toLowerCase()}`).join(', ')}. Queries were written before any search was run. Measured ${res.when}.`;
  const rows = res.methods.map((m) => `<tr class="${m === best ? 'us' : ''}"><td>${esc(m === best ? 'Facet' : m)}<span class="method-note">${esc(METHOD_NOTE[m] || '')}</span></td>${G.map((g) => {
    const x = val(m, g);
    return `<td>${x == null ? '<span class="muted">–</span>' : `<div class="cell"><div class="bar"><i style="width:${x * 100}%"></i></div><b>${x.toFixed(2)}</b></div>`}</td>`;
  }).join('')}</tr>`).join('');
  const q = res.queries.filter((r) => r.method === best);
  const qText = res.query_text || {};
  const qrow = (r) => {
    const rank = r.mrr ? Math.round(1 / r.mrr) : 0;
    const label = qText[r.query] || r.query;
    const img = label.startsWith('img:') ? `<img src="/api/eval-image/${encodeURIComponent(label.slice(4))}" alt="">` : '';
    return `<div class="qrow">${img}<span class="q" title="${esc(label)}">${esc(img ? 'Photo query' : label)}</span><span class="rank ${rank === 1 ? 'r1' : rank ? 'r2' : 'r0'}">${rank ? `first right at #${rank}` : 'missed'}</span></div>`;
  };
  $('#eval-body').innerHTML = `
    <div class="eval-hero">
      ${kpi('Right file first', pct(hit1), `Facet, averaged over the five kinds of query. File names alone: ${Math.round(hitName * 100)}%. Text-only search: ${Math.round(hitText * 100)}%.`, true)}
      ${kpi('Photo → words', pct(photoWords ?? 0), `A photo finds a recording or report on the same subject first. Text-only search: ${Math.round((val('text-only', 'photo → words', 'hit1') ?? 0) * 100)}%, from the few photos with words in them.`)}
      ${kpi('Voice questions', pct(res.voice_word_accuracy ?? 0), 'Content words Whisper heard correctly in the spoken queries, read by a speech synthesiser.')}
    </div>
    <div class="card eval-card"><h3>Every method on every kind of query</h3>
      <p>MRR is 1 divided by the rank of the first right file (1.00 means always first). P@5 is the share of right files in the first five. nDCG@10 rewards putting right files high. A file is right when it is about the query's subject.</p>
      <div class="metric-switch">${['mrr', 'p5', 'ndcg', 'hit1'].map((k) => `<button class="pill ${k === evalMetric ? 'on' : ''}" data-metric="${k}">${{ mrr: 'MRR', p5: 'P@5', ndcg: 'nDCG@10', hit1: 'Right first' }[k]}</button>`).join('')}</div>
      <table class="ev"><thead><tr><th>Method</th>${G.map((g) => `<th>${esc(g)} <span class="muted">(${T[best]?.[g]?.n ?? 0})</span></th>`).join('')}</tr></thead><tbody>${rows}</tbody></table></div>
    <div class="card eval-card"><h3>Where the first right file landed, per query</h3><p>Facet's default settings. Misses are kept in: they show where it is weak.</p>
      ${G.map((g) => `<h4 style="margin:14px 0 8px;font-size:13px">${esc(g)}</h4><div class="qlist">${q.filter((r) => r.group === g).map(qrow).join('')}</div>`).join('')}</div>
    <div class="card eval-card"><h3>What the numbers say</h3><ul class="findings">${findings(T).map((f) => `<li>${f}</li>`).join('')}</ul></div>
    <div class="card eval-card"><h3>Read this before quoting the numbers</h3><p>${esc(res.caveat || '')}</p></div>`;
  $$('[data-metric]').forEach((b) => (b.onclick = () => { evalMetric = b.dataset.metric; loadEval(); }));
}

/* privacy */
async function loadPrivacy() {
  const [st, log] = await Promise.all([getJSON('/api/status'), getJSON('/api/sent')]);
  const yn = (x, a = 'On', b = 'Off') => `<span class="on-off ${x ? 'yes' : 'no'}">${x ? a : b}</span>`;
  $('#priv-grid').innerHTML = `
    <div class="card pcard"><h3>${ic('lock')}Always on this computer</h3><ul>
      <li>Your files, and the copies of files you add</li><li>Reading them: speech (Whisper), text in pictures (RapidOCR), pages, video frames</li>
      <li>The index and every vector (${esc(st.space)})</li><li>Every search, including photo and voice searches</li><li>Quoted answers</li></ul>
      <p class="muted small">Models are downloaded once from Hugging Face, then run offline.</p></div>
    <div class="card pcard"><h3>${ic('cloud')}Only if you switch it on</h3>
      <div class="kv"><span>Written answers by Claude</span><b>${yn(st.answers === 'claude', 'On', 'Off')}</b></div>
      <div class="kv"><span>Key in .env</span><b>${yn(st.claude_ready, 'Present', 'None')}</b></div>
      <div class="kv"><span>Model</span><b>${esc(st.claude_model)}</b></div>
      <div class="kv"><span>May show Claude matching pictures</span><b>${yn(st.send_images, 'Yes', 'No')}</b></div>
      <div class="kv"><span>Mask emails, phone and card numbers</span><b>${yn(st.redact)}</b></div>
      <div class="kv"><span>Most one answer may cost</span><b>$${st.max_usd.toFixed(2)}</b></div>
      <p class="muted small">Claude sees only the passages its own searches return, never whole files or the index. Set these in .env.</p></div>
    <div class="card pcard"><h3>${ic('layers')}Where things are</h3>${st.library.map((p) => `<div class="kv"><span>Library</span><b class="mono small">${esc(p)}</b></div>`).join('')}
      <p class="muted small">No sign-in: the app listens on this computer only. The Docker setup publishes the port to 127.0.0.1.</p></div>`;
  $('#sent-log').innerHTML = log.length
    ? `<div class="card">${log.map((e) => `<div class="sent-row"><span class="muted">${new Date(e.at * 1000).toLocaleString()}</span><span><b>${esc(e.detail.question)}</b><br><span class="soft small">${e.detail.requests.length} requests · ${e.detail.requests.reduce((n, r) => n + r.chars, 0).toLocaleString()} characters · ${e.detail.requests.reduce((n, r) => n + r.images, 0)} pictures${e.detail.requests.flatMap((r) => r.image_names).length ? ` (${esc(e.detail.requests.flatMap((r) => r.image_names).join(', '))})` : ''}</span></span><span>${esc(e.detail.model)} · $${(e.detail.cost_usd ?? 0).toFixed(4)}</span></div>`).join('')}</div>`
    : `<div class="card pcard"><p>Nothing has been sent. Every search and answer so far ran on this computer.</p></div>`;
}

/* setup */
function copyable(cmd) { return `<div class="code"><code>${esc(cmd)}</code><button class="iconbtn" data-copy="${esc(cmd)}" aria-label="Copy">${ic('copy', 's')}</button></div>`; }
function loadSetup() {
  const step = (n, h, cmds, p = '') => `<div class="stp"><b>${n}</b><div><h4>${h}</h4>${cmds.map(copyable).join('')}${p ? `<p class="muted small">${p}</p>` : ''}</div></div>`;
  $('#setup-grid').innerHTML = `
    <div class="card pcard"><h3>${ic('terminal')}Run it with Docker</h3><div class="steps">
      ${step(1, 'Get the code', ['git clone https://github.com/Muhammad-AbdullahGhani/facet.git', 'cd facet'])}
      ${step(2, 'Start', ['docker compose up --build'], 'The first start downloads the models (about 370 MB) into a volume and reads the sample library.')}
      ${step(3, 'Open', ['http://127.0.0.1:8097/app'])}</div></div>
    <div class="card pcard"><h3>${ic('layers')}Search your own folders</h3><div class="steps">
      ${step(1, 'Point Facet at them', ['FACET_LIBRARY=D:\\Photos;D:\\Recordings'], 'Put the line in .env. Several folders are separated by ;')}
      ${step(2, 'Read them', ['python -m facet index'], 'New and changed files only; run it again any time. Or drop files on the Library page.')}
      ${step(3, 'Search from the terminal too', ['python -m facet search "whiteboard with the launch plan"', 'python -m facet search --image photo.jpg --kind doc'])}</div></div>
    <div class="card pcard"><h3>${ic('spark')}Written answers (optional)</h3><div class="steps">
      ${step(1, 'Add a key to .env', ['ANTHROPIC_API_KEY=…', 'FACET_ANSWER=claude'])}
      ${step(2, 'Check it with one tiny call', ['python -m facet check'])}
      ${step(3, 'Ask', ['python -m facet ask "What did the crew say about the heat shield?" --claude'], 'Each answer stops at FACET_MAX_USD (0.20 by default).')}</div></div>
    <div class="card pcard"><h3>${ic('chart')}Measure it</h3><div class="steps">
      ${step(1, 'Add a second embedding space', ['python -m facet index --space clip'])}
      ${step(2, 'Run the evaluation', ['python -m facet eval --write'], 'Writes eval/results.json, which the Evaluation page shows.')}</div></div>`;
  $$('[data-copy]').forEach((b) => (b.onclick = () => { navigator.clipboard?.writeText(b.dataset.copy); b.innerHTML = ic('check', 's'); setTimeout(() => (b.innerHTML = ic('copy', 's')), 1200); }));
}

/* start */
renderExamples();
pollStatus();
route();
const urlQ = new URLSearchParams(location.search).get('q');
if (urlQ) { qin.value = urlQ; run(); }
