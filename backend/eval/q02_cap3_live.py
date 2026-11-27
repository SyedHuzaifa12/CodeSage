import asyncio, sys, json, uuid, time
sys.path.insert(0, "/app")

from app.ai.engine.orchestrator import run_pipeline
from app.ai.graph.state import AIGraphState
from app.core.config import get_settings
from app.db.postgres import get_session_factory
from app.repository import repository as repository_db


async def main():
    benchmark = json.loads(open("/app/eval/askai_accuracy_benchmark.json").read())
    repo_id = uuid.UUID(benchmark["repositories"]["cors"])
    settings = get_settings()
    settings.ai.max_evidence_per_file = 3  # the candidate fix, applied in-process only
    session_factory = get_session_factory()
    q02 = [q for q in benchmark["questions"] if q["id"] == "Q02"][0]
    query = q02["query"]
    print("QUERY:", query)
    print("Ground truth note:", q02.get("notes"))

    async with session_factory() as session:
        repository = await repository_db.get_by_id(session, repo_id)
        initial_state: AIGraphState = {
            "request_id": str(uuid.uuid4()), "repository_id": repo_id, "repository": repository, "query": query,
            "top_k_override": None, "sources_override": None, "session": session, "settings": settings,
            "retry_count": 0, "force_insufficient": False, "stage_latency_ms": {},
            "conversation_id": None, "history_turns": [], "resolved_query": None,
        }
        final_state = await run_pipeline(initial_state)
        response = final_state.get("final_response")
        print("\nSELECTED EVIDENCE:")
        for e in final_state.get("selected_evidence") or []:
            print("  ", e.get("file_path"), e.get("start_line"), e.get("end_line"))
        print("\nANSWER:", response.answer if response else None)
        print("\nVERIFICATION:", final_state["verification"].status.value if final_state.get("verification") else None)
        print("CITATIONS:", [(c.file_path, c.start_line, c.end_line) for c in response.evidence] if response else None)

asyncio.run(main())
