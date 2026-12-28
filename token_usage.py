"""Measured AI usage per pipeline stage; cached assets do not incur new usage."""
from contextlib import contextmanager
from contextvars import ContextVar, copy_context
import json
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import os
import re
import time
import uuid
import threading
from pathlib import Path
from urllib.error import HTTPError

_collector = ContextVar('token_usage_collector', default=None)
_phase = ContextVar('token_usage_phase', default=None)
_stage = ContextVar('token_usage_stage', default=None)
_operation = ContextVar('token_usage_operation', default=None)
_step = ContextVar('token_usage_step', default=None)
_calls = ContextVar('usage_calls', default=None)
_task = ContextVar('usage_task', default=None)
_retry = ContextVar('usage_retry', default=False)
_pipeline_stage = ContextVar('pipeline_usage_stage', default=None)
_character_pipeline = ContextVar('character_pipeline_usage', default=False)
_details = ContextVar('usage_request_details', default=None)
_journal = ContextVar('usage_journal', default=None)
_default_stage = ContextVar('usage_default_stage', default=None)
_job_scope = ContextVar('usage_job_scope', default=None)
_journal_lock = threading.RLock()
FIELDS = ('input_tokens', 'output_tokens', 'cached_input_tokens')
GENERATION_FIELDS = ('generation_attempts', 'generation_failures', 'generation_retries')
METRIC_FIELDS = ('model_steps', 'tool_calls', 'image_tool_calls')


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
                # The video owns phase/operation attribution. The actual API step owns its stage.
                parent_context.run(parent, value, metrics=metrics, pipeline_stage=_pipeline_stage.get())

    token = _collector.set(record)
    try:
        with worker_calls(directory, stage, emit):
            publish()
            yield
    finally:
        _collector.reset(token)


def empty_usage():
    return {**dict.fromkeys((*FIELDS, 'total_tokens'), 0),
            'requests': 0, 'unknown_requests': 0}


def merge_usage(base, additional):
    """Combine disjoint call totals from a snapshot and a subsequent edit job."""
    def merge_row(left, right):
        row = {**left, **right}
        for key in (*FIELDS, 'total_tokens', 'requests', 'unknown_requests'):
            row[key] = left.get(key, 0) + right.get(key, 0)
        row['fresh_input_tokens'] = row['input_tokens'] - row['cached_input_tokens']
        for key in METRIC_FIELDS:
            missing = 'unknown_' + key + '_requests'
            row[missing] = sum(part.get(missing, part.get('requests', 0) if key not in part else 0)
                               for part in (left, right))
            if key in left or key in right:
                row[key] = left.get(key, 0) + right.get(key, 0)
        if 'model_profiles' in left or 'model_profiles' in right:
            profiles = dict(left.get('model_profiles', {}))
            for profile, count in right.get('model_profiles', {}).items():
                profiles[profile] = profiles.get(profile, 0) + count
            row['model_profiles'] = profiles
        if 'phases' in left or 'phases' in right:
            row['phases'] = merge_usage(left.get('phases', {}), right.get('phases', {}))
        if 'shared' in left or 'shared' in right:
            row['shared'] = merge_row(left.get('shared', {}), right.get('shared', {}))
        return row

    result = dict(base)
    for stage, row in additional.items():
        result[stage] = merge_row(result[stage], row) if stage in result else row
    return result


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

    def record(value, *, initialize=False, metrics=None, metadata=None, existing_artifacts=False, pipeline_stage=None):
        active_stage = pipeline_stage or _pipeline_stage.get() or _stage.get() or stage
        if active_stage not in stages:
            stages[active_stage] = empty_usage()
            if phase_ids:
                stages[active_stage]['phases'] = {str(phase_id): empty_usage() for phase_id in phase_ids}
                stages[active_stage]['shared'] = empty_usage()
        row = stages[active_stage]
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
            for key in METRIC_FIELDS:
                target.setdefault('unknown_' + key + '_requests', target['requests'] if key not in target else 0)
            target['requests'] += 1
            if measured is None:
                target['unknown_requests'] += 1
            else:
                for key, count in measured.items():
                    target[key] = target.get(key, 0) + count
            for key in METRIC_FIELDS:
                count = (metrics or {}).get(key)
                if type(count) is int and count >= 0:
                    target[key] = target.get(key, 0) + count
                else:
                    missing = 'unknown_' + key + '_requests'
                    target[missing] = target.get(missing, 0) + 1
            model = (metrics or {}).get('model')
            if model:
                effort = (metrics or {}).get('reasoning_effort')
                profile = model + (' · ' + effort if effort else '')
                profiles = target.setdefault('model_profiles', {})
                profiles[profile] = profiles.get(profile, 0) + 1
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
                          generation_event=None, pipeline_stage=None):
        # Rig parts can complete together. Persist/emit one absolute snapshot at
        # a time and retain the caller's phase/stage through copy_context().
        with lock:
            if generation_event:
                return
            record(value, initialize=initialize, metrics=metrics, metadata=metadata,
                   existing_artifacts=existing_artifacts, pipeline_stage=pipeline_stage)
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
def character_pipeline_usage():
    token = _character_pipeline.set(True)
    try:
        yield
    finally:
        _character_pipeline.reset(token)


