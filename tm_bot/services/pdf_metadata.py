"""Read PDF page count and infer the language of selectable text locally."""

import re
from io import BytesIO
from pathlib import Path
from pypdf import PdfReader

from utils.text_language import detect_text_language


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
    language = detect_text_language("\n".join(sample))
    if language:
        return total, language

    try:
        tag = str(reader.root_object.get("/Lang") or "").strip().replace("_", "-")
        if re.fullmatch(r"[a-zA-Z]{2,3}(?:-[a-zA-Z0-9]{2,8})*", tag):
            language = tag.lower().split("-")[0]
            if language not in {"und", "mul", "zxx"}:
                return total, language
    except Exception:
        pass
    return total, None
