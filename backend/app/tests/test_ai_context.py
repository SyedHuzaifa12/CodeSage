"""Unit tests for evidence selection and context construction (Sprint 5)."""
from __future__ import annotations

import uuid
from pathlib import Path

import pytest
import pytest_asyncio

from app.ai.engine.context import _parse_declared_dependencies, build_context, select_evidence
from app.ai.schemas.intent import QueryIntent
from app.core.config import Settings
from app.db.postgres import check_postgres_connection, get_session_factory
from app.models.repository import Repository
from app.retrieval.schemas import EvidenceResult


@pytest_asyncio.fixture
async def infra():
    if not await check_postgres_connection():
        pytest.skip("Postgres not reachable — skipping integration test.")
    yield

REPO = uuid.uuid4()


def make_evidence(rank: int, file_path: str, score: float, **kwargs) -> EvidenceResult:
    return EvidenceResult(
        rank=rank, final_score=score, repository_id=REPO, file_id=uuid.uuid4(), file_path=file_path,
        chunk_id=None, symbol_id=None, symbol_name=kwargs.get("symbol_name"), qualified_name=None,
        symbol_type=kwargs.get("symbol_type"), start_line=kwargs.get("start_line", 1), end_line=kwargs.get("end_line", 5),
        language="Python", sources=["semantic"], source_scores=[], reasons=[],
    )


