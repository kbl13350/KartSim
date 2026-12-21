// Zero-dependency deterministic CDP frame capture -> ffmpeg MP4 encoder.
// Requires Node.js 22+ (native WebSocket & fetch).
// Platform support: intended to be invoked by render_video.py; currently verified on Windows only.
import { spawn } from 'node:child_process';
import { once } from 'node:events';

function parseArgs(argv) {
  const out = {};
  for (let i = 0; i < argv.length; i++) {
    const key = argv[i];
    if (!key.startsWith('--')) continue;
    const name = key.slice(2);
    const val = argv[i + 1];
    if (val === undefined || val.startsWith('--')) {
      out[name] = '1';
    } else {
      out[name] = val;
      i++;
    }
  }
  return out;
}

async function resolvePageWsUrl(port, timeoutMs = 15000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try {
      const res = await fetch(`http://127.0.0.1:${port}/json/list`);
      if (res.ok) {
        const targets = await res.json();
        const page = targets.find(item => item.type === 'page' && item.webSocketDebuggerUrl);
        if (page) return page.webSocketDebuggerUrl;
      }
    } catch { /* Browser still starting up. */ }
    await new Promise(resolve => setTimeout(resolve, 150));
  }
  throw Error(`Timed out waiting for Chrome DevTools target on port ${port}`);
}

class CdpClient {
  constructor(ws) {
    this.ws = ws;
    this.nextId = 1;
    this.pending = new Map();
    this.errors = [];
    ws.addEventListener('message', event => {
      const msg = JSON.parse(typeof event.data === 'string' ? event.data : Buffer.from(event.data).toString('utf8'));
      if (msg.id && this.pending.has(msg.id)) {
        const entry = this.pending.get(msg.id);
        this.pending.delete(msg.id);
        clearTimeout(entry.timer);
        if (msg.error) entry.reject(new Error(`CDP ${entry.method}: ${msg.error.message}`));
        else entry.resolve(msg.result ?? {});
      } else if (msg.method === 'Runtime.exceptionThrown') {
        const details = msg.params?.exceptionDetails;
        const text = details?.exception?.description || details?.text || 'Uncaught exception';
        this.errors.push(text);
        process.stderr.write(`[browser-error] ${text}\n`);
      }
    });
    ws.addEventListener('close', () => {
      for (const [, entry] of this.pending) {
        clearTimeout(entry.timer);
        entry.reject(new Error(`CDP connection closed during ${entry.method}`));
      }
      this.pending.clear();
    });
  }

  send(method, params = {}, timeoutMs = 120000) {
    return new Promise((resolve, reject) => {
      const id = this.nextId++;
      const timer = setTimeout(() => {
        this.pending.delete(id);
        reject(new Error(`CDP timeout (${timeoutMs}ms) on ${method}`));
      }, timeoutMs);
      this.pending.set(id, { method, resolve, reject, timer });
      this.ws.send(JSON.stringify({ id, method, params }));
    });
  }

  close() {
    try { this.ws.close(); } catch { /* ignore */ }
  }
}

async function waitForController(cdp, timeoutMs = 30000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    const res = await cdp.send('Runtime.evaluate', {
      expression: 'Boolean(window.__kartRenderController && window.__kartRenderController.ready)',
      returnByValue: true,
    });
    if (res?.result?.value === true) return;
    await new Promise(resolve => setTimeout(resolve, 100));
  }
  throw Error('Timed out waiting for window.__kartRenderController to appear');
}

