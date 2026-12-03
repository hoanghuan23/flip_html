import {expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {StylePicker} from './components';
import PreviewPanel from './PreviewPanel';
import {getStyle} from './styleCatalog';
import {newProject} from './types';

const counts = {input_tokens: 0, output_tokens: 0, cached_input_tokens: 0, total_tokens: 0, requests: 0, unknown_requests: 0};
const props = {categoryId: 'all_styles', onCategoryChange() {}, value: 'data-visualization', onChange() {},
  onGenerate() {}, busy: false, canGenerate: true, hasScript: true, scenes: [], usage: counts};

it('offers visual styles without a Motion Canvas style card', () => {
  const html = renderToStaticMarkup(<StylePicker {...props}/>);
  expect(html).not.toContain('aria-label="Motion Canvas"');
  expect(html).toContain('aria-label="Data Visualization"');
});

it('loads the Data Visualization thumbnail', () => {
  expect(getStyle('data-visualization').previewUrl).toBeTruthy();
});

it('Data Visualization skips PNG review and requests removal of uploads without mutating them', () => {
  const image = {id: 'image-1', name: 'image_1', number: 1, dataUrl: 'data:image/png;base64,YQ=='};
  const images = [image];
  const html = renderToStaticMarkup(<StylePicker {...props} referenceImages={images}/>);
  expect(html).toContain('Hãy bỏ ảnh đính kèm');
  expect(html).toMatch(/disabled=""[^>]*aria-busy="false"/);
  expect(html).not.toContain('Ảnh PNG thành phần');
  expect(images).toEqual([image]);
  const ready = renderToStaticMarkup(<StylePicker {...props}/>);
  expect(ready).not.toMatch(/disabled=""[^>]*aria-busy="false"/);
  expect(ready).not.toContain('Hãy bỏ ảnh đính kèm');
});

it.each(['motion-canvas', 'data-visualization'])('%s offers playback and seeking for Motion Canvas snapshots without PNG usage', (style) => {
  const project = newProject();
  project.styleId = style;
  project.snapshot = {id: 'a'.repeat(32), projectId: project.id, revision: 'b'.repeat(64), sourceSignature: '', duration: 2,
    width: 1920, height: 1080, renderer: 'motion-canvas-v1',
    phases: [{id: '1', name: 'Hình chuyển động', duration: 2, url: '/api/previews/fixture/phase_1.html'}]};
  const html = renderToStaticMarkup(<PreviewPanel project={project} previewBusy={false} exporting={{busy: false}}/>);
  expect(html).toContain('MOTION CANVAS');
  expect(html).toContain('Phát preview');
  expect(html).toContain('Tua preview');
  expect(html).not.toContain('<iframe'); // Initialize only after the folded player is visible.
  expect(html).not.toContain('Sinh ảnh PNG');
});
