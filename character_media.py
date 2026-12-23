"""Resolve complete character poses and motion from the shared character library."""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
import unicodedata
import uuid
from contextlib import contextmanager
from itertools import accumulate
from pathlib import Path

from character_library import SHARED_LIBRARY, character_catalog, kit_path, library_root, migrate_character_storage
from backend.jobs import ROOT, now
from backend.character_kit.catalog import safe_file
from image_asset_generator import atomic_write, validate_png

TEMPLATES = Path(os.environ.get('VIDEO_TEMPLATES_DIR') or ROOT / 'skills' / 'templates')
MANIFEST = 'character_media.json'


@contextmanager
def kit_lock(storage, style_id, kit_id):
    """Serialize library writes across preview, edit and kit workers."""
    if not isinstance(kit_id, str) or not re.fullmatch(r'[a-f0-9]{32}', kit_id):
        raise ValueError('ID nhân vật không hợp lệ.')
    path = Path(storage) / 'character_kit_locks' / (kit_id + '.lock')
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a+b') as handle:
        if os.name == 'nt':
            import msvcrt
            if not path.stat().st_size:
                handle.write(b'0')
                handle.flush()
            deadline = time.monotonic() + 300
            while True:
                try:
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise TimeoutError('Kit đang được xử lý quá lâu. Hãy thử lại.')
                    time.sleep(.2)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            handle.seek(0)
            if os.name == 'nt':
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle, fcntl.LOCK_UN)


def plain(value):
    value = unicodedata.normalize('NFKD', str(value).casefold()).replace('đ', 'd')
    return ' '.join(re.findall(r'[a-z0-9]+', ''.join(c for c in value if not unicodedata.combining(c))))


def catalog(style_id, templates=None):
    templates = Path(templates or TEMPLATES)
    migrate_character_storage(templates)
    return character_catalog(library_root(templates))


def mentions(text, style_id, templates=None):
    from script_analysis import ILLUSTRATION_MENTION

    text = ILLUSTRATION_MENTION.sub(' ', text)
    if '@' not in text:
        return {}
    found = {}
    rows = catalog(style_id, templates)
    # Match complete library names before single-token handles, so spaces in a
    # name are not mistaken for the start of the surrounding screenplay prose.
    names = sorted({unicodedata.normalize('NFC', row['name']).strip() for row in rows},
                   key=len, reverse=True)
    alternatives = [r'[ \t]+'.join(re.escape(word) for word in re.split(r'[ \t]+', name))
                    for name in names if name]
    alternatives.append(r'[\w\u0300-\u036f-]+')
    pattern = re.compile(r'(?<![\w@\u0300-\u036f])@(' + '|'.join(alternatives)
                         + r')(?![\w\u0300-\u036f-])', re.I)
    for match in pattern.finditer(unicodedata.normalize('NFC', text)):
        handle = plain(match[1])
        choices = [row for row in rows if plain(row['name']) == handle]
        if not choices:
            raise ValueError(f'Không tìm thấy nhân vật @{match[1]} trong thư viện nhân vật dùng chung.')
        if len(choices) > 1:
            raise ValueError(f'Có nhiều nhân vật tên @{match[1]}; hãy đổi tên kit để phân biệt.')
        found[handle] = choices[0]
    return found


KIT_ACTION_RULES = '''
Each character_media motion cue produces ONE sprite-sheet animation. Give a continuous action in
the same shot one motion cue from preparation through recovery. For a jump over
an object, put the crouch, push-off, clearance and landing in the description
of that single cue, with start before the crouch and end after the landing.
These are ordered PNG frames within the motion. Express intermediate body positions with
action.via or keep separate timed screenplay beats where synchronization
requires them. Keep an obstacle or floor scene-owned. When holding or releasing
an object changes ownership mid-action, split the object's interaction
intervals inside the same cue. Start a separate cue for a distinct action,
a held pose, or a genuine change of shot or view. When choosing phase boundaries,
keep the continuous same-shot action in one phase. Respect phase boundaries
explicitly set in the source.
'''


def script_prompt(text, style_id, templates=None):
    found = mentions(text, style_id, templates)
    if not found:
        return ''
    return ('\nCHARACTER KIT MEDIA CONTRACT: @names below are exact characters from the '
            'shared character library. Use each named character as ONE character asset. '
            'Set assets[].kit_id to its exact id, render_mode="png", animation_mode="kit_media". '
            'Use the canonical library name as asset.name even when asset.id is a different '
            'ASCII identifier. Before returning JSON, verify that EVERY MATCHED CHARACTER '
            'has an asset with its exact kit_id and character_media cues referencing that '
            'asset.id. Mentioning the character only in prose is insufficient. '
            'For EACH visible phase provide character_media entries with assetId, kind '
            '("pose" or "motion"), description in Vietnamese, view '
            '(front, side_left or side_right), start and end in phase seconds. '
            'Describe each requested pose or full action, including direction and expression. '
            'Repeat the character appearance and requested clothing in each cue so the pose '
            'generator can reproduce them without reading another scene. '
            'Use motion for running, walking, jumping or other changing actions; pose for still '
            'body positions or expressions. Camera pan/zoom alone is a pose, never a motion cue. '
            'Use one separate layer for the kit. Describe changing performance with timed motion cues, including '
            'reaction and recovery where appropriate. Keep text/UI separate. '
            + KIT_ACTION_RULES +
            'Each kit cue also has continuity and interactions (use [] if no objects interact). '
            'Use continuity like {"start":"standing","end":"standing","instruction":"Giữ tư thế đứng."}. '
            'Both continuity.start and continuity.end are posture strings: standing, sitting, supine, '
            'prone, side_lying, crouching, airborne or unspecified. Use unspecified when the posture is unknown. '
            'Only the outer cue start/end use phase seconds. Only interactions[].start/end use fractions '
            'from 0 to 1. Each interaction has assetId, relation, owner, start and end. '
            'Cover the entire cue for each interacting object without gaps or overlaps. '
            'Include scene/independent before and after support contact. Split the object intervals at transfers. Use relation '
            'held/worn (actor), support/independent (scene), stored (hidden). '
            'Maintain posture, hand assignments and object design between '
            'adjacent cues; include a transition only when requested.\nMATCHED CHARACTERS:\n'
            + json.dumps({name: {'kit_id': row['id'], 'name': row['name'],
                                 'description': row.get('description', '')}
                          for name, row in found.items()}, ensure_ascii=False))


