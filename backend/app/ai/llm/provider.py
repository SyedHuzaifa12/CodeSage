"""LLM provider abstraction — the AI Engine depends on this interface, never on a vendor SDK directly.

Mirrors the exact pattern already established for the other two
pluggable-model concerns in this codebase:
``knowledge/embedding.py::EmbeddingProvider``/``get_embedding_provider()``
and ``retrieval/reranking.py::RerankProvider``/``get_rerank_provider()``
— a ``Protocol``, one or more concrete implementations, and a
process-wide ``lru_cache``d factory that reads settings internally
(since ``Settings`` is a mutable Pydantic model and therefore not
hashable).
"""
from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from functools import lru_cache
from typing import Protocol

import httpx

from app.core.config import LLMSettings, get_settings

logger = logging.getLogger("codesage.ai.llm.provider")


@dataclass
class LLMCompletion:
    """One completed LLM call's result and bookkeeping."""

    text: str
    provider: str
    model: str
    prompt_tokens: int | None = None
    completion_tokens: int | None = None


class LLMProvider(Protocol):
    """Interface every LLM backend must implement."""

    provider_name: str
    model: str

    async def complete(self, system_prompt: str, user_prompt: str) -> LLMCompletion:
        """Run one chat completion.

        Args:
            system_prompt: The grounding/role instructions.
            user_prompt: The evidence block + the user's actual query,
                combined into one user-role message (kept separate from
                ``system_prompt`` at the message-role level, per spec §5/§15).

        Returns:
            The model's response text plus provenance.

        Raises:
            Exception: Any provider-specific failure — the caller
                (``_complete_with_retry``) is responsible for
                retry/backoff and for translating a final failure into
                ``app.ai.exceptions.LLMProviderError``/``LLMTimeoutError``.
        """
        ...


class GroqProvider:
    """Groq-backed provider — the configured primary (ADR-014)."""

    provider_name = "groq"

    def __init__(self, settings: LLMSettings) -> None:
        """Construct the Groq client.

        Args:
            settings: The active LLM settings.

        Raises:
            ValueError: If no API key is configured.
        """
        from groq import AsyncGroq

        if not settings.groq_api_key:
            raise ValueError("GROQ_API_KEY is not configured — set it in .env to use the 'groq' provider.")

        self.model = settings.groq_model
        self._temperature = settings.llm_temperature
        self._max_output_tokens = settings.llm_max_output_tokens
        self._timeout = settings.llm_timeout_seconds
        self._client = AsyncGroq(api_key=settings.groq_api_key.get_secret_value(), timeout=self._timeout)

    async def complete(self, system_prompt: str, user_prompt: str) -> LLMCompletion:
        """Run one chat completion against the Groq API.

        Args:
            system_prompt: The grounding/role instructions.
            user_prompt: The evidence block + user query.

        Returns:
            The model's response text plus token usage.
        """
        response = await self._client.chat.completions.create(
            model=self.model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            temperature=self._temperature,
            max_completion_tokens=self._max_output_tokens,
        )
        choice = response.choices[0]
        usage = response.usage
        return LLMCompletion(
            text=choice.message.content or "",
            provider=self.provider_name,
            model=self.model,
            prompt_tokens=usage.prompt_tokens if usage else None,
            completion_tokens=usage.completion_tokens if usage else None,
        )


