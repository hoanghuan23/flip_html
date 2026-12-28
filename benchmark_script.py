"""Measure screenplay planning and validated previews against the configured services."""

import argparse
from collections import Counter
from contextlib import redirect_stdout
import json
import math
import os
from pathlib import Path
import statistics
import subprocess
import sys
import time
from unittest.mock import patch


TOKEN_FIELDS = ('input_tokens', 'output_tokens', 'cached_input_tokens')
METRIC_FIELDS = ('model_steps', 'tool_calls', 'image_tool_calls')
USAGE_FIELDS = (*TOKEN_FIELDS, 'fresh_input_tokens', 'total_tokens', *METRIC_FIELDS)
TIME_FIELDS = ('total_ms', 'classify_ms', 'research_ms', 'generate_ms', 'retry_ms')
RENDER_STAGES = ('images', 'character_plan', 'character_images', 'character_review', 'animation')


def token_totals(calls):
    totals = {key: sum(call[key] for call in calls) if all(call.get(key) is not None for call in calls) else None
              for key in (*TOKEN_FIELDS, *METRIC_FIELDS)}
    incoming, cached, outgoing = (totals[key] for key in ('input_tokens', 'cached_input_tokens', 'output_tokens'))
    totals['fresh_input_tokens'] = incoming - cached if incoming is not None and cached is not None else None
    totals['total_tokens'] = incoming + outgoing if incoming is not None and outgoing is not None else None
    return totals


def request_stats(calls):
    counts = Counter(call.get('outcome', 'unknown') for call in calls)
    durations = [call.get('elapsed_ms') for call in calls]
    retries = [call.get('retry') for call in calls]
    return {
        'request_count': len(calls), 'outcomes': dict(counts),
        'image_request_count': sum(call.get('request_kind') == 'image'
                                   or (call.get('endpoint_id') or '').startswith('image:') for call in calls),
        'retry_count': sum(retries) if None not in retries else None,
        'api_ms': round(sum(durations), 2) if None not in durations else None,
        **token_totals(calls),
    }


def measure(planner, capture_calls, content, suffix, validate, saved_step, *, script_path=None, style_context=None):
    observed, calls = [], []
    request_text = planner.request_text

    def timed_request(prompt, **kwargs):
        start = time.perf_counter()
        sequence = len(observed)
        result = None
        try:
            result = request_text(prompt, **kwargs)
            return result
        finally:
            event = observed[sequence] if sequence < len(observed) else {}
            calls.append({
                **event,
                'elapsed_ms': round((time.perf_counter() - start) * 1000, 2),
                'prompt_bytes': len(prompt.encode('utf-8')),
                'response_bytes': len(result.encode('utf-8')) if isinstance(result, str) else None,
                'operation': event.get('operation'), 'request_kind': 'text',
            })

    start = time.perf_counter()
    status, count, error = 'succeeded', None, None
    with capture_calls('script', observed.append), patch.object(planner, 'request_text', timed_request):
        try:
            result = planner.generate_script(content, prompt_suffix=suffix, extra_validate=validate,
                                             saved_step=saved_step, style_context=style_context)
            count = len(result['phases'])
        except planner.InputRejectedError as exc:
            status = 'rejected'
            error = str(exc)
        except (ValueError, OSError, TimeoutError) as exc:
            status = 'failed'
            error = str(exc)
    elapsed = (time.perf_counter() - start) * 1000
    # A native script task calls host tools internally rather than request_text().
    # Keep its actual usage event, including failed tasks, without counting legacy calls twice.
    measured = {call['id']: call for call in calls if call.get('id')}
    unmatched = [call for call in calls if not call.get('id')]
    calls = [measured.get(event.get('id'), {**event, 'prompt_bytes': None, 'response_bytes': None})
             for event in observed] + unmatched
    if status == 'succeeded' and script_path:
        with script_path.open('x', encoding='utf-8') as output:
            json.dump(result, output, ensure_ascii=False, indent=2, allow_nan=False)
            output.write('\n')
    classifications = [call for call in calls if call['operation'] == 'classify']
    research = [call for call in calls if call['operation'] == 'research']
    generation = [call for call in calls if call['operation'] == 'script']
    initial, retries = generation[:1], generation[1:]
    for call in calls:
        call['retry'] = bool(call.get('retry'))
    for call in retries:
        call['retry'] = True

    def elapsed_ms(stage):
        return round(sum(call['elapsed_ms'] for call in stage), 2) if stage else None

    return {
        'status': status, 'error': error, 'phase_count': count, 'total_ms': round(elapsed, 2),
        'classify_ms': elapsed_ms(classifications), 'research_ms': elapsed_ms(research),
        'generate_ms': elapsed_ms(initial), 'retry_ms': elapsed_ms(retries),
        'first_pass': status == 'succeeded' and bool(initial) and not retries
                      and not any((call.get('agent_metrics') or {}).get('semantic_repairs', 0)
                                  for call in generation),
        'script_file': script_path.name if status == 'succeeded' and script_path else None,
        'structure': {'assets': len(result['assets']),
                      'actions': sum(len(p['actions']) for p in result['phases']),
                      'character_cues': sum(len(p.get('character_media', [])) for p in result['phases'])}
                     if status == 'succeeded' else None,
        **request_stats(calls), 'requests': calls,
    }


