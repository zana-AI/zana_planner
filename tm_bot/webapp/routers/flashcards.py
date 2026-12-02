"""
Flashcard endpoints: the spaced-repetition review loop, plus authoring.

Separate from the challenge endpoints on purpose — see migration
032_flashcards_srs. Challenges are cohort-scheduled and graded; flashcards are
scheduled per learner by FSRS from their own 1-4 self-assessment.

Request/response models are declared here rather than in webapp/schemas.py to
keep this feature self-contained.
"""

import asyncio
import re
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..dependencies import get_current_user
from handlers.translator import enrich_learning_card, translate_learning_term
from services import flashcard_service
from services.flashcard_drafter import EDITABLE as DRAFT_FIELDS, draft_cards
from utils.logger import get_logger

router = APIRouter(prefix="/api/flashcards", tags=["flashcards"])
logger = get_logger(__name__)


# --- models ---------------------------------------------------------------


class ReferenceIn(BaseModel):
    # 'content' | 'segment' | 'highlight' | 'asset' | 'url'
    kind: str
    content_id: Optional[str] = None
    asset_id: Optional[str] = None
    segment_id: Optional[str] = None
    highlight_id: Optional[str] = None
    # {"page": 16, "rects": [...]} | {"start_ms": 92000} | {"url": "https://..."}
    locator: Dict[str, Any] = Field(default_factory=dict)
    label: Optional[str] = None


class NoteIn(BaseModel):
    # Must match the existing root exactly. A different spelling silently
    # creates a second root, which is how "Français" and "French" once became
    # two unrelated-looking decks.
    deck_path: str = "French::B1"
    note_type: str = "vocab"
    # {front, back, note_fa, example, source_page, tags}
    fields: Dict[str, Any]
    references: List[ReferenceIn] = Field(default_factory=list)
    # Wider passage around the term, for building the card only — never
    # stored. The card keeps one sentence; the model needs a few lines either
    # side to tell an idiom ("battre en brèche") from the bare word.
    context: Optional[str] = Field(default=None, max_length=1200)
    target_language: Optional[str] = Field(default=None, max_length=5)


class NoteUpdateIn(BaseModel):
    fields: Dict[str, Any]
    note_type: Optional[str] = None
    deck_path: Optional[str] = None


class DraftCardsIn(BaseModel):
    # Existing notes are read on the server so callers cannot draft another
    # learner's content. A single unsaved card can be supplied as fields.
    note_ids: List[str] = Field(default_factory=list, max_length=10)
    new_fields: Optional[Dict[str, Any]] = None
    new_note_type: str = "vocab"


class DraftApplyItem(BaseModel):
    note_id: str
    expected_fields: Dict[str, str]
    fields: Dict[str, str]


class DraftApplyIn(BaseModel):
    items: List[DraftApplyItem] = Field(min_length=1, max_length=10)


class DeckUpdateIn(BaseModel):
    promise_id: Optional[str] = None


class ReviewIn(BaseModel):
    card_id: str
    rating: int = Field(ge=1, le=4, description="1=Again 2=Hard 3=Good 4=Easy")
    duration_ms: Optional[int] = Field(default=None, ge=0)
    deck_ids: Optional[List[str]] = None
    exclude_deck_ids: Optional[List[str]] = None


class QueueSelectionIn(BaseModel):
    limit: int = Field(default=50, ge=1, le=100)
    deck_ids: Optional[List[str]] = None
    exclude_deck_ids: Optional[List[str]] = None


def validate_selection(deck_ids: Optional[List[str]], exclude_deck_ids: Optional[List[str]]) -> None:
    if (deck_ids is None) == (exclude_deck_ids is None):
        raise HTTPException(status_code=422, detail="Choose included or excluded decks")
    ids = deck_ids if deck_ids is not None else exclude_deck_ids
    if not ids or len(ids) > 500 or any(not deck_id or len(deck_id) > 100 for deck_id in ids):
        raise HTTPException(status_code=422, detail="Select 1 to 500 valid decks")


class WordLookupIn(BaseModel):
    word: str = Field(min_length=1, max_length=120)
    context: str = Field(default="", max_length=500)
    source_language: str = Field(default="fr", min_length=2, max_length=5)
    target_language: str = Field(default="fa", min_length=2, max_length=5)


_LOOKUP_LANGUAGES = {"en", "fr", "fa"}


