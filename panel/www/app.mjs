import { createStage } from './renderer.mjs';
import { initSocial } from './social.mjs';
import { initSuite } from './suite.mjs';
import {fileSegments,renderAttachments} from './media-view.mjs';

const PHASE_TEXT = { idle: '闲置', working: '工作中', waiting: '等待中', completed: '已完成', failed: '失败' };
const DIARY_TEXT = { pat: '摸摸', feed: '喂食', checkin: '签到', doze: '打盹', stretch: '伸懒腰', coffee: '喝咖啡', snack: '吃点心', blush: '害羞', cube: '方块', surprise: '惊喜' };
// Task phases reuse PHASE_TEXT and add states that only occur in snapshot.tasks[].
const TASK_PHASE_TEXT = {
  ...PHASE_TEXT,
  running: '进行中', thinking: '思考中', responding: '回复中', started: '已开始',
  pending: '排队中', queued: '排队中', cancelled: '已取消', canceled: '已取消',
};
// Tool slugs reported by Codex / pi / Claude sessions. Unknown slugs are shown as-is.
const TOOL_TEXT = {
  shell: '执行命令', powershell: '执行命令', bash: '执行命令', exec: '执行命令', execute: '执行命令', terminal: '执行命令',
  read: '读取文件', view: '读取文件', cat: '读取文件',
  write: '写入文件', edit: '编辑文件', patch: '编辑文件', apply_patch: '编辑文件', applypatch: '编辑文件', hash_edit: '编辑文件', multiedit: '编辑文件', notebookedit: '编辑文件',
  grep: '搜索内容', search: '搜索内容', find: '搜索内容', glob: '搜索文件', websearch: '联网搜索', web_search: '联网搜索', webfetch: '访问网页', web_fetch: '访问网页', fetch: '访问网页',
  ls: '浏览目录', list: '浏览目录', listdir: '浏览目录', tree: '浏览目录',
  todo: '任务清单', todowrite: '任务清单', plan: '制定计划', task: '子任务', subagent: '子任务',
};
const BILL_STATUS_TEXT = { ok: '正常', active: '正常', enabled: '已启用', disabled: '未启用', paused: '已暂停', error: '出错', failed: '失败', unavailable: '不可用', unknown: '未知', pending: '待确认', unpaid: '未支付', expired: '已过期' };
const AGENT_NAME = { codex: 'Codex', pi: 'pi', claude: 'Claude' };
function slugText(map, v) {
  if (typeof v !== 'string' || !v) return '';
  return map[v.toLowerCase()] || v;
}
function toolText(v) {
  const s = slugText(TOOL_TEXT, v);
  return s || '—';
}
const POLL_MS = 2000;
const HIDDEN_POLL_MS = 60000;

const $ = (id) => document.getElementById(id);
const stageMount = $('stageMount');
const stage = createStage(stageMount);

const state = {
  snapshot: null,
  busy: false,
  inFlight: null,
  editDirty: false,
  pollTimer: 0,
  actionError: '',
  lastBubble: '',
};

