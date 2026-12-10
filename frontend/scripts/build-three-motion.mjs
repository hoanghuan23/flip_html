import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import {build} from 'esbuild';
const input=JSON.parse(fs.readFileSync(0,'utf8'));
const root=path.resolve(import.meta.dirname,'../..');
const model=fs.readFileSync(input.model);
const entry=input.renderer==='three-motion-v2'?'skills/render-engine/three-motion/v2/runtime.js':'skills/render-engine/three-motion/runtime.js';
const result=await build({entryPoints:[path.join(root,entry)],
 absWorkingDir:path.join(root,'frontend'),nodePaths:[path.join(root,'frontend/node_modules')],
 bundle:true,write:false,format:'iife',platform:'browser',target:'chrome110',minify:true,
 define:{MODEL_DATA:JSON.stringify(model.toString('base64'))},logLevel:'silent'});
const bytes=result.outputFiles[0].contents;
const name='three-motion-'+crypto.createHash('sha256').update(bytes).digest('hex').slice(0,24)+'.js';
fs.mkdirSync(input.output,{recursive:true});fs.writeFileSync(path.join(input.output,name),bytes);
process.stdout.write(JSON.stringify({bundle:'assets/'+name}));
