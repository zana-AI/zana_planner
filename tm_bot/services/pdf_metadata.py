"""Read PDF page count and infer the language of selectable text locally."""

import re
from io import BytesIO
from pathlib import Path
from threading import Lock

from langdetect import DetectorFactory, LangDetectException, detect_langs
from pypdf import PdfReader

DetectorFactory.seed = 0
_language_lock = Lock()


def read_pdf_metadata(source: bytes | Path) -> tuple[int | None, str | None]:
    try:
        reader = PdfReader(BytesIO(source) if isinstance(source, bytes) else source)
        total = len(reader.pages)
    except Exception:
        return None, None

    sample = []
    for page in reader.pages[:6]:
        try:
            sample.append((page.extract_text() or "")[:1800])
        except Exception:
            continue
    text = "\n".join(sample)
    if sum(char.isalpha() for char in text) >= 120:
        try:
            with _language_lock:
                guesses = detect_langs(text)
            if guesses and guesses[0].prob >= 0.90:
                return total, guesses[0].lang
        except LangDetectException:
            pass

    try:
        tag = str(reader.root_object.get("/Lang") or "").strip().replace("_", "-")
        if re.fullmatch(r"[a-zA-Z]{2,3}(?:-[a-zA-Z0-9]{2,8})*", tag):
            language = tag.lower().split("-")[0]
            if language not in {"und", "mul", "zxx"}:
                return total, language
    except Exception:
        pass
    return total, None