@contextmanager
def step_usage(label, *, character_stage=None):
    """Attribute actual requests to a named step; cache hits add no tokens."""
    token = _step.set(str(label))
    stage = _pipeline_stage.set((character_stage if _character_pipeline.get() else None) or _pipeline_stage.get())
    try:
        yield
    finally:
        _pipeline_stage.reset(stage)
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
def request_details(**details):
    token = _details.set({**(_details.get() or {}), **details})
    try:
        yield
    finally:
        _details.reset(token)


def request_metadata():
    stage = _pipeline_stage.get() or _stage.get() or _default_stage.get()
    name = _task.get() or _step.get() or stage or 'text'
    kinds = {'chat_plan': 'pose_plan', 'chat_review': 'character_review',
             'chat_pose': 'character_image', 'animation': 'animation',
             'visual_review': 'animation_review', 'images': 'asset_image'}
    return {'stage': stage, 'phase': _phase.get(), 'scope_id': _job_scope.get(),
            'work_kind': kinds.get(name, name), **(_details.get() or {})}


@contextmanager
def retry_usage(retry=True):
    token = _retry.set(_retry.get() or retry)
    try:
        yield
    finally:
        _retry.reset(token)


@contextmanager
def capture_calls(stage, emit):
    def capture(call):
        emit({**call, 'stage': _pipeline_stage.get() or _stage.get() or stage})
    token = _calls.set(capture)
    try:
        yield
    finally:
        _calls.reset(token)


@contextmanager
def worker_calls(directory, stage, emit):
    if _journal.get() is not None:
        yield
        return
    def journal_row(call):
        call = {**call, 'job_id': os.environ.get('VIDEO_USAGE_JOB'),
                'attempt': int(os.environ.get('VIDEO_USAGE_ATTEMPT', '1'))}
        with _journal_lock, (directory / 'usage_calls.jsonl').open('a', encoding='utf-8') as journal:
            journal.write(json.dumps(call, ensure_ascii=True) + '\n')
            journal.flush()
            os.fsync(journal.fileno())
        return call

    def publish(call):
        # Only final rows go to the DB/event consumer; progress is durable locally.
        if os.environ.get('VIDEO_USAGE_EVENTS'):
            emit(usageCall={**call, 'job_id': os.environ.get('VIDEO_USAGE_JOB'),
                            'attempt': int(os.environ.get('VIDEO_USAGE_ATTEMPT', '1'))})

    journal_token = _journal.set(journal_row)
    stage_token = _default_stage.set(stage)
    scope_token = _job_scope.set(str(Path(directory).resolve()))
    try:
        if _calls.get() is None:
            with capture_calls(stage, publish):
                yield
        else:
            yield
    finally:
        _default_stage.reset(stage_token)
        _job_scope.reset(scope_token)
        _journal.reset(journal_token)


