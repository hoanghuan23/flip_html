"""Visual chat planning and immutable complete pose exports."""
import json
import io
import hashlib
import math
import uuid
from pathlib import Path
import re
import unicodedata

from PIL import Image, ImageDraw

from . import prompts
from .progress import character_step
from .catalog import read_json, restore_custom, safe_file
from .models import ChatPlan, Identity, Review, ShotChatPlan
from .pipeline import (CANVAS, Service, png_bytes, sha, sheet, source_references, write_bytes, write_json)


def explicitly_requests_motion(message):
    """Recognize an explicit output request, leaving ordinary pose verbs to the planner."""
    plain = ''.join(char for char in unicodedata.normalize('NFD', message.casefold())
                    if unicodedata.category(char) != 'Mn').replace('đ', 'd')
    if re.search(r'\b(anh tinh|hinh tinh|tu the tinh|khong (can |muon )?(gif|chuyen dong|hoat anh)|chi (can |muon )?mot (tu the|khung hinh))\b', plain):
        return False
    return bool(re.search(r'\b(hanh dong|chuyen dong|dong tac|cu dong|hoat anh|anh dong|gif|animation|animate)\b', plain))


def prepare_context(root, request, turn, *, reference_only=False):
    context_path = turn / 'context.json'
    config_path = root / 'character_presets.json'
    if request.get('sourceOnly') or (request.get('motionReferenceId') and not request.get('basePresetId')):
        # Automatic scene generation already resolves reusable media before
        # creating a new pose. Fresh artwork needs no local preset catalog.
        # An explicit motion edit needs just that one animation internally.
        config = {'presets': {}}
        if request.get('motionReferenceId') and config_path.exists():
            motion_id = request['motionReferenceId']
            animation = read_json(config_path).get('animations', {}).get(motion_id)
            if animation:
                config['animations'] = {motion_id: animation}
        context = {'request': request['text'], 'history': [], 'selected_preset': None}
        write_json(context_path, context)
        return {**context, 'config': config}
    config = read_json(config_path) if config_path.exists() else {'presets': {}}
    presets = config['presets']

    def reference(key):
        preset = presets.get(key, {})
        if preset.get('kind') == 'image' and preset.get('image') and safe_file(root, preset['image']).is_file():
            return preset
        return None

    chosen = request.get('basePresetId')
    if chosen:
        preset = reference(chosen)
        if preset is None:
            raise ValueError('Preset tham chiếu không còn tồn tại. Hãy chọn lại.')
    else:
        previous = (row.get('presetId') for row in reversed(request['history']))
        chosen, preset = next(((key, item) for key in previous if key and (item := reference(key))), (None, None))
        if chosen is None:
            chosen = config.get('default_preset')
            preset = reference(chosen)
        if reference_only and chosen == 'master':
            preset = None
    selected = ({'id': chosen, 'description': preset['description'], 'view': preset.get('view', 'front')}
                if preset else None)
    context = {'request': request['text'], 'history': request['history'][-16:],
               'selected_preset': selected}
    write_json(context_path, context)
    return {**context, 'config': config}


def direct_reference_prompt(prompt, references):
    """Use the uploaded source directly when no generated master was supplied."""
    if any(path.name == 'master.png' for path in references):
        return prompt
    roles = ['\nREFERENCE ROLE OVERRIDE (overrides generic reference numbering above):',
             'Reference 1 is the uploaded ORIGINAL identity/outfit. There is no separate MASTER image. '
             'Use the uploaded source for identity and anatomy; generate only what USER REQUEST asks for.']
    for index, path in enumerate(references, 1):
        if path.name == 'selected_reference.png':
            roles.append(f'Reference {index} is the selected previous pose; preserve its current clothing '
                         'and props unless changed by USER REQUEST. For CORRECTION AFTER REVIEW, '
                         'edit this image: preserve the pose, orientation and details that already '
                         'satisfy the original request; repair the flagged defects. Do not copy a '
                         'flagged wrong posture or expression. The original request remains authoritative.')
    if len(references) == 1:
        roles.append('Only the uploaded source image is attached. No selected previous pose is attached.')
    return prompt + '\n'.join(roles)


def saved_plan(path):
    """Resume a saved whole image plan."""
    value = read_json(path)
    if value.get('mode') != 'new_pose':
        return None
    return ChatPlan.model_validate(value).model_dump()


def screenplay_plan(request):
    """Translate an explicit pose or authored frame plan without inferring new action."""
    cue = request.get('screenplayCue')
    if (not cue or not request.get('sourceOnly') or request.get('sceneReferences')
            or request.get('composition', {}).get('shot', {}).get('fit_to_pose')
            or 'CORRECTION AFTER REVIEW:' in request['text']):
        return None
    if cue['kind'] == 'motion':
        authored = cue.get('motion_plan')
        if (not isinstance(authored, dict) or not isinstance(authored.get('pose_set'), list)
                or len(authored['pose_set']) < 2 or type(authored.get('loop')) is not bool):
            return None
        authored = {key: authored[key] for key in ('pose_set', 'loop', 'airborne', 'align_ground',
                    'lock_feet', 'gait_cycle', 'frame_duration_ms') if key in authored}
    elif cue.get('direct'):
        authored = {'loop': False, 'align_ground': False}
    else:
        return None
    try:
        return ChatPlan.model_validate({
            'operation': 'create', 'mode': 'new_pose', 'assistant_message': 'Chuẩn bị hình ảnh theo kịch bản.',
            'name': cue['description'][:100].strip(), 'description': cue['description'],
            'pose_instruction': request['text'], 'view': cue['view'], **authored,
        }).model_dump()
    except ValueError:
        return None


def motion_reference_prompt(references):
    for index, path in enumerate(references, 1):
        if path.name == 'motion_reference.png':
            return (f'\nMOTION REFERENCE: Image {index} is the approved previous motion sheet, '
                    'not an identity master. Preserve its action, ordered body poses, camera, '
                    'body orientation and relative contact positions while applying USER REQUEST. '
                    'Its frame count and phase layout are not fixed: add intermediate states '
                    'as needed for readable motion within the requested frame budget. '
                    'Explicit corrections and review feedback override faulty trajectories '
                    'or missing phases; do not reproduce a defect just to match the reference. '
                    'Cue CONTINUITY and object ownership override incidental standing/sitting '
                    'posture and held objects in this older motion sheet. '
                    'In particular preserve whether the body lies on its back (supine), '
                    'on its stomach (prone) or on its side. Camera view side_right/side_left '
                    'does not specify or change the lying posture. If removing external '
                    'objects, remove only those objects, without redesigning the body poses. '
                    'For review, compare every generated phase to this sheet and reject an '
                    'unrequested change from supine to prone or side-lying, even when PLAN '
                    'has accidentally made that change. The reference includes scenery that '
                    'must be omitted when owned by the external scene layers.\n')
    return ''


