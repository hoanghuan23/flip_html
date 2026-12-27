/** Browse and edit generated poses and motions in the current shared library. */
const assert = require('node:assert/strict');
const {runKitTest, seedKit} = require('./kit-fixture.cjs');

runKitTest(async ({page, url, temporary}) => {
  const id = await seedKit(url, temporary, true);
  await page.goto(url, {waitUntil: 'networkidle0'});
  const group = `[data-character-id="${id}"]`;
  const pose = group + ' [data-kit-type="pose"] article:not([data-output-id="original"])';
  const motion = group + ' [data-kit-type="motion"] article';
  const expand = '[aria-label="Mở rộng thư viện kit"]';
  await page.click(expand);
  await page.waitForSelector(pose, {visible: true});
  await page.waitForSelector(motion, {visible: true});
  await page.click(motion + ' button[aria-haspopup="dialog"]');
  await page.waitForSelector('dialog[open] img', {visible: true});
  const firstFrame = await page.$eval('dialog img', img => img.src);
  await page.waitForFunction(src => document.querySelector('dialog img').src !== src, {}, firstFrame);
  await page.keyboard.press('Escape');
  await page.waitForSelector('dialog', {hidden: true});

  await page.click(pose + ' button[aria-label^="Đổi tên kit"]');
  await page.type(pose + ' input', 'Cười vui');
  await page.keyboard.press('Enter');
  await page.waitForSelector(pose + '[aria-label="Cười vui"]');
  await page.type('[aria-label="Tìm kit nhân vật"]', 'cuoi vui');
  await page.waitForSelector(motion, {hidden: true});
  assert.ok(await page.$(pose));
  await page.click(pose + ' button[aria-label^="Xóa kit"]');
  await page.waitForSelector(pose, {hidden: true});
  await page.reload({waitUntil: 'networkidle0'});
  await page.click(expand);
  await page.waitForSelector(motion, {visible: true});
  assert.equal(await page.$(pose), null);
  assert.ok(await page.$(group + ' [data-output-id="original"]'));
  console.log('Generated kit preview, playback, filter, rename and removal passed.');
}).catch(error => { console.error(error); process.exitCode = 1; });