class TestSelectEvidence:
    def test_respects_max_items(self) -> None:
        cfg = Settings().ai
        results = [make_evidence(i, f"file_{i}.py", 1.0 - i * 0.01) for i in range(20)]
        selected = select_evidence(results, QueryIntent.GENERAL, cfg)
        assert len(selected) <= cfg.max_evidence_items

    def test_diversity_cap_limits_items_per_file(self) -> None:
        cfg = Settings().ai
        results = [make_evidence(i, "same_file.py", 1.0 - i * 0.01) for i in range(10)]
        selected = select_evidence(results, QueryIntent.GENERAL, cfg)
        assert len(selected) == cfg.max_evidence_per_file

    def test_implementation_intent_allows_more_depth_per_file(self) -> None:
        cfg = Settings().ai
        results = [make_evidence(i, "same_file.py", 1.0 - i * 0.01) for i in range(10)]
        general_selected = select_evidence(results, QueryIntent.GENERAL, cfg)
        impl_selected = select_evidence(results, QueryIntent.IMPLEMENTATION, cfg)
        assert len(impl_selected) > len(general_selected)

    def test_preserves_rank_order(self) -> None:
        cfg = Settings().ai
        results = [make_evidence(i, f"file_{i}.py", 1.0 - i * 0.01) for i in range(3)]
        selected = select_evidence(results, QueryIntent.GENERAL, cfg)
        assert [item.file_path for item in selected] == ["file_0.py", "file_1.py", "file_2.py"]

    def test_empty_results_returns_empty(self) -> None:
        cfg = Settings().ai
        assert select_evidence([], QueryIntent.GENERAL, cfg) == []

    def test_informativeness_aware_cap_prefers_substantive_chunk_over_boilerplate(self) -> None:
        """ADR-035 regression, modeled directly on the live Q02 reproduction.

        Rank order: [0] a 1-line near-empty chunk (ranks first on raw
        score), [1] another 1-line near-empty chunk (ranks second, would
        have filled the old cap's 2nd slot), [2] the real, substantive,
        40-line chunk that actually answers the question (ranked third).
        With an explicit ``max_evidence_per_file=2`` (the pre-ADR-037
        value), the old hard-rank-order cap kept [0, 1] and dropped [2]
        entirely. The fix must keep [0] (top match, never demoted) and
        [2] (the one informative chunk), dropping [1]. Uses an explicit
        cap override rather than the live default so this test keeps
        verifying the cap=2 code path regardless of what the
        default/deployment env var is set to (see ADR-037 / the
        dedicated cap=3-default test below for the current production
        behavior).
        """
        cfg = Settings().ai.model_copy(update={"max_evidence_per_file": 2})
        results = [
            make_evidence(0, "lib/index.js", 0.9, start_line=211, end_line=211),
            make_evidence(1, "lib/index.js", 0.85, start_line=36, end_line=36),
            make_evidence(2, "lib/index.js", 0.7, start_line=1, end_line=40),
        ]
        selected = select_evidence(results, QueryIntent.GENERAL, cfg)
        assert len(selected) == 2
        kept_ranges = [(item.start_line, item.end_line) for item in selected]
        assert (211, 211) in kept_ranges
        assert (1, 40) in kept_ranges
        assert (36, 36) not in kept_ranges

    def test_top_ranked_candidate_is_never_demoted(self) -> None:
        """Even if every one of a file's candidates is boilerplate-sized, the top match is always kept."""
        cfg = Settings().ai.model_copy(update={"max_evidence_per_file": 2})
        results = [
            make_evidence(0, "routes.ts", 0.9, start_line=4, end_line=4),
            make_evidence(1, "routes.ts", 0.8, start_line=5, end_line=5),
            make_evidence(2, "routes.ts", 0.7, start_line=6, end_line=6),
        ]
        selected = select_evidence(results, QueryIntent.GENERAL, cfg)
        assert len(selected) == 2
        assert selected[0].start_line == 4  # the top-ranked one is always first and always kept

    def test_falls_back_to_rank_order_when_not_enough_informative_candidates(self) -> None:
        """If a file has only one informative candidate total, the remaining slot still fills from rank order."""
        cfg = Settings().ai.model_copy(update={"max_evidence_per_file": 2})
        results = [
            make_evidence(0, "f.py", 0.9, start_line=1, end_line=1),
            make_evidence(1, "f.py", 0.8, start_line=2, end_line=40),  # the only informative one
            make_evidence(2, "f.py", 0.7, start_line=3, end_line=3),
        ]
        selected = select_evidence(results, QueryIntent.GENERAL, cfg)
        assert len(selected) == 2
        kept_ranges = {(item.start_line, item.end_line) for item in selected}
        assert (1, 1) in kept_ranges  # top match, always kept
        assert (2, 40) in kept_ranges  # the one informative candidate

    def test_adr037_default_cap_is_three_and_fixes_uniform_fallback_window_case(self) -> None:
        """ADR-037 regression: with no explicit override, the code-level default

        (``AISettings.max_evidence_per_file``, independent of any deployment
        env var) must be 3, and that cap must be sufficient to keep ALL
        THREE of a uniform-fallback-chunked file's top candidates — exactly
        the live-reproduced cors ``lib/index.js``/``optionsSuccessStatus``
        case (docs/ASKAI_ACCURACY_IMPROVEMENTS.md §6.1 / ADR-037), where
        every candidate from the file has an equally "informative" (or
        equally boilerplate) line span, so no heuristic can pick between
        them -- the only fix is room for one more slot.
        """
        from app.core.config import AISettings

        assert AISettings.model_fields["max_evidence_per_file"].default == 3

        cfg = AISettings(max_evidence_per_file=3)
        results = [
            make_evidence(0, "lib/index.js", 0.4743, start_line=211, end_line=238),
            make_evidence(1, "lib/index.js", 0.4614, start_line=36, end_line=75),
            make_evidence(2, "lib/index.js", 0.4589, start_line=1, end_line=40),  # contains optionsSuccessStatus
            make_evidence(3, "lib/index.js", 0.4556, start_line=176, end_line=215),
        ]
        selected = select_evidence(results, QueryIntent.GENERAL, cfg)
        kept_ranges = {(item.start_line, item.end_line) for item in selected}
        assert len(selected) == 3
        assert (211, 238) in kept_ranges  # top match, always kept
        assert (1, 40) in kept_ranges  # previously dropped under cap=2 -- now kept
        assert (176, 215) not in kept_ranges  # 4th candidate still correctly excluded