class InvalidSupport(ValueError):
    def __init__(self, reference):
        self.reference = reference
        label = reference['assetId']
        if reference.get('assetIds'):
            label = f"{reference['layerId']} ({', '.join(reference['assetIds'])})"
        detail = reference.get('detail')
        message = (f"Ảnh tham chiếu {label} chưa đạt. {detail}" if detail
                   else f"Ảnh tham chiếu {label} chứa chủ thể thuộc lớp khác.")
        super().__init__(message)


def scene_reference_prompt(references):
    scene = ''.join(f'\nSCENE REFERENCE: Image {i} supplies only furniture/support geometry. '
                   'Match scale, perspective, support height and contact. It is not a selected '
                   'previous pose, MASTER or identity image. Do not copy scene-owned furniture '
                   'into the actor PNG. CONTINUITY overrides incidental posture in references.\n'
                   for i, path in enumerate(references, 1) if path.name.startswith('scene_reference_'))
    appearance = ''.join(
        f'\nAPPEARANCE REFERENCE: Image {i} is the latest approved appearance of this actor '
        'in the screenplay, possibly from a different shot. Preserve its clothing, colors, '
        'accessories (including those absent from this image), and identity details unless '
        'the current cue explicitly changes them. Use the current cue for posture, gesture, '
        'direction, camera, and object ownership. Do not restore incidental apparel or props '
        'from the original identity image when they have been removed in the approved appearance. '
        'Check these constraints during visual review.\n'
        for i, path in enumerate(references, 1) if path.name == 'appearance_reference.png')
    return scene + appearance + ''.join(f'\nCONTINUITY REFERENCE: Image {i} is the actual final frame of '
                          'the preceding cue. Start with this posture, support contact, object '
                          'placement and identical character scale per cell. Keep skull size, '
                          'limb lengths and planted feet stable. Let the silhouette shorten when '
                          'bending. Never zoom a bent pose to fill the cell. Preserve costume '
                          'design and hand assignment. Preserve appearance except explicit edits. '
                          'It is not the ORIGINAL identity or a new MASTER.\n'
                          for i, path in enumerate(references, 1) if path.name == 'continuity_reference.png')


