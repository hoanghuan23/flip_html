import {expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {StylePicker} from './components';
import PreviewPanel from './PreviewPanel';
import {getStyle} from './styleCatalog';
import {newProject} from './types';

const counts = {input_tokens: 0, output_tokens: 0, cached_input_tokens: 0, total_tokens: 0, requests: 0, unknown_requests: 0};
const props = { projectId: "test-project",categoryId: 'all_styles', onCategoryChange() {}, value: 'data-visualization', onChange() {},
  onGenerate() {}, busy: false, canGenerate: true, hasScript: true, usage: counts};

it('offers visual styles without a Motion Canvas style card', () => {
  const html = renderToStaticMarkup(<StylePicker {...props}/>);
  expect(html).not.toContain('aria-label="Motion Canvas"');
  expect(html).toContain('aria-label="Data Visualization"');
  expect(html).not.toContain('3D Technical Animation');
  expect(html).not.toContain('Desktop Stickman Animation');
});

it('labels the retry action and keeps the stop action while a retry is running', () => {
  const failed = renderToStaticMarkup(<StylePicker {...props} canRetry statusError status="Phase 4 lỗi." />);
  expect(failed).toContain('Tạo lại</button>');
  expect(failed).toContain('role="alert"');
  const retrying = renderToStaticMarkup(<StylePicker {...props} canRetry busy />);
  expect(retrying).toContain('Dừng</button>');
  expect(retrying).not.toContain('Tạo lại</button>');
});

it('loads the Data Visualization thumbnail', () => {
  expect(getStyle('data-visualization').previewUrl).toBeTruthy();
});

it('displays completed PNGs together in section two while other images are generating', () => {
  const scenes = [{id: '1', name: 'Cảnh 1', narration: '', description: '', duration: 2},
    {id: '2', name: 'Cảnh 2', narration: '', description: '', duration: 2}];
  const url = `/api/graphics/${'a'.repeat(32)}/previews/${'b'.repeat(64)}.png`;
  const alternateUrl = `/api/graphics/${'a'.repeat(32)}/previews/${'c'.repeat(64)}.png`;
  const cloud = {id: 'cloud', assetId: 'cloud', name: 'Mây', category: 'object', pose: 'default',
    transparent: true, width: 100, height: 100, sha256: 'b'.repeat(64), url};
  const html = renderToStaticMarkup(<StylePicker {...props} busy scenes={scenes} graphicsJob={{
    id: 'a'.repeat(32), projectId: props.projectId, status: 'running', stage: 'images',
    completed: 2, total: 3, error: null, result: null, previews: [
      {id: '1', name: 'Cảnh 1', complete: true, assets: [cloud]},
      {id: '2', name: 'Cảnh 2', complete: false, assets: [cloud,
        { ...cloud, id: 'cloud--pose-1', pose: 'Góc nhìn bên', sha256: 'c'.repeat(64), url: alternateUrl }]},
    ],
  }}/>);
  expect(html).toContain('aria-label="Thu gọn ảnh thành phần"');
  expect(html.split(`src="${url}"`)).toHaveLength(2);
  expect(html).toContain(`src="${alternateUrl}"`);
  expect(html).toContain('>2 ảnh<');
  expect(html).toContain('Đang tạo ảnh…');
  expect(html).not.toContain('Cảnh 1');
  expect(html).not.toContain('Cảnh 2');
});

it.each(['character-cartoon', 'data-visualization'])('%s supports PNG assets', (style) => {
  const html = renderToStaticMarkup(<StylePicker {...props} value={style}/>);
  expect(html).not.toContain('Hãy bỏ ảnh đính kèm');
  expect(html).not.toMatch(/disabled=""[^>]*aria-busy="false"/);
  expect(html).toContain('Ảnh PNG thành phần');
  const ready = renderToStaticMarkup(<StylePicker {...props}/>);
  expect(ready).not.toMatch(/disabled=""[^>]*aria-busy="false"/);
  expect(ready).not.toContain('Hãy bỏ ảnh đính kèm');
});

it.each(['character-cartoon', 'data-visualization'])('%s offers playback and seeking with per-asset rendering', (style) => {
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
  expect(html).toContain('Sinh ảnh PNG');
  project.snapshot.assetMode = 'code';
  const codeOnly = renderToStaticMarkup(<PreviewPanel project={project} previewBusy={false} exporting={{busy: false}}/>);
  expect(codeOnly).not.toContain('Sinh ảnh PNG');
});
