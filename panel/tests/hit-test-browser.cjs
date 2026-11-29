const http=require('node:http');
const fs=require('node:fs/promises');
const path=require('node:path');
const assert=require('node:assert/strict');
// Optional renderer QA: install Playwright separately, or use the primary runtime.
// QPET_BROWSER may point at an existing Chromium executable on Windows or Linux.
const {chromium}=require(process.env.CODEX_PRIMARY_RUNTIME_NODE_MODULES?
  path.join(process.env.CODEX_PRIMARY_RUNTIME_NODE_MODULES,'playwright'):'playwright');
const root=path.resolve(__dirname,'../..');
const server=http.createServer(async(req,res)=>{
 try {
  const p=new URL(req.url,'http://local').pathname;
  if(p==='/'){res.setHeader('content-type','text/html');res.end('<!doctype html><body style="margin:0"></body>');return;}
  const file=p.startsWith('/hd/')?path.join(root,'art',p):path.join(root,'panel/www',p);
  res.setHeader('content-type',p.endsWith('.mjs')||p.endsWith('.js')?'text/javascript':p.endsWith('.webp')?'image/webp':p.endsWith('.json')?'application/json':'application/octet-stream');
  res.end(await fs.readFile(file));
 }catch{res.statusCode=404;res.end();}
});
(async()=>{
 await new Promise(r=>server.listen(0,'127.0.0.1',r));
 const browser=await chromium.launch({executablePath:process.env.QPET_BROWSER||undefined,headless:true,args:['--no-sandbox','--enable-unsafe-swiftshader','--use-angle=swiftshader']});
 try {
  const page=await browser.newPage({viewport:{width:1200,height:900}});const errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  await page.goto('http://127.0.0.1:'+server.address().port);
  const results=await page.evaluate(async()=>{
    const {createHdStage}=await import('/hd-stage.mjs');
    const pause=ms=>new Promise(r=>setTimeout(r,ms));
    async function hd(force2d){
      const mount=document.createElement('div'),canvas=document.createElement('canvas');
      mount.style.cssText='position:fixed;left:0;top:0;width:384px;height:416px';
      canvas.style.cssText='width:100%;height:100%;display:block';mount.append(canvas);document.body.append(mount);
      const get=canvas.getContext.bind(canvas),reads=[];let gl,reference;
      if(force2d)canvas.getContext=(type,...args)=>type==='webgl'?null:get(type,...args);
      else {
       gl=get('webgl',{alpha:true,premultipliedAlpha:true,antialias:false,powerPreference:'low-power'});
       if(!gl)throw new Error('Test WebGL unavailable');
       const read=gl.readPixels.bind(gl),draw=gl.drawElements.bind(gl);
       gl.readPixels=(x,y,w,h,...args)=>{reads.push({w,h});return read(x,y,w,h,...args);};
       gl.drawElements=(...args)=>{draw(...args);if(gl.getParameter(gl.FRAMEBUFFER_BINDING)===null){reference=new Uint8Array(canvas.width*canvas.height*4);read(0,0,canvas.width,canvas.height,gl.RGBA,gl.UNSIGNED_BYTE,reference);}};
      }
      document.documentElement.dataset.qpetMetrics='true';
      const stage=createHdStage(mount,canvas);
      stage.snapshot({settings:{reducedMotion:true,idleGestures:false},activity:{phase:'idle'}});stage.visible(true);
      for(let n=0;n<150&&!mount.dataset.qualityWidth;n++)await pause(30);
      if(!mount.dataset.qualityWidth)throw new Error('Stage never rendered');
      await pause(100); // default framebuffer is free to be discarded before hit queries
      const hits=[],expected=[];
      let actual=force2d?get('2d').getImageData(0,0,canvas.width,canvas.height).data:reference;
      for(let y=0;y<24;y++)for(let x=0;x<24;x++){
       const u=(x+.5)/24,v=(y+.5)/24;
       hits.push(stage.hitTest(u*384,v*416));
       const py=force2d?Math.floor(v*canvas.height):canvas.height-1-Math.floor(v*canvas.height);
       expected.push(actual[(py*canvas.width+Math.floor(u*canvas.width))*4+3]>=24);
      }
      stage.play('coffee');
      for(let n=0;n<100&&mount.dataset.motionAction!=='coffee';n++)await pause(30);
      await pause(80);
      let changed=0;
      for(let y=0;y<24;y++)for(let x=0;x<24;x++)if(stage.hitTest((x+.5)/24*384,(y+.5)/24*416)!==hits[y*24+x])changed++;
      const result={mode:force2d?'2d':'webgl',hits:hits.filter(Boolean).length,transparent:hits.filter(v=>!v).length,mismatch:hits.filter((v,i)=>v!==expected[i]).length,changed,reads,canvas:{width:canvas.width,height:canvas.height},corners:[stage.hitTest(0,0),stage.hitTest(383,0),stage.hitTest(0,415),stage.hitTest(383,415)]};
      stage.dispose();mount.remove();return result;
    }
    const webgl=await hd(false),canvas=await hd(true);
    const script=document.createElement('script');script.src='/vendor/pixi.min.js';await new Promise((r,j)=>{script.onload=r;script.onerror=j;document.head.append(script)});
    const {createAlphaHitTest}=await import('/hit-test.mjs');
    const holder=document.createElement('div');holder.style.cssText='position:fixed;left:0;top:0;width:200px;height:200px';document.body.append(holder);
    const P=window.PIXI,app=new P.Application({width:200,height:200,backgroundAlpha:0,autoStart:false,sharedTicker:false});holder.append(app.view);
    const alpha=createAlphaHitTest(holder),g=new P.Graphics();g.beginFill(0xffffff).drawRect(20,20,100,100).beginHole().drawRect(45,45,30,30).endHole().endFill();app.stage.addChild(g);
    app.renderer.on('postrender',()=>alpha.captureCanvas(app.view));app.render();await pause(100);
    const pixi={solid:alpha.hitTest(30,30),hole:alpha.hitTest(55,55),margin:alpha.hitTest(150,150)};
    g.position.set(75,75);app.render();await pause(100);pixi.old=alpha.hitTest(30,30);pixi.new=alpha.hitTest(100,100);
    app.destroy(true,{children:true});alpha.dispose();holder.remove();
    return {webgl,canvas,pixi};
  });
  console.log(JSON.stringify({results,errors},null,2));
  for(const x of [results.webgl,results.canvas]){
    assert.ok(x.hits>40 && x.transparent>100,JSON.stringify(x));assert.ok(x.mismatch<12,JSON.stringify(x));assert.ok(x.changed>0,'gesture changes hit shape');assert.ok(x.corners.every(v=>!v));
  }
  assert.ok(results.webgl.reads.length>0);assert.ok(results.webgl.reads.every(r=>r.w<=384 && r.h<=384));
  assert.deepEqual(results.pixi,{solid:true,hole:false,margin:false,old:false,new:true});assert.equal(errors.length,0);
 }finally{await browser.close();server.close();}
})().catch(e=>{console.error(e);server.close();process.exitCode=1;});