def run_chat(root, request, *, service_factory=Service, emit=print, reference_only=False):
    """The request is persisted by the job manager; retry uses the same turn/cache."""
    from token_usage import collect_usage, operation_usage
    root = Path(root).resolve()
    source_only = bool(request.get('sourceOnly'))
    turn_id = request['id']
    if not re.fullmatch(r'[a-f0-9]{32}', turn_id):
        raise ValueError('ID lượt chat không hợp lệ.')
    turn = root / '_internal/chat' / turn_id
    result_path = turn / 'result.json'
    if result_path.exists():
        restore_custom(root)
        saved = read_json(result_path)
        write_json(root / 'report.json', saved['report'])
        return saved
    required_files = ('source.png', '_internal/experiment.json') if reference_only else (
        'source.png', 'master.png', '_internal/identity.json', '_internal/experiment.json')
    for required in required_files:
        if not (root / required).is_file():
            raise ValueError('Hãy tạo dáng chuẩn trước khi yêu cầu biểu cảm hoặc hành động.')
    with (collect_usage(root / '_internal', 'character_chat', lambda **event: None,
                        compact=True, forward_to_parent=True),
          operation_usage(turn_id)):
        service = service_factory(turn, resume=True)
        if request.get('screenplayCue') and isinstance(service, Service):
            service.plan_cache = turn.parent.parent / 'cache/plans'
        identity_path = root / '_internal/identity.json'
        identity_version_path = root / '_internal/direct_identity_version.json'
        cached_identity = read_json(identity_path) if identity_path.is_file() else None
        static_composite = bool((request.get('composition') or {}).get('static_composite'))
        source_hash = sha((root / 'source.png').read_bytes())
        stale_static_identity = (static_composite and
            (not identity_version_path.is_file() or
             read_json(identity_version_path).get('version') != prompts.DIRECT_IDENTITY_VERSION or
             read_json(identity_version_path).get('source_sha256') != source_hash))
        legacy_rejection = (reference_only and cached_identity is not None
                            and not cached_identity['supported']
                            and (not identity_version_path.is_file() or
                                 read_json(identity_version_path).get('version') != prompts.DIRECT_IDENTITY_VERSION))
        if reference_only and (cached_identity is None or legacy_rejection or stale_static_identity):
            emit('Phân tích ảnh nhân vật đã tải lên…')
            identity = service.vision('identity', prompts.DIRECT_IDENTITY, [root / 'source.png'], Identity)
            write_json(identity_path, identity)
            write_json(identity_version_path, {'version': prompts.DIRECT_IDENTITY_VERSION,
                                               'source_sha256': source_hash})
        else:
            identity = cached_identity
        if reference_only and not identity['supported']:
            return {'operation': 'reply', 'status': 'unsupported', 'message': identity['reason']}
        context = prepare_context(root, request, turn, reference_only=reference_only)
        if 'view' not in identity:
            identity = service.vision('chat_identity_view',
                                      prompts.DIRECT_IDENTITY if reference_only else prompts.IDENTITY,
                                      [root / 'source.png'] if source_only else source_references(root), Identity)
            write_json(root / '_internal/identity.json', identity)
        references = [root / 'source.png'] if reference_only or source_only else [root / 'source.png', root / 'master.png']
        chosen = (context['selected_preset'] or {}).get('id')
        if chosen:
            path = turn / 'selected_reference.png'
            if not path.exists():
                preset = context['config']['presets'][chosen]
                write_bytes(path, safe_file(root, preset['image']).read_bytes())
            references.append(path)
        if request.get('motionReferenceId'):
            motion = context['config'].get('animations', {}).get(request['motionReferenceId'])
            if not motion or motion.get('status') != 'review_passed':
                raise ValueError('Chuyển động tham chiếu không còn tồn tại hoặc chưa đạt kiểm tra.')
            path = turn / 'motion_reference.png'
            if not path.exists():
                write_bytes(path, safe_file(root, motion['sprite']).read_bytes())
            references.append(path)
        for i, row in enumerate(request.get('sceneReferences', [])[:2]):
            source = Path(row['path'])
            raw = source.read_bytes()
            if hashlib.sha256(raw).hexdigest() != row['sha256']:
                raise ValueError('Ảnh tham chiếu vật đỡ đã thay đổi.')
            from image_asset_generator import validate_png
            validate_png(raw)
            path = turn / f'scene_reference_{i}.png'
            write_bytes(path, raw)
            references.append(path)
        if request.get('continuityReference'):
            row = request['continuityReference']
            raw = Path(row['path']).read_bytes()
            if hashlib.sha256(raw).hexdigest() != row['sha256']:
                raise ValueError('Khung tham chiếu cue trước đã thay đổi.')
            path = turn / 'continuity_reference.png'
            write_bytes(path, raw)
            references.append(path)
        elif request.get('appearanceReference'):
            row = request['appearanceReference']
            raw = Path(row['path']).read_bytes()
            if hashlib.sha256(raw).hexdigest() != row['sha256']:
                raise ValueError('Ảnh tham chiếu ngoại hình nhân vật đã thay đổi.')
            path = turn / 'appearance_reference.png'
            write_bytes(path, raw)
            references.append(path)
        if not source_only and (not reference_only or static_composite):
            references.extend(source_references(root)[1:])
        screenplay = request.get('screenplayCue')
        planning = direct_reference_prompt(prompts.SCREENPLAY_PLAN if screenplay else prompts.CHAT_PLAN, references)
        if reference_only:
            planning += prompts.DIRECT_ANIMAL_MOTION
        planning += prompts.composition_prompt(request.get('composition'), compact=source_only)
        planning += motion_reference_prompt(references)
        planning += scene_reference_prompt(references)
        if not screenplay and request.get('sourceOnly') and request.get('composition', {}).get('shot') and explicitly_requests_motion(request['text']):
            planning += (
                '\nTIMED PERFORMANCE: For a non-repeating seated action lasting a second or more, '
                'prefer 8-12 distinct poses unless the user specified a count. Use smaller steps '
                'near holds and larger steps through the middle of each arc. Distribute poses in '
                'time according to the supplied beats. Keep a slow bend or a startled recovery '
                'one-shot. Loop only truly periodic movement with a seamless return. When feet '
                'stay planted set lock_feet=true and align_ground=true.')
        shot_supports = request.get('sceneReferences') if request.get('composition', {}).get('shot') else []
        if shot_supports:
            for index, ref in enumerate(shot_supports[:2], 1):
                if ref.get('assetIds'):
                    planning += (f"\nSCENE REFERENCE #{index} is one combined layer {ref['layerId']}. "
                                 f"All these members belong together in this PNG: {', '.join(ref['assetIds'])}. "
                                 "This membership overrides exclusions in individual asset descriptions. "
                                 "assetId names just one contact. Other members of this group are expected "
                                 "here, never grounds for invalid_support. Keep them out of the actor cutout.")
                else:
                    planning += (f"\nSCENE REFERENCE #{index} belongs to layer {ref['assetId']}. "
                                 "Its declared environment or support geometry belongs in this reference.")
            planning += ('\nInspect SCENE REFERENCEs in order. If one already depicts the separately '
                         'supplied actor or objects assigned to other layers, set invalid_support to '
                         'its 1-based index among scene references. Require visible evidence of the '
                         'other subject itself. Empty contact regions, architectural recesses, a blank '
                         'mounting area, the declared support, and the separate identity/continuity '
                         'attachments are not evidence of contamination. Otherwise use null. Infer contact '
                         'geometry from those references for the pose instructions.')
        if request.get('sourceOnly'):
            planning += ('\nSOURCE-ONLY MEDIA GENERATION: Use the uploaded original as the sole '
                         'identity and anatomy reference. Choose mode=new_pose; do not select '
                         'a previous preset as the base. Produce a complete '
                         'single-character pose or ordered motion frames as requested.')
        if screenplay:
            planning += '\nOUTPUT KIND: ' + screenplay['kind']
            planning += '\nACTION FROM SCREENPLAY:\n' + context['request']
            if screenplay.get('motion_plan'):
                planning += '\nAUTHORED MOTION BEATS:\n' + json.dumps(screenplay['motion_plan'], ensure_ascii=False)
        else:
            planning += '\nCONTEXT:\n' + json.dumps({
                **{key: context[key] for key in ('request', 'history', 'selected_preset')},
                'original_view': identity.get('view', 'front')}, ensure_ascii=False)
        plan_path = turn / 'plan.json'
        plan = saved_plan(plan_path) if plan_path.exists() else screenplay_plan(request)
        if plan is None:
            emit('1. AI đang đọc mô tả và lập kế hoạch…')
            plan = service.vision('chat_plan', planning, references, ShotChatPlan if shot_supports else ChatPlan)
        else:
            emit('1. Dùng kế hoạch đã lưu hoặc mô tả kịch bản đủ dữ liệu…')
        if shot_supports:
            bad = plan.pop('invalid_support', None)
            if bad and bad <= len(shot_supports):
                raise InvalidSupport(shot_supports[bad - 1])
        if static_composite and (plan['operation'] != 'create' or plan.get('pose_set')):
            raise ValueError('Cụm tĩnh cần đúng một ảnh tư thế, không phải chuỗi chuyển động.')
        motion_requested = screenplay['kind'] == 'motion' if screenplay else explicitly_requests_motion(request['text'])
        if plan['operation'] == 'create' and not plan.get('pose_set') and motion_requested:
            emit('AI đang lập lại các pha chuyển động theo yêu cầu…')
            correction = (planning + '\nMOTION CORRECTION: The user explicitly requested an action/animation. '
                          'A single still pose does not fulfill this request. Return a create plan with '
                          'mode=new_pose and distinct ordered PoseSpec frames in pose_set. '
                          'Show the requested action progressing through preparation, execution and recovery; '
                          'choose loop based on the requested behavior. Preserve the original identity, '
                          'appearance, and requested view. Return only the corrected JSON plan.\n'
                          'REJECTED STATIC PLAN:\n' + json.dumps(plan, ensure_ascii=False))
            plan = service.vision('chat_plan_motion_retry', correction, references, ChatPlan)
            if plan['operation'] != 'create' or not plan.get('pose_set'):
                raise ValueError('AI chưa lập được dãy khung hình chuyển động. Hãy gửi lại yêu cầu với các pha cụ thể hơn.')
        if plan['operation'] == 'create' and not plan.get('view'):
            base = context['config']['presets'].get(chosen, {})
            plan = {**plan, 'view': base.get('view') or identity.get('view', 'front')}
        interactions = request.get('composition', {}).get('interactions', [])
        if any(len({item['owner'] for item in interactions if item['assetId'] == row['assetId']}) > 1
               for row in interactions):
            plan['loop'] = False
        write_json(plan_path, plan)
        if plan['operation'] == 'reply':
            return {'operation': 'reply', 'message': plan['assistant_message']}
        if shot_supports or source_only:
            # Support geometry is useful to the planner. The approved plan
            # carries that geometry to the cutout generator as text.
            references = [p for p in references if not p.name.startswith('scene_reference_')]
        if plan.get('pose_set'):
            result = create_motion_sequence(root, request, turn, plan, identity, references, service, emit)
        else:
            result = create_pose(root, request, turn, plan, identity,
                                 references, service, emit)
        if request.get('composition'):
            result['composition'] = request['composition']
            for pose in result.get('poses', [result]):
                pose['preset']['composition'] = request['composition']
            if result.get('animation'):
                result['animation']['composition'] = request['composition']
                write_json(root / result['animation']['manifest'], result['animation'])
            write_json(result_path, result)
        if result.get('animation') and screenplay and screenplay.get('motion_plan'):
            result['animation']['screenplayMotionPlan'] = screenplay['motion_plan']
            write_json(root / result['animation']['manifest'], result['animation'])
            write_json(result_path, result)
        if request.get('motionReferenceId'):
            result['motion_reference_id'] = request['motionReferenceId']
            if result.get('animation'):
                result['animation']['motion_reference_id'] = request['motionReferenceId']
                write_json(root / result['animation']['manifest'], result['animation'])
            write_json(result_path, result)
        restore_custom(root)
        write_json(root / 'report.json', result['report'])
        emit('Đã lưu kết quả từ mô tả của bạn.')
        return result


