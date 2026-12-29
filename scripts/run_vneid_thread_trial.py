"""One controlled real run of the saved VNeID job, stopping after scene two."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import traceback
import uuid

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'storage/previews/canh-giac-cuoc-goi-gia-cong-an--a3590a200c6d4b72b1b0dcb2ce61929b'


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')


def copy_audio_parts(target):
    from backend.narration import character_voices, phase_voice, dialogue_turns, tts_config, _graphic_cues
    from scene_design import phase_layers
    output = target / 'previews/after'
    script = json.loads((output / 'kich_ban.json').read_text(encoding='utf-8'))
    context = json.loads((output / 'render_config.json').read_text(encoding='utf-8'))
    if voices := context.get('preset', {}).get('character_voices'):
        script['character_voices'] = dict(voices)
    voices = character_voices(script)
    categories = {asset['id']: asset['category'] for asset in script['assets']}
    keys = set()
    for phase in script['phases']:
        text = phase.get('voiceover')
        if not text:
            continue
        cues = [event['cue'] for event in phase.get('illustration_events', []) if event['operation'] != 'hide']
        if context.get('visual_design_rules'):
            targets = {aid for layer in phase_layers(script, phase) if layer['render_mode'] == 'code'
                       for aid in layer['asset_ids'] if categories[aid] != 'character'}
            cues.extend(_graphic_cues(phase, targets))
        default = phase_voice(phase, voices)
        for start, end, voice in dialogue_turns(text, voices, default) or [(0, len(text), default)]:
            boundaries = [start, *sorted({text.index(cue) for cue in cues if start < text.index(cue) < end}), end]
            for left, right in zip(boundaries, boundaries[1:]):
                piece = text[left:right]
                if piece.strip():
                    identity = {'text': piece, **tts_config(voice)}
                    keys.add(hashlib.sha256(json.dumps(identity, ensure_ascii=False, sort_keys=True).encode()).hexdigest())
    for key in keys:
        for suffix in ('.wav', '.json'):
            source = ROOT / 'storage/audio_cache' / (key + suffix)
            if not source.is_file():
                raise RuntimeError('Missing original audio part ' + key)
            shutil.copy2(source, target / 'audio_cache' / source.name)
    write(target / 'audio_parts.json', sorted(keys))


def prepare(target):
    __import__('plant_kurzge')  # Load .env before checking the CLI identity.
    from backend.codex_cli import identity
    from character_library import kit_path, library_root
    from character_media import TEMPLATES
    if identity()['model'] != 'gpt-6-sol' or identity()['effort'] != 'medium':
        raise RuntimeError('The trial must keep the original gpt-6-sol / medium configuration.')
    target.mkdir(parents=True, exist_ok=False)
    shutil.copytree(SOURCE, target / 'before')
    output = target / 'previews/after'
    output.mkdir(parents=True)
    for name in ('kich_ban.json', 'render_config.json', 'input.txt'):
        shutil.copy2(SOURCE / name, output / name)
    shutil.copytree(SOURCE / 'assets/audio', output / 'assets/audio')
    shutil.copytree(SOURCE / 'assets/audio', target / 'audio_cache')
    kits = []
    script = json.loads((SOURCE / 'kich_ban.json').read_text(encoding='utf-8'))
    for asset in script['assets']:
        if not asset.get('kit_id'):
            continue
        source = kit_path(library_root(TEMPLATES), asset['kit_id'], ROOT / 'storage/character_kit_requests')
        destination = target / 'templates/character_kits' / source.name
        shutil.copytree(source, destination)
        kits.append({'asset_id': asset['id'], 'kit_id': asset['kit_id'], 'source': str(source),
                     'presets_sha256': hashlib.sha256((source / 'kit/character_presets.json').read_bytes()).hexdigest()})
    manifest = {'source': str(SOURCE), 'created_at': datetime.now(timezone.utc).isoformat(),
                'identity': identity(), 'stop_after_phase': 2, 'job_id': uuid.uuid4().hex,
                'script_reused': True, 'audio_reused': True, 'pose_library_reused': True,
                'pose_library_isolated_copy': True, 'mouth_layout_cache_reused': False,
                'animation_cache_reused': False, 'background_image_cache_reused': False,
                'kits': kits,
                'script_sha256': hashlib.sha256((SOURCE / 'kich_ban.json').read_bytes()).hexdigest(),
                'render_config_sha256': hashlib.sha256((SOURCE / 'render_config.json').read_bytes()).hexdigest(),
                'comparison_scope': 'Animation/review and mouth-layout calls actually executed in both runs; not total cold-job savings.'}
    baseline = json.loads((target / 'before/token_usage.json').read_text(encoding='utf-8'))
    manifest['token_budget'] = sum(row.get('total_tokens', 0) for stage in baseline.values()
                                   for phase, row in stage.get('phases', {}).items() if phase in ('1', '2'))
    manifest['token_budget_scope'] = 'All trial input+output, including cached, capped at baseline phase-attributed scenes 1-2.'
    write(target / 'manifest.json', manifest)
    copy_audio_parts(target)
    # Preserve metadata-only evidence from the two old job threads before log rotation.
    log = Path.home() / '.codex/logs_2.sqlite'
    old = []
    if log.is_file():
        db = sqlite3.connect(log.as_uri() + '?mode=ro', uri=True)
        try:
            for row in db.execute(
                    "SELECT id,ts,thread_id,target,feedback_log_body FROM logs WHERE thread_id IN (?,?) "
                    "AND target IN ('codex_core::session::turn','codex_core::session::handlers',"
                    "'codex_core::history_item_count') ORDER BY id",
                    ('01a2bd01-6acd-7862-81a8-b7d42bc6523b', '01a2bd01-72f4-7591-9e83-638a50a232c9')):
                old.append(dict(zip(('id', 'ts', 'thread_id', 'target', 'metadata'), row)))
        finally:
            db.close()
    write(target / 'before_sampling_metadata.json', old)
    print(json.dumps(manifest, ensure_ascii=True), flush=True)


class StopAfterTwo(Exception):
    pass


class TrialStopped(BaseException):
    """Escape pipeline retry handlers after an actual failed model request."""
    pass


def run(target):
    manifest = json.loads((target / 'manifest.json').read_text(encoding='utf-8'))
    marker = target / 'run_started.json'
    with marker.open('x', encoding='utf-8') as stream:
        json.dump({'started_at': datetime.now(timezone.utc).isoformat()}, stream)
    os.environ['VIDEO_AI_BACKEND'] = 'codex-cli'
    os.environ['CODEX_MODEL'] = manifest['identity']['model']
    os.environ['CODEX_REASONING_EFFORT'] = manifest['identity']['effort']
    os.environ['VIDEO_TEMPLATES_DIR'] = str(target / 'templates')
    os.environ['VIDEO_USAGE_JOB'] = manifest['job_id']
    os.environ['VIDEO_USAGE_ATTEMPT'] = '1'
    os.environ['VIDEO_USAGE_EVENTS'] = ''
    from backend.video_tools import configure_video_tools
    configure_video_tools(os.environ, ROOT / 'storage')
    import plant_kurzge as planner
    from backend.codex_cli import start_session
    from token_usage import collect_usage, finish_interrupted_calls
    from generate_kurzge import build_preview, write_index
    output = target / 'previews/after'
    script = json.loads((output / 'kich_ban.json').read_text(encoding='utf-8'))
    context = json.loads((output / 'render_config.json').read_text(encoding='utf-8'))
    session = None
    status = {'status': 'failed', 'completed_phases': 0}

    def emit(**event):
        with (target / 'events.jsonl').open('a', encoding='utf-8') as stream:
            stream.write(json.dumps(event, ensure_ascii=True) + '\n')
        if event.get('stage'):
            print(json.dumps(event, ensure_ascii=True), flush=True)

    def progress(stage, completed, total):
        emit(stage=stage, completed=completed, total=total)
        if stage == 'phases':
            status['completed_phases'] = completed
            if completed == 2:
                raise StopAfterTwo()

    def guarded_request(*args, **kwargs):
        try:
            return planner.request_text(*args, **kwargs)
        except Exception as error:
            raise TrialStopped('Failed model request; trial stopped without retry: ' + str(error)) from error

    try:
        with collect_usage(output, 'animation', emit, phase_ids=[p['id'] for p in script['phases']]):
            session = start_session({'operation': 'VNeID controlled trial'}, metrics=target / 'codex_usage.json')
            session.token_budget = manifest['token_budget']
            session.stop_on_error = True
            os.environ['VIDEO_CODEX_WORKSPACE'] = str(session.root)
            try:
                build_preview(script, output, guarded_request, style_context=context,
                              on_progress=progress, resume=False)
            except StopAfterTwo:
                current = json.loads((output / 'kich_ban.json').read_text(encoding='utf-8'))
                fingerprint = json.loads((output / 'assets.meta.json').read_text(encoding='utf-8'))['fingerprint']
                write_index({**current, 'phases': current['phases'][:2]}, output, fingerprint)
                status['status'] = 'stopped_after_phase_2'
            finally:
                if session is not None:
                    shutil.copytree(session.root, target / 'task_workspace', dirs_exist_ok=True)
                    session.close()
    except (Exception, TrialStopped) as error:
        status.update(error=str(error), error_type=type(error).__name__)
        if session is not None and session.budget_exceeded.is_set():
            status['status'] = 'stopped_usage_budget'
        traceback.print_exc()
    finally:
        finish_interrupted_calls(output)
        status['finished_at'] = datetime.now(timezone.utc).isoformat()
        write(target / 'run_result.json', status)
        print(json.dumps(status, ensure_ascii=True), flush=True)
    return 0 if status['status'] == 'stopped_after_phase_2' else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('prepare', 'run'))
    parser.add_argument('directory', type=Path)
    args = parser.parse_args()
    target = args.directory.resolve()
    if not target.is_relative_to(ROOT / 'storage'):
        parser.error('Keep the trial under workspace storage.')
    if args.action == 'prepare':
        prepare(target)
        return 0
    return run(target)


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    raise SystemExit(main())
