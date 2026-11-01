"""Consistent server-generated male voice output for JARVIS."""

import asyncio

import edge_tts

from voice.language import detect_script


VOICE_BY_SCRIPT = {
    "tamil": "ta-IN-ValluvarNeural",
    "mixed": "ta-IN-ValluvarNeural",
    "latin": "en-IN-PrabhatNeural",
    "unknown": "ta-IN-ValluvarNeural",
}
MAX_SPEECH_CHARACTERS = 4000


class JarvisTextToSpeech:
    def __init__(self, language="auto", rate="+0%", pitch="+0Hz"):
        self.language = language
        self.rate = rate
        self.pitch = pitch

    def select_voice(self, text):
        if self.language == "ta-IN":
            return "ta-IN-ValluvarNeural"
        if self.language == "en-IN":
            return "en-IN-PrabhatNeural"
        return VOICE_BY_SCRIPT.get(detect_script(text), "ta-IN-ValluvarNeural")

    async def _synthesize(self, text, voice):
        communicator = edge_tts.Communicate(
            text, voice=voice, rate=self.rate, pitch=self.pitch
        )
        audio = bytearray()
        async for chunk in communicator.stream():
            if chunk.get("type") == "audio":
                audio.extend(chunk.get("data", b""))
        if not audio:
            raise RuntimeError("Speech provider returned no audio.")
        return bytes(audio)

    def synthesize(self, text):
        if not isinstance(text, str) or not text.strip():
            raise ValueError("Speech text is required.")
        text = text.strip()
        if len(text) > MAX_SPEECH_CHARACTERS:
            raise ValueError("Speech text is too long.")
        voice = self.select_voice(text)
        return self.synthesize_with_voice(text, voice)

    def synthesize_with_voice(self, text, voice):
        if voice not in set(VOICE_BY_SCRIPT.values()):
            raise ValueError("Unsupported JARVIS voice.")
        return asyncio.run(self._synthesize(text, voice))

    def get_status(self):
        return {
            "ready": True,
            "language": self.language,
            "voices": {
                "tamil": "ta-IN-ValluvarNeural",
                "english": "en-IN-PrabhatNeural",
            },
            "message": "Server-side neural male voices are configured."
        }
