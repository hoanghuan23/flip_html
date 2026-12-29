"""Versioned screenplay candidates edited by Codex and validated by existing Python rules."""
import copy
import hashlib
import json
import os
from pathlib import Path
import time

from . import codex_cli as cli
from script_brief import brief_timing_report


def positive_setting(name, default):
    try:
        value = int(os.getenv(name, str(default)))
    except ValueError:
        value = 0
    if value <= 0:
        raise cli.CodexError(f'{name} phải là số nguyên dương.')
    return value


def pointer_parts(path):
    if not isinstance(path, str) or not path.startswith('/') or path == '/':
        raise ValueError('Dùng JSON pointer đến trường cụ thể; không thay toàn bộ candidate.')
    return [part.replace('~1', '/').replace('~0', '~') for part in path[1:].split('/')]


def child(value, part):
    if isinstance(value, list):
        if not part.isascii() or not part.isdigit() or str(int(part)) != part:
            raise ValueError('Chỉ số mảng không hợp lệ.')
        return value[int(part)]
    if not isinstance(value, dict):
        raise ValueError('JSON pointer không trỏ đến object hoặc array.')
    return value[part]


def apply_patches(draft, patches, allowed_paths):
    if not isinstance(patches, list) or not patches or len(patches) > 128:
        raise ValueError('Cần từ 1 đến 128 thay đổi JSON cục bộ.')
    candidate = copy.deepcopy(draft)
    for patch in patches:
        if not isinstance(patch, dict) or patch.get('op') not in ('add', 'replace', 'remove'):
            raise ValueError('Phép sửa phải là add, replace hoặc remove.')
        if set(patch) != ({'op', 'path'} if patch['op'] == 'remove' else {'op', 'path', 'value'}):
            raise ValueError('Phép sửa JSON có trường không hợp lệ.')
        path = patch.get('path')
        parts = pointer_parts(path)
        if (parts in (['phases'], ['assets']) and isinstance(draft.get(parts[0]), list)
                and draft[parts[0]]):
            raise ValueError('Sửa từng cảnh/asset; không thay toàn bộ phases hoặc assets.')
        if allowed_paths and not any(path == prefix or path.startswith(prefix + '/') for prefix in allowed_paths):
            raise ValueError('Phép sửa nằm ngoài phạm vi lỗi đã xác định.')
        parent = candidate
        for part in parts[:-1]:
            parent = child(parent, part)
        leaf = parts[-1]
        if isinstance(parent, list):
            index = len(parent) if leaf == '-' and patch['op'] == 'add' else int(leaf)
            if str(index) != leaf and leaf != '-':
                raise ValueError('Chỉ số mảng không hợp lệ.')
            if index < 0 or index >= len(parent) + (patch['op'] == 'add'):
                raise ValueError('Chỉ số mảng ngoài phạm vi.')
            if patch['op'] == 'add':
                parent.insert(index, copy.deepcopy(patch['value']))
            elif patch['op'] == 'remove':
                parent.pop(index)
            else:
                parent[index] = copy.deepcopy(patch['value'])
        elif isinstance(parent, dict):
            if patch['op'] != 'add' and leaf not in parent:
                raise ValueError('Trường cần sửa không tồn tại.')
            if patch['op'] == 'remove':
                del parent[leaf]
            else:
                parent[leaf] = copy.deepcopy(patch['value'])
        else:
            raise ValueError('Không sửa được trường JSON này.')
    return candidate


