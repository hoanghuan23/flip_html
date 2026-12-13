/** Observable action checks; this is not a physical collision/contact solver. */
function actionTimes(check) {
  return [0, .13, .29, .47, .67, .83, .98].map(f => check.start + (check.end - check.start) * f);
}

function reviewMotion(check, samples) {
  let geometry = false, articulation = false;
  const rigErrors = new Set();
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
  const passed = geometry && (!check.articulated || articulation) && !rigErrors.size;
  const error = passed ? null : `Action ${check.action} (${check.target}, ${check.start}–${check.end}s): ` +
    (rigErrors.size ? [...rigErrors].join('; ') : geometry ? 'rigid motion only; animate connected child joints/geometry for this articulated action.' :
      `no visible geometric motion on ${check.key}; opacity changes/static pose dissolves do not perform ${check.type}.`);
  return {...check, passed, geometry, articulation, rigErrors:[...rigErrors], error};
}

module.exports = {actionTimes, reviewMotion};
