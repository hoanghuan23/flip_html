"""Edit a single scene source, then publish a checked immutable snapshot."""
import base64
import contextlib
import copy
import hashlib
import json
from pathlib import Path
import shutil
import sys
import traceback
import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

import motion_canvas_motion as mc
from render_engines import engine_for_context
import contact_alignment as contacts
from cartoon_review import VisualReviewMismatch, review_plan
import plant_kurzge as planner
from .output_paths import named_output, output_id, resolve_output
from .phase_edits import read_json, write_json, validate_edit_source
from .state import read_worker_input


class AssetChange(BaseModel):
    model_config = ConfigDict(extra='forbid')
    assetId: str | None = Field(default=None, pattern=r'^[A-Za-z_][A-Za-z0-9_-]{0,159}$')
    name: str = Field(min_length=1, max_length=160)
    category: Literal['background', 'character', 'object', 'ui', 'effect'] = 'object'
    prompt: str = Field(default='', max_length=6000)
    referenceAssetIds: list[str] = Field(default_factory=list, max_length=5)
    transparent: bool = False
    size: tuple[int, int] = (1024, 1024)


class SceneChange(BaseModel):
    """An open-ended source edit, independent of screenplay motion actions."""
    model_config = ConfigDict(extra='forbid')
    operation: str = Field(min_length=1, max_length=80)
    target: str = Field(min_length=1, max_length=1000)
    instruction: str = Field(min_length=1, max_length=6000)
    start: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    end: float | None = Field(default=None, ge=0, allow_inf_nan=False)


class TextCheck(BaseModel):
    model_config = ConfigDict(extra='forbid')
    text: str = Field(min_length=1, max_length=1000)
    state: Literal['present', 'absent']
    time: float | None = Field(default=None, ge=0, allow_inf_nan=False)


class EditPlan(BaseModel):
    model_config = ConfigDict(extra='forbid')
    intent: Literal['answer', 'edit']
    message: str = Field(min_length=1, max_length=4000)
    assets: list[AssetChange] = Field(default_factory=list, max_length=10)
    description: str | None = Field(default=None, max_length=3000)
    caption: str | None = Field(default=None, max_length=3000)
    initialState: str | None = Field(default=None, max_length=6000)
    finalState: str | None = Field(default=None, max_length=6000)
    camera: dict | None = None
    sceneDesign: dict | None = None
    sceneChanges: list[SceneChange] = Field(default_factory=list, max_length=100)
    textChecks: list[TextCheck] = Field(default_factory=list, max_length=100)
    actions: list[dict] | None = None
    whiteboard: dict[str, str] | None = None
    characterMedia: list[dict] | None = None
    pngSpeaker: str | None = None


