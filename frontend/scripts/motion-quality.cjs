/** Observable action checks; this is not a physical collision/contact solver. */
function actionTimes(check) {
  return [...new Set([0, .13, .29, .47, .5, .67, .83, .98,
    ...(check.sample_fractions ?? [])])].map(f => check.start + (check.end - check.start) * f);
}

function reviewMotion(check, samples) {
  let geometry = false, articulation = false, expression = false;
  const rigErrors = new Set();
  const frames = samples.filter(s => s.t >= check.start && s.t < check.end);
  const appearances = frame => [...new Set((frame.subjects?.[check.key] ?? [])
    .filter(node => node.opacity >= .05 && node.appearance).map(node => node.appearance))].sort();
  let visible = false;
  for (let i = 1; i < frames.length; i++) {
    if (check.kit_media) {
      const current = frames[i].media?.[check.key], before = frames[i-1].media?.[check.key];
      if (!current || current.assetId !== check.target) rigErrors.add('use the verified complete character kit media');
      const opacity = Math.max(0, ...(frames[i].subjects?.[check.key] || [])
        .filter(node => !node.root).map(node => node.opacity));
      const fading = check.fades?.some(([start, end]) => start <= frames[i].t && frames[i].t < end);
      if (opacity >= .05) visible = true;
      else if (!fading || !(opacity > 0))
        rigErrors.add('keep the character kit media visible during its action');
      const beforeArt = appearances(frames[i-1]), currentArt = appearances(frames[i]);
      if ((check.articulated || check.expression) && before && current &&
          beforeArt.length && currentArt.length && JSON.stringify(beforeArt) !== JSON.stringify(currentArt)) {
        articulation = true;
        geometry = true;
      }
    }
    if (check.expression || check.image_pose) {
      const before = appearances(frames[i-1]), after = appearances(frames[i]);
      if (before.length && after.length && JSON.stringify(before) !== JSON.stringify(after)) {
        expression = true;
        if (check.image_pose) geometry = articulation = true;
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
  if (check.kit_media && !visible) rigErrors.add('keep the character kit media visible during its action');
  const passed = (check.expression ? expression || articulation : geometry && (!check.articulated || articulation)) && !rigErrors.size;
  const error = passed ? null : `Action ${check.action} (${check.target}, ${check.start}–${check.end}s): ` +
    (rigErrors.size ? [...rigErrors].join('; ') : geometry ? 'rigid motion only; animate connected child joints/geometry for this articulated action.' :
      `no visible geometric motion on ${check.key}; opacity changes/static pose dissolves do not perform ${check.type}.`);
  return {...check, passed, geometry, articulation, expressionChanged: expression, rigErrors:[...rigErrors], error};
}

module.exports = {actionTimes, reviewMotion};
