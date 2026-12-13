"""Visual chat planning, minimal part changes and immutable custom pose exports."""
import json
import math
import uuid
from pathlib import Path
import re
import unicodedata

from PIL import Image

from . import prompts
from .catalog import custom_results, read_json, restore_custom
from .models import ChatPlan, Identity, Review
from .pipeline import (CANVAS, Service, assemble, png_bytes, sha, sheet, source_references, write_bytes, write_json)
from .part_storage import migrate_kit


def explicitly_requests_motion(message):
    """Recognize an explicit output request, leaving ordinary pose verbs to the planner."""
    plain = ''.join(char for char in unicodedata.normalize('NFD', message.casefold())
                    if unicodedata.category(char) != 'Mn').replace('đ', 'd')
    if re.search(r'\b(anh tinh|hinh tinh|tu the tinh|khong (can |muon )?(gif|chuyen dong|hoat anh)|chi (can |muon )?mot (tu the|khung hinh))\b', plain):
        return False
    return bool(re.search(r'\b(hanh dong|chuyen dong|dong tac|cu dong|hoat anh|anh dong|gif|animation|animate)\b', plain))


def prepare_context(root, request, turn, *, reference_only=False):
    context_path = turn / 'context.json'
    if context_path.exists():
        return read_json(context_path)
    config_path, layout_path = root / 'character_presets.json', root / 'layout.json'
    config = read_json(config_path) if config_path.exists() else {'presets': {}}
    layout = read_json(layout_path) if layout_path.exists() else {'parts': {}}
    names = {row['presetId']: row['name'] for row in custom_results(root)}
    chosen = request.get('basePresetId')
    if reference_only and request.get('sourceOnly'):
        chosen = None
    elif not chosen:
        previous = [row.get('presetId') for row in request['history'] if row.get('presetId') in config['presets']]
        chosen = previous[-1] if previous else config.get('default_preset')
        if reference_only and chosen == 'master':
            chosen = None
    if chosen and chosen not in config['presets']:
        raise ValueError('Preset tham chiếu không còn tồn tại. Hãy chọn lại.')
    context = {'request': request['text'], 'history': request['history'][-16:],
               'selected_preset_id': chosen,
               'available': [{'id': key, 'name': names.get(key, key), 'description': value['description'],
                              'view': value.get('view', 'front')}
                             for key, value in config['presets'].items() if not reference_only or key != 'master'],
               'config': config, 'layout': layout}
    write_json(context_path, context)
    return context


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
                         'and props unless changed by USER REQUEST.')
    if len(references) == 1:
        roles.append('Only the uploaded source image is attached. No selected previous pose is attached.')
    return prompt + '\n'.join(roles)


