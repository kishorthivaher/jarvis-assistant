// ELEMENTS

const chat = document.getElementById('chat');
const input = document.getElementById('message');
const form = document.getElementById('form');
const send = document.getElementById('send');

const voiceButton = document.getElementById('voice');
const stopVoiceButton = document.getElementById('stopVoice');
const logoutButton = document.getElementById('logout');

let recognition = null;
let isListening = false;
let chatHasNewMessages = false;


// SESSION EXPIRED HANDLER

function goToLogin() {

  if ('speechSynthesis' in window) {
    window.speechSynthesis.cancel();
  }

  window.location.replace('/login');

}


// LOGOUT

logoutButton.addEventListener('click', async () => {

  if (!confirm('Boss, JARVIS-la irundhu logout pannalama?')) {
    return;
  }

  logoutButton.disabled = true;
  logoutButton.textContent = 'Logging out...';

  try {

    const response = await fetch('/auth/logout', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json'
      },
      cache: 'no-store'
    });

    if (response.status === 401) {
      goToLogin();
      return;
    }

    if (!response.ok) {
      throw new Error('Logout failed');
    }

    goToLogin();

  } catch (error) {

    console.error('Logout error:', error);

    logoutButton.disabled = false;
    logoutButton.textContent = 'Logout ↗';

    alert('Logout failed. Please try again.');

  }

});


// NUMBER FORMAT

function formatNumber(number) {
  const value = Number(number);
  return (Number.isFinite(value) ? Math.max(0, value) : 0)
    .toLocaleString('en-IN');
}


// UPDATE USAGE DASHBOARD

function updateDashboard(data) {

  if (!data) return;

  document.getElementById('requests').textContent =
    formatNumber(data.requests) + ' / ' +
    formatNumber(data.request_limit);

  document.getElementById('tokens').textContent =
    formatNumber(data.total_tokens) + ' / ' +
    formatNumber(data.token_limit);

  document.getElementById('remainingRequests').textContent =
    formatNumber(data.remaining_requests);

  document.getElementById('remainingTokens').textContent =
    formatNumber(data.remaining_tokens);

  document.getElementById('promptTokens').textContent =
    formatNumber(data.prompt_tokens);

  document.getElementById('completionTokens').textContent =
    formatNumber(data.completion_tokens);

  const rawPercentage = Number(data.token_percentage);
  const percentage = Number.isFinite(rawPercentage)
    ? Math.max(0, rawPercentage)
    : 0;

  document.getElementById('percentage').textContent =
    percentage.toFixed(2) + '%';

  document.getElementById('progress').style.width =
    Math.min(100, percentage) + '%';

  document.getElementById('usageDate').textContent =
    'Date: ' + (data.date || 'Today') +
    ' | Updated on page load and after each chat';

}


// FETCH USAGE

async function loadUsage() {

  try {

    const response = await fetch('/usage', {
      cache: 'no-store'
    });

    if (response.status === 401 || response.redirected) {
      goToLogin();
      return;
    }

    if (!response.ok) return;

    const data = await response.json();

    updateDashboard(data);

  } catch (error) {

    console.error('Usage loading error:', error);

  }

}


// LOAD SHARED CONVERSATION HISTORY

async function loadHistory() {
  // Keep chat available while history loads. A voice transcript can arrive
  // immediately after page load and must not be discarded.
  try {
    const response = await fetch('/history', {
      cache: 'no-store'
    });

    if (response.status === 401 || response.redirected) {
      goToLogin();
      return;
    }

    if (!response.ok) {
      throw new Error('Conversation history unavailable');
    }

    const data = await response.json();
    const messages = Array.isArray(data.messages) ? data.messages : [];

    if (messages.length > 0 && !chatHasNewMessages) {
      chat.replaceChildren();

      messages.forEach(item => {
        if (
          item &&
          typeof item.content === 'string' &&
          (item.role === 'user' || item.role === 'assistant')
        ) {
          addMessage(
            item.content,
            item.role === 'user' ? 'user' : 'bot'
          );
        }
      });
    }
  } catch (error) {
    console.error('History loading error:', error);
  }
}


// CHAT MESSAGES

function addMessage(text, who) {

  chatHasNewMessages = true;
  const el = document.createElement('div');

  el.className = 'msg ' + who;

  el.textContent = text;

  if (who === 'bot' && text.startsWith('Website: https://')) {

    const url = text.slice(9).trim();

    el.textContent = 'Website: ';

    const a = document.createElement('a');

    a.href = url;
    a.textContent = url;
    a.target = '_blank';
    a.rel = 'noopener noreferrer';

    el.appendChild(a);

  }

  chat.appendChild(el);

  chat.scrollTop = chat.scrollHeight;

}


// JARVIS VOICE REPLY

function speakReply(text) {

  if (!('speechSynthesis' in window)) {
    return;
  }

  window.speechSynthesis.cancel();

  const speech = new SpeechSynthesisUtterance(text);

  speech.lang = 'ta-IN';
  speech.rate = 1;
  speech.pitch = 1;
  speech.volume = 1;

  const voices = window.speechSynthesis.getVoices();

  const tamilVoice = voices.find(voice =>
    voice.lang.toLowerCase().startsWith('ta')
  );

  if (tamilVoice) {
    speech.voice = tamilVoice;
  }

  window.speechSynthesis.speak(speech);

}


// SEND MESSAGE TO GROQ

