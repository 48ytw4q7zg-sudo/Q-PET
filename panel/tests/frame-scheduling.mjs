import {test} from 'node:test';
import assert from 'node:assert/strict';
import {
  IDLE_FPS, IDLE_FRAME_INTERVAL_MS, REDUCED_FRAME_INTERVAL_MS, nextFrameDelay,
} from '../www/frame-scheduling.mjs';

test('idle rendering is capped at 24 FPS while active interactions remain immediate', () => {
  assert.equal(IDLE_FPS, 24);
  assert.equal(Math.ceil(IDLE_FRAME_INTERVAL_MS), 42);
  assert.equal(nextFrameDelay({busy: false}), 42);
  assert.equal(nextFrameDelay({busy: true}), 0);
});

test('reduced-motion and asset retry schedules retain their slower bounded cadence', () => {
  assert.equal(nextFrameDelay({reduced: true}), REDUCED_FRAME_INTERVAL_MS);
  assert.equal(nextFrameDelay({reduced: true, busy: true}), 500);
  assert.equal(nextFrameDelay({retryInMs: 1}), 5);
  assert.equal(nextFrameDelay({retryInMs: 20.1}), 21);
});
