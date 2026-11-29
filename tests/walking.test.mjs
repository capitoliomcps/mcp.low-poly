import assert from 'node:assert/strict';
import { test } from 'node:test';
import { mkdtemp, writeFile, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { pathToFileURL, fileURLToPath } from 'node:url';
import { build } from 'esbuild';
import { walkingPhase, walkingPose } from '../web/walking.js';

test('distance-driven walking alternates limbs and does not accumulate state', () => {
  const pose = walkingPose(.2, .1);
  assert.equal(pose.left, -pose.right);
  assert.ok(pose.leftKnee <= 0 && pose.rightKnee <= 0);
  assert.notDeepEqual(walkingPose(.2, .1), walkingPose(.2, .6));
  assert.deepEqual(walkingPose(.2, .1), pose);
  assert.deepEqual(walkingPose(10, .9, false), walkingPose(0, 0, false));
  assert.notEqual(walkingPhase('pedestre-001'), walkingPhase('pedestre-002'));
});

test('original Body-kuns walk independently; scrub, pauses, route removal and legacy standing are stable', async () => {
  const root = fileURLToPath(new URL('../', import.meta.url));
  const bundle = await build({ stdin: { contents: "export { buildScene } from './web/scene.js'; export { preloadRiders } from './web/rider.js';", resolveDir: root },
    bundle: true, write: false, platform: 'node', format: 'esm', loader: { '.glb': 'binary' }, logLevel: 'silent' });
  const folder = await mkdtemp(join(tmpdir(), 'low-poly-walking-'));
  try {
    const file = join(folder, 'engine.mjs');
    await writeFile(file, bundle.outputFiles[0].text);
    const { buildScene, preloadRiders } = await import(pathToFileURL(file).href);
    const spec = { preset: 'studio', animation: { frames: 97, fps: 24 }, objects: [
      { id: 'male', kind: 'actor', actor: { model: 'male' }, location: [0, 0, 0], keyframes: [
        { frame: 25, location: [1, 0, 0] }, { frame: 49, location: [1, 0, 0] }, { frame: 97, location: [3, 0, 0] }] },
      { id: 'female', kind: 'actor', actor: { model: 'female' }, location: [0, 3, 0], rotation_z: 180,
        keyframes: [{ frame: 97, location: [-2, 3, 0], rotation_z: 180 }] },
      { id: 'standing', kind: 'actor', actor: { model: 'male' }, location: [0, 6, 0] },
    ] };
    await preloadRiders(spec);
    const view = buildScene(spec);
    const body = id => view.scene.getObjectByName(id);
    const pose = id => {
      const result = [];
      body(id).traverse(node => { if (node.isBone) result.push(node.name, ...node.quaternion.toArray(), ...node.position.toArray()); });
      return result;
    };
    const still = pose('standing');
    const samples = new Map();
    for (const frame of [1, 7, 13, 37, 61, 85]) {
      view.draw(frame);
      samples.set(frame, [pose('male'), pose('female')]);
      assert.deepEqual(pose('standing'), still);
    }
    assert.equal(samples.get(1)[0].filter(v => typeof v === 'string').length, 63);
    assert.notDeepEqual(samples.get(7)[0], samples.get(13)[0]);
    view.draw(37); const stopped = pose('male');
    view.draw(40); assert.deepEqual(pose('male'), stopped, 'legs stop during an authored pause');
    for (const frame of [85, 7, 61, 1, 13, 37]) {
      view.draw(frame);
      assert.deepEqual([pose('male'), pose('female')], samples.get(frame), 'random scrub is exact');
    }
    view.setGroundPath('standing', { keyframes: [{ frame: 1, position: [0, 6] }, { frame: 97, position: [2, 6] }] });
    view.draw(19); assert.notDeepEqual(pose('standing'), still);
    view.setGroundPath('standing', null); view.draw(19); assert.deepEqual(pose('standing'), still);
    assert.deepEqual(body('standing').position.toArray(), [0, 0, -6]);
  } finally { await rm(folder, { recursive: true, force: true }); }
});