PLAN_RULES = '''You edit ONE existing video phase in Vietnamese conversation.
Classify a question or ambiguous request as answer (ask clarification if needed).
For an explicit edit return intent edit and a concise Vietnamese explanation.
Preserve narration, voiceover, audio, duration, phase ID, phase order and style.
You may edit visual description/actions and on-screen text, composition and motion.
Use sceneChanges for arbitrary visual source edits: add/remove/replace elements,
rewrite text, change typography/colors, rearrange layers, reframe the camera,
change paths, timing, transitions or effects, and combine multiple requests.
operation is an open-ended description, NOT the screenplay action vocabulary.
target identifies an exact existing source key/ref, literal text, asset ID, or a
clear visual description; code-only nodes do NOT need to be declared as assets.
instruction must say what to change and what nearby details to preserve. Optional
start/end limit the edit to a window within this phase; omit both for the full phase.
For example removing a title uses sceneChanges with operation remove, target the
literal title and instruction remove its Txt and dedicated panel throughout the
phase, preserving other signs/background text. Leave actions null if unrelated.
For text edits add textChecks: absent for removed/replaced old text, present for
new text. time optionally checks a specific phase second; absent without time
checks every sampled frame, present without time requires at least one sample.
These checks inspect native text nodes, not lettering baked into PNG artwork.
Use the full native node text; comparisons normalize whitespace and match exactly.
Keep description/caption/initialState/finalState consistent with requested edits
when they mention affected content. Do not change caption for unrelated titles.
When changing shot layout, camera, contacts or resource boundaries, update
sceneDesign using the existing scene_design format in this same plan. Preserve
unaffected design; sceneChanges are authoritative over previous shot notes.
Keep sceneDesign.layers in back-to-front order. For partial coverage of a kit
actor by a separate foreground PNG, preserve or update sceneDesign.occlusions
entries {actor, occluder, behind, in_front} with logical asset IDs and body
regions. Keep the foreground scene-owned. For existing combined scenery reuse
the original image and describe the near edges in contacts for masking.
Use one asset ID per new layer. Keep supports and independent objects beside
the kit; include only held or worn props in characterMedia with owner="actor".
actions, when supplied, REPLACE the complete screenplay motion list. Only use
move/rotate/scale/fade/morph/loop, target a declared screenplay asset ID, provide
start/end within duration and object-valued from/to (move x/y, rotate angle,
scale scale, fade opacity, morph pose, loop offsetX/offsetY/period).
Never put remove, text editing, or an invented title ID into actions. Remove
obsolete motion actions/cues if deleting a subject; actions may be [] for a still
scene. For a new PNG, optionally assign assets[].assetId and use that exact ID in
actions/sceneChanges; it must not collide with existing IDs. Other new PNG IDs
are allocated by the application. Native text/shapes need no PNG asset request.
Only request new assets when existing assets/code cannot meet the request. Text,
numbers and charts must remain code. Never redraw original kit character parts.
For an @named character use complete reviewed kit PNGs and preserve kit_id.
When changing its pose or action provide characterMedia entries with assetId, kind
(pose or motion), Vietnamese description, view, start and end. A motion cue covers
the entire action interval. Do not add an AssetChange for the kit character.
New assets are phase-local; existing assets are immutable. When replacing artwork,
request a new asset, then the code step will receive its allocated ID. For generated
artwork use prompt, size and optional referenceAssetIds to preserve identity/style.
Return ONLY JSON conforming to the supplied schema, no markdown.
'''


