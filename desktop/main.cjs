'use strict';
const {app,BrowserWindow,Menu,Tray,ipcMain,screen,session,dialog}=require('electron');
const path=require('node:path');
const fs=require('node:fs');
const geometry=require('./window-geometry.cjs');
const {execFile}=require('node:child_process');
const {promisify}=require('node:util');
const exec=promisify(execFile);
const local=path.resolve(process.env.LOCALAPPDATA,'Q-PET');
app.setName('Q-PET');app.setPath('userData',path.join(local,'desktop-profile'));
app.commandLine.appendSwitch('lang','zh-CN');
app.setAppUserModelId('QPet.Local.Companion');
let win,tray,settingsWindow,allowed='',settingsOrigin='';
const single=app.requestSingleInstanceLock();
if(!single)app.quit();
else{
  app.on('second-instance',()=>{if(win)win.showInactive();});
  app.whenReady().then(start).catch(()=>{
    const message='本机服务无法启动，请重新运行 Q-PET 安装脚本并检查 .NET 运行时。';
    fs.writeFileSync(path.join(local,'desktop-status.json'),JSON.stringify({pid:process.pid,modelReady:false,error:message,at:new Date().toISOString()}));
    if(!process.argv.includes('--qpet-login'))dialog.showErrorBox('Q-PET',message);
    app.exit(1);
  });
}

