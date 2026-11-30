'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const {EventEmitter}=require('node:events');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const {promisify}=require('node:util');
const geometry=require('./window-geometry.cjs');
const {createResolver}=require('./program-generation.cjs');
const crypto=require('node:crypto');

const source=fs.readFileSync(path.join(__dirname,'main.cjs'),'utf8');
const near=(actual,expected)=>assert.ok(Math.abs(actual-expected)<1e-7,actual+' vs '+expected);
const settle=()=>new Promise(resolve=>setImmediate(resolve));
const monitor=(width=2560,height=1600,scaleFactor=1,x=0,y=0,id=1)=>({
  id,scaleFactor,bounds:{x,y,width:width/scaleFactor,height:height/scaleFactor},
  workArea:{x,y,width:width/scaleFactor,height:height/scaleFactor-40}
});

// Run the shipping entry point. Only the OS/service boundaries are replaced;
// geometry, IPC authorization, event handlers and persistence run unchanged.
async function launch({saved,displays=[monitor()],qpetHome,generation=false,active=true,fromCandidate=false,flags=[]}={}){
  const files=new Map(),writes=[],windows=[],trays=[],timers=new Set(),ipcHandlers=new Map();
  const userData=path.resolve('/virtual/qpet-test-user'),local=qpetHome||path.join(userData,'Q-PET');
  const stateFile=path.join(local,'desktop-window.json');
  const dotnet=path.resolve('/virtual/program-files/dotnet/dotnet.exe');
  const installedDesktop=path.join(local,'desktop'),assembly=path.join(local,'builds','test','QPet.Panel.dll');
  files.set(path.join(installedDesktop,'runtime.json'),JSON.stringify({assembly,dotnet,qpetHome}));
  files.set(assembly,'legacy panel');files.set(dotnet,'legacy .NET');
  const put=(file,value)=>files.set(file,typeof value==='string'?value:JSON.stringify(value));
  const anchor=path.resolve('/virtual/qpet-suite'),job='a'.repeat(32),commit='b'.repeat(40);
  const candidate=path.join(anchor,'updates',job,'suite'),program=path.join(candidate,'apps','qpet');
  const candidateDesktop=path.join(program,'desktop'),candidateDotnet=path.join(candidate,'runtime','dotnet','dotnet.exe');
  if(generation){
    put(path.join(local,'suite-location.json'),{schemaVersion:1,root:anchor});
    put(path.join(anchor,'state','install.json'),{schemaVersion:1,root:anchor,qpetHome:local});
    put(path.join(candidate,'state','install.json'),{schemaVersion:1,root:candidate,qpetHome:local,localUpdateRoot:anchor,repositoryCommit:commit});
    put(path.join(candidate,'state','local-upstream-owner.json'),{schemaVersion:1,anchorRoot:anchor,generation:job});
    put(candidateDotnet,'candidate .NET');
    const hashes={};
    for(const file of ['panel/QPet.Panel.dll','panel/QPet.Panel.deps.json','panel/QPet.Panel.runtimeconfig.json',
      'desktop/package.json','desktop/main.cjs','desktop/program-generation.cjs','desktop/preload.cjs','desktop/window-geometry.cjs',
      'desktop/runtime.json','desktop/node_modules/electron/dist/electron.exe']){
      const content=file==='desktop/runtime.json'?JSON.stringify({assembly:path.join(program,'panel','QPet.Panel.dll'),
        dotnet:candidateDotnet,qpetHome:local,qpetProgramManifest:path.join(candidate,'state','qpet-program.json')}):file;
      put(path.join(program,...file.split('/')),content);hashes[file]=crypto.createHash('sha256').update(content).digest('hex');
    }
    put(path.join(candidate,'state','qpet-program.json'),{schemaVersion:1,sourceCommit:commit,root:candidate,qpetHome:local,programRoot:program,
      assembly:'panel/QPet.Panel.dll',desktop:'desktop',dotnet:candidateDotnet,
      dotnetSha256:crypto.createHash('sha256').update(files.get(candidateDotnet)).digest('hex'),files:hashes});
    if(active)put(path.join(anchor,'state','local-upstream-active.json'),{schemaVersion:1,anchorRoot:anchor,activeRoot:candidate,
      previousRoot:anchor,qpetHome:local,generation:job,sourceCommit:commit,activatedAt:new Date().toISOString()});
  }
  if(saved!==undefined)files.set(stateFile,JSON.stringify(saved));
  const stat=file=>{const isFile=files.has(file),isDirectory=[...files.keys()].some(key=>key.startsWith(file.endsWith(path.sep)?file:file+path.sep));
    if(!isFile&&!isDirectory)throw Object.assign(new Error('Missing fixture: '+file),{code:'ENOENT'});
    return {isFile:()=>isFile,isDirectory:()=>isDirectory,isSymbolicLink:()=>false,size:isFile?Buffer.byteLength(files.get(file)):0};};
  const fileSystem={
    readFileSync(file){if(files.has(file))return files.get(file);throw Object.assign(new Error('Missing fixture: '+file),{code:'ENOENT'});},
    writeFileSync(file,value){files.set(file,value);writes.push(file);},
    renameSync(from,to){assert.ok(files.has(from));files.set(to,files.get(from));files.delete(from);},
    existsSync(file){try{stat(file);return true;}catch{return false;}},
    statSync:stat,lstatSync:stat,
    openSync(file){assert.ok(files.has(file));return file;},closeSync(){},
    readSync(file,buffer,offset,length,position){return Buffer.from(files.get(file)).copy(buffer,offset,position,position+length);},
    readdirSync(directory){return [...new Set([...files.keys()].filter(file=>file.startsWith(directory+path.sep))
      .map(file=>file.slice(directory.length+1).split(path.sep)[0]))];}
  };
  const app=new EventEmitter();
  Object.assign(app,{
    setName(){},setPath(name,value){this[name]=value;},setAppUserModelId(){},commandLine:{appendSwitch(){}},
    lockCount:0,requestSingleInstanceLock(){this.lockCount++;return true;},whenReady:()=>Promise.resolve(),quitCount:0,exitCode:null,
    quit(){this.quitCount++;this.emit('before-quit');},exit(code){this.exitCode=code;}
  });
  const ipcMain=new EventEmitter();ipcMain.handle=(channel,handler)=>ipcHandlers.set(channel,handler);
  let cursor={x:0,y:0},currentDisplays=displays,permissionHandler;
  const screen=new EventEmitter();
  Object.assign(screen,{
    getAllDisplays:()=>currentDisplays,getPrimaryDisplay:()=>currentDisplays[0],getCursorScreenPoint:()=>({...cursor}),
    getDisplayMatching(rect){
      assert.ok(Object.values(rect).every(Number.isInteger),'Electron Rectangle must contain integer DIP values');
      const overlap=d=>Math.max(0,Math.min(rect.x+rect.width,d.bounds.x+d.bounds.width)-Math.max(rect.x,d.bounds.x))*
        Math.max(0,Math.min(rect.y+rect.height,d.bounds.y+d.bounds.height)-Math.max(rect.y,d.bounds.y));
      return [...currentDisplays].sort((a,b)=>overlap(b)-overlap(a))[0];
    }
  });
  class WebContents extends EventEmitter {
    constructor(){super();this.url='';this.messages=[];this.loading=false;}
    getURL(){return this.url;}
    isLoadingMainFrame(){return this.loading;}
    send(channel,value){this.messages.push({channel,value});}
    setWindowOpenHandler(handler){this.windowOpenHandler=handler;}
  }
  class BrowserWindow extends EventEmitter {
    constructor(options){
      super();this.options=options;this.webContents=new WebContents();this.visible=false;this.minimized=false;this.destroyed=false;
      this.bounds={x:options.x??0,y:options.y??0,width:options.width,height:options.height};
      this.ignoreCalls=[];this.focusCount=0;windows.push(this);
      assert.ok(Object.values(this.bounds).every(Number.isInteger),'BrowserWindow requires integer bounds');
    }
    setBounds(bounds){assert.ok(Object.values(bounds).every(Number.isInteger));this.bounds={...bounds};}
    getBounds(){return {...this.bounds};}
    getContentBounds(){return {...this.bounds};}
    isDestroyed(){return this.destroyed;}
    isVisible(){return this.visible;}
    isMinimized(){return this.minimized;}
    setAlwaysOnTop(value){this.pinned=value;}
    setIgnoreMouseEvents(ignore,options){assert.equal(typeof ignore,'boolean');this.ignoresMouse=ignore;this.ignoreCalls.push({ignore,options});}
    setMenu(menu){this.menu=menu;}
    async loadURL(url){
      this.webContents.loading=true;this.webContents.emit('did-start-loading');this.webContents.url=url;
      this.webContents.loading=false;
    }
    show(){const wasVisible=this.visible;this.visible=true;if(!wasVisible)this.emit('show');}
    showInactive(){this.show();}
    hide(){const wasVisible=this.visible;this.visible=false;if(wasVisible)this.emit('hide');}
    focus(){this.focusCount++;}
    minimize(){
      // Electron emits this after entering the minimized state. Calling hide
      // must be sufficient even if preventDefault cannot undo that state.
      this.minimized=true;this.emit('minimize',{preventDefault(){}});
    }
    restore(){this.minimized=false;this.show();this.emit('restore');}
    close(){
      let prevented=false;this.emit('close',{preventDefault(){prevented=true;}});
      if(prevented)return;
      this.destroyed=true;this.visible=false;this.emit('closed');
    }
  }
  class Tray extends EventEmitter {
    constructor(){super();trays.push(this);}
    setToolTip(value){this.toolTip=value;}
    setContextMenu(menu){this.menu=menu;}
  }
  const dialogs=[];
  const electron={app,BrowserWindow,Tray,ipcMain,screen,Menu:{setApplicationMenu(){},buildFromTemplate:items=>items},
    session:{defaultSession:{setPermissionRequestHandler:handler=>{permissionHandler=handler;}}},
    dialog:{showErrorBox:(...args)=>dialogs.push(args)}};
  const execFile=()=>{};
  execFile[promisify.custom]=async()=>({stdout:'http://127.0.0.1:31337/\n',stderr:''});
  const spawns=[];
  const spawn=(command,args,options)=>{const value={command,args,options,unrefed:false,unref(){this.unrefed=true;}};spawns.push(value);return value;};
  const schedule=(callback,delay,repeat)=>{
    const timer={callback,delay,repeat,unref(){return this;}};timers.add(timer);return timer;
  };
  const environment={LOCALAPPDATA:userData,ProgramFiles:path.resolve('/virtual/program-files')};
  if(fromCandidate)environment.Q_PET_SUITE_ROOT=candidate;
  vm.runInNewContext(source,{
    require(name){
      if(name==='electron')return electron;
      if(name==='node:fs')return fileSystem;
      if(name==='node:child_process')return {execFile,spawn};
      if(name==='./window-geometry.cjs')return geometry;
      if(name==='./program-generation.cjs')return createResolver({fs:fileSystem});
      if(name==='node:path'||name==='node:util')return require(name);
      throw new Error('Unexpected dependency '+name);
    },
    __dirname:fromCandidate?candidateDesktop:installedDesktop,URL,console,process:{env:environment,argv:flags,pid:41},
    setTimeout:(callback,delay)=>schedule(callback,delay,false),clearTimeout:timer=>timers.delete(timer),
    setInterval:(callback,delay)=>schedule(callback,delay,true),clearInterval:timer=>timers.delete(timer)
  },{filename:path.join(__dirname,'main.cjs')});
  await settle();
  assert.equal(app.exitCode,null,'The real entry point should start successfully');assert.deepEqual(dialogs,[]);
  if(spawns.length)return {app,windows,trays,writes,environment,spawns,files,local,installedDesktop,candidateDesktop,candidateDotnet,candidate};
  assert.equal(windows.length,1);assert.equal(trays.length,1);
  const pet=windows[0],tray=trays[0];
  const event=override=>({sender:pet.webContents,senderFrame:{url:pet.webContents.getURL()},...override});
  return {
    app,pet,tray,windows,screen,writes,timers,environment,
    send(channel,value,override){ipcMain.emit(channel,event(override),value);},
    state(override){return ipcHandlers.get('qpet:window-state')(event(override));},
    saved(){return files.has(stateFile)?JSON.parse(files.get(stateFile)):null;},
    setDisplays(value){currentDisplays=value;},setCursor(value){cursor=value;},
    cursorMessage(){return pet.webContents.messages.filter(item=>item.channel==='qpet:cursor').at(-1)?.value;},
    hit(interactive,sequence,override){ipcMain.emit('qpet:hit-test',event(override),{interactive,sequence:sequence??this.cursorMessage().sequence});},
    tick(){for(const timer of [...timers])if(timer.repeat)timer.callback();},
    flushPersistence(){for(const timer of [...timers])if(!timer.repeat){timers.delete(timer);timer.callback();}},
    permission(type){let allowed;permissionHandler(pet.webContents,type,value=>{allowed=value;});return allowed;}
  };
}

