// Q-PET desktop avatar renderer. Same-origin API only; no storage of messages.
import { createStage } from '/renderer.mjs';
import { bindTaskCards } from '/task-cards.mjs';
import { renderAttachments, fileSegments } from '/media-view.mjs';
import { claimMaintenanceBubble } from '/maintenance-notice.mjs';

const $ = (id) => document.getElementById(id);
const hostApi = () => window.qPetDesktop || {};

const state = {
  expanded: false,
  pinned: true,
  snapshot: null,
  lastBubbleId: null,
  lastMaintenanceId: '',
  maintenanceInFlight: false,
  voice: 'idle', // idle | recording | processing | review | error
  voiceToken: 0,
  pollTimer: null,
  bubbleTimer: null,
  maintenanceTimer: null,
  inFlight: false,
};

const stage = createStage($('stage'));

// ---------- helpers ----------
function setLine(id, text) {
  const el = $(id);
  if (el && el.textContent !== text) el.textContent = text;
}
function setStatus(text) { setLine('status', text || ''); }

function addHistory(kind, text) {
  const box = $('history');
  if (!box) return;
  const div = document.createElement('div');
  div.className = 'line ' + kind;
  const prefix = kind === 'you' ? '你：' : kind === 'pet' ? '它：' : '';
  div.textContent = prefix + text;
  box.appendChild(div);
  while (box.children.length > 200) box.removeChild(box.firstChild);
  box.scrollTop = box.scrollHeight;
}

function setVoice(next, label) {
  state.voice = next;
  const btn = $('micBtn');
  const busy = next === 'recording' || next === 'processing';
  btn.textContent = label;
  btn.setAttribute('aria-label', label);
  btn.disabled = busy;
  const dock = $('micDockBtn');
  dock.disabled = busy;
  dock.textContent = next === 'recording' ? '录音中' : next === 'processing' ? '处理中' : '麦克风';
  $('cancelBtn').hidden = next !== 'recording' && next !== 'processing' && next !== 'review' && next !== 'error';
}

function setExpandedUI(open,kind='chat',notify=true) {
  showMenu(false);
  state.expanded = open;
  const drawer = $('drawer');
  const chat=open&&kind==='chat';state.drawerMode=kind;
  drawer.dataset.open = chat ? 'true' : 'false';
  drawer.setAttribute('aria-hidden',String(!chat));
  $('taskDrawer').hidden=!(open&&kind==='tasks');document.body.classList.toggle('expanded',open);
  const btn = $('expandBtn');
  btn.textContent = open ? '收起' : '展开';
  btn.title = open ? '收起' : '展开';
  if(chat&&notify)$('utterance').focus();
  if(notify)hostApi().setExpanded?.(open,kind);
}

function setPinnedUI(pinned,notify=true) {
  state.pinned = pinned;
  $('pinBtn').setAttribute('aria-pressed', pinned ? 'true' : 'false');
  $('menuPin').setAttribute('aria-pressed',String(pinned));$('menuPin').textContent=pinned?'取消置顶':'保持置顶';
  if(notify)hostApi().setPinned?.(pinned);
}

function applySnapshot(snap) {
  if (!snap || typeof snap !== 'object') return;
  state.snapshot = snap;
  try { stage.update(snap); } catch (e) { console.warn('stage update failed', e); }

  taskCards.update(snap.tasks||[],snap.settings?.reducedMotion);

  if (typeof snap.feedback === 'string' && snap.feedback.trim()) {
    if(Array.isArray(snap.conversationLines)&&snap.conversationLines.length){for(const l of snap.conversationLines)addHistory('pet',l.text);}
    else addHistory('pet', snap.feedback.trim());
  }
  if (snap.gesture) { try { stage.play(snap.gesture); } catch (e) { console.warn('gesture failed', e); } }
  if(snap.socialAction?.id&&snap.socialAction.id!==state.lastActionId){
    state.lastActionId=snap.socialAction.id;
    if(Date.now()-Date.parse(snap.socialAction.at)<30000&&!snap.settings?.reducedMotion){
      try{stage.play(snap.socialAction.gesture);}catch(error){console.warn('companion action failed',error);}
    }
  }

  const parts = [];
  if (snap.builtInModel && snap.settings?.renderer==='live2d') parts.push('Q-PET · Live2D');
  setLine('meta', parts.join(' · '));
}

