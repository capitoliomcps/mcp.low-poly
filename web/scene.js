import * as THREE from 'three';
import { BokehPass } from 'three/addons/postprocessing/BokehPass.js';
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js';
import { OutputPass } from 'three/addons/postprocessing/OutputPass.js';
import { RenderPass } from 'three/addons/postprocessing/RenderPass.js';
import { buildCinematicCity, buildScaffolding } from './city.js';
import { buildRider, buildStandingActor, buildSeatedActor, buildAnimatedBodyKun } from './rider.js';
import { isUniversalModel } from './universal-characters.js';
import { buildLibraryVehicle } from './library-vehicles.js';
import { buildCar, buildHeavyVehicle, buildMotorcycle, MOTORCYCLE_MOUNTS } from './vehicles.js';
import { applyAppearance, neutralColor } from './appearance.js';
import { sampleGroundPath } from './ground-path.js';
import { walkingPhase } from './walking.js';
import { buildVegetation } from './vegetation.js';
import { createChoreography, installArticulations } from './choreography.js';
import { createDepthPass, createClayPreview } from './depth.js';

const TO_RADIANS = Math.PI / 180;
const DEFAULT_PALETTE = {
  terrain: '#98938a', foliage: '#626c61', accent: '#a75036', water: '#507481',
};

function vector([x, y, z]) {
  return new THREE.Vector3(x, z, -y);
}

function rotateObject(object, { pitch = 0, roll = 0, rotation_z = 0 }) {
  object.rotation.set(roll * TO_RADIANS, rotation_z * TO_RADIANS, pitch * TO_RADIANS, 'YZX');
}

function addMeshParts(parent, parts, fallbackColor) {
  for (const [partIndex, part] of parts.entries()) {
    const positions = [];
    const vertices = part.vertices.map(([x, y, z]) => [x, z, -y]);
    for (const face of part.faces) {
      for (let index = 1; index + 1 < face.length; index += 1) {
        positions.push(...vertices[face[0]], ...vertices[face[index]], ...vertices[face[index + 1]]);
      }
    }
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
    geometry.computeVertexNormals();
    const material = new THREE.MeshStandardMaterial({
      color: part.color ?? fallbackColor,
      roughness: part.roughness ?? 0.78,
      metalness: part.metalness ?? 0,
      emissive: part.emissive ?? '#000000',
      emissiveIntensity: part.emissive_strength ?? 0,
      flatShading: true,
      side: THREE.DoubleSide,
    });
    const mesh = new THREE.Mesh(geometry, material);
    mesh.userData.partIndex = partIndex;
    mesh.userData.depthRole = part.depth_role ?? 'surface';
    mesh.castShadow = mesh.receiveShadow = true;
    parent.add(mesh);
  }
}

function randomFor(seed) {
  let state = seed >>> 0;
  return () => {
    state = (Math.imul(1664525, state) + 1013904223) >>> 0;
    return state / 4294967296;
  };
}

