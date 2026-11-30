import { App } from '@modelcontextprotocol/ext-apps';
import { createScene } from './scene.js';
import { preloadRiders } from './rider.js';
import { setUniversalAssetProvider } from './universal-characters.js';
import { setLibraryVehicleProvider } from './library-vehicles.js';
import { attachEmptyMonitor } from './empty-monitor.js';
import { attachPathEditor } from './path-editor.js';
import { attachPathLibrary } from './path-library.js';
import { attachProjectPicker } from './project-picker.js';
import { attachAppearanceControls } from './appearance-controls.js';
import { attachCameraCards } from './camera-cards.js';
import { attachChoreographyControls } from './choreography-controls.js';
import { attachDepthControls } from './depth-controls.js';
import { version } from '../package.json';

const app = new App({ name: 'Low Poly Director', version });
const panel = Object.fromEntries(
  [...document.querySelectorAll('[id]')].map((element) => [element.id, element]),
);
const mimeTypes = new Set(['image/png', 'image/jpeg', 'image/webp']);
const maxBytes = 5 * 1024 * 1024;
const contextReferences = new Map();
const thumbnails = new Map();

let project;
let followScene;
let sceneId;
let revision;
let failedRevision;
let canvas;
let viewer;
let sceneSpec;
let frames = 1;
let fps = 24;
let currentFrame = 1;
let playback;
let connected = false;
let stopped = false;
let pollTimer;
let readingFiles = false;
let manuallySwitched = false;
let references = [];
let scope = 0;
let renderRequest = 0;
let loadingRevision;
let exporting = false;
let pathEditing = false;
// The path editor's local rehearsal: a draft route shown in the viewer, never published before Aplicar.
let rehearsal = { key: undefined, path: null, clear: false, view: 'plan', swapped: false };
let exportedVideo;
let exportedPrompt;
const projectPicker = attachProjectPicker({
  panel, currentProject: () => project,
  call: async (name, args) => structured(await callTool(name, args, 30000)),
  async onOpen(name, location) {
    manuallySwitched = true;
    setProject(name, undefined);
    projectPicker.update(location);
    await applyState(structured(await callTool('get_low_poly_director_state', { project: name, panel_format: true })));
    notifyDirectionContext();
  },
  onChange: updateControls,
});
const appearanceControls = attachAppearanceControls({
  panel, context: () => ({ project, scene_id: sceneId, base_revision: revision }),
  call: async (name, args) => structured(await callTool(name, name === 'set_low_poly_appearance' ? { ...args, panel_format: true } : args, 120000)),
  async onResult(result) {
    await applyState(result);
    notifyDirectionContext();
  },
});
const cameraCards = attachCameraCards({
  panel, context: () => ({ project, scene_id: sceneId, revision, frames, fps }),
  call: async (name, args) => structured(await callTool(name, args, 30000)),
  seek: (seconds) => seekFrame(1 + seconds * fps),
  onChange: () => notifyDirectionContext(),
});
const choreographyControls = attachChoreographyControls({
  panel, context: () => ({ project, scene_id: sceneId, revision, fps, pathEditing }),
  call: async (name, args) => structured(await callTool(name, args, 120000)),
  seek: (frame) => seekFrame(frame),
});
const depthControls = attachDepthControls({
  panel, context: () => ({ project, scene_id: sceneId, revision, pathEditing, exporting }),
  getViewer: () => viewer,
  call: async (name, args) => structured(await callTool(name, args, 1200000)),
  canDownload: () => Boolean(app.getHostCapabilities()?.downloadFile),
  async download(file) {
    const result = await app.downloadFile({ contents: [{ type: 'resource_link', ...file }] }, { timeout: 60000 });
    if (result.isError) throw new Error('O download foi cancelado ou recusado.');
  },
  onBusy: () => updateControls(),
});
const releaseArtwork = attachEmptyMonitor(panel['empty-art']);
const pathEditor = attachPathEditor({
  stage: panel.stage, getViewer: () => viewer, getScene: () => sceneSpec, getRevision: () => revision,
  getFrame: () => currentFrame,
  onStart() {
    pause();
    pathEditing = true;
    for (const region of document.querySelectorAll('.transport,#guide-toggle')) region.inert = true;
    updateControls();
  },
  onExit() {
    endRehearsal();
    pathEditing = false;
    for (const region of document.querySelectorAll('.transport,#guide-toggle')) region.inert = false;
    updateControls();
    draw(currentFrame);
  },
  onPreview({ key, path, clear = false }) {
    if (rehearsal.key && rehearsal.key !== key) showPublishedRoute(rehearsal.key);
    rehearsal.key = key;
    rehearsal.path = path;
    rehearsal.clear = clear;
    applyRehearsal();
    pathLibrary?.render();
  },
  onView(mode, key) {
    rehearsal.view = mode;
    if (rehearsal.key && rehearsal.key !== key) showPublishedRoute(rehearsal.key);
    rehearsal.key = key;
    // Plan: the canvas shows the map, so the transport rests. Scene: play and scrub the draft through the camera.
    if (mode === 'plan') pause();
    panel.transport.inert = mode === 'plan';
    const through = mode === 'scene' ? rehearsalSpec(key) : null;
    if (through) { swapViewer(through); rehearsal.swapped = true; }
    else if (rehearsal.swapped) { swapViewer(sceneSpec); rehearsal.swapped = false; }
    applyRehearsal();
    updateControls();
  },
  async onApply(target, points, curve, baseRevision, rehearsed) {
    const currentScope = scope;
    // The editor sends the revision the drawing started on; the backend refuses it if the scene moved on.
    if (!baseRevision) throw new Error('A revisão de origem do traçado é desconhecida. Redesenhe sobre a cena atual.');
    if (curve?.reset) {
      const reset = structured(await callTool('reset_low_poly_trajectory', {
        project, scene_id: sceneId, target, base_revision: baseRevision, to: curve.reset,
        ...(curve.initialRevision ? { expected_initial_revision: curve.initialRevision } : {}),
      }, 120000));
      if (!reset?.revision) throw new Error('A volta à trajetória inicial não foi confirmada.');
      lastApplied = { key: rehearsal.key, rehearsed, stored: reset.scene?.ground_paths?.[rehearsal.key] ?? null };
      if (scope !== currentScope || stopped || sceneId !== reset.scene_id) return;
      await applyState(reset);
      notifyDirectionContext({ target, revision: reset.revision, reset: curve.reset });
      return;
    }
    if (curve?.restore) {
      const restored = structured(await callTool('restore_low_poly_trajectory', {
        project, scene_id: sceneId, entry_id: curve.restore, base_revision: baseRevision,
        ...(curve.libraryVersion == null ? {} : { expected_library_version: curve.libraryVersion }),
      }, 120000));
      if (!restored?.revision) throw new Error('A volta ao trajeto salvo não foi confirmada.');
      lastApplied = { key: rehearsal.key, rehearsed, stored: restored.scene?.ground_paths?.[rehearsal.key] ?? null };
      if (scope !== currentScope || stopped || sceneId !== restored.scene_id) return;
      await applyState(restored);
      notifyDirectionContext({ target, revision: restored.revision, restored: curve.restore });
      return;
    }
    const result = structured(await callTool('apply_low_poly_path', {
      project, scene_id: sceneId, base_revision: baseRevision, target, points,
      interpolation: curve?.interpolation ?? 'linear', ...(curve?.handles ? { handles: curve.handles } : {}),
      ...(curve?.looks ? { looks: curve.looks } : {}),
      ...(curve?.aim ? { aim: curve.aim, aim_yaw: curve.aim_yaw ?? 0, aim_pitch: curve.aim_pitch ?? 0 } : {}),
    }, 120000));
    lastApplied = { key: rehearsal.key, rehearsed, stored: result?.scene?.ground_paths?.[rehearsal.key] };
    if (!result?.revision) throw new Error('A gravação da trajetória não foi confirmada.');
    if (scope !== currentScope || stopped || sceneId !== result.scene_id) return;
    await applyState(result);
    notifyDirectionContext({ target, revision: result.revision, points: points.length, interpolation: curve?.interpolation ?? 'linear' });
  },
});
let lastApplied;

