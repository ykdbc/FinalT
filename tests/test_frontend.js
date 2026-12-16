const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const test = require('node:test');
const vm = require('node:vm');
const source = readFileSync(join(__dirname, '../web/app.js'), 'utf8');
const html = readFileSync(join(__dirname, '../web/index.html'), 'utf8');
const matterSource = readFileSync(join(__dirname, '../web/voice-matter.js'), 'utf8');
const flush = async () => { for (let i = 0; i < 5; i++) await new Promise(setImmediate); };
const deferred = () => { let resolve, reject; const promise = new Promise((a, b) => { resolve = a; reject = b; }); return { promise, resolve, reject }; };

class Element {
  constructor(id = '') {
    this.id = id; this.children = []; this.value = ''; this.disabled = false; this.hidden = false; this.type = 'text';
    this._classes = new Set(); this._text = ''; this.attributes = new Map(); this.listeners = new Map();
    this.clientWidth = this.clientHeight = 164;
    this.classList = {
      add: (...names) => names.forEach((name) => this._classes.add(name)),
      remove: (...names) => names.forEach((name) => this._classes.delete(name)),
      contains: (name) => this._classes.has(name),
      toggle: (name, yes) => { if (yes) this._classes.add(name); else this._classes.delete(name); },
    };
  }
  setAttribute(name, value) { this.attributes.set(name, value); }
  getAttribute(name) { return this.attributes.get(name); }
  addEventListener(name, fn) { this.listeners.set(name, fn); }
  removeEventListener(name, fn) { if (this.listeners.get(name) === fn) this.listeners.delete(name); }
  set className(value) { this._classes = new Set(value.split(' ').filter(Boolean)); }
  get className() { return [...this._classes].join(' '); }
  set textContent(value) { this._text = value; this.children = []; }
  get textContent() { return this._text; }
  appendChild(child) { child.parent = child.parentNode = this; this.children.push(child); }
  prepend(child) { child.parent = child.parentNode = this; this.children.unshift(child); }
  remove() { this.parent.children = this.parent.children.filter((child) => child !== this); this.parentNode = null; }
  get firstElementChild() { return this.children[0]; }
  get lastElementChild() { return this.children.at(-1); }
}

function harness({ authenticated = false, getUserMedia, request, outputSupported = true, mediaSessionSupported = true, geolocation } = {}) {
  const elements = new Map();
  for (const tag of html.matchAll(/<[^>]+\bid="([^"]+)"[^>]*>/g)) {
    const el = new Element(tag[1]);
    el.type = tag[0].match(/\btype="([^"]+)"/)?.[1] || 'text';
    elements.set(el.id, el);
  }
  elements.get('orb').appendChild(elements.get('voiceMatter'));
  const visualInstances = [], windowListeners = new Map();
  const calls = [], sockets = [], contexts = [], streams = [], players = [], outputStreams = [], navigations = [], timers = new Map(), intervals = new Map();
  const mediaActions = new Map();
  const mediaSession = { metadata: null, playbackState: 'none', setActionHandler: (name, handler) => mediaActions.set(name, handler) };
  let mediaCalls = 0, timerId = 0, clockMs = 0;
  function stream() {
    const track = { stopped: false, stop() { this.stopped = true; } };
    const value = { track, getTracks: () => [track] }; streams.push(value); return value;
  }
  const workers = [];
  class FakeWorker {
    constructor(url, options) { this.url = url; this.options = options; this.sent = []; workers.push(this); }
    postMessage(data, transfer) { this.sent.push({ data, transfer }); }
    message(data) { this.onmessage?.({ data }); }
    terminate() { this.terminated = true; }
  }
  class FakeWebSocket {
    static OPEN = 1;
    constructor(url) { this.url = url; this.readyState = 0; this.sent = []; this.closed = false; this.bufferedAmount = 0; sockets.push(this); }
    open() { this.readyState = 1; this.onopen?.({}); }
    send(value) { this.sent.push(JSON.parse(value)); }
    close() { this.readyState = 3; this.closed = true; }
    message(data) { this.onmessage?.({ data: JSON.stringify(data) }); }
    end(code = 1000) { this.readyState = 3; this.onclose?.({ code }); }
  }
  class AudioNode {
    constructor() { this.connections = []; }
    connect(destination) { this.connections.push(destination); }
    disconnect() { this.disconnected = true; this.connections = []; }
    start(at) { this.startTime = at; } stop() { this.stopped = true; }
  }
  class FakeAudio {
    constructor() { players.push(this); }
  }
  class FakeAudioContext {
    constructor(options) {
      this.currentTime = 1; this.sampleRate = 48000; this.state = 'suspended'; this.nodes = []; this.destination = {};
      this.options = options;
      if (!outputSupported) this.createMediaStreamDestination = undefined;
      contexts.push(this);
    }
    resume() { this.state = 'running'; return Promise.resolve(); }
    close() { this.state = 'closed'; return Promise.resolve(); }
    createMediaStreamSource() { const node = new AudioNode(); this.nodes.push(node); return node; }
    createScriptProcessor(size) { const node = new AudioNode(); this.processor = node; this.processorSize = size; return node; }
    createBuffer(channels, length, rate) { return { duration: length / rate, samples: null, copyToChannel(samples) { this.samples = samples.slice(); } }; }
    createBufferSource() { const node = new AudioNode(); node.playbackRate = { value: 1 }; this.nodes.push(node); return node; }
    createMediaStreamDestination() {
      const node = new AudioNode(), track = { stopped: false, stop() { this.stopped = true; } };
      node.stream = { track, getTracks: () => [track] };
      outputStreams.push(node.stream); this.outputDestination = node; return node;
    }
    advance(time) {
      this.currentTime = time;
      for (const node of this.nodes) {
        if (!node.ended && node.startTime !== undefined && (node.stopped || node.startTime + node.buffer.duration / node.playbackRate.value <= time)) {
          node.ended = true; node.onended?.();
        }
      }
      for (const callback of intervals.values()) callback();
    }
  }
  const cfg = Object.fromEntries([...elements.keys()].map((key) => [key, { value: '', configured: false }]));
  const response = (status, data) => ({ status, ok: status >= 200 && status < 300, json: async () => data });
  const context = vm.createContext({
    URL,
    document: { getElementById: (id) => { assert.ok(elements.has(id), `missing DOM element: ${id}`); return elements.get(id); }, createElement: () => new Element(), createTextNode: (text) => ({ textContent: text }) },
    window: { Worker: FakeWorker, AudioContext: FakeAudioContext, Audio: FakeAudio, MediaMetadata: class { constructor(metadata) { Object.assign(this, metadata); } },
      addEventListener(name, fn) { windowListeners.set(name, fn); },
      createVoiceMatter(canvas, provider) {
        const instance = { canvas, provider, resets: 0, destroyed: false, reset() { this.resets++; }, destroy() { this.destroyed = true; } };
        visualInstances.push(instance); return instance;
      },
    },
    navigator: { ...(mediaSessionSupported ? { mediaSession } : {}), ...(geolocation ? { geolocation } : {}), mediaDevices: { getUserMedia: () => { mediaCalls++; return getUserMedia ? getUserMedia(stream) : Promise.resolve(stream()); } } },
    location: { protocol: 'http:', host: 'localhost:8000', assign: (url) => navigations.push(url) }, WebSocket: FakeWebSocket,
    fetch: async (url, options = {}) => {
      calls.push({ url, options });
      if (request) { const result = await request(url, options, response); if (result) return result; }
      if (url === '/api/auth/status') return response(200, { authenticated });
      if (url === '/api/config') return response(200, cfg);
      return response(200, { ok: true });
    },
    setTimeout: (fn) => { timers.set(++timerId, fn); return timerId; }, clearTimeout: (id) => timers.delete(id),
    setInterval: (fn) => { intervals.set(++timerId, fn); return timerId; }, clearInterval: (id) => intervals.delete(id),
    performance: { now: () => clockMs },
    atob: (value) => Buffer.from(value, 'base64').toString('binary'), btoa: (value) => Buffer.from(value, 'binary').toString('base64'),
    console,
  });
  vm.runInContext(source, context);
  return {
    context, calls, sockets, contexts, streams, workers, players, outputStreams, mediaSession, mediaActions, navigations, timers, intervals, elements, visualInstances, windowListeners,
    time: (ms) => { clockMs = ms; },
    messages: () => elements.get("feed").children.map((el) => el.textContent),
    mediaCalls: () => mediaCalls, run: (code) => vm.runInContext(code, context),
    voice: () => sockets.findLast((socket) => new URL(socket.url).pathname === '/ws/live'),
    logs: () => sockets.findLast((socket) => socket.url.endsWith('/ws/logs')),
  };
}

async function readyVoice(h, clientTiming = false) {
  await h.run('start()');
  const socket = h.voice(); socket.open(); socket.message({ type: 'session.started' }); socket.message({ type: 'bridge.ready', client_timing: clientTiming });
  return socket;
}

test('web sources are clickable, isolated text links alongside streaming captions', async () => {
  const h = harness({ authenticated: true }); await flush();
  const socket = await readyVoice(h);
  socket.message({ type: 'session.output_transcript.delta', delta: '查到' });
  const unsafeTitle = '<img src=x onerror=alert(1)>';
  socket.message({ type: 'bridge.web_sources', sources: [
    { title: unsafeTitle, url: 'https://example.org/page?a=1&b=2' },
    { title: '重复', url: 'https://EXAMPLE.org/page?a=1&b=2' },
    { title: {}, url: 'http://source.example' },
  ] });
  socket.message({ type: 'session.output_transcript.delta', delta: '了' });
  const [row, caption] = h.elements.get('feed').children;
  assert.equal(caption.textContent, 'AI：查到了');
  assert.equal(row.classList.contains('web-sources'), true);
  assert.deepEqual(row.children.map(a => a.href), ['https://example.org/page?a=1&b=2', 'http://source.example/']);
  assert.equal(row.children[0].textContent, '[1] ' + unsafeTitle);
  assert.equal(row.children[1].textContent, '[2] source.example');
  for (const a of row.children) {
    assert.equal(a.children.length, 0);
    assert.equal(a.target, '_blank');
    assert.equal(a.rel, 'noopener noreferrer');
  }
});

test('invalid web sources and events outside the current ready session leave no citation row', async () => {
  const h = harness({ authenticated: true }); await flush();
  await h.run('start()');
  const socket = h.voice(); socket.open();
  const valid = { type: 'bridge.web_sources', sources: [{ url: 'https://example.org/' }] };
  socket.message(valid);
  assert.equal(h.elements.get('feed').children.length, 0);
  socket.message({ type: 'bridge.ready' });
  const before = h.messages();
  const invalid = ['javascript:alert(1)', 'data:text/html,x', 'file:///x', '//example.org', '/page', 'https://',
    'https://a:b@example.org', 'https://example.org/\nfoo', 'https:\\example.org', 10, null];
  for (const sources of [null, {}, 'bad', [null, {}, ...invalid.map(url => ({ url }))]]) {
    socket.message({ type: 'bridge.web_sources', sources });
  }
  assert.deepEqual(h.messages(), before);
  const late = socket.onmessage;
  h.run('stop()');
  late({ data: JSON.stringify(valid) });
  assert.deepEqual(h.messages(), before);
});

test('before login no configuration, log stream, or microphone is accessed', async () => {
  const h = harness(); await flush();
  assert.deepEqual(h.calls.map((call) => call.url), ['/api/auth/status']);
  assert.equal(h.sockets.length, 0);
  await h.run('start()');
  await h.elements.get('manageTesla').onclick();
  assert.deepEqual(h.calls.map((call) => call.url), ['/api/auth/status']);
  assert.deepEqual(h.navigations, []);
  assert.equal(h.mediaCalls(), 0);
  assert.equal(h.elements.get('orb').disabled, true);
  assert.equal(h.elements.get('authMask').classList.contains('open'), true);
});