function makeKit(palette) {
  const materials = new Map();
  const geometries = new Map();

  function add(parent, key, makeGeometry, color, location, castShadow = true) {
    if (!materials.has(color)) {
      materials.set(color, new THREE.MeshStandardMaterial({ color, flatShading: true }));
    }
    if (!geometries.has(key)) geometries.set(key, makeGeometry());
    const object = new THREE.Mesh(geometries.get(key), materials.get(color));
    object.position.copy(vector(location));
    object.castShadow = castShadow;
    object.receiveShadow = true;
    parent.add(object);
    return object;
  }

  function box(parent, color, location, [x, y, z], castShadow) {
    const object = add(parent, 'box', () => new THREE.BoxGeometry(), color, location, castShadow);
    object.scale.set(x, z, y);
    return object;
  }

  function taper(parent, color, location, top, bottom, height, sides = 8) {
    const key = ['taper', top, bottom, height, sides].join('/');
    return add(parent, key, () => new THREE.CylinderGeometry(top, bottom, height, sides), color, location);
  }

  function polyhedron(parent, color, location, [x, y, z], detail = 0) {
    const object = add(parent, 'icosahedron/' + detail, () => new THREE.IcosahedronGeometry(0.5, detail), color, location);
    object.scale.set(x, z, y);
    return object;
  }

  function tree(parent, color) {
    taper(parent, '#695748', [0, 0, 0.65], 0.11, 0.17, 1.3, 6);
    taper(parent, color ?? palette.foliage, [0, 0, 1.22], 0.06, 0.65, 1.1, 6);
    taper(parent, color ?? palette.foliage, [0, 0, 1.82], 0, 0.49, 1.25, 6);
  }

  function house(parent, color) {
    box(parent, color ?? '#cbb9a5', [0, 0, 0.69], [1.75, 1.48, 1.38]);
    add(parent, 'roof', () => {
      const shape = new THREE.Shape();
      shape.moveTo(-0.99, 0);
      shape.lineTo(0.99, 0);
      shape.lineTo(0, 0.74);
      shape.closePath();
      return new THREE.ExtrudeGeometry(shape, { depth: 1.66, bevelEnabled: false }).translate(0, 0, -0.83);
    }, palette.accent, [0, 0, 1.38]);
    box(parent, '#685f56', [0.23, -0.744, 0.35], [0.36, 0.045, 0.7]);
    box(parent, '#817d74', [-0.49, -0.75, 0.83], [0.35, 0.045, 0.35]);
    box(parent, '#9f8d7a', [-0.45, 0.3, 1.91], [0.18, 0.24, 0.55]);
  }

  const assets = {
    cube: (parent, color) => box(parent, color ?? palette.terrain, [0, 0, 0.5], [1, 1, 1]),
    sphere: (parent, color) => polyhedron(parent, color ?? palette.accent, [0, 0, 0.5], [1, 1, 1], 1),
    cylinder: (parent, color) => taper(parent, color ?? palette.terrain, [0, 0, 0.5], 0.5, 0.5, 1),
    cone: (parent, color) => taper(parent, color ?? palette.accent, [0, 0, 0.5], 0, 0.5, 1),
    rock: (parent, color) => polyhedron(parent, color ?? '#8a8174', [0, 0, 0.32], [1.24, 0.87, 0.74]),
    water: (parent, color) => box(parent, color ?? palette.water, [0, 0, -0.03], [1, 1, 0.06], false),
    ground: (parent, color) => box(parent, color ?? palette.terrain, [0, 0, -0.08], [1, 1, 0.16], false),
    pillar: (parent, color) => taper(parent, color ?? palette.terrain, [0, 0, 0.95], 0.29, 0.37, 1.9, 6),
    tree: (parent, color, entry) => entry.vegetation ? parent.add(buildVegetation(entry.vegetation, color ?? palette.foliage)) : tree(parent, color), house,
    mesh: (parent, color, entry) => addMeshParts(parent, entry.parts, color ?? palette.terrain),
    car: (parent, color, entry) => parent.add(buildCar(color ?? (entry.variant === 'taxi' ? undefined : palette.accent), entry.variant)),
    library_vehicle: (parent, _color, entry) => parent.add(buildLibraryVehicle(entry.library_asset)),
    bus: (parent, color) => parent.add(buildHeavyVehicle('bus', color)),
    truck: (parent, color, entry) => parent.add(buildHeavyVehicle('truck', color, entry.variant)),
    scaffolding: (parent, color) => parent.add(buildScaffolding(color)),
    actor: (parent, color, entry) => parent.add(
      (entry.actor?.motion || isUniversalModel(entry.actor?.model ?? 'universal_male'))
        ? buildAnimatedBodyKun(entry.actor?.model ?? 'universal_male', entry.actor?.color ?? color,
          entry.actor?.motion)
        : ['seated', 'driving'].includes(entry.actor?.pose)
        ? buildSeatedActor(entry.actor.model ?? 'male', entry.actor.color ?? color ?? undefined, entry.actor.pose === 'driving', entry.actor.seated_action)
        : buildStandingActor(entry.actor?.model ?? 'male', entry.actor?.color ?? color ?? undefined)),
    motorcycle: (parent, color, entry) => {
      parent.add(buildMotorcycle(color, entry.variant));
      if (entry.rider) parent.add(buildRider(entry.rider.model ?? 'male', MOTORCYCLE_MOUNTS, entry.rider.color ?? undefined));
    },
  };

  function place(parent, entry) {
    const { kind, id, location = [0, 0, 0], scale = [1, 1, 1], color } = entry;
    const asset = Object.hasOwn(assets, kind) ? assets[kind] : undefined;
    if (!asset) throw new Error('Unknown low-poly asset: ' + kind);
    const group = new THREE.Group();
    const [x, y, z] = scale;
    group.name = id ?? kind;
    group.position.copy(vector(location));
    rotateObject(group, entry);
    group.scale.set(x, z, y);
    asset(group, color, entry);
    installArticulations(group, entry);
    parent.add(group);
    return group;
  }

  return { box, place, taper };
}

