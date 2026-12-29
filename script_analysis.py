"""Text-only screenplay parsing, review metadata and provisional timing."""
import math
import os
import re
from urllib.parse import urlsplit
from script_brief import parse_script_brief


class InputRejectedError(ValueError):
    """The user needs to supply or clarify content, rather than retry an API."""


class DetailedLayoutError(InputRejectedError):
    """Scene headings exist, but the visual or speech boundaries are incomplete."""


PHASE_HEADER = re.compile(
    r'(?im)^[ \t]*(?:(?P<level>#{1,6})[ \t]+)?(?:[-+*][ \t]+)?(?:\*\*)?'
    r'(?:phase|cảnh|phần)[ \t]+(?:\d+|[ivxlcdm]+)\b'
    r'(?!(?:[.,]\d+)?[^\S\r\n]*[%％‰‱])[^\r\n]*')  # E.g. “Phần 10%” describes a chart value.
DOCUMENT_REQUIREMENTS_HEADER = re.compile(
    r'(?im)^[ \t]*(?:(?P<level>#{1,6})[ \t]+)?(?:[-+*][ \t]+)?(?:\*\*)?'
    r'(?:(?:yêu cầu|ghi chú|chỉ dẫn|lưu ý)[ \t]+'
    r'(?:(?:dựng|tạo|thiết kế)[ \t]+)?'
    r'(?:animation|hoạt ảnh|hoạt hình|video|hình ảnh|đồ họa|âm thanh|camera|dựng cảnh|'
    r'kỹ thuật|sản xuất|hậu kỳ|chung)'
    r'(?:[ \t]+(?:chung|tổng thể|toàn video))?|'
    r'(?:animation|rendering|production|audio|visual)[ \t]+(?:requirements|instructions|notes))'
    r'(?:\*\*)?[ \t]*(?:[:：](?:\*\*)?[^\r\n]*|#*[ \t]*\r?$)')


def _section_labels(*labels):
    """Allow aliases and compound headings within the same section category."""
    alias = '(?:' + '|'.join(
        r'[ \t]+'.join(re.escape(word) for word in label.split()) for label in labels
    ) + ')'
    return alias + r'(?:[ \t]*[/\-–—][ \t]*' + alias + r')*'


SECTION = re.compile(
    r'(?im)^[ \t]*(?:#{1,6}[ \t]+)?(?:[-+*][ \t]+)?(?:\*\*)?'
    r'(?:(?P<animation>' + _section_labels('hoạt ảnh', 'diễn biến', 'mô tả', 'hình ảnh',
                                         'hình ảnh và chuyển động') + r')'
    r'|(?P<voiceover>' + _section_labels('audio', 'thuyết minh', 'lời thuyết minh',
                                        'lời đọc', 'lời bình', 'lời thoại', 'thoại', 'lời dẫn',
                                        'lời kể', 'voiceover', 'voice-over', 'narration', 'dialogue') + r'))'
    r'(?:\*\*)?[ \t]*[:：](?:\*\*)?[ \t]*')
IMAGE_MENTION = re.compile(r'(?i)\b(?:ảnh|hình)[ \t]+(?:\d+|này|đính kèm|tham chiếu)\b')
ILLUSTRATION_MENTION = re.compile(r'@image_([1-9][0-9]*)\b')
IMAGE_WARNING = 'Chỉ dẫn ảnh chưa được thực hiện: hệ thống chỉ phân tích văn bản, không nhận hoặc xem ảnh input.'
UNVERIFIED_WARNING = 'Nội dung chưa được kiểm chứng bằng nguồn web; hãy kiểm tra trước khi dựng video.'


def split_document_requirements(text):
    """A standalone production heading starts a document instruction block."""
    marker = DOCUMENT_REQUIREMENTS_HEADER.search(text)
    if marker:
        return text[:marker.start()].rstrip(), text[marker.start():].strip()
    return text, ''


