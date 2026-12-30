// Bake a label-free OpenFreeMap vector basemap for a bounding box into one PNG.
// node scripts/bake_basemap.mjs <request.json>
// request: {bbox:[west,south,east,north], theme:'dark'|'light'|'satellite', width, height, output, cache, chrome}
// Writes <output> (PNG) and <output>.json with the Web Mercator projection of the image.
import {createRequire} from 'node:module';
import {readFile, writeFile, mkdir, rename} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import {createServer} from 'node:http';
import {dirname, join, resolve} from 'node:path';
import {fileURLToPath} from 'node:url';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const require = createRequire(join(root, 'frontend', 'package.json'));
const puppeteer = require('puppeteer-core');
const request = JSON.parse(await readFile(process.argv[2], 'utf8'));
const {bbox, theme = 'dark', width = 3840, height = 2160, output, cache, chrome} = request;
const scale = 2;  // CSS pixels × 2 keeps road widths proportional on the 2× image
const styleUrl = 'https://tiles.openfreemap.org/styles/liberty';
const userAgent = 'FlipHTML-Studio/1.0 (basemap)';
const satelliteUrl = 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}';
const attribution = theme === 'satellite' ? 'Ảnh vệ tinh © Esri, Maxar, Earthstar Geographics'
  : '© OpenStreetMap contributors · OpenMapTiles · OpenFreeMap';

const PALETTES = {
  dark: {background: '#0d1821', land: '#111f2a', residential: '#13212d', park: '#132a24', water: '#0a2f45',
         building: '#182836', major: '#34485a', minor: '#223445', casing: '#0d1821', rail: '#2a3a48'},
  light: {background: '#f3f0e8', land: '#efede6', residential: '#ecece5', park: '#bdd8c5', water: '#81c6e4',
          building: '#dce0dc', major: '#fffbea', minor: '#ffffff', casing: '#b8c2c5', rail: '#c8cccb'},
  satellite: {background: '#0b141b'},
};
const colors = PALETTES[theme];
if (!colors) throw new Error('theme must be dark, light or satellite');
const [west, south, east, north] = bbox;
if (!(west < east && south < north && Math.abs(north) < 85 && Math.abs(south) < 85)) throw new Error('invalid bbox');

const mx = lon => (lon + 180) / 360;
const my = lat => { const s = Math.sin(lat * Math.PI / 180); return .5 - Math.log((1 + s) / (1 - s)) / (4 * Math.PI); };
const lonOf = x => x * 360 - 180;
const latOf = y => Math.atan(Math.sinh(Math.PI * (1 - 2 * y))) * 180 / Math.PI;
const cssW = width / scale, cssH = height / scale;
// Fit the requested box inside the frame; the image may show a little more on one axis.
const zoom = Math.min(18, Math.log2(Math.min(cssW / (512 * (mx(east) - mx(west))), cssH / (512 * (my(south) - my(north))))));
const cx = (mx(west) + mx(east)) / 2, cy = (my(north) + my(south)) / 2;
const center = [lonOf(cx), latOf(cy)];

let fetched = 0, bytes = 0;
async function resource(url) {
  const path = join(cache, createHash('sha256').update(url).digest('hex'));
  try { return await readFile(path); } catch {}
  const response = await fetch(url, {headers: {'User-Agent': userAgent}, signal: AbortSignal.timeout(30000)});
  if (!response.ok) throw new Error(`HTTP ${response.status} ${url}`);
  const data = Buffer.from(await response.arrayBuffer());
  bytes += data.length; fetched++;
  if (bytes > 80 * 1024 * 1024 || fetched > 4000) throw new Error('basemap download limit exceeded');
  await writeFile(path + '.tmp', data); await rename(path + '.tmp', path);
  return data;
}

await mkdir(cache, {recursive: true});
let style, tileJSON;
if (theme === 'satellite') {
  // Esri World Imagery, dimmed and slightly desaturated so routes and white text stay legible.
  style = {version: 8, sources: {imagery: {type: 'raster', tileSize: 256, maxzoom: 19,
      tiles: ['http://127.0.0.1:PORT/sat/{z}/{y}/{x}']}},
    layers: [{id: 'background', type: 'background', paint: {'background-color': colors.background}},
             {id: 'imagery', type: 'raster', source: 'imagery',
              paint: {'raster-brightness-max': .72, 'raster-saturation': -.25, 'raster-contrast': .05,
                      'raster-fade-duration': 0}}]};
} else {
  style = JSON.parse(await resource(styleUrl));
  tileJSON = JSON.parse(await resource(style.sources.openmaptiles.url));
  // Labels, icons and 3D are drawn by the scene itself, never baked into the basemap.
  style.layers = style.layers.filter(layer => !['symbol', 'fill-extrusion'].includes(layer.type)
    && layer.id !== 'natural_earth');
  style.sources = {openmaptiles: {type: 'vector', tiles: ['http://127.0.0.1:PORT/tiles/{z}/{x}/{y}.pbf'],
    minzoom: 0, maxzoom: 14}};
  delete style.sprite; delete style.glyphs;
  for (const layer of style.layers) {
    const paint = layer.paint ??= {};
    const id = layer.id;
    if (layer.type === 'background') paint['background-color'] = colors.background;
    else if (layer.type === 'fill') {
      paint['fill-color'] = /water/.test(id) ? colors.water : /park|wood|grass|wetland|forest/.test(id) ? colors.park
        : /building/.test(id) ? colors.building : /residential/.test(id) ? colors.residential : colors.land;
      delete paint['fill-pattern']; paint['fill-opacity'] = 1; delete paint['fill-outline-color'];
    } else if (layer.type === 'line') {
      paint['line-color'] = /water/.test(id) ? colors.water : /rail|transit/.test(id) ? colors.rail
        : /casing/.test(id) ? colors.casing
        : /motorway|trunk|primary|secondary/.test(id) ? colors.major : colors.minor;
      delete paint['line-pattern']; delete paint['line-dasharray'];
    }
  }
}

