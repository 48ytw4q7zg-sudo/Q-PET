// Run with the user's locally licensed official Core as argument. No model or SDK is downloaded.
import fs from 'node:fs';
import vm from 'node:vm';
import assert from 'node:assert/strict';
import {fileURLToPath} from 'node:url';
const corePath=process.argv[2];
if(!corePath)throw new Error('Pass the official live2dcubismcore.min.js as argument.');
const ctx=vm.createContext({console,setTimeout,clearTimeout,performance,TextDecoder,TextEncoder,atob,btoa,WebAssembly});
ctx.window=ctx;ctx.self=ctx;ctx.document={currentScript:{src:'http://127.0.0.1/vendor/live2dcubismcore.min.js'}};
vm.runInContext(fs.readFileSync(corePath,'utf8'),ctx,{filename:'licensed-core.js'});
const C=ctx.Live2DCubismCore;
for(let i=0;i<80;i++){try{if(C.Version.csmGetVersion())break;}catch{} await new Promise(r=>setTimeout(r,25));}
const file=fs.readFileSync(fileURLToPath(new URL('../model/q-pet.moc3',import.meta.url)));
const bytes=file.buffer.slice(file.byteOffset,file.byteOffset+file.byteLength);
const moc=C.Moc.fromArrayBuffer(bytes);
assert.ok(moc,'Official Core must accept the authored binary');
const model=C.Model.fromMoc(moc);
assert.ok(model);
const ids=Array.from(model.parameters.ids), draw=model.drawables, poses=Array.from(draw.ids);
assert.equal(poses.length,33);
const set=(name,value)=>{const i=ids.indexOf(name);assert.notEqual(i,-1);model.parameters.values[i]=value;model.update();};
for(let p=0;p<33;p++){
  set('ParamPose',p);
  const visible=poses.filter((id,i)=>draw.opacities[i]>.001);
  assert.deepEqual(visible,[`Pose${String(p).padStart(2,'0')}`]);
  // The painted head is above the shoes after Core converts the canvas axes.
  const i=poses.indexOf(visible[0]),y=draw.vertexPositions[i],uv=draw.vertexUvs[i];
  assert.ok(y[1]>y[y.length-1] && uv[1]>uv[uv.length-1],visible[0]+' is upside down');
}
set('ParamPose',8.5);
const half=poses.map((id,i)=>[id,draw.opacities[i]]).filter(([,o])=>o>.001);
assert.deepEqual(half.map(([id])=>id),['Pose08','Pose09']);
assert.ok(half.every(([,opacity])=>Math.abs(opacity-.5)<1e-4),JSON.stringify(half));
set('ParamPose',0);
const geometry={};
for(const [name,edge] of Object.entries({ParamAngleX:30,ParamAngleY:30,ParamEyeBallX:1,ParamEyeBallY:1,ParamBreath:1,ParamTail:1})){
  set(name,0);const before=Array.from(draw.vertexPositions[0]);
  set(name,edge);const after=Array.from(draw.vertexPositions[0]);
  const deltas=before.map((v,i)=>Math.abs(v-after[i]));const max=Math.max(...deltas);
  assert.ok(max>1e-5&&deltas.some(d=>d<1e-6),name+' must move a region while leaving other coordinates fixed');
  geometry[name]=Number(max.toFixed(5));set(name,0);
}
console.log(JSON.stringify({core:C.Version.csmGetVersion(),drawableCount:poses.length,parameters:ids,integerPoseChecks:33,fractionalCrossfade:true,modelUnitMovement:geometry}));
model.release();moc._release();
