export const IDLE_FPS = 24;
export const IDLE_FRAME_INTERVAL_MS = 1000 / IDLE_FPS;
export const REDUCED_FRAME_INTERVAL_MS = 500;

export function nextFrameDelay({reduced = false, busy = false, retryInMs = 0} = {}) {
  if (Number.isFinite(retryInMs) && retryInMs > 0)
    return Math.max(5, Math.ceil(retryInMs));
  if (reduced) return REDUCED_FRAME_INTERVAL_MS;
  return busy ? 0 : Math.ceil(IDLE_FRAME_INTERVAL_MS);
}