test('text endpoint and both model settings save separately from the official voice credentials', async () => {
  const cfg = {
    OPENAI_BASE_URL: { value: 'https://api.openai.com/v1' },
    OPENAI_API_KEY: { configured: true, masked: '****' },
    TEXT_BASE_URL: { value: 'https://text.example/v1' },
    TEXT_API_KEY: { configured: true, masked: '****' },
    LIVE_MODEL: { value: 'gpt-live-1.1' },
    LIVE_BACKEND_MODEL: { value: 'gpt-6.2-astra' },
    ROUTER_MODEL: { value: 'gpt-6.2-astra' },
  };
  const posts = [];
  const h = harness({ authenticated: true, request: async (url, options, reply) => {
    if (url !== '/api/config') return null;
    if (options.method !== 'POST') return reply(200, cfg);
    posts.push(JSON.parse(options.body));
    return reply(200, { ok: true });
  } });
  await flush();
  const key = h.elements.get('TEXT_API_KEY');
  assert.equal(key.type, 'password');
  assert.match(key.placeholder, /留空保持不变/);
  await h.run('saveSettings()');
  assert.equal(posts[0].TEXT_API_KEY, '');
  key.value = 'new-text-key';
  await h.run('saveSettings()');
  assert.equal(key.value, '');
  assert.equal(posts[1].TEXT_API_KEY, 'new-text-key');
  assert.equal(posts[1].OPENAI_API_KEY, '');
  for (const name of ['TEXT_BASE_URL', 'OPENAI_BASE_URL', 'LIVE_MODEL', 'LIVE_BACKEND_MODEL', 'ROUTER_MODEL']) {
    assert.equal(posts[1][name], cfg[name].value);
  }
});

test('Tesla authorization saves entered credentials before navigating and clears secret fields', async () => {
  const target = 'https://auth.tesla.cn/oauth2/v3/authorize?state=random';
  const h = harness({ authenticated: true, request: async (url, options, reply) => url === '/auth/tesla/start' ? reply(200, { authorization_url: target }) : null });
  await flush();
  h.elements.get('TESLA_CLIENT_ID').value = 'my-client';
  h.elements.get('TESLA_CLIENT_SECRET').value = 'my-secret';
  await h.elements.get('connectTesla').onclick();
  const saved = h.calls.find((call) => call.url === '/api/config' && call.options.method === 'POST');
  assert.equal(JSON.parse(saved.options.body).TESLA_CLIENT_SECRET, 'my-secret');
  assert.ok(h.calls.indexOf(saved) < h.calls.findIndex((call) => call.url === '/auth/tesla/start'));
  assert.deepEqual(h.navigations, [target]);
  assert.equal(h.elements.get('TESLA_CLIENT_SECRET').value, '');
});

test('failed settings persistence prevents Tesla authorization and navigation', async () => {
  const h = harness({ authenticated: true, request: async (url, options, reply) => url === '/api/config' && options.method === 'POST' ? reply(500, { detail: '无法保存配置' }) : null });
  await flush();
  await h.elements.get('connectTesla').onclick();
  assert.equal(h.calls.some((call) => call.url === '/auth/tesla/start'), false);
  assert.deepEqual(h.navigations, []);
  assert.match(h.elements.get('settingsError').textContent, /无法保存配置/);
  assert.equal(h.elements.get('connectTesla').disabled, false);
});

test('Tesla authorization management saves credentials before navigating and clears secret fields', async () => {
  const target = 'https://auth.tesla.cn/user/revoke/consent?revoke_client_id=my-client&back_url=https%3A%2F%2Ftesla.example%2Fauth%2Ftesla%2Freturn';
  const h = harness({ authenticated: true, request: async (url, options, reply) => url === '/auth/tesla/manage' ? reply(200, { management_url: target }) : null });
  await flush();
  h.elements.get('TESLA_CLIENT_ID').value = 'my-client';
  h.elements.get('TESLA_CLIENT_SECRET').value = 'my-secret';
  await h.elements.get('manageTesla').onclick();
  const saved = h.calls.find((call) => call.url === '/api/config' && call.options.method === 'POST');
  assert.equal(JSON.parse(saved.options.body).TESLA_CLIENT_ID, 'my-client');
  assert.ok(h.calls.indexOf(saved) < h.calls.findIndex((call) => call.url === '/auth/tesla/manage'));
  assert.equal(h.calls.find((call) => call.url === '/auth/tesla/manage').options.method, 'POST');
  assert.deepEqual(h.navigations, [target]);
  assert.equal(h.elements.get('TESLA_CLIENT_SECRET').value, '');
  assert.equal(h.elements.get('manageTesla').disabled, false);
});

test('failed settings persistence prevents Tesla authorization management and navigation', async () => {
  const h = harness({ authenticated: true, request: async (url, options, reply) => url === '/api/config' && options.method === 'POST' ? reply(500, { detail: '无法保存配置' }) : null });
  await flush();
  h.elements.get('TESLA_CLIENT_SECRET').value = 'unsaved-secret';
  await h.elements.get('manageTesla').onclick();
  assert.equal(h.calls.some((call) => call.url === '/auth/tesla/manage'), false);
  assert.deepEqual(h.navigations, []);
  assert.match(h.elements.get('settingsError').textContent, /无法保存配置/);
  assert.equal(h.elements.get('TESLA_CLIENT_SECRET').value, 'unsaved-secret');
  assert.equal(h.elements.get('manageTesla').disabled, false);
});

test('Tesla authorization management errors are shown without navigation or a success claim', async () => {
  const h = harness({ authenticated: true, request: async (url, options, reply) => url === '/auth/tesla/manage' ? reply(503, { detail: 'Tesla 应用尚未配置' }) : null });
  await flush();
  h.elements.get('settingsError').textContent = 'previous error';
  await h.elements.get('manageTesla').onclick();
  assert.deepEqual(h.navigations, []);
  assert.match(h.elements.get('settingsError').textContent, /Tesla 应用尚未配置/);
  assert.doesNotMatch(h.elements.get('settingsError').textContent, /previous error|已撤销/);
  assert.equal(h.elements.get('manageTesla').disabled, false);
});

test('invalid access code keeps controls locked and displays the server error', async () => {
  const h = harness({ request: async (url, options, reply) => url === '/api/auth/login' ? reply(401, { detail: '访问码错误' }) : null });
  await flush(); h.elements.get('accessToken').value = 'bad-code';
  await h.elements.get('authForm').onsubmit({ preventDefault() {} });
  assert.equal(h.elements.get('authError').textContent, '访问码错误');
  assert.equal(h.elements.get('orb').disabled, true);
  assert.equal(h.sockets.length, 0);
});

test('a successful login uses the cookie session and discards the entered access code', async () => {
  const h = harness(); await flush(); h.elements.get('accessToken').value = 'my-access-code';
  await h.elements.get('authForm').onsubmit({ preventDefault() {} });
  assert.equal(h.elements.get('orb').disabled, false);
  assert.equal(h.elements.get('accessToken').value, '');
  assert.equal(h.elements.get('authMask').classList.contains('open'), false);
  assert.equal(h.logs().url, 'ws://localhost:8000/ws/logs');
  const login = h.calls.find((call) => call.url === '/api/auth/login');
  assert.equal(login.options.credentials, 'same-origin');
  assert.equal(JSON.parse(login.options.body).token, 'my-access-code');
});

test('concurrent starts acquire one microphone and wait for bridge.ready before sending', async () => {
  const h = harness({ authenticated: true }); await flush();
  await Promise.all([h.run('start()'), h.run('start()')]);
  assert.equal(h.mediaCalls(), 1);
  const socket = h.voice(); socket.open();
  assert.equal(h.contexts[0].processor, undefined);
  assert.match(h.elements.get('status').textContent, /等待/);
  socket.message({ type: 'session.started' });
  assert.equal(h.contexts[0].processor, undefined);
  socket.message({ type: 'bridge.ready' });
  const processor = h.contexts[0].processor;
  assert.ok(processor);
  processor.onaudioprocess({ inputBuffer: { getChannelData: () => new Float32Array(1024) } });
  assert.equal(socket.sent[0].type, 'session.input_audio.append');
  assert.equal(h.contexts[0].processorSize, 1024);
});

test('microphone permission rejection closes its AudioContext and permits retry', async () => {
  let rejected = false;
  const h = harness({ authenticated: true, getUserMedia: (stream) => {
    if (!rejected) { rejected = true; return Promise.reject(new Error('denied')); }
    return Promise.resolve(stream());
  } }); await flush();
  await h.run('start()');
  assert.equal(h.contexts[0].state, 'closed');
  assert.equal(h.run('session'), null);
  await readyVoice(h);
  assert.equal(h.mediaCalls(), 2);
  assert.equal(h.contexts[1].state, 'running');
});

test('cancelled permission requests stop a late stream without disturbing the new session', async () => {
  const permission = deferred(); let first = true, lateStream;
  const h = harness({ authenticated: true, getUserMedia: (stream) => {
    if (first) { first = false; lateStream = stream(); return permission.promise; }
    return Promise.resolve(stream());
  } }); await flush();
  const pending = h.run('start()'); await flush(); h.run('stop()');
  const current = await readyVoice(h);
  permission.resolve(lateStream); await pending;
  assert.equal(lateStream.track.stopped, true);
  assert.equal(current.closed, false);
  assert.equal(h.contexts[1].state, 'running');
});

test('an old websocket close callback cannot terminate a replacement session', async () => {
  const h = harness({ authenticated: true }); await flush();
  const oldSocket = await readyVoice(h), oldClose = oldSocket.onclose;
  h.run('stop()'); const current = await readyVoice(h);
  oldClose({ code: 1000 });
  assert.equal(current.closed, false);
  assert.equal(h.streams[1].track.stopped, false);
  assert.equal(h.elements.get('orb').getAttribute('aria-label'), '结束对话');
});

test('bridge initialization errors release the microphone and preserve the error in the UI', async () => {
  const h = harness({ authenticated: true }); await flush(); await h.run('start()');
  h.voice().open(); h.voice().message({ type: 'bridge.error', error: { message: '配置缺少 OpenAI Key' } });
  assert.equal(h.streams[0].track.stopped, true);
  assert.equal(h.contexts[0].state, 'closed');
  assert.equal(h.voice().closed, true);
  assert.match(h.elements.get('status').textContent, /配置缺少 OpenAI Key/);
});

function pcm(duration = 0.1, amplitude = 0) {
  const buffer = Buffer.alloc(Math.round(24000 * duration) * 2);
  for (let i = 0; i < buffer.length; i += 2) buffer.writeInt16LE(amplitude, i);
  return buffer.toString('base64');
}
function output(socket, duration = 0.1, amplitude = 0) { socket.message({ type: 'session.output_audio.delta', delta: pcm(duration, amplitude) }); }
function closeTo(actual, expected) { assert.ok(Math.abs(actual - expected) < 1e-8, `${actual} != ${expected}`); }
function playbackNodes(ctx) { return ctx.nodes.filter((node) => node.startTime !== undefined); }
function input(h, value = 0) {
  h.contexts.at(-1).processor.onaudioprocess({ inputBuffer: { getChannelData: () => new Float32Array(1024).fill(value) } });
}
function assertOnlyLiveMessages(socket) {
  assert.ok(socket.sent.every((event) => ['session.input_audio.append', 'session.close'].includes(event.type)));
}

async function standby(h) {
  await h.elements.get('wakeControl').onclick();
  const worker = h.workers.at(-1);
  worker.message({ type: 'ready' });
  const { type, epoch } = worker.sent.at(-1).data;
  assert.equal(type, 'listen');
  assert.ok(Number.isInteger(epoch) && epoch > 0);
  return { worker, epoch };
}