def bind_script(script, text, style_id, templates=None, *, add_missing=False, strict=False):
    found = mentions(text, style_id, templates)
    if not found:
        if strict and any(asset.get('animation_mode') == 'kit_media' for asset in script.get('assets', [])):
            raise ValueError('Kịch bản dùng nhân vật kit chưa được gọi bằng @ trong văn bản đầu vào.')
        return script
    for asset in script.get('assets', []):
        name = plain(asset.get('name', ''))
        aid = plain(asset.get('id', ''))
        row = found.get(name) or found.get(aid)
        if row:
            asset.update(kit_id=row['id'], render_mode='png', animation_mode='kit_media')
    bound = {asset['id'] for asset in script['assets'] if asset.get('kit_id')}
    if add_missing:
        for handle, row in found.items():
            if row['id'] not in {asset.get('kit_id') for asset in script['assets']}:
                aid = handle.replace('-', '_').replace(' ', '_')
                if any(asset['id'] == aid for asset in script['assets']):
                    aid = 'kit_' + row['id'][:12]
                script['assets'].append({'id': aid, 'name': row['name'], 'category': 'character',
                                         'description': row.get('description', row['name']),
                                         'kit_id': row['id'], 'render_mode': 'png',
                                         'animation_mode': 'kit_media'})
                bound.add(aid)
    linked = {asset.get('kit_id') for asset in script['assets']}
    missing = [row for row in found.values() if row['id'] not in linked]
    if missing:
        names = ', '.join('@' + row['name'] for row in missing)
        raise ValueError(f'Kịch bản AI chưa liên kết {names} với kit trong thư viện. '
                         'Cần khai báo asset với kit_id đúng trong MATCHED CHARACTERS '
                         'và character_media tham chiếu asset đó.')
    if strict and any(asset.get('animation_mode') == 'kit_media' and asset.get('kit_id') not in
                      {row['id'] for row in found.values()} for asset in script['assets']):
        raise ValueError('Kịch bản dùng nhân vật kit chưa được gọi bằng @ trong văn bản đầu vào.')
    validate_cues(script)
    if strict:
        # Return ambiguous handoffs to the script planner before any artwork is billed.
        from character_composition import embedded_plan, separate_scene_assets
        embedded_plan(separate_scene_assets(script))
    requested = {asset['id'] for asset in script['assets'] if asset.get('kit_id') in {row['id'] for row in found.values()}}
    if requested - {cue['assetId'] for phase in script['phases'] for cue in phase.get('character_media', [])}:
        raise ValueError('Kịch bản chưa mô tả tư thế/hành động cho nhân vật @.')
    return script


def validate_cues(script):
    bound = {asset['id'] for asset in script['assets'] if asset.get('animation_mode') == 'kit_media'}
    for phase in script['phases']:
        cues = phase.get('character_media', [])
        if not isinstance(cues, list):
            raise ValueError('character_media phải là danh sách.')
        for cue in cues:
            if cue.get('assetId') not in bound:
                raise ValueError('character_media phải tham chiếu nhân vật @ đã khai báo.')
            if cue.get('kind') not in ('pose', 'motion') or not str(cue.get('description', '')).strip():
                raise ValueError('Mỗi tư thế/hành động kit cần loại và mô tả rõ ràng.')
            if cue.get('view') not in ('front', 'side_left', 'side_right'):
                raise ValueError('Mỗi tư thế/hành động kit cần góc nhìn hợp lệ.')
            if not (isinstance(cue.get('start'), (int, float)) and isinstance(cue.get('end'), (int, float))
                    and 0 <= cue['start'] < cue['end'] <= phase['duration']):
                raise ValueError('Thời gian tư thế/hành động kit không hợp lệ.')
        visible = {a['target'] for a in phase.get('actions', []) if a.get('target') in bound}
        if visible - {cue['assetId'] for cue in cues}:
            raise ValueError(f'Phase {phase["id"]} thiếu mô tả tư thế/hành động cho nhân vật @.')
    return script


def validate_motion_cues(script, *, phases=None):
    """Ask the planner to repair cues that split one explicitly articulated action."""
    bound = {asset['id'] for asset in script['assets'] if asset.get('animation_mode') == 'kit_media'}
    if not bound:
        return
    for phase in (script['phases'] if phases is None else phases):
        for action in phase.get('actions', []):
            mode = action.get('motion')
            if (action['target'] not in bound or mode in ('expression', 'presentation', 'rigid')
                    or not (action.get('via') or (action['type'] == 'morph' and mode == 'articulated'))):
                continue
            start, end = action['start'], action['end']
            cues = sorted((cue for cue in phase.get('character_media', [])
                           if cue['assetId'] == action['target'] and cue['start'] < end and start < cue['end']),
                          key=lambda cue: cue['start'])
            if len(cues) < 2 or len({cue['view'] for cue in cues}) > 1:
                continue
            if any(cue['kind'] == 'motion' and cue['start'] <= start and end <= cue['end'] for cue in cues):
                continue
            covered = start
            for cue in cues:
                if cue['start'] > covered + 1e-6:
                    break
                covered = max(covered, cue['end'])
            if covered >= end - 1e-6:
                raise ValueError(f'Phase {phase["id"]}: gom các nhịp của cùng động tác {action["target"]} '
                                 f'({start:g}–{end:g}s) vào một cue motion trong character_media. '
                                 'Giữ mốc chuyển động trung gian trong mô tả chuyển động và actions.')