class ScriptTask:
    def __init__(self, text, *, original, sources, prompt_suffix, style_context, uploads,
                 extra_validate, finalize, saved_step, map_style, map_cache,
                 whiteboard_presenter, stage, retries, diagnostics_dir=None):
        import plant_kurzge as planner
        from style_capabilities import input_rules

        self.text, self.original = text, original
        self.brief = planner.parse_script_brief(original)
        self.sources = copy.deepcopy(sources)
        self.context = style_context
        self.uploads = uploads
        self.extra_validate, self.finalize = extra_validate, finalize
        self.saved_step, self.map_style, self.map_cache = saved_step, map_style, map_cache
        self.whiteboard_presenter, self.stage = whiteboard_presenter, stage
        self.directory = Path(diagnostics_dir) if diagnostics_dir is not None else None
        self.style_check = input_rules(style_context, include_summary=False)
        self.visual, self.voiceover = (text, '') if sources else planner.split_input(text)
        self.classification = None
        self.prepared = False
        self.kind = 'detailed_script' if sources else 'legacy' if self.voiceover else 'general_script'
        self.research = {'status': 'not_required', 'sources': []}
        self.requires_research_read = False
        self.context_read_offset = 0
        self.requirements = []
        self.draft = None
        self.version = 0
        self.validated_version = None
        self.accepted = None
        self.completed = False
        self.failure = None
        self.rejected = None
        self.report = {}
        self.allowed_paths = []
        self.tool_count = self.read_count = self.read_bytes = self.repairs = self.validations = 0
        self.last_failed_hash = None
        self.no_progress = 0
        self.max_tool_calls = positive_setting('CODEX_SCRIPT_MAX_TOOL_CALLS', 80)
        # A retry budget covers model repairs, while each repair can require a
        # fresh validation after Python normalizes the candidate and may expose
        # another dependent issue.  Reserve one additional validation for that
        # final repaired candidate.  Keep the zero-retry contract strict: the
        # initial candidate gets exactly one validation.
        self.max_validations = positive_setting(
            'CODEX_SCRIPT_MAX_VALIDATIONS',
            1 if retries == 0 else min(retries, 2) + 3)
        self.deadline = time.monotonic() + cli.timeout()
        source_text = self.visual
        if sources and original != text:
            source_text += '\n\nVĂN BẢN NGUỒN CHỐT RANH GIỚI CẢNH\n' + original
        self.rules = planner.mode_prompt(
            self.kind, source_text, prompt_suffix=prompt_suffix + self.style_check,
            voiceover=self.voiceover, single_call=True, sources=sources)
        if not sources:
            self.rules += '\nPHÂN LOẠI TRONG CÙNG TÁC VỤ\n' + planner.VALIDATE_PROMPT.format(user_text='')
            self.rules += '\n'.join(planner.mode_rules(kind) for kind in ('visual_script', 'topic'))

    def event(self, kind, **data):
        if self.directory is not None:
            with (self.directory / 'script_agent_events.jsonl').open('a', encoding='utf-8') as output:
                output.write(json.dumps({'event': kind, 'time': time.time(), 'version': self.version, **data},
                                        ensure_ascii=False, allow_nan=False) + '\n')

    def persist(self):
        if self.directory is not None:
            cli.write_json(self.directory / 'script_agent_candidate.json',
                           {'version': self.version, 'draft': self.draft})
            cli.write_json(self.directory / 'script_agent_report.json', self.report)

    def metrics(self):
        return {'validation_rounds': self.validations, 'semantic_repairs': self.repairs,
                'read_calls': self.read_count, 'read_bytes': self.read_bytes}

    @staticmethod
    def tool_specs():
        def spec(name, description, properties, required):
            return {'type': 'function', 'name': name, 'description': description,
                    'inputSchema': {'type': 'object', 'properties': properties,
                                    'required': required, 'additionalProperties': False}}
        version = {'type': 'integer', 'minimum': 0}
        return [
            spec('script_read', 'Read only task-owned data or a JSON pointer in the current candidate; paginated. '
                 'When reading context, request limit=16000 (tiny context pages are coalesced automatically).',
                 {'resource': {'type': 'string', 'enum': ['input', 'rules', 'context', 'draft', 'report']},
                  'path': {'type': 'string'}, 'offset': {'type': 'integer', 'minimum': 0},
                  'limit': {'type': 'integer', 'minimum': 1, 'maximum': 16000}}, ['resource']),
            spec('script_write', 'Write the initial draft once, then use local JSON patches at the current version. '
                 'For unstructured input, supply classification first. Python prepares research when needed.',
                 {'version': version, 'draft': {'type': 'object'}, 'classification': {'type': 'object'},
                  'patches': {'type': 'array', 'minItems': 1, 'maxItems': 128, 'items': {'type': 'object'}}},
                 ['version']),
            spec('script_validate', 'Run existing Python normalization, rule-based repairs and all validators. '
                 'Read only the affected JSON and repair the remaining semantic errors.',
                 {'version': version}, ['version']),
            spec('script_complete', 'Complete only the latest successfully validated candidate; never skip validation.',
                 {'version': version}, ['version']),
        ]

    def prepare(self):
        import plant_kurzge as planner
        from style_capabilities import input_rules, rejection, visual_issues

        if self.prepared:
            return
        if not self.sources:
            value = self.classification
            if (not isinstance(value, dict) or type(value.get('valid')) is not bool
                    or not isinstance(value.get('reason'), str) or not isinstance(value.get('topic'), str)
                    or value.get('input_type') not in ('general_script', 'visual_script', 'topic', 'legacy', 'detailed_script')
                    or ('image_dependent' in value and type(value['image_dependent']) is not bool)):
                raise ValueError('classification cần valid, reason, topic, input_type và image_dependent hợp lệ.')
            issues = visual_issues(self.context, self.original, value.get('visual_requirements', []))
            if issues:
                raise rejection(self.context, issues)
            # Reuse the same identity/cache contract as the existing classifier.
            value = self.saved_step('classify', [input_rules(self.context) + planner.VALIDATE_PROMPT,
                                                self.original, []], lambda: copy.deepcopy(value))
            if not value['valid'] and planner._can_defer_source_backed_rejection(self.original, value):
                value = planner._accept_source_backed_topic(value)
            if not value['valid']:
                raise planner.InputRejectedError(value['reason'].strip() or 'Nội dung chưa đủ để dựng kịch bản.')
            if value.get('image_dependent'):
                raise planner.InputRejectedError('Nội dung phụ thuộc ảnh; cần bổ sung mô tả bằng chữ.')
            self.kind = value.get('input_type', 'general_script')
            if self.brief.adaptation:
                self.kind = 'general_script'
            if self.kind == 'detailed_script':
                raise planner.InputRejectedError('Hãy ghi rõ từng Phase/Cảnh/Phần và mô tả hình ảnh của từng cảnh.')
            self.requirements = value.get('visual_requirements', [])
        if self.voiceover:
            self.kind = 'legacy'
        elif self.kind == 'legacy':
            self.kind = 'general_script'
        self.research, lookup = planner.prepare_script_research(
            self.kind, self.original, map_style=self.map_style, saved_step=self.saved_step,
            stage=self.stage, deferred_research=planner._has_source_backed_brief(self.original))
        self.requires_research_read = lookup
        self.context_read_offset = 0
        self.prepared = True
        self.stage('generating')

    def check_version(self, value):
        if type(value) is not int or value != self.version:
            raise ValueError(f'Candidate đã thay đổi; dùng version={self.version}.')

    def read(self, args):
        resource = args['resource']
        resources = {'input': self.original, 'rules': self.rules, 'draft': self.draft, 'report': self.report,
                     'context': {'input_type': self.kind, 'prepared': self.prepared, 'research': self.research}}
        if resource not in resources:
            raise ValueError('Tài nguyên nằm ngoài manifest của tác vụ.')
        value = resources[resource]
        if 'path' in args:
            if resource != 'draft':
                raise ValueError('JSON pointer chỉ dùng để đọc candidate.')
            for part in pointer_parts(args['path']):
                value = child(value, part)
        data = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, allow_nan=False)
        offset, limit = args.get('offset', 0), args.get('limit', 12000)
        if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 16000:
            raise ValueError('offset/limit không hợp lệ.')
        # Context is a prepared manifest, not a stream to inspect one hundred
        # bytes at a time. Some models choose an unnecessarily tiny page size;
        # coalesce those reads so pagination cannot consume the whole tool
        # budget before the first draft is written. The returned next_offset is
        # based on the effective size, so the caller can continue normally.
        if resource == 'context' and limit < 4000:
            limit = 8000
        text = data[offset:offset + limit]
        self.read_count += 1
        self.read_bytes += len(text.encode('utf-8'))
        if resource == 'context' and offset == self.context_read_offset:
            self.context_read_offset = min(offset + limit, len(data))
            if self.prepared and self.context_read_offset >= len(data):
                self.requires_research_read = False
        self.event('read', resource=resource, bytes=len(text.encode('utf-8')), offset=offset)
        return {'version': self.version, 'text': text,
                'next_offset': offset + limit if offset + limit < len(data) else None}

    def write(self, args):
        if 'classification' in args:
            if self.prepared and args['classification'] != self.classification:
                raise ValueError('Không phân loại lại nội dung đã chuẩn bị.')
            self.classification = copy.deepcopy(args['classification'])
        self.prepare()
        has_draft, has_patch = 'draft' in args, 'patches' in args
        if has_draft and has_patch:
            raise ValueError('Không gửi draft và patches cùng lúc.')
        if has_draft:
            if self.draft is not None:
                raise ValueError('Đã có candidate; chỉ sửa phần lỗi bằng patches, không sinh lại toàn bộ.')
            if self.requires_research_read:
                raise ValueError('Python đã chuẩn bị research. Đọc context trước khi viết bản nháp.')
            if not isinstance(args['draft'], dict):
                raise ValueError('draft phải là JSON object.')
            candidate = copy.deepcopy(args['draft'])
        elif has_patch:
            if self.draft is None:
                raise ValueError('Chưa có candidate để sửa.')
            candidate = apply_patches(self.draft, args['patches'], self.allowed_paths)
        else:
            if 'classification' not in args:
                raise ValueError('Cần draft, patches hoặc classification.')
            return {'version': self.version, 'input_type': self.kind, 'read_context': True}
        encoded = json.dumps(candidate, ensure_ascii=False, allow_nan=False).encode('utf-8')
        if len(encoded) > cli.MAX_RESULT:
            raise ValueError('Candidate vượt 20 MiB.')
        if candidate == self.draft:
            raise ValueError('Candidate không thay đổi; sửa nguyên nhân được validator báo.')
        self.draft = candidate
        self.version += 1
        self.validated_version = None
        self.accepted = None
        self.repairs += int(has_patch)
        self.event('patch' if has_patch else 'draft', bytes=len(encoded),
                   sha256=hashlib.sha256(encoded).hexdigest())
        self.persist()
        return {'version': self.version, 'input_type': self.kind, 'read_context': self.requires_research_read}

    def validate(self):
        import plant_kurzge as planner
        from style_capabilities import rejection, visual_issues

        if self.draft is None:
            raise ValueError('Chưa có candidate.')
        if self.validated_version == self.version:
            return self.report
        if self.validations >= self.max_validations:
            self.failure = 'Script agent đã hết số vòng kiểm tra/sửa; chưa có kết quả hợp lệ.'
            details = '; '.join(dict.fromkeys(error['message'] for error in self.report.get('errors', [])))
            if details:
                self.failure += f' Lần kiểm tra gần nhất (version={self.report["version"]}): {details}'
            self.report['failure'] = self.failure
            self.persist()
            raise ValueError(self.failure)
        self.validations += 1
        self.allowed_paths = []
        asset_id_map = {}
        timing = None
        draft = copy.deepcopy(self.draft)
        requirements = draft.pop('visual_requirements', self.requirements)
        draft.pop('unsupported_requirements', None)
        self.requirements = requirements
        try:
            if self.style_check:
                issues = visual_issues(self.context, self.original, requirements)
                if issues:
                    raise rejection(self.context, issues)
            reason = draft.get('rejection_reason')
            if isinstance(reason, str) and reason.strip():
                if planner._has_source_backed_brief(self.original):
                    raise ValueError('Brief có chủ đề và nguồn; tạo bản nháp có cảnh báo cho dữ kiện chưa kiểm chứng.')
                raise planner.InputRejectedError(reason)
            script, errors, text_issues, extra_errors = planner.check_script_draft(
                draft, kind=self.kind, sources=self.sources,
                production_notes=planner.document_footer(self.original), original=self.original,
                voiceover=self.voiceover, research=self.research, uploads=self.uploads,
                single_call=True, visual=self.visual, extra_validate=self.extra_validate,
                style_check=self.style_check, style_context=self.context, requirements=requirements,
                map_style=self.map_style, map_cache=self.map_cache,
                whiteboard_presenter=self.whiteboard_presenter, stage=self.stage, finalize=self.finalize)
            timing_errors = planner.brief_timing_errors(script, self.brief)
            if any(error in errors for error in timing_errors):
                timing = brief_timing_report(script, self.brief)
            if (isinstance(self.draft.get('assets'), list) and isinstance(script.get('assets'), list)
                    and len(self.draft['assets']) == len(script['assets'])):
                asset_id_map = {before['id']: after['id'] for before, after in zip(self.draft['assets'], script['assets'])
                                if isinstance(before, dict) and isinstance(before.get('id'), str)
                                and before['id'] != after['id']}
            if errors and planner._repair_prompt(script, text_issues, self.visual, errors) is not None:
                self.allowed_paths = [f'/phases/{pid - 1}/{field}' + (f'/{index}/text' if index is not None else '')
                                      for pid, field, index in text_issues]
            elif errors and extra_errors:
                _, targets = planner._motion_repair_prompt(script, errors)
                self.allowed_paths = list(dict.fromkeys(f'/phases/{pid - 1}/character_media' for pid, _ in targets))
            # Keep the Python-normalized candidate and semantic metadata for subsequent edits.
            normalized = {**script, 'input_validated': draft.get('input_validated'),
                          'visual_requirements': requirements}
            if normalized != self.draft:
                self.draft = normalized
                self.version += 1
            if not errors:
                self.validated_version = self.version
                self.accepted = copy.deepcopy(script)
        except planner.InputRejectedError:
            raise
        except (ValueError, KeyError, TypeError, IndexError, AttributeError) as error:
            errors = [str(error)]
        signature = hashlib.sha256(json.dumps([self.draft, errors], sort_keys=True,
                                              ensure_ascii=False, allow_nan=False).encode()).hexdigest()
        self.no_progress = self.no_progress + 1 if signature == self.last_failed_hash and errors else 0
        self.last_failed_hash = signature if errors else None
        if self.no_progress >= 2:
            self.failure = 'Script agent lặp lại cùng candidate và lỗi; đã dừng để tránh vòng lặp.'
        self.report = {'version': self.version, 'valid': not errors,
                       'asset_id_map': asset_id_map,
                       'errors': [{'code': 'script_validation', 'message': message,
                                   'scope': 'local' if self.allowed_paths else 'script',
                                   'paths': self.allowed_paths} for message in errors],
                       'remaining_validations': self.max_validations - self.validations}
        if timing is not None:
            self.report['timing'] = timing
        self.event('validation', errors=len(errors), paths=self.allowed_paths,
                   remaining_validations=self.report['remaining_validations'],
                   timing_total=timing['total_seconds'] if timing else None)
        self.persist()
        return self.report

    def call(self, name, args):
        import plant_kurzge as planner

        names = {'script_read': {'resource', 'path', 'offset', 'limit'},
                 'script_write': {'version', 'draft', 'classification', 'patches'},
                 'script_validate': {'version'}, 'script_complete': {'version'}}
        if name not in names or not isinstance(args, dict) or set(args) - names[name]:
            raise ValueError('Công cụ/tham số nằm ngoài phạm vi script task.')
        self.tool_count += 1
        if time.monotonic() > self.deadline or self.tool_count > self.max_tool_calls:
            self.failure = 'Script task đã hết ngân sách thời gian/công cụ.'
            raise ValueError(self.failure)
        if name == 'script_read':
            return self.read(args)
        self.check_version(args.get('version'))
        if self.completed or self.failure or self.rejected:
            raise ValueError('Script task đã kết thúc.')
        try:
            if name == 'script_write':
                return self.write(args)
            if name == 'script_validate':
                return self.validate()
            if self.validated_version != self.version or self.accepted is None:
                raise ValueError('Cần validate thành công phiên bản mới nhất trước khi complete.')
            self.completed = True
            self.event('complete')
            return {'completed': True, 'version': self.version}
        except planner.InputRejectedError as error:
            self.rejected = str(error)
            self.report = {'version': self.version, 'rejected': True, 'reason': self.rejected}
            self.persist()
            return self.report

    def result(self):
        from script_analysis import InputRejectedError

        if self.rejected:
            raise InputRejectedError(self.rejected)
        if self.failure:
            raise ValueError(self.failure)
        if not self.completed or self.validated_version != self.version or self.accepted is None:
            errors = self.report.get('errors', [])
            if errors:
                details = '; '.join(dict.fromkeys(error['message'] for error in errors))
                raise cli.CodexError('Kịch bản chưa qua validator Python: ' + details)
            raise cli.CodexError('Codex chưa hoàn tất kịch bản đã qua validator Python.')
        return copy.deepcopy(self.accepted)


