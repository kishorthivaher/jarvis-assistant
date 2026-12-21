const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');

const sourcePath = path.join(__dirname, '..', 'static', 'js', 'jarvis.js');
const source = fs.readFileSync(sourcePath, 'utf8');

class MockElement {
  // Like the DOM, textContent is the element's own text plus its children's text,
  // and assigning it replaces the children.
  get textContent() {
    return (this.ownText || '') + this.children.map(child => child.textContent).join('');
  }

  set textContent(value) {
    this.ownText = String(value);
    this.children = [];
  }

  constructor(id = '') {
    this.children = [];
    this.id = id;
    this.textContent = '';
    this.value = '';
    this.disabled = false;
    this.title = '';
    this.href = '';
    this.target = '';
    this.rel = '';
    this.className = '';
    this.dataset = {};
    this.style = {};
    this.children = [];
    this.listeners = {};
    this.scrollTop = 0;
    this.scrollHeight = 10;
    this.classList = {
      add: name => this.classes.add(name),
      remove: name => this.classes.delete(name),
      toggle: (name, force) => {
        const on = force === undefined ? !this.classes.has(name) : Boolean(force);
        if (on) this.classes.add(name); else this.classes.delete(name);
        return on;
      }
    };
    this.classes = new Set();
  }

  append(...nodes) {
    nodes.forEach(node => this.children.push(node));
  }

  setAttribute() {}

  remove() {}

  addEventListener(name, callback) {
    this.listeners[name] = callback;
  }

  appendChild(child) {
    this.children.push(child);
    return child;
  }

  replaceChildren(...children) {
    this.children = children;
  }

  focus() {
    this.focused = true;
  }
}

function makeResponse(status, body, options = {}) {
  return {
    status,
    ok: status >= 200 && status < 300,
    redirected: Boolean(options.redirected),
    async json() {
      if (options.invalidJson) {
        throw new Error('Invalid JSON');
      }
      return body;
    }
  };
}

function createHarness(fetchHandler = async () => makeResponse(200, {}), SpeechRecognitionImpl = null) {
  const ids = [
    'chat', 'message', 'form', 'send', 'voice', 'stopVoice', 'logout',
    'requests', 'tokens', 'remainingRequests', 'remainingTokens',
    'promptTokens', 'completionTokens', 'percentage', 'progress', 'usageDate'
  ];
  const elements = Object.fromEntries(ids.map(id => [id, new MockElement(id)]));
  const quickButton = new MockElement('quick');
  quickButton.dataset.msg = 'Quick hello';
  const fetchCalls = [];
  const speech = {
    cancelled: 0,
    spoken: [],
    cancel() { this.cancelled += 1; },
    getVoices() { return []; },
    speak(value) { this.spoken.push(value); }
  };
  const voiceOutput = {
    stop() { speech.cancel(); },
    speak(text, callbacks = {}) {
      speech.spoken.push({text});
      if (callbacks.onStart) callbacks.onStart();
      if (callbacks.onEnd) callbacks.onEnd();
      return Promise.resolve(true);
    },
    isSpeaking() { return false; }
  };
  const window = {
    location: { replacements: [], replace(url) { this.replacements.push(url); } },
    speechSynthesis: speech,
    JarvisVoice: voiceOutput,
    ...(SpeechRecognitionImpl ? { SpeechRecognition: SpeechRecognitionImpl } : {})
  };
  const document = {
    getElementById(id) {
      return elements[id] || (elements[id] = new MockElement(id));
    },
    createElement() {
      return new MockElement();
    },
    createTextNode(text) {
      const node = new MockElement();
      node.textContent = text;
      return node;
    },
    querySelectorAll(selector) {
      return selector === '[data-msg]' ? [quickButton] : [];
    }
  };
  const context = {
    window,
    document,
    fetch: async (...args) => {
      fetchCalls.push(args);
      return fetchHandler(...args);
    },
    confirm: () => true,
    alert: () => {},
    console: { error() {}, log() {} },
    SpeechSynthesisUtterance: class {
      constructor(text) { this.text = text; }
    },
    JSON,
    Number,
    Math,
    Array,
    String,
    Object,
    Promise
  };

  vm.runInNewContext(
    source + '\n;globalThis.__jarvisTest = { updateDashboard, sendMessage, loadHistory, loadUsage, addMessage };',
    context,
    { filename: 'jarvis.js' }
  );

  return { context, elements, quickButton, fetchCalls, speech, window };
}

test('frontend initializes and disables unsupported voice recognition', async () => {
  const harness = createHarness();
  await new Promise(resolve => setImmediate(resolve));

  assert.equal(harness.elements.voice.disabled, true);
  assert.equal(harness.elements.voice.textContent, 'Voice Not Supported');
  assert.ok(harness.fetchCalls.some(([url]) => url === '/usage'));
  assert.ok(harness.fetchCalls.some(([url]) => url === '/history'));
  assert.equal(harness.elements.send.disabled, false);
});

