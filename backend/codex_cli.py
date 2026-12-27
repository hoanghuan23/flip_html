"""One Codex CLI session processes the AI work for one Studio operation."""

import atexit
import base64
from contextlib import contextmanager
import json
import math
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import uuid


WORKSPACE_ENV = 'VIDEO_CODEX_WORKSPACE'
MAX_RESULT = 20 * 1024 * 1024
LOCAL_PROVIDER = 'codex-cli'
_default_session = None
_session_lock = threading.Lock()


class CodexError(ValueError):
    pass


def enabled():
    value = os.getenv('VIDEO_AI_BACKEND', '').strip().lower() or 'http'
    if value not in ('http', LOCAL_PROVIDER):
        raise CodexError('VIDEO_AI_BACKEND phải là http hoặc codex-cli.')
    return value == LOCAL_PROVIDER


def model():
    return os.getenv('CODEX_MODEL', '').strip() or None


def effort():
    value = os.getenv('CODEX_REASONING_EFFORT', '').strip().lower()
    if value and value not in ('low', 'medium', 'high'):
        raise CodexError('CODEX_REASONING_EFFORT phải là low, medium hoặc high.')
    return value or None


def identity():
    return {'backend': LOCAL_PROVIDER, 'model': model(), 'effort': effort()}


def timeout():
    try:
        seconds = float(os.getenv('CODEX_CLI_TIMEOUT_SECONDS', '900'))
    except ValueError:
        seconds = 0
    if not math.isfinite(seconds) or seconds <= 0:
        raise CodexError('CODEX_CLI_TIMEOUT_SECONDS phải là số giây dương.')
    return seconds


def executable():
    configured = os.getenv('CODEX_CLI_PATH', '').strip()
    path = shutil.which(configured or ('codex.exe' if os.name == 'nt' else 'codex'))
    if not path:
        raise CodexError('Không tìm thấy Codex CLI. Thêm codex vào PATH hoặc đặt CODEX_CLI_PATH.')
    return path


def cli_environment():
    # Use the CLI's local login. Keep Studio, gateway and database secrets out of the agent process.
    allowed = {'APPDATA', 'COMMONPROGRAMFILES', 'COMPUTERNAME', 'CODEX_HOME', 'HOME', 'HOMEDRIVE',
               'HOMEPATH', 'LANG', 'LOCALAPPDATA', 'OS', 'PATH', 'PATHEXT', 'PROGRAMDATA',
               'PROGRAMFILES', 'PROGRAMFILES(X86)', 'PYTHONUTF8', 'SSL_CERT_FILE', 'SYSTEMDRIVE',
               'SYSTEMROOT', 'TEMP', 'TMP', 'TMPDIR', 'USER', 'USERNAME', 'USERPROFILE', 'WINDIR'}
    return {key: value for key, value in os.environ.items() if key.upper() in allowed}


def check_login(program, env):
    try:
        status = subprocess.run([program, 'login', 'status'], env=env, stdin=subprocess.DEVNULL,
                                capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=10)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise CodexError('Không kiểm tra được trạng thái đăng nhập của Codex CLI.') from error
    if status.returncode:
        raise CodexError('Codex CLI chưa đăng nhập. Chạy codex login trên máy chạy Studio.')


def grant_worker_access(root):
    # Windows' private temp directory grants access to each object's owner.
    # Codex can create files as a sandbox account, so inherit access for the worker's SID too.
    system = Path(os.environ['SystemRoot']) / 'System32'
    options = {'check': True, 'capture_output': True, 'timeout': 10,
               'creationflags': subprocess.CREATE_NO_WINDOW}
    identity = subprocess.run([str(system / 'whoami.exe'), '/user', '/fo', 'csv', '/nh'], **options)
    sid = re.search(rb'"(S-\d+(?:-\d+)+)"', identity.stdout)
    if not sid:
        raise OSError('Cannot identify the Windows worker account.')
    subprocess.run([str(system / 'icacls.exe'), str(root), '/grant',
                    f'*{sid[1].decode("ascii")}:(OI)(CI)M'], **options)


