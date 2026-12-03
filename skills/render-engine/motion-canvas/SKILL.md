---
name: motion-canvas
description: Author script-specific 2D vector illustrations and seekable animations as TypeScript/TSX scenes using the official Motion Canvas library. Use for the application's Motion Canvas renderer.
---

# Motion Canvas render engine

Draw the actual subjects and actions in the screenplay using Motion Canvas nodes.
Take palette, line treatment, scale and composition from the selected visual style
and story. The engine's thumbnail is a catalogue image, not a required HUD, globe
or palette. Motion Canvas is a rendering technology, not a visual style.
Use diagrams, charts, characters or environments as appropriate. Preserve established
subject appearances across phases. Illustrate actions rather than merely showing
labels or sliding a rigid character. Keep Vietnamese text legible, important subjects
inside a 96 px margin on a 1920×1080 canvas, and detail subordinate to the focal action.

Read [the scene contract](references/contract.md) before authoring code. Return one
JSON object with a `code` string containing a complete TSX module. The application
owns project configuration, HTML, playback, fonts, narration and export. Write no
HTML, player UI, file operations, network calls or separate project/config files.

All scene graphics are code-authored geometry, paths and text. Do not use images,
video, external SVG files, raster data URLs or AI-generated sprites. Inline SVG
geometry is allowed only without image, external resource or script references.
Use script-supported data; do not invent statistics. Maintain a stable visual
identity for recurring subjects while adapting framing and action to each phase.

Use explicit finite durations from the supplied phase and measured voice timings.
Keep all generator threads finite and joined; no detached animation threads.
Deterministic replay is required: use Motion Canvas seeded random helpers when
needed, never browser clocks, timers, unseeded randomness or mutable module state.
