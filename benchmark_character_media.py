"""Compare saved character reviews with the current gateway on identical images."""
import argparse
import asyncio
from datetime import datetime
import json
from pathlib import Path
import sys
import time

import httpx

from backend.character_kit import prompts


def replay_case(turn, rollout):
    report = json.loads((turn / 'result.json').read_text())['report']
    if not report['technical_passed']:
        raise ValueError(f'{turn.name}: only technically valid images reach the reviewer')
    saved = next((turn / 'prompts').glob('chat*review.txt')).read_text()
    plan = json.loads((turn / 'plan.json').read_text())
    events = [json.loads(line) for line in rollout.open(encoding='utf-8')]
    user = next(event['payload']['content'] for event in events if event['type'] == 'response_item'
                and event['payload'].get('role') == 'user'
                and any(part.get('text') == saved for part in event['payload']['content']))
    images = [part['image_url'] for part in user if part['type'] == 'input_image']
    metering = [event['payload'] for event in events if event['type'] == 'token_usage_record']
    settings = next(event['payload'] for event in events if event['type'] == 'turn_context')
    start = next(event['timestamp'] for event in events if event['payload'].get('type') == 'task_started')
    end = next(event['timestamp'] for event in events if event['payload'].get('type') == 'task_complete')
    baseline = {
        'requests': 1, 'model_steps': len(metering), 'model': settings['model'], 'effort': settings['effort'],
        'tool_calls': sum(event['type'] == 'response_item' and event['payload'].get('type')
                          in ('function_call', 'custom_tool_call', 'web_search_call') for event in events),
        'seconds': (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds(),
        'usage': metering[-1]['turn_token_usage'], 'review': report['visual_review'],
    }
    # Preserve all saved visual constraints and references. Replace only the redundant plan
    # serialization, technical checklist, and text schema now handled by the gateway.
    compact = saved.split('\nSCHEMA:\n', 1)[0]
    rules, rest = compact.split('\nPLAN:\n', 1)
    _, request_and_constraints = rest.split('\nUSER REQUEST:\n', 1)
    rules = rules.replace('anatomical coherence, view,\ntransparent background and clipping',
                          'anatomical coherence and view')
    rules = rules.replace('The labels are frame indexes. Require exactly the planned number/order of\n'
                          'frames (2-12) and coherent equal-time progress through the requested action.',
                          'The labels are validated frame indexes. Judge visual order and coherent progress.')
    compact = prompts.chat_review_prompt(rules, request_and_constraints, plan)
    compact += '\nPython verified PNG decoding, alpha, dimensions and layout. Assess visual semantics.'
    return {'case': turn.name, 'images': images, 'prompt': saved, 'compact': compact, 'baseline': baseline}


async def compare(cases, gateway, jobs, variants):
    transport = None
    if gateway:
        sys.path.insert(0, str(gateway.resolve()))
        from server import app, API_TOKEN
        transport = httpx.ASGITransport(app=app)
    else:
        raise ValueError('Cần đường dẫn tới gateway codex_server đã có endpoint kiểm duyệt.')
    limit = asyncio.Semaphore(jobs)
    async with httpx.AsyncClient(transport=transport, base_url='http://review-benchmark') as client:
        async def run(case, prompt, effort, variant):
            async with limit:
                started = time.perf_counter()
                response = await client.post('/review-image', headers={'x-api-key': API_TOKEN},
                    json={'model': case['baseline']['model'], 'prompt': case[prompt],
                          'reference_images': case['images'], 'reasoning_effort': effort})
                value = response.json()
                result = {'case': case['case'], 'variant': variant, 'requests': 1,
                          'seconds': round(time.perf_counter() - started, 3),
                          'effort': effort, 'status': response.status_code,
                          'usage': value.get('usage'), 'model': value.get('model'),
                          **value.get('metrics', {})}
                if response.is_success:
                    result['review'] = json.loads(value['result'])
                    result['same_verdict'] = result['review']['passed'] == case['baseline']['review']['passed']
                else:
                    result['detail'] = value.get('detail')
                print(json.dumps(result, ensure_ascii=False), flush=True)
                return response.is_success

        for case in cases:
            print(json.dumps({'case': case['case'], 'variant': 'before', **case['baseline']},
                             ensure_ascii=False), flush=True)
        results = []
        for prompt, effort, variant in (
                ('prompt', None, 'isolated_same_prompt'),
                ('compact', None, 'compact_same_effort'),
                ('compact', 'low', 'compact_low')):
            if variant not in variants:
                continue
            results += await asyncio.gather(*(run(case, prompt, effort or case['baseline']['effort'], variant)
                                              for case in cases))
        return all(results)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--case', nargs=2, required=True, action='append', type=Path,
                        metavar=('TURN_DIRECTORY', 'CLI_ROLLOUT'))
    parser.add_argument('--gateway', required=True, type=Path)
    parser.add_argument('--jobs', type=int, default=2)
    parser.add_argument('--variant', action='append',
                        choices=('isolated_same_prompt', 'compact_same_effort', 'compact_low'))
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error('--jobs must be positive')
    variants = args.variant or ('isolated_same_prompt', 'compact_same_effort', 'compact_low')
    return 0 if asyncio.run(compare([replay_case(*case) for case in args.case], args.gateway, args.jobs, variants)) else 1


if __name__ == '__main__':
    sys.exit(main())