def run_chat(root, request, *, service_factory=Service, emit=print, reference_only=False):
    """The request is persisted by the job manager; retry uses the same turn/cache."""
    from token_usage import collect_usage, operation_usage
    root = Path(root).resolve()
    migrate_kit(root)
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
    with (collect_usage(root / '_internal', 'character_chat', lambda **event: None, compact=True),
          operation_usage(turn_id)):
        service = service_factory(turn, resume=True)
        identity_path = root / '_internal/identity.json'
        if reference_only and not identity_path.is_file():
            emit('Phân tích ảnh nhân vật đã tải lên…')
            identity = service.vision('identity', prompts.IDENTITY, [root / 'source.png'], Identity)
            write_json(identity_path, identity)
        else:
            identity = read_json(identity_path)
        if reference_only and not identity['supported']:
            return {'operation': 'reply', 'status': 'unsupported', 'message': identity['reason']}
        context = prepare_context(root, request, turn, reference_only=reference_only)
        if 'view' not in identity:
            identity = service.vision('chat_identity_view', prompts.IDENTITY, source_references(root), Identity)
            write_json(root / '_internal/identity.json', identity)
        references = [root / 'source.png'] if reference_only else [root / 'source.png', root / 'master.png']
        chosen = context['selected_preset_id']
        if chosen:
            path = turn / 'selected_reference.png'
            if not path.exists():
                write_bytes(path, png_bytes(assemble(root, context['config']['presets'][chosen], context['layout'])))
            references.append(path)
        if not reference_only:
            references.extend(source_references(root)[1:])
        emit('1. AI đang đọc mô tả và lập kế hoạch…')
        planning = direct_reference_prompt(prompts.CHAT_PLAN, references)
        if request.get('sourceOnly'):
            planning += ('\nSOURCE-ONLY MEDIA GENERATION: Use the uploaded original as the sole '
                         'identity and anatomy reference. Choose mode=new_pose; do not select '
                         'replace_parts or a previous preset as the base. Produce a complete '
                         'single-character pose or ordered motion frames as requested.')
        planning += '\nCONTEXT:\n' + json.dumps({
            **{key: context[key] for key in ('request', 'history', 'selected_preset_id', 'available')},
            'original_view': identity.get('view', 'front')}, ensure_ascii=False)
        plan_path = turn / 'plan.json'
        plan = (ChatPlan.model_validate(read_json(plan_path)).model_dump() if plan_path.exists()
                else service.vision('chat_plan', planning, references, ChatPlan))
        if request.get('sourceOnly') and plan['operation'] == 'create' and plan['mode'] != 'new_pose':
            raise ValueError('AI chưa tạo kết quả mới trực tiếp từ ảnh gốc.')
        if plan['operation'] == 'create' and not plan.get('pose_set') and explicitly_requests_motion(request['text']):
            emit('AI đang lập lại các pha chuyển động theo yêu cầu…')
            correction = (planning + '\nMOTION CORRECTION: The user explicitly requested an action/animation. '
                          'A single still pose does not fulfill this request. Return a create plan with '
                          'mode=new_pose and 2 to 12 distinct ordered PoseSpec frames in pose_set. '
                          'Show the requested action progressing through preparation, execution and recovery; '
                          'choose loop based on the requested behavior. Preserve the original identity, '
                          'appearance, and requested view. Return only the corrected JSON plan.\n'
                          'REJECTED STATIC PLAN:\n' + json.dumps(plan, ensure_ascii=False))
            plan = service.vision('chat_plan_motion_retry', correction, references, ChatPlan)
            if plan['operation'] != 'create' or not plan.get('pose_set'):
                raise ValueError('AI chưa lập được các pha chuyển động để tạo GIF. Hãy gửi lại yêu cầu với các pha cụ thể hơn.')
        if plan['operation'] == 'create' and not plan.get('view'):
            base = context['config']['presets'].get(plan.get('base_preset_id') or chosen, {})
            plan = {**plan, 'view': base.get('view') or identity.get('view', 'front')}
        write_json(plan_path, plan)
        if plan['operation'] == 'reply':
            return {'operation': 'reply', 'message': plan['assistant_message']}
        if plan.get('pose_set'):
            result = create_motion_sequence(root, request, turn, plan, identity, references, service, emit)
        else:
            result = create_pose(root, request, turn, plan, context, identity,
                                 references, service, emit)
        restore_custom(root)
        write_json(root / 'report.json', result['report'])
        emit('Đã lưu kết quả từ mô tả của bạn.')
        return result


def image_checks(raw, target):
    """Validate a complete image locally, without another model request."""
    from image_asset_generator import validate_png
    try:
        info = validate_png(raw, transparent=True, expected_size=CANVAS)
    except ValueError as error:
        return [{'target': target, 'severity': 'error', 'detail': str(error)}]
    x, y, right, bottom = info['visible_bbox']
    if x == 0 or y == 0 or right == CANVAS[0] or bottom == CANVAS[1]:
        return [{'target': target, 'severity': 'error', 'detail': 'Nhân vật chạm mép khung; cần kiểm tra cắt cụt.'}]
    return []