function coastalVillage(scene, kit, palette, random) {
  const { box, place, taper } = kit;
  box(scene, palette.water, [0, 0, -0.39], [95, 95, 0.3], false);
  const shore = taper(scene, '#b5a28b', [0, 0, -0.43], 1, 0.86, 0.9, 11);
  shore.scale.set(7.5, 1, 5.2);
  const grass = taper(scene, palette.terrain, [0, 0, -0.019], 1, 1, 0.12, 11);
  grass.scale.set(6.7, 1, 4.25);
  for (let i = 0; i < 13; i += 1) {
    const angle = 2 * Math.PI * i / 13;
    const radius = 0.79 + 0.16 * random();
    place(scene, {
      kind: 'rock', location: [6.9 * radius * Math.cos(angle), 4.65 * radius * Math.sin(angle), -0.09],
      scale: [0.45 + random(), 0.6, 0.35 + random() * 0.8], rotation_z: 360 * random(),
    });
  }
  for (const [x, y, rotation_z] of [[-2.9, 0.8, -16], [-0.4, 1.64, 14], [2.1, 0.76, 5], [0.7, -1.36, -13]]) {
    place(scene, { kind: 'house', location: [x, y, 0.05], rotation_z });
  }
  for (const [x, y] of [[-4.4, 0.9], [-3.8, -2.2], [2.7, 2.35], [3.6, 1.65], [3.7, -1.8], [-1.8, 2.66]]) {
    const size = 0.65 + random() * 0.5;
    place(scene, { kind: 'tree', location: [x, y, 0.05], scale: [size, size, size], rotation_z: random() * 60 });
  }
  box(scene, '#827466', [4.27, -2.96, -0.06], [1.15, 3.35, 0.22]);
  for (const x of [3.8, 4.72]) {
    for (const y of [-2.05, -3.27, -4.51]) {
      taper(scene, '#73695e', [x, y, -0.13], 0.094, 0.106, 0.72, 5);
    }
  }
}

