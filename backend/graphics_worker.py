"""Stoppable preview/animation worker; JSON protocol stays separate from logs."""
from contextlib import redirect_stdout
import json
from pathlib import Path
import sys
import traceback
import threading
from urllib.error import HTTPError, URLError

import plant_kurzge as planner
from generate_kurzge import build_preview
from token_usage import collect_usage
from .character_kit.progress import report_characters
from .phase_diagnostics import PhaseDiagnostics


def run(output, mode='complete'):
    protocol = sys.stdout
    protocol_lock=threading.RLock()
    diagnostics = PhaseDiagnostics(output)

    def emit(**event):
        # Child stdout may use a Windows code page that cannot encode Vietnamese.
        with protocol_lock:
            protocol.write(json.dumps(event,ensure_ascii=True)+'\n')
            protocol.flush()

    try:
        if mode not in ('stills', 'complete'):
            raise ValueError('Chế độ dựng không hợp lệ.')
        emit(stage='preparing')
        script = json.loads((output / 'kich_ban.json').read_text(encoding='utf-8'))
        context = json.loads((output / 'render_config.json').read_text(encoding='utf-8'))
        from .still_previews import build_stills, load_stills

        def progress(stage, completed, total):
            event = {'stage': stage, 'completed': completed, 'total': total}
            # Read the manifest in its writer process, before the next PNG can
            # replace an image or change the list of completed assets.
            if stage == 'images':
                event['previews'] = load_stills(output)
            emit(**event)
        with collect_usage(output, 'images' if mode == 'stills' else 'animation', emit,
                           phase_ids=[phase['id'] for phase in script['phases']]), \
                (output / 'render.log').open('a', encoding='utf-8') as log, redirect_stdout(log):
            with report_characters(emit):
                if mode == 'stills':
                    with diagnostics.phase('images'):
                        build_stills(script, output, context, progress)
                    emit(status='succeeded')
                    return
                if not planner.configured():
                    raise ValueError('Thiếu CODEX_API_URL, CODEX_API_TOKEN hoặc CODEX_MODEL.')
                with diagnostics.phase('animation') as phase:
                    fingerprint = build_preview(script, output, planner.request_text,
                                                style_context=context, on_progress=progress, resume=True)
                    phase['fingerprint'] = fingerprint
        emit(stage='checking')
        emit(status='succeeded', fingerprint=fingerprint)
    except HTTPError as error:
        diagnostics.failure(error, phase='graphics')
        traceback.print_exc(file=sys.stderr)
        emit(status='failed', error=f'Dịch vụ AI trả HTTP {error.code}. Hãy thử lại.')
    except (URLError, TimeoutError) as error:
        diagnostics.failure(error, phase='graphics')
        traceback.print_exc(file=sys.stderr)
        emit(status='failed', error='Không kết nối được dịch vụ AI. Hãy kiểm tra máy chủ.')
    except (OSError, ValueError) as error:
        diagnostics.failure(error, phase='graphics')
        traceback.print_exc(file=sys.stderr)
        emit(status='failed', error=str(error) if isinstance(error, ValueError) else 'Không đọc hoặc lưu được đồ họa.')
    except Exception as error:
        diagnostics.failure(error, phase='graphics')
        traceback.print_exc(file=sys.stderr)
        emit(status='failed', error='Không thể dựng đồ họa. Hãy kiểm tra worker.log và thử lại.')


if __name__ == '__main__':
    run(Path(sys.argv[1]), sys.argv[2] if len(sys.argv) > 2 else 'complete')
