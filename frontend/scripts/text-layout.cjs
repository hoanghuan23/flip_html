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

module.exports = {reviewTextLayout};
