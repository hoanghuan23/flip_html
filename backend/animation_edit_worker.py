"""Plan changes across a video and build a candidate snapshot."""
import base64
import contextlib
import copy
import json
import math
from pathlib import Path
import re
import shutil
import sys
import traceback
from typing import Literal

from PIL import Image, ImageOps
from pydantic import BaseModel, ConfigDict, Field

import contact_alignment as contacts
from cartoon_review import VisualReviewMismatch, review_plan
import motion_canvas_motion as mc
from render_engines import engine_for_context
import plant_kurzge as planner
from asset_review import load_review_images
from character_media import KIT_ACTION_RULES, KIT_SPEECH_RULES, load_media, script_prompt, validate_cues, validate_motion_cues
from generate_kurzge import write_index
from motion_policy import motion_checks
from png_assets import PNGAssetLibrary, embedded_assets, image_specs, normalize_assets
from scene_design import shot_keys
from asset_review import review_specs
from token_usage import collect_usage, merge_usage, phase_usage
from .graphics import completed_snapshot
from .narration import prepare_narration
from .output_paths import resolve_output
from .phase_edit_worker import TextCheck
from .phase_edits import read_json, validate_edit_source, write_json
from .scripts import project_script
from .state import read_worker_input
from .still_previews import load_stills


class AssetEdit(BaseModel):
    model_config = ConfigDict(extra='forbid')
    id: str = Field(pattern=r'^[A-Za-z_][A-Za-z0-9_-]{0,159}$')
    fields: dict = Field(default_factory=dict)
    remove: bool = False
    referenceImageIds: list[str] = Field(default_factory=list, max_length=4)


class PhaseEdit(BaseModel):
    model_config = ConfigDict(extra='forbid')
    id: int
    instruction: str = Field(min_length=1, max_length=6000)
    fields: dict = Field(default_factory=dict)
    textChecks: list[TextCheck] = Field(default_factory=list, max_length=30)


class Plan(BaseModel):
    model_config = ConfigDict(extra='forbid')
    intent: Literal['edit', 'clarify']
    message: str = Field(min_length=1, max_length=4000)
    title: str | None = None
    assets: list[AssetEdit] = Field(default_factory=list, max_length=100)
    phases: list[PhaseEdit] = Field(default_factory=list, max_length=100)


ASSET_FIELDS = {'name', 'category', 'description', 'render_mode', 'image_size', 'kit_id', 'animation_mode'}
PHASE_FIELDS = {'name', 'description', 'narration', 'voiceover', 'caption', 'initial_state', 'final_state',
                'camera', 'scene_design', 'actions', 'annotations', 'character_media', 'duration', 'background_image',
                'illustration_events', 'png_speaker', 'speaker', 'whiteboard'}
PLAN_RULES = '''Edit an entire existing animation from the Vietnamese request. Return JSON matching the schema.
Use intent clarify with one Vietnamese question when the target is ambiguous. Otherwise describe the changes in Vietnamese.
Each phases entry carries an instruction for its scene source and only changed screenplay fields. Include every direct and indirect
phase, including phases sharing a changed subject, intentional shot continuity and branch_from links. Preserve phase IDs and
order. Preserve title, unrelated narration/audio, timing, actions, composition and style unless explicitly affected.
Keep a nonempty spoken voiceover for every narrated phase; adapt its wording to the updated scene when needed.
Update the detailed visual description before generating replacement artwork. Describe the model's appearance, proportions
and required views. Update phase descriptions where they describe the changed subject. When using an attachment, assign
its exact ID in the target asset's referenceImageIds. The attachment is
an appearance reference, not a scene layer. Use render_mode png for newly illustrated assets and code for native text/shapes.
For an existing rendered character kit preserve its kit ID and change its character_media cues when changing poses or motions.
When removing a subject update actions, character_media, and scene_design layers that reference it. For changes to literal
display text include textChecks (present or absent) as applicable. Camera cuts and deliberate transitions are valid.
Keep an existing layer's image_variant when its PNG can be reused. Assign a new variant and describe its drawing requirements
if a phase needs a genuinely different view, scenery or baked lighting.'''


