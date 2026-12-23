/** Persistent Skill chat, explicit selection, stale analyses, and 2D-only gating. No paid AI. */
const fs = require('node:fs');
const http = require('node:http');
const os = require('node:os');
const path = require('node:path');
const assert = require('node:assert/strict');
const puppeteer = require('puppeteer-core');
const {chromePath} = require('./chrome-path.cjs');
const config = JSON.parse(fs.readFileSync(path.resolve(__dirname, '../../config/style_config.json')));
const dist = path.resolve(__dirname, '../dist');
const rootId = 'a'.repeat(32), sessionId = 'b'.repeat(32), analysisId = 'c'.repeat(32);
const itemId = 'd'.repeat(32);
let root, session, analyses = 0, saves = 0, clock = 0;
const received = [];
const stamp = () => new Date(Date.UTC(2026, 11, 15, 0, 0, ++clock)).toISOString();
function finishAnalysis() {
  const id = analyses === 1 ? analysisId : 'e'.repeat(32);
  session.analysis = {id, snapshotId: root.id, warnings: [], items: [{id:itemId, number:1, title:'Nét vẽ',
    before:'Nét mảnh', after:'Nét rõ hơn', rule:'Ưu tiên nét rõ ở khung hình nhỏ.',
    phaseIds:['1','2'], evidence:['strokeWidth trong source TSX tăng từ 1 lên 2.'], verification:'source', applied:false}]};
  session.messages.push({id:'analysis-'+analyses, role:'assistant', analysisId:id, text:'Phát hiện 1 thay đổi có thể tái sử dụng.'});
  Object.assign(session, {status:'succeeded', stage:'completed', error:null, outdated:false, updatedAt:stamp()});
}
const server = http.createServer(async (req, res) => {
  const pathname = new URL(req.url, 'http://localhost').pathname;
  const json = (value, status=200) => {res.writeHead(status, {'Content-Type':'application/json'});res.end(JSON.stringify(value));};
  if (req.method === 'POST') {
    let raw=''; for await (const part of req) raw+=part;
    const body=JSON.parse(raw);
    received.push({pathname, body});
    if (pathname === '/api/skill-improvements') {
      if (!session) {
        analyses++;
        session={id:sessionId, projectId:root.projectId, snapshotId:root.id, rootSnapshotId:rootId,
          styleId:'character-cartoon', styleName:'Character Cartoon', styleRevision:1, revision:1, status:'queued', stage:'analyzing',
          analysis:null, messages:[], tokenUsage:{}, error:null, outdated:false, updatedAt:stamp()};
      }
      return json(session,202);
    }
    if (pathname === `/api/skill-improvements/${sessionId}/messages`) {
      if (session.outdated || body.analysisId !== session.analysis.id || body.revision !== session.revision)
        return json({detail:'Hãy phân tích lại.'},409);
      session.revision++; session.updatedAt=stamp();
      session.messages.push({id:body.requestId,role:'user',analysisId:body.analysisId,text:body.text});
      if (body.text.startsWith('Giải thích')) {
        session.messages.push({id:'explanation',role:'assistant',analysisId:body.analysisId,text:'Quy tắc giúp nét vẽ dễ đọc hơn.'});
      } else {
        session.status='running'; session.stage='saving';
      }
      return json(session,202);
    }
    if (pathname === `/api/skill-improvements/${sessionId}/reanalyze`) {
      analyses++;
      Object.assign(session,{revision:session.revision+1,status:'queued',stage:'analyzing',updatedAt:stamp()});
      return json(session,202);
    }
    return json({detail:'Unexpected mutation'},400);
  }
  if (pathname === '/api/style-config') return json(config);
  if (pathname === '/api/projects') return json({projects:[]});
  if (pathname === `/api/skill-improvements/${sessionId}`) return json(session);
  if (pathname === `/api/previews/${rootId}`) return json(root);
  if (pathname.startsWith('/api/')) {res.writeHead(404);return res.end();}
  const file=path.resolve(dist,pathname==='/'?'index.html':pathname.slice(1));
  if (!file.startsWith(dist+path.sep)||!fs.existsSync(file)){res.writeHead(404);return res.end();}
  res.setHeader('Content-Type',{'.html':'text/html','.js':'text/javascript','.css':'text/css'}[path.extname(file)]||'application/octet-stream');
  fs.createReadStream(file).pipe(res);
});
(async()=>{
  let browser;
  try {
    await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
    browser=await puppeteer.launch({executablePath:chromePath(),headless:true,args:['--no-sandbox']});
    const page=await browser.newPage(), errors=[];
    page.on('pageerror',error=>errors.push(error.message));
    await page.setViewport({width:1440,height:1000});
    await page.goto(`http://127.0.0.1:${server.address().port}`,{waitUntil:'networkidle0'});
    const trigger='#xem-truoc button[aria-haspopup="dialog"]';
    assert.equal(await page.$eval(trigger,b=>b.disabled),true);
    const project=await page.evaluate(()=>JSON.parse(localStorage.getItem('ai-video-studio:v1')).projects[0]);
    Object.assign(project,{scriptId:'f'.repeat(32),categoryId:'all_styles',styleId:'data-visualization'});
    root={id:rootId,rootSnapshotId:rootId,editSessionId:'1'.repeat(32),revision:'2'.repeat(64),projectId:project.id,
      scriptId:project.scriptId,categoryId:project.categoryId,styleId:'character-cartoon',styleRevision:1,complete:true,renderer:'motion-canvas-v1',
      sourceSignature:JSON.stringify({projectId:project.id,scriptId:project.scriptId,categoryId:project.categoryId,styleId:'character-cartoon'}),
      duration:4,width:1920,height:1080,phases:[{id:'1',name:'Cảnh 1',duration:4,url:`/api/previews/${rootId}/phase_1.html`}]};
    const seed=await page.evaluateOnNewDocument(project=>{
      if (window.top === window) localStorage.setItem('ai-video-studio:v1',JSON.stringify({version:1,projects:[project],activeId:project.id}));
    },{...project,snapshot:root});
    await page.reload({waitUntil:'networkidle0'});
    await page.removeScriptToEvaluateOnNewDocument(seed.identifier);
    const open=async()=>{
      await page.$eval(trigger,node=>node.scrollIntoView({block:'center',behavior:'instant'}));
      await page.click(trigger);await page.waitForSelector('dialog[open]');
    };
    await open();
    await page.waitForFunction(()=>document.querySelector('dialog')?.textContent.includes('AI đang đối chiếu'));
    assert.ok(await page.$eval('dialog',node=>node.textContent.includes('Character Cartoon')));
    finishAnalysis();
    await page.waitForSelector('[aria-label="Các thay đổi có thể đồng bộ"]');
    await page.type('textarea[aria-label="Nội dung chat cải tiến Skill"]','Giải thích mục 1');
    await page.click('button[aria-label="Gửi tin nhắn cải tiến Skill"]');
    await page.waitForFunction(()=>document.querySelector('dialog')?.textContent.includes('Quy tắc giúp nét vẽ dễ đọc hơn.'));
    assert.equal(saves,0);
    await page.type('textarea[aria-label="Nội dung chat cải tiến Skill"]','Cập nhật mục 1');
    await page.click('button[aria-label="Gửi tin nhắn cải tiến Skill"]');
    await page.waitForFunction(()=>document.querySelector('dialog')?.textContent.includes('Đang kiểm tra và lưu'));
    const send=received.find(row=>row.body.text==='Cập nhật mục 1').body;
    assert.equal(send.analysisId,analysisId);assert.match(send.requestId,/^[a-f0-9]{32}$/);
    await page.keyboard.press('Escape');
    await open();
    assert.equal(analyses,1,'Reopening while working must reuse the existing analysis');
    saves++;
    session.analysis.items[0].applied=true;
    session.messages.push({id:'saved',role:'assistant',analysisId,text:'Đã cập nhật Skill thành công.'});
    Object.assign(session,{status:'succeeded',stage:'completed',styleRevision:2,publication:'3'.repeat(32),updatedAt:stamp()});
    config.styles.find(style=>style.id==='character-cartoon').revision=2;
    await page.waitForFunction(()=>document.querySelector('dialog')?.textContent.includes('Đã đồng bộ'));
    await page.screenshot({path:process.env.SKILL_UI_SCREENSHOT||path.join(os.tmpdir(),'skill-improvements-desktop.png')});
    await page.keyboard.press('Escape');
    await page.reload({waitUntil:'networkidle0'});await open();
    await page.waitForFunction(()=>document.querySelector('dialog')?.textContent.includes('Đã cập nhật Skill thành công.'));
    assert.equal(analyses,1);assert.equal(saves,1);
    session.outdated=true;session.updatedAt=stamp();
    await page.waitForFunction(()=>document.querySelector('dialog')?.textContent.includes('Video đã được chỉnh sửa thêm.'));
    assert.equal(await page.$eval('textarea[aria-label="Nội dung chat cải tiến Skill"]',node=>node.disabled),true);
    const reanalyze=await page.evaluateHandle(()=>[...document.querySelectorAll('dialog button')].find(b=>b.textContent.includes('Phân tích lại')));
    await reanalyze.asElement().click();await reanalyze.dispose();
    await page.waitForFunction(()=>document.querySelector('dialog')?.textContent.includes('AI đang đối chiếu'));
    finishAnalysis();
    await page.waitForFunction(()=>!document.querySelector('textarea[aria-label="Nội dung chat cải tiến Skill"]').disabled);
    assert.equal(analyses,2);
    await page.setViewport({width:390,height:844});
    const fits=await page.$eval('dialog',node=>{const r=node.getBoundingClientRect();return r.left>=0&&r.right<=390&&r.top>=0&&r.bottom<=844&&node.scrollWidth<=node.clientWidth;});
    assert.ok(fits,'Mobile dialog fits viewport');
    await page.screenshot({path:path.join(os.tmpdir(),'skill-improvements-mobile.png')});
    await page.click('button[aria-label="Đóng chat cải tiến Skill"]');
    root={...root,styleId:'nguoi-que',renderer:'legacy-renderer-v1'};
    const unsupported=await page.evaluateOnNewDocument(root=>{
      if (window.top !== window) return;
      const state=JSON.parse(localStorage.getItem('ai-video-studio:v1'));state.projects[0].snapshot=root;
      localStorage.setItem('ai-video-studio:v1',JSON.stringify(state));
    },root);
    await page.reload({waitUntil:'networkidle0'});await page.removeScriptToEvaluateOnNewDocument(unsupported.identifier);
    assert.equal(await page.$(trigger),null,'Unsupported style must not expose the improvement action');
    assert.deepEqual(errors,[]);
    console.log('PASS: 2D gating, actual snapshot style, initial analysis, explanations, explicit update, close/reopen/reload, stale analysis and reanalysis, mobile layout, no browser errors.');
  } finally {await browser?.close();await new Promise(resolve=>server.close(resolve));}
})().catch(error=>{console.error(error);process.exitCode=1;});