# --- review loop ----------------------------------------------------------


@router.get("/queue")
async def get_queue(
    limit: int = 50,
    deck_id: Optional[str] = None,
    user_id: int = Depends(get_current_user),
):
    """Cards to review now: overdue first, then new material up to the daily cap."""
    return flashcard_service.get_queue(str(user_id), limit=limit, deck_id=deck_id)


@router.post("/queue/selection")
async def get_selected_queue(payload: QueueSelectionIn, user_id: int = Depends(get_current_user)):
    """One due-first queue across the exact decks chosen in Library."""
    validate_selection(payload.deck_ids, payload.exclude_deck_ids)
    return flashcard_service.get_queue(
        str(user_id), limit=payload.limit,
        deck_ids=payload.deck_ids, exclude_deck_ids=payload.exclude_deck_ids,
    )


@router.post("/review")
async def submit_review(
    payload: ReviewIn,
    user_id: int = Depends(get_current_user),
):
    if payload.deck_ids is not None or payload.exclude_deck_ids is not None:
        validate_selection(payload.deck_ids, payload.exclude_deck_ids)
    result = flashcard_service.review_card(
        str(user_id),
        card_id=payload.card_id,
        rating=payload.rating,
        duration_ms=payload.duration_ms,
        deck_ids=payload.deck_ids,
        exclude_deck_ids=payload.exclude_deck_ids,
    )
    if result is None:
        raise HTTPException(status_code=404, detail="Card not found")
    return result


@router.post("/lookup")
async def lookup_word(
    payload: WordLookupIn,
    user_id: int = Depends(get_current_user),
):
    """Translate one subtitle word for the in-player learning popover.

    The client debounces and caches requests, while the translator keeps a
    process cache. Authentication prevents the endpoint becoming an open
    translation proxy.
    """
    source = payload.source_language.strip().lower().split("-", 1)[0]
    target = payload.target_language.strip().lower().split("-", 1)[0]
    if not re.fullmatch(r"[a-z]{2,3}", source) or target not in _LOOKUP_LANGUAGES:
        raise HTTPException(status_code=422, detail="Unsupported language")

    word = " ".join(payload.word.strip().split())
    if not word:
        raise HTTPException(status_code=422, detail="word is required")

    translation = translate_learning_term(
        word,
        payload.context,
        target_lang=target,
        source_lang=source,
    )
    return {
        "word": word,
        "translation": translation,
        "source_language": source,
        "target_language": target,
        "available": bool(translation and translation.strip()),
    }


class CardEnrichIn(BaseModel):
    word: str = Field(min_length=1, max_length=120)
    context: str = Field(default="", max_length=1200)
    source_language: str = Field(default="fr", min_length=2, max_length=5)
    target_language: str = Field(default="fa", min_length=2, max_length=5)


@router.post("/enrich")
async def enrich_card(payload: CardEnrichIn, user_id: int = Depends(get_current_user)):
    """Build a card's learning fields for preview, without saving anything.

    The PDF save sheet shows the card before it is saved, so the learner
    edits what will actually be stored. Same model call the video save uses.
    """
    source = payload.source_language.strip().lower().split("-", 1)[0]
    target = payload.target_language.strip().lower().split("-", 1)[0]
    if source not in _LOOKUP_LANGUAGES or target not in _LOOKUP_LANGUAGES:
        raise HTTPException(status_code=422, detail="Unsupported language")
    card = await asyncio.to_thread(
        enrich_learning_card, payload.word.strip(), payload.context, target, source
    )
    return {"available": bool(card), **(card or {})}


# --- authoring ------------------------------------------------------------


@router.get("/decks")
async def list_decks(user_id: int = Depends(get_current_user)):
    return flashcard_service.list_decks(str(user_id))


@router.get("/summary")
async def deck_summary(user_id: int = Depends(get_current_user)):
    """Top-level decks with due/new/total counts, for study entry points."""
    return flashcard_service.deck_summary(str(user_id))


# Not "/decks": that path is already taken by list_decks above, and FastAPI
# serves the first matching route, so a second GET on it is dead code that
# silently answers with the other endpoint's shape.
@router.get("/decks/tree")
async def deck_tree(user_id: int = Depends(get_current_user)):
    """Every deck with `parent_deck_id` and subtree counts, for Library."""
    return flashcard_service.deck_tree(str(user_id))


