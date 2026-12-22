"""Shot design shared by image generation and animation; never adds an AI call."""
import copy
import hashlib
import json
import re


DESIGN_RULES = '''
Design the complete shot BEFORE deciding its assets, in this same response.
Plan the performance across the whole take: intent, changing silhouette or
expression, timing, reactions, pauses and motivated secondary/camera motion.
Encode visible beats in timed actions and kit cues. Keep one phase for a
continuous performance unless the screenplay or a real change needs a split.
For each phase add scene_design: {"shot_id":"S1","camera":{"framing":"...","orientation":"...",
"elevation":"..."},"lighting":"...","layout":"...","contacts":["..."],
"layers":[{"id":"ASCII_ID","asset_ids":["ASSET_ID"],"render_mode":"png|code",
"description":"...","visible_surfaces":"...","image_variant":"base"}],"occlusions":[]}. Keep these notes concise and specific to this shot.
Order layers from far to near. Before grouping, trace lines of sight through
each moving character over the entire take. Put fixed objects on opposite
sides of a character in different layers, even if both are stationary. Use
separate logical IDs for a seat behind the actor and a desk in front. Specify
their sizes and screen positions. Maintain plausible knee space and floor contacts
when shown. When the user asks to see the upper body at a desk, frame the head,
hands and surface and let the desk and framing hide the lower body. Preserve
unobstructed silhouettes on each layer.
For separate seated kit poses describe body contacts by anatomy and supporting
surface. Give approximate framing and furniture footprints in layout. Do not
prescribe exact joint coordinates in the cue, contacts or individual assets.
The compositor measures the approved pose and fits separate furniture to it.
For a foreground PNG partially covering a separate kit character, add to
scene_design.occlusions one entry per actor and foreground asset. For each
entry, find the character_media cue in the same phase whose assetId equals
actor. Its interactions must include an entry whose assetId equals occluder
and whose owner is "scene". Use logical asset IDs. Use relation "support"
when the foreground asset supports the actor and "independent" when it
only blocks the view. This example shows the linked fields for a desk that
supports the actor's elbow.
{
  "scene_design": {"occlusions": [{"actor":"PERSON","occluder":"DESK",
    "behind":"thighs behind the desk apron","in_front":"elbow and forearm above the tabletop"}]},
  "character_media": [{"assetId":"PERSON","kind":"pose","view":"front",
    "description":"Ngồi tựa khuỷu tay lên bàn.","start":0,"end":4,
    "continuity":{"start":"sitting","end":"sitting","instruction":"Giữ khuỷu tay tựa trên bàn."},
    "interactions":[{"assetId":"DESK","relation":"support","owner":"scene","start":0,"end":1}]}]
}
Cue start/end are phase seconds. Interaction start/end are fractions of the
cue. Put the foreground PNG after the kit in layers, on transparent pixels,
separate from background and rear supports.
Describe which features cover or remain visible, including body parts crossing
edges. Keep the complete actor in the kit. The renderer masks it after measuring
the actual images. For other layer types describe depth in layout and contacts.
Use [] if no masking is needed.
Reuse shot_id and layer IDs across consecutive beats with the same
view and staging. Change shot_id for a cut or a new perspective, lighting or
spatial arrangement. Choose layers from the union of motion across that shot.
For every independently rendered PNG layer, assign image_variant, a short ASCII
identifier scoped to that asset. Plan these variants across the ENTIRE video.
Reuse the same identifier wherever the existing PNG can be composited, even in
another shot. Pan, zoom, framing, screen position, scale, labels, and code-drawn
effects use the existing image. A screen-space paper texture or other flat
backdrop can keep "base" across every shot. Use a different descriptive identifier
only when the pixels must change, such as a genuinely different object-facing
view, a change of the scenery itself, or different baked lighting. Describe that
visual change in the layer description and visible_surfaces. Keep morph poses in
the actions. Reuse an earlier identifier when returning to the same artwork.
Keep each variant's drawing requirements consistent across all appearances.
Describe framing, orientation, elevation and lighting in optical terms only.
Each layer description specifies just its visible contents, placement and
empty contact anchors. Put cross-layer relationships in layout and contacts
with exact asset IDs. Establish depth/occlusion, illumination and shared
world coordinates, support/contact anchors, fixed regions and changing regions.
For a directional asset whose front/back matters, write visible_surfaces on
its layer. Name what the camera sees and what faces the other subject or stays
hidden. Omit the field for assets without a meaningful facing. Keep the same
wording across beats with the same view of that asset.
For a front-facing character behind an open laptop aimed at them, show the
outer lid to the camera and hide the display. Show the keyboard only where
the camera angle actually reveals it beyond the lid. In a
reverse angle from behind the user the display may be visible. Resolve the
same geometry for screens, books, signs and other directional props. A frontal
shot of the character does not imply a frontal product view of the prop.
For a desktop workstation, give the monitor and keyboard separate IDs and
layers when hands touch the keyboard. Position the keyboard under the hands,
then place the monitor off the face sight line, with the screen facing the
character. A laptop's screen and keyboard remain physically connected.
Give every logical asset its own layer (one ID in asset_ids), including in still
shots. Draw backgrounds and freestanding objects separately from the character.
Keep uploaded images in their original form. Text and charts use editable code.
The kit media may contain a prop only while the character holds or wears it.
For a phone being used in hand or an umbrella being held, mark that interval
owner="actor", relation="held". Supports and freestanding furniture use
owner="scene". Keep a logical layer for every prop so it can be shown on its own
when put down or released. A PNG may use expression poses; continuous
articulation requires code or approved kit motion.
Let emotions motivate appropriate physical acting without adding story events. Explicit stillness and concrete user directions take priority.
Distinguish action.motion expression, articulated, rigid and presentation. A
returning action may have intermediate states in action.via (list of state objects,
including pose when needed), evenly spaced between from/to within existing timing.
camera.view remains the legacy top-down/side/section value; camera.detail preserves
the actual shot. scene_design.camera describes framing, orientation and elevation
independently; a slightly elevated oblique view is not an overhead view.
'''


