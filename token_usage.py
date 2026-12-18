"""Measured AI usage per pipeline stage; cached assets do not incur new usage."""
from contextlib import contextmanager
from contextvars import ContextVar, copy_context
import json
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import os
import re
import uuid
import threading
from urllib.error import HTTPError

_collector = ContextVar('token_usage_collector', default=None)
_phase = ContextVar('token_usage_phase', default=None)
_stage = ContextVar('token_usage_stage', default=None)
_operation = ContextVar('token_usage_operation', default=None)
_step = ContextVar('token_usage_step', default=None)
_calls = ContextVar('usage_calls', default=None)
_task = ContextVar('usage_task', default=None)
FIELDS = ('input_tokens', 'output_tokens', 'cached_input_tokens')
GENERATION_FIELDS = ('generation_attempts', 'generation_failures', 'generation_retries')


def compact_usage(stages):
    """Convert old totals to one small row per user request, without guessing errors."""
    result = {}
    for stage, data in stages.items():
        if 'operations' in data or 'input_tokens' in data:
            operations = dict(data.get('operations', {}))
            if data.get('unattributed', {}).get('requests'):
                operations['unattributed'] = data['unattributed']
            elif not operations:
                operations['unattributed'] = data
        else:
            operations = data
        rows = result.setdefault(stage, {})
        for request_id, operation in operations.items():
            known = not operation.get('unknown_requests', 0) and operation.get('history_complete', True)
            row = {key: operation.get(key, 0) if known else None for key in FIELDS}
            if all(key in operation for key in GENERATION_FIELDS):
                row.update({key: operation[key] for key in GENERATION_FIELDS})
            else:
                steps = operation.get('steps', {})
                images = [step for label, step in steps.items()
                          if label in ('master', 'chat_pose', 'chat_cycle_sheet')]
                attempts = sum(step['requests'] for step in images) if steps else None
                failures = (0 if attempts == 0 or (attempts == 1 and operation.get('output_image_count'))
                            else None)
                row.update(generation_attempts=attempts, generation_failures=failures,
                           generation_retries=max(0, attempts - 1) if attempts is not None else None)
            rows[request_id] = row
    return result


