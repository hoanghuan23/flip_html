"""Private worker protocol: stage/terminal JSON lines, never credentials."""
import hashlib
import json
from pathlib import Path
import sys
from urllib.error import HTTPError, URLError

import plant_kurzge as planner
from script_analysis import parse_detailed
from .illustrations import attach_events, validate_events
from .scripts import project_script, validate_for_ui
from .state import read_worker_input
from .phase_diagnostics import PhaseDiagnostics
from token_usage import collect_usage


def emit(**event):
    # The parent reads JSON with UTF-8, but Windows child stdout can default to
    # a legacy code page that cannot encode Vietnamese error messages.
    print(json.dumps(event, ensure_ascii=True), flush=True)


def run(directory):
    with collect_usage(directory, 'script', emit):
        run_script(directory)


def run_script(directory):
    diagnostics = PhaseDiagnostics(directory)
    try:
        content = (directory / 'input.txt').read_text(encoding='utf-8')
        metadata = read_worker_input(directory)
        from render_style import load_render_style, script_planning_rules
        from style_capabilities import input_issues, kit_enabled, rejection
        context_path = directory / 'render_config.json'
        context = (json.loads(context_path.read_text(encoding='utf-8')) if context_path.exists()
                   else load_render_style(metadata['styleId']) if metadata.get('styleId') else None)
        references_path = directory / 'references.json'
        references = json.loads(references_path.read_text(encoding='utf-8')) if references_path.exists() else []
        if not planner.configured():
            if issues := input_issues(context, content, references):
                raise rejection(context, issues)
            raise ValueError('Thiếu cấu hình CODEX_API_URL, CODEX_API_TOKEN hoặc CODEX_MODEL trên máy chủ.')
        prompt_suffix = script_planning_rules(context)
        from character_media import bind_script, script_prompt, validate_motion_cues
        use_kits = context is not None and kit_enabled(context)
        import whiteboard
        host = whiteboard.presenter() if whiteboard.enabled(context) else None
        lesson = whiteboard.lesson_text(content, context)
        if use_kits:
            prompt_suffix += script_prompt(lesson, context)

        def validate_script(script):
            errors = validate_for_ui(script)
            if errors:
                return errors
            if use_kits:
                try:
                    bind_script(script, lesson, context, strict=True)
                    if host:
                        whiteboard.validate_plan(script, host)
                    validate_motion_cues(script)
                except ValueError as error:
                    return [str(error)]
            return []

        saved_path = directory / 'saved_steps.json'
        saved = json.loads(saved_path.read_text(encoding='utf-8')) if saved_path.is_file() else {}

        def saved_step(name, identity, compute):
            """Đầu vào, model và prompt không đổi thì dùng lại JSON đã lưu, không gọi AI."""
            provider = planner.request_identity()
            parts = provider if isinstance(provider, list) else [provider]
            key = hashlib.sha256(json.dumps([name, *parts, *identity], ensure_ascii=False).encode()).hexdigest()
            if key in saved:
                data = saved[key]
            else:
                data = compute()
                # Kết quả từ chối hoặc lỗi mạng phải được thử lại ở lần sau.
                if data.get('valid') is False or data == planner.RESEARCH_UNAVAILABLE:
                    return data
            emit(savedStep={'name': name, 'hash': key, 'data': data})
            return data

        def finalize_script(script):
            if voices := (context or {}).get('preset', {}).get('character_voices'):
                script['character_voices'] = dict(voices)
            attach_events(script, parse_detailed(content), references,
                          content=planner.parse_script_brief(content).scene_text)
            if host:
                whiteboard.apply_stage(script, host=host)
            validate_events(script, references)
            project_script(script)

        # Runtime-owned whiteboard layers must be installed exactly once after
        # the agent candidate is accepted. If the agent called this finalizer
        # while validating, the second apply_stage would reject its own host.
        agent_finalize = finalize_script
        if planner.codex_cli.enabled() and planner.codex_cli.script_agent_enabled():
            agent_finalize = None

        with diagnostics.phase('script') as phase:
            script = planner.generate_script(
                content, on_stage=lambda stage: (emit(stage=stage), phase.update(lastStage=stage)),
                extra_validate=validate_script, prompt_suffix=prompt_suffix, saved_step=saved_step,
                style_context=context, uploads=references, map_cache=directory / 'maps',
                whiteboard_presenter=host is not None,
                finalize=agent_finalize, diagnostics_dir=directory,
            )
        # Check once more at the publication boundary, including the legacy HTTP path.
        with diagnostics.phase('script_finalize'):
            finalize_script(script)
        emit(stage='saving')
        temporary = directory / 'kich_ban.tmp'
        with diagnostics.phase('script_publish'):
            temporary.write_text(json.dumps(script, ensure_ascii=False, indent=2, allow_nan=False) + '\n',
                                 encoding='utf-8')
            temporary.replace(directory / 'kich_ban.json')
        emit(status='succeeded')
    except planner.InputRejectedError as error:
        diagnostics.failure(error, phase='script')
        emit(status='rejected', error=str(error))
    except HTTPError as error:
        diagnostics.failure(error, phase='script')
        emit(status='failed', error=f'Dịch vụ AI trả HTTP {error.code}. Hãy thử lại.')
    except (URLError, TimeoutError) as error:
        diagnostics.failure(error, phase='script')
        emit(status='failed', error='Không kết nối được dịch vụ AI. Hãy kiểm tra kết nối máy chủ và thử lại.')
    except OSError as error:
        diagnostics.failure(error, phase='script')
        emit(status='failed', error='Không thể đọc hoặc lưu file kịch bản trên máy chủ.')
    except ValueError as error:
        diagnostics.failure(error, phase='script')
        emit(status='failed', error=str(error))
    except Exception as error:
        diagnostics.failure(error, phase='script')
        emit(status='failed', error='Không thể tạo kịch bản. Hãy kiểm tra cấu hình dịch vụ AI.')


if __name__ == '__main__':
    run(Path(sys.argv[1]))
