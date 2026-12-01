import test from 'node:test';
import assert from 'node:assert/strict';
import { parseGroups, validateGroupOwnership, modelPatch, suitePatch, capabilityPatch, personaPatch, capabilityDescription,
  upstreamDescription, upstreamMainDescription, upstreamMainLink, safeUpstreamLink, cooperationReceiptDescription, upstreamStageDescription,
  upstreamReviewDescription, upstreamReportDescription, localUpdateDescription, reviewEvidenceLinks, canStartReview, reviewMethodLabel, updateConfirmation, officialWeeklyLink } from '../www/suite.mjs';
import { socialSettingsPatch } from '../www/social.mjs';
import { maintenanceBubble, claimMaintenanceBubble } from '../www/maintenance-notice.mjs';

test('official weekly archives use only computed immutable project links', () => {
  const reportCommit = 'f'.repeat(40), week = '2026-W49';
  const url = `https://github.com/48ytw4q7zg-sudo/Q-PET/blob/${reportCommit}/docs/upstream-reports/${week}.md`;
  const value = { schemaVersion: 1, modelAssisted: false, reportCommit, week, url };
  assert.deepEqual(officialWeeklyLink(value), { label: '2026-W49 完整周报：源码、文档与验证建议', url });
  for (const bad of [null, { ...value, schemaVersion: 2 }, { ...value, modelAssisted: true },
    { ...value, reportCommit: '../main' }, { ...value, week: '2026-W54' },
    { ...value, url: url.replace('48ytw4q7zg-sudo', 'attacker') }, { ...value, url: url + '?token=fixture' }]) {
    assert.equal(officialWeeklyLink(bad), null);
  }
});

test('weekly review shows paused, unavailable and failed states without presenting an old report as fresh', () => {
  assert.match(upstreamReviewDescription({ available: false }), /安装完整源码/);
  assert.match(upstreamReviewDescription({ available: true, enabled: false, report: {} }), /已暂停/);
  assert.match(upstreamReviewDescription({ available: true, enabled: true, modelReady: false }), /规则报告/);
  const value = { available: true, enabled: true, modelReady: true, report: { potentialImpact: false } };
  assert.match(upstreamReviewDescription({ ...value, attemptStatus: 'failed' }), /不能代表本次检查成功/);
  assert.match(upstreamReviewDescription({ ...value, attemptStatus: 'interrupted' }), /中断/);
  assert.match(upstreamReviewDescription({ ...value, running: true }), /正在收集/);
  assert.match(upstreamReviewDescription(value), /证据范围与限制/);
  assert.match(upstreamReviewDescription({ ...value, report: { potentialImpact: true } }), /可能影响/);
  assert.match(upstreamReviewDescription({ ...value, modelReady: false, attemptStatus: 'deferred', sourceRetryAt: '2026-12-01T12:30:00Z' }), /30 分钟.*已有报告/);
});

test('update confirmation preserves the reviewed hash and requires another explicit choice for advanced mode', () => {
  const plan = { planId: 'a'.repeat(32), planHash: 'b'.repeat(64), mode: 'stable', expiresAt: '2099-01-01T00:00:00Z' };
  assert.deepEqual(updateConfirmation({ status: 'preview_ready', preview: plan }, false),
    { planId: plan.planId, planHash: plan.planHash, confirmAdvanced: false });
  assert.deepEqual(updateConfirmation({ status: 'preview_ready', preview: { ...plan, mode: 'whole' } }, false),
    { planId: plan.planId, planHash: plan.planHash, confirmAdvanced: false });
  assert.throws(() => updateConfirmation({ status: 'preview_ready', preview: { ...plan, mode: 'advanced' } }, false), /再次确认/);
  assert.deepEqual(updateConfirmation({ status: 'preview_ready', preview: { ...plan, mode: 'advanced' } }, true),
    { planId: plan.planId, planHash: plan.planHash, confirmAdvanced: true });
  for (const broken of [{ ...plan, expiresAt: '2000-01-01' }, { ...plan, expiresAt: 'invalid' },
    { ...plan, planId: '../other' }, { ...plan, planHash: 'new-candidate' }, { ...plan, mode: 'nightly' }]) {
    assert.throws(() => updateConfirmation({ status: 'preview_ready', preview: broken }, true), /重新检查/);
  }
  assert.throws(() => updateConfirmation({ status: 'running', preview: plan }, true), /重新检查/);
  assert.match(localUpdateDescription({ available: true, status: 'preview_ready' }), /确认后.*构建/);
  assert.match(localUpdateDescription({ available: true, status: 'recovered' }), /已恢复.*未开始新的构建/);
});