def _entries(config):
    entries = []
    frame_ids = {frame['presetId'] for item in config.get('animations', {}).values()
                 for frame in item.get('frames', []) if 'presetId' in frame}
    for key, item in config.get('presets', {}).items():
        if item.get('kind') == 'image' and key != 'master' and key not in frame_ids:
            entries.append({'id': key, **item, 'kind': 'pose'})
    for key, item in config.get('animations', {}).items():
        entries.append({'id': key, **item, 'kind': 'motion'})
    return entries


def composition_for_phase(script, phase):
    """Describe layers supplied by the scene, including backgrounds without actions."""
    from backend.illustrations import phase_backgrounds
    layers = phase.get('scene_design', {}).get('layers', [])
    designed = {aid for layer in layers for aid in layer['asset_ids']}
    backgrounds = phase_backgrounds(script, phase)
    text = json.dumps({key: phase.get(key) for key in (
        'description', 'initial_state', 'final_state', 'camera', 'actions')}, ensure_ascii=False)
    def mentioned(aid):
        return bool(re.search(r'(?<![\w-])' + re.escape(aid) + r'(?![\w-])', text))
    explicit_backgrounds = {aid for aid in backgrounds if mentioned(aid)}
    if explicit_backgrounds:
        backgrounds = explicit_backgrounds
    elif phase.get('background_image') is None and len(backgrounds) > 1:
        backgrounds = set()
    external = []
    for asset in script['assets']:
        if asset.get('animation_mode') == 'kit_media':
            continue
        selected = (asset['id'] in backgrounds if asset.get('category') == 'background' else
                    mentioned(asset['id']))
        if (asset['id'] in designed if layers else selected):
            external.append({key: asset.get(key, '') for key in ('id', 'name', 'category', 'description')})
    return {'version': 1, 'external_assets': sorted(external, key=lambda row: row['id'])} if external else None


def _standing_ground_ids(composition):
    """A standing character's ordinary ground plane does not define its artwork."""
    continuity = composition.get('continuity', {})
    if continuity.get('start') != 'standing' or continuity.get('end') != 'standing':
        return set()
    backgrounds = {row['id'] for row in composition.get('external_assets', [])
                   if row.get('category') == 'background'}
    return {row['assetId'] for row in composition.get('interactions', [])
            if row['assetId'] in backgrounds and row.get('owner') == 'scene'
            and row.get('relation') == 'support'
            and row.get('start') == 0 and row.get('end') == 1}


def _actor_contract(composition):
    """Compare what is baked into the actor, rather than all scene prose.

    Scene-only objects and a standing actor's ground plane do not change the
    actor pixels. Keep held props, posture and physical supports in the contract.
    Action and continuity instructions are matched by _choose.
    """
    if not composition:
        return None
    if composition.get('version') != 2:
        return composition
    if composition.get('static_composite'):
        return {'static_composite': composition['static_composite'],
                'included_assets': composition.get('included_assets', []),
                'interactions': sorted((item for item in composition.get('interactions', [])
                                        if item['owner'] == 'actor'), key=lambda item: item['assetId']),
                'posture': composition.get('continuity', {}).get('start')}
    continuity = composition.get('continuity', {})
    standing = continuity.get('start') == continuity.get('end') == 'standing'
    ground = _standing_ground_ids(composition)
    interactions = [row for row in composition.get('interactions', [])
                    if row['assetId'] not in ground
                    and not (row.get('owner') == 'scene' and row.get('relation') == 'independent')]
    contact_ids = {row['assetId'] for row in interactions}
    contract = {'included_assets': composition.get('included_assets', []),
                'interactions': interactions,
                'external_assets': [row for row in composition.get('external_assets', [])
                                    if row['id'] in contact_ids],
                'support_references': [row for row in composition.get('support_references', [])
                                       if contact_ids.intersection(row.get('assetIds') or [row['assetId']])],
                'continuity': {key: continuity.get(key) for key in ('start', 'end')}}
    # A standalone kit has no scene contract; semantic selection must still
    # confirm it contains no extra scenery/props and performs this exact action.
    if composition.get('shot'):
        contract['shot'] = composition['shot']
        contract['continuity'] = continuity
        return contract
    if standing and not any(contract[key] for key in (
            'included_assets', 'interactions', 'external_assets', 'support_references')):
        return None
    return contract


def _compatible(cue, entry):
    return _actor_contract(entry.get('composition')) == _actor_contract(cue.get('composition'))


def composition_for_cue(script, phase, cue):
    """A v2 cue owns its held objects and carries its physical continuity."""
    base = composition_for_phase(script, phase)
    if 'interactions' not in cue or 'continuity' not in cue:
        return base
    assets = {row['id']: row for row in script['assets']}
    included_ids = {row['assetId'] for row in cue['interactions'] if row['owner'] == 'actor'}
    def definition(aid):
        return {key: assets[aid].get(key, '') for key in ('id', 'name', 'category', 'description')}
    external = {row['id']: row for row in (base or {}).get('external_assets', [])
                if row['id'] not in included_ids}
    for row in cue['interactions']:
        if row['owner'] == 'scene' and row['assetId'] not in included_ids:
            external[row['assetId']] = definition(row['assetId'])
    result = {'version': 2, 'external_assets': sorted(external.values(), key=lambda row: row['id']),
            'included_assets': [definition(aid) for aid in sorted(included_ids)],
            'interactions': cue['interactions'], 'continuity': cue['continuity']}
    design = phase.get('scene_design', {})
    from scene_design import actor_occlusions, camera_context, pose_furniture
    occlusions = actor_occlusions(phase, cue['assetId'])
    if design.get('camera') or occlusions:
        result['shot'] = {**camera_context(phase), 'contacts': design.get('contacts', [])}
        if occlusions:
            result['shot']['occlusions'] = occlusions
        furniture = pose_furniture(script, phase)
        if furniture:
            from contact_alignment import enabled
            if enabled():
                result['shot']['fit_to_pose'] = furniture
    if cue.get('static_composite'):
        result['static_composite'] = cue['static_composite']
        result['continuity'] = {**cue['continuity'], 'instruction': cue['static_composite']['description']}
    return result


