'use strict';
const {app,screen,BrowserWindow}=require('electron');
const path=require('node:path'),fs=require('node:fs'),assert=require('node:assert/strict');
const geometry=require('./desktop/window-geometry.cjs');
const base=process.env.QPET_UI_TEST_OUTPUT, wait=ms=>new Promise(r=>setTimeout(r,ms));
const closeWidth=(actual,expected)=>assert.ok(Math.abs(actual-expected)<=1/32,`${actual} CSS px differs from ${expected} DIP`);
const pixels=value=>Number(value.toFixed(1));
function write(name,value){fs.writeFileSync(path.join(base,name),typeof value==='string'?value:JSON.stringify(value,null,2));}
async function canvasFallback(){
  const {createHdStage}=await import('/hd-stage.mjs');
  const holder=document.createElement('div'),canvas=document.createElement('canvas');
  holder.style.cssText='width:120px;height:130px;position:fixed;top:0;left:0';holder.append(canvas);document.body.append(holder);
  const get=canvas.getContext.bind(canvas);canvas.getContext=(name,...args)=>name==='webgl'?null:get(name,...args);
  document.documentElement.dataset.qpetMetrics='true';const stage=createHdStage(holder,canvas);
  stage.snapshot({settings:{idleGestures:false,reducedMotion:false},activity:{phase:'idle'}});stage.visible(true);
  const wait=ms=>new Promise(r=>setTimeout(r,ms));
  for(let i=0;i<160&&(!holder.dataset.qualityWidth||holder.dataset.motionWarp!=='tracked');i++)await wait(40);
  const samples=[];
  const observer=new MutationObserver(()=>{
    if(holder.dataset.motionAction!=='coffee')return;
    const frame=Number(holder.dataset.transitionFrame),alpha=get('2d').getImageData(canvas.width>>1,canvas.height>>1,1,1).data[3];
    if(samples.at(-1)?.frame!==frame)samples.push({frame,alpha});
  });
  observer.observe(holder,{attributes:true,attributeFilter:['data-drawn-frames']});
  stage.play('coffee');for(let i=0;i<260&&samples.at(-1)?.frame!==36;i++)await wait(40);
  observer.disconnect();stage.dispose();holder.remove();delete document.documentElement.dataset.qpetMetrics;
  return {steps:samples.length,minimumAlpha:Math.min(...samples.map(s=>s.alpha))};
}
app.once('browser-window-created',(_event,win)=>{
  win.webContents.once('did-finish-load',()=>verify(win).catch(error=>{write('task-window-error.txt',error.stack);app.exit(2);}));
});
async function verify(win){
  const js=code=>win.webContents.executeJavaScript(code,true);
  for(let n=0;n<150&&!await js("document.querySelectorAll('.task-card').length===3 && document.querySelector('#stage').dataset.qualityWidth");n++)await wait(100);
  const measure=()=>js("(()=>{const rect=x=>{const r=x.getBoundingClientRect();return {x:r.x,y:r.y,w:r.width,h:r.height,right:r.right,bottom:r.bottom}};return {w:innerWidth,h:innerHeight,avatar:rect(document.querySelector('#stage')),cards:[...document.querySelectorAll('.task-card')].map(c=>({box:rect(c),title:c.querySelector('.task-title').textContent,status:c.querySelector('.task-source').textContent,detail:c.querySelector('.task-activity').textContent,marquee:c.querySelector('.task-activity').classList.contains('moving')})),menuHidden:document.querySelector('#petMenu').hidden,panels:document.querySelectorAll('#allTasks article').length};})()");
  const first=await measure(),native=win.getContentBounds();
  assert.equal(first.cards.length,3);assert.ok(first.w>=420);assert.ok(first.w===native.width&&first.h===native.height);
  assert.ok(first.cards.every(c=>c.box.x>=0&&c.box.right<=first.w&&c.box.y>=0&&c.box.bottom<=first.h));
  const initialState=await js("window.qPetDesktop.getWindowState()");
  closeWidth(first.avatar.w,initialState.width);assert.ok(first.avatar.w+1/32>=initialState.minWidth);assert.ok(first.cards.some(c=>c.marquee));assert.ok(first.menuHidden);
  const ticker=()=>js("getComputedStyle(document.querySelector('.task-activity.moving .ticker-text')).transform");
  const png=await win.webContents.capturePage();fs.writeFileSync(path.join(base,'tasks-demo.png'),png.toPNG());
  const before=await ticker();await wait(5200);const after=await ticker();assert.notEqual(before,after);
  await js("document.querySelector('.task-card').click()");await wait(250);
  const full=await js("({visible:!document.querySelector('#taskDrawer').hidden,rows:[...document.querySelectorAll('#allTasks article')].map(a=>a.textContent),overflow:document.querySelector('#allTasks').scrollWidth>document.querySelector('#allTasks').clientWidth})");
  assert.equal(full.rows.length,4);assert.ok(full.visible&&!full.overflow);
  assert.ok(full.rows.some(r=>r.includes('编译角色组件'))&&full.rows.some(r=>r.includes('设计桌面动效'))&&full.rows.some(r=>r.includes('核对中文文案')));
  assert.ok(full.rows.some(r=>r.includes('Get-ChildItem'))&&!full.rows.some(r=>r.includes('codex_internal_context')));
  await js("document.querySelector('#closeTasks').click()");await wait(120);
  const oldBounds=win.getBounds(),state=await js("window.qPetDesktop.getWindowState()");
  await js("window.qPetDesktop.setSize(320)");await wait(250);
  const display=screen.getDisplayMatching(win.getBounds()),area=display.bounds,{minWidth,maxWidth}=geometry.limits(area,display.scaleFactor);
  assert.equal(state.minWidth,minWidth);assert.equal(state.maxWidth,maxWidth);assert.equal(state.scaleFactor,display.scaleFactor);
  const f=display.scaleFactor,slider=await js("(()=>{const s=document.querySelector('#petWidth');return {min:Number(s.min),max:Number(s.max),value:Number(s.value),label:document.querySelector('#widthLabel').textContent}})()");
  assert.deepEqual([slider.min,slider.max],[1,200]);
  const live=await js("window.qPetDesktop.getWindowState()");await wait(100);
  assert.equal(slider.value,Math.round(live.sizeLevel));assert.equal(slider.label,slider.value+' 档 · '+pixels(live.width*f)+' 像素');
  // Slider level 1 → minWidth, level 200 → maxWidth (fractional DIP).
  await js("(()=>{const s=document.querySelector('#petWidth');s.value=1;s.dispatchEvent(new Event('input',{bubbles:true}));})()");await wait(250);
  closeWidth((await measure()).avatar.w,minWidth);assert.equal(await js("document.querySelector('#widthLabel').textContent"),'1 档 · '+pixels(minWidth*f)+' 像素');
  await js("(()=>{const s=document.querySelector('#petWidth');s.value=200;s.dispatchEvent(new Event('input',{bubbles:true}));})()");await wait(250);
  closeWidth((await measure()).avatar.w,maxWidth);assert.equal(await js("document.querySelector('#widthLabel').textContent"),'200 档 · '+pixels(maxWidth*f)+' 像素');
  // Direct setSize (DIP) still clamps to the range.
  await js("window.qPetDesktop.setSize(3840)");await wait(120);
  const largest=(await measure()).avatar;closeWidth(largest.w,maxWidth);
  const realCursor=screen.getCursorScreenPoint.bind(screen);let point={x:500,y:450};screen.getCursorScreenPoint=()=>point;
  await js("window.qPetDesktop.startPointer('move')");await wait(50);point={x:344,y:400};
  await js("window.qPetDesktop.updatePointer();window.qPetDesktop.endPointer()");await wait(180);screen.getCursorScreenPoint=realCursor;
  const moved=win.getBounds(),saved=JSON.parse(fs.readFileSync(path.join(process.env.LOCALAPPDATA,'Q-PET','desktop-window.json'),'utf8'));
  assert.ok(moved.x!==oldBounds.x||moved.y!==oldBounds.y);assert.equal(saved.width,maxWidth);assert.equal(saved.sizeLevel,200);assert.equal(saved.sizeVersion,2);assert.equal(saved.pinned,true);assert.ok(win.isAlwaysOnTop());
  await js("window.qPetDesktop.setSize(1)");await wait(120);closeWidth((await measure()).avatar.w,minWidth);
  await js("window.qPetDesktop.setSize(3840)");await wait(120);closeWidth((await measure()).avatar.w,maxWidth);
  win.minimize();await wait(150);assert.ok(!win.isVisible()&&!win.isDestroyed(),'minimize keeps the pet resident in the tray');
  app.emit('second-instance');await wait(150);assert.ok(win.isVisible()&&!win.isMinimized(),'second launch restores the pet');
  await js("window.qPetDesktop.openSettings()");
  let settings;
  for(let i=0;i<100&&!settings;i++){await wait(60);settings=BrowserWindow.getAllWindows().find(w=>w!==win&&w.isVisible());}
  assert.ok(settings,'settings window opens');settings.minimize();await wait(150);assert.ok(!settings.isVisible());
  app.emit('second-instance');await wait(150);assert.ok(settings.isVisible()&&!settings.isMinimized());
  settings.close();await wait(100);assert.ok(!win.isDestroyed(),'closing settings leaves the pet running');
  const bulk=Array.from({length:54},(_,i)=>JSON.stringify({sessionId:'bulk-'+i,agent:'studio',title:'队列任务 '+i,phase:'working',timestamp:new Date().toISOString()}));
  fs.writeFileSync(path.join(process.env.Q_PET_ACTIVITY_DIR,'bulk.jsonl'),bulk.join('\n')+'\n');
  const panel=new BrowserWindow({show:false,webPreferences:{sandbox:true,nodeIntegration:false,contextIsolation:true,backgroundThrottling:false}});
  await panel.loadURL(new URL('/',win.webContents.getURL()).href);
  let displayed=0;
  for(let i=0;i<100&&displayed<58;i++){await wait(150);displayed=await panel.webContents.executeJavaScript("document.querySelectorAll('#agentTasks li').length");}
  assert.equal(displayed,58,'panel displays every tracked task beyond 50');panel.destroy();
  const software=await js('('+canvasFallback.toString()+')()');assert.equal(software.steps,37);assert.ok(software.minimumAlpha>=245,JSON.stringify(software));
  write('task-window-observed.json',{native,first,full,tickerMoved:before!==after,afterMove:moved,defaults:state,saved,panelRows:displayed,largest,workArea:area,software,displayCount:screen.getAllDisplays().length});
  app.quit();
}
require('./desktop/main.cjs');
