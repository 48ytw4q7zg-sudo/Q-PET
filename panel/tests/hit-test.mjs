import {test} from 'node:test';
import assert from 'node:assert/strict';
import {
  alphaMaskFromRgba, hitAlphaMask, hitMaskSize, createAlphaHitTest, createWebGLHitCapture,
} from '../www/hit-test.mjs';

const rgba = (...alpha) => Uint8Array.from(alpha.flatMap(a => [120, 180, 230, a]));

test('alpha hit test rejects transparent margins and holes while keeping hair edges', () => {
  const mask = alphaMaskFromRgba(rgba(0, 24, 0, 255, 0, 255, 0, 23, 0), 3, 3);
  assert.equal(hitAlphaMask(mask, .5, .1), true);
  assert.equal(hitAlphaMask(mask, .1, .5), true);
  assert.equal(hitAlphaMask(mask, .5, .5), false, 'transparent hole remains click-through');
  assert.equal(hitAlphaMask(mask, .5, .9), false, 'faint antialiasing does not enlarge the hit area');
  assert.equal(hitAlphaMask(mask, .1, .1), false);
  for (const [x, y] of [[-1, .5], [1, .5], [.5, 1], [.5, -1], [NaN, 0], [0, Infinity]]) {
    assert.equal(hitAlphaMask(mask, x, y), false);
  }
  assert.equal(hitAlphaMask(null, .5, .5), false, 'loading or failed frames never become a rectangle');
});

test('WebGL bottom-up alpha and Canvas2D top-down alpha use the same visual coordinates', () => {
  const canvas = alphaMaskFromRgba(rgba(255, 0, 0, 128), 2, 2);
  const webgl = alphaMaskFromRgba(rgba(0, 128, 255, 0), 2, 2, true);
  assert.deepEqual(canvas, webgl);
  assert.equal(hitAlphaMask(webgl, .1, .1), true);
  assert.equal(hitAlphaMask(webgl, .9, .1), false);
});

test('4K and very tall canvases have bounded masks without changing the aspect ratio', () => {
  assert.deepEqual(hitMaskSize(3840, 4160), {width: 354, height: 384});
  assert.deepEqual(hitMaskSize(192, 208), {width: 192, height: 208});
  assert.deepEqual(hitMaskSize(400, 1600), {width: 96, height: 384});
  assert.equal(hitMaskSize(0, 208), null);
  assert.equal(hitMaskSize(Infinity, 208), null);
  assert.equal(alphaMaskFromRgba(rgba(255), 2, 2), null);
});

test('client coordinates follow the CSS bounds at every DPI and do no frame readback', () => {
  let rect = {left: 100, top: 200, width: 200, height: 400};
  let visibility = 'visible';
  const mount = {
    getBoundingClientRect: () => rect,
    ownerDocument: {
      defaultView: {getComputedStyle: () => ({display: 'block', visibility, opacity: '1'})},
      createElement() { throw new Error('Pointer queries must not allocate or read a canvas'); },
    },
  };
  const hit = createAlphaHitTest(mount);
  hit.accept(rgba(255, 0, 0, 255), 2, 2, false, 100);
  assert.equal(hit.needsCapture(200), false, 'unused panel stages need only the initial mask');
  assert.equal(hit.hitTest(110, 210), true);
  assert.equal(hit.hitTest(290, 210), false);
  assert.equal(hit.needsCapture(149), false, 'capture is limited to 20 Hz');
  assert.equal(hit.needsCapture(150), true);
  rect = {left: -80, top: -100, width: 400 / 1.5, height: 800 / 1.5};
  assert.equal(hit.hitTest(rect.left + rect.width * .1, rect.top + rect.height * .1), true);
  assert.equal(hit.hitTest(rect.left + rect.width * .9, rect.top + rect.height * .1), false);
  visibility = 'hidden';
  assert.equal(hit.hitTest(rect.left + 1, rect.top + 1), false);
  visibility = 'visible';
  hit.clear();
  assert.equal(hit.hitTest(rect.left + 1, rect.top + 1), false);
});

test('Canvas2D captures during paint and pointer queries keep that mask after the canvas changes', () => {
  let frame = rgba(255, 0, 0, 255), reads = 0, draws = 0;
  const context = {clearRect() {}, drawImage() { draws++; }, getImageData() { reads++; return {data: frame}; }};
  const sample = {width: 0, height: 0, getContext: () => context};
  const mount = {
    getBoundingClientRect: () => ({left: 0, top: 0, width: 200, height: 200}),
    ownerDocument: {createElement: () => sample, defaultView: {getComputedStyle: () => ({display: 'block', visibility: 'visible', opacity: '1'})}},
  };
  const hit = createAlphaHitTest(mount, 0), canvas = {width: 2, height: 2};
  hit.captureCanvas(canvas);
  frame = rgba(0, 255, 255, 0);
  for (let n = 0; n < 100; n++) assert.equal(hit.hitTest(10, 10), true);
  assert.deepEqual([reads, draws], [1, 1]);
  hit.captureCanvas(canvas);
  assert.equal(hit.hitTest(10, 10), false);
  assert.equal(hit.hitTest(190, 10), true);
  assert.deepEqual([sample.width, sample.height, reads, draws], [2, 2, 2, 2]);
  context.getImageData = () => { throw new Error('Context lost'); };
  hit.captureCanvas(canvas);
  assert.equal(hit.hitTest(190, 10), false, 'failed sampling clears the previous silhouette');
});

