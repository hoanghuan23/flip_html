"""Fill missing part highlights from actual spoken names, before cue-aligned TTS."""
import re


def unique_cue(text, start, end):
    """Extend an occurrence to the right, then left, without changing speech."""
    def candidate(stop):
        for begin in [start, *([start-1] if start and text[start-1].isspace() else [])]:
            value = text[begin:stop].rstrip()
            if len(value) <= 500 and text.find(value) == text.rfind(value):
                return value
        return None
    result = candidate(end)
    if result:
        return result
    for match in re.finditer(r'\S+\s*', text[end:]):
        stop = end + match.end()
        if stop - start > 500:
            break
        result = candidate(stop)
        if result:
            return result
    for match in reversed(list(re.finditer(r'\S+', text[:start]))):
        value = text[match.start():end]
        if len(value) > 500:
            break
        if text.find(value) == text.rfind(value):
            return value
    return None


def ensure_highlights(script):
    """Use model labels/aliases only; never guess a part from its description."""
    subjects = [{'id': 'ASSEMBLY', 'label': script['assembly']['name']}, *script['assembly']['parts']]
    for phase in script['phases']:
        speech = phase.get('voiceover', '')
        if not speech or phase.get('audio'):
            continue
        candidates = []
        for part in subjects:
            for term in {part['label'], *part.get('speech_names', [])}:
                for match in re.finditer(r'(?<!\w)' + re.escape(term) + r'(?!\w)', speech, re.IGNORECASE):
                    candidates.append((match.start(), match.end(), part))
        # The longest name owns a textual span, so a child "trục rotor" does
        # not also activate the parent "rotor" for the same words.
        chosen = []
        for start, end, part in sorted(candidates, key=lambda c: (-(c[1]-c[0]), c[0])):
            if not any(start < b and end > a for a, b, _ in chosen):
                chosen.append((start, end, part))
        for start, end, part in sorted(chosen):
            def covers_mention(action):
                if action['type'] != 'highlight' or action['target'] != part['id'] or not action.get('cue'):
                    return False
                cue = action['cue']
                if 'cue_offset' in action:
                    return speech.find(cue) + action['cue_offset'] == start
                # A cue may be extended across later repetitions to become
                # unique. It still represents only its FIRST spoken mention.
                positions = [m.start() for term in {part['label'], *part.get('speech_names', [])}
                             for m in re.finditer(r'(?<!\w)' + re.escape(term) + r'(?!\w)', cue, re.IGNORECASE)]
                return bool(positions) and speech.find(cue) + min(positions) == start
            if any(covers_mention(a) for a in phase['actions']):
                continue
            cue = unique_cue(speech, start, end)
            if cue is None:
                continue
            if len(phase['actions']) >= 100:
                raise ValueError('Quá nhiều highlight; rút gọn số bộ phận/câu giải thích trong cảnh.')
            estimated = phase['duration'] * start / max(1, len(speech))
            finish = min(phase['duration'], estimated + max(.4, phase['duration'] * (end-start) / len(speech)))
            if finish <= estimated:
                continue
            phase['actions'].append({'type': 'highlight', 'target': part['id'], 'start': estimated,
                'end': finish, 'from': 1, 'to': 1, 'easing': 'smooth', 'cue': cue,
                'cue_offset': start - speech.index(cue), 'label': part['label']})
        # Coalesce overlapping requests on the same part without dropping cues.
        for target in {a['target'] for a in phase['actions'] if a['type'] == 'highlight'}:
            actions = sorted((a for a in phase['actions'] if a['type'] == 'highlight' and a['target'] == target),
                             key=lambda a: a['start'])
            for left, right in zip(actions, actions[1:]):
                if left['start'] == right['start']:
                    # Identical cue/target needs a single action.
                    if (left.get('cue'),left.get('cue_offset',0)) == (right.get('cue'),right.get('cue_offset',0)):
                        phase['actions'].remove(left)
                elif left['end'] > right['start']:
                    left['end'] = right['start']
