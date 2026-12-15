"""Private worker protocol: stage/terminal JSON lines, never credentials."""
import json
from pathlib import Path
import sys
from urllib.error import HTTPError, URLError

import plant_kurzge as planner
from script_analysis import parse_detailed
from .illustrations import attach_events, validate_events
from .scripts import project_script, validate_for_ui
from token_usage import collect_usage


def emit(**event):
    # The parent reads JSON with UTF-8, but Windows child stdout can default to
    # a legacy code page that cannot encode Vietnamese error messages.
    print(json.dumps(event, ensure_ascii=True), flush=True)


def run(directory):
    with collect_usage(directory, 'script', emit):
        run_script(directory)


def run_script(directory):
    try:
        if not all((planner.API_URL, planner.API_KEY, planner.MODEL)):
            raise ValueError('Thiếu cấu hình CODEX_API_URL, CODEX_API_TOKEN hoặc CODEX_MODEL trên máy chủ.')
        content = (directory / 'input.txt').read_text(encoding='utf-8')
        metadata_path = directory / 'job.json'
        metadata = json.loads(metadata_path.read_text(encoding='utf-8')) if metadata_path.exists() else {}
        from render_style import script_planning_rules
        context_path = directory / 'render_config.json'
        context = json.loads(context_path.read_text(encoding='utf-8')) if context_path.exists() else metadata.get('styleId')
        prompt_suffix = script_planning_rules(context)
        from character_media import script_prompt, bind_script
        style_id = context.get('id') if isinstance(context, dict) else context
        if style_id:
            prompt_suffix += script_prompt(content, style_id)

        def validate_script(script):
            errors = validate_for_ui(script)
            if errors:
                return errors
            if style_id:
                try:
                    bind_script(script, content, style_id, strict=True)
                except ValueError as error:
                    return [str(error)]
            return []

        script = planner.generate_script(
            content, on_stage=lambda stage: emit(stage=stage),
            extra_validate=validate_script, prompt_suffix=prompt_suffix,
        )
        references_path = directory / 'references.json'
        references = json.loads(references_path.read_text(encoding='utf-8')) if references_path.exists() else []
        attach_events(script, parse_detailed(content), references, content=content)
        validate_events(script, references)
        project_script(script)
        emit(stage='saving')
        temporary = directory / 'kich_ban.tmp'
        temporary.write_text(json.dumps(script, ensure_ascii=False, indent=2, allow_nan=False) + '\n',
                             encoding='utf-8')
        temporary.replace(directory / 'kich_ban.json')
        emit(status='succeeded')
    except planner.InputRejectedError as error:
        emit(status='rejected', error=str(error))
    except HTTPError as error:
        emit(status='failed', error=f'Dịch vụ AI trả HTTP {error.code}. Hãy thử lại.')
    except (URLError, TimeoutError):
        emit(status='failed', error='Không kết nối được dịch vụ AI. Hãy kiểm tra kết nối máy chủ và thử lại.')
    except OSError:
        emit(status='failed', error='Không thể đọc hoặc lưu file kịch bản trên máy chủ.')
    except ValueError as error:
        emit(status='failed', error=str(error))
    except Exception:
        emit(status='failed', error='Không thể tạo kịch bản. Hãy kiểm tra cấu hình dịch vụ AI.')


if __name__ == '__main__':
    run(Path(sys.argv[1]))