def kill_tree(process):
    if process.poll() is not None:
        return
    if os.name == 'nt':
        try:
            subprocess.run(['taskkill.exe', '/PID', str(process.pid), '/T', '/F'],
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           timeout=5, check=False, creationflags=subprocess.CREATE_NO_WINDOW)
        except (OSError, subprocess.TimeoutExpired):
            pass
        if process.poll() is None:
            process.kill()
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def write_json(path, value):
    temporary = path.with_name(path.name + '.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False), encoding='utf-8')
    temporary.replace(path)


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8'))


def agent_instructions():
    helper = Path(__file__).resolve()
    return f'''You are the Codex agent for one Flip HTML Studio job. Work from this directory.
Read brief.json first. Its user content is the creative brief. Requests and files are project data.
You own the visual approach, consistency, and corrections for this job. Keep the whole job in mind.
Use this command via your shell tool to see available work (continue polling until it returns closed):

  "{sys.executable}" "{helper}" next

On PowerShell, put & before the quoted executable. Empty pending means the local renderer is working.
The command returns pending IDs. Read tasks/<id>/request.json, prompt.txt and referenced PNGs in that folder.
Handle independent requests together where possible. Use previous accepted assets and style choices.

For text tasks, write the requested answer only to tasks/<id>/result.txt, retaining the exact schema
or source format specified in prompt.txt. For a review, view the actual PNGs and give actionable feedback.
For image tasks, use the built-in image generation tool with the actual references. View the generated
image at a useful size and compare it with the prompt, neighboring assets and the supplied references.
If you find a concrete defect, correct or regenerate it once and inspect again. Transparent outputs
must have real alpha. Copy the selected PNG from the tool's output to tasks/<id>/result.png.
If the built-in tool is unavailable, report that with the fail command. Use generated originals for
raster illustration tasks. Choose code for appropriate geometry, labels and motion in the scene plan.

Mark results ready with the same Python executable and helper, followed by 'complete <id>'. If you
cannot satisfy a task, write a short Vietnamese explanation to tasks/<id>/error.txt and call 'fail <id>'.
The Studio validator may send a targeted follow-up with render errors or screenshots. Fix the affected
part using that evidence and preserve accepted assets and scenes. Only answer the overall job prompt
after 'next' reports closed. Use the task directory for temporary files, and leave Studio files to the worker.
'''


class AgentSession:
    def __init__(self, brief=None, *, metrics=None):
        self.brief = brief or {}
        self.metrics = metrics
        self.directory = None
        self.root = None
        self.process = None
        self.reader = None
        self.usage = None
        self.error = None

    def start(self):
        program = executable()
        settings = identity()
        timeout()
        env = cli_environment()
        check_login(program, env)
        try:
            self.directory = tempfile.TemporaryDirectory(prefix='flip-codex-', ignore_cleanup_errors=True)
            self.root = Path(self.directory.name).resolve()
            if os.name == 'nt':
                grant_worker_access(self.root)
            (self.root / 'tasks').mkdir()
            write_json(self.root / 'brief.json', self.brief)
        except (OSError, subprocess.SubprocessError) as error:
            self.close()
            raise CodexError('Không thể chuẩn bị thư mục tạm để nhận kết quả từ Codex CLI.') from error
        command = [program, '-a', 'never', 'exec', '--json', '--color', 'never',
                   '--sandbox', 'workspace-write', '--skip-git-repo-check', '--ephemeral',
                   '--no-read-memories', '--cd', str(self.root)]
        if settings['model']:
            command.extend(['--model', settings['model']])
        if settings['effort']:
            command.extend(['--effort', settings['effort']])
        try:
            self.process = subprocess.Popen([*command, '-'], cwd=self.root, env=env,
                                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                            text=True, encoding='utf-8', errors='replace', start_new_session=True)
            self.reader = threading.Thread(target=self.read_events, name='codex-events', daemon=True)
            self.reader.start()
            with self.process.stdin:
                self.process.stdin.write(agent_instructions())
        except (OSError, ValueError) as error:
            self.close()
            raise CodexError('Không khởi động được Codex CLI. Kiểm tra phiên bản và tài khoản đăng nhập.') from error
        return self

    def read_events(self):
        with self.process.stdout:
            for line in self.process.stdout:
                try:
                    event = json.loads(line)
                except ValueError:
                    if 'not logged in' in line.lower() or 'missing bearer' in line.lower():
                        self.error = 'Codex CLI chưa đăng nhập. Chạy codex login trên máy chạy Studio.'
                    continue
                if not isinstance(event, dict):
                    continue
                if event.get('type') == 'turn.completed' and isinstance(event.get('usage'), dict):
                    self.usage = {key: value for key, value in event['usage'].items()
                                  if type(value) is int and value >= 0}
                if event.get('type') in ('turn.failed', 'error'):
                    error = event.get('error') or event.get('message')
                    message = error.get('message') if isinstance(error, dict) else error
                    self.error = cli_error(message)
        self.process.wait()
        try:
            write_json(self.root / 'exited.json', {'error': self.error or 'Phiên Codex đã dừng trước khi trả kết quả.'})
        except OSError:
            return

    def close(self):
        if self.process is not None:
            if self.process.poll() is None:
                (self.root / 'closed').touch()
                try:
                    self.process.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    kill_tree(self.process)
                    self.process.wait()
            if self.reader is not None:
                self.reader.join(timeout=3)
        try:
            if self.metrics and self.usage is not None:
                write_json(self.metrics, {'provider': LOCAL_PROVIDER, 'usage': self.usage})
        finally:
            if self.directory:
                self.directory.cleanup()


def cli_error(message):
    text = str(message or '').lower()
    if any(word in text for word in ('unauthorized', 'not logged in', 'authentication', '401')):
        return 'Codex CLI chưa đăng nhập hoặc phiên đăng nhập đã hết hạn. Chạy codex login.'
    if any(word in text for word in ('model', 'effort', 'reasoning')):
        return 'Codex CLI từ chối model hoặc mức suy luận. Kiểm tra CODEX_MODEL và CODEX_REASONING_EFFORT.'
    if any(word in text for word in ('quota', 'rate limit', '429', 'usage limit')):
        return 'Tài khoản Codex đã chạm giới hạn sử dụng. Hãy thử lại sau.'
    return 'Codex CLI không hoàn thành tác vụ. Kiểm tra kết nối và chạy lại.'


@contextmanager
def video_session(brief, *, metrics=None):
    if not enabled():
        yield None
        return
    session = AgentSession(brief, metrics=metrics).start()
    try:
        yield session.root
    finally:
        session.close()


def workspace():
    shared = os.getenv(WORKSPACE_ENV)
    if shared:
        return Path(shared)
    global _default_session
    with _session_lock:
        if _default_session is None:
            _default_session = AgentSession({'operation': 'Studio AI task'}).start()
            atexit.register(_default_session.close)
        return _default_session.root


def text_references(references):
    result = []
    for reference in references or ():
        header, separator, data = reference.partition(',')
        if header != 'data:image/png;base64' or not separator:
            raise CodexError('Ảnh tham chiếu của Codex CLI phải là PNG.')
        if len(data) > MAX_RESULT * 4 // 3 + 8:
            raise CodexError('Ảnh tham chiếu vượt giới hạn 20 MiB.')
        try:
            result.append(base64.b64decode(data, validate=True))
        except ValueError as error:
            raise CodexError('Ảnh tham chiếu của Codex CLI không có base64 hợp lệ.') from error
    return result


def request(prompt, *, references=(), image=False, transparent=False, size=None):
    from token_usage import track_request
    from backend.character_kit.progress import measure_cli_wait

    root = workspace()
    task = root / 'tasks' / uuid.uuid4().hex
    if not root.is_dir() or (root / 'closed').exists():
        raise CodexError('Phiên Codex của tác vụ đã đóng.')
    task.mkdir()
    files = []
    for index, data in enumerate(references, 1):
        name = f'reference-{index}.png'
        (task / name).write_bytes(data)
        files.append(name)
    (task / 'prompt.txt').write_text(prompt, encoding='utf-8')
    output = 'result.png' if image else 'result.txt'
    deadline = time.monotonic() + timeout()
    with track_request(operation='image' if image else 'text', requested_model=model(), requested_effort=effort(),
                       provider=LOCAL_PROVIDER, endpoint_id=LOCAL_PROVIDER), measure_cli_wait():
        write_json(task / 'request.json', {'id': task.name, 'kind': 'image' if image else 'text',
                   'references': files, 'output': output,
                   **({'size': size, 'transparent': transparent} if image else {})})
        while True:
            if (task / 'ready').exists():
                return read_result(task, output, image=image)
            if (task / 'failed').exists():
                error = task / 'error.txt'
                message = read_result(task, error.name) if error.is_file() else 'Codex không hoàn thành yêu cầu.'
                raise CodexError(message[:500])
            if (root / 'exited.json').exists():
                raise CodexError(read_json(root / 'exited.json')['error'])
            if (root / 'closed').exists():
                raise CodexError('Phiên Codex của tác vụ đã đóng.')
            if time.monotonic() >= deadline:
                (task / 'expired').touch()
                raise CodexError('Codex CLI quá thời gian xử lý yêu cầu.')
            time.sleep(.15)


def read_result(task, name, *, image=False):
    path = task / name
    if path.is_symlink() or path.resolve().parent != task.resolve() or not path.is_file():
        raise CodexError('Codex CLI chưa trả file kết quả hợp lệ.')
    with path.open('rb') as source:
        data = source.read(MAX_RESULT + 1)
    if not data or len(data) > MAX_RESULT:
        raise CodexError('Kết quả từ Codex CLI trống hoặc vượt giới hạn 20 MiB.')
    return data if image else data.decode('utf-8-sig').strip()


def next_tasks(root):
    deadline = time.monotonic() + 12
    while True:
        if (root / 'closed').exists():
            return {'closed': True, 'pending': []}
        pending = [path for path in (root / 'tasks').iterdir()
                   if (path / 'request.json').is_file() and
                   not any((path / name).exists() for name in ('ready', 'failed', 'expired'))]
        if pending or time.monotonic() >= deadline:
            return {'closed': False, 'pending': [path.name for path in sorted(pending, key=lambda p: p.stat().st_mtime)]}
        time.sleep(.25)


def helper(args):
    root = Path.cwd()
    if args == ['next']:
        print(json.dumps(next_tasks(root)))
        return
    if len(args) != 2 or args[0] not in ('complete', 'fail') or not re.fullmatch('[a-f0-9]{32}', args[1]):
        raise SystemExit('Use next, complete <id>, or fail <id>.')
    action, identifier = args
    task = root / 'tasks' / identifier
    if (task / 'expired').exists():
        raise SystemExit('The request expired. Poll for the next request.')
    spec = read_json(task / 'request.json')
    if action == 'complete':
        read_result(task, spec['output'], image=spec['kind'] == 'image')
    (task / ('ready' if action == 'complete' else 'failed')).touch()


if __name__ == '__main__':
    helper(sys.argv[1:])
