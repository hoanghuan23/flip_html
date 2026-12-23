"""Shared action policy and observable motion requirements for generated scenes."""

MOTION_RULES = '''
ACTION ANIMATION (takes priority over generic sprite/presentation advice):
Plan meaningful preparation, execution and settling within the action window. Use
action.note for direction, source/destination, moving parts, contact or release when
they affect the visible result. Describe simple actions briefly; complex actions need
distinct drawable states at changes of direction, contact or shape. Keep the subject
visible throughout. Fade is for editorial reveals or genuinely appearing/disappearing
subjects and effects; physical actions require visible physical motion.
Choose render_mode per subject within the capabilities of the selected style.
Animate code characters with connected native geometry. Use the declared media contract
for image characters and keep their appearance, scale and anchors consistent.
PNG characters can hold a pose, move rigidly or change expression through matched poses.
Deforming code objects use native geometry. Separate props needing independent control,
respecting kit ownership.
For walking: alternate stance/swing legs, plant the supporting foot in world
space, swing the other with toe clearance, transfer weight, then settle. For reaching: shoulder/elbow/wrist
move toward the actual contact; grasp before carrying, release before withdrawing.
For sitting/bending: flex hips/knees while feet stay planted; seat contact precedes
the hold. For hinged props rotate about the actual hinge. Bind held props to hand
coordinates so contact survives every pose change. Use acceleration/deceleration
and secondary motion where motivated, not arbitrary bobbing of the whole body.
Keep move/rotate/scale/fade/morph/loop as the action vocabulary. Morph describes
pose/shape endpoints. Render the intermediate action with connected geometry or
with planned image poses where the approved media supports them. Use action.motion:
"articulated" for joint/shape changes, "rigid" for genuinely rigid transport or
rotation, "expression" for expression-only poses, "presentation" for editorial reveals/labels.
An expression-only PNG swap may use a short dissolve; it cannot stand in for a
physical action.
Preserve story events and timing. Each motion has its own active interval; coordinate
other assets with it and hold its final visible state until the next planned change.
Use one stable pose for a hold, including after a one-shot action or across phase
boundaries. Animate secondary motion only when requested or motivated by the action.
'''


def action_motion(action, asset):
    """Old scripts acquire sensible defaults without rewriting their source."""
    if action.get('motion'):
        return action['motion']
    if action['type'] == 'fade' or asset.get('category') in ('background', 'ui', 'effect'):
        return 'presentation'
    if action['type'] == 'morph' or (asset.get('category') == 'character'
                                     and action['type'] in ('move', 'loop')):
        return 'articulated'
    return 'rigid'


def articulated_assets(script):
    assets = {a['id']: a for a in script['assets']}
    return {action['target'] for phase in script['phases'] for action in phase['actions']
            if action_motion(action, assets[action['target']]) == 'articulated'}


def motion_checks(script, index):
    assets = {a['id']: a for a in script['assets']}
    phase = script['phases'][index - 1]
    grouped = {aid for layer in phase.get('render_plan', [])
               if layer['render_mode'] == 'png' and len(layer['asset_ids']) > 1
               for aid in layer['asset_ids']}
    grouped.update(aid for group in script.get('character_static_composites', [])
                   if phase.get('id') in group['phaseIds'] for aid in [group['actorId'], *group['assetIds']])
    checks = []
    for number, action in enumerate(phase['actions']):
        if action['target'] in grouped:
            continue  # Validated fixed arrangements only receive camera/reveal transforms.
        asset = assets[action['target']]
        mode = action_motion(action, asset)
        if asset.get('animation_mode') == 'kit_media':
            cues = [cue for cue in script['phases'][index - 1].get('character_media', [])
                    if cue.get('assetId') == asset['id'] and cue.get('start', 0) < action['end']
                    and cue.get('end', 0) > action['start']]
            mode = 'articulated' if any(cue['kind'] == 'motion' for cue in cues) else (
                'expression' if mode == 'expression' else 'rigid')
        if mode == 'presentation' or action['type'] == 'fade':
            continue
        if (action['type'] != 'loop' and action['from'] == action['to']
                and not action.get('via') and action.get('motion') not in ('expression', 'articulated')):
            continue
        checks.append({'action': number, 'target': action['target'],
                       'key': 'subject:' + action['target'], 'type': action['type'],
                       'start': action['start'], 'end': action['end'],
                       'articulated': mode == 'articulated',
                       'expression': mode == 'expression',
                       'sample_fractions': sorted({0, .5, .98, *(
                           (i + 1) / (len(action.get('via', [])) + 1)
                           for i in range(len(action.get('via', []))))}),
                       **({'kit_media': True} if asset.get('animation_mode') == 'kit_media' else {}),
                       **({'image_pose': True} if asset.get('animation_mode') == 'image_pose'
                           and action['type'] == 'morph' else {})})
    for cue_index, cue in enumerate(phase.get('character_media', [])):
        if cue['kind'] != 'motion' or cue['assetId'] in grouped:
            continue
        if any(check['target'] == cue['assetId'] and check['start'] <= cue['start']
               and check['end'] >= cue['end'] for check in checks):
            continue
        checks.append({'action': f'cue:{cue_index}', 'target': cue['assetId'],
                       'key': 'subject:' + cue['assetId'], 'type': 'loop',
                       'start': cue['start'], 'end': cue['end'], 'articulated': True,
                       'kit_media': True, 'sample_fractions': [0, .5, .98]})
    for check in checks:
        if check.get('kit_media'):
            fades = [[a['start'], a['end']] for a in phase['actions']
                     if a['target'] == check['target'] and a['type'] == 'fade'
                     and a['from'].get('opacity') != a['to'].get('opacity')
                     and a['start'] < check['end'] and a['end'] > check['start']]
            if fades:
                check['fades'] = fades
    return checks
