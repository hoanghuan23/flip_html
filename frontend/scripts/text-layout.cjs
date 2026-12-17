/** Bounds use the rendered scene's centre-based coordinates, in logical pixels. */
function reviewTextLayout(texts = [], width = 1920, height = 1080) {
  const issues = [];
  const outside = ([left, top, right, bottom], w, h) =>
    left < -w / 2 - 2 || right > w / 2 + 2 || top < -h / 2 - 2 || bottom > h / 2 + 2;
  for (const text of texts) {
    const label = JSON.stringify(text.text.slice(0, 100));
    if (outside(text.bounds, width, height)) {
      issues.push(`Text ${label} extends outside the canvas. Correct its position/offset or reduce its font size.`);
    }
    if (text.container && outside(text.container.bounds, ...text.container.size)) {
      issues.push(`Text ${label} overflows its Rect container. Reserve padding and fit the text inside the card.`);
    }
  }
  return issues;
}

/** Checks concern rendered native text at sampled times, not source string matches. */
function reviewTextChecks(checks = [], samples = []) {
  const normalize = value => String(value).normalize('NFKC').replace(/\s+/gu, ' ').trim();
  return checks.flatMap(check => {
    const frames = check.time == null ? samples : samples.filter(sample => Math.abs(sample.t - check.time) < 1e-6);
    const found = frames.some(sample => (sample.texts ?? []).some(text => normalize(text.text) === normalize(check.text)));
    if (!frames.length) return [`Text check has no sampled frame for ${JSON.stringify(check.text)}.`];
    if ((check.state === 'present') !== found) {
      return [`Text ${JSON.stringify(check.text)} must be ${check.state}${check.time == null ? '' : ` at ${check.time}s`}. Correct the requested text edit.`];
    }
    return [];
  });
}

module.exports = {reviewTextLayout, reviewTextChecks};