test('rules reports remain usable without an API key and offline checks do not claim a new report', () => {
  const value = { available: true, enabled: true, modelReady: false, attemptStatus: 'completed',
    report: { modelAssisted: false, potentialImpact: true } };
  assert.match(upstreamReviewDescription(value), /规则报告.*可能影响/);
  assert.doesNotMatch(upstreamReviewDescription(value), /等待启用|尚未发起/);
  assert.match(upstreamReviewDescription({ ...value, attemptStatus: 'skipped' }), /离线.*略过.*旧报告/);
  assert.match(upstreamReviewDescription({ ...value, running: true }), /正在收集.*规则报告/);
  assert.equal(canStartReview(value, { running: false }), true);
  assert.equal(canStartReview({ ...value, running: true }), false);
  assert.equal(canStartReview(value, { recoveryRequired: true }), false);
  assert.match(upstreamReviewDescription({ ...value, attemptStatus: 'deferred' }), /30 分钟.*保留/);
  assert.match(reviewMethodLabel({ modelAssisted: false }), /未使用模型摘要/);
  assert.doesNotMatch(reviewMethodLabel({ modelAssisted: false }), /未调用模型/);
  assert.match(reviewMethodLabel({ modelAssisted: true }), /模型补充摘要/);
});

test('desktop notifications require a new completed impact report and wait for chat/media bubbles', () => {
  const report = { id: 'a'.repeat(32), potentialImpact: true, modelAssisted: false, summary: 'untrusted upstream text' };
  const review = { report, unread: true, noticePending: true, attemptStatus: 'completed' };
  assert.equal(maintenanceBubble(review, '', false)?.id, report.id);
  assert.doesNotMatch(maintenanceBubble(review, '', false).text, /untrusted/);
  assert.equal(maintenanceBubble(review, report.id, false), null);
  assert.equal(maintenanceBubble(review, '', true), null);
  assert.equal(maintenanceBubble({ ...review, attemptStatus: 'skipped' }, '', false), null);
  assert.equal(maintenanceBubble({ ...review, attemptStatus: 'deferred' }, '', false), null);
  assert.equal(maintenanceBubble({ ...review, report: { ...report, potentialImpact: false } }, '', false), null);
  assert.equal(maintenanceBubble({ ...review, unread: false }, '', false), null);
  assert.equal(maintenanceBubble({ ...review, noticePending: false }, '', false), null);
  assert.equal(maintenanceBubble({ ...review, noticePending: undefined }, '', false), null);
});

test('desktop bubbles require this request to win a durable claim without marking the report read', async () => {
  const report = { id: 'a'.repeat(32), potentialImpact: true };
  const review = { report, unread: true, noticePending: true, attemptStatus: 'completed' };
  let claims = 0;
  const claim = async id => {
    assert.equal(id, report.id);
    return { claimed: ++claims === 1, review: { ...review, noticePending: false } };
  };
  assert.equal(await claimMaintenanceBubble(review, '', true, claim), null);
  assert.equal(await claimMaintenanceBubble({ ...review, noticePending: false }, '', false, claim), null);
  assert.equal(claims, 0);
  const first = await claimMaintenanceBubble(review, '', false, claim);
  assert.equal(first?.id, report.id);
  assert.equal(await claimMaintenanceBubble(review, '', false, claim), null);
  assert.equal(await claimMaintenanceBubble(review, '', false, async () => ({ claimed: false, review: { ...review, noticePending: false } })), null);
  assert.equal(await claimMaintenanceBubble(review, '', false, async () => ({ claimed: true, review: { ...review, report: { ...report, id: 'b'.repeat(32) } } })), null);
  assert.equal(await claimMaintenanceBubble(review, '', false, async () => ({ claimed: true, review: { ...review, unread: false } })), null);
});

