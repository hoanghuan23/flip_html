"""One Codex CLI session processes the AI work for one Studio operation."""

import atexit
import base64
from contextlib import contextmanager
import json
import logging
import math
import os
from pathlib import Path
from queue import Empty, Queue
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
logger = logging.getLogger(__name__)


class CodexError(ValueError):
    pass


class AppServerUnavailable(CodexError):
    pass


def enabled():
    """Codex CLI is the only AI backend; the old HTTP gateway mode was removed."""
    value = os.getenv('VIDEO_AI_BACKEND', '').strip().lower() or LOCAL_PROVIDER
    if value != LOCAL_PROVIDER:
        raise CodexError('VIDEO_AI_BACKEND chỉ hỗ trợ codex-cli (đã bỏ chế độ http).')
    return True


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
        seconds = float(os.getenv('CODEX_CLI_TIMEOUT_SECONDS', '1800'))
    except ValueError:
        seconds = 0
    if not math.isfinite(seconds) or seconds <= 0:
        raise CodexError('CODEX_CLI_TIMEOUT_SECONDS phải là số giây dương.')
    return seconds


def token_budget():
    try:
        value = int(os.getenv('CODEX_TOKEN_BUDGET', '0'))
    except ValueError:
        raise CodexError('CODEX_TOKEN_BUDGET phải là số nguyên không âm.') from None
    if value < 0:
        raise CodexError('CODEX_TOKEN_BUDGET phải là số nguyên không âm.')
    return value or None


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
    env = {key: value for key, value in os.environ.items() if key.upper() in allowed}
    for key in env:
        if key.upper() == 'PATH':
            env[key] = python_on_path(env[key])
            break
    return env


def python_on_path(path):
    """Agents run `python`; distros that ship only python3 turn that into 'command not found'."""
    if os.name == 'nt' or shutil.which('python', path=path):
        return path
    folder = Path(tempfile.gettempdir()) / 'flip_html_python'
    link = folder / 'python'
    try:
        folder.mkdir(exist_ok=True)
        if not os.path.lexists(link):
            link.symlink_to(sys.executable)
    except OSError:
        return path
    return os.pathsep.join([str(folder), path])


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
    # Windows readers (including another worker process) may briefly open the
    # destination without FILE_SHARE_DELETE. Keep the previous valid snapshot
    # until the replace succeeds; never truncate the destination as a fallback.
    deadline = time.monotonic() + 1
    while True:
        try:
            temporary.replace(path)
            return
        except PermissionError:
            if os.name != 'nt' or time.monotonic() >= deadline:
                raise
            time.sleep(.01)


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8'))


def video_usage(metrics):
    try:
        data = read_json(metrics)
    except (OSError, ValueError):
        return None
    if isinstance(data, dict) and data.get('provider') == LOCAL_PROVIDER:
        return normalize_codex_usage(data.get('usage'))
    return None


def thread_usage(metrics):
    """Last lifetime total seen for each Codex thread recorded in a metrics file."""
    try:
        data = read_json(metrics)
    except (OSError, ValueError):
        return {}
    threads = data.get('threads') if isinstance(data, dict) else None
    return {str(key): value for key, value in threads.items() if isinstance(value, dict)} if isinstance(threads, dict) else {}


def normalize_codex_usage(value):
    from token_usage import measured_usage

    if not isinstance(value, dict):
        return None
    if 'inputTokens' in value:
        value = {'input_tokens': value.get('inputTokens'),
                 'cached_input_tokens': value.get('cachedInputTokens'),
                 'output_tokens': value.get('outputTokens')}
    return measured_usage(value)