async function main() {
  const args = parseArgs(process.argv.slice(2));
  const mode = args.mode || 'cdp';
  const port = Number(args.port);
  const url = args.url;
  const outPath = args.out || '';
  const width = Math.max(320, Number(args.width) || 1920);
  const height = Math.max(180, Number(args.height) || 1080);
  const fps = Math.max(1, Number(args.fps) || 60);
  const startS = Number.isFinite(Number(args['start-s'])) ? Number(args['start-s']) : -3.2;
  const maxSeconds = Math.max(0, Number(args['max-seconds']) || 0);
  const bitrate = Math.max(1_000_000, Number(args.bitrate) || 18_000_000);
  const broadcast = args.broadcast !== '0';
  const wantAudio = args.audio === '1';
  const title = args.title || '';
  const frameStartArg = Math.max(0, Math.floor(Number(args['frame-start']) || 0));
  const frameCountArg = Math.max(0, Math.floor(Number(args['frame-count']) || 0));
  const totalFramesArg = Math.max(0, Math.floor(Number(args['total-frames']) || 0));
  const workerId = Math.max(0, Math.floor(Number(args['worker-id']) || 0));
  const workerTag = args['worker-id'] !== undefined ? `[${mode}#${workerId}]` : `[${mode}]`;
  const encoder = args.encoder || 'libx264';
  const ffmpegBin = args.ffmpeg || 'ffmpeg';

  if (!port || !url || (mode === 'cdp' && !outPath)) {
    throw Error('usage: capture_cdp.mjs --port <port> --url <url> [--mode cdp|webcodecs|audio-only] [--out <out.mp4>]');
  }

  const wsUrl = await resolvePageWsUrl(port);
  const ws = new WebSocket(wsUrl);
  await new Promise((resolve, reject) => {
    ws.addEventListener('open', resolve, { once: true });
    ws.addEventListener('error', err => reject(new Error(`WebSocket failed: ${err?.message ?? err}`)), { once: true });
  });

  const cdp = new CdpClient(ws);
  let ffmpeg = null;

  try {
    await cdp.send('Page.enable');
    await cdp.send('Runtime.enable');
    await cdp.send('Emulation.setDeviceMetricsOverride', {
      width,
      height,
      deviceScaleFactor: 1,
      mobile: false,
    });

    process.stderr.write(`${workerTag} navigating to ${url}\n`);
    await cdp.send('Page.navigate', { url });
    await waitForController(cdp);

    process.stderr.write(`${workerTag} waiting for 3D scene & assets ready...\n`);
    const readyEval = await cdp.send('Runtime.evaluate', {
      expression: 'window.__kartRenderController.ready',
      awaitPromise: true,
      returnByValue: true,
    }, 180000);
    if (readyEval.exceptionDetails) {
      throw Error(`Viewer failed to boot: ${readyEval.exceptionDetails.exception?.description || readyEval.exceptionDetails.text}`);
    }
    const info = readyEval.result?.value;
    if (!info || !Number.isFinite(info.duration)) {
      throw Error('Viewer returned invalid ready metadata');
    }

    if (mode === 'audio-only') {
      process.stderr.write(`${workerTag} rendering offline 48kHz stereo SFX + BGM...\n`);
      const audioEval = await cdp.send('Runtime.evaluate', {
        expression: `window.__kartRenderController.exportAudio(${JSON.stringify({ startS, maxSeconds })})`,
        awaitPromise: true,
        returnByValue: true,
      }, 600000);
      if (audioEval.exceptionDetails) {
        throw Error(`exportAudio failed: ${audioEval.exceptionDetails.exception?.description || audioEval.exceptionDetails.text}`);
      }
      console.log(JSON.stringify({ ...audioEval.result?.value, trackId: info.trackId, duration: info.duration }));
      return;
    }

    if (mode === 'webcodecs') {
      process.stderr.write(`${workerTag} starting zero-copy GPU direct H.264 export (${width}x${height}@${fps}fps)...\n`);
      const wcEval = await cdp.send('Runtime.evaluate', {
        expression: `window.__kartRenderController.exportWebCodecs(${JSON.stringify({
          width,
          height,
          fps,
          startS,
          maxSeconds,
          bitrate,
          broadcast,
          title,
          frameStart: frameStartArg,
          frameCount: frameCountArg,
          workerId,
          totalFrames: totalFramesArg,
        })})`,
        awaitPromise: true,
        returnByValue: true,
      }, 1800000);
      if (wcEval.exceptionDetails) {
        throw Error(`exportWebCodecs failed: ${wcEval.exceptionDetails.exception?.description || wcEval.exceptionDetails.text}`);
      }
      const videoRes = wcEval.result?.value;
      if (!videoRes?.ok) {
        console.log(JSON.stringify(videoRes ?? { ok: false, fallbackReason: 'WebCodecs returned empty result' }));
        process.exitCode = 2;
        return;
      }
      let audioRes = null;
      if (wantAudio && frameStartArg === 0) {
        process.stderr.write(`${workerTag} rendering offline 48kHz stereo SFX + BGM...\n`);
        const audioEval = await cdp.send('Runtime.evaluate', {
          expression: `window.__kartRenderController.exportAudio(${JSON.stringify({ startS, maxSeconds })})`,
          awaitPromise: true,
          returnByValue: true,
        }, 600000);
        if (audioEval.exceptionDetails) {
          throw Error(`exportAudio failed: ${audioEval.exceptionDetails.exception?.description || audioEval.exceptionDetails.text}`);
        }
        audioRes = audioEval.result?.value ?? null;
      }
      console.log(JSON.stringify({ ...videoRes, audio: audioRes }));
      return;
    }

    const duration = info.duration;
    const holdTailSec = info.finished ? 4.0 : 1.5;
    const spanSec = maxSeconds > 0
      ? maxSeconds
      : Math.max(0.1, (duration + holdTailSec) - startS);
    const totalFrames = Math.max(1, Math.round(spanSec * fps));
    const rangeStart = Math.min(totalFrames, frameStartArg);
    const rangeEnd = frameCountArg > 0 ? Math.min(totalFrames, rangeStart + frameCountArg) : totalFrames;
    const shardFrames = Math.max(0, rangeEnd - rangeStart);
    if (shardFrames <= 0) {
      throw Error(`Empty frame slice [${rangeStart}, ${rangeEnd}) out of ${totalFrames}`);
    }

    process.stderr.write(
      `${workerTag} track=${info.trackId} duration=${duration.toFixed(2)}s slice=[${rangeStart}..${rangeEnd - 1}] (${shardFrames}/${totalFrames} frames, ${width}x${height}@${fps}fps encoder=${encoder})\n`,
    );

    const codecArgs = encoder === 'h264_nvenc'
      ? ['-c:v', 'h264_nvenc', '-preset', 'p4', '-cq', '19', '-pix_fmt', 'yuv420p', '-video_track_timescale', '90000', '-movflags', '+faststart']
      : ['-c:v', 'libx264', '-preset', 'fast', '-crf', '18', '-pix_fmt', 'yuv420p', '-video_track_timescale', '90000', '-movflags', '+faststart'];

    const ffmpegArgs = [
      '-y',
      '-hide_banner',
      '-loglevel', 'error',
      '-f', 'image2pipe',
      '-vcodec', 'mjpeg',
      '-framerate', String(fps),
      '-i', '-',
      '-r', String(fps),
      ...codecArgs,
      outPath,
    ];

    ffmpeg = spawn(ffmpegBin, ffmpegArgs, { stdio: ['pipe', 'ignore', 'pipe'] });
    const ffmpegStderr = [];
    ffmpeg.stderr.on('data', chunk => ffmpegStderr.push(chunk.toString('utf8')));
    const ffmpegExit = once(ffmpeg, 'close');

    // Silent 3.0s camera/HUD pre-roll for non-zero shard starts so chase camera & particles match seamlessly.
    if (rangeStart > 0) {
      const preRollStart = Math.max(0, rangeStart - Math.max(6, Math.round(fps * 3)));
      for (let w = preRollStart; w < rangeStart; w++) {
        const tw = startS + w / fps;
        await cdp.send('Runtime.evaluate', {
          expression: `window.__kartRenderController.renderAt(${tw.toFixed(6)})`,
          awaitPromise: true,
        }, 30000);
      }
    }

    const started = performance.now();
    for (let i = rangeStart; i < rangeEnd; i++) {
      const localDone = i - rangeStart + 1;
      const t = startS + i / fps;
      const stepRes = await cdp.send('Runtime.evaluate', {
        expression: `window.__kartRenderController.renderAt(${t.toFixed(6)})`,
        awaitPromise: true,
      }, 30000);
      if (stepRes.exceptionDetails) {
        throw Error(`renderAt(${t.toFixed(3)}) failed: ${stepRes.exceptionDetails.exception?.description || stepRes.exceptionDetails.text}`);
      }
      const shot = await cdp.send('Page.captureScreenshot', {
        format: 'jpeg',
        quality: 92,
        fromSurface: true,
      }, 30000);
      const jpeg = Buffer.from(shot.data, 'base64');
      if (!ffmpeg.stdin.write(jpeg)) {
        await once(ffmpeg.stdin, 'drain');
      }
      if (localDone % Math.max(1, Math.min(30, Math.floor(fps))) === 0 || i + 1 === rangeEnd) {
        const elapsedWall = (performance.now() - started) / 1000;
        process.stderr.write(`${workerTag} frame ${localDone}/${shardFrames} (global ${i + 1}/${totalFrames}, t=${t.toFixed(2)}s, ${elapsedWall.toFixed(1)}s wall)\n`);
      }
    }

    ffmpeg.stdin.end();
    const [code] = await ffmpegExit;
    if (code !== 0) {
      throw Error(`ffmpeg exited with code ${code}: ${ffmpegStderr.join('')}`);
    }

    let audioRes = null;
    if (wantAudio && rangeStart === 0) {
      process.stderr.write(`${workerTag} rendering offline 48kHz stereo SFX + BGM...\n`);
      const audioEval = await cdp.send('Runtime.evaluate', {
        expression: `window.__kartRenderController.exportAudio(${JSON.stringify({ startS, maxSeconds })})`,
        awaitPromise: true,
        returnByValue: true,
      }, 600000);
      if (audioEval.exceptionDetails) {
        throw Error(`exportAudio failed: ${audioEval.exceptionDetails.exception?.description || audioEval.exceptionDetails.text}`);
      }
      audioRes = audioEval.result?.value ?? null;
    }

    const totalWall = (performance.now() - started) / 1000;
    console.log(JSON.stringify({
      ok: true,
      mode: 'cdp',
      out: outPath,
      frames: shardFrames,
      totalFrames,
      frameStart: rangeStart,
      frameEnd: rangeEnd,
      width,
      height,
      fps,
      encoder,
      trackId: info.trackId,
      duration,
      audio: audioRes,
      wallSeconds: Number(totalWall.toFixed(2)),
    }));
  } finally {
    if (ffmpeg && ffmpeg.exitCode === null) {
      try { ffmpeg.kill(); } catch { /* ignore */ }
    }
    cdp.close();
  }
}

main().catch(error => {
  process.stderr.write(`[capture-error] ${error?.stack || String(error)}\n`);
  process.exit(1);
});
