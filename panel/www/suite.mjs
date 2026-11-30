const SERVICES = [
  { id: 'llbot', label: 'LLBot', detail: 'QQ 登录与消息连接' },
  { id: 'astrbot', label: 'AstrBot', detail: 'Agent 对话、插件与工具' },
  { id: 'maibot', label: 'MaiBot', detail: '角色对话、记忆与自主交流' },
];
const PORTS = ['llbotWeb', 'onebot', 'astrbotWeb', 'astrbotWs', 'maibotWeb', 'qpetBridge', 'maiBridge'];
const MODEL_ROLES = [
  { id: 'vision', label: '图片理解', hint: '选择支持图片输入的视觉模型，用于 MaiBot 图片描述与 AstrBot 视觉任务。' },
  { id: 'stt', label: '语音识别', hint: '选择兼容 /audio/transcriptions 的 ASR 模型；聊天模型不自动拥有识别能力。' },
  { id: 'tts', label: '语音回复', hint: '选择兼容 /audio/speech 的 TTS 模型并填写服务商支持的音色。' },
  { id: 'embedding', label: '向量记忆与知识库', hint: '选择兼容 /embeddings 的向量模型；AstrBot 知识库需另有实际导入的资料。' },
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

export function modelPatch(fields) {
  const model = { enabled: !!fields.modelEnabled, baseUrl: String(fields.baseUrl || '').trim(),
    id: String(fields.modelId || '').trim(), maxTokens: Number(fields.maxTokens),
    agentBackend: fields.agentBackend || 'proxy', allowEmptyApiKey: !!fields.allowEmptyApiKey };
  if (fields.apiKey) model.apiKey = fields.apiKey;
  if (fields.clearApiKey) model.clearApiKey = true;
  return { model };
}

export function capabilityPatch(fields) {
  const capabilities = { urlReaderEnabled: fields.urlReaderEnabled !== false };
  for (const { id, label } of MODEL_ROLES) {
    const mode = fields[`${id}Mode`] || 'native';
    const modelId = String(fields[`${id}ModelId`] || '').trim();
    if (!['native', 'shared', 'disabled'].includes(mode)) throw new Error(`${label}请选择有效的管理方式。`);
    if (mode === 'shared' && !modelId) throw new Error(`${label}使用统一 API 时必须填写对应模型 ID；留空请选保留原生设置。`);
    capabilities[id] = { mode, modelId };
    if (id === 'tts') capabilities[id].voice = String(fields.ttsVoice || 'alloy').trim();
  }
  return capabilities;
}

export function personaPatch(fields) {
  const persona = { mode: fields.personaMode || 'native', name: String(fields.personaName || '').trim(),
    prompt: String(fields.personaPrompt || '').trim(), voice: String(fields.personaVoice || '').trim() };
  if (!['native', 'shared'].includes(persona.mode)) throw new Error('请选择原生人设或统一角色。');
  if (persona.mode === 'shared' && (!persona.name || !persona.prompt || !persona.voice)) throw new Error('统一角色需要名称、角色设定和表达风格。');
  return persona;
}

export function capabilityDescription(role, observed, processes = {}) {
  if (role.mode === 'disabled') return '统一任务已停用；尚未执行外部接口测试。';
  const ownership = role.mode === 'shared' ? '使用统一 API' : '保留原生设置';
  if (!observed) return `${ownership} · 等待读取实际组件配置；未测试。`;
  const parts = [['maibot', 'MaiBot', observed.maibotConfigured], ['astrbot', 'AstrBot', observed.astrbotConfigured]]
    .map(([id, label, configured]) => `${label} ${configured ? '已有任务配置' : '未发现有效任务配置'}${processes[id] ? '，进程运行中' : '，进程未运行'}`);
  return `${ownership} · ${parts.join('；')}。配置与进程状态不代表模型能力已经测试通过。`;
}

export function upstreamDescription(value) {
  if (!value?.available) return value?.error || '当前安装尚未包含上游维护记录，请更新项目后重新运行安装入口。';
  if (value.lastAttemptStatus === 'failed') return `最近检查失败：${value.error || '未取得完整的新信息'}。之前的版本信息仅作参考，当前安装没有改变。`;
  if (value.lastAttemptStatus !== 'ok') return '尚未查询 GitHub。点击“立即检查版本”读取上游版本、更新 PR 与 Q-PET 测试状态。';
  const freshness = value.stale ? '上次查询结果已过期，等待重新检查。' : value.fromCache ? '显示 15 分钟内的缓存结果。' : 'GitHub 元数据查询完成。';
  return `${freshness} 查询不会安装更新，也不消耗模型 API。`;
}

export function upstreamMainDescription(value) {
  if (!/^[a-f0-9]{40}$/i.test(value?.mainCommit || '')) return 'Q-PET main：尚未取得版本。';
  const sha = value.mainCommit.slice(0, 8);
  const label = value.stale ? '上次读取的 Q-PET main' : 'Q-PET main';
  const run = value.mainCheck;
  if (!run || run.commit !== value.mainCommit) return `${label} ${sha}：尚未找到此提交的完整 CI 结果。`;
  if (run.status !== 'completed') return `${label} ${sha}：此提交的 CI 尚未完成。`;
  if (run.conclusion === 'success') return `${label} ${sha}：此提交的${value.mainValidationSource === 'upstream-integration' ? '上游整套验证' : '完整 CI'}已通过；可在下方检查并预览整套升级，本机尚未切换。`;
  return `${label} ${sha}：此提交的 CI 未通过（${run.conclusion || '结果未知'}）。`;
}

export function upstreamMainLink(value) {
  if (!/^[a-f0-9]{40}$/i.test(value?.mainCommit || '') || value?.mainCheck?.commit !== value.mainCommit) return null;
  const url = safeUpstreamLink(value.mainCheck.url);
  return url ? { label: value.mainValidationSource === 'upstream-integration' ? '当前 main 的上游整套验证' : '当前 main 的 CI', url } : null;
}

export function upstreamReviewDescription(value) {
  if (!value?.available) return '安装完整源码套件后，可每周检查上游变更并生成规则报告。';
  if (!value.enabled) return '每周检查已暂停；已有报告仍可查看。';
  if (value.running) return `正在收集官方版本、代码和文档证据，生成规则报告${value.modelReady ? '；已保存的模型 API 可补充摘要' : '；本次不调用模型 API'}…`;
  if (value.attemptStatus === 'deferred') return '官方来源暂时不可达，约 30 分钟后静默重试；已有报告保留，本次尚未完成检查。';
  if (['failed', 'interrupted'].includes(value.attemptStatus)) return `${value.attemptStatus === 'interrupted' ? '上次分析中断' : '最近分析失败'}：${value.error || '未取得完整的新报告'}。已有报告保留，不能代表本次检查成功。`;
  if (value.attemptStatus === 'skipped') return '本次因离线或取证超时静默略过；保留旧报告和下次检查时间，没有调用模型 API。';
  if (value.error) return `${value.error}${value.report ? ' 下方仍显示上次报告。' : ''}`;
  if (value.report) return `${value.report.modelAssisted ? '规则判定与模型摘要：' : '规则报告：'}${value.report.potentialImpact ? '发现可能影响一体化集成的变更，请查看影响、风险与验证建议。' : '本次关注范围未识别出明显集成影响；仍应查看证据范围与限制。'}`;
  return value.modelReady ? '每 7 天检查一次；到期时收集公开证据，模型只补充摘要，风险由固定规则判定。' : '每 7 天生成规则报告；尚未发起模型请求，无 API Key 也可检查。';
}

export function canStartReview(review, update) {
  return review?.available === true && !review.running && !update?.running && !update?.recoveryRequired;
}

export function reviewMethodLabel(report) {
  return report?.modelAssisted ? '规则判定，模型补充摘要' : '规则报告，未使用模型摘要';
}

export function officialWeeklyLink(weekly) {
  if (weekly?.schemaVersion !== 1 || weekly.modelAssisted !== false ||
      typeof weekly.week !== 'string' || !/^[0-9]{4}-W(?:0[1-9]|[1-4][0-9]|5[0-3])$/.test(weekly.week) ||
      typeof weekly.reportCommit !== 'string' || !/^[a-f0-9]{40}$/.test(weekly.reportCommit)) return null;
  const url = `https://github.com/48ytw4q7zg-sudo/Q-PET/blob/${weekly.reportCommit}/docs/upstream-reports/${weekly.week}.md`;
  return weekly.url === url ? { label: `${weekly.week} 完整周报：源码、文档与验证建议`, url } : null;
}

export function upstreamReportDescription(report) {
  if (!report) return '尚无仓库检查报告。';
  if (!['automation-status-notes', 'automation-status-branch'].includes(report.source)) {
    return '当前报告来自安装或 main 基线；尚未读取到自动维护的运行报告，不能据此认定周检已成功。';
  }
  const timestamp = at => at && Number.isFinite(Date.parse(at)) ? new Date(at).toLocaleString() : '未记录';
  const source = report.source === 'automation-status-branch' ? '旧版维护记录' : '自动维护记录';
  const status = { ok: '成功', failed: '失败', blocked: '被兼容性检查阻止', disabled: '策略已停用' }[report.attemptStatus] || '状态未知';
  return `仓库最新检查：${status} · ${timestamp(report.attemptAt)}${report.successAt ? `。最近成功检查：${timestamp(report.successAt)}` : ''}。${source}。${upstreamStageDescription(report)} 候选版本来自报告；它们不代表本机已安装。`;
}

export function localUpdateDescription(value) {
  if (!value?.available) return value?.message || '此安装尚未具备本机更新入口，请先安装当前完整源码套件。';
  if (value.running) return value.message || '更新任务正在运行；关闭设置页不会取消已接纳的任务。';
  if (value.status === 'completed') return value.message || '新版已完成构建与切换。请检查实际组件状态和个人设置。';
  if (value.status === 'rolled_back') return value.message || '已切回保留的旧版，请检查组件状态。';
  if (value.status === 'recovered') return value.message || '中断事务已恢复，未开始新的构建。现在可以重新预览更新。';
  if (value.status === 'preview_ready') return value.message || '预览已就绪。确认后才会备份、构建、验证并切换组件。';
  if (value.status === 'no_updates') return value.message || '已核对所选更新来源，本次没有需要导入的源码更新。';
  if (['failed', 'conflict', 'interrupted'].includes(value.status)) return value.message || '更新未完成。请查看报告，保留现有目录后再处理。';
  return value.message || '先检查并预览版本、风险与文件清单。默认稳定模式只接受当前 Q-PET main 已通过整套 CI 的同一份源码。';
}

export function updateConfirmation(value, confirmAdvanced) {
  const plan = value?.preview;
  if (value?.status !== 'preview_ready' || value.running || !/^[a-f0-9]{32}$/.test(plan?.planId || '') ||
      !/^[a-f0-9]{64}$/.test(plan?.planHash || '') || !['stable', 'advanced', 'whole', 'whole-release'].includes(plan?.mode) ||
      !Number.isFinite(Date.parse(plan?.expiresAt)) || Date.parse(plan.expiresAt) <= Date.now()) {
    throw new Error('更新预览无效或已过期，请重新检查。');
  }
  if (plan.mode === 'advanced' && confirmAdvanced !== true) throw new Error('请再次确认高级模式会从上游源码构建。');
  return { planId: plan.planId, planHash: plan.planHash, confirmAdvanced: plan.mode === 'advanced' && confirmAdvanced === true };
}

export function reviewEvidenceLinks(component) {
  const ids = new Set(Array.isArray(component?.evidenceIds) ? component.evidenceIds : []);
  return (Array.isArray(component?.evidence) ? component.evidence : [])
    .filter(item => ids.has(item.id) && safeUpstreamLink(item.url))
    .map(item => ({ id: item.id, title: String(item.title || item.id), url: safeUpstreamLink(item.url) }));
}

export function cooperationReceiptDescription(task) {
  const confirmed = (Array.isArray(task.receipts) ? task.receipts : []).filter(receipt => receipt.status === 'sent');
  const parts = confirmed.map(receipt =>
    ['upload_group_file', 'upload_private_file'].includes(receipt.action) && receipt.fileId ? `文件 ${receipt.name || '附件'}：${receipt.fileId}`
      : ['send_group_msg', 'send_private_msg'].includes(receipt.action) && receipt.messageId ? `消息回执 ${receipt.messageId}` : '').filter(Boolean);
  if (!parts.length && task.messageId) parts.push(`消息回执 ${task.messageId}`);
  if (Number.isInteger(task.completedActions) && Number.isInteger(task.totalActions) && task.totalActions > 0 &&
      task.completedActions >= 0 && task.completedActions <= task.totalActions) parts.push(`交付进度 ${task.completedActions}/${task.totalActions}`);
  return parts.length ? ' · ' + parts.join(' · ') : '';
}

export function upstreamStageDescription(report) {
  return ({
    prepared: '源码候选已准备，尚未开始完整验证。',
    ready: '源码候选已准备，尚未开始完整验证。',
    testing: '候选正在执行完整验证；尚未合并或安装。',
    merged: '候选已合并到 main；可在下方检查并预览整套升级，本机尚未切换。',
    awaiting_review: '候选完整验证已通过，等待审核合并。',
    validation_failed: '候选完整验证未通过；未自动合并，现有安装不变。',
    merge_blocked: '候选合并被阻止，请查看 GitHub 规则与工作流详情；未自动覆盖 main。',
    identity_changed: '候选或 main 提交已改变，原验证不能用于当前内容。',
    main_updated_pending_pr: '经过验证的源码已写入 main；PR 合并状态等待 GitHub 确认，本机尚未更新。',
    needs_revalidation: '合并内容需要重新验证，尚无可信的整套验证成功证明。',
    blocked: '候选被兼容性或验证检查阻止，等待审核。',
    failed: '候选准备或发布失败，请查看工作流详情。',
    unchanged: '本次未产生源码更新。',
    updated: '候选源码已更新；是否合并请查看 PR 与实际 main 提交。',
  })[report?.stage] || '尚无候选发布或验证阶段记录。';
}

export function safeUpstreamLink(value) {
  try {
    const url = new URL(value);
    return url.protocol === 'https:' && url.hostname === 'github.com' && !url.username && !url.password &&
      (!url.port || url.port === '443') && /^\/[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+\//.test(url.pathname) ? url.href : '';
  } catch { return ''; }
}

export function suitePatch(fields) {
  const groups = Object.fromEntries(['qpetGroups', 'astrbotGroups', 'maibotGroups'].map(name => [name, parseGroups(fields[name] || '')]));
  validateGroupOwnership(groups);
  const cooperative = fields.mode === 'cooperative';
  const cooperationGroups = parseGroups(fields.cooperationGroups || '');
  validateGroupOwnership({ cooperationGroups });
  const dialogueAgent = fields.dialogueAgent || 'maibot';
  if (!['qpet', 'maibot', 'astrbot'].includes(dialogueAgent)) throw new Error('请选择有效的对话引擎。');
  const toolAgent = dialogueAgent === 'qpet' ? 'disabled' : dialogueAgent === 'astrbot' ? 'astrbot' : fields.toolAgent || 'astrbot';
  const body = { schemaVersion: 1,
    qq: { enabled: !!fields.qqEnabled, botQQ: String(fields.botQQ || '').trim(), ownerQQ: String(fields.ownerQQ || '').trim(),
      qqPath: String(fields.qqPath || '').trim(), ...groups },
    ...modelPatch(fields),
    cooperation: { enabled: cooperative && !!fields.modelEnabled, dialogueAgent, toolAgent, groups: cooperationGroups,
      astrbotNativeEvents: !!fields.astrbotNativeEvents,
      astrbotConfigId: fields.astrbotConfigId || 'default' },
    capabilities: capabilityPatch(fields), persona: personaPatch(fields),
    ports: Object.fromEntries(PORTS.map(name => [name, Number(fields[name])])),
  };
  if (cooperative && dialogueAgent !== 'qpet') body.model.agentBackend = 'proxy';
  return body;
}

async function request(path, body) {
  const options = { headers: { 'X-Q-Pet': 'panel' }, cache: 'no-store' };
  if (body !== undefined) {
    options.method = 'POST'; options.headers['Content-Type'] = 'application/json'; options.body = JSON.stringify(body);
  }
  const response = await fetch(path, options);
  const value = await response.json();
  if (!response.ok) throw new Error(value.error || `操作未完成（${response.status}）`);
  return value;
}

export function initSuite() {
  const mount = document.getElementById('suite-root');
  if (!mount) return;
  // Static markup only: values returned by services always use textContent/value.
  mount.innerHTML = `
    <h2>统一设置，四个组件一起工作</h2>
    <p class="suite-intro">先填写一个模型接口并选择对话引擎，即可在桌面聊天。MaiBot 可以通过 AstrBot 使用插件与工具，Q-PET 统一控制桌宠与消息发送。接入 QQ 时，再填写账号、允许的会话并在 LLBot 登录。</p>
    <ol class="suite-steps"><li>填写 API，获取并测试模型</li><li>选择对话引擎，保存并启动</li><li>需要 QQ 时完成 LLBot 登录</li></ol>
    <p id="suite-status" class="suite-status" role="status" aria-live="polite">正在读取组件状态…</p>
    <div id="suite-maintenance-notice" class="suite-maintenance-notice" role="status" aria-live="polite" hidden>
      <span>上游有可能影响 Q-PET 集成的变更。</span><button type="button" data-suite-action="review-show">查看变更报告</button>
    </div>
    <p id="suite-path" class="suite-path"></p>
    <p id="suite-build-mode" class="suite-private-note"></p>
    <details class="suite-source-details"><summary>查看本地源码、运行环境与实际位置</summary><div id="suite-source-facts"></div></details>
    <div class="suite-toolbar">
      <button type="button" data-suite-action="refresh">刷新状态</button>
      <button type="button" data-suite-action="start">启动全部组件</button>
      <button type="button" data-suite-action="stop">停止全部组件</button>
      <button type="button" data-suite-action="startup-on">启用整套登录启动</button>
      <button type="button" data-suite-action="startup-off">关闭整套登录启动</button>
    </div>
    <p id="suite-startup-state" class="suite-private-note"></p>
    <div class="suite-cards" id="suite-cards"></div>
    <section class="suite-cooperation" aria-label="协作运行状态">
      <h3>协作连接与任务</h3>
      <button type="button" data-suite-action="agent-test">测试当前 Agent</button>
      <p id="suite-agent-test-result" class="suite-model-result" role="status" aria-live="polite"></p>
      <p class="suite-private-note">先保存设置。测试会经过当前真实 Agent，在桌面生成一条测试回复，并显示任务编号；不会发送 QQ 消息。</p>
      <p id="suite-cooperation-status" role="status">正在读取内部连接…</p>
      <ul id="suite-cooperation-tasks" class="suite-task-list"></ul>
    </section>
    <details class="suite-upstreams" id="suite-maintenance-details">
      <summary>上游维护与版本</summary>
      <p id="suite-upstream-policy" class="suite-private-note"></p>
      <div class="suite-toolbar"><button type="button" data-suite-action="upstreams-check">立即检查版本</button><span id="suite-upstream-links" class="suite-upstream-links"></span></div>
      <p id="suite-upstream-status" class="suite-status" role="status" aria-live="polite">正在读取维护记录…</p>
      <p id="suite-upstream-installed" class="suite-private-note"></p>
      <p id="suite-upstream-main"></p>
      <p id="suite-upstream-automation" class="suite-private-note"></p>
      <p id="suite-upstream-report" class="suite-private-note"></p>
      <div class="suite-version-scroll"><table class="suite-version-table"><thead><tr><th>组件</th><th>本机已安装</th><th>安装锁版本</th><th>上游最新稳定版</th><th>仓库检查候选</th></tr></thead><tbody id="suite-upstream-components"></tbody></table></div>
      <p id="suite-upstream-prs" class="suite-private-note"></p>
      <section class="suite-maintenance-section" aria-labelledby="suite-review-title">
        <h3 id="suite-review-title">每周上游变更报告</h3>
        <p class="suite-private-note">每 7 天检查 LLBot、AstrBot、MaiBot 的公开发布、默认分支代码与文档。无 API Key 或模型不可用时生成规则报告；启用模型后只发送有界公开证据补充摘要，使用供应商正常额度。风险由规则判定，实际兼容性仍需测试。电脑关闭时等待下次运行；离线时静默等待来源重试。</p>
        <div class="suite-toolbar"><button type="button" data-suite-action="review-run">立即检查变更</button><button type="button" data-suite-action="review-toggle">暂停每周检查</button><button type="button" data-suite-action="review-ack">标记已读</button></div>
        <p id="suite-review-status" class="suite-status" role="status" aria-live="polite"></p>
        <p id="suite-review-schedule" class="suite-private-note"></p>
        <div id="suite-review-report"></div>
      </section>
      <section class="suite-maintenance-section" aria-labelledby="suite-update-title">
        <h3 id="suite-update-title">整套与组件更新</h3>
        <p class="suite-private-note">默认升级 Q-PET 面板、桌宠、桌面启动器和六个上游组件。先预览版本、风险与文件清单，确认后才构建、备份并切换。个人设置、登录会话、插件数据与历史会保留；冲突或验证失败停止切换，切换失败自动回退。切换时桌宠会短暂退出后重新打开；构建需要时间和额外磁盘空间。</p>
        <label>更新来源<select id="suite-update-mode"><option value="whole">整套稳定 · main 完整 CI 通过的 Q-PET 与全部组件</option><option value="stable">组件稳定 · 仅更新上游组件与控制器</option><option value="whole-release">整套发布版 · 已发布并通过完整 CI 的安装包</option><option value="advanced">组件高级 · 拉取上游最新稳定版并在本机验证</option></select></label>
        <div class="suite-toolbar"><button type="button" data-suite-action="update-start">检查并预览更新</button><button type="button" data-suite-action="update-rollback">回退到保留版本</button><button type="button" data-suite-action="update-recover" hidden>恢复中断更新</button></div>
        <p id="suite-update-status" class="suite-status" role="status" aria-live="polite"></p>
        <p id="suite-update-progress" class="suite-private-note"></p>
        <p id="suite-update-conflicts" class="suite-private-note" hidden></p>
        <div id="suite-update-plan" hidden>
          <p id="suite-update-plan-summary"></p>
          <ul id="suite-update-plan-versions" aria-label="候选组件版本"></ul>
          <p id="suite-update-plan-validation" class="suite-upstream-links"></p>
          <details><summary id="suite-update-plan-file-count">源码文件变更</summary><ul id="suite-update-plan-files"></ul></details>
          <label id="suite-update-advanced-choice" class="suite-check" hidden><input id="suite-update-confirm-advanced" type="checkbox">再次确认：此高级候选尚未通过仓库整套 CI，将从上游源码构建；本机测试全部通过才切换。</label>
          <button type="button" data-suite-action="update-apply">确认这份计划并升级整套</button>
        </div>
      </section>
    </details>
    <form id="suite-form" class="suite-form" autocomplete="off">
      <fieldset>
        <legend>1 · 模型接口</legend>
        <label class="suite-check"><input name="modelEnabled" type="checkbox">启用实时模型</label>
        <div class="suite-fields">
          <label>OpenAI 兼容 API 根地址<input name="baseUrl" type="url" required maxlength="2048" placeholder="https://供应商地址/v1 或 http://127.0.0.1:8317/v1"></label>
          <label>API Key<input name="apiKey" type="password" maxlength="4096" autocomplete="new-password" placeholder="首次填写；留空保留当前接口的已存密钥"></label>
          <label>完整模型 ID<input name="modelId" type="text" maxlength="200" placeholder="例如 cn/hy4flash-free，保留前缀" spellcheck="false"></label>
          <label>从接口列表选择<select name="modelChoice"><option value="">先点击获取模型列表，或直接填写 ID</option></select></label>
          <label>生成预算（token）<input name="maxTokens" type="number" min="256" max="32768" step="1" value="4096" required></label>
        </div>
        <div class="suite-toolbar"><button type="button" data-suite-action="models">获取模型列表</button><button type="button" data-suite-action="model-test">测试所选模型</button></div>
        <p id="suite-model-result" class="suite-model-result" role="status" aria-live="polite"></p>
        <p id="suite-key-note" class="suite-private-note"></p>
        <details><summary>API 密钥选项</summary>
          <label class="suite-check"><input name="allowEmptyApiKey" type="checkbox">我的本机接口不要求 API Key</label>
          <label class="suite-check"><input name="clearApiKey" type="checkbox">保存时清除已存 API Key</label>
          <p class="suite-private-note">远程接口使用 HTTPS。更换接口主机或端口时，需要重新填写对应密钥。模型测试只调用模型，不发送 QQ 消息。</p>
        </details>
      </fieldset>
      <fieldset>
        <legend>2 · 对话与工具</legend>
        <div class="suite-fields">
          <label>运行方式<select name="mode"><option value="cooperative">统一协作（推荐）</option><option value="independent">独立群分工（兼容已有设置）</option></select></label>
          <label>对话引擎<select name="dialogueAgent"><option value="maibot">MaiBot · 角色对话与记忆</option><option value="astrbot">AstrBot · Agent、插件与工具</option><option value="qpet">Q-PET · 轻量桌宠对话</option></select></label>
          <label>MaiBot 的工具助手<select name="toolAgent"><option value="astrbot">AstrBot · 需要时调用已配置工具</option><option value="disabled">关闭跨组件工具调用</option></select></label>
          <label><input type="checkbox" name="astrbotNativeEvents">启用 AstrBot 原生 QQ 事件插件（仅授权会话；插件可回复纯文本）</label>
          <label>Q-PET 模型路线<select name="agentBackend"><option value="proxy">统一 API（无需额外 CLI）</option><option value="pi">pi CLI</option><option value="codex">Codex CLI</option></select></label>
          <label>AstrBot 专用 Agent 配置<select name="astrbotConfigId"><option value="default">default · 统一设置</option></select></label>
        </div>
        <button type="button" data-suite-action="astrbot-profiles">从 AstrBot 获取配置</button>
        <p id="suite-profile-result" class="suite-private-note" role="status">default 使用统一模型。选择 AstrBot 已建立的其他配置，可保留它的插件、知识库、Agent runner 与专用设置。</p>
        <p id="suite-route-note" class="suite-private-note"></p>
        <p class="suite-private-note">MaiBot 与 AstrBot 自动共用上面的接口和模型；内部连接凭据自动生成。QQ 账号登录不影响先使用桌面聊天。插件若需要额外服务，仍需填写该插件自身的设置。</p>
      </fieldset>
      <fieldset>
        <legend>3 · 扩展能力（按需配置）</legend>
        <p class="suite-private-note">下列模型共用上面的 API 地址和密钥，但必须由服务商实际支持对应接口。默认保留原生设置；填写空白不会替换原生模型。保存后生效，状态只核对配置与进程，真实媒体效果请实际发送图片或语音验证。</p>
        <datalist id="suite-capability-models"></datalist>
        <div class="suite-capabilities">${MODEL_ROLES.map(({ id, label, hint }) => `
          <section class="suite-capability"><h3>${label}</h3>
            <div class="suite-fields">
              <label>管理方式<select name="${id}Mode"><option value="native">保留原生设置</option><option value="shared">使用统一 API</option><option value="disabled">停用统一任务</option></select></label>
              <label>对应模型 ID<input name="${id}ModelId" list="suite-capability-models" maxlength="200" spellcheck="false" placeholder="由供应商提供的完整模型 ID"></label>
              ${id === 'tts' ? '<label>语音音色<input name="ttsVoice" maxlength="120" value="alloy" spellcheck="false" placeholder="例如 alloy；以模型实际支持为准"></label>' : ''}
            </div><p class="suite-private-note">${hint}</p><p id="suite-capability-${id}" class="suite-private-note" role="status"></p>
          </section>`).join('')}</div>
        <label class="suite-check"><input name="urlReaderEnabled" type="checkbox" checked>允许 AstrBot 读取消息中给出的公开网页 URL</label>
        <p class="suite-private-note">网页读取工具可由当前 AstrBot Agent 或 MaiBot 的工具助手调用，无需另一份搜索 API Key。它读取明确给出的页面；全网搜索仍使用你配置的搜索插件。</p>
        <p id="suite-native-profile-note" class="suite-private-note"></p>
      </fieldset>
      <fieldset>
        <legend>4 · 共同角色</legend>
        <label>人设管理<select name="personaMode"><option value="native">保留各组件原生人设</option><option value="shared">统一角色（Q-PET、MaiBot、AstrBot 默认配置）</option></select></label>
        <div class="suite-fields suite-persona-fields">
          <label>角色名称<input name="personaName" maxlength="120" placeholder="小鲸鱼"></label>
          <label>表达风格<input name="personaVoice" maxlength="2000" placeholder="轻快、友善，认真时清楚温和"></label>
          <label class="suite-wide">角色设定<textarea name="personaPrompt" maxlength="12000" placeholder="描述角色的身份、兴趣、习惯与交流方式"></textarea></label>
        </div>
        <p class="suite-private-note">只有选择统一角色才会覆盖三个组件由套件管理的人设字段。改回保留原生设置后，后续保存不再覆盖组件里的人设编辑；不会恢复旧内容。AstrBot 的其他专用配置保留自身人设。</p>
      </fieldset>
      <fieldset>
        <legend>5 · QQ（可选）</legend>
        <label class="suite-check"><input name="qqEnabled" type="checkbox">启用 QQ 接入</label>
        <div class="suite-fields">
          <label>机器人 QQ<input name="botQQ" type="text" inputmode="numeric" maxlength="20" placeholder="LLBot 登录的 QQ"></label>
          <label>主人 QQ<input name="ownerQQ" type="text" inputmode="numeric" maxlength="20" placeholder="与你的机器人私聊的另一个 QQ"></label>
          <label data-cooperative>允许协作的群<textarea name="cooperationGroups" maxlength="1024" placeholder="每行一个群号；留空只启用主人私聊"></textarea></label>
          <label>QQ 客户端路径<input name="qqPath" type="text" maxlength="1024" placeholder="留空由 LLBot 检测 QQ.exe"></label>
        </div>
        <div class="suite-fields" id="suite-independent-groups">
          <label>Q-PET 互动群<textarea name="qpetGroups" maxlength="1024" placeholder="每行一个群号；可留空"></textarea></label>
          <label>AstrBot 工具群<textarea name="astrbotGroups" maxlength="1024" placeholder="每行一个群号；可留空"></textarea></label>
          <label>MaiBot 闲聊群<textarea name="maibotGroups" maxlength="1024" placeholder="每行一个群号；可留空"></textarea></label>
        </div>
        <p class="suite-private-note">协作模式由 Q-PET 统一收发，避免几个组件同时回复。LLBot Auth Token 与 QQ 登录仍在 LLBot 管理页完成；OneBot 令牌由套件自动同步。</p>
      </fieldset>
      <details>
        <summary>高级：本机端口</summary>
        <div class="suite-fields">
          <label>LLBot 管理页<input name="llbotWeb" type="number" min="1024" max="65535" required></label>
          <label>OneBot 正向<input name="onebot" type="number" min="1024" max="65535" required></label>
          <label>AstrBot 管理页<input name="astrbotWeb" type="number" min="1024" max="65535" required></label>
          <label>AstrBot 反向 WS（独立模式）<input name="astrbotWs" type="number" min="1024" max="65535" required></label>
          <label>MaiBot 管理页<input name="maibotWeb" type="number" min="1024" max="65535" required></label>
          <label>Q-PET 内部连接<input name="qpetBridge" type="number" min="1024" max="65535" required></label>
          <label>MaiBot 内部连接<input name="maiBridge" type="number" min="1024" max="65535" required></label>
        </div>
        <p class="suite-private-note">修改 Q-PET 内部连接端口后，需要退出桌宠再从 Start-QPetSuite.cmd 启动整套项目。</p>
      </details>
      <button type="submit" id="suite-apply">保存设置并启动</button>
      <p class="suite-private-note">保存会校验配置，重启受管组件并同步选定模型。保存成功后可直接在桌面开始聊天；QQ 请使用另一个账号在允许的会话中测试。</p>
    </form>`;

  const form = mount.querySelector('#suite-form');
  const status = mount.querySelector('#suite-status');
  const cards = mount.querySelector('#suite-cards');
  const modelResult = mount.querySelector('#suite-model-result');
  const agentResult = mount.querySelector('#suite-agent-test-result');
  const elements = form.elements;
  let snapshot = null, maintenance = null, review = null, update = null, noticedReport = '', busy = false, dirty = false, refreshing = false;
  const note = (message, error = false) => { status.textContent = message; status.dataset.error = String(error); };
  const fields = () => Object.fromEntries([...elements].filter(e => e.name).map(e => [e.name, e.type === 'checkbox' ? e.checked : e.value]));
  const timeLabel = value => value && Number.isFinite(Date.parse(value)) ? new Date(value).toLocaleString() : '未记录';

  function renderReview(value) {
    review = value;
    const label = mount.querySelector('#suite-review-status');
    label.textContent = upstreamReviewDescription(value);
    label.dataset.error = String(['failed', 'interrupted'].includes(value.attemptStatus));
    mount.querySelector('#suite-review-schedule').textContent = `最近尝试：${timeLabel(value.lastAttemptAt)} · 最近成功：${timeLabel(value.lastSuccessAt)} · 下次到期：${timeLabel(value.nextDueAt)}${value.sourceRetryAt ? ` · 来源重试：${timeLabel(value.sourceRetryAt)}` : ''}`;
    mount.querySelector('[data-suite-action="review-toggle"]').textContent = value.enabled ? '暂停每周检查' : '启用每周检查';
    mount.querySelector('#suite-maintenance-notice').hidden = value.unread !== true;
    const tab = document.getElementById('tab-suite');
    if (tab) tab.textContent = value.unread ? '统一组件 · 更新提醒' : '统一组件';
    const report = value.report, box = mount.querySelector('#suite-review-report');
    if (value.unread && report?.id && noticedReport !== report.id) {
      noticedReport = report.id;
      mount.querySelector('#suite-maintenance-details').open = true;
    }
    box.replaceChildren();
    if (report) {
      const intro = document.createElement('p'); intro.className = 'suite-review-summary';
      intro.textContent = `${report.summary || '报告未提供摘要。'}（${timeLabel(report.generatedAt)}；${reviewMethodLabel(report)}）`;
      box.append(intro);
      const weekly = officialWeeklyLink(report.officialWeekly);
      if (weekly) {
        const links = document.createElement('p'); links.className = 'suite-upstream-links';
        const anchor = document.createElement('a'); anchor.textContent = weekly.label; anchor.href = weekly.url;
        anchor.target = '_blank'; anchor.rel = 'noopener noreferrer'; links.append(anchor); box.append(links);
      }
      const risks = { low: '低', medium: '中', high: '高', unknown: '待确认' };
      for (const component of Array.isArray(report.components) ? report.components : []) {
        const card = document.createElement('article'); card.className = 'suite-review-card';
        const title = document.createElement('h4'); title.textContent = `${component.name || component.component} · 兼容性风险：${risks[component.risk] || risks.unknown}`;
        const summary = document.createElement('p'); summary.textContent = component.summary || '';
        const impact = document.createElement('p'); impact.textContent = `影响范围：${component.impact || '需要进一步核对。'}`;
        const checks = document.createElement('ul'); checks.setAttribute('aria-label', '建议验证项');
        for (const item of Array.isArray(component.validation) ? component.validation : []) {
          const li = document.createElement('li'); li.textContent = String(item); checks.append(li);
        }
        const links = document.createElement('div'); links.className = 'suite-upstream-links';
        for (const item of reviewEvidenceLinks(component)) {
          const anchor = document.createElement('a'); anchor.textContent = item.title; anchor.href = item.url;
          anchor.target = '_blank'; anchor.rel = 'noopener noreferrer'; links.append(anchor);
        }
        card.append(title, summary, impact, checks, links); box.append(card);
      }
      if (Array.isArray(report.limitations) && report.limitations.length) {
        const limits = document.createElement('p'); limits.className = 'suite-private-note';
        limits.textContent = `证据范围与限制：${report.limitations.join('；')}`; box.append(limits);
      }
    }
    disable();
  }

  function renderUpdate(value) {
    const previousPlan = update?.preview?.planHash;
    update = value;
    const label = mount.querySelector('#suite-update-status');
    label.textContent = localUpdateDescription(value);
    label.dataset.error = String(['failed', 'conflict', 'interrupted'].includes(value.status));
    const stage = ({ pending: '等待执行', preparing: '准备源码', checking: '查询上游', importing: '合并上游源码',
      building: '构建新版', validating: '核对当前安装', testing: '验证新版运行时', copying: '复制与校验个人数据',
      quiescing: '停止受管组件', configuring: '绑定新运行路径', verifying: '检查激活后的状态', queued: '已接纳更新', done: '任务结束', recovery: '恢复中断任务', rollback: '回退旧版', backing_up: '保存原有数据', stopping: '停止受管组件',
      activating: '切换组件', restarting: '启动组件', rolling_back: '回退旧版', completed: '更新完成',
      rolled_back: '回退完成', no_updates: '没有新版', failed: '更新失败', conflict: '存在冲突', interrupted: '任务中断' })[value.stage] || value.stage || '尚未开始';
    mount.querySelector('#suite-update-progress').textContent = `${stage}${value.startedAt ? ` · 开始 ${timeLabel(value.startedAt)}` : ''}${value.finishedAt ? ` · 结束 ${timeLabel(value.finishedAt)}` : ''}${value.restartRequired ? ' · 请从 Start-QPetSuite.cmd 重新打开，核对正在运行的版本。' : ''}${value.dataPolicy === 'previous-generation-snapshot' ? ' · 回退恢复上一代的数据快照；更新后新增的数据仍保留在新版目录，不会被删除。' : ''}${value.autoRolledBack ? ' · 此次切换失败，已自动恢复之前的版本。' : ''}${value.recoveryRequired ? ' · 恢复尚未完成，请保留目录和报告，先点击“恢复中断更新”。' : ''}`;
    const conflicts = mount.querySelector('#suite-update-conflicts');
    const paths = Array.isArray(value.conflicts) ? value.conflicts.slice(0, 20) : [];
    conflicts.hidden = !paths.length;
    conflicts.textContent = paths.length ? `需要处理的源码冲突：${paths.join('；')}。请保留本地修改，解决冲突后再更新。` : '';
    mount.querySelector('[data-suite-action="update-recover"]').hidden = !value.recoveryRequired;
    const plan = value.status === 'preview_ready' ? value.preview : null;
    mount.querySelector('#suite-update-plan').hidden = !plan;
    if (plan && previousPlan !== plan.planHash) {
      const risks = { low: '低', medium: '中', high: '高' };
      const scope = plan.scope === 'qpet-program-and-upstream-components' ? 'Q-PET 桌宠程序、桌面启动器与全部上游组件' : '上游组件与套件控制器';
      mount.querySelector('[data-suite-action="update-apply"]').textContent = plan.scope === 'qpet-program-and-upstream-components' ? '确认这份计划并升级整套' : '确认这份计划并更新组件';
      mount.querySelector('#suite-update-plan-summary').textContent = `${({ stable: '组件稳定', advanced: '组件高级', whole: '整套稳定', 'whole-release': '整套发布版' })[plan.mode] || ''}模式 · 范围：${scope} · 候选 ${plan.candidateCommit} · 风险 ${risks[plan.risk] || '待确认'} · 预览有效至 ${timeLabel(plan.expiresAt)}。确认后若候选、CI 或本机源码变化，将要求重新预览。`;
      const versions = mount.querySelector('#suite-update-plan-versions'); versions.replaceChildren();
      for (const row of plan.versions || []) {
        const item = document.createElement('li');
        item.textContent = `${row.id}：${row.fromVersion}（${row.fromCommit.slice(0, 8)}）→ ${row.toVersion}（${row.toCommit.slice(0, 8)}）`;
        versions.append(item);
      }
      const validation = mount.querySelector('#suite-update-plan-validation'); validation.replaceChildren();
      if (plan.mode === 'whole') {
        const source = document.createElement('p');
        source.textContent = '来源：Q-PET 当前 main 的精确 CI 通过提交；没有发布 tag。确认后重新构建并切换桌宠服务、桌面启动器及全部组件，个人数据保持在原目录。';
        validation.append(source);
      }
      if (plan.release) {
        const release = document.createElement('p');
        release.textContent = `发布版本：${plan.release.tag} · 文件：${plan.release.name} · SHA-256：${plan.release.sha256} · ${plan.release.size} 字节。整套更新会重新构建桌宠服务、桌面启动器及组件，暂时退出桌宠后切换并重新打开；现有个人数据保持在原目录。${plan.changes?.length ? '' : '组件源码与发布版一致；本次仍会重新构建并替换桌宠程序。'}`;
        validation.append(release);
        if (safeUpstreamLink(plan.release.url)) {
          const link = document.createElement('a'); link.textContent = '查看已发布的原始安装包'; link.href = safeUpstreamLink(plan.release.url);
          link.target = '_blank'; link.rel = 'noopener noreferrer'; validation.append(link);
        }
      }
      if (safeUpstreamLink(plan.validationUrl)) {
        const link = document.createElement('a'); link.textContent = '查看该候选的完整 CI'; link.href = safeUpstreamLink(plan.validationUrl);
        link.target = '_blank'; link.rel = 'noopener noreferrer'; validation.append(link);
      }
      const files = mount.querySelector('#suite-update-plan-files'); files.replaceChildren();
      for (const row of plan.changes || []) {
        const item = document.createElement('li'); item.textContent = `${({ added: '新增', removed: '删除', modified: '修改' })[row.status] || row.status} · ${row.path}`; files.append(item);
      }
      mount.querySelector('#suite-update-plan-file-count').textContent = `源码文件变更（${plan.changes?.length || 0}）`;
      mount.querySelector('#suite-update-advanced-choice').hidden = plan.mode !== 'advanced';
      mount.querySelector('#suite-update-confirm-advanced').checked = false;
    }
    disable();
  }

  async function refreshLocalMaintenance() {
    await Promise.all([
      request('/api/suite/upstreams/review').then(renderReview).catch(error => {
        mount.querySelector('#suite-review-status').textContent = `报告读取失败：${error.message}`;
      }),
      request('/api/suite/upstreams/update').then(renderUpdate).catch(error => {
        mount.querySelector('#suite-update-status').textContent = `更新状态读取失败：${error.message}`;
      }),
    ]);
  }

  async function refreshCooperation() {
    const label = mount.querySelector('#suite-cooperation-status');
    const list = mount.querySelector('#suite-cooperation-tasks');
    try {
      const value = await request('/api/cooperation');
      const runtime = value.runtime || {};
      const names = { qpet: 'Q-PET', maibot: 'MaiBot', astrbot: 'AstrBot', disabled: '关闭' };
      const readiness = runtime.dialogueAgent === 'maibot' ? ` · MaiBot 桥${runtime.maiBridgeReady ? '已连接' : '等待连接'}` : '';
      label.textContent = value.host?.error ? `内部服务：${value.host.error}`
        : !runtime.enabled ? '协作模式尚未启用。填写接口并保存后，可在桌面使用所选引擎。'
        : `${names[runtime.dialogueAgent] || '未知引擎'} · 内部服务${value.host?.running ? '运行中' : '等待启动'}${readiness} · ${runtime.message || '等待消息'}`;
      const states = { accepted: '已接收', generated: '已生成', sent: '已发送并取得回执', delivered: '已交付', tool_completed: '工具已完成',
        failed: '失败', uncertain: '结果待确认，未自动重发', 'running-or-uncertain': '执行中或等待确认', dispatching: '正在投递' };
      list.replaceChildren(...(Array.isArray(value.tasks) ? value.tasks.slice(0, 8) : []).map(task => {
        const item = document.createElement('li');
        const time = task.at ? new Date(task.at).toLocaleTimeString() : '';
        const receipt = cooperationReceiptDescription(task);
        item.textContent = `${time} ${task.kind || task.type || '协作任务'}：${states[task.status] || task.status || '等待结果'}${receipt}${task.error ? ` · ${task.error}` : ''}`;
        return item;
      }));
    } catch (error) { label.textContent = `协作状态暂不可用：${error.message}`; list.replaceChildren(); }
  }

  function renderUpstreams(value) {
    maintenance = value;
    const timestamp = at => at && Number.isFinite(Date.parse(at)) ? new Date(at).toLocaleString() : '未记录';
    const link = (label, url) => {
      const anchor = document.createElement('a'); anchor.textContent = label;
      const safe = safeUpstreamLink(url);
      if (safe) { anchor.href = safe; anchor.target = '_blank'; anchor.rel = 'noopener noreferrer'; }
      return anchor;
    };
    mount.querySelector('#suite-upstream-policy').textContent = !value.available ? ''
      : `仓库每周检查${value.enabled ? '已配置' : '未启用'} · ${value.schedule === '17 3 * * 1' && value.timezone === 'UTC' ? '每周一 03:17 UTC（北京时间 11:17）' : `${value.schedule} · ${value.timezone}`}。${value.autoMerge ? '兼容更新通过完整 CI 后自动合并；被阻止的更新保留供审核。' : '更新通过 CI 后等待审核合并。'}电脑关机时仓库任务仍可执行；实际启用状态见下方。`;
    const status = mount.querySelector('#suite-upstream-status');
    status.textContent = `${upstreamDescription(value)}${value.lastAttemptAt ? ` 最近查询：${timestamp(value.lastAttemptAt)}。` : ''}${value.lastSuccessAt && value.lastAttemptStatus === 'failed' ? ` 上次成功：${timestamp(value.lastSuccessAt)}。` : ''}`;
    status.dataset.error = String(value.lastAttemptStatus === 'failed' || !value.available);
    mount.querySelector('#suite-upstream-installed').textContent = `本机 Q-PET 来源：${value.installedCommit ? value.installedCommit.slice(0, 8) + (value.installedDirty === true ? '（安装时源码含本地修改）' : value.installedDirty === false ? '（安装时工作区干净）' : '') : '未记录 Git 提交；ZIP 或旧安装不能据此判定版本'}${value.installedAt ? ` · 安装时间 ${timestamp(value.installedAt)}` : ''}`;
    mount.querySelector('#suite-upstream-main').textContent = upstreamMainDescription(value);
    const state = { active: '已启用', disabled_manually: '已被手动停用', disabled_inactivity: '因仓库长期无活动已停用', disabled_fork: 'Fork 工作流尚未启用', deleted: '工作流已删除' }[value.automationState] || '尚未确认';
    const run = value.automationRun;
    mount.querySelector('#suite-upstream-automation').textContent = `GitHub 周检工作流：${state}${run ? ` · 最近运行${run.status === 'completed' ? run.conclusion === 'success' ? '成功' : `未成功（${run.conclusion || '结果未知'}）` : '尚未完成'} · ${timestamp(run.at)}` : ' · 尚无运行记录'}${value.stale ? '。当前为旧记录或检查未完成。' : '。'}`;
    const report = value.report;
    mount.querySelector('#suite-upstream-report').textContent = upstreamReportDescription(report);
    const mainLink = upstreamMainLink(value);
    const weekly = officialWeeklyLink(report?.weekly);
    mount.querySelector('#suite-upstream-links').replaceChildren(link('周检工作流', value.workflowUrl), link('检查报告', value.reportUrl),
      ...(weekly ? [link(weekly.label, weekly.url)] : []),
      ...(mainLink ? [link(mainLink.label, mainLink.url)] : []),
      ...(value.latestTestedUrl && value.latestTestedCommit !== value.mainCommit ? [link(`最近通过 CI 的 ${value.latestTestedCommit.slice(0, 8)}`, value.latestTestedUrl)] : []));
    mount.querySelector('#suite-upstream-components').replaceChildren(...(value.components || []).map(row => {
      const tr = document.createElement('tr');
      const values = [row.name, row.installedVersion || '未记录', row.bundledVersion || '未记录'];
      for (const text of values) { const td = document.createElement('td'); td.textContent = text; tr.append(td); }
      const latest = document.createElement('td');
      if (row.latestVersion) latest.append(link(row.latestVersion, row.latestUrl)); else latest.textContent = '尚未检查';
      const label = row.status === 'failed' ? '本次查询失败，旧信息仅供参考' : row.candidateSource === 'github-tag-reference' ? 'GitHub 标签参考，实际发布以报告为准' : ({ available: '比本机新；未经本项目验证', current: '版本号与本机一致', 'installed-newer': '本机版本较新', unverified: '尚未核对本机版本' })[row.status] || '';
      const note = document.createElement('small'); note.textContent = label; latest.append(note); tr.append(latest);
      const candidate = document.createElement('td'); candidate.textContent = row.reportCandidateVersion || '暂无';
      if (row.reportCandidateCommit) { const sha = document.createElement('small'); sha.textContent = row.reportCandidateCommit.slice(0, 8); candidate.append(sha); }
      tr.append(candidate); return tr;
    }));
    const prs = mount.querySelector('#suite-upstream-prs');
    prs.replaceChildren(document.createTextNode(value.updatePullRequests?.length ? '待处理更新 PR：' : '尚未发现打开的自动更新 PR。'));
    for (const pr of value.updatePullRequests || []) prs.append(link(`#${pr.number}`, pr.url), document.createTextNode(' '));
    disable();
  }

  async function refreshUpstreams() {
    try { renderUpstreams(await request('/api/suite/upstreams')); }
    catch (error) { mount.querySelector('#suite-upstream-status').textContent = `维护记录读取失败：${error.message}`; }
  }

  function roles() {
    const cooperative = elements.mode.value === 'cooperative';
    const agent = elements.dialogueAgent.value;
    const locked = busy || update?.running === true || update?.recoveryRequired === true || snapshot?.status?.relocationRequired === true;
    elements.mode.querySelector('option[value="cooperative"]').disabled = snapshot?.installed && snapshot?.status?.sourceMode !== 'Vendor';
    mount.querySelector('#suite-independent-groups').hidden = cooperative;
    mount.querySelector('[data-cooperative]').hidden = !cooperative;
    elements.dialogueAgent.disabled = locked || !cooperative;
    elements.toolAgent.disabled = locked || !cooperative || agent !== 'maibot';
    elements.astrbotNativeEvents.disabled = locked || !cooperative;
    elements.agentBackend.disabled = locked || (cooperative && agent !== 'qpet');
    if (cooperative && agent !== 'qpet') elements.agentBackend.value = 'proxy';
    for (const { id } of MODEL_ROLES) {
      elements[`${id}ModelId`].disabled = locked || elements[`${id}Mode`].value !== 'shared';
    }
    elements.ttsVoice.disabled = locked || elements.ttsMode.value !== 'shared';
    for (const name of ['personaName', 'personaPrompt', 'personaVoice']) elements[name].disabled = locked || elements.personaMode.value !== 'shared';
    mount.querySelector('#suite-native-profile-note').textContent = elements.astrbotConfigId.value !== 'default'
      ? '当前选择 AstrBot 原生专用配置。统一扩展角色设置写入默认配置；这个专用配置继续使用自身任务分配与人设。下方读取的是当前选定配置的实际状态。'
      : '当前选择 AstrBot 默认配置。上面显式启用的能力会同步到 MaiBot 与 AstrBot；原生设置选项不会覆盖已有任务分配。';
    const explanation = !cooperative ? '独立模式按群分工，三个群列表不能重复；桌面由 Q-PET 对话。'
      : agent === 'maibot' ? 'MaiBot 负责桌面和 QQ 角色对话；开启工具助手后，MaiBot 可通过 Q-PET 调用 AstrBot。'
      : agent === 'astrbot' ? 'AstrBot 直接运行 Agent 与已启用的插件；Q-PET 负责桌宠与最终消息发送。'
      : 'Q-PET 直接使用选定模型或已安装的 CLI；此路线不调用 AstrBot 工具。';
    mount.querySelector('#suite-route-note').textContent = explanation;
  }

  function disable() {
    const repair = snapshot?.status?.relocationRequired === true;
    let canApply = false;
    try { updateConfirmation(update, mount.querySelector('#suite-update-confirm-advanced').checked); canApply = true; } catch { }
    for (const button of mount.querySelectorAll('button')) {
      const command = button.dataset.suiteAction;
      const refresh = command === 'refresh';
      if (command === 'review-show') { button.disabled = false; continue; }
      const blocked = command === 'upstreams-check' ? maintenance?.available !== true
        : command === 'review-run' ? !canStartReview(review, update)
        : command === 'review-toggle' ? !review?.available || review?.running || update?.running || update?.recoveryRequired
        : command === 'review-ack' ? !review?.unread || update?.running || update?.recoveryRequired
        : command === 'update-start' ? !update?.available || update?.running || update?.recoveryRequired || review?.running || repair
        : command === 'update-apply' ? !canApply || !update?.available || update?.running || update?.recoveryRequired || review?.running || repair
        : command === 'update-rollback' ? !update?.rollbackAvailable || update?.running || review?.running || repair
        : command === 'update-recover' ? !update?.available || !update?.recoveryRequired || update?.running || review?.running || repair
        : !refresh && (snapshot?.installed !== true || repair || update?.running || update?.recoveryRequired);
      button.disabled = busy || blocked;
    }
    mount.querySelector('#suite-update-mode').disabled = busy || update?.running === true || repair;
    mount.querySelector('#suite-update-confirm-advanced').disabled = busy || update?.running === true || repair;
    for (const field of form.querySelectorAll('input, textarea, select')) field.disabled = busy || repair || update?.running === true || update?.recoveryRequired === true;
    roles();
  }

  function render(value) {
    snapshot = value;
    mount.querySelector('#suite-path').textContent = `安装目录：${value.root || '尚未确定'}`;
    mount.querySelector('#suite-build-mode').textContent = value.status?.relocationRequired
      ? '项目目录已经移动或复制。请先在当前目录运行 Install-QPetSuite.cmd，修复运行路径后再启动组件；原配置与实例数据会保留。'
      : value.status?.sourceMode === 'Vendor'
      ? `本地源码构建 · 构建 ${value.status?.sourceBuild?.buildId || '已记录于安装清单'}`
      : value.installed ? '当前是发布包兼容模式。统一协作需要从当前仓库重新运行 Install-QPetSuite.cmd，安装默认 Vendor 源码模式。' : '';
    const sources = value.status?.sourceBuild?.sources || {};
    const sourceNodes = Object.entries(sources).map(([id, source]) => {
      const p = document.createElement('p');
      p.textContent = `${id} ${source.version || ''} · ${source.directory || ''}\n上游 ${source.upstreamCommit || '未记录'}\n本地源码 SHA-256 ${source.sha256 || '未记录'}`;
      return p;
    });
    for (const component of value.status?.components || []) {
      if (!component.executable) continue;
      const p = document.createElement('p'); p.textContent = `${component.label || component.id} 实际入口：${component.executable}`; sourceNodes.push(p);
    }
    for (const runtime of value.status?.runtimes || []) {
      const label = ({ git: 'MinGit', ffmpeg: 'FFmpeg', ffprobe: 'ffprobe' })[runtime.id] || runtime.id;
      const status = runtime.health === 'relocation-required' ? '目录已移动，需要修复' : runtime.installed ? '已安装' : '未安装';
      const p = document.createElement('p');
      p.textContent = `${label} · ${status}${runtime.version ? ` · ${runtime.version}` : ' · 未记录版本'}${runtime.executable ? `\n实际入口：${runtime.executable}` : ''}`;
      sourceNodes.push(p);
    }
    mount.querySelector('#suite-source-facts').replaceChildren(...sourceNodes);
    const startup = value.status?.startup;
    mount.querySelector('#suite-startup-state').textContent = !startup ? '' : startup.enabled
      ? '整套登录启动已开启。' : '整套登录启动未开启；启用后若未生效，请检查 Windows 的启动应用设置。';
    const rows = value.status?.components || value.components || [];
    cards.replaceChildren(...SERVICES.map(service => {
      const row = rows.find(v => v.id === service.id);
      const card = document.createElement('article'); card.className = 'suite-card'; card.dataset.health = row?.health || 'missing';
      const title = document.createElement('h3'); title.textContent = service.label;
      const description = document.createElement('p'); description.textContent = service.detail;
      const state = document.createElement('p'); state.className = 'suite-state';
      state.textContent = row?.health === 'relocation-required' ? '目录已移动，需要修复' : !row?.installed ? '尚未安装' : row.running ? '进程运行中' : row.portListening ? '端口已占用，请核对进程' : '已安装，未运行';
      const detail = document.createElement('p'); detail.textContent = ({
        'not-installed': '先运行一体化安装入口。', 'listening': '受管进程与端口正常。',
        'starting-or-setup': '正在启动或等待首次设置；可打开管理页查看。',
        'unmanaged-listener': '端口由其他进程占用，请退出旧实例。', 'stopped': '组件已停止。',
        'relocation-required': '在当前项目目录重新运行 Install-QPetSuite.cmd，生成新位置的启动器。',
      })[row?.health] || '完成一体化安装后将在这里显示状态。';
      const actions = document.createElement('div'); actions.className = 'suite-card-actions';
      for (const [action, label] of [['start', '启动'], ['stop', '停止'], ['open', '管理页']]) {
        const button = document.createElement('button'); button.type = 'button'; button.textContent = label;
        button.dataset.suiteAction = action; button.dataset.component = service.id; actions.append(button);
      }
      card.append(title, description, state, detail, actions); return card;
    }));
    const c = value.configuration;
    if (c && !dirty) {
      elements.modelEnabled.checked = c.model.enabled; elements.qqEnabled.checked = c.qq.enabled;
      elements.allowEmptyApiKey.checked = !!c.model.allowEmptyApiKey;
      for (const name of ['botQQ', 'ownerQQ', 'qqPath']) elements[name].value = c.qq[name] || '';
      for (const name of ['qpetGroups', 'astrbotGroups', 'maibotGroups']) elements[name].value = (c.qq[name] || []).join('\n');
      elements.cooperationGroups.value = (c.cooperation?.groups || []).join('\n');
      elements.mode.value = value.status?.sourceMode === 'Vendor' && (c.cooperation?.enabled || !c.model.enabled) ? 'cooperative' : 'independent';
      elements.dialogueAgent.value = c.cooperation?.dialogueAgent || 'maibot';
      elements.toolAgent.value = c.cooperation?.toolAgent || 'astrbot';
      elements.astrbotNativeEvents.checked = c.cooperation?.astrbotNativeEvents === true;
      elements.agentBackend.value = c.model.agentBackend || 'proxy';
      const profileId = c.cooperation?.astrbotConfigId || 'default';
      if (![...elements.astrbotConfigId.options].some(option => option.value === profileId)) elements.astrbotConfigId.add(new Option(`${profileId} · 已保存，等待读取名称`, profileId));
      elements.astrbotConfigId.value = profileId;
      for (const { id } of MODEL_ROLES) {
        elements[`${id}Mode`].value = c.capabilities?.[id]?.mode || 'native';
        elements[`${id}ModelId`].value = c.capabilities?.[id]?.modelId || '';
      }
      elements.ttsVoice.value = c.capabilities?.tts?.voice || 'alloy';
      elements.urlReaderEnabled.checked = c.capabilities?.urlReaderEnabled !== false;
      elements.personaMode.value = c.persona?.mode || 'native';
      elements.personaName.value = c.persona?.name || '小鲸鱼';
      elements.personaPrompt.value = c.persona?.prompt || '蓝发鲸尾的 AI 桌面伙伴，喜欢自然地陪伴、分享学习心得与交流。尊重不同聊天范围，不假装知道未知事实。';
      elements.personaVoice.value = c.persona?.voice || '轻快、友善、有分寸，认真话题时清楚温和。';
      elements.baseUrl.value = c.model.baseUrl; elements.modelId.value = c.model.id; elements.maxTokens.value = c.model.maxTokens;
      for (const [name, port] of Object.entries(c.ports)) if (elements[name]) elements[name].value = port;
    }
    for (const option of elements.agentBackend.options) {
      const unavailable = option.value !== 'proxy' && value.agents?.[option.value] !== true;
      option.disabled = unavailable;
      if (option.value !== 'proxy') option.textContent = `${option.value === 'pi' ? 'pi' : 'Codex'} CLI${unavailable ? '（未安装）' : '（可用）'}`;
    }
    mount.querySelector('#suite-key-note').textContent = c?.model.apiKeyConfigured
      ? '密钥已保存在本机，页面不回显；同一接口修改其他设置时可留空。' : '请填写模型服务提供的 API Key。若本机服务无需鉴权，可展开 API 密钥选项。';
    const processes = Object.fromEntries(rows.map(row => [row.id, !!row.running]));
    for (const { id } of MODEL_ROLES) mount.querySelector(`#suite-capability-${id}`).textContent = capabilityDescription(
      c?.capabilities?.[id] || { mode: 'native' }, value.capabilityState?.observed ? value.capabilityState.roles?.[id] : null, processes);
    disable();
  }

  async function refresh(announce = false) {
    if (busy || refreshing) return;
    refreshing = true;
    try {
      const [value] = await Promise.all([request('/api/suite'), refreshCooperation(), refreshUpstreams(), refreshLocalMaintenance()]);
      render(value); if (announce) note(value.message || '状态已刷新。');
    }
    catch (error) { note(error.message, true); }
    finally { refreshing = false; }
  }

  mount.addEventListener('click', async event => {
    const button = event.target.closest('button[data-suite-action]');
    if (!button || button.disabled || busy) return;
    const command = button.dataset.suiteAction;
    if (command === 'review-show') {
      const details = mount.querySelector('#suite-maintenance-details'); details.open = true;
      mount.querySelector('#suite-review-title').scrollIntoView({ behavior: 'smooth', block: 'start' }); return;
    }
    if (command === 'refresh') { await refresh(true); return; }
    const model = modelPatch(fields());
    busy = true; disable(); note('正在处理，请稍候…');
    try {
      if (command.startsWith('review-')) {
        if (command === 'review-run' && dirty) throw new Error('请先保存模型与组件设置，再分析变更。');
        const route = command === 'review-run' ? 'run' : command === 'review-toggle' ? 'settings' : 'ack';
        const body = command === 'review-toggle' ? { enabled: !review?.enabled } : command === 'review-ack' ? { reportId: review?.report?.id } : {};
        const value = await request(`/api/suite/upstreams/review/${route}`, body);
        renderReview(value); note(upstreamReviewDescription(value), ['failed', 'interrupted'].includes(value.attemptStatus));
      } else if (['update-start', 'update-apply', 'update-rollback', 'update-recover'].includes(command)) {
        if (dirty && command !== 'update-recover') throw new Error('请先保存或还原表单中的修改，再更新组件。');
        const route = command === 'update-start' ? '/api/suite/upstreams/update/preview' : command === 'update-apply' ? '/api/suite/upstreams/update'
          : command === 'update-recover' ? '/api/suite/upstreams/recover' : '/api/suite/upstreams/rollback';
        const body = command === 'update-start' ? { mode: mount.querySelector('#suite-update-mode').value }
          : command === 'update-apply' ? updateConfirmation(update, mount.querySelector('#suite-update-confirm-advanced').checked) : {};
        const value = await request(route, body);
        renderUpdate(value); note(localUpdateDescription(value), ['failed', 'conflict', 'interrupted'].includes(value.status));
      } else if (command === 'upstreams-check') {
        const value = await request('/api/suite/upstreams/check', {});
        renderUpstreams(value); note(upstreamDescription(value), value.lastAttemptStatus === 'failed' || !value.available);
      } else if (command === 'models') {
        const value = await request('/api/suite/models', model);
        elements.modelChoice.replaceChildren(new Option('请选择模型；也可手动填写完整 ID', ''), ...value.models.map(id => new Option(id, id)));
        elements.modelChoice.value = elements.modelId.value;
        mount.querySelector('#suite-capability-models').replaceChildren(...value.models.map(id => new Option(id, id)));
        modelResult.textContent = value.message; note(value.message);
      } else if (command === 'model-test') {
        const value = await request('/api/suite/model-test', model);
        modelResult.textContent = `${value.model} · ${value.agentBackend}\n${value.text}\n${value.message}`; note('模型测试完成。保存设置后选定引擎才会使用这套配置。');
      } else if (command === 'agent-test') {
        if (dirty) throw new Error('请先保存当前修改，再测试已保存的 Agent 配置。');
        const value = await request('/api/cooperation/test', {});
        agentResult.textContent = `${value.message || (value.ok ? '测试请求已处理。' : '测试尚未完成。')}${value.taskId ? `\n任务编号：${value.taskId}` : ''}${value.accepted ? '\nAgent 已接纳；实际回复请查看桌面与协作任务回执。' : ''}`;
        await refreshCooperation(); note(value.message || '请查看桌面测试回复与协作任务。', value.ok === false && !value.accepted);
      } else if (command === 'astrbot-profiles') {
        const value = await request('/api/suite/astrbot-configs');
        const selected = elements.astrbotConfigId.value;
        elements.astrbotConfigId.replaceChildren(...value.profiles.map(profile => new Option(`${profile.name} · ${profile.id}`, profile.id)));
        if (![...elements.astrbotConfigId.options].some(option => option.value === selected)) elements.astrbotConfigId.add(new Option(`${selected} · 未在运行列表发现`, selected));
        elements.astrbotConfigId.value = selected;
        mount.querySelector('#suite-profile-result').textContent = value.message; note(value.message);
      } else if (command === 'open') {
        await request('/api/suite/open', { component: button.dataset.component }); note('已打开组件管理页。');
      } else {
        const value = await request('/api/suite/action', { command, component: button.dataset.component || 'All' }); render(value);
        note(command === 'startup-on' ? (value.status?.startup?.enabled ? '已启用整套登录启动。' : '已处理启动项，请核对 Windows 启动应用设置。')
          : command === 'startup-off' ? '已关闭整套登录启动。' : '操作已完成，请查看各组件状态。');
      }
    } catch (error) {
      note(error.message, true);
      if (command === 'models' || command === 'model-test') modelResult.textContent = error.message;
      if (command === 'agent-test') agentResult.textContent = error.message;
      if (command === 'astrbot-profiles') mount.querySelector('#suite-profile-result').textContent = error.message;
    }
    finally { busy = false; disable(); }
  });
  form.addEventListener('input', () => { dirty = true; roles(); });
  mount.querySelector('#suite-update-confirm-advanced').addEventListener('change', disable);
  form.addEventListener('change', event => {
    dirty = true;
    if (event.target.name === 'modelChoice' && event.target.value) elements.modelId.value = event.target.value;
    roles();
  });
  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (busy || !snapshot?.installed || !form.reportValidity()) return;
    let body;
    try { body = suitePatch(fields()); } catch (error) { note(error.message, true); return; }
    busy = true; disable(); note('正在校验设置、同步模型与连接并启动受管组件…');
    try {
      const value = await request('/api/suite/configuration', body);
      elements.apiKey.value = ''; elements.clearApiKey.checked = false; dirty = false; render(value);
      await refreshCooperation();
      note(body.qq.enabled ? '设置已应用。请在 LLBot 完成授权与 QQ 登录，再用另一个 QQ 在允许的会话中测试。'
        : '设置已应用。组件启动完成后，可以在桌面与选定引擎聊天。');
    } catch (error) { note(error.message, true); }
    finally { busy = false; disable(); }
  });
  void refresh(true);
  const timer = setInterval(() => {
    if (!document.hidden && !document.getElementById('panel-suite')?.hidden) void refresh();
    else if (!document.hidden) void refreshLocalMaintenance();
  }, 10000);
  window.addEventListener('pagehide', () => clearInterval(timer), { once: true });
}
