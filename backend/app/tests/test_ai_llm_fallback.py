"""Tests for the Gemini fallback behind the primary LLM provider."""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest
from pydantic import SecretStr

from app.ai.exceptions import LLMProviderError, LLMTimeoutError
from app.ai.llm import provider as provider_module
from app.ai.llm.provider import CloudflareProvider, FallbackProvider, GoogleProvider, GroqProvider, LLMCompletion, complete_with_retry
from app.core.config import Settings

KEY = "AIza-test-key-123"


def llm_settings(**overrides):
    settings = Settings().llm
    settings.cloudflare_workers_ai_account_id = None
    settings.cloudflare_workers_ai_api_token = None
    settings.google_api_key = SecretStr(KEY)
    for name, value in overrides.items():
        setattr(settings, name, value)
    return settings


def gemini(handler, **overrides) -> GoogleProvider:
    """A GoogleProvider whose HTTP calls are answered by `handler` instead of the network."""
    provider = GoogleProvider(llm_settings(**overrides))
    provider._client = httpx.AsyncClient(
        base_url=GoogleProvider._BASE_URL, transport=httpx.MockTransport(handler), headers={"x-goog-api-key": KEY}
    )
    return provider


def reply(text="grounded answer", **extra):
    body = {
        "candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": "STOP"}],
        "usageMetadata": {"promptTokenCount": 11, "candidatesTokenCount": 7},
        **extra,
    }
    return httpx.Response(200, json=body)


