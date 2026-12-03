---
name: svg
description: Author SVG artwork and deterministic animation scene data for the application's SVG renderer. Use for SVG geometry, actors, timeline tracks, runtime validation and export; take visual treatment from the selected style.
---

# SVG render engine

Author the actual screenplay subjects as SVG geometry. Palette, line treatment,
proportions and composition come from the selected visual style and screenplay;
this engine does not impose a line-art look or a fixed character catalogue.

Read [contract.md](references/contract.md) before returning scene data. Output one
JSON scene with SVG artwork, custom actors and explicit timeline tracks. Use
`rig: "custom"` for every new actor. The application inserts uploaded backgrounds,
overlays and voiceover. There are no built-in people or automatic gait animations.

Use [artwork.md](references/artwork.md) for coordinates, masking, painter order and
anatomy IDs. Use [motion.md](references/motion.md) for grouping, joint pivots and
compatible path poses. A rigid person translating across the canvas does not
depict walking. Preserve script actions, phase boundaries and explicit timings.

The renderer owns the HTML shell, deterministic `window.renderAt(seconds)`, asset
loading and export. Do not output JavaScript, a Vite project, clocks, pointer
handlers, playback controls or a simulated website. No separate approval step
is required inside the normal generation pipeline.

Use [verify.md](references/verify.md) for data, geometry and seek checks, then
inspect rendered frames against the selected style's visual criteria. A technical
pass alone does not establish visual quality. If frames were not inspected, say so.
See [video.md](references/video.md) for preview/export integration.

`examples/construction.json` is an offline fixture for anatomy, grouping and pivots.
`examples/river-street.json` is an offline compatibility fixture. Neither is a stock
subject catalogue or injected into generation prompts. `lib/` contains generic
runtime utilities, not character templates. Preserve their [license](LICENSE).
