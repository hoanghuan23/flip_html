"""Chat tạo nhân vật chạy ở tiến trình riêng, để key của mỗi user không nằm chung trong máy chủ API."""
from contextlib import redirect_stdout
import json
from pathlib import Path
import subprocess
import sys

from .jobs import ROOT


def run_for(user):
    """Trả về hàm chat dùng key của user, cùng kiểu gọi với run_direct_chat."""
    def chat(root, request, *, emit, state=None, job_id=None):
        from .users import worker_env
        process = subprocess.Popen([sys.executable, '-u', '-m', 'backend.character_chat_worker', str(root)], cwd=ROOT,
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                   text=True, encoding='utf-8', env=worker_env(state, job_id, user=user, agent='character'))
        with process:
            process.stdin.write(json.dumps(request))
            process.stdin.close()
            outcome = {'error': 'Tiến trình tạo nhân vật đã dừng. Bấm Chạy tiếp để thử lại.'}
            for line in process.stdout:
                event = json.loads(line)
                if 'usageCall' in event and state is not None:
                    state.save_call(job_id, event['usageCall'])
                elif 'message' in event:
                    emit(event['message'])
                else:
                    outcome = event
        if 'error' in outcome:
            raise ValueError(outcome['error'])
        return outcome['result']
    chat.uses_worker = True
    return chat


def main(root):
    from .character_kit_studio import run_direct_chat
    from token_usage import worker_calls
    protocol = sys.stdout

    def send(**event):
        print(json.dumps(event), file=protocol, flush=True)

    request = json.loads(sys.stdin.read())
    with redirect_stdout(sys.stderr), worker_calls(Path(root) / '_internal', 'character_chat', send):
        try:
            send(result=run_direct_chat(Path(root), request, emit=lambda message: send(message=message)))
        except Exception as error:
            send(error=str(error) or 'Không thể tạo nhân vật.')


if __name__ == '__main__':
    main(sys.argv[1])