class TestGoogleProvider:
    async def test_sends_the_prompt_in_geminis_shape_and_parses_the_answer(self) -> None:
        seen = {}

        def handler(request: httpx.Request) -> httpx.Response:
            seen["url"] = str(request.url)
            seen["key_header"] = request.headers.get("x-goog-api-key")
            seen["body"] = json.loads(request.content)
            return reply()

        result = await gemini(handler, google_model="gemini-test").complete("be precise", "what is X?")

        assert result == LLMCompletion(text="grounded answer", provider="google", model="gemini-test", prompt_tokens=11, completion_tokens=7)
        assert seen["url"].endswith("/v1beta/models/gemini-test:generateContent")
        assert seen["key_header"] == KEY
        assert KEY not in seen["url"], "the key must never be part of the URL (it would leak into logs and error messages)"
        assert seen["body"]["systemInstruction"]["parts"][0]["text"] == "be precise"
        assert seen["body"]["contents"] == [{"role": "user", "parts": [{"text": "what is X?"}]}]
        assert seen["body"]["generationConfig"]["thinkingConfig"] == {"thinkingBudget": 0}

    async def test_leaves_thinking_alone_when_the_budget_is_unset(self) -> None:
        seen = {}

        def handler(request: httpx.Request) -> httpx.Response:
            seen["config"] = json.loads(request.content)["generationConfig"]
            return reply()

        await gemini(handler, google_thinking_budget=None).complete("s", "u")
        assert "thinkingConfig" not in seen["config"]

    async def test_ignores_hidden_thought_parts(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            parts = [{"text": "internal reasoning", "thought": True}, {"text": "the answer"}]
            return httpx.Response(200, json={"candidates": [{"content": {"parts": parts}}]})

        assert (await gemini(handler).complete("s", "u")).text == "the answer"

    @pytest.mark.parametrize(
        "body",
        [
            {"candidates": [{"content": {"parts": []}, "finishReason": "MAX_TOKENS"}]},
            {"candidates": [{"finishReason": "SAFETY"}]},
            {"promptFeedback": {"blockReason": "OTHER"}},
        ],
    )
    async def test_an_empty_answer_is_a_failure_not_a_blank_reply(self, body) -> None:
        with pytest.raises(ValueError, match="no text"):
            await gemini(lambda request: httpx.Response(200, json=body)).complete("s", "u")

    async def test_http_errors_propagate_so_the_caller_can_react(self) -> None:
        with pytest.raises(httpx.HTTPStatusError):
            await gemini(lambda request: httpx.Response(429, json={"error": {"message": "quota"}})).complete("s", "u")

    def test_requires_a_key(self) -> None:
        with pytest.raises(ValueError, match="GOOGLE_API_KEY"):
            GoogleProvider(llm_settings(google_api_key=None))


class TestCloudflareProvider:
    async def test_uses_workers_ai_credentials_without_touching_embedding_credentials(self) -> None:
        settings = llm_settings(
            cloudflare_account_id="embedding-account",
            cloudflare_api_token=SecretStr("embedding-token"),
            cloudflare_workers_ai_account_id="workers-account",
            cloudflare_workers_ai_api_token=SecretStr("workers-token"),
            cloudflare_workers_ai_model="@cf/test/model",
        )
        provider = CloudflareProvider(settings)
        seen = {}

        def handler(request: httpx.Request) -> httpx.Response:
            seen["url"] = str(request.url)
            seen["auth"] = request.headers["authorization"]
            return httpx.Response(200, json={"result": {"response": "ok"}})

        provider._client = httpx.AsyncClient(
            base_url=CloudflareProvider._BASE_URL,
            transport=httpx.MockTransport(handler),
            headers={"Authorization": "Bearer workers-token"},
        )
        result = await provider.complete("system", "user")
        assert result.provider == "cloudflare"
        assert "workers-account" in seen["url"] and "@cf/test/model" in seen["url"]
        assert seen["auth"] == "Bearer workers-token"


class _Stub:
    def __init__(self, name, *, text="ok", error=None, delay=0.0) -> None:
        self.provider_name = name
        self.model = f"{name}-model"
        self.calls = 0
        self._text, self._error, self._delay = text, error, delay

    async def complete(self, system_prompt: str, user_prompt: str) -> LLMCompletion:
        self.calls += 1
        if self._delay:
            await asyncio.sleep(self._delay)
        if self._error:
            raise self._error
        return LLMCompletion(text=self._text, provider=self.provider_name, model=self.model)


class TestFallbackProvider:
    async def test_three_provider_order_and_short_circuit(self) -> None:
        groq = _Stub("groq", error=httpx.HTTPStatusError("429", request=httpx.Request("POST", "https://x"), response=httpx.Response(429)))
        gemini = _Stub("google", error=httpx.HTTPStatusError("429", request=httpx.Request("POST", "https://x"), response=httpx.Response(429)))
        cloudflare = _Stub("cloudflare", text="from cloudflare")
        result = await FallbackProvider(groq, gemini, 1, cloudflare).complete("s", "u")
        assert result.provider == "cloudflare"
        assert (groq.calls, gemini.calls, cloudflare.calls) == (1, 1, 1)

    async def test_success_does_not_call_later_providers(self) -> None:
        groq, gemini, cloudflare = _Stub("groq", text="from groq"), _Stub("google"), _Stub("cloudflare")
        result = await FallbackProvider(groq, gemini, 1, cloudflare).complete("s", "u")
        assert result.provider == "groq"
        assert (gemini.calls, cloudflare.calls) == (0, 0)

    async def test_normal_bad_request_does_not_fallback(self) -> None:
        bad = httpx.HTTPStatusError("bad request", request=httpx.Request("POST", "https://x"), response=httpx.Response(400))
        groq, gemini = _Stub("groq", error=bad), _Stub("google")
        with pytest.raises(httpx.HTTPStatusError):
            await FallbackProvider(groq, gemini, 1).complete("s", "u")
        assert gemini.calls == 0

    async def test_uses_only_the_primary_while_it_works(self) -> None:
        primary, fallback = _Stub("groq", text="from groq"), _Stub("google")
        result = await FallbackProvider(primary, fallback, 5).complete("s", "u")
        assert (result.text, result.provider) == ("from groq", "groq")
        assert fallback.calls == 0

    async def test_hands_over_when_the_primary_fails_and_names_who_answered(self, caplog) -> None:
        primary = _Stub("groq", error=RuntimeError("429 rate limit"))
        fallback = _Stub("google", text="from gemini")
        with caplog.at_level("WARNING", logger="codesage.ai.llm.provider"):
            result = await FallbackProvider(primary, fallback, 5).complete("s", "u")
        assert (result.text, result.provider, result.model) == ("from gemini", "google", "google-model")
        assert "falling back to 'google'" in caplog.text

    async def test_hands_over_when_the_primary_is_too_slow(self) -> None:
        primary, fallback = _Stub("groq", delay=5), _Stub("google", text="from gemini")
        result = await FallbackProvider(primary, fallback, 0.05).complete("s", "u")
        assert result.provider == "google"

    async def test_reports_the_primarys_identity_as_its_own(self) -> None:
        pair = FallbackProvider(_Stub("groq"), _Stub("google"), 5)
        assert (pair.provider_name, pair.model) == ("groq", "groq-model")

    async def test_fails_only_when_both_fail(self) -> None:
        settings = llm_settings(llm_max_retries=1, llm_retry_backoff_seconds=0.0)
        primary, fallback = _Stub("groq", error=RuntimeError("down")), _Stub("google", error=RuntimeError("also down"))
        with pytest.raises(LLMProviderError, match="All configured LLM providers failed"):
            await complete_with_retry(FallbackProvider(primary, fallback, 5), "s", "u", settings)
        assert (primary.calls, fallback.calls) == (2, 2)

    async def test_a_slow_primary_still_leaves_the_fallback_time_to_answer(self) -> None:
        # The retry wrapper's timeout covers primary + fallback; a plain provider keeps the single timeout.
        settings = llm_settings(llm_timeout_seconds=0.4, llm_max_retries=0)
        pair = FallbackProvider(_Stub("groq", delay=5), _Stub("google", text="late but fine"), 0.2)
        assert (await complete_with_retry(pair, "s", "u", settings)).text == "late but fine"
        with pytest.raises(LLMTimeoutError):
            await complete_with_retry(_Stub("groq", delay=5), "s", "u", settings)


class TestFactory:
    @pytest.fixture(autouse=True)
    def _fresh_cache(self):
        provider_module.get_llm_provider.cache_clear()
        yield
        provider_module.get_llm_provider.cache_clear()

    def _use(self, monkeypatch, **overrides):
        settings = llm_settings(groq_api_key=SecretStr("gsk-test"), **overrides)
        monkeypatch.setattr(provider_module, "get_settings", lambda: SimpleNamespace(llm=settings))

    def test_a_google_key_turns_the_fallback_on(self, monkeypatch) -> None:
        self._use(monkeypatch)
        built = provider_module.get_llm_provider()
        assert isinstance(built, FallbackProvider)
        assert built.provider_name == "groq"

    def test_without_a_google_key_the_primary_is_used_as_before(self, monkeypatch) -> None:
        self._use(monkeypatch, google_api_key=None)
        assert isinstance(provider_module.get_llm_provider(), GroqProvider)

    def test_an_empty_google_key_counts_as_not_set(self, monkeypatch) -> None:
        # Render creates a `sync: false` variable as an empty string if it is left blank.
        self._use(monkeypatch, google_api_key=SecretStr(""))
        assert isinstance(provider_module.get_llm_provider(), GroqProvider)