def prepare_edit(script, index, plan, text, style_id, assets=(), *, context=None):
    """Validate a fresh candidate before generating images or touching a snapshot."""
    from character_media import bind_script, validate_cues, validate_motion_cues
    candidate = copy.deepcopy(script)
    original = script['phases'][index - 1]
    phase = candidate['phases'][index - 1]
    asset_ids = []
    known = {asset['id'] for asset in candidate['assets']}
    referenceable = {asset['id'] for asset in assets}
    for change in plan.assets:
        asset_id = change.assetId or 'edit_' + uuid.uuid4().hex
        if asset_id in known:
            raise ValueError(f'Asset mới trùng ID đã có: {asset_id}. Hãy dùng ID mới.')
        if any(type(n) is not int or not 1 <= n <= 4096 for n in change.size):
            raise ValueError('Kích thước ảnh mới phải nằm trong 1..4096.')
        if not change.prompt.strip():
            raise ValueError('Thiếu mô tả ảnh cần tạo.')
        if set(change.referenceAssetIds) - referenceable:
            raise ValueError('Tài nguyên tham khảo không thuộc preview hoặc chưa được tạo.')
        known.add(asset_id)
        referenceable.add(asset_id)
        asset_ids.append(asset_id)
        candidate['assets'].append({'id': asset_id, 'name': change.name, 'category': change.category,
            'description': change.prompt or change.name, 'render_mode': 'png',
            'phase_ids': [phase['id']],
            'render_reason': 'Phase-local chat revision.', 'image_size': list(change.size)})
    for source, destination in (('description', 'description'), ('caption', 'caption'),
            ('initialState', 'initial_state'), ('finalState', 'final_state'), ('camera', 'camera'),
            ('sceneDesign', 'scene_design'),
            ('actions', 'actions'), ('characterMedia', 'character_media')):
        value = getattr(plan, source)
        if value is not None:
            phase[destination] = copy.deepcopy(value)
    if 'pngSpeaker' in plan.model_fields_set:
        phase['png_speaker'] = plan.pngSpeaker
    for change in plan.sceneChanges:
        if (change.start is None) != (change.end is None):
            raise ValueError('sceneChanges cần cả start và end hoặc bỏ cả hai.')
        if change.start is not None and not 0 <= change.start < change.end <= phase['duration']:
            raise ValueError('Khoảng sửa sceneChanges phải nằm trong thời lượng phase.')
    for check in plan.textChecks:
        if not check.text.strip() or (check.time is not None and check.time > phase['duration']):
            raise ValueError('textChecks cần nội dung chữ và thời điểm nằm trong phase.')
    from style_capabilities import kit_enabled, require_screenplay
    import whiteboard
    if kit_enabled(context):
        bind_script(candidate, whiteboard.lesson_text(text, context), style_id, add_missing=True)
    if whiteboard.active(original):
        if plan.whiteboard is not None:
            phase['whiteboard'] = {**phase.get('whiteboard', {}), **plan.whiteboard}
        whiteboard.restore_host(candidate, script)
        whiteboard.apply_stage(candidate, phases=[phase])
    elif plan.whiteboard is not None:
        raise ValueError('Phong cách hiện tại không dùng bảng trắng.')
    errors = planner.validate(candidate, allow_empty_actions=True)
    if errors:
        raise ValueError('; '.join(errors))
    require_screenplay(candidate, context)
    old_layers = original.get('scene_design', {}).get('layers', [])
    if any(len(layer['asset_ids']) > 1 and layer not in old_layers
           for layer in phase.get('scene_design', {}).get('layers', [])):
        raise ValueError('Mỗi lớp mới chỉ chứa một asset. Cảnh cũ cần dựng lại đồ họa để thay ảnh gộp.')
    if plan.characterMedia is not None:
        if any(cue.get('static_composite') for cue in original.get('character_media', [])):
            raise ValueError('Cảnh cũ dùng ảnh gộp. Hãy tạo lại đồ họa để đổi tư thế hoặc chuyển động.')
        for cue in phase.get('character_media', []):
            if cue.get('static_composite') or any(item['owner'] == 'actor'
                    and item['relation'] not in ('held', 'worn') for item in cue.get('interactions', [])):
                raise ValueError('Chỉ đạo cụ được cầm hoặc đeo mới thuộc ảnh nhân vật.')
    if phase.get('scene_design') or phase.get('render_plan'):
        from scene_design import phase_layers
        phase['render_plan'] = phase_layers(candidate, phase)
    validate_cues(candidate)
    if plan.actions is not None or plan.characterMedia is not None:
        validate_motion_cues(candidate, phases=[phase])
    return candidate, asset_ids


def add_assets(output, script, plan, asset_ids):
    from image_asset_generator import ImageAssetGenerator, validate_png
    assets = mc.load_assets(output)
    added = []
    for change, asset_id in zip(plan.assets, asset_ids):
        destination = output / 'assets' / (asset_id + '.png')
        if not change.prompt.strip():
            raise ValueError('Thiếu mô tả ảnh cần tạo.')
        refs = []
        for reference_id in change.referenceAssetIds:
            row = next((row for row in assets if row['id'] == reference_id), None)
            if row is None:
                raise ValueError('Tài nguyên tham khảo không thuộc preview.')
            refs.append(output / row['file'])
        generated, _ = ImageAssetGenerator(output / 'generated_images', resume=True,
                                           usage_stage='phase_edits').generate(
            change.prompt + '\nSAVED STYLE:\n' + json.dumps(read_json(output / 'render_config.json'), ensure_ascii=False),
            transparent=change.transparent, requested_size=list(change.size), reference_images=refs)
        shutil.copy2(generated, destination)
        raw = destination.read_bytes()
        info = validate_png(raw)
        row = {**info, 'id': asset_id, 'assetId': asset_id, 'pose': change.name,
               'file': f'assets/{asset_id}.png', 'sha256': hashlib.sha256(raw).hexdigest(),
               'display_size': info['size'], 'transparent': change.transparent}
        assets.append(row)
        added.append({'id': asset_id, 'name': change.name, 'size': info['size']})
        definition = next(asset for asset in script['assets'] if asset['id'] == asset_id)
        definition['image_size'] = info['size']
    write_json(output / 'png_assets.json', {'version': 1, 'assets': assets})
    return added


