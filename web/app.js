const TARGET_SR = 24000;
const PLAYBACK_BUFFER_SECONDS = 0.12;
const MAX_JITTER_RESERVE_SECONDS = 1.2;
const MAX_RECOVERY_RATE = 1.05;
// Even at maximum recovery speed, keep a quarter second of a real pause.
const PAUSE_GUARD_FRAMES = Math.ceil(TARGET_SR * MAX_RECOVERY_RATE * 0.25);
const MAX_INPUT_BUFFERED_BYTES = 1024 * 1024;
const VISUAL_ENVELOPE_FRAMES = TARGET_SR * 0.02;
const APP_NAME = "Tesla AI 语音助手";
const KEYS = [
  "OPENAI_BASE_URL", "OPENAI_API_KEY", "LIVE_MODEL", "LIVE_VOICE",
  "TEXT_BASE_URL", "TEXT_API_KEY", "LIVE_BACKEND_MODEL", "ROUTER_MODEL",
  "TESLA_API_URL", "TESLA_PROXY_URL", "TESLA_VIN", "TESLA_ACCESS_TOKEN", "TESLA_AUTH_URL",
  "TESLA_CLIENT_ID", "TESLA_CLIENT_SECRET", "TESLA_REFRESH_TOKEN",
  "TESLA_CHARGING_CLIENT_ID", "TESLA_CHARGING_CLIENT_KEY",
  "TESLA_REDIRECT_URI", "TESLA_OAUTH_SCOPES",
  "BAIDU_MAP_AK", "HA_URL", "HA_TOKEN", "HA_GATE_ENTITY",
];
const orb = document.getElementById("orb");
const wakeControl = document.getElementById("wakeControl");
const statusEl = document.getElementById("status");
const feed = document.getElementById("feed");
const modalMask = document.getElementById("modalMask");
const authMask = document.getElementById("authMask");
const authError = document.getElementById("authError");
const settingsError = document.getElementById("settingsError");
const termBody = document.getElementById("termBody");
const toggleScrollBtn = document.getElementById("toggleScroll");
let authenticated = false, session = null;
let logSocket = null, logRetry = null, autoScroll = true, logScrollFrame = null;
let voiceMatter = null;

function pushMsg(text, cls = "sys") {
  const div = document.createElement("div");
  div.className = `msg ${cls}`;
  div.textContent = text;
  feed.prepend(div);
  while (feed.children.length > 100) feed.lastElementChild.remove();
  return div;
}

function showWebSources(sources) {
  if (!Array.isArray(sources)) return;
  let row;
  const seen = new Set();
  for (const source of sources) {
    if (typeof source?.url !== "string") continue;
    const raw = source.url.trim();
    if (!/^https?:\/\//i.test(raw) || /[\x00-\x1f\x7f\\]/.test(raw)) continue;
    let url;
    try { url = new URL(raw); } catch { continue; }
    if (!["http:", "https:"].includes(url.protocol) || !url.hostname || url.username || url.password || seen.has(url.href)) continue;
    seen.add(url.href);
    const title = (typeof source.title === "string" && source.title.trim()) || url.hostname;
    const link = document.createElement("a");
    link.href = url.href;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.title = title + " · " + url.hostname;
    link.textContent = "[" + seen.size + "] " + title;
    if (!row) row = pushMsg("来源", "sys web-sources");
    row.appendChild(link);
  }
}

function renderWakeControl() {
  wakeControl.hidden = !authenticated || (!!session && !session.wakeMode);
  wakeControl.textContent = !session ? "开启「你好，金豆」"
    : session.standby ? "关闭唤醒" : session.ws ? "回到待命" : "取消";
}

function setAccessControls() {
  renderWakeControl();
  orb.disabled = !authenticated;
  document.getElementById("openSettings").disabled = !authenticated;
  document.getElementById("logout").hidden = !authenticated;
}

function requireLogin(message = "") {
  authenticated = false;
  stop("请输入访问码后使用");
  disconnectLogStream();
  modalMask.classList.remove("open");
  authMask.classList.add("open");
  authError.textContent = message;
  KEYS.forEach((key) => { document.getElementById(key).value = ""; });
  ["openai", "tesla", "baidu", "ha"].forEach((key) => document.getElementById(`dot-${key}`).classList.remove("ok"));
  termBody.textContent = "";
  feed.textContent = "";
  setAccessControls();
}

async function apiJson(url, options = {}) {
  const response = await fetch(url, { credentials: "same-origin", cache: "no-store", ...options });
  if (response.status === 401) {
    requireLogin("登录已失效，请重新输入访问码");
    throw new Error("请先登录");
  }
  const data = await response.json();
  if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : data.error || `请求失败 (${response.status})`);
  return data;
}

async function loadConfigStatus() {
  if (!authenticated) return;
  const cfg = await apiJson("/api/config");
  if (!authenticated) return;
  document.getElementById("dot-openai").classList.toggle("ok", !!cfg.OPENAI_API_KEY?.configured);
  document.getElementById("dot-tesla").classList.toggle("ok", !!(cfg.TESLA_ACCESS_TOKEN?.configured && cfg.TESLA_VIN?.configured));
  document.getElementById("dot-baidu").classList.toggle("ok", !!cfg.BAIDU_MAP_AK?.configured);
  document.getElementById("dot-ha").classList.toggle("ok", !!(cfg.HA_URL?.configured && cfg.HA_TOKEN?.configured));
  KEYS.forEach((key) => {
    const el = document.getElementById(key);
    el.value = cfg[key]?.value || "";
    if (cfg[key]?.masked) el.placeholder = `已配置 (${cfg[key].masked})，留空保持不变`;
  });
}

async function afterLogin() {
  authenticated = true;
  authMask.classList.remove("open");
  document.getElementById("accessToken").value = "";
  authError.textContent = "";
  statusEl.textContent = "点击光球开始对话";
  setAccessControls();
  updateMediaSession();
  try { await loadConfigStatus(); } catch (error) { pushMsg(`读取配置失败：${error.message}`); }
  if (authenticated) connectLogStream();
}

document.getElementById("authForm").onsubmit = async (event) => {
  event.preventDefault();
  const button = document.getElementById("loginButton");
  if (button.disabled) return;
  const token = document.getElementById("accessToken").value.trim();
  if (!token) { authError.textContent = "请输入启动终端中显示的访问码"; return; }
  button.disabled = true;
  authError.textContent = "";
  try {
    const response = await fetch("/api/auth/login", {
      method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token }),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "访问码不正确");
    await afterLogin();
  } catch (error) { authError.textContent = error.message; }
  finally { button.disabled = false; }
};

document.getElementById("logout").onclick = async () => {
  if (session) stop();
  try { await apiJson("/api/auth/logout", { method: "POST" }); requireLogin(); }
  catch (error) { pushMsg(`退出失败：${error.message}`); }
};

document.getElementById("openSettings").onclick = async () => {
  if (!authenticated) return;
  settingsError.textContent = "";
  try { await loadConfigStatus(); if (authenticated) modalMask.classList.add("open"); }
  catch (error) { pushMsg(`读取配置失败：${error.message}`); }
};
document.getElementById("closeSettings").onclick = () => modalMask.classList.remove("open");