def trailing_document_requirements(text, *, phase_level=0):
    """Find a production block following the last scene/audio section."""
    last_section = max((marker.start() for marker in SECTION.finditer(text)), default=-1)
    return next((marker for marker in DOCUMENT_REQUIREMENTS_HEADER.finditer(text)
                 if marker.start() > last_section and (not marker.group('level') or not phase_level
                     or len(marker.group('level')) <= phase_level)), None)


def document_footer(text):
    brief = parse_script_brief(text)
    if brief.adaptation:
        return brief.instructions
    header = list(PHASE_HEADER.finditer(text))
    if header:
        level = len(header[-1].group('level') or '')
        text = text[header[-1].end():]
    else:
        level = 0
    marker = trailing_document_requirements(text, phase_level=level)
    return text[marker.start():].strip() if marker else ''


def separate_voiceover_requirements(script, *, repair_timing=False):
    """Recover explicit production notes that leaked into older or AI-written speech."""
    notes = script.get('production_notes', '')
    if not isinstance(notes, str):
        notes = ''
    for phase in script.get('phases', []):
        speech = phase.get('voiceover')
        if not isinstance(speech, str):
            continue
        spoken, requirements = split_document_requirements(speech)
        if not requirements:
            continue
        measured = bool(phase.get('audio'))
        phase.pop('audio', None)
        phase['voiceover'] = spoken
        source = phase.get('source')
        if isinstance(source, dict):
            for key in ('voiceover', 'block'):
                value = source.get(key)
                if isinstance(value, str) and value.rstrip().endswith(requirements):
                    source[key] = value.rstrip()[:-len(requirements)].rstrip()
        if requirements not in notes:
            notes = '\n\n'.join(filter(None, (notes, requirements)))
        normalize_cues({'phases': [phase]})
        # Legacy analysis may have expanded the phase solely to fit the leaked
        # speech estimate. Restore the visual timeline before measuring clean TTS.
        duration = phase.get('duration')
        if (repair_timing and not measured and phase.get('duration_status') == 'estimated'
                and isinstance(duration, (int, float))
                and math.isclose(duration, math.ceil(speech_seconds(speech) * 100) / 100, abs_tol=.01)):
            visual = visual_end(phase)
            phase['duration'] = math.ceil(max(speech_seconds(spoken), visual, reading_seconds(phase), .1) * 100) / 100
            script['total_duration'] = round(math.fsum(p['duration'] for p in script['phases']), 2)
    if notes:
        script['production_notes'] = notes
    if isinstance(script.get('voiceoverText'), str):
        script['voiceoverText'], _ = split_document_requirements(script['voiceoverText'])