class OllamaProvider:
    """Local Ollama-backed provider — the configured fallback (ADR-014).

    Implemented via a direct REST call (``httpx``, already a project
    dependency) rather than adding the ``ollama`` package — Ollama's
    HTTP API is small and stable enough that a dedicated SDK isn't
    justified (CLAUDE.md's "no unnecessary infrastructure").
    """

    provider_name = "ollama"

    def __init__(self, settings: LLMSettings) -> None:
        """Construct the Ollama HTTP client.

        Args:
            settings: The active LLM settings.
        """
        self.model = settings.ollama_model
        self._base_url = settings.ollama_base_url
        self._temperature = settings.llm_temperature
        self._max_output_tokens = settings.llm_max_output_tokens
        self._client = httpx.AsyncClient(base_url=self._base_url, timeout=settings.llm_timeout_seconds)

    async def complete(self, system_prompt: str, user_prompt: str) -> LLMCompletion:
        """Run one chat completion against a local Ollama server.

        Args:
            system_prompt: The grounding/role instructions.
            user_prompt: The evidence block + user query.

        Returns:
            The model's response text (Ollama's ``/api/chat`` doesn't
            report token usage in the same shape as Groq, so those
            fields are left ``None``).
        """
        response = await self._client.post(
            "/api/chat",
            json={
                "model": self.model,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "stream": False,
                "options": {"temperature": self._temperature, "num_predict": self._max_output_tokens},
            },
        )
        response.raise_for_status()
        payload = response.json()
        return LLMCompletion(text=payload.get("message", {}).get("content", ""), provider=self.provider_name, model=self.model)


class GoogleProvider:
    """Google Gemini provider: used only as the fallback behind the configured primary.

    Called over REST with ``httpx`` (already a dependency), like Ollama, rather than adding Google's SDK for one endpoint.
    The API key travels in a header, never in the URL, so it cannot end up in an exception message or a log line.
    """

    provider_name = "google"
    _BASE_URL = "https://generativelanguage.googleapis.com/v1beta"

    def __init__(self, settings: LLMSettings) -> None:
        """Construct the Gemini HTTP client.

        Args:
            settings: The active LLM settings.

        Raises:
            ValueError: If no API key is configured.
        """
        self._api_key = settings.gemini_api_key or settings.google_api_key
        if not self._api_key or not self._api_key.get_secret_value().strip():
            raise ValueError("GEMINI_API_KEY/GOOGLE_API_KEY is not configured.")

        self.model = settings.gemini_model if settings.gemini_api_key else settings.google_model
        self._temperature = settings.llm_temperature
        self._max_output_tokens = settings.llm_max_output_tokens
        self._thinking_budget = settings.google_thinking_budget
        self._client = httpx.AsyncClient(
            base_url=self._BASE_URL,
            timeout=settings.llm_timeout_seconds,
            headers={"x-goog-api-key": self._api_key.get_secret_value()},
        )

    async def complete(self, system_prompt: str, user_prompt: str) -> LLMCompletion:
        """Run one chat completion against the Gemini API.

        Args:
            system_prompt: The grounding/role instructions.
            user_prompt: The evidence block + user query.

        Returns:
            The model's response text plus token usage.

        Raises:
            ValueError: If Gemini answered without any text (blocked, or out of output tokens), so the caller never
                mistakes an empty answer for a real one.
        """
        generation_config: dict = {"temperature": self._temperature, "maxOutputTokens": self._max_output_tokens}
        if self._thinking_budget is not None:
            # Gemini 2.5 spends the output-token budget on hidden "thinking" first, which can leave no room for the answer.
            generation_config["thinkingConfig"] = {"thinkingBudget": self._thinking_budget}
        response = await self._client.post(
            f"/models/{self.model}:generateContent",
            json={
                "systemInstruction": {"parts": [{"text": system_prompt}]},
                "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
                "generationConfig": generation_config,
            },
        )
        response.raise_for_status()
        payload = response.json()
        candidates = payload.get("candidates") or []
        parts = ((candidates[0].get("content") or {}).get("parts") or []) if candidates else []
        text = "".join(part.get("text", "") for part in parts if not part.get("thought"))
        if not text.strip():
            reason = candidates[0].get("finishReason") if candidates else "no candidates returned"
            raise ValueError(f"Google returned no text (reason: {reason}).")
        usage = payload.get("usageMetadata") or {}
        return LLMCompletion(
            text=text,
            provider=self.provider_name,
            model=self.model,
            prompt_tokens=usage.get("promptTokenCount"),
            completion_tokens=usage.get("candidatesTokenCount"),
        )


