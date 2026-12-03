# Construct arbitrary figures and contacts

These are construction guides, not character templates. They apply to a doctor,
mechanic, elderly person, athlete, cyclist or a person in clothing from any culture.
Let the source determine body type, age, clothing, mobility and visible pose.

## Place a skeleton before clothes

For an ordinary standing adult, a useful local drawing space has the feet near
`y=0` and the top of the head near `y=-100`. Mark the head centre, neck, shoulders,
elbows, wrists, pelvis, knees and ankles before writing the final contours.
Starting proportions, to be adapted rather than copied mechanically:

| Landmark | Approximate local y |
| --- | --- |
| Head top / bottom | -100 / -88 |
| Neck and shoulder line | -86 / -82 |
| Elbows / hands at rest | -64 / -49 |
| Pelvis / knees / feet | -49 / -25 / 0 |

An adult head is normally about 1/8-1/9 of body height in this style. Children have
larger head/body ratios and shorter legs; do not shrink an adult uniformly to
represent a child. Seated, bent and running poses need different landmark positions.
State a deliberate crop or occlusion instead of accidentally omitting a body part.

## Draw a complete silhouette

- Every visible person needs a head, connected neck/shoulder region, torso, arms and
  lower body appropriate to the framing. Faceless means no facial features; it does
  not mean headless. A hat, hair or a sleeve is not a substitute for the head/body.
- Give limbs width using two separated soft contours with a paper fill or a shaped
  silhouette. A long single straight line reads as a stick, not a clothed limb.
- Connect upper/lower limbs at joints. Keep hand-to-prop and foot-to-ground contacts
  explicit. A hand can be economical, but must reach the handle it is meant to hold.
- Add garment volume around the body. Collar, sleeve opening, waist fastening and
  hem should explain how it is worn. Do not draw an empty coat hanging above legs.
- Keep near/far limbs legible with overlap and line weight. Hide a limb only when
  the pose/clothing genuinely occludes it. A side view does not erase every far limb.

Use stable IDs on body-part groups. In this renderer, `anatomy` records which SVG
IDs represent the head, torso and visible limbs; it is a geometry check, not a
preset character definition. A portrait can omit legs deliberately. See the contract.
Split a group of people into separately constructed persons, even when they share
a screenplay asset ID. Never use a single shirt-plus-four-lines symbol for a crowd.

## Clothing and identity

Design the actual requested outfit. A lab coat has lapels, sleeves and a plausible
hem; workwear has distinct trouser/torso masses; a long garment still wraps a body
and has a supported stance. Small recognition details should remain subordinate
to a sound silhouette. Use hair, headwear, posture and restrained accents to keep
individuals distinguishable. Preserve these choices across phases and poses.

Different outfits need different outer contours, not just different hats or badges.
Establish each garment's shoulder width, waist, sleeve volume and hem before seams.
A short work jacket ends near the hips with a visible trouser waist; a lab coat
extends over the thighs; loose overalls join differently at the waist. These are
examples of construction differences, not required costumes. Check adjacent
characters without their accents: their posture, garment length and body masses
should still match their individual descriptions. Keep intentional uniformed
groups consistent when the screenplay calls for them.

## Bicycle, chair and carried props

For a bicycle, locate both wheel centres, equal radii, ground contact, frame,
crank, saddle and handlebars first. Then place the rider's pelvis over the saddle,
hands on the grips and feet on opposite pedals. Bend knees between hip and pedal.
Do not animate a free-floating leg independently of its pedal. Keep wheel size,
frame joints and spoke density coherent with the rider and pen weight.
For seated people, the pelvis must rest on the seat and legs must reach the floor
or intended support. Held tools and bags move with the relevant hand, not the body
centre. A boat occupant's feet belong on the deck, not the water line.

## Choose the right level of detail

First inspect the silhouette without tiny folds. Then inspect the head/neck,
shoulder/arm, hip/knee/foot and hand/prop connections at a crop. Add only details
that survive the intended screen size. Simplify seams and texture before sacrificing
a head, connected limb, readable pose or functional contact.
