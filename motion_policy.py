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
Choose render_mode per subject, independently of style. Characters named with @ use
complete reviewed kit PNG/GIF through KitMedia. Do not assemble their body parts.
Other characters use connected native geometry when required.
Do not generate character body-part PNGs, infer a rig from a full-body image, or set
animation_mode rigged_png. Plain PNG characters are for static or presentation motion.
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
physical action. Template character references retain their identity/preset policy.
Do not add story events or change measured timing to demonstrate these rules.
'''


def action_motion(action, asset):
    """Old scripts acquire sensible defaults without rewriting their source."""
    if action.get('motion'):
        return action['motion']
    if action['type'] == 'fade' or asset.get('category') in ('background', 'ui', 'effect'):
        return 'presentation'
    if action['type'] == 'morph' and asset.get('animation_mode') != 'kit_media' and (asset.get('template_id') or is_template_character(asset)):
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
                       **({'template_kit': True} if asset.get('animation_mode') == 'template_kit' else {}),
                       **({'kit_media': True} if asset.get('animation_mode') == 'kit_media' else {}),
                       **({'rigged': True} if asset.get('animation_mode') == 'rigged_png' else {})})
    # A run preset is a cycle, not a single morph followed by a frozen frame.
    # Check the tail separately when the last planned pose still requires running.
    from character_presets import load_character_presets
    run_kits = {key for key, kit in load_character_presets().get('kits', {}).items()
                if len(kit.get('parts', {}).get('leg_L_poses', [])) > 1}
    phase = script['phases'][index - 1]
    from character_assets import phase_assets
    visible_characters = {asset['id'] for asset in phase_assets(script, phase)}
    for asset in assets.values():
        if asset.get('animation_mode') != 'template_kit' or asset['id'] not in visible_characters:
            continue
        morphs = sorted((action for action in phase['actions'] if action['target'] == asset['id']
                         and action['type'] == 'morph' and action['to'].get('preset_id')),
                        key=lambda action: action['end'])
        final = morphs[-1]['to']['preset_id'] if morphs else asset.get('preset_id')
        if final in run_kits:
            start = max(phase['duration'] * .8, morphs[-1]['end'] if morphs else 0)
            if phase['duration'] - start > .1:
                checks.append({'action': 'run_tail', 'target': asset['id'], 'key': 'subject:' + asset['id'],
                               'type': 'loop', 'start': start, 'end': phase['duration'],
                               'articulated': True, 'template_kit': True, 'running': True})
    return checks