GeminiProvider = GoogleProvider


class CloudflareProvider:
    """Cloudflare Workers AI chat provider, used as the last fallback."""

    provider_name = "cloudflare"
    _BASE_URL = "https://api.cloudflare.com/client/v4"

    def __init__(self, settings: LLMSettings) -> None:
        if not settings.cloudflare_workers_ai_account_id or not settings.cloudflare_workers_ai_api_token or not settings.cloudflare_workers_ai_api_token.get_secret_value().strip():
            raise ValueError("Cloudflare Workers AI credentials are not configured.")
        self.model = settings.cloudflare_workers_ai_model
        self._account_id = settings.cloudflare_workers_ai_account_id
        self._temperature = settings.llm_temperature
        self._max_output_tokens = settings.llm_max_output_tokens
        self._client = httpx.AsyncClient(
            base_url=self._BASE_URL,
            timeout=settings.llm_timeout_seconds,
            headers={"Authorization": f"Bearer {settings.cloudflare_workers_ai_api_token.get_secret_value()}"},
        )

    async def complete(self, system_prompt: str, user_prompt: str) -> LLMCompletion:
        response = await self._client.post(
            f"/accounts/{self._account_id}/ai/run/{self.model}",
            json={"messages": [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}],
                  "temperature": self._temperature, "max_tokens": self._max_output_tokens},
        )
        response.raise_for_status()
        payload = response.json().get("result") or {}
        text = payload.get("response") or payload.get("text") or payload.get("content") or ""
        if isinstance(text, list):
            text = "".join(str(part.get("text", part)) if isinstance(part, dict) else str(part) for part in text)
        if not str(text).strip():
            raise ValueError("Cloudflare returned no text.")
        return LLMCompletion(text=str(text), provider=self.provider_name, model=self.model)


class FallbackProvider:
    """Tries the primary provider once, and the fallback only if that fails.

    It is itself an ``LLMProvider``, so the AI and Reports modules stay unaware of it. ``complete_with_retry`` still wraps
    the pair: a request is only reported as failed once both providers have failed, on every attempt.
    """

    #: ``complete_with_retry`` gives each call this many times the normal timeout (primary, then fallback).
    timeout_multiplier = 2

    def __init__(self, primary: LLMProvider, fallback: LLMProvider, primary_timeout_seconds: float, *additional: LLMProvider) -> None:
        """Pair two providers.

        Args:
            primary: The provider tried first. Its name and model are what this provider reports as its own.
            fallback: The provider used when the primary raises or times out.
            primary_timeout_seconds: How long the primary gets before the fallback takes over.
        """
        self.provider_name = primary.provider_name
        self.model = primary.model
        self._primary = primary
        self._providers = (primary, fallback, *additional)
        self._fallback = fallback
        self._primary_timeout = primary_timeout_seconds

    async def complete(self, system_prompt: str, user_prompt: str) -> LLMCompletion:
        """Complete with the primary, or the fallback if the primary fails.

        Args:
            system_prompt: The grounding/role instructions.
            user_prompt: The evidence block + user query.

        Returns:
            The completion; ``provider``/``model`` on it name whichever provider actually answered.
        """
        last: Exception | None = None
        for index, provider in enumerate(self._providers):
            started = time.perf_counter()
            try:
                result = await asyncio.wait_for(provider.complete(system_prompt, user_prompt), timeout=self._primary_timeout)
                logger.info("LLM provider '%s' succeeded (%dms)", provider.provider_name, int((time.perf_counter() - started) * 1000))
                return result
            except Exception as exc:  # noqa: BLE001 -- classify only known HTTP input errors; all outages fail over
                last = exc
                status = getattr(getattr(exc, "response", None), "status_code", None)
                if status is not None and 400 <= status < 500 and status not in (401, 403, 408, 429):
                    raise
                category = "timeout" if isinstance(exc, (asyncio.TimeoutError, httpx.TimeoutException)) else (f"http_{status}" if status else "unavailable")
                next_name = self._providers[index + 1].provider_name if index + 1 < len(self._providers) else "none"
                logger.warning("LLM provider '%s' failed category=%s latency_ms=%d; falling back to '%s'", provider.provider_name, category, int((time.perf_counter() - started) * 1000), next_name)
        raise last or RuntimeError("No LLM provider is configured")