def camera_context(phase):
    design = phase.get('scene_design', {})
    camera = design.get('camera')
    # The structured design is authoritative. Legacy prose is used only when absent.
    return {'camera': camera or {k: phase.get('camera', {}).get(k) for k in ('view', 'detail')},
            **({'lighting': design['lighting']} if design.get('lighting') else {})}


def actor_occlusions(phase, actor):
    return [rule for rule in phase.get('scene_design', {}).get('occlusions', [])
            if rule['actor'] == actor]


def _occlusion_errors(design, assets, cues):
    rules = design.get('occlusions', [])
    if not isinstance(rules, list):
        return ['occlusions phải là danh sách.']
    layers = design.get('layers', [])
    owners = {aid: i for i, layer in enumerate(layers) for aid in layer['asset_ids']}
    seen, errors = set(), []
    for rule in rules:
        if not isinstance(rule, dict) or not all(isinstance(rule.get(k), str) and rule[k].strip()
                                                for k in ('actor', 'occluder', 'behind', 'in_front')):
            errors.append('occlusions cần actor, occluder, behind và in_front.')
            continue
        actor, front = rule['actor'], rule['occluder']
        if (actor not in owners or front not in owners or (actor, front) in seen
                or assets[actor].get('animation_mode') != 'kit_media'
                or len(layers[owners[actor]]['asset_ids']) != 1):
            errors.append(f'Cặp che khuất {actor}/{front} phải duy nhất và dùng nhân vật kit tách lớp.')
            continue
        seen.add((actor, front))
        layer = layers[owners[front]]
        if (owners[actor] >= owners[front] or layer['render_mode'] != 'png'
                or any(assets[k].get('category') in ('background', 'character')
                       or 'illustration_number' in assets[k] for k in layer['asset_ids'])):
            errors.append(f'{front} cần lớp PNG tiền cảnh riêng sau {actor}, tách khỏi nền.')
        if not any(c['assetId'] == actor and any(i['assetId'] == front and i['owner'] == 'scene'
                                                   for i in c.get('interactions', [])) for c in cues):
            errors.append(f'occlusions khai báo {front} che {actor}. Trong character_media, thêm hoặc sửa '
                          f'interactions của cue có assetId="{actor}" để có mục với '
                          f'assetId="{front}" và owner="scene".')
    return errors