async function saveSettings() {
  const payload = {};
  KEYS.forEach((key) => { payload[key] = document.getElementById(key).value.trim(); });
  await apiJson("/api/config", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
  KEYS.forEach((key) => {
    const input = document.getElementById(key);
    if (input.type === "password") input.value = "";
  });
}

document.getElementById("connectTesla").onclick = async () => {
  const button = document.getElementById("connectTesla");
  if (!authenticated || button.disabled) return;
  button.disabled = true;
  settingsError.textContent = "";
  try {
    await saveSettings();
    const result = await apiJson("/auth/tesla/start", { method: "POST" });
    stop("正在前往 Tesla 授权页面…");
    location.assign(result.authorization_url);
  } catch (error) { settingsError.textContent = `连接 Tesla 失败：${error.message}`; }
  finally { button.disabled = false; }
};

document.getElementById("manageTesla").onclick = async () => {
  const button = document.getElementById("manageTesla");
  if (!authenticated || button.disabled) return;
  button.disabled = true;
  settingsError.textContent = "";
  try {
    await saveSettings();
    const result = await apiJson("/auth/tesla/manage", { method: "POST" });
    stop("正在前往 Tesla 授权管理页面…");
    location.assign(result.management_url);
  } catch (error) { settingsError.textContent = `打开 Tesla 授权管理失败：${error.message}`; }
  finally { button.disabled = false; }
};

document.getElementById("saveSettings").onclick = async () => {
  const button = document.getElementById("saveSettings");
  if (button.disabled) return;
  button.disabled = true;
  settingsError.textContent = "";
  try {
    await saveSettings();
    modalMask.classList.remove("open");
    pushMsg("配置已保存，正在进行的语音会话需重新连接后使用新配置");
    await loadConfigStatus();
  } catch (error) { settingsError.textContent = `保存失败：${error.message}`; }
  finally { button.disabled = false; }
};

// Hann-windowed sinc low-pass kernel for 48 kHz -> 24 kHz microphone capture
// so high-frequency fricatives (x/sh/s/q) do not alias when decimated 2:1.
const DOWN2_HALF = 4;
const DOWN2_KERNEL = (() => {
  const fc = 0.45 / 2, kernel = new Float64Array(DOWN2_HALF * 2 + 1);
  let sum = 0;
  for (let d = -DOWN2_HALF; d <= DOWN2_HALF; d++) {
    const x = 2 * Math.PI * fc * d;
    const sinc = d === 0 ? 1 : Math.sin(x) / x;
    const win = 0.5 + 0.5 * Math.cos(Math.PI * d / (DOWN2_HALF + 1));
    kernel[d + DOWN2_HALF] = sinc * win;
    sum += kernel[d + DOWN2_HALF];
  }
  for (let i = 0; i < kernel.length; i++) kernel[i] /= sum;
  return kernel;
})();

function floatTo24kPcm16(float32, inputRate) {
  const ratio = inputRate / TARGET_SR;
  const len = float32.length;
  const out = new Int16Array(Math.floor(len / ratio));
  if (ratio === 2) {
    for (let i = 0; i < out.length; i++) {
      const idx = i * 2;
      let sample = 0;
      if (idx >= DOWN2_HALF && idx + DOWN2_HALF < len) {
        for (let k = 0; k < DOWN2_KERNEL.length; k++) sample += float32[idx - DOWN2_HALF + k] * DOWN2_KERNEL[k];
      } else {
        let wsum = 0;
        const lo = Math.max(0, idx - DOWN2_HALF), hi = Math.min(len - 1, idx + DOWN2_HALF);
        for (let j = lo; j <= hi; j++) {
          const w = DOWN2_KERNEL[j - idx + DOWN2_HALF];
          sample += float32[j] * w;
          wsum += w;
        }
        sample = wsum ? sample / wsum : float32[idx];
      }
      sample = Math.max(-1, Math.min(1, sample));
      out[i] = sample < 0 ? sample * 0x8000 : sample * 0x7fff;
    }
    return out;
  }
  if (ratio > 1) {
    const half = Math.min(8, Math.ceil(2 * ratio)), fc = 0.45 / ratio;
    for (let i = 0; i < out.length; i++) {
      const idx = i * ratio;
      const lo = Math.max(0, Math.ceil(idx - half)), hi = Math.min(len - 1, Math.floor(idx + half));
      let acc = 0, wsum = 0;
      for (let j = lo; j <= hi; j++) {
        const d = j - idx, x = 2 * Math.PI * fc * d;
        const sinc = Math.abs(d) < 1e-6 ? 1 : Math.sin(x) / x;
        const win = 0.5 + 0.5 * Math.cos(Math.PI * d / (half + 1));
        const w = sinc * win;
        acc += float32[j] * w;
        wsum += w;
      }
      const sample = Math.max(-1, Math.min(1, wsum ? acc / wsum : float32[Math.floor(idx)]));
      out[i] = sample < 0 ? sample * 0x8000 : sample * 0x7fff;
    }
    return out;
  }
  for (let i = 0; i < out.length; i++) {
    const idx = i * ratio, i0 = Math.floor(idx), i1 = Math.min(i0 + 1, len - 1);
    const sample = Math.max(-1, Math.min(1, float32[i0] + (float32[i1] - float32[i0]) * (idx - i0)));
    out[i] = sample < 0 ? sample * 0x8000 : sample * 0x7fff;
  }
  return out;
}

function int16ToBase64(int16) {
  const bytes = new Uint8Array(int16.buffer);
  let bin = "";
  for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(bin);
}

function updateMediaSession() {
  const media = navigator.mediaSession;
  if (!media) return;
  try {
    media.metadata = authenticated && window.MediaMetadata ? new window.MediaMetadata({ title: APP_NAME }) : null;
    media.playbackState = !authenticated ? "none" : session?.ready ? "playing" : "paused";
  } catch { /* Media controls are optional on older browsers. */ }
}

function registerMediaControls() {
  if (!navigator.mediaSession?.setActionHandler) return;
  const actions = { play: () => session?.standby ? activateLive(session) : start(), pause: () => stop(), stop: () => stop() };
  for (const [action, handler] of Object.entries(actions)) {
    try { navigator.mediaSession.setActionHandler(action, handler); } catch { /* Unsupported action. */ }
  }
}

function checkPlaybackClock(state) {
  if (session !== state || (!state.ready && !state.standby)) return;
  const ctx = state.audioCtx;
  if (ctx.state === "running") {
    clearTimeout(state.resumeTimeout);
    state.resumeTimeout = null;
    return;
  }
  if (state.resumeTimeout != null) return;
  // Audio route changes and phone interruptions may suspend Web Audio while
  // WebSocket captions keep flowing. Resume this single clock, never replay
  // through a second element or infer an interruption from a transcript.
  state.resumeTimeout = setTimeout(() => {
    if (session === state && ctx.state !== "running") stop("系统暂停了语音 · 点击光球重新连接", state);
  }, 5000);
  try {
    ctx.resume().then(() => {
      if (ctx.state === "running") checkPlaybackClock(state);
    }).catch(() => { /* The OS can still resume the clock before the deadline. */ });
  } catch { /* A closed clock is handled by the same deadline. */ }
}

function sampleRms(samples, start = 0, end = samples.length) {
  let energy = 0;
  for (let i = start; i < end; i++) energy += samples[i] * samples[i];
  return Math.sqrt(energy / Math.max(1, end - start));
}

// Normalized spectral shape, independent of gain above the silence threshold.
// A 20 ms playback window (and ~21 ms microphone block) uses Hann + radix-2 FFT.
const spectrumWindows = new Map();
function frequencyProfile(samples, sampleRate, start = 0, end = samples.length, rms = sampleRms(samples, start, end)) {
  const empty = { low: 0, mid: 0, high: 0, centroid: 0 };
  const length = end - start;
  if (rms <= 0.003 || length < 16) return empty;
  let size = 1; while (size < length) size *= 2;
  let cached = spectrumWindows.get(length);
  if (!cached) {
    const window = new Float64Array(length);
    for (let i = 0; i < length; i++) window[i] = 0.5 - 0.5 * Math.cos(2 * Math.PI * i / (length - 1));
    cached = { window }; spectrumWindows.set(length, cached);
  }
  const real = new Float64Array(size), imaginary = new Float64Array(size);
  let mean = 0; for (let i = start; i < end; i++) mean += samples[i]; mean /= length;
  for (let i = 0; i < length; i++) real[i] = (samples[start + i] - mean) * cached.window[i];
  for (let i = 1, j = 0; i < size; i++) {
    let bit = size >> 1;
    for (; j & bit; bit >>= 1) j ^= bit;
    j ^= bit;
    if (i < j) { const value = real[i]; real[i] = real[j]; real[j] = value; }
  }
  for (let width = 2; width <= size; width *= 2) {
    const angle = -2 * Math.PI / width, stepReal = Math.cos(angle), stepImaginary = Math.sin(angle);
    for (let offset = 0; offset < size; offset += width) {
      let twiddleReal = 1, twiddleImaginary = 0;
      for (let j = 0; j < width / 2; j++) {
        const even = offset + j, odd = even + width / 2;
        const oddReal = real[odd] * twiddleReal - imaginary[odd] * twiddleImaginary;
        const oddImaginary = real[odd] * twiddleImaginary + imaginary[odd] * twiddleReal;
        real[odd] = real[even] - oddReal; imaginary[odd] = imaginary[even] - oddImaginary;
        real[even] += oddReal; imaginary[even] += oddImaginary;
        const nextReal = twiddleReal * stepReal - twiddleImaginary * stepImaginary;
        twiddleImaginary = twiddleReal * stepImaginary + twiddleImaginary * stepReal; twiddleReal = nextReal;
      }
    }
  }
  let low = 0, mid = 0, high = 0, weighted = 0;
  for (let bin = 1; bin < size / 2; bin++) {
    const hz = bin * sampleRate / size;
    if (hz < 80 || hz > 10000) continue;
    const power = real[bin] * real[bin] + imaginary[bin] * imaginary[bin];
    if (hz < 400) low += power; else if (hz < 2500) mid += power; else high += power;
    weighted += power * hz;
  }
  const total = low + mid + high;
  return total > 1e-12 ? { low: low / total, mid: mid / total, high: high / total, centroid: weighted / total / 10000 } : empty;
}

function playbackEnvelope(samples) {
  const envelope = new Float32Array(Math.ceil(samples.length / VISUAL_ENVELOPE_FRAMES));
  for (let i = 0; i < envelope.length; i++) {
    const start = i * VISUAL_ENVELOPE_FRAMES;
    envelope[i] = sampleRms(samples, start, Math.min(samples.length, start + VISUAL_ENVELOPE_FRAMES));
  }
  return envelope;
}

function playbackSpectrum(samples, envelope) {
  return Array.from(envelope, (rms, i) => {
    const start = i * VISUAL_ENVELOPE_FRAMES;
    return frequencyProfile(samples, TARGET_SR, start, Math.min(samples.length, start + VISUAL_ENVELOPE_FRAMES), rms);
  });
}

function isPlaybackSpeaking(state) {
  const ctx = state.audioCtx;
  if (!ctx || ctx.state !== "running") return false;
  const now = ctx.currentTime;
  for (const part of state.activeSources) {
    if (part.start <= now && now < part.end) {
      const bin = Math.min(part.envelope.length - 1, Math.floor((now - part.start) * part.rate * TARGET_SR / VISUAL_ENVELOPE_FRAMES));
      if ((part.envelope[bin] || 0) > 0.003) return true;
    }
  }
  return false;
}

function voiceVisualState() {
  const state = session;
  if (!state) return { phase: authenticated ? "idle" : "locked", output: 0, input: 0 };
  if (state.standby) return { phase: "listening", output: 0, input: 0 };
  if (!state.ready) return { phase: "connecting", output: 0, input: 0 };
  const ctx = state.audioCtx, now = ctx.currentTime;
  let output = 0, outputPart = null, outputBin = 0, outputSpectrum = null;
  if (ctx.state === "running") {
    for (const part of state.activeSources) {
      if (part.start <= now && now < part.end) {
        const bin = Math.min(part.envelope.length - 1, Math.floor((now - part.start) * part.rate * TARGET_SR / VISUAL_ENVELOPE_FRAMES));
        if ((part.envelope[bin] || 0) >= output) {
          output = part.envelope[bin] || 0; outputPart = part; outputBin = bin;
        }
      }
    }
    if (outputPart && output > 0.003) {
      outputSpectrum = outputPart.spectrum[outputBin];
      if (!outputSpectrum && outputPart.samples) {
        const start = outputBin * VISUAL_ENVELOPE_FRAMES;
        outputSpectrum = outputPart.spectrum[outputBin] = frequencyProfile(
          outputPart.samples, TARGET_SR, start, Math.min(outputPart.samples.length, start + VISUAL_ENVELOPE_FRAMES), output,
        );
      }
    }
  }
  // This is only a display envelope. Neither silence nor user speech filters or
  // interrupts any microphone/output PCM in the Live stream.
  const input = ctx.state === "running" && now - state.inputAt < 0.15 ? state.inputLevel : 0;
  let inputSpectrum = null;
  if (input > 0.003) {
    if (!state.inputSpectrum && state.inputSamples) {
      state.inputSpectrum = frequencyProfile(state.inputSamples, state.inputRate, 0, state.inputSamples.length, state.inputLevel);
    }
    inputSpectrum = state.inputSpectrum;
  }
  return { phase: output > 0.003 ? "speaking" : "listening", output, input, outputSpectrum, inputSpectrum };
}

function mountVoiceMatter() {
  if (!voiceMatter && window.createVoiceMatter) {
    try { voiceMatter = window.createVoiceMatter(document.getElementById("voiceMatter"), voiceVisualState); }
    catch { /* The native button remains usable if graphics are unavailable. */ }
  }
}

function updatePlaybackIndicator(state) {
  if (session !== state || !state.ready) return;
  const speaking = isPlaybackSpeaking(state);
  orb.classList.toggle("speaking", speaking);
  orb.classList.toggle("listening", !speaking);
}

function stopPlayback(state) {
  if (!state) return;
  for (const part of state.activeSources) {
    part.samples = null;
    part.source.onended = null;
    try { part.source.stop(); } catch {}
    part.source.disconnect();
  }
  state.activeSources.clear();
  state.nextPlayTime = state.audioCtx?.currentTime || 0;
  state.playbackStarted = false;
  updatePlaybackIndicator(state);
}

function reportClientTiming(state, queueMs, rawQueueMs, textToPcmMs = null) {
  // Numerical observations only. The reference clock below never drives audio.
  if (session !== state || !state.ready || !state.timing.enabled || state.ws.readyState !== WebSocket.OPEN) return;
  const timing = state.timing, now = performance.now();
  const hasPair = Number.isFinite(textToPcmMs);
  if (now - (hasPair ? timing.lastPairSentAt : timing.lastSentAt) < (hasPair ? 500 : 5000)) return;
  const event = {
    type: "session.client_timing",
    queue_ms: Math.max(0, Math.round(queueMs)),
    raw_queue_ms: Math.max(0, Math.round(rawQueueMs)),
    silence_saved_ms: Math.round(state.silenceSavedFrames * 1000 / TARGET_SR),
    speed_saved_ms: Math.round(state.speedSavedSeconds * 1000),
    jitter_reserve_ms: Math.round(state.jitterReserve * 1000),
    repaired_packets: state.repair?.recovered || 0,
    underruns: timing.underruns,
    underrun_ms: Math.round(timing.underrunMs),
    max_gap_ms: Math.round(timing.maxGapMs),
  };
  if (hasPair) {
    event.text_to_pcm_ms = Math.round(textToPcmMs);
    timing.lastPairSentAt = now;
  }
  // These are browser-reported Web Audio delays, not an acoustic measurement.
  const latency = state.audioCtx.baseLatency + state.audioCtx.outputLatency;
  if (Number.isFinite(latency) && latency >= 0) event.output_latency_ms = Math.round(latency * 1000);
  timing.lastSentAt = now;
  try { state.ws.send(JSON.stringify(event)); } catch { /* Observation must not affect audio. */ }
}

function matchClientTiming(state) {
  const timing = state.timing, now = performance.now();
  for (const queue of [timing.texts, timing.sounds]) {
    while (queue.length && now - queue[0].at > 15000) queue.shift();
    while (queue.length > 8) queue.shift();
  }
  while (timing.texts.length && timing.sounds.length) {
    const text = timing.texts[0], sound = timing.sounds[0];
    // PCM has no event ID or timestamp. Calibrate its original sample clock
    // against the first caption, then only match nearby segment starts. This is
    // approximate timing, never a signal for playback, interruption or tools.
    if (text.start !== null && timing.offsetMs !== null) {
      const difference = text.start - (sound.streamMs + timing.offsetMs);
      if (Math.abs(difference) > 700) {
        (difference < 0 ? timing.texts : timing.sounds).shift();
        continue;
      }
    }
    timing.texts.shift(); timing.sounds.shift();
    if (text.start !== null && timing.offsetMs === null) timing.offsetMs = text.start - sound.streamMs;
    reportClientTiming(state, sound.queueMs, sound.rawQueueMs, sound.at - text.at);
  }
}

function observeCaptionTiming(state, event) {
  if (!state.timing.enabled) return;
  const timing = state.timing, now = performance.now();
  const start = Number.isFinite(event.start_ms) ? event.start_ms : null;
  const end = Number.isFinite(event.end_ms) ? event.end_ms : start;
  const newSegment = timing.lastTextAt === null || (start !== null && timing.lastTextEnd !== null
    ? start - timing.lastTextEnd >= 700 : now - timing.lastTextAt >= 1200);
  if (newSegment) timing.texts.push({ at: now, start });
  timing.lastTextAt = now;
  if (end !== null) timing.lastTextEnd = Math.max(timing.lastTextEnd ?? end, end);
  matchClientTiming(state);
}

function observePcmTiming(state, part, receivedAt, sampleCount, offset, rawStart) {
  const timing = state.timing;
  if (!timing.enabled) return;
  const now = state.audioCtx.currentTime;
  // A break between scheduled buffers includes the restart buffer. Wait
  // for the next voiced window before attributing it to interrupted speech.
  if (timing.lastPartEnd !== null && part.start > timing.lastPartEnd) {
    timing.pendingHoles++;
    timing.pendingMs += (part.start - timing.lastPartEnd) * 1000;
  }
  timing.lastPartEnd = part.end;
  part.envelope.forEach((rms, index) => {
    if (rms <= 0.003) return;
    const frame = index * VISUAL_ENVELOPE_FRAMES;
    const streamFrame = timing.frames + offset + frame;
    const streamMs = streamFrame / TARGET_SR * 1000;
    // Use original PCM time, so neither network stalls nor shortened zero
    // runs can turn a natural pause of 120 ms or more into a speech dropout.
    if (timing.pendingHoles) {
      if (timing.voiceEndFrame !== null && streamFrame - timing.voiceEndFrame < TARGET_SR * 0.12) {
        timing.underruns += timing.pendingHoles;
        timing.underrunMs += timing.pendingMs;
      }
      timing.pendingHoles = timing.pendingMs = 0;
    }
    timing.voiceEndFrame = streamFrame + Math.min(VISUAL_ENVELOPE_FRAMES, sampleCount - frame);
    const rawMs = (rawStart + frame / TARGET_SR) * 1000;
    // Pair against the original timeline, even after compressing a long pause.
    if (timing.lastSoundEndMs === null || rawMs - timing.lastSoundEndMs >= 700) {
      timing.sounds.push({
        at: receivedAt, streamMs, rawQueueMs: rawMs - now * 1000,
        queueMs: (part.start + frame / (TARGET_SR * part.rate) - now) * 1000,
      });
    }
    timing.lastSoundEndMs = rawMs + Math.min(VISUAL_ENVELOPE_FRAMES, sampleCount - frame) / TARGET_SR * 1000;
  });
  matchClientTiming(state);
  reportClientTiming(state, (part.start - now) * 1000, (rawStart - now) * 1000);
}

function observePacketCadence(state, receivedAt, duration) {
  // Compare against the preceding packet's PCM length, including silence.
  // Fast attack and time-based decay keep a TCP burst from erasing the peak.
  const elapsed = (receivedAt - state.lastArrivalMs) / 1000;
  const late = elapsed - state.lastPacketSeconds;
  // Ignore normal scheduling noise and forget stale history after a long stall.
  // Protect 1.5x the excess jitter, then release 120 ms per quiet second.
  state.jitterReserve = !state.playbackStarted || late > 3 ? 0 : Math.max(
    0, state.jitterReserve - elapsed * 0.12,
    Math.min(MAX_JITTER_RESERVE_SECONDS, (late - 0.06) * 1.5),
  );
  state.lastArrivalMs = receivedAt;
  state.lastPacketSeconds = duration;
}

function schedulePcm(state, samples, offset, receivedAt, rawStart) {
  const ctx = state.audioCtx;
  const buffer = ctx.createBuffer(1, samples.length, TARGET_SR);
  buffer.copyToChannel(samples, 0);
  const source = ctx.createBufferSource();
  source.buffer = buffer;
  // MediaSession still supplies transport controls. Always render directly,
  // avoiding a second, unmeasurable MediaStream -> HTMLAudioElement queue.
  source.connect(ctx.destination);
  const start = state.nextPlayTime, ahead = start - ctx.currentTime - state.jitterReserve;
  // A long stream with no digital silence must still converge. Slew gradually,
  // never discard a voiced packet, and leave ordinary jitter at native speed.
  const target = ahead > 0.55 || (state.rate > 1 && ahead > 0.21)
    ? 1 + Math.min(MAX_RECOVERY_RATE - 1, Math.max(0, (ahead - 0.2) / 4)) : 1;
  const step = Math.min(0.01, buffer.duration * 0.08);
  state.rate += Math.max(-step, Math.min(step, target - state.rate));
  source.playbackRate.value = state.rate;
  const duration = buffer.duration / state.rate;
  state.speedSavedSeconds += buffer.duration - duration;
  state.nextPlayTime = start + duration;
  const part = { source, start, end: state.nextPlayTime, rate: state.rate, samples, envelope: [], spectrum: [] };
  state.activeSources.add(part);
  source.onended = () => { part.samples = null; source.disconnect(); state.activeSources.delete(part); updatePlaybackIndicator(state); };
  // Hand PCM to the audio clock before calculating the decorative envelope.
  // Spectral FFT bins are computed lazily only when the visual renderer reads them.
  source.start(start);
  part.envelope = playbackEnvelope(samples);
  part.spectrum = new Array(part.envelope.length);
  observePcmTiming(state, part, receivedAt, samples.length, offset, rawStart + offset / TARGET_SR);
}

// Independent IMA blocks allow PCM fallback in the same stream. Decode on
// receipt so text, binary audio and PCM cannot overtake one another.
const IMA_STEPS = [
  7, 8, 9, 10, 11, 12, 13, 14, 16, 17, 19, 21, 23, 25, 28, 31, 34, 37, 41,
  45, 50, 55, 60, 66, 73, 80, 88, 97, 107, 118, 130, 143, 157, 173, 190,
  209, 230, 253, 279, 307, 337, 371, 408, 449, 494, 544, 598, 658, 724, 796,
  876, 963, 1060, 1166, 1282, 1411, 1552, 1707, 1878, 2066, 2272, 2499,
  2749, 3024, 3327, 3660, 4026, 4428, 4871, 5358, 5894, 6484, 7132, 7845,
  8630, 9493, 10442, 11487, 12635, 13899, 15289, 16818, 18500, 20350,
  22385, 24623, 27086, 29794, 32767,
];
const IMA_INDEX_DELTA = [-1, -1, -1, -1, 2, 4, 6, 8];
function decodeIma1(buffer) {
  if (buffer.byteLength < 10) return null;
  const frame = new DataView(buffer);
  let index = frame.getUint8(1), value = frame.getInt16(2, true);
  const count = frame.getUint16(4, true), begin = frame.getUint16(6, true);
  const end = count - frame.getUint16(8, true);
  if (frame.getUint8(0) !== 1 || index >= IMA_STEPS.length || !count || begin > end
      || frame.byteLength !== 10 + Math.floor((end - begin) / 2)) return null;
  const samples = new Float32Array(count);
  if (begin === end) return samples;
  samples[begin] = value / 32768;
  for (let i = begin + 1; i < end; i++) {
    const j = i - begin - 1;
    const packed = frame.getUint8(10 + (j >> 1));
    const code = (j & 1) ? packed & 15 : packed >> 4;
    const step = IMA_STEPS[index];
    let delta = step >> 3;
    if (code & 4) delta += step;
    if (code & 2) delta += step >> 1;
    if (code & 1) delta += step >> 2;
    value = Math.max(-32768, Math.min(32767, value + ((code & 8) ? -delta : delta)));
    index = Math.max(0, Math.min(88, index + IMA_INDEX_DELTA[code & 7]));
    samples[i] = value / 32768;
  }
  return samples;
}

function decodePcm16Base64(delta) {
  const bin = atob(delta), bytes = new Uint8Array(bin.length);
  if (!bytes.length || bytes.length % 2) return null;
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  const pcm = new DataView(bytes.buffer);
  const samples = new Float32Array(bytes.length / 2);
  for (let i = 0; i < samples.length; i++) samples[i] = pcm.getInt16(i * 2, true) / 32768;
  return samples;
}

function playAudio(state, payload) {
  if (session !== state || !state.ready) return;
  const receivedAt = performance.now();
  const samples = typeof payload === "string" ? decodePcm16Base64(payload) : decodeIma1(payload);
  if (!samples) return;
  const timing = state.timing;
  if (timing.enabled) {
    if (timing.lastPacketAt !== null) timing.maxGapMs = Math.max(timing.maxGapMs, receivedAt - timing.lastPacketAt);
    timing.lastPacketAt = receivedAt;
  }
  const ctx = state.audioCtx, now = ctx.currentTime;
  if (ctx.state !== "running") checkPlaybackClock(state);
  observePacketCadence(state, receivedAt, samples.length / TARGET_SR);
  if (!state.playbackStarted || state.nextPlayTime < now) {
    state.nextPlayTime = now + PLAYBACK_BUFFER_SECONDS;
    state.rate = 1;
  }
  // Shadow the original unbounded scheduler solely for comparable measurements.
  const rawStart = !state.playbackStarted || state.rawNextPlayTime < now
    ? now + PLAYBACK_BUFFER_SECONDS : state.rawNextPlayTime;
  state.rawNextPlayTime = rawStart + samples.length / TARGET_SR;
  state.playbackStarted = true;

  // TCP bursts can contain seconds of old padding. Only shorten long runs of
  // exact PCM zero more than 400 ms beyond the current jitter reserve.
  // Track runs across packet boundaries, including pauses inside a mixed packet.
  let begin = 0;
  for (let i = 0; i < samples.length;) {
    if (samples[i] !== 0) { state.zeroFrames = 0; i++; continue; }
    const from = i;
    while (i < samples.length && samples[i] === 0) i++;
    // Refill only inside an established digital pause. Never insert a gap
    // between syllables, delay the first packet, or move scheduled speech.
    if (from === 0 && i === samples.length && state.zeroFrames >= PAUSE_GUARD_FRAMES && state.jitterReserve > 0) {
      state.nextPlayTime = Math.max(state.nextPlayTime, now + PLAYBACK_BUFFER_SECONDS + Math.min(0.45, state.jitterReserve));
    }
    const removable = i - from - Math.max(0, PAUSE_GUARD_FRAMES - state.zeroFrames);
    state.zeroFrames += i - from;
    if (removable <= 0) continue;
    const ahead = state.nextPlayTime - now + (i - begin) / TARGET_SR - state.jitterReserve;
    if (ahead <= 0.4) continue;
    const skip = Math.min(removable, Math.floor((ahead - 0.16) * TARGET_SR));
    if (i - skip > begin) schedulePcm(state, samples.subarray(begin, i - skip), begin, receivedAt, rawStart);
    state.silenceSavedFrames += skip;
    begin = i;
  }
  if (begin < samples.length) schedulePcm(state, samples.subarray(begin), begin, receivedAt, rawStart);
  else reportClientTiming(state, (state.nextPlayTime - now) * 1000, (state.rawNextPlayTime - now) * 1000);
  state.timing.frames += samples.length;
  updatePlaybackIndicator(state);
  return true;
}

function appendTranscript(state, speaker, event) {
  if (session !== state || !state.ready || typeof event.delta !== "string" || !event.delta) return;
  if (speaker === "output") observeCaptionTiming(state, event);
  const bubbles = state.captions[speaker];
  const start = Number.isFinite(event.start_ms) ? event.start_ms : null;
  const end = Number.isFinite(event.end_ms) ? event.end_ms : null;
  let bubble = bubbles.at(-1);
  // Captions have independent clocks and can overlap; the other speaker never
  // ends this speaker's bubble. Retain exact deltas, including spaces/repeats.
  if (!bubble || bubble.element.parentNode !== feed || (start !== null && bubble.end !== null && start > bubble.end + 1500)) {
    bubble = { text: "", start, end, fragments: [], element: pushMsg("", speaker === "output" ? "ai" : "user") };
    bubbles.push(bubble);
    if (bubbles.length > 100) bubbles.shift();
  }
  bubble.fragments.push({ delta: event.delta, start_ms: start, end_ms: end });
  // Bound caption metadata without discarding the visible transcript.
  if (bubble.fragments.length > 1000) bubble.fragments.shift();
  bubble.text += event.delta;
  if (start !== null) bubble.start = bubble.start === null ? start : Math.min(bubble.start, start);
  if (end !== null) bubble.end = bubble.end === null ? end : Math.max(bubble.end, end);
  bubble.element.textContent = `${speaker === "output" ? "AI" : "你"}：${bubble.text}`;
}

function provideRequestedLocation(state, event) {
  // This is requested only for an explicit operation that needs the phone's
  // current position. Never locate on connect, cache coordinates, or log them.
  const requestId = event.request_id;
  if (session !== state || !state.ready || state.ws.readyState !== WebSocket.OPEN
      || typeof requestId !== "string" || !/^[A-Za-z0-9_-]{1,128}$/.test(requestId)
      || state.locationRequests.has(requestId) || state.locationRequests.size >= 32) return;
  state.locationRequests.add(requestId);
  let replied = false;
  const reply = (coords) => {
    if (replied) return;
    replied = true;
    if (session !== state || !state.ready || state.ws.readyState !== WebSocket.OPEN) return;
    const payload = { type: "session.client_location", request_id: requestId };
    if (coords && Number.isFinite(coords.latitude) && Math.abs(coords.latitude) <= 90
        && Number.isFinite(coords.longitude) && Math.abs(coords.longitude) <= 180
        && Number.isFinite(coords.accuracy) && coords.accuracy >= 0) {
      Object.assign(payload, { lat: coords.latitude, lon: coords.longitude, accuracy: coords.accuracy });
    }
    try { state.ws.send(JSON.stringify(payload)); } catch { /* The operation's server timeout handles a lost connection. */ }
  };
  try {
    if (!navigator.geolocation?.getCurrentPosition) { reply(); return; }
    navigator.geolocation.getCurrentPosition((position) => reply(position?.coords), () => reply(),
      { timeout: 6000, maximumAge: 0, enableHighAccuracy: true });
  } catch { reply(); }
}

function enableMicrophone(state) {
  if (session !== state || state.ready) return;
  state.source = state.audioCtx.createMediaStreamSource(state.mediaStream);
  state.processor = state.audioCtx.createScriptProcessor(1024, 1, 1);
  state.processor.onaudioprocess = (event) => {
    if (session !== state || !state.ready || state.ws.readyState !== WebSocket.OPEN) return;
    // Never skip silence or pause input while the model speaks. A congested
    // connection must end as a whole rather than silently corrupting its clock.
    if (state.ws.bufferedAmount > MAX_INPUT_BUFFERED_BYTES) {
      pushMsg("网络拥塞：麦克风上传积压超过 1 MB，请检查网络后重新连接");
      stop("网络拥塞 · 点击光球重新连接", state);
      return;
    }
    const input = event.inputBuffer.getChannelData(0);
    state.inputLevel = sampleRms(input);
    state.inputSamples = state.inputLevel > 0.003 ? input.slice() : null;
    state.inputRate = state.audioCtx.sampleRate;
    state.inputSpectrum = null;
    state.inputAt = state.audioCtx.currentTime;
    state.ws.send(JSON.stringify({
      type: "session.input_audio.append",
      audio: int16ToBase64(floatTo24kPcm16(input, state.audioCtx.sampleRate)),
    }));
  };
  state.source.connect(state.processor);
  state.processor.connect(state.audioCtx.destination);
  state.ready = true;
  state.audioCtx.onstatechange = () => checkPlaybackClock(state);
  checkPlaybackClock(state);
  clearTimeout(state.readyTimeout);
  state.indicatorTimer = setInterval(() => updatePlaybackIndicator(state), 50);
  orb.title = state.wakeMode ? "结束对话并关闭唤醒" : "结束对话";
  orb.setAttribute("aria-label", orb.title);
  orb.classList.add("listening");
  statusEl.textContent = "Live 语音已就绪 · 可以随时说话或插话";
  if (state.wakeMode) playReadyCue(state);
  pushMsg("Live 语音助手已上线");
  updateMediaSession();
}

function finishVoiceSocket(state) {
  clearTimeout(state.closeTimeout);
  if (!state.ws) return;
  state.ws.onopen = state.ws.onmessage = state.ws.onerror = state.ws.onclose = null;
  try { state.ws.close(); } catch {}
}

function closeVoiceSocket(state) {
  if (!state.ws) return;
  if (!state.started || state.finalized || state.ws.readyState !== WebSocket.OPEN) { finishVoiceSocket(state); return; }
  // Live flushes and acknowledges session.close. Local capture/playback is
  // already stopped; only this old socket's close acknowledgement is accepted.
  state.ws.onopen = null;
  state.ws.onmessage = (message) => {
    if (typeof message.data !== "string") return;
    try { if (JSON.parse(message.data).type === "session.closed") { state.finalized = true; finishVoiceSocket(state); } } catch {}
  };
  state.ws.onerror = () => finishVoiceSocket(state);
  state.ws.onclose = () => finishVoiceSocket(state);
  state.closeTimeout = setTimeout(() => finishVoiceSocket(state), 15000);
  try { state.ws.send(JSON.stringify({ type: "session.close" })); } catch { finishVoiceSocket(state); }
}

function newSession(wakeMode) {
  return {
    wakeMode, worker: null, epoch: 0, standby: false, pending: 0,
    ready: false, started: false, finalized: false, ws: null, audioCtx: null, mediaStream: null, processor: null, source: null,
    activeSources: new Set(), nextPlayTime: 0, playbackStarted: false,
    inputLevel: 0, inputAt: -Infinity, inputSamples: null, inputRate: TARGET_SR, inputSpectrum: null,
    rawNextPlayTime: 0, rate: 1, zeroFrames: PAUSE_GUARD_FRAMES, silenceSavedFrames: 0, speedSavedSeconds: 0,
    lastArrivalMs: 0, lastPacketSeconds: 0, jitterReserve: 0,
    timing: { enabled: false, frames: 0, lastSoundEndMs: null, lastTextAt: null, lastTextEnd: null,
      lastPacketAt: null, maxGapMs: 0, lastPartEnd: null, voiceEndFrame: null,
      pendingHoles: 0, pendingMs: 0, underruns: 0, underrunMs: 0,
      texts: [], sounds: [], offsetMs: null, lastSentAt: -Infinity, lastPairSentAt: -Infinity },
    locationRequests: new Set(),
    captions: { input: [], output: [] },
  };
}

function playReadyCue(state) {
  // A short local cue on the same audio clock. It never queues or gates Live audio.
  const ctx = state.audioCtx, samples = new Float32Array(Math.round(TARGET_SR * 0.12));
  for (let i = 0; i < samples.length; i++) {
    samples[i] = 0.08 * Math.sin(2 * Math.PI * 740 * i / TARGET_SR) * Math.sin(Math.PI * i / samples.length) ** 2;
  }
  const cue = ctx.createBufferSource();
  cue.buffer = ctx.createBuffer(1, samples.length, TARGET_SR);
  cue.buffer.copyToChannel(samples, 0);
  cue.connect(ctx.destination);
  cue.onended = () => { cue.disconnect(); state.cue = null; };
  cue.start(ctx.currentTime);
  state.cue = cue;
}

function detachInput(state) {
  if (state.processor) { state.processor.onaudioprocess = null; state.processor.disconnect(); }
  state.source?.disconnect();
  state.processor = state.source = null;
}

function wakeFailed(state) {
  stop("本地唤醒不可用 · 点击光球可直接对话", state);
}

function bindDevices(state) {
  state.mediaStream.getTracks().forEach((track) => {
    track.onended = () => stop("麦克风已断开 · 点击光球重试", state);
  });
  const worker = state.worker;
  if (!worker) return;
  worker.onerror = worker.onmessageerror = () => wakeFailed(state);
  worker.onmessage = ({ data }) => {
    if (session !== state) return;
    if (data.type === "failed") return wakeFailed(state);
    if (data.type === "ready" && !state.epoch) return listenLocally(state);
    if (!state.standby || data.epoch !== state.epoch) return;
    if (data.type === "ack") state.pending = Math.max(0, state.pending - 1);
    if (data.type === "wake") activateLive(state);
  };
}

const IDLE_SLEEP_MS = 180000;

function resetIdleTimer(state) {
  clearTimeout(state.idleTimer);
  state.idleTimer = null;
  if (session !== state || !state.ready || !state.wakeMode || !state.worker) return;
  state.idleTimer = setTimeout(() => {
    if (session === state && state.ready && state.wakeMode && state.worker) {
      endConversation(state, "3 分钟无对话已自动休眠 · 说「你好，金豆」唤醒");
    }
  }, IDLE_SLEEP_MS);
}

let wakeEpoch = 0;
function listenLocally(state, statusText = "本地待命 · 说「你好，金豆」") {
  const ctx = state.audioCtx, epoch = state.epoch = ++wakeEpoch;
  clearTimeout(state.readyTimeout);
  try {
    state.worker.postMessage({ type: "listen", epoch });
    state.source = ctx.createMediaStreamSource(state.mediaStream);
    const size = 4096, maxPending = Math.ceil(1.5 * ctx.sampleRate / size);
    state.processor = ctx.createScriptProcessor(size, 1, 1);
    state.processor.onaudioprocess = (event) => {
      if (session !== state || !state.standby) return;
      if (state.pending >= maxPending) {
        stop("本地唤醒处理过慢 · 点击光球可直接对话", state);
        return;
      }
      const samples = event.inputBuffer.getChannelData(0).slice();
      state.pending++;
      try { state.worker.postMessage({ type: "pcm", epoch, rate: ctx.sampleRate, samples }, [samples.buffer]); }
      catch { wakeFailed(state); }
    };
    state.source.connect(state.processor);
    state.processor.connect(ctx.destination);
    state.standby = true;
    ctx.onstatechange = () => checkPlaybackClock(state);
    checkPlaybackClock(state);
    statusEl.textContent = statusText;
    orb.setAttribute("aria-label", "开始对话");
    orb.title = "开始对话";
    orb.classList.add("listening");
    renderWakeControl();
    updateMediaSession();
  } catch { wakeFailed(state); }
}

function activateLive(state) {
  if (session !== state || !state.standby) return;
  state.standby = false;
  state.wokeFromStandby = true;
  // Never replay wake audio. Only bridge.ready attaches a new uplink processor.
  detachInput(state);
  try { state.worker.postMessage({ type: "pause" }); }
  catch { wakeFailed(state); return; }
  orb.classList.remove("listening");
  orb.setAttribute("aria-label", "取消连接并关闭唤醒");
  orb.title = "取消连接并关闭唤醒";
  connectLive(state);
}

function endConversation(state, standbyNotice) {
  if (session !== state) return;
  if (!state.worker) { stop("会话已结束 · 点击光球重新连接", state); return; }
  // Stale socket callbacks and geolocation replies remain tied to the old state.
  const next = newSession(true);
  next.worker = state.worker;
  next.mediaStream = state.mediaStream;
  next.audioCtx = state.audioCtx;
  session = next;
  releaseConversation(state);
  bindDevices(next);
  listenLocally(next, standbyNotice);
}

async function start(wakeMode = false) {
  if (!authenticated || session) return;
  const state = newSession(wakeMode);
  session = state;
  renderWakeControl();
  orb.setAttribute("aria-label", "取消连接");
  orb.title = "取消连接";
  statusEl.textContent = "正在请求麦克风权限…";
  try {
    if (wakeMode && !window.Worker) { wakeFailed(state); return; }
    if (!navigator.mediaDevices?.getUserMedia) throw new Error("请通过 localhost 或 HTTPS 打开页面以使用麦克风");
    state.audioCtx = new (window.AudioContext || window.webkitAudioContext)({ latencyHint: "interactive" });
    await state.audioCtx.resume();
    if (session !== state) return;
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    });
    if (session !== state) { stream.getTracks().forEach((track) => track.stop()); return; }
    state.mediaStream = stream;
    if (wakeMode) {
      statusEl.textContent = "正在加载本地唤醒模型…";
      state.readyTimeout = setTimeout(() => wakeFailed(state), 90000);
      try { state.worker = new window.Worker("/jindou-worker.js?v=1", { type: "module" }); }
      catch { wakeFailed(state); return; }
    }
    bindDevices(state);
    if (!wakeMode) connectLive(state);
  } catch (error) {
    if (session === state) { pushMsg(`启动失败：${error.message}`); stop(`启动失败：${error.message}`, state); }
  }
}

