/** Token polling and queued/running labels in the built UI. Local fixtures only. */
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');
const assert = require('node:assert/strict');
const puppeteer = require('puppeteer-core');
const {chromePath} = require('./chrome-path.cjs');
const dist = path.resolve(__dirname, '../dist');
const id = 'e'.repeat(32), projectId = 'token-ui-fixture';
const counts = {input_tokens:120, cached_input_tokens:80, output_tokens:30,
  total_tokens:150, requests:1, unknown_requests:0};
let job = {id, projectId, styleId:'data-visualization', categoryId:'all_styles', status:'queued', stage:'script', error:null};
const posts = [];
const server = http.createServer((req, res) => {
  const pathname = new URL(req.url, 'http://localhost').pathname;
  if (req.method !== 'GET') {posts.push(pathname); res.writeHead(405); return res.end();}
  if (pathname === '/api/videos/' + id) {
    res.setHeader('Content-Type', 'application/json'); return res.end(JSON.stringify(job));
  }
  if (pathname.startsWith('/api/')) {res.writeHead(404, {'Content-Type':'application/json'}); return res.end('{}');}
  const file = path.resolve(dist, pathname === '/' ? 'index.html' : pathname.slice(1));
  if (!file.startsWith(dist + path.sep) || !fs.existsSync(file)) {res.writeHead(404); return res.end();}
  res.setHeader('Content-Type', {'.html':'text/html','.js':'text/javascript','.css':'text/css','.png':'image/png'}[path.extname(file)] || 'application/octet-stream');
  fs.createReadStream(file).pipe(res);
});
(async()=>{
  let browser;
  try {
    await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
    browser=await puppeteer.launch({executablePath:chromePath(),headless:true,args:['--no-sandbox']});
    const page=await browser.newPage(); const errors=[];
    page.on('pageerror',error=>errors.push(error.message));
    await page.goto('http://127.0.0.1:'+server.address().port,{waitUntil:'networkidle0'});
    await page.evaluate(({id,projectId})=>{
      const state=JSON.parse(localStorage.getItem('ai-video-studio:v1'));
      const p={...state.projects[0],id:projectId,videoJobId:id,styleId:'data-visualization',categoryId:'all_styles',tokenUsage:{}};
      localStorage.setItem('ai-video-studio:v1',JSON.stringify({...state,projects:[p],activeId:projectId}));
    },{id,projectId});
    await page.reload({waitUntil:'networkidle0'});
    await page.waitForFunction(()=>document.querySelector('#phong-cach button[aria-busy]')?.textContent.includes('Dừng'));
    assert.ok(await page.$eval('#xem-truoc',n=>n.textContent.includes('chưa phát sinh lượt gọi AI')));
    job={...job,status:'running',stage:'graphics',
      script:{id:'b'.repeat(32),projectId,status:'succeeded',stage:'completed',error:null,result:null,tokenUsage:{script:counts}},
      graphics:{id:'c'.repeat(32),projectId,status:'running',stage:'compiling',completed:0,total:1,error:null,result:null,
        tokenUsage:{images:counts,animation:counts}}};
    await page.waitForFunction(()=>document.querySelector('#xem-truoc table tfoot')?.textContent.includes('450'));
    assert.ok(await page.$eval('[aria-label="Token Tạo kịch bản"]',n=>n.textContent.includes('120')));
    assert.ok(await page.$eval('#phong-cach button[aria-busy]',n=>n.textContent.includes('Dừng')));
    job.graphics.tokenUsage.animation={...counts,output_tokens:80,total_tokens:200};
    await page.waitForFunction(()=>document.querySelector('#xem-truoc table tfoot')?.textContent.includes('500'));
    await page.reload({waitUntil:'networkidle0'});
    await page.waitForFunction(()=>document.querySelector('#xem-truoc table tfoot')?.textContent.includes('500'));
    assert.deepEqual(posts,[]); assert.deepEqual(errors,[]);
    console.log('Token UI: queued explanation, live counts from empty draft, polling/reload totals, no duplicate counting; no AI requests');
  } finally {if(browser)await browser.close();server.close();}
})().catch(error=>{console.error(error);process.exitCode=1});