// Scene spec that looks through the camera being edited, when it is not the active one.
function rehearsalSpec(key) {
  if (!sceneSpec || !key || !(key === 'camera' || key.startsWith('camera:'))) return null;
  const active = sceneSpec.active_camera ? 'camera:' + sceneSpec.active_camera : 'camera';
  return key === active ? null : { ...sceneSpec, active_camera: key === 'camera' ? null : key.slice(7) };
}

function showPublishedRoute(key) {
  viewer?.setGroundPath(key, sceneSpec?.ground_paths?.[key] ?? null);
}

// Same evaluator and clock as the export: the draft path is set on the engine and the frame is redrawn.
function applyRehearsal() {
  if (!viewer || !sceneSpec || !rehearsal.key) return;
  viewer.setGroundPath(rehearsal.key, rehearsal.clear ? null : rehearsal.path ?? sceneSpec.ground_paths?.[rehearsal.key] ?? null);
  if (rehearsal.view === 'scene') draw(currentFrame);
  else {
    viewer.pose(currentFrame);
    pathEditor.redraw();
  }
}

// Cancel or Apply: the viewer goes back to the published scene (Apply then receives the new revision).
function endRehearsal() {
  if (rehearsal.swapped) swapViewer(sceneSpec);
  else if (rehearsal.key) showPublishedRoute(rehearsal.key);
  rehearsal = { key: undefined, path: null, clear: false, view: 'plan', swapped: false };
}

