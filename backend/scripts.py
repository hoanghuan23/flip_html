"""Screenplay projection for the Studio UI (the agent writes kich_ban.json itself)."""
import re

from pydantic import ValidationError

from .models import Scene

MENTION = re.compile(r'@image_([1-9][0-9]*)\b')


def project_script(script):
    """Validate UI compatibility, then extract without altering the AI source."""
    title = script.get('title')
    if not isinstance(title, str) or not title.strip() or len(title) > 160:
        raise ValueError('Tiêu đề kịch bản phải có nội dung và tối đa 160 ký tự.')
    phases = script['phases']
    if not 1 <= len(phases) <= 100:
        raise ValueError('Giao diện hỗ trợ từ 1 đến 100 cảnh.')
    scenes = []
    for phase in phases:
        scene = {'id': str(phase['id']), 'name': phase.get('name'),
                 'narration': phase.get('narration'), 'description': phase.get('description'),
                 'duration': phase['duration']}
        # Preserve upload membership even when AI descriptions omit @image_N.
        # The source is phase-local; never infer it from the whole screenplay.
        visual = (phase.get('source') or {}).get('animation', phase.get('description', ''))
        numbers = {int(match[1]) for match in MENTION.finditer(visual)}
        numbers.update(event['number'] for event in phase.get('illustration_events', [])
                       if event.get('operation') != 'hide')
        if phase.get('background_image') is not None:
            numbers.add(phase['background_image'])
        scene['illustrationNumbers'] = sorted(numbers)
        if 'voiceover' in phase:
            scene['voiceover'] = phase['voiceover']
        for field in ('annotations', 'duration_status'):
            if field in phase:
                scene[field] = phase[field]
        try:
            Scene.model_validate(scene)
        except ValidationError as error:
            details = '; '.join(f"{e['loc'][0]}: {e['msg']}" for e in error.errors())
            raise ValueError(f"Phase {phase['id']} không phù hợp giao diện: {details}") from error
        scenes.append(scene)
    if sum(scene['duration'] for scene in scenes) > 1800:
        raise ValueError('Giao diện hỗ trợ tổng thời lượng tối đa 30 phút.')
    result = {'title': title, 'scenes': scenes}
    for field in ('input_type', 'research', 'warnings'):
        if field in script:
            result[field] = script[field]
    return result


def validate_for_ui(script):
    try:
        project_script(script)
        return []
    except ValueError as error:
        return [str(error)]