test('dashboard converts invalid and negative usage values to safe numbers', () => {
  const { context, elements } = createHarness();
  context.__jarvisTest.updateDashboard({
    requests: 'not-a-number',
    request_limit: -5,
    total_tokens: Infinity,
    token_limit: 1000,
    remaining_requests: NaN,
    remaining_tokens: -10,
    prompt_tokens: 'bad',
    completion_tokens: 20,
    token_percentage: 'invalid'
  });

  assert.equal(elements.requests.textContent, '0 / 0');
  assert.equal(elements.tokens.textContent, '0 / 1,000');
  assert.equal(elements.remainingRequests.textContent, '0');
  assert.equal(elements.remainingTokens.textContent, '0');
  assert.equal(elements.promptTokens.textContent, '0');
  assert.equal(elements.percentage.textContent, '0.00%');
  assert.equal(elements.progress.style.width, '0%');
});

test('chat displays server quota errors and restores the send controls', async () => {
  const harness = createHarness(async url => {
    if (url === '/chat') {
      return makeResponse(429, { error: 'Daily quota reached' });
    }
    return makeResponse(200, { requests: 1, token_percentage: 2 });
  });

  // Wait for the initial history restore to release the send button.
  await new Promise(resolve => setImmediate(resolve));
  harness.elements.message.value = 'Hello JARVIS';
  await harness.context.__jarvisTest.sendMessage('Hello JARVIS');

  const botMessages = harness.elements.chat.children.filter(
    item => item.className === 'msg bot'
  );
  assert.equal(botMessages.at(-1).textContent, 'Daily quota reached');
  assert.equal(harness.elements.send.disabled, false);
  assert.equal(harness.elements.message.value, '');
  assert.equal(harness.elements.message.focused, true);
  assert.ok(harness.fetchCalls.some(([url]) => url === '/usage'));
});

test('bot replies render markdown with DOM nodes and never as executable markup', () => {
  const { context, elements } = createHarness();
  const reply = '**bold** and `code` <img src=x onerror=alert(1)> see https://example.com/a';
  context.__jarvisTest.addMessage(reply, 'bot');

  const rendered = elements.chat.children.at(-1);
  assert.equal(rendered.textContent, 'bold and code <img src=x onerror=alert(1)> see https://example.com/a');
  const paragraph = rendered.children[0];
  const links = paragraph.children.filter(node => node.href);
  assert.deepEqual(links.map(node => node.href), ['https://example.com/a']);
  assert.ok(links.every(node => node.rel === 'noopener noreferrer'));
});

test('bot code fences become copyable code blocks', () => {
  const { context, elements } = createHarness();
  context.__jarvisTest.addMessage('Try:\n```js\nconsole.log(1)\n```', 'bot');

  const rendered = elements.chat.children.at(-1);
  const block = rendered.children.find(node => node.className === 'code-block');
  assert.ok(block, 'expected a code block');
  assert.match(block.textContent, /console\.log\(1\)/);
});

test('message rendering treats user content as text, not executable markup', () => {
  const { context, elements } = createHarness();
  const payload = '<img src=x onerror=alert(1)>';
  context.__jarvisTest.addMessage(payload, 'user');

  const rendered = elements.chat.children.at(-1);
  assert.equal(rendered.textContent, payload);
  assert.equal(rendered.children.length, 0);
});



test('voice recognition reports microphone permission errors clearly', async () => {
  class FakeSpeechRecognition {
    constructor() { FakeSpeechRecognition.instance = this; }
    start() { this.started = true; }
    stop() { this.stopped = true; }
  }

  const harness = createHarness(undefined, FakeSpeechRecognition);
  harness.elements.voice.listeners.click();
  assert.equal(FakeSpeechRecognition.instance.started, true);

  FakeSpeechRecognition.instance.onerror({ error: 'not-allowed' });
  const botMessages = harness.elements.chat.children.filter(
    item => item.className === 'msg bot'
  );
  assert.match(botMessages.at(-1).textContent, /Microphone permission denied/i);
});

test('voice recognition start exceptions restore the button and show guidance', () => {
  class FakeSpeechRecognition {
    constructor() { FakeSpeechRecognition.instance = this; }
    start() { throw new Error('recognition already started'); }
    stop() {}
  }

  const harness = createHarness(undefined, FakeSpeechRecognition);
  harness.elements.voice.listeners.click();

  assert.equal(harness.elements.voice.textContent, '🎙 Voice');
  assert.equal(harness.elements.voice.classes.has('listening'), false);
  const botMessages = harness.elements.chat.children.filter(
    item => item.className === 'msg bot'
  );
  assert.match(botMessages.at(-1).textContent, /Voice could not start/i);
});

