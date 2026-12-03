# SVG artwork construction

## Coordinates and line widths

The scene canvas is 1920x1080. Actor geometry uses local coordinates, positioned
and scaled by its actor fields. Choose an origin appropriate to the support point;
for grounded figures, feet near `(0,0)` and the body above them are convenient.
The actor SVG wrapper's viewBox does not rescale its children.

Derive local stroke widths from the desired screen-space width and actor scale:
a local stroke of 1.2 at scale 3 becomes 3.6 px. Take the desired width, cap/join
treatment and colours from the selected style rather than from the engine.

## Masking and bounded detail

Use closed filled silhouettes when solid subjects should hide background lines.
For repeated details, `pattern` or local `use` can express tiles, panels or mesh.
Use a `clipPath` sharing the surface outline to keep marks inside that surface.
Clip the detail group and draw the clean contour above it. Clipping does not fix
marks whose direction fails to follow the surface plane.

## Painter order

A later SVG element covers an earlier one. Actors are drawn after the static
scene `svg`, in array order. To place scenery in front of an actor, make that
scenery a separate custom actor later in the array. Static background geometry
cannot cover actors. Do not draw a second static copy of a moving subject.

## Grouping and anatomy

Use stable IDs on body-part groups. The `anatomy` map associates existing SVG IDs
with head, torso and visible limbs; it checks geometry, not artistic proportions.
A portrait can deliberately omit legs as specified in the scene contract.
Construct separate persons even when they share a screenplay asset ID. Put
moving limbs and attached props in named groups for joint rotation or path poses.
Keep IDs and local origins consistent when reusing subjects across phases.