def design_errors(script):
    """Optional additive format: old scripts remain readable and editable."""
    errors = []
    assets = {a['id']: a for a in script.get('assets', [])}
    shot_layers = {}
    for phase in script.get('phases', []):
        if 'scene_design' not in phase:
            continue
        prefix = f"Phase {phase.get('id')}: scene_design "
        design = phase['scene_design']
        if not isinstance(design, dict):
            errors.append(prefix + 'phải là object.')
            continue
        shot = design.get('shot_id')
        if shot is not None and (not isinstance(shot, str) or not shot.strip()):
            errors.append(prefix + 'shot_id phải là chuỗi khác rỗng.')
            continue
        camera = design.get('camera', {})
        if (not isinstance(camera, dict) or any(not isinstance(v, str) for v in camera.values())
                or any(not isinstance(design.get(k, ''), str) for k in ('lighting', 'layout'))
                or not isinstance(design.get('contacts', []), list)
                or any(not isinstance(v, str) for v in design.get('contacts', []))):
            errors.append(prefix + 'camera, lighting, layout hoặc contacts không hợp lệ.')
        layers = design.get('layers', [])
        if not isinstance(layers, list):
            errors.append(prefix + 'layers phải là danh sách.')
            continue
        seen, ids = set(), set()
        cues = phase.get('character_media', [])
        if not isinstance(cues, list) or any(not isinstance(c, dict) for c in cues):
            errors.append(prefix + 'character_media phải là danh sách cue.')
            continue
        invalid_cue = False
        for cue in cues:
            if 'interactions' in cue or 'continuity' in cue:
                from character_composition import CuePlan
                try:
                    CuePlan.model_validate({'phaseId': phase['id'], 'cueIndex': 0,
                                            'interactions': cue.get('interactions'),
                                            'continuity': cue.get('continuity')})
                except ValueError as error:
                    errors.append(prefix + str(error))
                    invalid_cue = True
        if invalid_cue:
            continue
        layer_error_count = len(errors)
        for layer in layers:
            if (not isinstance(layer, dict) or not isinstance(layer.get('id'), str)
                    or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_-]*', layer['id'])
                    or layer['id'] in ids or layer.get('render_mode') not in ('png', 'code')
                    or not isinstance(layer.get('description'), str)
                    or ('visible_surfaces' in layer and (not isinstance(layer['visible_surfaces'], str)
                        or not layer['visible_surfaces'].strip()))
                    or ('image_variant' in layer and (not isinstance(layer['image_variant'], str)
                        or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_-]*', layer['image_variant'])))
                    or not isinstance(layer.get('asset_ids'), list) or not layer['asset_ids']
                    or any(not isinstance(aid, str) or aid not in assets or aid in seen
                           for aid in layer['asset_ids'])
                    or len(set(layer['asset_ids'])) != len(layer['asset_ids'])):
                errors.append(prefix + 'layer cần ID duy nhất, asset hợp lệ không trùng và phương pháp dựng.')
                continue
            ids.add(layer['id'])
            seen.update(layer['asset_ids'])
            members = [assets[aid] for aid in layer['asset_ids']]
            if len(members) > 1 and layer['id'] in assets:
                errors.append(prefix + 'ID cụm phải khác ID asset gốc.')
            if len(members) > 1 and any('illustration_number' in a
                                         or a.get('category') in ('ui', 'effect') for a in members):
                errors.append(prefix + 'không gộp ảnh tải lên, UI/effect vào ảnh mới.')
            kits = [a for a in members if a.get('animation_mode') == 'kit_media']
            if len(members) > 1 and kits:
                if (layer['render_mode'] != 'png' or len(kits) != 1 or len(cues) != 1
                        or cues[0].get('assetId') != kits[0]['id'] or cues[0].get('kind') != 'pose'
                        or any(a.get('category') not in ('background', 'prop', 'object')
                               for a in members if a not in kits)
                        or cues[0].get('continuity', {}).get('start') != cues[0].get('continuity', {}).get('end')
                        or any(item.get('owner') == 'hidden' or item.get('start') != 0
                               or item.get('end') != 1 for item in cues[0].get('interactions', []))):
                    errors.append(prefix + 'ảnh gộp kit chỉ cho phép một tư thế tĩnh và các vật cố định.')
            if shot:
                for aid in layer['asset_ids']:
                    membership = (frozenset(layer['asset_ids']), layer['render_mode'])
                    if shot_layers.setdefault((shot, aid), membership) != membership:
                        errors.append(prefix + f'{aid} đổi lớp trong cùng shot_id. Giữ lớp cho cả chuyển động.')
            if layer['render_mode'] == 'png' and any(a.get('category') in ('ui', 'effect') for a in members):
                errors.append(prefix + 'UI/effect cần lớp code riêng.')
            if len(members) > 1 and layer['render_mode'] == 'png':
                from character_composition import _camera_actions
                from motion_policy import action_motion
                camera_actions = _camera_actions(phase, set(layer['asset_ids']))
                for i, action in enumerate(phase.get('actions', [])):
                    if action['target'] not in layer['asset_ids'] or i in camera_actions:
                        continue
                    mode = action_motion(action, assets[action['target']])
                    if (mode in ('expression', 'articulated') or action.get('via')
                            or (action.get('from') != action.get('to')
                                and not (action['type'] == 'fade' and mode == 'presentation'))):
                        errors.append(prefix + 'cụm PNG tĩnh không được chứa chuyển động độc lập.')
                        break
        if len(errors) == layer_error_count:
            errors.extend(prefix + message for message in _occlusion_errors(design, assets, cues))
        required = {a['target'] for a in phase.get('actions', [])}
        required.update(cue['assetId'] for cue in phase.get('character_media', []))
        if layers and required - seen:
            errors.append(prefix + 'layers thiếu asset có action/cue trong cảnh.')
    return errors