def image_checks(raw, target, canvas=CANVAS):
    """Validate a complete image locally, without another model request."""
    from image_asset_generator import validate_png
    try:
        info = validate_png(raw, transparent=True, expected_size=canvas)
    except ValueError as error:
        return [{'target': target, 'severity': 'error', 'detail': str(error)}]
    with Image.open(io.BytesIO(raw)) as image:
        alpha = image.convert('RGBA').getchannel('A')
        solid = alpha.point(lambda value: 255 if value >= 32 else 0).getbbox()
    def touches(box):
        return box and (box[0] == 0 or box[1] == 0 or box[2] == canvas[0] or box[3] == canvas[1])
    if touches(solid):
        return [{'target': target, 'severity': 'error', 'detail': 'Nhân vật chạm mép khung; cần kiểm tra cắt cụt.'}]
    if touches(info['visible_bbox']):
        return [{'target': target, 'severity': 'warning', 'detail': 'Có điểm mờ ở mép khung (alpha dưới 32/255).'}]
    return []


def review_validated_media(service, label, prompt, references, checks):
    if any(issue['severity'] == 'error' for issue in checks):
        return {'passed': False, 'summary': 'Ảnh chưa đạt kiểm tra kỹ thuật.', 'issues': []}
    prompt += '\nPython verified PNG decoding, alpha, dimensions and layout. Assess visual semantics.'
    return service.vision(label, prompt, references, Review)


def image_result(request, preset_id, name, description, view, image, status, report):
    return {'operation': 'create', 'presetId': preset_id, 'turnId': request['id'],
            'name': name, 'createdAt': request['createdAt'], 'status': status,
            'message': f'Đã tạo “{name}”.' if status == 'review_passed' else f'Đã tạo bản thử cần chỉnh sửa: “{name}”.',
            'preset': {'kind': 'image', 'view': view, 'description': description, 'image': image,
                       'status': status},
            'report': report, 'image': image}


