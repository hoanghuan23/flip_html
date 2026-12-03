---
name: art-svg
description: Guide the Art SVG line-art style with thin ink contours, warm paper, coherent proportions and restrained colour. Use for visual composition and drawing quality; SVG authoring and runtime contracts belong to the separate SVG render-engine skill.
---

# Art SVG — line art

Draw the subjects in the user's screenplay using fine ink lines on paper. People,
clothing, animals, machines, architecture and environments follow the brief. There is no fixed
character catalogue, required costume, stock village or imported character code.
The reference images describe visual qualities, not a list of objects to copy.

## Visual target

A readable illustration should work at preview size before anyone zooms in:
clear silhouettes, complete subjects, consistent scale, fine structural lines,
small areas of muted colour and enough paper around the focal action.

Use a reference comparison this way: keep the fine roof/lattice rhythm, small
coherent people and paper-filled architecture of the detailed reference. Avoid
the coarse result's oversized people, missing heads, floating clothes, bare stick
limbs, tangled bicycle, thick outlines and wall-sized blocks of colour. These
are construction problems; adding extra paths or a wobble filter will not fix them.
A quiet scene can remain quiet; do not manufacture motion or decoration to fill time.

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

This skill defines the visual style. For SVG code, scene JSON, timeline tracks,
runtime and export, use the separate [SVG engine](../../render-engine/svg/SKILL.md).
The Art SVG name is retained to identify the line-art style used with SVG; SVG
itself does not prescribe a palette, pen weight or subject.
