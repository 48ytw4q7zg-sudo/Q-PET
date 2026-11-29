const SERVICES = [
  { id: 'llbot', label: 'LLBot', detail: 'QQ 登录与 OneBot 网关' },
  { id: 'astrbot', label: 'AstrBot', detail: '工具助手与插件' },
  { id: 'maibot', label: 'MaiBot', detail: '自然群聊与角色记忆' },
];

export function parseGroups(value) {
  return [...new Set(value.split(/[\s,，;；、]+/u).map(v => v.trim()).filter(Boolean))];
}

export function validateGroupOwnership(groups) {
  const owner = new Map();
  for (const [engine, values] of Object.entries(groups)) {
    if (!Array.isArray(values) || values.length > 32 || values.some(v => typeof v !== 'string' || !/^[0-9]{1,20}$/.test(v) || v === '0')) {
      throw new Error('每组最多填写 32 个有效群号，每行一个。');
    }
    for (const id of values) {
      if (owner.has(id) && owner.get(id) !== engine) throw new Error('同一个群只能分配给一个引擎，请移除重复群号。');
      owner.set(id, engine);
    }
  }
  return true;
}

async function request(path, body) {
  const options = { headers: { 'X-Q-Pet': 'panel' }, cache: 'no-store' };
  if (body !== undefined) {
    options.method = 'POST';
    options.headers['Content-Type'] = 'application/json';
    options.body = JSON.stringify(body);
  }
  const response = await fetch(path, options);
  const value = await response.json();
  if (!response.ok) throw new Error(value.error || `操作未完成（${response.status}）`);
  return value;
}

