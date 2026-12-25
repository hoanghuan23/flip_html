"""Shot design shared by image generation and animation; never adds an AI call."""
import copy
import hashlib
import json
import math
import re

from pydantic import ValidationError


DESIGN_RULES = '''
Design the complete shot BEFORE deciding its assets. Stage the performance across the take:
intent, visible beats, and motivated changes in pose, expression, or camera. A continuous
take can span existing phases; preserve source phases and avoid unnecessary cuts.

Use scene_design.camera for optical framing, orientation and elevation, with lighting for
visible illumination. camera.view stays top-down, side or section for compatibility;
camera.motion describes the whole-scene camera; movement within a screen, diagram, or subject
belongs to its actions. camera.detail adds optical directions. An elevated oblique view is
not overhead. Use layout for relative scale, depth, placement and facing; contacts name relevant
supports and interaction surfaces with exact asset IDs. Infer orientation from that staging:
distinguish image-left/right, anatomical left/right, and direction of travel. Specify body facing,
gaze, active limb, reach and contact only when they affect the visible result. Keep silhouettes
and clearances readable at the important beats.
Use only string values inside scene_design.camera. Write lighting and layout as strings,
and contacts as an array of strings, one description per contact (or [] if none).

Layers run from far to near. Use one logical asset per layer in new scripts; a fixed arrangement
can be described as one asset when no member needs independent control, contact, occlusion,
alignment or editing. Include all visible assets, including still subjects, foreground supports,
and every action or kit cue target. Keep separately owned objects out of the other layers.
Layer fields are id, asset_ids, render_mode and description. Description adds shot-specific
placement, visible contents and empty anchors to the shared asset definition. Describe local
orientation and contact geometry in terms a generator can draw without seeing the other layers.
Use visible_surfaces when an object's facing matters (the face visible to camera, including a
screen or surface that faces away). A kit contains props only while held or worn.

Reuse shot_id and layer IDs for the same staging, camera, lighting and perspective across beats.
For each independent PNG use image_variant as an ASCII ID scoped to its asset. Reuse it across
shots whenever the pixels can stay the same, including after pan, zoom, position, scale or
label changes; use a new ID only for changed visual surfaces, scenery or baked lighting.
Describe the actual pixel change in that layer; reuse wording for identical artwork. Morph poses
belong in actions. Keep position, scale, orientation and appearance across continuous beats;
a stationary pose stays stationary until the planned change.

For a kit behind a separate foreground PNG, add one occlusion per affected actor and foreground
asset only when masking is needed. Describe what is behind and what remains in front. Put the
occluder after the actor, with transparent pixels around it. In the relevant kit cue the same
asset must have owner="scene" and relation="support" or "independent". For example:
{"actor":"PERSON","occluder":"DESK","behind":"thighs behind the apron",
"in_front":"forearm above the tabletop"} pairs with
{"assetId":"DESK","relation":"support","owner":"scene","start":0,"end":1}
in the PERSON cue's interactions. Cue start/end are phase seconds; interaction start/end
are fractions of that cue. Use [] when no masking is needed. Keep the complete actor;
the compositor measures the pose and fits furniture and masks. Describe support anatomically
and give approximate framing and footprints; let measured assets determine exact joints.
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


def _description(value):
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


COMPOSITION_RULES = '''
For Cartoon, add scene_design.composition when placing a focal subject or reserving space for graphics.
Use {"focus":"ASSET_ID","intent":"what the image should communicate","regions":[
{"asset_id":"ASSET_ID","bounds":[x,y,width,height],"anchor":[x,y]}],"important":false}.
Coordinates are in 1920×1080 top-left stage pixels. Each region reserves visible space for
one asset; the anchor is optional and points to a meaningful position on the stage. Omit
regions for intentionally cropped scenery. Set important for a visual that carries a main
idea or conclusion. Keep established regions across a continuous take unless the beat
requires a layout change. In layout prose add only staging details these coordinates
cannot express. Use existing actions and cue to align the reveal, emphasis and hold to
the words they explain; preserve legibility during the hold.
'''


def composition_errors(value, assets):
    if (not isinstance(value, dict) or value.keys() - {'focus', 'intent', 'regions', 'important'}
            or not isinstance(value.get('focus'), str) or value['focus'] not in assets
            or not isinstance(value.get('intent'), str) or not 0 < len(value['intent'].strip()) <= 600
            or type(value.get('important', False)) is not bool
            or not isinstance(value.get('regions'), list) or len(value['regions']) > 24):
        return ['composition cần focus là asset hợp lệ, intent, regions và important dạng boolean.']

    def numbers(items, length):
        return (isinstance(items, list) and len(items) == length
                and all(type(n) in (int, float) and -1920 <= n <= 1920 and math.isfinite(n) for n in items))

    errors = []
    seen = set()
    for region in value['regions']:
        if (not isinstance(region, dict) or region.keys() - {'asset_id', 'bounds', 'anchor'}
                or not isinstance(region.get('asset_id'), str) or region['asset_id'] not in assets
                or region['asset_id'] in seen or not numbers(region.get('bounds'), 4)):
            errors.append('composition.regions cần asset duy nhất và bounds [x, y, rộng, cao].')
            continue
        seen.add(region['asset_id'])
        x, y, width, height = region['bounds']
        if not (0 <= x < x + width <= 1920 and 0 <= y < y + height <= 1080):
            errors.append(f"composition.regions của {region['asset_id']} nằm ngoài khung.")
        if 'anchor' in region and (not numbers(region['anchor'], 2) or
                                   not (0 <= region['anchor'][0] <= 1920 and 0 <= region['anchor'][1] <= 1080)):
            errors.append(f"composition.anchor của {region['asset_id']} nằm ngoài khung.")
    return errors


def normalize_shot_metadata(phase):
    """Preserve generated descriptions when the model uses structured prose fields."""
    design = phase.get('scene_design')
    if isinstance(design, dict):
        for field in ('camera', 'lighting', 'layout', 'contacts'):
            if field in design and design[field] is None:
                del design[field]
        camera = design.get('camera')
        if isinstance(camera, str):
            design['camera'] = {'detail': camera}
        elif isinstance(camera, dict):
            design['camera'] = {key: _description(value) for key, value in camera.items() if value is not None}
        for field in ('lighting', 'layout'):
            if isinstance(design.get(field), (dict, list)):
                design[field] = _description(design[field])
        contacts = design.get('contacts')
        if isinstance(contacts, (str, dict)):
            contacts = [contacts]
        if isinstance(contacts, list):
            design['contacts'] = [_description(contact) if isinstance(contact, dict) else contact
                                  for contact in contacts]

    cues = phase.get('character_media')
    if not isinstance(cues, list):
        return
    for cue in cues:
        state = cue.get('continuity') if isinstance(cue, dict) else None
        if not isinstance(state, dict):
            continue
        start, end = state.get('start'), state.get('end')
        if type(start) in (int, float) and type(end) in (int, float) and (start, end) == (0, 1):
            # Fractions describe time. The instruction and cue still describe the physical pose.
            state.update(start='unspecified', end='unspecified')


def _required_layer_assets(phase):
    targets = set()
    if isinstance(speaker := phase.get('png_speaker'), str):
        targets.add(speaker)
    for collection, field in (('actions', 'target'), ('character_media', 'assetId')):
        rows = phase.get(collection, [])
        if isinstance(rows, list):
            targets.update(row[field] for row in rows if isinstance(row, dict) and isinstance(row.get(field), str))
    return targets


def _asset_layer(asset, description=''):
    aid = asset['id']
    default = 'code' if asset.get('category') in ('ui', 'effect') else 'png'
    return {'id': aid, 'asset_ids': [aid],
            'render_mode': asset.get('render_source_mode', asset.get('render_mode', default)),
            'description': description}


def _layer_depth(asset):
    category = asset.get('category')
    return 0 if category == 'background' else 2 if category in ('ui', 'effect') else 1


def _normalize_draft_layers(layers, assets):
    """Resolve shorthand from the planner before filling missing action targets."""
    result = []
    used_ids = set()
    by_asset = {}
    for row in layers:
        if isinstance(row, str):
            row = {'asset_ids': [row]}
        if not isinstance(row, dict):
            result.append(row)
            continue
        members = row.get('asset_ids', row.get('asset_id'))
        if members is None and isinstance(row.get('id'), str) and row['id'] in assets:
            members = [row['id']]
        if isinstance(members, str):
            members = [members]
        if not isinstance(members, list) or not members or not all(isinstance(a, str) for a in members):
            result.append(row)
            continue
        # New screenplays require one layer per asset, even for a shared shot description.
        for index, member in enumerate(members):
            aid = member.strip()
            layer = {**row, 'asset_ids': [aid]}
            layer.pop('asset_id', None)
            if not layer.get('render_mode') and aid in assets:
                layer['render_mode'] = _asset_layer(assets[aid])['render_mode']
            layer['description'] = _description(layer.get('description') or '')
            for field in ('visible_surfaces', 'image_variant'):
                if not layer.get(field):
                    layer.pop(field, None)
            if 'visible_surfaces' in layer:
                layer['visible_surfaces'] = _description(layer['visible_surfaces'])
            # Ignore an identical repeat, but let validation flag conflicting artwork.
            layer.pop('id', None)
            if by_asset.get(aid) == layer:
                continue
            by_asset[aid] = layer
            layer_id = row.get('id') if index == 0 else aid
            if (not isinstance(layer_id, str) or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_-]*', layer_id)
                    or layer_id in used_ids):
                layer_id = aid
            while layer_id in used_ids:
                layer_id += '_layer'
            used_ids.add(layer_id)
            result.append({**layer, 'id': layer_id})
    return result


def complete_shot_layers(phases, assets):
    """Fill omissions in authored layer lists using only declared, referenced assets."""
    shots = []
    templates = {}
    for phase in phases:
        design = phase.get('scene_design')
        layers = design.get('layers') if isinstance(design, dict) else None
        if isinstance(layers, list):
            layers = design['layers'] = _normalize_draft_layers(layers, assets)
        if not isinstance(layers, list) or not layers or any(
                not isinstance(layer, dict) or not isinstance(layer.get('id'), str)
                or not isinstance(layer.get('asset_ids'), list) or not layer['asset_ids']
                or any(not isinstance(aid, str) or aid not in assets for aid in layer['asset_ids'])
                for layer in layers):
            continue
        shot = design.get('shot_id')
        shots.append((phase, layers, shot if isinstance(shot, str) else None))
        if not isinstance(shot, str) or not shot:
            continue
        neighbors = [set(layer['asset_ids']) for layer in layers]
        for index, layer in enumerate(layers):
            if len(layer['asset_ids']) == 1 and layer.get('render_mode') in ('code', 'png'):
                templates.setdefault((shot, layer['asset_ids'][0]),
                                     (layer, set().union(*neighbors[:index]), set().union(*neighbors[index + 1:])))

    for phase, layers, shot in shots:
        missing = _required_layer_assets(phase) - {aid for layer in layers for aid in layer['asset_ids']}
        used_ids = {layer['id'] for layer in layers}
        for aid in (aid for aid in assets if aid in missing):
            asset = assets[aid]
            template = templates.get((shot, aid))
            if template:
                source, behind, in_front = template
                layer = copy.deepcopy(source)
                behind, in_front = behind.copy(), in_front.copy()
            else:
                layer, behind, in_front = _asset_layer(asset), set(), set()
                if asset.get('category') in ('ui', 'effect'):
                    layer['render_mode'] = 'code'
                elif asset.get('animation_mode') == 'kit_media':
                    layer['render_mode'] = 'png'
            layer_id = layer['id']
            while layer_id in used_ids:
                layer_id += '_layer'
            layer['id'] = layer_id
            used_ids.add(layer_id)

            occlusions = phase['scene_design'].get('occlusions')
            if isinstance(occlusions, list):
                for rule in occlusions:
                    if isinstance(rule, dict) and rule.get('actor') == aid and isinstance(rule.get('occluder'), str):
                        in_front.add(rule['occluder'])
                    elif isinstance(rule, dict) and rule.get('occluder') == aid and isinstance(rule.get('actor'), str):
                        behind.add(rule['actor'])
            # Keep the authored depth within the same take, then fall back to category order.
            depth = _layer_depth(asset)
            position = next((i for i, row in enumerate(layers)
                             if all(_layer_depth(assets[key]) > depth for key in row['asset_ids'])), len(layers))
            before = min((i for i, row in enumerate(layers) if in_front.intersection(row['asset_ids'])), default=len(layers))
            after = max((i + 1 for i, row in enumerate(layers) if behind.intersection(row['asset_ids'])), default=0)
            position = max(after, min(before, position))
            layers.insert(position, layer)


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
        if not isinstance(camera, dict) or any(not isinstance(v, str) for v in camera.values()):
            errors.append(prefix + 'camera phải là object với các giá trị chuỗi.')
        for field in ('lighting', 'layout'):
            if not isinstance(design.get(field, ''), str):
                errors.append(prefix + f'{field} phải là chuỗi mô tả.')
        contacts = design.get('contacts', [])
        if not isinstance(contacts, list) or any(not isinstance(v, str) for v in contacts):
            errors.append(prefix + 'contacts phải là danh sách chuỗi mô tả.')
        layers = design.get('layers', [])
        if not isinstance(layers, list):
            errors.append(prefix + 'layers phải là danh sách.')
            continue
        seen, ids = set(), set()
        cues = phase.get('character_media', [])
        if not isinstance(cues, list) or any(not isinstance(c, dict) or not isinstance(c.get('assetId'), str)
                                             for c in cues):
            errors.append(prefix + 'character_media phải là danh sách cue có assetId.')
            continue
        invalid_cue = False
        for index, cue in enumerate(cues):
            if 'interactions' in cue or 'continuity' in cue:
                from character_composition import CuePlan
                try:
                    CuePlan.model_validate({'phaseId': phase['id'], 'cueIndex': 0,
                                            'interactions': cue.get('interactions'),
                                            'continuity': cue.get('continuity')})
                except ValidationError as error:
                    for issue in error.errors(include_url=False, include_context=False, include_input=False):
                        field = '.'.join(map(str, issue['loc']))
                        errors.append(f"Phase {phase['id']}: character_media[{index}].{field}: {issue['msg']}")
                    invalid_cue = True
        if invalid_cue:
            continue
        layer_error_count = len(errors)
        for index, layer in enumerate(layers):
            location = prefix + f'layers[{index}]: '
            members = layer.get('asset_ids') if isinstance(layer, dict) else None
            if not isinstance(members, list) or not members or not all(isinstance(a, str) for a in members):
                errors.append(location + 'cần asset_ids dạng ["ASSET_ID"] lấy từ assets.')
                continue
            unknown = set(members) - assets.keys()
            if unknown:
                errors.append(location + 'asset chưa khai báo trong assets: ' + ', '.join(sorted(unknown)) + '.')
                continue
            if seen.intersection(members) or len(set(members)) != len(members):
                errors.append(location + 'mỗi asset chỉ được xuất hiện một lần trong cảnh: ' + ', '.join(members) + '.')
                continue
            if (not isinstance(layer.get('id'), str)
                    or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_-]*', layer['id'])
                    or layer['id'] in ids or layer.get('render_mode') not in ('png', 'code')
                    or not isinstance(layer.get('description'), str)
                    or ('visible_surfaces' in layer and (not isinstance(layer['visible_surfaces'], str)
                        or not layer['visible_surfaces'].strip()))
                    or ('image_variant' in layer and (not isinstance(layer['image_variant'], str)
                        or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_-]*', layer['image_variant'])))):
                errors.append(location + 'cần ID duy nhất, render_mode code hoặc png và mô tả dạng chuỗi.')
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
            if 'composition' in design:
                errors.extend(prefix + message for message in composition_errors(
                    design['composition'], seen if layers else assets))
        missing = _required_layer_assets(phase) - seen
        if layers and missing:
            errors.append(prefix + 'layers thiếu asset có action/cue trong cảnh: ' + ', '.join(sorted(missing)) + '.')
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
        _asset_layer(a, a.get('description', '')) for a in script['assets']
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
            elif (asset.get('category') == 'character' and asset.get('animation_mode') != 'image_pose'
                  and row['render_mode'] == 'png'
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
                composition = design.get('composition')
                if composition and (asset['category'] == 'background' or combined):
                    context['relations_reference_only']['composition'] = composition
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