test('voice recognition end event always resets listening UI', () => {
  class FakeSpeechRecognition {
    constructor() { FakeSpeechRecognition.instance = this; }
    start() { this.onstart(); }
    stop() { this.stopped = true; }
  }

  const harness = createHarness(undefined, FakeSpeechRecognition);
  const recognition = FakeSpeechRecognition.instance;
  harness.elements.voice.listeners.click();
  assert.equal(harness.elements.voice.textContent, '🔴 Listening...');
  assert.equal(harness.elements.voice.classes.has('listening'), true);

  recognition.onend();
  assert.equal(harness.elements.voice.textContent, '🎙 Voice');
  assert.equal(harness.elements.voice.classes.has('listening'), false);
});

test('successful chat replies render, speak, and update dashboard usage', async () => {
  const harness = createHarness(async url => {
    if (url === '/chat') {
      return makeResponse(200, {
        reply: 'Vanakkam Boss!',
        usage: { requests: 2, request_limit: 100, token_percentage: 12.5 }
      });
    }
    return makeResponse(200, {});
  });

  await new Promise(resolve => setImmediate(resolve));
  await harness.context.__jarvisTest.sendMessage('Hi');

  const botMessages = harness.elements.chat.children.filter(
    item => item.className === 'msg bot'
  );
  assert.equal(botMessages.at(-1).textContent, 'Vanakkam Boss!');
  assert.equal(harness.speech.spoken.length, 1);
  assert.equal(harness.speech.spoken[0].text, 'Vanakkam Boss!');
  assert.equal(harness.elements.requests.textContent, '2 / 100');
  assert.equal(harness.elements.percentage.textContent, '12.50%');
});

test('network failures show a friendly message and restore the send controls', async () => {
  const harness = createHarness(async url => {
    if (url === '/chat') {
      throw new Error('network unavailable');
    }
    return makeResponse(200, {});
  });

  await new Promise(resolve => setImmediate(resolve));
  await harness.context.__jarvisTest.sendMessage('Can you hear me?');

  const botMessages = harness.elements.chat.children.filter(
    item => item.className === 'msg bot'
  );
  assert.match(botMessages.at(-1).textContent, /connection issue/i);
  assert.equal(harness.elements.send.disabled, false);
  assert.equal(harness.elements.message.focused, true);
});

test('expired chat sessions redirect to login without rendering a reply', async () => {
  const harness = createHarness(async url => {
    if (url === '/chat') {
      return makeResponse(401, { error: 'Unauthorized' });
    }
    return makeResponse(200, {});
  });

  await new Promise(resolve => setImmediate(resolve));
  await harness.context.__jarvisTest.sendMessage('Hello');

  assert.deepEqual(harness.window.location.replacements, ['/login']);
  assert.equal(
    harness.elements.chat.children.filter(item => item.className === 'msg bot').length,
    0
  );
  assert.equal(harness.elements.send.disabled, false);
});

test('history restores only valid user and assistant messages', async () => {
  const harness = createHarness(async url => {
    if (url === '/history') {
      return makeResponse(200, {
        messages: [
          { role: 'user', content: 'Vanakkam' },
          { role: 'system', content: 'must not render' },
          { role: 'assistant', content: 'Hello Boss' },
          { role: 'assistant', content: 123 },
          null
        ]
      });
    }
    return makeResponse(200, {});
  });

  await harness.context.__jarvisTest.loadHistory();

  assert.deepEqual(
    harness.elements.chat.children.map(item => item.textContent),
    ['Vanakkam', 'Hello Boss']
  );
  assert.equal(harness.elements.send.disabled, false);
});


test('voice recognition handles missing or empty transcript results safely', () => {
  class FakeSpeechRecognition {
    constructor() { FakeSpeechRecognition.instance = this; }
    start() {}
    stop() {}
  }

  const harness = createHarness(undefined, FakeSpeechRecognition);
  FakeSpeechRecognition.instance.onresult({ results: [] });

  const botMessages = harness.elements.chat.children.filter(
    item => item.className === 'msg bot'
  );
  assert.match(botMessages.at(-1).textContent, /Voice not clear/i);
});

test('stop speaking recovers the voice button if recognition.stop throws', () => {
  class FakeSpeechRecognition {
    constructor() { FakeSpeechRecognition.instance = this; }
    start() { this.onstart(); }
    stop() { throw new Error('stop failed'); }
  }

  const harness = createHarness(undefined, FakeSpeechRecognition);
  harness.elements.voice.listeners.click();
  assert.equal(harness.elements.voice.textContent, '🔴 Listening...');

  assert.doesNotThrow(() => harness.elements.stopVoice.listeners.click());
  assert.equal(harness.elements.voice.textContent, '🎙 Voice');
  assert.equal(harness.elements.voice.classes.has('listening'), false);
});


test('Devices is an allowed dashboard view', () => {
  assert.match(source, /const allowed = \[[^\]]*['"]devices['"]/);
});