def _locked_view(p):
    design = p.get('scene_design', {})
    camera = design.get('camera', {})
    if p.get('camera', {}).get('motion') != 'static' or not all(
            camera.get(k) for k in ('orientation', 'elevation')):
        return None
    return (tuple(camera[k].split(',', 1)[0].strip() for k in ('orientation', 'elevation')),
            [(layer['asset_ids'], layer['render_mode']) for layer in design.get('layers', [])])


def shot_keys(script):
    """Use explicit continuity. Older designs can share a locked view on an expression beat."""
    keys = {}
    previous = None
    for phase in script['phases']:
        design = phase.get('scene_design', {})
        key = ('shot', design['shot_id']) if design.get('shot_id') else ('phase', phase['id'])
        if previous and not design.get('shot_id') and not phase.get('branch_from'):
            view = _locked_view(phase)
            if (view and view == _locked_view(previous) and phase.get('actions')
                    and all(a.get('motion') == 'expression' for a in phase['actions'])
                    and not previous.get('scene_design', {}).get('shot_id')):
                key = keys[previous['id']]
        keys[phase['id']] = key
        previous = phase
    return keys


def kit_layer(phase, actor):
    return next((layer for layer in phase.get('scene_design', {}).get('layers', [])
                 if actor in layer['asset_ids'] and len(layer['asset_ids']) > 1), None)


def pose_furniture(script, phase):
    """Identify independently placeable supports of a stationary seated pose."""
    cues = phase.get('character_media', [])
    if len(cues) != 1 or cues[0]['kind'] != 'pose' or cues[0].get('static_composite'):
        return []
    cue = cues[0]
    posture = cue.get('continuity', {})
    if posture.get('start') != 'sitting' or posture.get('end') != 'sitting':
        return []
    design = phase.get('scene_design', {})
    if not design.get('camera') or phase.get('camera', {}).get('motion', 'static') != 'static':
        return []
    layers = design.get('layers', [])
    separate = {layer['asset_ids'][0] for layer in layers
                if len(layer['asset_ids']) == 1 and layer['render_mode'] == 'png'}
    supports = {i['assetId'] for i in cue.get('interactions', [])
                if i['owner'] == 'scene' and i['relation'] == 'support'}
    subjects = supports | {cue['assetId']}
    if not subjects <= separate:
        return []
    assets = {a['id']: a for a in script['assets']}
    if not any(assets[k]['category'] == 'background' for k in supports):
        return []
    if any(a['target'] in subjects and a.get('motion') != 'presentation'
           for a in phase.get('actions', [])):
        return []
    # A shared take may depend on the same fixed support across several beats.
    shots = shot_keys(script)
    if list(shots.values()).count(shots[phase['id']]) > 1:
        return []
    return sorted(k for k in supports if assets[k]['category'] == 'object')


