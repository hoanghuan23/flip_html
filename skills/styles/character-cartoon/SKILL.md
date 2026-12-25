---
name: character-cartoon
description: Create expressive 2D cartoon illustrations for educational videos, storytelling, comedy, and YouTube content.
---

# Character Cartoon Style

## Purpose

Xeko hosts every shot at image-left. A generated backdrop contains both the themed
scenery and the whiteboard. Aim for 78% of the screen width for the white surface.
Use the board for all explanation, labels, diagrams and animated examples. Keep the
camera locked, feet planted and body still. Only the pointing arm and speaking mouth move.
Choose a single themed outfit and environment, following the user's visual brief.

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
- Keep Xeko’s head and expression still while speaking. Animate the mouth only.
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
Use a separate visible-mouth PNG layer for a speaker that follows narration volume.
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