def png_attachments(directory, rows):
    result = {}
    for row in rows:
        target = directory / f"reference-{row['id']}.png"
        with Image.open(directory / row['filename']) as opened:
            image = ImageOps.exif_transpose(opened).convert('RGBA')
            image.thumbnail((1400, 1400))
            image.save(target)
        result[row['id']] = target
    return result


def data_url(path):
    return 'data:image/png;base64,' + base64.b64encode(path.read_bytes()).decode('ascii')


def prepare_candidate(original, plan, attachment_ids, context):
    import whiteboard
    from .narration import character_voices, phase_voice

    candidate = copy.deepcopy(original)
    if voices := context.get('preset', {}).get('character_voices'):
        candidate['character_voices'] = dict(voices)
    assets = {asset['id']: asset for asset in candidate['assets']}
    by_id = {phase['id']: phase for phase in candidate['phases']}
    phase_edits = {row.id: row for row in plan.phases}
    if len(phase_edits) != len(plan.phases) or phase_edits.keys() - by_id.keys():
        raise ValueError('Kế hoạch chứa đoạn không tồn tại hoặc trùng ID.')
    if len({row.id for row in plan.assets}) != len(plan.assets):
        raise ValueError('Kế hoạch chứa tài nguyên trùng ID.')
    if not plan.assets and not phase_edits and plan.title is None:
        raise ValueError('Kế hoạch chưa chỉ rõ thay đổi nào.')
    for row in plan.assets:
        if row.fields.keys() - ASSET_FIELDS or set(row.referenceImageIds) - attachment_ids:
            raise ValueError(f'Thuộc tính hoặc ảnh mẫu của {row.id} không hợp lệ.')
        if row.remove:
            if row.id not in assets or row.fields or row.referenceImageIds:
                raise ValueError(f'Không thể xóa tài nguyên {row.id}.')
            del assets[row.id]
            continue
        asset = assets.setdefault(row.id, {'id': row.id})
        asset.update(row.fields)
        if row.referenceImageIds and (not row.fields.get('description') or asset.get('render_mode') != 'png'
                                      or asset.get('animation_mode') == 'kit_media' or asset.get('illustration_number')):
            raise ValueError('Đối tượng vẽ theo ảnh mẫu cần mô tả mới và lớp PNG riêng. '
                             'Nếu thay ảnh tải lên hoặc nhận diện kit, hãy khai báo asset PNG mới.')
    if attachment_ids and not any(row.referenceImageIds for row in plan.assets):
        raise ValueError('Hãy gán ảnh tham chiếu vào đối tượng hoặc trả intent clarify nếu chưa rõ mục đích của ảnh.')
    candidate['assets'] = list(assets.values())
    if plan.title is not None:
        candidate['title'] = plan.title
    for row in plan.phases:
        phase = by_id[row.id]
        if row.fields.keys() - PHASE_FIELDS:
            raise ValueError(f'Đoạn {row.id} có thuộc tính không được hỗ trợ.')
        if 'whiteboard' in row.fields and not whiteboard.active(phase):
            raise ValueError('Phong cách này không dùng bảng trắng.')
        old_voiceover = phase.get('voiceover')
        if 'duration' in row.fields and phase.get('audio') and row.fields.get('voiceover', old_voiceover) == old_voiceover:
            raise ValueError('Đoạn có thuyết minh dùng thời lượng của tệp lời đọc.')
        if 'whiteboard' in row.fields and not isinstance(row.fields['whiteboard'], dict):
            raise ValueError('Mô tả trang phục hoặc nền của cảnh cần ở dạng đối tượng.')
        if 'whiteboard' in row.fields:
            phase['whiteboard'] = {**phase.get('whiteboard', {}), **row.fields['whiteboard']}
        phase.update({key: value for key, value in row.fields.items() if key != 'whiteboard'})
        if old_voiceover and (not isinstance(phase.get('voiceover'), str) or not phase['voiceover'].strip()):
            raise ValueError(f'Đoạn {row.id} cần giữ lời thuyết minh có nội dung.')
        if phase.get('voiceover') != old_voiceover:
            phase.pop('audio', None)
        if any(check.time is not None and check.time > phase['duration'] for check in row.textChecks):
            raise ValueError(f'Thời điểm kiểm tra chữ nằm ngoài đoạn {row.id}.')
    old_voices, new_voices = character_voices(original), character_voices(candidate)
    for old, phase in zip(original['phases'], candidate['phases']):
        if phase_voice(old, old_voices) != phase_voice(phase, new_voices):
            phase.pop('audio', None)
    if whiteboard.active(original['phases'][0]):
        whiteboard.restore_host(candidate, original)
        if plan.phases:
            whiteboard.apply_stage(candidate, phases=[by_id[row.id] for row in plan.phases])
    candidate['total_duration'] = math.fsum(phase['duration'] for phase in candidate['phases'])
    if any(phase.get('actions') == [] for phase in candidate['phases']):
        candidate['allow_static_phases'] = True
    if 'voiceoverText' in candidate:
        candidate['voiceoverText'] = '\n\n'.join(p.get('voiceover', '') for p in candidate['phases'])
    errors = planner.validate(candidate, allow_empty_actions=True)
    if errors:
        raise ValueError('; '.join(errors))
    from style_capabilities import require_screenplay
    require_screenplay(candidate, context)
    candidate = normalize_assets(candidate, context)
    validate_cues(candidate)
    validate_motion_cues(candidate, phases=[by_id[row.id] for row in plan.phases
                                           if row.fields.keys() & {'actions', 'character_media'}])
    project_script(candidate)
    redraw = {row.id for row in plan.assets if row.referenceImageIds}
    if redraw:
        if redraw - {aid for spec in image_specs(candidate) for aid in spec['asset_ids']}:
            raise ValueError('Đối tượng vẽ theo ảnh mẫu cần xuất hiện trong bố cục của ít nhất một đoạn.')
        if not any(row.fields.get('description') for row in plan.phases):
            raise ValueError('Cập nhật mô tả đoạn liên quan trong kịch bản chi tiết trước khi vẽ lại đối tượng.')
    return candidate, phase_edits


