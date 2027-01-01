"""Application configuration.

All runtime configuration is loaded from environment variables (and,
for local development, a `.env` file) via ``pydantic-settings``. Each
concern owns its own settings class so a misconfigured subsystem fails
validation with a message that points directly at it, instead of one
monolithic settings object.
"""
from __future__ import annotations

from functools import lru_cache
from typing import Literal, Optional
from urllib.parse import quote

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.db.dsn import PreparedDsn, prepare_asyncpg_dsn

_ENV_FILE = ".env"


def _split_csv(value: str) -> list[str]:
    """Split a comma-separated env value into a stripped, non-empty list."""
    return [item.strip() for item in value.split(",") if item.strip()]


class AppSettings(BaseSettings):
    """Application metadata, runtime flags, and web-layer configuration.

    ``cors_origins``/``allowed_hosts`` are kept as raw strings (not
    ``list[str]``) because pydantic-settings tries to JSON-decode
    list-typed env values before any validator runs, which rejects a
    plain comma-separated value like ``CORS_ORIGINS=http://localhost:3000``.
    Use the ``*_list`` properties to get the parsed list.
    """

    model_config = SettingsConfigDict(env_file=_ENV_FILE, extra="ignore", case_sensitive=False)

    app_name: str = "CodeSage"
    app_version: str = "0.1.0"
    environment: Literal["development", "staging", "production"] = "development"
    debug: bool = True
    backend_port: int = 8000
    api_v1_prefix: str = "/api/v1"
    cors_origins: str = "http://localhost:3000"
    allowed_hosts: str = "*"
    repository_storage_path: str = "data/repositories"
    # Which part of the app this process runs (ADR-028): "api" serves HTTP and
    # never indexes; "indexer" only runs the job-claim loop plus internal
    # endpoints; "all" is both in one process (local dev / single-container).
    role: Literal["api", "indexer", "all"] = "all"

    @property
    def cors_origins_list(self) -> list[str]:
        """Parsed, comma-separated CORS allow-list."""
        return _split_csv(self.cors_origins)

    @property
    def allowed_hosts_list(self) -> list[str]:
        """Parsed, comma-separated trusted-host allow-list."""
        return _split_csv(self.allowed_hosts)


