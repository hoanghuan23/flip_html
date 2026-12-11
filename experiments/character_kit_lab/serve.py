#!/usr/bin/env python3
"""Start the isolated upload interface on loopback; no frontend build required."""
import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


def main():
    import uvicorn
    from experiments.character_kit_lab.web import create_app
    parser = argparse.ArgumentParser(description='Giao diện upload thử nghiệm Character Kit Lab.')
    parser.add_argument('--port', type=int, default=8766)
    parser.add_argument('--runs', type=Path, help='Folder lưu các lượt thử nghiệm từ giao diện.')
    args = parser.parse_args()
    print(f'Mở giao diện: http://127.0.0.1:{args.port}', flush=True)
    uvicorn.run(create_app(args.runs), host='127.0.0.1', port=args.port)


if __name__ == '__main__':
    main()
