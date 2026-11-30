// Q-PET social panel binding. Same-origin API only; X-Q-Pet: panel on mutations.
// Never uses innerHTML; all dynamic text goes through textContent.

import {bindProviders} from './provider-ui.mjs';
import {renderAttachments} from './media-view.mjs';
const HEADER = { 'Content-Type': 'application/json', 'X-Q-Pet': 'panel' };
const SUITE_FIELDS = new Set(['qqEnabled', 'gateway', 'ownerQq', 'groups', 'modelEnabled', 'modelId', 'modelOutputTokens', 'agentBackend']);

// A managed suite has one configuration owner. Omit its fields entirely so
// saving activity preferences cannot replay a stale snapshot over that owner.
export function socialSettingsPatch(fields, managedBySuite = false) {
  return Object.fromEntries(Object.entries(fields).filter(([name]) => !managedBySuite || !SUITE_FIELDS.has(name)));
}

// Reply route: who handles a model request. Independent of the model on/off switch.
const AGENT_LABEL = { proxy: '本机代理', pi: 'pi', codex: 'Codex' };
const AGENT_ORDER = ['proxy', 'pi', 'codex'];
// Memory / intent / preview kinds are enum slugs from the engine; shown in Chinese, unknown slugs as-is.
const KIND_TEXT = { ask: '提问', share: '分享', preferences: '偏好', state: '状态' };

// Browsers report network failures in their own (often English) wording; map them to a local message.
function localMessage(err) {
  const message = err && typeof err.message === 'string' ? err.message : String(err || '');
  if (/failed to fetch|networkerror|load failed|network request failed|timed out|timeout|operation was aborted|signal timed out|network request/i.test(message)) return '无法连接本地服务';
  return message;
}

function agentLabel(id) {
  return AGENT_LABEL[id] || (id ? `未知路线（${String(id)}）` : '');
}

// lastRoute / status may be a string or an object; show only known fields.
function describeRoute(value) {
  if (value === undefined || value === null || value === '') return '';
  if (typeof value === 'string') return value;
  if (typeof value !== 'object') return String(value);
  const parts = [];
  if (value.route !== undefined && value.route !== null) parts.push(agentLabel(value.route) || str(value.route));
  if (value.fallback === true) parts.push('已回退');
  if (typeof value.reason === 'string' && value.reason) parts.push(value.reason);
  if (typeof value.status === 'string' && value.status) parts.push(value.status);
  return parts.join('，');
}

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}

function str(v) {
  return v === undefined || v === null ? '' : String(v);
}

function fmtTime(v) {
  if (v === undefined || v === null || v === '') return '';
  const d = new Date(v);
  if (!Number.isNaN(d.getTime())) {
    try {
      return new Intl.DateTimeFormat('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' }).format(d);
    } catch { /* fall through to raw value */ }
  }
  return str(v);
}

function slugText(map, v) {
  if (typeof v !== 'string' || !v) return '';
  return map[v.toLowerCase()] || v;
}

