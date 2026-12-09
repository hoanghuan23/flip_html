---
name: three-motion
description: Trusted Three.js runtime for catalogued mechanical teaching models.
---

Scenes contain versioned JSON, never generated JavaScript. Use only the model
catalog and `three_schema.py` schema. Model data, runtime and fonts are local and
hash pinned. Each frame is calculated from absolute scene time; no accumulated
simulation, timers, random animation or external requests are allowed.

Use camera offsets from part anchors. Drive distances are metres and wheel angle
is tied to distance/radius. Explosion fractions use authored assembly directions.
Highlights reference exact unique speech cues. Keep narration/audio immutable
during phase edits, and check candidate scenes in Chrome before publication.

The built-in rural railway environment contains profiled steel rails, timber
sleepers, textured ballast with individual stones, wind-swayed verge grass,
broadleaf trees, agricultural plots, grain elevators, fences, utility wires and
three-dimensional cumulus clouds. These are local procedural geometry with a
fixed seed, shared by preview and export. Do not invent environment JSON fields
or promise scenery assets outside this preset. Use a low three-quarter camera
for establishing shots (TRAIN offset around [27, 5.5, 25]) so the horizon and
surroundings remain visible; use part anchors for technical close-ups. Near the
locomotive the rails are straight; the bend is only in the distant background.

The starter diesel-electric assembly has simplified authored internals. Do not
claim exact manufacturer dimensions, power, performance or engineering accuracy.
