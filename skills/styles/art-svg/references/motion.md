# Animate the drawing you constructed

All movement comes from explicit time tracks. New actors are custom SVG; the
renderer does not infer a walk, bicycle mechanism or clothing motion from a name.
Do not call `gait()`, `spring()`, DOM APIs or JavaScript in model output. Express the
poses as JSON keyframes supported by the contract.

## Separate movement from articulation

Actor `x/y` tracks move the whole subject. Named child groups rotate around joint
pivots, and compatible `d` tracks change clothing/limb contours. Use those together
when a person walks, a rider pedals or a tool is operated. A rigid SVG moving left
to right depicts sliding, not walking. Static subjects may remain static when the
source asks them to stand, observe or converse.

For each articulated movement, decide the load-bearing contacts first: a planted
foot, hand on handlebar, foot on pedal, seat under pelvis, tool in hand. Then fit
the limbs and clothing to those constraints. Background translation is not a reason
to swing a stationary person's legs.

## A readable walk

Design contact, down, passing and up poses for both halves of the stride. A planted
foot stays at a stable ground position while the torso moves over it. Lift the
swinging foot only enough to clear the ground. Knees bend between hip and ankle;
they must not detach or reverse accidentally. Arms normally counter the legs,
except a hand that is holding a prop. A long garment follows the knees and partly
occludes legs; its hem must not expose disconnected sticks.

Use enough repeated keys for the requested interval, not just a left/right pose
morphed once over six seconds. A walking adult often makes roughly 1.5-2 steps/s;
adapt to age, outfit and pace. Do not accelerate the stride to cross an entire
frame during a short phase; use less travel, a closer framing or an appropriate cut.
If the allowed track budget is tight, simplify secondary motion before the main
contacts. Do not delete a requested person/action to save output length.

## Cycles and joint rotations

Internal `rotation` tracks need an explicit local `pivot: [x,y]`. Put an entire
hand/tool under the arm group if it should rotate with that arm. A lower limb can
be nested under its upper limb with a knee/elbow pivot. Keep static transforms and
local origins consistent. Reset cycles to the same pose at their boundaries.
For `d` morphs, every key uses identical SVG command letters and number counts;
change coordinates, not topology. Use a few intelligible control points rather
than hundreds of unrelated numbers. Never morph one person into another pose with
a different number of body parts.

For a bicycle, turn wheels by travel/radius and keep feet attached to opposite
pedals. The knees and hips follow those pedal positions. For a boat, keep the
occupant planted on deck while the pole/arm move through a supported push.
For hanging fabric or a held bag, small follow-through should lag the main movement
and settle. It should not wobble continuously without a cause.

## Sample and simplify

Inspect contact poses, half-strides and the beginning/end of each action. Do not
assume a correct first frame implies correct motion. Prefer smooth, legible action
over decorative pulses, excessive sway or dozens of tiny moving details. Background
wind and smoke are secondary and should stay quieter than the focal subject.