const pathLibrary = attachPathLibrary({
  panel, context: () => ({ project, scene_id: sceneId }), editor: pathEditor,
  call: async (name, args) => structured(await callTool(name, args, 30000)),
});
panel['path-toggle'].addEventListener('click', () => { if (pathEditor.active) void pathLibrary.refresh(true); else pathLibrary.render(); });

const secondsLabel = (seconds) => seconds.toLocaleString('pt-BR', { maximumFractionDigits: 2 }) + ' s';

// Keep the overlays within the actual camera image, including vertical formats and letterboxing.
function fitGuides() {
  const visibleCanvas = canvas?.getBoundingClientRect();
  const top = visibleCanvas ? Math.max(0, (panel.stage.clientHeight - visibleCanvas.height) / 2) : 0;
  const left = visibleCanvas ? Math.max(0, (panel.stage.clientWidth - visibleCanvas.width) / 2) : 0;
  panel.stage.style.setProperty('--guide-top', top + 'px');
  panel.stage.style.setProperty('--guide-left', left + 'px');
}
const sizeObserver = new ResizeObserver(fitGuides);
sizeObserver.observe(panel.stage);

function aspectLabel(width, height) {
  let a = width, b = height;
  while (b) [a, b] = [b, a % b];
  return (width / a) + ':' + (height / a);
}

function status(text, online = false) {
  if (panel.connection.textContent !== text) panel.connection.textContent = text;
  panel.connection.dataset.connected = String(online);
  choreographyControls.refresh(connected && online);
  depthControls.refresh(connected && online);
}

function message(element, text = '', error = false) {
  element.textContent = text;
  element.hidden = !text;
  element.dataset.error = String(error);
}

function updateControls() {
  panel.play.disabled = panel.scrubber.disabled = !viewer || frames <= 1;
  panel['step-back'].disabled = !viewer || currentFrame <= 1;
  panel['step-next'].disabled = !viewer || currentFrame >= frames;
  panel.scrubber.max = frames;
  panel.dropzone.disabled = !connected || !project || !projectPicker.ready || readingFiles;
  panel['export-mp4'].disabled = !connected || !viewer || !revision || exporting || pathEditing || depthControls.busy;
  appearanceControls.refresh(connected);
  cameraCards.setConnected(connected);
  choreographyControls.refresh(connected && panel.connection.dataset.connected === 'true');
  depthControls.refresh(connected && panel.connection.dataset.connected === 'true');
}

function resetExport() {
  exportedVideo = undefined;
  exportedPrompt = undefined;
  panel['export-result'].hidden = true;
  panel['download-mp4'].hidden = true;
  panel['download-prompt'].hidden = true;
  panel['export-contacts'].hidden = true;
  panel['export-location'].hidden = true;
  panel['export-location'].textContent = '';
}

async function exportMp4() {
  if (panel['export-mp4'].disabled) return;
  const selected = { project, scene_id: sceneId, revision, video: true };
  const currentScope = scope;
  exporting = true;
  resetExport();
  panel['export-result'].hidden = false;
  panel['export-result'].dataset.error = 'false';
  panel['export-status'].textContent = 'Gerando o vídeo da revisão ' + selected.revision.slice(0, 7) + '… Você pode continuar trabalhando.';
  panel['export-mp4'].textContent = 'Gerando MP4…';
  panel['export-mp4'].setAttribute('aria-busy', 'true');
  updateControls();
  try {
    const result = structured(await callTool('export_low_poly_scene', selected, 1200000));
    if (scope !== currentScope || stopped || sceneId !== selected.scene_id) return;
    if (!result?.artifacts?.video?.path) throw new Error('O arquivo MP4 não foi confirmado.');
    exportedVideo = result.download;
    exportedPrompt = result.prompt_download;
    const included = cameraCards.deck.cards.filter((card) => card.enabled).length;
    panel['export-status'].textContent = 'MP4 e prompt.txt prontos · revisão ' + selected.revision.slice(0, 7) +
      ' · ' + included + (included === 1 ? ' card de câmera' : ' cards de câmera');
    panel['export-location'].textContent = 'Salvos em ' + result.artifacts.video.path +
      (result.artifacts.prompt ? '  ·  ' + result.artifacts.prompt.path : '');
    panel['export-location'].hidden = false;
    panel['download-mp4'].hidden = !exportedVideo || !app.getHostCapabilities()?.downloadFile;
    panel['download-prompt'].hidden = !exportedPrompt || !app.getHostCapabilities()?.downloadFile;
    const contacts = result.contacts;
    panel['export-contacts'].hidden = !contacts || contacts.ok !== false;
    panel['export-contacts'].textContent = contacts?.ok === false
      ? 'Atenção: possíveis contatos entre objetos neste vídeo. Confira os quadros indicados. ' + contacts.summary.join(' ') : '';
  } catch (error) {
    if (scope !== currentScope || stopped || sceneId !== selected.scene_id) return;
    panel['export-result'].dataset.error = 'true';
    panel['export-status'].textContent = 'Não foi possível exportar o MP4. ' + error.message;
  } finally {
    exporting = false;
    panel['export-mp4'].textContent = 'Exportar MP4';
    panel['export-mp4'].setAttribute('aria-busy', 'false');
    updateControls();
  }
}

