"""Resolve the same media tools for preview, speech and export workers."""
import os
from pathlib import Path
import shutil


def configure_video_tools(env, storage=None):
    root = storage or Path(__file__).resolve().parents[1] / 'storage'
    tools = Path(env.get('VIDEO_TOOLS_DIR') or Path(root) / 'tools').resolve()
    env['VIDEO_TOOLS_DIR'] = str(tools)
    if os.name == 'nt':
        modules = tools / 'video-binaries/node_modules'
        folders = []
        for name in ('ffmpeg', 'ffprobe'):
            binary = modules / f'@{name}-installer/win32-x64/{name}.exe'
            if binary.is_file():
                folders.append(str(binary.parent))
        if folders:
            env['PATH'] = os.pathsep.join([*folders, env.get('PATH', '')])
    return tools


def speech_ffmpeg():
    env = os.environ.copy()
    configure_video_tools(env)
    program = shutil.which('ffmpeg', path=env.get('PATH'))
    if not program:
        raise ValueError('Không tìm thấy ffmpeg để tạo khẩu hình. Kiểm tra VIDEO_TOOLS_DIR hoặc PATH.')
    return program
