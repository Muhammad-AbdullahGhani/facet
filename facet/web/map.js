// The shared space in 3D: every piece of every file is a point (PCA of its vector), coloured by the kind of file.
import * as THREE from '/static/vendor/three.module.js';

const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
const clock = (t) => (t == null ? '' : `${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, '0')}`);

function dotTexture() {
  const c = document.createElement('canvas');
  c.width = c.height = 64;
  const g = c.getContext('2d'), grd = g.createRadialGradient(32, 32, 0, 32, 32, 32);
  grd.addColorStop(0, 'rgba(255,255,255,1)'); grd.addColorStop(0.35, 'rgba(255,255,255,.85)'); grd.addColorStop(1, 'rgba(255,255,255,0)');
  g.fillStyle = grd; g.fillRect(0, 0, 64, 64);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}

export async function start(host, { openItem, getJSON, postForm, KIND }) {
  const data = await getJSON('/api/map');
  const pts = data.points;
  const legend = document.getElementById('map-legend');
  const kinds = ['image', 'audio', 'video', 'doc', 'note'].filter((k) => pts.some((p) => p.kind === k));
  legend.innerHTML = kinds.map((k) => `<span><i class="dot k-${k}"></i>${KIND[k].plural}</span>`).join('') +
    '<span><i class="dot" style="background:transparent;border:1.5px solid currentColor"></i>Pictures</span><span><i class="dot"></i>Words</span>';

  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  host.appendChild(renderer.domElement);
  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(50, 1, 0.01, 100);
  const world = new THREE.Group();
  scene.add(world);

  const n = pts.length, SCALE = 2.2;
  const pos = new Float32Array(n * 3), from = new Float32Array(n * 3), to = new Float32Array(n * 3);
  const col = new Float32Array(n * 3), size = new Float32Array(n);
  const colorOf = (k) => new THREE.Color(css(`--${k}`) || '#ffffff');
  const paint = () => pts.forEach((p, i) => { const c = colorOf(p.kind); col.set([c.r, c.g, c.b], i * 3); });
  let mode = 'raw';
  pts.forEach((p, i) => {
    const v = p.raw.map((x) => x * SCALE);
    pos.set(v, i * 3); from.set(v, i * 3); to.set(v, i * 3);
    size[i] = p.piece_kind === 'image' ? 0.17 : 0.11;
  });
  paint();
  const geo = new THREE.BufferGeometry();
  geo.setAttribute('position', new THREE.BufferAttribute(pos, 3));
  geo.setAttribute('color', new THREE.BufferAttribute(col, 3));
  geo.setAttribute('size', new THREE.BufferAttribute(size, 1));
  const mat = new THREE.ShaderMaterial({
    uniforms: { map: { value: dotTexture() }, scale: { value: 300 }, dim: { value: 0 }, light: { value: 0 } },
    vertexShader: `attribute float size; varying vec3 vColor; uniform float scale;
      void main() { vColor = color; vec4 mv = modelViewMatrix * vec4(position, 1.0); gl_PointSize = size * scale / -mv.z; gl_Position = projectionMatrix * mv; }`,
    fragmentShader: `uniform sampler2D map; uniform float dim; uniform float light; varying vec3 vColor;
      void main() { vec4 t = texture2D(map, gl_PointCoord); if (t.a < 0.02) discard; gl_FragColor = vec4(vColor, t.a * (1.0 - dim * 0.75) * (light > 0.5 ? 1.0 : 0.95)); }`,
    vertexColors: true, transparent: true, depthWrite: false,
  });
  const cloud = new THREE.Points(geo, mat);
  world.add(cloud);
  const applyBlend = () => {
    const light = document.documentElement.dataset.theme === 'light';
    mat.blending = light ? THREE.NormalBlending : THREE.AdditiveBlending;
    mat.uniforms.light.value = light ? 1 : 0;
    mat.needsUpdate = true;
  };
  applyBlend();

  // query star and links
  const star = new THREE.Mesh(new THREE.SphereGeometry(0.07, 24, 24), new THREE.MeshBasicMaterial({ color: '#ffffff' }));
  const halo = new THREE.Sprite(new THREE.SpriteMaterial({ map: dotTexture(), color: css('--accent2'), transparent: true, depthWrite: false, blending: THREE.AdditiveBlending }));
  halo.scale.set(0.9, 0.9, 1);
  star.add(halo);
  star.visible = false;
  world.add(star);
  let links = null, query = null;

  // camera control: drag to turn, wheel or pinch to zoom, slow turn when idle
  let yaw = 0.6, pitch = 0.32, dist = 7.2, auto = true, dragging = false, lx = 0, ly = 0, idleAt = 0;
  const el = renderer.domElement;
  el.style.touchAction = 'none';
  el.addEventListener('pointerdown', (e) => { dragging = true; auto = false; lx = e.clientX; ly = e.clientY; el.setPointerCapture(e.pointerId); });
  el.addEventListener('pointerup', () => { dragging = false; idleAt = performance.now(); });
  el.addEventListener('pointermove', (e) => {
    if (dragging) { yaw -= (e.clientX - lx) * 0.006; pitch = Math.max(-1.3, Math.min(1.3, pitch + (e.clientY - ly) * 0.005)); lx = e.clientX; ly = e.clientY; }
    hover(e);
  });
  el.addEventListener('wheel', (e) => { e.preventDefault(); dist = Math.max(2.5, Math.min(14, dist * (1 + e.deltaY * 0.001))); }, { passive: false });

  // hover and click
  const ray = new THREE.Raycaster();
  ray.params.Points.threshold = 0.07;
  const mouse = new THREE.Vector2();
  const box = document.getElementById('map-hover');
  let hot = -1;
  function hover(e) {
    const r = el.getBoundingClientRect();
    mouse.set(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1);
    ray.setFromCamera(mouse, camera);
    const hit = ray.intersectObject(cloud)[0];
    const i = hit ? hit.index : -1;
    if (i === hot) return;
    hot = i;
    el.style.cursor = i >= 0 ? 'pointer' : 'grab';
    if (i < 0) { box.innerHTML = ''; return; }
    const p = pts[i];
    let img = '';
    if (p.source === 'photo') img = `/api/thumb/${p.item}`;
    if (p.source === 'frame') img = `/api/thumb/p${p.piece}`;
    if (p.source === 'page-image') img = `/api/thumb/${p.item}-page${p.page}`;
    const where = p.start != null ? clock(p.start) : p.page ? `page ${p.page}` : '';
    box.innerHTML = `${img ? `<img src="${img}" alt="">` : ''}<b>${esc(p.name)}</b> <span class="muted">${esc(where)}</span>${p.text ? `<div class="soft">${esc(p.text)}…</div>` : ''}`;
  }
  el.addEventListener('click', () => { if (hot >= 0) openItem(pts[hot].item, { start: pts[hot].start, page: pts[hot].page, piece: pts[hot].piece }); });

  // switching between the raw space and the space with the gap removed
  let t0 = 0, morphing = false;
  document.querySelectorAll('[data-gap]').forEach((b) => (b.onclick = () => {
    mode = b.dataset.gap;
    document.querySelectorAll('[data-gap]').forEach((x) => x.classList.toggle('on', x === b));
    document.getElementById('gap-note').textContent = mode === 'raw'
      ? 'Words and pictures sit in two separate clouds: the modality gap. Facet compares scores within each cloud before mixing them.'
      : 'Each cloud centred on its own middle: now a photo of a spacesuit sits near passages about spacesuits. This is roughly what standardising the scores does.';
    from.set(pos);
    pts.forEach((p, i) => to.set(p[mode].map((x) => x * SCALE), i * 3));
    t0 = performance.now(); morphing = true;
    if (query) placeQuery(query);
  }));

  function placeQuery(q) {
    query = q;
    const at = q.place?.[0]?.[mode];
    if (!at) return;
    star.position.set(...at.map((x) => x * SCALE));
    star.visible = true;
    if (links) { world.remove(links); links.geometry.dispose(); }
    const targets = [];
    q.results.slice(0, 8).forEach((r) => r.matches.slice(0, 1).forEach((m) => {
      const i = pts.findIndex((p) => p.piece === m.piece);
      if (i >= 0) targets.push(i);
    }));
    const lp = [];
    const target = (i) => (mode === 'raw' ? pts[i].raw : pts[i].joined).map((x) => x * SCALE);
    targets.forEach((i) => { lp.push(star.position.clone(), new THREE.Vector3(...target(i))); });
    links = new THREE.LineSegments(new THREE.BufferGeometry().setFromPoints(lp), new THREE.LineBasicMaterial({ color: css('--accent2'), transparent: true, opacity: 0.7 }));
    world.add(links);
    const s = geo.attributes.size;
    pts.forEach((p, i) => { s.array[i] = (p.piece_kind === 'image' ? 0.17 : 0.11) * (targets.includes(i) ? 2.4 : 1); });
    s.needsUpdate = true;
    mat.uniforms.dim.value = 0.6;
  }
  document.getElementById('map-q').onsubmit = async (e) => {
    e.preventDefault();
    const text = document.getElementById('map-input').value.trim();
    if (!text) return;
    const fd = new FormData();
    fd.append('text', text);
    const out = await postForm('/api/search', fd);
    placeQuery(out);
    box.innerHTML = `<b>Nearest to “${esc(text)}”</b>${out.results.slice(0, 4).map((r) => `<div class="soft">${esc(r.name)}</div>`).join('')}`;
  };

  // render loop, paused while the map is hidden
  let visible = true;
  window.addEventListener('facet-view', (e) => { visible = e.detail === 'map'; if (visible) loop(); });
  window.addEventListener('facet-theme', () => { paint(); geo.attributes.color.needsUpdate = true; applyBlend(); halo.material.color.set(css('--accent2')); });
  const resize = () => {
    const w = host.clientWidth, h = host.clientHeight;
    renderer.setSize(w, h, false);
    renderer.domElement.style.width = '100%'; renderer.domElement.style.height = '100%';
    camera.aspect = w / Math.max(h, 1); camera.updateProjectionMatrix();
    mat.uniforms.scale.value = h * 0.9;
  };
  new ResizeObserver(resize).observe(host);
  resize();
  function loop() {
    if (!visible) return;
    const now = performance.now();
    if (!auto && !dragging && now - idleAt > 4000) auto = true;
    if (auto) yaw += 0.0016;
    if (morphing) {
      const k = Math.min(1, (now - t0) / 1100), e = k < 0.5 ? 4 * k * k * k : 1 - Math.pow(-2 * k + 2, 3) / 2;
      for (let i = 0; i < pos.length; i++) pos[i] = from[i] + (to[i] - from[i]) * e;
      geo.attributes.position.needsUpdate = true;
      if (k >= 1) morphing = false;
    }
    if (star.visible) halo.material.opacity = 0.55 + 0.35 * Math.sin(now / 300);
    camera.position.set(Math.sin(yaw) * Math.cos(pitch) * dist, Math.sin(pitch) * dist, Math.cos(yaw) * Math.cos(pitch) * dist);
    camera.lookAt(0, 0, 0);
    renderer.render(scene, camera);
    requestAnimationFrame(loop);
  }
  loop();
  window.__map = { pts, placeQuery };
}