def review_failure_detail(review):
    """Group repeated technical findings and retain the visual diagnosis."""
    grouped = {}
    for issue in review.get('technical_issues', []):
        if issue.get('severity', 'error') != 'error':
            continue
        grouped.setdefault(issue['detail'], []).append(str(issue.get('target', '')))
    parts = []
    for detail, targets in grouped.items():
        if len(targets) > 1 and all(target.isdigit() for target in targets):
            numbers = sorted(set(map(int, targets)))
            label = (f'{numbers[0]}–{numbers[-1]}' if numbers == list(range(numbers[0], numbers[-1] + 1))
                     else ', '.join(map(str, numbers)))
            parts.append(f'Khung {label}: {detail}')
        else:
            parts.append(detail)
    if review.get('summary') and (not review.get('passed') or not parts):
        parts.append(review['summary'])
    return ' '.join(parts)


def _choose(cue, entries, request):
    choices = [row for row in entries if row['kind'] == cue['kind'] and row.get('view') == cue['view']
               and row.get('status') == 'review_passed' and _compatible(cue, row)]
    if not choices:
        return None
    if (cue.get('composition') or {}).get('static_composite'):
        # The canonical pose/layout and original source hash already match.
        # Camera prose and unrelated scenery cannot require new actor pixels.
        return choices[0]
    requested = plain(cue['description'])
    actor_contract = _actor_contract(cue.get('composition'))
    exact = [row for row in choices if requested == plain(row['description'])
             and (actor_contract is None or row.get('composition') == cue.get('composition')
                  or (cue.get('composition') or {}).get('shot'))]
    if exact:
        return exact[0]
    def selection_details(row):
        contract = _actor_contract(row.get('composition'))
        details = {'id': row.get('id'), 'description': row['description'],
                   'actor_contract': contract}
        if contract is not None:
            details['continuity_instruction'] = (row.get('composition') or {}).get(
                'continuity', {}).get('instruction')
        return details

    prompt = ('Choose an existing character-media output only if its description fully '
              'performs the requested action or depicts the requested still pose. Match '
              'direction, view, expression and the substantive action. Synonyms are valid; '
              'a different action or mere component frame is not. Prefer reuse when the same '
              'action is described as continuing or repeating in another phase. Phase timing, '
              'scene translation, background and unrelated scene actors do not require new pixels. '
              'Check continuity instructions for actual posture, grip or outfit changes. '
              'For a standalone candidate with no composition, its description must confirm '
              'a compatible character layer: no baked-in external scenery or extra props. '
              'Return null only for a substantive mismatch, not different wording. '
              'Return JSON {"id": string|null}. '
              'No prose.\nREQUEST: ' + json.dumps(selection_details(cue), ensure_ascii=False)
              + '\nCANDIDATES: ' + json.dumps([selection_details(row) for row in choices], ensure_ascii=False))
    from plant_kurzge import extract_json
    selected = extract_json(request(prompt)).get('id')
    return next((row for row in choices if row['id'] == selected), None)


def _generate(style_id, kit_id, cue, storage, templates, emit, *, request=None, known_config=None):
    migrate_character_storage(templates, storage)
    style_id = SHARED_LIBRARY
    with kit_lock(storage, style_id, kit_id):
        public = kit_path(library_root(templates), kit_id, Path(storage) / 'character_kit_requests') / 'kit'
        config_path = public / 'character_presets.json'
        if config_path.is_file():
            config = json.loads(config_path.read_text(encoding='utf-8'))
            available = [row for row in _entries(config) if _entry_files_available(public, row)]
            if request is not None and config != known_config:
                # Another worker may have published a synonymous action while
                # this worker waited for the kit lock.
                selected = _choose(cue, available, request)
                if selected:
                    return selected
            exact = [row for row in available if row['kind'] == cue['kind']
                     and row.get('view') == cue['view']
                     and row.get('status') == 'review_passed'
                     and (row.get('composition') == cue.get('composition') or
                          ((cue.get('composition') or {}).get('static_composite') and _compatible(cue, row)))
                     and plain(row['description']) == plain(cue['description'])]
            if exact and _entry_files_available(public, exact[0]):
                return exact[0]
        return _generate_locked(style_id, kit_id, cue, storage, templates, emit)


REVIEW_CORRECTION = '\nCORRECTION AFTER REVIEW:\n'


def _previous_failed_result(root, text, composition):
    """Find a failed attempt for this exact request and scene contract."""
    matches = []
    for path in (root / '_internal/chat').glob('*/result.json'):
        try:
            result = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        report = result.get('report', {})
        if (result.get('status') == 'needs_revision'
                and report.get('request', '').split(REVIEW_CORRECTION, 1)[0] == text
                and result.get('composition') == composition):
            matches.append(result)
    return max(matches, key=lambda result: result.get('createdAt', '')) if matches else None


def _revision_feedback(result):
    report = result['report']
    return json.dumps({'instruction': 'Correct the failed attempt. Replan phases as needed; '
                       'preserve the requested action, appearance and scene ownership. '
                       'Preserve details that already satisfy the request; repair the flagged defects. '
                       'The review is diagnostic feedback, not a new requested repetition count.',
                       'visual_review': report.get('visual_review', {}),
                       'technical_issues': report.get('cycle_checks', report.get('image_checks', []))},
                      ensure_ascii=False)


def _previous_revision(root, text, composition):
    """Carry the latest failed review into a new attempt at the same scene cue."""
    previous = _previous_failed_result(root, text, composition)
    return _revision_feedback(previous) if previous else ''


