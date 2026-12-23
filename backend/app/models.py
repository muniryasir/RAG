"""The local models: text and image embeddings and the re-ranker. All run on the CPU, with no per-use cost."""

import threading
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


def download() -> None:
    """Fetch every model now, so the first upload or search doesn't wait for it."""
    for cls, name in (
        (TextEmbedding, TEXT_MODEL),
        (TextEmbedding, CLIP_TEXT),
        (ImageEmbedding, CLIP_IMAGE),
        (TextCrossEncoder, RERANKER),
    ):
        _get(cls, name)
