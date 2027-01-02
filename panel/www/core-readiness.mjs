const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));

export async function waitForCoreVersion(Core, {
  attempts = 80,
  intervalMs = 25,
  pause = sleep,
} = {}) {
  const limit = Number.isInteger(attempts) && attempts > 0 ? attempts : 1;
  for (let attempt = 0; attempt < limit; attempt += 1) {
    try {
      if (Core?.Version?.csmGetVersion?.()) return true;
    } catch {
      // The runtime can briefly throw while its WASM module is initializing.
    }
    if (attempt + 1 < limit) await pause(intervalMs);
  }
  return false;
}