@router.patch("/decks/{deck_id}")
async def update_deck(
    deck_id: str,
    payload: DeckUpdateIn,
    user_id: int = Depends(get_current_user),
):
    """Attach a deck to a promise so it appears under Play, or detach it.

    `promise_id: null` is a real instruction to detach, which is why the field
    is optional-with-sentinel rather than merged only when truthy.
    """
    ok = flashcard_service.set_deck_promise(
        str(user_id), deck_id, payload.promise_id
    )
    if not ok:
        raise HTTPException(status_code=404, detail="Deck not found")
    return {"deck_id": deck_id, "promise_id": payload.promise_id}


@router.get("/notes")
async def list_notes(
    deck_id: Optional[str] = None,
    search: Optional[str] = None,
    limit: int = 500,
    user_id: int = Depends(get_current_user),
):
    """Notes with their references and read-only scheduling stats, for the editor."""
    return flashcard_service.list_notes(
        str(user_id), deck_id=deck_id, search=search, limit=limit
    )


@router.post("/drafts")
async def draft_flashcards(payload: DraftCardsIn, user_id: int = Depends(get_current_user)):
    """Suggest content for one new card or up to ten existing cards. No writes."""
    if bool(payload.note_ids) == bool(payload.new_fields):
        raise HTTPException(status_code=422, detail="Supply note_ids or new_fields")
    if len(set(payload.note_ids)) != len(payload.note_ids):
        raise HTTPException(status_code=422, detail="Duplicate note IDs")
    if payload.new_fields and not str(payload.new_fields.get("front") or "").strip():
        raise HTTPException(status_code=422, detail="front is required")
    try:
        notes = flashcard_service.get_notes_for_draft(str(user_id), payload.note_ids) if payload.note_ids else []
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if payload.new_fields:
        notes = [{"note_id": "new", "note_type": payload.new_note_type, "fields": payload.new_fields}]
    items = []
    for note in notes:
        fields = note["fields"]
        card = {key: str(fields.get(key) or "")[:500] for key in DRAFT_FIELDS}
        card.update({
            "id": note["note_id"], "note_type": note["note_type"],
            "source_language": str(fields.get("source_language") or "")[:10],
            "source_sentence": str(fields.get("source_sentence") or "")[:500],
            "sentence_translation": str(fields.get("sentence_translation") or "")[:500],
        })
        items.append(card)
    try:
        suggestions = await asyncio.to_thread(draft_cards, items)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"suggestions": suggestions}


@router.post("/drafts/apply")
async def apply_flashcard_drafts(payload: DraftApplyIn, user_id: int = Depends(get_current_user)):
    """Save only the selected, reviewed suggestions as one transaction."""
    if len({item.note_id for item in payload.items}) != len(payload.items):
        raise HTTPException(status_code=422, detail="Duplicate note IDs")
    for item in payload.items:
        if not str(item.fields.get("front") or "").strip():
            raise HTTPException(status_code=422, detail="front is required")
        if set(item.fields) != set(DRAFT_FIELDS) or set(item.expected_fields) != set(DRAFT_FIELDS):
            raise HTTPException(status_code=422, detail="Invalid draft fields")
        if any(len(value) > 500 for value in item.fields.values()):
            raise HTTPException(status_code=422, detail="Draft field is too long")
    try:
        notes = flashcard_service.apply_card_drafts(
            str(user_id), [item.model_dump() for item in payload.items]
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"updated": len(notes)}


@router.post("/notes")
async def create_note(payload: NoteIn, user_id: int = Depends(get_current_user)):
    if not payload.fields.get("front"):
        raise HTTPException(status_code=422, detail="fields.front is required")
    return flashcard_service.create_note(
        str(user_id),
        deck_path=payload.deck_path,
        fields=payload.fields,
        note_type=payload.note_type,
        references=[r.model_dump() for r in payload.references],
    )


