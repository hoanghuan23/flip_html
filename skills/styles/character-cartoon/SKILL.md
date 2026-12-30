---
name: character-cartoon
description: Create expressive 2D cartoon illustrations for educational videos, storytelling, comedy, and YouTube content.
---

# Character Cartoon Style

## Purpose

Xeko hosts every shot at image-left. A generated backdrop contains both the themed
scenery and the whiteboard. The board is the main area of the frame; Xeko stays at the
left and is never covered by it.
Use the board for all explanation, labels, diagrams and animated examples. Keep the
camera locked, feet planted and body still. Only the pointing arm and speaking mouth move.
Choose a single themed outfit and environment, following the user's visual brief.

Short-form video: total narration 45–60 seconds, always under 90 seconds. When the
source is long, keep the 3–5 most important points.

## Golden references

Open and study the frames in `references/golden/` before planning and before every
self-review. They set the standard for the board layout, colors, chart types and
type hierarchy. Never copy their text, numbers, brand or topic into a new video.

- `01-title-board.jpg`: opening title on the board, accent-colored product name.
- `02-donut-callout.jpg`: donut with a highlighted share and callout labels.
- `03-column-compare.jpg`: two-series column comparison with legend and delta badge.
- `04-bar-ranking.jpg`: horizontal ranking bars, the subject highlighted in red.
- `05-kpi-rings.jpg`: three KPI cards with progress rings and counted values.
- `06-flow-gauge.jpg`: small process flow above a semicircle gauge.

## Board content

- White board card on a light surface, generous padding, thin light-grey dividers.
- Title at top-left in dark navy `#1E2A3A`, bold, with a short red vertical bar
  `#D61F3C` before it; an optional small grey subtitle below.
- Red `#D61F3C` marks the main value or the subject; slate grey `#5B6B80` marks
  comparison values; light grey `#E6EAF0` for tracks and empty states.
- Prefer donuts, columns, ranking bars, KPI cards with rings, gauges and small flows.
  Big numbers are bold; units and labels are small grey text.

## Beat transitions (mandatory)

At each new idea on the board: dim the previous content (fade to low opacity or out),
then build the new content step by step on the narration cue: bars and rings grow
from zero, numbers count up to their value, labels appear after their marks. Never
swap the whole board content in a single hard cut.

## Presenter poses (mandatory)

The kit supplies only one standing reference (`source.png`, arms down). Before
building phases, generate from it, as the identity reference, at least one extra
full-body Xeko image on a transparent background with the same outfit, scale and
foot position: the arm nearest the board raised and pointing toward the board.
Optionally add one expression pose (surprised or happy) for the key conclusion.
Review each generated pose against `source.png` for identity before use.

Switch to the pointing pose when the board builds a new idea or highlights a value,
hold it during that build, then return to the standing pose. Feet, position and
scale never change between poses. A video where Xeko keeps a single pose from start
to end fails review.

## Lip sync (mandatory)

`request_tts` returns `mouth_states`: one character per 1/`mouth_fps` second from
the start of that narration audio, `0` closed, `1` half open, `2` open.

For every Xeko pose image used while he speaks, generate two edits of that exact
image that change only the mouth: half open and open. Crop the same small rectangle
around the mouth (lips plus a little surrounding skin) from both edits and place
these patches as a mouth layer exactly over the mouth of the base pose; the base
image keeps its own closed mouth. Drive the layer from `mouth_states` at the
narration time inside the phase: `0` hides the patch, `1` shows the half-open
patch, `2` the open one. The mouth stays closed during pauses and outside the
narration. Check a frame inside a word and one inside a pause: the patch must sit
exactly on the face, with no visible seam, colour shift or outline jump.

## Visual Style

- 2D digital cartoon illustration.
- Thick, smooth black outlines.
- Clean and simplified geometric shapes.
- Large heads and compact bodies.
- Expressive facial features.
- Bright, saturated colors.
- Flat coloring with minimal cel shading.
- Clear, restrained pointing gestures.
- Clean silhouettes and readable compositions.
- Minimal unnecessary visual details.

## Character Rendering

- Preserve the identity of the supplied character.
- Use character templates and reference images when available.
- Keep facial structure, hairstyle, and body proportions consistent.
- Keep Xeko’s head and expression still while speaking. Animate the mouth from
  `mouth_states` (see Lip sync).
- Use natural cartoon anatomy.
- Avoid duplicated limbs, ears, fingers, or facial features.
- Keep accessories and clothing visually readable.

## Expressions

Support a wide range of emotions:

- Happiness
- Sadness
- Anger
- Fear
- Surprise
- Confusion
- Disgust
- Embarrassment
- Suspicion
- Excitement
- Exhaustion
- Sarcasm
- Confidence
- Panic

Use facial expressions, body gestures, and comic symbols to communicate emotions clearly.

## Visual design

- Pick the focal subject according to the intent of the beat.
- Use clear and readable poses.
- Use simple backgrounds unless the scene requires detail.
- Avoid unnecessary objects and visual clutter.
- Keep important elements inside the frame.
- Ensure the illustration remains readable at thumbnail size.
- Use hierarchy, typography, alignment, color roles, graphic density and
  visual continuity to communicate the idea. See `references/visual-design.md`
  for guidance on designing and reviewing the rendered picture and graphic motion.

## Scene Adaptation

Adapt the character to the scene using:

- Context-specific costumes.
- Relevant props.
- Appropriate facial expressions.
- Keep the presenter stationary and indicate the board with one forearm.
- Historical or fictional settings.
- Supporting cartoon characters.
- Educational visual elements.

## Character Consistency

When a character template is provided, follow its identity rules.

The style controls visual rendering, not character identity.

Never replace the supplied character with another mascot or a generic character.

## Avoid

- Photorealistic rendering.
- Realistic human anatomy.
- Complex textures.
- Heavy gradients.
- Excessive lighting effects.
- Unnecessary 3D rendering.
- Inconsistent outline thickness.
- Unrequested character redesigns.
- Watermarks and unwanted text.

## Prompt Suffix

Expressive 2D cartoon illustration, thick clean black outlines,
bright flat colors, minimal cel shading, exaggerated facial
expressions for illustrated subjects, simplified geometric shapes,
clean silhouette, humorous educational cartoon aesthetic,
consistent character identity, professional digital illustration.

## Motion Canvas animation adaptation

Use complete reviewed PNG poses and motion frames through KitMedia for characters
named with @. Preserve their identity and the requested outfit. Use transparent
PNG pose layers for other characters. Show expression changes with matching facial
poses. Give articulated actions distinct intermediate poses, and animate whole-layer
position separately when the character travels.
Lip-sync the speaker with the mouth patch layer described in Lip sync.
Animate supporting objects independently and bind held props
to hand anchors. Do not replace the physical action with a full-body pose dissolve.
Use the requested canvas size;
the example preview is 1920×1080 even when a source storyboard is vertical.
Keep narration/player controls outside the animation canvas. Match timeline
beats to measured voice segments; preserve backward seeking and replay.
Use 5–8 px outlines for supporting code-authored objects on a 1080 px canvas and
96 px margins for important content. Intentional character close-ups and
full-bleed scenery may extend beyond those margins.

Use the Motion Canvas render engine. Character sprites retain kit references.
Detailed props and scenery may be PNG; labels, numbers, arrows and simple effects
are code-authored nodes. Never compose scenes using SVG markup or SVG files.
