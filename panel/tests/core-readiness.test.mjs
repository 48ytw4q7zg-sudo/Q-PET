import {test} from 'node:test';
import assert from 'node:assert/strict';
import {waitForCoreVersion} from '../www/core-readiness.mjs';

test('core readiness succeeds immediately when the runtime is already initialized', async () => {
  let pauses = 0;
  const ready = await waitForCoreVersion({Version:{csmGetVersion:()=>1}}, {
    pause: async () => { pauses += 1; },
  });
  assert.equal(ready, true);
  assert.equal(pauses, 0);
});

test('core readiness tolerates transient initialization errors and retries within the bound', async () => {
  let probes = 0;
  let pauses = 0;
  const ready = await waitForCoreVersion({Version:{csmGetVersion:()=>{
    probes += 1;
    if (probes === 1) throw new Error('WASM not ready');
    if (probes === 2) return 0;
    return 2026;
  }}}, {
    attempts: 4,
    intervalMs: 10,
    pause: async ms => { pauses += 1; assert.equal(ms, 10); },
  });
  assert.equal(ready, true);
  assert.equal(probes, 3);
  assert.equal(pauses, 2);
});

test('core readiness fails closed after the final attempt without an extra delay', async () => {
  let probes = 0;
  let pauses = 0;
  const ready = await waitForCoreVersion({Version:{csmGetVersion:()=>{probes += 1; return 0;}}}, {
    attempts: 3,
    pause: async () => { pauses += 1; },
  });
  assert.equal(ready, false);
  assert.equal(probes, 3);
  assert.equal(pauses, 2);
});

test('missing or invalid runtime objects fail closed without throwing', async () => {
  assert.equal(await waitForCoreVersion(null, {attempts: 2, pause: async () => {}}), false);
  assert.equal(await waitForCoreVersion({Version:{}}, {attempts: 2, pause: async () => {}}), false);
  assert.equal(await waitForCoreVersion({Version:{csmGetVersion:()=>{throw new Error('broken');}}}, {
    attempts: 2, pause: async () => {},
  }), false);
});
