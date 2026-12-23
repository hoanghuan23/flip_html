/** Main character UI with real pipeline/cropping and offline AI services. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const net = require('node:net');
const {spawn} = require('node:child_process');
const puppeteer = require('puppeteer-core');
const {chromePath} = require('./chrome-path.cjs');
const delay = ms => new Promise(resolve => setTimeout(resolve, ms));

(async () => {
  const root = path.resolve(__dirname, '../..');
  const temporary = fs.mkdtempSync(path.join(os.tmpdir(), 'character-kit-ai-e2e-'));
  const probe = net.createServer();
  await new Promise(resolve => probe.listen(0, '127.0.0.1', resolve));
  const port = probe.address().port;
  await new Promise(resolve => probe.close(resolve));
  const fixture = `
import sys
from pathlib import Path
import uvicorn
from backend.test_character_kit_studio import offline_pose, offline_motion, DirectPoseService
from backend.character_kit.test_chat import new_plan
from backend.character_kit.test_pipeline import fixture_image
from backend.character_kit.chat import run_chat
import backend.character_kit_studio as studio
root = Path(sys.argv[1])
(root / 'front.png').write_bytes(fixture_image('master'))
(root / 'chihiro.png').write_bytes(fixture_image('master'))
def chat(output, request, **kwargs):
    text = request['text'].lower()
    if 'chậm' in text:
        import time
        time.sleep(3)
    if 'chạy' in text: return offline_motion(output, request, **kwargs)
    if 'nhảy' in text: return offline_motion(output, request, **kwargs, loop=False)
    if 'lỗi' in text:
        marker = Path(output) / '_internal/fixture_failure'
        def factory(*args, **kw):
            service = DirectPoseService(*args, **kw)
            service.plan = new_plan(view='front')
            service.fail_at = None if marker.exists() else 'chat_review'
            return service
        try: return run_chat(output, request, **kwargs, service_factory=factory, reference_only=True)
        except Exception:
            marker.write_text('failed once')
            raise
    return offline_pose(output, request, **kwargs)
class OfflineStudio(studio.CharacterKitStudio):
    def __init__(self, templates, *, storage=None):
        super().__init__(templates, storage=storage, chat_runner=chat)
studio.CharacterKitStudio = OfflineStudio
from backend.app import create_app
uvicorn.run(create_app(root / 'storage', templates_root=root / 'templates'), host='127.0.0.1', port=int(sys.argv[2]), log_level='warning')
`;
  const child = spawn(process.env.KIT_TEST_PYTHON || 'python3', ['-u', '-c', fixture, temporary, String(port)], {cwd: root, stdio: ['ignore', 'pipe', 'pipe']});
  let logs = '', browser, page;
  child.stdout.on('data', data => logs += data);
  child.stderr.on('data', data => logs += data);
  const url = `http://127.0.0.1:${port}`;
  try {
    let ready = false;
    for (let attempt = 0; attempt < 100; attempt++) {
      if (child.exitCode !== null) throw Error(logs);
      try { if ((await fetch(url + '/api/style-config')).ok) { ready = true; break; } } catch {}
      await delay(100);
    }
    assert.ok(ready, 'Offline server starts');
    browser = await puppeteer.launch({executablePath: chromePath(), headless: true, args: ['--no-sandbox', '--disable-dev-shm-usage']});
    page = await browser.newPage();
    page.setDefaultTimeout(20000);
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.setViewport({width: 1440, height: 1100});
    await page.goto(url, {waitUntil: 'networkidle0'});
    const input = '[aria-label="Chọn ảnh cho bộ kit"]';
    const composer = '[aria-label="Tin nhắn cho trợ lý bộ kit"]';
    const waitComposer = () => page.waitForFunction(selector => {
      const field = document.querySelector(selector);
      return field && !field.disabled;
    }, {}, composer);
    const selectedId = () => page.$eval('#phong-cach article:has(button[aria-pressed="true"])', node => node.dataset.kitId);
    await page.waitForSelector(composer, {visible: true});
    assert.ok(await page.$eval(composer, node => node.disabled), 'Chat is visible before an image is uploaded');
    assert.equal(await page.$('[aria-label="Đổi kit đã tạo"]'), null, 'Empty state has no library selector');
    await page.setRequestInterception(true);
    const missingKitList = request => {
      if (request.url() === url + '/api/styles/character-cartoon/kits?origin=ai') {
        void request.respond({status: 404, contentType: 'application/json', body: JSON.stringify({detail: 'Không tìm thấy ảnh bộ kit.'})});
      } else void request.continue();
    };
    page.on('request', missingKitList);
    await page.reload({waitUntil: 'networkidle0'});
    await page.waitForFunction(() => [...document.querySelectorAll('#phong-cach [role="alert"]')]
      .some(node => node.textContent.includes('Không tìm thấy ảnh bộ kit.')));
    assert.equal(await page.$eval(input, node => node.disabled), false, 'Missing kit images do not block a new reference');
    await (await page.$(input)).uploadFile(path.join(temporary, 'front.png'));
    await waitComposer();
    assert.ok(await page.$eval('[aria-label="Hội thoại bộ kit"] img', node => node.src.startsWith('blob:')),
      'A new character can be selected while the kit library is unavailable');
    await page.type(composer, 'Tạo tư thế đứng mới');
    assert.equal(await page.$eval('[aria-label="Gửi tin nhắn"]', node => node.disabled), false,
      'A new kit request can be sent despite the old library error');
    page.off('request', missingKitList);
    await page.setRequestInterception(false);
    await page.reload({waitUntil: 'networkidle0'});
    await page.waitForFunction(selector => document.querySelector(selector) && !document.querySelector(selector).disabled, {}, input);
    await (await page.$(input)).uploadFile(path.join(temporary, 'front.png'));
    await waitComposer();
    assert.equal(await page.$$eval('#phong-cach article', nodes => nodes.length), 0, 'Reference upload does not create a library card');
    assert.ok(await page.$eval('[aria-label="Hội thoại bộ kit"] img', node => node.src.startsWith('blob:')), 'Reference preview stays in the browser');
    assert.deepEqual((await (await fetch(url + '/api/styles/character-cartoon/kits')).json()).kits, []);
    assert.deepEqual((await (await fetch(url + '/api/styles/character-cartoon/kits?origin=ai')).json()).kits, []);
    assert.ok(!fs.existsSync(path.join(temporary, 'templates/style_kits/character-cartoon')), 'Choosing a reference writes no library files');
    await page.reload({waitUntil: 'networkidle0'});
    assert.ok(await page.$eval(composer, node => node.disabled), 'Unsent reference is not persisted after reload');
    await page.waitForFunction(selector => !document.querySelector(selector).disabled, {}, input);
    await (await page.$(input)).uploadFile(path.join(temporary, 'front.png'));
    await waitComposer();
    assert.equal(await page.$('[aria-label="Đổi kit đã tạo"]'), null);
    const firstRequest = 'Nhân vật cười mỉm, hai tay buông, góc nhìn chính diện';
    await page.type(composer, firstRequest);
    assert.equal(await page.$eval('[aria-label="Gửi tin nhắn"]', node => node.disabled), false, 'Uploaded image can immediately be used with the user description');
    assert.equal(await page.$('[aria-label="Ảnh phía sau"]'), null);
    assert.equal(await page.$('[aria-label="Ảnh bên trái"]'), null);
    assert.equal(await page.$('[aria-label="Ảnh bên phải"]'), null);
    assert.ok(await page.$eval('#phong-cach', node => !node.textContent.includes('Tạo dáng chuẩn')), 'No master-pose step is shown');
    await page.$eval(input, node => node.closest('section').scrollIntoView({behavior: 'instant', block: 'start'}));
    await (await page.$('section:has(> input[aria-label="Chọn ảnh cho bộ kit"])')).screenshot({path: path.join(temporary, 'direct-chat.png')});
    const clickText = async (text, scope = '#phong-cach') => {
      await page.waitForFunction((text, scope) => [...document.querySelectorAll(scope + ' button')].some(button => button.textContent.trim() === text && !button.disabled), {}, text, scope);
      await page.evaluate((text, scope) => [...document.querySelectorAll(scope + ' button')].find(button => button.textContent.trim() === text && !button.disabled).click(), text, scope);
    };
    const send = async text => {
      await waitComposer();
      await page.$eval(composer, node => node.scrollIntoView({behavior: 'instant', block: 'center'}));
      await page.type(composer, text);
      await page.waitForFunction(() => !document.querySelector('[aria-label="Gửi tin nhắn"]').disabled);
      await page.$eval('[aria-label="Gửi tin nhắn"]', node => node.click());
    };
    const firstAccepted = page.waitForResponse(response => response.url().includes('/api/styles/character-cartoon/kits/') && response.url().endsWith('/chat') && response.status() === 202);
    await page.click('[aria-label="Gửi tin nhắn"]');
    const firstJob = await (await firstAccepted).json();
    const selected = firstJob.kit.id;
    const base = '/api/styles/character-cartoon/kits/' + selected;
    const referenceSelector = '[aria-label="Ảnh mẫu đã gửi"] img';
    const referenceUrl = url + firstJob.reference.imageUrl;
    const originalReference = Buffer.from(await (await fetch(referenceUrl)).arrayBuffer());
    await page.waitForSelector('[aria-label="Hội thoại bộ kit"] img[alt*="Cười mỉm chính diện"]');
    await page.waitForFunction(() => document.querySelectorAll('#phong-cach article').length === 1);
    await waitComposer();
    let detail = await (await fetch(url + base)).json();
    assert.equal(await page.$eval(referenceSelector, node => node.src), referenceUrl, 'Static output does not replace the uploaded reference bubble');
    assert.notDeepEqual(Buffer.from(await (await fetch(url + detail.chat.at(-1).image)).arrayBuffer()), originalReference);
    assert.equal(detail.presets.length, 1);
    const firstOutput = detail.chat.at(-1).turnId;
    const firstPreset = detail.chat.at(-1).presetId;
    const firstCard = `#phong-cach article[data-output-id="${firstOutput}"]`;
    const firstImage = await page.$eval(firstCard + ' img', node => node.src);
    assert.ok(detail.presets[0].description.includes('hai tay buông'));
    const published = path.join(temporary, 'templates/style_kits/character-cartoon', selected);
    assert.ok(!fs.existsSync(path.join(published, 'kit/master.png')), 'Only the requested pose is generated');
    assert.ok(!fs.existsSync(path.join(published, 'kit/source.png')), 'Source is not published as a kit asset');
    assert.ok(!fs.readdirSync(published).some(name => name.startsWith('original.')), 'No original upload is saved in the library');
    assert.ok(await page.$eval('#phong-cach article img', node => node.src.includes('/files/previews/')), 'Library thumbnail is generated output');
    assert.deepEqual((await (await fetch(url + '/api/styles/character-cartoon/kits')).json()).kits, [], 'AI references never enter the uploaded-kit library');
    assert.equal(await page.$('[aria-label="Dựa trên"]'), null);
    await send('Tạo chuyển động nhảy một lần');
    const motions = '[aria-label="Hội thoại bộ kit"] button[aria-label^="Xem lớn chuyển động"] img';
    await page.waitForSelector(motions);
    await waitComposer();
    await page.waitForFunction(() => document.querySelectorAll('#phong-cach article').length === 2);
    assert.equal(await page.$eval(firstCard + ' img', node => node.src), firstImage, 'New motion preserves the earlier static result card');
    assert.ok(await page.$eval(firstCard, node => node.textContent.includes('Ảnh tĩnh')));
    detail = await (await fetch(url + base)).json();
    assert.equal(detail.kit.format, 'png');
    assert.equal(await page.$eval(referenceSelector, node => node.src), referenceUrl, 'Motion output does not replace the uploaded reference bubble');
    assert.deepEqual(Buffer.from(await (await fetch(referenceUrl)).arrayBuffer()), originalReference, 'Source bytes stay unchanged after generation');
    const animation = detail.chat.at(-1).animation;
    assert.ok(animation.frames.length > 1);
    assert.equal(detail.chat.at(-1).image, animation.frames[0].image);
    const frameResponse = await fetch(url + animation.frames[0].image);
    assert.equal(frameResponse.headers.get('content-type'), 'image/png');
    assert.ok(Buffer.from(await frameResponse.arrayBuffer()).subarray(0, 8)
      .equals(Buffer.from([137, 80, 78, 71, 13, 10, 26, 10])));
    await page.$eval(motions, node => node.scrollIntoView({block: 'nearest'}));
    const firstFrame = await page.$eval(motions, node => node.src);
    await page.waitForFunction((selector, src) => {
      const frame = document.querySelector(selector);
      return frame.src !== src && frame.complete && frame.naturalWidth === 768;
    }, {}, motions, firstFrame);
    assert.equal(await page.$eval(motions, node => node.parentElement.children.length), 1);
    await send('Tạo chuyển động chạy sang phải');
    await page.waitForFunction(selector => document.querySelectorAll(selector).length === 2, {}, motions);
    await waitComposer();
    await page.waitForFunction(() => document.querySelectorAll('#phong-cach article').length === 3);
    assert.equal(await page.$$eval('#phong-cach [data-kit-type="motion"] article', nodes => nodes.length), 2, 'Each action has its own card');
    const libraryOutputs = (await (await fetch(url + '/api/styles/character-cartoon/kits?origin=ai')).json()).kits[0].outputs;
    for (const output of libraryOutputs) {
      const selector = `#phong-cach article[data-output-id="${output.outputId}"] img`;
      const framed = await page.$eval(selector, (image, framing) => {
        const box = image.getBoundingClientRect();
        const viewport = image.parentElement.getBoundingClientRect();
        const scale = box.height / framing.height;
        const [x, y, width, height] = framing.bounds;
        return { heightRatio: height * scale / viewport.height,
          centerX: box.left + (x + width / 2) * scale - viewport.left - viewport.width / 2,
          centerY: box.top + (y + height / 2) * scale - viewport.top - viewport.height / 2 };
      }, output.framing);
      assert.ok(Math.abs(framed.heightRatio - .9) < .02, 'Static and animated artwork use the same visible thumbnail height');
      assert.ok(Math.abs(framed.centerX) < 1 && Math.abs(framed.centerY) < 1, 'Visible artwork is centered, including transparent margins');
    }
    assert.ok(await page.$eval('#phong-cach', node => !node.textContent.includes('Bộ hành động đã lưu')));
    await page.reload({waitUntil: 'networkidle0'});
    await waitComposer();
    assert.equal(await page.$$eval(motions, nodes => nodes.length), 2, 'Motion history survives reload');
    assert.equal(await page.$eval(referenceSelector, node => node.src), referenceUrl, 'Reload restores the original uploaded reference');
    assert.equal(await selectedId(), selected);
    assert.equal(await page.$$eval('[aria-label="Hội thoại bộ kit"] > div', nodes => nodes.filter(node => node.textContent.includes('Tạo chuyển động chạy sang phải')).length), 1);
    await send('Tạo thử lỗi');
    await page.waitForFunction(() => [...document.querySelectorAll('#phong-cach button')].some(node => node.textContent === 'Tạo lại'));
    detail = await (await fetch(url + base)).json();
    const turn = detail.chat.at(-1).turnId;
    const count = detail.presets.length;
    await clickText('Tạo lại');
    await page.waitForFunction(() => ![...document.querySelectorAll('#phong-cach button')].some(node => node.textContent === 'Tạo lại'));
    await waitComposer();
    detail = await (await fetch(url + base)).json();
    assert.equal(detail.chat.at(-1).turnId, turn);
    assert.equal(detail.presets.length, count + 1);
    const accepted = page.waitForResponse(response => response.url().endsWith(base + '/chat') && response.status() === 202);
    await send('Tạo tư thế chậm');
    await accepted;
    await page.click('[aria-label="Data Visualization"][aria-pressed]');
    await page.waitForFunction(selector => document.querySelector(selector)?.disabled && !document.querySelector('#phong-cach article'), {}, composer);
    assert.ok(await page.$eval(composer, node => node.disabled), 'Chat stays visible when switching to a style without images');
    assert.equal(await page.$('[aria-label="Đổi kit đã tạo"]'), null);
    let backgroundPolls = 0;
    const countPolls = request => { if (request.method() === 'GET' && request.url() === url + base) backgroundPolls++; };
    page.on('request', countPolls);
    await delay(1700);
    page.off('request', countPolls);
    assert.equal(backgroundPolls, 0, 'Changing style stops polling the previous character');
    await page.click('[aria-label="Character Cartoon"][aria-pressed]');
    await waitComposer();
    await page.waitForFunction(() => document.querySelectorAll('#phong-cach article').length === 5);
    assert.equal(await selectedId(), selected);
    detail = await (await fetch(url + base)).json();
    assert.equal(detail.status, 'review_passed', 'Background job survives changing style');
    await page.click(firstCard + ' button[title="Đổi tên kit"]');
    await page.waitForSelector(firstCard + ' input');
    await page.$eval(firstCard + ' input', node => { node.select(); });
    await page.type(firstCard + ' input', 'Ảnh tĩnh ban đầu');
    await page.keyboard.press('Enter');
    await page.waitForFunction(selector => document.querySelector(selector + ' h4')?.textContent === 'Ảnh tĩnh ban đầu', {}, firstCard);
    await page.click(firstCard + ' button[aria-pressed]');
    assert.equal(await page.$eval(referenceSelector, node => node.src), referenceUrl, 'Selecting an output for editing preserves the original reference bubble');
    const followupAccepted = page.waitForResponse(response => response.url().endsWith(base + '/chat') && response.status() === 202);
    await send('Chỉnh từ ảnh tĩnh ban đầu');
    const followup = await (await followupAccepted).json();
    const followupTurn = followup.chat.at(-1).turnId;
    const requestPath = path.join(temporary, 'storage/character_kit_requests/character-cartoon', selected, 'chat_requests', followupTurn + '.json');
    assert.equal(JSON.parse(fs.readFileSync(requestPath, 'utf8')).basePresetId, firstPreset, 'Opening an output selects that exact result as the next editing reference');
    await waitComposer();
    await page.waitForFunction(() => document.querySelectorAll('#phong-cach article').length === 6);
    await page.click(firstCard + ' button[title="Xóa ảnh khỏi bộ kit"]');
    await page.waitForFunction(selector => !document.querySelector(selector), {}, firstCard);
    assert.equal(await page.$$eval('#phong-cach article', nodes => nodes.length), 5, 'Deleting one card keeps the other generated outputs');
    await page.reload({waitUntil: 'networkidle0'});
    await waitComposer();
    assert.equal(await page.$(firstCard), null, 'Removed card stays removed after reload');
    assert.equal(await page.$$eval('#phong-cach article', nodes => nodes.length), 5);
    await (await page.$(input)).uploadFile(path.join(temporary, 'chihiro.png'));
    await waitComposer();
    const secondAccepted = page.waitForResponse(response => response.url().includes('/api/styles/character-cartoon/kits/') && response.url().endsWith('/chat') && response.status() === 202);
    await send('Nhân vật cười mỉm, hai tay buông, góc nhìn chính diện');
    const secondJob = await (await secondAccepted).json();
    await waitComposer();
    await page.waitForFunction(() => document.querySelectorAll('#phong-cach article').length === 6);
    assert.equal(await page.$$eval('[data-character-id]', nodes => nodes.length), 2, 'Library groups output cards by character');
    const firstGroup = `[data-character-id="${selected}"]`;
    const secondGroup = `[data-character-id="${secondJob.kit.id}"]`;
    assert.equal(await page.$$eval(firstGroup + ' [data-kit-type="pose"] article', nodes => nodes.length), 3);
    assert.equal(await page.$$eval(firstGroup + ' [data-kit-type="motion"] article', nodes => nodes.length), 2);
    assert.equal(await page.$$eval(secondGroup + ' [data-kit-type="pose"] article', nodes => nodes.length), 1);
    const characterFilters = '[aria-label="Lọc theo nhân vật"]';
    const typeFilters = '[aria-label="Lọc loại kit"]';
    await clickText('chihiro (1)', characterFilters);
    assert.equal(await page.$$eval('#phong-cach article', nodes => nodes.length), 1);
    assert.equal(await page.$(firstGroup), null, 'Selecting a character hides other character groups');
    await clickText('Chuyển động', typeFilters);
    assert.equal(await page.$$eval('#phong-cach article', nodes => nodes.length), 0);
    await clickText('Xóa bộ lọc', '[aria-label="Thư viện kit nhân vật"]');
    assert.equal(await page.$$eval('#phong-cach article', nodes => nodes.length), 6);
    await clickText('Chuyển động', typeFilters);
    assert.equal(await page.$$eval('#phong-cach article', nodes => nodes.length), 2);
    assert.equal(await page.$(secondGroup), null, 'Motion filter excludes characters without animations');
    await page.type('[aria-label="Tìm kit nhân vật"]', 'chay');
    assert.equal(await page.$$eval('#phong-cach article', nodes => nodes.length), 1, 'Search accepts unaccented Vietnamese action names');
    await page.$eval('[aria-label="Tìm kit nhân vật"]', node => { node.select(); });
    await page.type('[aria-label="Tìm kit nhân vật"]', 'khongtimthay');
    assert.equal(await page.$$eval('#phong-cach article', nodes => nodes.length), 0);
    await clickText('Xóa bộ lọc', '[aria-label="Thư viện kit nhân vật"]');
    await clickText('chihiro (1)', characterFilters);
    await clickText('Tư thế PNG', typeFilters);
    await (await page.$('[aria-label="Thư viện kit nhân vật"]')).screenshot({path: path.join(temporary, 'character-library-desktop.png')});
    await page.setViewport({width: 390, height: 844});
    await page.$eval('[aria-label="Chọn ảnh cho bộ kit"]', node => node.closest('section').scrollIntoView({behavior: 'instant', block: 'start'}));
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), 'Mobile has no horizontal overflow');
    await page.screenshot({path: path.join(temporary, 'mobile-ai.png')});
    await (await page.$('[aria-label="Thư viện kit nhân vật"]')).screenshot({path: path.join(temporary, 'character-library-mobile.png')});
    const config = await (await fetch(url + detail.configUrl)).json();
    assert.equal(Object.keys(config.animations).length, 2);
    assert.ok(Object.values(config.animations).every(animation => animation.description && animation.frames.length > 1
      && animation.frames.every(frame => frame.image.endsWith('.png') && frame.durationMs > 0)));
    assert.ok(fs.existsSync(path.join(temporary, 'templates/style_kits/character-cartoon/index.json')));
    const secondPublished = path.join(temporary, 'templates/style_kits/character-cartoon', secondJob.kit.id);
    assert.ok(path.relative(temporary, secondPublished) && !path.relative(temporary, secondPublished).startsWith('..'));
    fs.rmSync(secondPublished, {recursive: true});
    await page.reload({waitUntil: 'networkidle0'});
    await page.waitForFunction(id => document.querySelector('[aria-label="Danh sách nhân vật"]')?.value === id,
      {}, secondJob.kit.id);
    assert.equal(await page.$(secondGroup), null, 'Removed public kit is absent from the library');
    const secondWorkspace = path.join(temporary, 'storage/character_kit_requests/character-cartoon', secondJob.kit.id);
    assert.ok(fs.existsSync(secondWorkspace), 'The unpublished chat still exists in processing storage');
    await page.select('[aria-label="Danh sách nhân vật"]', selected);
    await page.waitForFunction(id => document.querySelector('[aria-label="Danh sách nhân vật"]')?.value === id,
      {}, selected);
    await page.select('[aria-label="Danh sách nhân vật"]', secondJob.kit.id);
    await page.waitForFunction(id => document.querySelector('[aria-label="Danh sách nhân vật"]')?.value === id,
      {}, secondJob.kit.id);
    page.once('dialog', dialog => void dialog.accept());
    await page.click('[aria-label="Tùy chọn nhân vật"]');
    await clickText('Xóa nhân vật và toàn bộ lịch sử');
    await page.waitForFunction(id => ![...document.querySelectorAll('[aria-label="Danh sách nhân vật"] option')]
      .some(option => option.value === id), {}, secondJob.kit.id);
    assert.ok(!fs.existsSync(secondWorkspace), 'Deleting history removes the processing workspace');
    assert.equal(await page.evaluate(() => localStorage.getItem('character-kit-selected:character-cartoon')), null);
    assert.equal(await page.$$eval('[aria-label="Hội thoại bộ kit"] img', nodes => nodes.length), 0,
      'Deleting history clears the open conversation');
    assert.deepEqual(errors, []);
    console.log('Character kit AI E2E passed: character groups, pose and motion sections, character/type/search filters, immutable reference, per-output editing, reload, retry, style isolation, mobile. Artifacts: ' + temporary);
  } catch (error) {
    if (page) await page.screenshot({path: path.join(temporary, 'failure.png')}).catch(() => {});
    throw Error(error.stack + '\nBackend: ' + logs + '\nArtifacts: ' + temporary);
  } finally {
    if (browser) await browser.close();
    if (child.exitCode === null) { child.kill('SIGTERM'); await new Promise(resolve => child.once('exit', resolve)); }
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