async function postJson(url, body, signal) {
  const res = await fetch(url, {
    method: 'POST',
    headers: { 'content-type': 'application/json', 'X-Q-Pet':'panel' },
    signal,
    body: JSON.stringify(body || {}),
  });
  let data = null;
  try { data = await res.json(); } catch (e) { data = null; }
  return { ok: res.ok, status: res.status, data };
}

// ---------- polling ----------
async function pollState() {
  if (state.inFlight) return;
  state.inFlight = true;
  try {
    const res = await fetch('/api/state', { cache: 'no-store' });
    if (res.ok) applySnapshot(await res.json());
    else hostApi().reconnect?.();
  } catch (e) {
    console.warn('state poll failed', e);
    hostApi().reconnect?.();
  } finally {
    state.inFlight = false;
  }
}
function schedule() {
  clearTimeout(state.pollTimer);
  const interval = document.visibilityState === 'visible' ? 3000 : 60000;
  state.pollTimer = setTimeout(async () => { await pollState(); schedule(); }, interval);
}

async function pollBubble() {
  try {
    const res = await fetch('/api/social/bubble', { cache: 'no-store' });
    if (!res.ok) return;
    const b = await res.json();
    if (!b || typeof b !== 'object') return;
    if (b.id != null) {
      if (b.id === state.lastBubbleId) return;
      state.lastBubbleId = b.id;
    }
    if (typeof b.text !== 'string' || !b.text.trim() || !Number.isFinite(Date.parse(b.at)) || Date.now()-Date.parse(b.at)>120000) return;
    setLine('miniText', b.text.trim());
    renderAttachments($('miniAttachments'), b.attachments);
    addHistory('pet',b.text.trim());
    if (b.attachments?.length) {
      const media = document.createElement('div');
      media.className = 'line pet';
      renderAttachments(media, b.attachments);
      $('history').append(media);
    }
    $('miniBubble').hidden = false;
    if(document.visibilityState==='visible'&&state.snapshot?.settings?.idleGestures&&!state.snapshot?.settings?.reducedMotion){
      try{stage.play('stretch');}catch(error){console.warn('bubble gesture failed',error);}
    }
    clearTimeout(state.dismissBubble);
    // Media has explicit controls; do not dismiss it during playback/download.
    if (!b.attachments?.length) state.dismissBubble=setTimeout(()=>{$('miniBubble').hidden=true;},12000);
  } catch (e) {
    console.warn('bubble poll failed', e);
  }
}

async function pollMaintenance() {
  if (state.maintenanceInFlight) return;
  state.maintenanceInFlight = true;
  try {
    const response = await fetch('/api/suite/upstreams/review', { cache: 'no-store' });
    if (!response.ok) return;
    const review = await response.json();
    $('maintenanceNotice').hidden = review.unread !== true;
    const notice = await claimMaintenanceBubble(review, state.lastMaintenanceId, !$('miniBubble').hidden, async reportId => {
      const claimed = await postJson('/api/suite/upstreams/review/notice', { reportId });
      return claimed.ok ? claimed.data : null;
    });
    if (notice && $('miniBubble').hidden) {
      state.lastMaintenanceId = notice.id;
      setLine('miniText', notice.text);
      $('miniAttachments').replaceChildren();
      $('miniBubble').hidden = false;
      clearTimeout(state.dismissBubble);
      state.dismissBubble = setTimeout(() => { $('miniBubble').hidden = true; }, 12000);
    }
  } catch { /* Keep the unread badge; an uncertain claim is not replayed locally. */ }
  finally { state.maintenanceInFlight = false; }
}
$('maintenanceNotice').addEventListener('click', () => {
  if (typeof hostApi().openMaintenance === 'function') hostApi().openMaintenance();
  else if (typeof hostApi().openSettings === 'function') hostApi().openSettings();
  else window.open('/#suite', '_blank', 'noopener');
});

// ---------- talk ----------
async function sendText(text) {
  const t = (text || '').trim();
  if (!t && !$('desktopFiles').files.length) return false;
  $('submitBtn').disabled = true;
  try {
    const attachments = await fileSegments($('desktopFiles').files);
    addHistory('you', t || '[附件]');
    const r = await postJson('/api/talk', { text: t, ...(attachments.length ? {attachments} : {}) });
    if (r.ok && r.data) { applySnapshot(r.data); $('utterance').value = ''; $('desktopFiles').value = ''; }
    else addHistory('sys', r.data?.error || '没发出去（' + r.status + '），请检查组件状态');
    return r.ok;
  } catch (e) {
    addHistory('sys', e.message || '连不上本地服务，稍后再试');
    return false;
  } finally {
    $('submitBtn').disabled = false;
  }
}

