"""Remove only screenplay test outputs and caches created by the script test runner."""
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[1]
TARGETS = (ROOT / 'outputs' / 'script_tests', ROOT / 'outputs' / 'script_tests_live')

for target in TARGETS:
    if target.is_dir():
        shutil.rmtree(target)
        print(f'removed {target}')
