import { Box3, OrthographicCamera, Vector3 } from 'three';
import { autoHandles, bakeGroundPath, pathPolyline, sampleGroundPath, segmentControls, sourceFrame, storageKey } from './ground-path.js';

const MAX_POINTS = 96;
const copper = '#ffb17a';
const handleColor = '#9fd3c7';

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

function strokeKeys(points, metersPerPixel, scale = 1.25) {
  let tolerance = Math.max(.0001, metersPerPixel * scale);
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
const copyPoint = point => point && [point[0], point[1]];

// The editor works on nodes: an anchor and, on curves, its two handles. Handles are never simplified or resampled.
const node = (position, extra = {}) => ({ p: copyPoint(position), in: null, out: null, mode: 'smooth', lookYaw: 0, lookPitch: 0,
  heightOffset: 0, ...extra });
// The camera cue of a node: local look (degrees) and height correction Y (metres). Carried by every reshaping.
const cueOf = item => ({ lookYaw: item.lookYaw ?? 0, lookPitch: item.lookPitch ?? 0, heightOffset: item.heightOffset ?? 0 });
const cloneNodes = nodes => nodes.map(item => ({ ...item, p: copyPoint(item.p), in: copyPoint(item.in), out: copyPoint(item.out) }));

// Turns anchors into a curve with smooth handles (ground-path.autoHandles, also used by paths.py).
function curveNodes(nodes) {
  const generated = autoHandles(nodes.map(item => item.p));
  return nodes.map((item, index) => ({ p: copyPoint(item.p), in: generated[index].handle_in,
    out: generated[index].handle_out, mode: generated[index].node_mode, ...cueOf(item) }));
}

// A path object in the scene format, for drawing with the same geometry as the engine.
export function nodesToPath(nodes, shape) {
  return {
    interpolation: shape,
    keyframes: nodes.map((item, index) => ({
      frame: index + 1, position: item.p,
      ...(shape === 'bezier' ? { handle_in: index ? item.in : null, handle_out: index + 1 < nodes.length ? item.out : null } : {}),
      ...(item.lookYaw ? { look_yaw: item.lookYaw } : {}),
      ...(item.lookPitch ? { look_pitch: item.lookPitch } : {}),
      ...(item.heightOffset ? { height_offset: item.heightOffset } : {}),
    })),
  };
}

export function pathToNodes(path) {
  const bezier = path.interpolation === 'bezier';
  return path.keyframes.map(key => {
    const cue = { lookYaw: key.look_yaw ?? 0, lookPitch: key.look_pitch ?? 0, heightOffset: key.height_offset ?? 0 };
    return node(key.position, bezier
      ? { in: copyPoint(key.handle_in), out: copyPoint(key.handle_out), mode: key.node_mode ?? 'smooth', ...cue } : cue);
  });
}

// Moving an anchor carries its handles; a smooth node keeps the opposite handle aligned when one handle moves.
export function moveAnchor(item, to) {
  const dx = to[0] - item.p[0], dy = to[1] - item.p[1];
  item.p = copyPoint(to);
  if (item.in) item.in = [item.in[0] + dx, item.in[1] + dy];
  if (item.out) item.out = [item.out[0] + dx, item.out[1] + dy];
}

export function moveHandle(item, side, to) {
  item[side] = copyPoint(to);
  const other = side === 'in' ? 'out' : 'in';
  if (item.mode !== 'smooth' || !item[other]) return;
  const dx = to[0] - item.p[0], dy = to[1] - item.p[1];
  const size = Math.hypot(dx, dy);
  if (size < 1e-9) return;
  const keep = Math.hypot(item[other][0] - item.p[0], item[other][1] - item.p[1]);
  item[other] = [item.p[0] - dx / size * keep, item.p[1] - dy / size * keep];
}

// Appending anchors to a curve: only the old end and the new nodes get handles; earlier handles stay as edited.
function appendCurve(nodes, points) {
  if (!nodes.length) return curveNodes(points.map(point => node(point)));
  const last = nodes.at(-1);
  const generated = autoHandles([last.p, ...points]);
  last.out = generated[0].handle_out;
  if (last.mode === 'smooth' && last.in) moveHandle(last, 'out', last.out);
  if (nodes.length > 1 && last.in) {
    // Interior now: give the old end a handle into its new segment aligned with the incoming one.
    const back = Math.hypot(last.in[0] - last.p[0], last.in[1] - last.p[1]);
    const ahead = Math.hypot(points[0][0] - last.p[0], points[0][1] - last.p[1]) / 3;
    if (back > 1e-9) last.out = [last.p[0] - (last.in[0] - last.p[0]) / back * ahead, last.p[1] - (last.in[1] - last.p[1]) / back * ahead];
  }
  return [...nodes, ...points.map((point, index) => node(point, {
    in: generated[index + 1].handle_in, out: generated[index + 1].handle_out,
    mode: generated[index + 1].node_mode,
  }))];
}

function cameraList(scene) {
  return [{ ...scene.camera, id: '', name: 'Câmera principal' }, ...(scene.cameras ?? [])];
}

const isCameraTarget = key => key === 'camera' || key.startsWith('camera:');
const aimOf = path => ({ mode: path?.aim === 'path' ? 'path' : 'keep', yaw: path?.aim_yaw ?? 0, pitch: path?.aim_pitch ?? 0 });

function savedRoute(scene, key) {
  const isObject = key.startsWith('object:');
  const id = isObject ? key.slice(7) : undefined;
  const path = scene.ground_paths?.[key] ?? (isObject && id !== 'camera' ? scene.ground_paths?.[id] : undefined);
  if (path) return { shape: path.interpolation === 'bezier' ? 'bezier' : 'linear', nodes: pathToNodes(path), aim: aimOf(path) };
  const item = isObject
    ? scene.objects?.find(o => o.id === id)
    : cameraList(scene).find(c => cameraKey(c.id) === key);
  const points = [xy(item?.location), ...(item?.keyframes ?? []).map(k => xy(k.location))].filter(Boolean);
  return { shape: 'linear', nodes: points.map(point => node(point)), authored: true, aim: aimOf(null) };
}

// Editor nodes in the format of bakeGroundPath (scene keyframes without frames).
const bakeNodes = nodes => nodes.map(item => ({ position: item.p, handle_in: item.in, handle_out: item.out,
  node_mode: item.mode, look_yaw: item.lookYaw ?? 0, look_pitch: item.lookPitch ?? 0, height_offset: item.heightOffset ?? 0 }));

// Compact plan label of a camera marker: number, local pitch when the camera looks along the route, height when set.
// Example: "C2 ↓35° · Y−1,4 m". Decimal comma and a true minus sign, as the director reads it.
const metresLabel = value => (value < 0 ? '−' : '+') + String(Math.round(Math.abs(value) * 10) / 10).replace('.', ',') + ' m';
export function markerLabel(item, index, aimMode) {
  const parts = [`C${index + 1}`];
  if (aimMode === 'path') {
    const pitch = Math.round(item.lookPitch ?? 0);
    parts[0] += ` ${pitch < 0 ? '↓' : pitch > 0 ? '↑' : '—'}${Math.abs(pitch)}°`;
  }
  if (Math.abs(item.heightOffset ?? 0) >= .05) parts.push('Y' + metresLabel(item.heightOffset));
  return parts.join(' · ');
}

export function attachPathEditor({ stage, getViewer, getScene, getRevision = () => undefined, getFrame = () => 1,
  onStart, onExit, onApply, onPreview = () => {}, onView = () => {} }) {
  const el = id => document.getElementById('path-' + id);
  const toggle = el('toggle'), controls = el('controls'), target = el('target'), canvas = el('canvas');
  const apply = el('apply'), reset = el('reset'), cancelButton = el('cancel'), status = el('status');
  const shapeLinear = el('shape-linear'), shapeBezier = el('shape-bezier');
  const nodeTools = el('node-tools'), nodeSmooth = el('node-smooth'), nodeCorner = el('node-corner');
  const viewPlan = el('view-plan'), viewScene = el('view-scene'), undoButton = el('undo'), redoButton = el('redo');
  const handButton = el('hand'), centerButton = el('center');
  const aimBox = el('aim'), aimKeep = el('aim-keep'), aimPath = el('aim-path'), aimYaw = el('aim-yaw'), aimPitch = el('aim-pitch');
  const aimYawValue = el('aim-yaw-value'), aimPitchValue = el('aim-pitch-value');
  const pointLook = el('point-look'), pointLookTitle = el('point-look-title'), pointYaw = el('point-yaw'), pointPitch = el('point-pitch');
  const pointYawValue = el('point-yaw-value'), pointPitchValue = el('point-pitch-value'), pointLevel = el('point-level');
  const pointHeight = el('point-height'), pointHeightNumber = el('point-height-number'), pointGround = el('point-ground');
  const pointNote = el('point-look-note');
  const context = canvas.getContext('2d');
  const planCamera = new OrthographicCamera();
  const map = { x: 0, y: 0, height: 16, altitude: 20, depth: 100 };
  const size = { w: 1, h: 1 };
  const events = new AbortController();
  let scene, active = false, saving = false, session = 0, gesture, paintId;
  let draft = [], saved = { shape: 'linear', nodes: [] }, shape = 'linear', selected = -1, raw = [];
  // The revision the drawing started on. A draft made on it is never applied to a later revision.
  let origin, stale = false;
  // view: 'plan' to edit from above, 'scene' to rehearse the draft through the camera. aim: cameras only.
  let view = 'plan', aim = aimOf(null), dirtyAim = false, sliderBefore, preview = null;
  // Navigation is not direction: the hand and the framing move the working view only, never the curve or the camera.
  let hand = false, spaceHeld = false;
  // One entry per completed gesture or command: points, handles, shape, point mode, aim, restart.
  let undoStack = [], redoStack = [];
  // A saved trajectory loaded into the draft. While untouched it is rehearsed and applied exactly as stored
  // (its own frames, or no route at all for an authored movement); the first edit makes it an ordinary draft.
  let loaded;
  const routeSnapshot = () => ({ draft: cloneNodes(draft), shape, aim: { ...aim }, dirtyAim });
  const cloneLoaded = value => value ? { entry: structuredClone(value.entry), state: structuredClone(value.state) } : undefined;
  const pristine = () => Boolean(loaded) && sameState(routeSnapshot(), loaded.state);
  // Clicking a point of the published route (to select a camera marker, say) adopts that route as the draft.
  // Until something actually changes it stays "untouched": no undo step, no re-timing, the exact published preview.
  let adopted;
  const untouchedState = state => Boolean(adopted) && state.draft.length > 0
    && sameState({ draft: state.draft, shape: state.shape, aim: state.aim }, adopted.state);
  const untouched = () => untouchedState(routeSnapshot());
  const restartOrigin = () => { origin = getRevision(); stale = false; };
  const listen = (node, name, handler, options) => node.addEventListener(name, handler, { ...options, signal: events.signal });
  const metres = () => map.height / size.h;
  const pixel = ([x, y]) => [(x - map.x) / metres() + size.w / 2, (map.y - y) / metres() + size.h / 2];
  const world = ([x, y]) => [map.x + (x - size.w / 2) * metres(), map.y - (y - size.h / 2) * metres()];
  const local = e => {
    const box = canvas.getBoundingClientRect();
    return [Math.max(0, Math.min(size.w, e.clientX - box.left)), Math.max(0, Math.min(size.h, e.clientY - box.top))];
  };
  const editing = () => draft.length ? draft : [];

  function message(text, error = false) {
    status.textContent = text;
    status.dataset.error = String(error);
  }
  const snapshot = () => ({ ...routeSnapshot(), selected, loaded: cloneLoaded(loaded), origin, stale });
  const sameState = (a, b) => JSON.stringify(a) === JSON.stringify(b);
  const withoutSelection = state => ({ ...state, selected: undefined });
  function restore(state) {
    draft = cloneNodes(state.draft); shape = state.shape; selected = state.selected; aim = { ...state.aim }; dirtyAim = state.dirtyAim;
    loaded = cloneLoaded(state.loaded); origin = state.origin; stale = state.stale;
  }
  const comparable = state => ({ ...withoutSelection(state), ...(untouchedState(state) ? { draft: [], shape: adopted.shape } : {}) });
  function commit(before, text) {
    if (!sameState(comparable(before), comparable(snapshot()))) { undoStack.push(before); redoStack = []; }
    changed(text);
  }
  function step(from, to, text) {
    if (saving || gesture || !from.length) return;
    to.push(snapshot());
    restore(from.pop());
    changed(text);
  }
  // Everything the director sees follows the draft: plan, buttons and the live preview in the 3D view.
  function changed(text) {
    if (text) message(text);
    emitPreview(); drawOverlay(); buttons();
  }
  function emitPreview() {
    if (!active) return;
    const key = storageKey(target.value);
    if (pristine() && !stale) {
      preview = loaded.entry.path ? structuredClone(loaded.entry.path) : null;
      onPreview({ key, path: preview, clear: !loaded.entry.path });
      return;
    }
    if (untouched() && !stale) {
      const published = scene.ground_paths?.[key];
      preview = published ? structuredClone(published) : null;
      onPreview({ key, path: null, clear: false });
      return;
    }
    const aimed = isCameraTarget(target.value) && aim.mode === 'path';
    preview = draft.length >= 2 && !stale ? bakeGroundPath(bakeNodes(draft), {
      interpolation: shape, animation: scene.animation, aim: aimed ? 'path' : 'keep',
      aimYaw: aimed ? aim.yaw : 0, aimPitch: aimed ? aim.pitch : 0,
    }) : null;
    onPreview({ key, path: preview, clear: false });
  }
  function buttons() {
    apply.disabled = saving || stale || Boolean(gesture) || untouched() || !(draft.length >= 2 || pristine());
    undoButton.disabled = saving || Boolean(gesture) || !undoStack.length;
    redoButton.disabled = saving || Boolean(gesture) || !redoStack.length;
    viewPlan.setAttribute('aria-pressed', String(view === 'plan'));
    viewScene.setAttribute('aria-pressed', String(view === 'scene'));
    viewPlan.disabled = viewScene.disabled = saving;
    stage.dataset.pathView = view;
    const camera = active && isCameraTarget(target.value);
    aimBox.hidden = !camera;
    aimKeep.setAttribute('aria-pressed', String(aim.mode === 'keep'));
    aimPath.setAttribute('aria-pressed', String(aim.mode === 'path'));
    aimKeep.disabled = aimPath.disabled = saving || stale;
    aimYaw.disabled = aimPitch.disabled = saving || stale || aim.mode !== 'path';
    if (document.activeElement !== aimYaw) aimYaw.value = String(aim.yaw);
    if (document.activeElement !== aimPitch) aimPitch.value = String(aim.pitch);
    aimYawValue.value = Math.round(aim.yaw) + '°';
    aimPitchValue.value = Math.round(aim.pitch) + '°';
    // The inspector of the selected camera marker. Height is position and works with either look mode;
    // the local look needs "Olhar para o trajeto".
    const marker = camera && selected >= 0 ? draft[selected] : undefined;
    const looking = aim.mode === 'path';
    pointLook.hidden = !marker;
    pointYaw.disabled = pointPitch.disabled = pointLevel.disabled = saving || stale || !marker || !looking;
    pointHeight.disabled = pointHeightNumber.disabled = pointGround.disabled = saving || stale || !marker;
    pointLook.dataset.look = looking ? 'path' : 'keep';
    if (marker) {
      pointLookTitle.textContent = `Ponto de câmera C${selected + 1}`;
      pointNote.textContent = looking ? 'Somado ao ajuste geral' : 'Giro e inclinação locais pedem Olhar para o trajeto. A altura Y vale nos dois modos.';
      if (document.activeElement !== pointYaw) pointYaw.value = String(marker.lookYaw ?? 0);
      if (document.activeElement !== pointPitch) pointPitch.value = String(marker.lookPitch ?? 0);
      if (document.activeElement !== pointHeight) pointHeight.value = String(marker.heightOffset ?? 0);
      if (document.activeElement !== pointHeightNumber) pointHeightNumber.value = String(Math.round((marker.heightOffset ?? 0) * 100) / 100);
      pointYawValue.value = Math.round(marker.lookYaw ?? 0) + '°';
      pointPitchValue.value = Math.round(marker.lookPitch ?? 0) + '°';
    }
    stage.dataset.pathStale = String(stale);
    handButton.setAttribute('aria-pressed', String(hand));
    handButton.disabled = centerButton.disabled = saving || view !== 'plan';
    canvas.dataset.hand = String(hand || spaceHeld);
    canvas.dataset.panning = String(gesture?.mode === 'pan');
    reset.disabled = saving || !draft.length;
    target.disabled = cancelButton.disabled = shapeLinear.disabled = shapeBezier.disabled = saving;
    toggle.disabled = saving || !getViewer() || !getScene() || (getScene().animation?.frames ?? 1) < 2;
    shapeLinear.setAttribute('aria-pressed', String(shape === 'linear'));
    shapeBezier.setAttribute('aria-pressed', String(shape === 'bezier'));
    const current = shape === 'bezier' ? draft[selected] : undefined;
    nodeTools.hidden = !current;
    nodeSmooth.setAttribute('aria-pressed', String(current?.mode === 'smooth'));
    nodeCorner.setAttribute('aria-pressed', String(current?.mode === 'corner'));
    nodeSmooth.disabled = nodeCorner.disabled = saving || !current;
  }

  function traceRoute(nodes, routeShape, color, width, dash = []) {
    if (nodes.length < 2) return;
    context.beginPath();
    const [x0, y0] = pixel(nodes[0].p);
    context.moveTo(x0, y0);
    if (routeShape === 'bezier') {
      const keys = nodesToPath(nodes, 'bezier').keyframes;
      for (let index = 0; index + 1 < keys.length; index++) {
        // The canvas cubic is the same curve: the plan projection is affine.
        const [, p1, p2, p3] = segmentControls(keys, index).map(pixel);
        context.bezierCurveTo(p1[0], p1[1], p2[0], p2[1], p3[0], p3[1]);
      }
    } else {
      for (const item of nodes.slice(1)) {
        const [x, y] = pixel(item.p);
        context.lineTo(x, y);
      }
    }
    context.strokeStyle = color; context.lineWidth = width; context.setLineDash(dash); context.stroke();
    context.setLineDash([]);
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
    const square = (where, half, fill, edge) => {
      const [x, y] = pixel(where);
      context.fillStyle = fill; context.fillRect(x - half, y - half, half * 2, half * 2);
      context.lineWidth = 1.2; context.strokeStyle = edge; context.strokeRect(x - half, y - half, half * 2, half * 2);
    };
    const labelBoxes = [];
    const cameraMarker = (item, index, nodes, activeMarker, routeShape, directed) => {
      const previous = nodes[index - 1], next = nodes[index + 1];
      let direction;
      if (aim.mode !== 'path' && directed) direction = directed;
      else if (routeShape === 'bezier' && item.out && next) direction = [item.out[0] - item.p[0], item.out[1] - item.p[1]];
      else if (next) direction = [next.p[0] - item.p[0], next.p[1] - item.p[1]];
      else if (routeShape === 'bezier' && item.in && previous) direction = [item.p[0] - item.in[0], item.p[1] - item.in[1]];
      else if (previous) direction = [item.p[0] - previous.p[0], item.p[1] - previous.p[1]];
      else direction = [1, 0];
      const turn = aim.mode === 'path' ? (aim.yaw + (item.lookYaw ?? 0)) * Math.PI / 180 : 0;
      const heading = -Math.atan2(direction[1], direction[0]) - turn;
      const [x, y] = pixel(item.p), size = activeMarker ? 10 : 8;
      if (activeMarker) {
        // The selected marker carries a ring, so it reads as selected at any zoom and over any background.
        context.beginPath(); context.arc(x, y, size * 1.9, 0, Math.PI * 2);
        context.lineWidth = 2.5; context.strokeStyle = '#34261d'; context.stroke();
        context.lineWidth = 1.5; context.strokeStyle = copper; context.stroke();
      }
      context.save(); context.translate(x, y); context.rotate(heading);
      // A compact plan-view camera: body at the anchor, open frustum pointing along the directed look.
      context.beginPath(); context.moveTo(-size * .72, -size * .58); context.lineTo(size * .05, -size * .58);
      context.lineTo(size, -size); context.lineTo(size, size); context.lineTo(size * .05, size * .58);
      context.lineTo(-size * .72, size * .58); context.closePath();
      context.fillStyle = activeMarker ? copper : '#18302d'; context.fill();
      context.lineWidth = activeMarker ? 2 : 1.35; context.strokeStyle = activeMarker ? '#34261d' : handleColor; context.stroke();
      context.beginPath(); context.moveTo(size * .12, 0); context.lineTo(size * 1.55, 0);
      context.strokeStyle = activeMarker ? '#34261d' : handleColor; context.lineWidth = 1.2; context.stroke();
      context.restore();
      context.font = `600 ${activeMarker ? 10 : 9}px ui-monospace, monospace`;
      const label = markerLabel(item, index, aim.mode);
      const labelWidth = context.measureText(label).width;
      // Place the label inside the plan and clear of the labels already drawn: above-right first, then the other
      // corners; when every corner collides (markers very close), the first one inside the plan is used.
      const spots = [[x + size + 5, y - size - 4], [x + size + 5, y + size + 14], [x - size - 5 - labelWidth, y - size - 4],
        [x - size - 5 - labelWidth, y + size + 14]];
      const box = ([lx, ly]) => ({ left: lx - 3, top: ly - 10, right: lx + labelWidth + 3, bottom: ly + 4 });
      const inside = b => b.left >= 0 && b.right <= w && b.top >= 0 && b.bottom <= h;
      const clear = b => !labelBoxes.some(o => b.left < o.right && b.right > o.left && b.top < o.bottom && b.bottom > o.top);
      const [lx, ly] = spots.find(spot => inside(box(spot)) && clear(box(spot))) ?? spots.find(spot => inside(box(spot))) ?? spots[0];
      labelBoxes.push(box([lx, ly]));
      context.fillStyle = activeMarker ? '#2d2119ee' : '#13201fee'; context.fillRect(lx - 3, ly - 10, labelWidth + 6, 14);
      context.fillStyle = activeMarker ? '#ffd0ae' : '#cce7df'; context.fillText(label, lx, ly);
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
    traceRoute(saved.nodes, saved.shape, '#1d2929', 3, [5, 4]);
    traceRoute(saved.nodes, saved.shape, '#c9ddd7', 1.3, [5, 4]);
    const view = getViewer();
    for (const cam of cameraList(scene)) {
      const key = cameraKey(cam.id);
      // The camera being directed is drawn as its route markers (C1, C2...) instead of a single glyph.
      if (key === target.value) continue;
      const isActive = (cam.id || null) === (scene.active_camera || null);
      const origin = isActive ? fromThree(view.camera.position) : savedRoute(scene, key).nodes[0]?.p ?? xy(cam.location);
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
    if (raw.length > 1) { line(raw, '#30261f', 4.5); line(raw, copper, 2.25); }
    traceRoute(draft, shape, '#30261f', 4.5);
    traceRoute(draft, shape, copper, 2.25);
    if (shape === 'bezier') {
      draft.forEach((item, index) => {
        for (const side of ['in', 'out']) {
          if (!item[side] || (side === 'in' && !index) || (side === 'out' && index === draft.length - 1)) continue;
          line([item.p, item[side]], handleColor, 1);
          square(item[side], index === selected ? 4 : 3, index === selected ? handleColor : '#1e2a28', handleColor);
        }
      });
    }
    // Every anchor of a camera route is a directed marker (C1, C2...), in either look mode.
    const cameraMarkers = isCameraTarget(target.value);
    const markerRoute = draft.length ? draft : saved.nodes;
    const markerShape = draft.length ? shape : saved.shape;
    const directedView = cameraMarkers ? cameraList(scene).find(cam => cameraKey(cam.id) === target.value) : undefined;
    const keptDirection = directedView?.target && directedView?.location
      ? [directedView.target[0] - directedView.location[0], directedView.target[1] - directedView.location[1]] : undefined;
    if (cameraMarkers) markerRoute.forEach((item, index) => cameraMarker(item, index, markerRoute, draft.length > 0 && index === selected,
      markerShape, keptDirection && Math.hypot(...keptDirection) > 1e-6 ? keptDirection : undefined));
    else draft.forEach((item, index) => point(item.p, index === selected ? 4 : 2.4,
      index === selected ? copper : '#30261f', index === selected ? '#30261f' : copper));
    if (preview) {
      // Where the target is at the monitor's current frame, on the draft being rehearsed.
      const at = sampleGroundPath(preview, sourceFrame(getFrame(), scene.animation));
      point(at.position, 6, 'rgba(255,177,122,.25)', copper);
      if (isCameraTarget(target.value) && aim.mode === 'path') {
        const heading = Math.atan2(at.tangent[1], at.tangent[0]) + (aim.yaw + at.lookYaw) * Math.PI / 180;
        line([at.position, [at.position[0] + Math.cos(heading) * 14 * unit, at.position[1] + Math.sin(heading) * 14 * unit]], copper, 2);
      }
    }
    const route = draft.length ? draft : saved.nodes;
    if (route.length && !cameraMarkers) {
      point(route[0].p, 4.5, '#24312c', draft.length ? copper : '#cee4da');
      if (route.length > 1) point(route.at(-1).p, 4.5, draft.length ? copper : '#cee4da', '#342e29');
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
    const viewer = getViewer();
    if (!active || !viewer || view !== 'plan') return;
    const view_ = viewer;
    const half = map.height / 2;
    Object.assign(planCamera, { left: -half * size.w / size.h, right: half * size.w / size.h,
      top: half, bottom: -half, near: .01, far: map.depth });
    planCamera.up.set(0, 0, -1);
    planCamera.position.set(map.x, map.altitude, -map.y);
    planCamera.lookAt(map.x, map.altitude - 1, -map.y);
    planCamera.updateProjectionMatrix();
    const fog = view_.scene.fog;
    try {
      view_.scene.fog = null;
      view_.renderer.render(view_.scene, planCamera);
    } finally { view_.scene.fog = fog; }
    drawOverlay();
  }
  function fit() {
    const view = getViewer();
    const points = [...(saved.shape === 'bezier' ? pathPolyline(nodesToPath(saved.nodes, 'bezier')) : saved.nodes.map(item => item.p)),
      fromThree(view.camera.position)];
    for (const cam of cameraList(scene)) {
      if (cam.location) points.push(xy(cam.location));
      if (cam.target) points.push(xy(cam.target));
    }
    for (const obj of scene.objects ?? []) {
      const item = view.scene.children.findLast(o => o.name === obj.id);
      if (item) points.push(fromThree(item.position));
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
  // Frames the route being edited (or the target's route, or the target itself) without touching anything else.
  function center() {
    const view = getViewer();
    if (!active || !view) return;
    const route = draft.length ? draft : saved.nodes;
    const routeShape = draft.length ? shape : saved.shape;
    let points = route.length >= 2 && routeShape === 'bezier' ? pathPolyline(nodesToPath(route, 'bezier'))
      : route.map(item => item.p);
    for (const item of routeShape === 'bezier' ? route : []) for (const side of ['in', 'out']) if (item[side]) points.push(item[side]);
    if (raw.length) points = points.concat(raw);
    if (!points.length) {
      const key = target.value;
      const item = key.startsWith('object:') ? view.scene.children.findLast(o => o.name === key.slice(7)) : undefined;
      const cam = cameraList(scene).find(c => cameraKey(c.id) === key);
      if (item) points.push(fromThree(item.position));
      else if (cam && (cam.id || null) === (scene.active_camera || null)) points.push(fromThree(view.camera.position));
      else if (cam?.location) points.push(xy(cam.location));
    }
    if (!points.length) { fit(); renderMap(); return; }
    const xs = points.map(p => p[0]), ys = points.map(p => p[1]);
    const loX = Math.min(...xs), hiX = Math.max(...xs), loY = Math.min(...ys), hiY = Math.max(...ys);
    map.x = (loX + hiX) / 2; map.y = (loY + hiY) / 2;
    map.height = Math.max(8, (hiX - loX) * size.h / size.w, hiY - loY) * 1.3;
    renderMap();
    message('Planta centralizada no percurso. A câmera da cena não mudou.');
  }
  function setHand(next) {
    if (!active || saving || gesture) return;
    hand = next; buttons();
    message(hand ? 'Mão: arraste para mover a planta. Pontos e alças ficam como estão.' : 'Desenho: arraste para traçar ou ajustar pontos.');
  }
  function updateTargets() {
    const previous = target.value;
    const options = [...cameraList(scene).map(c => new Option(c.name || c.id, cameraKey(c.id))),
      ...(scene.objects ?? []).map(o => new Option(o.id, objectKey(o.id)))];
    target.replaceChildren(...options);
    target.value = options.some(o => o.value === previous) ? previous : cameraKey(scene.active_camera);
    if (target.selectedIndex < 0) target.selectedIndex = 0;
  }
  function loadSaved() {
    adopted = undefined;
    saved = savedRoute(scene, target.value);
    shape = saved.authored ? shape : saved.shape;
    aim = { ...saved.aim }; dirtyAim = false;
  }
  function end() {
    if (!active) return;
    session++; active = saving = false; gesture = undefined; draft = []; raw = []; selected = -1;
    saved = { shape: 'linear', nodes: [] }; origin = undefined; stale = false;
    undoStack = []; redoStack = []; preview = null; view = 'plan'; sliderBefore = undefined; loaded = undefined; hand = spaceHeld = false;
    adopted = undefined;
    canvas.dataset.hand = canvas.dataset.panning = 'false';
    stage.dataset.pathEditing = 'false'; stage.dataset.pathView = 'plan'; toggle.setAttribute('aria-pressed', 'false'); toggle.setAttribute('aria-expanded', 'false');
    controls.hidden = canvas.hidden = true;
    onExit(); buttons();
  }
  function start() {
    scene = getScene();
    if (!scene || !getViewer() || toggle.disabled) return;
    session++; active = true; draft = []; raw = []; selected = -1; shape = 'linear'; restartOrigin();
    undoStack = []; redoStack = []; preview = null; view = 'plan'; loaded = undefined; onStart();
    stage.dataset.pathEditing = 'true'; toggle.setAttribute('aria-pressed', 'true'); toggle.setAttribute('aria-expanded', 'true');
    controls.hidden = canvas.hidden = false; updateTargets();
    previousTarget = target.value;
    loadSaved();
    if (resize()) { fit(); renderMap(); }
    message(saved.shape === 'bezier' ? 'Curva salva carregada. Clique num ponto ou numa alça para ajustar.' : 'Trace na planta ou marque pontos com cliques.');
    onView(view, storageKey(target.value));
    buttons();
  }
  function refresh() {
    const current = getScene();
    if (active && (!current || !getViewer())) { end(); return; }
    if (active && scene !== current) {
      const oldTarget = target.value;
      scene = current; updateTargets();
      if (target.value !== oldTarget) { draft = []; raw = []; gesture = undefined; selected = -1; loadSaved(); }
      else {
        // An untouched adopted route is not a draft: follow the new revision instead of marking it stale.
        if (untouched() && !gesture) { draft = []; selected = -1; }
        adopted = undefined;
        saved = savedRoute(scene, target.value);
      }
      const moved = getRevision() !== origin;
      if (moved && (draft.length || gesture || raw.length) && !saving) {
        // Keep the drawing on screen for reference, but it belongs to the previous revision.
        stale = true;
        message('A cena recebeu outra revisão enquanto você desenhava. Este traçado é da revisão anterior e não será aplicado: use Redesenhar para começar sobre a cena atual.', true);
      } else if (moved && !saving) {
        restartOrigin();
        message('Cena atualizada. Confira a trajetória antes de aplicar.');
      }
      resize(); renderMap(); emitPreview();
    }
    buttons();
  }
  // Starts editing from the saved route when the director grabs it without having drawn anything yet.
  function editableNodes() {
    if (draft.length) return draft;
    if (stale) return [];
    if (saved.nodes.length >= 2 && !saved.authored) { shape = saved.shape; return cloneNodes(saved.nodes); }
    if (saved.nodes.length >= 2) {
      const nodes = saved.nodes.map(item => node(item.p));
      return shape === 'bezier' ? curveNodes(nodes) : nodes;
    }
    return [];
  }
  function hit(p, nodes) {
    let found, nearest = 9 ** 2;
    const test = (where, kind, index, side) => {
      if (!where) return;
      const d = squaredDistance(p, pixel(where));
      if (d < nearest) { nearest = d; found = { kind, index, side }; }
    };
    if (shape === 'bezier') {
      nodes.forEach((item, index) => {
        if (index) test(item.in, 'handle', index, 'in');
        if (index < nodes.length - 1) test(item.out, 'handle', index, 'out');
      });
    }
    nodes.forEach((item, index) => test(item.p, 'vertex', index));
    return found;
  }
  function setShape(next) {
    if (saving || next === shape) return;
    const before = snapshot();
    const nodes = editableNodes();
    shape = next;
    if (nodes.length >= 2) {
      draft = next === 'bezier' ? curveNodes(nodes)
        : nodes.map(item => node(item.p, cueOf(item)));
      selected = -1;
      message(next === 'bezier' ? 'Curva Bézier: arraste um ponto ou as alças para abrir e fechar a curva.' : 'Percurso em linhas retas.');
    } else {
      message(next === 'bezier' ? 'Trace a curva na planta; os pontos ganham alças para ajustar.' : 'Trace na planta ou marque pontos com cliques.');
    }
    commit(before);
  }
  function setMode(mode) {
    const item = draft[selected];
    if (!item || shape !== 'bezier') return;
    const before = snapshot();
    item.mode = mode;
    if (mode === 'smooth' && item.out) moveHandle(item, 'out', item.out);
    else if (mode === 'smooth' && item.in) moveHandle(item, 'in', item.in);
    commit(before, mode === 'smooth' ? 'Ponto suave: as alças ficam alinhadas.' : 'Canto: cada alça se move sozinha e a curva pode quebrar aqui.');
  }
  // Changing only the camera's look keeps the saved route: it becomes the draft so Apply can store the new look.
  function setAim(change, live = false) {
    if (saving || stale || !isCameraTarget(target.value)) return;
    const before = live ? (sliderBefore ??= snapshot()) : snapshot();
    if (!draft.length) draft = editableNodes();
    aim = { ...aim, ...change }; dirtyAim = true;
    if (live) { emitPreview(); drawOverlay(); buttons(); return; }
    commit(before, aim.mode === 'path' ? 'A câmera olha para o trajeto. Ajuste giro e inclinação e confira em Cena.' : 'A câmera mantém a direção dirigida.');
  }
  function setPointLook(change, live = false) {
    if (saving || stale || !isCameraTarget(target.value) || selected < 0 || !draft[selected]) return;
    // Height is position and works with either mode; the local look only exists when the camera looks along the route.
    if (aim.mode !== 'path' && ('lookYaw' in change || 'lookPitch' in change)) return;
    const before = live ? (sliderBefore ??= snapshot()) : snapshot();
    Object.assign(draft[selected], change);
    if (live) { emitPreview(); drawOverlay(); buttons(); return; }
    commit(before, pointText(change));
  }
  const pointText = change => 'heightOffset' in change && !('lookYaw' in change)
    ? `Altura Y do ponto C${selected + 1}: ${metresLabel(draft[selected].heightOffset)}. Confira a passagem em Cena.`
    : `Direção do ponto C${selected + 1} ajustada.`;
  function setView(next) {
    if (saving || next === view) return;
    view = next;
    if (view === 'plan') { canvas.hidden = false; if (resize()) renderMap(); }
    else canvas.hidden = true;
    onView(view, storageKey(target.value));
    message(view === 'scene' ? 'Ensaio na cena: reproduza ou percorra o tempo. Nada é salvo antes de Aplicar.' : 'Planta: ajuste pontos e alças.');
    emitPreview(); buttons();
  }
  function finishPointer(e, cancelled = false) {
    if (!gesture || e.pointerId !== gesture.id) return;
    const current = gesture;
    if (cancelled) { restore(current.snapshot); raw = []; }
    else if (current.mode === 'stroke') {
      const last = world(local(e));
      if (squaredDistance(last, raw.at(-1)) >= metres() ** 2) raw.push(last);
      if (shape === 'bezier') {
        const fresh = strokeKeys(raw, metres(), 3).slice(current.appendFrom);
        if (fresh.length) draft = appendCurve(current.before, fresh);
        selected = -1;
      } else {
        const fresh = strokeKeys(raw, metres()).slice(current.appendFrom);
        draft = [...current.before, ...fresh.map(point => node(point))];
      }
      raw = [];
    }
    gesture = undefined;
    if (canvas.hasPointerCapture(e.pointerId)) canvas.releasePointerCapture(e.pointerId);
    if (!cancelled && current.mode !== 'pan') commit(current.snapshot);
    else { buttons(); drawOverlay(); }
    if (!cancelled && current.mode === 'vertex' && isCameraTarget(target.value) && sameState(current.before.length ? current.before : adopted?.state.draft, draft)) {
      message(`Ponto de câmera C${current.index + 1} selecionado. Ajuste ${aim.mode === 'path' ? 'giro, inclinação e ' : ''}altura Y abaixo.`);
    } else if (!cancelled && current.mode !== 'pan') message(draft.length < 2
      ? 'Marque o próximo ponto ou arraste para traçar.'
      : shape === 'bezier' ? 'Curva pronta. Arraste pontos ou alças para ajustar, escolha Suave ou Canto e aplique.'
        : 'Trajetória pronta. Arraste um ponto para ajustar ou aplique ao plano.');
  }

  listen(toggle, 'click', () => active ? end() : start());
  listen(shapeLinear, 'click', () => setShape('linear'));
  listen(shapeBezier, 'click', () => setShape('bezier'));
  listen(nodeSmooth, 'click', () => setMode('smooth'));
  listen(nodeCorner, 'click', () => setMode('corner'));
  listen(handButton, 'click', () => setHand(!hand));
  listen(centerButton, 'click', () => { if (!saving && view === 'plan') center(); });
  listen(viewPlan, 'click', () => setView('plan'));
  listen(viewScene, 'click', () => setView('scene'));
  listen(undoButton, 'click', () => step(undoStack, redoStack, 'Desfeito.'));
  listen(redoButton, 'click', () => step(redoStack, undoStack, 'Refeito.'));
  listen(aimKeep, 'click', () => setAim({ mode: 'keep', yaw: 0, pitch: 0 }));
  listen(aimPath, 'click', () => setAim({ mode: 'path' }));
  for (const [input, field] of [[aimYaw, 'yaw'], [aimPitch, 'pitch']]) {
    listen(input, 'input', () => setAim({ [field]: Number(input.value) }, true));
    listen(input, 'change', () => {
      const before = sliderBefore ?? snapshot();
      sliderBefore = undefined;
      commit(before, 'Olhar ajustado.');
    });
  }
  // Dragging a slider previews live; releasing it is one undo step. The Y number field commits on change.
  for (const [input, field] of [[pointYaw, 'lookYaw'], [pointPitch, 'lookPitch'], [pointHeight, 'heightOffset']]) {
    listen(input, 'input', () => setPointLook({ [field]: Number(input.value) }, true));
    listen(input, 'change', () => {
      if (sliderBefore === undefined) return;
      const before = sliderBefore;
      sliderBefore = undefined;
      commit(before, pointText({ [field]: true }));
    });
  }
  listen(pointHeightNumber, 'change', () => {
    const value = Number(pointHeightNumber.value);
    // An emptied field is not "zero": it goes back to the marker's value.
    if (!pointHeightNumber.value.trim() || !Number.isFinite(value)) {
      const item = selected >= 0 ? draft[selected] : undefined;
      pointHeightNumber.value = String(Math.round((item?.heightOffset ?? 0) * 100) / 100);
      return;
    }
    setPointLook({ heightOffset: Math.max(-500, Math.min(500, value)) });
  });
  // Nivelar touches only the look; the height correction stays (it is often what makes the shot pass a door).
  listen(pointLevel, 'click', () => setPointLook({ lookYaw: 0, lookPitch: 0 }));
  listen(pointGround, 'click', () => setPointLook({ heightOffset: 0 }));
  listen(target, 'change', () => {
    onPreview({ key: storageKey(previousTarget), path: null, clear: false });
    draft = []; raw = []; gesture = undefined; selected = -1; restartOrigin(); loadSaved(); loaded = undefined;
    undoStack = []; redoStack = [];
    previousTarget = target.value;
    onView(view, storageKey(target.value));
    fit(); renderMap(); emitPreview(); buttons();
    message('Trace a trajetória deste alvo ou ajuste um ponto do percurso.');
  });
  function restartDraft(text) {
    const before = snapshot();
    draft = []; raw = []; gesture = undefined; selected = -1; restartOrigin(); aim = { ...saved.aim }; dirtyAim = false;
    loaded = undefined;
    commit(before, text);
  }
  listen(reset, 'click', () => restartDraft('Trace outra trajetória na planta. Desfazer traz o traçado de volta.'));
  listen(cancelButton, 'click', end);
  listen(apply, 'click', async () => {
    if (!active || saving || stale || !(draft.length >= 2 || pristine())) return;
    saving = true; const started = session; buttons(); message('Aplicando a trajetória…');
    try {
      if (pristine()) {
        // Going back to a saved trajectory republishes exactly what was stored.
        // An initial trajectory (or "no drawn route") resets from the history; a saved one restores from the library.
        const back = loaded.entry.reset
          ? { reset: loaded.entry.reset, initialRevision: loaded.entry.reset === 'initial' ? loaded.entry.revision : null }
          : { restore: loaded.entry.id, libraryVersion: loaded.entry.library_version };
        await onApply(target.value, null, back, origin, preview);
        if (started === session) end();
        return;
      }
      const points = draft.map(item => copyPoint(item.p));
      const curve = shape === 'bezier' ? {
        interpolation: 'bezier',
        handles: draft.map((item, index) => ({
          handle_in: index ? copyPoint(item.in) : null,
          handle_out: index < draft.length - 1 ? copyPoint(item.out) : null,
          node_mode: item.mode,
        })),
      } : { interpolation: 'linear' };
      if (isCameraTarget(target.value)) {
        // One cue per point, in the same order. Keeping the direction, only the height travels (as in the preview).
        const looking = aim.mode === 'path';
        const cues = draft.map(item => ({ look_yaw: looking ? item.lookYaw ?? 0 : 0, look_pitch: looking ? item.lookPitch ?? 0 : 0,
          height_offset: item.heightOffset ?? 0 }));
        Object.assign(curve, looking ? { aim: 'path', aim_yaw: aim.yaw, aim_pitch: aim.pitch } : { aim: 'keep' },
          cues.some(cue => cue.look_yaw || cue.look_pitch || cue.height_offset) ? { looks: cues } : {});
      }
      // The stored path must be the rehearsed one: the same nodes, shape and look the preview played.
      await onApply(target.value, points, curve, origin, preview);
      if (started === session) end();
    } catch (error) {
      if (started === session) { saving = false; buttons(); message(error.message || 'Não foi possível aplicar a trajetória.', true); }
    }
  });
  listen(canvas, 'pointerdown', e => {
    if (!active || saving || gesture || !e.isPrimary || ![0, 2].includes(e.button)) return;
    e.preventDefault();
    const p = local(e);
    const dragMap = hand || spaceHeld || e.shiftKey || e.button === 2;
    const before = cloneNodes(draft);
    const state = snapshot();
    const nodes = dragMap ? [] : editableNodes();
    const found = dragMap ? undefined : hit(p, nodes);
    if (found) {
      if (!before.length) adopted = { state: { draft: cloneNodes(nodes), shape, aim: { ...aim } }, shape: state.shape };
      draft = nodes;
      selected = found.index;
      gesture = { id: e.pointerId, mode: found.kind, index: found.index, side: found.side, before, snapshot: state, cursor: p };
    } else if (dragMap) {
      gesture = { id: e.pointerId, mode: 'pan', before, snapshot: state, cursor: p };
      canvas.dataset.panning = 'true';
    } else {
      // A new stroke starts from the current end, so drawing continues the path.
      draft = nodes;
      raw = draft.length ? [draft.at(-1).p, world(p)] : [world(p)];
      gesture = { id: e.pointerId, mode: 'stroke', before: cloneNodes(draft), snapshot: state, appendFrom: draft.length ? 1 : 0, cursor: p };
    }
    canvas.setPointerCapture(e.pointerId);
    drawOverlay(); buttons();
  });
  listen(canvas, 'pointermove', e => {
    if (!gesture || gesture.id !== e.pointerId) return;
    const p = local(e);
    if (gesture.mode === 'pan') {
      map.x -= (p[0] - gesture.cursor[0]) * metres(); map.y += (p[1] - gesture.cursor[1]) * metres();
      gesture.cursor = p; renderMap(); return;
    }
    if (gesture.mode === 'vertex') { moveAnchor(draft[gesture.index], world(p)); emitPreview(); }
    else if (gesture.mode === 'handle') { moveHandle(draft[gesture.index], gesture.side, world(p)); emitPreview(); }
    else {
      const point = world(p);
      if (squaredDistance(point, raw.at(-1)) >= (metres() * 2) ** 2) raw.push(point);
      if (raw.length >= 2048) raw = strokeKeys(raw, metres());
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
    if (!active || saving) return;
    if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); end(); toggle.focus(); return; }
    const key = e.key.toLowerCase();
    // Never take a shortcut from someone typing (chat box, card text, project name...).
    const typing = e.target?.closest?.('textarea,select,[contenteditable=""],[contenteditable="true"]')
      || (e.target?.tagName === 'INPUT' && !['range', 'button', 'checkbox', 'radio'].includes(e.target.type));
    if (typing) return;
    const plain = !e.metaKey && !e.ctrlKey && !e.altKey;
    if (plain && view === 'plan' && key === 'h' && !e.repeat) { e.preventDefault(); setHand(!hand); return; }
    // Space held is a temporary hand, unless a button has focus (where Space means click).
    if (plain && view === 'plan' && e.code === 'Space' && !e.target?.closest?.('button,input')) {
      e.preventDefault();
      if (!spaceHeld) { spaceHeld = true; buttons(); }
      return;
    }
    if (!(e.metaKey || e.ctrlKey) || e.altKey || (key !== 'z' && key !== 'y')) return;
    e.preventDefault(); e.stopPropagation();
    if (key === 'y' || e.shiftKey) step(redoStack, undoStack, 'Refeito.');
    else step(undoStack, redoStack, 'Desfeito.');
  }, { capture: true });
  listen(document, 'keyup', e => {
    if (e.code === 'Space' && spaceHeld) { spaceHeld = false; buttons(); }
  }, { capture: true });
  listen(window, 'blur', () => { if (spaceHeld) { spaceHeld = false; buttons(); } });
  let previousTarget = target.value;
  const observer = new ResizeObserver(() => { if (resize()) renderMap(); });
  observer.observe(stage);
  refresh();
  return { refresh, cancel: end, get active() { return active; },
    get state() { return { shape, draft: cloneNodes(draft), selected, saved, origin, stale, view, aim: { ...aim }, preview,
      undo: undoStack.length, redo: redoStack.length, hand, frame: { x: map.x, y: map.y, height: map.height },
      markers: isCameraTarget(target.value) ? (draft.length ? draft : saved.nodes).map((item, index) => markerLabel(item, index, aim.mode)) : [] }; },
    frameChanged() { if (active && view === 'plan' && preview) drawOverlay(); },
    get loadedId() { return loaded?.entry.id; },
    get target() { return target.value; },
    get pristine() { return pristine(); },
    // What "Salvar trajeto" stores: the untouched loaded entry, the rehearsed draft, or the scene's own route
    // (including no route at all for an authored movement) when nothing is being drawn.
    currentForSave() {
      if (!active || stale) return null;
      if (pristine()) return { target: target.value, path: loaded.entry.path ? structuredClone(loaded.entry.path) : null, source: 'ensaio' };
      if (untouched() || !draft.length) return { target: target.value, fromScene: true, source: 'aplicado' };
      if (draft.length >= 2 && preview) return { target: target.value, path: structuredClone(preview), source: 'rascunho' };
      if (!draft.length) return { target: target.value, fromScene: true, source: 'aplicado' };
      return null;
    },
    // Loads a saved trajectory as the draft, without publishing. The library checked it fits the current scene.
    loadEntry(entry) {
      if (!active || saving || gesture) return 'O editor está ocupado.';
      if (stale) return 'A cena mudou enquanto você desenhava. Use Redesenhar antes de carregar um trajeto.';
      if (![...target.options].some(option => option.value === entry.target)) return 'O alvo deste trajeto não existe nesta cena.';
      if (target.value !== entry.target) {
        onPreview({ key: storageKey(target.value), path: null, clear: false });
        target.value = entry.target; previousTarget = entry.target;
        undoStack = []; redoStack = []; draft = []; raw = []; selected = -1; loadSaved();
        onView(view, storageKey(target.value));
        fit();
      }
      const before = snapshot();
      restartOrigin();
      shape = entry.path?.interpolation === 'bezier' ? 'bezier' : 'linear';
      draft = entry.path ? pathToNodes(entry.path) : [];
      aim = aimOf(entry.path); dirtyAim = false; selected = -1;
      loaded = { entry: structuredClone(entry), state: routeSnapshot() };
      if (!sameState(before, loaded.state)) { undoStack.push(before); redoStack = []; }
      renderMap();
      changed(entry.reset === 'initial'
        ? 'Trajetória inicial em ensaio: o primeiro traço deste alvo. Nada foi publicado: confira em Cena e use Aplicar para voltar a ela.'
        : entry.reset === 'authored'
          ? 'Movimento original em ensaio, sem traço desenhado. Nada foi publicado: Aplicar remove o percurso atual deste alvo.'
          : entry.path ? `“${entry.name}” carregado para ensaio. Nada foi publicado: confira em Cena e use Aplicar para voltar a ele.`
            : `“${entry.name}” é o movimento autoral, sem percurso desenhado. Aplicar remove o percurso atual deste alvo.`);
      return null;
    },
    fresh() {
      if (!active || saving || gesture) return;
      restartDraft('Novo trajeto: trace uma alternativa. Os trajetos salvos continuam na lista; Desfazer volta ao anterior.');
    },
    redraw() { if (resize()) renderMap(); },
    dispose() { end(); observer.disconnect(); events.abort(); cancelAnimationFrame(paintId); } };
}
