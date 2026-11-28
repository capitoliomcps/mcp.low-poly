import { Box3, OrthographicCamera, Vector3 } from 'three';

const MAX_POINTS = 96;
const copper = '#ffb17a';

function squaredDistance(a, b) {
  return (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2;
}

// Keep corners in the stroke and limit the number of keys sent across MCP.
function simplify(points, tolerance) {
  if (points.length <= 2) return points.slice();
  const keep = new Set([0, points.length - 1]);
  const stack = [[0, points.length - 1]];
  while (stack.length) {
    const [first, last] = stack.pop();
    const a = points[first], b = points[last];
    const lengthSquared = squaredDistance(a, b);
    let split = -1, threshold = tolerance ** 2;
    for (let i = first + 1; i < last; i++) {
      const p = points[i];
      const t = lengthSquared ? Math.min(1, Math.max(0,
        ((p[0] - a[0]) * (b[0] - a[0]) + (p[1] - a[1]) * (b[1] - a[1])) / lengthSquared)) : 0;
      const distance = squaredDistance(p, [a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])]);
      if (distance > threshold) { split = i; threshold = distance; }
    }
    if (split >= 0) {
      keep.add(split);
      stack.push([first, split], [split, last]);
    }
  }
  return [...keep].sort((a, b) => a - b).map(i => points[i]);
}

function strokeKeys(points, metersPerPixel) {
  let tolerance = Math.max(.0001, metersPerPixel * 1.25);
  let keys = simplify(points, tolerance);
  while (keys.length > MAX_POINTS) {
    tolerance *= 1.6;
    keys = simplify(points, tolerance);
  }
  return keys.filter((p, i) => !i || squaredDistance(p, keys[i - 1]) > 1e-12);
}

const xy = position => position && [position[0], position[1]];
const fromThree = position => [position.x, -position.z];
const cameraKey = id => id ? 'camera:' + id : 'camera';
const objectKey = id => 'object:' + id;

function cameraList(scene) {
  return [{ ...scene.camera, id: '', name: 'Câmera principal' }, ...(scene.cameras ?? [])];
}

function savedStroke(scene, key) {
  const isObject = key.startsWith('object:');
  const id = isObject ? key.slice(7) : undefined;
  const path = scene.ground_paths?.[key] ?? (isObject && id !== 'camera' ? scene.ground_paths?.[id] : undefined);
  if (path) return path.keyframes.map(k => k.position);
  const item = isObject
    ? scene.objects?.find(o => o.id === id)
    : cameraList(scene).find(c => cameraKey(c.id) === key);
  return [xy(item?.location), ...(item?.keyframes ?? []).map(k => xy(k.location))].filter(Boolean);
}