// A delayed TCP segment stalls all following messages on that socket. If the
// stream stops advancing, ask a separate same-origin socket for missing audio.
// It never receives microphone data, captions, tool calls or a model session.
function closeRepair(repair) {
  if (!repair?.socket) return;
  clearTimeout(repair.timer);
  const socket = repair.socket;
  repair.socket = null;
  socket.onopen = socket.onmessage = socket.onerror = socket.onclose = null;
  try { socket.close(); } catch {}
  // Retain both sequence counters until the main socket catches up.
}

function armRepair(state, quiet = false) {
  const r = state.repair;
  if (!r?.socket || !r.ready || r.pending || !r.next) return;
  clearTimeout(r.timer);
  // Trigger repair promptly after a missed packet instead of waiting until
  // playback has already underrun, then back off when an idle poll is empty.
  const packetMs = (state.lastPacketSeconds || 0.1) * 1000;
  const delay = quiet ? 280 : Math.max(150, Math.min(240, Math.round(packetMs * 1.6)));
  r.timer = setTimeout(() => {
    if (session !== state || !state.ready || !r.socket || r.pending) return;
    r.pending = true;
    r.recoveredInBatch = 0;
    try { r.socket.send(JSON.stringify({ next: r.next })); }
    catch { closeRepair(r); }
  }, delay);
}