function fakeGl(complete = true) {
  const bindings = new Map([[2, {name: 'visible-texture'}], [4, {name: 'other-texture'}]]);
  const original = {framebuffer: {name: 'visible-framebuffer'}, viewport: [2, 3, 3840, 4160], unit: 2};
  const state = {...original, viewport: [...original.viewport], bindings, reads: [], deleted: []};
  const gl = {
    FRAMEBUFFER_BINDING: 'framebuffer', VIEWPORT: 'viewport', ACTIVE_TEXTURE: 'unit', TEXTURE_BINDING_2D: 'texture',
    TEXTURE4: 4, FRAMEBUFFER_COMPLETE: 'complete',
    getParameter(key) { return key === 'texture' ? bindings.get(state.unit) : state[key]; },
    activeTexture(unit) { state.unit = unit; }, bindTexture(_type, texture) { bindings.set(state.unit, texture); },
    createFramebuffer: () => ({name: 'mask-framebuffer'}), createTexture: () => ({name: 'mask-texture'}),
    texParameteri() {}, texImage2D(_target, _level, _format, width, height) { state.allocation = {width, height}; },
    bindFramebuffer(_target, value) { state.framebuffer = value; }, framebufferTexture2D() {},
    checkFramebufferStatus: () => complete ? 'complete' : 'incomplete',
    viewport(...value) { state.viewport = value; }, isContextLost: () => false,
    readPixels(_x, _y, width, height, _format, _type, pixels) { state.reads.push({width, height}); pixels.fill(0); pixels[3] = 255; },
    deleteTexture(value) { state.deleted.push(value.name); }, deleteFramebuffer(value) { state.deleted.push(value.name); },
  };
  return {gl, state, original};
}

test('WebGL uses a bounded framebuffer and restores main-render texture, viewport and target state', () => {
  const {gl, state, original} = fakeGl();
  const texture = state.bindings.get(4);
  let captured, due = true, draws = 0;
  const alpha = {
    needsCapture: () => due, clear() { throw new Error('Unexpected failure'); }, captureCanvas() { throw new Error('No full-canvas fallback expected'); },
    accept(data, width, height, flipY) { captured = alphaMaskFromRgba(data, width, height, flipY); due = false; },
  };
  const capture = createWebGLHitCapture(gl, alpha);
  const draw = () => { draws++; assert.equal(state.framebuffer.name, 'mask-framebuffer'); assert.deepEqual(state.viewport, [0, 0, 354, 384]); };
  capture.capture({width: 3840, height: 4160}, draw);
  capture.capture({width: 3840, height: 4160}, draw);
  assert.equal(draws, 1, 'multiple pointer intervals do not force extra readbacks');
  assert.deepEqual(state.reads, [{width: 354, height: 384}]);
  assert.deepEqual(state.allocation, {width: 354, height: 384});
  assert.equal(state.framebuffer, original.framebuffer);
  assert.deepEqual(state.viewport, original.viewport);
  assert.equal(state.unit, original.unit);
  assert.equal(state.bindings.get(4), texture);
  assert.equal(state.bindings.get(2).name, 'visible-texture');
  assert.equal(hitAlphaMask(captured, 0, .999), true, 'bottom-up GL read is flipped once');
  assert.equal(hitAlphaMask(captured, 0, 0), false);
  capture.dispose();
  assert.deepEqual(state.deleted.sort(), ['mask-framebuffer', 'mask-texture']);
});

test('an unsupported WebGL framebuffer restores state before the render-time Canvas2D fallback', () => {
  const {gl, state, original} = fakeGl(false);
  let clears = 0, fallback = 0;
  const alpha = {
    needsCapture: () => true, clear() { clears++; },
    captureCanvas(_canvas, force) {
      fallback++; assert.equal(force, true);
      assert.equal(state.framebuffer, original.framebuffer); assert.equal(state.unit, original.unit);
      assert.deepEqual(state.viewport, original.viewport);
    },
  };
  const capture = createWebGLHitCapture(gl, alpha);
  capture.capture({width: 3840, height: 4160}, () => assert.fail('Cannot draw to an incomplete framebuffer'));
  assert.deepEqual([clears, fallback, state.reads.length], [1, 1, 0]);
  gl.isContextLost = () => true;
  capture.capture({width: 3840, height: 4160}, () => assert.fail('Cannot draw to a lost context'));
  assert.deepEqual([clears, fallback], [2, 1]);
  capture.dispose();
});
