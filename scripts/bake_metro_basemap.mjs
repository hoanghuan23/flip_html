// Freeze OpenFreeMap imagery once; the metro player and renderer stay offline.
// node scripts/bake_metro_basemap.mjs [preview directory]
import {createRequire} from 'node:module';
import {readFile, writeFile, mkdir} from 'node:fs/promises';
import {resolve, join} from 'node:path';
import {createServer} from 'node:http';
import {tmpdir} from 'node:os';
import {execFile} from 'node:child_process';
import {promisify} from 'node:util';
const exec = promisify(execFile);
const require = createRequire(resolve('frontend/package.json'));
const puppeteer = require('puppeteer-core');
const project = resolve(process.argv[2] || 'previews/f2cba6e77cdc446faf7ac79aae73f56e');
const assets = join(project, 'assets');
const cache = join(tmpdir(), 'flip-metro-map-cache');
await mkdir(cache, {recursive:true});
const userAgent = 'FlipHTML-Metro-Basemap/1.0';
const center = [106.73, 10.82], zoom = 12;
const width = 2092, height = 1836;
const styleUrl = 'https://tiles.openfreemap.org/styles/liberty';
let active = 0, fetched = 0, bytes = 0;
const queue = [];
async function resource(url) {
  const key = Buffer.from(url).toString('base64url');
  const path = join(cache, key);
  try { return await readFile(path); } catch {}
  if (active >= 4) await new Promise(r => queue.push(r));
  active++; 
  try {
    const {stdout:data} = await exec('curl',['--fail','--silent','--show-error','--max-time','30','--retry','2','--user-agent',userAgent,url],{encoding:'buffer',maxBuffer:10*1024*1024});
    bytes += data.length; fetched++;
    if (bytes > 50*1024*1024 || fetched > 3000) throw new Error('Offline map download limit exceeded');
    await writeFile(path, data);
    return data;
  } finally { active--; queue.shift()?.(); }
}
const style = JSON.parse(await resource(styleUrl));
const tileJSON = JSON.parse(await resource('https://tiles.openfreemap.org/planet'));
// Geographic labels are placed separately by the editorial composition.
style.layers = style.layers.filter(layer => layer.type !== 'symbol' && layer.id !== 'natural_earth');
style.sources = {openmaptiles:{type:'vector',tiles:['http://127.0.0.1:PORT/tiles/{z}/{x}/{y}.pbf'],minzoom:0,maxzoom:14}};
style.sprite = 'http://127.0.0.1:PORT/sprites/ofm';
// Match the Hanoi film's quiet paper/blue/green palette at the source-style level.
for (const layer of style.layers) {
  const paint = layer.paint || {};
  if (layer.id === 'background') paint['background-color'] = '#f3f0e8';
  if (layer.id === 'water') paint['fill-color'] = '#81c6e4';
  if (layer.id.startsWith('waterway')) paint['line-color'] = '#81c6e4';
  if (layer.id === 'landuse_residential') paint['fill-color'] = '#ecece5';
  if (['park','landcover_wood','landcover_grass'].includes(layer.id)) paint['fill-color'] = '#bdd8c5';
  if (/^(road|tunnel|bridge)_/.test(layer.id) && layer.type === 'line' && !/rail/.test(layer.id)) {
    paint['line-color'] = /casing/.test(layer.id) ? '#b8c2c5' : /motorway|trunk|primary|secondary/.test(layer.id) ? '#fffbea' : '#ffffff';
  }
  if (layer.id === 'road_minor' || layer.id === 'road_minor_casing') {
    layer.minzoom = 11;
    paint['line-opacity'] = 1;
    paint['line-width'] = ['interpolate',['exponential',1.2],['zoom'],11,layer.id.endsWith('casing') ? 1 : .6,14,layer.id.endsWith('casing') ? 3.5 : 2.5,20,layer.id.endsWith('casing') ? 20 : 18];
  }
  if (layer.id === 'building') paint['fill-color'] = '#dce0dc';
}
const maplibre = await readFile(require.resolve('maplibre-gl/dist/maplibre-gl.js'));
const html = `<!doctype html><style>html,body,#map{margin:0;width:100%;height:100%;overflow:hidden}</style><div id="map"></div><script src="/maplibre.js"></script><script>
const map = new maplibregl.Map({container:'map',style:${JSON.stringify(style)},center:${JSON.stringify(center)},zoom:${zoom},interactive:false,attributionControl:false,fadeDuration:0,renderWorldCopies:false,canvasContextAttributes:{preserveDrawingBuffer:true}});
window.map=map;window.mapErrors=[];map.on('error',e=>mapErrors.push(String(e.error)));
window.mapReady=new Promise(r=>map.once('idle',r));
</script>`;
const server = createServer(async (req,res) => {
  try {
    if (req.url.startsWith('/tiles/')) {
      const [z,x,y] = req.url.slice(7).replace('.pbf','').split('/');
      const url = tileJSON.tiles[0].replace('{z}',z).replace('{x}',x).replace('{y}',y);
      res.setHeader('Content-Type','application/x-protobuf');res.end(await resource(url));
    } else if (req.url.startsWith('/sprites/')) {
      const extension = req.url.endsWith('.json') ? '.json' : '.png';
      const original = JSON.parse(await resource(styleUrl)).sprite;
      res.setHeader('Content-Type',extension === '.json' ? 'application/json' : 'image/png');
      res.end(await resource(original+extension));
    } else {
      res.setHeader('Content-Type',req.url === '/maplibre.js' ? 'text/javascript' : 'text/html');
      res.end(req.url === '/maplibre.js' ? maplibre : html.replaceAll(':PORT',':'+server.address().port));
    }
  } catch(error) { console.error(String(error));res.statusCode=502;res.end(String(error)); }
});
await new Promise(r => server.listen(0,'127.0.0.1',r));
const browser = await puppeteer.launch({executablePath:process.env.CHROME || '/usr/bin/google-chrome',headless:true,args:['--no-sandbox','--disable-dev-shm-usage','--use-gl=angle','--use-angle=swiftshader','--enable-unsafe-swiftshader']});
try {
  const page = await browser.newPage();
  await page.setViewport({width,height,deviceScaleFactor:1});
  page.on('pageerror',error=>console.error(String(error)));
  await page.goto(`http://127.0.0.1:${server.address().port}`,{waitUntil:'networkidle0',timeout:120000});
  await page.waitForFunction(() => map.loaded() && map.areTilesLoaded(),{timeout:90000});
  for (const [name,scale] of [['metro-wide',1],['metro-detail',2]]) {
    if (scale !== 1) {
      await page.setViewport({width:width*scale,height:height*scale,deviceScaleFactor:1});
      await page.evaluate(z => {
        map.resize(); map.jumpTo({zoom:z}); map.triggerRepaint();
      },zoom+Math.log2(scale));
      await page.waitForFunction(() => map.loaded() && map.areTilesLoaded(),{timeout:90000});
    }
    const errors = await page.evaluate(() => window.mapErrors);
    if (errors.length) throw new Error(JSON.stringify({errors}));
    const png = join(cache,name+'.png');
    await page.screenshot({path:png});
    await exec('ffmpeg',['-v','error','-y','-i',png,'-frames:v','1','-c:v','libwebp','-lossless','1','-compression_level','4',join(assets,name+'.webp')]);
    console.log(`${name}: ${width*scale} × ${height*scale}, zoom ${zoom+Math.log2(scale)}`);
  }
  const metadata = {source:styleUrl,attribution:'© OpenStreetMap contributors · OpenMapTiles · OpenFreeMap',center,zoom,worldSize:512*Math.pow(2,zoom),width,height,images:[{file:'metro-wide.webp',scale:1},{file:'metro-detail.webp',scale:2}],fetched,bytes,capturedAt:new Date().toISOString()};
  await writeFile(join(assets,'basemap.json'),JSON.stringify(metadata,null,2)+'\n');
  console.log(JSON.stringify({cache,fetched,bytes}));
} finally { await browser.close(); server.close(); }
