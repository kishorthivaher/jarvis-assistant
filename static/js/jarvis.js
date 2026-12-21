'use strict';

const byId = id => document.getElementById(id);
const chat = byId('chat');
const input = byId('message');
const form = byId('form');
const send = byId('send');
const voiceButton = byId('voice');
const stopVoiceButton = byId('stopVoice');
const logoutButton = byId('logout');
const voiceStage = byId('voiceStage');
const voiceState = byId('voiceState');
const toast = byId('toast');

function toggleClass(element, name, enabled) {
  if (!element || !element.classList) return;
  if (enabled) element.classList.add(name);
  else element.classList.remove(name);
}

let recognition = null;
let isListening = false;
let historyMessages = [];
let toastHandle = null;
let automationTasks = [];
let financeEntries = [];
let automationPollHandle = null;
let pushRegistration = null;
let voiceInputLanguage = 'ta-IN';
try {
  const savedVoiceLanguage = window.localStorage.getItem('jarvis-voice-input-language');
  if (savedVoiceLanguage === 'ta-IN' || savedVoiceLanguage === 'en-IN') {
    voiceInputLanguage = savedVoiceLanguage;
  }
} catch (_error) {}


function showToast(message) {
  if (!toast) return;
  toast.textContent = message;
  toast.classList.add('show');
  window.clearTimeout(toastHandle);
  toastHandle = window.setTimeout(() => toast.classList.remove('show'), 3200);
}

function goToLogin() {
  if (window.JarvisVoice) window.JarvisVoice.stop();
  if (chat) chat.replaceChildren();
  window.location.replace('/login');
}

function financeCurrency(value) {
  return new Intl.NumberFormat('en-IN', {
    style: 'currency', currency: 'INR', maximumFractionDigits: 2
  }).format(Number(value) || 0);
}

function renderFinanceEntries(entries) {
  const list = byId('financeList');
  if (!list) return;
  list.replaceChildren();
  byId('financeCount').textContent = entries.length + ' ENTRIES';
  if (!entries.length) {
    const empty = document.createElement('div');
    empty.className = 'empty-state';
    empty.textContent = 'No finance entries yet. Chat-la expense or profit type pannunga.';
    list.appendChild(empty);
    return;
  }

  entries.forEach(entry => {
    const row = document.createElement('article');
    row.className = 'finance-entry';
    const info = document.createElement('div');
    info.className = 'finance-entry-info';
    const title = document.createElement('strong');
    title.textContent = entry.category || 'Finance entry';
    const note = document.createElement('span');
    note.textContent = entry.note || '';
    const date = document.createElement('small');
    date.textContent = entry.entry_date || '';
    info.append(title, note, date);

    const amount = document.createElement('strong');
    amount.className = 'finance-entry-amount ' + (
      entry.entry_type === 'expense' || entry.entry_type === 'trade_loss'
        ? 'negative' : 'positive'
    );
    const sign = entry.entry_type === 'expense' || entry.entry_type === 'trade_loss'
      ? '−' : '+';
    amount.textContent = sign + financeCurrency(entry.amount);

    const remove = document.createElement('button');
    remove.type = 'button';
    remove.className = 'finance-delete';
    remove.textContent = 'Delete';
    remove.setAttribute('aria-label', 'Delete finance entry');
    remove.dataset.deleteEntry = entry.entry_id;
    row.append(info, amount, remove);
    list.appendChild(row);
  });
}

async function loadFinanceEntries() {
  const list = byId('financeList');
  if (!list) return;
  try {
    const response = await apiFetch('/api/finance/entries');
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || 'Finance entries unavailable.');
    financeEntries = Array.isArray(data.entries) ? data.entries : [];
    const totals = data.totals || {};
    byId('financeExpenses').textContent = financeCurrency(totals.expenses);
    byId('financeProfit').textContent = financeCurrency(totals.trade_profit);
    byId('financeLoss').textContent = financeCurrency(totals.trade_loss);
    byId('financeNet').textContent = financeCurrency(totals.net_trade);
    renderFinanceEntries(financeEntries);
  } catch (error) {
    if (error.message !== 'Session expired') {
      list.textContent = error.message || 'Could not load finance entries.';
    }
  }
}

