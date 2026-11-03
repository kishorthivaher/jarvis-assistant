const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');

const source = fs.readFileSync(
  path.join(__dirname, '..', 'static', 'js', 'voice-mode.js'),
  'utf8'
);

function createVoiceHarness(fetchHandler = async () => ({status: 200, ok: true, redirected: false, async json() { return {reply: 'ok'}; }})) {
  const elements = new Map();
  const timers = new Map();
  let timerId = 0;

  class Element {
    constructor(id) {
      this.id = id;
      this.textContent = '';
      this.disabled = false;
      this.listeners = {};
      this.attributes = {};
      this.dataset = {};
      this.classList = {
        add() {},
        remove() {},
        toggle() {}
      };
    }
    addEventListener(name, callback) { this.listeners[name] = callback; }
    setAttribute(name, value) { this.attributes[name] = value; }
    click() { if (this.listeners.click) this.listeners.click(); }
  }

  const ids = [
    'voiceModeSwitch', 'hudMic', 'hudVoiceStatus', 'hudVoiceHint',
    'hudResponse', 'hudVoiceEngine', 'view-voice-mode', 'hudLastResponse'
  ];
  ids.forEach(id => elements.set(id, new Element(id)));

  class FakeSpeechRecognition {
    constructor() {
      FakeSpeechRecognition.instance = this;
      this.startCalls = 0;
      this.stopCalls = 0;
    }
    start() {
      this.startCalls += 1;
      if (this.onstart) this.onstart();
    }
    stop() {
      this.stopCalls += 1;
      if (this.onend) this.onend();
    }
  }

  const document = {
    hidden: false,
    getElementById(id) {
      if (!elements.has(id)) elements.set(id, new Element(id));
      return elements.get(id);
    },
    querySelector(selector) {
      return selector === 'meta[name="jarvis-csrf-token"]'
        ? {content: 'voice-test-csrf-token'}
        : null;
    },
    querySelectorAll() { return []; },
    addEventListener() {},
  };
  const stream = {
    getTracks() { return []; },
    getAudioTracks() { return []; }
  };
  const window = {
    SpeechRecognition: FakeSpeechRecognition,
    localStorage: { getItem() { return null; }, setItem() {} },
    JarvisVoice: { speak() {}, stop() {}, isSpeaking() { return false; } },
    setTimeout(callback) {
      const id = ++timerId;
      timers.set(id, callback);
      return id;
    },
    clearTimeout(id) { timers.delete(id); },
    addEventListener() {},
    jarvisShowView() {},
    location: {assigned: [], assign(url) { this.assigned.push(url); }}
  };
  const navigator = {
    mediaDevices: {
      async getUserMedia() { return stream; }
    }
  };
  class MutationObserver {
    constructor(callback) { this.callback = callback; }
    observe() {}
  }

  const fetchCalls = [];
  vm.runInNewContext(source, {
    window,
    document,
    navigator,
    fetch: async (...args) => {
      fetchCalls.push(args);
      return fetchHandler(...args);
    },
    MutationObserver,
    console,
    Promise
  }, { filename: 'voice-mode.js' });

  return {
    mic: elements.get('hudMic'),
    recognition: FakeSpeechRecognition.instance,
    elements,
    window,
    fetchCalls
  };
}

test('expired voice chat session redirects to PIN login', async () => {
  const harness = createVoiceHarness(async () => ({
    status: 200,
    ok: true,
    redirected: true,
    async json() { throw new Error('Login HTML is not JSON'); }
  }));
  harness.recognition.onresult({
    resultIndex: 0,
    results: [{
      isFinal: true,
      length: 1,
      0: {transcript: 'Hello Jarvis status'}
    }]
  });
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(harness.window.location.assigned, ['/login']);
  const chatCall = harness.fetchCalls.find(([url]) => url === '/chat');
  assert.ok(chatCall);
  assert.equal(chatCall[1].headers['X-JARVIS-CSRF'], 'voice-test-csrf-token');
});

test('wake word does not request microphone until user opts in', () => {
  const harness = createVoiceHarness();
  assert.equal(harness.recognition.startCalls, 0);
  assert.equal(harness.mic.textContent, '🎙 ENABLE WAKE WORD');
  assert.equal(harness.mic.attributes['aria-pressed'], undefined);
});

test('wake-word button starts listening and a second click stops it', () => {
  const harness = createVoiceHarness();
  harness.mic.click();
  assert.equal(harness.recognition.startCalls, 1);
  assert.equal(harness.mic.textContent, '◉ WAKE WORD ON · CLICK TO STOP');
  assert.equal(harness.mic.attributes['aria-pressed'], 'true');

  harness.mic.click();
  assert.equal(harness.recognition.stopCalls, 1);
  assert.equal(harness.mic.textContent, '🎙 ENABLE WAKE WORD');
  assert.equal(harness.elements.get('hudVoiceStatus').textContent, 'STANDING BY');
});
