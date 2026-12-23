"""Measure screenplay planning against the configured text service."""

import argparse
from collections import Counter
from contextlib import redirect_stdout
import json
import math
import os
from pathlib import Path
import statistics
import sys
import time
from unittest.mock import patch


TOKEN_FIELDS = ('input_tokens', 'output_tokens', 'cached_input_tokens')
METRIC_FIELDS = ('model_steps', 'tool_calls', 'image_tool_calls')
USAGE_FIELDS = (*TOKEN_FIELDS, 'fresh_input_tokens', 'total_tokens', *METRIC_FIELDS)
TIME_FIELDS = ('total_ms', 'classify_ms', 'research_ms', 'generate_ms', 'retry_ms')


def token_totals(calls):
    totals = {key: sum(call[key] for call in calls) if all(call.get(key) is not None for call in calls) else None
              for key in (*TOKEN_FIELDS, *METRIC_FIELDS)}
    incoming, cached, outgoing = (totals[key] for key in ('input_tokens', 'cached_input_tokens', 'output_tokens'))
    totals['fresh_input_tokens'] = incoming - cached if incoming is not None and cached is not None else None
    totals['total_tokens'] = incoming + outgoing if incoming is not None and outgoing is not None else None
    return totals


def measure(planner, capture_calls, content, suffix, validate, saved_step, *, script_path=None):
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
                'operation': event.get('operation'),
                'elapsed_ms': round((time.perf_counter() - start) * 1000, 2),
                'prompt_bytes': len(prompt.encode('utf-8')),
                'response_bytes': len(result.encode('utf-8')) if isinstance(result, str) else None,
                'model': event.get('model'), 'reasoning_effort': event.get('reasoning_effort'),
                **{key: event.get(key) for key in (*TOKEN_FIELDS, *METRIC_FIELDS)},
            })

    start = time.perf_counter()
    status, count, error = 'succeeded', None, None
    with capture_calls('script', observed.append), patch.object(planner, 'request_text', timed_request):
        try:
            result = planner.generate_script(content, prompt_suffix=suffix, extra_validate=validate,
                                             saved_step=saved_step)
            count = len(result['phases'])
        except planner.InputRejectedError as exc:
            status = 'rejected'
            error = str(exc)
        except (ValueError, OSError, TimeoutError) as exc:
            status = 'failed'
            error = str(exc)
    elapsed = (time.perf_counter() - start) * 1000
    if status == 'succeeded' and script_path:
        with script_path.open('x', encoding='utf-8') as output:
            json.dump(result, output, ensure_ascii=False, indent=2, allow_nan=False)
            output.write('\n')
    classifications = [call for call in calls if call['operation'] == 'classify']
    research = [call for call in calls if call['operation'] == 'research']
    generation = [call for call in calls if call['operation'] == 'script']
    initial, retries = generation[:1], generation[1:]

    def elapsed_ms(stage):
        return round(sum(call['elapsed_ms'] for call in stage), 2) if stage else None

    return {
        'status': status, 'error': error, 'phase_count': count, 'total_ms': round(elapsed, 2),
        'classify_ms': elapsed_ms(classifications), 'research_ms': elapsed_ms(research),
        'generate_ms': elapsed_ms(initial), 'retry_ms': elapsed_ms(retries),
        'retry_count': len(retries), 'request_count': len(calls),
        'first_pass': status == 'succeeded' and bool(initial) and not retries,
        'script_file': script_path.name if status == 'succeeded' and script_path else None,
        **token_totals(calls), 'requests': calls,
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
           for name in (*TIME_FIELDS, *USAGE_FIELDS, 'request_count', 'retry_count')},
    }


