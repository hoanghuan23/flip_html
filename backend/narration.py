"""Local VieNeu TTS with an immutable WAV cache, used by the agent's request_tts tool."""
from functools import lru_cache
import hashlib
from importlib.metadata import PackageNotFoundError, version
import json
import math
import os
from pathlib import Path
import subprocess
import tempfile
import wave


def probe_audio(path):
    if Path(path).suffix.lower() == '.wav':
        try:
            with wave.open(str(path), 'rb') as source:
                if source.getnchannels() < 1 or source.getframerate() < 1 or source.getnframes() < 1:
                    raise ValueError()
                return source.getnframes() / source.getframerate()
        except (OSError, wave.Error, ValueError):
            pass
    try:
        result = subprocess.run(['ffprobe', '-v', 'error', '-show_entries',
                                 'format=duration:stream=codec_type', '-of', 'json', str(path)],
                                check=True, capture_output=True, text=True, timeout=30)
        data = json.loads(result.stdout)
        duration = float(data['format']['duration'])
        if not math.isfinite(duration) or duration <= 0 or not any(
                s.get('codec_type') == 'audio' for s in data.get('streams', [])):
            raise ValueError()
        return duration
    except (OSError, subprocess.SubprocessError, ValueError, KeyError) as error:
        raise ValueError('File thuyết minh không hợp lệ hoặc thiếu ffprobe trên máy chủ.') from error


def tts_config(voice=None):
    from .env import load_env
    load_env()
    try:
        engine_version = version('vieneu')
    except PackageNotFoundError:
        raise ValueError('Chưa cài VieNeu trên máy chủ. Chạy python3 -m pip install -r requirements.txt.') from None
    return {'provider': 'vieneu', 'version': engine_version,
            'voice': voice or os.getenv('VIENEU_VOICE', '').strip() or 'Hải Đăng', 'format': 'wav'}


@lru_cache(maxsize=1)
def get_tts():
    """Load the default model once per graphics worker, shared by all its scenes."""
    try:
        from vieneu import Vieneu
        return Vieneu()
    except ImportError as error:
        raise ValueError('Thiếu thư viện VieNeu. Chạy python3 -m pip install -r requirements.txt.') from error
    except Exception as error:
        raise ValueError('Không khởi tạo được VieNeu. Hãy kiểm tra model và cấu hình máy chủ.') from error


def synthesize(text, cache, *, voice=None):
    config = tts_config(voice)
    identity = {'text': text, **config}
    digest = hashlib.sha256(json.dumps(identity, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    cache.mkdir(parents=True, exist_ok=True)
    audio, metadata = cache / f'{digest}.wav', cache / f'{digest}.json'
    if audio.exists() and metadata.exists():
        try:
            saved = json.loads(metadata.read_text(encoding='utf-8'))
            if saved['sha256'] != hashlib.sha256(audio.read_bytes()).hexdigest():
                raise ValueError()
            duration = probe_audio(audio)
            if (not isinstance(saved.get('duration'), (int, float)) or not math.isfinite(saved['duration'])
                    or abs(saved['duration'] - duration) > .01):
                raise ValueError('Thời lượng audio cache không khớp.')
            if saved['alignment'] is not None:
                raise ValueError('Cache VieNeu không có alignment từng ký tự.')
            return audio, saved
        except (ValueError, KeyError, TypeError, AttributeError, OSError):
            pass
    # Keep downloaded model files beside the writable audio cache when the
    # service has no explicit Hugging Face cache location (notably on Windows).
    os.environ.setdefault('HF_HOME', str(cache.parent / 'tools/hf-cache'))
    tts = get_tts()
    from token_usage import track_request
    try:
        with track_request(operation='narration', provider='vieneu', endpoint_id='local', aggregate=False):
            generated = tts.infer(text=text, voice=config['voice'])
    except Exception as error:
        raise ValueError('VieNeu không tạo được thuyết minh. Hãy kiểm tra VIENEU_VOICE và model trên máy chủ.') from error
    try:
        with tempfile.TemporaryDirectory(dir=cache) as temporary:
            path = Path(temporary) / 'audio.wav'
            tts.save(generated, str(path))
            duration = probe_audio(path)
            # VieNeu's waveform API has no word/character timestamps. Preserve
            # that absence so consumers use numeric scene timing.
            saved = {'duration': duration, 'alignment': None,
                     'sha256': hashlib.sha256(path.read_bytes()).hexdigest(), **config}
            meta = Path(temporary) / 'audio.json'
            meta.write_text(json.dumps(saved, ensure_ascii=False), encoding='utf-8')
            path.replace(audio)
            meta.replace(metadata)
        return audio, saved
    except Exception as error:
        raise ValueError('Không lưu được audio VieNeu hợp lệ. Hãy kiểm tra model, thư mục cache và ffprobe.') from error