async function downloadPrompt() {
  if (!exportedPrompt || panel['download-prompt'].disabled) return;
  const file = exportedPrompt;
  panel['download-prompt'].disabled = true;
  try {
    const result = await app.downloadFile({ contents: [{ type: 'resource_link', ...file }] }, { timeout: 60000 });
    if (result.isError) throw new Error('O download foi cancelado ou recusado.');
  } catch (error) {
    panel['export-result'].dataset.error = 'true';
    panel['export-status'].textContent = error.message + ' O prompt.txt continua salvo no local indicado.';
  } finally {
    panel['download-prompt'].disabled = false;
  }
}

async function downloadMp4() {
  if (!exportedVideo || panel['download-mp4'].disabled) return;
  const currentScope = scope;
  const video = exportedVideo;
  panel['download-mp4'].disabled = true;
  panel['download-mp4'].textContent = 'Baixando…';
  panel['export-result'].dataset.error = 'false';
  try {
    const result = await app.downloadFile({ contents: [{ type: 'resource_link', ...video }] }, { timeout: 120000 });
    if (result.isError) throw new Error('O download foi cancelado ou recusado.');
    if (scope === currentScope && !stopped && video === exportedVideo) {
      panel['export-status'].textContent = 'MP4 pronto. Download solicitado.';
    }
  } catch (error) {
    if (scope === currentScope && !stopped && video === exportedVideo) {
      panel['export-result'].dataset.error = 'true';
      panel['export-status'].textContent = error.message + ' O MP4 continua salvo no local indicado.';
    }
  } finally {
    panel['download-mp4'].disabled = false;
    panel['download-mp4'].textContent = 'Baixar MP4';
  }
}

function timecode(frame) {
  const centiseconds = Math.floor((frame - 1) * 100 / fps);
  const pad = (number) => String(number).padStart(2, '0');
  return pad(Math.floor(centiseconds / 6000)) + ':' +
    pad(Math.floor(centiseconds / 100) % 60) + '.' + pad(centiseconds % 100);
}

function draw(frame) {
  currentFrame = Math.min(Math.max(frame, 1), frames);
  viewer?.draw(currentFrame);
  panel.scrubber.value = Math.floor(currentFrame);
  panel.timecode.value = timecode(currentFrame);
  const frameNumber = Math.floor(currentFrame);
  cameraCards.time((currentFrame - 1) / fps);
  if (pathEditing) pathEditor.frameChanged();
  panel['frame-value'].value = viewer ? String(frameNumber).padStart(String(frames).length, '0') + ' / ' + frames : '—';
  panel.scrubber.style.setProperty('--progress', (frames > 1 ? (frameNumber - 1) / (frames - 1) * 100 : 0) + '%');
  panel['step-back'].disabled = !viewer || frameNumber <= 1;
  panel['step-next'].disabled = !viewer || frameNumber >= frames;
  const lens = viewer ? Number(viewer.camera.getFocalLength().toFixed(1)).toLocaleString('pt-BR') + ' mm' : '—';
  if (panel['shot-lens'].textContent !== lens) panel['shot-lens'].textContent = lens;
  panel.scrubber.setAttribute('aria-valuetext', 'Quadro ' + Math.floor(currentFrame) + ' de ' + frames);
}

function pause() {
  cancelAnimationFrame(playback);
  playback = undefined;
  panel.play.dataset.playing = 'false';
  panel.play.setAttribute('aria-label', 'Reproduzir');
}

function play() {
  if (!viewer || frames <= 1) return;
  if (currentFrame === frames) draw(1);
  const from = currentFrame;
  const started = performance.now();
  panel.play.dataset.playing = 'true';
  panel.play.setAttribute('aria-label', 'Pausar');
  function tick(now) {
    draw(from + Math.max(0, now - started) * fps / 1000);
    if (currentFrame < frames) playback = requestAnimationFrame(tick);
    else pause();
  }
  playback = requestAnimationFrame(tick);
}

function releaseView() {
  pause();
  if (!viewer) return;
  const geometries = new Set();
  const materials = new Set();
  viewer.scene.traverse((object) => {
    if (object.geometry) geometries.add(object.geometry);
    if (Array.isArray(object.material)) object.material.forEach((material) => materials.add(material));
    else if (object.material) materials.add(object.material);
    object.shadow?.dispose();
  });
  for (const geometry of geometries) geometry.dispose();
  for (const material of materials) material.dispose();
  viewer.dispose();
  viewer.renderer.forceContextLoss();
  sizeObserver.unobserve(canvas);
  canvas.remove();
  viewer = undefined;
  canvas = undefined;
}