function lightScene(scene, lighting, appearance, skyColor, fogDensity) {
  const styles = {
    clay: { sky: '#b7b5ac', ambient: 1.74, color: '#fff0d7', sun: 2.15, position: [8, -13, 17], fog: 0.01 },
    golden_hour: { sky: '#bfaa9e', ambient: 1.35, color: '#ffd0a0', sun: 2.7, position: [13, -16, 7], fog: 0.013 },
    overcast: { sky: '#abb2b9', ambient: 2.35, color: '#e0ecf7', sun: 0.85, position: [7, -11, 20], fog: 0.014 },
    cinematic: {
      sky: '#afb5ba', ground: '#85838a', ambient: 2.25, color: '#fff8ed', sun: 2.95,
      position: [6, -11, 16], fog: 0.0105, rim: '#d5e1ed',
    },
  };
  const style = styles[lighting] ?? styles.clay;
  const sky = skyColor ?? style.sky;
  scene.background = new THREE.Color(sky);
  scene.fog = new THREE.FogExp2(sky, fogDensity ?? style.fog);
  scene.add(new THREE.HemisphereLight(sky, style.ground ?? '#76685a', style.ambient));
  const sunlight = new THREE.DirectionalLight(style.color, style.sun);
  sunlight.position.copy(vector(style.position));
  sunlight.castShadow = true;
  sunlight.shadow.mapSize.set(2048, 2048);
  Object.assign(sunlight.shadow.camera, {
    left: -20, right: 20, bottom: -20, top: 20, near: 0.3, far: 65,
  });
  sunlight.shadow.bias = -0.00016;
  sunlight.shadow.normalBias = 0.045;
  sunlight.shadow.radius = 3;
  scene.add(sunlight, sunlight.target);
  if (style.rim) {
    const rim = new THREE.DirectionalLight(style.rim, 0.65);
    rim.position.copy(vector([-3, 7, 5]));
    scene.add(rim);
  }
  if (appearance === 'clay') {
    neutralColor(scene.background);
    neutralColor(scene.fog.color);
    scene.traverse((object) => {
      if (!object.isLight) return;
      neutralColor(object.color);
      if (object.groundColor) neutralColor(object.groundColor);
    });
  }
  return { sunlight, offset: vector(style.position) };
}

function prepareTrack(initial, keyframes = []) {
  const byFrame = new Map([[1, initial]]);
  for (const entry of keyframes) {
    const changes = Object.fromEntries(Object.entries(entry).filter(([, value]) => value != null));
    byFrame.set(entry.frame, { ...byFrame.get(entry.frame), ...changes });
  }
  let current = initial;
  return [...byFrame.keys()].sort((a, b) => a - b).map((frame) => {
    current = { ...current, ...byFrame.get(frame), frame };
    return current;
  });
}

function smoothValue(track, low, high, read, amount) {
  const previous = track[low];
  const next = track[high];
  const start = read(previous);
  const end = read(next);
  const duration = next.frame - previous.frame;
  const slope = (end - start) / duration;
  function tangent(neighborSlope) {
    return slope * neighborSlope > 0 ? 2 * slope * neighborSlope / (slope + neighborSlope) : 0;
  }
  const before = track[low - 1];
  const after = track[high + 1];
  const left = before ? tangent((start - read(before)) / (previous.frame - before.frame)) : slope;
  const right = after ? tangent((read(after) - end) / (after.frame - next.frame)) : slope;
  const t2 = amount * amount;
  const t3 = t2 * amount;
  return (2 * t3 - 3 * t2 + 1) * start + (t3 - 2 * t2 + amount) * left * duration
    + (-2 * t3 + 3 * t2) * end + (t3 - t2) * right * duration;
}

function frameAt(track, frame, interpolateSmoothly = false) {
  let low = 0;
  let high = track.length - 1;
  if (frame <= track[low].frame) return track[low];
  if (frame >= track[high].frame) return track[high];
  while (high - low > 1) {
    const middle = Math.floor((low + high) / 2);
    if (track[middle].frame > frame) high = middle;
    else low = middle;
  }
  const previous = track[low];
  const next = track[high];
  const amount = (frame - previous.frame) / (next.frame - previous.frame);
  const result = {};
  for (const [key, start] of Object.entries(previous)) {
    const interpolate = (read) => interpolateSmoothly
      ? smoothValue(track, low, high, read, amount)
      : THREE.MathUtils.lerp(read(previous), read(next), amount);
    result[key] = Array.isArray(start) ? start.map((_, index) => interpolate((pose) => pose[key][index]))
      : interpolate((pose) => pose[key]);
  }
  return result;
}