test('upstream reports distinguish notes, legacy records, unrecorded reports and bundled baselines', () => {
  assert.match(upstreamReportDescription(null), /尚无/);
  assert.match(upstreamReportDescription({ source: 'installed-seed', attemptStatus: 'ok' }), /不能据此认定/);
  assert.match(upstreamReportDescription({ source: 'main-seed', attemptStatus: 'ok' }), /不能据此认定/);
  const notes = upstreamReportDescription({ source: 'automation-status-notes', attemptStatus: 'failed', stage: 'validation_failed' });
  assert.match(notes, /仓库最新检查：失败/);
  assert.match(notes, /自动维护记录/);
  assert.doesNotMatch(notes, /来自安装或 main 基线/);
  assert.match(upstreamReportDescription({ source: 'automation-status-branch', attemptStatus: 'ok' }), /旧版维护记录/);
});

test('report links require both a supplied evidence id and a real GitHub HTTPS URL', () => {
  const component = { evidenceIds: ['real', 'redirect', 'credentials'], evidence: [
    { id: 'real', title: 'Official comparison', url: 'https://github.com/example/upstream/compare/a...b' },
    { id: 'invented', url: 'https://github.com/example/upstream/pull/99' },
    { id: 'redirect', url: 'javascript:alert(1)' },
    { id: 'credentials', url: 'https://secret@github.com/example/upstream/commit/a' },
  ] };
  assert.deepEqual(reviewEvidenceLinks(component), [{ id: 'real', title: 'Official comparison', url: component.evidence[0].url }]);
  assert.deepEqual(reviewEvidenceLinks({ evidence: component.evidence }), []);
});

test('local update reports are honest about a live, failed or completed transaction', () => {
  assert.match(localUpdateDescription({ available: true, running: true, status: 'completed' }), /正在运行/);
  assert.match(localUpdateDescription({ available: true, running: false, status: 'failed' }), /未完成/);
  assert.match(localUpdateDescription({ available: true, status: 'completed' }), /构建与切换/);
  assert.match(localUpdateDescription({ available: true, status: 'rolled_back' }), /切回/);
  assert.equal(localUpdateDescription({ available: true, status: 'conflict', message: '集成补丁发生冲突，未切换。' }), '集成补丁发生冲突，未切换。');
});

test('group input accepts Chinese separators, preserves IDs as strings and removes exact duplicates', () => {
  assert.deepEqual(parseGroups('123456，987654\n123456；12345678901234567890'),
    ['123456', '987654', '12345678901234567890']);
});

test('disjoint scopes and empty scopes are accepted', () => {
  assert.equal(validateGroupOwnership({ qpetGroups: ['123456'], astrbotGroups: ['654321'], maibotGroups: [] }), true);
  assert.equal(validateGroupOwnership({ qpetGroups: [], astrbotGroups: [], maibotGroups: [] }), true);
});

test('the same group cannot be assigned to two response engines', () => {
  assert.throws(() => validateGroupOwnership({ qpetGroups: ['123456'], astrbotGroups: ['123456'] }), /一个引擎/);
});

test('limits match the QQ bridge and reject numeric coercion, commands and Unicode lookalikes', () => {
  for (const value of [0, '0', '123456789012345678901', '１２３４５', '12345;whoami', '1e10', '-12345']) {
    assert.throws(() => validateGroupOwnership({ qpetGroups: [value] }), /有效群号/);
  }
  assert.throws(() => validateGroupOwnership({ qpetGroups: '123456' }), /有效群号/);
  assert.throws(() => validateGroupOwnership({ qpetGroups: Array.from({ length: 33 }, (_, i) => String(10000 + i)) }), /32/);
  assert.equal(validateGroupOwnership({ qpetGroups: ['1', '12345678901234567890'] }), true);
});

const form = {
  modelEnabled: true, modelId: 'cn/hy4flash-free', baseUrl: 'https://example.test/openai/v1',
  apiKey: 'test-key', maxTokens: '4096', agentBackend: 'proxy', mode: 'cooperative',
  dialogueAgent: 'maibot', toolAgent: 'astrbot', cooperationGroups: '12345，67890',
  botQQ: '1111', ownerQQ: '2222', qqEnabled: false,
  llbotWeb: '3080', onebot: '6700', astrbotWeb: '6185', astrbotWs: '6199', maibotWeb: '8001', qpetBridge: '17670', maiBridge: '17671',
};

