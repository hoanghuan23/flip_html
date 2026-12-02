import {build} from 'esbuild';
import {createHash} from 'node:crypto';
import {readFile, readdir, writeFile, mkdir} from 'node:fs/promises';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const style = path.join(root, 'skills/styles/art-svg');
const files = [path.join(style, 'runtime.ts'), ...(await readdir(path.join(style, 'lib'))).filter(f => f.endsWith('.ts')).sort().map(f => path.join(style, 'lib', f)),
  path.join(style, 'LICENSE'), path.join(root, 'art_svg_motion.py'), path.join(root, 'frontend/scripts/check-art-svg.cjs'),
  fileURLToPath(import.meta.url)];
const hash = createHash('sha256');
for (const f of files) hash.update(await readFile(f));
await mkdir(path.join(root, 'frontend/.art-svg'), {recursive: true});
await build({entryPoints: [path.join(style, 'runtime.ts')], outfile: path.join(root, 'frontend/.art-svg/art-svg-runtime.js'),
  bundle: true, format: 'iife', globalName: 'ArtSVG', target: 'es2022', minify: true, legalComments: 'eof',
  banner: {js: '/*!\n' + await readFile(path.join(style, 'LICENSE'), 'utf8') + '\n*/'}});
await writeFile(path.join(root, 'frontend/.art-svg/art-svg-runtime.sha256'), hash.digest('hex'));
