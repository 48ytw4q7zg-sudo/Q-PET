const {app,BrowserWindow}=require('electron');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const work=path.basename(__dirname)==='renderer-qa'?path.dirname(__dirname):__dirname;
const url=fs.readFileSync(path.join(work,'qa.url'),'utf8').trim(),out=path.join(work,'render-observed.json');
const profile=path.join(work,'qa-electron-profile');fs.mkdirSync(profile,{recursive:true});app.setPath('userData',profile);
fs.writeFileSync(path.join(work,'electron-entered.txt'),'entered');
process.on('uncaughtException',e=>{fs.writeFileSync(path.join(work,'electron-failure.txt'),e.stack);app.exit(2);});
app.whenReady().then(async()=>{
  const win=new BrowserWindow({width:480,height:520,useContentSize:true,show:true,frame:false,transparent:true,
    webPreferences:{sandbox:true,contextIsolation:true,nodeIntegration:false,backgroundThrottling:false}});
  const run=js=>win.webContents.executeJavaScript(js,true),wait=ms=>new Promise(r=>setTimeout(r,ms));
  try {
    await win.loadURL(new URL('/desktop',url).href);
    for(let i=0;i<200&&!await run("Number(document.querySelector('#stage')?.dataset.qualityWidth)>0");i++)await wait(80);
    const desktop=await run("({tier:document.querySelector('#stage').dataset.qualityWidth,renderer:document.querySelector('#stage').dataset.renderer,hidden:document.querySelector('#petMenu').hidden,slogan:!!document.querySelector('#roleBubble')})");
    assert.ok(+desktop.tier>=384);assert.ok(desktop.hidden&&!desktop.slogan);
    await run("document.querySelector('#stage').dispatchEvent(new MouseEvent('contextmenu',{bubbles:true,cancelable:true}))");
    assert.ok(await run("!document.querySelector('#petMenu').hidden"));await run("document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}))");
    assert.ok(await run("document.querySelector('#petMenu').hidden"));
    const dimensions=await run("(()=>{let b=document.querySelector('#stage').getBoundingClientRect();return [Math.round(b.width/2),Math.round(b.height*.27)]})()");
    win.webContents.sendInputEvent({type:'mouseDown',x:dimensions[0],y:dimensions[1],button:'left',clickCount:1});
    win.webContents.sendInputEvent({type:'mouseUp',x:dimensions[0],y:dimensions[1],button:'left',clickCount:1});await wait(150);
    assert.ok(await run("!document.querySelector('#petMenu').hidden"));await run("document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}))");
    const result=await run("(async()=>{document.documentElement.dataset.qpetMetrics='true';let stage=document.createElement('div');stage.style.cssText='position:fixed;left:0;top:0;width:240px;height:260px;z-index:100;background:transparent';document.body.append(stage);const ctl=(await import('/renderer.mjs')).createStage(stage),s=await(await fetch('/api/state')).json();s.settings={...s.settings,reducedMotion:false,idleGestures:false,followPointer:false};s.activity={phase:'idle'};ctl.update(s);const pause=ms=>new Promise(r=>setTimeout(r,ms));for(let i=0;i<160&&(!stage.dataset.qualityWidth||s.live2dReady&&stage.dataset.modelReady!=='true');i++)await pause(50);const canvas=stage.querySelector('canvas'),gl=canvas.getContext('webgl'),seen=[],times=[],alphas=[],pixel=new Uint8Array(4);let last=-1;const observer=new MutationObserver(()=>{const f=Number(stage.dataset.transitionFrame);if(f===last||f<0)return;last=f;seen.push(f);times.push(performance.now());if(gl){gl.readPixels(Math.floor(canvas.width*.5),Math.floor(canvas.height*.52),1,1,gl.RGBA,gl.UNSIGNED_BYTE,pixel);alphas.push(pixel[3]);}});observer.observe(stage,{attributes:true,attributeFilter:['data-drawn-frames']});ctl.play('coffee');for(let i=0;i<340&&!(seen.includes(0)&&seen.at(-1)===30);i++)await pause(25);observer.disconnect();const gaps=times.slice(1).map((t,i)=>t-times[i]);const data={renderer:stage.dataset.renderer,tier:stage.dataset.qualityWidth,frames:seen,alpha:alphas,elapsed:times.at(-1)-times[0],medianInterval:gaps.sort((a,b)=>a-b)[Math.floor(gaps.length/2)]};stage.style.width='1930px';stage.style.height='2091px';for(let i=0;i<260&&stage.dataset.qualityWidth!=='3840';i++)await pause(35);data.largeTier=stage.dataset.qualityWidth;ctl.dispose();stage.remove();return data;})()");
    fs.writeFileSync(out,JSON.stringify({desktop,...result},null,2));
    assert.ok(result.frames.length>=30,JSON.stringify(result));assert.ok(Math.min(...result.alpha)>=245,'midpoint opacity');assert.equal(result.largeTier,'3840');
    await win.loadURL(new URL('/#social',url).href);await wait(350);
    assert.equal(await run("document.documentElement.lang"),'zh-CN');assert.ok(await run("!!document.getElementById('cc-import')"));
    console.log('PASS renderer, menu, tier selection and transition',result.frames.length,result.elapsed,result.medianInterval);
    win.destroy();app.exit(0);
  }catch(error){fs.writeFileSync(path.join(work,'electron-failure.txt'),error.stack);console.error(error.message);win.destroy();app.exit(1);}
});