def phase_layers(script, phase):
    """Resolve shot-specific methods without changing shared character identity."""
    from motion_policy import action_motion
    assets = {a['id']: a for a in script['assets']}
    layers = phase.get('scene_design', {}).get('layers') or [
        {'id': a['id'], 'asset_ids': [a['id']], 'render_mode': a.get('render_source_mode', a.get('render_mode',
         'code' if a.get('category') in ('ui', 'effect') else 'png')),
         'description': a.get('description', '')} for a in script['assets']
        if not a.get('phase_ids') or phase['id'] in a['phase_ids']]
    shot_id = phase.get('scene_design', {}).get('shot_id')
    take = [p for p in script['phases'] if p.get('scene_design', {}).get('shot_id') == shot_id] if shot_id else [phase]
    result = []
    for source in layers:
        row = copy.deepcopy(source)
        row['reason'] = 'scene_design' if phase.get('scene_design', {}).get('layers') else 'legacy asset choice'
        members = [assets[aid] for aid in row['asset_ids']]
        if len(members) > 1 and any(a.get('animation_mode') == 'kit_media' for a in members):
            row['kit_actor'] = next(a['id'] for a in members if a.get('animation_mode') == 'kit_media')
            row['reason'] = 'reviewed fixed kit arrangement'
        if len(members) == 1:
            asset = members[0]
            if asset.get('animation_mode') == 'kit_media' or 'illustration_number' in asset:
                row['render_mode'] = 'png'
            elif (asset.get('category') == 'character' and row['render_mode'] == 'png'
                  and any(a['target'] == asset['id'] and action_motion(a, asset) == 'articulated'
                          for beat in take for a in beat.get('actions', []))):
                row.update(render_mode='code', reason='continuous articulation requires native geometry',
                           requested_mode='png')
        result.append(row)
    # A composed kit owns the complete object only if every cue covers it.
    # A handoff keeps its independently gated layer.
    for actor in sorted({c['assetId'] for c in phase.get('character_media', [])}):
        cues = [c for c in phase['character_media'] if c['assetId'] == actor]
        if not script.get('character_composition_version'):
            continue
        owned = set.intersection(*[{i['assetId'] for i in c.get('interactions', [])
                                    if i['owner'] == 'actor' and i['start'] == 0 and i['end'] == 1}
                                   for c in cues])
        if not owned:
            continue
        for row in result:
            if actor in row['asset_ids']:
                row['included_props'] = sorted(owned)
        result = [row for row in result if not set(row['asset_ids']) <= owned]
    return result


def _image_view_key(asset, context, phase):
    """For older plans, compare the optical requirements of an isolated layer."""
    camera = context.get('camera', {})
    relations = context.get('relations_reference_only', {})
    surfaces = context.get('visible_surfaces')
    camera_view = phase.get('camera', {}).get('view')
    if surfaces and camera_view and asset['category'] in ('background', 'object', 'prop'):
        # A declared local surface is the layer's own view. Scene-wide framing,
        # lighting and staging notes can vary while these pixels stay reusable.
        return json.dumps({'view': camera_view, 'visible_surfaces': ' '.join(surfaces.casefold().split())},
                          sort_keys=True, ensure_ascii=False)
    view = {key: value for key, value in camera.items() if key != 'framing'}
    visual = {'camera': view, 'lighting': context.get('lighting'),
              'visible_surfaces': surfaces}
    if asset['category'] == 'character':
        visual['contacts'] = relations.get('contacts', [])
    if not surfaces or asset['category'] == 'character':
        # Older plans may encode appearance or facing in the layer description.
        visual['placement'] = relations.get('layer', '')
    return json.dumps(visual, sort_keys=True, ensure_ascii=False)


