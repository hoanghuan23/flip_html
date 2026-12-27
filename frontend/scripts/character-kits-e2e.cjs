/** Real uploads, persistence and shared library in the browser. No AI calls. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {runKitTest} = require('./kit-fixture.cjs');

runKitTest(async ({page, url, temporary}) => {
  await page.goto(url, {waitUntil: 'networkidle0'});
  const inputSelector = '[aria-label="Chọn ảnh cho bộ kit"]';
  const waitReady = async () => {
    await page.waitForFunction(selector => {
      const input = document.querySelector(selector);
      return input && !input.disabled;
    }, {}, inputSelector);
  };
  const waitCount = count => page.waitForFunction(count => document.querySelectorAll('article[data-kit-id]:not([data-output-id])').length === count, {}, count);
  const upload = async names => {
    await waitReady();
    await (await page.$(inputSelector)).uploadFile(...names.map(name => path.join(temporary, name)));
    await waitReady();
  };
  await waitReady();
  assert.equal(await page.$$eval('article[data-kit-id]:not([data-output-id])', nodes => nodes.length), 0);
  assert.deepEqual(await page.$$eval('[aria-label="Lọc bộ kit"] button', nodes => nodes.map(node => node.textContent)), ['Tất cả']);
  await upload(['Bình cứu hỏa.png', 'equipment.jpg', 'vector.svg', 'item.webp']);
  await waitCount(4);
  await page.$eval(inputSelector, node => node.closest('section').scrollIntoView({behavior: 'instant', block: 'start'}));
  await page.waitForFunction(() => [...document.querySelectorAll('article[data-kit-id]:not([data-output-id]) img')].every(img => img.complete && img.naturalWidth > 0));
  const images = await page.$$eval('article[data-kit-id]:not([data-output-id]) img', nodes => nodes.map(node => node.src));
  assert.ok(images.every(src => src.includes('/styles/shared/kits/')));
  const imageSizes = await page.$$eval('article[data-kit-id]:not([data-output-id]) img', nodes => nodes.map(node => {
    const image = node.getBoundingClientRect(), preview = node.parentElement.getBoundingClientRect();
    return image.height <= preview.height + 1 && image.width <= preview.width + 1;
  }));
  assert.ok(imageSizes.every(Boolean), 'Previews stay inside cards');
  await (await page.$('section:has(> input[aria-label="Chọn ảnh cho bộ kit"])')).screenshot({path: path.join(temporary, 'desktop.png')});

  await page.click('[aria-label="Đổi tên kit Bình cứu hỏa"]');
  await page.type('[aria-label="Tên kit Bình cứu hỏa"]', 'Bình chữa cháy');
  await page.keyboard.press('Enter');
  await page.waitForSelector('[aria-label="Đổi tên kit Bình chữa cháy"]');
  await page.click('[aria-label="Data Visualization"][aria-pressed]');
  await waitReady();
  await waitCount(4);
  assert.ok(await page.$('[aria-label="Đổi tên kit Bình chữa cháy"]'), 'Renamed character remains available after switching style');
  assert.ok((await page.$eval('article[data-kit-id]:not([data-output-id]) img', node => node.src)).includes('/styles/shared/kits/'));
  await page.click('[aria-label="Character Cartoon - 2D"][aria-pressed]');
  await waitReady();
  await waitCount(4);
  await page.reload({waitUntil: 'networkidle0'});
  await waitReady();
  await waitCount(4);
  assert.ok(await page.$('[aria-label="Đổi tên kit Bình chữa cháy"]'));
  await upload(['broken.png', 'vector.svg']);
  await waitCount(5);
  assert.ok(await page.$eval('#phong-cach [role="alert"]', node => node.textContent.includes('broken.png')));
  await page.setViewport({width: 390, height: 844});
  await page.$eval(inputSelector, node => node.closest('section').scrollIntoView({behavior: 'instant', block: 'start'}));
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), 'Mobile layout fits viewport');
  await (await page.$('section:has(> input[aria-label="Chọn ảnh cho bộ kit"])')).screenshot({path: path.join(temporary, 'mobile.png')});

  const saved = (await (await fetch(url + '/api/styles/character-cartoon/kits')).json()).kits;
  const firstKit = saved.find(kit => kit.name === 'Bình chữa cháy');
  const directory = kit => path.join(temporary, 'skills/templates/character_kits', kit.folder || kit.id);
  let failDelete = true;
  await page.setRequestInterception(true);
  page.on('request', request => {
    if (failDelete && request.url().endsWith('/' + firstKit.id + '/delete')) {
      failDelete = false;
      void request.respond({status: 503, contentType: 'application/json', body: JSON.stringify({detail: 'Không thể xóa ảnh. Hãy thử lại.'})});
    } else void request.continue();
  });
  const deleteButton = '[aria-label="Xóa kit Bình chữa cháy"]';
  await page.click(deleteButton);
  await waitReady();
  await waitCount(5);
  assert.ok(await page.$eval('#phong-cach [role="alert"]', node => node.textContent.includes('Không thể xóa ảnh')));
  assert.ok(fs.existsSync(path.join(directory(firstKit), 'image.json')), 'Failed delete keeps metadata');
  await page.click(deleteButton);
  await waitReady();
  await waitCount(4);
  assert.ok(!fs.existsSync(directory(firstKit)), 'Delete removes original image and image.json');
  assert.equal((await fetch(url + firstKit.imageUrl)).status, 404);

  const item = saved.find(kit => kit.filename === 'item.webp');
  const card = 'article[data-kit-id="' + item.id + '"]:not([data-output-id])';
  await page.click(card + ' button[aria-haspopup="dialog"]');
  await page.waitForSelector('dialog[open] img', {visible: true});
  await page.click('dialog [aria-label="Đóng ảnh"]');
  await page.click(card + ' button[aria-label^="Xóa kit "]');
  await waitReady();
  await waitCount(3);
  assert.ok(!fs.existsSync(directory(item)));
  await page.reload({waitUntil: 'networkidle0'});
  await waitReady();
  await waitCount(3);
  assert.equal(await page.$(deleteButton), null, 'Deleted image stays removed after reload');
  for (const count of [2, 1, 0]) {
    await page.click('article[data-kit-id]:not([data-output-id]) button[aria-label^="Xóa kit "]');
    await waitReady();
    await waitCount(count);
  }
  assert.deepEqual((await (await fetch(url + '/api/styles/shared/kits')).json()).kits, []);
  assert.ok(await page.$eval('#phong-cach', node => node.textContent.includes('Chưa có ảnh trong bộ kit.')));
  await page.click('[aria-label="Data Visualization"][aria-pressed]');
  await waitReady();
  await waitCount(0);
  console.log('Kit upload, preview, persistence, style switching and deletion passed.');
}).catch(error => { console.error(error); process.exitCode = 1; });