function mountViewer(spec) {
  const nextCanvas = document.createElement('canvas');
  nextCanvas.setAttribute('aria-label', 'Cena 3D ' + spec.name);
  const { width = 960, height = 540 } = spec;
  const scale = Math.min(1, 1280 / Math.max(width, height));
  const nextView = createScene(nextCanvas, { ...spec, width: Math.round(width * scale), height: Math.round(height * scale) });
  return { nextCanvas, nextView };
}

function swapViewer(spec) {
  if (!spec) return;
  const { nextCanvas, nextView } = mountViewer(spec);
  releaseView();
  canvas = nextCanvas;
  viewer = nextView;
  depthControls.apply();
  canvas.style.setProperty('--scene-ratio', String(viewer.width / viewer.height));
  panel.stage.insertBefore(canvas, panel['path-canvas']);
  sizeObserver.observe(canvas);
  draw(currentFrame);
  pathEditor.redraw();
}

function showScene(state) {
  const spec = state.scene;
  const sameScene = sceneId === state.scene_id;
  if (!sameScene) resetExport();
  const resume = sameScene && playback !== undefined;
  const seconds = sameScene ? (currentFrame - 1) / fps : 0;
  const { width = 960, height = 540 } = spec;
  const { nextCanvas, nextView } = mountViewer(spec);

  if (!sameScene && pathEditor.active) pathEditor.cancel();
  // A new revision ends any rehearsal view through another camera; the editor decides about its draft.
  rehearsal.swapped = false;
  releaseView();
  canvas = nextCanvas;
  viewer = nextView;
  sceneSpec = spec;
  frames = spec.animation?.frames ?? 1;
  fps = spec.animation?.fps ?? 24;
  canvas.style.setProperty('--scene-ratio', String(viewer.width / viewer.height));
  panel.stage.append(canvas);
  sizeObserver.observe(canvas);
  if (pathEditor.active && rehearsal.key) {
    if (rehearsal.view === 'scene' && rehearsalSpec(rehearsal.key)) { swapViewer(rehearsalSpec(rehearsal.key)); rehearsal.swapped = true; }
    applyRehearsal();
  }
  panel.stage.dataset.hasScene = 'true';
  panel.stage.dataset.empty = String(spec.preset === 'studio' && !spec.objects?.length && !spec.camera &&
    spec.lighting === 'clay' && !Object.values(spec.palette ?? {}).some(Boolean) && !spec.animation?.camera_orbit &&
    !spec.active_camera && !Object.keys(spec.ground_paths ?? {}).length);
  panel['empty-stage'].hidden = true;
  panel['stage-caption'].textContent = 'Palco vazio';
  const readableName = spec.name.replace(/[-_]+/g, ' ');
  panel['scene-label'].textContent = readableName.charAt(0).toLocaleUpperCase('pt-BR') + readableName.slice(1);
  panel['scene-label'].title = spec.name;
  panel['frame-rate'].textContent = fps + ' fps';
  panel.resolution.textContent = width + ' × ' + height;
  panel.aspect.textContent = aspectLabel(width, height);
  panel['shot-duration'].textContent = secondsLabel(frames / fps);
  const cameras = [{id:null, name:'Principal'}, ...(spec.cameras ?? [])];
  panel['camera-count'].textContent = cameras.length + (cameras.length === 1 ? ' câmera' : ' câmeras');
  panel['camera-list'].textContent = cameras.map(c => c.name + (c.id === (spec.active_camera ?? null) ? ' · ativa' : '')).join('  /  ');
  const lastTime = (frames - 1) / fps;
  panel['timeline-mid'].textContent = secondsLabel(lastTime / 2);
  panel['timeline-end'].textContent = secondsLabel(lastTime);
  panel.revision.value = 'rev ' + state.revision.slice(0, 7);
  panel.revision.title = state.revision;
  panel.revision.hidden = false;
  sceneId = state.scene_id;
  revision = state.revision;
  updateControls();
  draw(1 + seconds * fps);
  pathEditor.refresh();
  if (resume && currentFrame < frames) play();
}

