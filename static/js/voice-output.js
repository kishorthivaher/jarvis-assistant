/* Shared device-independent JARVIS voice playback. */
(function () {
  let activeAudio = null;
  let activeUrl = null;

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
  }

  async function speak(text, callbacks = {}) {
    if (typeof text !== 'string' || !text.trim()) return false;
    stop();
    if (callbacks.onStart) callbacks.onStart();
    try {
      const response = await fetch('/api/voice/speak', {
        method: 'POST',
        credentials: 'same-origin',
        headers: {'Content-Type': 'application/json'},
        cache: 'no-store',
        body: JSON.stringify({text: text.slice(0, 4000)})
      });
      if (!response.ok) {
        let message = 'JARVIS voice service is unavailable.';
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
      activeAudio.onended = () => {
        stop();
        if (callbacks.onEnd) callbacks.onEnd();
      };
      activeAudio.onerror = () => {
        stop();
        if (callbacks.onError) callbacks.onError('Audio playback failed.');
      };
      await activeAudio.play();
      return true;
    } catch (error) {
      stop();
      if (callbacks.onError) callbacks.onError(error.message || 'Voice playback failed.');
      return false;
    }
  }

  window.JarvisVoice = {
    speak,
    stop,
    isSpeaking: () => Boolean(activeAudio && !activeAudio.paused && !activeAudio.ended)
  };
})();