function receiveAudio(state, payload, sequence = null) {
  if (session !== state || !state.ready) return;
  const r = state.repair;
  if (!r) return playAudio(state, payload);
  // Main WebSocket delivery is ordered. Count even late originals so they
  // cannot replay a repaired syllable. Never skip an earlier missing packet.
  const primary = sequence === null;
  if ((primary ? r.primary++ : sequence) !== r.next) return;
  const scheduled = playAudio(state, payload);
  if (!primary && !scheduled) return;
  if (!primary) {
    r.recovered++;
    r.recoveredInBatch = (r.recoveredInBatch || 0) + 1;
  }
  r.next++;
  armRepair(state);
}

function openRepair(state, key) {
  if (!state.ready || !state.ima1 || state.repair || typeof key !== "string" || !key) return;
  let socket;
  try {
    socket = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/live/repair`);
  } catch { return; }
  const r = state.repair = { socket, primary: 0, next: 0, recovered: 0, recoveredInBatch: 0, ready: false, pending: false };
  socket.binaryType = "arraybuffer";
  socket.onopen = () => {
    if (session !== state || !state.ready) return closeRepair(r);
    try { socket.send(JSON.stringify({ key })); } catch { closeRepair(r); }
  };
  socket.onerror = socket.onclose = () => closeRepair(r);
  socket.onmessage = ({ data }) => {
    if (session !== state || !state.ready || !r.socket) return;
    try {
      if (typeof data !== "string") {
        if (r.pending && data.byteLength >= 14) receiveAudio(state, data.slice(4), new DataView(data).getUint32(0, true));
        return;
      }
      const e = JSON.parse(data);
      if (e.type === "ready" || e.type === "done") {
        r.ready = true;
        r.pending = false;
        armRepair(state, e.type === "done" && !r.recoveredInBatch);
      } else if (r.pending && Number.isInteger(e.seq) && typeof e.delta === "string") {
        receiveAudio(state, e.delta, e.seq);
      }
    } catch { closeRepair(r); }
  };
}

function connectLive(state) {
  try {
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const wakeQuery = state.wokeFromStandby ? "&wake=1" : "";
    state.ws = new WebSocket(`${proto}://${location.host}/ws/live?audio=ima1&repair=1${wakeQuery}`);
    state.ws.binaryType = "arraybuffer";
    renderWakeControl();
    statusEl.textContent = state.wakeMode ? "正在连接 Live · 听到提示音后请说话" : "正在连接 Live 语音服务…";
    state.readyTimeout = setTimeout(() => {
      if (session === state) { pushMsg("连接超时，请检查接口地址和密钥"); stop("连接超时 · 点击光球重试", state); }
    }, 25000);
    state.ws.onopen = () => { if (session === state && !state.wakeMode) statusEl.textContent = "正在等待 Live 语音服务就绪…"; };
    state.ws.onmessage = (message) => {
      if (session !== state) return;
      try {
        if (typeof message.data !== "string") {
          if (state.ima1) receiveAudio(state, message.data);
          return;
        }
        const event = JSON.parse(message.data);
        if (event.type === "session.started") state.started = true;
        else if (event.type === "bridge.ready") {
          state.started = true;
          state.ima1 = event.audio === "ima1";
          state.timing.enabled = event.client_timing === true;
          try { enableMicrophone(state); } catch { stop("麦克风启动失败 · 点击光球重试", state); }
          openRepair(state, event.repair);
          resetIdleTimer(state);
        }
        else if (event.type === "bridge.conversation.end" && state.ready) endConversation(state);
        else if (event.type === "bridge.web_sources" && state.ready) showWebSources(event.sources);
        else if (event.type === "bridge.error") {
          const text = event.error?.message || "语音服务连接失败";
          pushMsg(`连接失败：${text}`);
          stop(`连接失败：${text}`, state);
        } else if (event.type === "session.output_audio.delta" && typeof event.delta === "string" && event.delta) {
          receiveAudio(state, event.delta);
        }
        else if (event.type === "bridge.location.request") provideRequestedLocation(state, event);
        else if (event.type === "session.input_transcript.delta") { resetIdleTimer(state); appendTranscript(state, "input", event); }
        else if (event.type === "session.output_transcript.delta") { resetIdleTimer(state); appendTranscript(state, "output", event); }
        else if (event.type === "session.closed") { state.finalized = true; stop("会话已结束 · 点击光球重新连接", state); }
        else if (event.type === "error") pushMsg(`语音服务错误：${event.error?.message || "未知错误"}`);
      } catch (error) { pushMsg(`处理语音消息失败：${error.message}`); }
    };
    state.ws.onerror = () => {
      if (session === state) { pushMsg("语音连接失败，请检查服务是否正在运行"); stop("连接失败 · 点击光球重试", state); }
    };
    state.ws.onclose = (event) => {
      if (session !== state) return;
      stop("已断开 · 点击光球重新连接", state);
      if (event.code === 4401) requireLogin("登录已失效，请重新输入访问码");
    };
  } catch (error) {
    if (session === state) { pushMsg(`启动失败：${error.message}`); stop(`启动失败：${error.message}`, state); }
  }
}