def _pending_pose_request(root, request):
    """Continue a pose or its support layout after an interrupted worker."""
    ephemeral = {'id', 'createdAt'}
    expected = {key: value for key, value in request.items() if key not in ephemeral}
    candidates = []
    for path in (root / '_internal/chat').glob('*/request.json'):
        turn = path.parent
        if (not re.fullmatch(r'[a-f0-9]{32}', turn.name) or (turn / 'result.json').exists()
                or not (turn / 'plan.json').is_file()
                or not any((turn / image).is_file() for image in ('pose.png', 'support_pose_layout.png'))):
            continue
        try:
            saved = json.loads(path.read_text(encoding='utf-8'))
            if saved.get('id') == turn.name and {k: v for k, v in saved.items() if k not in ephemeral} == expected:
                candidates.append(saved)
        except (OSError, ValueError):
            continue
    return max(candidates, key=lambda saved: saved['createdAt']) if candidates else request


def _pending_motion_request(root, request):
    """Resume an interrupted sheet only for the same action, ownership and refs.

    Legacy direct jobs did not save request.json. Their authored prompt still
    contains the complete composition contract and reference copies, allowing a
    conservative match without adopting an unrelated sheet.
    """
    from backend.character_kit.prompts import composition_prompt
    candidates = []
    for turn in (root / '_internal/chat').glob('*'):
        if (not re.fullmatch(r'[a-f0-9]{32}', turn.name) or (turn / 'result.json').exists()
                or not (turn / 'plan.json').is_file()
                or not ((turn / 'motion_sheet.png').is_file()
                        or ((turn / 'request.json').is_file() and (turn / 'motion_sheet_retry.json').is_file()))):
            continue
        try:
            plan = json.loads((turn / 'plan.json').read_text(encoding='utf-8'))
            if not plan.get('pose_set'):
                continue
            saved_path = turn / 'request.json'
            if saved_path.is_file():
                saved = json.loads(saved_path.read_text(encoding='utf-8'))
                if any(saved.get(key) != request.get(key) for key in ('text', 'composition', 'motionReferenceId')):
                    continue
            else:
                context = json.loads((turn / 'context.json').read_text(encoding='utf-8'))
                prompt = (turn / 'prompts/chat_cycle_sheet.txt').read_text(encoding='utf-8')
                contract = composition_prompt(request.get('composition'))
                if context.get('request') != request['text'] or not contract or contract not in prompt:
                    continue
            refs = [(turn / f'scene_reference_{i}.png', row['sha256'])
                    for i, row in enumerate(request.get('sceneReferences', []))]
            if request.get('continuityReference'):
                refs.append((turn / 'continuity_reference.png', request['continuityReference']['sha256']))
            elif (turn / 'continuity_reference.png').exists():
                continue
            if request.get('motionReferenceId'):
                config = json.loads((root / 'character_presets.json').read_text(encoding='utf-8'))
                motion = config['animations'][request['motionReferenceId']]
                refs.append((turn / 'motion_reference.png', hashlib.sha256(safe_file(root, motion['sprite']).read_bytes()).hexdigest()))
            elif (turn / 'motion_reference.png').exists():
                continue
            if len(list(turn.glob('scene_reference_*.png'))) != len(request.get('sceneReferences', [])):
                continue
            if any(hashlib.sha256(path.read_bytes()).hexdigest() != digest for path, digest in refs):
                continue
            candidates.append((turn.stat().st_mtime, {**request, 'id': turn.name,
                'createdAt': saved.get('createdAt', request['createdAt']) if saved_path.is_file() else request['createdAt']}))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return max(candidates, key=lambda row: row[0])[1] if candidates else request


def _generate_locked(style_id, kit_id, cue, storage, templates, emit):
    from backend.character_kit_studio import CharacterKitStudio, read_json, run_direct_chat
    manager = CharacterKitStudio(templates, storage=storage)
    try:
        directory = manager.ensure_workspace(style_id, kit_id)
        root = directory / 'kit'
        if not (root / 'source.png').is_file():
            raise ValueError(f'Kit {kit_id} thiếu ảnh gốc. Hãy tải lại ảnh gốc cho nhân vật trước khi dựng.')
        request = {'id': uuid.uuid4().hex,
                   'text': ('Tạo chuyển động: ' if cue['kind'] == 'motion' else 'Tạo ảnh tư thế tĩnh: ')
                           + cue['description'],
                   'basePresetId': None, 'sourceOnly': True, 'history': [], 'createdAt': now()}
        if cue.get('composition'):
            request['composition'] = cue['composition']
        shot = request.get('composition', {}).get('shot')
        if shot:
            request['text'] += '. Hướng thân gần nhất trong kit: ' + cue['view']
            request['text'] += '. Góc máy thực tế: ' + json.dumps(shot['camera'], ensure_ascii=False)
            if cue.get('performance'):
                request['text'] += '\nNhịp diễn trong đoạn (giây): ' + json.dumps(
                    cue['performance'], ensure_ascii=False)
        else:
            request['text'] += '. Góc nhìn: ' + cue['view']
        previous = _previous_failed_result(root, request['text'], request.get('composition'))
        revision = cue.get('revision_notes') or (_revision_feedback(previous) if previous else '')
        if cue['kind'] == 'pose' and previous and not previous.get('animation') and not shot:
            config_path = root / 'character_presets.json'
            config = read_json(config_path) if config_path.is_file() else {}
            preset_id = previous.get('presetId')
            preset = config.get('presets', {}).get(preset_id, {})
            if (preset.get('kind') == 'image' and preset.get('view') == cue['view']
                    and preset.get('image') == previous.get('image')
                    and _entry_files_available(root, {**preset, 'kind': 'pose'})):
                request.update(basePresetId=preset_id, sourceOnly=False)
                emit('Dùng ảnh tư thế lần trước làm tham chiếu để sửa theo kết quả kiểm tra…')
        if revision:
            request['text'] += REVIEW_CORRECTION + revision
        if cue.get('motionReferenceId'):
            request['motionReferenceId'] = cue['motionReferenceId']
            # Reauthoring a specific approved animation is a reference edit;
            # a fresh source-only request never carries an older sprite sheet.
            request['sourceOnly'] = False
        if cue.get('sceneReferences'):
            request['sceneReferences'] = cue['sceneReferences']
        if (revision and shot and cue['kind'] == 'pose' and not cue.get('continuityReference')
                and (cue.get('sceneReferences') or shot.get('fit_to_pose'))):
            request['prepareSupportPose'] = True
        if cue.get('continuityReference'):
            request['continuityReference'] = cue['continuityReference']
        if cue['kind'] == 'motion':
            original_turn = request['id']
            request = _pending_motion_request(root, request)
            if request['id'] != original_turn:
                emit('Tiếp tục sprite sheet đã lưu; không tạo lại ảnh nếu có thể tách khung an toàn…')
        else:
            request = _pending_pose_request(root, request)
        atomic_write(root / '_internal/chat' / request['id'] / 'request.json',
                     json.dumps(request, ensure_ascii=False).encode())
        manager.prepare_source(directory, read_json(directory / 'image.json'))
        result = run_direct_chat(root, request, emit=emit)
        if result.get('operation') != 'create' or bool(result.get('animation')) != (cue['kind'] == 'motion'):
            raise ValueError('AI chưa tạo đúng loại tư thế hoặc chuyển động được yêu cầu.')
        manager.publish(style_id, kit_id, result)
        manager.rebuild_index(style_id)
        config = read_json(root / 'character_presets.json')
        selected = next(row for row in _entries(config) if row['id'] ==
                        (result['turnId'] if cue['kind'] == 'motion' else result['presetId']))
        report = result['report']
        review = {**report.get('visual_review', {}),
                  'technical_issues': report.get('cycle_checks', report.get('image_checks', []))}
        return {**selected, 'review': review}
    finally:
        manager.close()