test('a normal shortcut uses the installed Q_PET_HOME and passes it to the panel process tree',async()=>{
  const qpetHome=path.resolve('/virtual/Q-PET/.runtime/qpet');
  const runtime=await launch({qpetHome});
  assert.equal(runtime.environment.Q_PET_HOME,qpetHome);
  assert.equal(runtime.app.userData,path.join(qpetHome,'desktop-profile'));
  runtime.send('qpet:size-level',20);runtime.flushPersistence();
  assert.ok(runtime.writes.includes(path.join(qpetHome,'desktop-window.json')+'.41.tmp'));
});

test('the retained shortcut follows the verified generation without taking its lock or rewriting home',async()=>{
  const runtime=await launch({generation:true,flags:['--qpet-login','--unrecognized','payload']});
  assert.equal(runtime.spawns.length,1);const spawned=runtime.spawns[0];
  assert.equal(spawned.command,path.join(runtime.candidateDesktop,'node_modules','electron','dist','electron.exe'));
  assert.equal(spawned.args.join('|'),[runtime.candidateDesktop,'--qpet-login'].join('|'));
  assert.equal(spawned.options.cwd,runtime.candidateDesktop);assert.equal(spawned.unrefed,true);
  assert.equal(runtime.environment.Q_PET_HOME,runtime.local);assert.equal(runtime.environment.Q_PET_SUITE_ROOT,runtime.candidate);
  assert.equal(runtime.environment.DOTNET_ROOT,path.dirname(runtime.candidateDotnet));
  assert.equal(runtime.app.userData,path.join(runtime.local,'desktop-profile'));
  assert.equal(runtime.app.lockCount,0);assert.equal(runtime.app.quitCount,1);assert.equal(runtime.windows.length,0);
  assert.deepEqual(runtime.writes,[]);
});

