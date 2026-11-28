'use strict';
// Q-PET 4K motion QA harness. Runs as the Electron main entry of a temporary package directory:
//   electron <temp-dir>            (package.json main -> copy of this file)
//   QPET_QA_URL=http://127.0.0.1:<port>/   QPET_QA_REPORT=<absolute .json path>
// It loads the real Q-PET page in a visible window, mounts a second stage at a physical
// 3840x4160 drawing buffer, drives the application play() sequence (with interruptions) and
// times GPU-fenced draws. No chats, models, credentials or network outside QPET_QA_URL's origin.
const { app, BrowserWindow, screen } = require('electron');
const path = require('node:path'), fs = require('node:fs'), os = require('node:os');

const url = process.env.QPET_QA_URL, reportPath = process.env.QPET_QA_REPORT;
const PHYS_W = 3840, PHYS_H = 4160, MIN_WARM_FPS = 30, WATCHDOG_MS = 150000;
const sleep = ms => new Promise(r => setTimeout(r, ms));
const report = { ok: false, failures: [], harness: 'motion-4k', started: new Date().toISOString(),
  electron: process.versions.electron, chrome: process.versions.chrome, node: process.versions.node,
  platform: process.platform, arch: process.arch, url, checks: {} };
function fail(code, detail) { report.failures.push({ code, detail }); }
function finish(code) {
  report.ok = report.failures.length === 0; report.ended = new Date().toISOString(); report.exitCode = code;
  if (reportPath) { try { fs.mkdirSync(path.dirname(reportPath), { recursive: true });
      fs.writeFileSync(reportPath, JSON.stringify(report, null, 2), 'utf8'); } catch (e) { code = 2; console.error('report write failed', e.message); } }
  else { code = 2; console.error('QPET_QA_REPORT missing'); }
  console.log(JSON.stringify({ ok: report.ok, failures: report.failures, report: reportPath }));
  app.exit(code);
}

