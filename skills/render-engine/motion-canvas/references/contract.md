# Scene contract

Return strictly valid JSON: `{"code": "...complete TSX module..."}`.
The module must default-export `makeScene2D(function* (view) { ... })` imported
from `@motion-canvas/2d`. Import only named symbols from `@motion-canvas/core`
and `@motion-canvas/2d`. Use Motion Canvas's JSX runtime, not React.

Allowed drawing primitives include Node, Layout, Rect, Circle, Line, Spline,
Polygon, Path, SVG and Txt. Img, Video, Audio, ShaderNode, browser/DOM access,
dynamic imports, filesystem APIs, network, workers, eval and reflection are not
supported. SVG strings must contain local geometry only, without embedded HTML,
images, external URLs, scripts or event attributes. Use `Inter` for text; local
Vietnamese and Latin fonts are loaded by the application before scene setup.

At module scope keep only imports and the default scene export. Declare constants,
references, helpers and geometry inside the generator so seeking resets all state.
Use createRef<T>(), createSignal(), all(), chain(), waitFor(), tween() and easing
functions from the official packages. Number positions in Motion Canvas are relative
to the canvas centre: [-960,-540] is the top-left corner at 1920×1080.

The application's trusted wrapper appends a hold at the end of your generator.
Finish the intended story within the supplied phase duration. If the scene ends
before that duration the last frame holds; content after the phase end is clipped.
Do not introduce transitions that require another phase to exist in this project.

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
