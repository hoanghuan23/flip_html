#!/usr/bin/env python3
"""Run directly from any directory; imports remain inside this experiment."""
import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from experiments.character_kit_lab.pipeline import run


def main(argv=None):
    parser = argparse.ArgumentParser(description='Tạo dáng chuẩn từ ảnh; tạo tư thế và chu kỳ chuyển động trong giao diện chat.')
    parser.add_argument('--image', type=Path, required=True, help='Một ảnh PNG/JPG/WEBP toàn thân, tối đa 5 MB.')
    parser.add_argument('--output', type=Path, default=Path(__file__).resolve().parent / 'runs/demo')
    parser.add_argument('--id', default='demo', help='ID chữ thường ASCII, số, dấu gạch ngang.')
    parser.add_argument('--name', default='Nhân vật thử nghiệm')
    parser.add_argument('--pack', choices=('smoke', 'basic'), default='smoke')
    parser.add_argument('--stage', choices=('master', 'all'), default='master')
    parser.add_argument('--resume', action='store_true', help='Dùng lại phản hồi API đã lưu, kiểm tra recipe/hash.')
    parser.add_argument('--skip-review', action='store_true', help='Bỏ AI review; kết quả đánh dấu cần xem thủ công.')
    parser.add_argument('--regenerate', action='append', default=[], metavar='LABEL',
                        help='Tạo lại identity hoặc master khi --resume; không tách bộ phận.')
    args = parser.parse_args(argv)
    print('Kế hoạch: tối đa 1 lượt sinh ảnh + 1 lượt phân tích; chưa tính cache khi --resume.', flush=True)
    try:
        report = run(args.image, args.output, character_id=args.id, name=args.name, pack=args.pack,
                     stage=args.stage, resume=args.resume, skip_review=args.skip_review,
                     regenerate=args.regenerate,
                     emit=lambda message: print(message, flush=True))
    except Exception as error:
        print(f'Lỗi: {error}', file=sys.stderr)
        return 1
    print(f'Trạng thái: {report["status"]}. Báo cáo: {args.output.resolve() / "report.json"}')
    if report['status'] == 'unsupported':
        print(report['identity']['reason'], file=sys.stderr)
    return 2 if report['status'] in ('unsupported', 'needs_revision') else 0


if __name__ == '__main__':
    raise SystemExit(main())