@pytest.mark.asyncio
class TestBuildContext:
    """ADR-040: build_context now reads evidence text DB-first (KnowledgeChunk.content),
    disk-fallback second — these tests use a random, never-persisted REPO id, so every
    DB lookup here correctly finds no row and falls through to the same disk read this
    suite already exercised pre-ADR-040; the live-Postgres connection is still required
    because the DB lookup itself is a real query, not a mock.
    """

    async def test_reads_actual_source_text(self, infra, tmp_path: Path) -> None:
        (tmp_path / "auth.py").write_text("def login():\n    return True\n")
        repository = Repository(id=REPO, name="r", local_path=str(tmp_path), status="ready")
        evidence = [make_evidence(1, "auth.py", 0.9, symbol_name="login", start_line=1, end_line=2)]
        cfg = Settings().ai

        async with get_session_factory()() as session:
            context_text, enriched = await build_context(session, repository, evidence, QueryIntent.GENERAL, cfg)

        assert "def login():" in context_text
        assert "auth.py" in context_text
        assert len(enriched) == 1
        assert enriched[0]["text"] is not None

    async def test_missing_file_does_not_crash(self, infra, tmp_path: Path) -> None:
        repository = Repository(id=REPO, name="r", local_path=str(tmp_path), status="ready")
        evidence = [make_evidence(1, "does_not_exist.py", 0.9)]
        cfg = Settings().ai

        async with get_session_factory()() as session:
            context_text, enriched = await build_context(session, repository, evidence, QueryIntent.GENERAL, cfg)

        assert "source text unavailable" in context_text
        assert len(enriched) == 1
        assert enriched[0]["text"] is None

    async def test_empty_evidence_produces_placeholder_context(self, infra, tmp_path: Path) -> None:
        repository = Repository(id=REPO, name="r", local_path=str(tmp_path), status="ready")
        cfg = Settings().ai
        async with get_session_factory()() as session:
            context_text, enriched = await build_context(session, repository, [], QueryIntent.GENERAL, cfg)
        assert enriched == []
        assert "no repository evidence" in context_text.lower()

    async def test_respects_context_char_budget(self, infra, tmp_path: Path) -> None:
        (tmp_path / "big.py").write_text("x" * 5000 + "\n")
        (tmp_path / "big2.py").write_text("y" * 5000 + "\n")
        repository = Repository(id=REPO, name="r", local_path=str(tmp_path), status="ready")
        evidence = [
            make_evidence(1, "big.py", 0.9, start_line=1, end_line=1),
            make_evidence(2, "big2.py", 0.8, start_line=1, end_line=1),
        ]
        cfg = Settings()
        cfg.ai.max_context_chars = 1000

        async with get_session_factory()() as session:
            context_text, enriched = await build_context(session, repository, evidence, QueryIntent.GENERAL, cfg.ai)

        assert len(context_text) <= 1000 + 500  # generous slack for headers/delimiters
        assert len(enriched) <= 1

    async def test_architecture_overview_includes_repository_summary(self, infra, tmp_path: Path) -> None:
        from app.models.repository_intelligence import RepositoryIntelligence

        repository = Repository(id=REPO, name="r", local_path=str(tmp_path), status="ready")
        intelligence = RepositoryIntelligence(
            repository_id=REPO, languages={"Python": 10}, entry_points=["app.py"],
            architecture_hints=["Multi-language repository"],
        )
        cfg = Settings().ai

        async with get_session_factory()() as session:
            context_text, _ = await build_context(
                session, repository, [], QueryIntent.ARCHITECTURE_OVERVIEW, cfg, intelligence
            )

        assert "Repository Summary" in context_text
        assert "app.py" in context_text

    async def test_prefers_persisted_chunk_content_over_disk_even_when_disk_is_unavailable(self, infra) -> None:
        """ADR-040's actual fix, proven directly: simulates the hosted deployment topology
        (codesage-api and codesage-indexer have separate, ephemeral disks) by pointing
        ``local_path`` at a directory that does not exist at all — the old, disk-only
        code path would return no text for every candidate here, exactly reproducing the
        live-reported "insufficient evidence" bug on every question. With a real
        persisted ``KnowledgeChunk.content`` row and no disk access at all, the fix must
        still recover the evidence text.
        """
        from app.models.knowledge_chunk import KnowledgeChunk
        from app.models.file import File
        from app.repository import repository as repository_db

        repo_id = uuid.uuid4()
        file_id = uuid.uuid4()
        async with get_session_factory()() as session:
            repository = Repository(
                id=repo_id, name=f"adr040-no-disk-test-{uuid.uuid4().hex[:8]}",
                local_path="/this/path/does/not/exist/on/this/disk", status="ready", indexing_status="indexed",
            )
            session.add(repository)
            file_row = File(id=file_id, repository_id=repo_id, path="app.py", language="python")
            session.add(file_row)
            await session.flush()
            chunk = KnowledgeChunk(
                id=uuid.uuid4(), repository_id=repo_id, file_id=file_id, chunk_index=0, chunk_type="fallback",
                start_line=1, end_line=2, char_count=30, language="python", content_hash="x", file_content_hash="x",
                embedding_model_version="v1", content="def login():\n    return True\n",
            )
            session.add(chunk)
            await session.commit()

            evidence = [make_evidence(1, "app.py", 0.9, start_line=1, end_line=2)]
            evidence[0] = evidence[0].model_copy(update={"file_id": file_id, "chunk_id": chunk.id})
            cfg = Settings().ai

            try:
                context_text, enriched = await build_context(session, repository, evidence, QueryIntent.GENERAL, cfg)
                assert "def login():" in context_text
                assert enriched[0]["text"] is not None
                assert "return True" in enriched[0]["text"]
            finally:
                await repository_db.delete(session, repository)
                await session.commit()


