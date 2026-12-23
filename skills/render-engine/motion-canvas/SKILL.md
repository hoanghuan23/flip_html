---
name: motion-canvas
description: Author script-specific 2D illustrations and seekable animations as TypeScript/TSX scenes using the official Motion Canvas library. Use for the application's Motion Canvas renderer.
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

Follow the validated render_mode for each layer and the selected style's capabilities.
Draw code assets with native geometry. Compose PNGs from the supplied manifest.
Animate detailed PNG artwork with transforms; place independent text, numbers,
simple icons and effects on separate native layers, including inside displays.
Use Img only with src={asset("EXACT_ID")} after importing {asset} from @flip/assets.
The application provides verified PNG assets, logical sizes and visible alpha bounds.
Do not output URLs, raster data URLs, SVG markup/files or the SVG component.
Use Motion Canvas Path for code-authored paths. Text, numbers and charts stay code.
Separate independently moving parts. For physical actions, show preparation,
contact and follow-through through the approved rendering method. Keep feet
planted during stance and bind carried props to moving hand anchors.
Match PNG and code line weights at the final screen size.
For each supplied motion check, use a persistent root key="subject:EXACT_ID" with
the subject's visible parts beneath it. Animate local child joints/geometry for
articulated code actions. Image-pose subjects use the pose contract supplied for
the phase. Give additional instances of the same asset unique explicit keys.
Use script-supported data; do not invent statistics. Maintain a stable visual
identity for recurring subjects while adapting framing and action to each phase.

Use explicit finite durations from the supplied phase and measured voice timings.
Keep all generator threads finite and joined; no detached animation threads.
Deterministic replay is required: use Motion Canvas seeded random helpers when
needed, never browser clocks, timers, unseeded randomness or mutable module state.