const maplibre = await readFile(require.resolve('maplibre-gl/dist/maplibre-gl.js'));
const html = `<!doctype html><style>html,body,#map{margin:0;width:100%;height:100%;overflow:hidden;background:${colors.background}}</style>
<div id="map"></div><script src="/maplibre.js"></script><script>
const map = new maplibregl.Map({container:'map',style:${JSON.stringify(style)},center:${JSON.stringify(center)},zoom:${zoom},
  interactive:false,attributionControl:false,fadeDuration:0,renderWorldCopies:false,pixelRatio:${scale},
  canvasContextAttributes:{preserveDrawingBuffer:true}});
window.map=map;window.mapErrors=[];map.on('error',e=>mapErrors.push(String(e.error&&e.error.message||e.error)));
</script>`;
const server = createServer(async (req, res) => {
  try {
    if (req.url.startsWith('/sat/')) {
      const [z, y, x] = req.url.slice(5).split('/');
      res.setHeader('Content-Type', 'image/jpeg');
      res.end(await resource(satelliteUrl.replace('{z}', z).replace('{y}', y).replace('{x}', x)));
    } else if (req.url.startsWith('/tiles/')) {
      const [z, x, y] = req.url.slice(7).replace('.pbf', '').split('/');
      res.setHeader('Content-Type', 'application/x-protobuf');
      res.end(await resource(tileJSON.tiles[0].replace('{z}', z).replace('{x}', x).replace('{y}', y)));
    } else if (req.url === '/maplibre.js') {
      res.setHeader('Content-Type', 'text/javascript'); res.end(maplibre);
    } else {
      res.setHeader('Content-Type', 'text/html'); res.end(html.replaceAll(':PORT', ':' + server.address().port));
    }
  } catch (error) { res.statusCode = 502; res.end(String(error)); }
});
await new Promise(r => server.listen(0, '127.0.0.1', r));
const browser = await puppeteer.launch({executablePath: chrome, headless: true,
  args: ['--no-sandbox', '--disable-dev-shm-usage', '--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader']});
try {
  const page = await browser.newPage();
  await page.setViewport({width: cssW, height: cssH, deviceScaleFactor: 1});
  await page.goto(`http://127.0.0.1:${server.address().port}/`, {waitUntil: 'load', timeout: 120000});
  await page.waitForFunction(() => map.loaded() && map.areTilesLoaded() || mapErrors.length, {timeout: 180000, polling: 250});
  const errors = await page.evaluate(() => window.mapErrors);
  if (errors.length) throw new Error('map errors: ' + errors.slice(0, 3).join('; '));
  const data = await page.evaluate(() => map.getCanvas().toDataURL('image/png'));
  await mkdir(dirname(output), {recursive: true});
  await writeFile(output, Buffer.from(data.split(',')[1], 'base64'));
  const worldSize = 512 * 2 ** zoom * scale;
  const origin = [cx * worldSize - width / 2, cy * worldSize - height / 2];
  const metadata = {
    image: output.split(/[\\/]/).pop(), width, height, theme, zoom, center,
    bounds: [lonOf(origin[0] / worldSize), latOf((origin[1] + height) / worldSize),
             lonOf((origin[0] + width) / worldSize), latOf(origin[1] / worldSize)],
    projection: {type: 'web-mercator', worldSize, origin,
      formula: 'x = (lon + 180) / 360 * worldSize - origin[0]; y = (0.5 - ln((1 + sin(lat)) / (1 - sin(lat))) / (4π)) * worldSize - origin[1]; lat in radians inside sin'},
    attribution, fetched, bytes,
  };
  await writeFile(output + '.json', JSON.stringify(metadata, null, 2) + '\n');
  console.log(JSON.stringify(metadata));
} finally { await browser.close(); server.close(); }
