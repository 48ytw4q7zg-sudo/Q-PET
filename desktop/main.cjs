'use strict';
const {app,BrowserWindow,Menu,Tray,ipcMain,screen,session,dialog}=require('electron');
const path=require('node:path');
const fs=require('node:fs');
const {execFile}=require('node:child_process');
const {promisify}=require('node:util');
const exec=promisify(execFile);
const local=path.resolve(process.env.LOCALAPPDATA,'Q-PET');
app.setName('Q-PET');app.setPath('userData',path.join(local,'desktop-profile'));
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
  const work=screen.getPrimaryDisplay().workArea;
  win=new BrowserWindow({width:240,height:305,x:work.x+work.width-256,y:work.y+work.height-321,frame:false,
    transparent:true,backgroundColor:'#00000000',hasShadow:false,show:false,skipTaskbar:true,resizable:false,icon,
    webPreferences:{preload:path.join(__dirname,'preload.cjs'),sandbox:true,nodeIntegration:false,contextIsolation:true,webSecurity:true,backgroundThrottling:true}});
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
  ipcMain.on('qpet:expanded',(e,expanded)=>{if(!originOk(e))return;
    const [width,height]=expanded===true?[360,540]:[240,305];const b=win.getBounds(),area=screen.getDisplayMatching(b).workArea;
    const x=Math.max(area.x,Math.min(area.x+area.width-width,b.x+b.width-width));
    const y=Math.max(area.y,Math.min(area.y+area.height-height,b.y+b.height-height));win.setBounds({x,y,width,height});
  });
  ipcMain.on('qpet:pinned',(e,value)=>{if(originOk(e))win.setAlwaysOnTop(value===true);});
  ipcMain.on('qpet:hide',e=>{if(originOk(e))win.hide();});
  ipcMain.on('qpet:quit',e=>{if(originOk(e))app.quit();});
  tray=new Tray(icon);tray.setToolTip('Q-PET');
  tray.setContextMenu(Menu.buildFromTemplate([{label:'显示 Q-PET',click:()=>win.showInactive()},{label:'Agent、记忆与启动设置',click:()=>void showSettings().catch(()=>{})},{label:'隐藏',click:()=>win.hide()},{type:'separator'},{label:'退出 Q-PET 分身',click:()=>app.quit()}]));
  tray.on('click',()=>win.showInactive());
  await win.loadURL(url);win.showInactive();
  win.on('closed',()=>app.quit());
}
