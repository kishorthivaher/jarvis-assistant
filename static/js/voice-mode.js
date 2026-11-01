/* JARVIS hands-free wake-word listener for the dedicated Voice Access HUD. */
(function () {
  const byId = id => document.getElementById(id);
  const switchButton = byId('voiceModeSwitch');
  const mic = byId('hudMic');
  const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;

  let recognition = null;
  let listening = false;
  let wakeEnabled = false;
  let awaitingCommand = false;
  let processing = false;
  let restartTimer = null;
  let voiceInputLanguage = 'ta-IN';
  let lastRecognitionError = '';
  let microphoneCheckInProgress = false;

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

  function startRecognition() {
    if (!recognition || !wakeEnabled || listening || processing || document.hidden) return;
    clearRestartTimer();
    try {
      recognition.lang = voiceInputLanguage;
      recognition.start();
    } catch (error) {
      setStatus('MIC START RETRY', 'Browser could not start the microphone (' +
        (error.name || 'unknown') + '). Retrying…', 'MIC START FAILED');
      scheduleRestart(1200);
    }
  }

  function scheduleRestart(delay) {
    clearRestartTimer();
    if (!wakeEnabled || processing || document.hidden) return;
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
    if (recognition && listening) {
      try { recognition.stop(); } catch (_) {}
    }
    setStatus('PROCESSING', 'JARVIS is preparing your response…', 'PROCESSING YOUR REQUEST');

    try {
      const response = await fetch('/chat', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({message: command})
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.reply || data.error || 'Request failed');

      const reply = typeof data.reply === 'string' ? data.reply : 'Sorry Boss, response varala.';
      if (byId('hudLastResponse')) byId('hudLastResponse').textContent = reply;
      setStatus('SPEAKING', 'JARVIS is replying…', reply);

      if (window.JarvisVoice) {
        window.JarvisVoice.speak(reply, {
          onStart: () => setStatus('SPEAKING', 'JARVIS is replying…', reply),
          onEnd: () => {
            processing = false;
            setStatus(wakeEnabled ? 'WAKE WORD ACTIVE' : 'STANDING BY',
              wakeEnabled ? 'Sollunga Boss… say “Hey Jarvis” to call me.' : 'Enable wake word to use hands-free voice.',
              'AT YOUR SERVICE, BOSS');
            scheduleRestart(500);
          },
          onError: message => {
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
        if (recognition && listening) {
          try { recognition.stop(); } catch (_) {}
        }
        setStatus('JARVIS ACTIVATED', 'Sollunga Boss… I am listening for your command.', 'YES BOSS?');

        const wakeReply = 'Yes Boss? Sollunga.';
        if (window.JarvisVoice) {
          window.JarvisVoice.speak(wakeReply, {
            onStart: () => setStatus('JARVIS ACTIVATED', 'Sollunga Boss… I am listening for your command.', 'YES BOSS?'),
            onEnd: () => {
              processing = false;
              setStatus('LISTENING FOR COMMAND', 'Sollunga Boss… I am listening.', 'JARVIS IS READY');
              scheduleRestart(400);
            },
            onError: message => {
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
      if (wakeEnabled && !processing && !document.hidden) {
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

  async function enableWakeWordWithMicCheck() {
    if (microphoneCheckInProgress) return;
    microphoneCheckInProgress = true;
    setStatus('CHECKING MICROPHONE', 'Requesting microphone access and checking for an audio input device…', 'CHECKING MICROPHONE');
    let stream = null;
    try {
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
        throw new Error('MIC_CHECK_UNAVAILABLE');
      }
      stream = await navigator.mediaDevices.getUserMedia({audio: {
        echoCancellation: true, noiseSuppression: true, autoGainControl: true
      }});
      const tracks = stream.getAudioTracks();
      if (!tracks.length || tracks.every(track => track.readyState !== 'live')) {
        throw new Error('NO_LIVE_AUDIO_TRACK');
      }
      stream.getTracks().forEach(track => track.stop());
      stream = null;
      wakeEnabled = true;
      awaitingCommand = false;
      processing = false;
      setStatus('MICROPHONE READY', 'Microphone access confirmed. Starting speech recognition…', 'MICROPHONE CHECK PASSED');
      startRecognition();
    } catch (error) {
      if (stream) stream.getTracks().forEach(track => track.stop());
      const name = error && error.name ? error.name : String(error.message || error);
      const messages = {
        'NotAllowedError': 'Microphone permission is blocked. Allow microphone access for this site in Chrome settings.',
        'PermissionDeniedError': 'Microphone permission is blocked. Allow microphone access for this site in Chrome settings.',
        'NotFoundError': 'No microphone was found. Connect or enable a microphone in Windows Sound settings.',
        'DevicesNotFoundError': 'No microphone was found. Connect or enable a microphone in Windows Sound settings.',
        'NotReadableError': 'The microphone is busy or unavailable to Chrome. Close other apps using it and retry.',
        'TrackStartError': 'Chrome could not start the microphone. Check Windows input settings and other apps.',
        'MIC_CHECK_UNAVAILABLE': 'This browser cannot run the microphone pre-check. Try the latest Chrome version.',
        'NO_LIVE_AUDIO_TRACK': 'Chrome opened no live microphone input. Check your Windows input device.'
      };
      wakeEnabled = false;
      setStatus('MICROPHONE CHECK FAILED', messages[name] || ('Microphone check failed (' + name + ').'), 'MIC CHECK FAILED');
    } finally {
      microphoneCheckInProgress = false;
    }
  }

  if (mic && recognition) {
    mic.addEventListener('click', () => {
      if (wakeEnabled) {
        wakeEnabled = false;
        awaitingCommand = false;
        processing = false;
        clearRestartTimer();
        if (recognition && listening) {
          try { recognition.stop(); } catch (_) {}
        }
        if (window.JarvisVoice) window.JarvisVoice.stop();
        setStatus('STANDING BY', 'Wake-word listening stopped.', 'AT YOUR SERVICE, BOSS');
        return;
      }

      if (window.JarvisVoice) window.JarvisVoice.stop();
      enableWakeWordWithMicCheck();
    });
  }

  document.querySelectorAll('[data-hud-prompt]').forEach(button => {
    button.addEventListener('click', () => askJarvis(button.dataset.hudPrompt));
  });

  document.addEventListener('visibilitychange', () => {
    if (!recognition || !wakeEnabled) return;
    if (document.hidden) {
      clearRestartTimer();
      if (listening) {
        try { recognition.stop(); } catch (_) {}
      }
    } else if (!processing) {
      scheduleRestart(300);
    }
  });

  window.addEventListener('beforeunload', () => {
    wakeEnabled = false;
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