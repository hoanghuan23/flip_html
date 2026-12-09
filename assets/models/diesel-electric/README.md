# Diesel-electric teaching assembly

Exterior source: https://tevy.dev/models/diesel-locomotive/v1/lod0.glb

Author: tevy.dev. Source copyright declares **CC0 1.0**:
https://creativecommons.org/publicdomain/zero/1.0/

`source.glb` is the pinned original download. Its SHA-256 is recorded in
`catalog.json`. The original has separate bogies/wheelsets, a single body mesh,
and no teaching internals. The derivative partitions the exterior, removes KTX
textures, and adds simplified diesel, generator, cooling, traction and brake
assemblies. It is an explanatory model, not a manufacturer/CAD replica. The
authored additions are also dedicated to CC0 1.0.

Rebuild after `cd frontend && npm ci`:

```sh
node frontend/scripts/prepare-diesel-model.mjs
```

The catalog records units, anchors, wheel radii, rotation axes and safe explosion
directions. New model revisions must regenerate the hash and pass the browser
cutaway, reassembly and seek tests before publication.