def plan_edit(job, original, context, sources, assets, attachments, request):
    from style_capabilities import (contract, input_issues, input_rules, kit_enabled, rejection,
                                    speech_plan_issues, visual_issues, visual_plan_schema)
    filenames = {row['id']: row.get('originalFilename') for row in job.get('attachments', [])}
    known = input_issues(context, job['instruction'], [
        {'kind': 'reference', 'filename': filenames.get(key)} for key in attachments])
    max_source = min(16000, 120000 // len(sources))
    style_check = input_rules(context, include_summary=False)
    schema = visual_plan_schema(Plan.model_json_schema(), bool(style_check))
    import whiteboard
    kit_prompt = ''
    if kit_enabled(context):
        kit_prompt = script_prompt(whiteboard.lesson_text(job['instruction'], context), context['id'])
        if not kit_prompt and any(a.get('animation_mode') == 'kit_media' for a in original['assets']):
            kit_prompt = KIT_ACTION_RULES + KIT_SPEECH_RULES
    if whiteboard.active(original['phases'][0]):
        kit_prompt += whiteboard.EDIT_RULES + (
            '\nUse the phase fields.whiteboard object with partial outfit or background strings. '
            'For a video-wide change update all applicable phases. The runtime rebuilds the locked layers.')
    prompt = (PLAN_RULES + kit_prompt
              + engine_for_context(context).SCRIPT_RULES + contract(context, include_summary=True)
              + style_check
              + '\nUse intent=clarify for ambiguity. Python handles style scope from visual_requirements.'
              + '\nSCHEMA:\n' + json.dumps(schema) + '\nINPUT:\n' + json.dumps({
        'instruction': job['instruction'], 'script': original,
        'style': context['preset'], 'attachmentOrder': list(attachments),
        'renderedAssets': [{k: row[k] for k in ('id', 'assetId', 'phase_ids', 'pose', 'display_size') if k in row}
                           for row in assets],
        'scenes': [{'phaseId': phase['id'], 'source': code if len(code) <= max_source else
                    code[:max_source // 2] + '\n[... source excerpt ...]\n' + code[-max_source // 2:]}
                   for phase, code in zip(original['phases'], sources)],
    }, ensure_ascii=False))
    vision = {'reference_images': [data_url(path) for path in attachments.values()]} if attachments else {}
    for _ in range(3):
        try:
            value = planner.extract_json(request(prompt, **vision))
            if not isinstance(value, dict):
                raise ValueError('Kế hoạch sửa phải là một đối tượng JSON.')
            requirements = value.pop('visual_requirements', None)
            if issues := known + visual_issues(context, job['instruction'], requirements):
                return Plan(intent='clarify', message=str(rejection(context, issues))[:4000]), original, {}
            plan = Plan.model_validate(value)
            if plan.intent == 'clarify':
                return plan, original, {}
            candidate, edits = prepare_candidate(original, plan, set(attachments), context)
            if style_check and (issues := speech_plan_issues(
                    [phase for phase in candidate['phases'] if phase['id'] in edits], requirements)):
                raise ValueError('\n'.join(issues))
            return plan, candidate, edits
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            prompt += '\nVALIDATION ERROR. Correct the plan and return complete JSON:\n' + str(error)[:3500]
        except OSError:
            if known:
                raise rejection(context, known)
            raise
    if known:
        raise rejection(context, known)
    raise ValueError('AI chưa lập được kế hoạch sửa hợp lệ. Hãy mô tả rõ đối tượng và thay đổi cần thực hiện.')


def affected_phases(original, script, plan, sources, before, after, old_media, media):
    affected = {row.id for row in plan.phases}
    affected.update(p['id'] for p, old in zip(script['phases'], original['phases']) if p != old)
    by_asset = {row['id']: row for row in before}
    new_assets = {row['id']: row for row in after}
    changed = {asset_id for asset_id in by_asset.keys() | new_assets.keys()
               if (by_asset.get(asset_id) or {}).get('sha256') != (new_assets.get(asset_id) or {}).get('sha256')}
    edited_ids = {row.id for row in plan.assets}
    for row in before + after:
        if row['id'] in changed or edited_ids.intersection(row.get('asset_ids', [row['assetId']])):
            affected.update(row.get('phase_ids', []))
            changed.add(row['id'])
    subjects = edited_ids | changed | {aid for aid in old_media.keys() | media.keys() if old_media.get(aid) != media.get(aid)}
    for phase, code in zip(original['phases'], sources):
        if any(re.search(r'(?<![\w-])' + re.escape(aid) + r'(?![\w-])', code) for aid in subjects):
            affected.add(phase['id'])
    # Rerender both sides of an edit within a continuous shot and any branches
    # that resume its state. Use the final edited neighbor source when available.
    shots = shot_keys(script)
    touched_shots = {shots[pid] for pid in affected}
    for phase in script['phases']:
        parent = phase.get('branch_from')
        if shots[phase['id']] in touched_shots or (parent and script['phases'][parent - 1]['id'] in affected):
            affected.add(phase['id'])
    return affected


def review_transitions(output, script, affected, request, *, engine=mc, review_rules=''):
    if not mc.reference_options()['supported']:
        return
    phases = script['phases']
    shots = shot_keys(script)
    for end, phase in enumerate(phases, 1):
        start = phase.get('branch_from') or end - 1
        if not start:
            continue
        previous = phases[start - 1]
        if shots[previous['id']] != shots[phase['id']] or not affected.intersection((previous['id'], phase['id'])):
            continue
        frames = []
        for index, at_end in ((start, True), (end, False)):
            beat = phases[index - 1]
            review_path = output / 'checks' / f'continuity_{start}_{end}_{index}.png'
            review_path.parent.mkdir(exist_ok=True)
            engine.check_page((output / f'phase_{index}.html').read_text(encoding='utf-8'), beat, output,
                              screenshot=review_path.resolve(), screenshot_time=beat['duration'] if at_end else 0)
            frames.append(data_url(review_path))
        prompt = ('Review two frames, last of the first beat then first of the next beat in a continuous shot. '
                  'Accept intended motion, visibility changes or time jumps described by the screenplay. Flag only '
                  'clear visual contradictions in persistent subjects, camera or relative layout. '
                  'Return JSON {"passed": boolean, "reason": "Vietnamese explanation"}.\n'
                  + review_rules + '\n' + json.dumps([
                      {field: beat.get(field) for field in ('description', 'initial_state', 'final_state', 'camera')}
                      for beat in (previous, phase)], ensure_ascii=False))
        review = planner.extract_json(request(prompt, reference_images=frames))
        if not isinstance(review, dict) or review.get('passed') is not True:
            reason = review.get('reason', '') if isinstance(review, dict) else ''
            raise ValueError(f'Chuyển tiếp đoạn {start}–{end} chưa đạt kiểm tra. {reason}')


def build_scenes(output, script, context, sources, assets, media, plan, edits, affected, request, emit,
                 *, attachments=None):
    from scene_design import phase_layers

    engine = engine_for_context(context)
    images = embedded_assets(output, assets)
    fingerprint = engine.scene_fingerprint(script, context, assets)
    write_json(output / 'kich_ban.json', script)
    write_json(output / 'assets.meta.json', {'fingerprint': fingerprint, 'renderer': engine.VERSION})
    previous = None
    for index, phase in enumerate(script['phases'], 1):
        saved = read_json(output / f'phase_{index}.scene.json')
        report = read_json(output / f'phase_{index}.check.json')
        edit = edits.get(phase['id'])
        if phase['id'] in affected:
            with phase_usage(phase['id']):
                contact = contacts.prepare(output, phase, index, assets, media, request)
                refs, _ = engine.scene_reference_sheet(output, phase['id'], assets, request)
                if contact:
                    refs = contact['images'] + refs
                reference_ids = []
                if attachments and context.get('visual_design_rules'):
                    visible = {aid for layer in phase_layers(script, phase) for aid in layer['asset_ids']}
                    reference_ids = [key for row in plan.assets if row.id in visible for key in row.referenceImageIds]
                visual = review_plan(script, index, context, bool(reference_ids), edited=True)
                if visual and reference_ids and mc.reference_options()['supported']:
                    visual['references'] = [data_url(attachments[reference_ids[0]])]
                parent = phase.get('branch_from')
                related_source = read_json(output / f'phase_{parent}.scene.json')['code'] if parent else previous
                prompt = (engine.scene_prompt(script, index, context, related_source, assets, media,
                                              **({'map_root': output / 'maps'} if script.get('map') else {}))
                          + getattr(engine, 'contact_instructions', contacts.instructions)(contact)
                          + '\nEDIT EXISTING SOURCE, preserve everything outside the request.\n' + sources[index - 1]
                          + '\nVIDEO EDIT PLAN:\n' + plan.model_dump_json()
                          + '\nTARGET INSTRUCTION:\n' + (edit.instruction if edit else
                            'Apply shared asset changes and preserve this phase, including continuity with edited phases.')
                          + '\nNEIGHBOR SCENE STATES:\n' + json.dumps([
                              {k: p.get(k) for k in ('name', 'initial_state', 'final_state', 'scene_design')}
                              for p in script['phases'][max(0, index-2):index+1]], ensure_ascii=False))
                repaired_visual = False
                for attempt in range(1, 4):
                    emit(stage='compiling')
                    raw = request(prompt, reference_images=refs) if refs else request(prompt)
                    try:
                        result = planner.extract_json(raw)
                        if not isinstance(result, dict) or set(result) != {'code'} or not isinstance(result['code'], str):
                            raise ValueError('Cần JSON chứa mã animation của đoạn.')
                        code = result['code']
                        resources = mc.phase_resources(script, phase, context, assets, images, media,
                                                       map_root=output / 'maps')
                        compiled = engine.compile_scene(code, phase['duration'], output,
                            overlays=engine.illustration_overlays(output, phase), **resources)
                        page = engine.scene_page(phase, compiled['bundle'], fingerprint)
                        emit(stage='checking')
                        report = engine.check_page(page, phase, output, motion=motion_checks(script, index),
                            text_checks=[c.model_dump() for c in edit.textChecks] if edit else (),
                            review_dir=output / 'checks' / f'phase_{index}' / f'edit_{attempt}',
                            contact_plan=contact, request=request,
                            **({'visual_review': visual} if visual else {}))
                        if 'cartoonReview' in report or 'mapReview' in report:
                            decision_path = output / f'phase_{index}.decisions.json'
                            decisions = read_json(decision_path) if decision_path.exists() else {}
                            for key in ('cartoonReview', 'mapReview'):
                                if key in report:
                                    decisions[key] = report[key]
                            report['renderDecisions'] = decisions
                            write_json(decision_path, decisions)
                        saved = {'code': code, 'bundle': compiled['bundle']}
                        write_json(output / f'phase_{index}.compile.json', compiled)
                        break
                    except (ValueError, KeyError) as error:
                        if attempt == 3:
                            raise ValueError(f'Không kiểm tra được animation sau khi sửa đoạn {index}. {error}') from error
                        if isinstance(error, contacts.ContactMismatch):
                            refs = contact['images'] + [error.preview]
                        if isinstance(error, VisualReviewMismatch):
                            if repaired_visual:
                                raise
                            repaired_visual = True
                            if mc.reference_options()['supported']:
                                refs = [*refs, error.preview]
                        prompt += '\nREPAIR ERROR:\n' + str(error) + '\nPREVIOUS OUTPUT:\n' + raw[-30000:]
        page = engine.scene_page(phase, saved['bundle'], fingerprint)
        report.update(fingerprint=fingerprint, artifact=engine.artifact_hash(output, page, saved['code'], saved['bundle']))
        saved.update(fingerprint=fingerprint, phase=phase)
        (output / f'phase_{index}.tsx').write_text(saved['code'], encoding='utf-8')
        write_json(output / f'phase_{index}.scene.json', saved)
        write_json(output / f'phase_{index}.check.json', report)
        (output / f'phase_{index}.html').write_text(page, encoding='utf-8')
        previous = saved['code']
    write_index(script, output, fingerprint)
    return fingerprint


def snapshot_images(output, snapshot_id, script, assets, media):
    by_id = {row['id']: row for row in assets}
    characters = {row['id']: row['name'] for row in script['assets'] if row.get('animation_mode') == 'kit_media'}
    previews = load_stills(output)
    for phase, preview in zip(script['phases'], previews):
        for asset in preview['assets']:
            asset['url'] = f"/api/previews/{snapshot_id}/{by_id[asset['id']]['file']}"
        for cue in phase.get('character_media', []):
            definition = media[cue['assetId']]['cues'][cue['media_id']]
            for frame in definition.get('frames', []):
                row = by_id[frame]
                preview['assets'].append({'id': frame, 'assetId': cue['assetId'], 'category': 'character',
                    'name': characters[cue['assetId']], 'pose': definition['description'], 'transparent': row['transparent'],
                    'sha256': row['sha256'], 'width': row['size'][0], 'height': row['size'][1],
                    'url': f"/api/previews/{snapshot_id}/{row['file']}"})
    return previews


def execute(directory, emit, request=None):
    request = request or planner.request_text
    job = read_worker_input(directory)
    storage = directory.parent.parent
    source = resolve_output(storage / 'previews', job['baseSnapshotId'])
    snapshot = read_json(source / 'snapshot.json')
    validate_edit_source(source, snapshot)
    original = read_json(source / 'kich_ban.json')
    context = read_json(source / 'render_config.json')
    engine = engine_for_context(context)
    sources = [(source / f'phase_{i}.tsx').read_text(encoding='utf-8') for i in range(1, len(original['phases']) + 1)]
    attachments = png_attachments(directory, job['attachments'])
    old_assets = engine.load_assets(source)
    plan, script, edits = plan_edit(job, original, context, sources, old_assets, attachments, request)
    write_json(directory / 'plan.json', plan.model_dump(mode='json'))
    if plan.intent == 'clarify':
        return {'message': plan.message}
    output = storage / 'previews' / job['id']
    shutil.copytree(source, output, ignore=shutil.ignore_patterns('snapshot.json', 'preview.json', 'token_usage.json',
        'prompts', 'checks', '*.log', '*.bak'))
    try:
        old_media = load_media(source, copy.deepcopy(original), old_assets)
        if any(p.get('voiceover') and not p.get('audio') for p in script['phases']):
            emit(stage='narration')
            prepare_narration({'phases': [p for p in script['phases'] if p.get('voiceover') and not p.get('audio')],
                               'assets': script['assets'],
                               'character_voices': script.get('character_voices', {})},
                              output, storage / 'audio_cache',
                              **({'sync_graphics': True} if context.get('visual_design_rules') else {}))
            script['total_duration'] = math.fsum(p['duration'] for p in script['phases'])
        emit(stage='images')
        redraw = {row.id for row in plan.assets if row.referenceImageIds}
        needs_assets = bool(plan.assets or review_specs(source, script) != review_specs(source, original) or any(
            p.get('stage') != old.get('stage')
            or p.get('character_media', []) != old.get('character_media', [])
            or p.get('png_speaker') != old.get('png_speaker')
            or ((p.get('png_speaker') or any(cue.get('speech') for cue in p.get('character_media', [])))
                and p.get('audio') != old.get('audio'))
            for p, old in zip(script['phases'], original['phases'])))
        assets = old_assets
        if needs_assets:
            library = PNGAssetLibrary(script, output, style_context=context).prepare(
                reuse_reviewed=load_review_images(source, original), redraw=redraw,
                edit_references={row.id: [attachments[key] for key in row.referenceImageIds] for row in plan.assets},
                edit_instruction=job['instruction'])
            script, assets = library.script, library.metadata
        media = load_media(output, script, assets)
        affected = affected_phases(original, script, plan, sources, old_assets, assets, old_media, media)
        fingerprint = build_scenes(output, script, context, sources, assets, media, plan, edits, affected, request, emit,
                                   attachments=attachments)
        if affected:
            emit(stage='checking')
            review_transitions(output, script, affected, request, engine=engine,
                               review_rules=context.get('review_rules', ''))
        emit(stage='saving')
        config = {**{key: snapshot[key] for key in ('projectId', 'categoryId', 'styleId')}, 'scriptId': job['editedScriptId']}
        usage_path = directory / 'token_usage.json'
        if usage_path.is_file():
            write_json(output / 'token_usage.json', merge_usage(snapshot.get('tokenUsage', {}), read_json(usage_path)))
        result = completed_snapshot(storage, {'id': job['id'], 'config': config,
            'snapshotFields': {'animationEditId': job['id'], 'baseSnapshotId': snapshot['id'],
                               'scriptTitleChanged': script['title'] != original['title'],
                               'imagePreviews': snapshot_images(output, job['id'], script, assets, media),
                               'rootSnapshotId': snapshot.get('rootSnapshotId', snapshot['id'])}}, fingerprint)
        return {'message': plan.message, 'snapshot': result}
    except Exception:
        shutil.rmtree(output, ignore_errors=True)
        raise


def run(directory):
    protocol = sys.stdout

    def emit(**event):
        print(json.dumps(event, ensure_ascii=True), file=protocol, flush=True)

    try:
        with (directory / 'render.log').open('a', encoding='utf-8') as log, contextlib.redirect_stdout(log), \
                collect_usage(directory, 'phase_edits', emit):
            result = execute(directory, emit)
        write_json(directory / 'result.json', result)
        emit(status='succeeded')
    except Exception as error:
        traceback.print_exc()
        emit(status='failed', error=str(error) if isinstance(error, ValueError) else
             'Không thể dựng hoặc kiểm tra bản chỉnh sửa animation.')


if __name__ == '__main__':
    run(Path(sys.argv[1]).resolve())