@lru_cache
def get_llm_provider() -> LLMProvider:
    """Return the process-wide cached LLM provider.

    Returns:
        A ready-to-use provider, per ``LLMSettings.llm_provider``, backed by Gemini as a fallback when
        ``GOOGLE_API_KEY`` is set.

    Raises:
        ValueError: If an unrecognized provider is configured, or the
            configured provider is missing required credentials.
    """
    settings = get_settings().llm
    if settings.llm_provider == "groq":
        primary: LLMProvider = GroqProvider(settings)
    elif settings.llm_provider == "ollama":
        primary = OllamaProvider(settings)
    else:
        raise ValueError(f"Unknown LLM provider: {settings.llm_provider!r}")
    fallbacks: list[LLMProvider] = []
    gemini_key = settings.gemini_api_key or settings.google_api_key
    if gemini_key and gemini_key.get_secret_value().strip():
        fallbacks.append(GeminiProvider(settings))
    if settings.cloudflare_workers_ai_account_id and settings.cloudflare_workers_ai_api_token and settings.cloudflare_workers_ai_api_token.get_secret_value().strip():
        fallbacks.append(CloudflareProvider(settings))
    if fallbacks:
        logger.info("LLM fallback chain enabled: %s", " -> ".join([primary.provider_name] + [p.provider_name for p in fallbacks]))
        return FallbackProvider(primary, fallbacks[0], settings.llm_timeout_seconds, *fallbacks[1:])
    return primary


async def complete_with_retry(provider: LLMProvider, system_prompt: str, user_prompt: str, settings: LLMSettings) -> LLMCompletion:
    """Call ``provider.complete`` with bounded retries and exponential backoff.

    Args:
        provider: The LLM provider to call.
        system_prompt: The grounding/role instructions.
        user_prompt: The evidence block + user query.
        settings: The active LLM settings (retry count/backoff/timeout).

    Returns:
        The completion, on the first successful attempt.

    Raises:
        app.ai.exceptions.LLMTimeoutError: If every attempt times out.
        app.ai.exceptions.LLMProviderError: If every attempt fails for any other reason.
    """
    from app.ai.exceptions import LLMProviderError, LLMTimeoutError

    call_timeout = settings.llm_timeout_seconds * getattr(provider, "timeout_multiplier", 1)
    last_exception: Exception | None = None
    for attempt in range(settings.llm_max_retries + 1):
        started = time.perf_counter()
        try:
            return await asyncio.wait_for(provider.complete(system_prompt, user_prompt), timeout=call_timeout)
        except asyncio.TimeoutError as exc:
            last_exception = exc
            logger.warning(
                "LLM call timed out (attempt %d/%d, %dms)",
                attempt + 1, settings.llm_max_retries + 1, int((time.perf_counter() - started) * 1000),
            )
        except Exception as exc:  # noqa: BLE001 -- any provider failure is retried the same way
            last_exception = exc
            logger.warning("LLM call failed (attempt %d/%d): %s", attempt + 1, settings.llm_max_retries + 1, exc)

        if attempt < settings.llm_max_retries:
            await asyncio.sleep(settings.llm_retry_backoff_seconds * (2**attempt))

    if isinstance(last_exception, asyncio.TimeoutError):
        raise LLMTimeoutError(f"LLM provider '{provider.provider_name}' timed out after {settings.llm_max_retries + 1} attempts.")
    raise LLMProviderError("All configured LLM providers failed. Please try again shortly.")