test('wake monitoring requires explicit opt-in and never opens Live or sends standby PCM to the server', async () => {
  const locked = harness(); await flush();
  assert.equal(locked.elements.get('wakeControl').hidden, true);
  await locked.elements.get('wakeControl').onclick();
  assert.equal(locked.mediaCalls(), 0);
  const h = harness({ authenticated: true }); await flush();
  const button = h.elements.get('wakeControl');
  assert.equal(button.hidden, false);
  assert.match(button.textContent, /你好，金豆/);
  assert.equal(h.mediaCalls(), 0);
  assert.equal(h.workers.length, 0);
  const priorFetchCount = h.calls.length;
  const { worker, epoch } = await standby(h);
  assert.match(worker.url, /^\/jindou-worker\.js/);
  assert.equal(worker.options.type, 'module');
  assert.equal(h.visualInstances[0].provider().phase, 'listening');
  assert.match(h.elements.get('status').textContent, /本地待命/);
  assert.equal(button.textContent, '关闭唤醒');
  const ctx = h.contexts[0], samples = new Float32Array(ctx.processorSize).fill(0.25);
  for (let n = 0; n < 50; n++) {
    ctx.processor.onaudioprocess({ inputBuffer: { getChannelData: () => samples } });
    const { data, transfer } = worker.sent.at(-1);
    assert.equal(data.type, 'pcm');
    assert.equal(data.rate, ctx.sampleRate);
    assert.equal(data.epoch, epoch);
    assert.notEqual(data.samples.buffer, samples.buffer);
    assert.deepEqual(data.samples, samples);
    assert.equal(transfer[0], data.samples.buffer);
    worker.message({ type: 'ack', epoch });
  }
  assert.equal(h.calls.length, priorFetchCount);
  assert.equal(h.voice(), undefined);
  assert.deepEqual(h.logs().sent, []);
  assert.equal(h.timers.size, 0);
  button.onclick();
  assert.equal(h.run('session'), null);
  assert.equal(worker.terminated, true);
  assert.equal(ctx.state, 'closed');
  assert.equal(h.streams[0].track.stopped, true);
});

test('wake switches once to fresh duplex PCM after bridge.ready and returns locally without reopening the mic', async () => {
  const h = harness({ authenticated: true }); await flush();
  const { worker, epoch } = await standby(h);
  const ctx = h.contexts[0], monitor = ctx.processor, staleInput = monitor.onaudioprocess;
  input(h, 0.75);
  worker.message({ type: 'wake', epoch: epoch + 1 });
  assert.equal(h.voice(), undefined);
  worker.message({ type: 'wake', epoch });
  worker.message({ type: 'wake', epoch });
  worker.message({ type: 'ready' });
  assert.equal(h.sockets.filter(s => new URL(s.url).pathname === '/ws/live').length, 1);
  assert.equal(worker.sent.at(-1).data.type, 'pause');
  assert.equal(monitor.onaudioprocess, null);
  assert.equal(monitor.disconnected, true);
  staleInput({});
  const socket = h.voice(), oldMessage = socket.onmessage;
  socket.open(); socket.message({ type: 'session.started' });
  assert.deepEqual(socket.sent, []);
  assert.equal(playbackNodes(ctx).length, 0);
  socket.message({ type: 'bridge.ready' });
  socket.message({ type: 'bridge.ready' });
  assert.equal(playbackNodes(ctx).length, 1, 'a single local ready cue');
  assert.deepEqual(socket.sent, []);
  assert.notEqual(ctx.processor, monitor);
  assert.equal(ctx.processorSize, 1024);
  assert.equal(h.elements.get('wakeControl').textContent, '回到待命');
  assert.equal(h.mediaSession.playbackState, 'playing');
  output(socket, 1, 10000);
  input(h, 0.25);
  input(h, 0);
  assert.equal(socket.sent.length, 2);
  assert.equal(socket.sent[0].type, 'session.input_audio.append');
  assert.equal(Buffer.from(socket.sent[0].audio, 'base64').readInt16LE(0), 8191);
  assert.equal(worker.sent.at(-1).data.type, 'pause');
  const oldUpload = ctx.processor.onaudioprocess;
  socket.message({ type: 'bridge.conversation.end' });
  assert.equal(socket.sent.at(-1).type, 'session.close');
  assert.equal(h.run('session.standby'), true);
  assert.equal(h.mediaSession.playbackState, 'paused');
  assert.equal(h.intervals.size, 0);
  assert.ok(playbackNodes(ctx).every(node => node.stopped));
  const nextEpoch = worker.sent.at(-1).data.epoch;
  assert.ok(nextEpoch > epoch);
  oldUpload({});
  oldMessage({ data: JSON.stringify({ type: 'bridge.conversation.end' }) });
  worker.message({ type: 'wake', epoch });
  assert.equal(h.run('session.standby'), true);
  input(h, 0.5);
  assert.equal(worker.sent.at(-1).data.epoch, nextEpoch);
  assert.equal(socket.sent.length, 3);
  worker.message({ type: 'wake', epoch: nextEpoch });
  const current = h.voice(); assert.notEqual(current, socket);
  socket.message({ type: 'session.closed' });
  assert.equal(socket.closed, true);
  current.open(); current.message({ type: 'bridge.ready' });
  assert.equal(h.mediaCalls(), 1);
  assert.equal(h.contexts.length, 1);
  assert.equal(h.workers.length, 1);
  assert.equal(h.streams[0].track.stopped, false);
  h.elements.get('orb').onclick();
  assert.equal(worker.terminated, true);
  assert.equal(h.streams[0].track.stopped, true);
});

test('standby can be activated manually, cancelled before ready, or paused with system controls', async () => {
  const h = harness({ authenticated: true }); await flush();
  const { worker } = await standby(h);
  h.elements.get('orb').onclick();
  const first = h.voice();
  h.elements.get('wakeControl').onclick();
  assert.equal(first.closed, true);
  assert.equal(h.run('session.standby'), true);
  h.mediaActions.get('play')();
  const next = h.voice(); assert.notEqual(first, next);
  next.open(); next.message({ type: 'bridge.ready' });
  h.elements.get('wakeControl').onclick();
  assert.equal(h.run('session.standby'), true);
  assert.equal(next.sent.at(-1).type, 'session.close');
  h.mediaActions.get('pause')();
  assert.equal(h.run('session'), null);
  assert.equal(worker.terminated, true);
  assert.equal(h.streams[0].track.stopped, true);
});

test('ordinary mode never starts a detector and ends fully on a model end event', async () => {
  const h = harness({ authenticated: true }); await flush();
  const socket = await readyVoice(h);
  assert.equal(h.elements.get('wakeControl').hidden, true);
  assert.equal(playbackNodes(h.contexts[0]).length, 0);
  socket.message({ type: 'bridge.conversation.end' });
  assert.equal(socket.sent.at(-1).type, 'session.close');
  assert.equal(h.run('session'), null);
  assert.equal(h.workers.length, 0);
  assert.equal(h.streams[0].track.stopped, true);
  assert.equal(h.elements.get('wakeControl').hidden, false);
});

test('wake model exceptions, timeout and cancellation release capture without falling back to Live', async () => {
  for (const action of ['failed', 'timeout', 'error', 'cancel']) {
    const h = harness({ authenticated: true }); await flush();
    await h.elements.get('wakeControl').onclick();
    const worker = h.workers[0];
    if (action === 'timeout') [...h.timers.values()][0]();
    else if (action === 'error') worker.onerror();
    else if (action === 'cancel') h.elements.get('wakeControl').onclick();
    else worker.message({ type: 'failed' });
    worker.message({ type: 'ready' });
    assert.equal(h.run('session'), null);
    assert.equal(h.voice(), undefined);
    assert.equal(worker.terminated, true);
    assert.equal(h.streams[0].track.stopped, true);
    assert.equal(h.contexts[0].state, 'closed');
    assert.equal(h.timers.size, 0);
    await readyVoice(h);
    worker.onerror();
    assert.equal(h.run('session.ready'), true);
  }
});

test('unsupported workers and cancelled permission prompts cannot enable background capture or Live', async () => {
  const unsupported = harness({ authenticated: true }); await flush();
  unsupported.context.window.Worker = undefined;
  await unsupported.elements.get('wakeControl').onclick();
  assert.equal(unsupported.mediaCalls(), 0);
  unsupported.context.window.Worker = class { constructor() { throw new Error('module workers unsupported'); } };
  await unsupported.elements.get('wakeControl').onclick();
  assert.equal(unsupported.voice(), undefined);
  assert.equal(unsupported.streams[0].track.stopped, true);
  assert.equal(unsupported.contexts[0].state, 'closed');
  assert.equal(unsupported.timers.size, 0);
  const permission = deferred(); let late;
  const h = harness({ authenticated: true, getUserMedia: (stream) => { late = stream(); return permission.promise; } });
  await flush();
  const button = h.elements.get('wakeControl');
  const pending = button.onclick(); await flush();
  button.onclick();
  permission.resolve(late); await pending;
  assert.equal(late.track.stopped, true);
  assert.equal(h.workers.length, 0);
  assert.equal(h.voice(), undefined);
  assert.equal(h.contexts[0].state, 'closed');
});

test('standby releases devices on logout, pagehide, device loss, or an unresponsive worker', async () => {
  for (const action of ['logout', 'pagehide', 'ended', 'stalled']) {
    const h = harness({ authenticated: true }); await flush();
    const { worker, epoch } = await standby(h);
    if (action === 'logout') await h.elements.get('logout').onclick();
    else if (action === 'pagehide') h.windowListeners.get('pagehide')();
    else if (action === 'ended') h.streams[0].track.onended();
    else {
      for (let n = 0; n < 100 && h.run('session'); n++) input(h);
      assert.ok(worker.sent.length < 25);
    }
    worker.message({ type: 'wake', epoch });
    assert.equal(h.run('session'), null);
    assert.equal(h.voice(), undefined);
    assert.equal(h.streams[0].track.stopped, true);
    assert.equal(h.contexts[0].state, 'closed');
    assert.equal(worker.terminated, true);
    assert.equal(h.timers.size, 0);
  }
});

test('page and media metadata use the requested name and contain no playback diagnostic UI', async () => {
  assert.match(html, /<title>Tesla AI 语音助手<\/title>/);
  const version = readFileSync(join(__dirname, '../VERSION'), 'utf8').trim();
  assert.ok(html.includes(`<div class="brand">Tesla GPT Live <span class="version">${version}</span></div>`));
  assert.doesNotMatch(source, /audioDiagnostics|reportPlaybackDiagnostics|newestPlaybackSamples|MAX_PLAYBACK_QUEUE_SECONDS|语音诊断|播放欠载|积压恢复/);
  const h = harness({ authenticated: true }); await flush();
  assert.equal(h.mediaSession.metadata.title, 'Tesla AI 语音助手');
  assert.equal(h.mediaSession.playbackState, 'paused');
  assert.deepEqual([...h.mediaActions.keys()], ['play', 'pause', 'stop']);
});

test('native media controls start and end the whole conversation with one real audio output path', async () => {
  const h = harness({ authenticated: true }); await flush();
  await h.mediaActions.get('play')();
  const socket = h.voice(), ctx = h.contexts[0];
  socket.open(); socket.message({ type: 'bridge.ready' });
  assert.equal(h.mediaSession.playbackState, 'playing');
  assert.equal(h.players.length, 0);
  assert.equal(h.outputStreams.length, 0);
  output(socket, 1.2, 4000);
  const node = playbackNodes(ctx)[0];
  assert.deepEqual(node.connections, [ctx.destination]);
  input(h, 0.2);
  h.mediaActions.get('pause')();
  assert.equal(h.run('session'), null);
  assert.equal(h.mediaSession.playbackState, 'paused');
  assert.equal(node.stopped, true); assert.equal(node.disconnected, true);
  assert.equal(ctx.processor.onaudioprocess, null);
  assert.equal(ctx.processor.disconnected, true);
  assert.equal(h.streams[0].track.stopped, true);
  assert.equal(ctx.onstatechange, null);
  assert.equal(ctx.state, 'closed');
  assert.equal(socket.sent.at(-1).type, 'session.close');
  socket.message({ type: 'session.closed' });
  await h.mediaActions.get('play')();
  const next = h.voice(); next.open(); next.message({ type: 'bridge.ready' });
  h.mediaActions.get('stop')();
  assert.equal(h.contexts[1].state, 'closed');
  assert.equal(h.streams[1].track.stopped, true);
  assert.equal(h.outputStreams.length, 0);
});

