"""Repair an immutable preset from existing PNGs, with optional geometry measurement."""
from datetime import datetime, timezone
from pathlib import Path
import uuid
from token_usage import collect_usage, operation_usage

from .catalog import read_json, restore_custom, reusable_part, safe_file
from .models import Landmarks
from .part_storage import migrate_kit, migration_lock, store_part
from .pipeline import SLOTS, Service, assemble, extract_layer, paint_order, png_bytes, sha, write_bytes, write_json


def landmarks_for_preset(preset_id, preset, layout):
    if preset_id in layout.get('preset_landmarks', {}):
        return Landmarks.model_validate(layout['preset_landmarks'][preset_id]).model_dump()
    if layout.get('landmarks_normalized'):
        return Landmarks.model_validate(layout['landmarks_normalized']).model_dump()
    canvas = layout['canvas']
    def anchor(slot):
        point = layout['parts'][preset['parts'][slot]]['anchor_canvas']
        return [point[i] / (canvas[i] - 1) for i in (0, 1)]
    return Landmarks.model_validate({'view': preset.get('view', 'front'), 'neck': anchor('head'),
        'shoulder_L': anchor('arm_L'), 'shoulder_R': anchor('arm_R'), 'hip': anchor('legs_pair')}).model_dump()


def repair_parts(root, preset_id, replacements, *, name, layer_order=None,
                 alignment_reference=None, alignment_measurements=None, service_factory=Service):
    """Copy compatible parts, optionally measuring body parts against a pose.

    Supply all three body measurements for a fully local repair; otherwise use
    vision, without image generation. Original files stay intact. The reference
    must be a full-canvas pose in this kit.
    """
    root = Path(root).resolve()
    migrate_kit(root)
    job_path = root.parent / 'job.json'
    with migration_lock(root):
        if job_path.exists() and read_json(job_path)['status'] in ('running', 'queued'):
            raise ValueError('Lượt AI đang chạy. Hãy chờ hoàn tất trước khi sửa preset.')
        config, layout = read_json(root / 'character_presets.json'), read_json(root / 'layout.json')
        if preset_id not in config['presets'] or set(replacements) - set(SLOTS):
            raise ValueError('Preset hoặc bộ phận cần sửa không hợp lệ.')
        if alignment_measurements is not None:
            from .models import PartFit
            if alignment_reference is None or set(alignment_measurements) != {'head', 'suit', 'legs_pair'}:
                raise ValueError('Cần ảnh tham chiếu và đủ số đo đầu, thân, chân để căn cục bộ.')
            alignment_measurements = {slot: PartFit.model_validate(value).model_dump()
                                      for slot, value in alignment_measurements.items()}
        base = config['presets'][preset_id]
        order = paint_order({**base, **({'layer_order': layer_order} if layer_order is not None else {})})
        source_paths = dict(base['parts'])
        for slot, source_id in replacements.items():
            source_paths[slot] = reusable_part(config, layout, preset_id, source_id, slot)
        # Verify every source before exporting anything.
        sources = {}
        for slot, relative in source_paths.items():
            meta = dict(layout['parts'][relative])
            cropped, full = safe_file(root, relative).read_bytes(), safe_file(root, meta['source_layer']).read_bytes()
            if sha(cropped) != meta['sha256'] or sha(full) != meta['full_sha256']:
                raise ValueError('Ảnh nguồn đã thay đổi sau khi lưu metadata.')
            sources[slot] = (relative, meta, cropped, full)
        if alignment_reference is not None:
            from PIL import Image
            reference = safe_file(root, alignment_reference)
            with Image.open(reference) as image:
                if list(image.size) != layout['canvas']:
                    raise ValueError('Ảnh tham chiếu căn bộ phận phải cùng canvas.')
        turn_id = uuid.uuid4().hex
        turn = root / '_internal/chat' / turn_id
        service = (service_factory(turn, resume=True)
                   if alignment_reference is not None and alignment_measurements is None else None)
        if alignment_measurements is not None:
            write_json(turn / 'measurements.json', {'reference': alignment_reference,
                       'reference_sha256': sha(reference.read_bytes()), 'parts': alignment_measurements})
        new_id = 'custom_' + turn_id
        created = datetime.now(timezone.utc).isoformat()
        preset = {'view': base['view'], 'description': base['description'], 'parts': {}, 'layer_order': order}
        exported, checks = {}, {}
        landmarks = landmarks_for_preset(preset_id, base, layout)
        for slot, (old_relative, meta, cropped, full) in sources.items():
            if alignment_reference is not None and slot in ('head', 'suit', 'legs_pair'):
                from .part_alignment import align_generated_part, fit_part
                if alignment_measurements is not None:
                    write_bytes(turn / 'part_candidates' / (slot + '.png'), full)
                    full, alignment, issues = fit_part(full, alignment_measurements[slot], layout['canvas'])
                    alignment['measurement_source'] = 'local_manual'
                else:
                    with (collect_usage(root / '_internal', 'character_kit_repair', lambda **event: None, compact=True),
                          operation_usage(turn_id)):
                        full, alignment, issues = align_generated_part(
                            service, slot, full, slot, reference, layout['canvas'], turn)
                cropped, meta = extract_layer(full, slot, landmarks, layout['canvas'])
                meta['checks'].extend(issues)
                meta.update(part_alignment=alignment, sha256=sha(cropped), full_sha256=sha(full))
            meta.update(view=base['view'])
            relative, meta = store_part(root, slot, turn_id, cropped, full, meta, layout['parts'])
            if relative != old_relative:
                meta['reused_from'] = old_relative
            exported[relative] = meta
            preset['parts'][slot] = relative
            checks[slot] = {'file': relative, 'checks': meta.get('checks', [])}
        image = assemble(root, preset, {'canvas': layout['canvas'], 'parts': exported})
        image_path = f'previews/{new_id}.png'
        write_bytes(root / image_path, png_bytes(image))
        technical = not any(issue['severity'] == 'error' for row in checks.values() for issue in row['checks'])
        status = 'awaiting_visual_review' if technical else 'needs_revision'
        report = {'kind': 'character-kit-repair-v1', 'status': status, 'technical_passed': technical,
                  'visual_review': None, 'identity': read_json(root / '_internal/identity.json'), 'parts': checks,
                  'presetId': new_id, 'repair': {'basePresetId': preset_id, 'replacements': replacements,
                                               'layer_order': order,
                                               'alignment_reference': alignment_reference,
                                               'image_generation_calls': 0}}
        labels = {'head': 'đầu', 'suit': 'thân áo', 'arm_L': 'tay trái', 'arm_R': 'tay phải', 'legs_pair': 'chân'}
        message = ('Đã dùng lại ' + ', '.join(labels[slot] for slot in replacements)
                   + ' từ preset có sẵn; các bộ phận còn lại giữ nguyên. Không sinh ảnh AI mới.')
        if alignment_reference is not None:
            message = ('Đã tạo bản ráp căn lại đầu, thân áo và chân theo ảnh tham chiếu. '
                       'Giữ bản cũ để đối chiếu; không sinh ảnh AI mới. Cần xem lại đường nối.')
        elif not replacements:
            message = 'Đã sửa thứ tự lớp để hai tay hiện phía trước thân áo, giữ nguyên toàn bộ ảnh bộ phận. Không sinh ảnh AI mới.'
        result = {'operation': 'create', 'presetId': new_id, 'turnId': turn_id, 'name': name,
                  'message': message, 'status': status, 'createdAt': created, 'preset': preset,
                  'parts': exported, 'landmarks': landmarks,
                  'report': report, 'image': image_path}
        write_json(root / '_internal/chat' / turn_id / 'result.json', result)
        restore_custom(root)
        write_json(root / 'report.json', report)
        if job_path.exists():
            conversation_path = root.parent / 'chat.json'
            conversation = read_json(conversation_path) if conversation_path.exists() else {'messages': []}
            conversation['messages'].append({'id': 'assistant-' + turn_id, 'role': 'assistant',
                                             'text': message, 'createdAt': created, 'status': status,
                                             'turnId': turn_id, 'presetId': new_id, 'name': name,
                                             'image': f'/api/jobs/{root.parent.name}/files/' + image_path,
                                             'review': None, 'source': 'local_repair'})
            write_json(conversation_path, conversation)
            job = read_json(job_path)
            job.update(status=status, workKind='repair', activeTurnId=turn_id, updatedAt=created,
                       error=None, events=[{'at': created, 'message': message}])
            write_json(job_path, job)
        return result