function setProject(name, pinnedScene) {
  if (project === name && followScene === pinnedScene) return;
  if (pathEditor.active) pathEditor.cancel();
  project = name;
  projectPicker.reset();
  appearanceControls.reset();
  cameraCards.reset();
  choreographyControls.reset();
  depthControls.reset();
  pathLibrary.reset();
  followScene = pinnedScene;
  scope += 1;
  renderRequest += 1;
  loadingRevision = undefined;
  sceneId = revision = failedRevision = undefined;
  resetExport();
  releaseView();
  sceneSpec = undefined;
  pathEditor.refresh();
  panel['project-name'].textContent = 'Projeto ' + name;
  panel.project.hidden = false;
  panel['scene-label'].textContent = 'Prévia da cena';
  panel['scene-label'].removeAttribute('title');
  panel.stage.dataset.empty = 'true';
  panel.stage.dataset.hasScene = 'false';
  panel['stage-caption'].textContent = 'Aguardando uma cena';
  panel['camera-count'].textContent = 'Câmeras';
  panel['camera-list'].textContent = '—';
  panel['quality-review'].hidden = true;
  for (const id of ['frame-rate', 'resolution', 'aspect', 'shot-duration', 'timeline-mid', 'timeline-end']) {
    panel[id].textContent = '—';
  }
  panel.revision.hidden = true;
  panel['empty-stage'].hidden = false;
  references = [];
  thumbnails.clear();
  showReferences();
  frames = 1;
  fps = 24;
  draw(1);
  message(panel['upload-status']);
  message(panel['scene-error']);
  updateControls();
}

function structured(result) {
  if (result.structuredContent) return result.structuredContent;
  const block = result.content?.find((item) => item.type === 'text');
  try {
    return block ? JSON.parse(block.text) : undefined;
  } catch {
    return undefined;
  }
}

async function callTool(name, args, timeout = 10000) {
  const result = await app.callServerTool({ name, arguments: args }, { timeout });
  if (result.isError) {
    const detail = result.content?.find((item) => item.type === 'text')?.text;
    throw new Error(detail || 'A operação não pôde ser concluída.');
  }
  return result;
}

setUniversalAssetProvider(async name => {
  const result = structured(await callTool('get_low_poly_universal_asset', { name }, 60000));
  if (!result?.data_base64) throw new Error('Personagem universal indisponível: ' + name);
  const binary = atob(result.data_base64);
  const bytes = new Uint8Array(binary.length);
  for (let index = 0; index < binary.length; index++) bytes[index] = binary.charCodeAt(index);
  return bytes;
});

setLibraryVehicleProvider(async asset_id => {
  const result = structured(await callTool('get_low_poly_local_vehicle_asset', { asset_id }, 60000));
  if (!result?.data_base64) throw new Error('Veículo local indisponível: ' + asset_id);
  const binary = atob(result.data_base64);
  return Uint8Array.from(binary, character => character.charCodeAt(0));
});

async function applyState(state) {
  if (!state || state.project !== project) return;
  if (state.scene_gzip) {
    const initialScope = scope;
    const bytes = Uint8Array.from(atob(state.scene_gzip), c => c.charCodeAt(0));
    const decoded = new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip'));
    state = { ...state, scene: await new Response(decoded).json() };
    if (initialScope !== scope || stopped) return;
  }
  const review = state.visual_review;
  panel['quality-review'].hidden = !review;
  if (review) {
    const warning = review.warnings?.[0];
    panel['quality-review'].dataset.needsRefinement = String(review.status !== 'ready');
    panel['quality-review'].textContent = warning
      ? 'Revisão da cena · ' + warning
      : 'Revisão da cena · enquadramento e estrutura conferidos. Compare com as referências visuais.';
  }
  projectPicker.update(state.project_location);
  appearanceControls.update(state);
  cameraCards.update(state);
  choreographyControls.update(state);
  depthControls.update(state);
  pathLibrary.update(state);
  if (Array.isArray(state.references)) {
    const nextReferences = state.references;
    if (JSON.stringify(references) !== JSON.stringify(nextReferences)) {
      references = nextReferences;
      showReferences();
    }
  }
  if (!state.scene || !state.revision || state.revision === (failedRevision ?? revision) || state.revision === loadingRevision) return;
  if (followScene && followScene !== state.scene_id) return;
  const request = ++renderRequest;
  loadingRevision = state.revision;
  try {
    await preloadRiders(state.scene);
    if (stopped || request !== renderRequest) return;
    showScene(state);
    failedRevision = undefined;
    message(panel['scene-error']);
  } catch (error) {
    if (stopped || request !== renderRequest) return;
    failedRevision = state.revision;
    message(panel['scene-error'], 'Não foi possível visualizar esta revisão. ' + error.message, true);
  } finally {
    if (request === renderRequest) loadingRevision = undefined;
  }
}

async function poll() {
  if (stopped || !connected || !project) return;
  const currentScope = scope;
  const seenRevision = failedRevision ?? revision;
  const args = { project, panel_format: true };
  if (followScene) args.scene_id = followScene;
  if (seenRevision) args.after_revision = seenRevision;
  try {
    const state = structured(await callTool('get_low_poly_director_state', args));
    if (scope === currentScope && !stopped) {
      if ((failedRevision ?? revision) === seenRevision) await applyState(state);
      status('Ao vivo', true);
    }
  } catch {
    if (scope === currentScope && !stopped) status('Reconectando');
  }
  if (!stopped) pollTimer = setTimeout(poll, 1000);
}

