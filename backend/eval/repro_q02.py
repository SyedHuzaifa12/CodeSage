import asyncio, sys, json, uuid
sys.path.insert(0, "/app")

from app.ai.engine.context import select_evidence
from app.ai.schemas.intent import QueryIntent
from app.core.config import get_settings
from app.db.postgres import get_session_factory
from app.repository import repository as repository_db
from app.retrieval.service import RetrievalService


async def main():
    benchmark = json.loads(open("/app/eval/askai_accuracy_benchmark.json").read())
    repo_id = uuid.UUID(benchmark["repositories"]["cors"])
    settings = get_settings()
    session_factory = get_session_factory()
    q02 = [q for q in benchmark["questions"] if q["id"] == "Q02"][0]
    query = q02["query"]
    print("QUERY:", query)

    async with session_factory() as session:
        repository = await repository_db.get_by_id(session, repo_id)
        service = RetrievalService(session, settings)
        result = await service.query(repo_id, query, None, None)
        print(f"total candidates: {len(result.results)}")
        for r in result.results:
            if "index.js" in r.file_path:
                print(" cand:", r.rank, r.file_path, r.start_line, r.end_line, round(r.final_score, 4), r.sources)

        for cap in (2, 3):
            settings.ai.max_evidence_per_file = cap
            sel = select_evidence(result.results, QueryIntent.GENERAL, settings.ai)
            print(f"--- cap={cap}: selected lines for lib/index.js ---")
            for s in sel:
                if "index.js" in s.file_path:
                    print("   SELECTED:", s.file_path, s.start_line, s.end_line, round(s.final_score, 4))

asyncio.run(main())
