import test from 'node:test';
import assert from 'node:assert/strict';
import { parseGroups, validateGroupOwnership } from '../www/suite.mjs';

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
