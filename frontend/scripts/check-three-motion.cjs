/** Checks the production WebGL bundle in the same opaque iframe used by the UI. */
const fs=require('node:fs');const path=require('node:path');
const puppeteer=require('puppeteer-core');const {chromePath}=require('./chrome-path.cjs');
async function main(){
 const input=JSON.parse(fs.readFileSync(0,'utf8')),root=path.resolve(input.root);
 const source=input.html.replace(/<script src="(assets\/three-motion-[a-f0-9]{24}\.js)"><\/script>/g,(_,file)=>
  '<script>'+fs.readFileSync(path.join(root,file),'utf8').replace(/<\/script/gi,'<\\/script')+'</script>');
 const browser=await puppeteer.launch({executablePath:chromePath(),headless:true,args:[
  '--no-sandbox','--disable-dev-shm-usage','--enable-unsafe-swiftshader']});
 try{
  const page=await browser.newPage();page.setDefaultTimeout(60000);const errors=[];
  await page.setViewport({width:1920,height:1080,deviceScaleFactor:1});
  page.on('pageerror',e=>errors.push(e.message));await page.setRequestInterception(true);
  page.on('request',r=>{if(r.url().startsWith('data:')||r.url()==='about:blank')r.continue();else{errors.push('Unexpected request '+r.url());r.abort();}});
  async function mount(){
   await page.setContent('<html><body style="margin:0"><iframe sandbox="allow-scripts" style="border:0;width:1920px;height:1080px"></iframe></body></html>');
   await page.evaluate(source=>{
    const frame=document.querySelector('iframe');let next=0;const pending=new Map();
    window.ready=new Promise((resolve,reject)=>window.addEventListener('message',e=>{
     if(e.source!==frame.contentWindow)return;const d=e.data;
     if(d.type==='preview-ready')resolve();if(d.type==='preview-error')reject(Error(d.message));
     if(d.type==='motion-rendered'){const p=pending.get(d.id);if(p){pending.delete(d.id);d.error?p.reject(Error(d.error)):p.resolve(d);}}
    }));
    window.sample=t=>new Promise((resolve,reject)=>{const id=++next;pending.set(id,{resolve,reject});
     frame.contentWindow.postMessage({type:'motion-render',id,t,inspect:true},'*');});
    frame.srcdoc=source;
   },source);
   await page.evaluate(()=>Promise.race([window.ready,new Promise((_,reject)=>setTimeout(()=>reject(Error('Three.js ready timeout')),55000))]));
  }
  await mount();
  const times=input.captureOnly?[input.screenshotTime??input.duration*.83]:[0,input.duration*.43,input.duration*.83,input.duration,
   ...(input.actions||[]).flatMap(a=>[a.start, (a.start+a.end)/2, Math.min(input.duration,a.end)])];
  const samples=[];
  for(const t of [...new Set(times)].sort((a,b)=>a-b)){
   const result=await page.evaluate(t=>window.sample(t),t);samples.push(result);
   if(result.webglError)errors.push('WebGL error '+result.webglError);
   if(!result.state||(input.expectedParts??[]).some(id=>!result.state.parts[id]))errors.push('Missing model parts');
   if(result.triangles<12)errors.push('No model geometry rendered');
  }
  if(!input.captureOnly){
  const t=input.duration*.43,first=await page.evaluate(t=>window.sample(t),t);
  await page.evaluate(async end=>{await window.sample(end);await window.sample(0);},input.duration);
  const second=await page.evaluate(t=>window.sample(t),t);
  if(first.hash!==second.hash||JSON.stringify(first.state)!==JSON.stringify(second.state))errors.push('Backward seek changes frame');
  await mount();const reloaded=await page.evaluate(t=>window.sample(t),t);
  if(first.hash!==reloaded.hash)errors.push('Reload changes frame');
  if(new Set(samples.map(s=>s.hash)).size<2&&input.renderer!=='three-motion-v2')errors.push('Scene is static');
  }
  if(input.screenshot){await page.evaluate(t=>window.sample(t),input.screenshotTime??input.duration*.83);await page.screenshot({path:input.screenshot});}
  process.stdout.write(JSON.stringify({passed:!errors.length,errors:[...new Set(errors)],sampledFrames:samples.length,
   samples:samples.map(s=>({t:s.state.t,hash:s.hash,state:s.state,materialState:s.materialState,triangles:s.triangles})),visualReview:'requires_frame_inspection'}));
 }finally{await browser.close();}
}
main().catch(error=>{process.stderr.write(String(error.stack??error));process.exitCode=1;});
