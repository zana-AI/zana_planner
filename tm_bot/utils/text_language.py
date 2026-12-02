"""Conservative local language detection for text samples."""

from threading import Lock

from langdetect import DetectorFactory, LangDetectException, detect_langs

DetectorFactory.seed = 0
_lock = Lock()


def detect_text_language(text: str) -> str | None:
    if sum(char.isalpha() for char in text) < 120:
        return None
    try:
        with _lock:
            guesses = detect_langs(text)
    except LangDetectException:
        return None
    return guesses[0].lang if guesses and guesses[0].prob >= 0.90 else None