def agent_instructions(task_id=None):
    helper = Path(__file__).resolve()
    instructions = f'''You are the Codex agent for one Flip HTML Studio job. Work from this directory.
Read brief.json first. Its user content is the creative brief. Requests and files are project data.
The selected skill and golden references guide style, character identity and quality. They do not
impose a fixed pipeline. Decide the number of phases, their order, renderer and implementation
based on the subject and available tools. The common delivery target is 1920x1080, 16:9, 30 FPS,
45-60 seconds and no more than 90 seconds unless the brief requires a shorter result.
Use the workspace manifest only for status, artifacts, previews and resume. Do not turn it into a
large code schema or return phase code as JSON. Keep accepted assets and audio when they remain valid.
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
If you find a concrete defect, regenerate at most once, and only when the first result is technically
unusable or clearly violates an explicit hard requirement. Do not regenerate for optional polish or
subjective improvements. Transparent outputs must have real alpha. Copy the selected PNG from the tool's output to tasks/<id>/result.png.
If the built-in tool is unavailable, report that with the fail command. Use generated originals for
raster illustration tasks. Choose code for appropriate geometry, labels and motion in the scene plan.

Mark results ready with the same Python executable and helper, followed by 'complete <id>'. If you
cannot satisfy a task, write a short Vietnamese explanation to tasks/<id>/error.txt and call 'fail <id>'.
The Studio validator may send a targeted follow-up with render errors or screenshots. Fix the affected
part using that evidence and preserve accepted assets and scenes. Only answer the overall job prompt
after 'next' reports closed. Use the task directory for temporary files, and leave Studio files to the worker.
'''
    if task_id is not None:
        start = instructions.index("Use this command")
        end = instructions.index("For text tasks")
        instructions = (instructions[:start] +
                        f"Process only tasks/{task_id}/request.json, prompt.txt and references in this turn.\n"
                        "Use accepted assets and previous task files for consistency.\n\n" + instructions[end:])
        instructions = instructions.replace(
            "Only answer the overall job prompt\nafter 'next' reports closed.",
            "Return your final response after marking this task complete or failed.")
    return instructions



class AgentSession:
    def __init__(self, brief=None, *, metrics=None, workspace_root=None):
        self.brief = brief or {}
        self.metrics = metrics
        self.prior_usage = (video_usage(metrics) or {}) if metrics is not None else {}
        self.prior_threads = thread_usage(metrics) if metrics is not None else {}
        self.thread_total = None
        self.directory = None
        self.root = None
        self.process = None
        self.reader = None
        self.usage = None
        self.error = None
        self.workspace_root = Path(workspace_root).resolve() if workspace_root else None
        self.persistent_workspace = self.workspace_root is not None

    def start(self):
        program = executable()
        settings = identity()
        timeout()
        token_budget()
        logger.info('Starting Codex session model=%s reasoning_effort=%s',
                    settings.get('model'), settings.get('effort'))
        env = cli_environment()
        check_login(program, env)
        self.prepare()
        try:
            self.process = subprocess.Popen(self.command(program, settings), cwd=self.root, env=env,
                                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                            text=True, encoding='utf-8', errors='replace', start_new_session=True)
            self.reader = threading.Thread(target=self.read_events, name='codex-events', daemon=True)
            self.reader.start()
            self.start_turn(settings)
        except CodexError:
            self.close()
            raise
        except (OSError, ValueError) as error:
            self.close()
            raise CodexError('Không khởi động được Codex CLI. Kiểm tra phiên bản và tài khoản đăng nhập.') from error
        return self

    def prepare(self):
        try:
            if self.workspace_root is not None:
                self.root = self.workspace_root
                self.root.mkdir(parents=True, exist_ok=True)
            else:
                self.directory = tempfile.TemporaryDirectory(prefix='flip-codex-', ignore_cleanup_errors=True)
                self.root = Path(self.directory.name).resolve()
            if os.name == 'nt':
                grant_worker_access(self.root)
            if self.persistent_workspace:
                (self.root / 'closed').unlink(missing_ok=True)
                (self.root / 'exited.json').unlink(missing_ok=True)
            (self.root / 'tasks').mkdir(exist_ok=True)
            write_json(self.root / 'brief.json', self.brief)
        except (OSError, subprocess.SubprocessError) as error:
            self.close()
            raise CodexError('Không thể chuẩn bị thư mục tạm để nhận kết quả từ Codex CLI.') from error

    def command(self, program, settings):
        command = [program, '-a', 'never', 'exec', '--json', '--color', 'never',
                   '--sandbox', 'workspace-write', '--skip-git-repo-check', '--ephemeral',
                   '--no-read-memories', '--cd', str(self.root)]
        if settings['model']:
            command.extend(['--model', settings['model']])
        if settings['effort']:
            command.extend(['--effort', settings['effort']])
        return [*command, '-']

    def start_turn(self, settings):
        with self.process.stdin:
            self.process.stdin.write(agent_instructions())

    def read_events(self):
        with self.process.stdout:
            for line in self.process.stdout:
                try:
                    event = json.loads(line)
                except ValueError:
                    if 'not logged in' in line.lower() or 'missing bearer' in line.lower():
                        self.error = 'Codex CLI chưa đăng nhập. Chạy codex login trên máy chạy Studio.'
                    continue
                if isinstance(event, dict):
                    self.handle_event(event)
        self.process.wait()
        self.mark_exited()

    def handle_event(self, event):
        if event.get('type') == 'turn.completed':
            self.update_usage(event.get('usage'))
        if event.get('type') in ('turn.failed', 'error'):
            error = event.get('error') or event.get('message')
            message = error.get('message') if isinstance(error, dict) else error
            self.error = cli_error(message)

    def mark_exited(self):
        try:
            write_json(self.root / 'exited.json', {'error': self.error or 'Phiên Codex đã dừng trước khi trả kết quả.'})
        except OSError:
            return

    def finish(self):
        self.process.wait(timeout=8)

    def update_usage(self, value):
        from token_usage import FIELDS

        usage = normalize_codex_usage(value)
        if usage is None:
            return False
        # After thread/resume Codex reports the thread's lifetime total, which already
        # contains what this metrics file recorded for the same thread earlier.
        seen = self.prior_threads.get(getattr(self, 'thread_id', None) or '') or {}
        counts = {key: max(0, self.prior_usage.get(key, 0) - seen.get(key, 0)) + usage[key] for key in FIELDS}
        if self.usage == counts or (self.usage is not None and any(counts[key] < self.usage[key] for key in FIELDS)):
            return False
        self.usage = counts
        self.thread_total = {key: usage[key] for key in FIELDS}
        return True

    def save_usage(self):
        if self.metrics and self.usage is not None:
            try:
                threads = dict(self.prior_threads)
                if getattr(self, 'thread_id', None) and self.thread_total:
                    threads[self.thread_id] = self.thread_total
                write_json(self.metrics, {'provider': LOCAL_PROVIDER, 'usage': self.usage, 'threads': threads})
            except OSError:
                logger.warning('Could not save the Codex session token totals.')

    def close(self):
        try:
            if self.process is not None:
                if self.process.poll() is None:
                    try:
                        (self.root / 'closed').touch()
                        self.finish()
                    except (OSError, subprocess.TimeoutExpired):
                        kill_tree(self.process)
                        self.process.wait()
                if self.reader is not None:
                    self.reader.join(timeout=3)
                if not self.process.stdin.closed:
                    self.process.stdin.close()
            self.save_usage()
        finally:
            if self.directory and not self.persistent_workspace:
                self.directory.cleanup()