async def _with_card_enrichment(payload: NoteIn) -> Dict[str, Any]:
    """Fill a mined card's learning fields with one model call.

    Adds the headword (the whole idiom when the tapped word belongs to one),
    a grammar label, the in-context meaning, and a translation of the
    sentence. The model's reading of the headword wins over the in-player
    gloss, which only ever translated the bare word. Any failure returns the
    fields unchanged, so saving never depends on the model.
    """
    fields = dict(payload.fields)
    source = str(fields.get("source_language") or "fr").lower().split("-", 1)[0]
    target = str(payload.target_language or "fa").lower().split("-", 1)[0]
    passage = payload.context or fields.get("source_sentence") or fields.get("example") or ""
    if source not in _LOOKUP_LANGUAGES or target not in _LOOKUP_LANGUAGES or not passage:
        return fields
    try:
        card = await asyncio.to_thread(
            enrich_learning_card, str(fields["front"]), passage, target, source
        )
    except Exception as exc:  # never block a save on the model
        logger.warning("card enrichment failed: %s", exc)
        return fields
    if not card:
        return fields
    fields["headword"] = card["headword"]
    fields["back"] = card["translation"]
    for key in ("grammar", "sentence_translation", "usage_note"):
        if card.get(key):
            fields[key] = card[key]
    # Prefer the model's single sentence when it found one inside the
    # passage; the client's version may run across two sentences.
    sentence = card.get("sentence")
    if sentence and str(fields["front"]).lower() in sentence.lower():
        fields["source_sentence"] = sentence
        fields["example"] = sentence
    fields["translation_language"] = target
    return fields


@router.get("/content-notes")
async def list_content_notes(content_id: str, user_id: int = Depends(get_current_user)):
    """Words the caller saved from one content item (a PDF), in page order."""
    if not content_id or len(content_id) > 64:
        raise HTTPException(status_code=422, detail="content_id is required")
    return {"items": flashcard_service.list_content_words(str(user_id), content_id)}


@router.get("/video-notes")
async def list_video_notes(video_id: str, user_id: int = Depends(get_current_user)):
    """Words the caller saved from one YouTube video, in spoken order."""
    if not video_id or len(video_id) > 20:
        raise HTTPException(status_code=422, detail="video_id is required")
    return {"items": flashcard_service.list_video_words(str(user_id), video_id)}


@router.post("/video-notes")
async def save_video_note(payload: NoteIn, user_id: int = Depends(get_current_user)):
    """Save a word mined from a subtitle without damaging an existing card.

    Generic authoring intentionally upserts by front text. In the player that
    would let a one-click save replace an existing definition and move its deck.
    This path preserves existing content/scheduling and only attaches the new
    video context; genuinely new words still get a normal card.
    """
    if not payload.fields.get("front"):
        raise HTTPException(status_code=422, detail="fields.front is required")
    fields = await _with_card_enrichment(payload)
    return flashcard_service.save_context_note(
        str(user_id),
        deck_path=payload.deck_path,
        fields=fields,
        note_type=payload.note_type,
        references=[r.model_dump() for r in payload.references],
        source="youtube",
    )


@router.patch("/notes/{note_id}")
async def update_note(
    note_id: str,
    payload: NoteUpdateIn,
    user_id: int = Depends(get_current_user),
):
    """Edit content. Scheduling is deliberately untouched — fixing a typo must
    not reset how well the word is known."""
    updated = flashcard_service.update_note(
        str(user_id),
        note_id,
        fields=payload.fields,
        note_type=payload.note_type,
        deck_path=payload.deck_path,
    )
    if updated is None:
        raise HTTPException(status_code=404, detail="Note not found")
    return updated


@router.delete("/notes/{note_id}")
async def delete_note(note_id: str, user_id: int = Depends(get_current_user)):
    """Deletes the note, its cards and their review history."""
    if not flashcard_service.delete_note(str(user_id), note_id):
        raise HTTPException(status_code=404, detail="Note not found")
    return {"ok": True}


@router.post("/notes/{note_id}/references")
async def add_reference(
    note_id: str,
    payload: ReferenceIn,
    user_id: int = Depends(get_current_user),
):
    """Point a card at where it came from: a PDF highlight, a moment in a video
    or podcast (content_segment), or any URL."""
    try:
        reference = flashcard_service.add_reference(
            str(user_id), note_id, **payload.model_dump()
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    if reference is None:
        raise HTTPException(status_code=404, detail="Note not found")
    return reference


@router.delete("/notes/{note_id}/references/{reference_id}")
async def delete_reference(
    note_id: str,
    reference_id: str,
    user_id: int = Depends(get_current_user),
):
    if not flashcard_service.delete_reference(str(user_id), note_id, reference_id):
        raise HTTPException(status_code=404, detail="Note not found")
    return {"ok": True}
