"""Load the project's .env once without overriding variables already set."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load_env(path=ROOT / '.env'):
    if path.is_file():
        for line in path.read_text(encoding='utf-8').splitlines():
            name, separator, value = line.strip().partition('=')
            if separator and name and not name.startswith('#'):
                os.environ.setdefault(name.strip(), value.strip().strip("\"'"))