class DatabaseSettings(BaseSettings):
    """PostgreSQL connection parameters.

    Two ways to configure it. Locally, the discrete ``POSTGRES_*`` fields. Hosted, one
    ``DATABASE_URL`` exactly as the provider shows it (Neon's string works unmodified);
    when set it wins. ``MIGRATION_DATABASE_URL`` optionally points migrations at a direct
    (non-pooled) endpoint, which is what DDL should use; it falls back to ``DATABASE_URL``.
    """

    model_config = SettingsConfigDict(env_file=_ENV_FILE, extra="ignore", case_sensitive=False)

    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_user: str = "codesage"
    postgres_password: SecretStr = SecretStr("codesage")
    postgres_db: str = "codesage"
    postgres_sslmode: Optional[str] = None  # discrete mode only; a URL carries its own ?sslmode=
    database_url: Optional[SecretStr] = None
    migration_database_url: Optional[SecretStr] = None
    # A Neon compute scales to zero after 5 idle minutes and drops connections; recycling below that
    # keeps the pool from handing out a connection the server has already closed.
    postgres_pool_size: int = 5
    postgres_max_overflow: int = 10
    postgres_pool_recycle_seconds: int = 240

    @field_validator("database_url", "migration_database_url", "postgres_sslmode", mode="before")
    @classmethod
    def _blank_means_unset(cls, value):
        """Treat ``KEY=`` as "not configured"."""
        if isinstance(value, str):
            return value.strip() or None
        return value

    def prepared(self, *, migration: bool = False) -> PreparedDsn:
        """The SQLAlchemy URL and driver arguments for this configuration.

        Args:
            migration: Use ``MIGRATION_DATABASE_URL`` (direct endpoint) when it is set.

        Raises:
            ValueError: If a configured URL is unusable. The message never contains the URL.
        """
        raw = (self.migration_database_url if migration and self.migration_database_url else self.database_url)
        if raw is not None:
            return prepare_asyncpg_dsn(raw.get_secret_value())
        built = (
            f"postgresql+asyncpg://{quote(self.postgres_user, safe='')}:"
            f"{quote(self.postgres_password.get_secret_value(), safe='')}@"
            f"{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )
        return prepare_asyncpg_dsn(built, sslmode=self.postgres_sslmode)

    @property
    def async_dsn(self) -> str:
        """The SQLAlchemy async URL (kept for callers that only need the string; ignores driver arguments)."""
        return self.prepared().url


class RedisSettings(BaseSettings):
    """Redis connection parameters."""

    model_config = SettingsConfigDict(env_file=_ENV_FILE, extra="ignore", case_sensitive=False)

    redis_host: str = "localhost"
    redis_port: int = 6379
    redis_db: int = 0
    redis_password: Optional[SecretStr] = None
    # Upstash (and most hosted Redis) is TLS-only. Certificates are verified against the system CAs,
    # or against ``redis_ssl_ca_certs`` for a private CA.
    redis_ssl: bool = False
    redis_ssl_ca_certs: Optional[str] = None

    @field_validator("redis_ssl_ca_certs", mode="before")
    @classmethod
    def _blank_ca_means_unset(cls, value):
        if isinstance(value, str):
            return value.strip() or None
        return value

    @field_validator("redis_host", mode="before")
    @classmethod
    def _trim_host(cls, value):
        """A pasted hostname often carries a trailing space/newline or wrapping quotes; those are never meant."""
        if isinstance(value, str):
            return value.strip().strip("\"'").strip()
        return value

    def host_problems(self) -> list[str]:
        """Describe, in words and without quoting the value, why ``redis_host`` is not a plain hostname."""
        host = self.redis_host
        reasons: list[str] = []
        if not host:
            return ["it is empty"]
        if "://" in host:
            reasons.append("it starts with a scheme such as rediss:// (remove it)")
        if "@" in host:
            reasons.append("it contains '@', so it looks like a full connection URL with a password in it")
        if ":" in host.replace("://", ""):
            reasons.append("it contains ':', so it looks like it has a port attached")
        if "/" in host.replace("://", ""):
            reasons.append("it contains '/'")
        if any(c.isspace() for c in host):
            reasons.append("it contains a space or line break")
        longest = max(len(label) for label in host.split("."))
        if longest > 63:
            reasons.append(
                f"it has a part {longest} characters long, but hostname parts are at most 63 "
                "(a token or a whole URL pasted here would look like this)"
            )
        if any(label == "" for label in host.split(".")):
            reasons.append("it has an empty part (a leading, trailing or doubled dot)")
        return reasons


class CelerySettings(BaseSettings):
    """Celery broker/backend/worker configuration (ADR-026).

    Reuses the existing Redis instance (``RedisSettings``) as both
    broker and result backend, per the project's "no unnecessary
    infrastructure" principle — but deliberately on its **own logical
    Redis DB index** (``celery_redis_db``, default ``1``), never
    ``RedisSettings.redis_db`` (default ``0``, used for the embedding/
    AI/retrieval/reports caches). Broker traffic and cache traffic are
    different workloads with different eviction/durability expectations
    (a lost cache entry is a cheap recompute; a lost broker message is a
    dropped indexing job) — a separate DB index keeps them from ever
    contending over Redis's single keyspace/eviction policy, at zero
    extra infrastructure cost (still one Redis process).
    """

    model_config = SettingsConfigDict(env_file=_ENV_FILE, extra="ignore", case_sensitive=False)

    celery_redis_db: int = 1
    # Caps concurrent indexing jobs across *independent repositories* —
    # the cross-repository bounded concurrency this pass is required to
    # provide. Passed to the worker as ``--concurrency`` at startup
    # (bare-metal command / Docker service), not read directly by the
    # app, but kept here as the single documented source of truth for
    # the default so both run paths agree with each other without
    # hand-copying a number in two places.
    celery_worker_concurrency: int = 4
    # A single indexing task runs the whole clone-already-done pipeline
    # (parse -> intelligence -> knowledge) sequentially, same as the
    # pre-Celery BackgroundTask did — "concurrency within a stage" (e.g.
    # parallel Tree-sitter parsing across files of the *same* repository)
    # is a separate, not-yet-made change (see ADR-026's Consequences);
    # this setting only bounds how many *whole-repository* tasks a given
    # worker process runs at once.
    celery_task_time_limit_seconds: int = 1800  # hard kill switch for a runaway task (30 min)
    celery_task_soft_time_limit_seconds: int = 1700
    celery_max_retries: int = 2
    celery_retry_backoff_seconds: int = 10
    # TTL for the Redis lock that enforces "only one indexing task per
    # repository at a time" across concurrent workers (not just within
    # one process) — see ADR-026. Set comfortably above
    # ``celery_task_time_limit_seconds`` so a legitimately long-running
    # task is never undercut by its own lock expiring.
    indexing_lock_ttl_seconds: int = 2400


class IndexingSettings(BaseSettings):
    """How indexing work is dispatched and executed (ADR-028).

    ``celery`` keeps the ADR-026 behaviour (local docker-compose). ``postgres``
    uses the ``indexing_jobs`` table as the queue — no broker — which is what
    the hosted free-tier deployment runs.
    """

    model_config = SettingsConfigDict(env_file=_ENV_FILE, extra="ignore", case_sensitive=False)

    indexing_backend: Literal["celery", "postgres"] = "celery"
    # Base URL of the indexer service (e.g. https://codesage-indexer.onrender.com), used by the
    # API role to wake it. Unused when both roles share a process.
    indexer_url: Optional[str] = None
    # A running job must renew its lease at least this often or another worker may take it over.
    indexing_lease_seconds: int = 120
    indexing_heartbeat_seconds: int = 30
    indexing_max_attempts: int = 3  # first try + 2 retries, matching celery_max_retries
    indexing_retry_backoff_seconds: int = 10
    # The wake call runs in the background. Live production testing (2026-11-29) found a sleeping free host's
    # cold boot (loading Tree-sitter/Celery/Qdrant client on a CPU-starved free instance) can take well over 90s --
    # every server-to-server wake was giving up and retrying before a single attempt finished booting the host,
    # which both failed to ever wake it and triggered Render's own throttling of the repeated incomplete attempts
    # (HTTP 429). A direct, uninterrupted browser request does not hit this cutoff and reliably woke the host in
    # the same incident. Raised so our own automatic wake gets the same fair chance a manual visit already proved
    # works -- this never adds latency to a normal (already-awake) request, which returns in milliseconds either way.
    indexer_wake_timeout_seconds: float = 240.0
    # API -> indexer keep-alive pings while a job is active are sent at most this often.
    indexer_ping_min_interval_seconds: int = 30

    @field_validator("indexer_url", mode="before")
    @classmethod
    def _blank_means_unset(cls, value):
        """Treat ``INDEXER_URL=`` as unset and drop a trailing slash."""
        if isinstance(value, str):
            return value.strip().rstrip("/") or None
        return value


class QdrantSettings(BaseSettings):
    """Qdrant connection parameters."""

    model_config = SettingsConfigDict(env_file=_ENV_FILE, extra="ignore", case_sensitive=False)

    qdrant_host: str = "localhost"
    qdrant_http_port: int = 6333
    qdrant_grpc_port: int = 6334
    # Qdrant Cloud: one HTTPS URL plus an API key. When ``qdrant_url`` is set it replaces host/ports.
    qdrant_url: Optional[str] = None
    qdrant_api_key: Optional[SecretStr] = None
    qdrant_timeout_seconds: float = 5.0  # a small free cluster answers slower than a local container

    @field_validator("qdrant_url", "qdrant_api_key", mode="before")
    @classmethod
    def _blank_means_unset(cls, value):
        """Treat ``KEY=`` as unset; trim whitespace and a trailing slash from the URL."""
        if isinstance(value, str):
            return value.strip().rstrip("/") or None
        return value

    @field_validator("qdrant_url")
    @classmethod
    def _url_needs_a_scheme(cls, value):
        if value is not None and not value.startswith(("http://", "https://")):
            raise ValueError("QDRANT_URL must start with http:// or https:// (copy it from the cluster page).")
        return value


class LLMSettings(BaseSettings):
    """LLM and embedding provider configuration.

    LLM fields (Groq primary, Ollama fallback — ADR-014) are
    configuration only: no LLM calls are made until the AI module is
    implemented. The embedding fields are consumed starting Sprint 3
    (Knowledge module).
    """

    model_config = SettingsConfigDict(env_file=_ENV_FILE, extra="ignore", case_sensitive=False)

    llm_provider: Literal["groq", "ollama"] = "groq"
    groq_api_key: Optional[SecretStr] = None
    groq_model: str = "openai/gpt-oss-120b"
    # Google Gemini, used only as a fallback when the primary provider fails (rate limit, outage, timeout). Setting the
    # key is what turns the fallback on; there is no separate switch.
    google_api_key: Optional[SecretStr] = None
    google_model: str = "gemini-2.5-flash"
    # Preferred Render names for the Gemini fallback. The google_* fields remain
    # as backwards-compatible aliases for existing local deployments/tests.
    gemini_api_key: Optional[SecretStr] = None
    gemini_model: str = "gemini-2.5-flash"
    google_thinking_budget: Optional[int] = 0  # None = do not send; 0 turns off Gemini 2.5 thinking so answers are not starved
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.1"

    # Provider-facing call tuning (Sprint 5) — stays here with
    # provider/model/credentials, not in AISettings, matching this
    # class's established scope (anything about *how a completion call
    # is made*, vs. AISettings' *pipeline behavior*).
    llm_temperature: float = 0.15  # low: grounded/factual answers, not a chatty "personality"
    llm_max_output_tokens: int = 1024
    llm_timeout_seconds: float = 20.0
    llm_max_retries: int = 2
    llm_retry_backoff_seconds: float = 1.0

    # Embedding provider is intentionally decoupled from the LLM
    # provider above — swapping to a hosted embedding API later only
    # means adding another branch in knowledge/embedding.py, never a
    # settings redesign.
    embedding_provider: Literal["fastembed", "cloudflare"] = "fastembed"
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_dimension: int = 384
    embedding_batch_size: int = 32
    # Cloudflare Workers AI (ADR-029): the same BGE-small weights hosted,
    # so a 512MB free host never has to load the ONNX model itself.
    cloudflare_account_id: Optional[str] = None
    cloudflare_api_token: Optional[SecretStr] = None
    # Separate credentials for the LLM fallback; the cloudflare_* fields above
    # remain reserved for the embedding integration.
    cloudflare_workers_ai_account_id: Optional[str] = None
    cloudflare_workers_ai_api_token: Optional[SecretStr] = None
    cloudflare_workers_ai_model: str = "@cf/meta/llama-3.2-3b-instruct"
    cloudflare_embedding_model: str = "@cf/baai/bge-small-en-v1.5"
    # Cloudflare defaults to mean pooling, but BGE models are trained for
    # CLS pooling (what the local ONNX model uses). Measured: "cls" gives
    # cosine 1.0000 against the local vectors, "mean" only 0.93-0.99.
    cloudflare_embedding_pooling: Literal["cls", "mean"] = "cls"
    cloudflare_embedding_batch_size: int = 100  # measured: the API accepts at least 1000 per call
    cloudflare_timeout_seconds: float = 30.0
    cloudflare_max_retries: int = 3
    cloudflare_retry_backoff_seconds: float = 1.0
    embedding_cache_ttl_seconds: int = 2_592_000  # 30 days — Redis is a pure perf cache, never the source of truth
    embedding_model_cache_dir: str = "data/embedding_cache"
    # How many files' chunks are pooled into one embed()/Qdrant-upsert
    # call during knowledge indexing (Sprint-N pipeline-optimization
    # pass). Larger batches amortize the fixed per-call overhead of the
    # embedding model and the Qdrant round-trip across many files instead
    # of paying it once per file; bounded so memory stays predictable on
    # the 16GB-RAM consumer-laptop target (ADR-012).
    knowledge_file_batch_size: int = 25

    @property
    def embedding_version(self) -> str:
        """A single string identifying the active embedding configuration.

        Baked into every persisted chunk row and every Redis cache key.
        Changing the provider, model, or dimension changes this string,
        which makes old chunks/cache entries naturally ineligible for
        reuse — the fast-path skip and cache lookups simply stop
        matching, forcing a full re-embed rather than silently mixing
        vectors from two different embedding spaces.

        Returns:
            ``"{provider}:{model}:{dimension}"``.
        """
        if self.embedding_provider == "cloudflare":
            # Pooling is part of the identity: switching it changes the vector space.
            return (
                f"cloudflare:{self.cloudflare_embedding_model}:{self.embedding_dimension}"
                f":{self.cloudflare_embedding_pooling}"
            )
        return f"{self.embedding_provider}:{self.embedding_model}:{self.embedding_dimension}"

    @field_validator(
        "cloudflare_account_id", "cloudflare_api_token",
        "cloudflare_workers_ai_account_id", "cloudflare_workers_ai_api_token",
        mode="before",
    )
    @classmethod
    def _blank_means_unset(cls, value):
        """Treat ``KEY=`` as "not configured" and trim stray whitespace (``KEY= value`` would corrupt the API URL)."""
        if isinstance(value, str):
            return value.strip() or None
        return value


class LoggingSettings(BaseSettings):
    """Logging behaviour: destinations, format, and rotation."""

    model_config = SettingsConfigDict(env_file=_ENV_FILE, extra="ignore", case_sensitive=False)

    log_level: Optional[str] = None
    log_format: Literal["json", "text"] = "json"
    log_to_console: bool = True
    log_to_file: bool = True
    log_dir: str = "logs"
    log_file_name: str = "codesage.log"
    log_max_bytes: int = 10_485_760
    log_backup_count: int = 5

    def resolved_level(self, environment: str, debug: bool) -> str:
        """Compute the effective log level.

        Args:
            environment: The active ``AppSettings.environment`` value.
            debug: The active ``AppSettings.debug`` flag.

        Returns:
            An explicit ``LOG_LEVEL`` override if one is set; otherwise
            ``DEBUG`` for local/development runs and ``INFO`` everywhere else.
        """
        if self.log_level:
            return self.log_level.upper()
        return "DEBUG" if debug or environment == "development" else "INFO"


class RetrievalSettings(BaseSettings):
    """Hybrid retrieval tuning (Sprint 4): fusion weights, limits, and cache behavior.

    Weights are configuration, not hard-coded constants, so ranking can
    be tuned (or A/B compared) without a code change. They are not
    required to sum to 1 — they're relative weights in one linear
    fusion formula, not a probability distribution.
    """

    model_config = SettingsConfigDict(env_file=_ENV_FILE, extra="ignore", case_sensitive=False)

    default_top_k: int = 10
    max_top_k: int = 50

    # Per-source candidate caps, applied before fusion — the single
    # biggest lever for "large repository safety" (§11): no source can
    # ever return an unbounded result set, regardless of repository size.
    semantic_candidate_limit: int = 25
    # Cosine similarity from bge-small-en-v1.5 empirically sits ~0.55-0.8
    # for genuinely relevant text and ~0.3-0.5 for unrelated text —
    # vector search always returns its K nearest neighbors regardless of
    # whether any of them are actually relevant, so a floor is required
    # to let "no relevant result" be a real possible outcome rather than
    # always returning the least-bad nearest neighbors.
    semantic_min_score: float = 0.5
    lexical_candidate_limit: int = 25
    lexical_tokens_per_query: int = 6
    structural_max_seeds: int = 10
    structural_max_related_per_seed: int = 5

    # Fusion weights (§4/§6) — deliberately simple, explainable, linear.
    weight_semantic: float = 0.50
    weight_lexical: float = 0.35
    weight_structural: float = 0.15
    entry_point_boost: float = 0.05
    dependency_hotspot_boost: float = 0.05

    lexical_min_similarity: float = 0.2  # pg_trgm similarity() floor

    # Cross-encoder reranking (pre-Sprint-5 hardening pass). Scores the
    # fusion stage's top candidates against the query's actual text
    # relevance (fusion only ever sees cosine/trigram/relationship-type
    # scores, never "does this text actually answer the question").
    # Measured (see docs/SPRINT_LOG.md's hardening section): a real
    # +4.8% MRR improvement, but at 20-30x the query latency (cross-
    # encoder cost scales ~quadratically with sequence length, and code
    # chunks run up to ~3,500 chars) — and Recall@K was already 1.0
    # without it once the test-intent boost (below) was added. Disabled
    # by default: this specific cost/benefit doesn't clear "latency is
    # a first-class design constraint." Left fully implemented and
    # config-toggleable (and overridable per-request via the API's
    # ``rerank`` query param) for deliberate future opt-in — e.g. a
    # slower "deep research" mode is a reasonable place to spend this.
    reranking_enabled: bool = False
    reranking_model: str = "Xenova/ms-marco-MiniLM-L-6-v2"
    reranking_candidate_pool: int = 10
    reranking_max_chars: int = 800

    # A query containing a testing-intent word (test/tests/testing/spec)
    # boosts candidates whose file matches a generic test-file naming
    # convention — a deterministic, repository-agnostic signal (not
    # tuned to any specific repository's content), addressing the one
    # documented Sprint 4 evaluation gap without overfitting to it.
    test_intent_boost: float = 0.12

    # ADR-044: a flat down-weight for files matching a known
    # non-informative tooling/CI convention (CI workflow definitions,
    # pre-commit configs, dependency lockfiles — see
    # ``_looks_like_boilerplate_path``). Live-reproduced on
    # ``pallets/flask``, "What does this repository do?": raw fusion
    # ranked ``.github/workflows/publish.yaml`` (rank 3) and
    # ``.pre-commit-config.yaml`` (rank 4) above ``README.md`` (rank
    # 7) — 0.15 was the smallest value that, in that same live
    # measurement, pushed every matched boilerplate file below every
    # non-matched candidate in the returned top-10 without needing to
    # also touch the (untouched) semantic/lexical weights.
    boilerplate_penalty: float = 0.15

    cache_ttl_seconds: int = 300
    cache_enabled: bool = True


class AISettings(BaseSettings):
    """AI Engine pipeline behavior (Sprint 5) — deliberately separate from ``LLMSettings``.

    ``LLMSettings`` owns "how a completion call is made" (provider,
    model, credentials, temperature, timeout). This class owns "how the
    pipeline around that call behaves" (evidence budget, verification
    retries, total latency ceiling, answer caching) — the same split
    ``RetrievalSettings`` already draws from ``QdrantSettings``/
    ``RedisSettings``.
    """

    model_config = SettingsConfigDict(env_file=_ENV_FILE, extra="ignore", case_sensitive=False)

    # Evidence Selection / Context Construction bounds (§4/§5) — "the
    # smallest sufficient set of evidence", never "as much as possible".
    max_evidence_items: int = 8
    # ADR-037: raised 2 -> 3. Live-confirmed (docs/ASKAI_ACCURACY_IMPROVEMENTS.md §6.1
    # / ADR-037) that a per-file cap of 2 drops the answer-bearing chunk for files with
    # no top-level symbols (uniform fallback-chunked windows, e.g. cors's lib/index.js),
    # because ADR-035's line-span-informativeness heuristic cannot distinguish between
    # equally-sized candidates. A systematic cap=2-vs-3 comparison across all 56
    # benchmark questions found 28 cases where the 3rd slot changes selection and, of
    # those, 11 cases where it also bumps a candidate out of the global
    # ``max_evidence_items`` top-8; manual inspection of every bumped-out candidate in
    # this run found each one to be boilerplate/off-topic (never the chunk a question's
    # ground truth depended on), i.e. no observed regression.
    max_evidence_per_file: int = 3
    max_context_chars: int = 12_000

    # Verification retry loop (§8/§19) — must have a strict ceiling.
    max_verification_retries: int = 1
    min_evidence_relevance: float = 0.15  # below this, short-circuit to INSUFFICIENT_EVIDENCE before any LLM call

    # Whole-pipeline latency ceiling (§11) — independent of the
    # provider-level timeout in LLMSettings, which bounds one call;
    # this bounds the entire graph, including a verification retry.
    total_timeout_seconds: float = 45.0

    # Answer cache (§12) — a separate Redis key space/TTL from
    # Retrieval's own cache (app/retrieval/cache.py); never conflated.
    answer_cache_enabled: bool = True
    answer_cache_ttl_seconds: int = 1800  # 30 minutes — an LLM answer is more expensive to recompute than a retrieval


class ReportSettings(BaseSettings):
    """Repository Intelligence Reports pipeline behavior (Sprint 6).

    Same split rationale as ``AISettings`` vs. ``LLMSettings``: this
    class owns "how the report pipeline behaves" (whether AI synthesis
    runs at all, report cache lifetime) — the LLM call itself, when
    made, still goes through ``LLMSettings``/``app.ai.llm.provider``
    unchanged (spec §9: reuse the AI Engine, never a second LLM framework).
    """

    model_config = SettingsConfigDict(env_file=_ENV_FILE, extra="ignore", case_sensitive=False)

    # A whole-repository kill switch for the optional AI-narrative pass
    # (spec §9: "do not make every report require an LLM call if
    # deterministic generation is sufficient" — ``dependency_risk`` and
    # ``health`` never request AI narrative regardless of this flag;
    # this only gates the three report types that do).
    ai_synthesis_enabled: bool = True

    # Report cache (§13) — its own Redis key space/TTL, distinct from
    # both Retrieval's and the AI Engine's caches.
    cache_enabled: bool = True
    cache_ttl_seconds: int = 3600  # 1 hour — a full report is more expensive to recompute than a single AI answer


class IngestionSettings(BaseSettings):
    """File-walk/noise-filtering configuration for the Ingestion module's scanner.

    Kept separate from ``AppSettings`` because these knobs are specific
    to one concern (what the scanner excludes and why) and are tuned
    independently of general app/web settings.
    """

    model_config = SettingsConfigDict(env_file=_ENV_FILE, extra="ignore", case_sensitive=False)

    # Hard limit for one `git clone`; git is killed when it passes (a stalled download would otherwise hang the indexer).
    clone_timeout_seconds: int = 600

    # Extra directory names to prune, beyond the built-in language/VCS/
    # tooling defaults in ``ingestion/utils.py`` (comma-separated).
    ingestion_extra_ignored_dirs: str = ""
    # Extra exact filenames to exclude (comma-separated) — for
    # project-specific generated files not already covered by the
    # built-in lockfile/minified-bundle list.
    ingestion_extra_ignored_filenames: str = ""
    # Extra filename suffixes to exclude (comma-separated, e.g. ".min.js").
    ingestion_extra_ignored_suffixes: str = ""
    # A cloned repository's own ``.gitignore`` is a strong, repo-specific
    # noise signal (its maintainers already decided what doesn't belong
    # in version control) — respected by default, but can be disabled
    # for repositories with unusual/overly broad ignore rules.
    ingestion_respect_gitignore: bool = True
    # Files larger than this are excluded from the scan entirely (never
    # even recorded as a ``File`` row) — catches large binaries/data
    # files/generated artifacts that aren't on any named-pattern list.
    # Separate from (and larger than) Knowledge's embedding-specific cap,
    # since a large file can still be worth recording as metadata.
    ingestion_max_file_size_bytes: int = 5_000_000

    @property
    def extra_ignored_dirs_list(self) -> list[str]:
        """Parsed, comma-separated extra ignored-directory names."""
        return _split_csv(self.ingestion_extra_ignored_dirs)

    @property
    def extra_ignored_filenames_list(self) -> list[str]:
        """Parsed, comma-separated extra ignored-filename list."""
        return _split_csv(self.ingestion_extra_ignored_filenames)

    @property
    def extra_ignored_suffixes_list(self) -> list[str]:
        """Parsed, comma-separated extra ignored-suffix list."""
        return _split_csv(self.ingestion_extra_ignored_suffixes)


_DEV_JWT_SECRET = "dev-only-insecure-jwt-secret-change-before-deploying"
_MIN_JWT_SECRET_LENGTH = 32


class AuthSettings(BaseSettings):
    """Authentication, guest access, and abuse-control configuration (ADR-027).

    Quota/limit fields are settings, not constants, so they can be tuned
    per environment without a code change. Integration credentials
    (Turnstile, GitHub OAuth) are optional so local development works
    without them; ``Settings.production_problems`` refuses to start a
    production process that is missing any of them.
    """

    model_config = SettingsConfigDict(env_file=_ENV_FILE, extra="ignore", case_sensitive=False)

    jwt_secret: SecretStr = SecretStr(_DEV_JWT_SECRET)
    jwt_issuer: str = "codesage"
    access_token_ttl_minutes: int = 15
    refresh_token_ttl_guest_days: int = 3
    refresh_token_ttl_user_days: int = 30
    # A refresh token presented again within this window of its own
    # rotation is treated as a benign double-submit (e.g. two browser
    # tabs), not theft: rejected, but the token family is NOT revoked.
    refresh_reuse_grace_seconds: int = 10
    guest_ttl_hours: int = 72

    turnstile_secret_key: Optional[SecretStr] = None
    github_client_id: Optional[str] = None
    github_client_secret: Optional[SecretStr] = None
    # The frontend callback URL registered on the GitHub OAuth app; sent
    # again at code-exchange time, where GitHub requires it to match.
    github_redirect_uri: Optional[str] = None
    oauth_state_ttl_seconds: int = 600
    admin_github_logins: str = ""
    # Shared secret for server-to-server endpoints (guest cleanup).
    internal_api_token: Optional[SecretStr] = None
    # How many trusted reverse proxies sit in front of the app. 0 ignores
    # X-Forwarded-For entirely (it is attacker-controlled otherwise); N
    # takes the Nth entry from the END of the header, i.e. the address the
    # outermost trusted proxy recorded. Must be tuned per host at deploy time.
    trusted_proxy_hops: int = 0

    guest_max_repositories: int = 1
    user_max_repositories: int = 5
    guest_daily_questions: int = 15
    user_daily_questions: int = 100
    guest_daily_repository_attempts: int = 3
    guest_creations_per_ip_per_day: int = 5
    guest_global_daily_index_cap: int = 30
    guest_max_repository_files: int = 1500
    guest_max_repository_mb: int = 40

    @field_validator(
        "turnstile_secret_key",
        "github_client_id",
        "github_client_secret",
        "github_redirect_uri",
        "internal_api_token",
        mode="before",
    )
    @classmethod
    def _blank_means_unset(cls, value):
        """Treat ``KEY=`` in a copied ``.env.example`` as "not configured", not as an empty secret."""
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("jwt_secret", mode="before")
    @classmethod
    def _blank_jwt_secret_uses_dev_default(cls, value):
        """A blank ``JWT_SECRET=`` falls back to the dev default (which production refuses to start with)."""
        if isinstance(value, str) and not value.strip():
            return _DEV_JWT_SECRET
        return value

    @property
    def admin_github_logins_list(self) -> list[str]:
        """Parsed, lower-cased admin GitHub logins."""
        return [login.lower() for login in _split_csv(self.admin_github_logins)]

    @property
    def github_oauth_configured(self) -> bool:
        """Whether every GitHub OAuth credential needed for the login flow is present."""
        return bool(self.github_client_id and self.github_client_secret and self.github_redirect_uri)


class Settings:
    """Aggregates every settings group behind a single access point."""

    def __init__(self) -> None:
        self.app = AppSettings()
        self.database = DatabaseSettings()
        self.redis = RedisSettings()
        self.qdrant = QdrantSettings()
        self.llm = LLMSettings()
        self.logging = LoggingSettings()
        self.retrieval = RetrievalSettings()
        self.ai = AISettings()
        self.reports = ReportSettings()
        self.ingestion = IngestionSettings()
        self.celery = CelerySettings()
        self.indexing = IndexingSettings()
        self.auth = AuthSettings()

    def _hosting_problems(self) -> list[str]:
        """Checks that only matter once the app is reachable from the internet."""
        import importlib.util

        problems: list[str] = []
        if "*" in self.app.allowed_hosts_list:
            problems.append("ALLOWED_HOSTS must list your real hostnames, not '*' (e.g. 'myapi.onrender.com').")
        reasons = self.redis.host_problems()
        if reasons:
            # The value itself is never printed: a misplaced value is often the password/token.
            problems.append(
                "REDIS_HOST must be just a hostname such as 'something.upstash.io' (put the token in REDIS_PASSWORD and "
                "the port in REDIS_PORT). Yours is wrong because: " + "; ".join(reasons) + "."
            )
        try:
            self.database.prepared()
        except ValueError as exc:
            problems.append(f"Database configuration: {exc}")
        else:
            if self.database.database_url is None and self.database.postgres_password.get_secret_value() == "codesage":
                problems.append("Set DATABASE_URL (or a real POSTGRES_PASSWORD): the default database password is public.")
        if self.llm.embedding_provider == "fastembed" and importlib.util.find_spec("fastembed") is None:
            problems.append("EMBEDDING_PROVIDER=fastembed but fastembed is not installed (use EMBEDDING_PROVIDER=cloudflare).")
        return problems

    def production_problems(self) -> list[str]:
        """List security-relevant misconfigurations that must block a non-development start.

        Applies to ``staging`` as well as ``production``: a staging server
        is still reachable from the internet, so it must not run with the
        publicly known development JWT secret or without bot protection.

        Returns:
            Human-readable problems; empty in development or when the
            configuration is sound.
        """
        if self.app.environment == "development":
            return []
        problems: list[str] = []
        # Sign-in, bot protection and CORS only exist where users connect: the indexer serves no browsers.
        if self.app.role in ("api", "all"):
            secret = self.auth.jwt_secret.get_secret_value()
            if secret == _DEV_JWT_SECRET or len(secret) < _MIN_JWT_SECRET_LENGTH:
                problems.append(f"JWT_SECRET must be set to a random value of at least {_MIN_JWT_SECRET_LENGTH} characters.")
            if self.auth.turnstile_secret_key is None:
                problems.append("TURNSTILE_SECRET_KEY is required (guest creation must be bot-protected).")
            if not self.auth.github_oauth_configured:
                problems.append("GITHUB_CLIENT_ID, GITHUB_CLIENT_SECRET and GITHUB_REDIRECT_URI are required.")
            if "*" in self.app.cors_origins_list:
                problems.append("CORS_ORIGINS must list your real frontend origin(s), not '*' (credentials are allowed).")
        if self.auth.internal_api_token is None:
            problems.append("INTERNAL_API_TOKEN is required (it guards the internal wake/cleanup endpoints; API and indexer must share it).")
        if self.app.debug:
            problems.append("DEBUG must be false in production.")
        if self.indexing.indexing_backend == "postgres" and self.app.role == "api" and not self.indexing.indexer_url:
            problems.append("INDEXER_URL is required for ROLE=api with INDEXING_BACKEND=postgres (the API must be able to wake the indexer).")
        if self.app.role == "indexer" and self.indexing.indexing_backend != "postgres":
            problems.append("ROLE=indexer requires INDEXING_BACKEND=postgres.")
        problems.extend(self._hosting_problems())
        if self.llm.embedding_provider == "cloudflare" and (
            not self.llm.cloudflare_account_id or self.llm.cloudflare_api_token is None
        ):
            problems.append("CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN are required when EMBEDDING_PROVIDER=cloudflare.")
        return problems


@lru_cache
def get_settings() -> Settings:
    """Return the process-wide cached :class:`Settings` instance.

    Returns:
        The lazily constructed, cached application settings.
    """
    return Settings()
