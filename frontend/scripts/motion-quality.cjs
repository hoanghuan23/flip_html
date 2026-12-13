/** Observable action checks; this is not a physical collision/contact solver. */
function actionTimes(check) {
  return [0, .13, .29, .47, .67, .83, .98].map(f => check.start + (check.end - check.start) * f);
}

function reviewMotion(check, samples) {
  let geometry = false, articulation = false, running = false;
  const rigErrors = new Set();
  const swing = new Set();
  const frames = samples.filter(s => s.t >= check.start && s.t < check.end);
  for (let i = 1; i < frames.length; i++) {
    if (check.kit_media) {
      const current = frames[i].media?.[check.key], before = frames[i-1].media?.[check.key];
      if (!current || current.assetId !== check.target) rigErrors.add('use the verified complete character kit media');
      if (!(frames[i].subjects?.[check.key] || []).some(node => !node.root && node.opacity >= .05))
        rigErrors.add('keep the character kit media visible during its action');
      if (check.articulated && before && current && current.frame !== before.frame) {
        articulation = true;
        geometry = true;
      }
    }
    if (check.template_kit && frames[i].kits?.[check.key]?.assetId !== check.target) {
      rigErrors.add('use the verified KitCharacter and supplied PNG parts; do not redraw this character');
    }
    if (check.running) {
      const current=frames[i].kits?.[check.key], previous=frames[i-1].kits?.[check.key];
      if (current?.mode !== 'run' || !previous || current.phase < previous.phase) {
        rigErrors.add('keep the supplied running cycle active through the final running interval');
      }
      if (previous && current?.phase > previous.phase) running = true;
    }
    if (check.rigged) {
      const current = frames[i].rigs?.[check.key], before = frames[i-1].rigs?.[check.key];
      if (!current || current.assetId !== check.target) rigErrors.add('missing trusted PNG skeleton');
      else {
        if (current.bones.some(b => Math.abs(b.actual-b.expected) > .2)) rigErrors.add('bone length changed');
        if (current.reachError > .75) rigErrors.add('unreachable contact; correct foot/hand staging');
        if (current.bindings.some(b => b.error > .5)) rigErrors.add('held prop lost its hand contact');
        if (['walk','sit','bend'].includes(current.mode) && !current.feet.L.stance && !current.feet.R.stance) {
          rigErrors.add('both feet lost support during a grounded action');
        }
        for (const side of ['L','R']) {
          const foot = current.feet[side], previous = before?.feet[side];
          if (current.mode === 'walk' && !foot.stance) swing.add(side);
          if (previous && foot.stance && previous.stance && foot.contact === previous.contact &&
              ['walk','sit','bend'].includes(current.mode) &&
              Math.hypot(foot.point[0]-previous.point[0],foot.point[1]-previous.point[1]) > .75) {
            rigErrors.add('planted foot slides in world space');
          }
        }
      }
    }
    const previous = new Map((frames[i - 1].subjects?.[check.key] ?? []).map(n => [n.key, n]));
    for (const node of frames[i].subjects?.[check.key] ?? []) {
      const before = previous.get(node.key);
      if (!before || before.opacity < .05 || node.opacity < .05) continue;
      if (before.geometry !== node.geometry) {
        geometry = true;
      }
      if (node.pose != null && before.pose != null && before.anchor === node.anchor && before.pose !== node.pose) {
        articulation = true;
        geometry = true;
      }
    }
  }
  if (check.running && !running) rigErrors.add('keep the supplied running cycle active through the final running interval');
  if (check.rigged && check.articulated && check.type === 'move' && swing.size !== 2) {
    rigErrors.add('walking must swing both legs');
  }
  const passed = geometry && (!check.articulated || articulation) && !rigErrors.size;
  const error = passed ? null : `Action ${check.action} (${check.target}, ${check.start}–${check.end}s): ` +
    (rigErrors.size ? [...rigErrors].join('; ') : geometry ? 'rigid motion only; animate connected child joints/geometry for this articulated action.' :
      `no visible geometric motion on ${check.key}; opacity changes/static pose dissolves do not perform ${check.type}.`);
  return {...check, passed, geometry, articulation, rigErrors:[...rigErrors], error};
}

module.exports = {actionTimes, reviewMotion};
