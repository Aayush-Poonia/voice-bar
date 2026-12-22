"""Voice Bar — listening.

Uses SpeechRecognition with Google's free speech-to-text (no key needed).
If the microphone, PyAudio, or the recogniser is unavailable, listening
fails cleanly and the caller falls back to typing.
"""

import speech_recognition as sr


def listen(timeout=5, phrase_time_limit=8):
    """Listen once on the default microphone and return the recognised text.

    Returns the text, or "" if nothing was heard / recognition failed.
    Raises RuntimeError only if the microphone itself is unusable.
    """
    recognizer = sr.Recognizer()
    try:
        mic = sr.Microphone()
    except Exception as exc:
        raise RuntimeError(f"Microphone not available: {exc}") from exc

    with mic as source:
        recognizer.adjust_for_ambient_noise(source, duration=0.5)
        try:
            audio = recognizer.listen(source, timeout=timeout, phrase_time_limit=phrase_time_limit)
        except sr.WaitTimeoutError:
            return ""

    try:
        # Google free web speech API — no key required.
        return recognizer.recognize_google(audio, language="en-IN")
    except (sr.UnknownValueError, sr.RequestError):
        return ""
