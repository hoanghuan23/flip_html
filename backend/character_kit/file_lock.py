"""Nonblocking cross-process locks for character kit workspaces."""
from contextlib import contextmanager
import os
from pathlib import Path


@contextmanager
def exclusive_lock(path, busy_message):
    path = Path(path)
    with path.open('a+b') as stream:
        if os.name == 'nt':
            import msvcrt

            # Windows byte-range locks need a stable byte at a fixed offset.
            stream.seek(0, os.SEEK_END)
            if stream.tell() == 0:
                stream.write(b'\0')
                stream.flush()
            stream.seek(0)
            try:
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as error:
                raise ValueError(busy_message) from error
            try:
                yield
            finally:
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            try:
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise ValueError(busy_message) from error
            try:
                yield
            finally:
                fcntl.flock(stream, fcntl.LOCK_UN)
