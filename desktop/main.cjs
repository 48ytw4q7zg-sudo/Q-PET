'use strict';
const {app,BrowserWindow,Menu,Tray,ipcMain,screen,session,dialog}=require('electron');
const path=require('node:path');
const fs=require('node:fs');
const geometry=require('./window-geometry.cjs');
const {execFile,spawn}=require('node:child_process');
const {promisify}=require('node:util');
const exec=promisify(execFile);
const runtime=JSON.parse(fs.readFileSync(path.join(__dirname,'runtime.json'),'utf8'));
const configuredHome=process.env.Q_PET_HOME || runtime.qpetHome || path.join(process.env.LOCALAPPDATA||'', 'Q-PET');
if(typeof configuredHome!=='string'||!path.isAbsolute(configuredHome)||/[\0\r\n]/.test(configuredHome))throw new Error('Invalid Q-PET home');
const local=path.resolve(configuredHome);
// A shortcut may start Electron without inheriting the installer's environment.
// The installed runtime file is the authoritative fallback for the whole process tree.
process.env.Q_PET_HOME=local;
let win,tray,settingsWindow,allowed='',settingsOrigin='',restoreFromTray=()=>{};
let leaseHelper;
function configureIdentity(){
  app.setName('Q-PET');app.setPath('userData',path.join(local,'desktop-profile'));
  app.commandLine.appendSwitch('lang','zh-CN');app.setAppUserModelId('QPet.Local.Companion');
}
function programPaths(){
  const assembly=path.resolve(runtime.assembly);
  if(!assembly.toLowerCase().startsWith(path.join(local,'builds').toLowerCase()+path.sep)||path.basename(assembly)!=='QPet.Panel.dll')throw new Error('Invalid Q-PET installation');
  const dotnet=runtime.dotnet||path.join(process.env.ProgramFiles,'dotnet','dotnet.exe');
  if(!path.isAbsolute(dotnet)||path.basename(dotnet).toLowerCase()!=='dotnet.exe'||!fs.existsSync(dotnet))throw new Error('Missing .NET host');
  return {assembly,dotnet};
}
function acquireProgramLease(){
  const {assembly,dotnet}=programPaths();
  if(runtime.programLeaseProtocol!==1)throw new Error('The installed program needs the current installer');
  return new Promise((resolve,reject)=>{
    leaseHelper=spawn(dotnet,[assembly,'--program-lease'],{cwd:path.dirname(assembly),windowsHide:true,stdio:['pipe','pipe','ignore']});
    let output='',ready=false;
    const timer=setTimeout(()=>{leaseHelper.kill();reject(new Error('Program startup is blocked'));},15000);
    leaseHelper.once('error',()=>{clearTimeout(timer);reject(new Error('Program startup is blocked'));});
    leaseHelper.once('exit',()=>{clearTimeout(timer);if(ready)app.exit(1);else reject(new Error('Program startup is blocked'));});
    leaseHelper.stdout.on('data',part=>{
      output+=part.toString('utf8');
      if(output==='LEASED\n'||output==='LEASED\r\n'){clearTimeout(timer);ready=true;resolve();}
      else if(output.length>64){leaseHelper.kill();reject(new Error('Invalid program lease'));}
    });
  });
}
app.on('quit',()=>{if(leaseHelper)leaseHelper.stdin.end();});
// The updater's exit request must reach an already running instance even while
// ordinary new starts are blocked. It never opens a panel or desktop window.
if(process.argv.includes('--qpet-update-exit')){
  configureIdentity();app.requestSingleInstanceLock();app.quit();
}else{
  acquireProgramLease().then(launchDesktop).catch(()=>app.exit(1));
}
function launchDesktop(){
configureIdentity();
const single=app.requestSingleInstanceLock();
if(!single)app.quit();
else{
  // The verified local updater requests a graceful exit before copying data.
  // app.quit runs before-quit and flushes the saved window state.
  app.on('second-instance',(_event,argv)=>argv?.includes('--qpet-update-exit')?app.quit():restoreFromTray());
  app.whenReady().then(start).catch(()=>{
    const message='本机服务无法启动，请重新运行 Q-PET 安装脚本并检查 .NET 运行时。';
    fs.writeFileSync(path.join(local,'desktop-status.json'),JSON.stringify({pid:process.pid,modelReady:false,error:message,at:new Date().toISOString()}));
    if(!process.argv.includes('--qpet-login'))dialog.showErrorBox('Q-PET',message);
    app.exit(1);
  });
}
}