test('model discovery and tests preserve full IDs and omit blank secrets', () => {
  const value = modelPatch({ ...form, apiKey: '' });
  assert.equal(value.model.id, 'cn/hy4flash-free');
  assert.equal(value.model.baseUrl, 'https://example.test/openai/v1');
  assert.equal(Object.hasOwn(value.model, 'apiKey'), false);
  assert.equal(Object.hasOwn(value.model, 'clearApiKey'), false);
  assert.equal(modelPatch({ ...form, apiKey: '', clearApiKey: true }).model.clearApiKey, true);
});

test('desktop cooperative setup does not implicitly enable QQ or require accounts', () => {
  const value = suitePatch({ ...form, botQQ: '', ownerQQ: '', cooperationGroups: '' });
  assert.equal(value.cooperation.enabled, true);
  assert.equal(value.qq.enabled, false);
  assert.deepEqual(value.cooperation.groups, []);
  assert.equal(value.cooperation.dialogueAgent, 'maibot');
  assert.equal(value.cooperation.toolAgent, 'astrbot');
  assert.equal(value.ports.qpetBridge, 17670);
  assert.equal(value.ports.maiBridge, 17671);
});

test('MaiBot and AstrBot use the actual shared API, while Q-PET can select an installed CLI', () => {
  const mai = suitePatch({ ...form, agentBackend: 'pi' });
  assert.equal(mai.model.agentBackend, 'proxy');
  const astr = suitePatch({ ...form, dialogueAgent: 'astrbot', toolAgent: 'disabled', agentBackend: 'codex' });
  assert.equal(astr.model.agentBackend, 'proxy');
  assert.equal(astr.cooperation.toolAgent, 'astrbot');
  const qpet = suitePatch({ ...form, dialogueAgent: 'qpet', agentBackend: 'pi' });
  assert.equal(qpet.model.agentBackend, 'pi');
  assert.equal(qpet.cooperation.toolAgent, 'disabled');
});

test('AstrBot native QQ events are explicit and independent of the dialogue agent', () => {
  assert.equal(suitePatch(form).cooperation.astrbotNativeEvents, false);
  assert.equal(suitePatch({ ...form, dialogueAgent: 'qpet', astrbotNativeEvents: true }).cooperation.astrbotNativeEvents, true);
});

test('saved independent routing survives selecting cooperative groups', () => {
  const value = suitePatch({ ...form, qpetGroups: '12345', astrbotGroups: '67890', maibotGroups: '' });
  assert.deepEqual(value.cooperation.groups, ['12345', '67890']);
  assert.deepEqual(value.qq.qpetGroups, ['12345']);
  assert.deepEqual(value.qq.astrbotGroups, ['67890']);
  assert.equal(suitePatch({ ...form, mode: 'independent' }).cooperation.enabled, false);
  assert.equal(suitePatch({ ...form, modelEnabled: false }).cooperation.enabled, false);
});

test('social activity saves cannot replay stale suite model, QQ identity or connection settings', () => {
  const legacyForm = { qqEnabled: false, gateway: 'ws://127.0.0.1:9999/', ownerQq: '2222', groups: ['3333'],
    modelEnabled: false, modelId: 'old-model', modelOutputTokens: 512, agentBackend: 'pi',
    proactiveEnabled: true, channel: 'desktop', idleMinutes: 2, cooldownMinutes: 10,
    from: '08:00', until: '22:00', qqGroupMode: 'lively', qqGroupCooldownSeconds: 60,
    qqPoke: true, qqStickers: true, proactiveGroups: ['3333'] };
  const patch = socialSettingsPatch(legacyForm, true);
  assert.deepEqual(patch, { proactiveEnabled: true, channel: 'desktop', idleMinutes: 2, cooldownMinutes: 10,
    from: '08:00', until: '22:00', qqGroupMode: 'lively', qqGroupCooldownSeconds: 60,
    qqPoke: true, qqStickers: true, proactiveGroups: ['3333'] });
  assert.deepEqual(socialSettingsPatch(legacyForm, false), legacyForm);
  assert.equal(legacyForm.modelId, 'old-model');
});