def _frames(entry):
    if entry['kind'] == 'pose':
        return [entry['image']], [100]
    frames = entry.get('frames', [])
    return [frame['image'] for frame in frames], [frame.get('durationMs', 100) for frame in frames]


def _entry_files_available(root, entry):
    try:
        paths, _ = _frames(entry)
        return bool(paths) and all(safe_file(root, relative).is_file() for relative in paths)
    except (KeyError, ValueError, FileNotFoundError):
        return False


def _motion_reference_available(root, entry):
    try:
        return entry['kind'] == 'motion' and safe_file(root, entry['sprite']).is_file()
    except (KeyError, ValueError, FileNotFoundError):
        return False


def prepare_media(script, context, output, *, request=None, templates=None, emit=lambda message: None):
    """Resolve and snapshot media; called before scenes are compiled."""
    from plant_kurzge import request_text
    request = request or request_text
    output = Path(output).resolve()
    assets = {a['id']: a for a in script['assets'] if a.get('animation_mode') == 'kit_media'}
    if not assets:
        return [], {}
    templates = Path(templates or TEMPLATES)
    migrate_character_storage(templates, output.parent.parent)
    validate_cues(script)
    style_id = context['id']
    definitions, rows = {}, []
    from scene_design import kit_layer, shot_keys
    shots = shot_keys(script)
    previous, last_shot = {}, None
    source_hashes = {}
    meta_path = output / 'scene_reference_assets.json'
    metadata = json.loads(meta_path.read_text()) if meta_path.is_file() else []
    for phase in script['phases']:
        shot = shots[phase['id']]
        if shot != last_shot or phase.get('branch_from'):
            previous = {}
        last_shot = shot
        phase_rows = [r for r in metadata if not r.get('phase_ids') or phase['id'] in r['phase_ids']]
        for index, cue in sorted(enumerate(phase.get('character_media', [])), key=lambda pair: pair[1]['start']):
            aid = cue['assetId']
            layer = kit_layer(phase, aid)
            if layer:
                candidates = [r for r in phase_rows if r.get('reviewed_layer') and r['assetId'] == aid
                              and set(r['asset_ids']) == set(layer['asset_ids'])]
                if len(candidates) != 1 or cue['kind'] != 'pose':
                    raise ValueError(f"Phase {phase['id']}: cần đúng một ảnh gộp kit đã duyệt.")
                image = candidates[0]
                kit_id = assets[aid]['kit_id']
                source = kit_path(library_root(templates), kit_id, output.parent.parent / 'character_kit_requests')
                if (hashlib.sha256((source / 'kit/source.png').read_bytes()).hexdigest() != image['source_sha256']
                        or hashlib.sha256(safe_file(output, image['file']).read_bytes()).hexdigest() != image['sha256']):
                    raise ValueError('Ảnh gộp hoặc nhận diện kit đã thay đổi sau kiểm duyệt.')
                cue_id = f'p{phase["id"]}_{index}'
                target = definitions.setdefault(aid, {'assetId': aid, 'kitId': kit_id, 'cues': {}})
                target['cues'][cue_id] = {'kind': 'pose', 'description': cue['description'],
                    'frames': [image['id']], 'durations': [100], 'loop': False,
                    'start': cue['start'], 'end': cue['end'], 'size': image['size'],
                    'composition': {'version': 2, 'fixed_layer': layer['asset_ids'],
                                    'full_frame': not image['transparent']}}
                cue['media_id'] = cue_id
                previous.pop(aid, None)
                continue
            composition = composition_for_cue(script, phase, cue)
            if composition and composition.get('static_composite'):
                kit_id = assets[cue['assetId']]['kit_id']
                if kit_id not in source_hashes:
                    public = kit_path(library_root(templates), kit_id,
                                      output.parent.parent / 'character_kit_requests') / 'kit'
                    source_hashes[kit_id] = hashlib.sha256((public / 'source.png').read_bytes()).hexdigest()
                composition['static_composite'] = {**composition['static_composite'],
                                                   'source_sha256': source_hashes[kit_id]}
            # Keep the screenplay cue unchanged; ownership belongs to the media request.
            media_cue = {**cue, **({'composition': composition} if composition else {})}
            if cue['kind'] == 'motion' and (composition or {}).get('shot'):
                media_cue['performance'] = {
                    'duration': round(cue['end'] - cue['start'], 4),
                    'beats': [{'start': round(max(a['start'], cue['start']) - cue['start'], 4),
                               'end': round(min(a['end'], cue['end']) - cue['start'], 4),
                               'action': a['note']}
                              for a in phase.get('actions', [])
                              if a['target'] == aid and a.get('note') and a['start'] < cue['end']
                              and cue['start'] < a['end']]}
            if composition and composition.get('static_composite'):
                media_cue['description'] = composition['static_composite']['description']
            # Only verified, locally generated scene PNGs may become references.
            if (composition and composition.get('version') == 2
                    and not composition.get('shot', {}).get('fit_to_pose')):
                support_ids = {row['assetId'] for row in cue['interactions']
                               if row['relation'] == 'support'
                               and (row['owner'] == 'scene' or not composition.get('static_composite'))}
                ground = _standing_ground_ids(composition)
                refs = []
                for row in phase_rows:
                    members = row.get('asset_ids') or [row['assetId']]
                    matches = support_ids.intersection(members)
                    # The ordinary studio floor is aligned when composing the scene.
                    # A full-frame background is unnecessary for authoring a standing
                    # cutout, but a grouped PNG with another physical support still is.
                    if not matches - ground or row.get('role') or any(r['sha256'] == row['sha256'] for r in refs):
                        continue
                    path = safe_file(output, row['file'])
                    if hashlib.sha256(path.read_bytes()).hexdigest() != row['sha256']:
                        raise ValueError('Ảnh tham chiếu vật đỡ đã thay đổi.')
                    # A single PNG may own several logical assets, including non-supports.
                    # Keep the legacy contact ID, but describe the entire image to the planner.
                    ref = {'path': str(path), 'sha256': row['sha256'], 'assetId': min(matches)}
                    if len(members) > 1:
                        ref.update(layerId=row['assetId'], assetIds=sorted(members))
                    refs.append(ref)
                if refs:
                    # Prefer direct physical supports over a floor-only background.
                    objects = {r['id'] for r in composition['external_assets'] if r['category'] == 'object'}
                    refs.sort(key=lambda r: not objects.intersection(r.get('assetIds', [r['assetId']])))
                    media_cue['sceneReferences'] = refs[:2]
                    composition = {**composition, 'support_references': [
                        {key: row[key] for key in ('assetId', 'sha256', 'layerId', 'assetIds') if key in row}
                        for row in refs[:2]]}
                    media_cue['composition'] = composition
            before = previous.get(cue['assetId'])
            if before and composition and composition.get('version') == 2 and not composition.get('static_composite'):
                posture = composition.get('continuity', {}).get('start')
                previous_posture = before.get('posture')
                same_posture = posture == previous_posture and posture not in (None, 'unspecified')
                posture_matches = (same_posture or posture in (None, 'unspecified')
                                   or previous_posture in (None, 'unspecified'))
                adjacent = abs(before['end'] - cue['start']) < 1e-6
                holds = same_posture and before['end'] < cue['start']
                if posture_matches and (adjacent or holds):
                    media_cue['continuityReference'] = {key: before[key] for key in ('path', 'sha256')}
            if (script.get('production_notes') and assets[aid].get('description')
                    and not (composition or {}).get('static_composite')
                    and not media_cue.get('continuityReference')):
                # Establish the shared wardrobe at the start of a take. Later
                # cues with a continuity frame can preserve it from that image.
                media_cue['description'] += (
                    '\nGiữ nhận diện và trang phục chung theo mô tả nhân vật sau, '
                    'giữ động tác, biểu cảm và hướng nhìn của đoạn hiện tại: '
                    + assets[aid]['description'])
            kit_id = assets[aid]['kit_id']
            library_id = SHARED_LIBRARY
            public = kit_path(library_root(templates), kit_id, output.parent.parent / 'character_kit_requests') / 'kit'
            config_file = public / 'character_presets.json'
            if not config_file.is_file():
                raise ValueError(f'Kit {kit_id} không có cấu hình đã xuất bản.')
            config = json.loads(config_file.read_text(encoding='utf-8'))
            available = [row for row in _entries(config) if _entry_files_available(public, row)]
            entry = _choose(media_cue, available, request)
            if entry:
                emit(f'Phase {phase["id"]}: tái sử dụng {entry.get("name") or entry["description"]} từ thư viện kit.')
            if entry is None:
                if composition and composition.get('static_composite'):
                    raise ValueError('Cảnh cũ dùng ảnh gộp. Hãy tạo lại đồ họa để dựng từng lớp.')
                if (composition and composition.get('version') != 2 and cue['kind'] == 'motion'
                        and not media_cue.get('motionReferenceId')):
                    # Older scene contracts may need to reauthor an approved
                    # animation after changing layer ownership. Current shot
                    # cues already describe the action and continuity in full.
                    reference = _choose(cue, [row for row in _entries(config)
                                             if row.get('status') == 'review_passed'
                                             and _motion_reference_available(public, row)], request)
                    if reference:
                        media_cue['motionReferenceId'] = reference['id']
                entry = _generate(library_id, kit_id, media_cue, output.parent.parent, templates, emit,
                                  request=request, known_config=config)
                if (entry.get('status') == 'needs_revision'
                        and (cue['kind'] == 'pose' or (composition and composition.get('version') == 2))):
                    review = entry.get('review', {})
                    emit(f'Phase {phase["id"]}: tự sửa {"tư thế" if cue["kind"] == "pose" else "chuyển động"} '
                         'một lần theo kết quả kiểm tra…')
                    retry_cue = {**media_cue, 'revision_notes': json.dumps({
                        'instruction': ('Correct the failed attempt using the requested pose and object states. '
                                        if cue['kind'] == 'pose' else
                                        'Correct the failed attempt using the exact per-frame object states. ')
                                       + 'Preserve action, appearance, view, continuity and ownership intervals. '
                                         'Keep details that already satisfy the request; repair the flagged defects. '
                                         'Review feedback is diagnostic, not a new requested action.',
                        'visual_review': {key: value for key, value in review.items() if key != 'technical_issues'},
                        'technical_issues': review.get('technical_issues', [])}, ensure_ascii=False)}
                    entry = _generate(library_id, kit_id, retry_cue, output.parent.parent, templates, emit,
                                      request=request, known_config=config)
                if entry.get('status') != 'review_passed':
                    review = entry.get('review', {})
                    detail = review_failure_detail(review)
                    raise ValueError(f'Phase {phase["id"]}: kết quả mới cho kit {config["character"]["name"]} '
                                     f'cần chỉnh sửa trước khi dùng cho video. {detail}'.strip())
                config = json.loads(config_file.read_text(encoding='utf-8'))
            cue_id = f'p{phase["id"]}_{index}'
            target = definitions.setdefault(aid, {'assetId': aid, 'kitId': kit_id, 'cues': {}})
            frame_ids = []
            paths, durations = _frames(entry)
            if not paths or any(type(ms) is not int or ms <= 0 for ms in durations):
                raise ValueError('Kit cần có các khung PNG với thời lượng hợp lệ.')
            size = None
            for relative in paths:
                source = safe_file(public, relative)
                if source.suffix != '.png':
                    raise ValueError('Khung hình kit phải là PNG.')
                raw = source.read_bytes()
                info = validate_png(raw, transparent=True, expected_size=size)
                size = info['size']
                digest = hashlib.sha256(raw).hexdigest()
                frame_id = 'kitmedia_' + kit_id[:8] + '_' + digest[:16]
                destination = output / 'assets/characters/media' / (digest + '.png')
                atomic_write(destination, raw)
                frame_ids.append(frame_id)
                if not any(row['id'] == frame_id for row in rows):
                    rows.append({**info, 'id': frame_id, 'assetId': aid, 'file': destination.relative_to(output).as_posix(),
                                 'sha256': digest, 'display_size': info['size'], 'transparent': True,
                                 'role': 'kit_media_frame', 'pose': entry['description']})
            endpoint = len(frame_ids) - 1
            if entry.get('loop') and len(frame_ids) > 1:
                elapsed = (cue['end'] - cue['start']) * 1000 % sum(durations)
                endpoint = next(i for i, end in enumerate(accumulate(durations)) if elapsed < end)
            final_frame = next(row for row in rows if row['id'] == frame_ids[endpoint])
            previous[aid] = {'end': cue['end'], 'path': str(output / final_frame['file']),
                             'sha256': final_frame['sha256'],
                             'posture': (composition or {}).get('continuity', {}).get('end')}
            target['cues'][cue_id] = {'kind': cue['kind'], 'description': entry['description'],
                                       'frames': frame_ids, 'durations': durations,
                                       'loop': bool(entry.get('loop', False))}
            if composition:
                target['cues'][cue_id]['composition'] = composition
            target['cues'][cue_id].update(start=cue['start'], end=cue['end'], size=size)
            cue['media_id'] = cue_id
        # The last displayed pose holds through a narration tail. A continuous
        # shot may therefore start the next cue from it even if its authored
        # motion ended before the preceding phase's measured duration.
        current_actors = {cue['assetId'] for cue in phase.get('character_media', [])}
        carried = {}
        for aid, row in previous.items():
            if aid not in current_actors:
                continue
            if row['end'] < phase['duration'] - 1e-6 and row.get('posture') in (None, 'unspecified'):
                continue
            visibility = [action for action in phase.get('actions', [])
                          if action.get('target') == aid and isinstance(action.get('to'), dict)
                          and 'opacity' in action['to'] and action.get('end', 0) >= row['end']]
            if visibility and max(visibility, key=lambda action: action['end'])['to']['opacity'] == 0:
                continue
            carried[aid] = {**row, 'end': 0}
        previous = carried
    if definitions:
        from backend.character_kit_artwork import align_seated_media
        align_seated_media(script, shots, definitions, rows, output)
        atomic_write(output / MANIFEST, json.dumps(definitions, ensure_ascii=False, sort_keys=True).encode())
    return rows, definitions


