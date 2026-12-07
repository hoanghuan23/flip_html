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

The selected style's asset policy takes priority. Art Line and Data Visualization
allow native Motion Canvas nodes, paths and text only, including supporting
illustrations. Do not import Img or @flip/assets for these styles. Do not generate
or embed images, raster textures, sprites or uploaded image overlays.
For styles that allow images, compose detailed PNG illustrations with geometry, paths and text.
Use Img only with src={asset("EXACT_ID")} after importing {asset} from @flip/assets.
The application provides verified PNG assets, logical sizes and visible alpha bounds.
Do not output URLs, raster data URLs, SVG markup/files or the SVG component.
Use Motion Canvas Path for code-authored paths. Text, numbers and charts stay code.
Separate independently moving parts. Physical actions use connected joint hierarchies
or continuous geometry, with preparation, contact and follow-through. Keep feet
planted during stance and bind carried props to moving hand anchors. Full-body PNG
pose crossfades are only suitable for presentation or expression changes, never as
a replacement for walking, reaching, bending or sitting. In Hybrid styles, human
characters use animation_mode rigged_png: painted PNG layers chosen for the actual
scripted joints and animated by the trusted @flip/rig library. Head follows torso,
hands follow forearms; inactive joints share a layer. Never demand a fixed 15-part
kit or replace illustrated characters with native geometry. rig_capabilities on the
preview lists the available actions; do not invent unsupported motion.
Use RiggedCharacter with rig(id,view); walkTo, poseTo and reachTo own finite joint
animation. Position is the ground midpoint; height is screen pixels. Art Line and
Data Visualization remain native code only and must not import @flip/rig.
Match PNG and code line weights at the final screen size.
For each supplied motion check, use a persistent root key="subject:EXACT_ID" with
the subject's visible parts beneath it. Animate local child joints/geometry for
articulated actions; translating/scaling the entire root alone is insufficient.
Use script-supported data; do not invent statistics. Maintain a stable visual
identity for recurring subjects while adapting framing and action to each phase.

Use explicit finite durations from the supplied phase and measured voice timings.
Keep all generator threads finite and joined; no detached animation threads.
Deterministic replay is required: use Motion Canvas seeded random helpers when
needed, never browser clocks, timers, unseeded randomness or mutable module state.