// In-page tester. Serialized with .toString(); must stay free of closure references.
async function runQpetMotion4k(opts) {
  const out = { dpr: window.devicePixelRatio, plays: [], pixels: [], errors: [] };
  const q = (p, f) => { const s = [...p].sort((a, b) => a - b); return s.length ? s[Math.min(s.length - 1, Math.ceil(f * s.length) - 1)] : null; };
  const stats = values => { if (!values.length) return { frames: 0 }; const sorted = [...values].sort((a, b) => a - b);
    return { frames: values.length, fpsMedian: q(sorted, .5), fpsP95: q(sorted, .95), fpsAverage: sorted.reduce((a, b) => a + b, 0) / sorted.length,
      fpsMin: sorted[0], fpsMax: sorted[sorted.length - 1] }; };
  try {
    document.documentElement.dataset.qpetMetrics = 'true';
    document.documentElement.style.overflow = 'hidden'; document.body.style.overflow = 'hidden';
    // Isolate the measured stage from the page's own companion stage.
    const own = document.getElementById('stageMount'); const ownDisplay = own && own.style.display; if (own) own.style.display = 'none';
    const probe = document.createElement('canvas'); const pgl = probe.getContext('webgl');
    const dbg = pgl && pgl.getExtension('WEBGL_debug_renderer_info');
    out.gpu = { renderer: dbg ? pgl.getParameter(dbg.UNMASKED_RENDERER_WEBGL) : (pgl ? pgl.getParameter(pgl.RENDERER) : null),
      vendor: dbg ? pgl.getParameter(dbg.UNMASKED_VENDOR_WEBGL) : null, webgl: !!pgl, maxTexture: pgl ? pgl.getParameter(pgl.MAX_TEXTURE_SIZE) : 0 };
    pgl && pgl.getExtension('WEBGL_lose_context')?.loseContext();
    const { createStage } = await import('/renderer.mjs');
    const mount = document.createElement('div'); mount.id = 'qaMotion4k';
    const cssW = opts.width / out.dpr, cssH = opts.height / out.dpr;
    mount.style.cssText = `position:fixed;left:0;top:0;width:${cssW}px;height:${cssH}px;z-index:2147483647;pointer-events:none;background:transparent`;
    document.body.append(mount);
    const stage = createStage(mount);
    out.mountCss = { width: cssW, height: cssH };
    stage.update({ settings: { renderer: 'live2d', reducedMotion: false, followPointer: false, idleGestures: false },
      activity: { phase: 'idle' }, live2dReady: true, modelRevision: 'built-in', builtInModel: true, tasks: [] });
    let draws = 0, lastT = 0, sample = null, pixelStride = 0, gl = null, canvas = null, pixelErrors = 0, warpFrames = 0, intermediate = 0;
    let fractions = [], play = null;
    const torso = { x: Math.round(opts.width * .50), y: Math.round(opts.height * .52), w: 6, h: 6 };
    const corner = { x: 4, y: 4, w: 4, h: 4 };
    function readAlpha(box) {
      const n = box.w * box.h, px = new Uint8Array(n * 4); gl.readPixels(box.x, box.y, box.w, box.h, gl.RGBA, gl.UNSIGNED_BYTE, px);
      let min = 255, max = 0, opaque = 0; for (let i = 3; i < px.length; i += 4) { const a = px[i]; if (a < min) min = a; if (a > max) max = a; if (a >= 200) opaque++; }
      return { min, max, opaqueRatio: opaque / n };
    }
    const observer = new MutationObserver(() => {
      try {
        if (!gl) { canvas = mount.querySelector('canvas'); gl = canvas && canvas.getContext('webgl'); if (!gl) { out.errors.push('stage canvas has no WebGL context'); return; } }
        gl.finish();                                   // GPU fence: timestamp only after the draw completed on the GPU
        const t = performance.now(); draws++;
        const tf = Number(mount.dataset.transitionFrame), warp = mount.dataset.motionWarp || '', fr = mount.dataset.motionFraction;
        if (warp === 'tracked') warpFrames++;
        if (fr !== undefined && fr !== '' && Number.isFinite(Number(fr))) fractions.push(Number(fr));
        if (tf > 0 && tf < opts.transitionFrames) intermediate++;
        if (play) { play.frames.push(tf); play.draws++; if (tf < play.minTf) play.minTf = tf; if (tf >= opts.transitionFrames) play.completed = true;
          if (lastT) play.intervals.push(t - lastT); }
        if (lastT && sample) sample.intervals.push(t - lastT);
        lastT = t;
        if (pixelStride++ % 12 === 0 && t - (out.pixels.at(-1)?.t || -1e9) > 250) {
          const body = readAlpha(torso), bg = readAlpha(corner);
          out.pixels.push({ t, torso: body, corner: bg, valid: body.max >= 200 && body.opaqueRatio >= .5 && bg.max <= 8 });
        }
      } catch (e) { pixelErrors++; if (out.errors.length < 5) out.errors.push('observer: ' + (e && e.message)); }
    });
    observer.observe(mount, { attributes: true, attributeFilter: ['data-drawn-frames'] });
    try {
      // Ready = at least one draw with the forced physical buffer and matching quality tier.
      let ready = false;
      for (let i = 0; i < 300 && !ready; i++) { await new Promise(r => setTimeout(r, 100));
        canvas = mount.querySelector('canvas'); ready = !!canvas && canvas.width === opts.width && canvas.height === opts.height && draws > 0 && mount.dataset.qualityWidth === String(opts.width)&&mount.dataset.motionWarp==='tracked'&&mount.dataset.modelReady==='true'; }
      const r = mount.getBoundingClientRect(), inter = { x: Math.max(0, r.left), y: Math.max(0, r.top), right: Math.min(innerWidth, r.right), bottom: Math.min(innerHeight, r.bottom) };
      out.geometry = { canvasWidth: canvas ? canvas.width : null, canvasHeight: canvas ? canvas.height : null, qualityWidth: mount.dataset.qualityWidth,
        renderer: mount.dataset.renderer, modelReady: mount.dataset.modelReady === 'true', mountRect: { x: r.x, y: r.y, width: r.width, height: r.height },
        viewport: { width: innerWidth, height: innerHeight }, visibleIntersection: { ...inter, width: inter.right - inter.x, height: inter.bottom - inter.y }, ready,
        firstDrawMs: Math.round(performance.now()) };
      if (!ready) { out.errors.push('stage never produced a ' + opts.width + 'x' + opts.height + ' draw'); return out; }
      const runPlay = async (name, durationMs, target) => {
        play = { name, startedAt: performance.now(), frames: [], intervals: [], draws: 0, minTf: Infinity, completed: false, warpAtStart: mount.dataset.motionWarp || '' };
        if (target && !target.intervals) { target.intervals = []; target.startFrame = draws; }
        sample = target;
        stage.play(name);
        await new Promise(res => setTimeout(res, durationMs));
        const p = play; play = null; sample = null; p.durationMs = performance.now() - p.startedAt; p.finalFrame = draws;
        const vals = p.frames.filter(v => v >= 0); p.intermediateFrames = vals.filter(v => v > 0 && v < opts.transitionFrames).length;
        p.restarted = p.minTf < 8; p.skipped = !(p.restarted && p.completed); p.fps = stats(p.intervals.map(ms => 1000 / ms));
        if (target) { target.frames = draws - target.startFrame; target.lastPlayMs = p.durationMs; }
        out.plays.push(p); return p;
      };
      // Cold: very first play after readiness (first gesture textures, first 4K fragment workload).
      const cold = { name: 'cold' }; await runPlay('inspect', 2700, cold);
      cold.durationMs=cold.lastPlayMs;
      // Warm allocations with uninterrupted gestures, then measure with quick interruptions.
      for (const g of ['coffee', 'stretch', 'cube']) await runPlay(g, 2750, null);
      await new Promise(r => setTimeout(r, 400));
      const warm = { name: 'warm' }; const warmStart = performance.now();
      for (const g of ['blush', 'snack', 'doze', 'surprise', 'blush']) await runPlay(g, 1200, warm);
      warm.durationMs = performance.now() - warmStart; out.warmPlaysMs = warm.durationMs;
      cold.fps = stats(cold.intervals.map(ms => 1000 / ms)); cold.windowFps = cold.frames * 1000 / cold.durationMs;
      warm.fps = stats(warm.intervals.map(ms => 1000 / ms)); warm.windowFps = warm.frames * 1000 / warm.durationMs;
      out.cold = { frames: cold.frames, durationMs: Math.round(cold.durationMs), windowFps: cold.windowFps, ...cold.fps };
      out.warm = { frames: warm.frames, durationMs: Math.round(warm.durationMs), windowFps: warm.windowFps, ...warm.fps };
      out.frames = { drawn: draws, intermediate, warpTracked: warpFrames, transitionFrames: opts.transitionFrames };
      out.motion = { warpSeen: [...new Set(out.plays.map(p => p.warpAtStart))], fractionSamples: fractions.length, fractionMin: fractions.length ? Math.min(...fractions) : null,
        fractionMax: fractions.length ? Math.max(...fractions) : null, fractionDistinct: new Set(fractions.map(f => f.toFixed(3))).size };
      out.pixelErrors = pixelErrors; out.skippedTransitions = out.plays.filter(p => p.skipped).map(p => p.name);
      out.failures = [];
      if (warm.fps.fpsMedian < opts.minFps||warm.windowFps<opts.minFps) out.failures.push({ code: 'WARM_FPS_BELOW_30', detail: { median: warm.fps.fpsMedian, window: warm.windowFps } });
      if (!out.pixels.length || out.pixels.some(p => !p.valid)) out.failures.push({ code: 'INVALID_CANVAS_PIXELS', detail: { samples: out.pixels.length, bad: out.pixels.filter(p => !p.valid).length, errors: pixelErrors } });
      if (warpFrames === 0) out.failures.push({ code: 'MISSING_WARP', detail: { renderer: mount.dataset.renderer, warpSeen: out.motion.warpSeen } });
      if (out.skippedTransitions.length) out.failures.push({ code: 'SKIPPED_TRANSITION', detail: out.skippedTransitions });
      if (out.plays.some(p => p.draws === 0)) out.failures.push({ code: 'PLAY_NOT_DRAWN', detail: out.plays.filter(p => p.draws === 0).map(p => p.name) });
      const wanted=['doze','cube','coffee'],rapid=[];
      const interruptObserver=new MutationObserver(()=>{
        const action=mount.dataset.motionAction,frame=Number(mount.dataset.transitionFrame);
        if(frame===0&&wanted.includes(action)&&rapid.at(-1)?.name!==action)rapid.push({name:action,samples:[]});
        const last=rapid.at(-1);if(last?.name===action&&last.samples.at(-1)!==frame)last.samples.push(frame);
      });
      interruptObserver.observe(mount,{attributes:true,attributeFilter:['data-drawn-frames']});
      for(const gesture of wanted){stage.play(gesture);await new Promise(r=>setTimeout(r,70));}
      for(let n=0;n<160&&!(rapid.length>=3&&rapid[2].samples.at(-1)===opts.transitionFrames);n++)await new Promise(r=>setTimeout(r,50));
      interruptObserver.disconnect();out.rapid=rapid;
      if(rapid.map(p=>p.name).join()!==wanted.join()||rapid.some(p=>p.samples.length!==opts.transitionFrames+1||p.samples.some((v,i)=>v!==i)))
        out.failures.push({code:'INTERRUPTED_ACTION_LOST_INTERMEDIATES',detail:rapid});
    } finally {
      observer.disconnect(); try { stage.dispose(); } catch {} mount.remove(); if (own) own.style.display = ownDisplay;
      delete document.documentElement.dataset.qpetMetrics;
    }
  } catch (e) { out.errors.push(String(e && e.stack || e)); out.failures = [{ code: 'PAGE_ERROR', detail: String(e && e.message || e) }]; }
  return out;
}