test('an active candidate opens the pet using the same personal home',async()=>{
  const runtime=await launch({generation:true,fromCandidate:true,saved:{sizeLevel:87,pinned:false}});
  assert.equal(runtime.state().sizeLevel,87);assert.equal(runtime.state().pinned,false);assert.equal(runtime.app.lockCount,1);
  assert.equal(runtime.environment.Q_PET_SUITE_ROOT,path.resolve('/virtual/qpet-suite/updates/'+'a'.repeat(32)+'/suite'));
});

test('a restarted candidate after rollback follows the retained legacy desktop without replacing either directory',async()=>{
  const runtime=await launch({generation:true,active:false,fromCandidate:true,flags:['--qpet-update-exit']});
  assert.equal(runtime.spawns[0].args.join('|'),[runtime.installedDesktop,'--qpet-update-exit'].join('|'));
  assert.equal(runtime.app.lockCount,0);assert.deepEqual(runtime.writes,[]);
  assert.ok(runtime.files.has(path.join(runtime.candidateDesktop,'runtime.json')));
  assert.ok(runtime.files.has(path.join(runtime.installedDesktop,'runtime.json')));
});

test('the desktop starts at the minimum physical size with transparent areas passing input through',async()=>{
  const runtime=await launch({displays:[monitor(2560,1600,1.5)]});
  const state=runtime.state();near(state.width*state.scaleFactor,329);near(state.height*state.scaleFactor,329*13/12);
  assert.equal(state.sizeLevel,1);assert.equal(runtime.pet.isVisible(),true);assert.equal(runtime.pet.ignoresMouse,true);
  assert.equal(runtime.pet.ignoreCalls[0].ignore,true);assert.equal(runtime.pet.ignoreCalls[0].options.forward,true);
  assert.equal(runtime.pet.options.skipTaskbar,true);assert.equal(runtime.permission('media'),false);
});