function showReferences() {
  panel['reference-count'].hidden = panel['reference-list'].hidden = references.length === 0;
  panel['reference-count'].textContent = references.length;
  panel['reference-list'].replaceChildren(...references.map((reference) => {
    const row = document.createElement('li');
    const uri = thumbnails.get(reference.id);
    const label = document.createElement('button');
    label.type = 'button';
    label.textContent = (reference.kind === 'trajectory' ? 'Trajetória' : 'Ambiente') + ' · ' + reference.name;
    if (reference.notes) row.title = reference.notes;
    label.disabled = Boolean(uri);
    if (uri) {
      const preview = document.createElement('img');
      preview.alt = '';
      preview.src = uri;
      preview.loading = 'lazy';
      row.append(preview);
    } else {
      label.title = 'Ver miniatura';
      label.addEventListener('click', () => loadThumbnail(reference.id, label));
    }
    row.append(label);
    return row;
  }));
}

async function loadThumbnail(id, button) {
  const currentScope = scope;
  button.disabled = true;
  try {
    const result = await callTool('get_low_poly_reference', { project, reference_id: id });
    const image = result.content?.find((item) => item.type === 'image' && mimeTypes.has(item.mimeType));
    if (!image) throw new Error('A miniatura está indisponível.');
    if (scope === currentScope && !stopped) {
      thumbnails.set(id, 'data:' + image.mimeType + ';base64,' + image.data);
      showReferences();
    }
  } catch (error) {
    if (scope === currentScope && !stopped) message(panel['upload-status'], error.message, true);
    button.disabled = false;
  }
}

function readImage(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result.slice(reader.result.indexOf(',') + 1));
    reader.onerror = () => reject(new Error('Não foi possível ler ' + file.name + '.'));
    reader.readAsDataURL(file);
  });
}

function fileMime(file) {
  if (file.type) return file.type;
  const extension = file.name.split('.').pop().toLowerCase();
  return { png: 'image/png', jpg: 'image/jpeg', jpeg: 'image/jpeg', webp: 'image/webp' }[extension];
}

async function attachFiles(files) {
  if (panel.dropzone.disabled || !files.length) return;
  const currentScope = scope;
  const uploadProject = project;
  const kind = panel['reference-kind'].value;
  const notes = kind === 'trajectory' ? panel['reference-notes'].value.trim() : '';
  const referenceScene = kind === 'trajectory' ? sceneId : undefined;
  const uploaded = [];
  const errors = [];
  readingFiles = true;
  updateControls();
  message(panel['upload-status'], 'Anexando…');
  try {
    for (const file of files) {
      if (scope !== currentScope || stopped) break;
      const mime = fileMime(file);
      try {
        if (!mimeTypes.has(mime) || !file.size || file.size > maxBytes) {
          throw new Error('Escolha PNG, JPEG ou WebP de até 5 MB.');
        }
        const data = await readImage(file);
        if (scope !== currentScope || stopped) break;
        const result = await callTool('attach_low_poly_reference', {
          project: uploadProject, name: file.name, mime_type: mime, data_base64: data, kind, notes, scene_id: referenceScene,
        }, 30000);
        const reference = structured(result);
        if (!reference?.id) throw new Error('A referência não foi confirmada.');
        uploaded.push(reference);
        contextReferences.set(uploadProject + '/' + reference.id, {
          project: uploadProject, id: reference.id, name: reference.name, kind, notes, scene_id: referenceScene,
        });
        if (scope === currentScope && !stopped) {
          thumbnails.set(reference.id, 'data:' + mime + ';base64,' + data);
          references = [...references.filter((entry) => entry.id !== reference.id), reference];
          showReferences();
        }
      } catch (error) {
        errors.push(file.name + ' — ' + error.message);
      }
    }
    if (uploaded.length && !stopped) {
      if (scope === currentScope) notifyDirectionContext();
    }
    if (scope === currentScope && !stopped) {
      message(panel['upload-status'], [
        uploaded.length === 1 ? '1 referência anexada.' : uploaded.length ? uploaded.length + ' referências anexadas.' : '',
        ...errors,
      ].filter(Boolean).join(' '), errors.length > 0);
    }
  } finally {
    readingFiles = false;
    updateControls();
  }
}

function notifyDirectionContext(trajectory) {
  void app.updateModelContext({
    content: [{ type:'text', text:'Direção do painel. Leia referências com get_low_poly_reference, aparências Clay/Color com get_low_poly_appearance, câmeras e percursos com get_low_poly_trajectory e cards de movimento de câmera com get_camera_cards.' }],
    structuredContent: {project, project_folder:projectPicker.folder, appearance:appearanceControls.summary, scene_id:sceneId, revision, trajectory,
      camera_cards:cameraCards.deck.cards.map(({ id, text, start, end, enabled }) => ({ id, text, start, end, enabled })),
      references:[...contextReferences.values()].filter(ref => ref.project === project && (!ref.scene_id || ref.scene_id === sceneId))},
  }, {timeout:4000}).catch(() => {});
}