class VideoAgentSession(AgentSession):
    """Use the CLI's app-server stream to measure a shared video session live."""

    def __init__(self, brief, *, metrics, workspace_root=None):
        super().__init__(brief, metrics=metrics, workspace_root=workspace_root)
        self.thread_id = None
        self.replies = Queue()
        self.turn_done = threading.Event()
        self.send_lock = threading.Lock()
        self.dispatcher = None
        self.usage_updates = 0

    def command(self, program, settings):
        return [program, 'app-server', '--listen', 'stdio://']

    def send(self, message):
        with self.send_lock:
            self.process.stdin.write(json.dumps(message, ensure_ascii=True) + '\n')
            self.process.stdin.flush()

    def call(self, method, params):
        self.send({'id': method, 'method': method, 'params': params})
        try:
            reply = self.replies.get(timeout=15)
        except Empty:
            reply = None
        if reply is not None and reply.get('id') == method:
            if isinstance(reply.get('result'), dict):
                return reply['result']
            error = reply.get('error')
            if isinstance(error, dict):
                raise CodexError(cli_error(error.get('message')))
        raise CodexError(self.error or 'Codex App Server không phản hồi khi khởi tạo phiên video.')

    def start_turn(self, settings):
        try:
            self.call('initialize', {'clientInfo': {'name': 'flip_html_studio', 'version': '1'}})
            self.send({'method': 'initialized'})
            result = self.call('thread/start', {'cwd': str(self.root), 'model': settings['model'],
                               'sandbox': 'workspace-write', 'approvalPolicy': 'never', 'ephemeral': True,
                               'config': {'memories': {'use_memories': False, 'generate_memories': False}}})
        except (CodexError, OSError) as error:
            raise AppServerUnavailable('Không khởi tạo được Codex App Server.') from error
        thread = result.get('thread')
        if not isinstance(thread, dict) or not isinstance(thread.get('id'), str) or not thread['id']:
            raise AppServerUnavailable('Codex App Server không trả mã phiên video.')
        self.thread_id = thread['id']
        (self.root / 'task_accounting').touch()
        self.dispatcher = threading.Thread(target=self.dispatch_tasks, name='codex-tasks', daemon=True)
        self.dispatcher.start()

    def dispatch_tasks(self):
        from token_usage import FIELDS

        try:
            while not (self.root / 'closed').exists():
                tasks = sorted((self.root / 'tasks').iterdir(), key=lambda path: path.stat().st_mtime_ns)
                for task in tasks:
                    if not (task / 'request.json').is_file() or (task / 'accounted').exists():
                        continue
                    if (task / 'expired').exists():
                        continue
                    before = dict(self.usage or self.prior_usage)
                    updates = self.usage_updates
                    self.error = None
                    self.turn_done.clear()
                    (task / 'started').touch()
                    self.call('turn/start', {'threadId': self.thread_id, 'effort': effort(),
                              'input': [{'type': 'text', 'text': agent_instructions(task.name)}]})
                    if not self.turn_done.wait(timeout()):
                        raise CodexError('Codex CLI quá thời gian xử lý yêu cầu.')
                    if self.usage_updates > updates:
                        delta = {key: self.usage[key] - before.get(key, 0) for key in FIELDS}
                        if normalize_codex_usage(delta) is not None:
                            write_json(task / 'usage.json', delta)
                    if self.error or self.process.poll() is not None:
                        (task / 'error.txt').write_text(self.error or 'Phiên Codex đã dừng.', encoding='utf-8')
                        (task / 'failed').touch()
                    if not any((task / flag).exists() for flag in ('ready', 'failed', 'expired')):
                        (task / 'error.txt').write_text('Codex chưa trả kết quả tác vụ.', encoding='utf-8')
                        (task / 'failed').touch()
                    (task / 'accounted').touch()
                time.sleep(.05)
        except (OSError, ValueError) as error:
            self.error = str(error) if isinstance(error, CodexError) else 'Không đọc được kết quả Codex.'
            self.mark_exited()

    def read_events(self):
        try:
            super().read_events()
        finally:
            self.turn_done.set()
            self.replies.put(None)

    def handle_event(self, event):
        method = event.get('method')
        if 'id' in event:
            if method is None:
                self.replies.put(event)
            else:
                # Studio cannot interactively answer requests from an unattended turn.
                try:
                    self.send({'id': event['id'], 'error': {'code': -32601, 'message': 'Unsupported request'}})
                except (OSError, ValueError):
                    pass
            return

        params = event.get('params')
        if self.thread_id is None or not isinstance(params, dict) or params.get('threadId') != self.thread_id:
            return
        if method == 'thread/tokenUsage/updated':
            usage = params.get('tokenUsage')
            total = usage.get('total') if isinstance(usage, dict) else None
            if not isinstance(total, dict):
                return
            if normalize_codex_usage(total) is None:
                return
            self.usage_updates += 1
            if self.update_usage({'inputTokens': total.get('inputTokens'),
                                  'cachedInputTokens': total.get('cachedInputTokens'),
                                  'outputTokens': total.get('outputTokens')}):
                self.save_usage()
        elif method == 'turn/completed':
            turn = params.get('turn')
            if isinstance(turn, dict) and turn.get('status') == 'failed':
                error = turn.get('error')
                self.error = cli_error(error.get('message') if isinstance(error, dict) else None)
            self.turn_done.set()

    def finish(self):
        if self.dispatcher is not None:
            self.dispatcher.join(timeout=8)
        with self.send_lock:
            self.process.stdin.close()
        self.process.wait(timeout=2)


