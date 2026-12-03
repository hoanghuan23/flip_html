---
name: art-svg
description: Guide Art Line using native Motion Canvas nodes and paths only, with thin ink contours, warm paper, coherent proportions and restrained colour. TypeScript and runtime contracts belong to the separate Motion Canvas render-engine skill.
---

# Art Line — line art

Draw the subjects in the user's screenplay using fine ink lines on paper. People,
clothing, animals, machines, architecture and environments follow the brief. There is no fixed
character catalogue, required costume, stock village or imported character code.
The reference images describe visual qualities, not a list of objects to copy.

## Visual target

The default is a detailed editorial ink illustration on warm paper: fine dark
contours, mostly paper-coloured surfaces, carefully observed construction and
small muted colour accents. Large subjects have readable internal structure;
small people and props are complete and share a coherent scale. At preview size
the composition is clear; a closer crop reveals crafted detail rather than a
collection of placeholder shapes.

Use [matching.md](references/matching.md) as the visual benchmark for every scene,
even when the subject is not a street. A colour mentioned in the script identifies
a material; in this style it is usually expressed with a pale wash or a small accent,
not a saturated fill over the entire object. Explicit user colour requirements
still take priority. Keep the actual roof, plant, garment and machine geometry;
do not replace them with generic domes, bubble foliage, icons or empty rectangles.
Quiet subjects can remain quiet; finish the drawing before adding camera effects.

## Build in this order

For screenplay planning in this style, use [planning.md](references/planning.md).
For visual references, use [matching.md](references/matching.md).

1. **Read the shot.** Identify the action, required subjects, their contacts and the
   framing. Preserve source speech, phase boundaries, timing and explicit positions.
2. **Set the composition.** Choose a ground line, subject sizes, door/furniture scale,
   focal area and paper/ink/accent palette. See [scenes.md](references/scenes.md).
3. **Construct the silhouette.** Give each visible subject a complete body and a clear
   pose before texture. For figures and contacts see [figures.md](references/figures.md).
   Adapt the construction to the requested character; do not insert an example person.
4. **Add recognition.** Use clothing, hair, tools, roof structure or machine parts
   that communicate the script. Use [style.md](references/style.md) for line hierarchy
   and colour. Keep fine detail behind the main silhouette.
5. **Articulate the action.** Plan readable poses with supported feet, hands and props.
   Moving a rigid person across the canvas does not depict walking.
6. **Review and correct.** Check the whole shot and crops at the start, middle, end
   and contact/stride poses using [verify.md](references/verify.md). Fix missing or
   disconnected parts and wrong scale before adding detail. A technical pass alone
   is not a visual-quality pass. If no rendered frames were inspected, say so.

## Render engine

Use the [Motion Canvas engine](../../render-engine/motion-canvas/SKILL.md).
Draw every subject entirely with native Motion Canvas nodes, geometry, Path and Txt,
including detailed architecture, vegetation, people and props. Use render_mode code
for every asset. Do not generate, embed or compose PNGs, raster textures, sprites
or uploaded image overlays. Uploaded images are visual references for code drawings only.
Keep one warm paper background. Preserve fine ink contours, natural proportions,
material detail and sparse muted accents in code. Separate independently moving
parts and animate their geometry for articulated movement and pose changes.
The legacy style id art-svg is retained for saved selections only; no SVG renderer
or SVG scene code is used.