export function attachPathEditor({ stage, getViewer, getScene, onStart, onExit, onApply }) {
  const el = id => document.getElementById('path-' + id);
  const toggle = el('toggle'), controls = el('controls'), target = el('target'), canvas = el('canvas');
  const apply = el('apply'), reset = el('reset'), cancelButton = el('cancel'), status = el('status');
  const context = canvas.getContext('2d');
  const planCamera = new OrthographicCamera();
  const map = { x: 0, y: 0, height: 16, altitude: 20, depth: 100 };
  const size = { w: 1, h: 1 };
  const events = new AbortController();
  let scene, active = false, saving = false, session = 0, gesture, draft = [], saved = [], paintId;
  const listen = (node, name, handler, options) => node.addEventListener(name, handler, { ...options, signal: events.signal });
  const metres = () => map.height / size.h;
  const pixel = ([x, y]) => [(x - map.x) / metres() + size.w / 2, (map.y - y) / metres() + size.h / 2];
  const world = ([x, y]) => [map.x + (x - size.w / 2) * metres(), map.y - (y - size.h / 2) * metres()];
  const local = e => {
    const box = canvas.getBoundingClientRect();
    return [Math.max(0, Math.min(size.w, e.clientX - box.left)), Math.max(0, Math.min(size.h, e.clientY - box.top))];
  };

  function message(text, error = false) {
    status.textContent = text;
    status.dataset.error = String(error);
  }
  function buttons() {
    apply.disabled = saving || draft.length < 2 || Boolean(gesture);
    reset.disabled = saving || !draft.length;
    target.disabled = cancelButton.disabled = saving;
    toggle.disabled = saving || !getViewer() || !getScene() || (getScene().animation?.frames ?? 1) < 2;
  }

  function drawOverlay() {
    if (!active) return;
    const w = size.w, h = size.h, unit = metres();
    context.clearRect(0, 0, w, h);
    context.fillStyle = 'rgba(16,22,25,.18)';
    context.fillRect(0, 0, w, h);
    const line = (points, color, width, dash = []) => {
      if (points.length < 2) return;
      context.beginPath();
      for (const [i, p] of points.entries()) {
        const [x, y] = pixel(p);
        if (i === 0) context.moveTo(x, y); else context.lineTo(x, y);
      }
      context.strokeStyle = color; context.lineWidth = width; context.setLineDash(dash); context.stroke();
      context.setLineDash([]);
    };
    const point = (where, r, fill, edge) => {
      const [x, y] = pixel(where);
      context.beginPath(); context.arc(x, y, r, 0, 2 * Math.PI);
      context.fillStyle = fill; context.fill(); context.lineWidth = 1.5; context.strokeStyle = edge; context.stroke();
    };
    const [left, top] = world([0, 0]), [right, bottom] = world([w, h]);
    const power = 10 ** Math.floor(Math.log10(unit * 48));
    const spacing = [1, 2, 5, 10].find(n => n * power >= unit * 38) * power;
    for (let x = Math.ceil(left / spacing) * spacing; x <= right; x += spacing) {
      line([[x, bottom], [x, top]], 'rgba(28,38,42,.33)', 1);
    }
    for (let y = Math.ceil(bottom / spacing) * spacing; y <= top; y += spacing) {
      line([[left, y], [right, y]], 'rgba(28,38,42,.33)', 1);
    }
    context.lineJoin = context.lineCap = 'round';
    line(saved, '#1d2929', 3, [5, 4]); line(saved, '#c9ddd7', 1.3, [5, 4]);
    const view = getViewer();
    for (const cam of cameraList(scene)) {
      const key = cameraKey(cam.id);
      const isActive = (cam.id || null) === (scene.active_camera || null);
      const origin = isActive ? fromThree(view.camera.position) : savedStroke(scene, key)[0] ?? xy(cam.location);
      if (!origin) continue;
      const direction = isActive ? view.camera.getWorldDirection(new Vector3())
        : cam.target ? new Vector3(cam.target[0] - cam.location[0], 0, cam.location[1] - cam.target[1]) : null;
      const flat = direction ? Math.hypot(direction.x, direction.z) : 0;
      const color = key === target.value ? copper : '#d8eae2';
      if (flat > .0001) {
        const dx = direction.x / flat, dy = -direction.z / flat;
        const tip = sign => [origin[0] + (dx * 15 - sign * dy * 8) * unit, origin[1] + (dy * 15 + sign * dx * 8) * unit];
        line([tip(-1), origin, tip(1)], '#25302e', 3.5);
        line([tip(-1), origin, tip(1)], color, 1.5);
      }
      point(origin, 3.5, color, '#25302e');
      const [x, y] = pixel(origin);
      context.font = '10px ui-monospace, monospace';
      const label = cam.name || cam.id;
      const labelWidth = context.measureText(label).width;
      context.fillStyle = '#152023dd'; context.fillRect(x + 7, y - 8, labelWidth + 6, 15);
      context.fillStyle = color; context.fillText(label, x + 10, y + 3);
    }
    // Dashed lines are the existing blocking. Solid strokes are the director's edit.
    line(draft, '#30261f', 4.5); line(draft, copper, 2.25);
    for (const node of draft) point(node, 2, '#30261f', copper);
    const route = draft.length ? draft : saved;
    if (route.length) {
      point(route[0], 4.5, '#24312c', draft.length ? copper : '#cee4da');
      if (route.length > 1) point(route.at(-1), 4.5, draft.length ? copper : '#cee4da', '#342e29');
    }
    if (target.value.startsWith('object:') && !route.length) {
      const item = view?.scene.children.findLast(o => o.name === target.value.slice(7));
      if (item) point(fromThree(item.position), 4.5, copper, '#342e29');
    }
    const scale = String(Number(spacing.toPrecision(3))).replace('.', ',') + ' m';
    context.font = '10px ui-monospace, monospace';
    context.fillStyle = '#152023d9';
    context.fillRect(7, h - 27, Math.max(context.measureText(scale).width + 14, spacing / unit + 14), 21);
    context.fillStyle = '#f0f0e6'; context.fillText(scale, 13, h - 13);
    context.fillRect(13, h - 10, spacing / unit, 1);
  }

  function schedulePaint() {
    if (paintId == null) paintId = requestAnimationFrame(() => { paintId = null; drawOverlay(); });
  }
  function resize() {
    const view = getViewer();
    if (!active || !view) return false;
    const box = view.renderer.domElement.getBoundingClientRect(), stageBox = stage.getBoundingClientRect();
    if (box.width < 1 || box.height < 1) return false;
    size.w = box.width; size.h = box.height;
    const density = Math.min(window.devicePixelRatio || 1, 2);
    Object.assign(canvas.style, { top: box.top - stageBox.top - stage.clientTop + 'px', left: box.left - stageBox.left - stage.clientLeft + 'px',
      width: size.w + 'px', height: size.h + 'px' });
    const width = Math.max(1, Math.round(size.w * density)), height = Math.max(1, Math.round(size.h * density));
    if (canvas.width !== width) canvas.width = width;
    if (canvas.height !== height) canvas.height = height;
    context.setTransform(width / size.w, 0, 0, height / size.h, 0, 0);
    return true;
  }
  function renderMap() {
    const view = getViewer();
    if (!active || !view) return;
    const half = map.height / 2;
    Object.assign(planCamera, { left: -half * size.w / size.h, right: half * size.w / size.h,
      top: half, bottom: -half, near: .01, far: map.depth });
    planCamera.up.set(0, 0, -1);
    planCamera.position.set(map.x, map.altitude, -map.y);
    planCamera.lookAt(map.x, map.altitude - 1, -map.y);
    planCamera.updateProjectionMatrix();
    const fog = view.scene.fog;
    try {
      view.scene.fog = null;
      view.renderer.render(view.scene, planCamera);
    } finally { view.scene.fog = fog; }
    drawOverlay();
  }
  function fit() {
    const view = getViewer();
    const points = [...saved, fromThree(view.camera.position)];
    for (const cam of cameraList(scene)) {
      if (cam.location) points.push(xy(cam.location));
      if (cam.target) points.push(xy(cam.target));
    }
    for (const obj of scene.objects ?? []) {
      const node = view.scene.children.findLast(o => o.name === obj.id);
      if (node) points.push(fromThree(node.position));
    }
    if (!scene.objects?.length) points.push(scene.camera?.target ? xy(scene.camera.target) : [0, 0]);
    const xs = points.map(p => p[0]), ys = points.map(p => p[1]);
    const loX = Math.min(...xs), hiX = Math.max(...xs), loY = Math.min(...ys), hiY = Math.max(...ys);
    map.x = (loX + hiX) / 2; map.y = (loY + hiY) / 2;
    map.height = Math.max(12, (hiX - loX) * size.h / size.w + 5, hiY - loY + 5) * 1.16;
    const bounds = new Box3().setFromObject(view.scene);
    map.altitude = Math.max(10, bounds.max.y + 5);
    map.depth = map.altitude - Math.min(0, bounds.min.y) + 10;
  }
  function updateTargets() {
    const previous = target.value;
    const options = [...cameraList(scene).map(c => new Option(c.name || c.id, cameraKey(c.id))),
      ...(scene.objects ?? []).map(o => new Option(o.id, objectKey(o.id)))];
    target.replaceChildren(...options);
    target.value = options.some(o => o.value === previous) ? previous : cameraKey(scene.active_camera);
    if (target.selectedIndex < 0) target.selectedIndex = 0;
  }
  function end() {
    if (!active) return;
    session++; active = saving = false; gesture = undefined; draft = []; saved = [];
    stage.dataset.pathEditing = 'false'; toggle.setAttribute('aria-pressed', 'false'); toggle.setAttribute('aria-expanded', 'false');
    controls.hidden = canvas.hidden = true;
    onExit(); buttons();
  }
  function start() {
    scene = getScene();
    if (!scene || !getViewer() || toggle.disabled) return;
    session++; active = true; draft = []; onStart();
    stage.dataset.pathEditing = 'true'; toggle.setAttribute('aria-pressed', 'true'); toggle.setAttribute('aria-expanded', 'true');
    controls.hidden = canvas.hidden = false; updateTargets();
    saved = savedStroke(scene, target.value);
    if (resize()) { fit(); renderMap(); }
    message('Trace na planta ou marque pontos com cliques.'); buttons();
  }
  function refresh() {
    const current = getScene();
    if (active && (!current || !getViewer())) { end(); return; }
    if (active && scene !== current) {
      const oldTarget = target.value;
      scene = current; updateTargets(); saved = savedStroke(scene, target.value);
      if (target.value !== oldTarget) { draft = []; gesture = undefined; }
      resize(); renderMap();
      if (!saving) message('Cena atualizada. Confira a trajetória antes de aplicar.');
    }
    buttons();
  }
  function finishPointer(e, cancelled = false) {
    if (!gesture || e.pointerId !== gesture.id) return;
    const current = gesture;
    if (cancelled) draft = current.before;
    else if (current.mode !== 'pan') {
      const last = world(local(e));
      if (current.mode === 'vertex') draft[current.index] = last;
      else if (squaredDistance(last, draft.at(-1)) >= metres() ** 2) draft.push(last);
      draft = strokeKeys(draft, metres());
    }
    gesture = undefined;
    if (canvas.hasPointerCapture(e.pointerId)) canvas.releasePointerCapture(e.pointerId);
    buttons(); drawOverlay();
    if (!cancelled && current.mode !== 'pan') message(draft.length < 2
      ? 'Marque o próximo ponto ou arraste para traçar.' : 'Trajetória pronta. Arraste um ponto para ajustar ou aplique ao plano.');
  }

  listen(toggle, 'click', () => active ? end() : start());
  listen(target, 'change', () => {
    draft = []; gesture = undefined; saved = savedStroke(scene, target.value); fit(); renderMap(); buttons();
    message('Trace a trajetória deste alvo ou ajuste um ponto do percurso.');
  });
  listen(reset, 'click', () => {
    draft = []; gesture = undefined; drawOverlay(); buttons(); message('Trace outra trajetória na planta.');
  });
  listen(cancelButton, 'click', end);
  listen(apply, 'click', async () => {
    if (!active || saving || draft.length < 2) return;
    saving = true; const started = session; buttons(); message('Aplicando a trajetória…');
    try {
      await onApply(target.value, draft.map(p => p.slice()));
      if (started === session) end();
    } catch (error) {
      if (started === session) { saving = false; buttons(); message(error.message || 'Não foi possível aplicar a trajetória.', true); }
    }
  });
  listen(canvas, 'pointerdown', e => {
    if (!active || saving || gesture || !e.isPrimary || ![0, 2].includes(e.button)) return;
    e.preventDefault();
    const p = local(e);
    const dragMap = e.shiftKey || e.button === 2;
    const points = draft.length ? draft : saved.length >= 2 ? strokeKeys(saved, metres()) : [];
    let index = -1, nearest = 9 ** 2;
    for (let i = 0; i < points.length; i++) {
      const d = squaredDistance(p, pixel(points[i]));
      if (d < nearest) { nearest = d; index = i; }
    }
    gesture = { id: e.pointerId, mode: dragMap ? 'pan' : index >= 0 ? 'vertex' : 'stroke',
      before: draft.slice(), index, cursor: p };
    canvas.setPointerCapture(e.pointerId);
    if (!dragMap) {
      if (index >= 0) draft = points.slice(); else draft.push(world(p));
      drawOverlay();
    }
    buttons();
  });
  listen(canvas, 'pointermove', e => {
    if (!gesture || gesture.id !== e.pointerId) return;
    const p = local(e);
    if (gesture.mode === 'pan') {
      map.x -= (p[0] - gesture.cursor[0]) * metres(); map.y += (p[1] - gesture.cursor[1]) * metres();
      gesture.cursor = p; renderMap(); return;
    }
    if (gesture.mode === 'vertex') draft[gesture.index] = world(p);
    else {
      const point = world(p);
      if (squaredDistance(point, draft.at(-1)) >= (metres() * 2) ** 2) draft.push(point);
      if (draft.length >= 2048) draft = strokeKeys(draft, metres());
    }
    schedulePaint();
  });
  listen(canvas, 'pointerup', e => finishPointer(e));
  listen(canvas, 'pointercancel', e => finishPointer(e, true));
  listen(canvas, 'lostpointercapture', e => finishPointer(e, true));
  listen(canvas, 'contextmenu', e => e.preventDefault());
  listen(canvas, 'wheel', e => {
    if (!active || saving || gesture) return;
    e.preventDefault();
    const p = local(e), anchor = world(p);
    const delta = e.deltaY * (e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? size.h : 1);
    map.height = Math.min(40000, Math.max(.5, map.height * Math.exp(Math.max(-3, Math.min(3, delta / 500)))));
    const after = world(p);
    map.x += anchor[0] - after[0]; map.y += anchor[1] - after[1]; renderMap();
  }, { passive: false });
  listen(document, 'keydown', e => {
    if (active && !saving && e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); end(); toggle.focus(); }
  }, { capture: true });
  const observer = new ResizeObserver(() => { if (resize()) renderMap(); });
  observer.observe(stage);
  refresh();
  return { refresh, cancel: end, get active() { return active; },
    redraw() { if (resize()) renderMap(); },
    dispose() { end(); observer.disconnect(); events.abort(); cancelAnimationFrame(paintId); } };
}
