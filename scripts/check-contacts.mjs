// Contact check: which scene objects pass through each other, and when.
// The engine is kinematic (keyframes and drawn paths), so nothing stops two objects from overlapping.
// This script runs the same web/scene.js used by the panel and the exporter, frame by frame, and
// compares oriented boxes (OBB) of the objects. Output is JSON on stdout.
import { build } from 'esbuild';
import { mkdtemp, readFile, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { parseArgs } from 'node:util';

const root = fileURLToPath(new URL('../', import.meta.url));
const SKIP = new Set(['ground', 'water']);

async function engine() {
  const result = await build({
    stdin: {
      contents: [
        "export * as THREE from 'three';",
        "export { OBB } from 'three/addons/math/OBB.js';",
        "export { buildScene } from './web/scene.js';",
        "export { preloadRiders } from './web/rider.js';",
      ].join('\n'),
      resolveDir: root, sourcefile: 'contacts-entry.js', loader: 'js',
    },
    bundle: true, write: false, platform: 'node', format: 'esm', target: 'node22',
    loader: { '.glb': 'binary' }, logLevel: 'silent',
  });
  const folder = await mkdtemp(join(tmpdir(), 'low-poly-contacts-'));
  const file = join(folder, 'engine.mjs');
  await writeFile(file, result.outputFiles[0].text);
  try {
    return await import(pathToFileURL(file).href);
  } finally {
    await rm(folder, { recursive: true, force: true });
  }
}

function localBox(THREE, node) {
  node.updateMatrixWorld(true);
  const inverse = node.matrixWorld.clone().invert();
  const box = new THREE.Box3();
  const relative = new THREE.Matrix4();
  node.traverse((mesh) => {
    if (!mesh.isMesh || !mesh.geometry) return;
    // Skinned figures (Body-kun) must be measured in their posed shape, not the bind pose.
    let bounds;
    if (mesh.isSkinnedMesh) {
      mesh.computeBoundingBox();
      bounds = mesh.boundingBox;
    } else {
      if (!mesh.geometry.boundingBox) mesh.geometry.computeBoundingBox();
      bounds = mesh.geometry.boundingBox;
    }
    relative.multiplyMatrices(inverse, mesh.matrixWorld);
    box.union(bounds.clone().applyMatrix4(relative));
  });
  return box;
}

// OBB.applyMatrix4 adds only the translation to the box centre. A local box whose centre is not the
// origin (most objects: wheels on the ground, meshes drawn away from their pivot) must have its centre
// transformed as a point, and the half sizes scaled per axis. pad adds clearance in metres on every axis.
function worldObb(THREE, OBB, box, matrix, pad = 0) {
  const obb = new OBB();
  box.getCenter(obb.center).applyMatrix4(matrix);
  box.getSize(obb.halfSize).multiplyScalar(0.5);
  const axes = [new THREE.Vector3(), new THREE.Vector3(), new THREE.Vector3()];
  matrix.extractBasis(...axes);
  const scales = axes.map((axis) => axis.length() || 1);
  axes.forEach((axis, index) => axis.divideScalar(scales[index]));
  obb.rotation.set(axes[0].x, axes[1].x, axes[2].x, axes[0].y, axes[1].y, axes[2].y, axes[0].z, axes[1].z, axes[2].z);
  obb.halfSize.set(obb.halfSize.x * scales[0] + pad, obb.halfSize.y * scales[1] + pad, obb.halfSize.z * scales[2] + pad);
  return obb;
}

function intervals(frames, fps) {
  const runs = [];
  for (const frame of frames) {
    const last = runs.at(-1);
    if (last && frame === last.end + 1) last.end = frame;
    else runs.push({ start: frame, end: frame });
  }
  return runs.map(({ start, end }) => ({
    start_frame: start, end_frame: end, frames: end - start + 1,
    start_seconds: +((start - 1) / fps).toFixed(3), end_seconds: +((end - 1) / fps).toFixed(3),
  }));
}

async function main() {
  const { values } = parseArgs({ options: { spec: { type: 'string' }, clearance: { type: 'string', default: '0' } } });
  if (!values.spec) throw new Error('Uso: node scripts/check-contacts.mjs --spec scene.json [--clearance 0.3]');
  const clearance = Math.max(0, Math.min(5, Number(values.clearance) || 0));
  const spec = JSON.parse(await readFile(values.spec, 'utf8'));
  const { THREE, OBB, buildScene, preloadRiders } = await engine();
  await preloadRiders(spec);
  const view = buildScene(spec);
  // Rendering updates bone matrices before drawing. The headless checker must do the same before skin bounds.
  const updatePose = () => {
    view.scene.updateMatrixWorld(true);
    view.scene.traverse(node => { if (node.isSkinnedMesh) node.skeleton.update(); });
  };
  const fps = spec.animation?.fps ?? 24;
  const frames = spec.animation?.frames ?? 1;
  const moving = new Set([
    ...(spec.objects ?? []).filter((o) => o.keyframes?.length).map((o) => o.id),
    ...Object.keys(spec.ground_paths ?? {}).filter((k) => !k.startsWith('camera')).map((k) => k.replace(/^object:/, '')),
    ...(spec.choreography?.tracks ?? []).filter(t=>!t.target.startsWith('camera')).map(t=>t.target.split(':')[1]),
  ]);
  view.draw(1);
  updatePose();
  const items = (spec.objects ?? []).filter((o) => !SKIP.has(o.kind)).map((entry) => {
    const node = view.scene.children.find((child) => child.name === entry.id);
    if (!node) return null;
    const box = localBox(THREE, node);
    if (box.isEmpty()) return null;
    return { id: entry.id, kind: entry.kind, node, box, articulated: Boolean(entry.articulations?.length), moving: moving.has(entry.id) };
  }).filter(Boolean);
  const pairs = [];
  for (let i = 0; i < items.length; i++) {
    for (let j = i + 1; j < items.length; j++) {
      if (items[i].moving || items[j].moving) pairs.push([items[i], items[j], [], [], { volume: 0, frame: 0 }]);
    }
  }
  const worldBox = new THREE.Box3();
  const otherBox = new THREE.Box3();
  const size = new THREE.Vector3();
  for (let frame = 1; frame <= frames; frame++) {
    view.draw(frame);
    updatePose();
    const obb = new Map();
    for (const item of items) {
      item.node.updateMatrixWorld(true);
      if (item.kind === 'actor' || item.kind === 'motorcycle' || item.articulated) item.box = localBox(THREE, item.node);
      obb.set(item.id, {
        solid: worldObb(THREE, OBB, item.box, item.node.matrixWorld),
        near: clearance ? worldObb(THREE, OBB, item.box, item.node.matrixWorld, clearance / 2) : null,
      });
    }
    for (const pair of pairs) {
      const [a, b, contact, near, worst] = pair;
      const A = obb.get(a.id), B = obb.get(b.id);
      // Both are bounding volumes, so a real overlap needs both to overlap: the oriented box is tight along
      // the object's axes, the world box (posed meshes) is tight along X/Y/Z. Either one alone over-reports.
      const solid = A.solid.intersectsOBB(B.solid)
        && worldBox.setFromObject(a.node).intersectsBox(otherBox.setFromObject(b.node));
      if (solid) {
        contact.push(frame);
        worldBox.intersect(otherBox).getSize(size);
        const volume = size.x * size.y * size.z;
        if (volume > worst.volume) Object.assign(worst, { volume, frame, depth: [size.x, size.z].map((v) => +v.toFixed(2)) });
      } else if (A.near && A.near.intersectsOBB(B.near)) {
        near.push(frame);
      }
    }
  }
  const report = { fps, frames, clearance, checked: items.map((item) => item.id), contacts: [], near_misses: [] };
  for (const [a, b, contact, near, worst] of pairs) {
    for (const run of intervals(contact, fps)) {
      const inside = worst.frame >= run.start_frame && worst.frame <= run.end_frame;
      report.contacts.push({ a: a.id, b: b.id, ...run,
        ...(inside ? { worst_frame: worst.frame, worst_seconds: +((worst.frame - 1) / fps).toFixed(3), overlap_m: worst.depth } : {}) });
    }
    for (const run of intervals(near, fps)) report.near_misses.push({ a: a.id, b: b.id, ...run });
  }
  report.contacts.sort((x, y) => x.start_frame - y.start_frame);
  report.near_misses.sort((x, y) => x.start_frame - y.start_frame);
  process.stdout.write(JSON.stringify(report));
}

main().catch((error) => {
  console.error(error.message);
  process.exitCode = 1;
});
