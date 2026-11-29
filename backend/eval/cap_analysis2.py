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
    repos = {k: uuid.UUID(v) for k, v in benchmark["repositories"].items()}
    settings = get_settings()
    session_factory = get_session_factory()

    truncation_regressions = []

    async with session_factory() as session:
        service = RetrievalService(session, settings)
        for q in benchmark["questions"]:
            qid = q["id"]
            repo_id = repos[q["repo"]]
            query = q["query"]
            try:
                result = await service.query(repo_id, query, None, None)
            except Exception as exc:
                continue

            settings.ai.max_evidence_per_file = 2
            sel2 = select_evidence(result.results, QueryIntent.GENERAL, settings.ai)
            settings.ai.max_evidence_per_file = 3
            sel3 = select_evidence(result.results, QueryIntent.GENERAL, settings.ai)

            key2 = {(e.file_path, e.start_line, e.end_line) for e in sel2}
            key3 = {(e.file_path, e.start_line, e.end_line) for e in sel3}
            lost = key2 - key3  # present with cap=2's final 8, bumped out under cap=3's final 8
            if lost:
                truncation_regressions.append((qid, q["repo"], query[:60], sorted(lost), len(result.results)))

    print(f"Cases where a cap=2-selected item was bumped OUT of the final top-8 under cap=3: {len(truncation_regressions)}")
    for qid, repo, q, lost, n in truncation_regressions:
        print(f"  {qid} ({repo}, {n} candidates): {q!r} -> lost {lost}")

asyncio.run(main())