def refresh_media(output, script, context):
    from character_media import prepare_media
    from character_speech import prepare_png_speakers
    has_kit = any(asset.get('animation_mode') == 'kit_media' for asset in script['assets'])
    if not has_kit and not any(phase.get('png_speaker') for phase in script['phases']):
        return {}
    from png_assets import refresh_kit_layers
    existing = [row for row in mc.load_assets(output)
                if Path(row['file']).suffix == '.png'
                and (row.get('role') not in ('kit_media_frame', 'kit_media_mouth') or row.get('reviewed_layer'))]
    if has_kit:
        existing = refresh_kit_layers(script, context, output, existing)
    rows, definitions = (prepare_media(script, context, output)
                         if any(p.get('character_media') for p in script['phases']) else ([], {}))
    metadata = existing + rows
    prepare_png_speakers(script, metadata, output)
    write_json(output / 'png_assets.json', {'version': 1, 'assets': metadata})
    return definitions


def prepare_edited_assets(output, source, original, script, phase, plan, asset_ids, context, instruction):
    from asset_review import load_review_images, review_specs
    from png_assets import PNGAssetLibrary

    saved = {row['id']: row for row in mc.load_assets(output)}
    pose_actors = {asset['id'] for asset in script['assets'] if asset.get('animation_mode') == 'image_pose'}
    needs_poses = plan.actions is not None and any(
        spec['source_id'] in pose_actors and phase['id'] in spec['phase_ids']
        and any(pose['id'] not in saved for pose in spec['poses'])
        for spec in review_specs(output, script))
    new_speaker = (phase.get('png_speaker')
                   and phase.get('png_speaker') != original['phases'][phase['id'] - 1].get('png_speaker'))
    changed_background = phase.get('stage') != original['phases'][phase['id'] - 1].get('stage')
    if not needs_poses and not new_speaker and not changed_background:
        added = add_assets(output, script, plan, asset_ids)
        refresh_media(output, script, context)
        return script, added

    references = {aid: [output / saved[rid]['file'] for rid in change.referenceAssetIds]
                  for change, aid in zip(plan.assets, asset_ids) if change.referenceAssetIds}
    library = PNGAssetLibrary(script, output, style_context=context).prepare(
        reuse_reviewed=load_review_images(source, original), edit_references=references, edit_instruction=instruction)
    names = {aid: change.name for change, aid in zip(plan.assets, asset_ids)}
    added = [{'id': row['id'], 'name': names[row['assetId']], 'size': row['size']}
             for row in library.metadata if row['assetId'] in names]
    return library.script, added


