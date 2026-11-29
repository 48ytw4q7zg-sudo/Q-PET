// Cache the alpha of the painted character, not the rectangular canvas. Pointer
// events only read this small CPU mask; they never capture a full-size frame.
export const HIT_ALPHA_THRESHOLD = 24;
export const HIT_MASK_MAX_SIDE = 384;

export function hitMaskSize(width, height, maxSide = HIT_MASK_MAX_SIDE) {
  if (!(width > 0 && height > 0) || !Number.isFinite(width + height)) return null;
  const ratio = Math.min(1, maxSide / Math.max(width, height));
  return {width: Math.max(1, Math.round(width * ratio)), height: Math.max(1, Math.round(height * ratio))};
}

export function alphaMaskFromRgba(rgba, width, height, flipY = false) {
  if (!Number.isInteger(width) || !Number.isInteger(height) || width < 1 || height < 1 ||
      !rgba || rgba.length !== width * height * 4) return null;
  const alpha = new Uint8Array(width * height);
  for (let y = 0; y < height; y++) {
    const source = (flipY ? height - y - 1 : y) * width * 4;
    for (let x = 0; x < width; x++) alpha[y * width + x] = rgba[source + x * 4 + 3];
  }
  return {width, height, alpha};
}

export function hitAlphaMask(mask, u, v, threshold = HIT_ALPHA_THRESHOLD) {
  if (!mask || !Number.isFinite(u) || !Number.isFinite(v) || u < 0 || u >= 1 || v < 0 || v >= 1) return false;
  return mask.alpha[Math.floor(v * mask.height) * mask.width + Math.floor(u * mask.width)] >= threshold;
}

export function createAlphaHitTest(mount, interval = 50) {
  let mask = null, lastCapture = -Infinity, used = false, sample = null, context = null;
  const needsCapture = (now = performance.now()) => (!mask || used) && now - lastCapture >= interval;
  function accept(rgba, width, height, flipY = false, now = performance.now()) {
    mask = alphaMaskFromRgba(rgba, width, height, flipY);
    lastCapture = now;
  }
  function clear() { mask = null; lastCapture = -Infinity; }
  function captureCanvas(canvas, force = false) {
    if (!force && !needsCapture()) return;
    const size = hitMaskSize(canvas.width, canvas.height);
    if (!size) { clear(); return; }
    if (!sample) {
      sample = mount.ownerDocument.createElement('canvas');
      context = sample.getContext('2d', {willReadFrequently: true});
    }
    if (!context) { clear(); return; }
    if (sample.width !== size.width) sample.width = size.width;
    if (sample.height !== size.height) sample.height = size.height;
    try {
      context.clearRect(0, 0, size.width, size.height);
      // Call directly after drawing. WebGL's default framebuffer may have been
      // discarded by the time a later mousemove or timer callback runs.
      context.drawImage(canvas, 0, 0, size.width, size.height);
      accept(context.getImageData(0, 0, size.width, size.height).data, size.width, size.height);
    } catch { clear(); }
  }
  return {
    needsCapture, accept, clear, captureCanvas,
    hitTest(clientX, clientY) {
      used = true;
      const rect = mount.getBoundingClientRect();
      if (!(rect.width > 0 && rect.height > 0) || mount.hidden) return false;
      const style = mount.ownerDocument.defaultView.getComputedStyle(mount);
      if (style.visibility !== 'visible' || style.display === 'none' || Number(style.opacity) === 0) return false;
      return hitAlphaMask(mask, (clientX - rect.left) / rect.width, (clientY - rect.top) / rect.height);
    },
    dispose() { clear(); sample = context = null; },
  };
}

// The HD renderer can draw its existing mesh into a tiny framebuffer. Reading
// that framebuffer avoids a large GPU readback even when its visible canvas is
// 4K. Preserve framebuffer, viewport and texture-unit state for the main draw.
export function createWebGLHitCapture(gl, alpha) {
  let framebuffer = null, texture = null, width = 0, height = 0, pixels = null;
  return {
    capture(canvas, draw) {
      if (!alpha.needsCapture()) return;
      if (gl.isContextLost()) { alpha.clear(); return; }
      const size = hitMaskSize(canvas.width, canvas.height);
      if (!size) { alpha.clear(); return; }
      const previousFramebuffer = gl.getParameter(gl.FRAMEBUFFER_BINDING);
      const previousViewport = gl.getParameter(gl.VIEWPORT);
      const previousUnit = gl.getParameter(gl.ACTIVE_TEXTURE);
      gl.activeTexture(gl.TEXTURE4);
      const previousTexture = gl.getParameter(gl.TEXTURE_BINDING_2D);
      let captured = false;
      try {
        if (!framebuffer) framebuffer = gl.createFramebuffer();
        if (!texture) texture = gl.createTexture();
        gl.bindTexture(gl.TEXTURE_2D, texture);
        if (width !== size.width || height !== size.height) {
          width = size.width; height = size.height;
          pixels = new Uint8Array(width * height * 4);
          gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
          gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
          gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
          gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
          gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, width, height, 0, gl.RGBA, gl.UNSIGNED_BYTE, null);
        }
        gl.bindFramebuffer(gl.FRAMEBUFFER, framebuffer);
        gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, texture, 0);
        if (gl.checkFramebufferStatus(gl.FRAMEBUFFER) !== gl.FRAMEBUFFER_COMPLETE) throw new Error('Hit mask framebuffer unavailable');
        gl.viewport(0, 0, width, height);
        draw();
        gl.readPixels(0, 0, width, height, gl.RGBA, gl.UNSIGNED_BYTE, pixels);
        alpha.accept(pixels, width, height, true);
        captured = true;
      } catch { alpha.clear(); }
      finally {
        gl.bindFramebuffer(gl.FRAMEBUFFER, previousFramebuffer);
        gl.viewport(...previousViewport);
        gl.activeTexture(gl.TEXTURE4);
        gl.bindTexture(gl.TEXTURE_2D, previousTexture);
        gl.activeTexture(previousUnit);
      }
      // A driver may reject the optional framebuffer. A render-time downsample
      // still gives correct transparent edges without swallowing the rectangle.
      if (!captured) alpha.captureCanvas(canvas, true);
    },
    dispose() {
      if (texture) gl.deleteTexture(texture);
      if (framebuffer) gl.deleteFramebuffer(framebuffer);
      texture = framebuffer = pixels = null;
    },
  };
}