def parse_detailed(text, *, include_visual_evidence=False):
    """Recognized headings lock phase boundaries before any model call."""
    text = parse_script_brief(text).scene_text
    headers = list(PHASE_HEADER.finditer(text))
    if not headers:
        return []
    phases = []
    for index, header in enumerate(headers):
        end = headers[index + 1].start() if index + 1 < len(headers) else len(text)
        body = text[header.end():end]
        markers = list(SECTION.finditer(body))
        requirements = list(DOCUMENT_REQUIREMENTS_HEADER.finditer(body))
        # A trailing document-level footer is outside the scene. A production
        # heading inside the scene still ends the preceding speech section.
        level = len(header.group('level') or '')
        footer = trailing_document_requirements(body, phase_level=level)
        if footer:
            end = header.end() + footer.start()
            body = body[:footer.start()]
            requirements = [m for m in requirements if m.start() < footer.start()]
        markers = sorted([*markers, *requirements], key=lambda marker: marker.start())
        sections = {}
        visual_notes = []
        for j, marker in enumerate(markers):
            section_end = markers[j + 1].start() if j + 1 < len(markers) else len(body)
            if marker.re is DOCUMENT_REQUIREMENTS_HEADER:
                visual_notes.append(body[marker.start():section_end].strip())
                continue
            key = 'animation' if marker.group('animation') is not None else 'voiceover'
            if key in sections:
                raise DetailedLayoutError(f'Phase {index + 1}: có nhiều phần {key}, hãy làm rõ ranh giới.')
            sections[key] = body[marker.end():section_end].strip()
        explicit_visual = sections.get('animation', '')
        # A scene may describe its visuals directly under the heading, with
        # or without a separate animation label. Let the AI assess its content.
        visual_prefix = body[:markers[0].start() if markers else len(body)].strip()
        if visual_prefix or visual_notes:
            sections['animation'] = '\n'.join(filter(None, (visual_prefix, sections.get('animation'), *visual_notes)))
        if not sections.get('animation'):
            raise DetailedLayoutError(f'Phase {index + 1}: chưa có nội dung mô tả hình ảnh hoặc diễn biến của cảnh.')
        sections.setdefault('voiceover', '')
        heading = re.sub(r'^[ \t]*(?:#{1,6}[ \t]+)?(?:[-+*][ \t]+)?', '', header[0])
        heading = heading.replace('**', '').strip()
        title = re.sub(r'(?i)^(?:phase|cảnh|phần)\s+(?:\d+|[ivxlcdm]+)\b[ \t]*[:：.\-–—]?[ \t]*', '', heading).strip()
        source = {**sections, 'name': title, 'heading': heading, 'block': text[header.start():end]}
        if include_visual_evidence:
            source['explicit_visual'] = explicit_visual
        phases.append(source)
    if len(phases) > 100:
        raise InputRejectedError('Kịch bản có hơn 100 phase. Hãy rút gọn trước khi tạo.')
    return phases


def speech_seconds(text):
    try:
        rate = float(os.getenv('SCRIPT_SPEECH_UNITS_PER_MINUTE', '210'))
    except ValueError as error:
        raise ValueError('SCRIPT_SPEECH_UNITS_PER_MINUTE phải là số dương hữu hạn.') from error
    if not math.isfinite(rate) or rate <= 0:
        raise ValueError('SCRIPT_SPEECH_UNITS_PER_MINUTE phải là số dương hữu hạn.')
    return (len(text.split()) * 60 / rate + len(re.findall(r'[,;:]', text)) * .15
            + len(re.findall(r'[.!?…]+|\n+', text)) * .3)


def check_source_limits(sources):
    for index, source in enumerate(sources, 1):
        if len(source['name']) > 160:
            raise InputRejectedError(f'Phase {index}: tên dài hơn 160 ký tự. Hãy rút gọn tên phase.')
        if len(source['voiceover']) > 10000 or speech_seconds(source['voiceover']) > 120:
            raise InputRejectedError(f'Phase {index}: audio vượt giới hạn 10.000 ký tự hoặc 120 giây ước tính. Hãy sửa phase; hệ thống không tự chia hoặc cắt lời đọc.')
    if sum(speech_seconds(s['voiceover']) for s in sources) > 1800:
        raise InputRejectedError('Tổng audio ước tính vượt 30 phút. Hãy rút gọn kịch bản.')


def safe_source_url(value):
    if not isinstance(value, str):
        return False
    try:
        url = urlsplit(value)
        return url.scheme in ('http', 'https') and bool(url.hostname) and not url.username and not url.password
    except ValueError:
        return False


