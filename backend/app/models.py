"""The local models: text and image embeddings and the re-ranker. All run on the CPU, with no per-use cost."""

import logging
import threading
from collections.abc import Iterator
from functools import lru_cache

import numpy as np
from fastembed import ImageEmbedding, TextEmbedding
from fastembed.rerank.cross_encoder import TextCrossEncoder

from .config import settings

TEXT_MODEL = "BAAI/bge-small-en-v1.5"
CLIP_TEXT = "Qdrant/clip-ViT-B-32-text"
CLIP_IMAGE = "Qdrant/clip-ViT-B-32-vision"
RERANKER = "Xenova/ms-marco-MiniLM-L-6-v2"
_load = threading.Lock()
log = logging.getLogger("uvicorn.error")  # shown in the terminal next to the server's own messages


@lru_cache
def _model(cls, name):
    settings.models_dir.mkdir(parents=True, exist_ok=True)
    return cls(name, cache_dir=str(settings.models_dir))


def _get(cls, name):
    with _load:
        return _model(cls, name)


def _unit(v) -> np.ndarray:
    v = np.asarray(v, dtype=np.float32)
    return v / (np.linalg.norm(v) or 1)


def embed_passages(texts: list[str]) -> list[np.ndarray]:
    return [_unit(v) for v in _get(TextEmbedding, TEXT_MODEL).passage_embed(texts, batch_size=16)]


def embed_query(text: str) -> np.ndarray:
    return _unit(next(iter(_get(TextEmbedding, TEXT_MODEL).query_embed(text))))


def embed_image(path: str) -> np.ndarray:
    return _unit(next(iter(_get(ImageEmbedding, CLIP_IMAGE).embed([path]))))


def embed_for_images(texts: list[str]) -> list[np.ndarray]:
    """Text in the same space as `embed_image`, so a photo can be found by what it shows."""
    return [_unit(v) for v in _get(TextEmbedding, CLIP_TEXT).embed(texts)]


def rerank(query: str, passages: list[str]) -> list[float]:
    return list(_get(TextCrossEncoder, RERANKER).rerank(query, passages, batch_size=16)) if passages else []


@lru_cache
def _whisper():
    from faster_whisper import WhisperModel

    return WhisperModel(settings.whisper_model, device="cpu", compute_type="int8", download_root=str(settings.models_dir))


def transcribe(sound: np.ndarray) -> Iterator[tuple[float, str]]:
    """(second, words) for each stretch of speech. `sound` is mono, 16,000 samples a second."""
    with _load:
        model = _whisper()
    for s in model.transcribe(sound, vad_filter=True, beam_size=3)[0]:
        if text := s.text.strip():
            yield s.start, text


def warm() -> None:
    """Loads what a search needs, so the first person to search doesn't wait for it."""
    try:
        embed_query("start")
        embed_for_images(["start"])
        rerank("start", ["start"])
    except Exception:
        log.exception("The search models couldn't be loaded. The next search tries again.")
    else:
        log.info("Search models are ready.")


def download() -> None:
    """Fetch every model now, so the first upload or search doesn't wait for it."""
    for cls, name in (
        (TextEmbedding, TEXT_MODEL),
        (TextEmbedding, CLIP_TEXT),
        (ImageEmbedding, CLIP_IMAGE),
        (TextCrossEncoder, RERANKER),
    ):
        _get(cls, name)
    if settings.transcribe:
        _whisper()