// ---------- voice (only on direct user click) ----------
async function startRecording() {
  if (state.voice === 'recording' || state.voice === 'processing') return;
  const token = ++state.voiceToken;
  setVoice('recording', '录音中');
  setLine('voiceState', '正在听，说完再点一下取消或等它结束。');
  setStatus('正在听…');
  const controller=new AbortController();state.recording=controller;
  try {
    const r = await postJson('/api/voice-input', {},controller.signal);
    if (token !== state.voiceToken) return; // cancelled meanwhile
    if (!r.ok) throw new Error(r.data && r.data.error ? r.data.error : '录音失败');
    const text = r.data && typeof r.data.text === 'string' ? r.data.text.trim() : '';
    if (!text) throw new Error('没有听清');
    setExpandedUI(true);
    $('utterance').value = text;
    $('utterance').focus();
    $('utterance').select();
    setVoice('review', '重录');
    setLine('voiceState', '识别好了，可以改一下再发送，或取消。');
  } catch (e) {
    if (token !== state.voiceToken) return;
    setVoice('error', '重试');
    setLine('voiceState', '没听清（' + (e && e.message ? e.message : '未知原因') + '），点“重试”再来一次。');
  } finally {
    if (token === state.voiceToken) {
      setStatus('');
      state.recording=null;
    }
  }
}
function cancelVoice() {
  state.recording?.abort();state.recording=null;
  state.voiceToken += 1; // ignore any in-flight recording result
  setVoice('idle', '录音');
  setLine('voiceState', '');
  $('utterance').value = '';
  setStatus('');
  $('utterance').focus();
}

// ---------- events ----------
const petMenu=$('petMenu'), avatar=$('stage');
let windowState={width:240,pinned:true},pointer=null;
function showMenu(open){petMenu.hidden=!open;avatar.setAttribute('aria-expanded',String(open));
  document.body.classList.toggle('menu-open',open);if(open){$('textBtn').focus({preventScroll:true});void refreshStartup();}
  updateHitTest();}