def summary(rows):
    def distribution(values):
        values = sorted(value for value in values if value is not None)
        if not values:
            return {'count': 0, 'p50': None, 'p95': None}
        return {
            'count': len(values), 'p50': statistics.median(values),
            'p95': values[math.ceil(.95 * len(values)) - 1],
        }

    first_pass = sum(row['first_pass'] for row in rows)
    return {
        'runs': len(rows), 'statuses': dict(Counter(row['status'] for row in rows)),
        'first_pass': first_pass, 'first_pass_rate': first_pass / len(rows) if rows else None,
        'unclassified_runs': sum(row['classify_ms'] is None for row in rows),
        **{name: distribution(row[name] for row in rows)
           for name in (*TIME_FIELDS, *USAGE_FIELDS, 'request_count', 'retry_count', 'image_request_count')},
    }


def resource_reuse(output):
    """Count repeated render references to the same PNG bytes."""
    assets_path = output / 'png_assets.json'
    media_path = output / 'character_media.json'
    if assets_path.is_file():
        assets = json.loads(assets_path.read_text(encoding='utf-8'))['assets']
    else:
        partial_path = output / 'scene_reference_assets.json'
        assets = json.loads(partial_path.read_text(encoding='utf-8')) if partial_path.is_file() else []
    media = json.loads(media_path.read_text(encoding='utf-8')) if media_path.is_file() else {}
    hashes = {row['id']: row['sha256'] for row in assets if row.get('sha256')}
    pngs = [row['sha256'] for row in assets if row.get('sha256') and not row.get('role', '').startswith('kit_media')
            for _ in row.get('phase_ids', [])]
    frames = [hashes.get(frame, frame) for actor in media.values()
              for cue in actor['cues'].values() for frame in cue['frames']]
    return {name: {'references': len(refs), 'unique': len(set(refs)),
                   'reuse_rate': 1 - len(set(refs)) / len(refs) if refs else None}
            for name, refs in (('pngs', pngs), ('character_frames', frames))}


def cartoon_variant(context, variant):
    if variant == 'combined':
        return context
    omitted = ({'character_motion_rules'} if variant == 'graphics'
               else {'visual_design_rules', 'visual_planning_rules', 'visual_review_rules'})
    return {key: value for key, value in context.items() if key not in omitted}


