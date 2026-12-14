"""Regenerate video actor layers with scene ownership, preserving older outputs.

Example: python -m experiments.character_kit_lab.regenerate_scene_media \
    storage/previews/JOB_ID --cue 1:0 --cue 1:1 --cue 4:1
"""
import argparse
import json
from pathlib import Path
import uuid

from backend.jobs import ROOT
from character_media import _generate_locked, composition_for_cue, kit_lock
from experiments.character_kit_lab.pipeline import write_json
from token_usage import collect_usage


def regenerate(output, cues=(), *, attempts=2, motion_references=None, instructions=None, emit=print):
    output = Path(output).resolve()
    storage = output.parent.parent
    script = json.loads((output / 'kich_ban.json').read_text(encoding='utf-8'))
    context = json.loads((output / 'render_config.json').read_text(encoding='utf-8'))
    assets = {asset['id']: asset for asset in script['assets']}
    selected = set(cues)
    available = {f'{phase["id"]}:{index}' for phase in script['phases']
                 for index, _ in enumerate(phase.get('character_media', []))}
    if selected - available:
        raise ValueError('Unknown phase:cue: ' + ', '.join(sorted(selected - available)))
    report_path = output / 'media_regeneration' / (uuid.uuid4().hex + '.json')
    report = {'cues': [], 'complete': False}
    write_json(report_path, report)
    with collect_usage(output, 'images', lambda **event: None):
        from character_composition import prepare_composition
        script = prepare_composition(script, output)
        assets = {asset['id']: asset for asset in script['assets']}
        for phase in script['phases']:
            for index, original in enumerate(phase.get('character_media', [])):
                composition = composition_for_cue(script, phase, original)
                key = f'{phase["id"]}:{index}'
                if selected and key not in selected:
                    continue
                cue = {**original, **({'composition': composition} if composition else {})}
                if key in (motion_references or {}):
                    cue['motionReferenceId'] = motion_references[key]
                if key in (instructions or {}):
                    cue['description'] += '\n' + instructions[key]
                asset = assets[cue['assetId']]
                row = {'cue': key, 'description': original['description'], 'attempts': []}
                report['cues'].append(row)
                write_json(report_path, report)
                for attempt in range(attempts):
                    emit(f'Phase {key}, attempt {attempt + 1}: {original["description"]}')
                    with kit_lock(storage, context['id'], asset['kit_id']):
                        entry = _generate_locked(context['id'], asset['kit_id'], cue,
                                                 storage, ROOT / 'skills/templates', emit)
                    row['attempts'].append({key: entry.get(key) for key in ('id', 'status', 'review')})
                    row['status'] = entry['status']
                    write_json(report_path, report)
                    if entry['status'] == 'review_passed':
                        break
                    review = entry.get('review', {})
                    cue['revision_notes'] = json.dumps(review, ensure_ascii=False)
                if row['status'] != 'review_passed':
                    emit(f'Needs revision: {key}: {entry.get("review", {}).get("summary", "")}')
    report['complete'] = all(row['status'] == 'review_passed' for row in report['cues'])
    write_json(report_path, report)
    emit(f'Regeneration report: {report_path}')
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('preview', type=Path)
    parser.add_argument('--cue', action='append', default=[], help='phase:zero-based-cue-index; repeatable')
    parser.add_argument('--attempts', type=int, choices=range(1, 4), default=2)
    parser.add_argument('--motion-reference', action='append', default=[], metavar='PHASE:CUE=ANIMATION_ID')
    parser.add_argument('--instruction', action='append', default=[], metavar='PHASE:CUE=TEXT')
    arguments = parser.parse_args()
    result = regenerate(arguments.preview, arguments.cue, attempts=arguments.attempts,
                        motion_references=dict(value.split('=', 1) for value in arguments.motion_reference),
                        instructions=dict(value.split('=', 1) for value in arguments.instruction),
                        emit=lambda message: print(message, flush=True))
    raise SystemExit(0 if result['complete'] else 2)
