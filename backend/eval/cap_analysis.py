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

    triggered = 0
    total = 0
    diffs = []

    async with session_factory() as session:
        service = RetrievalService(session, settings)
        for q in benchmark["questions"]:
            qid = q["id"]
            repo_id = repos[q["repo"]]
            query = q["query"]
            total += 1
            try:
                result = await service.query(repo_id, query, None, None)
            except Exception as exc:
                print(f"{qid}: retrieval error {exc}")
                continue

            settings.ai.max_evidence_per_file = 2
            sel2 = select_evidence(result.results, QueryIntent.GENERAL, settings.ai)
            settings.ai.max_evidence_per_file = 3
            sel3 = select_evidence(result.results, QueryIntent.GENERAL, settings.ai)

            key2 = {(e.file_path, e.start_line, e.end_line) for e in sel2}
            key3 = {(e.file_path, e.start_line, e.end_line) for e in sel3}
            added = key3 - key2
            if added:
                triggered += 1
                diffs.append((qid, q["repo"], query[:60], sorted(added)))

    print(f"\nTotal questions: {total}, cap-change-triggered: {triggered}")
    for qid, repo, q, added in diffs:
        print(f"  {qid} ({repo}): {q!r} -> added {added}")

asyncio.run(main())
