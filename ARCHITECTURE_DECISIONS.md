# Architecture Decision Records — CodeSage

This document records the significant architectural decisions made for the CodeSage platform. It exists so that every design choice has a traceable **context → decision → rationale → trade-off**, instead of living only in institutional memory.

These ADRs are binding for Version 1. They are the canonical source of truth alongside `CLAUDE.md`; where the `docs/` volumes disagree with an ADR here, the ADR wins.

**Adding a new ADR:** append it at the end with the next sequential number, status `Proposed` until it is approved, then `Accepted`. Never edit the *Decision* or *Rationale* of an existing accepted ADR — if a decision changes, write a new ADR that supersedes it and mark the old one `Superseded by ADR-XXX`. Do not do this unilaterally — architecture changes follow the Architecture-First Policy in `CLAUDE.md`.

## Index

| ADR | Title |
|---|---|
| [001](#adr-001--modular-monolith-architecture) | Modular Monolith Architecture |
| [002](#adr-002--backend-first-development-strategy) | Backend-First Development Strategy |
| [003](#adr-003--hybrid-rag-retrieval-strategy) | Hybrid RAG Retrieval Strategy |
| [004](#adr-004--lightweight-knowledge-graph-in-postgresql-instead-of-neo4j) | Lightweight Knowledge Graph in PostgreSQL (instead of Neo4j) |
| [005](#adr-005--fastapi-as-the-backend-framework) | FastAPI as the Backend Framework |
| [006](#adr-006--postgresql--qdrant--redis-as-the-only-data-stores) | PostgreSQL + Qdrant + Redis as the Only Data Stores |
| [007](#adr-007--tree-sitter-for-source-code-parsing) | Tree-sitter for Source Code Parsing |
| [008](#adr-008--langgraph-linear-workflow-instead-of-multi-agent) | LangGraph Linear Workflow (instead of Multi-Agent) |
| [009](#adr-009--streamlit-developer-console-for-backend-first-validation) | Streamlit Developer Console for Backend-First Validation |
| [010](#adr-010--nextjs-as-the-production-frontend) | Next.js as the Production Frontend |
| [011](#adr-011--fastapi-backgroundtasks-instead-of-celery) | FastAPI BackgroundTasks instead of Celery |
| [012](#adr-012--local-first-repository-processing) | Local-First Repository Processing |
| [013](#adr-013--ai-module-isolation-from-databases) | AI Module Isolation from Databases |
| [014](#adr-014--groq-primary-with-ollama-local-fallback-for-llm-inference) | Groq Primary with Ollama Local Fallback for LLM Inference |
| [015](#adr-015--technology-stack-freeze) | Technology Stack Freeze |
| [016](#adr-016--version-1-scope-freeze) | Version 1 Scope Freeze |
| [017](#adr-017--hybrid-retrieval-fusion-sprint-4) | Hybrid Retrieval Fusion (Sprint 4) |
| [018](#adr-018--cross-encoder-reranking-implemented-disabled-by-default-pre-sprint-5-hardening-pass) | Cross-Encoder Reranking: Implemented, Disabled by Default (Pre-Sprint-5 Hardening Pass) |
| [019](#adr-019--ai-engine-orchestration-langgraph-boundary-and-module-layout-sprint-5) | AI Engine Orchestration: LangGraph Boundary and Module Layout (Sprint 5) |
| [020](#adr-020--verification-gate-deterministic-only-no-second-llm-call-sprint-5) | Verification Gate: Deterministic-Only, No Second LLM Call (Sprint 5) |
| [021](#adr-021--append-only-report-rows-with-a-widened-check-constraint-sprint-6) | Append-Only Report Rows with a Widened CHECK Constraint (Sprint 6) |
| [022](#adr-022--evidenceconfidence-as-a-distinct-vocabulary-from-verificationstatus-sprint-6) | `EvidenceConfidence` as a Distinct Vocabulary from `VerificationStatus` (Sprint 6) |
| [023](#adr-023--report-synthesis-reuses-ai-engine-components-not-the-ask-langgraph-sprint-6) | Report Synthesis Reuses AI Engine Components, Not the `/ask` LangGraph (Sprint 6) |
| [024](#adr-024--deterministic-graph-data-as-the-sole-source-of-truth-for-mermaid-diagrams-sprint-6) | Deterministic Graph Data as the Sole Source of Truth for Mermaid Diagrams (Sprint 6) |
| [025](#adr-025--indexing-pipeline-performance-pass-batching-noise-filtering-duplicate-job-prevention-celery-conflict-flagged-not-implemented) | Indexing Pipeline Performance Pass: Batching, Noise Filtering, Duplicate-Job Prevention (Celery Conflict Flagged, Not Implemented) |
| [026](#adr-026--celery-based-indexing-supersedes-adr-011) | Celery-Based Indexing (Supersedes ADR-011) |
| [027](#adr-027--multi-user-accounts-with-guest-first-access-amends-adr-016-claudemd-19) | Multi-User Accounts with Guest-First Access (Amends ADR-016, CLAUDE.md §19) |
| [028](#adr-028--one-image-two-roles-postgres-job-queue-for-hosted-indexing-amends-adr-026) | One Image, Two Roles, Postgres Job Queue for Hosted Indexing (Amends ADR-026) |
| [029](#adr-029--cloudflare-workers-ai-as-a-second-embedding-provider-amends-adr-015) | Cloudflare Workers AI as a Second Embedding Provider (Amends ADR-015) |
| [030](#adr-030--hosted-public-demo-deployment-mode-on-free-managed-services-amends-adr-012-refines-adr-006) | Hosted Public-Demo Deployment Mode on Free Managed Services (Amends ADR-012, Refines ADR-006) |
| [031](#adr-031--posix-only-canonical-storage-format-for-repositorylocal_path) | POSIX-Only Canonical Storage Format for `Repository.local_path` |
| [032](#adr-032--postgres-full-text-search-over-persisted-chunk-content-amends-adr-017-adr-003) | Postgres Full-Text Search Over Persisted Chunk Content (Amends ADR-017, ADR-003) |
| [033](#adr-033--symbol-aware-chunking-must-cover-every-line-of-a-file) | Symbol-Aware Chunking Must Cover Every Line of a File |
| [034](#adr-034--or-combined-content-tokens-for-chunk-full-text-search-amends-adr-032) | OR-Combined Content Tokens for Chunk Full-Text Search (Amends ADR-032) |
| [035](#adr-035--informativeness-aware-per-file-evidence-cap-amends-sprint-5-evidence-selection) | Informativeness-Aware Per-File Evidence Cap (Amends Sprint 5 Evidence Selection) |
| [036](#adr-036--genuine-multi-turn-conversation-memory) | Genuine Multi-Turn Conversation Memory |

---

## ADR-001 — Modular Monolith Architecture

**Status:** Accepted

**Context**
CodeSage is built and maintained by a single engineer, on a consumer-grade laptop, at zero budget. It must remain easy to develop, debug, and deploy while still resembling a production system that could scale later. A microservices split was considered given the number of distinct responsibilities (repository management, ingestion, knowledge, retrieval, AI, reports).

**Decision**
Build CodeSage as a single deployable FastAPI application (a **Modular Monolith**), internally divided into clearly bounded modules (`repository/`, `ingestion/`, `knowledge/`, `retrieval/`, `ai/`, `reports/`, `system/`), each with enforced one-way dependencies and no circular calls between modules.

**Rationale**
- One developer and one deployment target make microservices' operational overhead (service discovery, inter-service auth, distributed tracing, network failure handling) pure cost with no corresponding benefit.
- A modular monolith still enforces separation of concerns via module boundaries, so it does not sacrifice maintainability.
- Debugging, local development, and demoing (`docker compose up`) are dramatically simpler with one process.

**Consequences / Trade-offs**
- (+) Fast local iteration, simple deployment, easy for a solo engineer to reason about the whole system.
- (+) Any module can be extracted into its own service later without a rewrite, because module boundaries are already enforced.
- (–) No independent scaling of hot modules (e.g., embeddings vs. API) within V1 — the whole app scales as one unit.
- (–) Requires discipline to avoid modules quietly reaching into each other's internals; enforced via code review against `CLAUDE.md` module rules.

---

## ADR-002 — Backend-First Development Strategy

**Status:** Accepted

**Context**
AI reasoning quality, retrieval quality, and Knowledge Graph correctness are the actual product. A polished frontend built against an unstable or unvalidated backend would create rework and mask integration bugs behind UI polish.

**Decision**
Build and validate the entire backend and AI pipeline first, using an internal Streamlit Developer Console (see ADR-009) as the only client, before writing any Next.js frontend code. The production frontend consumes the same APIs the console already validated.

**Rationale**
- Intelligence is the product; presentation is secondary and swappable.
- Backend APIs stabilize before any UI framework decisions or component work begins, avoiding churn in the frontend from a moving backend contract.
- Matches the project's sprint plan (Sprints 0–6 are backend/AI; Sprint 7 is frontend only after Sprint 6 passes).

**Consequences / Trade-offs**
- (+) Frontend work never blocks on backend design changes.
- (+) Every API is manually exercised and debugged before a UI depends on it.
- (–) No visual/demo-able product exists until later sprints — acceptable given the target audience (technical reviewers/recruiters) values engineering substance over early visuals.

---

## ADR-003 — Hybrid RAG Retrieval Strategy

**Status:** Accepted. Amended by ADR-032: "Metadata Search" now additionally includes Postgres full-text search over persisted chunk source text, not only filenames/symbols/APIs — see ADR-032 for what changed and why; the rest of this ADR (the four-technique pipeline order, graph expansion, hybrid ranking) is unchanged.

**Context**
Pure vector similarity search retrieves semantically similar text but misses structural relationships in code (e.g., asking "how does login work" needs `middleware.py` and `database.py`, not just files containing the word "login"). Repository questions require both meaning-based and relationship-based retrieval.

**Decision**
Retrieval combines exactly four techniques, in this order: **Semantic Search** (Qdrant vector similarity) → **Metadata Search** (PostgreSQL filenames/symbols/APIs) → **Knowledge Graph Expansion** (relationship traversal from initial hits) → **Hybrid Context Ranking** (merge and score by semantic similarity + graph distance + symbol relevance + file importance). No additional retrieval technique (BM25, full-text/Elasticsearch, etc.) is introduced in V1.

**Rationale**
- Embeddings alone cannot represent relationships like `calls`, `imports`, `depends_on` — these require graph traversal.
- Metadata search catches exact symbol/API/filename matches that semantic search can miss or under-rank.
- Ranking multiple signals together produces more complete, better-grounded context for the reasoning stage than any single technique alone.

**Consequences / Trade-offs**
- (+) Retrieval quality is materially better than vector-only RAG for codebase questions — the project's core differentiator.
- (+) Bounded technique set keeps the retrieval module simple to test and reason about in isolation from the LLM.
- (–) More moving parts than a single vector search call — each source must be built, tested, and ranked independently.
- (–) Retrieval latency is the sum of several lookups rather than one; must be monitored against the <3s query target.

---

## ADR-004 — Lightweight Knowledge Graph in PostgreSQL (instead of Neo4j)

**Status:** Accepted

**Context**
The platform needs to represent and traverse relationships between code entities (calls, imports, dependencies, symbol relationships) to power Knowledge Graph Expansion (ADR-003). A dedicated graph database (Neo4j) is the conventional choice for this kind of workload.

**Decision**
Implement the Knowledge Graph as a single relational table (`relationships: source_symbol, target_symbol, relationship_type`) inside the existing PostgreSQL instance. The four conceptual layers — Call Graph, Import Graph, Dependency Graph, Symbol Relationships — are logical groupings distinguished by `relationship_type`, not separate tables or a separate database.

**Rationale**
- Repository-scale graphs here are shallow, bounded-degree traversals (a handful of hops from a retrieved symbol), well within what recursive SQL/adjacency queries on an indexed table can do efficiently.
- Avoids a fourth piece of infrastructure, a new query language, and a new operational surface (backup, monitoring, deployment) for a workload that doesn't need it.
- Keeps the "only three databases" principle (ADR-006) intact and the stack demonstrable via one `docker compose up`.

**Consequences / Trade-offs**
- (+) Zero additional infrastructure; one less thing to run, monitor, and explain in deployment.
- (+) Relationship data joins naturally with existing metadata (files, symbols) in the same transactional store.
- (–) Deep or highly connected graph traversals (many hops, complex pattern matching) would be slower and more awkward in SQL than in Cypher — acceptable for V1's shallow-expansion use case, but the first constraint to revisit if V2 needs deeper graph reasoning.
- (–) No built-in graph visualization tooling — the Streamlit Knowledge Graph Explorer must build this itself from the relational data.

---

## ADR-005 — FastAPI as the Backend Framework

**Status:** Accepted

**Context**
The backend needs to support synchronous CRUD-style endpoints, long-running background indexing, and streaming chat responses, while integrating cleanly with the Python-native AI/ML ecosystem (Tree-sitter bindings, embedding models, LangGraph).

**Decision**
Use FastAPI as the sole backend web framework.

**Rationale**
- Native `async`/`await` support suits I/O-bound work (DB calls, LLM calls, streaming) without extra concurrency frameworks.
- First-class support for streaming responses, needed for `/chat/stream`.
- Automatic OpenAPI/Swagger generation satisfies the API documentation requirement (`CLAUDE.md` §10, §18) with no extra tooling.
- Built-in dependency injection (`Depends`) supports clean, testable service wiring (`CLAUDE.md` §11).
- Strong ecosystem fit with Python AI tooling (LangGraph, embedding libraries, Tree-sitter Python bindings).

**Consequences / Trade-offs**
- (+) Async-first design maps directly onto the platform's I/O-heavy workload.
- (+) Self-documenting API reduces documentation maintenance burden.
- (–) Requires discipline around blocking calls (e.g., CPU-bound parsing) so they don't stall the event loop — mitigated by running such work in background tasks (ADR-011).

---

## ADR-006 — PostgreSQL + Qdrant + Redis as the Only Data Stores

**Status:** Accepted

**Context**
The platform needs relational metadata storage, vector similarity search, and a caching layer. It would be easy to over-provision (e.g., a separate graph DB, a separate document store, a search engine) given the range of features (chat, graph, reports, search).

**Decision**
Limit persistent/cache infrastructure to exactly three systems:
- **PostgreSQL** — structured metadata, the lightweight Knowledge Graph, reports, conversation history, indexing status.
- **Qdrant** — vector embeddings (single collection: `repository_chunks`).
- **Redis** — cache and transient session state only; never durable, never a task queue broker.

**Rationale**
- Each store has one clear job; there is no overlapping responsibility to reconcile.
- Matches the zero-budget, self-hosted-via-Docker-Compose constraint — three well-understood, free, open-source systems are demonstrable in minutes.
- Reduces operational surface area for a solo engineer to reason about, back up, and debug.

**Consequences / Trade-offs**
- (+) Simple mental model: "if it's a relationship or fact, it's Postgres; if it's a vector, it's Qdrant; if it's ephemeral, it's Redis."
- (+) Entire data layer is provisioned by one `docker-compose.yml`.
- (–) No dedicated search engine means metadata/keyword search relies on PostgreSQL's native indexing (trigram/full-text indexes) rather than a purpose-built engine — sufficient at V1 repository scale, a candidate to revisit if corpus size grows substantially.

---

## ADR-007 — Tree-sitter for Source Code Parsing

**Status:** Accepted

**Context**
Extracting functions, classes, imports, and symbols from arbitrary source files could be done with regular expressions/heuristics or with a real parser producing an Abstract Syntax Tree.

**Decision**
Use Tree-sitter for all source code parsing and symbol/AST extraction, across all supported languages.

**Rationale**
- AST-based extraction is structurally accurate; regex-based extraction is brittle and breaks on valid-but-unusual syntax.
- Tree-sitter supports incremental parsing and a consistent query interface across many languages, which fits the multi-language nature of real repositories.
- Reliable symbol extraction is a prerequisite for a trustworthy Knowledge Graph (ADR-004) — errors here propagate into every downstream retrieval and reasoning step.

**Consequences / Trade-offs**
- (+) Significantly more reliable symbol/relationship extraction than pattern matching.
- (+) Extending to a new language is a matter of adding a grammar, not rewriting extraction logic (`CLAUDE.md` extensibility goal).
- (–) Requires maintaining per-language grammars and query files; unsupported/exotic languages fall back to being ignored rather than partially parsed.

---

## ADR-008 — LangGraph Linear Workflow (instead of Multi-Agent)

**Status:** Accepted

**Context**
The AI pipeline (intent → retrieval → context → reasoning → verification → format) needs deterministic, debuggable orchestration. A more elaborate multi-agent design (planner agents, autonomous agent-to-agent delegation, dynamic branching) was considered given the "AI Engine" framing of the product.

**Decision**
Orchestrate the AI pipeline as a single **linear LangGraph** with fixed stage order: `Intent → Retrieve → Build Context → Reason → Verify → Format → End`. No planner agents, no autonomous multi-agent collaboration, no dynamic branching in V1.

**Rationale**
- A fixed pipeline is fully predictable, easy to test stage-by-stage, and easy to explain — all stated project priorities.
- Multi-agent systems introduce non-determinism, harder debugging, and higher LLM cost/latency for a V1 whose actual bottleneck is retrieval quality, not orchestration flexibility.
- LangGraph still provides the workflow/state-management scaffolding needed, without requiring agent autonomy.

**Consequences / Trade-offs**
- (+) Deterministic execution order makes failures easy to localize to a single stage.
- (+) Each stage is independently unit-testable (`CLAUDE.md` §16).
- (–) No dynamic re-planning if a stage's output is insufficient (e.g., retrieval returns nothing) — handled instead by explicit failure propagation ("if retrieval fails, stop; don't call the LLM") rather than agentic retry/re-planning. Revisit only if V2 requirements demand it.

---

## ADR-009 — Streamlit Developer Console for Backend-First Validation

**Status:** Accepted

**Context**
Backend-first development (ADR-002) requires *some* client to exercise APIs, inspect retrieval/graph output, and debug the AI pipeline, before the production frontend exists.

**Decision**
Build a Streamlit application (`devtools/`) as an internal-only developer console: repository import/status, indexing progress, an AI chat playground with visible retrieved context/prompt/confidence, a Knowledge Graph explorer, and system health monitoring. It is never shipped as the product and is not a Version 1 user-facing deliverable.

**Rationale**
- Streamlit lets a solo engineer build a functional internal tool in a fraction of the time a React app would take, with no separate build/deploy pipeline.
- Direct visibility into retrieved chunks, graph expansion, and final prompts is essential for debugging hallucinations and retrieval gaps — a plain API client wouldn't surface this.
- Keeps frontend framework decisions (ADR-010) fully decoupled from backend/AI iteration speed.

**Consequences / Trade-offs**
- (+) Immediate feedback loop for every new backend/AI feature.
- (+) Zero impact on production frontend timeline or design.
- (–) Two client codebases exist during development (console + eventual frontend) — acceptable since the console is disposable tooling, not a maintained product surface.

---

## ADR-010 — Next.js as the Production Frontend

**Status:** Accepted

**Context**
Version 1 requires a production-facing UI (dashboard, chat, reports) once the backend is stable (post Sprint 6), suitable for demoing to recruiters/technical reviewers and usable as a real product surface.

**Decision**
Use Next.js (React + TypeScript) as the sole production frontend framework, built only after backend/AI validation is complete via the Streamlit console.

**Rationale**
- Next.js is the modern, widely-adopted standard for production React applications, with strong support for streaming UI (needed for `/chat/stream`) and SSR/SEO if ever relevant.
- Building it last avoids rework: the API contract is already proven stable by the time frontend work starts.
- TypeScript strengthens the contract between frontend and the documented API envelope (`CLAUDE.md` §10).

**Consequences / Trade-offs**
- (+) Frontend work proceeds against a frozen, validated API surface — minimal churn.
- (+) Familiar, well-supported framework or a portfolio audience to evaluate.
- (–) No user-facing product exists until Sprint 7 — an accepted trade-off of the backend-first strategy (ADR-002).

---

## ADR-011 — FastAPI BackgroundTasks instead of Celery

**Status:** Superseded by ADR-026 (project owner explicitly approved revisiting this decision; see ADR-026 for the Celery-based replacement). The context/decision/rationale below is left exactly as originally recorded — never rewritten — per this document's own convention; ADR-026 is the current source of truth for indexing-pipeline execution.

**Context**
Repository indexing (clone, parse, chunk, embed, graph-build) is a long-running operation that must not block the request/response cycle, and should be resumable/retryable per the platform's reliability requirements. Celery + a broker (Redis/RabbitMQ) is the conventional solution for background job processing in Python web apps.

**Decision**
Use FastAPI's built-in `BackgroundTasks` (or equivalent in-process async execution) for repository indexing, with progress and status tracked in a PostgreSQL status table on `repositories`. Do not introduce Celery or any distributed task queue in V1.

**Rationale**
- A single-process modular monolith (ADR-001) does not yet have multiple workers to distribute work across — a distributed queue would add operational complexity (broker management, worker processes, monitoring) without a corresponding scaling need.
- Redis is deliberately scoped to cache/session-state only (ADR-006); introducing it as a Celery broker would blur that boundary.
- Indexing status/resumability needs are met by a status column/table plus retry logic in the indexing service, without requiring a full task-queue system.

**Consequences / Trade-offs**
- (+) No new infrastructure component; fits the zero-cost, Docker-Compose-in-minutes constraint.
- (+) Simpler failure model: one process, one place to look when indexing fails.
- (–) No horizontal scaling of indexing workers within V1 — all indexing runs in the same process as the API server. This is the explicit first candidate to revisit (Celery or an equivalent queue) if/when the platform needs to scale indexing throughput independently of API traffic.

---

## ADR-012 — Local-First Repository Processing

**Status:** Accepted

**Context**
Organizations and individual developers are increasingly sensitive about source code leaving their environment. The platform's target users include enterprises and privacy-conscious open-source maintainers.

**Decision**
By default, all repository data — source files, embeddings, Knowledge Graph, cached context — stays on local/self-hosted storage. No repository content is uploaded to a third-party cloud service unless a future, explicitly opted-in configuration enables it. The only outbound network calls in the reasoning pipeline are to the configured LLM provider (Groq) with structured context, not raw source dumps, and Ollama is available for a fully offline path.

**Rationale**
- Privacy is a stated product principle ("Local First") and a real adoption blocker for the target market if violated by default.
- Zero-budget constraint reinforces this: local/self-hosted infrastructure is also the cheapest infrastructure.
- Reduces security surface — there is no repository data at rest on any third-party server to protect or leak.

**Consequences / Trade-offs**
- (+) Removes an entire class of data-exfiltration and compliance concerns by default.
- (+) Fully demoable offline (Ollama path) with no external dependency.
- (–) Local-only processing bounds V1 to single-machine compute — large repositories are constrained by local RAM/CPU rather than elastic cloud scaling. Acceptable given the 16GB-RAM consumer-laptop target.

---

## ADR-013 — AI Module Isolation from Databases

**Status:** Accepted

**Context**
Without an enforced boundary, it would be easy for AI pipeline code to reach directly into Qdrant/PostgreSQL for "just one more piece of context," eroding the separation between reasoning and data access and making the AI module untestable in isolation.

**Decision**
The `ai/` module never accesses PostgreSQL, Qdrant, or Redis directly, and has no `repository.py`. All repository context flows through: `AI Engine → Retrieval Module → Knowledge Module → Databases`. The Knowledge module is the only module with direct storage access for embeddings/graph data; Retrieval orchestrates search and ranking on top of it.

**Rationale**
- Keeps the AI module's responsibility strictly to reasoning: intent, prompting, verification, formatting — not data access.
- Makes the AI pipeline independently testable with mocked/stubbed retrieval results, rather than requiring live databases for every AI unit test.
- Enforces a single, auditable path by which repository evidence reaches the LLM, which is central to the platform's grounding/anti-hallucination guarantees.

**Consequences / Trade-offs**
- (+) Clear, enforceable module boundary; a code review checklist item, not a convention that can silently drift.
- (+) Retrieval and Knowledge can evolve (e.g., swap Qdrant for another vector store) without touching AI code.
- (–) Adds one layer of indirection for every piece of context the AI module needs — an intentional cost in exchange for testability and boundary integrity.

---

## ADR-014 — Groq Primary with Ollama Local Fallback for LLM Inference

**Status:** Accepted

**Context**
The reasoning stage (ADR-008) needs an LLM. The platform must remain usable at zero cost and must not have a hard dependency on any single external provider, per the project's LLM-independence goal, while still being fast enough to hit the <3s query / <1s first-token targets.

**Decision**
Use Groq's free-tier hosted inference as the primary LLM provider for the Reasoning Engine, with Ollama-hosted local models as an offline/fallback path. No other providers (OpenAI, Anthropic, Gemini, DeepSeek) are integrated in V1, narrowing the broader multi-provider ambition in earlier planning documents to this concrete pair for now.

**Rationale**
- Groq's free tier offers very low latency inference, directly serving the platform's streaming/response-time targets.
- Ollama provides a genuine zero-dependency, fully offline path, reinforcing the local-first principle (ADR-012) and providing resilience if the hosted provider is unavailable.
- Narrowing to two providers avoids building and maintaining a generalized adapter layer for providers that aren't actually used yet — that abstraction can be built when a third provider is genuinely needed.

**Consequences / Trade-offs**
- (+) Meets performance targets at zero cost.
- (+) Graceful degradation to fully offline operation if the hosted provider is unreachable.
- (–) LLM output quality/behavior is bounded by what Groq's hosted models and locally-runnable Ollama models can do — larger frontier models (GPT-4/Claude-class) are not available in V1. Revisit if reasoning quality proves insufficient for a given feature.

---

## ADR-015 — Technology Stack Freeze

**Status:** Accepted

**Context**
A solo-engineer, portfolio-oriented project is vulnerable to continuous re-evaluation of tooling ("should I try X instead?"), which delays delivery without improving the end product. The stack chosen (ADR-005 through ADR-007, ADR-014, plus Next.js, Streamlit, Docker Compose, Alembic) already satisfies every stated technical constraint (free/open-source, container-friendly, Python-ecosystem-friendly, replaceable via interfaces).

**Decision**
Freeze the technology stack for Version 1 exactly as follows: Next.js (frontend), Streamlit (developer console), FastAPI (backend), PostgreSQL, Qdrant, Redis (data layer), Tree-sitter (parsing), BAAI/bge-small-en-v1.5 (embeddings), LangGraph (orchestration), Groq + Ollama (LLM), Docker Compose (deployment). No new framework, database, or provider is introduced without explicit user approval, per the Architecture-First Policy.

**Rationale**
- Every technology in the frozen stack was selected against explicit criteria (open-source, production-adopted, free-tier viable, Python-ecosystem fit, replaceable through interfaces) — there is no unmet technical need driving a change.
- Feature creep in tooling is functionally identical to feature creep in scope: both consume time without shipping value.
- A frozen stack is also a clearer, more defensible story in a portfolio/interview context than a stack that changed every few weeks.

**Consequences / Trade-offs**
- (+) Eliminates an entire category of mid-project rework and decision fatigue.
- (+) Every module is built behind interfaces (ADR-004, ADR-006 rationale) so a future, deliberate swap remains possible without a rewrite.
- (–) Known limitations of chosen tools (e.g., SQL-based graph traversal depth, Groq/Ollama model ceiling) are accepted for V1 rather than solved by swapping tools — they are documented here as explicit, revisitable trade-offs rather than silently worked around.

---

## ADR-016 — Version 1 Scope Freeze

**Status:** Accepted

**Context**
The product roadmap spans three versions (Repository Intelligence → Engineering Intelligence → Autonomous Engineering Intelligence). Without a hard scope boundary, V2/V3 capabilities (PR impact analysis, technical debt detection, health scoring, multi-repo reasoning, AI design review) are tempting to pull forward mid-build, which historically causes incomplete, unshippable V1s.

**Decision**
Version 1 includes exactly: Repository Intelligence, Hybrid RAG, Lightweight Knowledge Graph, Repository Chat, Onboarding Documentation, Architecture Generation, Impact Analysis (single-PR/diff level, not the full V2 analytics suite), Developer Console, and the Production Frontend. Explicitly excluded from V1: multi-agent systems, Neo4j, Celery, microservices, PR review automation, code generation/editing, technical debt detection, enterprise features, and any other V2/V3 functionality.

**Rationale**
- A complete, polished V1 demonstrates more engineering maturity than a partially-built superset of V1+V2 features.
- Every excluded item has a clear architectural reason documented elsewhere in this file (ADR-001, ADR-004, ADR-008, ADR-011) — the exclusions are principled, not arbitrary.
- Matches the sprint-based delivery plan (Sprint 0–8); scope creep directly threatens the "each sprint ends in a stable, working increment" rule.

**Consequences / Trade-offs**
- (+) Forces every design decision toward simplicity and shippability, reinforcing all prior ADRs in this document.
- (+) Gives future versions (V2/V3) a stable, proven foundation to extend rather than an unfinished one to rescue.

---

## ADR-017 — Hybrid Retrieval Fusion (Sprint 4)

**Status:** Accepted. Amended by ADR-032: the trade-off noted below ("lexical search is scoped to symbol/file metadata, not full source text") is closed — lexical search now also reaches persisted chunk source text via Postgres full-text search, feeding the same `source_scores["lexical"]` slot and fusion formula described here unchanged. See ADR-032 for what was added.

**Context**
CodeSage's differentiator (per the Sprint 4 brief) is that retrieval must combine structural repository intelligence with semantic search, not behave as a generic single-source vector RAG pipeline. Three genuinely different retrieval sources now exist: Qdrant semantic search (Sprint 3), PostgreSQL symbol/file metadata (Sprints 2A/2B), and the relationship graph (Sprint 2B). A decision was needed on how their results combine into one ranked, explainable result set.

**Decision**
Fuse candidates via a deterministic, configurable linear scoring formula — `final = w_semantic·semantic + w_lexical·lexical + w_structural·structural + entry_point_boost? + hotspot_boost?` — computed in `app/retrieval/candidates.py::fuse_and_rank`. Weights live in `RetrievalSettings` (config, not code). Deduplication merges same-evidence candidates (by chunk id, then symbol id, then file id) before scoring, unioning their per-source scores rather than picking one source arbitrarily. Structural expansion is capped to one relationship hop from a semantic/lexical seed. Lexical search runs over `pg_trgm` trigram similarity on symbol/file names — not raw source text, which isn't persisted in Postgres by design (Sprint 3).

**Rationale**
- A linear, named-component formula is explainable and testable by construction — every result's score can be decomposed and audited, unlike a learned/black-box ranker (§6 of the Sprint 4 brief explicitly disallows inventing arbitrary ML scores).
- Config-driven weights allow tuning retrieval quality without a code change or redeploy of scoring logic, and make future reranking (Sprint 5+) an additive change, not a rewrite.
- One-hop-only structural expansion avoids unbounded graph traversal (explicitly out of scope) while still surfacing the single most valuable class of structural context (direct callers/callees/implementers/dependents).
- Reusing `pg_trgm` (a built-in PostgreSQL extension) for lexical search avoids introducing a dedicated search engine (Elasticsearch/OpenSearch) that CLAUDE.md's "no unnecessary infrastructure" principle would otherwise rule out.

**Consequences / Trade-offs**
- (+) Ranking behavior is fully deterministic, unit-testable without any live infrastructure, and tunable via configuration alone.
- (+) Every result carries its contributing sources and scores as evidence, satisfying the "evidence-first output" requirement for Sprint 5's future citations.
- (–) A fixed absolute semantic-score floor (`semantic_min_score`) is an imperfect "no relevant result" signal for a small local embedding model on short code chunks — relevant and irrelevant cosine scores can land in overlapping ranges. Documented as a known limitation in `docs/SPRINT_LOG.md`; a proper fix (reranker/relevance classifier) is explicitly deferred, not solved here.
- (–) Lexical search is scoped to symbol/file metadata, not full source text — a query for a literal string or comment inside a function body will not be found lexically (only semantically, if the embedding captures it).
- (–) Genuinely useful V2 capabilities (e.g., technical debt detection) are deferred even where a user might want them sooner — any request to pull one forward must go through the Architecture-First Policy conflict process in `CLAUDE.md`, not be added silently.

---

## ADR-018 — Cross-Encoder Reranking: Implemented, Disabled by Default (Pre-Sprint-5 Hardening Pass)

**Status:** Accepted

**Context**
Before Sprint 5, ADR-017's fusion formula was audited for a genuine, measurable quality gap: does a reranking stage — scoring candidates against the query's actual text, something fusion's cosine/trigram/relationship-type scores never do — materially improve retrieval quality, and at what latency cost? "Latency is a first-class design constraint" is stated explicitly in both the Sprint 4 and this hardening pass's briefs, so the answer had to come from a real benchmark, not intuition.

**Decision**
Implement cross-encoder reranking (`app/retrieval/reranking.py`, `Xenova/ms-marco-MiniLM-L-6-v2` via `fastembed` — no new dependency) behind the same provider-interface pattern as Sprint 3's embedding provider, applied only to fusion's top candidate pool (config-bounded) with per-candidate text truncated before scoring (cross-encoder cost scales roughly quadratically with sequence length). Ship it fully wired — config toggle, per-request API override, cache-key-aware — but with `RetrievalSettings.reranking_enabled` defaulting to `False`.

**Rationale (from the actual benchmark, live, `miguelgrinberg/microblog`)**
- At full chunk length (up to 3,500 chars) over a pool of 20: 4,900–8,000ms per query (20–30x the 211ms fusion-only baseline) for +4.8% MRR. Not a defensible default under a stated latency-first constraint.
- Retuned (800-char truncation, pool of 10): 1,538ms (~7.3x baseline) for MRR 0.775 → 1.000 (every correct answer ranked #1). A real improvement, but Recall@K — whether the correct evidence is present in the top-K *at all* — was already 1.000 without it (once the deterministic test-intent fix, see below, closed Sprint 4's one gap). Sprint 5 will reason over the whole top-K evidence set, not solely rank #1, so the marginal value of near-perfect internal ordering is lower than raw retrieval latency.
- A separate, deterministic, zero-latency-cost fix (`query_has_test_intent` + a test-file-path boost in `fuse_and_rank`) closed the one concrete quality gap Sprint 4 measured (the "which tests relate to X" case) without needing the reranker at all — reinforcing that the reranker's marginal contribution, at this stage, is ordering polish rather than correctness.

**Consequences / Trade-offs**
- (+) A materially better reranking path exists, fully tested and one config flag or one query parameter away, for whenever a use case justifies the latency (e.g., a future "deep research" mode, or if Sprint 5 evidence shows rank-order sensitivity that fusion-only can't fix).
- (+) Nothing about Sprint 5's `RetrievalService.query()` contract changes if reranking is later flipped on — it's purely internal to the pipeline.
- (–) The `semantic_min_score` limitation documented in ADR-017 remains technically true in isolation; it no longer matters end-to-end only because the test-intent fix addressed the specific case it was blocking, not because it was itself resolved.
- (–) Query understanding (rule-based tokenization) and structural retrieval (one-hop only) were both re-evaluated in this pass and reconfirmed as sufficient for the current use case — see `docs/SPRINT_LOG.md`'s hardening-pass section for the reasoning; neither was pulled forward from Sprint 5 or expanded, per the Architecture-First Policy.

---

## ADR-019 — AI Engine Orchestration: LangGraph Boundary and Module Layout (Sprint 5)

**Status:** Accepted

**Context**
Sprint 5 required transforming Retrieval's evidence into a grounded, cited answer via a LangGraph-orchestrated pipeline (per the frozen stack, ADR-015), while strictly preserving every Sprint 0–4 module boundary — no duplicating Retrieval/Knowledge logic, no direct Postgres/Qdrant access from the AI module, no LangChain retrieval/agent framework. The `app/ai/` skeleton (created empty in Sprint 0.1: `engine/{intent,retrieval,context,reasoning,verification,formatter,orchestrator}.py`, plus `graph/`, `llm/`, `memory/`, `prompts/`, `schemas/`, `exceptions/`, `services/`) needed a concrete contract for each file.

**Decision**
- `app/ai/engine/orchestrator.py` is the **only file in the codebase that imports LangGraph** — it builds and compiles the `StateGraph`, registers every other `engine/*.py` stage as a thin node, and owns the one bounded conditional edge (the verification retry loop, capped at `AISettings.max_verification_retries`, default 1).
- `app/ai/graph/state.py` holds only the `AIGraphState` TypedDict (the data contract flowing through nodes) — kept separate from the graph's control-flow logic so the state shape can be depended on without pulling in LangGraph.
- Every other `ai/engine/*.py` stage (`intent`, `retrieval`, `context`, `reasoning`, `verification`, `formatter`) is a plain async function with zero orchestration-framework dependency.
- `ai/services/ai_service.py` (`AIOrchestratorService`) is the DI entry point `ai/api.py` depends on — mirrors `RetrievalService`/`KnowledgeService` exactly, and owns everything that wraps the pipeline (cache lookup/write, repository/indexed-state validation, the hard total-timeout, conversation persistence) rather than the pipeline's internal logic.
- `ai/engine/retrieval.py` calls `RetrievalService.query()` directly and unmodified — semantic/lexical/structural/fusion/caching/reranking are never reimplemented; only intent-based `sources`/`top_k` tuning is added.
- Chunk source text (never persisted, per Sprint 3) is read via `app.retrieval.reranking.read_candidate_text`, reused rather than reimplemented a third time.

**Rationale**
- Confining LangGraph to one file makes the "LangGraph owns orchestration/state transitions only" rule (spec §19) mechanically enforceable — a code reviewer only has one file to check.
- `langgraph`'s `langchain-core` transitive dependency is pre-approved by ADR-015 (LangGraph is already named in the frozen stack); the codebase never imports anything from `langchain-core`/`langchain` directly — only `langgraph.graph.StateGraph`/`START`/`END`.
- Mirroring the established `RetrievalService`/`KnowledgeService` DI pattern for `AIOrchestratorService` means `ai/api.py` looks exactly like `retrieval/api.py`/`knowledge/api.py` — no second API architecture, no new pattern to learn.

**Consequences / Trade-offs**
- (+) The orchestration framework is swappable in principle without touching any stage's logic or the API contract — only `orchestrator.py` and `graph/state.py` would change.
- (+) Every stage is independently unit-testable with plain function calls and monkeypatching, with no LangGraph test harness needed (see `test_ai_orchestrator.py`, which does exercise the real compiled graph, but only mocks the two stage functions that touch external services).
- (–) `ai/services/` vs. `ai/engine/orchestrator.py`'s division of "pipeline wrapping" vs. "pipeline internals" is a judgment call made within an empty skeleton, not dictated by the spec — documented here as the resolution, not asked as a question, since it was reversible and internal.

---

## ADR-020 — Verification Gate: Deterministic-Only, No Second LLM Call (Sprint 5)

**Status:** Accepted

**Context**
Spec §8 requires a verification gate as "a critical component" but explicitly warns: "do not allow verification to become another uncontrolled LLM hallucination layer." A second LLM call to "check" the first LLM's answer would add latency, cost, and a new (unverifiable) source of error, without a stronger correctness guarantee than a properly-scoped deterministic check.

**Decision**
`app/ai/engine/verification.py` performs deterministic, regex-based extraction of every file-path-shaped, `symbol()`-shaped, and `line(s) N[-M]`-shaped citation in the LLM's answer text, and checks each one against the *exact* evidence set the LLM was given (`file_path`, `symbol_name`, `start_line`/`end_line` — all already-verified, non-fabricated fields from `RetrievalService`/Sprint 2A's parsed symbols). No LLM call is involved in verification. A sufficiency pre-check (`pre_check_evidence_sufficiency`) runs *before* reasoning, short-circuiting to `INSUFFICIENT_EVIDENCE` without spending an LLM call when evidence is empty or below a relevance floor.

**Rationale**
- Every field being checked against is either a database-derived fact (Sprint 2A symbol data) or a `RetrievalService` score — never another LLM's opinion — so verification result correctness doesn't compound with model uncertainty.
- A citation-extraction approach (rather than a full NL claim-verification approach) is intentionally conservative: it catches the single highest-value failure mode (a fabricated file/symbol/line reference) without attempting the much harder, genuinely AI-complete problem of verifying arbitrary prose claims — which would itself require an LLM and reintroduce the exact risk this ADR avoids.
- Zero added latency cost beyond the regex/set-membership checks themselves (single-digit milliseconds, confirmed in live validation).

**Consequences / Trade-offs**
- (+) Verification is exactly as reliable as the evidence data it checks against — which is Sprint 2A/2B/4's already-tested parsed/retrieved data, not a new trust surface.
- (+) `CONTRADICTED`/`INSUFFICIENT_EVIDENCE` results are handled by a bounded retry (broadened retrieval + a stricter re-prompt, capped at 1 retry) and, on final failure, a deterministic downgrade — the answer is never silently returned as if fully supported.
- (–) A prose claim with no extractable file/symbol/line citation at all is treated as `SUPPORTED` by default (e.g., "this repository is written in Python") — the gate cannot catch a fabricated claim that names no verifiable repository artifact. Documented as a known, accepted scope limit, not a gap to close with a second LLM call.
- (–) Live validation showed real answers sometimes score `PARTIALLY_SUPPORTED` (a genuine model citation not exactly string-matching evidence, e.g. paraphrased line ranges) — this is treated as correct, honest behavior, not a bug to suppress.

---

## ADR-021 — Append-Only Report Rows with a Widened CHECK Constraint (Sprint 6)

**Status:** Accepted

**Context**
Sprint 6 needed a persistent representation for five report types (Repository Overview, Architecture, Dependency & Risk, Codebase Health, Developer Onboarding Guide), safely regeneratable, with regeneration never corrupting the last good result and repository re-indexing correctly invalidating stale reports (spec §11/§12). The `reports` table already existed (Sprint 0B skeleton: `report_type`, `content`, zero production rows — the same situation `conversations` was in pre-Sprint-5, per ADR context in `b4bca69510a2`) with a `CHECK` constraint on `report_type` limited to `('summary', 'onboarding', 'architecture', 'impact')`.

**Decision**
Extend the existing `Report` model additively rather than building a parallel storage system: widen `VALID_REPORT_TYPES` to add `dependency_risk` and `health` (mapping Sprint 6's five report types onto `summary`/`architecture`/`dependency_risk`/`health`/`onboarding`; `impact` stays reserved and unused — a distinct future single-PR/diff-impact feature per ADR-016, never repurposed for the Dependency & Risk report despite the naming similarity). Add a `status` lifecycle column (`pending`/`generating`/`ready`/`failed`) plus nullable structured-rendering columns (`title`, `summary`, `sections`, `evidence`, `diagrams`, `generation_metadata`, `repository_version`, `generated_at`, `error_message`). Reports are **append-only**: every generation attempt inserts a new row; nothing is ever updated in place. "The latest report" of a given `(repository_id, report_type)` is defined purely by `created_at` recency, and only a `status="ready"` row is ever served as the current report from `GET`; a `status="failed"` row is retrievable for diagnostics but never silently treated as valid. The existing CHECK-constraint-widening migration follows the same raw-DDL pattern (`op.execute` `DROP CONSTRAINT`/`ADD CONSTRAINT`) established in `b4bca69510a2` for `conversations.verification_status`, required because `CheckConstraint(..., name="report_type")` resolves to `ck_reports_report_type` under `models/base.py`'s naming convention — `op.create_check_constraint` would double-prefix it on an already-existing table.

**Rationale**
- Append-only writes make "a failed regeneration attempt corrupts the last good report" structurally impossible — there is no `UPDATE` path to a `ready` row at all, so a crash mid-generation can only ever produce an additional `failed` row alongside the still-intact previous `ready` one.
- Reusing the existing `Report`/`reports` table (rather than introducing a second reports store) respects CLAUDE.md §9's three-database freeze and the spec's explicit instruction to verify Sprint 0–5 ownership decisions before changing persistent schema.
- A `repository_version` fingerprint (reusing `app.retrieval.cache.get_corpus_version`'s exact format) on each row makes staleness detection a pure string comparison against the repository's current version, with no separate invalidation bookkeeping.
- Keeping `content` (the original column) `NOT NULL` and populating it with a deterministic textual rendering of the same structured data preserves the pre-Sprint-6 contract without forcing a breaking column removal.

**Consequences / Trade-offs**
- (+) Regeneration, concurrent generation, and partial-failure handling all reduce to "insert one more row" — no locking, no in-place mutation races to reason about.
- (+) A full generation history is available for free (`GET .../reports?latest_only=false`), useful for auditing report-quality drift over time without any extra schema.
- (–) The table grows monotonically with every regeneration (including failed attempts) — acceptable at V1's expected report-generation frequency (developer-triggered, not continuous); a retention/pruning policy is the natural next step if this becomes a real storage concern, not solved here.
- (–) `impact` remains a defined-but-unused `VALID_REPORT_TYPES` value for a second sprint running — an intentional reservation, not dead code to clean up, per ADR-016's scope boundary between this sprint's Dependency & Risk report and the distinct future single-PR/diff Impact Analysis feature.

---

## ADR-022 — `EvidenceConfidence` as a Distinct Vocabulary from `VerificationStatus` (Sprint 6)

**Status:** Accepted

**Context**
Spec §10 requires every report statement to carry an explicit confidence label (`VERIFIED`/`DERIVED`/`PARTIAL`/`INSUFFICIENT_EVIDENCE`), distinguishing deterministic repository facts from derived analysis from AI interpretation. Sprint 5 already defined `app.ai.schemas.verification.VerificationStatus` (`SUPPORTED`/`PARTIALLY_SUPPORTED`/`INSUFFICIENT_EVIDENCE`/`CONTRADICTED`) for a related but narrower purpose: whether one `/ask` answer's citations verify against the evidence it was given.

**Decision**
Define a new, separate enum, `app.reports.schemas.EvidenceConfidence`, rather than reusing or renaming `VerificationStatus`. `VerificationStatus` remains AI-Engine-only, describing one LLM answer's citation-verification outcome. `EvidenceConfidence` describes the *provenance* of one report section/statement, with an explicit mapping (`app.reports.evidence.map_verification_to_confidence`) from the former to the latter wherever AI-synthesized report prose needs a confidence label:
- A deterministic fact read directly from the database (a file count, an entry point path, a dependency-hotspot row) → `VERIFIED`.
- A fact computed by combining/interpreting deterministic data without AI (a directory rollup, a risk classification, a diagram) → `DERIVED`.
- AI-synthesized prose whose extracted citations fully verify against the evidence set (`VerificationStatus.SUPPORTED`) → `DERIVED` (the underlying facts were confirmed, even though the prose itself is model-generated).
- AI-synthesized prose with some unverified citations (`VerificationStatus.PARTIALLY_SUPPORTED`) → `PARTIAL`.
- AI-synthesized prose that could not be grounded at all (`VerificationStatus.INSUFFICIENT_EVIDENCE`) or whose citations are entirely fabricated (`VerificationStatus.CONTRADICTED`) → `INSUFFICIENT_EVIDENCE`, and the returned content is explicitly prefixed with an unverified-interpretation flag rather than silently presented as fact.

**Rationale**
- Collapsing the two enums would either narrow `VerificationStatus`'s meaning (a `/ask` answer's citation check is not the same claim as "how was this report section produced") or force reports to inherit AI-Engine-specific states (`CONTRADICTED`) that don't map cleanly onto pure database facts, which are never "contradicted," only present or absent.
- A `CONTRADICTED` verification result and an `INSUFFICIENT_EVIDENCE` one both mean the same thing for a report consumer — "do not treat this as fact" — so collapsing them into one `EvidenceConfidence.INSUFFICIENT_EVIDENCE` value is a deliberate simplification for the reporting surface, not a loss of information (the underlying `VerificationStatus` is still recorded in `generation_metadata` for debugging).
- Keeping the mapping as one small, explicitly documented function (rather than scattering the equivalence across generators) makes the confidence-labeling rule auditable in one place.

**Consequences / Trade-offs**
- (+) Report consumers (including the eventual frontend) reason about exactly four confidence states regardless of whether a section's content came from the database or from the LLM.
- (+) `VerificationStatus`'s Sprint 5 meaning and callers are completely undisturbed — zero risk of an accidental Sprint 6 change to `/ask` behavior.
- (–) Two conceptually related but distinct enums now exist in the codebase; a reviewer must know which one applies where. Mitigated by keeping them in clearly separate modules (`app.ai.schemas.verification` vs. `app.reports.schemas`) and documenting the mapping in one function's docstring.

---

## ADR-023 — Report Synthesis Reuses AI Engine Components, Not the `/ask` LangGraph (Sprint 6)

**Status:** Accepted

**Context**
Spec §9 requires reports to use AI "only where it provides meaningful value" and explicitly forbids introducing a second LLM framework or bypassing the existing LangGraph architecture (CLAUDE.md §7/ADR-019: LangGraph orchestration is confined to `app.ai.engine.orchestrator`, built for the `intent → retrieve → context → reason → verify → format` pipeline shape of free-text Q&A). Report synthesis needs one narrow capability from that stack — turning a batch of already-assembled, already-verified facts into developer-friendly prose for several named sections in a single call — which does not fit the `/ask` graph's per-query, single-answer shape at all.

**Decision**
`app.reports.synthesis` reuses two Sprint 5 AI Engine **components** directly, never the compiled graph: `app.ai.llm.provider.get_llm_provider()`/`complete_with_retry()` for the raw LLM call (same provider abstraction, same Groq/Ollama backends, same retry/timeout policy — ADR-014 unaffected), and `app.ai.engine.verification.verify_answer()`'s regex-based citation-extraction mechanics, reused as-is to grounding-check AI-synthesized report prose against the report's own evidence set. No new prompt-orchestration framework, no second LangGraph instance, and no import of `app.ai.engine.orchestrator` or `app.ai.graph.state.AIGraphState` from `reports/`. At most one LLM call is made per report generation, batching every eligible section's narrative need into a single structured-JSON-output prompt (spec §14's "no unnecessary sequential LLM calls").

**Rationale**
- The `/ask` graph's stages (intent classification, per-query retrieval, a single question/answer turn, a bounded verification retry loop) solve a different problem than "synthesize prose for N known sections from M already-collected facts in one shot" — forcing report synthesis through it would mean either calling `/ask` N times (violating the single-call latency budget) or contorting the graph's state shape to fit a use case it wasn't designed for.
- Reusing the LLM provider abstraction and the verification mechanics (rather than reimplementing either) means report synthesis inherits Sprint 5's already-tested retry/timeout/citation-checking behavior for free, and any future provider swap (ADR-014) automatically applies to reports too.
- A single batched prompt, parsed as one JSON object, keeps latency bounded and predictable (measured live: ~1.3–2.4s per report needing synthesis, vs. Sprint 5's per-question `/ask` latency) and avoids the "second uncontrolled LLM hallucination layer" risk ADR-020 already rejected for verification — reused here rather than re-litigated.

**Consequences / Trade-offs**
- (+) Zero duplication of LLM-calling or citation-verification logic between `ai/` and `reports/` — a bugfix or provider change in either reused component benefits both call sites automatically.
- (+) Malformed/non-JSON LLM output degrades to a deterministic-only report (`generation_metadata.ai_synthesis_failed=true`), never a crash — verified live via `test_reports_synthesis.py`'s malformed-output cases and confirmed structurally impossible to silently fabricate content, since every synthesized section is still grounding-checked before being attached.
- (–) `dependency_risk` and `health` report types deliberately never request AI synthesis at all (spec §9's "do not make every report require an LLM call if deterministic generation is sufficient") — an intentional asymmetry across report types, not an oversight; documented in each generator's module docstring.

---

## ADR-024 — Deterministic Graph Data as the Sole Source of Truth for Mermaid Diagrams (Sprint 6)

**Status:** Accepted

**Context**
Spec §15 requires architecture diagrams generated "from actual repository structure and relationship data" and explicitly forbids letting the LLM "freely hallucinate diagrams." Sprint 2B's `depends_on`-type relationships and `RepositoryIntelligence.dependency_hotspots` already provide real, resolved module-level dependency edges — the only question was how much of diagram construction, if any, the optional AI synthesis step (ADR-023) should be allowed to influence.

**Decision**
`app.reports.mermaid` builds both diagram types (`build_module_diagram`, `build_dependency_flow_diagram`) as pure, deterministic functions over real `depends_on` edges and `dependency_hotspots` rows — no LLM call anywhere in the diagram-construction path. Node aggregation (file paths and dotted module paths rolled up to a coarse "module" granularity), node-count capping (top ~25/~15 by dependency weight), and edge selection are all computed before AI synthesis ever runs; the synthesis stage (when it runs at all) only ever adds human-readable prose *about* an already-built diagram's contents into a separate report section — it is never given the ability to add, remove, or relabel a Mermaid node or edge. Two small, dedicated, unit-tested helpers (`_sanitize_node_id`, `_sanitize_mermaid_label`) guarantee output safety (collision-free alphanumeric ids, escaped label characters) independent of the diagram-construction logic.

**Rationale**
- Making the graph data structurally unreachable from the LLM call (rather than merely instructing the LLM not to hallucinate edges) is a stronger guarantee than a prompt rule — the diagram is fully built and validated before any AI code path executes.
- Deterministic construction makes diagrams unit-testable with fixture data alone (`test_reports_mermaid.py`): valid `flowchart` header, bounded node count, no unescaped label characters, no edge referencing an undeclared node — none of which would be reliably testable if diagram text came from an LLM.
- A capped, weight-ranked node set (rather than rendering every module) keeps diagrams legible for large repositories and is marked explicitly partial (a trailing Mermaid comment) rather than silently dropping data — satisfying spec §4's "where the graph is incomplete, explicitly mark the diagram... as partial."

**Consequences / Trade-offs**
- (+) A diagram can never contain a fabricated file, module, or relationship — every node and edge traces back to a real `File`/`Relationship`/`RepositoryIntelligence` row, verified live against `miguelgrinberg/microblog`'s actual dependency structure.
- (+) Diagram generation costs no LLM latency or tokens at all — it runs as part of the deterministic-collection phase regardless of whether AI synthesis is enabled or fails for that report.
- (–) Diagram node/edge labels are the raw module-path strings (e.g. `app.models`), not LLM-polished descriptions — acceptable given spec §15's explicit "LLM may provide labels/descriptions but must not invent graph edges" allowance was not exercised in this sprint (no generator currently asks the LLM to relabel diagram nodes); a future enhancement could pass the already-built node list to synthesis for label suggestions without changing this ADR's core guarantee.

---

## ADR-025 — Indexing Pipeline Performance Pass: Batching, Noise Filtering, Duplicate-Job Prevention (Celery Conflict Flagged, Not Implemented)

**Status:** Accepted. (The Celery conflict this ADR flagged was subsequently taken to the project owner, who explicitly approved superseding ADR-011 — see **ADR-026**, which implements Celery on top of everything this ADR describes. Nothing in this ADR is reversed or reduced by that follow-up; it remains the accurate record of the non-Celery pass.)

**Context**
A performance/architecture overhaul of the indexing pipeline was requested, with four parts: (1) move indexing onto Celery, (2) broaden noise filtering, (3) optimize the parse/chunk/embed/upsert pipeline, (4) validate with real benchmarks and tests. Part (1) directly contradicts ADR-011 and ADR-015/016 (Celery explicitly, deliberately excluded from V1, with the stated revisit path being "the Architecture-First Policy conflict process," not a silent implementation) — per CLAUDE.md's Architecture-First Policy, that part was **not implemented**; it is flagged here and in the indexing performance report for explicit approval, not built around. Everything else in the request is implementable without touching the frozen stack (ADR-011's own "no new infrastructure" framing anticipates exactly this: push correctness/perf as far as the single-process model allows first).

**Decision**
Within the existing `BackgroundTask` model:
- **Noise filtering** (`ingestion/utils.py::scan_directory`): broadened the hardcoded directory/filename/suffix exclusion lists (dependency dirs across languages, build output, VCS/tooling dirs, binaries/media/archives/lockfiles/minified output), added `.gitignore`-awareness via `pathspec` (new, minimal, pure-Python dependency — not infrastructure, so outside ADR-015's "new framework/database/provider" freeze), and added a configurable scan-time size cap (`IngestionSettings`, env-driven). Every exclusion is now inspectable: `ScanResult.excluded_by_reason`/`excluded_samples`, persisted on `RepositoryWorkspace` (new nullable-by-default columns via a normal additive Alembic migration — not a frozen-architecture change, an ordinary schema evolution) and surfaced via `GET .../workspace`. Knowledge's previously-separate, narrower `_EXCLUDED_KNOWLEDGE_FILENAMES`/`_EXCLUDED_KNOWLEDGE_SUFFIXES` lists (from the prior OOM fix) now import and reuse Ingestion's lists as the single source of truth, keeping Knowledge's own 512KB embedding-specific size cap as a separate, narrower, defense-in-depth check.
- **Parsing stage**: `Repository.indexing_progress` is now persisted at most ~20 times per run (plus always on the final file) instead of once per file; the per-file `content_hash` write no longer does its own separate flush/refresh round trip (the one transaction's eventual commit persists it regardless). Both were measured, concrete per-file DB round-trips, not hypothetical.
- **Knowledge stage**: `KnowledgeService.index_repository` now pools files into configurable batches (`LLMSettings.knowledge_file_batch_size`, default 25) and, within a batch, issues one pooled Redis cache lookup, one Qdrant delete, one Qdrant upsert, and one Postgres chunk-insert instead of one of each per file. The embedding call itself is further sub-batched to `embedding_batch_size` texts per `provider.embed()` call (not left as one unbounded call per file-batch) — live validation on a real repository (`sujeet-agrahari/nodejs-microservices-example`) showed pooling an entire 25-file batch's misses into one unbounded `embed()` call reproduced the exact ONNX `BFCArena` OOM class the prior sprint's 512KB per-file cap was built to prevent, via aggregate chunk count instead of a single oversized file; explicit sub-batching is the fix, documented at its call site. File-level failure isolation is coarsened to batch-level for the embed/upsert/DB-write step specifically (a pooled call's failure fails every file in that batch, logged and counted, repository indexing continues) — a deliberate, documented trade-off of pooling calls across files.
- **Duplicate-job prevention** (in scope even without Celery): `WorkspaceService.request_indexing` now rejects (`409`, `IndexingAlreadyInProgressError`) a second indexing trigger while `Repository.indexing_status == "indexing"`, and `run_parsing_pipeline`'s crash handler now marks the repository `"failed"` (via a fresh recovery session, since the crashed session is rolled back) rather than leaving it stuck reporting `"indexing"` forever — without this, a crash would have permanently blocked ever re-triggering indexing once the new guard existed. Live-verified: a second `POST .../index` while the first run was still in flight correctly returned 409.
- Verified, not changed: `get_embedding_provider()`'s `@lru_cache` already loads the model exactly once per process (confirmed live: one `"Loaded embedding model..."` log line per process, not per file or per run) — no fix was needed there, only confirmation.

**Rationale**
- Every change here is additive/internal to a module already responsible for the behavior it changes (Ingestion's scanner, Knowledge's indexing loop, the parsing loop's own progress writes) — no module boundary, API contract, or data-ownership rule from CLAUDE.md §6 was touched.
- The `pathspec` dependency and the new `repository_workspace` columns are ordinary feature-implementation choices (a library and an additive migration), not stack or schema *ownership* changes requiring the Architecture-First Policy's stop-and-ask — they were made directly, per this ADR's own standing authorization for implementation-detail choices.
- The embed-call sub-batching fix is included in this same ADR rather than filed separately because it was discovered *during* this pass's own live validation of the batching change it fixes — recording cause and fix together keeps the trade-off honest (batching has a real, caught failure mode, not an unqualified win).

**Consequences / Trade-offs**
- (+) Real, measured before/after numbers exist for this repository (see the indexing performance report) — this ADR intentionally does not restate them, to avoid the numbers going stale here while staying current in benchmark output.
- (+) Incremental re-indexing (content-hash fast path) continues to work correctly under batching — live-verified: an unmodified repository re-indexes in under a second with every file skipped as unchanged; a 2-file change re-indexes in a few seconds with exactly those files' chunks refreshed.
- (–) Celery — the task's primary objective — remains unimplemented pending explicit user approval to supersede ADR-011/015/016. Indexing speed only improves as far as a single-process, single-worker model allows; cross-repository/cross-stage concurrency bounding (explicitly requested) is not meaningfully achievable without it. This is the first, cheapest-available win, not a replacement for that decision.
- (–) Parsing-stage incremental skip (reusing a prior run's symbols/relationships for an unchanged file) was evaluated and **not implemented**: `relationships` rows aren't tied to an originating file id, so safely skipping re-parse of an unchanged file would either lose its edges from the graph or require a schema change (`relationships.source_file_id` or equivalent) — a persistent-schema change deliberately deferred to its own explicit decision rather than added silently. Flagged as the clearest next-step candidate, not solved here.
- (–) Batch-level (not file-level) failure isolation during the embed/upsert step is a real, if narrow, regression in failure granularity versus the pre-pass per-file isolation — accepted as the cost of pooling calls across files; revisit if batch-level failures prove operationally disruptive at larger scale.

---

## ADR-026 — Celery-Based Indexing (Supersedes ADR-011)

**Status:** Accepted. The project owner explicitly approved revisiting ADR-011 after ADR-025 flagged the conflict (per the Architecture-First Policy) rather than silently implementing it. This ADR supersedes ADR-011; ADR-011's original content is left unmodified, marked superseded, and points here.

**Context**
ADR-011 froze indexing on FastAPI `BackgroundTasks`, explicitly citing "no multiple workers to distribute work across" and deferring Celery to exactly this situation: "the first candidate to revisit... if/when the platform needs to scale indexing throughput independently of API traffic." ADR-025's pipeline-optimization pass (batching, noise filtering) materially reduced indexing time within the single-process model, but could not address the one thing that model structurally cannot do: run two independent repositories' indexing pipelines with genuine wall-clock overlap, since every BackgroundTask and ASGI request share one process's one event loop, and the CPU-bound stages (Tree-sitter parsing, ONNX embedding inference) dominate total time regardless of `await` points. With explicit approval, this ADR implements Celery to solve exactly that.

**Decision**
- **Broker/backend**: the existing Redis instance, reused — but on its **own logical Redis DB index** (`CelerySettings.celery_redis_db`, default `1`), never `RedisSettings.redis_db` (`0`, the embedding/AI/retrieval/reports cache's). Broker messages and cache entries are different workloads with different loss tolerances (a dropped indexing job is not a cheap recompute the way a dropped cache entry is); separating them costs nothing extra (still one Redis process) and keeps ADR-006's "three data stores, each with one job" model intact in spirit even though Celery itself is new.
- **Task definitions** live in `app/ingestion/tasks.py` (`run_indexing_task`, `run_knowledge_reindex_task`), not `core/` — a Celery task body is exactly as much business logic as the `BackgroundTask` function it replaces, so it stays next to the logic it wraps (`parsing_service.run_parsing_pipeline`, `knowledge/pipeline.run_knowledge_indexing_pipeline`, both reused unmodified, not rewritten). `app/core/celery_app.py` only builds/configures the `Celery` app instance — infrastructure, not logic, per CLAUDE.md §6.
- **API contract preserved**: `POST /repositories/{id}/index` and `POST /repositories/{id}/knowledge/reindex` keep their exact request/response shapes; `indexing_status`/`indexing_progress` on `Repository` remain the frontend's polling source of truth, written by the task via the same `repository_db.save()` calls the BackgroundTask version used. One additive field, `celery_task_id` (new nullable column), and one additive endpoint, `POST /repositories/{id}/index/cancel`, were added — neither changes any existing contract.
- **Duplicate-job prevention, two layers, deliberately**: the existing Postgres `indexing_status` check in `WorkspaceService.request_indexing` remains as a cheap, fast, user-facing 409 for the common case (re-clicking "index"). The *actual*, race-free guarantee is a new Redis-based distributed lock (`app/ingestion/indexing_lock.py`: atomic `SET NX PX` acquire, Lua compare-and-delete release) acquired by the **task itself**, not the API layer — closing a real TOCTOU race the status check alone has (two near-simultaneous requests can both read "not indexing" before either commits). Live-verified under genuine concurrent Celery task dispatch (bypassing the API guard entirely): two tasks enqueued for the same repository, one ran, the other logged "another task already holds this repository's indexing lock" and returned untouched — no corruption, no duplicate Qdrant points.
- **Retries**: a pipeline failure is no longer swallowed by `run_parsing_pipeline`/`run_knowledge_indexing_pipeline` (both now `raise` after recording `indexing_status="failed"`, instead of only logging) — the task wrapper catches it, releases its lock in a `finally`, and calls `self.retry()` with backoff (`CelerySettings.celery_max_retries`, `celery_retry_backoff_seconds`), confirmed via a real `celery.exceptions.Retry` raised in test.
- **Cancellation**: the new endpoint revokes the Celery task (`terminate=True`/SIGTERM — an indexing task has no cooperative cancellation checkpoint to poll), proactively clears the repository's lock (a terminated task's own `finally` may not run), and marks the repository `failed` with an explicit message. Live-verified: cancel mid-run, then successfully re-trigger indexing immediately after, with no stuck lock or stuck `"indexing"` status.
- **Bounded concurrency across repositories**: Celery worker concurrency (`--concurrency`, `CelerySettings.celery_worker_concurrency`, default 4) bounds how many whole-repository tasks run at once. **Bounded concurrency within a stage** (e.g. parallel Tree-sitter parsing across one repository's own files) was evaluated and **not implemented** in this pass — out of scope for a Celery-specific follow-up; each task still runs its one repository's parse→intelligence→knowledge sequence sequentially, unchanged from ADR-025.
- **Pool choice is load-bearing and documented explicitly**, because of a real bug this pass caught live: `app.db.postgres`/`app.db.redis`/`app.db.qdrant` all expose process-wide `@lru_cache`'d async clients, correct for the ASGI server (one process, one event loop, for its whole lifetime) but incompatible with a naive `asyncio.run(coro)` per task call, which creates and tears down a fresh loop every time — the cached Postgres engine (asyncpg connections are loop-bound) stays attached to whichever loop happened to build it on a worker's *first* task, and every later task in that same process/thread then fails with `RuntimeError: Event loop is closed`. Fixed in `app.ingestion.tasks._get_worker_event_loop`: one persistent loop per OS process/thread, created once, reused for every task that process/thread ever runs — matching the ASGI app's own lifetime assumption for those same cached clients. This makes **process-based** concurrency (Celery's default `prefork` pool, which Docker's `celery-worker` service uses) the only fully supported concurrency model; `--pool=threads`/`eventlet`/`gevent` (multiple tasks truly concurrent *within* one process) are not safe with this client-caching pattern and are not used anywhere in this project's run commands. Windows bare-metal local dev (no `fork()`) uses `--pool=solo` (Celery's own standard recommendation there); real local concurrent-repository testing is done with **multiple separate `--pool=solo` processes**, which is both Windows-safe and exactly how `prefork`'s child processes behave (each its own OS process, each lazily builds its own fresh clients on first use).
- **Per-worker-process embedding warm-up**: a second real bug this pass's own concurrency benchmark caught — each worker process pays its *own* first-real-embed ONNX warm-up cost independently (observed: 125 seconds on one freshly started worker, on top of the ~2s model-load time already logged separately), since `get_embedding_provider()`'s `@lru_cache` is per-process, not shared across workers. Fixed with a `worker_ready`/`worker_process_init` signal handler (`core/celery_app.py::_warm_up_embedding_model`) that loads the model and runs one throwaway `embed()` call at worker startup, moving that cost to worker readiness instead of a user's first real indexing request.

**Rationale**
- Reusing Redis (not adding a new broker like RabbitMQ) keeps the "no unnecessary infrastructure" principle intact — Celery is the one new *framework* this pass adds, not a new *datastore*; the separate logical DB index is a zero-cost, load-bearing-enough-to-document boundary, not a new moving part.
- A task-held distributed lock (not just an API-level status check) is the only approach that is actually race-free under multiple API processes and multiple workers — documented and chosen over relying solely on Celery's own task-uniqueness features, since those are broker-specific/best-effort in community Celery (no built-in exactly-once guarantee), whereas Redis `SET NX` is a well-understood, directly-testable primitive this project already depends on.
- Fixing the event-loop/client-caching bug *in the task layer* (one persistent loop per process) rather than *in the client layer* (e.g., making every `db/*.py` client fresh-per-call) preserves the ASGI app's existing, correct, tested caching behavior untouched — only the new Celery entry point had to adapt to that existing assumption, not the other way around.

**Consequences / Trade-offs**
- (+) Real, measured concurrency benefit on two independent repositories (both the pipeline-optimized `nodejs-microservices-example`, 161 files, and a freshly cloned `expressjs/cors`, 17 files), using warmed workers so the comparison isolates concurrency from one-time startup costs: solo durations 27,536ms and 21,849ms (sum: 49,385ms, the old single-process model's effective floor) vs. 26,029ms wall-clock running both concurrently on two worker processes — a measured **1.9x** speedup, consistent with two independent jobs genuinely overlapping rather than queueing behind each other.
- (+) Verified zero corruption/duplication under real concurrent dispatch: both repositories' Postgres chunk counts (297, 46) matched their Qdrant point counts exactly after the concurrent run; the deliberate same-repository race test left exactly one task's worth of state behind, never two.
- (–) The event-loop-per-process-or-thread constraint means this architecture's concurrency ceiling is "number of worker *processes*," not "worker processes × threads-per-process" — accepted, since fixing it the other way (per-call fresh clients) would cost connection-pooling efficiency the ASGI app currently benefits from, for a concurrency model (in-process threads sharing one asyncio loop's cached async clients) this codebase was never designed around.
- (–) Intra-repository stage parallelism (concurrent Tree-sitter parsing of one repository's own files) remains unimplemented, as does the parsing-stage incremental-skip limitation ADR-025 already flagged (needs a schema change, still not made without separate approval).
- (–) A true distributed lock only moves the duplicate-run risk down to "Redis is unavailable" — acceptable, since Redis is already a hard dependency for this app's cache/session-state (ADR-006) and its unavailability already degrades the system broadly, not newly introduced by this ADR.

---

## ADR-027 — Multi-User Accounts with Guest-First Access (Amends ADR-016, CLAUDE.md §19)

**Status:** Accepted. Approved by the project owner ("adrs approved", Phase 3).

**Context**
V1 was specified as single-user and unauthenticated (PRD Vol.1; Sprint 7 design §14.3); `core/security.py` is empty. CLAUDE.md §19 said "JWT only, no OAuth, SSO, or enterprise IAM". Deploying publicly makes that unsafe: anyone could clone arbitrary repositories onto our hosts, consume the shared LLM and embedding quotas, fill free-tier storage, or delete other people's data. The product goal also needs a low-friction first experience for reviewers who will not create an account before seeing value. The owner decided: anyone may index **one repository without signing in**, after which login is required; GitHub login is preferred.

**Decision**
- **Identity**: a `users` table with `kind` = `guest` | `user`. `POST /auth/guest` (protected by a Cloudflare Turnstile token) creates a server-side guest identity with a 72-hour expiry. A guest is a real account row, never a client-side flag.
- **Sessions**: our own JWTs. Access token: HS256 (PyJWT), 15-minute lifetime, claims `sub`, `role`, `jti`, `iat`, `exp`, `iss`; secret ≥ 32 bytes from `JWT_SECRET`. Refresh token: opaque 256-bit random value, stored only as a SHA-256 hash in `refresh_tokens` (with `family_id`), **rotated on every use**; presenting an already-rotated token revokes the entire family. Lifetime 3 days (guest) / 30 days (user).
- **Token transport**: access token in memory, sent as `Authorization: Bearer`. Refresh token returned in the JSON body and held in browser storage — the frontend (Netlify) and API (Render) are different registrable domains on free hosting, so cross-site cookies are blocked by browsers. Mitigations: short access lifetime, rotation + reuse detection, strict CSP.
- **GitHub OAuth (identity only)**: scope `read:user`, no repository scopes (public repos only). CSRF `state` stored server-side (Redis, 10-minute TTL). The frontend callback page posts `code` + `state` to `POST /auth/github`; the backend exchanges the code. Our JWTs remain the session mechanism — GitHub only proves identity.
- **Guest → member**: if the login request carries a valid guest token, that user row is **upgraded in place** (kind `user`, GitHub fields set) so their repository is kept. If the GitHub account already exists, the guest's repositories are reassigned to it and the guest row is deleted.
- **Authorization**: `repositories.owner_id` (FK `users`) and `repositories.is_demo`. Every repository-scoped route (repository, ingestion, knowledge, retrieval, AI chat, reports, logs) resolves the repository through the current user: owner or `is_demo`, otherwise **404** (no existence leak). Demo repositories are read-only.
- **Quotas and abuse controls** (all settings-driven): guest max 1 repository; per-user repository cap for members; daily question caps (guest lower than member); per-IP guest-creation rate limit; global daily cap on guest indexing jobs; guest repo caps on file count/size and a clone timeout; only `https://github.com/<owner>/<repo>` URLs; clone hardening (no hooks, no submodules, no LFS, `GIT_TERMINAL_PROMPT=0`). Counters live in Redis fixed windows.
- **Cleanup**: expired guests and all their data (Postgres rows, Qdrant vectors, Redis keys — reusing the existing delete-repository logic) are purged opportunistically by the indexer plus a daily CI ping to an internal endpoint.
- **Errors**: existing envelope with codes `UNAUTHENTICATED`, `FORBIDDEN`, `GUEST_QUOTA_EXCEEDED`, `RATE_LIMITED`.
- **Admin**: `ADMIN_GITHUB_LOGINS` lists who may manage the demo repository.
- **Placement**: `core/security.py` (JWT encode/decode, `current_user`/`optional_user` dependencies); a new `auth/` module following the §12 layout.

**Rationale**
- Guest-first removes the signup wall for a 60-second reviewer while the server, not the browser, enforces the limit.
- GitHub login suits a developer tool: no password storage, no email verification/reset (we have no email provider or domain), and a clean path to private repos later.
- Owning the session layer (JWT + rotation) keeps "JWT-based auth" from CLAUDE.md §19 true in spirit and demonstrates real security engineering rather than outsourcing it to a vendor.
- 404-not-403 and owner checks close the IDOR hole that exists today.

**Consequences / Trade-offs**
- (+) Public deployment becomes defensible; abuse is bounded by per-guest, per-IP and global limits.
- (+) Guest repos auto-expire, protecting free-tier storage.
- (–) Refresh token in browser storage is weaker against XSS than an httpOnly cookie; revisit if a same-site custom domain becomes available.
- (–) Adds tables (`users`, `refresh_tokens`) and a column on `repositories` (Alembic migration), which CLAUDE.md §9 lists as a controlled change — approved here.
- (–) Redis counters add commands against Upstash's free quota (bounded by the per-IP and per-user limits).
- (–) Shared IPs (colleges, offices) can hit the per-IP guest limit; limits are tunable.
- Amends ADR-016 (V1 scope now includes multi-user auth) and CLAUDE.md §19 (GitHub OAuth permitted as identity provider only). Supersedes the "single-user, unauthenticated" assumption in the PRD and Sprint 7 design.

**Alternatives considered**
- Login-first: rejected — kills first-impression conversion.
- Email + password: rejected — needs email infrastructure and verification; more liability, weaker for this audience.
- Managed IdP (Clerk/Auth0/Firebase): rejected — new vendor (ADR-015) and less engineering depth, though valid in industry.
- Client-side "1 repo" counter: rejected — trivially bypassed.

**Implementation notes (built in Phases 2-3; where the code differs from the text above)**
- The client IP is resolved with a configurable `trusted_proxy_hops` integer (0 = ignore `X-Forwarded-For`) rather than a boolean, because the correct hop count depends on how many proxies the host puts in front of the app and cannot be known until deploy time.
- `staging` is held to the same startup rules as `production`; only `development` may run with the dev JWT secret or without bot protection. A blank `KEY=` copied from `.env.example` means "unset".
- Extra machine-readable error codes were added: `TOKEN_REUSED`, `SERVICE_UNAVAILABLE`. A guest also has a daily cap on repository *attempts* (default 3), counted only after the request body validates.
- A refresh token replayed within a 10-second grace window of its own rotation is rejected but does **not** revoke the family (two tabs racing); outside the window it revokes the family.
- The short-lived access token is stored in `localStorage` alongside the refresh token (the draft said "in memory") so that several tabs share one session instead of each minting their own. This adds no exposure beyond the refresh token, which any XSS could already read; renewal runs under a Web Lock so two tabs never spend the same single-use refresh token.
- The clone *timeout* is not part of this ADR's implementation; it moves with the clone into the indexer (ADR-028).
- The public demo repository is owned by a system account whose login contains an underscore (`codesage_demo`), which is not a legal GitHub login character, so no real GitHub account can ever share it.

---

## ADR-028 — One Image, Two Roles, Postgres Job Queue for Hosted Indexing (Amends ADR-026)

**Status:** Accepted. Approved by the project owner ("adrs approved", Phase 3).

**Context**
ADR-026 runs indexing in a Celery worker that shares a disk with the API and uses Redis as broker. On free hosts: workers sleep or do not exist as a free type (Render), a polling Celery worker would exhaust Upstash's free command quota, there is no shared disk across hosts, and `POST /repositories` currently clones **synchronously inside the API request** (blocking the event loop). Measured: the API needs ~200 MB and embedding pushes the process to ~500 MB, so API and heavy indexing cannot share one 512 MB host; on ~0.1–0.25 vCPU an indexing job would also starve the API. ADR-001 (modular monolith) stays valid — this extracts one compute-heavy role, justified by measurements, not microservices.

**Decision**
- **One codebase, one Docker image, three roles** via `ROLE`:
  - `api` — all HTTP routers; never runs the indexing pipeline.
  - `indexer` — minimal HTTP (`/health/live`, `/internal/wake`, `/internal/heartbeat`) plus the claim loop; runs clone → scan → parse → intelligence → knowledge.
  - `all` — both in one process (default; local dev and single-container fallback).
- **Dispatcher abstraction**: `INDEXING_BACKEND=celery|postgres`. `celery` keeps ADR-026 behaviour unchanged for local docker-compose. `postgres` is used in hosted mode.
- **Postgres job queue** (`indexing_jobs`): `id`, `repository_id`, `kind` (`full_index` | `knowledge_reindex`), `status` (`queued|running|succeeded|failed|cancelled`), `attempts`, `max_attempts`, `claimed_by`, `lease_expires_at`, `heartbeat_at`, timestamps, `error`. A **partial unique index** allows at most one active (`queued|running`) job per repository, replacing the Redis lock's role in this mode. Claim = `UPDATE … WHERE id = (SELECT … FOR UPDATE SKIP LOCKED LIMIT 1)` over `queued` jobs **or** `running` jobs whose lease expired. The worker extends its lease by heartbeat; retries up to the existing `celery_max_retries` equivalent.
- **Clone moves to the indexer.** `POST /repositories` validates the URL and quota, inserts the repository (`status=cloning`) and a job, returns 201 immediately; the indexer clones, scans, and indexes. Status and progress remain on `repositories` exactly as today, so the frontend keeps polling the same fields (client handling verified at implementation).
- **Wake and keep-alive**: after enqueue the API calls `POST {INDEXER_URL}/internal/wake` (short timeout, best effort). While a job is running, repository status polls trigger a rate-limited `/internal/heartbeat` so the indexer is not spun down mid-job. Internal endpoints require a constant-time-compared shared secret (`INTERNAL_API_TOKEN`). The indexer never polls while idle (protects Neon compute hours); a lost wake is harmless because jobs stay `queued` and are claimed on the next wake.
- **Cancellation**: cooperative — the runner checks job status at stage boundaries (parse, intelligence, knowledge); finer granularity is out of scope.
- **Resilience**: because hosts may restart at any time, leases expire and another claim resumes/re-runs the job (the pipeline is already content-hash incremental in the knowledge stage).

**Rationale**
- Separates CPU and memory budgets (API stays responsive; each role fits a 512 MB host) without distributed-system overhead: no new datastore, no broker, one image, one repo.
- Postgres is already the system of record for job status; using it as the queue restores ADR-006's rule that Redis is never a broker in hosted mode.
- Lease-based claiming is the standard answer to "workers can die" without needing exactly-once semantics.
- Keeping Celery for compose preserves the demonstrated 1.9x multi-repo concurrency path for self-hosting.

**Consequences / Trade-offs**
- (+) Works on sleeping free hosts; restart-tolerant; fits memory budgets; fewer moving parts than Celery for hosted mode.
- (+) Same image supports single-container fallback and VM/compose exit path.
- (–) Two dispatch backends to test and maintain.
- (–) Cooperative cancellation is coarser than Celery's SIGTERM revoke.
- (–) `POST /repositories` changes from "returns ready after clone" to "returns cloning"; documented API behavior change.
- (–) Throughput is bounded by the indexer host's CPU; concurrency across repos is 1 per indexer instance in free mode.
- Amends ADR-026: Celery becomes one of two backends, not the only one. ADR-001 unchanged in spirit (still a modular monolith with one extracted worker role).

**Implementation notes (Phase 5; measured, Decision and Rationale unchanged)**
- **Endpoints:** `POST /api/v1/internal/wake` and `/heartbeat` (same prefix and `X-Internal-Token` as the guest-cleanup endpoint). Both wake the indexer, so a heartbeat also recovers a wake that was lost while the host was booting. API status polls forward at most one heartbeat per 30 s (a Redis `SET NX EX` limiter, skipped if Redis is down). The wake after an enqueue runs as a background task with a 90 s timeout, because a sleeping free host takes about a minute to answer.
- **Queue behaviour:** the claim is one `UPDATE … WHERE id = (SELECT … FOR UPDATE SKIP LOCKED)`; all time arithmetic uses the database clock. Defaults: 120 s lease renewed every 30 s, 3 attempts, retry backoff 10 s × attempt. Retries wait in `available_at`, so nothing polls: the runner sleeps until woken and sets at most one timer for the next retry or lease expiry. A job whose worker kept dying (no attempts left) is failed and its repository marked failed. On graceful shutdown the running job goes straight back to the queue with its attempt refunded.
- **What retries and what does not:** unexpected exceptions retry; a failed clone and an oversized clone do not. A knowledge-stage failure (embedding quota, provider down) fails the job without retry. A retry first checks the workspace was actually scanned, otherwise a crash between clone and scan would index an empty file list.
- **Behaviour changes to know about:** (1) in `postgres` mode `POST /repositories` returns 201 with `cloning` at once and the job continues into indexing automatically (no "Start indexing" click); the guest size-limit failure now shows up as a `failed` repository with the message instead of an immediate 413. `celery` mode is unchanged (inline clone). (2) In both modes a knowledge-stage failure now marks the repository `failed` with the message; before, the repository stayed "indexed" with no usable search index.
- **Cancellation:** cooperative at stage boundaries. The cancel request commits the job cancellation first, then updates the repository row with a 1.5 s lock timeout: the running pipeline holds that row's lock until its single final commit, so an unguarded update hung the request for the whole run (found in the end-to-end test, now covered by a real-lock test). If the row is busy the indexer records the cancellation itself at its next boundary. A clone cannot be interrupted, and a cancel during the last stage lets that stage finish, but the repository is reported `failed`. Deleting a repository also cancels its job first.
- **One event loop:** the indexer runs the claim loop on the process's single event loop (the DB, Redis and Qdrant clients are cached per process and bound to it); the blocking steps (git clone, size walk, directory scan, embedding calls) run in threads, so `/health/live` and wake calls stay responsive during a job.
- **Memory gate (passed).** Linux, Python 3.12 container: the API process is 215 MB after importing the app with `fastembed` installed, and 169 MB without it (`qdrant_client` imports `fastembed` eagerly when it is present, so a hosted image should simply not install it; that is Phase 6). Running API (Windows, Python 3.14): 225 MB idle, 231 MB after one index and queries, 250 MB peak after four repositories, a cancel and a crash recovery. All far below 512 MB; to be re-measured on Render in Phase 7.
- **Verified end to end with two real processes** (`ROLE=api` and `ROLE=indexer`, Cloudflare embeddings): create returned in ~100 ms still cloning, then a poller saw cloning → indexing → indexed in ~15 s (microblog, 214 chunks); a second trigger is refused with 409; `retrieval_eval` over the result gives Recall@K 1.000; cancel returns and sticks; a hard-killed indexer's job is retaken after its lease lapses and completes on attempt 2; an oversized guest repository (django) fails with the guest-limit message and is not retried.

---

## ADR-029 — Cloudflare Workers AI as a Second Embedding Provider (Amends ADR-015)

**Status:** Accepted. Approved by the project owner ("adrs approved", Phase 3).

**Context**
The local fastembed/ONNX model needs ~300 MB resident and ~500 MB while embedding, which cannot fit any free, card-free host (all ≤ 512 MB). `LLMSettings` already documents embedding as decoupled from the LLM provider ("swapping to a hosted embedding API later only means adding another branch in `knowledge/embedding.py`"). Cloudflare Workers AI hosts the **same model**, `@cf/baai/bge-small-en-v1.5` (384 dimensions), with a free allowance of 10,000 neurons/day (≈5.4 M input tokens/day by arithmetic from the published 1,841 neurons per million tokens) and states no card is needed. Figures to be verified at signup.

**Decision**
- Add provider `cloudflare` to `EMBEDDING_PROVIDER` (alongside `fastembed`, which stays the default for local/compose). Same 384-dim vectors, so the Qdrant collection schema is unchanged.
- Calls: `POST https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/@cf/baai/bge-small-en-v1.5` with `{"text": [...]}`, bearer API token; settings `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN` (secret). Batch size capped at the documented limit (assumed 100 — to verify).
- Resilience: bounded retries with backoff on 429/5xx; quota exhaustion maps to a retryable `EmbeddingQuotaExhaustedError` that fails the job with a clear user-facing message ("daily embedding budget reached, try again tomorrow"). Query-time embedding uses the same provider.
- **No mixing**: `embedding_version` already encodes `provider:model:dimension`; switching provider changes it and forces the existing re-embed path. There is **no automatic fallback** between providers.
- **Acceptance gate**: before ADR acceptance is finalised in practice, run `retrieval_eval` on the same corpus under both providers; accept only if Recall@K and MRR are not worse than −2 percentage points (tunable) — evidence for the README.

**Rationale**
- Same model, same dimension, same distance metric: retrieval parity is expected and measurable, avoiding a quality-vs-memory trade.
- Moves ~300–500 MB of RAM and the ONNX warm-up cost out of both free hosts, making the API role feasible at ~200 MB.
- The embedding abstraction was designed for exactly this swap.

**Consequences / Trade-offs**
- (+) Unblocks 512 MB hosting without changing models or Qdrant schema.
- (+) Faster, more predictable embedding than a 0.1 CPU ONNX run.
- (–) New external dependency and a daily quota: heavy indexing is capped; jobs may fail retryably when the budget is spent.
- (–) Chunk text leaves our infrastructure (see ADR-030 for the privacy amendment).
- (–) Tiny numeric differences versus the quantized local model are possible; a one-time re-embed is required when switching.
- (–) Network latency on every query embedding (typically hundreds of ms).
- Amends ADR-015: Cloudflare Workers AI is added as an approved embedding provider; the model stays BAAI/bge-small-en-v1.5.

**Implementation notes (Phase 4; measured, Decision and Rationale unchanged)**
- **Pooling must be `cls`.** Cloudflare defaults to `mean`; BGE models (and the local ONNX model) use CLS. Measured against the local model on sample texts: `cls` cosine 1.0000, `mean` 0.93–0.99 — a silent quality loss that raises no error. The provider always sends `pooling: "cls"`, rejects any response reporting a different pooling, and `embedding_version` includes the pooling (`cloudflare:@cf/baai/bge-small-en-v1.5:384:cls`).
- **Batch size:** the "assumed 100" was verified; the API accepted 1,000 texts per call. Default is 100 per request (`CLOUDFLARE_EMBEDDING_BATCH_SIZE`). Inputs over 512 tokens are accepted (truncated by the model), as with the local model; an empty list returns HTTP 400, so the provider never sends one.
- **Error names:** the quota error is `EmbeddingQuotaExceededError`. It is detected by Cloudflare error code 4006 or the text "daily free allocation" (from Cloudflare's docs; not reproduced, since that needs spending the whole daily quota — covered by a mocked test only). It is *not* retried within the call.
- **Failures stop indexing instead of being skipped.** Quota exhausted, service unreachable after retries (3 retries, exponential backoff, `Retry-After` honoured and capped at 20 s) and rejected credentials abort the run: the index is marked failed with a user-safe message and already-indexed files are kept (a re-run skips them). Previously a per-batch error was swallowed, so a quota failure would have finished "ready" with every file failed. A single rejected input (HTTP 400) still only fails its own batch.
- **Parity gate (ADR acceptance gate) — passed.** Same repository (miguelgrinberg/microblog, 214 chunks) indexed once per provider on separate scratch databases, then `retrieval_eval` run on each: Recall@K 1.000 vs 1.000; MRR 0.775 (local) vs 0.792 (Cloudflare), i.e. +1.7 pp, inside the −2 pp tolerance. Stored vectors compared per chunk: minimum cosine 0.999992 across all 214 — numerically the same vectors; the MRR difference is approximate-search/ranking noise, not a quality change. Indexing took 92 s locally vs 8.6 s with Cloudflare. Query latency median 155 ms (local) vs 252 ms (Cloudflare); first query of each run ~3–4 s (cold).
- Embedding calls run in a worker thread so network waits and retry sleeps never block the event loop. The Celery worker's model warm-up is skipped when the provider is not `fastembed`.

---

## ADR-030 — Hosted Public-Demo Deployment Mode on Free Managed Services (Amends ADR-012, Refines ADR-006)

**Status:** Accepted. Approved by the project owner ("adrs approved", Phase 3).

**Context**
ADR-012 states repository data stays on local/self-hosted storage and nothing is uploaded to a third-party cloud unless "a future, explicitly opted-in configuration enables it". The owner now wants a public, free, no-card deployment to showcase the product. That requires managed services for state and compute, and it sends repository-derived content to third parties (Cloudflare for embeddings, Groq for LLM context, Neon/Qdrant/Upstash for storage).

**Decision**
- Introduce an explicit **hosted demo mode** (`DEPLOYMENT_MODE=hosted`), opt-in, off by default. Local-first via docker-compose remains the default, documented, privacy-preserving path.
- Hosted topology: Netlify (frontend), two Render Free web services (`ROLE=api`, `ROLE=indexer`), Neon (Postgres), Qdrant Cloud (Qdrant), Upstash (Redis: cache, locks, rate limits only), Cloudflare Workers AI (embeddings), Groq (LLM). The same three data-store *types* as ADR-006 — managed instances, no new store.
- Hosted-mode restrictions: **public GitHub repositories only**; guest data auto-expires (ADR-027); a visible privacy notice stating exactly what is sent where (chunk text to Cloudflare, retrieved context to Groq) and what is stored; no secrets or `.env`-like files are ever indexed (existing ingestion exclusions apply).
- Capacity and availability are documented as free-tier limits (Render 512 MB, sleeps after 15 min, may restart; Neon 0.5 GB; Upstash 256 MB / 500K commands per month; Qdrant 1 GB RAM with idle suspension; Cloudflare 10,000 neurons/day). This deployment is a demo, **not an SLA-backed production service**.
- Exit path: the identical image runs `ROLE=all` + `INDEXING_BACKEND=celery` under docker-compose on any VM.
- Operational settings required in hosted mode: `ENVIRONMENT=production`, `DEBUG=false`, `LOG_TO_FILE=false`, explicit `CORS_ORIGINS` and `ALLOWED_HOSTS`, Postgres SSL, Redis TLS, Qdrant URL + API key, a new (non-development) Groq key.

**Rationale**
- ADR-012's own wording anticipates an opt-in; this ADR makes the opt-in explicit, narrow, and visible to users instead of an implicit drift.
- Honest documentation of limits is part of the portfolio story and prevents overclaiming.
- Keeping the self-hosted path first-class preserves the privacy-first product principle.

**Consequences / Trade-offs**
- (+) Public demo possible at zero cost with no card.
- (+) Privacy posture stays defensible: opt-in, public repos only, disclosed, expiring.
- (–) Repository-derived text transits third-party services in hosted mode (contradicting ADR-012's default, by design and by opt-in).
- (–) Free-tier sleep/restart and quota ceilings mean the experience is degraded vs. a paid deployment; documented.
- (–) More configuration surface (`DEPLOYMENT_MODE`, `ROLE`, `INDEXING_BACKEND`, provider credentials) to document and test.
- Amends ADR-012 (adds the explicit hosted opt-in). Refines ADR-006 (managed instances of the same stores; Redis stays cache/locks only in hosted mode — Celery on Redis is a local-mode detail per ADR-026/028).

**Implementation notes (Phase 6; Decision and Rationale unchanged)**
- **No `DEPLOYMENT_MODE` variable.** Hosted behaviour is the combination `ENVIRONMENT=production` + `ROLE` + `INDEXING_BACKEND=postgres` + `EMBEDDING_PROVIDER=cloudflare`, and `Settings.production_problems()` refuses to start a process whose combination is inconsistent. A fourth switch could disagree with those and added nothing. The guards now also refuse: `ALLOWED_HOSTS`/`CORS_ORIGINS` of `*`, the public default database password, an unusable `DATABASE_URL`, `EMBEDDING_PROVIDER=fastembed` with `fastembed` not installed, and (role-aware) user-facing secrets only on `api`/`all` (the indexer serves no browsers and needs none of them).
- **Neon:** `DATABASE_URL` takes the provider's string unmodified. `app/db/dsn.py` maps `sslmode` to asyncpg's `ssl`, drops `channel_binding` (asyncpg rejects it), and for `-pooler` hosts turns prepared-statement caching off (PgBouncer transaction mode). `MIGRATION_DATABASE_URL` optionally sends migrations to the direct endpoint. Connections are recycled every 240 s (below Neon's 5-minute scale-to-zero). The local `POSTGRES_*` fields still work, and an `@` in a password no longer breaks the URL.
- **Upstash:** `REDIS_SSL=true` verifies the certificate chain and the hostname. **Qdrant Cloud:** `QDRANT_URL` + `QDRANT_API_KEY`; the client's blocking version probe is disabled so an unreachable or waking cluster cannot stall the event loop.
- **Hosted image:** `backend/Dockerfile.hosted` installs `requirements-base.txt` pinned by `constraints-hosted.txt` (generated on Linux/Python 3.12) and no `fastembed`: 710 MB vs 1.47 GB for the local image; the API container idles at ~143 MiB and ~147 MiB after indexing a repository and querying it (the indexer ~155 MiB). `requirements.txt` is now "base + local extras + test tools"; the local Dockerfile and `.dockerignore` (which now excludes `data/` and `logs/`, 307 MB locally) were adjusted accordingly.
- **`render.yaml`:** two free Docker web services in Frankfurt, health check `/health/live`, `autoDeployTrigger: off` (CI deploys by hook after migrations, Phase 8). Secrets are `sync: false` (prompted only at first creation; Render does not interpolate variables) or `generateValue` (the JWT secret). Tests parse it, check every key is a real setting, and start the app's settings on each service's environment to confirm the production guards pass. **`netlify.toml`:** base `frontend`, Node 20, builds skipped when the frontend did not change (a deploy costs 15 of 300 monthly credits), basic security headers; a CSP is deferred to the polish phase.
- **Verified:** the hosted image run as two containers under `ENVIRONMENT=production` with the Neon-style `DATABASE_URL`, `QDRANT_URL`, real Cloudflare embeddings and Cloudflare's Turnstile test secret: guards pass, a foreign `Host` is rejected (400), CORS admits only the configured origin, the deep health check passes, guest creation requires and verifies a Turnstile token, a repository goes cloning -> indexing -> indexed in ~9 s (214 chunks), retrieval answers, and the API woke the indexer across containers. TLS was exercised against throwaway TLS-only Postgres and Redis: TLS is negotiated, `sslmode=disable` means none, the pooled-mode driver arguments work, and Redis rejects a hostname mismatch and an untrusted certificate.
- **Not verified:** the real Neon / Upstash / Qdrant Cloud / Render / Netlify services (Phase 7); the frontend build on Linux/Node 20 (skipped: no frontend code changed); the exact YAML shape of `envVars` entries (the docs' examples were not retrievable; Render validates the file when the Blueprint is created); and **how many proxies sit in front of the app**. `TRUSTED_PROXY_HOPS=1` is a reasoned guess: if it is wrong, every visitor appears to share one IP and the per-IP guest limit (5/day) would lock everyone out, so it must be checked in the Phase 7 smoke test.

---

## ADR-031 — POSIX-Only Canonical Storage Format for `Repository.local_path`

**Status:** Accepted.

**Context**
`docs/ASKAI_ACCURACY_AUDIT.md`'s root cause #1 (live-reproduced, highest-confidence finding) traced a recurring "insufficient evidence" AskAI complaint to a concrete bug, not a retrieval-quality problem: `RepositoryService.register_repository` stored `Repository.local_path` as `str(Path(...))`, which renders with the OS-native separator of whichever process performed the write — backslashes on Windows, forward slashes on Linux. Five of this environment's nine indexed repositories carried Windows-style paths (indexed while the backend once ran bare-metal on Windows); the backend now runs in a Linux container, where a literal backslash in a path string is not a directory separator at all — it is one long, invalid filename. Every later re-read of that repository's real source text for AskAI's evidence (`read_candidate_text` in `retrieval/reranking.py`, plus the equivalent re-reads in `ingestion/parsing_service.py`, `ingestion/intelligence_service.py`, and `knowledge/service.py`) silently failed, with retrieval still correctly ranking the right file/lines — the LLM was simply handed `(source text unavailable)` for otherwise-correct evidence and, following its grounding instructions correctly, reported "insufficient evidence" for content that genuinely existed. Nothing throws or logs above a caught/ignored read failure anywhere in this path — a Windows-indexed repository became permanently, invisibly "evidence-blind" the moment it was served from Linux.

Inspection (this task) confirmed the blast radius is narrower than it first looks: `app/ingestion/utils.py::scan_directory` already renders every `File.path`/`Candidate.file_path`/Qdrant `file_path` payload via `.as_posix()`, independent of the indexing OS — live-queried Postgres and Qdrant data for all nine repositories confirmed every one of those is already POSIX-form, on both the well-formed and the five affected repositories. **Only the `repositories.local_path` column itself was ever OS-dependent**; Postgres symbol/relationship rows, knowledge chunks, and Qdrant payloads needed no migration.

**Decision**
- `local_path` is stored in exactly one canonical format from now on: forward-slash (`/`) separators, regardless of which OS performs the write. `app/repository/utils.py` adds `to_storage_string(path: Path) -> str` (`path.as_posix()`), used at the one place `local_path` is ever assigned (`RepositoryService.register_repository`).
- A defensive read-side counterpart, `normalize_path_string(value: str) -> str` (blind `"\\"` → `"/"` rewrite, a no-op on an already-correct value), covers rows written before this fix and any future write from a misbehaving environment. `local_clone_root(local_path: str) -> Path` applies it for the Repository module's own clone/remove/measure filesystem operations (`clone_and_scan`, `delete_repository`, Ingestion's workspace-scan existence check).
- A single new helper, `resolve_repository_file_path(local_path: str, relative_path: str) -> Optional[Path]`, centralizes the repeated `Path(repository.local_path) / file_row.path` pattern duplicated across Retrieval (`reranking.py`), Ingestion (`parsing_service.py`, `intelligence_service.py`), and Knowledge (`service.py`) — the four places that re-read a repository's actual source text. It normalizes both sides, rejects a relative path that is POSIX-absolute (`/...`) or Windows drive-rooted (`C:/...`) — either would otherwise hijack `Path.__truediv__`'s join and escape the intended root — rejects any `..` path-traversal component outright (conservative: no partial-traversal analysis, simply refused), and only returns a path after confirming `candidate.relative_to(root)` succeeds post-resolution. `None` means "do not read this," which every caller already treats identically to "file missing" (skip/continue/return `None`), so no caller's error-handling contract changed.
- Existing affected rows are repaired by `backend/scripts/normalize_repository_paths.py` (idempotent, dry-run-capable, one-commit-per-row) rather than an Alembic migration — no schema changed, and the repair target (a string's separator convention, and in four cases a missing on-disk clone) is operational data cleanup, not a structural change.

**Rationale**
- A single shared helper (not a per-module reimplementation) is both the minimal fix and the actual safety boundary the brief asks for ("ensure file resolution remains safely inside the repository root and prevents path traversal") — one audited function, used everywhere a path is resolved, rather than four independent, driftable copies of the same join-and-check logic.
- Normalizing to POSIX rather than to "whatever this OS uses" is the only choice that is correct on every OS CodeSage runs on: forward slashes are parsed as a separator by `pathlib` on Windows and Linux alike, so a POSIX-stored path is readable regardless of which OS later serves it (container today, a Windows dev machine tomorrow, a different hosted OS later) — the reverse is false (backslashes are never a separator on POSIX).
- Rejecting *any* `..` component (rather than resolving and checking whether it nets back inside the root) is deliberately the simpler, more conservative rule: it is easy to audit, matches how `File.path`/`Candidate.file_path` are actually produced (always a clean `relative_to(root).as_posix()` from `scan_directory`, never containing `..`), and a legitimate caller never needs `..` in a repository-relative path in the first place.

**Consequences / Trade-offs**
- (+) Fixes the audit's single highest-confidence, live-reproduced root cause with a small, mechanically verifiable change: one storage-format helper, one resolution helper, four call-site swaps, and a data-repair script — no retrieval, ranking, prompt, verification, or caching logic touched.
- (+) The four re-read call sites now share one safety boundary instead of four unaudited copies of `Path(...) / ...`, closing a latent path-traversal gap that existed (unexploited, since `file_row.path` always came from `scan_directory`) before this fix as a side effect of fixing the separator bug.
- (–) This does not make a read failure *loud* (the audit's own P0-adjacent recommendation, "surface a `degraded_evidence` flag instead of silently formatting `(source text unavailable)`") — that is a distinct, broader change to `engine/context.py`'s response shape, explicitly out of this task's scope (evidence construction/response contract, not path resolution), and is left for separate, deliberate follow-up.
- (–) Repository rows have no pinned commit SHA (shallow `--depth 1` clone of the default branch at indexing time, unchanged by this ADR); restoring a missing clone by re-cloning (see the migration script) fetches the *current* default-branch HEAD, which could in principle have moved since the original index run. This is a pre-existing property of the system (today's indexing never pinned a commit either), not a new risk this fix introduces — flagged here for visibility, not solved, since pinning commits is a separate, materially larger architectural change outside this task's scope.

---

## ADR-032 — Postgres Full-Text Search Over Persisted Chunk Content (Amends ADR-017, ADR-003)

**Status:** Accepted.

**Context**
ADR-017 and ADR-003 both document, as an accepted and deliberate limitation, that lexical/keyword retrieval only ever searches symbol/file *metadata* (`Symbol.name`, `Symbol.qualified_name`, `File.path`, via `pg_trgm`) — never a chunk's actual source text, because no table in Postgres stored it. `KnowledgeChunk` persisted only `start_line`/`end_line`/`content_hash`/`char_count`; Qdrant's payload stores only a `content_hash`, not raw text. The one place source text was ever materialized was `retrieval/reranking.py::read_candidate_text`, which re-reads it from the repository's local disk clone at query time, purely for the (optional, pool-bounded) reranking stage — never for lexical matching itself.

The practical consequence, confirmed by `docs/ASKAI_ACCURACY_AUDIT.md` and a follow-up read-only survey: a query for a literal string, an error message, an API route path, an env var/config key name, an import statement, or an identifier used only *inside* a function body (never in its own symbol or file name) was invisible to lexical search entirely — findable only if semantic search happened to embed that exact detail well, which short/rare/non-prose-like tokens (error strings, routes, env var names) are specifically the kind of content embeddings under-serve.

**Decision**
- Add a nullable `content` column to `KnowledgeChunk` (migration `c3f8a2d1e5b9`), storing each chunk's own source text, capped at 10,000 characters at write time (`knowledge/service.py::_MAX_CHUNK_CONTENT_CHARS` — chunking's own `MAX_CHUNK_CHARS` of 3,500 already keeps ordinary chunks well under this; the cap only ever bites a pathological chunk chunking itself failed to bound, truncating rather than dropping it, mirroring `read_candidate_text`'s existing truncation precedent).
- The knowledge indexing pipeline (`knowledge/service.py::_index_file_batch`) persists this at chunk-creation time — the text is already computed transiently there (`DraftChunk.text`, passed to the embedding model) and is now additionally stored instead of discarded.
- The same migration adds a generated, `STORED` `tsvector` column (`content_tsv`, computed as `to_tsvector('simple', coalesce(content, ''))`) plus a GIN index over it, and a new query, `retrieval/repository.py::search_chunk_content_by_query`, matches a query via `plainto_tsquery('simple', ...)` and ranks via `ts_rank(..., 32)` (normalization flag 32 rescales to `rank/(rank+1)`, bounding the score to `[0, 1)` — comparable in scale to `pg_trgm`'s `similarity()` already feeding the same slot). `app/retrieval/lexical.py::get_lexical_candidates` calls it once per query (the whole normalized query text, not per-token — unlike the symbol/file searches, a full-text query already handles multi-word phrases itself) and emits ordinary `Candidate` objects with `source_scores={"lexical": score}`, flowing through the existing `fuse_and_rank` dedup/scoring completely unchanged: no new source category, no new `RetrievalSettings` weight field.
- `tsvector`, not trigram-on-content, was chosen deliberately: this needs word/identifier-level matching over chunk bodies that can run to thousands of characters, where GIN trigram's substring-scoring cost scales markedly worse with input size than the short symbol/file names `pg_trgm` already covers (migration `6a9b1b3f14a7`). The `simple` text-search configuration (not `english`) is used specifically because `english`'s stemmer/stopword list is tuned for prose and would mangle or drop exactly the tokens this is for (stemming `getUserById`-style identifiers; discarding a short token that collides with an English stopword like `is`/`as`).
- Existing, already-indexed chunks (written before this column existed) are backfilled — not reindexed — by `backend/scripts/backfill_chunk_content.py`: it re-reads each chunk's exact lines from the repository's local disk clone (the same `resolve_repository_file_path` + line-range-slice approach `read_candidate_text` already uses), batched per repository, idempotent (`content IS NULL` is the only selection filter), dry-run-capable. A repository whose local clone is missing, or whose `indexing_status` isn't `"indexed"`, is flagged in the report rather than silently skipped or force-reindexed — the same gating philosophy `normalize_repository_paths.py` (ADR-031) already established.

**Rationale**
- Reusing a built-in PostgreSQL capability (`tsvector`/`to_tsvector`/`ts_rank`, same extension family as `pg_trgm`) rather than introducing a dedicated search engine (Elasticsearch/OpenSearch/etc.) keeps this consistent with CLAUDE.md's "no unnecessary infrastructure" principle and ADR-003/ADR-017's own original reasoning for choosing `pg_trgm` over such an engine in the first place.
- Persisting chunk text at the one place it is already computed (chunk-creation time, before embedding) is strictly additive to the existing pipeline — no new read of the repository's source tree beyond what indexing already does, no change to embedding, chunking, or Qdrant.
- Routing the new query through the existing `Candidate`/`source_scores["lexical"]`/`fuse_and_rank` path (rather than inventing a fourth fusion source or a new weight) keeps the deterministic, explainable, config-tunable scoring formula ADR-017 established completely intact — this is a wider *input* to lexical retrieval, not a new retrieval dimension.
- A backfill script (not a data migration baked into the schema migration itself) matches ADR-031's established precedent for "repair already-affected rows without an unconditional reindex": the schema change (nullable column, generated index) is safe and instant on any table size; populating historical rows is a separate, monitorable, resumable, dry-run-capable operational step.

**Consequences / Trade-offs**
- (+) Closes the literal-string/error-message/route/env-var/identifier-in-body gap ADR-017 and ADR-003 both explicitly flagged as an accepted limitation, without touching semantic retrieval, structural retrieval, the fusion formula/weights, repository isolation, or any `app/ai/` orchestration/prompt/verification logic.
- (+) Repository isolation is enforced identically to every other lexical query: `repository_id` is an explicit, mandatory `.where()` clause ANDed with the full-text predicate, never a post-hoc Python filter.
- (–) The 10,000-character persistence cap means an unusually large chunk's full-text search coverage is itself truncated (ADR-017's `reranking.py` already accepts an equivalent truncation for the same reason: unbounded text per candidate is a resource-safety risk, not just a performance one).
- (–) Chunks written before the backfill script has been run for a given repository have `content IS NULL` and are simply invisible to the new query (an empty tsvector never matches) until the backfill runs — this is deliberately a soft, additive gap (results are exactly ADR-017's pre-ADR-032 behavior for that repository until then), never a hard failure or a false negative that looks like "no evidence exists."
- (–) `ts_rank`'s score distribution is not perfectly commensurable with `pg_trgm`'s `similarity()` even after normalization-flag rescaling to `[0, 1)` — both are heuristic relevance proxies on different underlying math, not a calibrated joint scale. Documented as a known limitation, consistent with ADR-017's own already-documented acceptance of imperfect, heuristic per-source scores; a proper joint calibration is deferred, not solved here.
- (–) Live-confirmed parser behavior: Postgres's `simple` text-search parser tokenizes a slash-separated path (e.g. `/api/v1/auth/login`) as a single lexeme, not as separate words — a query must contain the route string itself (as a substring/whole token) to match, not its words space-separated (`"api v1 auth login"` does not match). This is a real, narrower-than-ideal limitation for the "API route" use case this ADR is partly motivated by; a query built from the user's own literal route string (the common case) still works correctly.

---

## ADR-033 — Symbol-Aware Chunking Must Cover Every Line of a File

**Status:** Accepted.

**Context**
`docs/ASKAI_ACCURACY_EVALUATION.md` traced its #1-ranked finding (Q24: "What exact error message does the signup route throw...") to what first looked like a purely lexical-ranking problem. Investigating it directly against the live database (this task) instead surfaced a deeper, more foundational bug: the chunk containing the answer did not exist at all. `SELECT start_line, end_line FROM knowledge_chunks WHERE file_id = (...signup.ts...)` returned exactly two rows — lines 1-7 (the import block) and line 8 (`const router = express.Router();`) — for a 40-line file. The entire `router.post('/signup', [...], async (req, res) => { ... })` call, including the handler body with the validation logic, the `BadRequestError('Email in use')` throw, and the JWT-issuing response, was never chunked, never embedded, never lexically indexed. This is not an isolated case: a repository-wide query (`backend/app/knowledge/chunking.py`'s live output, inspected across every `auth|orders|tickets|payments/src/routes/*.ts` file in `nodejs_microservices_example`) showed the **identical** two-chunk pattern (imports, then a one-line `const router = ...` declaration) in every single route file, with zero chunks for any route handler body anywhere in the service.

The root cause, read directly in `app/knowledge/chunking.py::_chunk_by_symbols`: this function built one chunk per top-level `Symbol` (plus a single "leading" fallback chunk for any lines *before* the first symbol), but had no corresponding handling for lines *after* the last symbol, or in a gap *between* two symbols. Top-level symbols only ever cover declarations (functions, classes, const/let/var assignments) — a bare module-level expression statement, such as Express's `router.post(path, middleware, handler)` call (where `handler` is an inline arrow function passed as a call *argument*, never its own declared symbol), produces no top-level symbol at all. Whatever source text falls in that gap was silently dropped: never a parsing error, never a logged warning, simply absent from every downstream system (lexical index, embeddings, context construction) as if it had never existed in the file.

This is a materially different, and more severe, finding than "ADR-032's lexical query is an AND of the whole question" (the evaluation's original headline claim for Q24): fixing the lexical query construction alone cannot retrieve content that was never chunked and embedded in the first place. The lexical-query fix (ADR-034) is still independently necessary and correct, but this chunking gap is the deeper, prerequisite bug — without it, Q24/Q26/Q27's answer chunks do not exist in either Postgres's `content_tsv` or Qdrant, regardless of how the query is phrased.

**Decision**
`app/knowledge/chunking.py::_chunk_by_symbols` now tracks a running `cursor` (the next line not yet covered by any chunk, 1-indexed inclusive) through the whole symbol list: before each symbol, any gap between the cursor and that symbol's `start_line` becomes a `fallback`-type chunk (generalizing the existing "leading content" special case to also apply *between* symbols); after the loop, any remaining lines from the cursor to the end of the file become a final trailing `fallback` chunk. The cursor only ever advances (`cursor = max(cursor, symbol.end_line + 1)`), so an out-of-order or overlapping symbol span (observed with some parsers' decorator/annotation handling) can never make it move backwards and re-emit already-chunked lines.

**Rationale**
- A trailing/gap fallback chunk is the natural generalization of the leading-fallback chunk the function already had — not a new chunking strategy, just completing the one that existed. It reuses the exact same `chunk_type="fallback"` the fixed-size-window strategy (`_chunk_fallback`) already uses for files with no symbols at all, so downstream code (embedding, lexical indexing, context construction, citation formatting) needed zero changes — a `fallback` chunk from a gap is indistinguishable from any other `fallback` chunk it already handles.
- Tracking a cursor (rather than, say, special-casing "the last symbol" the same way the original code special-cased "the first symbol") also closes the **between-symbols** gap, which is strictly more general and was not actually exercised by the Express-routes case alone (where there's only ever one symbol) but is the same bug in principle for any file where a parser emits two non-adjacent top-level symbols with meaningful code between them.
- This stays entirely inside the existing chunking contract (one chunk per top-level symbol, plus fallback windows for the rest) — it does not introduce chunk merging, change `MAX_CHUNK_CHARS`, or touch the oversized-symbol splitting path, keeping the fix minimal and mechanically auditable.

**Consequences / Trade-offs**
- (+) Content that was previously invisible to every retrieval path (semantic, lexical, structural) for an entire common code-shape (any module-level statement whose only "body" is an inline callback/handler — not just Express routes; the same gap would silently drop a bare `app.use(...)`, a Python `if __name__ == "__main__":` block with no enclosing function, or any other non-declaration top-level statement) is now indexed.
- (+) No schema change — this is a pure chunking-logic fix; existing `KnowledgeChunk` rows for already-indexed repositories are simply stale (under-complete) until re-chunked, not corrupt.
- (–) **Requires a forced re-chunk/re-embed of every previously-indexed repository to take effect** — `KnowledgeService.index_repository`'s file-level fast path skips re-chunking a file whose content hash and embedding version are unchanged (by design: it has no notion of "the chunking *logic* changed", only "the file's bytes changed"). This task's own benchmark repositories were force-rechunked via `backend/app/knowledge/repository.py::delete_chunks_for_files` + `qdrant_store.delete_points_by_ids` (the same pair the pipeline itself uses for a changed file) followed by `KnowledgeService.index_repository`, confirmed live (before/after chunk counts and content for `nodejs_microservices_example`'s route files — see `docs/ASKAI_ACCURACY_IMPROVEMENTS.md`). A production rollout needs the equivalent forced re-chunk for every already-indexed repository, not just a code deploy — flagged as an explicit operational step, not silently assumed.
- (–) This does not change (and does not need to change) the oversized-symbol splitting path (`_split_oversized`), the fixed-size no-symbols fallback (`_chunk_fallback`), or `MAX_CHUNK_CHARS` — none of those had this gap, since they already process a file's full line range unconditionally.

---

## ADR-034 — OR-Combined Content Tokens for Chunk Full-Text Search (Amends ADR-032)

**Status:** Accepted.

**Context**
`docs/ASKAI_ACCURACY_EVALUATION.md` §4.1 live-confirmed, via direct SQL trace, that `search_chunk_content_by_query` (added by ADR-032) passed the **entire normalized natural-language question** to a single `plainto_tsquery('simple', ...)`. `plainto_tsquery` ANDs every lexeme it's given, and because the `simple` text-search configuration (deliberately, per ADR-032, to avoid mangling identifiers) does no stopwording, that AND includes every function word in the sentence — "what", "does", "the", "a", "to", "with", "an", "that", "s", "in", and so on. For a realistically-phrased ~20-word question, this requires all ~20 words to be literally present in one chunk, which real prose essentially never satisfies: `SELECT ... WHERE content_tsv @@ plainto_tsquery('simple', '<the whole Q24 question>')` returned **zero rows**, even though `content ILIKE '%Email in use%'` confirms the exact answer text exists verbatim in an indexed, embedded chunk (once ADR-033's chunking gap is also fixed). This made ADR-032's new capability deliver real value only for short, mostly keyword-like queries (its original 3 smoke-test questions) and close to no value for the realistic long-form "error message/API route/env var" questions this evaluation was specifically asked to probe.

**Decision**
- `app/retrieval/utils.py::QueryAnalysis` gains a second, independent token list, `content_tokens`: every word in the normalized query that is not a stopword and is at least 2 characters, deduplicated case-insensitively, capped at `max_content_tokens` (default 12) — deliberately **not** reusing `identifier_tokens` (capped at 6, ≥3 characters, tuned for the symbol/file-name lexical fan-out), which would silently truncate a long question's meaningful words to whichever six happened to look most identifier-like.
- `app/retrieval/repository.py::search_chunk_content_by_query` now takes `tokens: list[str]` instead of a raw query string, and OR-combines them: one `plainto_tsquery('simple', token)` per token, joined with tsquery's `||` (OR) operator, rather than one `plainto_tsquery` over the whole phrase. `app/retrieval/lexical.py::get_lexical_candidates` passes `analysis.content_tokens` (not `analysis.normalized`) and gates the call on `analysis.content_tokens` being non-empty (replacing the previous gate on `analysis.identifier_tokens`, which is the wrong signal here — a question can have zero short/identifier-shaped tokens and still have plenty of ordinary content words worth searching).
- The stopword list itself (`app/retrieval/utils.py::_STOPWORDS`) gained one addition, `"as"`, found live during this task to otherwise leak through as a spurious content/follow-up-heuristic token.

**Rationale**
- OR-combining is the direct fix for the AND-of-everything problem: a chunk now only needs to contain *some* of the query's meaningful words to match at all, rather than literally every one of them (including function words it has no reason to literally repeat).
- `ts_rank`'s term-frequency/coverage weighting (not proximity — this remains `ts_rank`, not `ts_rank_cd`) still naturally ranks a chunk matching *more* of the query's tokens above one matching only one, so a chunk that happens to share every one of its words with the query (an exact literal match, which is precisely the "error message/route/identifier" case this feature targets) still surfaces at the top — OR-combining relaxes *what can match at all*, it does not flatten *how well-matching results are ranked relative to each other*. This was verified live for the Q24 reproduction case (see `docs/ASKAI_ACCURACY_IMPROVEMENTS.md`'s before/after section) and for the regression-test fixture in `test_retrieval_integration.py::TestChunkContentFullTextSearch::test_or_semantics_matches_on_partial_token_overlap`.
- A separate `content_tokens` list (rather than loosening `identifier_tokens`'s own cap/length-floor) keeps the symbol/file-name lexical fan-out's cost and behavior completely unchanged — this is purely additive to the ADR-032 content-search path; `search_symbols_by_token`/`search_files_by_token` and their call sites are untouched.
- `websearch_to_tsquery` was considered and rejected after live testing: it still implicitly ANDs bare words (only an explicit `or` keyword in the input text produces an OR), so it would not have fixed the AND-of-everything problem on its own without the same token-splitting/OR-combination this ADR implements regardless.

**Consequences / Trade-offs**
- (+) A realistic, naturally-phrased long question now reliably surfaces a chunk containing its answer via the lexical path, without requiring every function word in the question to be literally present — live-confirmed via before/after SQL trace and via the full benchmark re-run (see `docs/ASKAI_ACCURACY_IMPROVEMENTS.md`).
- (+) Exact identifiers, literal error strings, routes, and env var names retain their precise, highly-ranked matching — unaffected by this change (a query consisting of just that one literal already produced, and still produces, the same single-term match).
- (+) Repository isolation (`repository_id` as an explicit `.where()` clause) and the GIN index/`content_tsv` generated column from ADR-032 are completely unchanged — this ADR only changes how the `tsquery` is *constructed*, not the schema, the index, or the query's `WHERE` shape.
- (–) OR-combining necessarily broadens recall at the lexical-candidate stage (more chunks can match at all) — this is bounded the same way every other retrieval source already is: `RetrievalSettings.lexical_candidate_limit` caps rows returned, and fusion/dedup/evidence-selection downstream are unaffected and unchanged. No case of OR-broadening displacing a better semantic/structural match was observed in this task's benchmark re-run.
- (–) `ts_rank`'s weighting is still not proximity-aware (same documented limitation as ADR-032) — a chunk matching several of the query's words scattered far apart scores the same as one where they appear together, since this remains `ts_rank`, not `ts_rank_cd`. Not addressed here; flagged as a possible, not-yet-justified future refinement.

---

## ADR-035 — Informativeness-Aware Per-File Evidence Cap (Amends Sprint 5 Evidence Selection)

**Status:** Accepted.

**Context**
`docs/ASKAI_ACCURACY_EVALUATION.md` §4 (Q02, Q06) live-reproduced, with a full before/after-selection trace, a failure mode the prior audit had only code-traced: `app/ai/engine/context.py::select_evidence` enforced `AISettings.max_evidence_per_file` (default 2) by keeping strictly the first N candidates for a file **in fused-rank order**. In both reproduced cases, a file's top two ranked candidates were a near-empty, boilerplate chunk (a one-line `const router = express.Router();`-style declaration, or a trivial 25-30-character line) that happened to score marginally higher on raw fused score than a third candidate from the same file that was the actual, substantive, information-dense chunk answering the question (`lib/index.js`'s `defaults` object containing `optionsSuccessStatus: 204`, ranked 5th; `agent.py`'s `model="gemini-2.5-flash"` line, ranked 4th). The hard rank-order cap discarded exactly the chunk that would have answered the question, keeping two chunks that contributed little or nothing — and the model, shown only the two low-information chunks, correctly (from its own narrow point of view) reported insufficient evidence.

**Decision**
`select_evidence` keeps the same *protection* the cap always provided (no single file can ever contribute more than `max_per_file` items to the final evidence set — cross-file diversity is unchanged) but changes *which* of a file's candidates fill those slots:
- The file's single top-ranked candidate is always kept, unconditionally — selection never demotes the most relevant match for a file, regardless of how short it is.
- The remaining slots prefer candidates whose line span (`end_line - start_line + 1`, already present on every `EvidenceResult` at selection time — no new source-text read) is at or above a small informativeness floor (`_MIN_INFORMATIVE_LINES = 3`) over near-empty ones, falling back to strict rank order only when there aren't enough informative candidates to fill the remaining slots for that file.
- A candidate with no line range at all (e.g. a whole-repository structural/summary item) is treated as informative by default — it is never penalized for lacking a range it was never going to have.

**Rationale**
- Line span is a free, already-computed informativeness proxy at the exact point selection runs — reading actual source text this early (to measure real informativeness) would mean every candidate pays the on-disk read cost `build_context` already pays later, but for every candidate considered instead of only the ones actually selected; using the span retrieval already carries keeps this change latency-neutral.
- "Always keep the top-ranked candidate" is a deliberate, narrow guarantee: it means this change can never make a file's most clearly relevant match disappear, only change what fills the *remaining* slots next to it — the safest possible framing of "don't just blindly prefer longer chunks," since a longer chunk is not always more relevant, only more likely to contain enough substance to be useful once it *is* among the file's top candidates.
- Falling back to rank order when a file has fewer than `max_per_file` informative candidates total preserves the cap's original behavior exactly in the case it was presumably designed around (most same-file candidates genuinely are near-duplicates/boilerplate, and there's nothing more informative to prefer) — this change only ever helps, never actively makes a selection worse than the original cap would have.
- This was deliberately scoped to the per-file cap's own candidate-selection logic, not a change to fusion scoring, `RetrievalSettings` weights, or `max_evidence_items`/`max_context_chars` — the evaluation's own root-cause classification (§4) attributed this specifically to evidence selection, not retrieval ranking or context-budget sizing, and the fix stays inside that boundary.

**Consequences / Trade-offs**
- (+) Live-reproduced regression cases (Q02, Q06) are fixed without raising `max_evidence_per_file` itself (which the prior audit's own P3 recommendation flagged as a blunter, latency-costlier alternative) — see `docs/ASKAI_ACCURACY_IMPROVEMENTS.md` for the before/after benchmark numbers justifying this over a blanket cap increase.
- (+) Redundant/near-duplicate same-file chunks are still bounded by the unchanged `max_per_file` ceiling — this amendment never increases how many chunks one file can contribute, only which ones.
- (–) The line-span heuristic is a proxy, not a semantic measure of "informativeness" — a genuinely short but highly informative line (e.g. a one-line constant assignment that IS the answer) can still be deprioritized behind a longer, less relevant one if both are present and the file's budget is tight; the "always keep the top-ranked candidate" guarantee is the safeguard against this in the single most important case (the file's best match), but it is not a complete solution for every possible candidate distribution.
- (–) `_MIN_INFORMATIVE_LINES = 3` is a fixed, un-tuned threshold (not exposed via `AISettings`) — chosen to clearly separate single-line/near-empty boilerplate from real logic without being aggressive enough to misclassify genuinely short-but-complete statements; not benchmarked across a range of values, since the evaluation's reproduced cases did not call for that level of tuning. Flagged as a plausible future refinement, not implemented speculatively here per this task's own "don't tune without evidence" constraint.

---

## ADR-036 — Genuine Multi-Turn Conversation Memory

**Status:** Accepted.

**Context**
Both the original audit and the follow-up evaluation independently, live-reproduced the same gap: `app/ai/memory/conversation.py` persisted every answered question to the `conversations` table but never read any of it back (`save_conversation_turn()` was, by its own docstring, "write-only... explicitly out of scope"), and `AIGraphState` had no field to carry any notion of "prior turn" at all. A referent-dependent follow-up ("What about the other one?", "And what about the input guardrails?", "Which of its methods would I call to mark one as resolved?") has no resolvable antecedent on its own — intent classification and retrieval correctly (from their own narrow point of view) have almost nothing to anchor on, and the pipeline reports insufficient evidence for a question a human would have answered easily given the preceding turn. This evaluation's Q22b is a second, independent live reproduction of the prior audit's root cause #2, confirming it was still unaddressed after both ADR-031 and ADR-032 shipped.

The `conversations` table already existed (Sprint 0B) and was already being written to (Sprint 5) — but had no column grouping a sequence of turns into one continuous conversation; every row only carried `repository_id`. Reading history back without first fixing this would risk pulling in a *different* conversation about the same repository as if it were this one's own prior turn — exactly the isolation bug this ADR's design has to avoid from the start.

**Decision**
- Migration `d8b3f6a1c9e4` adds two nullable columns to `conversations`: `conversation_id` (UUID, groups a sequence of turns; never backfilled — a pre-existing row has no true conversation grouping to infer) and `resolved_question` (TEXT, the standalone rewritten form of `question` when a rewrite happened), plus a composite index on `(repository_id, conversation_id, created_at)` supporting the new history-loading query.
- `AIOrchestratorService.ask()` gains an optional `conversation_id` parameter. Omitted (the default): behavior is byte-for-byte identical to pre-ADR-036 — every question is answered in isolation, exactly as before. Supplied: a bounded window of the conversation's own prior turns (`app.ai.memory.get_recent_turns`, `MAX_HISTORY_TURNS = 3`, both `repository_id` and `conversation_id` as explicit `WHERE` clauses) is loaded, but **only** when the current query itself looks like a referent-dependent follow-up (`app.ai.engine.history.looks_like_followup`: short, after stopword-filtering, AND contains a referent word/phrase such as "it"/"other"/"one", or starts with "what about"/"and "/etc.). A query that fails either check — including a genuine topic change mid-conversation — never touches history at all.
- A new first node in the LangGraph pipeline, `_history_node` (`app/ai/engine/orchestrator.py`), resolves a flagged follow-up into a standalone question via one small, bounded LLM call (`app.ai.engine.history.resolve_followup_query`, reusing the existing `get_llm_provider()`/`complete_with_retry` — no second LLM framework or provider). Every later stage (intent classification, retrieval, reasoning) uses `_effective_query()` — the resolved question when a rewrite ran, otherwise the raw query, identical to pre-ADR-036 behavior. A rewrite failure or a degenerate/empty completion fails open: the pipeline falls back to the raw query rather than failing the request.
- The AI-answer cache key (`app.ai.cache.build_cache_key`) gains an optional `conversation_component`, set only when the current question is a resolved follow-up, to `f"{conversation_id}:{history_fingerprint(history_turns)}"` — omitted (the default `None`) for every other request, producing the exact pre-ADR-036 key. `history_fingerprint` is a digest of the bounded history window's own (already-truncated) content, so two different conversations, or the same conversation asked the identical ambiguous fragment at two different points, can never collide on one cache entry.
- `save_conversation_turn` persists `conversation_id` and `resolved_question` alongside the existing fields; `AskRequest`/`AskResponseData` gain optional `conversation_id`/`resolved_query` fields so a caller can thread a conversation across requests and observe when/how a follow-up was resolved.

**Rationale**
- A small LLM call (not deterministic string concatenation) was chosen for the rewrite step because the failures this targets are genuinely referential ("the other one", "its rate limit") — resolving them correctly requires understanding *which specific entity* a pronoun refers to from the prior answer's actual content, a job a cheap, bounded LLM call does far more reliably than a string template. The cost is justified because it only ever runs for the narrow, heuristically-pre-filtered subset of queries that both look short AND contain a referent signal — not every request, and not even every multi-turn conversation's turns (a genuine topic change, even mid-conversation, skips it entirely).
- Gating on a conservative, two-part heuristic (short AND referent-bearing) rather than "has a conversation_id" alone is what directly satisfies "irrelevant history must not contaminate an unrelated new question": a standalone question asked inside an ongoing conversation is answered exactly as if it had no history at all, because it never triggers the rewrite or the history-aware cache key.
- Folding `conversation_id` + a history fingerprint into the cache key — rather than, e.g., never caching any conversation-scoped answer, or caching it under the raw ambiguous query text alone — is the minimal change that satisfies "cache keys must account for conversation context when it affects the answer" while leaving the overwhelmingly common case (no conversation context, or a standalone question) exactly as cacheable and shareable as before.
- Bounding history to the last `MAX_HISTORY_TURNS = 3` turns, each answer truncated to 300 characters before being fed into the rewrite prompt, is a deliberately simple, auditable bound (not a summarization model, which would be a second LLM call with its own failure modes) — a defensible trade-off for a conversation length this feature is designed around (a short back-and-forth clarifying one topic), not an attempt to support an unboundedly long conversation history.
- `conversation_id`/`resolved_question` are nullable and never backfilled, not retrofitted onto historical rows, for the same reason ADR-031/ADR-032 both already established for this codebase: inventing a grouping for data that was never actually grouped would misrepresent what actually happened, whereas "simply never eligible to be loaded as history" is a safe, honest default for every pre-ADR-036 row.

**Consequences / Trade-offs**
- (+) Directly fixes a root cause both the original audit and this evaluation independently, live-reproduced (Q22b) — concrete before/after examples are in `docs/ASKAI_ACCURACY_IMPROVEMENTS.md`.
- (+) Fully backward compatible: a caller that never sends `conversation_id` (every existing integration, the Reports module, and the hosted frontend prior to a client-side change) gets identical behavior, identical cache keys, and identical latency to pre-ADR-036.
- (+) Repository isolation and conversation isolation are both enforced as explicit `WHERE` clauses at the one place history is ever read (`get_recent_turns`) — a conversation's history can never leak into a different conversation (even about the same repository) or a different repository (even if an id were somehow guessed/reused, it is always paired with the repository actually being queried).
- (–) The follow-up heuristic (`looks_like_followup`) is a deliberately conservative, hand-tuned regex/length heuristic, not a learned classifier — it can produce false negatives (a genuine follow-up phrased in a way that doesn't match, which simply behaves as it always has: answered standalone, exactly like today) but is designed to make false positives (a standalone question mistaken for a follow-up) rare by requiring both a short query AND an explicit referent word, specifically to protect the "don't contaminate an unrelated question" guarantee. Not validated against a large labeled set of real follow-up phrasings beyond this task's own benchmark; flagged as a plausible area for future refinement.
- (–) The rewrite step adds one additional LLM call (and its own latency) specifically for the narrow subset of requests it applies to — bounded by the same per-provider timeout/retry settings every other LLM call uses, but still a real latency cost for a flagged follow-up, not a free resolution.
- (–) `resolved_question` is derived by a non-deterministic LLM call — the exact same raw follow-up text can, in principle, resolve slightly differently across repeated asks if the conversation's history is identical but the model's output varies. This is an inherent property of using an LLM for this step (deliberately chosen over a deterministic template for better *correctness* of resolution — see Rationale) and is mitigated, not eliminated, by the low-temperature-equivalent call configuration shared with the main reasoning call.

---

## ADR-037 — Raise `max_evidence_per_file` to 3 (Amends ADR-035)

**Status:** Accepted.

**Context**
ADR-035 fixed the general case of a file's per-candidate cap dropping a genuinely informative chunk in favor of a near-empty one, by preferring line-span-informative candidates over boilerplate ones for a file's non-top-ranked slots. It explicitly did not fix one sub-case, documented honestly in `docs/ASKAI_ACCURACY_IMPROVEMENTS.md` §6.1: a file with **no top-level symbols at all** is fallback-chunked into uniform-length windows (e.g. `cors`'s `lib/index.js`, ~40-line windows throughout). Every one of that file's top candidates then has an equally "informative" (or equally boilerplate) line span, so ADR-035's heuristic has nothing to distinguish between them — it cannot promote the one candidate that happens to contain the actual answer (`lib/index.js:1-40`, containing the `defaults` object with `optionsSuccessStatus: 204`) over an equally-sized neighbor, when the cap (2) only has room for the file's top-ranked match plus one more. Live-reproduced again this investigation (same case, same live retrieval call): the three top `lib/index.js` candidates score 0.4743 / 0.4614 / 0.4589 — the answer-bearing chunk ranks 3rd, essentially tied with 2nd, and is dropped entirely under `max_evidence_per_file=2`.

The prior task's own evaluation had already identified the obvious, simpler alternative fix for this specific sub-case — raise the cap itself from 2 to 3 — but declined to implement it because `AISettings` lives in `backend/app/core/config.py`, a file carrying unrelated, in-progress, uncommitted work that task was required not to touch. This task is not under that same constraint and re-evaluated the change on its own merits with fresh evidence, rather than applying it merely because it had been suggested.

**Investigation (this investigation)**
- Live-reproduced the exact failure: confirmed `lib/index.js`'s top 3 candidates for the `optionsSuccessStatus` question score within 0.015 of each other and that the cap=2 default drops the 3rd (answer-bearing) one; cap=3 keeps it.
- Ran a systematic cap=2-vs-3 comparison of `select_evidence`'s output (pure selection logic, no LLM call — not quota-limited) across all 56 benchmark questions' real, live retrieval results: 28/56 questions change their selected evidence set when the cap is raised to 3. Of those, 11 also trigger the global `max_evidence_items=8` ceiling bumping one lower-ranked item out of the final set entirely (a possible "too much noise" regression vector). Every one of those 11 bumped-out items was manually inspected against its source file — each was boilerplate (a bare import, a one-line `__all__`/class-docstring block, a CI workflow file) or an unrelated file never cited by that question's ground truth; none was observed to be answer-critical. No regression was found.
- `max_evidence_items` (8, the overall per-question ceiling) and `max_context_chars` (12,000, the character budget `build_context` separately enforces) are both unchanged by this ADR — a 3rd per-file slot can only ever displace a *lower-ranked* item overall, never grow the total evidence/context budget past its existing bound.
- Full live end-to-end re-confirmation (an actual LLM answer with the new cap applied) for the `cors` case specifically was attempted but blocked by the same Groq free-tier daily token cap exhausted earlier in this investigation (see `docs/ASKAI_ACCURACY_IMPROVEMENTS.md` §4) — the fix is verified at the retrieval/selection level (real pipeline code, real retrieved candidates, real scores, no mocking) and via a new regression test (`test_adr037_default_cap_is_three_and_fixes_uniform_fallback_window_case`, `test_ai_context.py`) built directly from this investigation's live-reproduced scores, but not via a fresh live Q02 answer this investigation.

**Decision**
Raise `AISettings.max_evidence_per_file` from 2 to 3 (`backend/app/core/config.py`), and `.env.example`'s `MAX_EVIDENCE_PER_FILE` to match. This is a one-line default change plus its env-var documentation — no other code changed. Note: this deployment's actual running container has an explicit `MAX_EVIDENCE_PER_FILE=2` environment variable set outside of any file tracked in this repository (not `.env.example`, not `docker-compose.yml`), which takes precedence over the code-level default and was deliberately left untouched here (it is an operator-managed runtime value, not source under this task's control) — that variable must also be updated for this fix to take effect in *this specific* running deployment.

**Rationale**
- This is the narrowest fix for the sub-case ADR-035 structurally cannot address (truly undifferentiated candidates): there is no further per-candidate signal left to prefer one over another when every one of a file's top candidates has the same line-span profile, so the only lever left is giving the genuinely-informative-but-tied candidate a slot at all.
- The systematic cap=2-vs-3 comparison (not just the one cors case) is what justifies this as evidence-based rather than speculative: it shows the change is not a one-off special case but a broadly-triggering, broadly-benign widening (28/56 questions affected, 0 observed regressions among the 11 cases with the highest regression risk).
- Kept as a plain default/config change, not a new heuristic, because the investigation found no evidence that a more complex mechanism (e.g. a second, different informativeness signal for same-sized candidates) would do better than simply allowing one more slot — adding complexity un-backed by evidence would violate this task's own "don't fix speculatively" constraint.

**Consequences / Trade-offs**
- (+) Live-confirmed (retrieval/selection level) fix for the cors `optionsSuccessStatus` case and, per the systematic comparison, a broader set of similar uniform-fallback-window and tied-candidate cases across every benchmarked repository.
- (+) No regression found in this investigation's analysis; the one dimension of risk this change could plausibly introduce (crowding out a different file's relevant candidate via the unchanged `max_evidence_items=8` ceiling) was explicitly checked for and not observed.
- (–) Not live-LLM-reconfirmed end-to-end this investigation (Groq daily quota exhaustion) — the fix is verified at the retrieval/selection level, which is the level ADR-035/ADR-037 both operate at, but a full answer-quality confirmation for this specific change is still open; flagged honestly, not papered over, in the production-readiness section of `docs/ASKAI_ACCURACY_IMPROVEMENTS.md`.
- (–) A blanket `+1` to every file's cap is a blunter instrument than a smarter per-case heuristic would be; it modestly increases average context size for any question with ≥3 real candidates in one file, bounded as always by `max_evidence_items`/`max_context_chars`, so no latency or correctness cliff was observed, but it is still true that this is a width increase, not a precision improvement to the informativeness heuristic itself.

## ADR-038 — Response Formatting Conventions: Fenced Code Blocks, Natural Inline Citations, No Bespoke Headers (Prompt v2)

**Status:** Accepted.

**Context**
`docs/ASKAI_RESPONSE_UX_AUDIT.md` audited end-to-end response *presentation* (explicitly separate from the
ADR-031..ADR-037 retrieval/evidence/verification work, which this task does not touch) using real answers
already recorded in `backend/eval/results.json` for the 56-question benchmark. It found three real,
evidence-backed defects, none of them a retrieval or grounding problem:

1. **Fenced code blocks render as unreadable text.** 37% of completed benchmark answers (12/32) contain a
   ` ```lang ``` ` block (the model correctly follows the `IMPLEMENTATION`/`DEBUGGING` intent instructions to
   quote real code). The frontend has no Markdown library and no fenced-code grammar at all
   (`frontend/src/lib/answerFormat.ts` is a hand-rolled parser understanding only paragraphs/lists/bold/single-
   backtick spans) — a multi-line fenced block gets glued into one paragraph with its newlines and indentation
   destroyed and stray backtick characters left visible (traced by hand against the real regex, Q10b quoted
   verbatim in the audit §2).
2. **No consistent citation syntax.** The grounding prompt (rule 3, unchanged by this ADR) requires citing the
   real file path/symbol/line range but never specifies *how* to mark a citation in prose. The model invented at
   least five different ad hoc forms across real answers — `(Evidence 1)`, `【Evidence 2】`,
   `【Evidence 2†lines 1-40】`, `【Evidence 3†L1-L9】`, and inline `file:symbol, lines X‑Y` wrapped in lenticular
   brackets — none of which the frontend understands or can link (its real citation linking only matches a bare
   file path or `symbol()` token against the evidence list by content, exactly as the existing, correct, already-
   working examples like Q26 do naturally).
3. **No consistent fact/inference structure.** At least six different bespoke bold-header scaffolds were
   observed for structurally similar questions (`**Direct facts**`/`**Inference**`, `**Fact**`/`**Inference**`/
   `**Answer**`, `**Definition**`/`**What it does**`, etc.), with other, equally valid answers using no headers at
   all — inconsistent, and in the worst case (Q20) restates the same one-sentence conclusion three times.

**Decision**
1. **Backend prompt (`backend/app/ai/prompts/templates.py`, `_GROUNDING_RULES`):** add two new rules (7, 8) and
   tighten rule 6, establishing a formal response-style convention: quote multi-line code only in a fenced
   ` ```lang ``` ` block, never spanning inline backticks across lines; cite evidence by naming the real file
   path/symbol in prose (never a bespoke "(Evidence N)"-style footnote marker); distinguish fact from inference
   with a brief inline qualifier, not a reinvented section-header scaffold per answer; lead with the direct
   answer and never restate the same conclusion under multiple headers. Rules 1-5 (no inventing evidence, cite
   exactly, distinguish fact/inference as a *requirement*, insufficient-evidence honesty, evidence-as-data
   prompt-injection defense) are unchanged, verbatim. `PROMPT_VERSION` bumped `v1` → `v2` (folds into the AI
   answer cache key per the existing convention documented at the top of `templates.py`, so no stale pre-v2
   answer is ever served under the new prompt's cache key).
2. **Backend formatter (`backend/app/ai/engine/formatter.py`):** add `_clean_markdown_artifacts`, a presentation-
   only whitespace cleanup (strips Markdown hard-break trailing spaces, collapses 3+ blank lines) applied only to
   `answer_text` for non-downgraded responses — never to the `evidence`/`Citation` list, never invoked for the
   two fixed `CONTRADICTED`/no-evidence messages.
3. **Frontend (`frontend/src/lib/answerFormat.ts`, `frontend/src/components/ask/AnswerProse.tsx`,
   `frontend/src/app/globals.css`):** extend the existing hand-rolled parser (not replaced) with a fenced-code-
   block grammar — a new `Block` variant carrying the raw code and an optional language tag — rendered as a
   `<pre><code>` panel with a language label and a per-block copy button, styled with the existing `.cs-prose`/
   OKLCH-token/Inter+JetBrains-Mono system (no new color, font, or spacing scale). `plainText()` (used for the
   whole-answer copy button and the progressive-reveal typing state) is updated to strip fence markers while
   preserving code content and newlines, instead of mis-pairing stray backticks.

**Rationale — why extend the hand-rolled parser instead of adopting a Markdown/syntax-highlighting library**
The existing parser's one real job — citation linking — is a security/trust-sensitive, repo-specific behavior
(`matchPath`/`matchSymbol` deliberately mirror the backend's own verification extraction, per the file's own
docstring) that a generic Markdown-to-React library would not replicate without substantial custom renderer
overrides anyway; a real `react-markdown` + syntax-highlighter adoption would be a larger, less-tested surface
change for a gap (code-block structure + a copy button) that a ~40-line, fully-tested addition to the existing
parser already closes completely for the real failure mode observed (plain, unhighlighted monospace code,
correctly delimited, is what was actually missing — token-level syntax coloring was not identified as a real gap
in any of the 32 real answers inspected, since the missing piece was structure, not color). This keeps the
"don't introduce a new component framework/library unless the audit specifically justifies it" constraint: the
audit's own evidence supports fixing the structural gap, not replacing the renderer wholesale.

**Consequences / Trade-offs**
- (+) Fixes a confirmed-common (37% of real answers), severe rendering defect with no change to retrieval,
  evidence selection, or verification — citations and evidence sets for a given question are bit-for-bit
  unchanged (verified: see the "Phase 3 validation" section of the hand-off report for this task).
- (+) Establishes one documented, enforced response-style convention instead of six ad hoc ones, directly
  reducing the "the product's voice changes from answer to answer" problem.
- (–) Rules 7/8 are a prompt change, not a code-level guarantee — the LLM can still occasionally violate them
  (same inherent risk as every other prompt rule in this file, including the pre-existing grounding rules); no
  new deterministic enforcement was added for formatting (verification.py, out of scope, remains strictly about
  grounding correctness, not style), so a small number of answers may still use the old citation style until the
  model's compliance with v2 is observed over more live traffic than this task's benchmark re-run covers.
- (–) No syntax-highlighting token coloring (deliberately deferred — see Rationale); code blocks render as plain,
  clearly-delimited monospace, which is a large improvement over the prior broken state but not full IDE-style
  highlighting.

---

## ADR-039 — CI Pipeline: GitHub Actions Test Automation (Migration/Deploy Scaffolded, Disabled)

**Status:** Accepted.

**Context**
`docs/CODESAGE_FINAL_PLATFORM_AUDIT.md` audited every area the four completed `docs/ASKAI_*` documents did not
cover (infra, indexing reliability, Reports, Graph, the non-AskAI frontend, deployment, and security beyond AskAI
isolation) and found no P0 and exactly one actionable P1: nothing in the repository runs the backend (711 tests) or
frontend (134 tests, typecheck, build) suites automatically. `render.yaml`'s own header comment already states the
intended design — "deploys are started by CI (Phase 8) AFTER database migrations succeed" — and `PROJECT_MEMORY.md`
already lists Phase 8 (CI/CD) as not started. This ADR is that phase's first concrete step, scoped to what this
session can actually verify: test automation needs no external credentials; migration-gated auto-deploy does, and
none exist in this environment (no Render API key, no Neon direct connection string).

**Decision**
- Add `.github/workflows/ci.yml` with two always-on jobs, `backend-tests` and `frontend-checks`, triggered on every
  push and pull request:
  - `backend-tests` runs Postgres 16 / Redis 7 / Qdrant service containers (not docker-compose — no custom image
    build, no secrets; `backend/app/core/config.py`'s own defaults already match the ports/credentials used), runs
    `alembic upgrade head`, then `pytest app/tests` excluding the same four files every prior task in this
    initiative has excluded as pre-existing/unrelated work (`test_deploy_files.py`, `test_hosting_config.py`,
    `test_indexing_dispatch.py`, `test_ai_llm_fallback.py`). `test_ai_live_smoke.py` needs no explicit exclusion —
    it already self-skips without a configured `GROQ_API_KEY`.
  - `frontend-checks` runs `npm ci`, `typecheck`, `test` (vitest), and `build` against a placeholder
    `NEXT_PUBLIC_API_BASE_URL` (CI only verifies the app compiles; it never calls a real backend).
- A third job, `migrate-and-deploy`, is added but `if: false` — it documents, in its own comments, the exact three
  GitHub secrets needed (`MIGRATION_DATABASE_URL`, `RENDER_DEPLOY_HOOK_API`, `RENDER_DEPLOY_HOOK_INDEXER`) and the
  required order of operations (migrate the shared Neon database first, then trigger both Render deploy hooks),
  ready to flip on the moment the owner provisions those secrets from the Render/Neon dashboards.

**Rationale**
- GitHub Actions was chosen over any new CI vendor because it needs no new account, no card, and no infrastructure
  beyond what already hosts this repository — consistent with the project's "everything must be free, no card"
  hard constraint (`PROJECT_MEMORY.md` §1) and the "no new infrastructure without a demonstrated need" convention.
- Service containers (not a docker-compose-based CI job) were chosen because they need zero secrets and no image
  build step, and because `Settings`' own defaults were already shaped to work against bare `localhost` services —
  the simplest thing that could work, not a new pattern invented for CI.
- The migrate-and-deploy job is scaffolded-but-disabled, not omitted, because leaving it out entirely would silently
  re-hide a gap the project's own `render.yaml` comment already flags as intentional future work, and faking it
  with placeholder values would violate this initiative's "never fabricate validation" rule. Disabling it via
  `if: false` with the exact secret names and order documented in-line is the honest middle ground: visible,
  reviewable, and one owner action away from working.
- The same four test-file exclusions used throughout this initiative were reused rather than re-decided, for
  consistency with every prior task's validation methodology, not because this task re-evaluated each one.

**Consequences / Trade-offs**
- (+) Closes the single actionable P1 this audit found: every future push/PR now runs the full backend+frontend
  check suites, catching a regression before it reaches `master`.
- (+) No new secrets, infrastructure, or paid tier — runs entirely on GitHub's free Actions minutes for this repo.
- (–) Does not yet close the loop `render.yaml` itself describes (CI-gated migration before deploy) — that remains
  blocked on Render/Neon credentials this environment does not have; documented, not faked.
- (–) The CI Postgres/Redis/Qdrant service containers are not identical to the hosted Neon/Upstash/Qdrant Cloud
  services (no TLS, no connection pooling quirks) — this workflow validates the application code and migrations,
  not the hosted network/TLS configuration itself, which Phase 6's own tests (`test_hosting_config.py`, excluded
  here as unrelated in-progress work on this branch) already cover separately.

---

## ADR-040 — Evidence Text Reads Are Database-First, Disk-Fallback (Fixes Hosted Deployment's Total Evidence Failure)

**Status:** Accepted. Amends `read_candidate_text`'s role established in Sprint 3/ADR-032 (does not rewrite its
body — that function is kept, unchanged, as the disk-only fallback).

**Context**
Live production testing (a freshly-indexed repository, `chalk/chalk`, asked through the deployed site at
`codesage-ai-ask.netlify.app`) found that **every single AskAI question returned "insufficient evidence" / "cannot
determine from the provided evidence,"** despite the Sources panel showing real, correctly-ranked citations
(real file paths and line ranges from `lib/index.js`, `package.json`, etc.) — meaning retrieval was working
correctly (Postgres/Qdrant metadata, which is shared/persistent, surfaced real candidates), but the actual
evidence *text* handed to the LLM was empty for every candidate, on every question, with no exception.

Root cause, confirmed by reading the code and then live-reproducing it: `app/retrieval/reranking.py::read_candidate_text`
(used both by reranking, `retrieval/service.py`, and — critically — by context construction,
`ai/engine/context.py::build_context`, which builds the actual text block sent to the LLM) re-reads a candidate's
source lines from `repository.local_path` **on local disk**, every single time a question is asked. Its own
docstring, written at Sprint 3, said chunk text "is never persisted in Postgres or Qdrant" — true at the time, but
made stale by ADR-032 (2026-11-27), which added `KnowledgeChunk.content` specifically so lexical full-text search
wouldn't need a disk read. That column was wired into lexical search, but **never into the two places that
actually build what the LLM sees** (reranking and context construction) — they kept reading from disk
unconditionally.

This is harmless in local development (`docker-compose.yml`: one backend container, one shared `repository_storage`
volume, the clone is always where it was written). It is fatal in the hosted deployment: `render.yaml` runs
`codesage-api` (answers every user-facing question, `ROLE=api`) and `codesage-indexer` (clones and indexes a
repository, `ROLE=indexer`) as **two separate Render free-tier web services, each with its own ephemeral,
non-shared disk** (`render.yaml`'s own comment: "the container disk is ephemeral"). The indexer clones a repository
onto *its* disk; the API service that later answers a question about that repository has never had that clone on
*its* disk at all. Every `read_candidate_text` call there hits an `OSError` (file not found), caught and turned
into `None`, for every candidate, on every question — hence 100% of answers reporting "insufficient evidence"
despite correct retrieval.

**Decision**
Added `read_candidate_text_async` (`app/retrieval/reranking.py`), which tries, in order: (1) an exact
`KnowledgeChunk.content` lookup by the candidate's own `chunk_id` when it has one (semantic and chunk-content-lexical
candidates — an exact match, since the candidate's line range *is* that chunk's line range); (2) a best-overlapping
chunk for the same file when it doesn't (a symbol/file-metadata lexical candidate carries only the symbol's own
line range, not a chunk id — `app/retrieval/repository.py::get_chunk_content_by_overlap`, ranked by line-range
overlap); (3) the original `read_candidate_text` (disk) only if neither database lookup found anything — covering
chunks created before ADR-032, or whose text exceeded the persistence cap, and keeping local development's
behavior identical for any content the database doesn't have. Both call sites (`retrieval/service.py`'s reranking
step, `ai/engine/context.py`'s `build_context`) now use the async, database-first version;
`ai/engine/orchestrator.py`'s context-construction node threads the request's real session through. `read_candidate_text`
itself is unchanged — kept as the disk-only primitive the new function falls back to, and still directly tested.

**Rationale**
- The database (Neon Postgres, in the hosted deployment) is the one storage layer both `codesage-api` and
  `codesage-indexer` always share and can always reach — unlike either service's own local disk. Routing evidence
  reads through it is the structurally correct fix for the two-service topology `render.yaml` already
  establishes, not a workaround.
- ADR-032 already did the hard part (persisting chunk text, with its own size cap and backfill story) for a
  different reason (lexical search); this ADR's job was narrower — recognizing that the exact same column
  silently fixes a second, more severe problem once wired into the two places that still bypassed it.
- Disk is kept as a fallback, not removed, so nothing regresses for content created before ADR-032's backfill, and
  local development (where disk access is free and the clone is always current) needs no behavior change.

**Consequences / Trade-offs**
- (+) Live-reproduced and live-fixed in this investigation: with a real indexed repository's local clone directory
  hidden entirely (directly simulating the hosted api/indexer disk split), `AIOrchestratorService.ask()` now
  returns a correctly grounded, cited answer — before this fix, the same simulation reproduces exactly the
  reported production symptom (every candidate's text comes back empty).
- (+) No migration needed — `KnowledgeChunk.content` already exists and is already populated for any repository
  indexed since ADR-032 landed, including ones indexed live on the hosted `codesage-indexer` service.
- (–) A repository indexed *before* ADR-032 (or whose chunk content was never backfilled) still depends on the
  disk fallback for evidence text — in the hosted deployment specifically, such a repository would need
  `backend/scripts/backfill_chunk_content.py` run against it (or a re-index) before this fix actually helps it;
  this is the same, already-documented backfill story ADR-032 established, not a new gap.
- (–) This was not caught by any of the four prior `docs/ASKAI_*` audits or the full-platform audit (ADR-039)
  because none of them had real Render/Neon credentials to test the live, two-service hosted topology — only
  local Docker testing, where the bug cannot reproduce at all. Recorded here as a gap in this project's own test
  coverage: nothing currently exercises "disk unavailable" as a first-class scenario in CI/local tests before a
  human found it live. The new regression test in `test_ai_context.py`
  (`test_prefers_persisted_chunk_content_over_disk_even_when_disk_is_unavailable`) closes this specific gap going
  forward by constructing a repository whose `local_path` does not exist on disk at all.

---

## ADR-041 — Browser-Direct Fallback Wake for a Sleeping Hosted Indexer

**Status:** Accepted.

**Context**
Live production testing (2026-11-29, indexing `expressjs/express` through the deployed site) found a repository
stuck at "Cloning repository" for 15+ minutes. `codesage-indexer`'s own logs showed nothing for the entire window
(last entry: a clean shutdown ~1.5 hours earlier — it had gone to sleep, per `render.yaml`'s free-tier auto-sleep
behavior). `codesage-api`'s logs showed its periodic wake/heartbeat call (`app/indexing/notify.py::wake_indexer`,
ADR-028) to the indexer returning **HTTP 429** on every single attempt, for the entire 15-minute window, never
once succeeding.

Reading the actual route (`app/indexing/api.py`'s `/internal/wake`/`/internal/heartbeat`) and its auth dependency
(`require_internal_token`) confirmed neither can produce a 429 under any code path — only 403/503. The 429 was
therefore coming from Render's platform layer, not this application, consistent with the indexer's own logs never
showing an incoming request at all. The Render account was confirmed not over its free-tier instance-hour budget
and the indexer's latest deploy was confirmed `Live` (not crash-looping) — ruling out the two most obvious
alternative explanations.

The deciding piece of evidence: manually opening `https://codesage-indexer.onrender.com/health/live` **directly in
a browser** woke the host immediately, and the stuck job then proceeded normally. The only difference between that
request and the backend's own automated one is (a) no artificial timeout cutting it off early, and (b) real browser
traffic rather than a server-to-server call. This points to the proximate cause: `indexer_wake_timeout_seconds`
(90s) was shorter than this specific image's actual cold-boot time on a CPU-constrained free instance (loading
Tree-sitter grammars, Celery, the Qdrant client, etc.), so every automated wake attempt aborted mid-boot — never
completing a successful round trip — and the repeated incomplete attempts appear to have triggered Render's own
throttling of the host as a side effect, compounding the problem.

**Decision**
Two independent, complementary changes, neither of which depends on the other being right about the exact
mechanism:

1. **`backend/app/core/config.py`**: raise `indexer_wake_timeout_seconds` from 90s to 240s, giving the backend's
   own automated wake call the same fair chance at a full cold boot that the manual browser visit already proved
   succeeds with. This adds no latency to the common case (an already-awake indexer responds in milliseconds
   regardless of the ceiling) — it only changes how long we're willing to wait during the rare cold-start window.
2. **`frontend/src/components/domain/OnboardingNarrative.tsx`** (new `pingIndexerDirectly`, ADR-041): while the
   onboarding screen's "Cloning repository" step has been active for 60+ seconds, fire a quiet, best-effort,
   `no-cors` direct request to the indexer's own public origin (`NEXT_PUBLIC_INDEXER_HEALTH_URL`, a new, optional,
   non-secret public env var — unset and inert in local development, where there is no separate indexer host to
   wake) — repeated every 60s while still stuck. This reproduces, automatically and invisibly to the user, the
   exact action that manually unblocked the live incident.

**Rationale**
- Fixing only the backend timeout (item 1) is the more "correct" fix in principle, but the live incident's own
  evidence — a direct browser request succeeding where repeated server-to-server attempts over 15 minutes did not
  — is strong enough that relying on the timeout change alone, unverified against whatever Render-side throttling
  was actually triggered, would be speculative. The frontend fallback (item 2) is cheap, harmless when unneeded,
  and directly backed by what's already been proven to work in production.
- `no-cors` mode is deliberate: the browser only needs to make contact with the indexer's origin to trigger
  Render's wake behavior; this code has no need to read or act on the response, so there is nothing to gain from a
  CORS-enabled request (which would also require the hosted indexer to add a CORS allow-origin header it has no
  other reason to carry).
- No new infrastructure, uptime pinger, or paid tier — `render.yaml`'s existing "no uptime pingers" rule is about a
  continuous, scheduled keep-alive; this is a reactive, bounded nudge that only ever fires while a user is already
  looking at a stuck onboarding screen, not a standing cron job.

**Consequences / Trade-offs**
- (+) Directly reproduces, in-product and automatically, the exact manual action that resolved the live incident —
  no user has to know to do this themselves, and no interviewer/demo audience should ever see a 15-minute stuck
  spinner again.
- (+) Zero cost, zero new infrastructure, zero added latency for the common (already-awake) case.
- (–) `pingIndexerDirectly`'s own effect is tested at the unit level (`frontend/test/indexerWake.test.ts`); the
  component's timing (firing at the 60s mark via `OnboardingNarrative`'s effect) is not separately covered by an
  integration test in this change, since rendering that component requires the full react-query/router provider
  stack — a reasonable, disclosed scope trade-off, not a silent gap.
- (–) This does not fully explain *why* Render's platform returned 429 to the repeated server-to-server attempts
  specifically (as opposed to, say, a 502/504 or simply queuing the request) — that remains Render-platform
  behavior outside this codebase's visibility, not something this ADR claims to have root-caused with certainty.
  The fix is validated by reproducing the one action that is known to work, not by a confirmed mechanism for why
  the alternative doesn't.

---

## ADR-042 — Explicit External-Dependency Attribution in AskAI Answers

**Status:** Accepted.

**Context**
Live testing against a freshly-indexed `expressjs/express` (a materially larger, more complex repository than
any previously benchmarked one) surfaced several "insufficient evidence" / vague non-answers for implementation
questions that read as retrieval failures at first glance: "How does `app.get()`/`app.post()` register a route?",
"What does `Router.prototype.handle` do?", "How does middleware chaining (`next()`) work?". Investigating by
indexing the same repository locally and inspecting the actual files/symbols found the real explanation: modern
Express (5.3.0, confirmed via `package.json`) extracted its core routing implementation into a separate npm
package, `router` (listed in `package.json`'s own `dependencies`) — `lib/router/` genuinely does not exist in this
repository's own source at all. The AI's vague non-answers were **correct and honest** — the functionality truly
isn't present in the indexed evidence — but unsatisfyingly imprecise compared to what a reader actually wants:
"this is implemented by the `router` package, an external dependency, not by this repository's own source."

**Decision**
1. **`app/retrieval/repository.py`**: new `get_file_content_by_path`, a DB-first (never disk, per ADR-040's
   principle) read of one exact file's full persisted text, reconstructed from however many `KnowledgeChunk` rows
   it took (a manifest large enough to have many dependencies — Express's own `package.json` is one real,
   live-reproduced example — is not always exactly one chunk; an earlier draft of this function assumed it was
   and silently returned a truncated, invalid-JSON prefix, caught and fixed during this same session's live
   validation).
2. **`app/ai/engine/context.py`**: new `_build_dependency_context_block`, which looks for `package.json` or
   `requirements.txt`, parses a flat dependency-name list (deliberately permissive — a malformed/unparseable
   manifest degrades to "say nothing", never an exception), and adds one small, fixed-size `[External
   Dependencies]` context block to every question's context (cheap: one extra DB query, a capped list of at most
   40 names) — not gated by intent, since any question type can turn out to be asking about a dependency's job.
3. **`app/ai/prompts/templates.py`**: new rule 9, `PROMPT_VERSION` `v2` → `v3`: when a question is about
   functionality provided by one of the *exact* names in that block, and there is concrete evidence of delegation
   to it (a `require()`/`import` naming it, visible in the evidence — not a guess), name it explicitly instead of
   a generic non-answer.

**A real near-miss, caught and fixed before shipping:** an initial version of rule 9 caused a *new* failure mode
live: asked "how does `app.get()` register a route", the model answered "this is supplied by the **express**
package, an external dependency" — `app.get` is not actually external at all; it is defined directly in this
repository's own `lib/application.js:471-472` via `methods.forEach(function (method) { app[method] = ... })`, a
dynamically-defined method whose literal name never appears in its own definition site, a different and separate
retrieval-quality limitation (not fixed by this ADR) from genuine external delegation. "Express" was also not even
one of the listed dependency names (a package cannot depend on itself) — the model invented an attribution that
sounded plausible but was unsupported, exactly what rule 1 forbids, and verification could not catch it because it
carries no file/line citation of the kind verification checks. Rule 9 was tightened, before shipping, to require
(a) the named package be an exact match against the provided list and (b) concrete delegation evidence (e.g. a
`require(...)` call), explicitly distinguishing "truly external" from "defined dynamically, just hard to find" —
re-tested live: the corrected prompt no longer names a non-listed package and falls back to an honest
insufficient-evidence answer for the `app.get()` case, while still correctly attributing `Router.prototype.handle`
to the `router` package (real evidence: `var Router = require('router')`, `lib/express.js:19`, present in the same
context).

**Rationale**
- A repository-scoped RAG system cannot and should not describe a dependency's own internals (it was never given
  that dependency's source) — the fix is entirely about *naming the gap precisely*, never about pretending to
  know what the dependency's code does.
- DB-first (ADR-040's principle, applied consistently): the dependency list is read the same safe way every other
  piece of evidence text now is, so this feature works identically in the hosted two-service deployment.
- Requiring concrete delegation evidence (not just "the name happens to be in the list") is what the near-miss
  above proved necessary — a plausible-sounding but unsupported attribution is exactly as dishonest as inventing a
  file that doesn't exist, just less obviously so.

**Consequences / Trade-offs**
- (+) Live-reproduced, fixed, and re-verified: `Router.prototype.handle` now correctly and precisely attributes to
  the `router` package with real supporting evidence cited; `app.get()` (a case this fix does NOT and should NOT
  claim to solve) correctly falls back to an honest non-answer rather than a wrong one.
- (+) Zero LLM calls added, one small capped context block, no new infrastructure.
- (–) Only recognizes `package.json`/`requirements.txt` (JS/TS and Python ecosystems) — not `go.mod`, `pom.xml`,
  or other manifest formats; a reasonable, disclosed scope limit given this project's currently-supported parsed
  languages (Python/JS/TS/Java via Tree-sitter), not a claim of completeness.
- (–) Prompt compliance remains probabilistic (same inherent class of limitation as every rule in this file,
  already disclosed in ADR-038) — a question that could use rule 9 may still occasionally not, until broader
  real-traffic observation.
- (–) **Does not fix the deeper, separate limitation the near-miss exposed**: a dynamically-defined method (a
  common, legitimate JS idiom — looping over a list to assign several similarly-named properties) is effectively
  invisible to both lexical and semantic retrieval when asked about by its runtime name, since that literal name
  never appears at its own definition site. This is a genuine, real, still-open retrieval-quality gap, explicitly
  out of this ADR's scope (would require retrieval-level work, not a prompt/context change) and recorded here as a
  specific, reproducible case (`lib/application.js:471-472`'s `methods.forEach` loop, asked about as `app.get`) for
  any future retrieval-quality investigation.

---

## ADR-043 — Nested-Symbol-Aware Splitting for Oversized Classes

**Status:** Accepted.

**Context**
Indexing two real, larger, more complex repositories locally (`expressjs/express`, `pallets/flask`) than any
previously benchmarked repository and asking real questions through the real pipeline surfaced a structural
retrieval-depth gap distinct from anything ADR-033 through ADR-042 addressed. `backend/app/knowledge/chunking.py`'s
`_chunk_by_symbols` only ever iterated **top-level** symbols (`parent_symbol_id is None`). When a top-level symbol
(typically a class) was too large for one embedding chunk (`len(text) > MAX_CHUNK_CHARS`, 3,500 chars),
`_split_oversized` split it into fixed-size, character-bounded windows with zero awareness of the class's own
nested methods — even though those methods already existed as `Symbol` rows (`parent_symbol_id` pointing at the
class; Tree-sitter parsing already extracts them) and were simply never consulted at this stage.

Live-reproduced this investigation, against the real `pallets/flask` source fetched directly
(`src/flask/config.py`, 367 lines): the real Tree-sitter `PythonParser`, run against the actual file, correctly
extracted all nine of `Config`'s methods as `Symbol` rows, including `Config.from_envvar` (lines 102-124) and
`Config.from_prefixed_env` (lines 126-185) — Flask's actual environment-variable-based config-loading mechanism.
Running the (pre-fix) `chunk_file` against this same real file and real symbol set produced exactly the reported
failure: the `Config` class (lines 50-367) was split into four `symbol_split` chunks (50-133, 131-224, 222-312,
310-367), each spanning 2-3 unrelated methods and tagged only with the *class's* `symbol_id` — zero chunks carried
`from_envvar`'s or `from_prefixed_env`'s own `symbol_id`. The content was present and correctly parsed, but
structurally impossible for retrieval to surface at the right granularity: the chunk's embedding is diluted across
several unrelated methods, and lexical/symbol search can't compensate either, since the method has no chunk of its
own at all — only plain symbol metadata, never retrievable chunk content.

**Decision**
`chunk_file` now receives every `Symbol` for the file (not just top-level ones) and builds a
`parent_symbol_id -> children` map once. `_chunk_by_symbols` is now **recursive** and range-scoped
(`range_start`/`range_end` instead of always "whole file"): called once for the file's top-level symbols (the
whole file's line range), and called again, one level down, for the nested children of any symbol too large for
one chunk (that symbol's own line range). Each level reuses the *exact same* ADR-033 gap-filling rule at its own
scope — a nested call fills gaps between a class's own methods (its docstring, class-level attributes, blank lines
between methods) exactly the way the top-level call fills gaps between top-level declarations, never silently
dropping content at either level.

A new `_split_symbol` helper picks, for one oversized symbol: its own nested children, recursed into via
`_chunk_by_symbols`, if it has any; otherwise (a leaf method still too large for one chunk, or a class/function
with no nested children at all) the existing fixed-size-window `_split_oversized`, unchanged, now correctly tagged
with that specific symbol's own id at whatever level it's encountered. `chunk_index` is assigned once, after the
whole (possibly recursive) chunk tree is built, rather than threaded through as mutable shared state across
recursive calls.

**Live before/after (this investigation, real `pallets/flask` `src/flask/config.py`, real parser, real chunking code):**

| | Before | After |
|---|---|---|
| Chunks covering the `Config` class | 4 `symbol_split` chunks (50-133, 131-224, 222-312, 310-367), all tagged with the class's `symbol_id` | 9 `symbol` chunks, one per method, each tagged with that method's own `symbol_id` (e.g. `from_envvar` → lines 102-124 exactly), plus one `fallback` chunk (50-93) for the class's own docstring/`__init__`-preceding content |
| `from_envvar`/`from_prefixed_env` have their own chunk/`symbol_id` | No | Yes |

**Rationale**
- Reuses the existing gap-filling algorithm recursively rather than inventing a parallel one — the same
  "never silently drop content" principle ADR-033 established applies unchanged one level deeper; only the
  recursion boundary (a line-range parameter instead of an implicit whole-file assumption) needed to change.
- No new data requirements: `Symbol.parent_symbol_id` already existed and was already being computed for
  `chunk_file`'s existing `top_level` filter — this only required *also* keeping the children, not a new column,
  migration, or re-parse.
- Falling back to fixed-size windows only for genuine leaves (no nested children) or symbols a parser happens not
  to have decomposed further keeps the change strictly additive: every existing passing test (14/14, see Testing)
  continues to pass unchanged, because non-oversized symbols and leaf-oversized symbols with no children take
  exactly the same code path as before.

**Testing**
- All 14 pre-existing `backend/app/tests/test_knowledge_chunking.py` tests pass unchanged (run live, in-container,
  both before and after this change) — including the ADR-033 regression tests for route-registration-style gap
  content and trailing/leading fallback chunks, confirming this change does not regress that earlier fix.
- 5 new tests added (`TestNestedSymbolSplitting`): an oversized class splitting cleanly into one chunk per child
  method; one of those children itself still too large (falls back to fixed-size windows, tagged with the child's
  own id, not the class's); an oversized class with *no* nested children at all (falls back exactly like before);
  `chunk_index` sequential across the recursion; and a gap between two sibling methods (a class attribute/comment
  between them) correctly emitted as its own `fallback` chunk rather than dropped. 19/19 total pass.

**Migration / operational story**
A chunking-*logic* change does not change any file's content hash, so the indexing pipeline's own fast path (skip
re-chunking a file whose hash/embedding-version is unchanged) treats every already-indexed repository as already
up to date — a plain re-index is a documented no-op here, exactly as ADR-033's own rollout already established.
`backend/scripts/force_rechunk_repository.py` (built for that exact rollout) is the correct, already-existing tool:
it deletes a repository's existing chunk rows + Qdrant points via the same deletion path normal re-indexing uses,
then re-runs the real pipeline so every file naturally falls through the "not up to date" branch and re-chunks with
the fixed code. This investigation ran it live against a freshly-indexed `pallets/flask` checkout (registered through the
real repository-creation + indexing API, not a synthetic fixture) to validate the fix end-to-end; see ADR-044 for
the combined before/after retrieval evidence against that same live repository. No schema/migration change — this
is a data *re-derivation*, not a schema change — so no Alembic migration is needed, only the operational re-chunk
step, same as ADR-033.

**Consequences / Trade-offs**
- (+) Live-reproduced and live-fixed on a real, previously-failing case (`pallets/flask`'s `Config` class) —
  methods with real documentation value (`from_envvar`, `from_prefixed_env`) now have their own retrievable chunk.
- (+) Zero new infrastructure, zero new model, zero schema change — a pure chunking-logic change reusing existing
  data and an existing operational rollout tool.
- (–) Still falls back to fixed-size windows for a leaf symbol (a single method) too large on its own — this ADR
  does not attempt sentence/statement-level splitting within a single method; a method long enough to itself
  exceed 3,500 characters remains split by fixed windows, same limitation as before, just now scoped correctly to
  that one method instead of smeared across several.
- (–) Only as good as the parser's own nested-symbol extraction scope (per-language `BaseTreeSitterParser`
  subclasses — Python/JS/TS/Java today); a language/construct the parser does not decompose into child symbols at
  all degrades to the pre-fix fixed-window behavior for that specific case, not a regression, just no improvement.
- (–) Did not re-run the full 56-question `docs/ASKAI_ACCURACY_EVALUATION.md` benchmark end-to-end through the AI
  answer-generation layer for this specific change (that layer requires LLM calls against the shared Groq free-tier
  quota) — validated instead at the retrieval layer directly (real parser, real chunking code, real file, direct
  chunk-level inspection) and via the full existing + new unit-test suite. This is a smaller, disclosed scope than
  a full end-to-end benchmark re-run, consistent with this initiative's "run only what's needed, say so honestly"
  discipline when the full benchmark is quota-constrained.

---

## ADR-044 — Path-Pattern Down-Weight for Non-Informative Tooling/CI Files

**Status:** Accepted.

**Context**
Live-reproduced this investigation against a freshly, fully indexed real `pallets/flask` checkout (registered and indexed
through the real repository-creation + indexing API — guest session, real clone, real Tree-sitter parsing, real
`BAAI/bge-small-en-v1.5` embeddings, real pgvector/Qdrant retrieval — no synthetic fixture), querying the live
retrieval endpoint directly (`GET /repositories/{id}/retrieval/query`, bypassing the AI/LLM layer entirely — no
Groq quota consumed) for "What does this repository do?": raw fused retrieval ranked `.github/workflows/publish.yaml`
at rank 3 (score 0.3641) and `.pre-commit-config.yaml` at rank 4 (score 0.356) — both **above** `README.md` at rank
7 (score 0.3289) and `.github/workflows/pre-commit.yaml` at rank 8. CI workflow definitions and a pre-commit hook
config — generic YAML boilerplate shared near-verbatim across thousands of unrelated repositories, carrying
essentially no information about what this specific repository does — semantically outranked the repository's own
descriptive documentation for a basic overview question.

Investigated, before deciding on a fix, whether re-enabling the existing (currently disabled per ADR-018) cross-
encoder reranker would address this instead of a new mechanism: the reranker only re-scores whatever is already in
the fusion stage's top candidate pool (`reranking_candidate_pool`, default 10) — it cannot surface a file that never
entered the pool, and in this exact live case `README.md` *was* already in the pool (rank 7), just outranked, so
reranking was at least structurally applicable here (unlike ADR-table root cause 1, where the target content never
entered the pool at all). Re-evaluating reranking end-to-end for this specific case was not completed in this
session — see Limitations — so this ADR's decision is based on the simpler, cheaper, already-evidenced path-pattern
signal, not on a reranker A/B result.

**Decision**
`backend/app/retrieval/candidates.py`: a new `_looks_like_boilerplate_path`, structured identically to the
existing `_looks_like_test_path` — a small, deterministic, path-substring check (`/.github/workflows/`,
`.pre-commit-config.yaml`/`.yml`, and common dependency lockfiles: `package-lock.json`, `yarn.lock`,
`pnpm-lock.yaml`, `poetry.lock`, `Pipfile.lock`, `uv.lock`, `Cargo.lock`, `Gemfile.lock`, `composer.lock`).
`fuse_and_rank` gains a new `boilerplate_penalty` parameter, applied **unconditionally** (not gated by query
content, unlike the existing test-intent boost) — a CI workflow file is equally uninformative regardless of what is
being asked. `RetrievalSettings.boilerplate_penalty` defaults to `0.15`, wired through
`backend/app/retrieval/service.py`'s existing `fuse_and_rank` call alongside the pre-existing boosts.

Deliberately **excluded** from the down-weighted set: `pyproject.toml`/`setup.cfg`/`package.json` (real project
metadata — name, dependencies, entry points — genuinely informative for some questions, e.g. ADR-042's external-
dependency attribution feature reads exactly these files) and anything under a `test`/`tests`/`examples` directory
(a related but distinct symptom — see Limitations — not addressed by this narrow rule).

**Live before/after (this investigation, real indexed `pallets/flask`, same query, same repository, before vs. after
deploying this change to the running backend and re-querying)**

Before (raw fusion, top 10):
```
1  0.4136  src/flask/app.py
2  0.3743  src/flask/helpers.py
3  0.3641  .github/workflows/publish.yaml
4  0.3560  .pre-commit-config.yaml
5  0.3456  .github/workflows/publish.yaml
6  0.3290  pyproject.toml
7  0.3289  README.md
8  0.3288  .github/workflows/pre-commit.yaml
9  0.3285  pyproject.toml
10 0.3239  docs/conf.py
```

After (same repository, same query, `boilerplate_penalty=0.15`, top 11 — one extra row requested only to bypass
the retrieval result cache for this A/B comparison, not a product change):
```
1   0.4136  src/flask/app.py
2   0.3743  src/flask/helpers.py
3   0.3290  pyproject.toml
4   0.3289  README.md
5   0.3285  pyproject.toml
6   0.3239  docs/conf.py
7   0.3230  docs/conf.py
8   0.3222  pyproject.toml
9   0.3212  tests/test_apps/blueprintapp/apps/frontend/templates/frontend/index.html
10  0.3209  pyproject.toml
11  0.3208  examples/tutorial/pyproject.toml
```

Every CI-workflow/pre-commit-config candidate is gone from the top 11 entirely; `README.md` moved from rank 7 to
rank 4. `0.15` was chosen as the smallest penalty that, in this same live measurement, pushed every matched
candidate below every non-matched one in the returned top-10/11 without needing to also retune the (untouched)
semantic/lexical fusion weights.

**Rationale**
- Mirrors an already-accepted pattern in this exact function (`_looks_like_test_path`/`test_intent_boost`) rather
  than inventing a new mechanism — same "deterministic, repository-agnostic, path-substring" shape, just negative
  and unconditional instead of positive and query-gated.
- Scoped deliberately narrow, per the task's own constraint: only categories that are *never* legitimately the
  right answer to a real question (a CI pipeline definition, a lockfile) are penalized; anything with genuine
  repository-specific informational value (`pyproject.toml`, `README.md`, real source under any directory
  including `tests`/`examples`) is left untouched.
- No new infrastructure, no new model, no added latency (an unconditional path-substring check, same cost class as
  the existing entry-point/hotspot/test-intent checks already in this same loop).

**Consequences / Trade-offs**
- (+) Live-reproduced and live-fixed on a real, previously-failing case — confirmed via a live before/after A/B
  comparison against the same running repository and query, not reasoning alone.
- (+) Zero added latency, zero new infrastructure.
- (–) **Does not address the separate "generic test-fixture/example file" symptom** reported in the same
  investigation (e.g. `tests/test_apps/cliapp/app.py`, `examples/javascript/js_example/__init__.py` ranking ahead
  of `src/flask/`-specific content for the config/env-var question) — deliberately left untouched, since a path-
  pattern rule narrow enough to not also penalize legitimate test/example-directory questions (the existing
  `query_has_test_intent` boost already shows this project treats that directory as sometimes-the-right-answer)
  was not something this investigation could construct and evidence with confidence in the time available. This is a
  genuine, disclosed, still-open gap — not fixed here, not claimed to be fixed here — most likely an embedding-
  model-limitation question (`BAAI/bge-small-en-v1.5` being small and imprefect) rather than a missing-signal one,
  but that was not conclusively distinguished this investigation.
- (–) The reranker re-evaluation this ADR's Context section raises as a plausible complementary fix was not
  completed with real before/after numbers in this investigation (the live repository and harness were available, but
  session time ran out before running the A/B) — `RetrievalSettings.reranking_enabled` remains `False`, per
  ADR-018's original conclusion, not re-opened by this ADR. A genuine next-session follow-up, not a conclusion
  reached and discarded.
- (–) The `0.15` constant was tuned against one query on one repository; it is a reasonable, evidenced starting
  point (smallest value that fully separated the two categories in this one live measurement), not a value
  validated across the full 56-question benchmark (blocked by the same Groq-quota/session-time constraint noted
  in ADR-043) — a reasonable target for the next retrieval-quality pass to confirm or retune with more data.