export function initSocial(doc = document) {
  const root = doc.getElementById('panel-social');
  const scopeControl=doc.getElementById('social-memory-scope');
  if (!root) throw new Error('缺少 #panel-social');
  if (root.dataset.socialBound === '1') return () => {};
  root.dataset.socialBound = '1';

  const $ = (id) => {
    const node = doc.getElementById(id);
    if (!node) throw new Error(`缺少 #${id}`);
    return node;
  };

  const ui = {
    dot: $('social-dot'),
    statusText: $('social-status-text'),
    refresh: $('social-refresh'),
    error: $('social-error'),
    form: $('social-settings'),
    gateway: $('social-gateway'),
    qqToken: $('social-qq-token'),
    qqTokenSave: $('social-qq-token-save'),
    qqTokenClear: $('social-qq-token-clear'),
    qqTokenStatus: $('social-qq-token-status'),
    qqReconnect: $('social-qq-reconnect'),
    qqReconnectNote: $('social-qq-reconnect-note'),
    groups: $('social-groups'),
    owner: $('social-owner'),
    qqEnabled: $('social-qq-enabled'),
    groupMode:$('qq-group-mode'),groupCooldown:$('qq-group-cooldown'),poke:$('qq-poke'),stickers:$('qq-stickers'),proactiveGroups:$('qq-proactive-groups'),
    modelEnabled: $('social-model-enabled'),
    modelId: $('social-model-id'),
    modelOutputTokens: $('social-model-output-tokens'),
    fetchModels: $('social-fetch-models'),
    modelNote: $('social-model-note'),
    proactiveEnabled: $('social-proactive-enabled'),
    channel: $('social-channel'),
    idle: $('social-idle'),
    from: $('social-from'),
    until: $('social-until'),
    cooldown: $('social-cooldown'),
    save: $('social-save'),
    reset: $('social-reset'),
    memory: $('social-memory'),
    intents: $('social-intents'),
    preview: $('social-preview'),
    previewOut: $('social-preview-out'),
    lastBubble: $('social-last-bubble'),
    resumeRow: $('social-resume-row'),
    resumeCue: $('social-resume-cue'),
    simText: $('social-sim-text'),
    simAddressed: $('social-sim-addressed'),
    simQuote: $('social-sim-quote'),
    simulate: $('social-simulate'),
    simOut: $('social-sim-out'),
    simNote: $('social-sim-note'),
    archive: $('social-archive-count'),
    agent: $('social-agent-backend'),
    agentNote: $('social-agent-note'),
    startupEnabled: $('social-startup-enabled'),
    startupApply: $('social-startup-apply'),
    startupNote: $('social-startup-note'),
  };

  let state = null;
  let formPopulated = false;
  let busy = false;
  const suiteManaged = () => state?.configurationOwner?.managedBySuite === true;
  const ownership = doc.createElement('p');
  ownership.className = 'note'; ownership.hidden = true;
  const ownershipText = doc.createElement('span');
  const ownershipLink = doc.createElement('a');
  ownershipLink.href = '#suite'; ownershipLink.textContent = '打开统一组件';
  ownershipLink.addEventListener('click', event => {
    event.preventDefault(); doc.getElementById('tab-suite')?.click();
  });
  ownership.append(ownershipText, doc.createTextNode(' '), ownershipLink);
  ui.form.parentElement.before(ownership);
  let agentDirty = false; // user changed the route select since last load/save
  let startupTouched = false; // user changed the autostart box since last confirmed value

  function showError(message) {
    if (!message) {
      ui.error.hidden = true;
      ui.error.textContent = '';
      return;
    }
    ui.error.textContent = message;
    ui.error.hidden = false;
  }

  async function request(path, options) {
    let response;
    try {
      response = await fetch(path, { ...options, credentials: 'same-origin', cache: 'no-store' });
    } catch (err) {
      throw new Error(localMessage(err));
    }
    let body = null;
    try {
      body = await response.json();
    } catch {
      body = null;
    }
    if (!response.ok) {
      const detail = body && body.error ? body.error : `HTTP ${response.status}`;
      throw new Error(typeof detail === 'string' ? detail : `服务返回异常（HTTP ${response.status}）`);
    }
    return body;
  }

  function setBusy(flag) {
    busy = flag;
    for (const node of [ui.save, ui.preview, ui.simulate, ui.refresh, ui.fetchModels, ui.qqReconnect, scopeControl]) node.disabled = flag;
    ui.startupEnabled.disabled = ui.startupApply.disabled = flag || state?.startup?.available !== true;
    ui.qqToken.disabled = ui.qqTokenSave.disabled = ui.qqTokenClear.disabled = flag || suiteManaged() || state?.qqToken?.available !== true;
    renderOwnership();
  }

  function renderOwnership() {
    const managed = suiteManaged();
    ownership.hidden = !managed;
    ownershipText.textContent = managed ? state.configurationOwner.message : '';
    for (const field of [ui.gateway, ui.groups, ui.owner, ui.qqEnabled, ui.modelEnabled, ui.modelOutputTokens, ui.agent]) {
      field.disabled = busy || managed;
    }
    ui.modelId.disabled = busy || managed || !state?.model?.models?.length;
    ui.fetchModels.disabled = busy || (managed && state?.settings?.modelEnabled !== true);
  }

  function renderQqToken(value) {
    ui.qqTokenStatus.textContent = suiteManaged() ? 'OneBot 令牌由统一组件自动同步；这里无需手动保存或清除。'
      : value && typeof value.status === 'string' ? value.status : '暂时无法读取令牌配置状态，请刷新后重试。';
    ui.qqToken.disabled = ui.qqTokenSave.disabled = ui.qqTokenClear.disabled = busy || suiteManaged() || value?.available !== true;
  }

  async function changeQqToken(clear) {
    if (busy || suiteManaged() || state?.qqToken?.available !== true) return;
    const token = ui.qqToken.value;
    if (!clear && (!token.length || token.length > 2048 || /[^!-~]/.test(token))) {
      showError('访问令牌须为 1 至 2048 个可打印 ASCII 字符，不能包含空白。');
      return;
    }
    setBusy(true);
    showError('');
    try {
      const result = await request('/api/social/qq/token', { method: 'POST', headers: HEADER, body: JSON.stringify(clear ? { clear: true } : { token }) });
      if (!result || typeof result.available !== 'boolean' || typeof result.configured !== 'boolean' ||
          !['credential-manager', 'environment', 'none'].includes(result.source) || typeof result.status !== 'string') throw new Error('令牌状态无效');
      ui.qqToken.value = '';
      state.qqToken = result;
      renderQqToken(result);
      if (clear) ui.qqTokenStatus.textContent = `已清除保存的令牌。${result.status}`;
      ui.qqReconnectNote.textContent = state.settings?.qqEnabled === true ? '已请求使用当前令牌重新连接，请稍后刷新查看网关状态。' : '令牌设置已更新；启用 QQ 连接并保存设置后连接。';
    } catch {
      showError(clear ? '无法清除访问令牌，请检查 Windows 凭据管理器后重试。' : '无法保存访问令牌，请检查 Windows 凭据管理器后重试。');
    } finally {
      setBusy(false);
    }
  }

  async function reconnectQq() {
    if (busy) return;
    setBusy(true);
    showError('');
    try {
      const result = await request('/api/social/qq/reconnect', { method: 'POST', headers: HEADER, body: '{}' });
      if (!result || typeof result.enabled !== 'boolean') throw new Error('连接状态无效');
      ui.qqReconnectNote.textContent = result.enabled ? '已请求重新连接，请稍后刷新查看网关状态。' : 'QQ 连接已关闭，请先启用 QQ 连接并保存设置。';
    } catch {
      showError('无法请求重连 QQ 网关，请刷新后重试。');
    } finally {
      setBusy(false);
    }
  }

  // Selecting a route only records a preference; it never starts a runtime.
  function renderAgent(agent, settings) {
    const available = agent && typeof agent.available === 'object' && agent.available !== null ? agent.available : {};
    for (const id of AGENT_ORDER) {
      const opt = ui.agent.querySelector(`option[value="${id}"]`);
      if (!opt) continue;
      const missing = available[id] === false;
      opt.disabled = missing;
      opt.textContent = AGENT_LABEL[id] + (id !== 'proxy' ? '（本机）' : '') + (missing ? '（未检测到）' : '');
    }
    const current = settings && AGENT_ORDER.includes(settings.agentBackend) ? settings.agentBackend : 'proxy';
    if (!agentDirty && ui.agent.value !== current) ui.agent.value = current;

    const parts = [];
    if (suiteManaged() && state?.cooperation?.enabled) {
      const names = { maibot: 'MaiBot', astrbot: 'AstrBot', qpet: 'Q-PET' };
      parts.push(`统一对话引擎：${names[state.cooperation.dialogueAgent] || state.cooperation.dialogueAgent}（在统一组件中选择）`);
    }
    const last = agent ? describeRoute(agent.lastRoute) : '';
    const status = agent ? describeRoute(agent.status) : '';
    if (last) parts.push(`上次路线：${last}`);
    if (status) parts.push(status);
    if (state?.settings?.modelEnabled === false) parts.push('「使用实时模型」已关闭，当前使用本地规则');
    const missing = AGENT_ORDER.filter((id) => available[id] === false);
    if (missing.length) parts.push(`未检测到：${missing.map(agentLabel).join('、')}`);
    ui.agentNote.textContent = parts.join('；');
  }

  function renderStartup(startup) {
    const s = startup && typeof startup === 'object' ? startup : {};
    const supported = s.available === true;
    ui.startupEnabled.disabled = busy || !supported;
    if (!startupTouched) ui.startupEnabled.checked = !!s.enabled;
    const parts = [];
    if (!supported) parts.push('登录启动暂不可用');
    else if (s.enabled === true) parts.push('已开启：下次登录系统时自动启动');
    else if (s.enabled === false) parts.push('未开启');
    else parts.push('状态未知，点「刷新」重试');
    const st = describeRoute(s.status);
    if (st) parts.push(st);
    ui.startupNote.textContent = parts.join('；');
  }

  function fillModelList(model, selected = state?.settings?.modelId || '') {
    ui.modelId.textContent = '';
    const models = model && Array.isArray(model.models) ? model.models : [];
    if (!models.length) {
      ui.modelId.append(new Option('无可用模型', ''));
      ui.modelId.disabled = true;
    } else {
      ui.modelId.disabled = false;
      const directory=Array.isArray(model?.directoryModels)?new Set(model.directoryModels):null;
      for (const m of models) {
        const suffix=directory&&!directory.has(m)?'（配置项，本次目录未列出）':'';
        ui.modelId.append(new Option(str(m)+suffix,str(m)));
      }
    }
    if (selected) {
      if (!models.includes(selected)) {
        const unavailable = new Option(selected + '（已不在目录中）', selected);
        unavailable.disabled = true;
        ui.modelId.append(unavailable);
      }
      ui.modelId.value = selected;
    }
    const parts = [];
    parts.push(model && model.available ? '模型可用' : '模型不可用');
    if (model && model.protocol) parts.push(`协议 ${str(model.protocol)}`);
    if (model && model.available === false) parts.push('将回退到本地规则');
    ui.modelNote.textContent = parts.join('；');
  }

  async function fetchModels() {
    if (busy) return;
    setBusy(true);
    showError('');
    ui.modelNote.textContent = '正在读取本机代理的模型目录…';
    try {
      const result = await request('/api/social/models/refresh', {method:'POST', headers:HEADER, body:'{}'});
      state.model = result.model;
      fillModelList(result.model, ui.modelId.value || state.settings.modelId);
      ui.modelNote.textContent = `代理返回 ${result.count} 个模型。${suiteManaged() ? '请到「统一组件」选择并保存。' : '选好后点「保存设置」。'}`;
    } catch (err) {
      ui.modelNote.textContent = state?.model?.models?.length ? '已保留上次可用的模型列表。' : '未能读取模型目录，可稍后重试。';
      showError(err.message);
    } finally {
      setBusy(false);
    }
  }

  function populateConnectionFields(settings) {
    if (!settings) return;
    ui.gateway.value = str(settings.gateway);
    ui.groups.value = Array.isArray(settings.groups) ? settings.groups.join('\n') : '';
    ui.owner.value = str(settings.ownerQq);
    ui.qqEnabled.checked = !!settings.qqEnabled;
    ui.modelEnabled.checked = !!settings.modelEnabled;
    fillModelList(state?.model, str(settings.modelId));
    ui.modelOutputTokens.value = String(settings.modelOutputTokens ?? 4096);
    if (suiteManaged()) { agentDirty = false; ui.agent.value = settings.agentBackend || 'proxy'; }
  }

  function populateForm(settings) {
    if (!settings) return;
    populateConnectionFields(settings);
    ui.groupMode.value=settings.qqGroupMode||'balanced';ui.groupCooldown.value=settings.qqGroupCooldownSeconds??90;
    ui.poke.checked=settings.qqPoke!==false;ui.stickers.checked=settings.qqStickers===true;ui.proactiveGroups.value=(settings.proactiveGroups||[]).join('\n');
    ui.proactiveEnabled.checked = !!settings.proactiveEnabled;
    ui.channel.value = str(settings.channel) === 'qq' ? 'qq' : 'desktop';
    ui.idle.value = settings.idleMinutes === undefined || settings.idleMinutes === null ? '' : String(settings.idleMinutes);
    ui.from.value = str(settings.from);
    ui.until.value = str(settings.until);
    ui.cooldown.value = settings.cooldownMinutes === undefined || settings.cooldownMinutes === null ? '' : String(settings.cooldownMinutes);
    agentDirty = false;
    formPopulated = true;
  }

  function parseGroups(text) {
    const seen = new Set();
    const out = [];
    for (const raw of String(text || '').split(/[\n,，]+/)) {
      const v = raw.trim();
      if (v && !seen.has(v)) {
        seen.add(v);
        out.push(v);
      }
    }
    return out;
  }

  function readForm() {
    const idle = ui.idle.value === '' ? NaN : Number(ui.idle.value);
    const cooldown = ui.cooldown.value === '' ? NaN : Number(ui.cooldown.value);
    const modelOutputTokens = ui.modelOutputTokens.value === '' ? NaN : Number(ui.modelOutputTokens.value);
    const gateway = ui.gateway.value.trim();
    if (gateway && !/^wss?:\/\/\S+$/.test(gateway)) throw new Error('网关地址需以 ws:// 或 wss:// 开头');
    if (!Number.isInteger(idle) || idle < 1 || idle > 1440) throw new Error('空闲时长须为 1 至 1440 分钟');
    if (!Number.isInteger(cooldown) || cooldown < 1 || cooldown > 10080) throw new Error('冷却间隔须为 1 至 10080 分钟');
    if (!Number.isInteger(modelOutputTokens) || modelOutputTokens < 256 || modelOutputTokens > 32768) throw new Error('生成预算须为 256 至 32768 的整数 token');
    const from = ui.from.value || '00:00';
    const until = ui.until.value || '00:00';
    return socialSettingsPatch({
      qqEnabled: ui.qqEnabled.checked,
      qqGroupMode:ui.groupMode.value,qqGroupCooldownSeconds:Number(ui.groupCooldown.value),qqPoke:ui.poke.checked,qqStickers:ui.stickers.checked,
      proactiveGroups:ui.proactiveGroups.value.split(/[\s,，]+/).filter(Boolean),
      gateway,
      ownerQq: ui.owner.value.trim(),
      groups: parseGroups(ui.groups.value),
      modelEnabled: ui.modelEnabled.checked,
      modelId: ui.modelId.disabled ? str(state?.settings?.modelId) : ui.modelId.value,
      modelOutputTokens,
      proactiveEnabled: ui.proactiveEnabled.checked,
      channel: ui.channel.value === 'qq' ? 'qq' : 'desktop',
      idleMinutes: idle,
      from,
      until,
      cooldownMinutes: cooldown,
      agentBackend: AGENT_ORDER.includes(ui.agent.value) ? ui.agent.value : str(state?.settings?.agentBackend || 'proxy'),
    }, suiteManaged());
  }

  function renderStatus(s) {
    const enabled = !!s.qqEnabled;
    const connected = enabled && state?.gatewayReady === true;
    ui.dot.classList.toggle('on', connected);
    const parts = [];
    parts.push(connected ? 'QQ 已连接' : enabled ? 'QQ 连接已启用' : 'QQ 未启用');
    if (s.gateway) parts.push(s.gateway);
    if (state.gatewayStatus) parts.push(str(state.gatewayStatus));
    if (s.modelEnabled) parts.push(s.proactiveEnabled ? `主动发言 → ${s.channel === 'qq' ? 'QQ' : '桌面'}` : '主动发言关闭');
    if (s.modelEnabled && state?.cooperation?.enabled) parts.push(`协作引擎 ${state.cooperation.dialogueAgent}`);
    else if (s.modelEnabled && s.agentBackend) parts.push(`路线 ${agentLabel(s.agentBackend)}`);
    ui.statusText.textContent = parts.join(' · ');
    ui.simNote.textContent = '模拟使用独立的「本机模拟群」记忆和离线回复。可在上方记忆范围中查看模拟记录。';
  }

  function renderMemory(memory) {
    ui.memory.textContent = '';
    const card = memory && Array.isArray(memory.card) ? memory.card : [];
    if (!card.length) {
      ui.memory.append(el('div', 'empty', '暂无激活记忆'));
      return;
    }
    for (const item of card) {
      const box = el('div', 'card');
      box.append(el('div', 'text', str(item.text)));
      const meta = el('div', 'meta');
      meta.append(el('span', '', slugText(KIND_TEXT, item.kind)));
      meta.append(el('span', 'score', `衰减分 ${item.score === undefined || item.score === null ? '—' : item.score}`));
      meta.append(el('span', '', `更新于 ${fmtTime(item.updatedAt)}`));
      meta.append(el('span', 'grow'));
      const forget = el('button', 'danger', '遗忘');
      forget.type = 'button';
      forget.addEventListener('click', () => forgetMemory(item.id));
      meta.append(forget);
      box.append(meta);
      if (item.sourceId !== undefined && item.sourceId !== null && str(item.sourceId) !== '') {
        const det = doc.createElement('details');
        det.append(el('summary', '', '来源'));
        det.append(el('div', '', str(item.sourceId)));
        box.append(det);
      }
      ui.memory.append(box);
    }
  }

  function renderIntents(intents) {
    ui.intents.textContent = '';
    const list = intents && Array.isArray(intents.intents) ? intents.intents : [];
    if (!list.length) {
      ui.intents.append(el('div', 'empty', '暂无意向'));
      return;
    }
    for (const it of list) {
      const box = el('div', 'card');
      box.append(el('div', 'text', str(it.text)));
      const meta = el('div', 'meta');
      meta.append(el('span', '', slugText(KIND_TEXT, it.kind)));
      meta.append(el('span', '', `创建于 ${fmtTime(it.createdAt)}`));
      meta.append(el('span', 'grow'));
      if (it.sourceId !== undefined && it.sourceId !== null && str(it.sourceId) !== '') {
        const det = doc.createElement('details');
        det.append(el('summary', '', '来源'));
        det.append(el('div', '', str(it.sourceId)));
        box.append(det);
      }
      box.append(meta);
      ui.intents.append(box);
    }
  }

  function renderBubble(bubble) {
    if (bubble && bubble.text) {
      ui.lastBubble.textContent = `${bubble.text}${bubble.at ? `（${fmtTime(bubble.at)}）` : ''}`;
    } else {
      ui.lastBubble.textContent = '暂无发言';
    }
    let media = doc.getElementById('social-bubble-media');
    if (!media) { media = doc.createElement('div'); media.id = 'social-bubble-media'; ui.lastBubble.after(media); }
    const fingerprint = `${bubble?.id || ''}:${JSON.stringify(bubble?.attachments || [])}`;
    if (media.dataset.bubble !== fingerprint) {
      media.dataset.bubble = fingerprint;
      renderAttachments(media, bubble?.attachments, doc);
    }
  }

  function render(s) {
    if(Array.isArray(s.scopes)){
      const names=s.scopes.map(id=>{const opt=doc.createElement('option');opt.value=id;
        const parts=id.split(':');
        opt.textContent=parts[0]==='cooperation'?(parts[2]==='desktop'?'协作 · 桌面对话':parts[2]==='private'?`协作 · 主人私聊 ${parts[3]}（QQ ${parts[1]}）`:`协作 · QQ 群 ${parts[3]}（账号 ${parts[1]}）`):id==='owner'?'本人和桌宠':id==='simulation'?'本机模拟群':id.replace('qq-group:','QQ 群 ');return opt;});
      scopeControl.replaceChildren(...names);scopeControl.value=s.scope||'owner';
    }
    state = s;
    renderStatus(s.settings || {});
    renderAgent(s.agent, s.settings || {});
    renderStartup(s.startup);
    renderQqToken(s.qqToken);
    if (!formPopulated) populateForm(s.settings);
    else if (suiteManaged()) populateConnectionFields(s.settings);
    renderOwnership();
    renderMemory(s.memory || {});
    renderIntents(s.memory || {});
    renderBubble(s.lastBubble);
    if (s.memory && s.memory.resumeCue) {
      ui.resumeCue.textContent = str(s.memory.resumeCue);
      ui.resumeRow.hidden = false;
    } else {
      ui.resumeCue.textContent = '';
      ui.resumeRow.hidden = true;
    }
    if (s.archiveCount === undefined || s.archiveCount === null) ui.archive.textContent = '完整档案仅保存在本机。';
    else ui.archive.textContent = `完整档案仅保存在本机（${s.archiveCount} 条），不会通过接口返回。`;
  }

  async function load() {
    if (busy) return;
    setBusy(true);
    showError('');
    try {
      const s = await request('/api/social/state?scope='+encodeURIComponent(scopeControl.value||'owner'));
      render(s);
    } catch (err) {
      ui.dot.classList.remove('on');
      ui.statusText.textContent = '加载失败';
      showError(`无法读取社交状态：${err.message}`);
    } finally {
      setBusy(false);
    }
  }

  async function saveSettings() {
    let body;
    try {
      body = readForm();
    } catch (err) {
      showError(err.message);
      return;
    }
    setBusy(true);
    showError('');
    try {
      const s = await request('/api/social/settings', { method: 'POST', headers: HEADER, body: JSON.stringify(body) });
      formPopulated = false;
      render(s);
      showError('');
    } catch (err) {
      showError(`保存失败：${err.message}`);
    } finally {
      setBusy(false);
    }
  }

  async function forgetMemory(id) {
    if (busy) return;
    setBusy(true);
    showError('');
    try {
      const s = await request('/api/social/forget', { method: 'POST', headers: HEADER, body: JSON.stringify({ id,scope:scopeControl.value||'owner' }) });
      render(s);
    } catch (err) {
      showError(`遗忘失败：${err.message}`);
    } finally {
      setBusy(false);
    }
  }

  async function preview() {
    if (busy) return;
    setBusy(true);
    showError('');
    try {
      const r = await request('/api/social/preview', { method: 'POST', headers: HEADER, body: '{}' });
      ui.previewOut.textContent = `${r && r.kind ? `[${slugText(KIND_TEXT, r.kind)}] ` : ''}${str(r && r.text)}`;
      ui.previewOut.hidden = false;
    } catch (err) {
      showError(`预览失败：${err.message}`);
    } finally {
      setBusy(false);
    }
  }

  async function simulate() {
    if (busy) return;
    const text = ui.simText.value.trim();
    if (!text) {
      showError('请输入模拟消息');
      return;
    }
    setBusy(true);
    showError('');
    ui.simOut.textContent = '';
    try {
      const r = await request('/api/social/simulate', {
        method: 'POST',
        headers: HEADER,
        body: JSON.stringify({ text, addressed: ui.simAddressed.checked, quoteOther: ui.simQuote.checked }),
      });
      const lines = r && Array.isArray(r.lines) ? r.lines : [];
      for (const line of lines) {
        const row = el('div', 'line');
        row.append(doc.createTextNode(str(line.text)));
        if (line.replyTo) {
          row.append(el('div', 'rt', `回复 ${str(line.replyTo)}`));
        }
        ui.simOut.append(row);
      }
      if (!lines.length) ui.simOut.append(el('div', 'empty', '本轮无回复'));
      const tail = [];
      if (r && r.watched) tail.push('已观察该消息');
      if (r && r.endRound) tail.push('本轮结束');
      ui.simOut.append(el('div', 'note', tail.join('；') || '继续本轮'));
      if (r && r.nextCue) ui.simOut.append(el('div', 'note', `下一提示：${str(r.nextCue)}`));
    } catch (err) {
      showError(`模拟失败：${err.message}`);
    } finally {
      setBusy(false);
    }
  }

  // Separate user action: never sent together with the settings form.
  async function applyStartup() {
    if (busy) return;
    const enabled = !!ui.startupEnabled.checked;
    setBusy(true);
    showError('');
    ui.startupNote.textContent = enabled ? '正在开启…' : '正在关闭…';
    try {
      const r = await request('/api/startup', { method: 'POST', headers: HEADER, body: JSON.stringify({ enabled }) });
      const next = r && typeof r === 'object' && typeof r.enabled !== 'boolean' && r.startup && typeof r.startup === 'object' ? r.startup : r;
      if (!next || typeof next !== 'object' || typeof next.enabled !== 'boolean') throw new Error('返回结果不完整');
      state.startup = next;
      startupTouched = false;
      renderStartup(next);
      if (next.available !== true || next.enabled !== enabled) throw new Error(next.status || 'Windows 未应用该启动设置，请刷新后重试');
    } catch (err) {
      showError(`自启设置失败：${err.message}`);
      if (state) renderStartup(state.startup);
    } finally {
      setBusy(false);
      if (state) renderStartup(state.startup);
    }
  }

  ui.refresh.addEventListener('click', load);
  ui.fetchModels.addEventListener('click', fetchModels);
  ui.qqTokenSave.addEventListener('click', () => changeQqToken(false));
  ui.qqTokenClear.addEventListener('click', () => changeQqToken(true));
  ui.qqReconnect.addEventListener('click', reconnectQq);
  ui.agent.addEventListener('change', () => { agentDirty = true; });
  ui.startupEnabled.addEventListener('change', () => { startupTouched = true; });
  ui.startupApply.addEventListener('click', applyStartup);
  scopeControl.addEventListener('change',load);
  ui.form.addEventListener('submit', (e) => {
    e.preventDefault();
    saveSettings();
  });
  ui.reset.addEventListener('click', () => {
    ui.qqToken.value = '';
    formPopulated = false;
    populateForm(state && state.settings);
    showError('');
  });
  ui.preview.addEventListener('click', preview);
  ui.simulate.addEventListener('click', simulate);

  // Load when the tab is selected; no polling while hidden.
  const tab = doc.getElementById('tab-social');
  if (tab) tab.addEventListener('click', load);

  // Deep link #social: the tab bindings are ready here, so one real click selects it and loads.
  const hash = doc.defaultView && doc.defaultView.location ? str(doc.defaultView.location.hash) : '';
  if (tab && /^#social$/i.test(hash)) tab.click();

  bindProviders(doc,async()=>{formPopulated=false;await load();});
  return { load };
}

export default initSocial;
