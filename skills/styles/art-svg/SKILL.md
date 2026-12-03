---
name: art-svg
description: Design readable SVG illustrations and animation scenes from a screenplay, with thin ink lines, paper space, coherent proportions and restrained colour. Use for the Art SVG video style and custom vector subjects; output scene data for the application's renderer.
---

# Art SVG

Draw the subjects in the user's screenplay. People, clothing, animals, machines,
architecture and environments are authored by the AI as SVG. There is no fixed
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

For screenplay planning before SVG generation, use [planning.md](references/planning.md).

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
5. **Articulate the action.** Split moving limbs/props into named groups and animate
   around joints or use compatible path poses. See [motion.md](references/motion.md).
   Moving a rigid person across the canvas does not depict walking.
6. **Review and correct.** Check the whole shot and crops at the start, middle, end
   and contact/stride poses using [verify.md](references/verify.md). Fix missing or
   disconnected parts and wrong scale before adding detail. A technical pass alone
   is not a visual-quality pass. If no rendered frames were inspected, say so.

## Application output

Return one JSON scene with SVG artwork and explicit timeline tracks, following
[contract.md](references/contract.md). Use `rig: "custom"` for every new actor.
The application inserts uploaded backgrounds, overlays and voiceover itself.
There are no built-in people or automatic gait animations in this contract.

The renderer owns the HTML shell, deterministic `window.renderAt(seconds)`, asset
loading and export. Do not output JavaScript, a Vite project, pointer handlers,
clocks, playback controls, a card frame, or a simulated interactive website.
No separate approval step is required inside the normal generation pipeline.

`examples/construction.json` is an offline technical fixture for anatomy, grouping
and joint pivots. It is not injected into generation prompts: a finished example
person can bias unrelated bodies and clothing toward the same silhouette.
`examples/river-street.json` is an offline compatibility fixture, not the quality
reference and not a source of stock subjects. Supporting `lib/` modules are generic
runtime utilities, not instructions to copy somebody else's characters.