function defaultCamera(preset, objects) {
  if (preset === 'urban_street') {
    const subject = objects[0]?.position ?? new THREE.Vector3();
    return {
      location: [subject.x - 7, THREE.MathUtils.clamp(-subject.z + 2.3, -3.8, 3.8), 3.15],
      target: [subject.x + 0.9, -subject.z, subject.y + 0.82],
      lens: 31,
    };
  }
  if (preset === 'coastal_village') {
    return { location: [14, -17, 13], target: [0, 0, 0.6], lens: 39 };
  }
  const bounds = new THREE.Box3();
  for (const object of objects) bounds.expandByObject(object);
  const center = bounds.isEmpty() ? new THREE.Vector3(0, 0.6, 0) : bounds.getCenter(new THREE.Vector3());
  const size = Math.max(2.5, bounds.getSize(new THREE.Vector3()).length());
  return {
    location: [center.x + size, -center.z - size * 1.45, center.y + size * 0.93],
    target: [center.x, -center.z, center.y],
    lens: 36,
  };
}

export function buildScene(spec) {
  const scene = new THREE.Scene();
  const palette = { ...DEFAULT_PALETTE };
  for (const key of Object.keys(palette)) {
    palette[key] = spec.palette?.[key] ?? palette[key];
  }
  const random = randomFor(spec.seed ?? 0);
  const kit = makeKit(palette);
  const appearance = spec.appearance ?? 'color';
  const { sunlight, offset } = lightScene(scene, spec.lighting, appearance, spec.sky_color, spec.fog_density);
  const environment = new THREE.Group();
  environment.name = 'Cenário';
  environment.userData.lowPolyEnvironment = true;
  scene.add(environment);
  if (spec.preset === 'urban_street') {
    buildCinematicCity(environment, palette, spec.seed ?? 0);
  } else if (spec.preset === 'coastal_village') {
    coastalVillage(environment, kit, palette, random);
  } else {
    kit.box(environment, palette.terrain, [0, 0, -0.11], [130, 130, 0.2], false);
  }
  applyAppearance(environment, appearance);

  const objects = [];
  // Animated objects by id. A record is rebuilt when a path is previewed (setGroundPath below).
  const animated = new Map();
  const placed = new Map();

  function animateObject(entry, object, groundRoute) {
    // Bézier routes are sampled by arc length in ground-path.js; linear routes keep the original code below.
    const groundCurve = groundRoute?.interpolation === 'bezier' ? groundRoute : undefined;
    let groundTrack = groundRoute && !groundCurve ? groundRoute.keyframes : undefined;
    if (!(entry.keyframes?.length || groundTrack || groundCurve)) return null;
    const track = prepareTrack({
      location: entry.location ?? [0, 0, 0],
      rotation_z: entry.rotation_z ?? 0,
      pitch: entry.pitch ?? 0,
      roll: entry.roll ?? 0,
    }, entry.keyframes);
    const smooth = entry.interpolation === 'smooth';
    const axles = object.children.flatMap((child) => child.userData.axles ?? []);
    if (axles.length && groundTrack) {
      let travelled = 0;
      groundTrack = groundTrack.map((point, index, path) => {
        const previous = path[index - 1];
        if (previous) {
          const heading = frameAt(track, (previous.frame + point.frame) / 2, smooth).rotation_z * TO_RADIANS;
          travelled += (point.position[0] - previous.position[0]) * Math.cos(heading)
            + (point.position[1] - previous.position[1]) * Math.sin(heading);
        }
        return { ...point, travelled };
      });
    } else if (axles.length) {
      let travelled = 0;
      track.forEach((pose, index) => {
        const previous = track[index - 1];
        if (previous) {
          const dx = pose.location[0] - previous.location[0];
          const dy = pose.location[1] - previous.location[1];
          const heading = (pose.rotation_z + previous.rotation_z) * TO_RADIANS / 2;
          travelled += dx * Math.cos(heading) + dy * Math.sin(heading);
        }
        pose.travelled = travelled;
      });
    }
    const walker = entry.kind === 'actor' ? object.children.find(child => child.userData.updateWalk) : null;
    let walkTrack;
    if (walker && !groundCurve) {
      let travelled = 0;
      walkTrack = (groundTrack ?? track).map((pose, index, list) => {
        const point = pose.position ?? pose.location;
        const previous = list[index - 1];
        const before = previous && (previous.position ?? previous.location);
        if (before) travelled += Math.hypot(point[0] - before[0], point[1] - before[1]);
        return { frame: pose.frame, travelled };
      });
    }
    return { entry, object, track, axles, smooth, groundTrack, groundCurve, walker, walkTrack, phase: walkingPhase(entry.id) };
  }

  for (const entry of spec.objects ?? []) {
    const object = kit.place(scene, entry);
    applyAppearance(object, entry.appearance ?? appearance);
    objects.push(object);
    placed.set(entry.id, { entry, object });
    const pathKey = entry.id === 'camera' ? 'object:camera' : entry.id;
    const record = animateObject(entry, object,
      Object.hasOwn(spec.ground_paths ?? {}, pathKey) ? spec.ground_paths[pathKey] : undefined);
    if (record) animated.set(entry.id, record);
  }
  const [width, height] = [spec.width ?? 1280, spec.height ?? 720];
  const camera = new THREE.PerspectiveCamera(45, width / height, 0.06, 210);
  const selectedCamera = spec.cameras?.find((item) => item.id === spec.active_camera) ?? spec.camera;
  const { keyframes, interpolation, id: cameraId, name: cameraName, ...cameraBase } = selectedCamera ?? {};
  const track = prepareTrack({
    ...defaultCamera(spec.preset, objects), roll: 0, focus_distance: 0, depth_of_field: 0, ...cameraBase,
  }, keyframes);
  const orbit = keyframes?.length ? 0 : (spec.animation?.camera_orbit ?? 0) * TO_RADIANS;
  const frames = spec.animation?.frames ?? 1;
  const fps = spec.animation?.fps ?? 24;
  const speedWindows = spec.animation?.speed_windows ?? [];
  const up = new THREE.Vector3(0, 1, 0);
  const cameraKey = spec.active_camera ? 'camera:' + spec.active_camera : 'camera';
  const choreography = createChoreography(spec, placed, cameraKey);
  let cameraPose;
  let cameraCurve, cameraRoute, cameraPath, cameraAim, cameraLift;
  function routeCamera(path) {
    cameraPath = path;
    cameraCurve = path?.interpolation === 'bezier' ? path : undefined;
    cameraRoute = cameraCurve ? undefined : path?.keyframes;
    cameraAim = path?.aim === 'path' ? { yaw: (path.aim_yaw ?? 0) * TO_RADIANS, pitch: (path.aim_pitch ?? 0) * TO_RADIANS } : undefined;
    // Height cues (Y) on the anchors. Legacy routes have none and keep exactly the authored height.
    cameraLift = Boolean(path?.keyframes?.some(key => key.height_offset));
  }
  routeCamera(spec.ground_paths?.[cameraKey]);

  function draw(frame) {
    const screenTime = (frame - 1) / fps;
    let sourceFrame = frame;
    for (const { start, end, rate } of speedWindows) {
      sourceFrame += fps * Math.max(0, Math.min(screenTime, end) - start) * (rate - 1);
    }
    choreography.resetObjects();
    for (const { entry, object, track, axles, smooth, groundTrack, groundCurve, walker, walkTrack, phase } of animated.values()) {
      const pose = frameAt(track, sourceFrame, smooth);
      object.position.copy(vector(pose.location));
      // On a curve the wheels turn by the real distance along it (the heading stays as directed; see Chamada 02).
      const ground = groundCurve ? sampleGroundPath(groundCurve, sourceFrame) : groundTrack ? frameAt(groundTrack, sourceFrame) : null;
      if (ground) {
        object.position.x = ground.position[0];
        object.position.z = -ground.position[1];
      }
      rotateObject(object, pose);
      for (const axle of axles) axle.group.rotation[axle.axis ?? 'z'] = -(ground?.travelled ?? pose.travelled) / (axle.radius * object.scale.x);
      if (walker) {
        const walkAt = frame => groundCurve ? sampleGroundPath(groundCurve, frame) : frameAt(walkTrack, frame, smooth);
        const walk = groundCurve ? ground : walkAt(sourceFrame);
        const moving = walkAt(sourceFrame + .01).travelled - walkAt(sourceFrame - .01).travelled > 1e-8;
        walker.userData.updateWalk(walk.travelled / object.scale.x, phase, moving, entry.actor?.gait ?? 'walk', (sourceFrame - 1) / fps);
      }
    }
    for (const { entry, object } of placed.values()) {
      if (entry.kind !== 'actor' || animated.has(entry.id)) continue;
      const actor = object.children.find(child => child.userData.updateUniversal);
      actor?.userData.updateUniversal(0, 0, false, entry.actor?.gait ?? 'walk', (sourceFrame - 1) / fps);
    }
    choreography.applyObjects(sourceFrame);
    for (const { entry, object } of placed.values()) {
      const action = entry.actor?.seated_action;
      if (action) {
        const actor = object.children.find(child => child.userData.updateSeatedAction);
        actor?.userData.updateSeatedAction((sourceFrame - 1) / fps, placed.get(action.prop)?.object);
      }
    }
    const shot = { ...frameAt(track, sourceFrame, interpolation === 'smooth') };
    const target = vector(shot.target);
    const cameraPosition = vector(shot.location);
    if (orbit && frames > 1) {
      const progress = THREE.MathUtils.clamp((sourceFrame - 1) / (frames - 1), 0, 1);
      cameraPosition.sub(target).applyAxisAngle(up, progress * orbit).add(target);
    }
    if (cameraAim) {
      // Look along the route: the view turns with the travel direction at this exact source frame. The directed
      // distance to the target and its elevation are kept, so lens, roll and height stay as they were.
      const { position, tangent, lookYaw, lookPitch, heightOffset } = sampleGroundPath(cameraPath, sourceFrame);
      const offset = target.clone().sub(cameraPosition);
      const reach = Math.max(offset.length(), 1e-3);
      const limit = 89 * TO_RADIANS;
      const elevation = THREE.MathUtils.clamp(Math.asin(THREE.MathUtils.clamp(offset.y / reach, -1, 1))
        + cameraAim.pitch + lookPitch * TO_RADIANS, -limit, limit);
      const heading = Math.atan2(tangent[1], tangent[0]) + cameraAim.yaw + lookYaw * TO_RADIANS;
      cameraPosition.x = position[0];
      cameraPosition.z = -position[1];
      // Height first, aim second: the view is built from the lifted position, so going under a lintel does not tilt it.
      cameraPosition.y += heightOffset;
      const flat = Math.cos(elevation) * reach;
      target.set(cameraPosition.x + Math.cos(heading) * flat, cameraPosition.y + Math.sin(elevation) * reach,
        cameraPosition.z - Math.sin(heading) * flat);
    } else if (cameraRoute || cameraCurve) {
      const { position } = cameraCurve ? sampleGroundPath(cameraCurve, sourceFrame) : frameAt(cameraRoute, sourceFrame);
      // Keeping the direction, a height cue moves camera and target together: it is position, not aim.
      const lift = cameraLift ? sampleGroundPath(cameraPath, sourceFrame).heightOffset : 0;
      target.x += position[0] - cameraPosition.x;
      target.z += -position[1] - cameraPosition.z;
      target.y += lift;
      cameraPosition.x = position[0];
      cameraPosition.z = -position[1];
      cameraPosition.y += lift;
    }
    const overlay = choreography.cameraPose(sourceFrame);
    if (overlay.location) cameraPosition.copy(vector(overlay.location));
    if (overlay.look_at) target.copy(vector(overlay.look_at));
    if (overlay.lens != null) shot.lens = overlay.lens;
    if (overlay.roll != null) shot.roll = overlay.roll;
    camera.position.copy(cameraPosition);
    camera.lookAt(target);
    camera.rotateZ(shot.roll * TO_RADIANS);
    if (camera.getFocalLength() !== shot.lens) camera.setFocalLength(shot.lens);
    sunlight.target.position.copy(target);
    sunlight.position.copy(target).add(offset);
    cameraPose = { location: [cameraPosition.x, -cameraPosition.z, cameraPosition.y],
      target: [target.x, -target.z, target.y], lens: shot.lens, roll: shot.roll, source_frame: sourceFrame };
    return { focus: shot.focus_distance || cameraPosition.distanceTo(target), blur: shot.depth_of_field };
  }
  // Replaces the ground route of one target without rebuilding the scene, for the path editor's preview.
  // key uses the scene format: 'camera', 'camera:<id>', 'object:camera' or an object id. null removes the route.
  // Returns false when the target is not part of this view (a camera other than the active one).
  function setGroundPath(key, path) {
    if (key === 'camera' || key.startsWith('camera:')) {
      if (key !== cameraKey) return false;
      routeCamera(path ?? undefined);
      return true;
    }
    const id = key === 'object:camera' ? 'camera' : key;
    const item = placed.get(id);
    if (!item) return false;
    const record = animateObject(item.entry, item.object, path ?? undefined);
    if (record) animated.set(id, record);
    else {
      animated.delete(id);
      item.object.position.copy(vector(item.entry.location ?? [0, 0, 0]));
      rotateObject(item.object, item.entry);
      for (const axle of item.object.children.flatMap((child) => child.userData.axles ?? [])) axle.group.rotation.z = 0;
      for (const child of item.object.children) child.userData.updateWalk?.(0, 0, false);
    }
    return true;
  }
  draw(1);
  return { scene, camera, draw, setGroundPath, cameraKey, width, height, fps, frames,
    getCameraPose: () => structuredClone(cameraPose) };
}