def measure_render(planner, script_path, style, output, *, export_path=None, hyperframes_command=None,
                   visual_only=False, variant='combined'):
    """Render a saved result and record actual calls, including failed attempts."""
    from generate_kurzge import build_preview
    from render_style import load_render_style
    from token_usage import capture_calls, collect_usage

    script = json.loads(script_path.read_text(encoding='utf-8'))
    if visual_only:
        for phase in script['phases']:
            phase['voiceover'] = ''
            phase.pop('audio', None)
            phase.pop('png_speaker', None)
            for cue in phase.get('character_media', []):
                cue.pop('speech', None)
    output.mkdir(parents=True, exist_ok=True)
    calls, milestones = [], []
    start = time.perf_counter()
    status, error = 'succeeded', None

    def progress(stage, completed, total):
        milestones.append({'stage': stage, 'completed': completed, 'total': total,
                           'at_ms': round((time.perf_counter() - start) * 1000, 2)})
        print(f'{output.parent.parent.name}: {stage} {completed}/{total}', file=sys.stderr, flush=True)

    with capture_calls('animation', calls.append), collect_usage(output, 'animation', lambda **kw: None), \
            redirect_stdout(sys.stderr):
        try:
            context = cartoon_variant(load_render_style(style), variant)
            build_preview(script, output, planner.request_text, style_context=context,
                          on_progress=progress)
        except (ValueError, OSError, TimeoutError) as exc:
            status, error = 'failed', str(exc)
    elapsed = round((time.perf_counter() - start) * 1000, 2)
    reports = [json.loads(path.read_text(encoding='utf-8')) for path in sorted(output.glob('phase_*.check.json'))]
    validated = sum(report.get('passed') is True for report in reports)
    if validated != len(script['phases']) or not (output / 'index.html').is_file():
        status = 'failed'
        error = error or 'Incomplete validated preview'
    stage_wall_ms = {}
    previous, at = 'preview_setup', 0
    for event in [*milestones, {'stage': 'done', 'at_ms': elapsed}]:
        stage_wall_ms[previous] = stage_wall_ms.get(previous, 0) + event['at_ms'] - at
        previous, at = event['stage'], event['at_ms']
    export_ms = None
    if export_path and status == 'succeeded':
        from render_hyperframes import __file__ as exporter
        export_path.parent.mkdir(parents=True, exist_ok=True)
        args = ['--input', str(output), '--output', str(export_path),
                '--project-dir', str(export_path.with_name(export_path.stem + '_hyperframes'))]
        if hyperframes_command:
            args.extend(['--hyperframes-command', hyperframes_command])
        export_start = time.perf_counter()
        code = subprocess.run([sys.executable, exporter, *args], stdout=sys.stderr,
                              stderr=sys.stderr, check=False).returncode
        export_ms = round((time.perf_counter() - export_start) * 1000, 2)
        if code:
            status, error = 'failed', 'MP4 export failed'
    # Local TTS has no model-token counters. Keep it visible without making AI usage unknown.
    ai_calls = [call for call in calls if call.get('provider') != 'vieneu']
    extras = sorted({call['stage'] for call in ai_calls} - set(RENDER_STAGES))
    stages = {stage: request_stats([call for call in ai_calls if call['stage'] == stage])
              for stage in (*RENDER_STAGES, *extras)}
    stats = request_stats(ai_calls)
    return {'status': status, 'error': error, 'script_file': script_path.name,
            'output': str(output), 'preview_ms': elapsed, 'export_ms': export_ms, 'visual_only': visual_only,
            'export': str(export_path) if export_path and status == 'succeeded' else None,
            'total_ms': round(elapsed + (export_ms or 0), 2), 'milestones': milestones,
            'stage_wall_ms': {key: round(value, 2) for key, value in stage_wall_ms.items()},
            'phase_count': len(script['phases']), 'validated_phases': validated,
            'first_pass': stats['retry_count'] == 0 and status == 'succeeded'
                          if stats['retry_count'] is not None else None,
            'resource_reuse': resource_reuse(output),
            'local_tts_calls': len(calls) - len(ai_calls),
            'stages': stages, **stats, 'requests': calls}