async function openPanel(){
  const {assembly,dotnet}=programPaths();
  const {stdout}=await exec(dotnet,[assembly,'--url'],{cwd:path.dirname(assembly),timeout:20000,windowsHide:true,maxBuffer:4096});
  const u=new URL(stdout.trim());
  if(u.protocol!=='http:'||u.hostname!=='127.0.0.1'||!u.port||u.username||u.password||u.pathname!=='/'||u.search||u.hash)throw new Error('Invalid local panel address');
  return new URL('/desktop',u.origin).href;
}
async function start(){
  const url=await openPanel();allowed=new URL(url).origin;const icon=path.join(__dirname,'icon.png');
  const stateFile=path.join(local,'desktop-window.json');
  const displays=()=>screen.getAllDisplays().map(d=>d.bounds);
  const workAreas=()=>screen.getAllDisplays().map(d=>d.workArea);
  const displayBounds=()=>screen.getAllDisplays().map(d=>d.bounds);
  const scaleFactors=()=>screen.getAllDisplays().map(d=>d.scaleFactor);
  let saved;
  try{saved=JSON.parse(fs.readFileSync(stateFile,'utf8'));}catch(error){if(error.code!=='ENOENT' && !(error instanceof SyntaxError))throw error;}
  const primaryDisplay=screen.getPrimaryDisplay();
  let avatar=geometry.restore(saved,primaryDisplay.workArea,displays(),workAreas(),displayBounds(),primaryDisplay.bounds,scaleFactors(),primaryDisplay.scaleFactor);
  let expanded=false,drawerMode='chat',taskCount=0,pointer=null,persistTimer,settingsInTray=false;
  let ignoreMouse=true,inputCaptured=false,hitSequence=0,lastHitReply=0,cursorTimer;
  // A stable anchor prevents resizing from changing the selected display again
  // at a monitor boundary (and oscillating between two physical size ranges).
  const displayFor=a=>screen.getDisplayMatching({x:Math.floor(a.x),y:Math.floor(a.y),width:1,height:1});
  const fitAvatar=a=>{const d=displayFor(a);return geometry.fit(a,d.bounds,d.scaleFactor);};
  const normalizeAvatar=a=>fitAvatar(geometry.reachable(fitAvatar(geometry.reachable(a,displays())),displays()));
  avatar=normalizeAvatar(avatar);
  const measure=()=>geometry.layout(avatar,displayFor(avatar).bounds,expanded,taskCount);
  const snapshot=()=>{const {bounds,...layout}=measure(),d=displayFor(avatar);
    return {...layout,...geometry.limits(d.bounds,d.scaleFactor),scaleFactor:d.scaleFactor,pinned:avatar.pinned,width:avatar.width,
      height:geometry.heightOf(avatar.width),sizeLevel:avatar.sizeLevel,expanded,drawerMode};};
  const persist=()=>{clearTimeout(persistTimer);const temp=stateFile+'.'+process.pid+'.tmp';fs.writeFileSync(temp,JSON.stringify(avatar));fs.renameSync(temp,stateFile);};
  const changed=()=>{const bounds=measure().bounds,current=win.getBounds();if(Object.keys(bounds).some(k=>current[k]!==bounds[k]))win.setBounds(bounds);
    win.webContents.send('qpet:window-state',snapshot());sendCursor();};
  function setMouseIgnored(value){
    const next=pointer||inputCaptured?false:value;
    if(ignoreMouse===next)return;
    ignoreMouse=next;win.setIgnoreMouseEvents(next,{forward:true});
  }
  function sendCursor(){
    if(!win||win.isDestroyed()||!win.isVisible()||win.webContents.isLoadingMainFrame())return;
    const cursor=screen.getCursorScreenPoint(),bounds=win.getContentBounds();
    const point={x:cursor.x-bounds.x,y:cursor.y-bounds.y,sequence:++hitSequence};
    if(!pointer&&!inputCaptured&&(point.x<0||point.y<0||point.x>=bounds.width||point.y>=bounds.height))setMouseIgnored(true);
    win.webContents.send('qpet:cursor',point);
  }
  function showPet(){
    if(!win||win.isDestroyed())return;
    if(win.isMinimized())win.restore();
    win.showInactive();sendCursor();
  }
  function hidePet(){pointer=null;inputCaptured=false;setMouseIgnored(true);persist();win.hide();}
  function applyPin(){if(avatar.pinned)win.setAlwaysOnTop(true,'screen-saver');else win.setAlwaysOnTop(false);}
  Menu.setApplicationMenu(null);
  win=new BrowserWindow({...measure().bounds,frame:false,alwaysOnTop:avatar.pinned,
    transparent:true,backgroundColor:'#00000000',hasShadow:false,show:false,skipTaskbar:true,resizable:false,icon,
    webPreferences:{preload:path.join(__dirname,'preload.cjs'),sandbox:true,nodeIntegration:false,contextIsolation:true,webSecurity:true,backgroundThrottling:true}});
  win.setIgnoreMouseEvents(true,{forward:true});
  applyPin();win.on('show',()=>{applyPin();sendCursor();});win.on('restore',applyPin);
  win.on('minimize',event=>{event.preventDefault();hidePet();});
  win.on('hide',()=>{pointer=null;inputCaptured=false;setMouseIgnored(true);});
  win.on('blur',()=>{pointer=null;inputCaptured=false;sendCursor();});
  win.webContents.on('did-start-loading',()=>{pointer=null;inputCaptured=false;setMouseIgnored(true);});
  // The native cursor also covers stationary-pointer animation and Windows cases where
  // forwarded mousemove messages are unavailable. No frame capture or global input hook.
  cursorTimer=setInterval(sendCursor,50);cursorTimer.unref();
  const restoreBounds=()=>{avatar=normalizeAvatar(avatar);changed();persist();};
  screen.on('display-added',restoreBounds);screen.on('display-removed',restoreBounds);screen.on('display-metrics-changed',restoreBounds);
  app.on('before-quit',()=>{clearInterval(cursorTimer);persist();});
  session.defaultSession.setPermissionRequestHandler((_wc,_type,done)=>done(false));
  win.webContents.setWindowOpenHandler(()=>({action:'deny'}));
  win.webContents.on('will-navigate',(e,to)=>{if(to!==new URL('/desktop',allowed).href)e.preventDefault();});
  const originOk=e=>!win.isDestroyed()&&e.sender===win.webContents&&e.senderFrame?.url===new URL('/desktop',allowed).href;
  async function showSettings(section='social'){
    const target=new URL(section==='suite'?'/#suite':'/#social',await openPanel()).href;
    settingsOrigin=new URL(target).origin;
    if(!settingsWindow||settingsWindow.isDestroyed()){
      settingsWindow=new BrowserWindow({width:820,height:740,title:'Q-PET 设置',icon,show:false,
        webPreferences:{sandbox:true,contextIsolation:true,nodeIntegration:false,webSecurity:true}});
      settingsWindow.setMenu(Menu.buildFromTemplate([
        {label:'文件',submenu:[{role:'close',label:'关闭窗口'}]},
        {label:'编辑',submenu:[{role:'undo',label:'撤销'},{role:'redo',label:'重做'},{type:'separator'},{role:'cut',label:'剪切'},{role:'copy',label:'复制'},{role:'paste',label:'粘贴'},{role:'selectAll',label:'全选'}]},
        {label:'视图',submenu:[{role:'reload',label:'刷新'},{role:'resetZoom',label:'实际大小'},{role:'zoomIn',label:'放大'},{role:'zoomOut',label:'缩小'}]},
        {label:'窗口',submenu:[{role:'minimize',label:'最小化'},{role:'togglefullscreen',label:'切换全屏'}]}]));
      settingsWindow.webContents.setWindowOpenHandler(()=>({action:'deny'}));
      settingsWindow.webContents.on('will-navigate',(event,destination)=>{
        const targetUrl=new URL(destination);
        if(targetUrl.origin!==settingsOrigin||targetUrl.pathname!=='/')event.preventDefault();
      });
      settingsWindow.on('minimize',event=>{event.preventDefault();settingsInTray=true;settingsWindow.hide();});
      settingsWindow.on('closed',()=>{settingsWindow=null;settingsInTray=false;});
    }
    if(settingsWindow.webContents.getURL()!==target)await settingsWindow.loadURL(target);
    settingsInTray=false;if(settingsWindow.isMinimized())settingsWindow.restore();
    settingsWindow.show();settingsWindow.focus();
  }
  ipcMain.on('qpet:settings',e=>{if(originOk(e))void showSettings().catch(()=>{});});
  ipcMain.on('qpet:maintenance',e=>{if(originOk(e))void showSettings('suite').catch(()=>{});});
  const stamp=path.join(local,'desktop-status.json');
  ipcMain.on('qpet:ready',(e,s)=>{if(originOk(e)&&['sprite','live2d','loading'].includes(s?.renderer)){
    fs.writeFileSync(stamp,JSON.stringify({pid:process.pid,renderer:s.renderer,modelReady:s.modelReady===true,at:new Date().toISOString()}));}});
  let lastReconnect=0;
  ipcMain.on('qpet:reconnect',async e=>{if(!originOk(e)||Date.now()-lastReconnect<10000)return;lastReconnect=Date.now();
    try{const next=await openPanel();if(!win.isDestroyed()&&win.webContents.getURL()!==next){allowed=new URL(next).origin;await win.loadURL(next);}}catch{/* The next heartbeat retries. */}});
  ipcMain.handle('qpet:window-state',e=>originOk(e)?snapshot():null);
  ipcMain.on('qpet:hit-test',(e,result)=>{
    if(!originOk(e)||!win.isVisible()||typeof result?.interactive!=='boolean'||!Number.isSafeInteger(result.sequence)||
      result.sequence<lastHitReply||result.sequence>hitSequence)return;
    lastHitReply=result.sequence;
    if(!pointer&&!inputCaptured){
      const cursor=screen.getCursorScreenPoint(),bounds=win.getContentBounds();
      if(cursor.x<bounds.x||cursor.y<bounds.y||cursor.x>=bounds.x+bounds.width||cursor.y>=bounds.y+bounds.height){
        setMouseIgnored(true);return;
      }
    }
    setMouseIgnored(!result.interactive);
  });
  ipcMain.on('qpet:input-capture',(e,value)=>{if(!originOk(e)||typeof value!=='boolean')return;
    inputCaptured=value;if(value)setMouseIgnored(false);else sendCursor();});
  ipcMain.on('qpet:expanded',(e,v,kind)=>{if(originOk(e)&&typeof v==='boolean'){expanded=v;drawerMode=kind==='tasks'?'tasks':'chat';changed();}});
  const setPin=value=>{avatar={...avatar,pinned:value};applyPin();changed();persist();updateTray();};
  ipcMain.on('qpet:pinned',(e,v)=>{if(originOk(e)&&typeof v==='boolean')setPin(v);});
  ipcMain.on('qpet:task-count',(e,v)=>{if(originOk(e)&&Number.isInteger(v)&&v>=0&&v<=3&&v!==taskCount){taskCount=v;changed();}});
  ipcMain.on('qpet:size',(e,v)=>{if(!originOk(e)||!Number.isFinite(v))return;avatar=normalizeAvatar(geometry.resize(avatar,v,displayFor(avatar).bounds,displayFor(avatar).scaleFactor));changed();
    clearTimeout(persistTimer);persistTimer=setTimeout(persist,180);});
  ipcMain.on('qpet:size-level',(e,v)=>{if(!originOk(e)||!Number.isFinite(v))return;
    const display=displayFor(avatar);avatar=normalizeAvatar(geometry.resizeLevel(avatar,v,display.bounds,display.scaleFactor));changed();
    clearTimeout(persistTimer);persistTimer=setTimeout(persist,180);});
  ipcMain.on('qpet:pointer-start',(e,mode)=>{if(originOk(e)&&['move','resize'].includes(mode)){
    pointer={mode,start:screen.getCursorScreenPoint(),avatar};setMouseIgnored(false);}});
  const updatePointer=()=>{if(!pointer)return;const p=screen.getCursorScreenPoint(),dx=p.x-pointer.start.x,dy=p.y-pointer.start.y;
    const a=pointer.avatar;if(pointer.mode==='move')avatar=fitAvatar({...a,x:a.x+dx,y:a.y+dy});
    else {const display=displayFor(a),delta=Math.abs(dx)>Math.abs(dy)*12/13?dx:dy*12/13;
    const width=geometry.widthOf(a.width+delta,display.bounds,display.scaleFactor);
    avatar=geometry.fit({...a,sizeLevel:geometry.levelOf(width,display.bounds,display.scaleFactor)},display.bounds,display.scaleFactor);}
    changed();};
  ipcMain.on('qpet:pointer-update',e=>{if(originOk(e))updatePointer();});
  ipcMain.on('qpet:pointer-end',e=>{if(!originOk(e)||!pointer)return;pointer=null;avatar=normalizeAvatar(avatar);changed();persist();});
  ipcMain.on('qpet:hide',e=>{if(originOk(e))hidePet();});
  ipcMain.on('qpet:quit',e=>{if(originOk(e))app.quit();});
  tray=new Tray(icon);tray.setToolTip('Q-PET');
  restoreFromTray=()=>{showPet();if(settingsInTray&&settingsWindow&&!settingsWindow.isDestroyed()){
    settingsInTray=false;if(settingsWindow.isMinimized())settingsWindow.restore();settingsWindow.show();settingsWindow.focus();}};
  const updateTray=()=>tray.setContextMenu(Menu.buildFromTemplate([{label:'显示桌宠',click:showPet},
    {label:'保持置顶',type:'checkbox',checked:avatar.pinned,click:i=>setPin(i.checked)},{label:'伙伴、记忆与启动设置',click:()=>void showSettings().catch(()=>{})},
    {label:'恢复默认大小与位置',click:()=>{const primaryDisplay=screen.getPrimaryDisplay();
    avatar=geometry.restore({pinned:avatar.pinned},primaryDisplay.workArea,displays(),workAreas(),displayBounds(),primaryDisplay.bounds,scaleFactors(),primaryDisplay.scaleFactor);changed();persist();showPet();}},
    {label:'最小化到托盘',click:hidePet},{type:'separator'},{label:'退出桌宠',click:()=>app.quit()}]));
  updateTray();
  tray.on('click',restoreFromTray);tray.on('double-click',restoreFromTray);
  await win.loadURL(url);showPet();
  win.on('closed',()=>{clearInterval(cursorTimer);app.quit();});
}