export function createScene(canvas, spec) {
  const view = buildScene(spec);
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, preserveDrawingBuffer: true });
  renderer.setSize(view.width, view.height, false);
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFShadowMap;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.03;

  let composer;
  let bokeh;
  let output;
  const depthPass = createDepthPass(renderer, view.scene, view.camera, view.width, view.height, spec.depth ?? {});
  const clayPreview = createClayPreview(view.scene);
  let mode = 'color', currentFrame = 1;

  function renderBeauty({ focus, blur }) {
    if (!(blur > 0)) {
      renderer.render(view.scene, view.camera);
      return;
    }
    if (!composer) {
      composer = new EffectComposer(renderer);
      bokeh = new BokehPass(view.scene, view.camera, {});
      output = new OutputPass();
      composer.addPass(new RenderPass(view.scene, view.camera));
      composer.addPass(bokeh);
      composer.addPass(output);
    }
    bokeh.uniforms.focus.value = focus;
    bokeh.uniforms.aperture.value = 0.013 * blur;
    bokeh.uniforms.maxblur.value = 0.028 * blur;
    composer.render(0);
  }
  function draw(frame) {
    currentFrame = frame;
    const options = view.draw(frame);
    if (mode === 'depth') depthPass.render();
    else if (mode === 'clay') clayPreview.render(() => renderBeauty(options));
    else renderBeauty(options);
  }
  draw(1);
  function dispose() {
    bokeh?.dispose();
    output?.dispose();
    composer?.dispose();
    depthPass.dispose(); clayPreview.dispose();
    renderer.dispose();
  }
  // pose(frame) moves the scene without rendering, for the path editor's plan view.
  return { ...view, pose: view.draw, renderer, draw, dispose,
    setViewMode(value) { if (!['color', 'clay', 'depth'].includes(value)) throw new TypeError('Use color, clay ou depth.'); mode = value; draw(currentFrame); return mode; },
    getViewMode: () => mode,
    setDepthSettings(value) { const settings = depthPass.setSettings(value); if (mode === 'depth') draw(currentFrame); return settings; },
    getDepthSettings: depthPass.getSettings,
    readDepth16(frame) { if (frame !== undefined) draw(frame); return depthPass.readDepth16(); },
  };
}
