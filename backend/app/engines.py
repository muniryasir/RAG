"""Who writes the answers. One small interface, three engines:

- offline:   no language model. Quotes the best passages, so the app works with no key and no cost.
- anthropic: Claude, through the Anthropic API.
- openai:    OpenAI, or any server with the same API (Ollama, vLLM, LM Studio).
"""

import base64
from collections.abc import Iterator

from .config import settings


class EngineError(Exception):
    """Shown to the user when the answer engine fails."""


def name() -> str:
    e = settings.answer_engine.lower()
    if e == "anthropic" and settings.anthropic_api_key:
        return "anthropic"
    if e == "openai" and settings.openai_model:
        return "openai"
    return "offline"


def label() -> str:
    return {"anthropic": settings.anthropic_model, "openai": settings.openai_model}.get(name(), "offline")


def _anthropic():
    import anthropic

    return anthropic.Anthropic(api_key=settings.anthropic_api_key, timeout=90, max_retries=2)


def _openai():
    import openai

    return openai.OpenAI(
        api_key=settings.openai_api_key or "none",
        base_url=settings.openai_base_url,
        timeout=90,
        max_retries=2,
    )


def _explain(e: Exception) -> str:
    code = getattr(e, "status_code", None)
    if code in (401, 403):
        return "The answer engine refused the API key. Check it in the settings file."
    if code == 429:
        return "The answer engine is busy or out of credit. Try again in a minute."
    return "The answer engine didn't respond. Try again, or check its settings."


def stream(system: str, messages: list[dict], max_tokens: int = 1200) -> Iterator[str]:
    """Pieces of the answer as they are written. `messages` are {"role", "content"} pairs."""
    import anthropic
    import openai

    try:
        if name() == "anthropic":
            with _anthropic().messages.stream(model=settings.anthropic_model, max_tokens=max_tokens, system=system, messages=messages) as s:
                yield from s.text_stream
        else:
            for part in _openai().chat.completions.create(
                model=settings.openai_model,
                max_completion_tokens=max_tokens,
                messages=[{"role": "system", "content": system}, *messages],
                stream=True,
            ):
                if part.choices and part.choices[0].delta.content:
                    yield part.choices[0].delta.content
    except (anthropic.APIError, openai.APIError) as e:
        raise EngineError(_explain(e)) from e


def ask(system: str, prompt: str, image: bytes | None = None, max_tokens: int = 500) -> str:
    """One short, complete answer. `image` is WebP bytes."""
    import anthropic
    import openai

    b64 = base64.b64encode(image).decode() if image else None
    try:
        if name() == "anthropic":
            content: list[dict] = [{"type": "text", "text": prompt}]
            if b64:
                source = {"type": "base64", "media_type": "image/webp", "data": b64}
                content.insert(0, {"type": "image", "source": source})
            r = _anthropic().messages.create(
                model=settings.anthropic_model,
                max_tokens=max_tokens,
                system=system,
                messages=[{"role": "user", "content": content}],
            )
            return "".join(b.text for b in r.content if b.type == "text").strip()
        content = [{"type": "text", "text": prompt}]
        if b64:
            content.append({"type": "image_url", "image_url": {"url": f"data:image/webp;base64,{b64}"}})
        r = _openai().chat.completions.create(
            model=settings.openai_model,
            max_completion_tokens=max_tokens,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": content}],
        )
        return (r.choices[0].message.content or "").strip()
    except (anthropic.APIError, openai.APIError) as e:
        raise EngineError(_explain(e)) from e