test('media actions respect login and page teardown clears native metadata', async () => {
  const locked = harness(); await flush();
  await locked.mediaActions.get('play')();
  assert.equal(locked.contexts.length, 0); assert.equal(locked.mediaCalls(), 0);
  const h = harness({ authenticated: true }); await flush(); await readyVoice(h);
  h.windowListeners.get('pagehide')();
  assert.equal(h.mediaSession.metadata, null);
  assert.equal(h.mediaSession.playbackState, 'none');
  assert.equal(h.players.length, 0);
  assert.equal(h.outputStreams.length, 0);
  await h.mediaActions.get('play')();
  assert.equal(h.contexts.length, 1);
});

test('Tesla, desktop and Apple browsers use one direct audio clock with MediaSession and observable latency', async () => {
  for (const device of [{userAgent: 'Tesla Chromium'}, {userAgent: 'Desktop'}, {userAgent: 'iPhone OS'}, {platform: 'MacIntel', maxTouchPoints: 5}]) {
    const h = harness({authenticated: true});
    Object.assign(h.context.navigator, device);
    await flush();
    const socket = await readyVoice(h, true), ctx = h.contexts[0];
    ctx.baseLatency = 0.01;
    ctx.outputLatency = 0.03;
    output(socket, 0.2, 5000);
    assert.equal(h.outputStreams.length, 0);
    assert.equal(h.players.length, 0);
    assert.deepEqual(playbackNodes(ctx)[0].connections, [ctx.destination]);
    assert.equal(socket.sent.find(x => x.type === 'session.client_timing').output_latency_ms, 40);
    assert.equal(h.mediaSession.metadata.title, 'Tesla AI 语音助手');
    h.mediaActions.get('pause')();
    assert.equal(h.streams[0].track.stopped, true);
  }
});

test('older browsers without media session or stream output retain direct PCM playback', async () => {
  const h = harness({ authenticated: true, outputSupported: false, mediaSessionSupported: false });
  await flush(); const socket = await readyVoice(h), ctx = h.contexts[0];
  output(socket, 0.2, 5000);
  assert.equal(h.players.length, 0); assert.equal(h.outputStreams.length, 0);
  assert.deepEqual(playbackNodes(ctx)[0].connections, [ctx.destination]);
  h.run('stop()');
  assert.equal(playbackNodes(ctx)[0].stopped, true);
  assert.equal(h.streams[0].track.stopped, true);
});

test('a suspended or interrupted device resumes its existing audio clock exactly once', async () => {
  for (const state of ['interrupted', 'suspended']) {
    const h = harness({ authenticated: true }); await flush();
    const socket = await readyVoice(h), ctx = h.contexts[0];
    output(socket, 0.1, 1000);
    const pending = deferred(); let attempts = 0;
    ctx.resume = () => { attempts++; return pending.promise; };
    ctx.state = state; ctx.onstatechange();
    output(socket, 2, 0);
    output(socket, 0.1, 5000);
    assert.equal(attempts, 1);
    assert.equal(h.timers.size, 1);
    ctx.state = 'running'; ctx.onstatechange(); pending.resolve(); await flush();
    assert.equal(h.timers.size, 0);
    assert.equal(h.contexts.length, 1);
    assert.equal(playbackNodes(ctx).filter(n => n.buffer.samples[0] !== 0).length, 2);
    assert.ok(playbackNodes(ctx).at(-1).startTime - ctx.currentTime < 0.5);
    assert.equal(playbackNodes(ctx).some(n => n.stopped), false);
    assert.equal(h.run('session.ready'), true);
    input(h); assert.equal(socket.sent[0].type, 'session.input_audio.append');
  }
});

test('an unrecoverable audio clock ends capture visibly, and late callbacks cannot stop a new session', async () => {
  const h = harness({ authenticated: true }); await flush();
  const socket = await readyVoice(h), ctx = h.contexts[0];
  ctx.resume = () => Promise.reject(new Error('OS interruption'));
  ctx.state = 'suspended';
  const stateChanged = ctx.onstatechange;
  stateChanged(); await flush();
  const timeout = [...h.timers.values()][0];
  timeout();
  assert.equal(h.run('session'), null);
  assert.equal(h.streams[0].track.stopped, true);
  assert.equal(ctx.onstatechange, null);
  assert.match(h.elements.get('status').textContent, /系统暂停了语音/);
  assert.equal(socket.sent.at(-1).type, 'session.close');
  socket.message({type: 'session.closed'});
  const next = await readyVoice(h);
  stateChanged(); timeout(); await flush();
  assert.equal(h.run('session.ready'), true);
  assert.equal(next.closed, false);
  assert.equal(h.streams[1].track.stopped, false);
});

test('IMA blocks decode independently with sample-exact padding, index saturation and odd counts', async () => {
  const h = harness({ authenticated: true }); await flush();
  // Reference vectors generated by Python audioop.adpcm2lin.
  const decode = hex => h.run(`decodeIma1(Uint8Array.from([${[...Buffer.from(hex, 'hex')]}]).buffer)`);
  for (const [hex, expected] of [
    ['0136e8030b0002000100080aba69', [0, 0, 1000, 1160, 1015, 1147, 546, -220, -717, 459, 0]],
    ['0158ff7f030000000000f3', [32767, -28669, 0]],
    ['01000000070007000000', Array(7).fill(0)],
    ['0100e0ff040002000100', [0, 0, -32, 0]],
  ]) assert.deepEqual(Array.from(decode(hex), x => x * 32768), expected);
  for (const bad of ['', '02000000070007000000', '01590000070007000000', '01000000000000000000',
      '01000000070007000100', '0136e8030b0002000100080aba']) assert.equal(decode(bad), null);
});

test('negotiated binary audio and JSON fallback share one clock and timing stream', async () => {
  const h = harness({ authenticated: true }); await flush(); await h.run('start()');
  const socket = h.voice(), ctx = h.contexts[0]; socket.open();
  const packet = () => socket.onmessage({ data: Uint8Array.from(Buffer.from('0136e8030b0002000100080aba69', 'hex')).buffer });
  packet();
  assert.equal(playbackNodes(ctx).length, 0);
  socket.message({ type: 'bridge.ready', client_timing: true, audio: 'ima1' });
  packet();
  socket.message({ type: 'session.output_transcript.delta', delta: '继续' });
  output(socket, 0.1, 500);
  packet();
  const nodes = playbackNodes(ctx);
  assert.deepEqual(nodes.map(n => n.buffer.samples.length), [11, 2400, 11]);
  closeTo(nodes[1].startTime, nodes[0].startTime + 11 / 24000);
  closeTo(nodes[2].startTime, nodes[1].startTime + 0.1);
  assert.equal(h.run('session.timing.frames'), 2422);
  assert.equal(h.run('session.timing.underruns'), 0);
  assert.ok(h.messages().some(m => m.includes('继续')));
  h.run('stop()'); packet();
  assert.equal(playbackNodes(ctx).length, 3);
});

async function repairSession() {
  const h = harness({ authenticated: true }); await flush(); await h.run('start()');
  const main = h.voice(), ctx = h.contexts[0]; main.open();
  main.message({ type: 'bridge.ready', audio: 'ima1', client_timing: true, repair: 'test-bind' });
  const repair = h.sockets.find(s => new URL(s.url).pathname === '/ws/live/repair');
  assert.equal(repair.url, 'ws://localhost:8000/ws/live/repair');
  repair.open();
  assert.deepEqual(repair.sent, [{ key: 'test-bind' }]);
  repair.message({ type: 'ready' });
  return { h, main, repair, ctx, expire() {
    const id = h.run('session.repair.timer'), fn = h.timers.get(id);
    assert.ok(fn); h.timers.delete(id); fn();
  }};
}

test('repair fills a stalled stream in order, ignoring both late originals and duplicates', async () => {
  const { h, main, repair, ctx, expire } = await repairSession();
  output(main, 0.1, 100); output(main, 0.1, 200);
  assert.equal(repair.sent.length, 1);
  expire();
  assert.deepEqual(repair.sent.at(-1), { next: 2 });
  const block = Uint8Array.from(Buffer.from('020000000136e8030b0002000100080aba69', 'hex'));
  repair.message({ seq: 3, delta: pcm(0.1, 400) }); // can't jump ahead
  repair.onmessage({ data: block.buffer });
  repair.onmessage({ data: block.buffer });
  repair.message({ seq: 3, delta: pcm(0.1, 400) });
  repair.message({ type: 'done' });
  main.onmessage({ data: block.slice(4).buffer }); output(main, 0.1, 400);
  h.time(5100); output(main, 0.1, 500);
  assert.deepEqual(playbackNodes(ctx).map(n => n.buffer.samples[2] * 32768), [100,200,1000,400,500]);
  assert.equal(main.sent.at(-1).repaired_packets, 2);
  assert.equal(h.run('session.timing.frames'), 4 * 2400 + 11);
  expire();
  assert.deepEqual(repair.sent.at(-1), { next: 5 });
  input(h, 0.3);
  assert.equal(repair.sent.length, 3);
  assert.equal(main.sent.at(-1).type, 'session.input_audio.append');
  const stale = repair.onmessage;
  h.run('stop()');
  assert.ok(repair.closed);
  await readyVoice(h);
  stale({ data: JSON.stringify({ seq: 5, delta: pcm(0.1, 900) }) });
  assert.equal(playbackNodes(h.contexts.at(-1)).length, 0);
});

test('optional repair socket failure leaves Live running and late packets deduplicated', async () => {
  const { h, main, repair, ctx, expire } = await repairSession();
  output(main, 0.1, 100);
  expire();
  repair.message({ seq: 1, delta: pcm(0.1, 200) });
  repair.end(1006);
  output(main, 0.1, 200); output(main, 0.1, 300);
  assert.equal(h.run('session.ready'), true);
  assert.equal(main.closed, false);
  assert.equal(h.run('session.repair.socket'), null);
  assert.deepEqual(playbackNodes(ctx).map(n => n.buffer.samples[0] * 32768), [100,200,300]);
  h.run('stop()');
});

test('Live waits for bridge readiness, plays all PCM in order with one 120 ms buffer, and continuously uploads silence', async () => {
  const h = harness({ authenticated: true }); await flush(); await h.run('start()');
  const socket = h.voice(); socket.open();
  assert.equal(socket.url, 'ws://localhost:8000/ws/live?audio=ima1&repair=1');
  assert.equal(socket.binaryType, 'arraybuffer');
  output(socket);
  assert.equal(playbackNodes(h.contexts[0]).length, 0);
  socket.message({ type: 'session.started' });
  assert.equal(h.contexts[0].processor, undefined);
  h.time(100); socket.message({ type: 'bridge.ready' });
  h.time(250); output(socket, 0.1, 2000);
  const ctx = h.contexts[0];
  ctx.advance(1.05); output(socket);
  ctx.advance(1.10); output(socket, 0.1, -2000);
  const nodes = playbackNodes(ctx);
  closeTo(nodes[0].startTime, 1.12); closeTo(nodes[1].startTime, 1.22); closeTo(nodes[2].startTime, 1.32);
  assert.equal(nodes[1].buffer.samples.every((sample) => sample === 0), true, 'silence remains in the continuous stream');
  assert.ok(h.messages().every((message) => !/语音诊断|首个音频包/.test(message)));
  ctx.advance(1.13);
  assert.equal(h.elements.get('orb').classList.contains('speaking'), true);
  input(h, 0); input(h, 0.25);
  assert.equal(socket.sent.length, 2, 'microphone runs even during output');
  assert.equal(Buffer.from(socket.sent[0].audio, 'base64').length, 1024);
  assert.equal(Buffer.from(socket.sent[0].audio, 'base64').every((byte) => byte === 0), true);
  ctx.advance(1.23);
  assert.equal(h.elements.get('orb').classList.contains('speaking'), false, 'silent playback is not speaking UI');
  // Old server VAD and response events must neither interrupt nor gate Live audio.
  socket.message({ type: 'input_audio_buffer.speech_started' });
  socket.message({ type: 'response.created', response: { id: 'old' } });
  socket.message({ type: 'response.output_audio.delta', delta: pcm() });
  assert.equal(nodes.some((node) => node.stopped), false);
  assert.equal(playbackNodes(ctx).length, 3);
  output(socket);
  assert.equal(playbackNodes(ctx).length, 4);
  assertOnlyLiveMessages(socket);
});

