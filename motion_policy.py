"""Shared action policy and observable motion requirements for generated scenes."""
from character_presets import is_template_character

MOTION_RULES = '''
ACTION ANIMATION (takes priority over generic sprite/presentation advice):
Plan preparation -> contact/action -> follow-through/settle within each action's
existing start/end. Describe the moving joints, support anchors, source/destination
and the instant a prop attaches or releases in action.note. Keep the subject visible
through the action. A physical process is not a fade, a pose dissolve or a rigid
character sliding across the frame. Fade is for editorial transitions, UI and
genuinely appearing/disappearing effects, not picking, cooking, walking or sitting.
Choose render_mode per subject, independently of style. Code characters use connected
native geometry. For PNG articulated human characters use animation_mode rigged_png.
Split painted layers only at joints used by scripted actions;
merge hands with forearms, head with torso, and inactive limb segments. Do not
request a fixed 15-part kit for every character. AI generates those painted layers; the trusted @flip/rig library
animates the skeleton. NEVER redraw illustrated characters as native geometry,
stick figures or generic icons. Preserve the AI's code or PNG choice for each character.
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
physical action. Template character references retain their identity/preset policy;
physical locomotion uses a rig built from those references, not a sliding preset.
For human characters declare rig_type biped. Non-biped characters use rig_type none;
do not force human limbs onto an animal. rig_views may list front, side_left,
side_right, three_quarter_left, three_quarter_right or back; generate only required
views. Use action.rig_view when a shot needs one of those specific views.
Do not add story events or change measured timing to demonstrate these rules.
'''


def action_motion(action, asset):
    """Old scripts acquire sensible defaults without rewriting their source."""
    if action.get('motion'):
        return action['motion']
    if action['type'] == 'fade' or asset.get('category') in ('background', 'ui', 'effect'):
        return 'presentation'
    if action['type'] == 'morph' and (asset.get('template_id') or is_template_character(asset)):
        return 'presentation'  # Existing template presets also encode expressions.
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
        if mode == 'presentation' or action['type'] == 'fade':
            continue
        if action['type'] != 'loop' and action['from'] == action['to']:
            continue
        checks.append({'action': number, 'target': action['target'],
                       'key': 'subject:' + action['target'], 'type': action['type'],
                       'start': action['start'], 'end': action['end'],
                       'articulated': mode == 'articulated',
                       **({'rigged': True} if asset.get('animation_mode') == 'rigged_png' else {})})
    return checks
