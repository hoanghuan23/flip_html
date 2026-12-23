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

Each screenplay asset's render_mode takes priority over style-wide method restrictions.
Styles control appearance only. Draw code assets with native geometry and compose
PNG illustrations from the supplied manifest, in every style.
Use Img only with src={asset("EXACT_ID")} after importing {asset} from @flip/assets.
The application provides verified PNG assets, logical sizes and visible alpha bounds.
Do not output URLs, raster data URLs, SVG markup/files or the SVG component.
Use Motion Canvas Path for code-authored paths. Text, numbers and charts stay code.
Separate independently moving parts. Physical actions use connected joint hierarchies
or continuous geometry, with preparation, contact and follow-through. Keep feet
planted during stance and bind carried props to moving hand anchors. Full-body PNG
pose crossfades are only suitable for presentation or expression changes, never as
a replacement for walking, reaching, bending or sitting. Characters named with @
use complete reviewed PNG poses and motion frames through KitMedia. Other characters
use native connected geometry for physical joint motion.
Match PNG and code line weights at the final screen size.
For each supplied motion check, use a persistent root key="subject:EXACT_ID" with
the subject's visible parts beneath it. Animate local child joints/geometry for
articulated actions; translating/scaling the entire root alone is insufficient.
KitMedia already supplies that root and its key. Do not wrap it in another node
with the same key. Give additional instances of the same asset unique explicit keys.
Use script-supported data; do not invent statistics. Maintain a stable visual
identity for recurring subjects while adapting framing and action to each phase.

Use explicit finite durations from the supplied phase and measured voice timings.
Keep all generator threads finite and joined; no detached animation threads.
Deterministic replay is required: use Motion Canvas seeded random helpers when
needed, never browser clocks, timers, unseeded randomness or mutable module state.