test('an empty Live playback queue adds one 120 ms buffer and following packets remain contiguous', async () => {
  const h = harness({ authenticated: true }); await flush(); const socket = await readyVoice(h), ctx = h.contexts[0];
  ctx.currentTime = 2; output(socket);
  closeTo(playbackNodes(ctx)[0].startTime, 2.12);
  ctx.advance(2.25); output(socket);
  closeTo(playbackNodes(ctx)[1].startTime, 2.37);
  ctx.advance(2.30); output(socket);
  closeTo(playbackNodes(ctx)[2].startTime, 2.47);
  assert.equal(playbackNodes(ctx).length, 3);
  assert.ok(h.messages().every((message) => !/语音诊断|播放欠载|空档合计/.test(message)));
});

test('hidden timing distinguishes a three-second upstream speech wait from the 120 ms local queue', async () => {
  const h = harness({ authenticated: true }); await flush(); const socket = await readyVoice(h, true), ctx = h.contexts[0];
  assert.equal(ctx.options.latencyHint, 'interactive');
  h.time(500);
  socket.message({ type: 'session.output_transcript.delta', delta: '当前车内二十三度', start_ms: 500, end_ms: 900 });
  h.time(3500); ctx.advance(4); output(socket, 0.2, 5000);
  const report = socket.sent.find((event) => event.type === 'session.client_timing');
  assert.equal(report.text_to_pcm_ms, 3000);
  assert.equal(report.queue_ms, 120);
  assert.equal(report.output_latency_ms, undefined, 'device latency is unknown');
  assert.equal(report.raw_queue_ms, report.queue_ms);
  assert.equal(report.jitter_reserve_ms, 0);
  assert.deepEqual(Object.keys(report).sort(), ['jitter_reserve_ms', 'max_gap_ms', 'queue_ms', 'raw_queue_ms',
    'repaired_packets', 'silence_saved_ms', 'speed_saved_ms', 'text_to_pcm_ms', 'type', 'underrun_ms', 'underruns']);
  assert.deepEqual([report.underruns, report.underrun_ms, report.max_gap_ms], [0, 0, 0]);
  closeTo(playbackNodes(ctx)[0].startTime, 4.12);
  assert.equal(playbackNodes(ctx)[0].stopped, undefined);
  assert.ok(h.messages().every((message) => !/3000|queue_ms|client_timing/.test(message)));
  input(h, 0); assert.equal(socket.sent.at(-1).type, 'session.input_audio.append');
});

test('client timing accumulates mid-speech gaps including rebuffering without extra reports', async () => {
  const h = harness({ authenticated: true }); await flush(); const socket = await readyVoice(h, true), ctx = h.contexts[0];
  function packet(ms) { h.time(ms); ctx.advance(1 + ms / 1000); output(socket, 0.1, 5000); }
  for (let i = 0; i <= 45; i++) packet(i * 100);
  packet(4750); // 30 ms overdue + 120 ms rebuffering
  h.time(4900); socket.message({ type: 'session.output_audio.delta', delta: 'AA==' }); // invalid PCM
  packet(5130); // 160 ms overdue + 120 ms rebuffering
  const reports = socket.sent.filter(e => e.type === 'session.client_timing');
  assert.equal(reports.length, 2);
  const last = reports.at(-1);
  assert.deepEqual([last.underruns, last.underrun_ms, last.max_gap_ms], [2, 430, 380]);
  assert.equal(last.queue_ms, 120);
  assert.equal(playbackNodes(ctx).length, 48);
  closeTo(playbackNodes(ctx).at(-1).startTime, 6.25);
});

test('silent gaps update packet spacing but never count as interrupted speech', async () => {
  const h = harness({ authenticated: true }); await flush(); const socket = await readyVoice(h, true), ctx = h.contexts[0];
  h.time(0); output(socket, 0.1, 0);
  h.time(500); ctx.advance(1.5); output(socket, 0.1, 5000);
  h.time(900); ctx.advance(1.9); output(socket, 3, 0); // shortened digital silence
  h.time(2400); ctx.advance(3.4); output(socket, 0.12, 12); // below envelope threshold
  h.time(5000); ctx.advance(6); output(socket, 0.1, 5000);
  const last = socket.sent.filter(e => e.type === 'session.client_timing').at(-1);
  assert.ok(last.silence_saved_ms > 0);
  assert.deepEqual([last.underruns, last.underrun_ms, last.max_gap_ms], [0, 0, 2600]);
});

test('one packet with mixed speech and silence reports just one arrival and one adjacent gap', async () => {
  const h = harness({ authenticated: true }); await flush(); const socket = await readyVoice(h, true), ctx = h.contexts[0];
  h.time(0); output(socket, 0.1, 5000);
  h.time(250); ctx.advance(1.25);
  const mixed = Buffer.concat([[0.04, 0], [0.1, 5000], [1, 0], [0.1, 5000]]
    .map(([duration, value]) => Buffer.from(pcm(duration, value), 'base64')));
  socket.message({ type: 'session.output_audio.delta', delta: mixed.toString('base64') });
  assert.equal(h.run('session.timing.underruns'), 1);
  assert.equal(h.run('Math.round(session.timing.underrunMs)'), 150);
  assert.equal(h.run('session.timing.maxGapMs'), 250);
  assert.equal(playbackNodes(ctx).length, 3);
});

test('backlogged digital padding is compacted and both reference and real waits are measured', async () => {
  const h = harness({ authenticated: true }); await flush(); const socket = await readyVoice(h, true), ctx = h.contexts[0];
  h.time(500); socket.message({ type: 'session.output_transcript.delta', delta: '查到了', start_ms: 500, end_ms: 800 });
  h.time(501); output(socket, 3, 0);
  h.time(502); output(socket, 0.2, 5000);
  const reports = socket.sent.filter((event) => event.type === 'session.client_timing');
  assert.equal(reports.length, 2, 'initial queue sample plus one caption/speech pair');
  assert.equal(reports[1].text_to_pcm_ms, 2);
  assert.equal(reports[1].raw_queue_ms, 3120);
  assert.equal(reports[1].queue_ms, 160);
  assert.equal(reports[1].silence_saved_ms, 2960);
  assert.equal(reports[1].speed_saved_ms, 0);
  const nodes = playbackNodes(ctx);
  assert.ok(nodes[0].buffer.samples.every((sample) => sample === 0));
  assert.ok(nodes[1].buffer.samples.every((sample) => sample === 5000 / 32768));
  closeTo(nodes[1].startTime, 1.16);
  for (let i = 0; i < 5; i++) output(socket, 0.1, 5000);
  assert.equal(socket.sent.filter((event) => event.type === 'session.client_timing').length, 2);
  assert.ok(playbackNodes(ctx).every((node) => !node.stopped));
  assert.equal(playbackNodes(ctx).length, 7);
});

test('PCM arriving before its first caption reports a negative difference and only known device latency', async () => {
  const h = harness({ authenticated: true, outputSupported: false }); await flush(); const socket = await readyVoice(h, true), ctx = h.contexts[0];
  ctx.baseLatency = 0.01; ctx.outputLatency = 0.02;
  h.time(2000); output(socket, 0.2, 5000);
  h.time(2500); socket.message({ type: 'session.output_transcript.delta', delta: '你好', start_ms: 2000, end_ms: 2300 });
  const reports = socket.sent.filter((event) => event.type === 'session.client_timing');
  assert.equal(reports.at(-1).text_to_pcm_ms, -500);
  assert.equal(reports.at(-1).output_latency_ms, 30);
  assert.equal(reports.at(-1).queue_ms, 120);
  socket.message({ type: 'session.output_transcript.delta', delta: '，车内二十三度', start_ms: 2300, end_ms: 3000 });
  assert.equal(socket.sent.filter((event) => event.type === 'session.client_timing').length, 2, 'never guesses later PCM/caption associations');
});

test('timing measures the short acknowledgement, delayed answer and a later question separately', async () => {
  const h = harness({ authenticated: true }); await flush(); const socket = await readyVoice(h, true), ctx = h.contexts[0];
  h.time(100); socket.message({ type: 'session.output_transcript.delta', delta: '好', start_ms: 0, end_ms: 100 });
  h.time(150); output(socket, 0.1, 5000);
  h.time(200); output(socket, 2, 0);
  h.time(1000); socket.message({ type: 'session.output_transcript.delta', delta: '当前车内', start_ms: 2100, end_ms: 2300 });
  h.time(1050); socket.message({ type: 'session.output_transcript.delta', delta: '二十三度', start_ms: 2300, end_ms: 2400 });
  h.time(4000); ctx.advance(4); output(socket, 0.2, 5000);
  h.time(4100); output(socket, 1, 0);
  h.time(7000); ctx.advance(7); output(socket, 0.2, 6000);
  h.time(7200); socket.message({ type: 'session.output_transcript.delta', delta: '车辆电量百分之五十三', start_ms: 3300, end_ms: 3500 });
  const reports = socket.sent.filter((event) => event.type === 'session.client_timing' && event.text_to_pcm_ms !== undefined);
  assert.deepEqual(reports.map((event) => event.text_to_pcm_ms), [50, 3000, -200]);
  assert.equal(playbackNodes(ctx).length, 5);
  assert.ok(playbackNodes(ctx).every((node) => !node.stopped));
  assert.ok(playbackNodes(ctx)[1].buffer.duration >= 0.25, 'the pause separating acknowledgement and answer is preserved');
  assert.equal(h.run('session.captions.output.map((bubble) => bubble.text).join("")'), '好当前车内二十三度车辆电量百分之五十三');
});

test('unmatched or expired timing segments are omitted and burst reports are rate limited', async () => {
  const h = harness({ authenticated: true }); await flush(); const socket = await readyVoice(h, true), ctx = h.contexts[0];
  h.time(100); socket.message({ type: 'session.output_transcript.delta', delta: '好', start_ms: 0, end_ms: 100 });
  h.time(150); output(socket, 0.1, 5000);
  h.time(200); output(socket, 1, 0);
  socket.message({ type: 'session.output_transcript.delta', delta: '第二句', start_ms: 1100, end_ms: 1200 });
  output(socket, 0.1, 5000);
  assert.equal(socket.sent.filter((event) => event.text_to_pcm_ms !== undefined).length, 1, 'a burst cannot emit two pair reports inside 500 ms');
  h.time(1000); output(socket, 1, 0);
  socket.message({ type: 'session.output_transcript.delta', delta: '没有匹配音频的文字', start_ms: 7000, end_ms: 7300 });
  output(socket, 0.1, 5000);
  assert.equal(socket.sent.filter((event) => event.text_to_pcm_ms !== undefined).length, 1, 'caption and PCM clocks disagree, so no guessed pair is logged');
  h.time(18000); ctx.advance(20); output(socket, 0.1, 5000);
  assert.equal(h.run('session.timing.texts.length'), 0, 'unmatched metadata expires');
  for (let i = 0; i < 30; i++) socket.message({ type: 'session.output_transcript.delta', delta: '片段', start_ms: 10000 + i * 1000, end_ms: 10100 + i * 1000 });
  assert.ok(h.run('session.timing.texts.length') <= 8, 'metadata remains bounded');
  assert.ok(playbackNodes(ctx).every((node) => !node.stopped));
});

