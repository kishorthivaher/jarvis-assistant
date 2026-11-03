/* JARVIS hands-free wake-word listener for the dedicated Voice Access HUD. */
(function () {
  const byId = id => document.getElementById(id);
  const switchButton = byId('voiceModeSwitch');
  const mic = byId('hudMic');
  const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;

  let recognition = null;
  let listening = false;
  let recognitionStarting = false;
  let wakeEnabled = false;
  let awaitingCommand = false;
  let processing = false;
  let assistantSpeaking = false;
  let restartTimer = null;
  let voiceInputLanguage = 'ta-IN';
  let lastRecognitionError = '';
  // Keep a real microphone capture track open while this page is active.
  // SpeechRecognition may restart internally; this stream keeps hardware capture alive between sessions.
  let persistentMicStream = null;
  let persistentMicStarting = false;

  try {
    const savedVoiceLanguage = window.localStorage.getItem('jarvis-voice-input-language');
    if (savedVoiceLanguage === 'ta-IN' || savedVoiceLanguage === 'en-IN') {
      voiceInputLanguage = savedVoiceLanguage;
    }
  } catch (_) {}

  function setStatus(label, hint, response) {
    const status = byId('hudVoiceStatus');
    if (status) status.textContent = label;
    if (byId('hudVoiceHint')) byId('hudVoiceHint').textContent = hint || '';
    if (byId('hudResponse') && response) byId('hudResponse').textContent = response.toUpperCase().slice(0, 90);
    if (byId('hudVoiceEngine')) byId('hudVoiceEngine').textContent = label;
    if (byId('view-voice-mode')) {
      byId('view-voice-mode').classList.toggle('hud-hud-listening', listening || processing);
    }
    if (mic) {
      mic.classList.toggle('listening', wakeEnabled);
      mic.textContent = wakeEnabled ? '◉ WAKE WORD ON · CLICK TO STOP' : '🎙 ENABLE WAKE WORD';
      mic.setAttribute('aria-pressed', wakeEnabled ? 'true' : 'false');
    }
  }

  function clearRestartTimer() {
    if (restartTimer) {
      window.clearTimeout(restartTimer);
      restartTimer = null;
    }
  }

  async function startPersistentMic() {
    if (!wakeEnabled || document.hidden || persistentMicStream || persistentMicStarting) return;
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) return;
    persistentMicStarting = true;
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
        video: false
      });
      if (!wakeEnabled || document.hidden) {
        stream.getTracks().forEach(track => track.stop());
        return;
      }
      persistentMicStream = stream;
      persistentMicStream.getAudioTracks().forEach(track => {
        track.addEventListener('ended', () => {
          persistentMicStream = null;
          if (wakeEnabled && !document.hidden) window.setTimeout(startPersistentMic, 800);
        });
      });
    } catch (error) {
      // Recognition can still work if persistent capture is unavailable.
      setStatus('MIC CAPTURE FALLBACK', 'Continuous capture could not start (' +
        (error.name || 'unknown') + '). Browser speech recognition will continue.', 'MIC CAPTURE LIMITED');
    } finally {
      persistentMicStarting = false;
    }
  }

  function stopPersistentMic() {
    if (!persistentMicStream) return;
    persistentMicStream.getTracks().forEach(track => track.stop());
    persistentMicStream = null;
  }

  function startRecognition() {
    if (!recognition || !wakeEnabled || listening || recognitionStarting || document.hidden) return;
    clearRestartTimer();
    try {
      recognition.lang = voiceInputLanguage;
      recognitionStarting = true;
      recognition.start();
    } catch (error) {
      recognitionStarting = false;
      setStatus('MIC START RETRY', 'Browser could not start the microphone (' +
        (error.name || 'unknown') + '). Retrying…', 'MIC START FAILED');
      scheduleRestart(1200);
    }
  }

  function scheduleRestart(delay) {
    clearRestartTimer();
    if (!wakeEnabled || document.hidden) return;
    restartTimer = window.setTimeout(() => {
      restartTimer = null;
      startRecognition();
    }, delay || 700);
  }

  function findWakeWord(transcript) {
    const patterns = [
      /(?:\b(?:hey|hello|hi|hai)\s+)?\bjarvis\b/i,
      /(?:ஹே|ஹலோ|ஹாய்)?\s*ஜார்விஸ்/i,
      /(?:ஏய்|ஹேய்)\s*ஜார்விஸ்/i
    ];
    for (const pattern of patterns) {
      const match = pattern.exec(transcript);
      if (match) return {index: match.index, length: match[0].length};
    }
    return null;
  }

  async function askJarvis(message) {
    const command = (message || '').trim();
    if (!command || processing) return;
    awaitingCommand = false;
    processing = true;
    clearRestartTimer();
    setStatus('PROCESSING', 'JARVIS is preparing your response…', 'PROCESSING YOUR REQUEST');

    try {
      const csrfToken = document.querySelector('meta[name="jarvis-csrf-token"]')?.content || '';
      const response = await fetch('/chat', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-JARVIS-CSRF': csrfToken
        },
        body: JSON.stringify({message: command})
      });
      if (response.status === 401 || response.redirected) {
        window.location.assign('/login');
        return;
      }
      const data = await response.json();
      if (!response.ok) throw new Error(data.reply || data.error || 'Request failed');

      const reply = typeof data.reply === 'string' ? data.reply : 'Sorry Boss, response varala.';
      if (byId('hudLastResponse')) byId('hudLastResponse').textContent = reply;
      setStatus('SPEAKING', 'JARVIS is replying…', reply);

      if (window.JarvisVoice) {
        assistantSpeaking = true;
        window.JarvisVoice.speak(reply, {
          onStart: () => { assistantSpeaking = true; startRecognition(); setStatus('SPEAKING', 'JARVIS is replying…', reply); },
          onEnd: () => {
            assistantSpeaking = false;
            processing = false;
            setStatus(wakeEnabled ? 'WAKE WORD ACTIVE' : 'STANDING BY',
              wakeEnabled ? 'Sollunga Boss… say “Hey Jarvis” to call me.' : 'Enable wake word to use hands-free voice.',
              'AT YOUR SERVICE, BOSS');
            scheduleRestart(500);
          },
          onError: message => {
            assistantSpeaking = false;
            processing = false;
            setStatus('VOICE ERROR', message, 'VOICE PLAYBACK ISSUE');
            scheduleRestart(700);
          }
        });
      } else {
        processing = false;
        setStatus('STANDING BY', 'JARVIS voice player is unavailable', reply);
        scheduleRestart(700);
      }
    } catch (error) {
      processing = false;
      setStatus('ERROR', error.message || 'Voice request failed.', 'VOICE REQUEST FAILED');
      scheduleRestart(1000);
    }
  }

  if (SpeechRecognition) {
    recognition = new SpeechRecognition();
    recognition.lang = voiceInputLanguage;
    recognition.interimResults = true;
    recognition.continuous = true;
    // Ask the browser for several recognition hypotheses. The first transcript
    // can omit or mishear a wake phrase, especially with Indian English accents.
    recognition.maxAlternatives = 5;

    recognition.onstart = () => {
      recognitionStarting = false;
      listening = true;
      lastRecognitionError = '';
      setStatus(awaitingCommand ? 'LISTENING FOR COMMAND' : 'MICROPHONE READY · SPEAK NOW',
        awaitingCommand ? 'Jarvis activated. Sollunga Boss…' : 'Microphone session started. Speak now; live words will appear here.',
        awaitingCommand ? 'JARVIS IS READY' : 'WAITING FOR YOUR SPEECH');
    };

    recognition.onresult = event => {
      for (let index = event.resultIndex || 0; index < event.results.length; index += 1) {
        const result = event.results[index];
        if (!result.isFinal) {
          const liveText = result[0] && result[0].transcript ? result[0].transcript.trim() : '';
          if (liveText) {
            if (byId('hudLastResponse')) byId('hudLastResponse').textContent = 'HEARING: ' + liveText;
            setStatus('HEARING YOUR VOICE', 'Live recognition: “' + liveText.slice(0, 70) + '”', 'VOICE INPUT RECEIVED');
          }
          continue;
        }
        lastRecognitionError = '';

        // Check every browser-provided hypothesis. Some speech engines omit
        // "Hey Jarvis" from the first transcript but include it in an alternative.
        const alternatives = [];
        for (let option = 0; option < result.length; option += 1) {
          const candidate = result[option] && result[option].transcript
            ? result[option].transcript.trim() : '';
          if (candidate && !alternatives.includes(candidate)) alternatives.push(candidate);
        }
        if (!alternatives.length) continue;

        const transcript = alternatives[0];
        const wakeTranscript = alternatives.find(candidate => findWakeWord(candidate));
        const recognizedTranscript = wakeTranscript || transcript;

        // Show the transcript used by the wake-word matcher in the HUD.
        if (byId('hudLastResponse')) byId('hudLastResponse').textContent = 'HEARD: ' + recognizedTranscript;

        if (assistantSpeaking) {
          const interruptWake = findWakeWord(recognizedTranscript);
          if (!interruptWake) continue;
          const interruptCommand = (recognizedTranscript.slice(0, interruptWake.index) + ' ' + recognizedTranscript.slice(interruptWake.index + interruptWake.length)).replace(/^\s+|\s+$/g, '').trim();
          if (window.JarvisVoice) window.JarvisVoice.stop();
          assistantSpeaking = false;
          processing = false;
          if (interruptCommand) askJarvis(interruptCommand);
          else {
            awaitingCommand = true;
            setStatus('LISTENING FOR COMMAND', 'JARVIS paused. Speak your command.', 'I AM LISTENING');
          }
          return;
        }
        if (processing) continue;
        if (awaitingCommand) {
          if (byId('hudLastResponse')) byId('hudLastResponse').textContent = 'You: ' + transcript;
          askJarvis(transcript);
          return;
        }

        const wake = findWakeWord(recognizedTranscript);
        if (!wake) {
          setStatus('LISTENING FOR WAKE WORD', 'I heard: "' + transcript.slice(0, 70) + '". Try saying “Hello Jarvis” clearly.', 'WAKE WORD NOT MATCHED');
          continue;
        }

        const command = (recognizedTranscript.slice(0, wake.index) + ' ' +
          recognizedTranscript.slice(wake.index + wake.length)).replace(/^[\s,.:;!?-]+|[\s,.:;!?-]+$/g, '').trim();

        if (command) {
          if (byId('hudLastResponse')) byId('hudLastResponse').textContent = 'You: ' + recognizedTranscript;
          askJarvis(command);
          return;
        }

        awaitingCommand = true;
        processing = true;
        clearRestartTimer();
        setStatus('JARVIS ACTIVATED', 'Sollunga Boss… I am listening for your command.', 'YES BOSS?');

        const wakeReply = 'Yes Boss? Sollunga.';
        if (window.JarvisVoice) {
          assistantSpeaking = true;
          window.JarvisVoice.speak(wakeReply, {
            onStart: () => { assistantSpeaking = true; startRecognition(); setStatus('JARVIS ACTIVATED', 'Sollunga Boss… I am listening for your command.', 'YES BOSS?'); },
            onEnd: () => {
              assistantSpeaking = false;
              processing = false;
              setStatus('LISTENING FOR COMMAND', 'Sollunga Boss… I am listening.', 'JARVIS IS READY');
              scheduleRestart(400);
            },
            onError: message => {
              assistantSpeaking = false;
              processing = false;
              setStatus('LISTENING FOR COMMAND', message || 'Voice reply unavailable. Please speak your command.', 'JARVIS IS READY');
              scheduleRestart(400);
            }
          });
        } else {
          processing = false;
          scheduleRestart(400);
        }
      }
    };

    recognition.onerror = event => {
      const code = event && event.error ? event.error : 'unknown';
      lastRecognitionError = code;
      if (code === 'not-allowed' || code === 'service-not-allowed') {
        wakeEnabled = false;
        awaitingCommand = false;
        stopPersistentMic();
        setStatus('MICROPHONE BLOCKED', 'Allow microphone access in your browser, then enable wake word again.', 'MICROPHONE ACCESS NEEDED');
      } else if (code === 'no-speech') {
        setStatus('LISTENING FOR WAKE WORD', 'Mic is on, but no clear speech was detected. Speak closer to the microphone.', 'NO SPEECH DETECTED');
      } else if (code === 'audio-capture') {
        setStatus('MICROPHONE ERROR', 'No microphone input found. Check Windows input device and browser permission.', 'MIC NOT FOUND');
      } else if (code === 'network') {
        setStatus('VOICE NETWORK ERROR', 'Browser speech recognition network failed. Check internet and try again.', 'RECOGNITION NETWORK ERROR');
      } else if (code !== 'aborted') {
        setStatus('RECONNECTING', 'Voice recognition paused (' + code + '). Reconnecting…', 'RECONNECTING VOICE');
      }
    };

    recognition.onend = () => {
      listening = false;
      recognitionStarting = false;
      if (wakeEnabled && !document.hidden) {
        if (lastRecognitionError && lastRecognitionError !== 'aborted') {
          const code = lastRecognitionError;
          const labels = {
            'no-speech': ['NO SPEECH DETECTED', 'Microphone session ended without receiving speech. Check the selected input device and speak closer.'],
            'audio-capture': ['MICROPHONE ERROR', 'The browser could not capture audio from your microphone. Check Windows input device settings.'],
            'network': ['VOICE NETWORK ERROR', 'Chrome speech recognition could not reach its recognition service. Check network access.'],
            'not-allowed': ['MICROPHONE BLOCKED', 'Microphone permission was denied. Allow microphone access for this site.'],
            'service-not-allowed': ['VOICE SERVICE BLOCKED', 'The browser speech recognition service is unavailable or blocked.']
          };
          const detail = labels[code] || ['VOICE RECOGNITION ERROR', 'Recognition stopped (' + code + '). Retrying…'];
          setStatus(detail[0], detail[1], code.toUpperCase());
        } else {
          setStatus(awaitingCommand ? 'LISTENING FOR COMMAND' : 'WAKE WORD ACTIVE',
            awaitingCommand ? 'Jarvis activated. Sollunga Boss…' : 'Say “Hey Jarvis” whenever you need me.',
            awaitingCommand ? 'JARVIS IS READY' : 'WAITING FOR YOUR SPEECH');
        }
        scheduleRestart(1000);
      } else if (!processing && !wakeEnabled && !lastRecognitionError) {
        setStatus('STANDING BY', 'Enable wake word to use hands-free voice.', 'AT YOUR SERVICE, BOSS');
      }
    };
  } else if (mic) {
    mic.disabled = true;
    setStatus('UNAVAILABLE', 'This browser does not support speech recognition. Try the latest Chrome browser.', 'VOICE INPUT UNAVAILABLE');
  }

  document.querySelectorAll('[data-voice-language]').forEach(select => {
    select.value = voiceInputLanguage;
    select.addEventListener('change', () => {
      voiceInputLanguage = select.value === 'en-IN' ? 'en-IN' : 'ta-IN';
      try { window.localStorage.setItem('jarvis-voice-input-language', voiceInputLanguage); } catch (_) {}
      document.querySelectorAll('[data-voice-language]').forEach(item => { item.value = voiceInputLanguage; });
      if (recognition) {
        recognition.lang = voiceInputLanguage;
        if (wakeEnabled && listening) {
          try { recognition.stop(); } catch (_) {}
        } else if (wakeEnabled) {
          startRecognition();
        }
      }
    });
  });

  function enableWakeWord() {
    if (!recognition || wakeEnabled) return;
    wakeEnabled = true;
    awaitingCommand = false;
    processing = false;
    lastRecognitionError = '';
    if (mic) {
      mic.disabled = false;
      mic.textContent = '◉ WAKE WORD ON · CLICK TO STOP';
    }
    // Both calls begin directly from the user's click so the browser can
    // grant microphone permission under its user-activation rules.
    startPersistentMic();
    setStatus('STARTING MICROPHONE', 'Microphone permission is active only after your click. Keep this tab visible for wake-word listening.', 'STARTING VOICE INPUT');
    startRecognition();
  }

  function disableWakeWord() {
    wakeEnabled = false;
    awaitingCommand = false;
    processing = false;
    clearRestartTimer();
    stopPersistentMic();
    if (recognition && (listening || recognitionStarting)) {
      try { recognition.stop(); } catch (_) {}
    }
    setStatus('STANDING BY', 'Wake word is off. Tap Enable Wake Word when you want hands-free listening.', 'MICROPHONE OFF');
  }

  if (mic && recognition) {
    mic.disabled = false;
    mic.textContent = '🎙 ENABLE WAKE WORD';
    mic.addEventListener('click', () => {
      if (wakeEnabled) disableWakeWord();
      else enableWakeWord();
    });
  }

  document.querySelectorAll('[data-hud-prompt]').forEach(button => {
    button.addEventListener('click', () => askJarvis(button.dataset.hudPrompt));
  });

  document.addEventListener('visibilitychange', () => {
    if (!recognition || !wakeEnabled) return;
    if (document.hidden) {
      clearRestartTimer();
      stopPersistentMic();
      if (listening) {
        try { recognition.stop(); } catch (_) {}
      }
    } else {
      startPersistentMic();
      scheduleRestart(300);
    }
  });

  window.addEventListener('beforeunload', () => {
    wakeEnabled = false;
    stopPersistentMic();
    clearRestartTimer();
    if (recognition && listening) {
      try { recognition.stop(); } catch (_) {}
    }
  });

  if (switchButton) switchButton.addEventListener('click', () => {
    const voiceView = byId('view-voice-mode');
    const voiceActive = voiceView && voiceView.classList.contains('active');
    if (window.jarvisShowView) window.jarvisShowView(voiceActive ? 'assistant' : 'voice-mode');
  });

  const observer = new MutationObserver(() => {
    if (switchButton) switchButton.textContent =
      byId('view-voice-mode') && byId('view-voice-mode').classList.contains('active') ? 'CHAT MODE ↗' : 'VOICE ACCESS ↗';
  });
  if (byId('view-voice-mode')) {
    observer.observe(byId('view-voice-mode'), {attributes: true, attributeFilter: ['class']});
  }
})();