async function sendMessage(text) {

  text = (text || '').trim();

  if (!text || send.disabled) return;

  if ('speechSynthesis' in window) {
    window.speechSynthesis.cancel();
  }

  addMessage(text, 'user');

  input.value = '';

  send.disabled = true;

  try {

    const response = await fetch('/chat', {

      method: 'POST',

      headers: {
        'Content-Type': 'application/json'
      },

      body: JSON.stringify({
        message: text
      })

    });

    if (response.status === 401 || response.redirected) {
      goToLogin();
      return;
    }

    let data = {};

    try {
      data = await response.json();
    } catch (_parseError) {
      // A proxy or server may return a non-JSON error page.
    }

    if (!response.ok) {
      const serverMessage =
        typeof data.reply === 'string' && data.reply.trim()
          ? data.reply
          : typeof data.error === 'string' && data.error.trim()
            ? data.error
            : 'Server error (' + response.status + '). Please try again.';

      addMessage(serverMessage, 'bot');

      if (response.status === 429) {
        loadUsage();
      }

      return;
    }

    const reply =
      typeof data.reply === 'string' && data.reply.trim()
        ? data.reply
        : 'Sorry Boss, response varala.';

    addMessage(reply, 'bot');

    speakReply(reply);

    if (data.usage) {
      updateDashboard(data.usage);
    } else {
      loadUsage();
    }

  } catch (error) {

    addMessage(
      'Boss, connection issue. Konjam neram kazhichu try pannunga.',
      'bot'
    );

    console.error('Chat error:', error);

  } finally {

    send.disabled = false;

    input.focus();

  }

}


// TEXT MESSAGE FORM

form.addEventListener('submit', event => {

  event.preventDefault();

  sendMessage(input.value);

});


// QUICK BUTTONS

document.querySelectorAll('[data-msg]').forEach(button => {

  button.addEventListener('click', () => {

    sendMessage(button.dataset.msg);

  });

});


// VOICE RECOGNITION

const SpeechRecognition =
  window.SpeechRecognition ||
  window.webkitSpeechRecognition;

if (SpeechRecognition) {

  recognition = new SpeechRecognition();

  recognition.lang = 'ta-IN';

  recognition.interimResults = false;

  recognition.continuous = false;

  recognition.onstart = () => {

    isListening = true;

    voiceButton.textContent = '🔴 Listening...';

    voiceButton.classList.add('listening');

  };

  recognition.onresult = event => {

    const transcript = event && event.results &&
      event.results[0] && event.results[0][0] &&
      event.results[0][0].transcript;

    if (typeof transcript !== 'string' || !transcript.trim()) {
      addMessage(
        'Voice not clear. Mic pakkathula clear-ah pesi try pannunga.',
        'bot'
      );
      return;
    }

    input.value = transcript;

    sendMessage(transcript);

  };

  recognition.onerror = event => {

    const errorCode = event && event.error
      ? event.error
      : 'unknown';

    const errorMessages = {
      'not-allowed': 'Microphone permission denied. Browser site settings-la microphone allow pannunga.',
      'service-not-allowed': 'Voice service blocked. Browser permissions and network check pannunga.',
      'audio-capture': 'Microphone detect aagala. Microphone connect pannirukkingala check pannunga.',
      'no-speech': 'Voice detect aagala. Mic pakkathula clear-ah pesi try pannunga.',
      'network': 'Voice recognition-ku network problem. Internet check pannitu try pannunga.',
      'aborted': 'Voice listening stopped.',
      'language-not-supported': 'Tamil voice recognition indha browser-la support aagala.'
    };

    const message = errorMessages[errorCode] ||
      'Voice recognition failed (' + errorCode + '). Please try again.';

    if (errorCode !== 'aborted') {
      addMessage(message, 'bot');
    }

  };

  recognition.onend = () => {

    isListening = false;

    voiceButton.textContent = '🎙 Voice';

    voiceButton.classList.remove('listening');

  };

  voiceButton.addEventListener('click', () => {

    if (isListening) {

      try {
        recognition.stop();
      } catch (error) {
        console.error('Voice stop error:', error);
        isListening = false;
        voiceButton.textContent = '🎙 Voice';
        voiceButton.classList.remove('listening');
      }

      return;

    }

    if ('speechSynthesis' in window) {
      window.speechSynthesis.cancel();
    }

    try {

      recognition.start();

    } catch (error) {

      isListening = false;
      voiceButton.textContent = '🎙 Voice';
      voiceButton.classList.remove('listening');
      addMessage(
        'Voice could not start. Check microphone permission and try again.',
        'bot'
      );
      console.error('Voice start error:', error);

    }

  });

} else {

  voiceButton.disabled = true;

  voiceButton.textContent = 'Voice Not Supported';

  voiceButton.title =
    'Voice recognition is not supported in this browser';

}


// STOP SPEAKING BUTTON

stopVoiceButton.addEventListener('click', () => {

  if ('speechSynthesis' in window) {

    window.speechSynthesis.cancel();

  }

  if (recognition && isListening) {

    try {
      recognition.stop();
    } catch (error) {
      console.error('Voice stop error:', error);
      isListening = false;
      voiceButton.textContent = '🎙 Voice';
      voiceButton.classList.remove('listening');
    }

  }

});


// INITIAL DASHBOARD AND CONVERSATION LOAD

loadUsage();
loadHistory();