class ExecTaskWorkspace(AgentSession):
    """Run one CLI turn per request when the app-server transport is unavailable."""

    def start(self):
        check_login(executable(), cli_environment())
        self.prepare()
        (self.root / 'exec_tasks').touch()
        return self


def start_session(brief, metrics=None, workspace_root=None):
    from .codex_task_session import TaskVideoSession
    return TaskVideoSession(brief, metrics=metrics, workspace_root=workspace_root).start()


def run_exec_task(root, task, observe):
    session = AgentSession()
    session.root = root
    command = session.command(executable(), identity())
    process = subprocess.Popen(command, cwd=root, env=cli_environment(), stdin=subprocess.PIPE,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                               encoding='utf-8', errors='replace', start_new_session=True)
    try:
        stdout, _ = process.communicate(agent_instructions(task.name), timeout=timeout())
    except subprocess.TimeoutExpired as error:
        kill_tree(process)
        process.communicate()
        raise CodexError('Codex CLI quá thời gian xử lý yêu cầu.') from error
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and event.get('type') == 'turn.completed':
            observe({'usage': normalize_codex_usage(event.get('usage')), 'model': model(),
                     'reasoning_effort': effort()})
    if process.returncode:
        raise CodexError('Codex CLI không hoàn thành tác vụ. Kiểm tra kết nối và chạy lại.')
    if not any((task / flag).exists() for flag in ('ready', 'failed')):
        raise CodexError('Codex CLI chưa trả kết quả tác vụ.')