async function deleteFinanceEntry(entryId, button) {
  if (!entryId || !button || button.disabled) return;
  if (!window.confirm('Boss, indha finance entry delete pannalama?')) return;

  button.disabled = true;
  button.setAttribute('aria-busy', 'true');
  try {
    const response = await apiFetch('/api/finance/entries/' + encodeURIComponent(entryId), {
      method: 'DELETE'
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || 'Could not delete entry.');
    showToast('Finance entry deleted.');
    await loadFinanceEntries();
  } catch (error) {
    if (error.message !== 'Session expired') showToast(error.message || 'Delete failed.');
  } finally {
    if (button.isConnected) {
      button.disabled = false;
      button.removeAttribute('aria-busy');
    }
  }
}


function formatNumber(value) {
  value = Number(value);
  return (Number.isFinite(value) ? Math.max(0, value) : 0).toLocaleString('en-IN');
}

function setVoiceState(state, active = false) {
  if (voiceState) voiceState.textContent = state;
  toggleClass(voiceStage, 'active', active);
}

// Safe rich text for bot replies. Everything is built with DOM nodes and
// textContent (never innerHTML), and links are limited to http(s) URLs.
const INLINE_PATTERN = /(`[^`\n]+`)|(\*\*[^*\n]+\*\*)|(https?:\/\/[^\s<>()]*[^\s<>().,;:!?'"])/g;

function appendInline(parent, text) {
  let last = 0;
  let match;
  INLINE_PATTERN.lastIndex = 0;
  while ((match = INLINE_PATTERN.exec(text)) !== null) {
    if (match.index > last) parent.appendChild(document.createTextNode(text.slice(last, match.index)));
    if (match[1]) {
      const code = document.createElement('code');
      code.textContent = match[1].slice(1, -1);
      parent.appendChild(code);
    } else if (match[2]) {
      const strong = document.createElement('strong');
      strong.textContent = match[2].slice(2, -2);
      parent.appendChild(strong);
    } else {
      const link = document.createElement('a');
      link.href = match[3];
      link.textContent = match[3];
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
      parent.appendChild(link);
    }
    last = INLINE_PATTERN.lastIndex;
  }
  if (last < text.length) parent.appendChild(document.createTextNode(text.slice(last)));
}

async function copyText(value) {
  try {
    await navigator.clipboard.writeText(value);
    return true;
  } catch (_) {
    const area = document.createElement('textarea');
    area.value = value;
    area.setAttribute('readonly', '');
    area.style.cssText = 'position:fixed;opacity:0;top:0;left:0';
    document.body.appendChild(area);
    area.select();
    let ok = false;
    try { ok = document.execCommand('copy'); } catch (_) { ok = false; }
    area.remove();
    return ok;
  }
}

function makeCopyButton(label, getText, className) {
  const button = document.createElement('button');
  button.type = 'button';
  button.className = className;
  button.textContent = label;
  button.addEventListener('click', async () => {
    const ok = await copyText(getText());
    button.textContent = ok ? 'Copied' : 'Copy failed';
    button.classList.toggle('done', ok);
    setTimeout(() => {
      button.textContent = label;
      button.classList.remove('done');
    }, 1600);
  });
  return button;
}

function buildCodeBlock(code, language) {
  const wrap = document.createElement('div');
  wrap.className = 'code-block';
  const head = document.createElement('div');
  head.className = 'code-head';
  const lang = document.createElement('span');
  lang.textContent = (language || 'code').slice(0, 24);
  head.append(lang, makeCopyButton('Copy', () => code, 'code-copy'));
  const pre = document.createElement('pre');
  const inner = document.createElement('code');
  inner.textContent = code;
  pre.appendChild(inner);
  wrap.append(head, pre);
  return wrap;
}

function renderRichText(container, text) {
  const lines = String(text).replace(/\r\n/g, '\n').split('\n');
  let paragraph = [];
  let list = null;
  let listType = '';

  const flushParagraph = () => {
    if (!paragraph.length) return;
    const block = document.createElement('p');
    paragraph.forEach((line, index) => {
      if (index) block.appendChild(document.createElement('br'));
      appendInline(block, line);
    });
    container.appendChild(block);
    paragraph = [];
  };
  const flushList = () => { list = null; listType = ''; };

  for (let i = 0; i < lines.length; i += 1) {
    const line = lines[i];
    const fence = line.match(/^\s*```\s*([\w+#.-]*)\s*$/);
    if (fence) {
      flushParagraph();
      flushList();
      const body = [];
      i += 1;
      while (i < lines.length && !/^\s*```\s*$/.test(lines[i])) {
        body.push(lines[i]);
        i += 1;
      }
      container.appendChild(buildCodeBlock(body.join('\n'), fence[1]));
      continue;
    }
    const heading = line.match(/^\s{0,3}#{1,4}\s+(.+)$/);
    if (heading) {
      flushParagraph();
      flushList();
      const block = document.createElement('div');
      block.className = 'md-heading';
      appendInline(block, heading[1]);
      container.appendChild(block);
      continue;
    }
    const bullet = line.match(/^\s*[-*\u2022]\s+(.+)$/);
    const numbered = line.match(/^\s*\d+[.)]\s+(.+)$/);
    if (bullet || numbered) {
      flushParagraph();
      const type = bullet ? 'ul' : 'ol';
      if (!list || listType !== type) {
        list = document.createElement(type);
        listType = type;
        container.appendChild(list);
      }
      const item = document.createElement('li');
      appendInline(item, (bullet || numbered)[1]);
      list.appendChild(item);
      continue;
    }
    if (!line.trim()) {
      flushParagraph();
      flushList();
      continue;
    }
    flushList();
    paragraph.push(line);
  }
  flushParagraph();
}

function addMessage(text, who) {
  const element = document.createElement('div');
  element.className = 'msg ' + who;
  element.textContent = text;

  if (who === 'bot' && text.startsWith('Website: https://')) {
    const url = text.slice(9).trim();
    element.textContent = 'Website: ';
    const link = document.createElement('a');
    link.href = url;
    link.textContent = url;
    link.target = '_blank';
    link.rel = 'noopener noreferrer';
    element.appendChild(link);
  } else if (who === 'bot') {
    element.textContent = '';
    element.classList.add('rich');
    renderRichText(element, text);
    if (text.length > 80) {
      const actions = document.createElement('div');
      actions.className = 'msg-actions';
      actions.appendChild(makeCopyButton('Copy reply', () => text, 'msg-copy'));
      element.appendChild(actions);
    }
  }

  chat.appendChild(element);
  chat.scrollTop = chat.scrollHeight;
}

function renderMessages(messages) {
  chat.replaceChildren();
  if (!messages.length) {
    addMessage('Vanakkam Boss! Naan JARVIS. Sollunga, enna help venum?', 'bot');
    return;
  }
  messages.forEach(item => {
    if (item && typeof item.content === 'string' &&
        (item.role === 'user' || item.role === 'assistant')) {
      addMessage(item.content, item.role === 'user' ? 'user' : 'bot');
    }
  });
}

function speakReply(text) {
  if (recognition && isListening) {
    try { recognition.stop(); } catch (_) { isListening = false; }
  }
  if (!window.JarvisVoice) {
    setVoiceState('JARVIS STANDING BY', false);
    return;
  }
  window.JarvisVoice.speak(text, {
    onStart: () => setVoiceState('JARVIS SPEAKING', true),
    onEnd: () => setVoiceState('JARVIS STANDING BY', false),
    onError: message => {
      setVoiceState('JARVIS VOICE UNAVAILABLE', false);
      showToast(message);
    }
  });
}

async function apiFetch(url, options = {}) {
  const response = await fetch(url, {cache: 'no-store', ...options});
  if (response.status === 401 || response.redirected) {
    goToLogin();
    throw new Error('Session expired');
  }
  return response;
}

function updateDashboard(data) {
  if (!data) return;
  const requests = Number(data.requests) || 0;
  const requestLimit = Number(data.request_limit) || 0;
  const totalTokens = Number(data.total_tokens) || 0;
  const tokenLimit = Number(data.token_limit) || 0;
  const promptTokens = Number(data.prompt_tokens) || 0;
  const completionTokens = Number(data.completion_tokens) || 0;
  const remainingRequests = Number(data.remaining_requests) || 0;
  const remainingTokens = Number(data.remaining_tokens) || 0;
  const rawPercentage = Number(data.token_percentage);
  const percentage = Number.isFinite(rawPercentage) ? Math.max(0, rawPercentage) : 0;
  const safePercent = Math.min(100, percentage);

  byId('requests').textContent = formatNumber(requests) + ' / ' + formatNumber(requestLimit);
  byId('tokens').textContent = formatNumber(totalTokens) + ' / ' + formatNumber(tokenLimit);
  byId('remainingRequests').textContent = formatNumber(remainingRequests);
  byId('remainingTokens').textContent = formatNumber(remainingTokens);
  byId('promptTokens').textContent = formatNumber(promptTokens);
  byId('completionTokens').textContent = formatNumber(completionTokens);
  byId('percentage').textContent = percentage.toFixed(2) + '%';
  byId('usageRing').style.background =
    'conic-gradient(var(--accent) ' + (safePercent * 3.6) + 'deg, var(--line) 0deg)';
  const legacyProgress = byId('progress');
  if (legacyProgress) legacyProgress.style.width = safePercent + '%';
  byId('usageDate').textContent = 'DATE: ' + (data.date || 'TODAY');

  byId('analyticsRequests').textContent = formatNumber(requests);
  byId('analyticsRequestLimit').textContent = 'of ' + formatNumber(requestLimit) + ' daily';
  byId('analyticsTokens').textContent = formatNumber(totalTokens);
  byId('analyticsTokenLimit').textContent = 'of ' + formatNumber(tokenLimit) + ' daily';
  byId('analyticsPrompt').textContent = formatNumber(promptTokens);
  byId('analyticsCompletion').textContent = formatNumber(completionTokens);
  byId('analyticsPercent').textContent = percentage.toFixed(2) + '%';
  byId('analyticsBar').style.width = safePercent + '%';
  byId('analyticsDate').textContent = data.date || 'TODAY';
}

function updateRenderUsage(data) {
  if (!data) return;
  const used = Number(data.used_gb) || 0;
  const limit = Number(data.included_gb) || 0;
  const remaining = Number(data.remaining_gb) || 0;
  const percent = Number(data.percentage) || 0;
  byId('renderBandwidthUsed').textContent = used.toFixed(3) + ' GB';
  byId('renderBandwidthLimit').textContent = limit.toFixed(2) + ' GB';
  byId('renderBandwidthRemaining').textContent = remaining.toFixed(3) + ' GB';
  byId('renderBandwidthPercent').textContent = percent.toFixed(1) + '%';
  byId('renderBandwidthBar').style.width = Math.min(100, Math.max(0, percent)) + '%';
  byId('renderBandwidthPeriod').textContent = data.month || 'Current month';
  const status = byId('renderBandwidthStatus');
  if (!data.configured) {
    status.textContent = 'Render API key is not configured yet. Live metrics will appear after the server environment is configured.';
  } else if (data.status === 'sync_error') {
    status.textContent = 'Render metrics could not be refreshed. Showing previously saved data.';
  } else if (!data.data_complete) {
    status.textContent = 'Tracking started mid-month or a metrics gap was detected. This month’s total may be incomplete.';
  } else {
    status.textContent = 'Metrics are collected from Render and saved in JARVIS history. Last sync: ' + (data.last_synced_at || 'pending');
  }
  const breakdown = byId('renderServiceBreakdown');
  breakdown.replaceChildren();
  (Array.isArray(data.services) ? data.services : []).forEach(service => {
    const row = document.createElement('div');
    row.className = 'render-service-row';
    const name = document.createElement('span');
    name.textContent = service.service_id || 'Render service';
    const value = document.createElement('strong');
    value.textContent = (Number(service.used_gb) || 0).toFixed(3) + ' GB';
    row.append(name, value);
    breakdown.append(row);
  });
}

async function loadRenderUsage() {
  try {
    const response = await apiFetch('/api/usage/render');
    if (!response.ok) throw new Error('Render usage unavailable');
    updateRenderUsage(await response.json());
  } catch (error) {
    const status = byId('renderBandwidthStatus');
    if (status) status.textContent = 'Render usage is temporarily unavailable. Existing saved data has not been changed.';
    console.error('Render usage loading error:', error);
  }
}

async function loadUsage() {
  try {
    const response = await apiFetch('/usage');
    if (!response.ok) throw new Error('Usage unavailable');
    updateDashboard(await response.json());
  } catch (error) {
    console.error('Usage loading error:', error);
  }
  loadRenderUsage();
}


const renderUsageRefresh = byId('renderUsageRefresh');
if (renderUsageRefresh) renderUsageRefresh.addEventListener('click', loadRenderUsage);

async function loadHistory() {
  send.disabled = true;
  try {
    const response = await apiFetch('/history');
    if (!response.ok) throw new Error('History unavailable');
    const data = await response.json();
    historyMessages = Array.isArray(data.messages) ? data.messages : [];
    renderMessages(historyMessages);
    renderHistoryList(historyMessages);
  } catch (error) {
    console.error('History loading error:', error);
  } finally {
    send.disabled = false;
  }
}

function renderHistoryList(messages) {
  const list = byId('historyList');
  const query = (byId('historySearch').value || '').trim().toLowerCase();
  const filtered = messages.filter(item =>
    item && typeof item.content === 'string' &&
    (!query || item.content.toLowerCase().includes(query) ||
      String(item.role).toLowerCase().includes(query))
  );
  byId('historyCount').textContent = filtered.length + ' MESSAGES';
  list.replaceChildren();
  if (!filtered.length) {
    const empty = document.createElement('div');
    empty.className = 'empty-state';
    empty.textContent = query ? 'No matching messages found.' : 'No conversation history yet.';
    list.appendChild(empty);
    return;
  }
  filtered.slice().reverse().forEach(item => {
    const row = document.createElement('article');
    row.className = 'history-item';
    const role = document.createElement('div');
    role.className = 'history-role' + (item.role === 'user' ? ' user-role' : '');
    role.textContent = item.role === 'user' ? 'YOU' : 'JARVIS';
    const content = document.createElement('div');
    content.className = 'history-content';
    content.textContent = item.content;
    row.append(role, content);
    list.appendChild(row);
  });
}

async function loadProviders() {
  try {
    const response = await apiFetch('/api/dashboard/providers');
    if (!response.ok) throw new Error('Provider status unavailable');
    const data = await response.json();
    byId('activeProvider').textContent = data.active_provider || 'Unavailable';
    byId('sidebarProvider').textContent = data.active_provider || 'Unavailable';
    const active = data.active_provider && data.active_provider !== 'Unavailable';
    toggleClass(byId('sidebarProviderDot'), 'offline', !active);

    const list = byId('providerList');
    list.replaceChildren();
    (Array.isArray(data.providers) ? data.providers : []).forEach(provider => {
      const row = document.createElement('div');
      row.className = 'provider-row';
      const details = document.createElement('div');
      const name = document.createElement('div');
      name.className = 'provider-name';
      name.textContent = provider.name || 'AI provider';
      const role = document.createElement('div');
      role.className = 'provider-role';
      role.textContent = provider.role || '';
      details.append(name, role);
      const status = document.createElement('span');
      status.className = 'provider-status' + (provider.configured ? '' : ' offline');
      status.textContent = provider.configured ? 'CONFIGURED' : 'NOT SET';
      row.append(details, status);
      list.appendChild(row);
    });
  } catch (error) {
    byId('activeProvider').textContent = 'Unavailable';
    byId('sidebarProvider').textContent = 'Unavailable';
    byId('sidebarProviderDot').classList.add('offline');
    byId('providerList').textContent = 'Provider status could not be loaded.';
    console.error('Provider status error:', error);
  }
}

async function loadMemories() {
  const list = byId('memoryList');
  list.innerHTML = '<div class="empty-state">Loading saved memories…</div>';
  try {
    const response = await apiFetch('/api/dashboard/memories');
    if (!response.ok) throw new Error('Memory list unavailable');
    const data = await response.json();
    const memories = Array.isArray(data.memories) ? data.memories : [];
    byId('memoryCount').textContent = memories.length + ' MEMORIES';
    list.replaceChildren();
    if (!memories.length) {
      const empty = document.createElement('div');
      empty.className = 'empty-state';
      empty.textContent = 'No saved memories yet. Add the first one above.';
      list.appendChild(empty);
      return;
    }
    memories.forEach(memory => {
      const row = document.createElement('article');
      row.className = 'memory-item';
      const copy = document.createElement('div');
      copy.className = 'memory-copy';
      const key = document.createElement('div');
      key.className = 'memory-key';
      key.textContent = memory.key;
      const value = document.createElement('div');
      value.className = 'memory-value';
      value.textContent = memory.value;
      copy.append(key, value);
      const remove = document.createElement('button');
      remove.type = 'button';
      remove.className = 'delete-memory';
      remove.textContent = 'Delete';
      remove.addEventListener('click', () => deleteMemory(memory.key));
      row.append(copy, remove);
      list.appendChild(row);
    });
  } catch (error) {
    list.innerHTML = '<div class="empty-state">Could not load saved memories.</div>';
    console.error('Memory loading error:', error);
  }
}

async function saveMemory(event) {
  event.preventDefault();
  const key = byId('memoryKey').value.trim();
  const value = byId('memoryValue').value.trim();
  if (!key || !value) return;
  try {
    const response = await apiFetch('/api/dashboard/memories', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({key, value})
    });
    const data = await response.json();
    if (!response.ok || !data.success) throw new Error(data.error || 'Save failed');
    byId('memoryForm').reset();
    showToast('Memory saved successfully.');
    loadMemories();
  } catch (error) {
    showToast(error.message || 'Memory could not be saved.');
  }
}

async function deleteMemory(key) {
  if (!window.confirm('Delete the memory "' + key + '"? This cannot be undone.')) return;
  try {
    const response = await apiFetch('/api/dashboard/memories', {
      method: 'DELETE',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({key})
    });
    const data = await response.json();
    if (!response.ok || !data.deleted) throw new Error(data.error || 'Delete failed');
    showToast('Selected memory deleted.');
    loadMemories();
  } catch (error) {
    showToast(error.message || 'Memory could not be deleted.');
  }
}

function formatTaskDate(timestamp) {
  const date = new Date(Number(timestamp) * 1000);
  return Number.isNaN(date.getTime()) ? 'Unknown date' : date.toLocaleString('en-IN', {
    dateStyle: 'medium', timeStyle: 'short'
  });
}

function renderAutomationTasks(tasks) {
  const list = byId('automationList');
  if (!list) return;
  automationTasks = Array.isArray(tasks) ? tasks : [];
  const visible = automationTasks.filter(task => task && task.status !== 'cancelled');
  byId('automationCount').textContent = visible.length + ' TASKS';
  list.replaceChildren();
  if (!visible.length) {
    const empty = document.createElement('div');
    empty.className = 'empty-state';
    empty.textContent = 'No reminders yet. Create your first task above.';
    list.appendChild(empty);
    return;
  }
  visible.forEach(task => {
    const row = document.createElement('article');
    row.className = 'automation-item';
    const copy = document.createElement('div');
    copy.className = 'automation-copy';
    const title = document.createElement('strong');
    title.className = 'automation-title';
    title.textContent = task.title;
    const meta = document.createElement('div');
    meta.className = 'automation-meta';
    const repeat = task.recurrence === 'daily' ? 'DAILY' :
      task.recurrence === 'weekly' ? 'WEEKLY' : 'ONCE';
    meta.textContent = formatTaskDate(task.due_at) + ' · ' + repeat + ' · ' +
      String(task.status || 'pending').toUpperCase();
    copy.append(title, meta);
    row.appendChild(copy);
    if (task.status === 'pending' || task.status === 'notified') {
      const actions = document.createElement('div');
      actions.className = 'automation-actions';
      const complete = document.createElement('button');
      complete.type = 'button';
      complete.className = 'automation-complete';
      complete.textContent = 'Complete';
      complete.addEventListener('click', () => updateAutomationTask(task.task_id, 'complete'));
      const cancel = document.createElement('button');
      cancel.type = 'button';
      cancel.className = 'automation-cancel';
      cancel.textContent = 'Cancel';
      cancel.addEventListener('click', () => updateAutomationTask(task.task_id, 'cancel'));
      actions.append(complete, cancel);
      row.appendChild(actions);
    }
    list.appendChild(row);
  });
}

async function loadAutomationTasks() {
  try {
    const response = await apiFetch('/api/automation/tasks');
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || 'Reminders unavailable');
    renderAutomationTasks(data.tasks);
  } catch (error) {
    if (error.message !== 'Session expired') showToast(error.message || 'Could not load reminders.');
  }
}

async function saveAutomationTask(event) {
  event.preventDefault();
  const title = byId('automationTitle').value.trim();
  const localDue = byId('automationDue').value;
  if (!title || !localDue) {
    showToast('Enter a reminder title and date/time.');
    return;
  }
  const due = new Date(localDue);
  if (Number.isNaN(due.getTime())) {
    showToast('Choose a valid date and time.');
    return;
  }
  const button = byId('automationSave');
  button.disabled = true;
  try {
    const response = await apiFetch('/api/automation/tasks', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({
        title,
        due_at: due.toISOString(),
        recurrence: byId('automationRecurrence').value
      })
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || 'Could not save reminder.');
    byId('automationForm').reset();
    showToast('Reminder saved successfully.');
    await loadAutomationTasks();
  } catch (error) {
    if (error.message !== 'Session expired') showToast(error.message || 'Could not save reminder.');
  } finally {
    button.disabled = false;
  }
}

async function updateAutomationTask(taskId, action) {
  try {
    const response = await apiFetch('/api/automation/tasks/' + encodeURIComponent(taskId), {
      method: 'PATCH',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({action})
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || 'Task update failed.');
    showToast(action === 'complete' ? 'Task marked complete.' : 'Reminder cancelled.');
    await loadAutomationTasks();
  } catch (error) {
    if (error.message !== 'Session expired') showToast(error.message || 'Task update failed.');
  }
}

function base64UrlToBytes(value) {
  const padded = value.replace(/-/g, '+').replace(/_/g, '/') +
    '='.repeat((4 - value.length % 4) % 4);
  return Uint8Array.from(atob(padded), char => char.charCodeAt(0));
}

function setPushStatus(message, enabled = false) {
  const status = byId('pushStatus');
  const button = byId('pushToggle');
  if (status) status.textContent = message;
  if (button) button.textContent = enabled ? 'Disable background alerts' : 'Enable background alerts';
}

async function registerPushService() {
  if (!('serviceWorker' in navigator) || !('PushManager' in window) ||
      !('Notification' in window)) {
    setPushStatus('This browser does not support background push notifications.');
    return;
  }
  const configResponse = await apiFetch('/api/automation/push/config');
  const config = await configResponse.json();
  if (!configResponse.ok || !config.enabled || !config.public_key) {
    setPushStatus('Server push settings need to be configured before enabling alerts.');
    return;
  }
  pushRegistration = await navigator.serviceWorker.register('/service-worker.js');
  const existing = await pushRegistration.pushManager.getSubscription();
  if (existing) {
    const response = await apiFetch('/api/automation/push/subscriptions', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({subscription: existing.toJSON()})
    });
    if (!response.ok) throw new Error('Could not sync this device notification subscription.');
    setPushStatus('Background alerts are enabled on this device.', true);
  } else {
    setPushStatus(Notification.permission === 'denied'
      ? 'Notifications are blocked in browser settings.'
      : 'Tap Enable background alerts and allow browser notifications.');
  }
}

async function togglePushNotifications() {
  const button = byId('pushToggle');
  if (!button || button.disabled) return;
  button.disabled = true;
  try {
    if (!pushRegistration) {
      pushRegistration = await navigator.serviceWorker.register('/service-worker.js');
    }
    const existing = await pushRegistration.pushManager.getSubscription();
    if (existing) {
      const response = await apiFetch('/api/automation/push/subscriptions', {
        method: 'DELETE',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({endpoint: existing.endpoint})
      });
      if (!response.ok) throw new Error('Could not disable background alerts.');
      await existing.unsubscribe();
      setPushStatus('Background alerts are disabled on this device.');
      return;
    }

    const configResponse = await apiFetch('/api/automation/push/config');
    const config = await configResponse.json();
    if (!configResponse.ok || !config.enabled || !config.public_key) {
      throw new Error('Server push settings are not configured yet.');
    }
    const permission = await Notification.requestPermission();
    if (permission !== 'granted') {
      setPushStatus('Notification permission was not granted.');
      return;
    }
    const subscription = await pushRegistration.pushManager.subscribe({
      userVisibleOnly: true,
      applicationServerKey: base64UrlToBytes(config.public_key)
    });
    const response = await apiFetch('/api/automation/push/subscriptions', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({subscription: subscription.toJSON()})
    });
    if (!response.ok) throw new Error('Could not save this device notification subscription.');
    setPushStatus('Background alerts are enabled on this device.', true);
    showToast('JARVIS background alerts enabled.');
  } catch (error) {
    showToast(error.message || 'Could not enable background alerts.');
    setPushStatus(error.message || 'Background alerts could not be enabled.');
  } finally {
    button.disabled = false;
  }
}

if (typeof navigator !== 'undefined' && navigator.serviceWorker &&
    typeof navigator.serviceWorker.addEventListener === 'function') {
  navigator.serviceWorker.addEventListener('message', event => {
    if (!event.data || event.data.type !== 'JARVIS_REMINDER') return;
    const title = event.data.payload && event.data.payload.title || 'Reminder';
    const body = event.data.payload && event.data.payload.body || '';
    showToast(title + ': ' + body);
    addMessage(title + ': ' + body, 'bot');
    speakReply('Boss, reminder: ' + body);
    loadAutomationTasks();
  });
}

async function checkDueAutomation() {
  try {
    const response = await apiFetch('/api/automation/due', {method: 'POST'});
    if (!response.ok) return;
    const data = await response.json();
    const notifications = Array.isArray(data.notifications) ? data.notifications : [];
    notifications.forEach(item => {
      showToast('Reminder: ' + item.title);
      addMessage('Reminder: ' + item.title, 'bot');
      speakReply('Boss, reminder: ' + item.title);
    });
    if (notifications.length) loadAutomationTasks();
  } catch (error) {
    if (error.message !== 'Session expired') console.error('Reminder check failed:', error);
  }
}

async function sendMessage(text) {
  text = (text || '').trim();
  const imageInput = byId('imageUpload');
  const selectedImage = imageInput && imageInput.files ? imageInput.files[0] : null;
  if ((!text && !selectedImage) || send.disabled) return;
  if (window.JarvisVoiceMode) window.JarvisVoiceMode.stop();
  if (recognition && isListening) {
    try { recognition.stop(); } catch (_) { isListening = false; }
  }
  if (window.JarvisVoice) window.JarvisVoice.stop();
  const mode = byId('personaMode') ? byId('personaMode').value : 'casual';
  addMessage(selectedImage ? ('Image: ' + selectedImage.name + '\n' + (text || 'Please analyse this image.')) : text, 'user');
  input.value = '';
  send.disabled = true;
  setVoiceState('JARVIS PROCESSING', true);
  try {
    let response;
    if (selectedImage) {
      const body = new FormData();
      body.append('image', selectedImage);
      body.append('question', text);
      body.append('mode', mode);
      response = await apiFetch('/api/vision', {method: 'POST', body});
    } else {
      response = await apiFetch('/chat', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({message: text, mode})
      });
    }
    let data = {};
    try { data = await response.json(); } catch (_error) {}
    if (!response.ok) {
      const message = data.reply || data.error || 'Server error (' + response.status + ').';
      addMessage(message, 'bot');
      if (response.status === 429) loadUsage();
      return;
    }
    const reply = typeof data.reply === 'string' && data.reply.trim()
      ? data.reply : 'Sorry Boss, response varala.';
    addMessage(reply, 'bot');
    speakReply(reply);
    if (data.usage) updateDashboard(data.usage);
    else loadUsage();
    loadHistoryForPanel();
  } catch (error) {
    if (error.message !== 'Session expired') {
      addMessage('Boss, connection issue. Konjam neram kazhichu try pannunga.', 'bot');
    }
    console.error('Chat error:', error);
  } finally {
    if (imageInput) imageInput.value = '';
    send.disabled = false;
    input.focus();
    if (!window.JarvisVoice || !window.JarvisVoice.isSpeaking()) {
      setVoiceState('JARVIS STANDING BY', false);
    }
  }
}

async function loadHistoryForPanel() {
  try {
    const response = await apiFetch('/history');
    if (!response.ok) return;
    const data = await response.json();
    historyMessages = Array.isArray(data.messages) ? data.messages : [];
    renderHistoryList(historyMessages);
  } catch (error) {
    console.error('History refresh error:', error);
  }
}

function setTheme(theme) {
  const selected = theme === 'light' ? 'light' : 'dark';
  if (document.documentElement) document.documentElement.dataset.theme = selected;
  try { localStorage.setItem('jarvis-theme', selected); } catch (_error) {}
  const symbol = selected === 'dark' ? '☼' : '☾';
  byId('themeToggle').textContent = symbol;
  byId('mobileThemeToggle').textContent = symbol;
}

function toggleTheme() {
  setTheme(document.documentElement && document.documentElement.dataset.theme === 'light' ? 'dark' : 'light');
}

function showView(name) {
  const allowed = ['assistant', 'history', 'memory', 'usage', 'automation', 'finance', 'devices', 'downloads', 'settings'];
  if (!allowed.includes(name)) return;
  document.querySelectorAll('.view-panel').forEach(panel => {
    toggleClass(panel, 'active', panel.id === 'view-' + name);
  });
document.querySelectorAll('.nav-item').forEach(button => {
    toggleClass(button, 'active', button.dataset.view === name);
  });
  const titles = {
    assistant: ['Good to see you, Boss.', 'Your intelligence system is ready when you are.'],
    history: ['Chat history.', 'Find a moment from your recent conversations.'],
    memory: ['Memory bank.', 'Your preferences and facts, remembered securely.'],
    usage: ['System analytics.', 'A clear view of today’s AI usage.'],
    automation: ['Reminders & automation.', 'Plan tasks and keep important moments on track.'],
    finance: ['Expense & Trade Logger.', 'Track daily expenses and trading results from chat.'],
    devices: ['Paired devices.', 'Manage your secure Windows and Android connections.'],
    downloads: ['JARVIS downloads.', 'Official Android and Windows companion apps.'],
    settings: ['Settings.', 'Personalize your JARVIS workspace.']
  };
  byId('pageTitle').textContent = titles[name][0];
  byId('pageSubtitle').textContent = titles[name][1];
  if (name === 'memory') loadMemories();
  if (name === 'history') renderHistoryList(historyMessages);
  if (name === 'usage') loadUsage();
  if (name === 'automation') loadAutomationTasks();
  if (name === 'finance') loadFinanceEntries();
  if (name === 'devices' && window.jarvisLoadDevices) window.jarvisLoadDevices();
  if (name === 'settings') byId('settingsThemeToggle').onclick = toggleTheme;
  byId('sidebar').classList.remove('open');
  byId('mobileScrim').classList.remove('show');
}

// Expose the view switcher for the dashboard navigation.
window.jarvisShowView = showView;

document.querySelectorAll('.nav-item').forEach(button => {
  button.addEventListener('click', () => showView(button.dataset.view));
});

byId('themeToggle')?.addEventListener('click', toggleTheme);
byId('mobileThemeToggle')?.addEventListener('click', toggleTheme);
byId('menuToggle')?.addEventListener('click', () => {
  byId('sidebar').classList.toggle('open');
  byId('mobileScrim').classList.toggle('show');
});
byId('mobileScrim')?.addEventListener('click', () => {
  byId('sidebar').classList.remove('open');
  byId('mobileScrim').classList.remove('show');
});
byId('historySearch')?.addEventListener('input', () => renderHistoryList(historyMessages));
byId('memoryForm')?.addEventListener('submit', saveMemory);
byId('automationForm')?.addEventListener('submit', saveAutomationTask);
byId('financeRefresh')?.addEventListener('click', loadFinanceEntries);
byId('financeList')?.addEventListener('click', event => {
  const button = event.target.closest('[data-delete-entry]');
  if (button) deleteFinanceEntry(button.dataset.deleteEntry, button);
});
byId('pushToggle')?.addEventListener('click', togglePushNotifications);

const personaSelect = byId('personaMode');
if (personaSelect) {
  try {
    const savedMode = localStorage.getItem('jarvis-persona-mode');
    if (['casual', 'coding', 'language_tutor'].includes(savedMode)) personaSelect.value = savedMode;
  } catch (_error) {}
  personaSelect.addEventListener('change', () => {
    try { localStorage.setItem('jarvis-persona-mode', personaSelect.value); } catch (_error) {}
    showToast('JARVIS mode changed.');
  });
}
const imageUploadButton = byId('imageUploadButton');
const imageUploadInput = byId('imageUpload');
if (imageUploadButton && imageUploadInput) {
  imageUploadButton.addEventListener('click', () => imageUploadInput.click());
  imageUploadInput.addEventListener('change', () => {
    const file = imageUploadInput.files && imageUploadInput.files[0];
    if (file) {
      const note = byId('imageUploadNote');
      if (note) note.textContent = 'Selected: ' + file.name + ' — type your question and press Send.';
      input.focus();
    }
  });
}

form?.addEventListener('submit', event => {
  event.preventDefault();
  sendMessage(input.value);
});
document.querySelectorAll('[data-msg]').forEach(button => {
  button.addEventListener('click', () => sendMessage(button.dataset.msg));
});

logoutButton?.addEventListener('click', async () => {
  if (!window.confirm('Boss, JARVIS-la irundhu logout pannalama?')) return;
  logoutButton.disabled = true;
  logoutButton.textContent = 'Signing out…';
  try {
    const response = await fetch('/auth/logout', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      cache: 'no-store'
    });
    if (response.status === 401) { goToLogin(); return; }
    if (!response.ok) throw new Error('Logout failed');
    goToLogin();
  } catch (error) {
    logoutButton.disabled = false;
    logoutButton.textContent = 'Sign out ↗';
    showToast('Logout failed. Please try again.');
    console.error('Logout error:', error);
  }
});

document.querySelectorAll('[data-voice-language]').forEach(select => {
  select.value = voiceInputLanguage;
  select.addEventListener('change', () => {
    const selected = select.value === 'en-IN' ? 'en-IN' : 'ta-IN';
    voiceInputLanguage = selected;
    try { window.localStorage.setItem('jarvis-voice-input-language', selected); } catch (_error) {}
    document.querySelectorAll('[data-voice-language]').forEach(item => { item.value = selected; });
    if (recognition) recognition.lang = selected;
    showToast(selected === 'ta-IN' ? 'Tamil voice input selected.' : 'English voice input selected.');
  });
});
const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
if (SpeechRecognition) {
  recognition = new SpeechRecognition();
  recognition.lang = voiceInputLanguage;
  recognition.interimResults = false;
  recognition.continuous = false;
  recognition.onstart = () => {
    isListening = true;
    voiceButton.textContent = '🔴 Listening...';
    voiceButton.classList.add('listening');
    setVoiceState('LISTENING TO BOSS', true);
  };
  recognition.onresult = event => {
    const transcript = event && event.results && event.results[0] &&
      event.results[0][0] && event.results[0][0].transcript;
    if (typeof transcript !== 'string' || !transcript.trim()) {
      addMessage('Voice not clear. Mic pakkathula clear-ah pesi try pannunga.', 'bot');
      return;
    }
    input.value = transcript;
    sendMessage(transcript);
  };
  recognition.onerror = event => {
    const code = event && event.error ? event.error : 'unknown';
    const messages = {
      'not-allowed': 'Microphone permission denied. Browser site settings-la microphone allow pannunga.',
      'service-not-allowed': 'Voice service blocked. Check browser permissions and network.',
      'audio-capture': 'Microphone detect aagala. Check your microphone.',
      'no-speech': 'Voice detect aagala. Mic pakkathula clear-ah pesi try pannunga.',
      'network': 'Voice recognition network problem. Internet check pannunga.',
      'aborted': 'Voice listening stopped.',
      'language-not-supported': 'Tamil voice recognition indha browser-la support aagala.'
    };
    if (code !== 'aborted') addMessage(messages[code] || 'Voice recognition failed (' + code + ').', 'bot');
  };
  recognition.onend = () => {
    isListening = false;
    voiceButton.textContent = '🎙 Voice';
    voiceButton.classList.remove('listening');
    if (!window.JarvisVoice || !window.JarvisVoice.isSpeaking()) {
      setVoiceState('JARVIS STANDING BY', false);
    }
  };
  voiceButton?.addEventListener('click', () => {
    if (window.JarvisVoiceMode) window.JarvisVoiceMode.stop();
    if (isListening) {
      try { recognition.stop(); } catch (error) {
        isListening = false;
        voiceButton.textContent = '🎙 Voice';
        voiceButton.classList.remove('listening');
        setVoiceState('JARVIS STANDING BY', false);
      }
      return;
    }
    if (window.JarvisVoice) window.JarvisVoice.stop();
    try { recognition.start(); } catch (error) {
      isListening = false;
      voiceButton.textContent = '🎙 Voice';
      voiceButton.classList.remove('listening');
      setVoiceState('JARVIS STANDING BY', false);
      addMessage('Voice could not start. Check microphone permission and try again.', 'bot');
    }
  });
} else {
  voiceButton.disabled = true;
  voiceButton.textContent = 'Voice Not Supported';
  voiceButton.title = 'Voice recognition is not supported in this browser';
}

stopVoiceButton?.addEventListener('click', () => {
  if ('speechSynthesis' in window) window.speechSynthesis.cancel();
  if (recognition && isListening) {
    try { recognition.stop(); } catch (error) {
      isListening = false;
      voiceButton.textContent = '🎙 Voice';
      voiceButton.classList.remove('listening');
    }
  }
  setVoiceState('JARVIS STANDING BY', false);
});

byId('footerYear').textContent = new Date().getFullYear();
byId('topDate').textContent = new Date().toLocaleDateString('en-IN', {
  weekday: 'short', day: '2-digit', month: 'short', year: 'numeric'
}).toUpperCase();

// INITIAL DASHBOARD AND CONVERSATION LOAD
let savedTheme = 'dark';
try { savedTheme = localStorage.getItem('jarvis-theme') || 'dark'; } catch (_error) {}
setTheme(savedTheme);
loadUsage();
loadHistory();
loadProviders();
loadAutomationTasks();
registerPushService().catch(error => console.error('Push setup check failed:', error));
checkDueAutomation();
if (typeof window.setInterval === 'function') {
  automationPollHandle = window.setInterval(checkDueAutomation, 30000);
}


/* JARVIS SMART DAILY BRIEFING — isolated dashboard feature */
(() => {
  // Keep the dashboard enhancement isolated from minimal/non-browser test environments.
  if (typeof document.querySelector !== 'function') return;
  const nav = document.querySelector('.navigation');
  const main = document.querySelector('.main-content');
  const footer = main && main.querySelector('.main-footer');
  if (!nav || !main || !footer || document.getElementById('view-daily-briefing')) return;



  const navButton = document.createElement('button');
  navButton.type = 'button';
  navButton.className = 'nav-item';
  navButton.dataset.view = 'daily-briefing';
  navButton.innerHTML = '<span aria-hidden="true">☀</span> Daily briefing';
  const automationButton = nav.querySelector('[data-view="automation"]');
  if (automationButton && automationButton.nextSibling) nav.insertBefore(navButton, automationButton.nextSibling);
  else nav.appendChild(navButton);

  const panel = document.createElement('section');
  panel.className = 'view-panel';
  panel.id = 'view-daily-briefing';
  panel.innerHTML = `
    <div class="briefing-layout">
      <section class="briefing-welcome">
        <div class="briefing-welcome-copy">
          <div class="briefing-kicker">JARVIS DAILY INTELLIGENCE</div>
          <div class="briefing-date" id="briefingDate">TODAY</div>
          <h2 id="briefingGreeting">Good morning, Boss.</h2>
          <p id="briefingIntro">Your day at a glance. JARVIS is getting your tasks ready.</p>
        </div>
        <div class="briefing-orb" aria-hidden="true">J</div>
      </section>
      <div class="briefing-stats">
        <article class="briefing-stat"><div class="briefing-stat-head"><small>DUE TODAY</small><span class="briefing-stat-icon">◷</span></div><strong id="briefingDueCount">—</strong></article>
        <article class="briefing-stat"><div class="briefing-stat-head"><small>PENDING</small><span class="briefing-stat-icon">⌁</span></div><strong id="briefingPendingCount">—</strong></article>
        <article class="briefing-stat"><div class="briefing-stat-head"><small>COMPLETED TODAY</small><span class="briefing-stat-icon">✓</span></div><strong id="briefingCompletedTodayCount">—</strong></article>
        <article class="briefing-stat"><div class="briefing-stat-head"><small>HISTORY</small><span class="briefing-stat-icon">▤</span></div><strong id="briefingCompletedCount">—</strong></article>
      </div>
      <div class="briefing-columns">
        <section class="briefing-card"><div class="briefing-card-head"><span class="briefing-card-icon">◷</span><h3>Today's schedule</h3></div><p>Reminders due on your local calendar today.</p><div id="briefingTodayList" class="briefing-empty">Loading today's schedule…</div></section>
        <section class="briefing-card"><div class="briefing-card-head"><span class="briefing-card-icon">⌁</span><h3>Important pending tasks</h3></div><p>Overdue items are shown first, followed by upcoming tasks.</p><div id="briefingPendingList" class="briefing-empty">Loading pending tasks…</div></section>
        <section class="briefing-card"><div class="briefing-card-head"><span class="briefing-card-icon">✓</span><h3>Completed history</h3></div><p>Previously completed reminders, with their recorded completion date.</p><div id="briefingCompletedList" class="briefing-empty">Loading completed tasks…</div></section>
        <section class="briefing-card"><div class="briefing-card-head"><span class="briefing-card-icon">▥</span><h3>Daily progress snapshot</h3></div><p>Today's schedule and pending work, with completed history shown separately.</p><div id="briefingWrapup" class="briefing-empty">Preparing your summary…</div></section>
      </div>
      <div class="briefing-actions">
        <button type="button" class="primary" id="briefingRefresh">↻ Refresh briefing</button>
        <button type="button" id="briefingOpenReminders">Open reminders</button>
      </div>
      <p class="data-note">Today's completed count uses the saved completion timestamp. Older reminders without a recorded completion time remain in history and are not counted as completed today.</p>
    </div>`;
  main.insertBefore(panel, footer);

  function localDayKey(date) {
    return date.getFullYear() + '-' + String(date.getMonth()+1).padStart(2,'0') + '-' + String(date.getDate()).padStart(2,'0');
  }
  function safeDate(timestamp) {
    const date = new Date(Number(timestamp) * 1000);
    return Number.isNaN(date.getTime()) ? null : date;
  }
  function makeTaskRow(task, now) {
    const row = document.createElement('div');
    row.className = 'briefing-task';
    const copy = document.createElement('div');
    const title = document.createElement('strong');
    title.textContent = String(task.title || 'Untitled task');
    const meta = document.createElement('small');
    const due = safeDate(task.due_at);
    const completedAt = task.status === 'completed' ? safeDate(task.completed_at) : null;
    meta.textContent = task.status === 'completed'
      ? (completedAt
          ? 'Completed: ' + completedAt.toLocaleString('en-IN',{dateStyle:'medium',timeStyle:'short'})
          : 'Completion date unavailable')
      : (due ? due.toLocaleString('en-IN',{dateStyle:'medium',timeStyle:'short'}) : 'Date unavailable');
    copy.append(title,meta);
    const tag = document.createElement('span');
    tag.className = 'briefing-tag';
    tag.textContent = task.status === 'completed' ? 'DONE' :
      (due && due.getTime() < now.getTime() && task.status === 'pending' ? 'OVERDUE' :
      String(task.status || 'PENDING').toUpperCase());
    row.append(copy,tag);
    return row;
  }
  function fillList(targetId, tasks, emptyText, now) {
    const target = document.getElementById(targetId);
    target.replaceChildren();
    if (!tasks.length) {
      target.className = 'briefing-empty';
      target.textContent = emptyText;
      return;
    }
    target.className = '';
    tasks.forEach(task => target.appendChild(makeTaskRow(task,now)));
  }
  async function loadBriefing() {
    const refresh = document.getElementById('briefingRefresh');
    refresh.disabled = true;
    try {
      const response = await apiFetch('/api/automation/tasks');
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || 'Could not load your reminders.');
      const tasks = Array.isArray(data.tasks) ? data.tasks : [];
      const now = new Date();
      const todayKey = localDayKey(now);
      const today = tasks.filter(task => {
        const due = safeDate(task.due_at);
        return due && localDayKey(due) === todayKey;
      }).sort((a,b) => Number(a.due_at)-Number(b.due_at));
      const pending = tasks.filter(task => ['pending','notified'].includes(task.status))
        .sort((a,b) => {
          const aDue = Number(a.due_at)||0, bDue = Number(b.due_at)||0;
          const aOver = aDue < now.getTime()/1000, bOver = bDue < now.getTime()/1000;
          return Number(bOver)-Number(aOver) || aDue-bDue;
        });
      const completed = tasks.filter(task => task.status === 'completed')
        .sort((a,b) => Number(b.completed_at || b.due_at)-Number(a.completed_at || a.due_at));
      const completedToday = completed.filter(task => {
        const completedDate = safeDate(task.completed_at);
        return completedDate && localDayKey(completedDate) === todayKey;
      });
      const hour = now.getHours();
      document.getElementById('briefingGreeting').textContent =
        (hour < 12 ? 'Good morning' : hour < 17 ? 'Good afternoon' : 'Good evening') + ', Boss.';
      document.getElementById('briefingDate').textContent = now.toLocaleDateString('en-IN',{
        weekday:'long',day:'2-digit',month:'long',year:'numeric'
      }).toUpperCase();
      document.getElementById('briefingIntro').textContent =
        today.length + ' reminder(s) scheduled today. ' +
        (pending.length ? pending.length + ' task(s) still need attention.' : 'You have no pending tasks right now.');
      document.getElementById('briefingDueCount').textContent = String(today.length);
      document.getElementById('briefingPendingCount').textContent = String(pending.length);
      document.getElementById('briefingCompletedTodayCount').textContent = String(completedToday.length);
      document.getElementById('briefingCompletedCount').textContent = String(completed.length);
      fillList('briefingTodayList',today,'Nothing scheduled for today. Enjoy the breathing room, Boss.',now);
      fillList('briefingPendingList',pending.slice(0,8),'No pending tasks. You are all caught up.',now);
      fillList('briefingCompletedList',completed.slice(0,8),'No completed tasks in the saved reminder history yet.',now);
      const wrap = document.getElementById('briefingWrapup');
      wrap.textContent = completedToday.length + ' completed today · ' + today.length +
        ' due today · ' + pending.length + ' pending. ' +
        (pending.length ? 'Review the pending list before you finish for the day.' : 'No pending reminders are currently open.');
      wrap.className = '';
    } catch (error) {
      if (error.message !== 'Session expired') {
        ['briefingTodayList','briefingPendingList','briefingCompletedList','briefingWrapup'].forEach(id => {
          const target = document.getElementById(id);
          target.className = 'briefing-empty';
          target.textContent = error.message || 'Briefing could not be loaded.';
        });
      }
    } finally {
      refresh.disabled = false;
    }
  }
  function openBriefing() {
    document.querySelectorAll('.view-panel').forEach(item => item.classList.remove('active'));
    document.querySelectorAll('.nav-item').forEach(item => item.classList.remove('active'));
    panel.classList.add('active');
    navButton.classList.add('active');
    byId('pageTitle').textContent = 'Daily briefing.';
    byId('pageSubtitle').textContent = 'Your schedule, priorities and progress — all in one place.';
    byId('sidebar').classList.remove('open');
    byId('mobileScrim').classList.remove('show');
    loadBriefing();
  }
  navButton.addEventListener('click', openBriefing);
  document.getElementById('briefingRefresh')?.addEventListener('click', loadBriefing);
  const createForm = document.getElementById('briefingCreateForm');
  document.getElementById('briefingAddTask')?.addEventListener('click', () => {
    if (!createForm) return;
    createForm.hidden = !createForm.hidden;
    if (!createForm.hidden) document.getElementById('briefingTaskTitle')?.focus();
  });
  document.getElementById('briefingTaskCancel')?.addEventListener('click', () => {
    if (!createForm) return;
    createForm.reset();
    createForm.hidden = true;
  });
  createForm?.addEventListener('submit', async event => {
    event.preventDefault();
    const title = document.getElementById('briefingTaskTitle').value.trim();
    const localDue = document.getElementById('briefingTaskDue').value;
    const due = new Date(localDue);
    if (!title || !localDue || Number.isNaN(due.getTime())) {
      showToast('Enter a task name and valid date/time.');
      return;
    }
    const save = document.getElementById('briefingTaskSave');
    save.disabled = true;
    try {
      const response = await apiFetch('/api/automation/tasks', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({title, due_at: due.toISOString(), recurrence: document.getElementById('briefingTaskRepeat').value})
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || 'Could not save task.');
      createForm.reset();
      createForm.hidden = true;
      showToast('Task scheduled successfully.');
      await loadBriefing();
      await loadAutomationTasks();
    } catch (error) {
      if (error.message !== 'Session expired') showToast(error.message || 'Could not save task.');
    } finally {
      save.disabled = false;
    }
  });
  document.getElementById('briefingOpenReminders')?.addEventListener('click', () => {
    if (window.jarvisShowView) window.jarvisShowView('automation');
  });
})();


// JARVIS Focus Mode: expand chat and hide secondary panels without changing
// chat data, permissions, or device-security behavior.
(() => {
  const toggle = document.getElementById('focusModeToggle');
  const body = document.body;
  if (!toggle || !body || !body.classList) return;
  const storageKey = 'jarvis-focus-mode';
  const apply = enabled => {
    body.classList.toggle('focus-mode', enabled);
    toggle.setAttribute('aria-pressed', String(enabled));
    toggle.textContent = enabled ? '✕ Exit focus' : '◎ Focus mode';
  };
  try {
    apply(window.localStorage.getItem(storageKey) === 'on');
  } catch (_error) {
    apply(false);
  }
  toggle.addEventListener('click', () => {
    const enabled = !body.classList.contains('focus-mode');
    apply(enabled);
    try {
      window.localStorage.setItem(storageKey, enabled ? 'on' : 'off');
    } catch (_error) {}
  });
})();
