# Line, material and visual hierarchy

## Choose a small visual vocabulary

Use warm paper (`#fdfcf8` is a useful default), readable dark ink (`#292824` or
`currentColor`) and one or two muted accent families. The exact palette follows
the script. Paper is a visible material in walls, clothes, ground and sky, not just
an empty margin. For a daylight line drawing, a useful starting point is roughly
70-85% paper/light surfaces; this is an editorial guide, not a pixel quota.
Do not tint every wall beige, every roof grey and the whole sky orange by default.

## Establish three line weights

Choose weights after choosing screen-space subject size. On a 1920x1080 wide shot
with an adult about 100-140 px tall, start around:

| Role | Screen-space width | Purpose |
| --- | --- | --- |
| Main silhouette | 1.1-1.7 px | Read the person or object |
| Structural interior | 0.65-1.0 px | Collar, door frame, roof ridge, bicycle frame |
| Repeated/far detail | 0.35-0.65 px | Tile channels, lattice, seams, distant branches |

Close shots can use a heavier pen. Derive local SVG stroke widths from the actor
scale: a local stroke of 1.2 at scale 3 becomes 3.6 px. Do not enlarge a rough
100-unit sketch to 350 px and keep calling it a fine-line illustration.
Use rounded line ends and joins for organic subjects. Straight structural beams
are appropriate; do not bend every architectural edge to imitate handwriting.
Subtle line variation can help after geometry is correct. Excessive noise makes
small figures muddy and does not add craftsmanship.

## Build recognizable shapes

Use a closed, paper-filled silhouette to hide background lines behind a body,
garment, wall or solid prop. Interior lines explain a form; they must not contradict
its outer contour. Avoid transparent torsos with window grids running through them.

For architecture, build a roof silhouette, ridge, eave and wall before tile channels
or lattice. Repeated details follow the roof/wall boundaries and share a rhythm.
A few credible structural repetitions are better than a large rectangle with a
random grid. Keep a clear doorway or opening that establishes human scale.
For other subjects, choose their equivalent structural cues; do not turn every
scene into Japanese architecture.

Paper-filled does not mean structurally unfinished. A large near wall needs a
credible base, opening frames/reveals and an eave/roof junction. Tile channels
belong inside the roof silhouette and terminate at its ridge/eave; isolated diagonal
ticks floating above a roof are not roof detail. A window's subdividing lines attach
to its frame. A door threshold meets the ground or a visibly supported step.
Spend detail on these attachments before adding grass, clouds or stray hatching.

For repeated surface detail, draw one credible unit, establish its spacing and
bound the repetition to the surface. A local SVG `pattern` or `use` can express
tiles, panels or mesh economically; use a `clipPath` sharing the surface outline
when marks would cross it. Clip the detail group, then draw the clean outer contour
above it. Clipping keeps marks inside a shape; their direction must still follow
the plane. A tiny increase in path count is less useful than the right rhythm.
Do not scatter short diagonal strokes near a roof and assume they depict tiles.

Develop the setting at three scales: the main masses, the joints/openings that
explain construction, then fine repetition on selected surfaces. Broad paper
areas should be balanced by these structured areas. If a facade occupies most of
the shot, two rectangles for windows do not finish it: choose believable frame
depth, supports and material divisions appropriate to that building. Leave the
focal people's silhouettes clear instead of covering every surface with texture.

For a machine, draw its load-bearing structure and attachments before bolts.
For a plant or animal, separate the main mass, supporting limbs/stem and secondary
silhouette. Recognition comes from proportion and attachments, not path count.

## Colour and focus

Keep strong contrast near the action. Distant forms can use lighter strokes or
lower opacity. Use colour on small meaningful elements: a garment panel, tool,
sign, flower or boat trim. Large coloured shapes require a reason in the brief.
Keep light paper areas between adjacent accents so subjects do not merge.

Avoid gradients on solid objects and decorative drop shadows. A restrained sky
or light gradient is allowed when the scene asks for it. Day/night treatment is
optional; do not add it to a static daylight brief. Night must retain readable
silhouettes and enough contrast for small hands, feet and props.

At thumbnail size the viewer should first read the action, then the setting.
At a closer crop, details should support the same forms rather than reveal errors.
If the result is a giant empty box with tiny figures, revise the framing, building
masses/openings and structural detail. Do not solve that by filling the box with colour.