function hostState(s){if(!s)return;windowState=s;setPinnedUI(s.pinned,false);const slider=$('petWidth');
  // Persist a resolution-independent level; only the native window boundary uses integer DIP.
  const level=Number.isFinite(s.sizeLevel)?s.sizeLevel:(s.width-s.minWidth)/(s.maxWidth-s.minWidth)*199+1;
  slider.min=1;slider.max=200;slider.step=1;slider.value=Math.round(level);
  const f=Number.isFinite(s.scaleFactor)&&s.scaleFactor>0?s.scaleFactor:1;
  const pixels=value=>Number(value.toFixed(1));
  $('widthLabel').textContent=slider.value+' 档 · '+pixels(s.width*f)+' 像素';
  slider.title='角色大小 1～200 档；当前显示器宽度 '+pixels(s.minWidth*f)+'～'+pixels(s.maxWidth*f)+' 物理像素，同一分辨率不随 Windows 缩放改变';
  const style=document.documentElement.style;
  for(const [key,v] of Object.entries({avatarX:s.avatarLeft,avatarY:s.avatarTop,avatarW:s.width,avatarH:s.height??s.width*13/12,cardX:s.cardLeft,cardY:s.cardTop,cardW:s.cardWidth})){
    if(Number.isFinite(v))style.setProperty('--'+key,v+'px');}
  if(s.expanded!==state.expanded||s.expanded&&state.drawerMode!==s.drawerMode)setExpandedUI(s.expanded,s.drawerMode||'chat',false);
  updateHitTest();
}
// Native click-through is based on visible controls or the current character alpha,
// never on the transparent stage rectangle. Keep all captures until button release.
let cursorPoint={x:-1,y:-1,sequence:0},lastHit=null;
const capturedPointers=new Set();
function interactiveAt(x,y){
  if(!Number.isFinite(x)||!Number.isFinite(y)||x<0||y<0||x>=innerWidth||y>=innerHeight)return false;
  const element=document.elementFromPoint(x,y);
  if(element?.closest('#petMenu:not([hidden]), .task-card, #drawer[data-open="true"], #taskDrawer:not([hidden]), #miniBubble:not([hidden])'))return true;
  return !state.expanded&&stage.hitTest?.(x,y)===true;
}
function updateHitTest(force=false){
  const interactive=!!pointer||capturedPointers.size>0||interactiveAt(cursorPoint.x,cursorPoint.y);
  if(!force&&interactive===lastHit)return;
  lastHit=interactive;hostApi().setHitTest?.({interactive,sequence:cursorPoint.sequence});
}
hostApi().onCursor?.(point=>{
  if(!point||!Number.isFinite(point.x)||!Number.isFinite(point.y)||!Number.isSafeInteger(point.sequence))return;
  cursorPoint=point;updateHitTest(true);
});
document.addEventListener('pointermove',event=>{
  cursorPoint={...cursorPoint,x:event.clientX,y:event.clientY};updateHitTest();
},{passive:true});
document.addEventListener('pointerdown',event=>{
  if(!interactiveAt(event.clientX,event.clientY))return;
  capturedPointers.add(event.pointerId);hostApi().setInputCapture?.(true);updateHitTest();
},true);
function releaseCapture(event){
  capturedPointers.delete(event.pointerId);
  if(!capturedPointers.size)hostApi().setInputCapture?.(false);
  updateHitTest();
}
for(const name of ['pointerup','pointercancel','lostpointercapture'])document.addEventListener(name,releaseCapture,true);
let startupState=null,startupBusy=false;
function renderStartup(value,message){
  if(value&&typeof value.available==='boolean'&&typeof value.enabled==='boolean')startupState=value;
  $('startupEnabled').checked=startupState?.enabled===true;
  $('startupEnabled').disabled=startupBusy||startupState?.available!==true;
  setLine('startupStatus',message||startupState?.status||'暂时无法读取启动设置，请重新打开菜单重试。');
}
async function refreshStartup(){
  if(startupBusy)return;
  startupBusy=true;renderStartup(null);
  try{
    const response=await fetch('/api/startup',{cache:'no-store'});
    if(!response.ok)throw new Error('无法读取启动设置，请重新打开菜单重试。');
    const value=await response.json();
    if(typeof value.available!=='boolean'||typeof value.enabled!=='boolean')throw new Error('启动设置返回无效，请更新本机服务。');
    renderStartup(value);
  }catch(error){renderStartup(null,error.message);}
  finally{startupBusy=false;renderStartup(null,$('startupStatus').textContent);}
}
$('startupEnabled').addEventListener('change',async event=>{
  if(startupBusy)return;const enabled=event.target.checked;startupBusy=true;
  renderStartup(null,enabled?'正在开启…':'正在关闭…');
  try{
    const result=await postJson('/api/startup',{enabled});
    if(!result.ok)throw new Error(result.data?.error||'启动设置未保存，请重试。');
    if(typeof result.data?.available!=='boolean'||typeof result.data?.enabled!=='boolean')throw new Error('启动设置返回无效，请更新本机服务。');
    // Windows may keep its Startup Apps entry disabled; show the confirmed state and reason.
    renderStartup(result.data);
  }catch(error){renderStartup(null,error.message);}
  finally{startupBusy=false;renderStartup(null,$('startupStatus').textContent);}
});
const taskCards=bindTaskCards($('taskCards'),$('allTasks'),$('menuTasks'),()=>setExpandedUI(true,'tasks'),n=>hostApi().setTaskCount?.(n));
$('closeTasks').addEventListener('click',()=>setExpandedUI(false));
function gestureStart(e,mode){
  if(e.button!==0||pointer||mode==='move'&&!stage.hitTest?.(e.clientX,e.clientY))return;const rect=avatar.getBoundingClientRect();pointer={id:e.pointerId,x:e.screenX,y:e.screenY,mode,moved:false,
    head:(e.clientY-rect.top)/rect.height<=.48&&(e.clientX-rect.left)/rect.width>.12&&(e.clientX-rect.left)/rect.width<.88};
  e.currentTarget.setPointerCapture(e.pointerId);hostApi().startPointer?.(mode);
}
function gestureMove(e){if(!pointer||pointer.id!==e.pointerId)return;
  if(Math.hypot(e.screenX-pointer.x,e.screenY-pointer.y)>=4)pointer.moved=true;
  if(pointer.moved)hostApi().updatePointer?.();}
function gestureEnd(e){if(!pointer||pointer.id!==e.pointerId)return;
  const last=pointer;pointer=null;if(last.moved)hostApi().updatePointer?.();hostApi().endPointer?.();
  if(e.type==='pointerup'&&last.mode==='move'&&!last.moved)showMenu(last.head?petMenu.hidden:false);}