def publish(storage, output, session, script, context, changed_index, code, emit, text_checks=(),
            *, contact_plan=None, request=None, attempt=1, visual=None):
    """Restamp wrappers and recheck all phases; retain untouched bundles byte-for-byte."""
    from png_assets import normalize_assets
    script = normalize_assets(script, context)
    from motion_policy import motion_checks
    from .graphics import completed_snapshot
    from generate_kurzge import write_index
    engine = engine_for_context(context)
    assets = engine.load_assets(output)
    fingerprint = engine.scene_fingerprint(script, context, assets)
    write_json(output / 'kich_ban.json', script)
    write_json(output / 'assets.meta.json', {'fingerprint': fingerprint, 'renderer': engine.VERSION})
    # All original bundles remain immutable. Only the edited phase is compiled.
    for index, phase in enumerate(script['phases'], 1):
        if index == changed_index:
            from png_assets import embedded_assets
            from character_media import load_media
            emit(stage='compiling')
            resources = mc.phase_resources(script, phase, context, assets, embedded_assets(output, assets),
                                           load_media(output, script, assets), map_root=output / 'maps')
            compiled = engine.compile_scene(code, phase['duration'], output,
                overlays=engine.illustration_overlays(output, phase), **resources)
            write_json(output / f'phase_{index}.compile.json', compiled)
            saved = {'code': code, 'bundle': compiled['bundle']}
        else:
            saved = read_json(output / f'phase_{index}.scene.json')
        page = engine.scene_page(phase, saved['bundle'], fingerprint)
        emit(stage='checking')
        review = {}
        if (contact_plan or visual) and index == changed_index:
            review = dict(contact_plan=contact_plan, request=request,
                          review_dir=output / 'checks' / f'phase_{index}' / f'edit_{attempt}')
            if visual:
                review['visual_review'] = visual
        report = engine.check_page(page, phase, output, motion=motion_checks(script, index), **review,
                               text_checks=text_checks if index == changed_index else ())
        if review:
            decisions_path = output / f'phase_{index}.decisions.json'
            decisions = read_json(decisions_path) if decisions_path.exists() else {}
            if contact_plan:
                decisions.update(contactAlignment=contact_plan['measurements'], visualReview='contacts_passed')
            for key in ('cartoonReview', 'mapReview'):
                if key in report:
                    decisions[key] = report[key]
            write_json(decisions_path, decisions)
            report['renderDecisions'] = decisions
        if index != changed_index:
            prior = read_json(output / f'phase_{index}.check.json')
            for key in ('cartoonReview', 'mapReview'):
                if key in prior:
                    report[key] = prior[key]
        report.update(fingerprint=fingerprint, artifact=engine.artifact_hash(output, page, saved['code'], saved['bundle']))
        saved.update(fingerprint=fingerprint, phase=phase)
        (output / f'phase_{index}.tsx').write_text(saved['code'], encoding='utf-8')
        write_json(output / f'phase_{index}.scene.json', saved)
        write_json(output / f'phase_{index}.check.json', report)
        (output / f'phase_{index}.html').write_text(page, encoding='utf-8')
    write_index(script, output, fingerprint)
    from token_usage import merge_usage
    # The session journal is cumulative across edits. Always add it to the
    # original snapshot, so a second edit cannot charge the first edit twice.
    root_preview = resolve_output(storage / 'previews', session['rootSnapshotId'])
    root_usage = read_json(root_preview / 'snapshot.json').get('tokenUsage', {})
    usage = merge_usage(root_usage, read_json(storage / 'phase_edits' / session['id'] / 'token_usage.json'))
    write_json(output / 'token_usage.json', usage)
    config = {key: session['snapshot'][key] for key in ('projectId', 'scriptId', 'categoryId', 'styleId')}
    snapshot = completed_snapshot(storage, {'id': output_id(output), 'config': config}, fingerprint)
    snapshot.update(editSessionId=session['id'], rootSnapshotId=session['rootSnapshotId'])
    write_json(output / 'snapshot.json', snapshot)
    return snapshot