function togglePlay() {
  if (playback === undefined) play();
  else pause();
}

function seekFrame(frame) {
  if (!viewer) return;
  pause();
  draw(frame);
}

function expandMonitor(expanded) {
  document.body.classList.toggle('monitor-expanded', expanded);
  for (const outside of document.querySelectorAll('.masthead,.scene-heading,.sidebar,#project-form,.camera-cards')) {
    outside.inert = expanded;
  }
  const button = panel['display-mode'];
  button.setAttribute('aria-pressed', String(expanded));
  button.title = expanded ? 'Restaurar monitor (Esc)' : 'Ampliar monitor';
  button.setAttribute('aria-label', expanded ? 'Restaurar monitor' : 'Ampliar monitor');
  button.focus({ preventScroll: true });
}

panel['display-mode'].addEventListener('click', () => expandMonitor(!document.body.classList.contains('monitor-expanded')));
panel['guide-toggle'].addEventListener('click', () => {
  const guides = String(panel.stage.dataset.guides !== 'true');
  panel.stage.dataset.guides = guides;
  panel['guide-toggle'].setAttribute('aria-pressed', guides);
});
panel['step-back'].addEventListener('click', () => seekFrame(Math.floor(currentFrame) - 1));
panel['step-next'].addEventListener('click', () => seekFrame(Math.floor(currentFrame) + 1));
panel.preview.addEventListener('keydown', (event) => {
  if (pathEditor.active) return;
  if (event.key === 'Escape' && document.body.classList.contains('monitor-expanded')) {
    event.preventDefault();
    expandMonitor(false);
    return;
  }
  if (!viewer || event.target !== panel.preview || event.metaKey || event.ctrlKey || event.altKey) return;
  const destinations = { ArrowLeft: Math.floor(currentFrame) - 1, ArrowRight: Math.floor(currentFrame) + 1, Home: 1, End: frames };
  if (Object.hasOwn(destinations, event.key)) seekFrame(destinations[event.key]);
  else if (event.key === ' ') togglePlay();
  else return;
  event.preventDefault();
});
panel.play.addEventListener('click', togglePlay);
panel['export-mp4'].addEventListener('click', () => void exportMp4());
panel['download-mp4'].addEventListener('click', () => void downloadMp4());
panel['download-prompt'].addEventListener('click', () => void downloadPrompt());
panel.scrubber.addEventListener('input', () => {
  pause();
  draw(panel.scrubber.valueAsNumber);
});
panel.dropzone.addEventListener('click', () => panel['reference-input'].click());
panel['reference-kind'].addEventListener('change', () => {
  const trajectory = panel['reference-kind'].value === 'trajectory';
  panel['trajectory-notes'].hidden = !trajectory;
  panel.dropzone.querySelector('strong').textContent = trajectory ? 'Adicionar referência Trajetória' : 'Adicionar imagem';
});
panel['reference-input'].addEventListener('change', () => {
  const files = [...panel['reference-input'].files];
  panel['reference-input'].value = '';
  void attachFiles(files);
});
panel.dropzone.addEventListener('dragover', (event) => {
  if (!event.dataTransfer.types.includes('Files')) return;
  event.preventDefault();
  event.dataTransfer.dropEffect = panel.dropzone.disabled ? 'none' : 'copy';
  if (!panel.dropzone.disabled) panel.dropzone.dataset.dragging = 'true';
});
panel.dropzone.addEventListener('dragleave', (event) => {
  if (!panel.dropzone.contains(event.relatedTarget)) panel.dropzone.dataset.dragging = 'false';
});
panel.dropzone.addEventListener('drop', (event) => {
  event.preventDefault();
  panel.dropzone.dataset.dragging = 'false';
  void attachFiles([...event.dataTransfer.files]);
});

app.ontoolinput = ({ arguments: args }) => {
  if (manuallySwitched || !args) return;
  setProject(typeof args.project === 'string' ? args.project : 'default', args.scene_id ?? undefined);
};
app.ontoolresult = (result) => {
  const state = structured(result);
  if (!manuallySwitched && state?.project) {
    const pinned = Object.hasOwn(state, 'follow_scene_id') ? state.follow_scene_id ?? undefined : followScene;
    setProject(state.project, pinned);
  }
  void applyState(state);
};
app.onteardown = () => {
  stopped = true;
  clearTimeout(pollTimer);
  pathEditor.dispose();
  projectPicker.dispose();
  appearanceControls.dispose();
  choreographyControls.dispose();
  depthControls.dispose();
  releaseView();
  sizeObserver.disconnect();
  releaseArtwork();
  return {};
};

if (window.parent === window) {
  status('Abra pelo chat');
} else {
  app.connect().then(() => {
    connected = true;
    if (!project) setProject('default', undefined);
    updateControls();
    void poll();
  }).catch(() => status('Sem conexão'));
}