@contextmanager
def collect_request_usage(directory, stage, emit, *, forward_to_parent=False):
    """Compact accounting for character requests; preserve counts across resumes."""
    parent = _collector.get() if forward_to_parent else None
    parent_context = copy_context() if parent else None
    path = directory / 'token_usage.json'
    stages = compact_usage(json.loads(path.read_text(encoding='utf-8'))) if path.exists() else {}
    lock = threading.RLock()

    def publish():
        temporary = path.with_suffix('.tmp')
        temporary.write_text(json.dumps(stages, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
        temporary.replace(path)
        emit(tokenUsage=stages)

    def record(value, *, initialize=False, generation_event=None, metrics=None, **unused):
        with lock:
            rows = stages.setdefault(_stage.get() or stage, {})
            row = rows.setdefault(_operation.get() or 'unattributed', dict.fromkeys((*FIELDS, *GENERATION_FIELDS), 0))
            if generation_event:
                if generation_event == 'started' and row['generation_attempts'] is not None:
                    row['generation_attempts'] += 1
                    row['generation_retries'] = max(0, row['generation_attempts'] - 1)
                elif generation_event == 'failed' and row['generation_failures'] is not None:
                    row['generation_failures'] += 1
            elif not initialize:
                measured = measured_usage(value)
                for key in FIELDS:
                    row[key] = row[key] + measured[key] if measured and row[key] is not None else None
            publish()
            if parent and not initialize and not generation_event:
                # Forward only newly completed API calls, in the video's context.
                # Kit operation/stage changes must not change their attribution.
                parent_context.run(parent, value, metrics=metrics)

    token = _collector.set(record)
    try:
        publish()
        yield
    finally:
        _collector.reset(token)


def empty_usage():
    return {**dict.fromkeys((*FIELDS, 'total_tokens'), 0),
            'requests': 0, 'unknown_requests': 0}


def measured_usage(value):
    if (not isinstance(value, dict)
            or any(type(value.get(k)) is not int or value[k] < 0 for k in FIELDS)
            or value['cached_input_tokens'] > value['input_tokens']):
        return None
    return {**{k: value[k] for k in FIELDS},
            'total_tokens': value['input_tokens'] + value['output_tokens'],
            'fresh_input_tokens': value['input_tokens'] - value['cached_input_tokens']}


@contextmanager
def collect_usage(directory, stage, emit, *, phase_ids=(), compact=False, forward_to_parent=False):
    """Persist before emitting absolute totals, so polling/retries cannot double count."""
    if compact:
        with collect_request_usage(directory, stage, emit, forward_to_parent=forward_to_parent):
            yield
        return
    path = directory / 'token_usage.json'
    stages = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
    row = stages.setdefault(stage, empty_usage())
    if phase_ids:
        phases = row.setdefault('phases', {})
        for phase_id in phase_ids:
            phases.setdefault(str(phase_id), empty_usage())
        row.setdefault('shared', empty_usage())

    def publish():
        temporary = path.with_suffix('.tmp')
        temporary.write_text(json.dumps(stages, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
        temporary.replace(path)
        emit(tokenUsage=stages)

    def record(value, *, initialize=False, metrics=None, metadata=None, existing_artifacts=False):
        row = stages.setdefault(_stage.get() or stage, empty_usage())
        phase_id = _phase.get()
        detail = (row.setdefault('phases', {}).setdefault(phase_id, empty_usage())
                  if phase_id is not None else row.setdefault('shared', empty_usage()))
        targets = [row, detail]
        operation = None
        if _operation.get() is not None:
            # Old totals remain visible, without inventing attribution to a turn.
            if 'operations' not in row and row['requests']:
                row['unattributed'] = {key: count for key, count in row.items()
                                       if type(count) is int}
            operation = row.setdefault('operations', {}).setdefault(
                _operation.get(), {**empty_usage(), 'history_complete': not existing_artifacts})
            operation.update(metadata or {})
            targets.append(operation)
            if _step.get() is not None:
                targets.append(operation.setdefault('steps', {}).setdefault(_step.get(), empty_usage()))
        if initialize:
            update_average(operation)
            publish()
            return
        measured = measured_usage(value)
        for target in targets:
            target.setdefault('fresh_input_tokens', target['input_tokens'] - target['cached_input_tokens'])
            for key in ('model_steps', 'image_tool_calls'):
                target.setdefault('unknown_' + key + '_requests', target['requests'] if key not in target else 0)
            target['requests'] += 1
            if measured is None:
                target['unknown_requests'] += 1
            else:
                for key, count in measured.items():
                    target[key] = target.get(key, 0) + count
            for key in ('model_steps', 'image_tool_calls'):
                count = (metrics or {}).get(key)
                if type(count) is int and count >= 0:
                    target[key] = target.get(key, 0) + count
                else:
                    missing = 'unknown_' + key + '_requests'
                    target[missing] = target.get(missing, 0) + 1
        update_average(operation)
        publish()

    def update_average(operation):
        count = (operation or {}).get('output_image_count', 0)
        if count and operation['requests']:
            operation['average_tokens_per_image'] = {
                key: round(operation.get(key, 0) / count, 2)
                for key in (*FIELDS, 'fresh_input_tokens', 'total_tokens')}

    lock=threading.RLock()
    def serialized_record(value, *, initialize=False, metrics=None, metadata=None, existing_artifacts=False,
                          generation_event=None):
        # Rig parts can complete together. Persist/emit one absolute snapshot at
        # a time and retain the caller's phase/stage through copy_context().
        with lock:
            if generation_event:
                return
            record(value, initialize=initialize, metrics=metrics, metadata=metadata,
                   existing_artifacts=existing_artifacts)
    token = _collector.set(serialized_record)
    try:
        with worker_calls(directory, stage, emit):
            publish()
            yield
    finally:
        _collector.reset(token)


@contextmanager
def usage_stage(stage):
    token = _stage.set(stage)
    try:
        yield
    finally:
        _stage.reset(token)


@contextmanager
def phase_usage(phase_id):
    """Attribute requests and retries to the script's phase ID, not its list index."""
    token = _phase.set(str(phase_id))
    try:
        record = _collector.get()
        if record:
            record(None, initialize=True)
        yield
    finally:
        _phase.reset(token)


@contextmanager
def operation_usage(operation_id, *, existing_artifacts=False, **metadata):
    """Group a user action (including retries) under a stable ID, across API calls."""
    token = _operation.set(str(operation_id))

    def update(**changes):
        record = _collector.get()
        if record:
            record(None, initialize=True, metadata=changes, existing_artifacts=existing_artifacts)

    try:
        update(**{**metadata, 'status': 'running'})
        yield update
    except BaseException:
        update(status='failed')
        raise
    else:
        update(status='completed')
    finally:
        _operation.reset(token)


@contextmanager
def step_usage(label):
    """Attribute actual requests to a named step; cache hits add no tokens."""
    token = _step.set(str(label))
    try:
        yield
    finally:
        _step.reset(token)


@contextmanager
def image_generation_usage():
    """Count only actual image requests, including unusable responses, excluding cache."""
    record = _collector.get()
    if record:
        record(None, initialize=True, generation_event='started')
    try:
        yield
    except BaseException:
        if record:
            record(None, initialize=True, generation_event='failed')
        raise


@contextmanager
def usage_task(name):
    token = _task.set(name)
    try:
        yield
    finally:
        _task.reset(token)


@contextmanager
def capture_calls(stage, emit):
    def capture(call):
        emit({**call, 'stage': _stage.get() or stage})
    token = _calls.set(capture)
    try:
        yield
    finally:
        _calls.reset(token)


@contextmanager
def worker_calls(directory, stage, emit):
    if not os.environ.get('VIDEO_USAGE_EVENTS') or _calls.get() is not None:
        yield
        return

    lock = threading.RLock()

    def publish(call):
        call = {**call, 'job_id': os.environ['VIDEO_USAGE_JOB'], 'attempt': int(os.environ['VIDEO_USAGE_ATTEMPT'])}
        with lock, (directory / 'usage_calls.jsonl').open('a', encoding='utf-8') as journal:
            journal.write(json.dumps(call, ensure_ascii=True) + '\n')
            journal.flush()
            os.fsync(journal.fileno())
            emit(usageCall=call)

    with capture_calls(stage, publish):
        yield


def response_usage(payload):
    usage = payload.get('usage')
    usage = usage if isinstance(usage, dict) else {}

    def count(*keys):
        value = next((usage[key] for key in keys if key in usage), None)
        return value if type(value) is int and 0 <= value <= 9223372036854775807 else None

    input_tokens = count('input_tokens', 'prompt_tokens')
    cached = count('cached_input_tokens', 'cached_tokens')
    if cached is None:
        for key in ('input_tokens_details', 'prompt_tokens_details'):
            detail = usage.get(key)
            if isinstance(detail, dict) and type(detail.get('cached_tokens')) is int:
                value = detail['cached_tokens']
                if 0 <= value <= 9223372036854775807:
                    cached = value
                break
    if input_tokens is not None and cached is not None and cached > input_tokens:
        cached = None
    currency = usage.get('currency', payload.get('currency'))
    cost = usage.get('cost', payload.get('cost'))
    if isinstance(cost, dict):
        currency, cost = cost.get('currency'), cost.get('amount')
    amount = None
    if isinstance(currency, str) and re.fullmatch('[A-Z]{3}', currency.upper()) and cost is not None:
        try:
            value = Decimal(str(cost))
            if value.is_finite() and 0 <= value < Decimal('1e15') and value.as_tuple().exponent >= -18:
                amount = str(value)
        except InvalidOperation:
            pass
    return {'input_tokens': input_tokens, 'output_tokens': count('output_tokens', 'completion_tokens'),
            'cached_input_tokens': cached, 'cost': amount, 'currency': currency.upper() if amount is not None else None}


def label(value):
    return value.strip()[:200] if isinstance(value, str) and value.strip() else None


@contextmanager
def track_request(*, operation='text', requested_model=None, endpoint_id=None, provider=None, aggregate=True):
    """Record each actual call once, including HTTP errors and missing measurements."""
    record = _collector.get() if aggregate else None
    capture = _calls.get()
    payload = {}
    failed = False

    def observe(value):
        nonlocal payload
        if isinstance(value, dict):
            payload = value

    try:
        yield observe
    except BaseException as error:
        failed = True
        if isinstance(error, HTTPError) and (record or capture) and not payload:
            try:
                observe(json.loads(error.read(65536)))
            except (OSError, ValueError):
                pass
        raise
    finally:
        if capture:
            capture({'id': uuid.uuid4().hex, 'created_at': datetime.now(timezone.utc).isoformat(),
                     'phase': _phase.get(), 'operation_id': _operation.get(),
                     'operation': _task.get() or _step.get() or operation,
                     'endpoint_id': label(endpoint_id), 'requested_model': label(requested_model),
                     'provider': label(payload.get('provider')) or label(provider),
                     'model': label(payload.get('model')), 'outcome': 'failed' if failed or payload.get('success') is False else 'completed',
                     **response_usage(payload)})
        if record:
            record(payload.get('usage'), metrics=payload.get('metrics'))