test('optional model roles default to native and never infer audio or vectors from chat model', () => {
  const roles = capabilityPatch(form);
  for (const name of ['vision', 'stt', 'tts', 'embedding']) {
    assert.equal(roles[name].mode, 'native');
    assert.equal(roles[name].modelId, '');
    assert.equal(Object.hasOwn(roles[name], 'apiKey'), false);
  }
  assert.equal(roles.urlReaderEnabled, true);
  assert.throws(() => capabilityPatch({ ...form, sttMode: 'shared' }), /语音识别.*模型 ID/);
  assert.throws(() => capabilityPatch({ visionMode: 'invalid' }), /管理方式/);
});

test('optional roles share the primary credential by reference and retain explicit types and ids', () => {
  const value = suitePatch({ ...form, visionMode: 'shared', visionModelId: 'vendor/vision-model',
    sttMode: 'disabled', ttsMode: 'shared', ttsModelId: 'vendor/voice-model', ttsVoice: 'coral',
    embeddingMode: 'shared', embeddingModelId: 'vendor/vector-model', urlReaderEnabled: false });
  assert.deepEqual(value.capabilities.vision, { mode: 'shared', modelId: 'vendor/vision-model' });
  assert.deepEqual(value.capabilities.tts, { mode: 'shared', modelId: 'vendor/voice-model', voice: 'coral' });
  assert.equal(value.capabilities.stt.mode, 'disabled');
  assert.equal(value.capabilities.embedding.modelId, 'vendor/vector-model');
  assert.equal(value.capabilities.urlReaderEnabled, false);
  assert.equal(JSON.stringify(value.capabilities).includes(form.apiKey), false);
});

test('shared persona requires an explicit choice and all three editable fields', () => {
  assert.equal(personaPatch({}).mode, 'native');
  assert.throws(() => personaPatch({ personaMode: 'shared', personaName: '小鲸' }), /角色设定/);
  const value = suitePatch({ ...form, personaMode: 'shared', personaName: ' 小鲸 ',
    personaPrompt: ' 喜欢学习与分享 ', personaVoice: ' 简洁温和 ', astrbotConfigId: 'a-native-profile' });
  assert.deepEqual(value.persona, { mode: 'shared', name: '小鲸', prompt: '喜欢学习与分享', voice: '简洁温和' });
  assert.equal(value.cooperation.astrbotConfigId, 'a-native-profile');
});

test('capability feedback distinguishes actual configuration, processes and tests', () => {
  assert.match(capabilityDescription({ mode: 'native' }, null), /等待读取实际组件配置/);
  const configured = capabilityDescription({ mode: 'shared' }, { maibotConfigured: true, astrbotConfigured: false }, { maibot: true });
  assert.match(configured, /MaiBot 已有任务配置，进程运行中/);
  assert.match(configured, /AstrBot 未发现有效任务配置，进程未运行/);
  assert.match(configured, /不代表模型能力已经测试通过/);
  assert.match(capabilityDescription({ mode: 'disabled' }, {}), /已停用.*尚未执行/);
});

test('upstream status never presents a stale success as the result of a failed check', () => {
  assert.match(upstreamDescription({ available: true, lastAttemptStatus: 'failed', lastSuccessAt: '2026-11-29', error: 'GitHub 限流' }), /最近检查失败.*旧|最近检查失败.*之前的版本/);
  assert.match(upstreamDescription({ available: true, lastAttemptStatus: 'ok', stale: true }), /已过期/);
  assert.match(upstreamDescription({ available: true, lastAttemptStatus: 'ok', fromCache: true }), /15 分钟.*不会安装.*不消耗/);
  assert.match(upstreamDescription({ available: true, lastAttemptStatus: 'never' }), /尚未查询/);
});

test('current main requires the exact successful CI head; an older passed head is insufficient', () => {
  const main = 'a'.repeat(40), older = 'b'.repeat(40);
  assert.match(upstreamMainDescription({ mainCommit: main, mainCheck: { commit: older, status: 'completed', conclusion: 'success' } }), /尚未找到此提交/);
  assert.match(upstreamMainDescription({ mainCommit: main, mainCheck: { commit: main, status: 'in_progress' } }), /尚未完成/);
  assert.match(upstreamMainDescription({ mainCommit: main, mainCheck: { commit: main, status: 'completed', conclusion: 'failure' } }), /未通过/);
  assert.match(upstreamMainDescription({ mainCommit: main, mainCheck: { commit: main, status: 'completed', conclusion: 'success' } }), /已通过.*预览整套升级.*尚未切换/);
  const attested = upstreamMainDescription({ mainCommit: main, mainValidationSource: 'upstream-integration', mainCheck: { commit: main, status: 'completed', conclusion: 'success' } });
  assert.match(attested, /上游整套验证已通过/);
  assert.doesNotMatch(attested, /完整 CI 已通过/);
});