test('old bridges receive only supported Live events, and spectrum work follows audio scheduling', async () => {
  const h = harness({ authenticated: true }); await flush(); const socket = await readyVoice(h), ctx = h.contexts[0];
  h.run('const originalFrequencyProfile = frequencyProfile; frequencyProfile = (...args) => { if (![...session.activeSources].every((part) => part.source.startTime !== undefined)) throw new Error("visual ran before audio scheduling"); return originalFrequencyProfile(...args); };');
  output(socket, 0.2, 5000);
  socket.message({ type: 'session.output_transcript.delta', delta: '你好', start_ms: 0, end_ms: 100 });
  assert.equal(playbackNodes(ctx).length, 1);
  assert.equal(playbackNodes(ctx)[0].buffer.samples.length, 4800);
  assert.equal(h.messages().some((message) => message.includes('visual ran before')), false);
  input(h, 0);
  assertOnlyLiveMessages(socket);
  assert.equal(socket.sent.length, 1);
});

test('location is requested once only by a ready session explicit server request and never on connect', async () => {
  const pending = [];
  const h = harness({ authenticated: true, geolocation: { getCurrentPosition: (...args) => pending.push(args) } });
  await flush(); await h.run('start()'); const socket = h.voice(); socket.open();
  assert.equal(pending.length, 0);
  socket.message({ type: 'bridge.location.request', request_id: 'before_ready' });
  assert.equal(pending.length, 0);
  socket.message({ type: 'bridge.ready' });
  assert.equal(pending.length, 0);
  socket.message({ type: 'bridge.location.request', request_id: 'close_windows_1' });
  socket.message({ type: 'bridge.location.request', request_id: 'close_windows_1' });
  assert.equal(pending.length, 1);
  assert.deepEqual(JSON.parse(JSON.stringify(pending[0][2])), { timeout: 6000, maximumAge: 0, enableHighAccuracy: true });
  pending[0][0]({ coords: { latitude: 30.2, longitude: 120.3, accuracy: 12 } });
  assert.deepEqual(socket.sent, [{ type: 'session.client_location', request_id: 'close_windows_1', lat: 30.2, lon: 120.3, accuracy: 12 }]);
  pending[0][0]({ coords: { latitude: 30.1, longitude: 120.2, accuracy: 8 } });
  pending[0][1](new Error('late duplicate error'));
  assert.equal(socket.sent.length, 1);
  assert.ok(h.messages().every((message) => !/30\.2|120\.3|close_windows_1/.test(message)));
});

test('location denial, unavailable API and invalid coordinates return only request identity', async () => {
  const implementations = [
    undefined,
    { getCurrentPosition: () => { throw new Error('blocked permission'); } },
    { getCurrentPosition: (_success, fail) => fail({ message: 'location disabled' }) },
    ...[
      { latitude: 91, longitude: 120, accuracy: 5 },
      { latitude: 30, longitude: Infinity, accuracy: 5 },
      { latitude: 30, longitude: 120, accuracy: NaN },
      { latitude: 30, longitude: 120, accuracy: -1 },
    ].map((coords) => ({ getCurrentPosition: (success) => success({ coords }) })),
  ];
  for (const geolocation of implementations) {
    const h = harness({ authenticated: true, geolocation }); await flush(); const socket = await readyVoice(h);
    socket.message({ type: 'bridge.location.request', request_id: 'close_all_2' });
    assert.deepEqual(socket.sent, [{ type: 'session.client_location', request_id: 'close_all_2' }]);
    assert.equal(h.run('session.ready'), true);
  }
});

test('late location never leaks into a disconnected or replacement voice session', async () => {
  const pending = [];
  const h = harness({ authenticated: true, geolocation: { getCurrentPosition: (...args) => pending.push(args) } });
  await flush(); const old = await readyVoice(h);
  old.message({ type: 'bridge.location.request', request_id: 'old_1' });
  h.run('stop()'); const current = await readyVoice(h);
  pending[0][0]({ coords: { latitude: 30, longitude: 120, accuracy: 5 } });
  assert.deepEqual(old.sent, [{ type: 'session.close' }]);
  assert.deepEqual(current.sent, []);
  current.message({ type: 'bridge.location.request', request_id: 'current_2' });
  h.run('stop()'); pending[1][1]({ message: 'timeout after disconnect' });
  assert.deepEqual(current.sent, [{ type: 'session.close' }]);
});

test('missing or malformed location request IDs never trigger permission prompts', async () => {
  let requests = 0;
  const h = harness({ authenticated: true, geolocation: { getCurrentPosition: () => requests++ } });
  await flush(); const socket = await readyVoice(h);
  for (const request_id of [undefined, null, '', 1, 'a'.repeat(129), 'bad request', 'https://example.com']) {
    socket.message({ type: 'bridge.location.request', request_id });
  }
  assert.equal(requests, 0);
  assert.deepEqual(socket.sent, []);
});

test('overlapping Live captions retain exact deltas and timing without stopping audio or microphone', async () => {
  const h = harness({ authenticated: true }); await flush(); const socket = await readyVoice(h), ctx = h.contexts[0];
  output(socket, 0.2, 3000);
  socket.message({ type: 'session.input_transcript.delta', delta: 'hello', start_ms: 0, end_ms: 100 });
  socket.message({ type: 'session.output_transcript.delta', delta: '你好', start_ms: 50, end_ms: 200 });
  socket.message({ type: 'session.input_transcript.delta', delta: ' hello', start_ms: 100, end_ms: 300 });
  socket.message({ type: 'session.output_transcript.delta', delta: '，你好', start_ms: 200, end_ms: 400 });
  assert.equal(h.run('session.captions.input.length'), 1);
  assert.equal(h.run('session.captions.input[0].text'), 'hello hello');
  assert.equal(h.run('session.captions.output[0].text'), '你好，你好');
  assert.equal(h.run('session.captions.input[0].fragments[1].start_ms'), 100);
  assert.equal(h.run('session.captions.input[0].fragments[1].end_ms'), 300);
  socket.message({ type: 'session.input_transcript.delta', delta: '下句', start_ms: 2500, end_ms: 2800 });
  assert.equal(h.run('session.captions.input.length'), 2);
  input(h);
  assert.equal(playbackNodes(ctx)[0].stopped, undefined);
  assert.equal(socket.sent[0].type, 'session.input_audio.append');
  assertOnlyLiveMessages(socket);
});

test('replaying a five-second network stall recovers during pauses without losing speech', async () => {
  const h = harness({ authenticated: true }); await flush();
  const socket = await readyVoice(h, true), ctx = h.contexts[0], sent = [];
  for (let i = 0; i < 140; i++) {
    const time = i >= 30 && i < 80 ? 8 : i / 10;
    h.time(time * 1000); ctx.advance(1 + time);
    if (i % 20 === 0) socket.message({type: 'session.output_transcript.delta', delta: '答复', start_ms: i * 100, end_ms: i * 100 + 500});
    const value = i % 20 < 5 ? i + 1000 : 0;
    output(socket, 0.1, value);
    if (value) sent.push(value);
  }
  const voiced = playbackNodes(ctx).filter(n => n.buffer.samples[0] !== 0);
  assert.deepEqual(voiced.map(n => n.buffer.samples[0] * 32768), sent);
  assert.ok(voiced.every(n => n.buffer.samples.length === 2400 && !n.stopped));
  const reports = socket.sent.filter(e => e.text_to_pcm_ms !== undefined);
  const last = reports.at(-1);
  assert.equal(last.raw_queue_ms, 5120);
  assert.ok(last.queue_ms < 400, JSON.stringify(last));
  assert.ok(last.silence_saved_ms > 4000);
  assert.equal(last.text_to_pcm_ms, 0);
  assert.ok(voiceQueue(h) < 0.5);
});

function voiceQueue(h) { return h.run('session.nextPlayTime - session.audioCtx.currentTime'); }

test('a 28.8 s reference queue after a stalled mobile connection preserves speech and restores live timing', async () => {
  const h = harness({ authenticated: true }); await flush();
  const socket = await readyVoice(h, true), ctx = h.contexts[0];
  output(socket, 0.2, 1000);
  h.time(30000); ctx.advance(31);
  // A train of Live's observed 2400-sample all-zero packets arrives in a burst.
  // 28900 ms of padding + 120 ms restart buffer - 220 ms elapsed = 28800 ms.
  const padding = {type: 'session.output_audio.delta', delta: pcm(0.1)};
  for (let i = 0; i < 289; i++) socket.message(padding);
  h.time(30090); ctx.advance(31.09);
  socket.message({type: 'session.output_transcript.delta', start_ms: 29100, end_ms: 29300, delta: '语音'});
  h.time(30220); ctx.advance(31.22); output(socket, 0.2, 5000);
  const report = socket.sent.find(e => e.text_to_pcm_ms !== undefined);
  assert.equal(report.raw_queue_ms, 28800);
  assert.equal(report.text_to_pcm_ms, 130);
  assert.ok(report.queue_ms <= 400, JSON.stringify(report));
  assert.ok(report.silence_saved_ms >= 28400);
  assert.equal(report.speed_saved_ms, 0);
  const voiced = playbackNodes(ctx).filter(n => n.buffer.samples[0] !== 0);
  assert.deepEqual(voiced.map(n => n.buffer.samples[0] * 32768), [1000, 5000]);
  assert.equal(voiced[1].buffer.samples.length, 4800);
  assert.equal(voiced[1].stopped, undefined);
  assert.equal(Math.round((voiced[1].startTime - ctx.currentTime) * 1000), report.queue_ms);
  for (let i = 1; i <= 100; i++) {
    h.time(30220 + i * 100); ctx.advance(31.22 + i / 10);
    output(socket, 0.1, i % 20 < 5 ? 5000 : 0);
  }
  const latest = socket.sent.at(-1);
  assert.equal(latest.raw_queue_ms, 28900);
  assert.ok(latest.queue_ms < 400);
});

test('a late burst of digital silence protects the next syllables and releases the reserve on recovery', async () => {
  const h = harness({ authenticated: true }); await flush();
  const socket = await readyVoice(h, true), ctx = h.contexts[0];
  const packet = (ms, value) => { h.time(ms); ctx.advance(1 + ms / 1000); output(socket, 0.1, value); };
  packet(0, 0);
  closeTo(playbackNodes(ctx)[0].startTime, 1.12);
  for (const at of [500, 501, 502]) packet(at, 0);
  packet(510, 3000);
  packet(1210, -3000);
  const voiced = playbackNodes(ctx).filter(n => n.buffer.samples[0]);
  assert.equal(voiced.length, 2);
  closeTo(voiced[1].startTime, voiced[0].startTime + 0.1);
  assert.ok(voiced.every(n => !n.stopped && n.buffer.samples.length === 2400 && n.playbackRate.value === 1));
  assert.equal(h.run('session.timing.underruns'), 0);
  assert.ok(voiceQueue(h) > 0 && voiceQueue(h) < 1.1);

  for (let i = 1; i <= 110; i++) packet(1210 + 100 * i, 0);
  packet(12310, 4000);
  assert.equal(h.run('session.jitterReserve'), 0);
  assert.ok(playbackNodes(ctx).at(-1).startTime - ctx.currentTime <= 0.4);
  assert.equal(h.run('session.timing.underruns'), 0);
});

test('jitter adapts to packet lengths independently of telemetry and only refills during silence', async () => {
  const h = harness({ authenticated: true }); await flush();
  const socket = await readyVoice(h), ctx = h.contexts[0];
  const packet = (ms, duration) => { h.time(ms); ctx.advance(1 + ms / 1000); output(socket, duration, 2000); };
  packet(0, 0.4); packet(400, 0.08); packet(480, 0.02); packet(500, 0.1);
  assert.equal(h.run('session.jitterReserve'), 0);
  packet(705, 0.1);
  assert.ok(h.run('session.jitterReserve') > 0);
  closeTo(playbackNodes(ctx).at(-1).startTime, 1.72);
  packet(2105, 0.1);
  assert.equal(h.run('session.jitterReserve'), 1.2);
  closeTo(playbackNodes(ctx).at(-1).startTime, 3.225);
  packet(7205, 0.1);
  assert.equal(h.run('session.jitterReserve'), 0);
  closeTo(playbackNodes(ctx).at(-1).startTime, 8.325);
  assert.equal(socket.sent.length, 0);
});

