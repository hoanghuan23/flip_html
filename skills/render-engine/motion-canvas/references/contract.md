# Scene contract

Return strictly valid JSON: `{"code": "...complete TSX module..."}`.
The module must default-export `makeScene2D(function* (view) { ... })` imported
from `@motion-canvas/2d`. Import only named symbols from `@motion-canvas/core`
and `@motion-canvas/2d`. Use optional asset and media imports only according to
the corresponding phase contract. Use Motion Canvas's JSX runtime, not React.

Allowed drawing primitives include Node, Layout, Rect, Circle, Line, Spline,
Polygon, Path and Txt. Follow the approved layer render_mode and style capabilities.
Every Img source must be `src={asset("EXACT_ID")}`,
using an id from the supplied PNG manifest. Physical actions need connected
joint movement or the planned sequence of image poses where the style supports it.
Do not set `.src` dynamically or create image sources through object properties.
The trusted compiler embeds verified PNG bytes and preloads images before rendering.
A code-only phase needs no images. No SVG component, SVG markup/files, Video,
Audio, ShaderNode, browser/DOM access, dynamic imports, filesystem APIs, network,
workers, eval or reflection. It reserves names such as `top`, `parent` and
`self` in every scope. Use local names such as `topY` and `parentNode`.
Use `Inter` for text. The application loads the local Vietnamese and Latin
fonts before scene setup.

At module scope keep only imports and the default scene export. Declare constants,
references, helpers and geometry inside the generator so seeking resets all state.
Use createRef<T>(), createSignal(), all(), chain(), waitFor(), tween() and easing
functions from the official packages. Number positions in Motion Canvas are relative
to the canvas centre: [-960,-540] is the top-left corner at 1920×1080.

Txt positions also default to the CENTRE of the text box. For a left edge at x,
use offset={[-1,0]} with textAlign="left"; for a right edge use offset={[1,0]}
with textAlign="right". textAlign alone does not move the anchor. Keep headings
and captions inside the safe area, including their full measured width/height.
Put card text inside its Rect as children, reserve padding, and choose font sizes
that fit the final values and units together. Keep legend swatches, labels and
right-aligned percentages in separate columns with room for the longest label.
Do not use clipping to hide overflowing text. Text bounds are checked at sampled
times after fonts load, including the final frame; overflowing text fails validation.

Every target in MOTION CHECKS needs a persistent root Node key="subject:EXACT_ID".
Give each extra instance a unique explicit key. Place visible geometry beneath
the root. The checker samples each action window and expects the declared kind
of motion. Opacity and root translation alone cannot express articulation.

The application's trusted wrapper appends a hold at the end of your generator.
Finish the intended story within the supplied phase duration. If the scene ends
before that duration the last frame holds; content after the phase end is clipped.
Do not introduce transitions that require another phase to exist in this project.

When a phase starts by showing the previous scene before a fade or morph, reproduce
the previous scene's FINAL visible state at t=0. Reuse its exact geometry, parent
transforms, text anchors, data-to-position functions and final signal values;
do not approximate that state from memory or copy its initial signal values.
Keep the reconstructed group intact during its fade. For a deliberate cut to a
new composition, start with that composition instead of an inaccurate replica.

Example structure (choose subjects from the script, not this example):

```tsx
import {makeScene2D, Circle} from '@motion-canvas/2d';
import {createRef, waitFor} from '@motion-canvas/core';
export default makeScene2D(function* (view) {
  const shape = createRef<Circle>();
  view.fill('#f8fafc');
  view.add(<Circle ref={shape} size={100} fill={'#2563eb'} x={-300} />);
  yield* shape().position.x(300, 1);
  yield* waitFor(0.5);
});
```