test('level changes persist sizeLevel, clamp endpoints and reject unauthorized or invalid IPC',async()=>{
  const runtime=await launch({displays:[monitor(2560,1600,1.5)]});
  runtime.send('qpet:size-level',200,{sender:{}});
  runtime.send('qpet:size-level',200,{senderFrame:{url:'http://127.0.0.1:31337/'}});
  runtime.send('qpet:size-level',NaN);assert.equal(runtime.state().sizeLevel,1);
  runtime.send('qpet:size-level',200);near(runtime.state().width*1.5,1246.5);
  runtime.flushPersistence();assert.equal(runtime.saved().sizeLevel,200);assert.equal(runtime.saved().sizeVersion,2);
  runtime.send('qpet:size-level',-20);near(runtime.state().width*1.5,329);assert.equal(runtime.state().sizeLevel,1);
  // Existing clients and wheel/drag paths can still submit a DIP width.
  runtime.send('qpet:size',500);near(runtime.state().width,500);
  runtime.flushPersistence();near(runtime.saved().sizeLevel,runtime.state().sizeLevel);
});

test('live DPI changes and restart retain the saved level and physical width',async()=>{
  const runtime=await launch({saved:{x:100,y:100,width:9999,sizeLevel:117.5,pinned:false}});
  const physicalWidth=runtime.state().width;
  for(const factor of [1.5,2,1.25,1.75,1]){
    const changed=monitor(2560,1600,factor);runtime.setDisplays([changed]);
    runtime.screen.emit('display-metrics-changed',{},changed,['bounds','scaleFactor']);
    near(runtime.state().width*factor,physicalWidth);assert.equal(runtime.state().sizeLevel,117.5);
    assert.equal(runtime.saved().sizeLevel,117.5);assert.equal(runtime.saved().pinned,false);
  }
  const restarted=await launch({saved:runtime.saved(),displays:[monitor(2560,1600,1.5)]});
  near(restarted.state().width*1.5,physicalWidth);assert.equal(restarted.state().sizeLevel,117.5);
});

