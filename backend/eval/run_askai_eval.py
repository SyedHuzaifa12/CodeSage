"""AskAI accuracy evaluation runner (2026-11-27).

Read-only evaluation script. Does NOT modify any production code,
models, or migrations. Runs the benchmark in
``askai_accuracy_benchmark.json`` through the REAL AI pipeline:

  * For ordinary (non-cache-test) questions, it calls
    ``app.ai.engine.orchestrator.run_pipeline`` directly with a state
    built exactly the way ``app.ai.services.ai_service.AIOrchestratorService.ask()``
    builds it. This is the identical engine code path (same function
    ``AIOrchestratorService.ask()`` calls) -- the only thing bypassed
    is the outer cache-lookup/cache-write/conversation-turn-persistence
    wrapper, which is intentional here so that every question gets a
    *fresh* run of retrieval/selection/context/reasoning/verification
    to inspect, instead of silently hitting a cache from a previous run.
  * For the two cache/isolation-specific questions (Q33, Q34), it calls
    the real, unmodified ``AIOrchestratorService.ask()`` (the actual
    production entry point, cache included), because the wrapper
    behavior itself is what is being tested there.

Must be run inside the codesage-backend container (needs DB/Redis/Qdrant
connectivity and the real LLM provider credentials already configured
there).
"""
from __future__ import annotations

import asyncio
import json
import sys
import time
import traceback
import uuid
from pathlib import Path

sys.path.insert(0, "/app")

from app.ai.engine.orchestrator import run_pipeline
from app.ai.graph.state import AIGraphState
from app.ai.memory import get_recent_turns, save_conversation_turn
from app.ai.services.ai_service import AIOrchestratorService
from app.core.config import get_settings
from app.db.postgres import get_session_factory
from app.repository import repository as repository_db

BENCHMARK_PATH = Path("/app/eval/askai_accuracy_benchmark.json")
OUTPUT_PATH = Path("/app/eval/results.json")


def evidence_result_to_dict(e) -> dict:
    return {
        "rank": e.rank, "final_score": e.final_score, "file_path": e.file_path,
        "symbol_name": e.symbol_name, "symbol_type": e.symbol_type,
        "start_line": e.start_line, "end_line": e.end_line,
        "sources": list(e.sources), "source_scores": [{"source": s.source, "score": s.score} for s in e.source_scores],
    }


def selected_evidence_to_dict(e: dict) -> dict:
    text = e.get("text")
    return {
        "file_path": e.get("file_path"), "symbol_name": e.get("symbol_name"),
        "start_line": e.get("start_line"), "end_line": e.get("end_line"),
        "retrieval_score": e.get("retrieval_score"), "retrieval_sources": e.get("retrieval_sources"),
        "text_available": text is not None, "text_len": len(text) if text else 0,
    }


async def run_direct(session_factory, settings, repo_id: uuid.UUID, query: str, *, conversation_id: uuid.UUID | None = None) -> dict:
    """Build state exactly like ai_service.ask() and call the real run_pipeline().

    ADR-036: when ``conversation_id`` is given (multi-turn benchmark
    questions), this now also performs the same history-loading and
    turn-persistence ai_service.ask() performs, so a dependent
    question (e.g. Q22b) genuinely sees Q22a's persisted turn as
    history through the real ``get_recent_turns``/``_history_node``
    path — not a runner-level simulation. The cache wrapper itself is
    still bypassed, same as every other non-cache-test question (see
    module docstring); this only adds the conversation-memory read/write
    that the wrapper would otherwise perform.
    """
    async with session_factory() as session:
        repository = await repository_db.get_by_id(session, repo_id)
        history_turns = []
        if conversation_id is not None:
            history_turns = await get_recent_turns(session, repository_id=repo_id, conversation_id=conversation_id)
        request_id = str(uuid.uuid4())
        initial_state: AIGraphState = {
            "request_id": request_id, "repository_id": repo_id, "repository": repository, "query": query,
            "top_k_override": None, "sources_override": None, "session": session, "settings": settings,
            "retry_count": 0, "force_insufficient": False, "stage_latency_ms": {},
            "conversation_id": conversation_id, "history_turns": history_turns, "resolved_query": None,
        }
        started = time.perf_counter()
        final_state = await run_pipeline(initial_state)
        elapsed_ms = int((time.perf_counter() - started) * 1000)

        retrieval_result = final_state.get("retrieval_result")
        response = final_state.get("final_response")

        if conversation_id is not None and response is not None:
            await save_conversation_turn(
                session, repository_id=repo_id, question=query, answer=response.answer,
                intent=response.metadata.intent, verification_status=response.verification.status,
                total_latency_ms=elapsed_ms, conversation_id=conversation_id,
                resolved_question=final_state.get("resolved_query"),
            )
            await session.commit()

        return {
            "query": query,
            "elapsed_ms": elapsed_ms,
            "intent": final_state["intent"].intent.value if final_state.get("intent") else None,
            "resolved_query": final_state.get("resolved_query"),
            "history_turns_loaded": len(history_turns),
            "retrieval_candidates_ranked": [evidence_result_to_dict(e) for e in retrieval_result.results] if retrieval_result else [],
            "retrieval_stats": retrieval_result.stats.model_dump() if retrieval_result else None,
            "selected_results_count": len(final_state.get("selected_results", []) or []),
            "selected_evidence": [selected_evidence_to_dict(e) for e in (final_state.get("selected_evidence") or [])],
            "context_text_len": len(final_state.get("context_text") or ""),
            "force_insufficient": final_state.get("force_insufficient", False),
            "llm_answer_text": (final_state.get("llm_answer") or {}).get("text"),
            "llm_provider": (final_state.get("llm_answer") or {}).get("provider"),
            "llm_model": (final_state.get("llm_answer") or {}).get("model"),
            "verification_status": final_state["verification"].status.value if final_state.get("verification") else None,
            "verification_reasons": final_state["verification"].reasons if final_state.get("verification") else [],
            "retry_count_final": final_state.get("retry_count", 0),
            "final_answer": response.answer if response else None,
            "final_citations": [c.model_dump() for c in response.evidence] if response else [],
            "final_relevant_files": response.relevant_files if response else [],
        }