export function initSuite() {
  const mount = document.getElementById('suite-root');
  if (!mount) return;
  // Only static application markup is used here. All runtime strings use textContent/value.
  mount.innerHTML = `
    <h2>一个入口，管理四个伙伴组件</h2>
    <p class="suite-intro">Q-PET 负责桌面与主人私聊，AstrBot 和 MaiBot 分别处理你分配的群。各引擎保留各自的记忆。先填写下面的统一配置，再到 LLBot 管理页完成 Auth Token 授权与 QQ 登录。</p>
    <p id="suite-status" class="suite-status" role="status" aria-live="polite">正在读取组件状态…</p>
    <p id="suite-path" class="suite-path"></p>
    <div class="suite-toolbar">
      <button type="button" data-suite-action="refresh">刷新状态</button>
      <button type="button" data-suite-action="start">启动全部组件</button>
      <button type="button" data-suite-action="stop">停止全部组件</button>
      <button type="button" data-suite-action="startup-on">启用整套登录启动</button>
      <button type="button" data-suite-action="startup-off">关闭整套登录启动</button>
    </div>
    <p id="suite-startup-state" class="suite-private-note"></p>
    <div class="suite-cards" id="suite-cards"></div>
    <form id="suite-form" class="suite-form" autocomplete="off">
      <fieldset>
        <legend>共用模型接口</legend>
        <label class="suite-check"><input name="modelEnabled" type="checkbox">启用实时模型</label>
        <div class="suite-fields">
          <label>模型接口地址<input name="baseUrl" type="url" required maxlength="512" placeholder="http://127.0.0.1:8317/v1"></label>
          <label>完整模型 ID<input name="modelId" type="text" maxlength="200" placeholder="例如 cn/hy4flash-free" spellcheck="false"></label>
          <label>模型 API Key<input name="apiKey" type="password" maxlength="4096" autocomplete="new-password" placeholder="首次填写；留空保留已保存的密钥"></label>
          <label>生成预算（token）<input name="maxTokens" type="number" min="256" max="32768" step="1" value="4096" required></label>
        </div>
        <p id="suite-key-note" class="suite-private-note"></p>
      </fieldset>
      <fieldset>
        <legend>QQ 账号与分工</legend>
        <label class="suite-check"><input name="qqEnabled" type="checkbox">启用 QQ 接入</label>
        <div class="suite-fields">
          <label>机器人 QQ<input name="botQQ" type="text" inputmode="numeric" maxlength="20" placeholder="LLBot 登录的 QQ"></label>
          <label>主人 QQ<input name="ownerQQ" type="text" inputmode="numeric" maxlength="20" placeholder="与你的机器人私聊的另一个 QQ"></label>
          <label>Q-PET 互动群<textarea name="qpetGroups" maxlength="1024" placeholder="每行一个群号；可留空"></textarea></label>
          <label>AstrBot 工具群<textarea name="astrbotGroups" maxlength="1024" placeholder="每行一个群号；可留空"></textarea></label>
          <label>MaiBot 闲聊群<textarea name="maibotGroups" maxlength="1024" placeholder="每行一个群号；可留空"></textarea></label>
          <label>QQ 客户端路径<input name="qqPath" type="text" maxlength="1024" placeholder="留空由 LLBot 检测 QQ.exe"></label>
        </div>
        <p class="suite-private-note">每个群只分给一个引擎；私聊由 Q-PET 处理。空群列表保持拒收。OneBot 连接令牌由安装器生成并同步；LLBot Auth Token 在其登录页单独设置。</p>
      </fieldset>
      <details>
        <summary>高级：本机端口</summary>
        <div class="suite-fields">
          <label>LLBot 管理页<input name="llbotWeb" type="number" min="1024" max="65535" required></label>
          <label>OneBot 正向<input name="onebot" type="number" min="1024" max="65535" required></label>
          <label>AstrBot 管理页<input name="astrbotWeb" type="number" min="1024" max="65535" required></label>
          <label>AstrBot 反向 WS<input name="astrbotWs" type="number" min="1024" max="65535" required></label>
          <label>MaiBot 管理页<input name="maibotWeb" type="number" min="1024" max="65535" required></label>
        </div>
      </details>
      <button type="submit" id="suite-apply">保存配置并重启组件</button>
      <p class="suite-private-note">应用时会停止并重新启动这次一体化安装管理的组件，同步 Q-PET 的模型和 QQ 设置。QQ 扫码、上游授权及首次管理密码按各组件页面完成。</p>
    </form>`;

  const form = mount.querySelector('#suite-form');
  const status = mount.querySelector('#suite-status');
  const cooperation = mount.querySelector('#suite-cooperation');
  const cards = mount.querySelector('#suite-cards');
  const elements = form.elements;
  let snapshot = null;
  let busy = false;
  let dirty = false;
  let refreshing = false;

  const note = (message, error = false) => {
    status.textContent = message;
    status.dataset.error = String(error);
  };

  function disable() {
    for (const button of mount.querySelectorAll('button')) {
      const refresh = button.dataset.suiteAction === 'refresh';
      button.disabled = busy || (!refresh && snapshot?.installed !== true);
    }
    for (const field of form.querySelectorAll('input, textarea')) field.disabled = busy;
  }

  function render(value) {
    snapshot = value;
    mount.querySelector('#suite-path').textContent = `安装目录：${value.root || '尚未确定'}`;
    const startup = value.status?.startup;
    mount.querySelector('#suite-startup-state').textContent = !startup ? '' : startup.enabled
      ? '整套登录启动已开启。'
      : '整套登录启动未开启；如果已点击启用，请检查 Windows「启动应用」是否禁用了 Q-PET Suite。';
    const rows = value.status?.components || value.components || [];
    cards.replaceChildren(...SERVICES.map(service => {
      const row = rows.find(v => v.id === service.id);
      const card = document.createElement('article');
      card.className = 'suite-card';
      card.dataset.health = row?.health || 'missing';
      const title = document.createElement('h3'); title.textContent = service.label;
      const description = document.createElement('p'); description.textContent = service.detail;
      const state = document.createElement('p'); state.className = 'suite-state';
      state.textContent = !row?.installed ? '尚未安装' : row.running ? '进程运行中' : row.portListening ? '端口已占用，请核对进程' : '已安装，未运行';
      const detail = document.createElement('p'); detail.textContent = ({
        'not-installed': '先运行一体化安装入口。',
        'listening': '受管进程与端口正常。QQ 登录、模型回答需分别验证。',
        'starting-or-setup': '进程已启动。可打开组件窗口完成首次设置，或查看启动日志。',
        'unmanaged-listener': '端口由其他进程占用，请先退出旧实例。',
        'stopped': '组件已停止。',
      })[row?.health] || '运行一体化安装入口后会在这里显示状态。';
      const actions = document.createElement('div'); actions.className = 'suite-card-actions';
      for (const [action, label] of [['start', '启动'], ['stop', '停止'], ['open', '管理页']]) {
        const button = document.createElement('button'); button.type = 'button'; button.textContent = label;
        button.dataset.suiteAction = action; button.dataset.component = service.id; actions.append(button);
      }
      card.append(title, description, state, detail, actions);
      return card;
    }));
    const c = value.configuration;
    if (c && !dirty) {
      elements.modelEnabled.checked = c.model.enabled;
      elements.qqEnabled.checked = c.qq.enabled;
      for (const name of ['botQQ', 'ownerQQ', 'qqPath']) elements[name].value = c.qq[name] || '';
      for (const name of ['qpetGroups', 'astrbotGroups', 'maibotGroups']) elements[name].value = (c.qq[name] || []).join('\n');
      elements.baseUrl.value = c.model.baseUrl;
      elements.modelId.value = c.model.id;
      elements.maxTokens.value = c.model.maxTokens;
      for (const [name, port] of Object.entries(c.ports)) if (elements[name]) elements[name].value = port;
    }
    mount.querySelector('#suite-key-note').textContent = c?.model.apiKeyConfigured
      ? '模型密钥已保存在本机，页面不回显；修改其他设置时可留空。'
      : '填写模型服务的 API Key。模型凭据与 QQ 的两种令牌分别管理。';
    disable();
  }

  async function refresh(announce = false) {
    if (busy || refreshing) return;
    refreshing = true;
    try { const value = await request('/api/suite'); render(value); if (announce) note(value.message || '状态已刷新。'); }
    catch (error) { note(error.message, true); }
    finally { refreshing = false; }
  }

  mount.addEventListener('click', async event => {
    const button = event.target.closest('button[data-suite-action]');
    if (!button || button.disabled || busy) return;
    const command = button.dataset.suiteAction;
    if (command === 'refresh') { await refresh(true); return; }
    busy = true; disable(); note('正在处理，请稍候…');
    try {
      const component = button.dataset.component || 'All';
      if (command === 'open') {
        await request('/api/suite/open', { component }); note('已打开组件管理页。');
      } else {
        const value = await request('/api/suite/action', { command, component }); render(value);
        note(command === 'startup-on' ? (value.status?.startup?.enabled
          ? '已启用整套登录启动，下次登录 Windows 时启动 Q-PET 和三个组件。'
          : '启动项已处理，但 Windows 尚未启用它；请检查任务管理器的「启动应用」。')
          : command === 'startup-off' ? '已关闭整套登录启动。' : '操作已完成，请查看各组件状态。');
      }
    } catch (error) { note(error.message, true); }
    finally { busy = false; disable(); }
  });
  form.addEventListener('input', () => { dirty = true; });
  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (busy || !snapshot?.installed || !form.reportValidity()) return;
    const groups = Object.fromEntries(['qpetGroups', 'astrbotGroups', 'maibotGroups'].map(name => [name, parseGroups(elements[name].value)]));
    try { validateGroupOwnership(groups); } catch (error) { note(error.message, true); return; }
    const model = { enabled: elements.modelEnabled.checked, baseUrl: elements.baseUrl.value.trim(), id: elements.modelId.value.trim(), maxTokens: Number(elements.maxTokens.value) };
    if (elements.apiKey.value) model.apiKey = elements.apiKey.value;
    const body = { schemaVersion: 1,
      qq: { enabled: elements.qqEnabled.checked, botQQ: elements.botQQ.value.trim(), ownerQQ: elements.ownerQQ.value.trim(), qqPath: elements.qqPath.value.trim(), ...groups },
      model,
      ports: Object.fromEntries(['llbotWeb', 'onebot', 'astrbotWeb', 'astrbotWs', 'maibotWeb'].map(name => [name, Number(elements[name].value)])),
    };
    busy = true; disable(); note('正在校验、同步配置并重启受管组件…');
    try {
      const value = await request('/api/suite/configuration', body);
      elements.apiKey.value = ''; dirty = false; render(value);
      note('统一配置已应用。请在 LLBot 完成授权与 QQ 登录，再分别测试模型和指定群的收发。');
    } catch (error) { note(error.message, true); }
    finally { busy = false; disable(); }
  });
  void refresh(true);
  const timer = setInterval(() => {
    if (!document.hidden && !document.getElementById('panel-suite').hidden) void refresh();
  }, 10000);
  window.addEventListener('pagehide', () => clearInterval(timer), { once: true });
}