test('arrival at real-time cadence never clips a natural pause or changes playback rate', async () => {
  const h = harness({ authenticated: true }); await flush();
  const socket = await readyVoice(h), ctx = h.contexts[0];
  for (let i = 0; i < 50; i++) {
    ctx.advance(1 + i / 10);
    output(socket, 0.1, i % 20 < 5 ? 1000 : 0);
  }
  assert.equal(playbackNodes(ctx).length, 50);
  assert.ok(playbackNodes(ctx).every(n => n.buffer.samples.length === 2400 && n.playbackRate.value === 1));
  assert.equal(h.run('session.silenceSavedFrames'), 0);
  assertOnlyLiveMessages(socket);
});

test('only exact zeros in a mixed packet and across packets can be shortened; quiet syllables survive', async () => {
  const h = harness({ authenticated: true }); await flush();
  const socket = await readyVoice(h), ctx = h.contexts[0];
  const mixed = Buffer.concat([[0.1, 5000], [0.08, 0], [0.4, 1], [2, 0], [0.1, -1], [0.15, 0]]
    .map(([duration, value]) => Buffer.from(pcm(duration, value), 'base64')));
  socket.message({type: 'session.output_audio.delta', delta: mixed.toString('base64')});
  output(socket, 1, 0); output(socket, 0.1, 2000);
  const all = playbackNodes(ctx).flatMap(n => [...n.buffer.samples].map(x => x * 32768));
  assert.deepEqual(all.filter(Boolean), [...Array(2400).fill(5000), ...Array(9600).fill(1),
    ...Array(2400).fill(-1), ...Array(2400).fill(2000)]);
  assert.equal(all.indexOf(1) - all.lastIndexOf(5000) - 1, 1920, '80 ms pause unchanged');
  for (const [first, second] of [[1, -1], [-1, 2000]]) {
    const gap = (all.indexOf(second) - all.lastIndexOf(first) - 1) / 24000;
    assert.ok(gap >= 0.25 && gap < 0.3, String(gap));
  }
  assert.equal(h.run('session.timing.frames'), mixed.length / 2 + 26400);
});

test('a continuous nonzero backlog converges gradually with every packet preserved and the microphone live', async () => {
  const h = harness({ authenticated: true }); await flush();
  const socket = await readyVoice(h, true), ctx = h.contexts[0];
  for (let i = 0; i < 400; i++) {
    const now = Math.max(0, (i - 10) / 10);
    h.time(now * 1000); ctx.advance(1 + now);
    output(socket, 0.1, i % 2 ? -5 : 9000);
    if (i % 30 === 0) input(h, 0.25);
  }
  const nodes = playbackNodes(ctx);
  assert.equal(nodes.length, 400);
  nodes.forEach((node, i) => {
    assert.ok(!node.stopped && node.playbackRate.value >= 1 && node.playbackRate.value <= 1.05);
    assert.equal(node.buffer.samples.length, 2400);
    assert.ok(node.buffer.samples.every(sample => sample * 32768 === (i % 2 ? -5 : 9000)));
    if (i) {
      const last = nodes[i - 1];
      closeTo(node.startTime, last.startTime + last.buffer.duration / last.playbackRate.value);
      assert.ok(Math.abs(node.playbackRate.value - last.playbackRate.value) <= 0.010001);
    }
  });
  assert.ok(voiceQueue(h) < 0.35);
  assert.equal(nodes.at(-1).playbackRate.value, 1);
  const report = socket.sent.filter(e => e.type === 'session.client_timing').at(-1);
  assert.ok(report.raw_queue_ms > 1000 && report.queue_ms < 300);
  assert.ok(report.speed_saved_ms > 875 && report.silence_saved_ms === 0);
  assert.ok(socket.sent.some(e => e.type === 'session.input_audio.append'));
  ctx.advance(45);
  assert.equal(h.run('session.activeSources.size'), 0);
  assert.ok(nodes.every(node => node.disconnected));
});

test('upload congestion stops the whole Live session and ignores late audio while awaiting close acknowledgement', async () => {
  const h = harness({ authenticated: true }); await flush(); const socket = await readyVoice(h), ctx = h.contexts[0];
  output(socket, 0.2, 3000);
  const capturedProcess = ctx.processor.onaudioprocess;
  socket.bufferedAmount = 1024 * 1024 + 1;
  input(h);
  assert.equal(h.run('session'), null);
  assert.equal(h.streams[0].track.stopped, true);
  assert.equal(ctx.processor.onaudioprocess, null);
  assert.equal(ctx.state, 'closed');
  assert.deepEqual(socket.sent, [{ type: 'session.close' }]);
  assert.equal(socket.closed, false, 'wait for session.closed before physically closing');
  assert.match(h.elements.get('status').textContent, /网络拥塞/);
  const count = playbackNodes(ctx).length;
  output(socket); capturedProcess({ inputBuffer: { getChannelData: () => new Float32Array(1024) } });
  assert.equal(playbackNodes(ctx).length, count);
  assert.equal(socket.sent.length, 1);
  socket.message({ type: 'session.closed' });
  assert.equal(socket.closed, true);
  assert.equal(h.intervals.size, 0);
  assert.equal(h.timers.size, 0);
  assertOnlyLiveMessages(socket);
});

test('manual stop requests Live close, stops queued PCM, and cannot affect a new session', async () => {
  const h = harness({ authenticated: true }); await flush(); const oldSocket = await readyVoice(h), oldContext = h.contexts[0];
  output(oldSocket, 0.3, 1000);
  const oldMessage = oldSocket.onmessage;
  h.run('stop()');
  assert.deepEqual(oldSocket.sent, [{ type: 'session.close' }]);
  assert.equal(playbackNodes(oldContext)[0].stopped, true);
  const current = await readyVoice(h);
  oldMessage({ data: JSON.stringify({ type: 'session.output_audio.delta', delta: pcm() }) });
  output(oldSocket);
  oldSocket.message({ type: 'session.closed' });
  assert.equal(oldSocket.closed, true);
  assert.equal(current.closed, false);
  assert.equal(playbackNodes(h.contexts[1]).length, 0);
  output(current);
  closeTo(playbackNodes(h.contexts[1])[0].startTime, 1.12);
  assertOnlyLiveMessages(oldSocket); assertOnlyLiveMessages(current);
});

test('Live close timeout frees its socket without leaving capture or timers running', async () => {
  const h = harness({ authenticated: true }); await flush(); const socket = await readyVoice(h);
  h.run('stop()');
  assert.equal(h.timers.size, 1);
  for (const timeout of [...h.timers.values()]) timeout();
  assert.equal(socket.closed, true);
  assert.equal(h.timers.size, 0);
  assert.equal(h.intervals.size, 0);
});

test('expired log authentication returns to login without a reconnect loop', async () => {
  const h = harness({ authenticated: true }); await flush(); const socket = await readyVoice(h);
  h.logs().end(4401);
  assert.deepEqual(socket.sent.at(-1), { type: 'session.close' });
  socket.message({ type: 'session.closed' });
  assert.equal(socket.closed, true);
  assert.equal(h.elements.get('orb').disabled, true);
  assert.equal(h.timers.size, 0);
});

test('a failed settings save stays open and displays the backend failure', async () => {
  const h = harness({ authenticated: true, request: async (url, options, reply) => url === '/api/config' && options.method === 'POST' ? reply(422, { detail: '地址格式错误' }) : null });
  await flush(); await h.elements.get('openSettings').onclick();
  await h.elements.get('saveSettings').onclick();
  assert.equal(h.elements.get('modalMask').classList.contains('open'), true);
  assert.match(h.elements.get('settingsError').textContent, /地址格式错误/);
});

test('saved secret fields clear immediately even if the configuration reload fails', async () => {
  let saved = false;
  const h = harness({ authenticated: true, request: async (url, options, reply) => {
    if (url === '/api/config' && options.method === 'POST') { saved = true; return reply(200, { ok: true }); }
    if (url === '/api/config' && saved) return reply(500, { detail: 'reload failed' });
    return null;
  } });
  await flush(); h.elements.get('TESLA_ACCESS_TOKEN').value = 'old-token';
  await h.elements.get('saveSettings').onclick();
  assert.equal(h.elements.get('TESLA_ACCESS_TOKEN').value, '');
});


test('native canvas button survives connection, stop and reconnect, and has no visible text', async () => {
  assert.match(html, /<button id="orb" type="button" aria-label="开始对话"[^>]*>\s*<canvas/);
  const h = harness({ authenticated: true }); await flush();
  const canvas = h.elements.get('voiceMatter'), button = h.elements.get('orb');
  assert.equal(h.visualInstances.length, 1);
  assert.equal(h.visualInstances[0].canvas, canvas);
  assert.equal(button.children[0], canvas);
  await h.run('start()');
  assert.equal(button.getAttribute('aria-label'), '取消连接');
  h.voice().open(); h.voice().message({ type: 'bridge.ready' });
  assert.equal(button.getAttribute('aria-label'), '结束对话');
  h.run('stop()');
  assert.equal(button.getAttribute('aria-label'), '开始对话');
  assert.equal(h.visualInstances[0].resets, 1);
  assert.equal(button.children[0], canvas);
  await readyVoice(h);
  assert.equal(button.children[0], canvas);
  assert.equal(button.textContent, '');
});

test('visual output uses the playing 20 ms RMS bin, never queued or silent audio', async () => {
  const h = harness({ authenticated: true }); await flush(); const socket = await readyVoice(h), ctx = h.contexts[0];
  const provider = h.visualInstances[0].provider;
  const mixed = Buffer.concat([Buffer.from(pcm(0.02, 0), 'base64'), Buffer.from(pcm(0.02, 8192), 'base64'), Buffer.from(pcm(0.02, 0), 'base64')]);
  socket.message({ type: 'session.output_audio.delta', delta: mixed.toString('base64') });
  assert.equal(provider().phase, 'listening', 'scheduled audio is not yet audible');
  ctx.advance(1.125); assert.equal(provider().output, 0);
  ctx.advance(1.145); closeTo(provider().output, 0.25); assert.equal(provider().phase, 'speaking');
  ctx.advance(1.165); assert.equal(provider().output, 0); assert.equal(provider().phase, 'listening');
  ctx.state = 'suspended'; ctx.currentTime = 1.145;
  assert.equal(provider().output, 0, 'a suspended context is not actual playback');
  ctx.state = 'running'; ctx.advance(1.19);
  assert.equal(provider().output, 0);
  output(socket, 0.5, 16384); output(socket, 0.5, 0);
  assert.equal(provider().output, 0, 'queued audio does not light the speaking visual before it plays');
  h.run('stop()');
  assert.equal(provider().phase, 'idle'); assert.equal(provider().output, 0);
  assertOnlyLiveMessages(socket);
});

test('microphone RMS drives only visualization while continuous input PCM is unchanged', async () => {
  const h = harness({ authenticated: true }); await flush(); const socket = await readyVoice(h), ctx = h.contexts[0];
  const provider = h.visualInstances[0].provider;
  input(h, 0.25); closeTo(provider().input, 0.25);
  assert.equal(provider().phase, 'listening');
  const bytes = Buffer.from(socket.sent[0].audio, 'base64');
  assert.equal(bytes.length, 1024);
  assert.equal(bytes.readInt16LE(0), 8191);
  ctx.advance(1.16); assert.equal(provider().input, 0, 'stale input envelope returns to rest');
  output(socket, 0.2, 8192); ctx.advance(1.29); input(h, 0);
  assert.equal(provider().phase, 'speaking'); assert.equal(socket.sent.length, 2);
  assert.ok(Buffer.from(socket.sent[1].audio, 'base64').every((value) => value === 0));
  assertOnlyLiveMessages(socket);
});