let win = null, origin = '', blocked = 0, profile = '';
if (!url || !/^http:\/\/127\.0\.0\.1:\d+\//.test(url)) { fail('QPET_QA_URL_MISSING', null); finish(2); }
else {
  origin = new URL(url).origin;
  // Independent throwaway profile; never the user's Q-PET/Electron data.
  const parent=reportPath&&path.isAbsolute(reportPath)?path.dirname(reportPath):os.tmpdir();fs.mkdirSync(parent,{recursive:true});
  profile = fs.mkdtempSync(path.join(parent,'qpet-motion4k-')); app.setPath('userData', profile); app.setPath('sessionData', profile);
  app.on('quit', () => { if (path.dirname(path.resolve(profile))===path.resolve(parent)&&path.basename(profile).startsWith('qpet-motion4k-')) { try { fs.rmSync(profile, { recursive: true, force: true }); } catch (e) { console.error('profile cleanup', e.message); } } });
  if (!reportPath || !path.isAbsolute(reportPath)) { fail('QPET_QA_REPORT_NOT_ABSOLUTE', reportPath); finish(2); }
  else app.whenReady().then(async () => {
    setTimeout(() => { fail('WATCHDOG_TIMEOUT', WATCHDOG_MS); if (win) { try { report.checks.gpuStatus = app.getGPUFeatureStatus(); } catch {} } finish(1); }, WATCHDOG_MS);
    const area = screen.getPrimaryDisplay().workArea;
    win = new BrowserWindow({ x: area.x, y: area.y, width:Math.min(620,area.width),height:Math.min(560,area.height),show:false,useContentSize:true, backgroundColor: '#000000',
      webPreferences: { sandbox: true, nodeIntegration: false, contextIsolation: true, backgroundThrottling: false, offscreen: false } });
    win.showInactive();
    // Only the Q-PET service may be contacted; everything else is cancelled and counted.
    win.webContents.session.webRequest.onBeforeRequest({ urls: ['<all_urls>'] }, (d, cb) => {
      const ok = new URL(d.url).origin===origin || d.url.startsWith('data:') || d.url.startsWith('blob:'); if (!ok) blocked++; cb({ cancel: !ok }); });
    try {
      await win.loadURL(url);
      const t0 = Date.now();
      const code = '('+runQpetMotion4k.toString()+')('+JSON.stringify({width:PHYS_W,height:PHYS_H,minFps:MIN_WARM_FPS,transitionFrames:36})+')';
      const res = await win.webContents.executeJavaScript(code, true);
      report.checks.page = res; report.checks.loadToResultMs = Date.now() - t0; report.checks.blockedRequests = blocked;
      try { report.checks.gpuStatus = app.getGPUFeatureStatus(); report.checks.gpuInfo = app.getGPUInfo('basic'); } catch (e) { report.checks.gpuInfoError = e.message; }
      report.checks.window = { bounds: win.getBounds(), content: win.getContentSize(), workArea: area, dpr: screen.getPrimaryDisplay().scaleFactor, visible: win.isVisible(), minimized: win.isMinimized() };
      const g = res.geometry || {}, v = g.visibleIntersection || {};
      if (res.failures) for (const f of res.failures) fail(f.code, f.detail);
      for (const e of res.errors || []) fail('PAGE_ERROR', e);
      if (!(g.canvasWidth === PHYS_W && g.canvasHeight === PHYS_H && g.qualityWidth === String(PHYS_W))) fail('CANVAS_NOT_4K', g);
      if (!(v.width > 0 && v.height > 0)) fail('STAGE_NOT_VISIBLE', v);
      if (!win.isVisible() || win.isMinimized()) fail('WINDOW_NOT_VISIBLE', null);
      finish(report.failures.length ? 1 : 0);
    } catch (e) { fail('HARNESS_ERROR', e && e.message); try { report.checks.gpuStatus = app.getGPUFeatureStatus(); } catch {} finish(2); }
  });
}