def static_review_reference(raw, path):
    """Show actual alpha to vision models that otherwise inspect hidden RGB."""
    with Image.open(io.BytesIO(raw)) as source:
        foreground = source.convert('RGBA')
    matte = Image.new('RGB', foreground.size)
    draw = ImageDraw.Draw(matte)
    for y in range(0, matte.height, 48):
        for x in range(0, matte.width, 48):
            draw.rectangle((x, y, x + 47, y + 47),
                           fill='#f2f2f2' if (x // 48 + y // 48) % 2 == 0 else '#dedede')
    matte.paste(foreground, mask=foreground.getchannel('A'))
    write_bytes(path, png_bytes(matte))
    return path


def create_pose(root, request, turn, plan, identity, references, service, emit):
    """Generate and review one complete pose from whole image references."""
    from image_asset_generator import validate_png
    from character_composition import STATIC_CANVAS
    static_composite = bool((request.get('composition') or {}).get('static_composite'))
    canvas = STATIC_CANVAS if static_composite else CANVAS
    view = plan.get('view') or identity.get('view', 'front')
    plan = {**plan, 'view': view}
    pose_path = turn / 'pose.png'
    support_layout = turn / 'support_pose_layout.png'
    if not pose_path.exists():
        character_step('generating')
        emit('2. Tạo ảnh tư thế hoàn chỉnh…')
        prompt = direct_reference_prompt(prompts.chat_pose_prompt(plan, identity, request['text']), references)
        prompt += prompts.composition_prompt(request.get('composition'), compact=bool(request.get('sourceOnly')))
        prompt += motion_reference_prompt(references)
        prompt += scene_reference_prompt(references)
        if (root / '_internal/direct_identity_version.json').is_file():
            prompt += prompts.DIRECT_ANIMAL_MOTION
        image_refs = references
        if request.get('prepareSupportPose') and not static_composite:
            composition = request['composition']
            if not support_layout.is_file():
                emit('2. Tạo bố cục tham chiếu cho các điểm tựa của tư thế…')
                layout_prompt = prompts.support_pose_layout_prompt(plan, composition, request['text'])
                support_refs = sorted(turn.glob('scene_reference_*.png'))
                layout_image = service.image('support_pose_layout', layout_prompt,
                                             [root / 'source.png', *support_refs], canvas)
                validate_png(layout_image, transparent=True, expected_size=canvas)
                write_bytes(support_layout, layout_image)
            image_refs = [*references, support_layout]
            prompt += (f'\nPOSE GEOMETRY OVERRIDE. Reference {len(image_refs)} is a full-body pose layout. '
                       'Transfer its seated or supported posture, joint bends, foreshortening and '
                       'hand and foot placement. Use the original reference only for the character’s '
                       'identity and anatomy, including each limb’s thickness and whether it is a '
                       'single solid stroke or a filled shape. Keep the requested gesture and expression authoritative. '
                       'Remove every external support, construction guide and background from the '
                       'layout. Preserve the complete connected actor after removing those guides.')
        raw = service.image('chat_pose', prompt, image_refs, canvas)
        validate_png(raw, transparent=True, expected_size=canvas)
        write_bytes(pose_path, raw)
    else:
        emit('2. Dùng lại ảnh tư thế đã lưu…')
        raw = pose_path.read_bytes()
        validate_png(raw, transparent=True, expected_size=canvas)
    checks = image_checks(raw, 'pose', canvas)
    character_step('reviewing')
    emit('3. Kiểm tra ảnh tư thế…')
    additional = [path for path in references[1:] if path.name != 'master.png']
    selected = any(path.name == 'selected_reference.png' for path in additional)
    review_prompt = prompts.chat_review_prompt(prompts.IMAGE_POSE_REVIEW, request['text'], plan,
                                              selected_reference_index=3 if selected else None)
    review_prompt += prompts.composition_prompt(request.get('composition'), compact=bool(request.get('sourceOnly')))
    if static_composite:
        review_prompt += prompts.STATIC_COMPOSITE_REVIEW
    review_prompt += motion_reference_prompt([root / 'source.png', pose_path, *additional])
    review_prompt += scene_reference_prompt([root / 'source.png', pose_path, *additional])
    review_prompt += prompts.PRACTICAL_REVIEW
    shot = (request.get('composition') or {}).get('shot', {})
    if shot.get('fit_to_pose') or support_layout.is_file():
        review_prompt += (
            '\nISOLATED POSE REVIEW. Reject broken anatomy, wrong posture or gesture, '
            'missed contact between body parts, wrong ownership, missing actor-owned props '
            'and identity defects. Judge posture from visible joint bends, limb placement and '
            'foreshortening. The exact point of contact with an external surface will be checked '
            'in the final composite. Assess whether the painted pose makes that contact plausible.')
    if (root / '_internal/direct_identity_version.json').is_file():
        review_prompt += prompts.DIRECT_ANIMAL_MOTION
    if support_layout.is_file():
        review_prompt += ('\nReference 2 shows the pose over a diagnostic light checkerboard. '
                          'It makes dark stick limbs and actual alpha visible. The checkerboard '
                          'belongs to the review only. Trace each black shoulder-to-elbow and '
                          'elbow-to-wrist segment before judging whether hands are raised or dangling.')
    review_image = (static_review_reference(raw, turn / 'pose_review.png')
                    if static_composite or support_layout.is_file() else pose_path)
    review = review_validated_media(service, 'chat_review', review_prompt,
                                    [root / 'source.png', review_image, *additional], checks)
    technical_passed = not any(issue['severity'] == 'error' for issue in checks)
    passed = technical_passed and review['passed'] and not any(issue['severity'] == 'error' for issue in review['issues'])
    status = 'review_passed' if passed else 'needs_revision'
    preset_id = 'custom_' + request['id']
    image = 'previews/' + preset_id + '.png'
    write_bytes(root / image, raw)
    report = {'kind': 'character-image-pose-v1', 'status': status, 'technical_passed': technical_passed,
              'identity': identity, 'visual_review': review, 'request': request['text'],
              'presetId': preset_id, 'image_checks': checks}
    result = image_result(request, preset_id, plan['name'], plan['description'], view, image, status, report)
    write_json(turn / 'result.json', result)
    return result


def author_motion_sheet(root, request, turn, plan, identity, references, service, emit, frame_states, panel=''):
    """Generate one provider-sized sheet; global motion order is owned by the caller."""
    from image_asset_generator import validate_png
    count = len(plan['pose_set'])
    loop = plan['loop']
    columns = min(3, count)
    rows = math.ceil(count / columns)
    size = (CANVAS[0] * columns, CANVAS[1] * rows)
    view = plan.get('view') or identity.get('view', 'front')
    author_path = turn / 'motion_sheet.png'
    def frame_instruction(index, pose):
        state = frame_states[index]
        return {'index': index, 'phase': state['phase'], **pose,
                **({'object_ownership': state['object_ownership']} if state['object_ownership'] else {})}
    # Interrupted running requests may already have an authored sheet.
    if not author_path.exists() and (turn / 'run_cycle_sheet.png').exists():
        author_path = turn / 'run_cycle_sheet.png'
    prompt = (prompts.MOTION_SHEET + '\nGRID: ' + json.dumps({
            'columns': columns, 'rows': rows, 'frame_count': count,
            'cell_size': list(CANVAS), 'view': view, 'loop': loop,
            'lock_feet': plan.get('lock_feet', False),
            'unused_cells': 'fully transparent', 'shared_style': plan['pose_instruction'],
            'frames': [frame_instruction(i, pose) for i, pose in enumerate(plan['pose_set'])]}, ensure_ascii=False)
            + '\nIDENTITY:\n' + json.dumps(identity, ensure_ascii=False)
            + '\nUSER REQUEST:\n' + request['text'])
    selected_index = next((i for i, path in enumerate(references, 1) if path.name == 'selected_reference.png'), None)
    if selected_index:
        prompt += f'\nReference {selected_index} is the selected previous pose; preserve its current clothing and props unless changed by USER REQUEST.'
    prompt = direct_reference_prompt(prompt, references)
    prompt += prompts.composition_prompt(request.get('composition'), compact=bool(request.get('sourceOnly')))
    prompt += motion_reference_prompt(references)
    prompt += scene_reference_prompt(references)
    prompt += prompts.motion_ownership_prompt(frame_states)
    prompt += panel
    if (root / '_internal/direct_identity_version.json').is_file():
        prompt += prompts.DIRECT_ANIMAL_MOTION
    from image_asset_generator import ImageServiceError
    retry_prompt = (prompt + '\nRETRY REQUIREMENT: Return a nonempty PNG sprite sheet with visible '
                    'character artwork in every used grid cell and real transparent alpha in the '
                    'margins and unused cells. Keep each character fully inside its cell; no opaque '
                    'background, checkerboard, blank sheet or text-only response.')
    retry_marker = turn / 'motion_sheet_retry.json'
    def retry_sheet():
        try:
            return service.image('chat_cycle_sheet_retry', retry_prompt, references, size)
        except ImageServiceError as error:
            if error.status != 502:
                raise
            # A provider can reject a large sheet before returning PNG bytes.
            # Keep exactly the same phases/grid and request a smaller canvas.
            from image_asset_generator import normalize_png
            compact = (size[0] // 2, size[1] // 2)
            marker = read_json(retry_marker) if retry_marker.exists() else {}
            number = marker.get('compactAttempts', 0) + 1
            write_json(retry_marker, {**marker, 'compactAttempts': number})
            emit('2. Dịch vụ ảnh vẫn lỗi 502; tạo cùng lưới ở độ phân giải nhỏ hơn…')
            compact_prompt = (retry_prompt.replace(json.dumps(list(CANVAS)),
                                                    json.dumps([CANVAS[0]//2, CANVAS[1]//2]))
                              + f'\nCOMPACT SHEET ATTEMPT {number}: Draw every requested pose '
                              f'in the exact {columns} by {rows} grid on a {compact[0]}x{compact[1]} '
                              'transparent canvas. Leave clean empty space around every character. '
                              'Do not draw a checkerboard or an opaque background.')
            raw = service.image('chat_cycle_sheet_compact_retry', compact_prompt, references, compact)
            validate_png(raw, transparent=True, expected_size=compact)
            return normalize_png(raw, size, transparent=True)

    if not author_path.exists():
        character_step('generating', frames=count)
        emit(f'2. Tạo sprite sheet {count} khung hình…')
        if retry_marker.exists():
            emit('2. Thử lại sprite sheet với yêu cầu nền trong suốt…')
            raw = retry_sheet()
        else:
            try:
                raw = service.image('chat_cycle_sheet', prompt, references, size)
            except ImageServiceError as error:
                if error.status != 502:
                    raise
                write_json(retry_marker, {'reason': 'upstream HTTP 502'})
                emit('2. Dịch vụ tạo ảnh gặp lỗi 502; thử tạo lại sprite sheet…')
                raw = retry_sheet()
        validate_png(raw, transparent=True, expected_size=size)
        write_bytes(author_path, raw)
    else:
        emit(f'2. Dùng lại sprite sheet {count} khung đã lưu…')
    from .motion_grid import (align_grounded_frames, align_stationary_feet, locomotion_shape_review, slice_motion_sheet)
    character_step('slicing', frames=count)
    grid_retry_marker = turn / 'motion_sheet_grid_retry.json'
    for attempt in range(3):
        try:
            validate_png(author_path.read_bytes(), transparent=True, expected_size=size)
            with Image.open(author_path) as source:
                authored = source.convert('RGBA')
            sliced, source_grid = slice_motion_sheet(authored, count, columns, rows, CANVAS, loop=loop)
            if plan.get('lock_feet', False):
                # A crop can be populated while the common foot alignment would clip it.
                grounded, _ = align_grounded_frames(sliced)
                align_stationary_feet(grounded)
            break
        except ValueError as error:
            if attempt == 2:
                raise
            retry_number = read_json(grid_retry_marker).get('attempt', 0) + 1 if grid_retry_marker.exists() else 1
            write_json(grid_retry_marker, {'attempt': retry_number})
            emit('2. Sprite sheet không đúng lưới; tạo lại ảnh theo các ô riêng biệt…')
            grid_prompt = (retry_prompt + f'\nGRID CORRECTION ATTEMPT {retry_number}: '
                           f'Use exactly {columns} columns and {rows} rows with {count} distinct frames. '
                           f'Previous sheet failed: {error}. '
                           f'Fill the first {count} cells in row-major order, leave only the remaining '
                           f'{columns * rows - count} cells empty. Spread rows across the ENTIRE canvas. '
                           'Keep silhouettes centered in their respective cells at the same scale, '
                           'with room around both feet and the head. Do not omit or add poses. '
                           'Leave transparent gutters between all cells; '
                           'no character may cross a cell boundary.')
            raw = service.image('chat_cycle_sheet_grid_retry', grid_prompt, references, size)
            validate_png(raw, transparent=True, expected_size=size)
            write_bytes(author_path, raw)
    check_locomotion = bool(loop and plan.get('gait_cycle')
                            and all(pose.get('grounded') is not None for pose in plan['pose_set']))
    quality_retry_marker = turn / 'motion_sheet_quality_retry.json'
    if check_locomotion and not locomotion_shape_review(sliced)['passed'] and not quality_retry_marker.exists():
        emit('2. Các pha chân quá giống nhau; AI đang tạo lại chuyển động…')
        quality_prompt = (prompt + '\nMOTION QUALITY CORRECTION: The previous sheet had nearly '
                          'identical lower-body silhouettes in most adjacent frames. Regenerate the '
                          'entire sheet with the SAME grid and identity. Make the planned front/hind '
                          'limb swings, contacts and weight transfer visibly different in every phase. '
                          'Preserve the planned gait cycle and clean last-to-first transition. '
                          'Do not add frames, alter only the face/colors, fuse limbs or draw extra limbs.')
        raw = service.image('chat_cycle_sheet_quality_retry', quality_prompt, references, size)
        try:
            validate_png(raw, transparent=True, expected_size=size)
            with Image.open(io.BytesIO(raw)) as source:
                candidate, candidate_grid = slice_motion_sheet(source.convert('RGBA'), count,
                                                                columns, rows, CANVAS, loop=loop)
        except ValueError:
            write_json(quality_retry_marker, {'attempt': 1, 'validGrid': False})
        else:
            write_bytes(author_path, raw)
            sliced, source_grid = candidate, candidate_grid
            write_json(quality_retry_marker, {'attempt': 1, 'validGrid': True})
    return sliced, source_grid


# Limit the size of each provider sheet, while retaining every frame of the action.
MOTION_SHEET_CAPACITY = 12


def create_motion_sequence(root, request, turn, plan, identity, references, service, emit):
    """Generate and review every frame of an action in playback order."""
    from .motion_grid import (align_ground_contacts, align_grounded_frames, align_stationary_feet,
                              locomotion_shape_review, normalize_character_scale)
    count = len(plan['pose_set'])
    loop = plan['loop']
    view = plan.get('view') or identity.get('view', 'front')
    frame_duration_ms = plan.get('frame_duration_ms', 100)
    frame_states = prompts.motion_frame_states(count, loop, request.get('composition'))
    panel_count = math.ceil(count / MOTION_SHEET_CAPACITY)
    panel_size = math.ceil(count / panel_count)
    spans = [(start, min(start + panel_size, count)) for start in range(0, count, panel_size)]
    if panel_count == 1:
        sliced, source_grid = author_motion_sheet(root, request, turn, plan, identity, references,
                                                  service, emit, frame_states)
    else:
        sliced, grids = [], []
        for start, end in spans:
            directory = turn / f'panel_{start + 1}'
            panel_references = references
            if sliced:
                preceding = directory / 'continuity_reference.png'
                write_bytes(preceding, png_bytes(sliced[-1]))
                panel_references = [path for path in references
                                    if path.name not in (preceding.name, 'appearance_reference.png')] + [preceding]
            panel = (f'\nThis sheet is frames {start + 1} through {end} of the full {count}-frame action. '
                     'Draw only this segment. Use the supplied global phase fractions and ownership states. '
                     'Keep character scale, facing, clothing, and physical continuity between sheets.')
            local_states = [{**state, 'index': index}
                            for index, state in enumerate(frame_states[start:end])]
            frames, grid = author_motion_sheet(root, request, directory, {
                **plan, 'pose_set': plan['pose_set'][start:end], 'loop': False,
            }, identity, panel_references, service, emit, local_states, panel)
            sliced.extend(frames)
            grids.append({'firstFrame': start, 'frameCount': end - start, **grid})
        source_grid = {'panels': grids}
    character_step('slicing', frames=count)
    columns = min(3, count) if panel_count == 1 else math.ceil(math.sqrt(count * CANVAS[1] / CANVAS[0]))
    rows = math.ceil(count / columns)
    size = (CANVAS[0] * columns, CANVAS[1] * rows)
    check_locomotion = bool(loop and plan.get('gait_cycle')
                            and all(pose.get('grounded') is not None for pose in plan['pose_set']))
    contact_alignment_failed = False
    if plan.get('airborne', False) and plan.get('align_ground', True):
        sliced, offsets = align_ground_contacts(sliced, plan['pose_set'], loop=loop)
        contact_alignment_failed = offsets is None
        if offsets is not None and any(offsets):
            source_grid['groundContactOffsets'] = offsets
            emit('3. Căn các pha chân tiếp đất về cùng mặt đất…')
    elif plan.get('align_ground', True):
        sliced, offsets = align_grounded_frames(sliced)
        if any(offsets):
            emit('3. Căn lại mặt đất giữa các khung hình…')
            source_grid['verticalOffsets'] = offsets
    if plan.get('lock_feet', False):
        if plan.get('airborne', False) or not plan.get('align_ground', True):
            raise ValueError('Không thể khóa chân cho chuyển động thay đổi điểm tiếp đất.')
        sliced, offsets = align_stationary_feet(sliced)
        source_grid['horizontalOffsets'] = offsets
        source_grid['lockFeet'] = True
        if any(offsets):
            emit('3. Căn vị trí ngang của chân cho động tác đứng yên…')
    sliced, scale = normalize_character_scale(sliced)
    if scale is not None:
        source_grid['scaleNormalization'] = scale
        emit('3. Căn cùng tỷ lệ nhân vật cho mọi khung chuyển động…')
    if source_grid.get('recoveredGutters'):
        emit(f'3. Tách đủ {count} khung theo khoảng trong suốt giữa các ô; giữ thứ tự và cùng tỷ lệ…')
    elif source_grid.get('adjusted'):
        emit(f'3. Nhận diện lưới thực tế {source_grid["columns"]}×{source_grid["rows"]}; '
             f'lấy {count} pha cách đều và giữ cùng tỷ lệ…')
    frames, images, checks, seen = [], [], [], {}
    shape_review = locomotion_shape_review(sliced) if check_locomotion else None
    if shape_review and not shape_review['passed']:
        checks.append({'target': 'gait', 'severity': 'error', 'detail': shape_review['reason']})
    if contact_alignment_failed:
        checks.append({'target': 'ground contact', 'severity': 'error',
                       'detail': 'Không xác định đủ pha chân tiếp đất để giữ cùng mặt đất trong chuyển động có pha bay.'})
    for index, spec in enumerate(plan['pose_set']):
        emit(f'3. Cắt khung {index + 1}/{count} từ sprite sheet…')
        x, y = index % columns * CANVAS[0], index // columns * CANVAS[1]
        # Preserve scale and planned movement; planted-foot gestures are aligned above.
        image = sliced[index]
        raw = png_bytes(image)
        checks.extend(image_checks(raw, str(index + 1), CANVAS))
        digest = sha(image.tobytes())
        returns_to_start = not loop and count > 2 and index == count - 1 and seen.get(digest) == 0
        if digest in seen and not returns_to_start:
            checks.append({'target': f'{seen[digest] + 1}, {index + 1}', 'severity': 'warning',
                           'detail': 'Hai khung hình giống hệt nhau; chuyển động thiếu pha riêng biệt.'})
        seen[digest] = index
        preset_id = 'custom_' + uuid.uuid5(uuid.UUID(request['id']), f'run-frame-{index}').hex
        relative = 'previews/' + preset_id + '.png'
        write_bytes(root / relative, raw)
        frames.append({'index': index, 'phase': index / (count if loop else count - 1),
                       'durationMs': frame_duration_ms,
                       'view': spec.get('view') or view,
                       'presetId': preset_id, 'name': spec['name'], 'image': relative,
                       'rect': [x, y, *CANVAS]})
        images.append(image)
    if len(seen) == 1:
        for issue in checks:
            if 'giống hệt nhau' in issue['detail']:
                issue['severity'] = 'error'
    output = root / 'previews/animations' / request['id']
    contact_path = output / 'contact_sheet.png'
    write_bytes(contact_path, png_bytes(sheet([(str(i + 1), image) for i, image in enumerate(images)])))
    comparison = turn / ('loop_closure.png' if loop else 'endpoints.png')
    if loop:
        comparison_frames = ([(str(i + 1), image) for i, image in enumerate(images)]
                             if panel_count == 1 else [(str(count), images[-1])])
        comparison_frames.append(('1 (loop)', images[0]))
    else:
        comparison_frames = [('1 (start)', images[0]), (f'{count} (end)', images[-1])]
    write_bytes(comparison, png_bytes(sheet(comparison_frames)))
    character_step('reviewing')
    emit('4. Kiểm tra các pha chuyển động' + (' và đoạn nối cuối về đầu…' if loop else ' và tư thế kết thúc…'))
    additional = [path for path in references[1:] if path.name != 'master.png']
    selected = any(path.name == 'selected_reference.png' for path in additional)
    review_prompt = prompts.chat_review_prompt(prompts.CHAT_SET_REVIEW, request['text'], plan,
                                              selected_reference_index=4 if selected else None)
    review_prompt += prompts.composition_prompt(request.get('composition'), compact=bool(request.get('sourceOnly')))
    review_prompt += motion_reference_prompt([root / 'source.png', contact_path, comparison, *additional])
    review_prompt += scene_reference_prompt([root / 'source.png', contact_path, comparison, *additional])
    review_prompt += prompts.PRACTICAL_REVIEW
    review_prompt += prompts.motion_ownership_prompt(frame_states)
    if check_locomotion:
        review_prompt += prompts.LOCOMOTION_REVIEW
    if (root / '_internal/direct_identity_version.json').is_file():
        review_prompt += prompts.DIRECT_ANIMAL_MOTION
    if panel_count == 1 or any(issue['severity'] == 'error' for issue in checks):
        review = review_validated_media(service, 'chat_set_review', review_prompt,
                                        [root / 'source.png', contact_path, comparison, *additional], checks)
    else:
        verdicts = []
        for start, end in spans:
            first = max(0, start - 1)
            board = turn / f'review_{start + 1}.png'
            write_bytes(board, png_bytes(sheet([(str(i + 1), images[i]) for i in range(first, end)])))
            segment = prompts.chat_review_prompt(prompts.CHAT_SET_REVIEW, request['text'], {
                **plan, 'pose_set': plan['pose_set'][first:end],
            }, selected_reference_index=4 if selected else None)
            segment += prompts.composition_prompt(request.get('composition'), compact=True)
            attachments = [root / 'source.png', board, comparison, *additional]
            segment += motion_reference_prompt(attachments) + scene_reference_prompt(attachments)
            segment += prompts.motion_ownership_prompt(frame_states[first:end]) + prompts.PRACTICAL_REVIEW
            if check_locomotion:
                segment += prompts.LOCOMOTION_REVIEW
            if (root / '_internal/direct_identity_version.json').is_file():
                segment += prompts.DIRECT_ANIMAL_MOTION
            segment += (f'\nThis board shows global frames {first + 1}–{end} of {count}. '
                        'Assess these frames and their visible transitions. '
                        'The previous frame, when present, is the join from the preceding board. '
                        + ('Assess the full sequence endpoints in Image 3.' if end == count else
                           'Image 3 is the full-action endpoint reference; judge only this segment.'))
            verdicts.append(review_validated_media(service, 'chat_set_review', segment, attachments, checks))
        review = {'passed': all(verdict['passed'] for verdict in verdicts),
                  'summary': '\n'.join(verdict['summary'] for verdict in verdicts),
                  'issues': [issue for verdict in verdicts for issue in verdict['issues']]}
    technical_passed = not any(issue['severity'] == 'error' for issue in checks)
    passed = technical_passed and review['passed'] and not any(issue['severity'] == 'error' for issue in review['issues'])
    status = 'review_passed' if passed else 'needs_revision'
    # Publish exactly the reviewed crops, with transparent unused cells.
    sprite = Image.new('RGBA', size)
    for index, image in enumerate(images):
        sprite.alpha_composite(image, (index % columns * CANVAS[0], index // columns * CANVAS[1]))
    sprite_path = output / 'sprites.png'
    write_bytes(sprite_path, png_bytes(sprite))
    animation = {'kind': 'character-motion-v1', 'workflow': 'sprite_sheet', 'name': plan['name'],
                 'description': plan['description'], 'view': view,
                 'fps': round(1000 / frame_duration_ms, 2), 'loop': loop,
                 'frameCount': count, 'canvas': list(CANVAS),
                 'columns': columns, 'rows': rows, 'status': status, 'sourceGrid': source_grid,
                 'sprite': sprite_path.relative_to(root).as_posix(),
                 'frames': [{**frame, 'status': status} for frame in frames]}
    manifest_path = output / 'animation.json'
    write_json(manifest_path, animation)
    report = {'kind': 'character-motion-v1', 'workflow': 'sprite_sheet', 'status': status,
              'technical_passed': technical_passed, 'identity': identity, 'visual_review': review,
              'request': request['text'], 'cycle_checks': checks}
    if shape_review:
        report['motion_shape_review'] = shape_review
    poses = [image_result(request, frame['presetId'], spec['name'], spec['description'], frame['view'],
                          frame['image'], status, report) for frame, spec in zip(frames, plan['pose_set'])]
    result = {'operation': 'create', 'presetId': frames[0]['presetId'], 'turnId': request['id'],
              'name': plan['name'], 'createdAt': request['createdAt'], 'status': status,
              'message': f'Đã tạo “{plan["name"]}” gồm {count} khung hình. ' +
                         (('Có thể xem phát lặp bên dưới.' if loop else 'Có thể xem chuyển động bên dưới.')
                          if passed else 'Bản thử cần chỉnh sửa; xem chuyển động và nhận xét bên dưới.'),
              'image': contact_path.relative_to(root).as_posix(), 'report': report, 'poses': poses,
              'animation': {**animation, 'manifest': manifest_path.relative_to(root).as_posix()}}
    write_json(turn / 'result.json', result)
    return result
