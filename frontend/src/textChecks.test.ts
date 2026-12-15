import {createRequire} from 'node:module';
import {expect, it} from 'vitest';

const {reviewTextChecks} = createRequire(import.meta.url)('../scripts/text-layout.cjs');
const samples = [
  {t: 0, texts: [{text: 'Xeko chạy qua đường marathon'}]},
  {t: .7, texts: [{text: 'Nhãn\n mới'}]},
  {t: 1, texts: []},
];

it('rejects removed text that remains on any sampled frame', () => {
  expect(reviewTextChecks([{text: 'Xeko chạy qua đường marathon', state: 'absent'}], samples)).toHaveLength(1);
  expect(reviewTextChecks([{text: 'Đã xóa', state: 'absent'}], samples)).toEqual([]);
});

it('checks required text with normalized whitespace at an exact time', () => {
  expect(reviewTextChecks([{text: 'Nhãn mới', state: 'present', time: .7}], samples)).toEqual([]);
  expect(reviewTextChecks([{text: 'Nhãn mới', state: 'present', time: 0}], samples)).toHaveLength(1);
  expect(reviewTextChecks([{text: 'Nhãn mới', state: 'present'}], samples)).toEqual([]);
});

it('never accepts a check whose requested time was not sampled', () => {
  expect(reviewTextChecks([{text: 'Nhãn mới', state: 'absent', time: .3}], samples)).toHaveLength(1);
});

it('allows replacing a label with longer text containing the old words', () => {
  expect(reviewTextChecks([
    {text: 'Xeko chạy', state: 'absent'},
    {text: 'Xeko chạy qua đường marathon', state: 'present'},
  ], samples)).toEqual([]);
});
