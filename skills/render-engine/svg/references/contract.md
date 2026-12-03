# Scene data contract

Return one complete JSON object, without Markdown, comments, arithmetic expressions
or explanations: `{ "svg": "...", "actors": [...], "tracks": [...], "dayNight": ... }`.
SVG quotes/newlines must be escaped as JSON strings. `dayNight` is optional and is
used only when the source asks for a time-of-day change.

## Artwork and actors

`svg` is a complete static SVG with namespace `http://www.w3.org/2000/svg` and
`viewBox="0 0 1920 1080"`. Each moving/independently occluded subject is an actor:

```
{"id":"doctor","asset":"EXACT_SCRIPT_ASSET_ID","rig":"custom","subject":"human",
 "x":600,"y":780,"scale":1.2,"direction":1,"start":0,"end":4,
 "svg":"<svg xmlns=...>...</svg>",
 "anatomy":{"view":"full","head":"doctor-head","torso":"doctor-torso",
  "near_arm":"doctor-arm-n","far_arm":"doctor-arm-f",
  "near_leg":"doctor-leg-n","far_leg":"doctor-leg-f"}}
```

This is a shape/schema sketch, not valid scene JSON to paste as-is. All geometry
must be authored for the actual screenplay. No stock character selection is used.
Actor `(x,y)` is its local origin; choose feet/support near local `(0,0)` and build
upward for grounded figures. The actor SVG wrapper's viewBox does not rescale its
children: positions and path coordinates are already in actor-local units.
`scale` defaults to 1, `direction` to 1, start/end to the phase limits. `direction=-1`
mirrors all the actor's artwork; avoid mirroring readable text with a person.

Use `subject: "human"` and an `anatomy` map for people of any profession/outfit.
Every mapped value is an existing SVG ID inside that actor, not another person's ID.
`view` is `full` or `portrait`. Full figures map head, torso, both arms and both legs.
A portrait maps head, torso and visible arms. `hidden: ["far_arm", "far_leg"]` may
omit truly occluded limbs; never hide the head/torso just to pass validation. Human
silhouettes in a crowd get separate actors/anatomy maps; they may share a script
asset ID. The map helps catch missing parts but cannot certify artistic quality.
Nonhuman characters, animals and objects can use `subject: "other"` and do not need
human anatomy. Do not call a person an object to bypass a failed construction.

SVG allows groups, paths, basic shapes, text, defs, gradients, patterns, clip paths
and local `use`. IDs must be globally unique, stable across poses, and not start
with `art-runtime-`. No script/style/image/filter tags, event handlers, external
URLs or foreignObject. Uploads are inserted by the application.

## Tracks

```
{"target":"doctor-arm-n","property":"rotation","pivot":[12,-80],
 "keyframes":[[0,-8],[0.5,12],[1,-8]],"easing":"smooth"}
```

Actor properties: `x,y,rotation,scale,opacity`. SVG child properties:
`rotation,d,x,y,cx,cy,r,rx,ry,width,height,opacity,stroke-dashoffset`.
These are track properties: initial actor fields do not accept `opacity` or
`rotation`; use a track whose first key sets the initial state. Whole-subject moves,
rotations and scales target the actor's `id`, not its script asset ID or a child.
For a screenplay fade, prefer an `opacity` track on that same actor ID. A track on
a single group wrapping all its artwork is also a whole-subject fade; fading only
one child while visible siblings remain does not satisfy a whole-subject fade.
Ancestor opacities multiply: a hidden wrapper can still hide an actor at opacity 1.
An internal rotation must supply a two-number local pivot. It rotates the target
and all descendants; put attached hands/props under that group. For translation
of a whole subassembly, make it an actor or use compatible `d` poses rather than
setting `x/y` on a `<g>` (those attributes do not translate a group).

Each track has 2-128 increasing `[seconds,value]` pairs inside `[0,phase.duration]`.
One track per target/property. Easing is `linear`, `smooth` or `step`. Numeric values
must be finite literals. Path morphs must keep the same command/coordinate structure.
Budget: at most 80 actors, 500 tracks, 4096 total keys, 12000 SVG elements and 1 MB
scene response. These are ceilings, not complexity targets.

Match explicit script action anchors and timing, including times synchronized to
voiceover. Do not silently change explicit coordinates. Resolve open-ended asset
sizes using the screenplay's framing and selected style's composition guidance.