async function openPanel(){
  const settings=JSON.parse(fs.readFileSync(path.join(__dirname,'runtime.json'),'utf8'));
  const assembly=path.resolve(settings.assembly);
  if(!assembly.toLowerCase().startsWith(path.join(local,'builds').toLowerCase()+path.sep)||path.basename(assembly)!=='QPet.Panel.dll')throw new Error('Invalid Q-PET installation');
  const dotnet=settings.dotnet||path.join(process.env.ProgramFiles,'dotnet','dotnet.exe');
  if(!path.isAbsolute(dotnet)||path.basename(dotnet).toLowerCase()!=='dotnet.exe'||!fs.existsSync(dotnet))throw new Error('Missing .NET host');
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
  let expanded=false,drawerMode='chat',taskCount=0,pointer=null,persistTimer;
  const displayFor=a=>screen.getDisplayMatching({x:a.x,y:a.y,width:a.width,height:geometry.heightOf(a.width)});
  const fitAvatar=a=>{const d=displayFor(a);return {...a,width:geometry.widthOf(a.width,d.bounds,d.scaleFactor)};};
  avatar=fitAvatar(avatar);
  const measure=()=>geometry.layout(avatar,displayFor(avatar).bounds,expanded,taskCount);
  const snapshot=()=>{const {bounds,...layout}=measure(),d=displayFor(avatar);
    return {...layout,...geometry.limits(d.bounds,d.scaleFactor),scaleFactor:d.scaleFactor,pinned:avatar.pinned,width:avatar.width,expanded,drawerMode};};
  const persist=()=>{clearTimeout(persistTimer);const temp=stateFile+'.'+process.pid+'.tmp';fs.writeFileSync(temp,JSON.stringify(avatar));fs.renameSync(temp,stateFile);};
  const changed=()=>{const bounds=measure().bounds,current=win.getBounds();if(Object.keys(bounds).some(k=>current[k]!==bounds[k]))win.setBounds(bounds);
    win.webContents.send('qpet:window-state',snapshot());};
  function applyPin(){if(avatar.pinned)win.setAlwaysOnTop(true,'screen-saver');else win.setAlwaysOnTop(false);}
  Menu.setApplicationMenu(null);
  win=new BrowserWindow({...measure().bounds,frame:false,alwaysOnTop:avatar.pinned,
    transparent:true,backgroundColor:'#00000000',hasShadow:false,show:false,skipTaskbar:true,resizable:false,icon,
    webPreferences:{preload:path.join(__dirname,'preload.cjs'),sandbox:true,nodeIntegration:false,contextIsolation:true,webSecurity:true,backgroundThrottling:true}});
  applyPin();win.on('show',applyPin);win.on('restore',applyPin);
  const restoreBounds=()=>{avatar=geometry.reachable(fitAvatar(geometry.reachable(avatar,displays())),displays());changed();persist();};
  screen.on('display-added',restoreBounds);screen.on('display-removed',restoreBounds);screen.on('display-metrics-changed',restoreBounds);
  app.on('before-quit',persist);
  session.defaultSession.setPermissionRequestHandler((_wc,_type,done)=>done(false));
  win.webContents.setWindowOpenHandler(()=>({action:'deny'}));
  win.webContents.on('will-navigate',(e,to)=>{if(to!==new URL('/desktop',allowed).href)e.preventDefault();});
  const originOk=e=>!win.isDestroyed()&&e.sender===win.webContents&&e.senderFrame?.url===new URL('/desktop',allowed).href;
  async function showSettings(){
    const target=new URL('/#social',await openPanel()).href;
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
      settingsWindow.on('closed',()=>{settingsWindow=null;});
    }
    if(settingsWindow.webContents.getURL()!==target)await settingsWindow.loadURL(target);
    settingsWindow.show();settingsWindow.focus();
  }
  ipcMain.on('qpet:settings',e=>{if(originOk(e))void showSettings().catch(()=>{});});
  const stamp=path.join(local,'desktop-status.json');
  ipcMain.on('qpet:ready',(e,s)=>{if(originOk(e)&&['sprite','live2d','loading'].includes(s?.renderer)){
    fs.writeFileSync(stamp,JSON.stringify({pid:process.pid,renderer:s.renderer,modelReady:s.modelReady===true,at:new Date().toISOString()}));}});
  let lastReconnect=0;
  ipcMain.on('qpet:reconnect',async e=>{if(!originOk(e)||Date.now()-lastReconnect<10000)return;lastReconnect=Date.now();
    try{const next=await openPanel();if(!win.isDestroyed()&&win.webContents.getURL()!==next){allowed=new URL(next).origin;await win.loadURL(next);}}catch{/* The next heartbeat retries. */}});
  ipcMain.handle('qpet:window-state',e=>originOk(e)?snapshot():null);
  ipcMain.on('qpet:expanded',(e,v,kind)=>{if(originOk(e)&&typeof v==='boolean'){expanded=v;drawerMode=kind==='tasks'?'tasks':'chat';changed();}});
  const setPin=value=>{avatar={...avatar,pinned:value};applyPin();changed();persist();updateTray();};
  ipcMain.on('qpet:pinned',(e,v)=>{if(originOk(e)&&typeof v==='boolean')setPin(v);});
  ipcMain.on('qpet:task-count',(e,v)=>{if(originOk(e)&&Number.isInteger(v)&&v>=0&&v<=3&&v!==taskCount){taskCount=v;changed();}});
  ipcMain.on('qpet:size',(e,v)=>{if(!originOk(e)||!Number.isFinite(v))return;avatar=geometry.reachable(geometry.resize(avatar,v,displayFor(avatar).bounds,displayFor(avatar).scaleFactor),displays());changed();
    clearTimeout(persistTimer);persistTimer=setTimeout(persist,180);});
  ipcMain.on('qpet:pointer-start',(e,mode)=>{if(originOk(e)&&['move','resize'].includes(mode))pointer={mode,start:screen.getCursorScreenPoint(),avatar};});
  const updatePointer=()=>{if(!pointer)return;const p=screen.getCursorScreenPoint(),dx=p.x-pointer.start.x,dy=p.y-pointer.start.y;
    const a=pointer.avatar;if(pointer.mode==='move')avatar=fitAvatar({...a,x:a.x+dx,y:a.y+dy});
    else {const display=displayFor(a),delta=Math.abs(dx)>Math.abs(dy)*12/13?dx:dy*12/13;
    avatar={...a,width:geometry.widthOf(a.width+delta,display.bounds,display.scaleFactor)};}
    changed();};
  ipcMain.on('qpet:pointer-update',e=>{if(originOk(e))updatePointer();});
  ipcMain.on('qpet:pointer-end',e=>{if(!originOk(e)||!pointer)return;pointer=null;avatar=geometry.reachable(fitAvatar(avatar),displays());changed();persist();});
  ipcMain.on('qpet:hide',e=>{if(originOk(e))win.hide();});
  ipcMain.on('qpet:quit',e=>{if(originOk(e))app.quit();});
  tray=new Tray(icon);tray.setToolTip('Q-PET');
  const updateTray=()=>tray.setContextMenu(Menu.buildFromTemplate([{label:'显示桌宠',click:()=>win.showInactive()},
    {label:'保持置顶',type:'checkbox',checked:avatar.pinned,click:i=>setPin(i.checked)},{label:'伙伴、记忆与启动设置',click:()=>void showSettings().catch(()=>{})},
    {label:'恢复默认大小与位置',click:()=>{const primaryDisplay=screen.getPrimaryDisplay();
    avatar=geometry.restore({pinned:avatar.pinned},primaryDisplay.workArea,displays(),workAreas(),displayBounds(),primaryDisplay.bounds,scaleFactors(),primaryDisplay.scaleFactor);changed();persist();win.showInactive();}},
    {label:'隐藏',click:()=>win.hide()},{type:'separator'},{label:'退出桌宠',click:()=>app.quit()}]));
  updateTray();
  tray.on('click',()=>win.showInactive());
  await win.loadURL(url);win.showInactive();
  win.on('closed',()=>app.quit());
}