def image_result(request, preset_id, name, description, view, image, status, report):
    return {'operation': 'create', 'presetId': preset_id, 'turnId': request['id'],
            'name': name, 'createdAt': request['createdAt'], 'status': status,
            'message': f'Đã tạo “{name}”.' if status == 'review_passed' else f'Đã tạo bản thử cần chỉnh sửa: “{name}”.',
            'preset': {'kind': 'image', 'view': view, 'description': description, 'image': image,
                       'status': status, 'parts': {}},
            'parts': {}, 'report': report, 'image': image}


def create_pose(root, request, turn, plan, context, identity, references, service, emit):
    """Generate and review a complete pose; keep layered presets readable as references."""
    from image_asset_generator import validate_png
    view = plan.get('view') or identity.get('view', 'front')
    if plan['mode'] == 'replace_parts':
        base_id = plan['base_preset_id']
        if base_id not in context['config']['presets']:
            raise ValueError('Preset tham chiếu không tồn tại. Hãy chọn lại.')
        base = context['config']['presets'][base_id]
        view = plan.get('view') or base.get('view', 'front')
        reference = turn / 'selected_reference.png'
        write_bytes(reference, png_bytes(assemble(root, base, context['layout'])))
        if any(path.name == 'master.png' for path in references):
            references = [root / 'source.png', root / 'master.png', reference, *source_references(root)[1:]]
        else:
            references = [root / 'source.png', reference]
    plan = {**plan, 'view': view}
    pose_path = turn / 'pose.png'
    if not pose_path.exists():
        emit('2. Tạo ảnh tư thế hoàn chỉnh…')
        prompt = direct_reference_prompt(prompts.chat_pose_prompt(plan, identity, request['text']), references)
        raw = service.image('chat_pose', prompt, references, CANVAS)
        validate_png(raw, transparent=True, expected_size=CANVAS)
        write_bytes(pose_path, raw)
    else:
        emit('2. Dùng lại ảnh tư thế đã lưu…')
        raw = pose_path.read_bytes()
        validate_png(raw, transparent=True, expected_size=CANVAS)
    checks = image_checks(raw, 'pose')
    emit('3. Kiểm tra ảnh tư thế…')
    additional = [path for path in references[1:] if path.name != 'master.png']
    selected = any(path.name == 'selected_reference.png' for path in additional)
    review_prompt = prompts.chat_review_prompt(prompts.IMAGE_POSE_REVIEW, request['text'], plan,
                                              selected_reference_index=3 if selected else None)
    review = service.vision('chat_review', review_prompt,
                            [root / 'source.png', pose_path, *additional], Review)
    passed = not checks and review['passed'] and not any(issue['severity'] == 'error' for issue in review['issues'])
    status = 'review_passed' if passed else 'needs_revision'
    preset_id = 'custom_' + request['id']
    image = 'previews/' + preset_id + '.png'
    write_bytes(root / image, raw)
    report = {'kind': 'character-image-pose-v1', 'status': status, 'technical_passed': not checks,
              'identity': identity, 'visual_review': review, 'request': request['text'],
              'presetId': preset_id, 'parts': {}, 'image_checks': checks}
    result = image_result(request, preset_id, plan['name'], plan['description'], view, image, status, report)
    write_json(turn / 'result.json', result)
    return result


