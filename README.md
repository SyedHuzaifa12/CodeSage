# CodeSage

**Repository Intelligence & Context Engine for AI Coding Agents.**

CodeSage ingests a GitHub repository, builds a structural and semantic understanding of it (symbols, relationships, embeddings), and answers natural-language questions about the codebase with evidence-grounded, cited answers — instead of letting an LLM guess at a repo it has never actually read.

> Live demo: `https://codesage-ai-ask.netlify.app`
>
> The demo backend runs on a free hosting tier that sleeps when idle. The first request after a quiet period can take around 30 seconds while it wakes; later requests are fast.

---

## Why this exists

AI coding assistants are good at writing code but bad at *understanding a specific, unfamiliar repository* — they hallucinate function names, miss cross-file relationships, and can't explain *why* code is structured the way it is. CodeSage closes that gap: point it at a GitHub repo, and it builds a real knowledge base (parsed symbols, a relationship graph, vector embeddings) that a hybrid retrieval pipeline and an LLM reasoning layer can query honestly — every answer is traceable back to a real file, symbol, and line range, or the system says so when it can't support a claim.

## What it does

- **Ask AI** — ask questions about a repository in plain English and get grounded, cited answers, with multi-turn follow-up support ("what about the other one?" resolves correctly against prior turns).
- **Search** — hybrid semantic + lexical + structural code search across an indexed repository.
- **Graph** — interactive dependency/call-graph visualization of how files and symbols relate.
- **Reports** — auto-generated architecture and dependency reports with real, data-driven Mermaid diagrams (never LLM-invented).
- **Repository Explorer** — browse a repo's indexed structure, files, and symbols directly.

## How it works

```
GitHub URL
   │
   ▼
Clone & scan  ──►  Tree-sitter parsing (symbols, relationships)
   │                         │
   ▼                         ▼
Knowledge indexing    Structural graph (Postgres)
(chunking + embeddings → Qdrant)
   │
   ▼
Hybrid Retrieval  (semantic + lexical full-text + structural, fused & ranked)
   │
   ▼
LangGraph AI Engine  (linear pipeline: intent → retrieval → evidence selection → LLM reasoning
                       → deterministic citation verification → formatted answer)
   │
   ▼
Grounded answer with real file/symbol/line citations
```

The AI engine is a single, linear LangGraph workflow, not a multi-agent system (see ADR-008). Every retrieval source is real, not simulated: Postgres trigram + full-text search over symbol names, file paths, and persisted chunk source text; Qdrant vector search over code embeddings; a relationship graph for one-hop structural expansion (callers/callees/implementers). Answers are verified by a deterministic citation check — never a second LLM call — before being returned, and the system explicitly says "insufficient evidence" rather than inventing an answer when the evidence doesn't support one. A cross-encoder reranker is implemented but disabled by default (ADR-018).

## Architecture

A FastAPI modular monolith with strict module boundaries (repository management, ingestion/parsing, knowledge/embeddings, retrieval, AI orchestration, reports), backed by Postgres, Redis, and Qdrant, with a Next.js frontend. Every significant design decision — from the retrieval fusion formula to the indexing pipeline to multi-turn conversation memory — is documented as an Architecture Decision Record; this project has **44 ADRs** covering the system end-to-end.

### Tech stack

| Layer | Technology |
|---|---|
| Backend API | FastAPI, Python, async SQLAlchemy, Alembic |
| AI orchestration | LangGraph, Groq (LLM), FastEmbed / Cloudflare Workers AI (embeddings) |
| Code parsing | Tree-sitter (Python, JavaScript, TypeScript, Java) |
| Data stores | PostgreSQL, Redis, Qdrant (vector search) |
| Async indexing | Celery + Redis, with a distributed lock for race-free job dispatch; the hosted demo uses a Postgres-backed job queue (ADR-028). Re-indexing is incremental at the embedding stage: unchanged files (by content hash) skip re-embedding, while Tree-sitter parsing still re-runs for every file (ADR-025) |
| Frontend | Next.js 14 (App Router), TanStack Query, `@xyflow/react` for graph visualization |
| Auth | GitHub OAuth, guest sessions with quota-limited free usage |
| CI/CD | GitHub Actions (backend + frontend test suites on every push/PR) |
| Hosting | Netlify (frontend), Render (backend + indexer), Neon (Postgres), Upstash (Redis), Qdrant Cloud |

### Project structure

```
backend/
  app/
    repository/     # GitHub onboarding, cloning, lifecycle
    ingestion/       # File scanning, Tree-sitter parsing, symbol/relationship extraction
    knowledge/       # Chunking, embeddings, Qdrant indexing
    retrieval/       # Hybrid semantic + lexical + structural retrieval, fusion/ranking
    ai/              # LangGraph orchestration, prompts, evidence selection, verification
    reports/         # Architecture/dependency report generation
  alembic/           # Database migrations
  eval/              # Benchmark fixtures and evaluation scripts
frontend/
  src/app/           # Next.js App Router pages (Ask, Search, Graph, Reports, Explorer)
  src/components/     # UI components
docs/                 # Audits, evaluations, and design specs (local; gitignored)
ARCHITECTURE_DECISIONS.md   # The full ADR log (44 entries)
```

## Quality & evaluation

This isn't "ship it and hope" — AskAI's accuracy is benchmarked and regression-tested against a 56-question evaluation set spanning repository overview, feature/implementation questions, exact identifiers, cross-file reasoning, architecture questions, multi-turn conversations, and intentionally unanswerable negative controls, measuring Recall@5/@10, MRR, citation accuracy, and abstention quality — not just "does it run."

- **684 backend test functions** (pytest, several parametrized), run in CI on every push/PR against real Postgres, Redis, and Qdrant service containers.
- **135 frontend test cases** (Vitest) plus a full TypeScript typecheck and production build gate.
- **Benchmark status:** the most recent full benchmark run was cut short by the LLM provider's free-tier daily rate limit, so not all 56 questions completed. Its numbers are treated as partial and are not quoted here; a complete re-run is pending.
- A documented, evidence-driven audit trail: every accuracy fix (path normalization, lexical search, evidence selection, multi-turn memory, response formatting) is backed by a before/after measurement, not a guess.

## Getting started

### Prerequisites
- Docker and Docker Compose
- Node.js 20+
- A Groq API key (LLM) — free tier available

### Run locally

```bash
# 1. Clone and configure
git clone https://github.com/SyedHuzaifa12/CodeSage.git
cd CodeSage
cp .env.example .env        # fill in your GROQ_API_KEY

# 2. Start the backend stack (Postgres, Redis, Qdrant, API, indexer)
docker compose up -d

# 3. Start the frontend
cd frontend
npm install
npm run dev
```

The API is available at `http://localhost:8000`, the frontend at `http://localhost:3000`.

### Running tests

```bash
# Backend
cd backend
pytest app/tests

# Frontend
cd frontend
npm run typecheck && npm run test && npm run build
```

## License

Personal portfolio project — not currently licensed for reuse.