for(const [el,mode] of [[avatar,'move'],[$('resizeGrip'),'resize']]){
  el.addEventListener('pointerdown',e=>gestureStart(e,mode));el.addEventListener('pointermove',gestureMove);
  for(const end of ['pointerup','pointercancel','lostpointercapture'])el.addEventListener(end,gestureEnd);
}
avatar.addEventListener('contextmenu',e=>{e.preventDefault();if(stage.hitTest?.(e.clientX,e.clientY))showMenu(true);});
avatar.addEventListener('keydown',e=>{if(['Enter',' ','ContextMenu'].includes(e.key)){e.preventDefault();showMenu(true);}});
avatar.addEventListener('wheel',e=>{if(!stage.hitTest?.(e.clientX,e.clientY))return;e.preventDefault();hostApi().setSize?.(windowState.width*(e.deltaY<0?1.08:1/1.08));},{passive:false});
$('petWidth').addEventListener('input',e=>hostApi().setSizeLevel?.(Number(e.target.value)));
$('menuPin').addEventListener('click',()=>setPinnedUI(!state.pinned));
$('menuSettings').addEventListener('click',()=>{showMenu(false);hostApi().openSettings?.();});
$('menuPat').addEventListener('click',async()=>{showMenu(false);const r=await postJson('/api/action',{action:'pat'});if(r.ok)applySnapshot(r.data);});
window.addEventListener('blur',()=>{pointer=null;capturedPointers.clear();hostApi().endPointer?.();hostApi().setInputCapture?.(false);showMenu(false);});
document.addEventListener('pointerdown',e=>{if(!petMenu.contains(e.target)&&!avatar.contains(e.target))showMenu(false);});
$('miniReply').addEventListener('click', () => { setExpandedUI(true); $('utterance').focus(); });
$('miniOpen').addEventListener('click', () => { setExpandedUI(true); $('utterance').focus(); });
$('miniClose').addEventListener('click', () => { $('miniBubble').hidden = true; });
$('expandBtn').addEventListener('click', () => setExpandedUI(!state.expanded));
$('closeDrawer').addEventListener('click', () => setExpandedUI(false));
$('textBtn').addEventListener('click', () => { setExpandedUI(true); $('utterance').focus(); });
$('pinBtn').addEventListener('click', () => setPinnedUI(!state.pinned));
$('settingsBtn').addEventListener('click', () => {
  // Opening the settings window is the parent's job (IPC); this page passes nothing.
  try {
    if (typeof hostApi().openSettings === 'function') hostApi().openSettings();
    else setLine('voiceState', '当前运行环境没有提供设置窗口。');
  } catch (e) { console.warn(e); }
});
$('hideBtn').addEventListener('click', () => {showMenu(false);try { hostApi().hide?.(); } catch (e) { console.warn(e); } });
$('micBtn').addEventListener('click', () => startRecording());
$('micDockBtn').addEventListener('click', () => { setExpandedUI(true); startRecording(); });
$('cancelBtn').addEventListener('click', () => cancelVoice());
$('compose').addEventListener('submit', (e) => {
  e.preventDefault();
  if (state.voice === 'recording' || state.voice === 'processing') return;
  sendText($('utterance').value);
  cancelVoice();
});
document.addEventListener('keydown', (e) => {
  if (e.key !== 'Escape') return;
  if(!petMenu.hidden){showMenu(false);avatar.focus();return;}
  if (state.voice === 'recording' || state.voice === 'processing') { cancelVoice(); return; }
  if (state.expanded) {
    e.preventDefault();
    setExpandedUI(false);
    $('expandBtn').focus();
    return;
  }
  if (!$('miniBubble').hidden) $('miniBubble').hidden = true;
});
document.addEventListener('visibilitychange', () => {
  schedule();
  if (document.visibilityState === 'visible') { pollState(); pollBubble(); pollMaintenance(); }
});
window.addEventListener('beforeunload', () => {
  clearTimeout(state.pollTimer);
  clearInterval(state.bubbleTimer);
  clearInterval(state.maintenanceTimer);
  taskCards.dispose();
  try { stage.dispose(); } catch (e) { console.warn(e); }
});

// ---------- boot ----------
setVoice('idle', '录音');
hostApi().onWindowState?.(hostState);hostApi().getWindowState?.().then(hostState);
pollState();
pollBubble();
pollMaintenance();
schedule();
state.bubbleTimer = setInterval(pollBubble, 8000);
state.maintenanceTimer = setInterval(pollMaintenance, 60000);