test('page lifecycle stops audio, destroys visual resources and mounts only one replacement', async () => {
  const h = harness({ authenticated: true }); await flush(); await readyVoice(h);
  h.windowListeners.get('pagehide')();
  assert.equal(h.visualInstances[0].destroyed, true);
  assert.equal(h.run('session'), null);
  assert.equal(h.streams[0].track.stopped, true);
  h.windowListeners.get('pageshow')(); h.windowListeners.get('pageshow')();
  assert.equal(h.visualInstances.length, 2);
});

function matterHarness({ webgl = true } = {}) {
  const canvas = new Element('voiceMatter'), parent = new Element('orb'); parent.appendChild(canvas);
  const frames = new Map(), listeners = new Map(), created = [], draws = [];
  const state = { phase: 'idle', input: 0, output: 0 }; let nextFrame = 0;
  const vector = () => ({ set(...values) { this.values = values; return this; } });
  class Geometry { constructor(radius, detail) { this.radius = radius; this.detail = detail; created.push(this); } dispose() { this.disposed = true; } }
  class Material { constructor(options) { Object.assign(this, options); created.push(this); } dispose() { this.disposed = true; } }
  class Renderer {
    constructor() { created.push(this); } setClearColor() {} setPixelRatio(ratio) { this.ratio = ratio; }
    setSize(width, height) { this.size = [width, height]; } render() { this.renders = (this.renders || 0) + 1; }
    dispose() { this.disposed = true; }
  }
  class Mesh { constructor() { this.rotation = {}; this.scale = { setScalar(value) { this.value = value; } }; created.push(this); } }
  const fallbackContext = Object.fromEntries(['setTransform', 'clearRect', 'save', 'translate', 'restore', 'beginPath', 'moveTo', 'lineTo', 'stroke'].map((name) => [name, (...args) => draws.push([name, args])]));
  const fallbackCanvases = [];
  const window = {
    devicePixelRatio: 3, matchMedia: () => ({ matches: false }),
    addEventListener(name, fn) { listeners.set(name, fn); }, removeEventListener(name) { listeners.delete(name); },
    ResizeObserver: class { constructor(callback) { this.callback = callback; created.push(this); } observe() {} disconnect() { this.disconnected = true; } },
    THREE: webgl ? {
      Scene: class { add() {} }, PerspectiveCamera: class { constructor() { this.position = vector(); } lookAt() {} updateProjectionMatrix() {} },
      WebGLRenderer: Renderer, IcosahedronGeometry: Geometry, ShaderMaterial: Material, Mesh,
      Vector3: class { constructor() { Object.assign(this, vector()); } }, Color: class {},
    } : null,
  };
  const context = vm.createContext({ window,
    document: { createElement() { const value = new Element(); value.getContext = () => fallbackContext; fallbackCanvases.push(value); return value; } },
    requestAnimationFrame(fn) { frames.set(++nextFrame, fn); return nextFrame; }, cancelAnimationFrame(id) { frames.delete(id); },
  });
  vm.runInContext(matterSource, context);
  const instance = window.createVoiceMatter(canvas, () => state);
  const step = (now) => { const pending = [...frames.values()]; frames.clear(); pending.forEach((callback) => callback(now)); };
  return { canvas, parent, state, frames, listeners, created, draws, fallbackCanvases, instance, step,
    material: () => created.find((value) => value instanceof Material), geometry: () => created.find((value) => value instanceof Geometry), renderer: () => created.find((value) => value instanceof Renderer),
  };
}

test('organic renderer keeps a visible idle wireframe, reacts to PCM, and moves its own light without pointer listeners', () => {
  const h = matterHarness(), material = h.material();
  assert.equal(h.geometry().detail, 4); assert.equal(material.wireframe, true);
  assert.match(material.vertexShader, /snoise/); assert.match(material.fragmentShader, /pointLightPosition/);
  assert.equal(h.renderer().ratio, 1.75, 'pixel ratio is bounded on dense displays');
  for (let i = 0; i < 20; i++) h.step(i * 16);
  const idle = material.uniforms.brightness.value;
  assert.ok(idle >= 0.3, 'idle visual remains visible');
  h.state.phase = 'listening'; for (let i = 20; i < 40; i++) h.step(i * 16);
  const listening = material.uniforms.brightness.value;
  h.state.phase = 'speaking'; h.state.output = 0.25; h.state.outputSpectrum = { low: 0, mid: 1, high: 0, centroid: 0.1 }; for (let i = 40; i < 50; i++) h.step(i * 16);
  assert.ok(material.uniforms.brightness.value > listening * 3);
  assert.ok(material.uniforms.midBand.value > 0.5);
  assert.ok(material.uniforms.lowBand.value < 0.01);
  h.state.output = 0; for (let i = 50; i < 100; i++) h.step(i * 16);
  assert.ok(material.uniforms.brightness.value < 0.5, 'silent output falls back to low light');
  const before = [...material.uniforms.pointLightPosition.value.values];
  h.step(3000); h.step(3064);
  assert.notDeepEqual(material.uniforms.pointLightPosition.value.values, before);
  assert.equal([...h.listeners.keys(), ...h.canvas.listeners.keys()].some((name) => /mouse|pointer/.test(name)), false);
  h.instance.reset(); h.step(3080); assert.ok(material.uniforms.midBand.value < 0.01);
  h.instance.destroy(); h.instance.destroy();
  assert.equal(h.frames.size, 0); assert.equal(h.listeners.size, 0); assert.equal(h.canvas.listeners.size, 0);
  assert.ok(h.created.filter((value) => typeof value.dispose === 'function').every((value) => value.disposed));
  assert.ok(h.created.some((value) => value.disconnected));
});

test('WebGL context loss switches to a separate 2D canvas and disposal cleans both paths', () => {
  const h = matterHarness(); let prevented = false;
  h.canvas.listeners.get('webglcontextlost')({ preventDefault() { prevented = true; } });
  assert.equal(prevented, true); assert.equal(h.canvas.hidden, true);
  assert.equal(h.fallbackCanvases.length, 1); assert.equal(h.parent.children.length, 2);
  h.step(16); assert.ok(h.draws.some(([name]) => name === 'stroke'));
  h.instance.destroy(); assert.equal(h.parent.children.length, 1); assert.equal(h.canvas.hidden, false);
  assert.equal(h.frames.size, 0);
  const noWebGL = matterHarness({ webgl: false });
  noWebGL.step(16); assert.ok(noWebGL.draws.some(([name]) => name === 'stroke'));
  noWebGL.instance.destroy(); assert.equal(noWebGL.frames.size, 0);
});


function sine(frequency, amplitude = 0.2, duration = 0.02, rate = 24000) {
  return Float32Array.from({ length: Math.round(rate * duration) }, (_, i) => amplitude * Math.sin(2 * Math.PI * frequency * i / rate));
}
function sinePcm(frequency, amplitude = 0.2, duration = 0.02) {
  const values = sine(frequency, amplitude, duration), bytes = Buffer.alloc(values.length * 2);
  values.forEach((value, index) => bytes.writeInt16LE(Math.round(value * 32767), index * 2));
  return bytes;
}

test('frequency profiles distinguish low, mid, high and mixed tones independent of volume', async () => {
  const h = harness({ authenticated: true }); await flush();
  const profile = (frequency, amplitude = 0.2) => { h.context.samples = sine(frequency, amplitude); return h.run('frequencyProfile(samples, 24000)'); };
  const low = profile(200), mid = profile(1000), high = profile(4000);
  assert.ok(low.low > 0.99); assert.ok(mid.mid > 0.99); assert.ok(high.high > 0.99);
  assert.ok(low.centroid < mid.centroid && mid.centroid < high.centroid);
  const quiet = profile(1000, 0.08), loud = profile(1000, 0.5);
  for (const band of ['low', 'mid', 'high', 'centroid']) assert.ok(Math.abs(quiet[band] - loud[band]) < 1e-6, `${band} changed with gain`);
  const bass = sine(200), treble = sine(4000);
  h.context.samples = bass.map((value, i) => value + treble[i]);
  const mix = h.run('frequencyProfile(samples, 24000)');
  assert.ok(mix.low > 0.4 && mix.high > 0.4);
  assert.equal(Object.values(profile(1000, 0)).every((value) => value === 0), true);
  assert.equal(Object.values(profile(1000, 0.001)).every((value) => value === 0), true, 'sub-threshold noise is not normalized into motion');
});

test('playing spectral windows follow all queued audio and clear their frequency on stop', async () => {
  const h = harness({ authenticated: true }); await flush(); const socket = await readyVoice(h), ctx = h.contexts[0];
  const provider = h.visualInstances[0].provider;
  socket.message({ type: 'session.output_audio.delta', delta: Buffer.concat([sinePcm(200), sinePcm(4000)]).toString('base64') });
  assert.equal(provider().outputSpectrum, null);
  ctx.advance(1.125); assert.ok(provider().outputSpectrum.low > 0.99);
  ctx.advance(1.145); assert.ok(provider().outputSpectrum.high > 0.99);
  ctx.advance(1.17); assert.equal(provider().outputSpectrum, null);
  socket.message({ type: 'session.output_audio.delta', delta: sinePcm(1000, 0.2, 0.5).toString('base64') });
  socket.message({ type: 'session.output_audio.delta', delta: sinePcm(4000, 0.2, 0.5).toString('base64') });
  assert.equal(provider().outputSpectrum, null);
  ctx.advance(1.30); assert.ok(provider().outputSpectrum.mid > 0.99);
  ctx.advance(1.80); assert.ok(provider().outputSpectrum.high > 0.99);
  h.run('stop()'); assert.equal(provider().phase, 'idle'); assert.equal(provider().output, 0);
  assert.equal(provider().outputSpectrum ?? null, null);
});

test('microphone frequency uses its real capture sample rate and never changes Live PCM', async () => {
  const h = harness({ authenticated: true }); await flush(); const socket = await readyVoice(h), ctx = h.contexts[0];
  const capture = sine(4000, 0.2, 1024 / 48000, 48000);
  ctx.processor.onaudioprocess({ inputBuffer: { getChannelData: () => capture } });
  assert.ok(h.visualInstances[0].provider().inputSpectrum.high > 0.99);
  assert.equal(socket.sent.length, 1); assert.equal(socket.sent[0].type, 'session.input_audio.append');
  assert.equal(Buffer.from(socket.sent[0].audio, 'base64').length, 1024);
});

test('wireframe shape responds to normalized spectral bands and not audible gain', () => {
  const h = matterHarness(), uniforms = h.material().uniforms;
  h.state.phase = 'speaking'; h.state.output = 0.08;
  h.state.outputSpectrum = { low: 1, mid: 0, high: 0, centroid: 0.02 };
  for (let i = 0; i < 40; i++) h.step(i * 16);
  const low = uniforms.lowBand.value, brightness = uniforms.brightness.value;
  h.state.output = 0.5;
  for (let i = 40; i < 80; i++) h.step(i * 16);
  assert.ok(Math.abs(uniforms.lowBand.value - low) < 1e-6);
  assert.ok(Math.abs(uniforms.brightness.value - brightness) < 1e-6);
  h.state.outputSpectrum = { low: 0, mid: 0, high: 1, centroid: 0.4 };
  for (let i = 80; i < 120; i++) h.step(i * 16);
  assert.ok(uniforms.lowBand.value < 0.01 && uniforms.highBand.value > 0.99);
  assert.match(h.material().vertexShader, /highBand.*snoise\(position \* 13/);
  h.state.output = 0;
  for (let i = 120; i < 180; i++) h.step(i * 16);
  assert.ok(uniforms.highBand.value < 0.001 && uniforms.lowBand.value < 0.001);
  h.instance.destroy();
});
