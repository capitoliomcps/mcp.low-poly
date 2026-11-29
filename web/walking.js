// Distance drives the gait, so changing speed, seeking or exporting never depends on the previous frame.
export function walkingPose(distance, phase = 0, moving = true) {
  if (!moving) return { left: 0, right: 0, leftKnee: 0, rightKnee: 0, bob: 0 };
  const cycle = (distance / 1.25 + phase) * Math.PI * 2;
  const swing = Math.sin(cycle);
  return {
    left: swing * .38, right: -swing * .38,
    leftKnee: -.55 * Math.max(0, swing), rightKnee: -.55 * Math.max(0, -swing),
    bob: .018 * (1 - Math.cos(cycle * 2)),
  };
}

export function walkingPhase(id) {
  let hash = 2166136261;
  for (const char of id) hash = Math.imul(hash ^ char.charCodeAt(0), 16777619) >>> 0;
  return hash / 4294967296;
}