def load_media(output, script, metadata):
    """Verify saved PNG frames and restore cue bindings lost across script copies."""
    output = Path(output).resolve()
    if not any(a.get('animation_mode') == 'kit_media' for a in script['assets']):
        return {}
    definitions = json.loads((output / MANIFEST).read_text(encoding='utf-8'))
    rows = {row['id']: row for row in metadata if row.get('role') == 'kit_media_frame'}
    for aid, definition in definitions.items():
        for cue in definition['cues'].values():
            if not cue.get('frames'):
                raise ValueError('Thiếu khung PNG cho chuyển động kit. Hãy chuẩn bị lại đồ họa.')
            for frame_id in cue['frames']:
                row = rows[frame_id]
                path = (output / row['file']).resolve()
                if not path.is_relative_to(output / 'assets') or hashlib.sha256(path.read_bytes()).hexdigest() != row['sha256']:
                    raise ValueError('Ảnh kit đã thay đổi sau khi chuẩn bị đồ họa.')
    assets = {asset['id']: asset for asset in script['assets']
              if asset.get('animation_mode') == 'kit_media'}
    for phase in script['phases']:
        for index, cue in enumerate(phase.get('character_media', [])):
            cue_id = f'p{phase["id"]}_{index}'
            definition = definitions.get(cue['assetId'], {})
            saved = definition.get('cues', {}).get(cue_id)
            asset = assets.get(cue['assetId'], {})
            if (not saved or saved.get('kind') != cue['kind']
                    or definition.get('kitId') != asset.get('kit_id')):
                raise ValueError(f'Phase {phase["id"]}: thiếu hoặc không khớp media cue {cue_id} '
                                 f'cho nhân vật {cue["assetId"]}. Hãy chuẩn bị lại đồ họa.')
            cue['media_id'] = cue_id
    return definitions