def review_errors(script, *, require_voiceover=False, text_issues=None):
    """Optional metadata stays readable in legacy JSON; new metadata is checked."""
    errors = []
    kind = script.get('input_type')
    if kind is not None and kind not in ('general_script', 'visual_script', 'topic', 'detailed_script', 'legacy'):
        errors.append('input_type không hợp lệ.')
    warnings = script.get('warnings', [])
    if not isinstance(warnings, list) or any(not isinstance(w, str) or not w.strip() for w in warnings):
        errors.append('warnings phải là danh sách chuỗi có nội dung.')
    if 'production_notes' in script and not isinstance(script['production_notes'], str):
        errors.append('production_notes phải là chuỗi chỉ dẫn dựng video.')
    research = script.get('research')
    if research is not None:
        if not isinstance(research, dict) or research.get('status') not in ('sources_reported', 'unverified', 'not_required'):
            errors.append('research.status không hợp lệ.')
        else:
            sources = research.get('sources')
            if not isinstance(sources, list):
                errors.append('research.sources phải là danh sách.')
            else:
                for source in sources:
                    if (not isinstance(source, dict) or not isinstance(source.get('title'), str)
                            or not source['title'].strip() or not safe_source_url(source.get('url'))
                            or not isinstance(source.get('claims'), list) or not source['claims']
                            or any(not isinstance(c, str) or not c.strip() for c in source['claims'])):
                        errors.append('Nguồn cần title, URL HTTP/HTTPS và claims có nội dung.')
                if research['status'] == 'sources_reported' and not sources:
                    errors.append('sources_reported cần ít nhất một nguồn.')
                if research['status'] != 'sources_reported' and sources:
                    errors.append('Nguồn web chỉ được lưu với trạng thái sources_reported.')
    assets = script.get('assets', [])
    asset_ids = {a['id'] for a in assets if isinstance(a, dict) and isinstance(a.get('id'), str)} if isinstance(assets, list) else set()
    for index, phase in enumerate(script.get('phases', []) if isinstance(script.get('phases'), list) else [], 1):
        if not isinstance(phase, dict):
            continue
        if require_voiceover or kind in ('general_script', 'visual_script', 'topic', 'detailed_script'):
            speech = phase.get('voiceover')
            needs_speech = require_voiceover or kind in ('general_script', 'topic')
            if (not isinstance(speech, str) or len(speech) > 10000
                    or (needs_speech and not speech.strip())):
                requirement = ('cần voiceover có nội dung' if needs_speech
                               else 'voiceover phải là chuỗi (có thể rỗng)')
                errors.append(f'Phase {index}: {requirement}, tối đa 10.000 ký tự.')
            if 'annotations' not in phase:
                errors.append(f'Phase {index}: cần annotations (có thể rỗng).')
            if phase.get('duration_status') != 'estimated':
                errors.append(f'Phase {index}: duration_status phải là estimated.')
        elif 'duration_status' in phase and phase['duration_status'] != 'estimated':
            errors.append(f'Phase {index}: duration_status không hợp lệ.')
        notes = phase.get('annotations', [])
        if not isinstance(notes, list):
            errors.append(f'Phase {index}: annotations phải là danh sách.')
            continue
        actions = phase.get('actions', [])
        for note_index, note in enumerate(notes):
            if not isinstance(note, dict):
                errors.append(f'Phase {index}: chú giải phải là object.')
                continue
            if not isinstance(note.get('text'), str) or not note['text'].strip() or len(note['text']) > 200:
                errors.append(f'Phase {index}: chú giải cần text ngắn, tối đa 200 ký tự.')
                if text_issues is not None:
                    text_issues.append((index, 'annotations', note_index))
            if not isinstance(note.get('target'), str) or note['target'] not in asset_ids:
                errors.append(f'Phase {index}: target chú giải không tồn tại.')
            action = note.get('action_index')
            if action is not None and (type(action) is not int or not isinstance(actions, list) or not 0 <= action < len(actions)):
                errors.append(f'Phase {index}: action_index chú giải không tồn tại (đếm từ 0).')
            cue = note.get('cue')
            speech = phase.get('voiceover')
            if cue is not None and (not isinstance(cue, str) or not cue.strip() or not isinstance(speech, str) or cue not in speech):
                errors.append(f'Phase {index}: cue phải có nguyên văn trong voiceover của phase.')
    if kind is not None:
        phases = script.get('phases')
        for container in [script, *(p for p in phases if isinstance(p, dict))] if isinstance(phases, list) else [script]:
            if any(k in container for k in ('image_refs', 'referenceImages', 'reference_images', 'references')):
                errors.append('Kịch bản mới chỉ nhận văn bản, không khai báo tham chiếu ảnh input.')
    return errors


