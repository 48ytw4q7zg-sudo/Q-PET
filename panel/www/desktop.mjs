// Q-PET desktop avatar renderer. Same-origin API only; no storage of messages.
import { createStage } from '/renderer.mjs';

const $ = (id) => document.getElementById(id);
const hostApi = () => window.qPetDesktop || {};

const state = {
  expanded: false,
  pinned: false,
  snapshot: null,
  lastBubbleId: null,
  voice: 'idle', // idle | recording | processing | review | error
  voiceToken: 0,
  pollTimer: null,
  bubbleTimer: null,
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

function setExpandedUI(open) {
  state.expanded = open;
  const drawer = $('drawer');
  drawer.dataset.open = open ? 'true' : 'false';
  drawer.setAttribute('aria-hidden', open ? 'false' : 'true');
  const btn = $('expandBtn');
  btn.textContent = open ? '收起' : '展开';
  btn.title = open ? '收起' : '展开';
  if (open) $('utterance').focus();
  try { if (typeof hostApi().setExpanded === 'function') hostApi().setExpanded(open); } catch (e) { console.warn(e); }
}

function setPinnedUI(pinned) {
  state.pinned = pinned;
  $('pinBtn').setAttribute('aria-pressed', pinned ? 'true' : 'false');
  try { if (typeof hostApi().setPinned === 'function') hostApi().setPinned(pinned); } catch (e) { console.warn(e); }
}

function applySnapshot(snap) {
  if (!snap || typeof snap !== 'object') return;
  state.snapshot = snap;
  try { stage.update(snap); } catch (e) { console.warn('stage update failed', e); }

  const line = typeof snap.phaseLine === 'string' ? snap.phaseLine.trim() : '';
  $('roleBubble').hidden = !line;
  if (line) setLine('roleText', line);

  if (typeof snap.feedback === 'string' && snap.feedback.trim()) {
    if(Array.isArray(snap.conversationLines)&&snap.conversationLines.length){for(const l of snap.conversationLines)addHistory('pet',l.text);}
    else addHistory('pet', snap.feedback.trim());
  }
  if (snap.gesture) { try { stage.play(snap.gesture); } catch (e) { console.warn('gesture failed', e); } }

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
    if (typeof b.text !== 'string' || !b.text.trim()) return;
    setLine('miniText', b.text.trim());
    $('miniBubble').hidden = false;
  } catch (e) {
    console.warn('bubble poll failed', e);
  }
}

// ---------- talk ----------
async function sendText(text) {
  const t = (text || '').trim();
  if (!t) return false;
  $('submitBtn').disabled = true;
  try {
    addHistory('you', t);
    $('utterance').value = '';
    const r = await postJson('/api/talk', { text: t });
    if (r.ok && r.data) applySnapshot(r.data);
    else addHistory('sys', '没发出去（' + r.status + '），稍后再试');
    return r.ok;
  } catch (e) {
    addHistory('sys', '连不上本地服务，稍后再试');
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
$('roleBubble').addEventListener('click', () => {
  // Clicking the role bubble means "I'm here / reply to me": open text input focused.
  setExpandedUI(true);
  $('utterance').focus();
});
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
$('hideBtn').addEventListener('click', () => { try { if (typeof hostApi().hide === 'function') hostApi().hide(); } catch (e) { console.warn(e); } });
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
  if (document.visibilityState === 'visible') { pollState(); pollBubble(); }
});
window.addEventListener('beforeunload', () => {
  clearTimeout(state.pollTimer);
  clearInterval(state.bubbleTimer);
  try { stage.dispose(); } catch (e) { console.warn(e); }
});

// Head click = pat. Only the stage (no-drag) triggers; drag strip/handle do not.
let patTimer = null;
$('stage').addEventListener('pointerup', () => {
  clearTimeout(patTimer);
  patTimer = setTimeout(async () => {
    try {
      const r = await postJson('/api/action', { action: 'pat' });
      if (r.ok && r.data) applySnapshot(r.data);
    } catch (e) { console.warn('pat failed', e); }
  }, 150);
});

// ---------- boot ----------
setVoice('idle', '录音');
setExpandedUI(false);
setPinnedUI(false);
pollState();
pollBubble();
schedule();
state.bubbleTimer = setInterval(pollBubble, 8000);