function releaseConversation(state) {
  state.ready = state.standby = false;
  closeRepair(state.repair);
  clearTimeout(state.readyTimeout);
  clearTimeout(state.idleTimer);
  state.idleTimer = null;
  clearInterval(state.indicatorTimer);
  clearTimeout(state.resumeTimeout);
  if (state.audioCtx) state.audioCtx.onstatechange = null;
  detachInput(state);
  stopPlayback(state);
  if (state.cue) {
    state.cue.onended = null;
    try { state.cue.stop(); } catch { /* The audio device may have already closed. */ }
    state.cue.disconnect();
  }
  closeVoiceSocket(state);
  orb.classList.remove("listening", "speaking");
  voiceMatter?.reset();
}

function stop(message = "已断开 · 点击光球重新连接", expected = session) {
  if (expected && session !== expected) return;
  const state = session;
  session = null;
  if (state) {
    releaseConversation(state);
    state.worker?.terminate();
    state.mediaStream?.getTracks().forEach((track) => { track.onended = null; track.stop(); });
    if (state.audioCtx && state.audioCtx.state !== "closed") state.audioCtx.close().catch(() => {});
  }
  orb.setAttribute("aria-label", "开始对话");
  orb.title = "开始对话";
  renderWakeControl();
  statusEl.textContent = message;
  updateMediaSession();
}