def normalize_annotation_actions(script):
    """Drop invalid optional action links without guessing a replacement."""
    for phase in script['phases']:
        notes = phase.get('annotations', [])
        actions = phase.get('actions')
        if not isinstance(notes, list) or not isinstance(actions, list):
            continue
        for note in notes:
            if not isinstance(note, dict):
                continue
            index = note.get('action_index')
            if index is not None and (type(index) is not int or not 0 <= index < len(actions)):
                note.pop('action_index')


def normalize_cues(script):
    """Unmatched optional speech cues fall back to the existing visual timeline."""
    for phase in script['phases']:
        speech = phase.get('voiceover')
        for key in ('annotations', 'actions'):
            items = phase.get(key, [])
            if not isinstance(items, list):
                continue
            for item in items:
                if not isinstance(item, dict) or 'cue' not in item:
                    continue
                cue = item['cue']
                if not isinstance(cue, str) or not cue.strip() or not isinstance(speech, str):
                    item.pop('cue')
                    continue
                if cue in speech:
                    continue
                # Restore source spelling when only case or whitespace differs.
                pattern = r'\s+'.join(re.escape(word) for word in cue.split())
                match = re.search(pattern, speech, re.IGNORECASE)
                if match:
                    item['cue'] = match[0]
                else:
                    item.pop('cue')


def visual_end(phase):
    """Latest valid visual boundary, including independently authored character cues."""
    ends = []
    for key in ('actions', 'character_media'):
        items = phase.get(key, [])
        if isinstance(items, list):
            for item in items:
                end = item.get('end') if isinstance(item, dict) else None
                try:
                    if type(end) in (int, float) and math.isfinite(end):
                        ends.append(end)
                except OverflowError:
                    continue  # The cue validator reports an out-of-range value.
    return max(ends, default=0)


def extend_pose_holds(phase, old_duration, duration):
    """Extend a terminal still through a longer phase without changing motion windows."""
    if duration <= old_duration:
        return
    cues = phase.get('character_media', [])
    if not isinstance(cues, list):
        return
    for cue in cues:
        if (isinstance(cue, dict) and cue.get('kind') == 'pose' and cue.get('end') == old_duration
                and not any(isinstance(other, dict) and other.get('assetId') == cue.get('assetId')
                            and type(other.get('start')) in (int, float) and other['start'] >= old_duration
                            for other in cues)):
            cue['end'] = duration


def authored_phase_seconds(phase):
    """Read an explicit start–end range from a source phase heading."""
    heading = phase.get('source', {}).get('heading', '')
    match = re.search(r'\(\s*(\d+(?:[.,]\d+)?)\s*[-–—]\s*(\d+(?:[.,]\d+)?)\s*(?:giây|s|sec(?:onds?)?)\s*\)\s*$',
                      heading, re.IGNORECASE)
    if not match:
        return 0
    start, end = (float(value.replace(',', '.')) for value in match.groups())
    return end - start if math.isfinite(start) and math.isfinite(end) and start < end else 0


def reading_seconds(phase):
    annotations = phase.get('annotations')
    if not isinstance(annotations, list):
        return 0
    words = sum(len(note['text'].split()) for note in annotations
                if isinstance(note, dict) and isinstance(note.get('text'), str))
    return words * 60 / 210 + .5 if words else 0


def normalize_timing(script):
    for phase in script['phases']:
        speech = speech_seconds(phase['voiceover'])
        # Existing action times describe the visual timeline. Never shrink it.
        visual = max(phase['duration'], visual_end(phase), authored_phase_seconds(phase))
        duration = math.ceil(max(speech, visual, reading_seconds(phase)) * 100) / 100
        extend_pose_holds(phase, phase['duration'], duration)
        phase['duration'] = duration
        phase['duration_status'] = 'estimated'
    script['total_duration'] = round(math.fsum(p['duration'] for p in script['phases']), 2)


