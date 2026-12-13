"""Shared action policy and observable motion requirements for generated scenes."""

MOTION_RULES = '''
ACTION ANIMATION (takes priority over generic sprite/presentation advice):
Plan preparation -> contact/action -> follow-through/settle within each action's
existing start/end. Describe the moving joints, support anchors, source/destination
and the instant a prop attaches or releases in action.note. Keep the subject visible
through the action. A physical process is not a fade, a pose dissolve or a rigid
character sliding across the frame. Fade is for editorial transitions, UI and
genuinely appearing/disappearing effects, not picking, cooking, walking or sitting.
Choose render_mode per subject, independently of style. Characters named with @ use
complete reviewed kit PNG/GIF through KitMedia. Do not assemble their body parts.
Other characters use connected native geometry when required.
Plain PNG characters are for static or presentation motion.
Deforming code objects still use native geometry. Keep manipulated props separate.
For walking: alternate stance/swing legs, plant the supporting foot in world
space, swing the other with toe clearance, transfer weight, then settle. Choose
stride cadence from distance and duration. For reaching: shoulder/elbow/wrist
move toward the actual contact; grasp before carrying, release before withdrawing.
For sitting/bending: flex hips/knees while feet stay planted; seat contact precedes
the hold. For hinged props rotate about the actual hinge. Bind held props to hand
coordinates so contact survives every pose change. Use acceleration/deceleration
and secondary motion where motivated, not arbitrary bobbing of the whole body.
Keep move/rotate/scale/fade/morph/loop as the action vocabulary. Morph describes
pose/shape endpoints; animate connected parts or geometry through intermediate
states. It does NOT mean crossfade two full-body stills. Use action.motion:
"articulated" for joint/shape changes, "rigid" for genuinely rigid transport or
rotation, "presentation" only for editorial reveals, labels or expression swaps.
An expression-only PNG swap may use a short dissolve; it cannot stand in for a
physical action.
Do not add story events or change measured timing to demonstrate these rules.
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
    checks = []
    for number, action in enumerate(script['phases'][index - 1]['actions']):
        asset = assets[action['target']]
        mode = action_motion(action, asset)
        if asset.get('animation_mode') == 'kit_media':
            cues = [cue for cue in script['phases'][index - 1].get('character_media', [])
                    if cue.get('assetId') == asset['id'] and cue.get('start', 0) < action['end']
                    and cue.get('end', 0) > action['start']]
            mode = 'articulated' if any(cue['kind'] == 'motion' for cue in cues) else 'rigid'
        if mode == 'presentation' or action['type'] == 'fade':
            continue
        if action['type'] != 'loop' and action['from'] == action['to']:
            continue
        checks.append({'action': number, 'target': action['target'],
                       'key': 'subject:' + action['target'], 'type': action['type'],
                       'start': action['start'], 'end': action['end'],
                       'articulated': mode == 'articulated',
                       **({'kit_media': True} if asset.get('animation_mode') == 'kit_media' else {})})
    return checks
