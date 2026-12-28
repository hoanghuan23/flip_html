"""Offline comparison of old phase summaries and latest per-call journal snapshots."""
import argparse
from collections import defaultdict
import json
from pathlib import Path


def latest_calls(path):
    latest = {}
    for line in Path(path).read_text(encoding='utf-8').splitlines():
        try:
            row = json.loads(line)
            latest[row['id']] = row
        except (ValueError, KeyError):
            continue
    return list(latest.values())


def compare(before, after, phases, diagnostics=None):
    baseline = json.loads(Path(before).read_text(encoding='utf-8'))
    old = {}
    for stage, data in baseline.items():
        for phase in phases:
            row = data.get('phases', {}).get(phase)
            if row and row.get('requests'):
                old[stage + ':' + phase] = {key: row.get(key) for key in (
                    'requests', 'input_tokens', 'cached_input_tokens', 'fresh_input_tokens',
                    'output_tokens', 'total_tokens', 'model_steps')}
    grouped = defaultdict(list)
    calls = [row for row in latest_calls(after) if str(row.get('phase')) in phases]
    if diagnostics:
        from backend.codex_sampling_metrics import sampling_metrics
        for row in calls:
            if row.get('model_steps') is None:
                row.update(sampling_metrics(row.get('thread_id'), row.get('turn_id'), database=diagnostics))
    for row in calls:
        grouped[str(row.get('stage')) + ':' + str(row.get('phase'))].append(row)
    new = {}
    for key, rows in grouped.items():
        result = {'requests': len(rows), 'threads': len({r.get('thread_id') for r in rows if r.get('thread_id')}),
                  'incomplete_requests': sum(r.get('journal_event') != 'final' or not r.get('usage_complete') for r in rows)}
        for field in ('input_tokens', 'cached_input_tokens', 'fresh_input_tokens', 'output_tokens', 'model_steps'):
            values = [r.get(field) for r in rows]
            result[field] = sum(values) if all(type(v) is int for v in values) else None
        result['total_tokens'] = (result['input_tokens'] + result['output_tokens']
                                  if result['input_tokens'] is not None and result['output_tokens'] is not None else None)
        new[key] = result
    return {'before': old, 'after': new, 'calls': [
        {key: row.get(key) for key in ('id', 'phase', 'work_kind', 'asset_id', 'thread_id', 'resumed',
                                     'model_steps', 'model_steps_estimate', 'tool_calls', 'context_start_tokens',
                                     'context_end_tokens', 'fresh_input_tokens', 'cached_input_tokens',
                                     'output_tokens', 'outcome', 'usage_complete')}
        for row in calls]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--before', required=True, help='Old token_usage.json (copy before rerunning)')
    parser.add_argument('--after', required=True, help='New usage_calls.jsonl')
    parser.add_argument('--phases', nargs='+', default=['1', '2'])
    parser.add_argument('--codex-logs', help='Optional read-only logs_2.sqlite to fill retained sampling counts')
    args = parser.parse_args()
    print(json.dumps(compare(args.before, args.after, args.phases, args.codex_logs), ensure_ascii=True, indent=2))


if __name__ == '__main__':
    main()
