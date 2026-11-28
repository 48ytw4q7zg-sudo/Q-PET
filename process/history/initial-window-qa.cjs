'use strict';
const {app,screen}=require('electron');
const path=require('node:path'),fs=require('node:fs'),assert=require('node:assert/strict');
const base=process.env.QPET_UI_TEST_OUTPUT, wait=ms=>new Promise(r=>setTimeout(r,ms));
function write(name,value){fs.writeFileSync(path.join(base,name),typeof value==='string'?value:JSON.stringify(value,null,2));}
app.on('browser-window-created',(_event,win)=>{
  win.webContents.once('did-finish-load',()=>verify(win).catch(error=>{write('task-window-error.txt',error.stack);app.exit(2);}));
});
async function verify(win){
  const js=code=>win.webContents.executeJavaScript(code,true);
  for(let n=0;n<150&&!await js("document.querySelectorAll('.task-card').length===3 && document.querySelector('#stage').dataset.qualityWidth");n++)await wait(100);
  const measure=()=>js("(()=>{const rect=x=>{const r=x.getBoundingClientRect();return {x:r.x,y:r.y,w:r.width,h:r.height,right:r.right,bottom:r.bottom}};return {w:innerWidth,h:innerHeight,avatar:rect(document.querySelector('#stage')),cards:[...document.querySelectorAll('.task-card')].map(c=>({box:rect(c),title:c.querySelector('.task-title').textContent,status:c.querySelector('.task-source').textContent,detail:c.querySelector('.task-activity').textContent,marquee:c.querySelector('.task-activity').classList.contains('moving')})),menuHidden:document.querySelector('#petMenu').hidden,panels:document.querySelectorAll('#allTasks article').length};})()");
  const first=await measure(),native=win.getContentBounds();
  assert.equal(first.cards.length,3);assert.ok(first.w>=420);assert.ok(first.w===native.width&&first.h===native.height);
  assert.ok(first.cards.every(c=>c.box.x>=0&&c.box.right<=first.w&&c.box.y>=0&&c.box.bottom<=first.h));
  assert.equal(first.avatar.w,120);assert.ok(first.cards.some(c=>c.marquee));assert.ok(first.menuHidden);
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
  assert.equal((await measure()).avatar.w,320);
  const realCursor=screen.getCursorScreenPoint.bind(screen);let point={x:500,y:450};screen.getCursorScreenPoint=()=>point;
  await js("window.qPetDesktop.startPointer('move')");await wait(50);point={x:344,y:400};
  await js("window.qPetDesktop.updatePointer();window.qPetDesktop.endPointer()");await wait(180);screen.getCursorScreenPoint=realCursor;
  const moved=win.getBounds(),saved=JSON.parse(fs.readFileSync(path.join(process.env.LOCALAPPDATA,'Q-PET','desktop-window.json'),'utf8'));
  assert.ok(moved.x!==oldBounds.x||moved.y!==oldBounds.y);assert.equal(saved.width,320);assert.equal(saved.pinned,true);assert.ok(win.isAlwaysOnTop());
  write('task-window-observed.json',{native,first,full,tickerMoved:before!==after,afterMove:moved,defaults:state,saved,displayCount:screen.getAllDisplays().length});
  app.quit();
}
require('./desktop/main.cjs');