test('dragging to a differently scaled monitor keeps the level and applies its resolution ratio',async()=>{
  const first=monitor(2560,1600,1.5),second=monitor(3840,2160,2,1800,0,2);
  const runtime=await launch({saved:{x:100,y:100,sizeLevel:100},displays:[first,second]});
  const initialPhysical=runtime.state().width*1.5;
  runtime.setCursor({x:200,y:200});runtime.send('qpet:pointer-start','move');
  runtime.setCursor({x:2000,y:200});runtime.send('qpet:pointer-update');
  assert.equal(runtime.state().scaleFactor,2);assert.equal(runtime.state().sizeLevel,100);
  near(runtime.state().width*2,initialPhysical*1.35);
  runtime.send('qpet:pointer-end');assert.equal(runtime.saved().sizeLevel,100);assert.ok(runtime.saved().x>=1800);
});

test('a pet straddling monitors does not oscillate size when a no-movement drag starts and ends',async()=>{
  const left=monitor(2560,1600),right=monitor(1920,1080,1,2560,0,2);
  const runtime=await launch({saved:{x:2400,y:100,sizeLevel:1},displays:[left,right]});
  // The top-left position owns the size, matching restore(). The pet overlaps
  // both displays; choosing the largest overlap changes after the first resize.
  near(runtime.state().width,329);near(runtime.state().minWidth,329);
  runtime.setCursor({x:2450,y:150});
  for(let cycle=0;cycle<5;cycle++){
    runtime.send('qpet:pointer-start','move');runtime.send('qpet:pointer-update');runtime.send('qpet:pointer-end');
    near(runtime.state().width,329);near(runtime.state().minWidth,329);assert.equal(runtime.state().sizeLevel,1);
    near(runtime.saved().x,2400);near(runtime.saved().width,329);
  }
  runtime.send('qpet:pointer-start','move');runtime.setCursor({x:2650,y:150});
  runtime.send('qpet:pointer-update');runtime.send('qpet:pointer-end');
  near(runtime.state().width,222.075);near(runtime.state().minWidth,222.075);assert.equal(runtime.state().sizeLevel,1);
  for(let cycle=0;cycle<5;cycle++){
    runtime.send('qpet:pointer-start','move');runtime.send('qpet:pointer-update');runtime.send('qpet:pointer-end');
    near(runtime.state().width,222.075);near(runtime.saved().width,222.075);
  }
});

