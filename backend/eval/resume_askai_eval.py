"""Resume runner for the AskAI 56-question benchmark (2026-11-28).

Reruns only the questions that did not complete with a real LLM call in the
prior session (``results.json`` entries containing an ``"error"`` key), plus
any multi-turn question whose predecessor in its ``depends_on`` chain failed
last time (which left it with ``history_turns_loaded == 0`` / unresolved,
even though the question itself technically "completed" without raising).

This script does NOT re-run questions that already completed cleanly with a
valid (for multi-turn: correctly-resolved) result -- it merges new results
into the existing results.json, preserving everything that was already good.

Read-only w.r.t. production code; same pipeline entry points as
run_askai_eval.py (see that script's docstring for the direct-call vs.
via-service distinction). Must be run inside the codesage-backend container.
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

# IDs still erroring as of the second resume pass (2026-11-28, run 2).
FAILED_LAST_SESSION = {
    "Q32", "Q33", "Q35", "Q36", "Q37", "Q38", "Q39", "Q40", "Q41", "Q42",
    "Q43", "Q44", "Q45", "Q46", "Q47a", "Q48b", "Q49a", "Q49b", "Q55a", "Q55b",
}
# Multi-turn questions that "completed" (no exception) but whose predecessor
# in the depends_on chain failed, leaving them with history_turns_loaded=0 /
# resolved_query=None -- these must be re-run together with their partner so
# the conversation chain is genuinely exercised, not just replayed standalone.
STALE_CHAIN_HALVES = {"Q47b", "Q48a"}

RERUN_IDS = FAILED_LAST_SESSION | STALE_CHAIN_HALVES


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

    existing: dict[str, dict] = {}
    if OUTPUT_PATH.exists():
        existing = json.loads(OUTPUT_PATH.read_text(encoding="utf-8"))

    results: dict[str, dict] = dict(existing)  # start from what we already have
    conversation_ids: dict[str, uuid.UUID] = {}
    quota_exhausted = False
    attempted: list[str] = []
    newly_ok: list[str] = []
    still_failed: list[str] = []

    for q in benchmark["questions"]:
        qid = q["id"]
        repo_id = repos[q["repo"]]
        depends_on = q.get("depends_on")
        is_multi_turn = q.get("category") == "multi_turn"

        # Decide whether this question needs a conversation_id this run.
        # For multi-turn chains, if we are re-running a later half, we must
        # also have (re)run its predecessor this same process so the
        # in-memory conversation_ids map has a valid, freshly-persisted id.
        needs_rerun = qid in RERUN_IDS

        if is_multi_turn:
            if depends_on is not None:
                # Only safe to reuse a persisted predecessor id if we did NOT
                # re-run the predecessor this session (predecessor already
                # good) -- otherwise we must use the id generated this run.
                if depends_on in conversation_ids:
                    conversation_id = conversation_ids[depends_on]
                elif needs_rerun:
                    # This question genuinely needs a rerun, but its
                    # predecessor wasn't rerun this session (already good) --
                    # its existing persisted conversation_id isn't retrievable
                    # from results.json, so we must rerun the predecessor too.
                    needs_rerun = True
                    conversation_id = None
                else:
                    # This question did NOT need a rerun -- leave it alone,
                    # do not force a rerun just because its predecessor's id
                    # isn't in our in-memory map this session.
                    conversation_id = None
            else:
                conversation_id = None
            if needs_rerun and conversation_id is None:
                conversation_id = uuid.uuid4()
            if conversation_id is not None:
                conversation_ids[qid] = conversation_id
        else:
            conversation_id = None

        if not needs_rerun:
            continue

        attempted.append(qid)
        print(f"=== Re-running {qid} ({q['repo']}): {q['query'][:70]!r}", file=sys.stderr, flush=True)
        try:
            if qid == "Q33":
                first = await run_via_service(session_factory, settings, repo_id, q["query"], force_refresh=True)
                second = await run_via_service(session_factory, settings, repo_id, q["query"], force_refresh=False)
                results[qid] = {"first_call": first, "second_call": second}
            elif qid == "Q34":
                result = await run_via_service(session_factory, settings, repo_id, q["query"], force_refresh=False)
                results[qid] = {"call": result}
            else:
                result = await run_direct(session_factory, settings, repo_id, q["query"], conversation_id=conversation_id)
                results[qid] = result
            newly_ok.append(qid)
        except Exception as exc:  # noqa: BLE001
            print(f"!!! {qid} FAILED: {exc}", file=sys.stderr)
            traceback.print_exc()
            results[qid] = {"error": str(exc), "traceback": traceback.format_exc()}
            still_failed.append(qid)
            if "rate_limit_exceeded" in str(exc) or "429" in str(exc):
                quota_exhausted = True
            # Write partial progress immediately so a crash mid-run doesn't lose work.
            OUTPUT_PATH.write_text(json.dumps(results, indent=2, default=str), encoding="utf-8")
            if quota_exhausted:
                print("!!! Quota appears exhausted (rate_limit_exceeded). Stopping early.", file=sys.stderr)
                break

        OUTPUT_PATH.write_text(json.dumps(results, indent=2, default=str), encoding="utf-8")

    print(f"Wrote results to {OUTPUT_PATH}", file=sys.stderr)
    print(f"Attempted: {len(attempted)} {attempted}", file=sys.stderr)
    print(f"Newly OK: {len(newly_ok)} {newly_ok}", file=sys.stderr)
    print(f"Still failed: {len(still_failed)} {still_failed}", file=sys.stderr)
    print(f"Quota exhausted mid-run: {quota_exhausted}", file=sys.stderr)


if __name__ == "__main__":
    asyncio.run(main())