def finish_interrupted_calls(directory, *, cancelled=False):
    """Called by the parent only after the worker has exited (including hard kills)."""
    path = Path(directory) / 'usage_calls.jsonl'
    if not path.is_file():
        return
    latest = {}
    content = path.read_text(encoding='utf-8')
    for line in content.splitlines():
        try:
            row = json.loads(line)
            latest[row['id']] = row
        except (ValueError, KeyError):
            continue
    with _journal_lock, path.open('a', encoding='utf-8') as stream:
        if content and not content.endswith('\n'):
            stream.write('\n')
        for row in latest.values():
            if row.get('journal_event') not in ('started', 'progress'):
                continue
            row.update(journal_event='final', outcome='failed',
                       termination='cancelled' if cancelled else 'interrupted',
                       usage_complete=False)
            stream.write(json.dumps(row, ensure_ascii=True) + '\n')
        stream.flush()
        os.fsync(stream.fileno())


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
def track_request(*, operation='text', requested_model=None, requested_effort=None,
                  endpoint_id=None, provider=None, aggregate=True):
    """Record each actual call once, including HTTP errors and missing measurements."""
    record = _collector.get() if aggregate else None
    capture = _calls.get()
    journal = _journal.get()
    start = time.perf_counter()
    call_id = uuid.uuid4().hex
    created_at = datetime.now(timezone.utc).isoformat()
    metadata = request_metadata()
    operation_label = _task.get() or _step.get() or operation
    operation_id = _operation.get()
    retry = _retry.get()
    payload = {}
    failed = False

    def snapshot(event, **extra):
        counts = response_usage(payload)
        fresh = (counts['input_tokens'] - counts['cached_input_tokens']
                 if counts['input_tokens'] is not None and counts['cached_input_tokens'] is not None else None)
        return {'id': call_id, 'created_at': created_at, **metadata,
                'operation': operation_label,
                'operation_id': operation_id, 'retry': retry,
                'elapsed_ms': round((time.perf_counter() - start) * 1000, 2),
                'updated_at': datetime.now(timezone.utc).isoformat(),
                'request_kind': operation, 'journal_event': event,
                'thread_id': None, 'turn_id': None, 'resumed': None,
                'model_steps': None, 'tool_calls': None, 'image_tool_calls': None,
                'context_start_tokens': None, 'context_end_tokens': None,
                'provider': payload.get('provider') or provider,
                'model': payload.get('model'), 'requested_model': requested_model,
                'requested_effort': requested_effort,
                **counts, 'fresh_input_tokens': fresh,
                **(payload.get('trace') or {}), **extra}

    def observe(value):
        nonlocal payload
        if isinstance(value, dict):
            payload = value
            if journal:
                journal(snapshot('progress', outcome='running', usage_complete=False))

    try:
        if journal:
            journal(snapshot('started', outcome='running', usage_complete=False))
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
        raw_metrics = payload.get('metrics')
        raw_metrics = raw_metrics if isinstance(raw_metrics, dict) else {}
        metrics = {key: value for key in METRIC_FIELDS
                   if type(value := raw_metrics.get(key)) is int and value >= 0}
        effort = label(raw_metrics.get('reasoning_effort')) or label(payload.get('reasoning_effort'))
        model = label(payload.get('model')) or label(raw_metrics.get('model'))
        if journal:
            journal(snapshot('final', **metrics,
                             outcome='failed' if failed or payload.get('success') is False else 'completed',
                             termination=payload.get('termination'),
                             usage_complete=payload.get('usage_complete', not failed)))
        if capture:
            step = _step.get()
            agent_metrics = payload.get('agent_metrics')
            agent_metrics = ({key: value for key, value in agent_metrics.items()
                              if key in ('validation_rounds', 'semantic_repairs', 'turns',
                                         'read_calls', 'read_bytes', 'usage_notifications')
                              and type(value) is int and value >= 0}
                             if isinstance(agent_metrics, dict) else {})
            capture({'id': call_id, 'created_at': created_at,
                     **metadata, **(payload.get('trace') or {}),
                     'phase': _phase.get(), 'operation_id': _operation.get(),
                     'operation': _task.get() or step or operation, 'request_kind': operation,
                     'retry': _retry.get() or bool(step and step.endswith('_retry')),
                     'elapsed_ms': round((time.perf_counter() - start) * 1000, 2),
                     'endpoint_id': label(endpoint_id), 'requested_model': label(requested_model),
                     'provider': label(payload.get('provider')) or label(provider),
                     'model': model, 'requested_effort': label(requested_effort), 'reasoning_effort': effort,
                     **metrics, 'outcome': 'failed' if failed or payload.get('success') is False else 'completed',
                     **({'agent_metrics': agent_metrics} if agent_metrics else {}),
                     **response_usage(payload)})
        if record:
            record(payload.get('usage'), metrics={**metrics, 'model': model or label(requested_model),
                                                 'reasoning_effort': effort})