def create_motion_sequence(root, request, turn, plan, identity, references, service, emit):
    """Generate and review an action-specific sequence of 2-12 poses."""
    from image_asset_generator import validate_png
    count = len(plan['pose_set'])
    loop = plan['loop']
    columns = min(3, count)
    rows = math.ceil(count / columns)
    size = (CANVAS[0] * columns, CANVAS[1] * rows)
    view = plan.get('view') or identity.get('view', 'front')
    author_path = turn / 'motion_sheet.png'
    # Interrupted running requests may already have an authored sheet.
    if not author_path.exists() and (turn / 'run_cycle_sheet.png').exists():
        author_path = turn / 'run_cycle_sheet.png'
    prompt = (prompts.MOTION_SHEET + '\nGRID: ' + json.dumps({
            'columns': columns, 'rows': rows, 'frame_count': count,
            'cell_size': list(CANVAS), 'view': view, 'loop': loop,
            'unused_cells': 'fully transparent', 'shared_style': plan['pose_instruction'],
            'frames': [{'index': i, 'phase': i / (count if loop else count - 1), **pose}
                       for i, pose in enumerate(plan['pose_set'])]}, ensure_ascii=False)
            + '\nIDENTITY:\n' + json.dumps(identity, ensure_ascii=False)
            + '\nUSER REQUEST:\n' + request['text'])
    selected_index = next((i for i, path in enumerate(references, 1) if path.name == 'selected_reference.png'), None)
    if selected_index:
        prompt += f'\nReference {selected_index} is the selected previous pose; preserve its current clothing and props unless changed by USER REQUEST.'
    prompt = direct_reference_prompt(prompt, references)
    from image_asset_generator import ImageServiceError
    retry_prompt = (prompt + '\nRETRY REQUIREMENT: Return a nonempty PNG sprite sheet with visible '
                    'character artwork in every used grid cell and real transparent alpha in the '
                    'margins and unused cells. Keep each character fully inside its cell; no opaque '
                    'background, checkerboard, blank sheet or text-only response.')
    retry_marker = turn / 'motion_sheet_retry.json'
    if not author_path.exists():
        emit(f'2. Tạo sprite sheet {count} khung hình…')
        if retry_marker.exists():
            emit('2. Thử lại sprite sheet với yêu cầu nền trong suốt…')
            raw = service.image('chat_cycle_sheet_retry', retry_prompt, references, size)
        else:
            try:
                raw = service.image('chat_cycle_sheet', prompt, references, size)
            except ImageServiceError as error:
                if error.status != 502:
                    raise
                write_json(retry_marker, {'reason': 'upstream HTTP 502'})
                emit('2. Dịch vụ tạo ảnh gặp lỗi 502; thử tạo lại sprite sheet…')
                raw = service.image('chat_cycle_sheet_retry', retry_prompt, references, size)
        validate_png(raw, transparent=True, expected_size=size)
        write_bytes(author_path, raw)
    else:
        emit(f'2. Dùng lại sprite sheet {count} khung đã lưu…')
    from .motion_grid import align_grounded_frames, slice_motion_sheet
    grid_retry_marker = turn / 'motion_sheet_grid_retry.json'
    for attempt in range(2):
        try:
            validate_png(author_path.read_bytes(), transparent=True, expected_size=size)
            with Image.open(author_path) as source:
                authored = source.convert('RGBA')
            sliced, source_grid = slice_motion_sheet(authored, count, columns, rows, CANVAS, loop=loop)
            break
        except ValueError:
            if attempt:
                raise
            retry_number = read_json(grid_retry_marker).get('attempt', 0) + 1 if grid_retry_marker.exists() else 1
            write_json(grid_retry_marker, {'attempt': retry_number})
            emit('2. Sprite sheet không đúng lưới; tạo lại ảnh theo các ô riêng biệt…')
            grid_prompt = (retry_prompt + f'\nGRID CORRECTION ATTEMPT {retry_number}: '
                           f'Use exactly {columns} columns and {rows} rows with {count} distinct frames. '
                           'Leave transparent gutters between all cells; no character may cross a cell boundary.')
            raw = service.image('chat_cycle_sheet_grid_retry', grid_prompt, references, size)
            validate_png(raw, transparent=True, expected_size=size)
            write_bytes(author_path, raw)
    if not plan.get('airborne', False):
        sliced, offsets = align_grounded_frames(sliced)
        if any(offsets):
            emit('3. Căn lại mặt đất giữa các khung hình…')
            source_grid['verticalOffsets'] = offsets
    if source_grid['adjusted']:
        emit(f'3. Nhận diện lưới thực tế {source_grid["columns"]}×{source_grid["rows"]}; '
             f'lấy {count} pha cách đều và giữ cùng tỷ lệ…')
    frames, images, checks, seen = [], [], [], {}
    for index, spec in enumerate(plan['pose_set']):
        emit(f'3. Cắt khung {index + 1}/{count} từ sprite sheet…')
        x, y = index % columns * CANVAS[0], index // columns * CANVAS[1]
        # Keep each pose's scale and horizontal placement while correcting floor drift.
        image = sliced[index]
        raw = png_bytes(image)
        checks.extend(image_checks(raw, str(index + 1)))
        digest = sha(image.tobytes())
        returns_to_start = not loop and count > 2 and index == count - 1 and seen.get(digest) == 0
        if digest in seen and not returns_to_start:
            checks.append({'target': f'{seen[digest] + 1}, {index + 1}', 'severity': 'error',
                           'detail': 'Hai khung hình giống hệt nhau; chuyển động thiếu pha riêng biệt.'})
        seen[digest] = index
        preset_id = 'custom_' + uuid.uuid5(uuid.UUID(request['id']), f'run-frame-{index}').hex
        relative = 'previews/' + preset_id + '.png'
        write_bytes(root / relative, raw)
        frames.append({'index': index, 'phase': index / (count if loop else count - 1), 'durationMs': 100,
                       'view': spec.get('view') or view,
                       'presetId': preset_id, 'name': spec['name'], 'image': relative,
                       'rect': [x, y, *CANVAS]})
        images.append(image)
    output = root / 'previews/animations' / request['id']
    contact_path = output / 'contact_sheet.png'
    write_bytes(contact_path, png_bytes(sheet([(str(i + 1), image) for i, image in enumerate(images)])))
    comparison = turn / ('loop_closure.png' if loop else 'endpoints.png')
    comparison_frames = ([(str(i + 1), image) for i, image in enumerate(images)] + [('1 (loop)', images[0])]
                         if loop else [('1 (start)', images[0]), (f'{count} (end)', images[-1])])
    write_bytes(comparison, png_bytes(sheet(comparison_frames)))
    emit('4. Kiểm tra các pha chuyển động' + (' và đoạn nối cuối về đầu…' if loop else ' và tư thế kết thúc…'))
    additional = [path for path in references[1:] if path.name != 'master.png']
    selected = any(path.name == 'selected_reference.png' for path in additional)
    review_prompt = prompts.chat_review_prompt(prompts.CHAT_SET_REVIEW, request['text'], plan,
                                              selected_reference_index=4 if selected else None)
    review = service.vision('chat_set_review', review_prompt,
                            [root / 'source.png', contact_path, comparison, *additional], Review)
    passed = not checks and review['passed'] and not any(issue['severity'] == 'error' for issue in review['issues'])
    status = 'review_passed' if passed else 'needs_revision'
    # Publish exactly the reviewed crops, with transparent unused cells.
    sprite = Image.new('RGBA', size)
    for index, image in enumerate(images):
        sprite.alpha_composite(image, (index % columns * CANVAS[0], index // columns * CANVAS[1]))
    sprite_path = output / 'sprites.png'
    write_bytes(sprite_path, png_bytes(sprite))
    animation = {'kind': 'character-motion-v1', 'workflow': 'sprite_sheet', 'name': plan['name'],
                 'description': plan['description'], 'view': view,
                 'fps': 10, 'loop': loop, 'frameCount': count, 'canvas': list(CANVAS),
                 'columns': columns, 'rows': rows, 'status': status, 'sourceGrid': source_grid,
                 'sprite': sprite_path.relative_to(root).as_posix(),
                 'frames': [{**frame, 'status': status} for frame in frames]}
    manifest_path = output / 'animation.json'
    write_json(manifest_path, animation)
    report = {'kind': 'character-motion-v1', 'workflow': 'sprite_sheet', 'status': status,
              'technical_passed': not checks, 'identity': identity, 'visual_review': review,
              'request': request['text'], 'cycle_checks': checks, 'parts': {}}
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