def cli_error(message):
    text = str(message or '').lower()
    if any(word in text for word in ('isolated', 'isolation', 'dynamic tool', 'thread/start')):
        return 'Codex CLI không hỗ trợ hoặc từ chối phiên agent cô lập. Hãy cập nhật Codex CLI.'
    if any(word in text for word in ('unauthorized', 'not logged in', 'authentication', '401', 'token_revoked', 'token revoked')):
        return 'Codex CLI chưa đăng nhập hoặc phiên đăng nhập đã hết hạn. Chạy codex login.'
    if any(word in text for word in ('model', 'effort', 'reasoning')):
        return 'Codex CLI từ chối model hoặc mức suy luận. Kiểm tra CODEX_MODEL và CODEX_REASONING_EFFORT.'
    if any(word in text for word in ('quota', 'rate limit', '429', 'usage limit')):
        return 'Tài khoản Codex đã chạm giới hạn sử dụng. Hãy thử lại sau.'
    return 'Codex CLI không hoàn thành tác vụ. Kiểm tra kết nối và chạy lại.'


@contextmanager
def video_session(brief, *, metrics=None, workspace_root=None):
    """Open a task workspace that serves codex_cli.request() calls (style, kit, images)."""
    session = start_session(brief, metrics, workspace_root=workspace_root)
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
            _default_session = start_session({'operation': 'Studio AI task'})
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
    from token_usage import track_request, request_metadata, request_details
    metadata = request_metadata()
    kind = metadata['work_kind']
    if kind == 'asset_image' and not image:
        kind = 'asset_plan'
    with request_details(work_kind=kind), track_request(
            operation='image' if image else 'text', requested_model=model(), requested_effort=effort(),
            provider=LOCAL_PROVIDER, endpoint_id=LOCAL_PROVIDER) as observe:
        return _request(prompt, references=references, image=image, transparent=transparent,
                        size=size, observe=observe)


def _request(prompt, *, references, image, transparent, size, observe):
    from token_usage import request_metadata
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
    started = False
    last_telemetry = None
    with measure_cli_wait():
        write_json(task / 'request.json', {'id': task.name, 'kind': 'image' if image else 'text',
                   'references': files, 'output': output,
                   'metadata': request_metadata(),
                   **({'size': size, 'transparent': transparent} if image else {})})
        if (root / 'exec_tasks').exists():
            run_exec_task(root, task, observe)
        while True:
            telemetry = task / 'telemetry.json'
            if telemetry.is_file():
                current = read_json(telemetry)
                if current != last_telemetry:
                    observe(current)
                    last_telemetry = current
            if not started and (task / 'started').exists():
                started = True
                deadline = time.monotonic() + timeout()
            done = (task / 'ready').exists() or (task / 'failed').exists()
            if done and (root / 'task_accounting').exists() and not (task / 'accounted').exists():
                done = False
            if done and telemetry.is_file():
                # The dispatcher may have published final telemetry after this poll began.
                current = read_json(telemetry)
                if current != last_telemetry:
                    observe(current)
                    last_telemetry = current
            if done and (task / 'usage.json').is_file():
                usage = read_json(task / 'usage.json')
                if isinstance(usage.get('_payload'), dict):
                    observe(usage['_payload'])
                elif last_telemetry is None:
                    observe({'usage': usage, 'model': model(), 'reasoning_effort': effort()})
            if done and (task / 'ready').exists() and not (task / 'failed').exists():
                return read_result(task, output, image=image)
            if done and (task / 'failed').exists():
                error = task / 'error.txt'
                message = read_result(task, error.name) if error.is_file() else 'Codex không hoàn thành yêu cầu.'
                raise CodexError(message[:500])
            if (root / 'exited.json').exists():
                raise CodexError(read_json(root / 'exited.json')['error'])
            if (root / 'closed').exists():
                raise CodexError('Phiên Codex của tác vụ đã đóng.')
            queued = (root / 'task_accounting').exists() and not started
            if not queued and time.monotonic() >= deadline:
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