def measure_pipeline(script, render):
    calls = script['requests'] + [call for call in render['requests'] if call.get('provider') != 'vieneu']
    return {**request_stats(calls), 'total_ms': round(script['total_ms'] + render['total_ms'], 2),
            'stages': {'script': request_stats(script['requests']), **render['stages']}}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('inputs', type=Path, nargs='+', help='UTF-8 screenplay text or saved JSON with --render-saved')
    parser.add_argument('--repo', type=Path, default=Path(__file__).resolve().parent,
                        help='Repository checkout to measure, including a baseline')
    parser.add_argument('--single-call', choices=('0', '1'),
                        help='Override the configured planning mode; otherwise retain production defaults')
    parser.add_argument('--style', help='Use this style and its renderer rules')
    parser.add_argument('--runs', type=int, default=1, help='Runs per input')
    parser.add_argument('--warm-steps', action='store_true', help='Reuse successful classify/research results')
    parser.add_argument('--scripts-dir', type=Path, help='Save successful scripts for review in an empty directory')
    parser.add_argument('--render-dir', type=Path, help='Render the first successful result per sample in a new directory')
    parser.add_argument('--render-saved', action='store_true', help='Render the input JSON files without generating scripts')
    parser.add_argument('--export-dir', type=Path, help='Export each rendered preview to a new MP4')
    parser.add_argument('--hyperframes-command', help='Use the same local HyperFrames command for every benchmark')
    parser.add_argument('--visual-only', action='store_true',
                        help='Measure graphics and export without generating narration')
    parser.add_argument('--cartoon-variant', choices=('graphics', 'character', 'combined'), default='combined',
                        help='Exercise either Cartoon change in isolation or their integrated version')
    args = parser.parse_args(argv)
    if args.runs < 1:
        parser.error('--runs must be positive')
    if args.render_saved and (not args.render_dir or args.scripts_dir):
        parser.error('--render-saved requires --render-dir and cannot use --scripts-dir')
    if args.render_dir and (not (args.scripts_dir or args.render_saved) or not args.style or args.render_dir.exists()):
        parser.error('--render-dir requires --scripts-dir or --render-saved, --style and a new directory')
    if args.export_dir and (not args.render_dir or args.export_dir.exists()):
        parser.error('--export-dir requires --render-dir and a new directory')
    if args.cartoon_variant != 'combined' and args.style != 'character-cartoon':
        parser.error('--cartoon-variant requires --style character-cartoon')
    if args.scripts_dir and args.scripts_dir.exists() and (
            not args.scripts_dir.is_dir() or any(args.scripts_dir.iterdir())):
        parser.error('--scripts-dir must be an empty directory')
    repo = args.repo.resolve()
    if not (repo / 'plant_kurzge.py').is_file():
        parser.error('--repo must contain plant_kurzge.py')
    sys.path.insert(0, str(repo))
    if args.single_call is not None:
        os.environ['SCRIPT_DETAILED_SINGLE_CALL'] = args.single_call

    import plant_kurzge as planner
    from backend.scripts import validate_for_ui
    from token_usage import capture_calls

    if not planner.configured():
        parser.error('Configure Codex CLI or the HTTP AI service first')

    def output_for(index):
        return args.render_dir / f'sample_{index:03}' / 'previews' / 'render'

    def render_case(path, index):
        return measure_render(planner, path, args.style, output_for(index),
                              export_path=args.export_dir / f'sample_{index:03}.mp4' if args.export_dir else None,
                              hyperframes_command=args.hyperframes_command, visual_only=args.visual_only,
                              variant=args.cartoon_variant)

    if args.render_saved:
        renders = [{'sample': index, **render_case(path, index)}
                   for index, path in enumerate(args.inputs, 1)]
        print(json.dumps({'style': args.style, 'model': planner.MODEL, 'renders': renders,
                          'cartoon_variant': args.cartoon_variant},
                         ensure_ascii=False, indent=2))
        return
    suffix = ''
    context = None
    kit_style = None
    if args.style:
        from render_style import load_render_style, script_planning_rules
        from character_media import bind_script, script_prompt, validate_motion_cues

        from style_capabilities import kit_enabled
        context = cartoon_variant(load_render_style(args.style), args.cartoon_variant)
        suffix = script_planning_rules(context)
        kit_style = context if kit_enabled(context) else None
    cache = {}

    def saved_step(name, identity, compute):
        key = json.dumps([name, *identity], ensure_ascii=False)
        if args.warm_steps and key in cache:
            return cache[key]
        result = compute()
        if args.warm_steps and result.get('valid') is not False and result != planner.RESEARCH_UNAVAILABLE:
            cache[key] = result
        return result

    def run(content, script_path):
        def validate(script):
            errors = validate_for_ui(script)
            if not errors and kit_style:
                try:
                    bind_script(script, content, kit_style, strict=True)
                    validate_motion_cues(script)
                except ValueError as error:
                    return [str(error)]
            return errors

        rules = suffix + script_prompt(content, kit_style) if kit_style else suffix
        return measure(planner, capture_calls, content, rules, validate, saved_step,
                       script_path=script_path, style_context=context)

    samples = [path.read_text(encoding='utf-8') for path in args.inputs]
    if args.scripts_dir:
        args.scripts_dir.mkdir(parents=True, exist_ok=True)
    rows = []
    for repeat in range(args.runs):
        for index, content in enumerate(samples, 1):
            script_path = args.scripts_dir / f'sample_{index:03}_run_{repeat + 1:03}.json' if args.scripts_dir else None
            rows.append({'sample': index, 'input': args.inputs[index - 1].name,
                         'run': repeat + 1, **run(content, script_path)})
            print(f'Sample {index}, run {repeat + 1}: {rows[-1]["status"]}', file=sys.stderr, flush=True)
            if rows[-1]['error']:
                print(rows[-1]['error'], file=sys.stderr, flush=True)
    renders = []
    if args.render_dir:
        for index in range(1, len(samples) + 1):
            selected = next((row for row in rows if row['sample'] == index and row['status'] == 'succeeded'), None)
            if selected:
                render = render_case(args.scripts_dir / selected['script_file'], index)
                renders.append({'sample': index, 'input': selected['input'], 'run': selected['run'],
                                **render, 'pipeline': measure_pipeline(selected, render)})
    print(json.dumps({
        'single_call': os.getenv('SCRIPT_DETAILED_SINGLE_CALL', '1' if planner.codex_cli.enabled() else '0'),
        'style': args.style, 'warm_steps': args.warm_steps, 'model': planner.MODEL,
        'cartoon_variant': args.cartoon_variant,
        'summary': summary(rows), 'samples': rows, 'renders': renders,
    }, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