function fmtInt(v) {
  return (typeof v === 'number' && Number.isFinite(v)) ? new Intl.NumberFormat('zh-CN').format(v) : '—';
}
function fmtMoney(v, currency) {
  if (typeof v !== 'number' || !Number.isFinite(v)) return '—';
  const code = typeof currency === 'string' && /^[A-Za-z]{3}$/.test(currency) ? currency.toUpperCase() : undefined;
  try {
    return new Intl.NumberFormat('zh-CN', { style: 'currency', currency: code }).format(v);
  } catch {
    return `${code || ''} ${v}`.trim();
  }
}
function fmtDate(v) {
  const d = new Date(v);
  if (Number.isNaN(d.getTime())) return '—';
  try {
    return new Intl.DateTimeFormat('zh-CN', { year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' }).format(d);
  } catch {
    return d.toISOString();
  }
}
// Same local day shows only the clock so a refreshing list stays compact.
function fmtClock(v) {
  const d = new Date(v);
  if (Number.isNaN(d.getTime())) return '—';
  try {
    const now = new Date();
    const sameDay = d.getFullYear() === now.getFullYear() && d.getMonth() === now.getMonth() && d.getDate() === now.getDate();
    return sameDay
      ? new Intl.DateTimeFormat('zh-CN', { hour: '2-digit', minute: '2-digit', second: '2-digit' }).format(d)
      : fmtDate(v);
  } catch {
    return d.toISOString();
  }
}
function text(id, value) {
  const el = $(id);
  if (el && el.textContent !== value) el.textContent = value;
}
function showNotice(message, kind = '') {
  const el = $('notice');
  if (!message) { el.hidden = true; el.textContent = ''; delete el.dataset.kind; return; }
  el.hidden = false;
  el.dataset.kind = kind;
  el.textContent = message;
}
function setFormStatus(message, kind = '') {
  const el = $('settingsStatus');
  el.dataset.kind = kind;
  el.textContent = message;
}

async function request(path, body) {
  const opts = { method: body ? 'POST' : 'GET', headers: { 'X-Q-Pet': 'panel' } };
  if (body) {
    opts.headers['Content-Type'] = 'application/json';
    opts.body = JSON.stringify(body);
  }
  let res;
  try {
    res = await fetch(path, opts);
  } catch {
    throw new Error('无法连接本地服务');
  }
  let data = null;
  try { data = await res.json(); } catch { data = null; }
  if (!res.ok) {
    const e = new Error(data && typeof data.error === 'string' ? data.error : `请求失败（${res.status}）`);
    e.status = res.status;
    throw e;
  }
  return data;
}

// Serialize requests so a slow poll can never resolve after an action and overwrite its result.
function queue(requestFn) {
  const next=(state.inFlight||Promise.resolve()).then(requestFn,requestFn);
  state.inFlight=next;
  const clear=()=>{if(state.inFlight===next)state.inFlight=null;};
  next.then(clear,clear);
  return next;
}

function applySnapshot(snap) {
  if (!snap || typeof snap !== 'object') return;
  const phaseChanged=snap.activity?.phase!==state.snapshot?.activity?.phase;
  const toolFailed=snap.activity?.toolFailed&&!state.snapshot?.activity?.toolFailed;
  state.snapshot = snap;
  render();
  if (typeof snap.feedback === 'string' && snap.feedback) text('feedback', snap.feedback);
  else if(phaseChanged && snap.phaseLine) text('feedback',snap.phaseLine);
  if(snap.socialBubble?.id && snap.socialBubble.id!==state.lastBubble){
    state.lastBubble=snap.socialBubble.id;text('feedback',snap.socialBubble.text);
    renderAttachments($('homeAttachments'),snap.socialBubble.attachments);
  }
  stage.update(snap);
  if (toolFailed) stage.play('surprise');
  if (snap.gesture) stage.play(snap.gesture);
  if(snap.socialAction?.id&&snap.socialAction.id!==state.lastActionId){
    state.lastActionId=snap.socialAction.id;
    if(Date.now()-Date.parse(snap.socialAction.at)<30000&&!snap.settings?.reducedMotion)stage.play(snap.socialAction.gesture);
  }
}

function render() {
  const s = state.snapshot;
  if (!s) return;
  const act = s.activity || {};
  const gr = s.growth || {};
  const st = s.settings || {};
  const bill = s.billing || {};

  if (st.theme === 'deep' || st.theme === 'light') { $('app').dataset.theme = st.theme; document.documentElement.dataset.theme = st.theme; }

  const badge = $('stateBadge');
  const phaseText = PHASE_TEXT[act.phase] || (typeof act.phase === 'string' && act.phase ? act.phase : '未知');
  badge.textContent = phaseText;
  badge.dataset.phase = act.phase || '';

  showNotice(state.actionError || s.notice || '', state.actionError ? 'error' : '');

  text('phase', phaseText);
  text('activeSessions', fmtInt(act.activeSessions));
  text('activeTools', fmtInt(act.activeTools));
  text('lastTool', act.toolFailed ? '工具执行失败' : toolText(act.tool));
  text('todayTokens', fmtInt(act.todayTokens));
  text('turnTokens', fmtInt(act.turnTokens));
  text('sourceAvailable', act.sourceAvailable === true ? '可用' : act.sourceAvailable === false ? '不可用' : '—');
  $('partialHint').hidden = !act.partial;
  renderAgentTasks(st, s);

  const showAmounts = st.showAmounts === true;
  text('billingStatus', slugText(BILL_STATUS_TEXT, bill.status) || '—');
  if (showAmounts) {
    text('balance', fmtMoney(bill.balance, bill.currency));
    text('spentToday', fmtMoney(bill.spentToday, bill.currency));
    text('lastTurnCost', fmtMoney(bill.lastTurnCost, bill.currency));
    text('lastTurnTokens', fmtInt(bill.lastTurnTokens));
    text('mood', typeof bill.mood === 'string' && bill.mood ? bill.mood : '—');
  } else {
    for (const id of ['balance', 'spentToday', 'lastTurnCost', 'lastTurnTokens']) text(id, '—');
    text('mood', bill.mood || '—');
  }
  $('amountsHint').hidden = showAmounts;

  text('level', fmtInt(gr.level));
  text('xp', `经验 ${fmtInt(gr.experience)}`);
  renderAchievements(Array.isArray(gr.achievements) ? gr.achievements : []);
  renderDiary(Array.isArray(gr.diary) ? gr.diary : []);

  if (!state.editDirty) fillForm(st);
  $('refreshBilling').disabled = st.billingEnabled !== true;
  for(const b of document.querySelectorAll('.billing-actions button')) b.disabled=state.busy || !st.billingEnabled;
  $('testVoice').disabled = st.voiceEnabled !== true;
}

// Compact read-only list of snapshot.tasks[] {id, agent, title, phase, tool, updatedAt}.
// Rebuilt only when its signature changes, so polling does not re-announce it.
function renderAgentTasks(st, snap) {
  const ul = $('agentTasks');
  const hint = $('agentTasksHint');
  if (!ul || !hint) return;
  const raw = snap.tasks;
  const enabled = st.watchCodex === true;
  const list = enabled && Array.isArray(raw) ? raw.filter((t) => t && typeof t === 'object') : [];
  const signature = JSON.stringify([enabled, Array.isArray(raw), list.map((t) => [t.id, t.agent, t.title, t.phase, t.tool, t.detail, t.updatedAt])]);
  if (ul.dataset.signature === signature) return;
  ul.dataset.signature = signature;

  const items = list.map((t) => {
    const li = document.createElement('li');
    const phase = TASK_PHASE_TEXT[t.phase] || (typeof t.phase === 'string' && t.phase ? t.phase : '状态未知');
    li.dataset.phase = typeof t.phase === 'string' ? t.phase : '';
    const name = document.createElement('strong');
    name.textContent = t.title&&t.title!=='本地任务'?t.title:(({codex:'Codex',pi:'pi',claude:'Claude'})[t.agent]||t.agent||'本机')+' 会话 · '+String(t.id||'').replace(/\.jsonl$/,'').slice(-6);
    li.append(name);
    const meta = [AGENT_NAME[String(t.agent)] || str(t.agent) || '未知智能体', phase];
    if (typeof t.tool === 'string' && t.tool) meta.push(slugText(TOOL_TEXT, t.tool));
    const info = document.createElement('span');
    info.className = 'req';
    info.textContent = meta.filter(Boolean).join(' · ');
    li.append(info);
    if(t.detail)li.append(Object.assign(document.createElement('p'),{className:'task-command',textContent:t.detail}));
    if (t.updatedAt !== undefined && t.updatedAt !== null && t.updatedAt !== '') {
      const at = document.createElement('span');
      at.className = 'req';
      at.textContent = `更新于 ${fmtClock(t.updatedAt)}`;
      li.append(at);
    }
    return li;
  });

  let hintText = '';
  if (!enabled) {
    hintText = '未开启：在「设置」中勾选「感知本机智能体任务（Codex、pi、Claude）及本地会话词元数」后显示。';
    items.push(Object.assign(document.createElement('li'), { textContent: '智能体任务感知未开启' }));
  } else if (!Array.isArray(raw)) {
    hintText = '本地服务暂未提供任务数据。';
    items.push(Object.assign(document.createElement('li'), { textContent: '暂无任务数据' }));
  } else if (!items.length) {
    items.push(Object.assign(document.createElement('li'), { textContent: '暂无智能体任务' }));
  }
  ul.replaceChildren(...items);
  hint.textContent = hintText;
  hint.hidden = !hintText;
}

function str(v) {
  return v === undefined || v === null ? '' : String(v);
}

function renderAchievements(list) {
  const ul = $('achievements');
  const items = list.map((a) => {
    const li = document.createElement('li');
    li.dataset.locked = a && a.unlocked ? 'false' : 'true';
    const name = document.createElement('strong');
    name.textContent = a && typeof a.name === 'string' ? a.name : '未命名成就';
    li.append(name);
    if (a && typeof a.requirement === 'string' && a.requirement) {
      const req = document.createElement('span');
      req.className = 'req';
      req.textContent = a.requirement;
      li.append(req);
    }
    const mark = document.createElement('span');
    mark.className = 'req';
    mark.textContent = a && a.unlocked ? '已解锁' : '未解锁';
    li.append(mark);
    return li;
  });
  if (!items.length) {
    const li = document.createElement('li');
    li.textContent = '暂无成就';
    items.push(li);
  }
  ul.replaceChildren(...items);
}

function renderDiary(list) {
  const ol = $('diary');
  const items = list.slice(0,180).map((d) => {
    const li = document.createElement('li');
    const at = document.createElement('span');
    at.className = 'at';
    at.textContent = fmtDate(d && d.at);
    const main = document.createElement('span');
    main.textContent = `${DIARY_TEXT[d && d.action] || (d && typeof d.action === 'string' ? d.action : '记录')} `;
    const xp = document.createElement('span');
    xp.className = 'xp';
    xp.textContent = `+${fmtInt(d && d.experience)} 经验`;
    main.append(xp);
    li.append(at, main);
    return li;
  });
  if (!items.length) {
    const li = document.createElement('li');
    li.textContent = '暂无记录';
    items.push(li);
  }
  ol.replaceChildren(...items);
}

function fillForm(st) {
  const f = $('settingsForm');
  f.elements.theme.value = st.theme === 'light' ? 'light' : 'deep';
  f.elements.renderer.value = st.renderer === 'live2d' ? 'live2d' : 'sprite';
  for (const k of ['reducedMotion', 'followPointer', 'idleGestures', 'watchCodex', 'voiceEnabled', 'billingEnabled', 'showAmounts']) {
    f.elements[k].checked = st[k] === true;
  }
  const vol = (typeof st.volume === 'number' && Number.isFinite(st.volume)) ? Math.min(100, Math.max(0, st.volume)) : 0;
  f.elements.volume.value = String(vol);
  text('volumeOut', String(vol));
  f.elements.quietStart.value = typeof st.quietStart === 'string' ? st.quietStart : '';
  f.elements.quietEnd.value = typeof st.quietEnd === 'string' ? st.quietEnd : '';
  f.elements.billingEndpoint.value = typeof st.billingEndpoint === 'string' ? st.billingEndpoint : '';
}

function readForm() {
  const f = $('settingsForm');
  const volume = Number(f.elements.volume.value);
  return {
    theme: f.elements.theme.value,
    renderer: f.elements.renderer.value,
    reducedMotion: f.elements.reducedMotion.checked,
    followPointer: f.elements.followPointer.checked,
    idleGestures: f.elements.idleGestures.checked,
    watchCodex: f.elements.watchCodex.checked,
    voiceEnabled: f.elements.voiceEnabled.checked,
    volume: Number.isFinite(volume) ? Math.min(100, Math.max(0, volume)) : 0,
    quietStart: f.elements.quietStart.value || '',
    quietEnd: f.elements.quietEnd.value || '',
    billingEnabled: f.elements.billingEnabled.checked,
    ...(f.elements.billingEndpoint.value.trim()?{billingEndpoint:f.elements.billingEndpoint.value.trim()}:{}),
    showAmounts: f.elements.showAmounts.checked,
  };
}

function setActionsDisabled(disabled) {
  for (const b of document.querySelectorAll('.actions button, #testVoice, #refreshBilling')) b.disabled = disabled;
}

async function doAction(action) {
  if (state.busy) return;
  state.busy = true;
  state.actionError = '';
  setActionsDisabled(true);
  showNotice('');
  try {
    const snap = await queue(() => request('/api/action', { action }));
    state.busy = false;
    applySnapshot(snap);
  } catch (err) {
    state.busy = false;
    state.actionError=err.message || '操作失败';
    showNotice(state.actionError, 'error');
  } finally {
    state.busy = false;
    setActionsDisabled(false);
    render();
  }
}

function schedulePoll() {
  clearTimeout(state.pollTimer);
  const hidden = document.visibilityState === 'hidden';
  state.pollTimer = setTimeout(poll, hidden ? HIDDEN_POLL_MS : POLL_MS);
}

async function poll() {
  if (state.busy || state.inFlight) { schedulePoll(); return; }
  try {
    const snap = await queue(() => request('/api/state'));
    if (!state.busy) applySnapshot(snap);
  } catch {
    text('stateBadge', '连接中断');
  } finally {
    schedulePoll();
  }
}

function initTabs() {
  const tabs = [...document.querySelectorAll('[role="tab"]')];
  const activate = (tab, focus = true, updateHash = true) => {
    for (const t of tabs) {
      const on = t === tab;
      t.setAttribute('aria-selected', on ? 'true' : 'false');
      t.tabIndex = on ? 0 : -1;
      $(t.getAttribute('aria-controls')).hidden = !on;
    }
    if (focus) tab.focus();
    if (updateHash) history.replaceState(null, '', '#' + tab.id.replace(/^tab-/, ''));
  };
  for (const t of tabs) {
    t.addEventListener('click', () => activate(t, false));
    t.addEventListener('keydown', (e) => {
      const i = tabs.indexOf(t);
      let n = null;
      if (e.key === 'ArrowRight') n = (i + 1) % tabs.length;
      else if (e.key === 'ArrowLeft') n = (i - 1 + tabs.length) % tabs.length;
      else if (e.key === 'Home') n = 0;
      else if (e.key === 'End') n = tabs.length - 1;
      if (n !== null) { e.preventDefault(); activate(tabs[n]); }
    });
  }
  const fromHash = () => {
    const requested = tabs.find(tab => tab.id === 'tab-' + location.hash.slice(1));
    if (requested) activate(requested, false, false);
  };
  fromHash();
  window.addEventListener('hashchange', fromHash);
}

function initSettings() {
  const form = $('settingsForm');
  form.addEventListener('input', (e) => {
    state.editDirty = true;
    if (e.target.name === 'volume') text('volumeOut', e.target.value);
  });
  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    const values = readForm();
    if (values.billingEndpoint && !/^https?:\/\//i.test(values.billingEndpoint)) {
      setFormStatus('账单端点需以 http:// 或 https:// 开头', 'error');
      form.elements.billingEndpoint.focus();
      return;
    }
    const submit = form.querySelector('button[type="submit"]');
    submit.disabled = true;
    setFormStatus('保存中…');
    try {
      const snap = await queue(() => request('/api/settings', values));
      state.editDirty = false;
      applySnapshot(snap);
      setFormStatus('已保存', 'ok');
    } catch (err) {
      setFormStatus(err.message || '保存失败', 'error');
    } finally {
      submit.disabled = false;
      submit.focus();
    }
  });
  $('resetSettings').addEventListener('click', () => {
    if (!state.snapshot) return;
    state.editDirty = false;
    fillForm(state.snapshot.settings || {});
    setFormStatus('已还原为当前保存值');
  });
  $('testVoice').addEventListener('click', () => doAction('testVoice'));
  $('refreshBilling').addEventListener('click', () => doAction('refreshBilling'));
}

