import asyncio, sys, json, uuid
sys.path.insert(0, "/app")

from sqlalchemy import select
from app.db.postgres import get_session_factory
from app.models.file import File
from app.models.knowledge_chunk import KnowledgeChunk


async def check_repo(session_factory, repo_id: uuid.UUID, repo_name: str):
    gaps_found = 0
    files_checked = 0
    async with session_factory() as session:
        files = (await session.execute(select(File).where(File.repository_id == repo_id))).scalars().all()
        for f in files:
            chunks = (await session.execute(
                select(KnowledgeChunk).where(KnowledgeChunk.file_id == f.id)
            )).scalars().all()
            if not chunks:
                continue
            files_checked += 1
            # Read actual file content from disk to know true line count + content.
            local_path = f"/app/data/repositories/{repo_id}/{f.path}"
            try:
                with open(local_path, "r", encoding="utf-8", errors="replace") as fh:
                    lines = fh.read().splitlines()
            except FileNotFoundError:
                continue
            total = len(lines)
            covered = set()
            for c in chunks:
                if c.start_line is not None and c.end_line is not None:
                    covered.update(range(c.start_line, c.end_line + 1))
            missing = [i for i in range(1, total + 1) if i not in covered]
            # Only flag missing lines that have real (non-whitespace) content.
            missing_nonblank = [i for i in missing if lines[i - 1].strip()]
            if missing_nonblank:
                gaps_found += 1
                print(f"  GAP in {f.path}: {len(missing_nonblank)} non-blank lines not covered by any chunk, "
                      f"e.g. line {missing_nonblank[0]}: {lines[missing_nonblank[0]-1]!r}")
    print(f"{repo_name}: {files_checked} files with chunks checked, {gaps_found} files with real coverage gaps")


async def main():
    benchmark = json.loads(open("/app/eval/askai_accuracy_benchmark.json").read())
    session_factory = get_session_factory()
    for name, repo_id_str in benchmark["repositories"].items():
        await check_repo(session_factory, uuid.UUID(repo_id_str), name)

asyncio.run(main())
