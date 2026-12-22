"""Voice Bar — listening, WhisperFlow-style continuous loop.

Default engine: SpeechRecognition with Google's free speech-to-text
(no key needed, nothing heavy to install). The loop reuses one
Recognizer and calibrates for ambient noise once, so each round of
listen -> transcribe -> run -> listen again is fast.

Silence is normal: listen_once() returns "" when nothing was heard
or nothing was understood, so the loop just keeps listening instead
of stopping. Only a broken microphone raises RuntimeError, and the
loop in main.py catches that, warns once, and stops cleanly.

Optional faster-whisper: if you later install faster-whisper
(`pip install faster-whisper`, needs a model download — NOT the
default, and NOT required), transcribe_audio() can use it instead
of Google STT. See README.md. Nothing in this file requires it.
"""

import speech_recognition as sr

# Set VOICE_BAR_STT=faster-whisper to use the optional local engine.
# Anything else (or unset) uses Google free STT.
ENGINE = "faster-whisper"  # placeholder; read per-call from env in transcribe()


def transcribe_with_whisper(audio_data):
    """Transcribe a SpeechRecognition AudioData with faster-whisper.

    Optional only — raises RuntimeError with a clear message if
    faster-whisper is not installed. Never called by default.
    """
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise RuntimeError(
            "faster-whisper is not installed. Run: pip install faster-whisper "
            "(optional — Google free STT is the default)"
        ) from exc
    import io
    import wave

    # faster-whisper needs a file-like WAV; build one in memory.
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(audio_data.sample_width)
        wav.setframerate(audio_data.sample_rate)
        wav.writeframes(audio_data.get_raw_data())
    buf.seek(0)
    model = WhisperModel("tiny", device="cpu", compute_type="int8")
    segments, _info = model.transcribe(buf, language="en", beam_size=1)
    return " ".join(seg.text for seg in segments).strip()


class ContinuousListener:
    """One recognizer for the whole listening loop.

    Usage:
        listener = ContinuousListener()   # raises RuntimeError if no mic
        while looping:
            text = listener.listen_once()  # "" on silence — keep looping
            if text:
                ... run the command ...
        listener.close()
    """

    def __init__(self, language="en-IN", timeout=5, phrase_time_limit=10):
        self.language = language
        self.timeout = timeout
        self.phrase_time_limit = phrase_time_limit
        self.recognizer = sr.Recognizer()
        self.recognizer.energy_threshold = 300
        self.recognizer.dynamic_energy_threshold = True
        try:
            self.microphone = sr.Microphone()
        except Exception as exc:
            raise RuntimeError(f"Microphone not available: {exc}") from exc
        self._calibrated = False

    def listen_once(self, timeout=None, phrase_time_limit=None):
        """Listen for one phrase. Returns text, or "" on silence/failure.

        Never raises for silence, unintelligible speech, or a
        network/STT error — the loop must survive all of those.
        """
        timeout = self.timeout if timeout is None else timeout
        phrase_time_limit = (
            self.phrase_time_limit if phrase_time_limit is None else phrase_time_limit
        )
        try:
            with self.microphone as source:
                if not self._calibrated:
                    # Calibrate once per session, not once per phrase.
                    self.recognizer.adjust_for_ambient_noise(source, duration=0.5)
                    self._calibrated = True
                try:
                    audio = self.recognizer.listen(
                        source, timeout=timeout, phrase_time_limit=phrase_time_limit
                    )
                except sr.WaitTimeoutError:
                    return ""  # silence — loop keeps going
        except Exception:
            return ""  # mic hiccup — loop keeps going, next round retries

        return self.transcribe(audio)

    def transcribe(self, audio):
        """Transcribe captured audio with the configured engine."""
        import os

        if os.environ.get("VOICE_BAR_STT", "").strip().lower() == "faster-whisper":
            try:
                return transcribe_with_whisper(audio)
            except RuntimeError:
                # Whisper requested but unavailable — fall back to Google.
                pass
        try:
            return self.recognizer.recognize_google(audio, language=self.language)
        except (sr.UnknownValueError, sr.RequestError):
            return ""

    def close(self):
        self.microphone = None


def listen(timeout=5, phrase_time_limit=8):
    """Listen once (one-shot, for the single Mic button).

    Returns the text, or "" if nothing was heard / recognition failed.
    Raises RuntimeError only if the microphone itself is unusable.
    """
    listener = ContinuousListener(timeout=timeout, phrase_time_limit=phrase_time_limit)
    try:
        return listener.listen_once()
    finally:
        listener.close()