def execute(directory, emit, request=None):
    request = request or planner.request_text
    session = read_worker_input(directory)
    operation = session['operation']
    storage = directory.parent.parent
    source = resolve_output(storage / 'previews', operation['baseSnapshotId'])
    script = read_json(source / 'kich_ban.json')
    context = read_json(source / 'render_config.json')
    engine = engine_for_context(context)
    validate_edit_source(source, session['snapshot'])
    index = next(i for i, phase in enumerate(script['phases'], 1) if str(phase['id']) == operation['phaseId'])
    phase = script['phases'][index - 1]
    thread = session['threads'][operation['phaseId']]
    conversation = [{key: message[key] for key in ('id', 'role', 'text', 'time') if key in message}
                    for message in thread['messages']]
    work = directory / 'operations' / operation['id']
    work.mkdir(parents=True, exist_ok=True)
    plan = None
    emit(stage='analyzing')
    screenshot = work / 'current.png'
    last = next(message for message in reversed(thread['messages']) if message['role'] == 'user')
    from style_capabilities import (contract, input_issues, input_rules, kit_enabled, rejection,
                                    speech_plan_issues, visual_issues, visual_plan_schema)
    known = input_issues(context, last['text'])
    mc.run_tool(['node', str(mc.ROOT / 'frontend/scripts/check-motion-canvas.cjs')], payload={
        'html': (source / f'phase_{index}.html').read_text(encoding='utf-8'), 'root': str(source.resolve()),
        'renderer': engine.VERSION, 'duration': phase['duration'],
        'screenshot': str(screenshot.resolve()), 'screenshotTime': last['time']})
    attachments = ['data:image/png;base64,' + base64.b64encode(screenshot.read_bytes()).decode()]
    visual_context = {'phase': phase, 'assets': mc.load_assets(source),
                      'screenplayAssets': script['assets'], 'style': context,
                      'source': (source / f'phase_{index}.tsx').read_text(encoding='utf-8'),
                      'conversation': conversation,
                      'attachedImageOrder': ['current-preview']}
    from character_media import KIT_ACTION_RULES, KIT_SPEECH_RULES, script_prompt
    style_check = input_rules(context, include_summary=False)
    schema = visual_plan_schema(EditPlan.model_json_schema(), bool(style_check))
    prompt = PLAN_RULES + '\nSCHEMA:\n' + json.dumps(schema) + '\nCONTEXT:\n' + json.dumps(visual_context, ensure_ascii=False)
    prompt += contract(context, include_summary=True) + style_check
    import whiteboard
    if whiteboard.active(phase):
        prompt += whiteboard.EDIT_RULES + '\nReturn whiteboard with only changed fields, e.g. {"outfit": "áo blouse trắng"}.'
    prompt += '\nUse intent=answer for questions or ambiguity. Python handles style scope from visual_requirements.'
    prompt += '\nFor PNG pose changes, use morph actions with named pose states so the image library can prepare them.'
    prompt += '\nFor a PNG speaker edit, use pngSpeaker to set or clear the screenplay png_speaker field.'
    lesson = whiteboard.lesson_text(last['text'], context)
    if kit_enabled(context):
        prompt += script_prompt(lesson, context['id']) or (
            KIT_ACTION_RULES + KIT_SPEECH_RULES if phase.get('character_media') else '')
    from character_media import mentions, plain
    named_kits = mentions(lesson, context['id']) if kit_enabled(context) else {}
    feedback = ''
    for attempt in range(3):
        try:
            value = planner.extract_json(request(prompt + feedback, reference_images=attachments))
            if not isinstance(value, dict):
                raise ValueError('Kế hoạch sửa phải là một đối tượng JSON.')
            requirements = value.pop('visual_requirements', None)
            if issues := known + visual_issues(context, last['text'], requirements):
                plan = EditPlan(intent='answer', message=str(rejection(context, issues))[:4000])
                break
            plan = EditPlan.model_validate(value)
            if any(plain(change.name) in named_kits for change in plan.assets):
                raise ValueError('Nhân vật @ phải dùng kit, không tạo ảnh asset mới.')
            if plan.intent == 'edit':
                candidate, asset_ids = prepare_edit(script, index, plan, last['text'], context['id'],
                                                    visual_context['assets'], context=context)
                if style_check and (issues := speech_plan_issues([candidate['phases'][index - 1]], requirements)):
                    raise ValueError('\n'.join(issues))
            break
        except ValueError as error:
            if attempt == 2:
                if known:
                    raise rejection(context, known)
                raise ValueError('Không lập được kế hoạch sửa hợp lệ sau 3 lần: ' + str(error)) from error
            feedback = ('\nPREVIOUS PLAN:\n' + plan.model_dump_json() if plan else '')
            feedback += ('\nREPAIR PLAN ERROR:\n' + str(error)
                         + '\nUse sceneChanges for source/node edits; actions are only valid screenplay motion. '
                           'Return the complete corrected plan as JSON.')
        except OSError:
            if known:
                raise rejection(context, known)
            raise
    write_json(work / 'plan.json', plan.model_dump(mode='json'))
    if plan.intent == 'answer':
        write_json(work / 'result.json', {'message': plan.message})
        return
    output = named_output(storage / 'previews', uuid.uuid4().hex, script['title'])
    try:
        shutil.copytree(source, output, ignore=shutil.ignore_patterns('snapshot.json', 'preview.json', 'prompts', '*.log', '*.bak'))
        emit(stage='images')
        script, added = prepare_edited_assets(output, source, script, candidate, candidate['phases'][index - 1],
                                             plan, asset_ids, context, last['text'])
        phase = script['phases'][index - 1]
        from character_media import load_media
        assets = engine.load_assets(output)
        media = load_media(output, script, assets)
        contact_plan = contacts.prepare(output, phase, index, assets, media, request)
        if contact_plan:
            attachments = contact_plan['images'] + attachments
        prompt = (engine.scene_prompt(script, index, context, None, assets, media,
                                      **({'map_root': output / 'maps'} if script.get('map') else {}))
                  + getattr(engine, 'contact_instructions', contacts.instructions)(contact_plan)
                  + '\nEDIT THE CURRENT SOURCE; PRESERVE UNREQUESTED DETAILS:\n' + (source / f'phase_{index}.tsx').read_text(encoding='utf-8')
                  + '\nUSER CONVERSATION:\n' + json.dumps(conversation, ensure_ascii=False)
                  + '\nEDIT PLAN:\n' + plan.model_dump_json() + '\nALLOCATED NEW ASSETS:\n' + json.dumps(added)
                  + '\nUse allocated IDs for new assets. Keep original kit character identity and reuse existing artwork unless requested.'
                  + '\nApply EVERY sceneChanges instruction directly to the current source, including code-only nodes. '
                    'Targets may be literal text or source refs, not just asset IDs. Make the smallest source changes '
                    'that fulfill the latest request; preserve unrelated geometry, motion and timing. '
                    'Do not restore content removed by prior successful edits. The latest request supersedes '
                    'conflicting earlier requests. Return the complete scene module. Satisfy all textChecks.')
        feedback = ''
        visual = review_plan(script, index, context, edited=True)
        repaired_visual = False
        for attempt in range(3):
            emit(stage='generating')
            raw = request(prompt + feedback, reference_images=attachments)
            try:
                result = planner.extract_json(raw)
                if not isinstance(result, dict) or set(result) != {'code'} or not isinstance(result['code'], str):
                    raise ValueError('Cần JSON chỉ chứa chuỗi code animation.')
                snapshot = publish(storage, output, session, script, context, index, result['code'], emit,
                                   contact_plan=contact_plan, request=request, attempt=attempt + 1, visual=visual,
                                   text_checks=[check.model_dump(mode='json') for check in plan.textChecks])
                break
            except (ValueError, KeyError) as error:
                (output / 'snapshot.json').unlink(missing_ok=True)
                if attempt == 2:
                    raise ValueError('Không dựng được phase sau 3 lần thử: ' + str(error)) from error
                feedback = '\nPREVIOUS CODE:\n' + raw[-200000:] + '\nREPAIR ERROR:\n' + str(error)
                if isinstance(error, contacts.ContactMismatch):
                    attachments = contact_plan['images'] + [error.preview]
                    feedback += '\nThe last attached image shows the failed composite. Correct its layout.'
                if isinstance(error, VisualReviewMismatch):
                    if repaired_visual:
                        raise
                    repaired_visual = True
                    if mc.reference_options()['supported']:
                        attachments = [*attachments, error.preview]
        message = plan.message
        write_json(work / 'result.json', {'message': message, 'snapshot': snapshot})
    except BaseException:
        shutil.rmtree(output, ignore_errors=True)
        raise


def run(directory):
    directory = Path(directory)
    def emit(**event):
        print(json.dumps(event, ensure_ascii=True), flush=True)
    try:
        from token_usage import collect_usage, phase_usage
        session = read_worker_input(directory)
        with (directory / 'worker.log').open('a', encoding='utf-8') as log, contextlib.redirect_stderr(log):
            # Keep the JSON protocol separate from diagnostics printed by integrations.
            protocol = sys.stdout
            def protocol_emit(**event):
                print(json.dumps(event, ensure_ascii=True), file=protocol, flush=True)
            with contextlib.redirect_stdout(log), collect_usage(directory, 'phase_edits', protocol_emit), phase_usage(session['operation']['phaseId']):
                execute(directory, protocol_emit)
        emit(status='succeeded')
    except Exception as error:
        with (directory / 'worker.log').open('a', encoding='utf-8') as log:
            log.write(traceback.format_exc())
        emit(status='failed', error=str(error))


if __name__ == '__main__':
    run(sys.argv[1])