def image_layers(script, *, legacy=False):
    """Image recipes with phase membership. A view change creates a new physical ID."""
    from png_assets import asset_spec
    assets = {a['id']: a for a in asset_spec(script)}
    recipes = {}
    previous_context = {}
    shots = shot_keys(script)
    foreground = {(shots[p['id']], rule['occluder']) for p in script['phases']
                  for rule in p.get('scene_design', {}).get('occlusions', [])}
    fixed = {}
    shared = {}
    for phase in script['phases']:
        shot_context = camera_context(phase)
        if not any(shot_context.get('camera', {}).values()) and not shot_context.get('lighting'):
            shot_context = previous_context
        previous_context = shot_context
        for layer in phase_layers(script, phase):
            if layer['render_mode'] != 'png':
                continue
            members = [assets[aid] for aid in layer['asset_ids']]
            combined = len(members) > 1
            if not combined and members[0].get('animation_mode') == 'kit_media':
                continue
            if combined:
                background = any(a.get('category') == 'background' for a in members)
                asset = {'id': layer['id'], 'name': layer['id'],
                         'category': 'background' if background else 'object',
                         'description': layer['description'], 'render_mode': 'png', 'poses': [],
                         'image_size': [1920, 1080] if background else [1536, 1024],
                         'included_assets': members}
                if layer.get('kit_actor'):
                    cue = phase['character_media'][0]
                    asset.update(kit_actor=cue['assetId'], kit_pose=cue['description'], kit_view=cue['view'])
            else:
                asset = copy.deepcopy(members[0])
            context = {} if 'illustration_number' in asset else shot_context
            if phase.get('scene_design', {}).get('layers') and 'illustration_number' not in asset:
                design = phase['scene_design']
                contacts = design.get('contacts', [])
                context = {**context, 'relations_reference_only': {
                    'layout': design.get('layout', ''), 'layer': layer['description'],
                    'contacts': [c for c in contacts if any(aid in c for aid in layer['asset_ids'])
                                 or not any(aid in c for aid in assets)]}}
                if layer.get('visible_surfaces'):
                    context['visible_surfaces'] = layer['visible_surfaces']
                if any((shots[phase['id']], aid) in foreground for aid in layer['asset_ids']):
                    context['foreground'] = True
                identity = (shots[phase['id']], tuple(sorted(layer['asset_ids'])),
                            asset.get('kit_pose'), asset.get('kit_view'), layer.get('visible_surfaces'))
                variant = layer.get('image_variant') if not legacy and not combined else None
                if not legacy:
                    identity += (variant, bool(context.get('foreground')))
                asset, context = fixed.setdefault(identity, (asset, context))
                if variant is not None:
                    context = {**context, 'image_variant': variant}
                if not legacy and not combined and not context.get('foreground'):
                    # Keep the first drawing requirements for a reusable PNG. The
                    # phase still owns its own framing, placement and animation.
                    if variant is not None:
                        key = (asset['id'], 'variant', variant)
                    else:
                        key = (asset['id'], 'view', _image_view_key(asset, context, phase))
                    asset, context = shared.setdefault(key, (asset, context))
            recipe = {'asset': asset, 'context': context}
            key = json.dumps(recipe, sort_keys=True, ensure_ascii=False)
            if key not in recipes:
                recipes[key] = {**asset, 'source_id': asset['id'], 'asset_ids': layer['asset_ids'],
                                'phase_ids': [], 'camera_views': [context] if context else [],
                                'explicit_membership': bool(phase.get('scene_design', {}).get('layers'))}
            recipes[key]['phase_ids'].append(phase['id'])
    rows = list(recipes.values())
    for row in rows:
        poses = {state.get('pose') for phase in script['phases'] if phase['id'] in row['phase_ids']
                 for action in phase.get('actions', []) if action['target'] == row['source_id']
                 and action['type'] == 'morph'
                 for state in [action['from'], *action.get('via', []), action['to']]}
        row['poses'] = [p for p in row['poses'] if p['description'] in poses]
        if sum(other['source_id'] == row['source_id'] for other in rows) > 1:
            token = hashlib.sha256(json.dumps({k: v for k, v in row.items() if k != 'phase_ids'},
                                              sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:12]
            row['id'] += '--view-' + token
            row['explicit_membership'] = True
            row['poses'] = [{**p, 'id': row['id'] + '--pose-' + str(i)}
                            for i, p in enumerate(row['poses'], 1)]
    return rows