def generate_with_agent(text, *, layout_error, known_issues, **kwargs):
    from style_capabilities import rejection
    from .codex_script_session import run_script_agent
    from script_analysis import InputRejectedError

    if not kwargs['original'].strip():
        raise InputRejectedError('Nội dung đầu vào trống.')
    if known_issues:
        raise rejection(kwargs['style_context'], known_issues)
    if layout_error:
        raise layout_error
    task = ScriptTask(text, **kwargs)
    kwargs['stage']('generating')
    instructions = '''
Use script_write to create one candidate, script_validate to run Python checks, and
script_write with versioned JSON patches to correct only remaining semantic defects.
Never resend this prompt, replace an existing draft, or rewrite unaffected scenes.
Python restores source data, normalizes JSON, fills deterministic fields, computes
timing, binds characters and validates style capabilities. Do not do those jobs yourself.
Include input_validated=true in a sufficient draft, or rejection_reason for insufficient
source content. Include visual_requirements required by the selected style.
For unstructured input, send classification {valid,reason,topic,input_type,image_dependent,
visual_requirements} through script_write in this same task; no separate classification turn.
For topic/research, write classification first, read all prepared context pages, then
write the initial draft using Python's research. Never search for sources or presets yourself.
After each validation use its returned version. Read affected JSON with script_read/path.
For a timing error, use report.timing to find each scene's speech, reading and visual
limits. Python preserves existing duration and action/character_media end times.
Shortening voiceover alone does not shrink an already normalized duration. Patch the
affected duration and related visual end times together, allowing enough time for
all remaining content. Plan repairs within remaining_validations; stop when it is zero.
If a report has local paths, edit only those paths. Broaden edits only for actual
dependencies reported by the validator. Respect all original scene boundaries,
speech, data, style rules, asset identity and continuity. Call script_complete on the
latest valid version before returning. Stop on rejection or exhausted budgets.
All available data belongs to this task. Tools accept resource IDs, not filesystem paths.
'''
    return run_script_agent(task.rules + instructions, task)
