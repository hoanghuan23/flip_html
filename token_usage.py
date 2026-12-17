"""Measured AI usage per pipeline stage; cached assets do not incur new usage."""
from contextlib import contextmanager
from contextvars import ContextVar, copy_context
import json
import threading
from urllib.error import HTTPError

_collector = ContextVar('token_usage_collector', default=None)
_phase = ContextVar('token_usage_phase', default=None)
_stage = ContextVar('token_usage_stage', default=None)
_operation = ContextVar('token_usage_operation', default=None)
_step = ContextVar('token_usage_step', default=None)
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
def track_request():
    """Count even responses rejected by validators or returned as HTTP errors."""
    record = _collector.get()
    value = None
    metrics = None

    def observe(payload):
        nonlocal value, metrics
        value = payload.get('usage') if isinstance(payload, dict) else None
        metrics = payload.get('metrics') if isinstance(payload, dict) else None

    try:
        yield observe
    except HTTPError as error:
        if record:
            try:
                observe(json.loads(error.read(65536)))
            except (OSError, ValueError):
                pass
        raise
    finally:
        if record:
            record(value, metrics=metrics)