for(const channel of ['qpet:size-level','qpet:size'])test(channel+' keeps the final monitor range consistent after centre-preserving resize crosses a boundary',async()=>{
  const left=monitor(2560,1600),right=monitor(1920,1080,1,2560,0,2);
  const runtime=await launch({saved:{x:2565,y:500,sizeLevel:1},displays:[left,right]});
  near(runtime.state().width,222.075);near(runtime.state().maxWidth,841.3875);
  runtime.send(channel,channel==='qpet:size-level'?200:841.3875);
  const state=runtime.state();assert.equal(state.sizeLevel,200);
  near(state.width,state.maxWidth);
  runtime.flushPersistence();near(runtime.saved().width,state.width);assert.equal(runtime.saved().sizeLevel,200);
  // This resize moves the top-left anchor onto the larger display. Its range
  // must be applied before rendering or saving, not on the next drag/restart.
  assert.ok(runtime.saved().x<2560);near(state.width,1246.5);
  runtime.setCursor({x:runtime.saved().x+30,y:runtime.saved().y+30});
  runtime.send('qpet:pointer-start','move');runtime.send('qpet:pointer-update');runtime.send('qpet:pointer-end');
  near(runtime.state().width,state.width);near(runtime.state().width,runtime.state().maxWidth);
});

test('hit-test IPC accepts only the pet renderer and current ordered cursor replies',async()=>{
  const runtime=await launch();
  const bounds=runtime.pet.getContentBounds();runtime.setCursor({x:bounds.x+20,y:bounds.y+20});runtime.tick();
  runtime.hit(true,undefined,{sender:{}});assert.equal(runtime.pet.ignoresMouse,true);
  runtime.hit(true,undefined,{senderFrame:{url:'http://127.0.0.1:31337/'}});assert.equal(runtime.pet.ignoresMouse,true);
  runtime.hit('yes');assert.equal(runtime.pet.ignoresMouse,true);
  runtime.hit(true,runtime.cursorMessage().sequence+100);assert.equal(runtime.pet.ignoresMouse,true);
  runtime.hit(true);assert.equal(runtime.pet.ignoresMouse,false);
  const previous=runtime.cursorMessage().sequence;runtime.tick();runtime.hit(false);
  assert.equal(runtime.pet.ignoresMouse,true);runtime.hit(true,previous);assert.equal(runtime.pet.ignoresMouse,true);
  runtime.hit(true,0.5);assert.equal(runtime.pet.ignoresMouse,true);
});

test('captured controls and dragging retain input until release, including outside the window',async()=>{
  const runtime=await launch();
  runtime.send('qpet:input-capture',true,{sender:{}});assert.equal(runtime.pet.ignoresMouse,true);
  runtime.send('qpet:input-capture',true);assert.equal(runtime.pet.ignoresMouse,false);
  runtime.setCursor({x:-9999,y:-9999});runtime.tick();runtime.hit(false);assert.equal(runtime.pet.ignoresMouse,false);
  runtime.send('qpet:input-capture',false);assert.equal(runtime.pet.ignoresMouse,true);
  runtime.send('qpet:pointer-start','move');runtime.tick();runtime.hit(false);assert.equal(runtime.pet.ignoresMouse,false);
  runtime.send('qpet:pointer-end');assert.equal(runtime.pet.ignoresMouse,true);
  runtime.send('qpet:input-capture',true);runtime.pet.webContents.emit('did-start-loading');
  assert.equal(runtime.pet.ignoresMouse,true);
});

test('a delayed opaque-pixel reply cannot capture the mouse after it leaves the native window',async()=>{
  const runtime=await launch(),bounds=runtime.pet.getContentBounds();
  runtime.setCursor({x:bounds.x+20,y:bounds.y+20});runtime.tick();
  const pendingSequence=runtime.cursorMessage().sequence;
  runtime.setCursor({x:-9999,y:-9999});runtime.tick();
  assert.equal(runtime.pet.ignoresMouse,true);
  runtime.hit(true,pendingSequence);
  assert.equal(runtime.pet.ignoresMouse,true);
});

