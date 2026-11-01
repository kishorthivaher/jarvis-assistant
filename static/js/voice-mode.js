(function () {
  const byId = id => document.getElementById(id);
  const switchButton = byId('voiceModeSwitch');
  const mic = byId('hudMic');
  const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  let recognition = null;
  let listening = false;
  let voiceInputLanguage = 'ta-IN';
  try {
    const savedVoiceLanguage = window.localStorage.getItem('jarvis-voice-input-language');
    if (savedVoiceLanguage === 'ta-IN' || savedVoiceLanguage === 'en-IN') {
      voiceInputLanguage = savedVoiceLanguage;
    }
  } catch (_) {}
  document.querySelectorAll('[data-voice-language]').forEach(select => {
    select.value = voiceInputLanguage;
    select.addEventListener('change', () => {
      voiceInputLanguage = select.value === 'en-IN' ? 'en-IN' : 'ta-IN';
      try { window.localStorage.setItem('jarvis-voice-input-language', voiceInputLanguage); } catch (_) {}
      document.querySelectorAll('[data-voice-language]').forEach(item => { item.value = voiceInputLanguage; });
      if (recognition) recognition.lang = voiceInputLanguage;
    });
  });
  function setStatus(label, hint, response) {
    if (byId('hudVoiceStatus')) byId('hudVoiceStatus').textContent = label;
    if (byId('hudVoiceHint')) byId('hudVoiceHint').textContent = hint || '';
    if (byId('hudResponse') && response) byId('hudResponse').textContent = response.toUpperCase().slice(0, 90);
    if (byId('hudVoiceEngine')) byId('hudVoiceEngine').textContent = label;
    if (byId('view-voice-mode')) byId('view-voice-mode').classList.toggle('hud-hud-listening', label === 'LISTENING' || label === 'PROCESSING');
    if (mic) {
      mic.classList.toggle('listening', listening);
      mic.innerHTML = listening ? '<span>◉</span> STOP LISTENING' : '<span>🎙</span> ACTIVATE VOICE';
    }
  }
  async function askJarvis(message) {
    setStatus('PROCESSING', 'JARVIS is preparing your response…', 'PROCESSING YOUR REQUEST');
    try {
      const response = await fetch('/chat', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({message})
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.reply || data.error || 'Request failed');
      const reply = typeof data.reply === 'string' ? data.reply : 'Sorry Boss, response varala.';
      byId('hudLastResponse').textContent = reply;
      setStatus('SPEAKING', 'JARVIS is replying…', reply);
      if (window.JarvisVoice) {
        window.JarvisVoice.speak(reply, {
          onStart: () => setStatus('SPEAKING', 'JARVIS is replying…', reply),
          onEnd: () => setStatus('STANDING BY', 'Press activate voice and speak', 'AT YOUR SERVICE, BOSS'),
          onError: message => setStatus('VOICE ERROR', message, 'VOICE PLAYBACK ISSUE')
        });
      } else {
        setStatus('STANDING BY', 'JARVIS voice player is unavailable', reply);
      }
    } catch (error) {
      setStatus('ERROR', error.message, 'VOICE REQUEST FAILED');
    }
  }
  if (SpeechRecognition) {
    recognition = new SpeechRecognition();
    recognition.lang = voiceInputLanguage;
    recognition.interimResults = false;
    recognition.continuous = false;
    recognition.onstart = () => {
      listening = true;
      setStatus('LISTENING', 'Speak now, Boss…', 'LISTENING TO BOSS');
    };
    recognition.onresult = event => {
      const transcript = event.results && event.results[0] && event.results[0][0] && event.results[0][0].transcript;
      if (transcript) {
        byId('hudLastResponse').textContent = 'You: ' + transcript;
        askJarvis(transcript);
      } else {
        setStatus('STANDING BY', 'Voice not detected. Try again.', '');
      }
    };
    recognition.onerror = event => setStatus('ERROR', 'Voice recognition: ' + event.error, 'VOICE INPUT ISSUE');
    recognition.onend = () => {
      listening = false;
      if (!/PROCESSING|SPEAKING/.test(byId('hudVoiceStatus').textContent)) {
        setStatus('STANDING BY', 'Press activate voice and speak', 'AT YOUR SERVICE, BOSS');
      }
    };
  } else if (mic) {
    mic.disabled = true;
    setStatus('UNAVAILABLE', 'This browser does not support voice input.', 'VOICE INPUT UNAVAILABLE');
  }
  if (mic) mic.addEventListener('click', () => {
    if (!recognition) return;
    if (listening) {
      recognition.stop();
      listening = false;
      setStatus('STANDING BY', 'Voice listening stopped', 'AT YOUR SERVICE, BOSS');
    } else {
      try {
        if (window.JarvisVoice) window.JarvisVoice.stop();
        recognition.start();
      } catch (_) {
        setStatus('ERROR', 'Allow microphone permission in browser settings.', 'MICROPHONE ACCESS NEEDED');
      }
    }
  });
  document.querySelectorAll('[data-hud-prompt]').forEach(button => {
    button.addEventListener('click', () => askJarvis(button.dataset.hudPrompt));
  });
  if (switchButton) switchButton.addEventListener('click', () => {
    const voiceActive = byId('view-voice-mode').classList.contains('active');
    if (window.jarvisShowView) window.jarvisShowView(voiceActive ? 'assistant' : 'voice-mode');
  });
  const observer = new MutationObserver(() => {
    if (switchButton) switchButton.textContent =
      byId('view-voice-mode').classList.contains('active') ? 'CHAT MODE ↗' : 'VOICE ACCESS ↗';
  });
  if (byId('view-voice-mode')) observer.observe(byId('view-voice-mode'), {attributes: true, attributeFilter: ['class']});
})();