toggleScrollBtn.onclick = () => {
  autoScroll = !autoScroll;
  toggleScrollBtn.textContent = `自动滚动: ${autoScroll ? "开" : "关"}`;
};
document.getElementById("clearLogs").onclick = () => { termBody.textContent = ""; };

function disconnectLogStream() {
  clearTimeout(logRetry);
  logRetry = null;
  const socket = logSocket;
  logSocket = null;
  if (socket) { socket.onclose = socket.onmessage = null; try { socket.close(); } catch {} }
}

function connectLogStream() {
  if (!authenticated || logSocket) return;
  const proto = location.protocol === "https:" ? "wss" : "ws";
  const socket = new WebSocket(`${proto}://${location.host}/ws/logs`);
  logSocket = socket;
  socket.onmessage = (event) => {
    if (!authenticated || logSocket !== socket) return;
    try {
      const { ts, level, source, message } = JSON.parse(event.data);
      const line = document.createElement("div"), timestamp = document.createElement("span"), label = document.createElement("span");
      line.className = "log-line";
      timestamp.className = "log-time";
      timestamp.textContent = `[${ts}] `;
      label.className = ["INFO", "TOOL", "OK", "ERR"].includes(level) ? `lvl-${level}` : "";
      label.textContent = `[${level}][${source}] `;
      line.appendChild(timestamp);
      line.appendChild(label);
      line.appendChild(document.createTextNode(String(message)));
      termBody.appendChild(line);
      while (termBody.children.length > 500) termBody.firstElementChild.remove();
      if (autoScroll && !logScrollFrame) {
        if (typeof requestAnimationFrame === "function") {
          logScrollFrame = requestAnimationFrame(() => { logScrollFrame = null; termBody.scrollTop = termBody.scrollHeight; });
        } else {
          termBody.scrollTop = termBody.scrollHeight;
        }
      }
    } catch { /* A malformed log record must not break the stream. */ }
  };
  socket.onclose = (event) => {
    if (logSocket !== socket) return;
    logSocket = null;
    if (event.code === 4401) requireLogin("登录已失效，请重新输入访问码");
    else if (authenticated) logRetry = setTimeout(connectLogStream, 2000);
  };
}