def limit_errors(script):
    errors = []
    if len(script['phases']) > 100:
        errors.append('Kịch bản hỗ trợ tối đa 100 phase.')
    for index, phase in enumerate(script['phases'], 1):
        if phase['duration'] > 120:
            errors.append(f'Phase {index}: thời lượng ước tính vượt 120 giây. Hãy rút gọn nội dung; không tự chia phase chi tiết.')
    if script['total_duration'] > 1800:
        errors.append('Tổng thời lượng vượt 30 phút.')
    return errors


def split_input(text):
    if parse_script_brief(text).adaptation:
        return text, ''
    sections = list(SECTION.finditer(text))
    if not any(m.group('voiceover') for m in sections):
        return text, ''
    matches = sorted([*sections, *DOCUMENT_REQUIREMENTS_HEADER.finditer(text)],
                     key=lambda marker: marker.start())
    visual = [text[:matches[0].start()].strip()]
    voices = []
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        if match.re is DOCUMENT_REQUIREMENTS_HEADER:
            visual.append(text[match.start():end].strip())
            continue
        section = text[match.end():end].strip()
        if match.group('voiceover'):
            if len(section) >= 2 and (section[0], section[-1]) in [('"', '"'), ('“', '”')]:
                section = section[1:-1]
            if section.strip():
                voices.append(section)
        else:
            visual.append(section)
    return '\n\n'.join(s for s in visual if s), '\n\n'.join(voices)


def split_visual_source(text):
    """Separate explicit narration while preserving each scene's visual prefix."""
    brief = parse_script_brief(text)
    if brief.adaptation:
        text = brief.instructions
    boundaries = sorted({0, len(text), *(heading.start() for heading in PHASE_HEADER.finditer(text))})
    parts = [split_input(text[start:end]) for start, end in zip(boundaries, boundaries[1:])]
    return ('\n\n'.join(visual for visual, _ in parts if visual),
            '\n\n'.join(voice for _, voice in parts if voice))


def attach_voiceover(script, original):
    """AI selects boundaries; the source characters are copied, never regenerated."""
    cursor = 0
    for phase in script['phases']:
        piece = phase.get('voiceover')
        if not isinstance(piece, str) or not piece.strip():
            raise ValueError('Mỗi cảnh cần voiceover là một đoạn liên tiếp từ lời đọc gốc.')
        if len(piece) > 1000:
            raise ValueError('Hãy chia lời đọc thành các cảnh, mỗi voiceover tối đa 1000 ký tự.')
        words = re.findall(r'\S+', piece)
        pattern = r'\s*' + r'\s+'.join(re.escape(w) for w in words)
        match = re.match(pattern, original[cursor:])
        if not match or (cursor + match.end() < len(original) and not original[cursor + match.end()].isspace()):
            raise ValueError('voiceover phải giữ nguyên toàn bộ lời đọc theo đúng thứ tự, không viết lại.')
        phase['voiceover'] = original[cursor:cursor + match.end()]
        cursor += match.end()
    if original[cursor:].strip():
        raise ValueError('Kịch bản bỏ sót phần cuối lời thuyết minh.')
    script['phases'][-1]['voiceover'] += original[cursor:]
    script['voiceoverText'] = original


def requested_labels(text):
    return re.findall(r'(?i)(?:dòng chữ|nhãn|chú thích)\s*[:：]?\s*(?:\*\*)?["“]([^"”]+)["”]', text)


def preserve_source_labels(phase, animation):
    """Copy explicit display instructions into the already matched source phase."""
    description = phase.get('description')
    if not isinstance(description, str) or not description.strip():
        return  # Leave missing/invalid descriptions to the regular repair checks.
    for paragraph in re.split(r'\n[ \t]*\n', animation):
        if any(label not in description for label in requested_labels(paragraph)):
            # Keep source placement, timing and motion together with the exact label.
            description += '\n\n' + paragraph.strip()
    phase['description'] = description