async def run_via_service(session_factory, settings, repo_id: uuid.UUID, query: str, force_refresh: bool = False) -> dict:
    """Call the real, unmodified AIOrchestratorService.ask() -- used only for cache/isolation tests."""
    async with session_factory() as session:
        service = AIOrchestratorService(session, settings)
        started = time.perf_counter()
        response = await service.ask(repo_id, query, force_refresh=force_refresh)
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        await session.commit()
        return {
            "query": query, "elapsed_ms": elapsed_ms,
            "cache_hit": response.metadata.cache_hit,
            "verification_status": response.verification.status,
            "final_answer": response.answer,
            "final_citations": [c.model_dump() for c in response.evidence],
            "final_relevant_files": response.relevant_files,
            "repository_id": str(repo_id),
        }


async def main() -> None:
    benchmark = json.loads(BENCHMARK_PATH.read_text(encoding="utf-8"))
    repos = {k: uuid.UUID(v) for k, v in benchmark["repositories"].items()}
    settings = get_settings()
    session_factory = get_session_factory()

    results: dict[str, dict] = {}
    # ADR-036: threads one conversation_id across a depends_on chain so a
    # dependent multi-turn question (e.g. Q22b) genuinely loads its
    # predecessor's persisted turn as history, through the real pipeline.
    conversation_ids: dict[str, uuid.UUID] = {}

    for q in benchmark["questions"]:
        qid = q["id"]
        repo_id = repos[q["repo"]]
        print(f"=== Running {qid} ({q['repo']}): {q['query'][:70]!r}", file=sys.stderr, flush=True)
        try:
            if qid == "Q33":
                # Caching test: ask() twice back-to-back against cors.
                first = await run_via_service(session_factory, settings, repo_id, q["query"], force_refresh=True)
                second = await run_via_service(session_factory, settings, repo_id, q["query"], force_refresh=False)
                results[qid] = {"first_call": first, "second_call": second}
            elif qid == "Q34":
                # Isolation test: same query text, different repo, run right after Q33's cache writes.
                result = await run_via_service(session_factory, settings, repo_id, q["query"], force_refresh=False)
                results[qid] = {"call": result}
            else:
                depends_on = q.get("depends_on")
                conversation_id = None
                if depends_on is not None:
                    conversation_id = conversation_ids.get(depends_on)
                elif q.get("category") == "multi_turn":
                    conversation_id = uuid.uuid4()
                if conversation_id is not None:
                    conversation_ids[qid] = conversation_id
                result = await run_direct(session_factory, settings, repo_id, q["query"], conversation_id=conversation_id)
                results[qid] = result
        except Exception as exc:  # noqa: BLE001
            print(f"!!! {qid} FAILED: {exc}", file=sys.stderr)
            traceback.print_exc()
            results[qid] = {"error": str(exc), "traceback": traceback.format_exc()}

    OUTPUT_PATH.write_text(json.dumps(results, indent=2, default=str), encoding="utf-8")
    print(f"Wrote results to {OUTPUT_PATH}", file=sys.stderr)


if __name__ == "__main__":
    asyncio.run(main())
