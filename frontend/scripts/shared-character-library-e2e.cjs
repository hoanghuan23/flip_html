/** Saved AI outputs and character mentions are shared across graphics styles. */
const assert = require('node:assert/strict');
const {runKitTest, seedKit} = require('./kit-fixture.cjs');

runKitTest(async ({page, url, temporary}) => {
  const id = await seedKit(url, temporary);
  const shared = await (await fetch(url + '/api/styles/shared/kits?origin=ai')).json();
  assert.equal(shared.kits[0].id, id);
  for (const style of ['character-cartoon', 'data-visualization']) {
    const base = url + '/api/styles/' + style;
    assert.deepEqual(await (await fetch(base + '/kits?origin=ai')).json(), shared);
    const {characters} = await (await fetch(base + '/characters')).json();
    assert.ok(characters.some(character => character.id === id));
  }

  const requests = [];
  page.on('request', request => {
    if (request.method() === 'POST' || request.url().includes('/kit-sessions')) requests.push(request.url());
  });
  await page.goto(url, {waitUntil: 'networkidle0'});
  const expand = '[aria-label="Mở rộng thư viện kit"]';
  const search = '[aria-label="Tìm kit nhân vật"]';
  const group = `[data-character-id="${id}"]`;
  await page.click(expand);
  await page.waitForSelector(group, {visible: true});
  await page.type(search, 'binh');
  await page.click('[aria-label="Data Visualization"][aria-pressed]');
  await page.waitForSelector('[aria-label="Data Visualization"][aria-pressed="true"]');
  assert.equal(await page.$eval(search, node => node.value), 'binh');
  assert.equal(await page.$$eval(group + ' article', cards => cards.length), 2);
  await page.reload({waitUntil: 'networkidle0'});
  assert.equal(await page.$eval(search, node => node.checkVisibility()), false);
  await page.click(expand);
  await page.waitForSelector(group, {visible: true});
  assert.equal(await page.$$eval(group + ' article', cards => cards.length), 2);
  assert.deepEqual(requests, []);
  console.log('Shared kit style changes, mentions, saved outputs and reload passed.');
}).catch(error => { console.error(error); process.exitCode = 1; });