test('minimizing or hiding the pet preserves it, and tray or second-instance restores it',async()=>{
  const runtime=await launch({saved:{x:100,y:100,sizeLevel:85}});
  runtime.pet.minimize();assert.equal(runtime.pet.isVisible(),false);assert.equal(runtime.app.quitCount,0);
  assert.equal(runtime.saved().sizeLevel,85);assert.equal(runtime.pet.ignoresMouse,true);
  runtime.tray.emit('click');assert.equal(runtime.pet.isVisible(),true);assert.equal(runtime.pet.isMinimized(),false);
  runtime.pet.minimize();runtime.tray.emit('double-click');assert.equal(runtime.pet.isVisible(),true);
  runtime.send('qpet:hide');assert.equal(runtime.pet.isVisible(),false);
  runtime.app.emit('second-instance');assert.equal(runtime.pet.isVisible(),true);assert.equal(runtime.app.quitCount,0);
});

test('settings minimize to the same tray and ordinary settings close leaves the pet running',async()=>{
  const runtime=await launch();runtime.send('qpet:settings');await settle();
  const settings=runtime.windows[1];assert.ok(settings);assert.equal(settings.isVisible(),true);
  settings.minimize();assert.equal(settings.isVisible(),false);assert.equal(runtime.pet.isVisible(),true);
  runtime.tray.emit('click');assert.equal(settings.isVisible(),true);assert.equal(settings.isMinimized(),false);
  assert.ok(settings.focusCount>=2);
  settings.minimize();runtime.app.emit('second-instance');assert.equal(settings.isVisible(),true);
  settings.close();assert.equal(runtime.pet.isVisible(),true);assert.equal(runtime.app.quitCount,0);
  runtime.send('qpet:settings');await settle();assert.equal(runtime.windows.length,3);
  assert.equal(runtime.windows[2].isVisible(),true);
});

test('maintenance notice opens the fixed suite section only for the authorized desktop frame',async()=>{
  const runtime=await launch();
  runtime.send('qpet:maintenance',undefined,{sender:{}});await settle();
  assert.equal(runtime.windows.length,1);
  runtime.send('qpet:maintenance','https://outside.invalid/');await settle();
  assert.equal(runtime.windows[1].webContents.getURL(),'http://127.0.0.1:31337/#suite');
  runtime.send('qpet:settings');await settle();
  assert.equal(runtime.windows[1].webContents.getURL(),'http://127.0.0.1:31337/#social');
});

test('quitting flushes the latest size and stops native cursor polling',async()=>{
  const runtime=await launch();runtime.send('qpet:size-level',137);
  assert.equal(runtime.saved(),null);assert.ok([...runtime.timers].some(timer=>timer.repeat));
  runtime.send('qpet:quit',undefined,{sender:{}});assert.equal(runtime.app.quitCount,0);
  runtime.send('qpet:quit');assert.equal(runtime.app.quitCount,1);assert.equal(runtime.saved().sizeLevel,137);
  assert.equal(runtime.timers.size,0);assert.ok(runtime.writes.some(file=>file.endsWith('.tmp')));
});

test('a same-installation update exit uses app.quit and flushes pending private window state',async()=>{
  const runtime=await launch();runtime.send('qpet:size-level',143);
  assert.equal(runtime.saved(),null);
  runtime.app.emit('second-instance',{},['electron','desktop','--qpet-update-exit']);
  assert.equal(runtime.app.quitCount,1);
  assert.equal(runtime.saved().sizeLevel,143);
  assert.equal(runtime.timers.size,0);
});

test('closing the owned pet window quits and flushes state even while it is hidden to tray',async()=>{
  for(const hidden of [false,true]){
    const runtime=await launch();
    if(hidden)runtime.pet.minimize();
    runtime.send('qpet:size-level',149);
    assert.notEqual(runtime.saved()?.sizeLevel,149,'The persistence timer has not run yet');
    runtime.pet.close();
    assert.equal(runtime.pet.isDestroyed(),true,'An ordinary close is not cancelled or converted to hiding');
    assert.equal(runtime.app.quitCount,1);assert.equal(runtime.saved().sizeLevel,149);
    assert.equal(runtime.timers.size,0,'Graceful exit flushes persistence and stops cursor polling');
  }
});
