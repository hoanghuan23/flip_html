# Review what is visible

## Three separate checks

1. **Data:** valid scene JSON, safe SVG, valid IDs, complete anatomy references,
   finite timeline values and script action endpoints.
2. **Geometry/motion:** actors enter the canvas, mapped parts have visible geometry,
   head/torso are connected, articulation changes during travel, and seeking back to
   the same time reproduces the same frame.
3. **Visual quality:** inspect rendered frames against the selected style's criteria.
   A browser check or anatomy map cannot establish visual quality.

Do not claim any check that was not performed. The application's current text-only
scene provider cannot see screenshots merely because a prompt tells it to review.
When rendered images can be supplied to a vision-capable reviewer, include them;
otherwise perform a code/data self-check and mark visual review as still needed.
Never invent a passing visual-review result.

Before returning scene data, also check scale from the coordinates actually drawn.
A nominal actor viewBox or a description saying "135 px tall" does not establish
its height: use the topmost and lowest visible contours, multiplied by actor scale.
Judge resulting proportions and relative object sizes against the selected style
and screenplay; the engine does not prescribe body ratios or framing.

## Inspect representative frames

Use `window.renderAt(t)` for exact seeks. Inspect 0, 25%, 50%, 75% and just before
the phase end, plus limb/contact extremes and the moments when props are picked
up or subjects overlap. Check both a full frame at normal preview size and crops
of focal people, wheels/hands and structural detail. Use a short contact sheet to
see continuity rather than choosing one flattering still.

For this repository, `frontend/scripts/check-art-svg.cjs` can run the actual runtime
on supplied scene/page data and optionally save a `screenshot`. It checks geometry
and seeking. It does not make aesthetic judgements. The HTML shell and MP4 export
are owned by `art_svg_motion.py` and `render_hyperframes.py`.

## Repair diagnostics

On retry, send the latest rejected response, exact failing IDs/times and a bounded
error excerpt. Ask for a complete corrected scene. Fix structural failures before
increasing detail. The application caps scene generation at three attempts; stop
with diagnostics if those fail, keeping completed phases intact.
