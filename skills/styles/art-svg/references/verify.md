# Review what is visible

## Three separate checks

1. **Data:** valid scene JSON, safe SVG, valid IDs, complete anatomy references,
   finite timeline values and script action endpoints.
2. **Geometry/motion:** actors enter the canvas, mapped parts have visible geometry,
   head/torso are connected, articulation changes during travel, and seeking back to
   the same time reproduces the same frame.
3. **Visual quality:** readable silhouettes, coherent scale/contacts, economical
   detail, paper/ink balance and a clear focal action. This requires looking at
   rendered frames. A browser check or anatomy map does not establish beauty.

Do not claim any check that was not performed. The application's current text-only
scene provider cannot see screenshots merely because a prompt tells it to review.
When rendered images can be supplied to a vision-capable reviewer, include them;
otherwise perform a code/data self-check and mark visual review as still needed.
Never invent a passing visual-review result.

Before returning scene data, also check scale from the coordinates actually drawn.
A nominal actor viewBox or a description saying "135 px tall" does not establish
its height: use the topmost head/hair/hat contour and lowest foot contour, multiplied
by actor scale. Compare the head's actual height to that body, and a doorway's
threshold-to-lintel distance to a nearby adult on the same ground plane. For an
ordinary adult wide shot, revisit a head approaching one fifth of body height or
an ordinary single door twice adult height; use the intended proportions in the
figure/composition guides. Deliberate stylization, unusual architecture or children
can differ. Check garment hems against pelvis/knee landmarks too: a helmet alone
does not turn a long coat into the requested short work jacket.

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

## Reject and repair in order

| Defect | Repair before proceeding |
| --- | --- |
| Missing head/body/limb | Reconstruct the complete person; do not add decoration |
| Floating coat, prop or foot | Reconnect the supporting joints/contact points |
| Oversized people in a wide shot | Re-establish scale using doors/ground and pen widths |
| Tangled rider/bicycle | Rebuild wheel/frame/pelvis/hand/pedal landmarks |
| Walls/roofs are heavy colour blocks | Restore paper surfaces and fine structural strokes |
| Background cuts through a person | Fix painter order and opaque paper silhouettes |
| Floating roof ticks or window lines | Attach detail to the supporting surface and trim to its boundary |
| Huge empty wall dominates two small people | Revise framing/opening masses and add credible structural detail |
| Different outfits share an identical coat silhouette | Rebuild garment length, waist and sleeve volume from each description |
| Rigid sliding person | Add leg/contact poses or joint articulation |
| Illegible busy thumbnail | Reduce secondary marks, separate overlapping silhouettes |

On retry, send the latest rejected response, exact failing IDs/times and a bounded
error excerpt. Ask for a complete corrected scene. Fix structural failures before
increasing detail. The application caps scene generation at three attempts; stop
with diagnostics if those fail, keeping completed phases intact.