test('maintenance links only open actual credential-free GitHub HTTPS pages', () => {
  const valid = 'https://github.com/48ytw4q7zg-sudo/Q-PET/actions/workflows/upstream.yml';
  assert.equal(safeUpstreamLink(valid), valid);
  for (const value of ['javascript:alert(1)', 'http://github.com/a/b/c', 'https://github.com.evil.test/a/b/c',
    'https://private@github.com/a/b/c', 'https://github.com:444/a/b/c', undefined]) assert.equal(safeUpstreamLink(value), '');
});

test('current-main links reject an older successful run after main advances and its workflow query fails', () => {
  const main = 'a'.repeat(40), older = 'b'.repeat(40);
  const url = 'https://github.com/48ytw4q7zg-sudo/Q-PET/actions/runs/101';
  const value = { mainCommit: main, lastAttemptStatus: 'failed', stale: true, mainValidationSource: 'upstream-integration',
    mainCheck: { commit: older, status: 'completed', conclusion: 'success', url } };
  assert.equal(upstreamMainLink(value), null);
  assert.match(upstreamMainDescription(value), /尚未找到此提交/);
  assert.equal(upstreamMainLink({ ...value, mainCheck: null }), null);
  const matching = { ...value, mainCheck: { ...value.mainCheck, commit: main } };
  assert.deepEqual(upstreamMainLink(matching), { label: '当前 main 的上游整套验证', url });
  assert.deepEqual(upstreamMainLink({ ...matching, mainValidationSource: 'suite-workflow' }), { label: '当前 main 的 CI', url });
});

test('file deliveries display actual file receipts and partial progress without inventing message IDs', () => {
  assert.equal(cooperationReceiptDescription({ status: 'sent', messageId: null, receipts: [{ action: 'upload_group_file', status: 'sent', name: 'report.pdf', fileId: 'actual-file-id' }], completedActions: 1, totalActions: 1 }),
    ' · 文件 report.pdf：actual-file-id · 交付进度 1/1');
  assert.equal(cooperationReceiptDescription({ status: 'uncertain', messageId: 19, receipts: [{ action: 'upload_private_file', status: 'unknown', fileId: '' }], completedActions: 1, totalActions: 2 }),
    ' · 消息回执 19 · 交付进度 1/2');
  assert.equal(cooperationReceiptDescription({ status: 'accepted', receipts: [] }), '');
  assert.equal(cooperationReceiptDescription({ status: 'uncertain', receipts: [
    { action: 'send_group_msg', status: 'sent', messageId: '20' },
    { action: 'upload_group_file', status: 'sent', fileId: 'confirmed-prefix' },
    { action: 'upload_group_file', status: 'unknown', fileId: 'unconfirmed' },
  ] }), ' · 消息回执 20 · 文件 附件：confirmed-prefix');
});

test('maintenance distinguishes discovery, validation, protected merge and local installation stages', () => {
  assert.match(upstreamStageDescription({ stage: 'testing' }), /正在执行完整验证.*尚未合并或安装/);
  assert.match(upstreamStageDescription({ stage: 'validation_failed' }), /未通过.*未自动合并/);
  assert.match(upstreamStageDescription({ stage: 'awaiting_review' }), /已通过.*等待审核/);
  assert.match(upstreamStageDescription({ stage: 'merge_blocked' }), /被阻止.*未自动覆盖/);
  assert.match(upstreamStageDescription({ stage: 'identity_changed' }), /提交已改变/);
  assert.match(upstreamStageDescription({ stage: 'main_updated_pending_pr' }), /已写入 main.*等待.*本机尚未更新/);
  assert.match(upstreamStageDescription({ stage: 'merged' }), /已合并到 main.*预览整套升级.*尚未切换/);
  assert.match(upstreamStageDescription({ stage: 'untrusted arbitrary stage' }), /尚无/);
});
