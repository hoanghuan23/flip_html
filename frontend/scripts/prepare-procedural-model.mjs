/** Compile a validated procedural blueprint into a pinned GLB and catalog. */
import fs from 'node:fs/promises';
import {readFileSync} from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import {build} from 'esbuild';
import {GLTFExporter} from 'three/addons/exporters/GLTFExporter.js';
const input=JSON.parse(readFileSync(0,'utf8'));
const root=path.resolve(import.meta.dirname,'../..');
const result=await build({entryPoints:[path.join(root,'skills/render-engine/three-motion/v2/geometry.js')],
  nodePaths:[path.join(root,'frontend/node_modules')],bundle:true,write:false,format:'esm',platform:'node',external:['three'],logLevel:'silent'});
const source=result.outputFiles[0].text.replaceAll('from "three"',`from ${JSON.stringify(new URL('../node_modules/three/build/three.module.js',import.meta.url).href)}`);
const {buildAssembly}=await import('data:text/javascript;base64,'+Buffer.from(source).toString('base64'));
const built=buildAssembly(input.assembly);
if(input.validate_only){
  process.stdout.write(JSON.stringify({meshes:built.meshes,triangles:built.triangles,bounds:built.bounds}));
  process.exit(0);
}
globalThis.FileReader=class{
  async readAsArrayBuffer(blob){this.result=await blob.arrayBuffer();this.onloadend?.();}
  async readAsDataURL(blob){this.result=`data:${blob.type};base64,${Buffer.from(await blob.arrayBuffer()).toString('base64')}`;this.onloadend?.();}
};
const bytes=Buffer.from(await new GLTFExporter().parseAsync(built.root,{binary:true}));
if(bytes.length>32*1024*1024)throw Error('Mô hình vượt giới hạn 32 MB.');
const sha256=crypto.createHash('sha256').update(bytes).digest('hex');
const file=`assets/model-${sha256}.glb`;
await fs.mkdir(path.join(input.output,'assets'),{recursive:true});await fs.writeFile(path.join(input.output,file),bytes);
process.stdout.write(JSON.stringify({schema_version:'three-motion-v2',id:'procedural',root:'ASSEMBLY',
  file,sha256,assembly_sha256:input.assembly_sha256,parts:built.parts,bounds:built.bounds,
  geometry_stats:{meshes:built.meshes,triangles:built.triangles},environment:'white-studio-v1'}));
