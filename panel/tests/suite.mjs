import test from 'node:test';
import assert from 'node:assert/strict';
import { parseGroups, validateGroupOwnership, modelPatch, suitePatch } from '../www/suite.mjs';
import { socialSettingsPatch } from '../www/social.mjs';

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
