/** Browser acceptance for the independent procedural-geometry experiment. */
const fs=require('node:fs');
const path=require('node:path');
const {pathToFileURL}=require('node:url');
const assert=require('node:assert/strict');
const puppeteer=require('puppeteer-core');
const {chromePath}=require('./chrome-path.cjs');

async function main(){
  const dir=path.resolve(process.argv[2]||path.join(__dirname,'../../storage/previews/procedural-generator'));
  const browser=await puppeteer.launch({executablePath:chromePath(),headless:true,
    args:['--no-sandbox','--disable-dev-shm-usage','--enable-unsafe-swiftshader']});
  const errors=[],requests=[];const report={checks:[],screenshots:[]};
  try{
    let page;
    const createPage=async(width,height)=>{
      page=await browser.newPage();await page.setViewport({width,height,deviceScaleFactor:1});
      page.on('pageerror',e=>errors.push(e.message));
      await page.setRequestInterception(true);
      page.on('request',r=>{if(/^(file:|data:|about:)/.test(r.url()))r.continue();else{requests.push(r.url());r.abort();}});
    };
    await createPage(1440,960);
    const open=async()=>{
      await page.goto(pathToFileURL(path.join(dir,'index.html')).href,{waitUntil:'load'});
      await page.waitForFunction(()=>window.__previewReady||window.__previewError,{timeout:60000});
      const error=await page.evaluate(()=>window.__previewError);assert.equal(error,undefined,error);
      await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
    };
    await open();
    const constraints=await page.evaluate(()=>window.generatorDemo.blueprint.constraints);
    assert(constraints.rotor_outer_radius<constraints.stator_bore_radius);
    assert(constraints.shaft_radius<constraints.bearing_bore_radius);
    report.checks.push('Positive radial air gap and bearing clearance in the design');
    const states=[];
    for(const [name,t] of [['assembled',0],['cutaway',9],['exploded',18],['reassembled',24]]){
      const result=await page.evaluate(t=>window.generatorDemo.seek(t),t);
      assert.equal(result.webglError,0);assert.equal(Object.keys(result.parts).length,23);
      assert(result.triangles>10000);states.push(result);
      await page.screenshot({path:path.join(dir,name+'.png'),fullPage:true});report.screenshots.push(name+'.png');
    }
    assert(states[2].parts.rotor.position[2]>4);
    assert.equal(states[3].explode,0);
    for(const id of Object.keys(states[0].parts))assert.deepEqual(states[0].parts[id].position,states[3].parts[id].position);
    assert.deepEqual(states[0].parts.stator.quaternion,states[1].parts.stator.quaternion);
    assert.notDeepEqual(states[0].parts.rotor.quaternion,states[1].parts.rotor.quaternion);
    report.checks.push('All 23 parts rendered; rotor rotates, stator stays fixed; reassembly restores every position');
    const reference=await page.evaluate(()=>window.generatorDemo.seek(9));
    await page.evaluate(()=>{window.generatorDemo.seek(24);window.generatorDemo.seek(0);});
    const repeat=await page.evaluate(()=>window.generatorDemo.seek(9));assert.deepEqual(reference,repeat);
    await open();const reload=await page.evaluate(()=>window.generatorDemo.seek(9));assert.deepEqual(reference,reload);
    report.checks.push('Deterministic pixels and transforms on backward seek and reload');
    await page.click('[data-part="coil_10"]');
    assert.equal(await page.$eval('#part-title',el=>el.textContent),'Cuộn dây 10');
    await page.click('[data-view="exploded"]');
    assert.equal((await page.evaluate(()=>window.generatorDemo.inspect())).explode,1);
    await page.click('[data-time="0"]');await page.click('#play');
    await page.waitForFunction(()=>window.generatorDemo.time>.15);
    await page.click('#play');
    const paused=await page.evaluate(()=>window.generatorDemo.time);
    await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
    assert.equal(await page.evaluate(()=>window.generatorDemo.time),paused);
    report.checks.push('Part selection, view switching, playback and pause work');
    await page.close();await createPage(390,844);await open();
    await page.evaluate(()=>{window.generatorDemo.select('rotor');window.generatorDemo.seek(9);});
    const overflow=await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth);assert(!overflow,'Mobile horizontal overflow');
    await page.screenshot({path:path.join(dir,'mobile.png'),fullPage:true});report.screenshots.push('mobile.png');
    report.checks.push('390px viewport has no horizontal overflow');
    assert.deepEqual(errors,[]);assert.deepEqual(requests,[]);
    report.checks.push('No JavaScript/WebGL errors and no network requests');
    report.passed=true;report.triangles=states[0].triangles;report.parts=23;
  }finally{
    await browser.close();report.errors=errors;report.externalRequests=requests;
    fs.writeFileSync(path.join(dir,'check-report.json'),JSON.stringify(report,null,2)+'\n');
  }
  console.log(JSON.stringify(report));
}
main().catch(e=>{console.error(e);process.exitCode=1;});