orb.onclick = () => {
  if (!session) return start();
  if (session.standby) return activateLive(session);
  stop();
};
wakeControl.onclick = () => {
  if (!session) return start(true);
  if (!session.wakeMode) return;
  if (session.ws) return endConversation(session);
  stop("已关闭唤醒 · 点击光球开始对话");
};
registerMediaControls();
window.addEventListener("pagehide", () => {
  authenticated = false; stop(); disconnectLogStream();
  voiceMatter?.destroy(); voiceMatter = null;
});
window.addEventListener("pageshow", mountVoiceMatter);
mountVoiceMatter();
setAccessControls();
(function initThemeSync() {
  const STORAGE_KEY = "tesla_gpt_theme";
  const MODES = ["auto", "light", "dark"];
  const LABELS = { auto: "主题: 自动", light: "主题: 浅色", dark: "主题: 深色" };
  const mq = window.matchMedia?.("(prefers-color-scheme: light)");
  const btn = document.getElementById("themeToggle");
  const meta = document.getElementById("themeColorMeta");
  let mode = "auto";
  try {
    const saved = localStorage.getItem(STORAGE_KEY);
    if (MODES.includes(saved)) mode = saved;
  } catch {}
  function apply() {
    const resolved = mode === "auto" ? (mq?.matches ? "light" : "dark") : mode;
    if (mode === "auto") delete document.documentElement.dataset.theme;
    else document.documentElement.dataset.theme = mode;
    document.documentElement.dataset.resolvedTheme = resolved;
    if (meta) meta.setAttribute("content", resolved === "light" ? "#f3f5f8" : "#0b0e14");
    if (btn) btn.textContent = LABELS[mode];
  }
  btn?.addEventListener("click", () => {
    mode = MODES[(MODES.indexOf(mode) + 1) % MODES.length];
    try { localStorage.setItem(STORAGE_KEY, mode); } catch {}
    apply();
  });
  mq?.addEventListener?.("change", () => { if (mode === "auto") apply(); });
  apply();
})();

fetch("/api/auth/status", { credentials: "same-origin", cache: "no-store" })
  .then(async (response) => {
    if (!response.ok) throw new Error("无法连接服务，请确认服务已启动");
    const data = await response.json();
    if (data.authenticated) await afterLogin();
    else requireLogin();
  })
  .catch((error) => requireLogin(error.message));
