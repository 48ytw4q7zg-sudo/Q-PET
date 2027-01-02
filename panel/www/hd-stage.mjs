import {loadMotionMesh,positionMesh} from '/motion-mesh.mjs';
import {drawWarpCanvas} from '/warp-canvas.mjs';
import {createAlphaHitTest,createWebGLHitCapture} from '/hit-test.mjs';
import {IDLE_FRAME_INTERVAL_MS, nextFrameDelay} from '/frame-scheduling.mjs';
import {waitForCoreVersion} from '/core-readiness.mjs';
// Track painted features across poses before blending their premultiplied samples in one pass.
// Painting two translucent meshes with normal source-over would lose opacity mid-transition.
const widths=[384,960,1920,3840];
const gestures=['doze','stretch','coffee','inspect','snack','blush','cube','surprise'];
const nativeRows={idle:[0,6],working:[7,6],waiting:[6,6],completed:[8,6],failed:[5,8]};
const phaseGesture={working:'inspect',waiting:'coffee',completed:'blush',failed:'surprise'};
const clamp=(v,lo,hi)=>Math.max(lo,Math.min(v,hi));
export const transitionFrames=36;
export function qualityTier(width,height,dpr,limit=16384){
  const needed=Math.min(width,height*12/13)*dpr;
  const supported=widths.filter(w=>w*13/12<=limit);
  return supported.find(w=>w>=needed)||supported.at(-1)||384;
}
export function createHdStage(mount,canvas){
  const initial=mount.getBoundingClientRect();
  const pref=Math.min(initial.width,initial.height*12/13)*(window.devicePixelRatio||1)>=1920?'high-performance':'low-power';
  let gl=canvas.getContext('webgl',{alpha:true,premultipliedAlpha:true,antialias:false,powerPreference:pref});
  let ctx,program,position,uv,indices,blend,fit,core=null,moc=null,loadToken=0,ids={},lastBox='',tier=384,viewport=[1,1];
  let running=false,disposed=false,frameHandle=0,previous=0,lastDrawn=0,clock=0,poseClock=0,frame=transitionFrames,tag='',from=null,current=null;
  let active={group:-1,gaze:null,phase:'idle'},settled=true,ticket=0,manualPending=false,expressionX=0,expressionY=0;
  const requests=[];
const idleChoices=['stretch','coffee','inspect','snack','blush','cube','surprise'];
let lastIdleGesture='';
const nextIdleDelay=()=>6+Math.random()*6;
function pickIdleGesture(){
  const choices=idleChoices.filter(gesture=>gesture!==lastIdleGesture);
  lastIdleGesture=choices[Math.floor(Math.random()*choices.length)];
  return lastIdleGesture;
}
  let tracked=null,warped=null,lastUv=[],trackingLoad=0;
  let snapshot={settings:{}},manual='',manualRemaining=0,idleDelay=nextIdleDelay(),aimX=0,aimY=0,x=0,y=0,trackingUntil=0,sequence=0;
  let activeKeys=new Set(),wantedKeys=new Set(),required=[],pendingLoads=0,webglFailed=false,retryAt=0;
  const cache=new Map(),mesh=Float32Array.from([-1,1,1,1,-1,-1,1,-1]),flatUv=[0,0,1,0,0,1,1,1];
  const coords=new Float32Array(117*2),texLimit=gl?.getParameter(gl.MAX_TEXTURE_SIZE)||16384;
  const neutral={a:'s-0-0',b:'s-0-0',mix:0,meshA:0,meshB:0};
  function shader(type,src){
    const s=gl.createShader(type);gl.shaderSource(s,src);gl.compileShader(s);
    if(!gl.getShaderParameter(s,gl.COMPILE_STATUS))throw new Error('桌宠着色器不可用。');return s;
  }
  function initWebgl(){
    const vs=shader(gl.VERTEX_SHADER,'attribute vec2 p,u0,u1,u2,u3;uniform vec2 fit;varying vec4 ab,cd;void main(){ab=vec4(u0,u1);cd=vec4(u2,u3);gl_Position=vec4(p*fit,0.,1.);}');
    const fs=shader(gl.FRAGMENT_SHADER,'precision highp float;varying vec4 ab,cd;uniform sampler2D t0,t1,t2,t3;uniform vec3 blend;void main(){vec4 a=vec4(0.),b=vec4(0.);if(blend.z<1.){a=texture2D(t0,ab.xy);if(blend.x>0.)a=mix(a,texture2D(t1,ab.zw),blend.x);}if(blend.z>0.){b=texture2D(t2,cd.xy);if(blend.y>0.)b=mix(b,texture2D(t3,cd.zw),blend.y);}gl_FragColor=mix(a,b,blend.z);}');
    program=gl.createProgram();gl.attachShader(program,vs);gl.attachShader(program,fs);gl.linkProgram(program);
    if(!gl.getProgramParameter(program,gl.LINK_STATUS))throw new Error('桌宠显卡程序不可用。');
    gl.deleteShader(vs);gl.deleteShader(fs);gl.useProgram(program);gl.disable(gl.BLEND);
    function attribute(name){const buf=gl.createBuffer(),loc=gl.getAttribLocation(program,name);gl.bindBuffer(gl.ARRAY_BUFFER,buf);gl.enableVertexAttribArray(loc);gl.vertexAttribPointer(loc,2,gl.FLOAT,false,0,0);return buf;}
    position=attribute('p');uv=['u0','u1','u2','u3'].map(attribute);indices=gl.createBuffer();
    blend=gl.getUniformLocation(program,'blend');fit=gl.getUniformLocation(program,'fit');
    for(let i=0;i<4;i++)gl.uniform1i(gl.getUniformLocation(program,'t'+i),i);
    gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL,true);
    for(const buf of uv){gl.bindBuffer(gl.ARRAY_BUFFER,buf);gl.bufferData(gl.ARRAY_BUFFER,new Float32Array(flatUv),gl.STATIC_DRAW);}
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,indices);gl.bufferData(gl.ELEMENT_ARRAY_BUFFER,new Uint16Array([0,1,2,2,1,3]),gl.STATIC_DRAW);
  }
  if(gl){
    try{initWebgl();}catch{
      // A half-built WebGL context cannot draw. Drop it and continue on a clean 2D canvas.
      try{gl.getExtension('WEBGL_lose_context')?.loseContext();}catch{}
      for(const v of [position,...(uv||[]),indices])if(v)gl.deleteBuffer(v);
      if(program)gl.deleteProgram(program);
      gl=null;program=position=uv=indices=blend=fit=null;
      const clean=document.createElement('canvas');
      clean.style.cssText='display:block;width:100%;height:100%;pointer-events:none';
      if(canvas.parentNode)canvas.replaceWith(clean);else mount.append(clean);
      canvas=clean;ctx=canvas.getContext('2d');
    }
  }
  if(!gl&&!ctx)ctx=canvas.getContext('2d');
  const alphaHit=createAlphaHitTest(mount),hitCapture=gl?createWebGLHitCapture(gl,alphaHit):null;
  const blocks=gl?.getExtension('WEBGL_compressed_texture_s3tc');
  function resize(){
    const b=mount.getBoundingClientRect(),dpr=window.devicePixelRatio||1;
    const box=[Math.max(1,Math.round(b.width*dpr)),Math.max(1,Math.round(b.height*dpr))];
    if(box.join()===lastBox)return;
    lastBox=box.join();viewport=box;tier=qualityTier(b.width,b.height,dpr,texLimit);
    // Defer resizing the drawing buffer until a complete replacement frame is ready.
    wake();
  }
  function applyMesh(){
    if(tracked){
      if(gl){gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,indices);gl.bufferData(gl.ELEMENT_ARRAY_BUFFER,tracked.indices,gl.STATIC_DRAW);lastUv=[];}
      return;
    }
    if(!gl||!core)return;
    const raw=core.drawables.vertexUvs[0],local=new Float32Array(raw.length);
    const left=raw[0],top=raw[1],right=raw[raw.length-2],bottom=raw[raw.length-1];
    for(let i=0;i<raw.length;i+=2){local[i]=(raw[i]-left)/(right-left);local[i+1]=(raw[i+1]-top)/(bottom-top);}
    for(const buf of uv){gl.bindBuffer(gl.ARRAY_BUFFER,buf);gl.bufferData(gl.ARRAY_BUFFER,local,gl.STATIC_DRAW);}
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,indices);gl.bufferData(gl.ELEMENT_ARRAY_BUFFER,core.drawables.indices[0],gl.STATIC_DRAW);
  }
  function loadTracking(){
    loadMotionMesh().then(value=>{
      if(disposed)return;tracked=value;warped=new Float32Array(tracked.coarse.length*2);applyMesh();
      mount.dataset.motionWarp='tracked';wake();
    }).catch(()=>{if(!disposed){mount.dataset.motionWarp='loading';trackingLoad=setTimeout(loadTracking,5000);}});
  }
  loadTracking();
  function disposeEntry(entry){if(entry.tex&&gl)gl.deleteTexture(entry.tex);if(entry.image)entry.image.src='';}
  function imageFor(name){
    const key=tier+'/'+name;let e=cache.get(key);if(e){e.used=sequence;return e;}
    if(pendingLoads>=4)return null;
    const image=new Image();const loadingTier=tier;e={image,ready:false,used:sequence,tex:null};cache.set(key,e);pendingLoads++;
    function bindTexture(){const tex=gl.createTexture();gl.bindTexture(gl.TEXTURE_2D,tex);
      for(const [parameter,value] of [[gl.TEXTURE_MIN_FILTER,gl.LINEAR],[gl.TEXTURE_MAG_FILTER,gl.LINEAR],[gl.TEXTURE_WRAP_S,gl.CLAMP_TO_EDGE],[gl.TEXTURE_WRAP_T,gl.CLAMP_TO_EDGE]])gl.texParameteri(gl.TEXTURE_2D,parameter,value);
      return tex;}
    image.onload=()=>{
      pendingLoads--;if(disposed||cache.get(key)!==e)return;
      if(gl){const t=bindTexture();
        gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,gl.RGBA,gl.UNSIGNED_BYTE,image);e.tex=t;e.image=null;}
      e.ready=true;wake();
    };
    image.onerror=()=>{pendingLoads--;cache.delete(key);retryAt=performance.now()+1200;wake();};
    if(loadingTier===3840&&blocks){
      (async()=>{const response=await fetch('/hd/gpu/'+name+'.dds');if(!response.ok)throw new Error('GPU 纹理读取失败');
        const bytes=await response.arrayBuffer();if(disposed||cache.get(key)!==e){pendingLoads--;return;}
        const header=new DataView(bytes);if(bytes.byteLength!==128+3840*4160||header.getUint32(12,true)!==4160||
          header.getUint32(16,true)!==3840||header.getUint32(84,true)!==0x35545844)throw new Error('GPU 纹理尺寸无效');
        e.tex=bindTexture();gl.compressedTexImage2D(gl.TEXTURE_2D,0,blocks.COMPRESSED_RGBA_S3TC_DXT5_EXT,3840,4160,0,new Uint8Array(bytes,128));
        e.image=null;e.ready=true;pendingLoads--;wake();
      })().catch(()=>{if(!disposed&&cache.get(key)===e)image.src='/hd/'+key+'.webp';else pendingLoads--;});
    }else image.src='/hd/'+key+'.webp';
    return e;
  }
  function cropFrames(desc){
    if(desc.group>=0){
      const cycle=(1.5-1.5*Math.cos(poseClock*2*Math.PI/1.65)),a=Math.floor(cycle),b=Math.min(3,a+1),row=desc.group;
      return {a:'g-'+row+'-'+a,b:'g-'+row+'-'+b,mix:cycle-a,meshA:1+4*row+a,meshB:1+4*row+b};
    }
    if(desc.gaze!==null){const i=desc.gaze;const key='s-'+(9+Math.floor(i/8))+'-'+i%8;return {a:key,b:key,mix:0,meshA:0,meshB:0};}
    if(core)return neutral;
    const [row,count]=nativeRows[desc.phase]||nativeRows.idle;
    const f=(poseClock*(desc.phase==='idle'?1.6:3.2))%count,a=Math.floor(f);
    return {a:'s-'+row+'-'+a,b:'s-'+row+'-'+((a+1)%count),mix:f-a,meshA:0,meshB:0};
  }
  function render(src,dst,t,delta,reduced){
    const names=[src.a,src.b,dst.a,dst.b],keys=names.map(n=>tier+'/'+n);
    activeKeys=new Set(keys);required=names.map(imageFor);
    if(!required.every(e=>e?.ready))return false;
    if(canvas.width!==viewport[0]||canvas.height!==viewport[1]){canvas.width=viewport[0];canvas.height=viewport[1];}
    const w=canvas.width,h=canvas.height,scale=Math.min(w/192,h/208);
    const omega=[(1-t)*(1-src.mix),(1-t)*src.mix,t*(1-dst.mix),t*dst.mix];
    const uvs=tracked?names.map(name=>tracked.poses.get(name)):null;
    if(gl){
      gl.viewport(0,0,w,h);gl.uniform2f(fit,192*scale/w,208*scale/h);
      let vertices=mesh,count=6;
      if(core){
        const set=(id,v)=>{core.parameters.values[ids[id]]=v;};
        set('ParamPose',dst.meshA+(dst.meshB-dst.meshA)*dst.mix);
        const gesture=gestures[active.group]||'',ease=1-Math.exp(-delta*8);
        expressionX+=((['inspect','cube','surprise'].includes(gesture)?4:0)-expressionX)*ease;
        expressionY+=((gesture==='doze'?-8:['blush','stretch'].includes(gesture)?8:0)-expressionY)*ease;
        set('ParamAngleX',x*23+expressionX);set('ParamAngleY',y*23+expressionY);
        set('ParamEyeBallX',x);set('ParamEyeBallY',y);set('ParamBreath',reduced?0:(1-Math.cos(clock*2.3))*.5);set('ParamTail',reduced?0:Math.sin(clock*2)*.55);
        core.update();const positions=core.drawables.vertexPositions;
        const [p0,p1,p2,p3]=[src.meshA,src.meshB,dst.meshA,dst.meshB].map(i=>positions[i]);
        for(let i=0;i<coords.length;i++){const a=p0[i]+(p1[i]-p0[i])*src.mix,b=p2[i]+(p3[i]-p2[i])*dst.mix;coords[i]=(a+(b-a)*t)*(i%2?1:104/96);}
        vertices=coords;count=core.drawables.indices[0].length;
      }
      if(tracked){
        for(let i=0;i<4;i++)if(uvs[i]!==lastUv[i]){gl.bindBuffer(gl.ARRAY_BUFFER,uv[i]);gl.bufferData(gl.ARRAY_BUFFER,uvs[i],gl.STATIC_DRAW);lastUv[i]=uvs[i];}
        vertices=positionMesh(tracked,uvs,omega,core?coords:null,warped);count=tracked.indices.length;
      }
      gl.bindBuffer(gl.ARRAY_BUFFER,position);gl.bufferData(gl.ARRAY_BUFFER,vertices,gl.DYNAMIC_DRAW);
      required.forEach((e,i)=>{gl.activeTexture(gl.TEXTURE0+i);gl.bindTexture(gl.TEXTURE_2D,e.tex);});
      gl.uniform3f(blend,src.mix,dst.mix,t);gl.clearColor(0,0,0,0);gl.clear(gl.COLOR_BUFFER_BIT);gl.drawElements(gl.TRIANGLES,count,gl.UNSIGNED_SHORT,0);
      hitCapture.capture(canvas,()=>{gl.clear(gl.COLOR_BUFFER_BIT);gl.drawElements(gl.TRIANGLES,count,gl.UNSIGNED_SHORT,0);});
    }else if(tracked){
      const geometry=positionMesh(tracked,uvs,omega,null,warped,192*scale/w,208*scale/h);
      drawWarpCanvas(ctx,required.map(e=>e.image),uvs,geometry,omega,tracked.cols-1,tracked.rows-1,w,h);
    }else{
      ctx.clearRect(0,0,w,h);ctx.globalCompositeOperation='lighter';
      required.forEach((e,i)=>{if(omega[i]>0){ctx.globalAlpha=omega[i];ctx.drawImage(e.image,(w-192*scale)/2,(h-208*scale)/2,192*scale,208*scale);}});
      ctx.globalAlpha=1;ctx.globalCompositeOperation='source-over';
    }
    if(!gl)alphaHit.captureCanvas(canvas);
    sequence++;if(mount.dataset.qualityWidth!==String(tier))mount.dataset.qualityWidth=String(tier);
    if(document.documentElement.dataset.qpetMetrics==='true'){
      mount.dataset.transitionFrame=String(frame);mount.dataset.motionFraction=String(t);mount.dataset.motionAction=gestures[active.group]||active.phase;mount.dataset.drawnFrames=String(sequence);}
    const max=tier===3840&&blocks?18:tier>=1920?7:12;
    if(cache.size>max)for(const [key,e] of [...cache].sort((a,b)=>a[1].used-b[1].used)){
      if(!activeKeys.has(key)&&!wantedKeys.has(key)&&e.ready){disposeEntry(e);cache.delete(key);if(cache.size<=max)break;}
    }
    if(active.group>=0&&pendingLoads===0){
      for(let i=0;i<4;i++){const id='g-'+active.group+'-'+i;if(!cache.has(tier+'/'+id)){imageFor(id);break;}}
    }
    return true;
  }
  let timer=0;
  function wake(){if(!running||disposed||webglFailed||frameHandle)return;clearTimeout(timer);frameHandle=requestAnimationFrame(tick);}
  function tick(time){
    frameHandle=0;if(!running||disposed)return;
    resize();const s=snapshot.settings||{},reduced=s.reducedMotion===true,phase=snapshot.activity?.phase||'idle';
    const dt=previous?Math.min((time-previous)/1000,1/30):1/60;previous=time;
    if(settled&&!manualPending&&requests.length){manual=requests.shift();manualRemaining=2.7;manualPending=true;ticket++;}
    if(!manual&&['idle','working'].includes(phase)&&s.idleGestures&&!reduced&&(idleDelay-=dt)<=0){
      manual=pickIdleGesture();manualRemaining=2.7;idleDelay=nextIdleDelay();
    }
    const following=s.followPointer&&!reduced&&time<trackingUntil;
    const k=1-Math.exp(-dt*10);x+=((following?aimX:0)-x)*k;y+=((following?aimY:0)-y)*k;
    const group=gestures.indexOf(manual||phaseGesture[phase]);
    const gaze=!core&&group<0&&following&&Math.hypot(aimX,aimY)>.18?(Math.round(Math.atan2(aimX,aimY)*8/Math.PI)+16)%16:null;
    const newTag=group+':'+(group<0?phase:'')+':'+(gaze??'')+':'+(manual?ticket:0);
    let ready=true;
    if(tag!==newTag&&group>=0){
      const wanted=Array.from({length:4},(_,i)=>'g-'+group+'-'+i);wantedKeys=new Set(wanted.map(n=>tier+'/'+n));
      const loading=wanted.map(imageFor);ready=loading.every(e=>e?.ready);
    }else wantedKeys.clear();
    if(tag!==newTag&&ready&&(settled||reduced)){
      from=current||neutral;frame=tag&&!reduced?0:transitionFrames;settled=frame===transitionFrames;
      poseClock=0;tag=newTag;active={group,gaze,phase};
    }
    const busy=!ready||!settled||active.group>=0||following||Math.abs(x)+Math.abs(y)>.05;
    const due=time-lastDrawn>=(reduced?500:busy?1000/60-1:IDLE_FRAME_INTERVAL_MS-1);
    if(due&&time>=retryAt){
      const dst=cropFrames(active);if(reduced){dst.mix=0;}
      const linear=reduced?1:frame/transitionFrames,t=linear*linear*(3-2*linear);
      const advance=Math.min(.08,Math.max(0,(time-lastDrawn)/1000));
      if(render(t<1?from:dst,dst,t,advance,reduced)){
        lastDrawn=time;settled=t>=1;if(settled)current=dst;else frame++;
        if(!reduced){clock+=advance;if(settled)poseClock+=advance;}
        if(manual&&newTag===tag&&settled){manualPending=false;if((manualRemaining-=advance)<=0){manual='';idleDelay=nextIdleDelay();}}
      }
    }
    const delay=nextFrameDelay({reduced,busy,retryInMs:retryAt-time});
    if(delay===0)wake();else timer=setTimeout(wake,delay);
  }
  function aim(event){const b=mount.getBoundingClientRect();aimX=clamp((event.clientX-b.left-b.width/2)/(b.width*.75),-1,1);
    aimY=clamp(-(event.clientY-b.top-b.height/2)/(b.height*.75),-1,1);trackingUntil=performance.now()+900;wake();}
  const observer=new ResizeObserver(resize);observer.observe(mount);document.addEventListener('pointermove',aim,{passive:true});
  const lost=e=>{e.preventDefault();webglFailed=true;alphaHit.clear();};
  const recovered=()=>{mount.dispatchEvent(new Event('qpet-render-recover'));};
  if(gl){canvas.addEventListener('webglcontextlost',lost);canvas.addEventListener('webglcontextrestored',recovered);}
  return {
    hitTest:alphaHit.hitTest,
    async useCore(Core,bytes){
      if(!gl||disposed)return false;
      // Every attempt owns a generation. A newer revision, a mode change or dispose() must win,
      // so a slow load never installs a stale model over the one already drawing.
      const token=++loadToken;
      if(!await waitForCoreVersion(Core))throw new Error('角色渲染核心初始化超时，请重试或重新载入模型。');
      if(disposed||token!==loadToken)return false;
      const nextMoc=Core.Moc.fromArrayBuffer(bytes);if(!nextMoc)throw new Error('角色模型无效。');
      let nextCore=null;
      try{nextCore=Core.Model.fromMoc(nextMoc);}catch(error){nextMoc._release?.();throw error;}
      if(!nextCore||nextCore.drawables.count!==33){nextCore?.release?.();nextMoc._release?.();throw new Error('角色网格无效。');}
      if(disposed||token!==loadToken){nextCore.release?.();nextMoc._release?.();return false;}
      // Keep the previous model drawing until the replacement is complete and still current.
      const staleCore=core,staleMoc=moc;
      core=nextCore;moc=nextMoc;
      ids=Object.fromEntries(Array.from(nextCore.parameters.ids,(id,i)=>[id,i]));applyMesh();wake();
      staleCore?.release?.();staleMoc?._release?.();
      return true;
    },
    snapshot(value){snapshot=value;wake();},
    play(gesture){if(!gestures.includes(gesture))return;if(requests.length>=8)requests[7]=gesture;else requests.push(gesture);wake();},
    visible(v){running=v;if(running){previous=0;wake();}else{cancelAnimationFrame(frameHandle);frameHandle=0;clearTimeout(timer);}},
    dispose(){disposed=true;loadToken++;running=false;clearTimeout(timer);clearTimeout(trackingLoad);cancelAnimationFrame(frameHandle);observer.disconnect();document.removeEventListener('pointermove',aim);
      hitCapture?.dispose();alphaHit.dispose();
      canvas.removeEventListener('webglcontextlost',lost);canvas.removeEventListener('webglcontextrestored',recovered);
      for(const e of cache.values())disposeEntry(e);cache.clear();core?.release?.();core=null;moc?._release?.();moc=null;
      if(gl){[position,...uv,indices].forEach(v=>gl.deleteBuffer(v));gl.deleteProgram(program);gl.getExtension('WEBGL_lose_context')?.loseContext();}},
  };
}