def measure_render(planner, script_path, style, output):
    """Render a saved result and record actual calls, including failed attempts."""
    from generate_kurzge import build_preview
    from render_style import load_render_style
    from token_usage import capture_calls, collect_usage

    script = json.loads(script_path.read_text(encoding='utf-8'))
    output.mkdir(parents=True, exist_ok=True)
    calls = []
    start = time.perf_counter()
    status, error = 'succeeded', None

    def progress(stage, completed, total):
        print(f'{output.parent.parent.name}: {stage} {completed}/{total}', file=sys.stderr, flush=True)

    with capture_calls('animation', calls.append), collect_usage(output, 'animation', lambda **kw: None), \
            redirect_stdout(sys.stderr):
        try:
            build_preview(script, output, planner.request_text, style_context=load_render_style(style),
                          on_progress=progress)
        except (ValueError, OSError, TimeoutError) as exc:
            status, error = 'failed', str(exc)
    reports = [json.loads(path.read_text(encoding='utf-8')) for path in sorted(output.glob('phase_*.check.json'))]
    validated = sum(report.get('passed') is True for report in reports)
    if validated != len(script['phases']) or not (output / 'index.html').is_file():
        status = 'failed'
        error = error or 'Incomplete validated preview'
    # Local TTS has no model-token counters. Keep it visible without making AI usage unknown.
    ai_calls = [call for call in calls if call.get('provider') != 'vieneu']
    stages = {}
    for stage in sorted({call['stage'] for call in ai_calls}):
        stage_calls = [call for call in ai_calls if call['stage'] == stage]
        stages[stage] = {'request_count': len(stage_calls), **token_totals(stage_calls)}
    return {'status': status, 'error': error, 'script_file': script_path.name,
            'output': str(output), 'total_ms': round((time.perf_counter() - start) * 1000, 2),
            'phase_count': len(script['phases']), 'validated_phases': validated,
            'request_count': len(ai_calls), 'local_tts_calls': len(calls) - len(ai_calls),
            'stages': stages, **token_totals(ai_calls), 'requests': calls}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('inputs', type=Path, nargs='+', help='UTF-8 screenplay text files')
    parser.add_argument('--repo', type=Path, default=Path(__file__).resolve().parent,
                        help='Repository checkout to measure, including a baseline')
    parser.add_argument('--single-call', choices=('0', '1'), default='0')
    parser.add_argument('--style', help='Use this style and its renderer rules')
    parser.add_argument('--runs', type=int, default=1, help='Runs per input')
    parser.add_argument('--warm-steps', action='store_true', help='Reuse successful classify/research results')
    parser.add_argument('--scripts-dir', type=Path, help='Save successful scripts for review in an empty directory')
    parser.add_argument('--render-dir', type=Path, help='Render the first successful result per sample in a new directory')
    args = parser.parse_args(argv)
    if args.runs < 1:
        parser.error('--runs must be positive')
    if args.render_dir and (not args.scripts_dir or not args.style or args.render_dir.exists()):
        parser.error('--render-dir requires --scripts-dir, --style and a new directory')
    if args.scripts_dir and args.scripts_dir.exists() and (
            not args.scripts_dir.is_dir() or any(args.scripts_dir.iterdir())):
        parser.error('--scripts-dir must be an empty directory')
    repo = args.repo.resolve()
    if not (repo / 'plant_kurzge.py').is_file():
        parser.error('--repo must contain plant_kurzge.py')
    sys.path.insert(0, str(repo))
    os.environ['SCRIPT_DETAILED_SINGLE_CALL'] = args.single_call

    import plant_kurzge as planner
    from backend.scripts import validate_for_ui
    from token_usage import capture_calls

    if not all((planner.API_URL, planner.API_KEY, planner.MODEL)):
        parser.error('Configure CODEX_API_URL, CODEX_API_TOKEN and CODEX_MODEL first')
    suffix = ''
    if args.style:
        from render_style import load_render_style, script_planning_rules
        from character_media import bind_script, script_prompt, validate_motion_cues

        suffix = script_planning_rules(load_render_style(args.style))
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
            if not errors and args.style:
                try:
                    bind_script(script, content, args.style, strict=True)
                    validate_motion_cues(script)
                except ValueError as error:
                    return [str(error)]
            return errors

        rules = suffix + script_prompt(content, args.style) if args.style else suffix
        return measure(planner, capture_calls, content, rules, validate, saved_step, script_path=script_path)

    samples = [path.read_text(encoding='utf-8') for path in args.inputs]
    if args.scripts_dir:
        args.scripts_dir.mkdir(parents=True, exist_ok=True)
    rows = []
    for repeat in range(args.runs):
        for index, content in enumerate(samples, 1):
            script_path = args.scripts_dir / f'sample_{index:03}_run_{repeat + 1:03}.json' if args.scripts_dir else None
            rows.append({'sample': index, 'run': repeat + 1, **run(content, script_path)})
            print(f'Sample {index}, run {repeat + 1}: {rows[-1]["status"]}', file=sys.stderr, flush=True)
    renders = []
    if args.render_dir:
        for index in range(1, len(samples) + 1):
            selected = next((row for row in rows if row['sample'] == index and row['status'] == 'succeeded'), None)
            if selected:
                output = args.render_dir / f'sample_{index:03}' / 'previews' / 'render'
                renders.append({'sample': index, 'run': selected['run'], **measure_render(
                    planner, args.scripts_dir / selected['script_file'], args.style, output)})
    print(json.dumps({
        'single_call': args.single_call, 'style': args.style, 'warm_steps': args.warm_steps,
        'summary': summary(rows), 'samples': rows, 'renders': renders,
    }, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
