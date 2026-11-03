/* JARVIS voice playback with server neural audio and browser speech fallback. */
(function () {
  let activeAudio = null;
  let activeUrl = null;
  let activeUtterance = null;

  function stop() {
    if (activeAudio) {
      activeAudio.pause();
      activeAudio.currentTime = 0;
      activeAudio = null;
    }
    if (activeUrl) {
      URL.revokeObjectURL(activeUrl);
      activeUrl = null;
    }
    if ('speechSynthesis' in window) window.speechSynthesis.cancel();
    activeUtterance = null;
  }

  function browserSpeak(text, callbacks, reason) {
    if (!('speechSynthesis' in window) || typeof SpeechSynthesisUtterance === 'undefined') {
      callbacks.onError?.(reason || 'Voice playback is unavailable in this browser.');
      return false;
    }
    const utterance = new SpeechSynthesisUtterance(text);
    const tamil = /[\u0B80-\u0BFF]/.test(text);
    utterance.lang = tamil ? 'ta-IN' : 'en-IN';
    const voices = window.speechSynthesis.getVoices();
    const preferred = voices.find(voice => voice.lang && voice.lang.toLowerCase().startsWith(tamil ? 'ta' : 'en-in'))
      || voices.find(voice => voice.lang && voice.lang.toLowerCase().startsWith(tamil ? 'ta' : 'en'));
    if (preferred) utterance.voice = preferred;
    utterance.onstart = () => callbacks.onStart?.();
    utterance.onend = () => {
      activeUtterance = null;
      callbacks.onEnd?.();
    };
    utterance.onerror = event => {
      activeUtterance = null;
      callbacks.onError?.('Browser voice playback failed (' + (event.error || 'unknown') + ').');
    };
    activeUtterance = utterance;
    window.speechSynthesis.speak(utterance);
    return true;
  }

  async function speak(text, callbacks = {}) {
    if (typeof text !== 'string' || !text.trim()) return false;
    stop();
    const cleanText = text.trim().slice(0, 4000);
    try {
      const response = await fetch('/api/voice/speak', {
        method: 'POST',
        credentials: 'same-origin',
        headers: {
          'Content-Type': 'application/json',
          'X-JARVIS-CSRF': document.querySelector('meta[name="jarvis-csrf-token"]')?.content || ''
        },
        cache: 'no-store',
        body: JSON.stringify({text: cleanText})
      });
      if (response.status === 401 || response.redirected) {
        window.location.assign('/login');
        throw new Error('Your JARVIS session has expired. Please sign in again.');
      }
      if (!response.ok) {
        let message = 'JARVIS neural voice service is unavailable.';
        try {
          const data = await response.json();
          message = data.error || message;
        } catch (_) {}
        throw new Error(message);
      }
      const blob = await response.blob();
      if (!blob.size || !blob.type.includes('audio')) {
        throw new Error('JARVIS voice returned an invalid audio response.');
      }
      activeUrl = URL.createObjectURL(blob);
      activeAudio = new Audio(activeUrl);
      activeAudio.onplay = () => callbacks.onStart?.();
      activeAudio.onended = () => {
        stop();
        callbacks.onEnd?.();
      };
      activeAudio.onerror = () => {
        stop();
        browserSpeak(cleanText, callbacks, 'Audio playback failed.');
      };
      await activeAudio.play();
      return true;
    } catch (error) {
      stop();
      const fallbackStarted = browserSpeak(cleanText, callbacks, error.message || 'Voice playback failed.');
      if (!fallbackStarted) return false;
      return true;
    }
  }

  window.JarvisVoice = {
    speak,
    stop,
    isSpeaking: () => Boolean(
      (activeAudio && !activeAudio.paused && !activeAudio.ended) ||
      (activeUtterance && 'speechSynthesis' in window && window.speechSynthesis.speaking)
    )
  };
})();