class TestParseDeclaredDependencies:
    """ADR-042: extracting a flat dependency-name list from a manifest file's raw text."""

    def test_package_json_merges_dependencies_and_dev_dependencies(self) -> None:
        content = '{"dependencies": {"accepts": "^2.0.0", "router": "^2.2.0"}, "devDependencies": {"mocha": "^10.0.0"}}'
        assert _parse_declared_dependencies("package.json", content) == ["accepts", "router", "mocha"]

    def test_package_json_deduplicates_preserving_first_seen_order(self) -> None:
        content = '{"dependencies": {"a": "1"}, "devDependencies": {"a": "2", "b": "1"}}'
        assert _parse_declared_dependencies("package.json", content) == ["a", "b"]

    def test_malformed_package_json_degrades_to_empty_list_not_an_exception(self) -> None:
        assert _parse_declared_dependencies("package.json", "{not valid json") == []

    def test_package_json_with_no_dependency_sections_returns_empty_list(self) -> None:
        assert _parse_declared_dependencies("package.json", '{"name": "x", "version": "1.0.0"}') == []

    def test_requirements_txt_strips_version_specifiers_and_comments(self) -> None:
        content = "fastapi>=0.100.0\n# a comment\nuvicorn[standard]==0.30.0\n\n-r requirements-base.txt\npytest\n"
        assert _parse_declared_dependencies("requirements.txt", content) == ["fastapi", "uvicorn", "pytest"]

    def test_unrecognized_path_returns_empty_list(self) -> None:
        assert _parse_declared_dependencies("go.mod", "module example.com/x\n") == []


@pytest.mark.asyncio
class TestDependencyContextBlock:
    """ADR-042: build_context names a declared external dependency instead of a vague "insufficient evidence"."""

    async def _make_repository_with_manifest(self, session, path: str, content: str) -> Repository:
        from app.models.file import File
        from app.models.knowledge_chunk import KnowledgeChunk

        repository = Repository(
            id=uuid.uuid4(), name=f"adr042-deps-test-{uuid.uuid4().hex[:8]}",
            local_path="/tmp/does-not-need-to-exist", status="ready", indexing_status="indexed",
        )
        session.add(repository)
        file_row = File(id=uuid.uuid4(), repository_id=repository.id, path=path, language=None)
        session.add(file_row)
        await session.flush()
        chunk = KnowledgeChunk(
            id=uuid.uuid4(), repository_id=repository.id, file_id=file_row.id, chunk_index=0, chunk_type="fallback",
            start_line=1, end_line=content.count("\n") + 1, char_count=len(content), language=None,
            content_hash="x", file_content_hash="x", embedding_model_version="v1", content=content,
        )
        session.add(chunk)
        await session.commit()
        return repository

    async def test_adds_dependency_block_when_package_json_is_indexed(self, infra) -> None:
        from app.repository import repository as repository_db

        async with get_session_factory()() as session:
            manifest = '{"dependencies": {"router": "^2.2.0", "accepts": "^2.0.0"}}'
            repository = await self._make_repository_with_manifest(session, "package.json", manifest)
            try:
                context_text, _ = await build_context(session, repository, [], QueryIntent.GENERAL, Settings().ai)
                assert "External Dependencies" in context_text
                assert "router" in context_text
                assert "accepts" in context_text
            finally:
                await repository_db.delete(session, repository)
                await session.commit()

    async def test_no_dependency_block_when_no_manifest_is_indexed(self, infra, tmp_path: Path) -> None:
        repository = Repository(id=REPO, name="r", local_path=str(tmp_path), status="ready")
        async with get_session_factory()() as session:
            context_text, _ = await build_context(session, repository, [], QueryIntent.GENERAL, Settings().ai)
        assert "External Dependencies" not in context_text