function initActions() {
  for (const b of document.querySelectorAll('button[data-action]')) {
    b.addEventListener('click', () => doAction(b.dataset.action));
  }
}

document.addEventListener('visibilitychange', () => {
  if (document.visibilityState === 'visible') {
    clearTimeout(state.pollTimer);
    poll();
  } else {
    schedulePoll();
  }
});

window.addEventListener('beforeunload', () => { try { stage.dispose(); } catch { /* ignore */ } });

initTabs();
initSocial();
initSuite();
initActions();
initSettings();
$('openDesktop').addEventListener('click',async()=>{
  try{await request('/api/desktop/open',{});text('feedback','桌面分身已打开。');}
  catch(e){showNotice(e.message,'error');}
});
$('talkForm').addEventListener('submit',async event=>{
  event.preventDefault();
  if(state.busy)return;
  const input=$('sayToPet'), original=input.value;
  if(!original.trim()&&!$('talkFiles').files.length)return;
  state.busy=true;state.actionError='';const submit=event.currentTarget.querySelector('button');submit.disabled=true;
  try{
    const attachments=await fileSegments($('talkFiles').files);
    applySnapshot(await queue(()=>request('/api/talk',{text:original,...(attachments.length?{attachments}:{})})));
    $('talkFiles').value='';
    if(input.value===original)input.value='';
  }catch(err){state.actionError=err.message||'没接上，再试一次';showNotice(state.actionError,'error');}
  finally{state.busy=false;submit.disabled=false;render();}
});
poll();
