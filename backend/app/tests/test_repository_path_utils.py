"""Regression tests for ADR-031's path-separator normalization.

Covers the root cause the AskAI accuracy audit confirmed live: a
``Repository.local_path`` persisted with Windows-style separators (written
by a process that once ran bare-metal on Windows) silently fails to
resolve once the backend runs on Linux, because a literal backslash in a
path string is not a directory separator there — it degrades a correct
evidence retrieval into a false "insufficient evidence" answer with no
error raised anywhere.

These tests exercise the shared helpers in ``app.repository.utils``
directly (``to_storage_string``, ``normalize_path_string``,
``resolve_repository_file_path``) so every module that re-reads a
repository's source text (Retrieval's reranker, Ingestion's parsing/
call-graph passes, Knowledge's embedding pass) is covered through one
central contract rather than duplicated per-module tests.
"""
from __future__ import annotations

import uuid
from pathlib import Path

import pytest

from app.repository.utils import (
    build_local_path,
    local_clone_root,
    normalize_path_string,
    resolve_repository_file_path,
    to_storage_string,
)


class TestToStorageString:
    def test_build_local_path_always_renders_posix(self, tmp_path: Path) -> None:
        """``build_local_path``'s result must always be stored with ``/``, regardless of the running OS."""
        repository_id = uuid.uuid4()
        local_path = build_local_path(tmp_path, repository_id)
        stored = to_storage_string(local_path)
        assert "\\" not in stored
        assert stored.endswith(f"/{repository_id}")


class TestNormalizePathString:
    def test_backslashes_become_forward_slashes(self) -> None:
        assert normalize_path_string("data\\repositories\\abc-123") == "data/repositories/abc-123"

    def test_already_posix_is_unchanged(self) -> None:
        assert normalize_path_string("data/repositories/abc-123") == "data/repositories/abc-123"

    def test_mixed_separators_are_fully_normalized(self) -> None:
        assert normalize_path_string("data\\repositories/abc-123\\sub") == "data/repositories/abc-123/sub"


class TestResolveRepositoryFilePath:
    def test_windows_style_stored_local_path_resolves(self, tmp_path: Path) -> None:
        """The exact bug: a `local_path` written by a Windows process, read back on any OS.

        Simulates the five repositories the audit found affected — indexed
        while the backend ran bare-metal on Windows, now served from a Linux
        container — regardless of which OS actually runs this test.
        """
        nested = tmp_path / "src" / "nested"
        nested.mkdir(parents=True)
        (nested / "module.py").write_text("print('hi')\n", encoding="utf-8")

        windows_style_local_path = str(tmp_path).replace("/", "\\")
        resolved = resolve_repository_file_path(windows_style_local_path, "src/nested/module.py")

        assert resolved is not None
        assert resolved.read_text(encoding="utf-8") == "print('hi')\n"

    def test_linux_style_stored_local_path_resolves(self, tmp_path: Path) -> None:
        (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")

        posix_style_local_path = str(tmp_path).replace("\\", "/")
        resolved = resolve_repository_file_path(posix_style_local_path, "a.py")

        assert resolved is not None
        assert resolved.read_text(encoding="utf-8") == "x = 1\n"

    def test_relative_path_with_backslashes_also_normalizes(self, tmp_path: Path) -> None:
        """A stored relative (``File.path``) side with backslashes also normalizes, defensively."""
        nested = tmp_path / "pkg"
        nested.mkdir()
        (nested / "mod.py").write_text("ok\n", encoding="utf-8")

        resolved = resolve_repository_file_path(str(tmp_path), "pkg\\mod.py")

        assert resolved is not None
        assert resolved.read_text(encoding="utf-8") == "ok\n"

    def test_nested_directories_and_filenames(self, tmp_path: Path) -> None:
        deep = tmp_path / "a" / "b" / "c"
        deep.mkdir(parents=True)
        (deep / "deeply nested file.py").write_text("deep\n", encoding="utf-8")

        resolved = resolve_repository_file_path(str(tmp_path), "a/b/c/deeply nested file.py")

        assert resolved is not None
        assert resolved.read_text(encoding="utf-8") == "deep\n"

    def test_missing_file_resolves_to_a_path_that_does_not_exist(self, tmp_path: Path) -> None:
        """Resolution itself succeeds (it's a pure path computation); only the later read fails.

        Callers (``read_candidate_text`` et al.) are responsible for
        turning a subsequent ``OSError`` into ``None`` — this just proves
        the resolver doesn't silently swallow a missing file as a
        traversal rejection.
        """
        resolved = resolve_repository_file_path(str(tmp_path), "does/not/exist.py")

        assert resolved is not None
        assert not resolved.exists()

    def test_empty_local_path_returns_none(self) -> None:
        assert resolve_repository_file_path("", "a.py") is None

    def test_empty_relative_path_returns_none(self, tmp_path: Path) -> None:
        assert resolve_repository_file_path(str(tmp_path), "") is None

    @pytest.mark.parametrize(
        "traversal_path",
        [
            "../outside.py",
            "../../etc/passwd",
            "a/../../outside.py",
            "..\\..\\windows\\system32\\config",
            "/etc/passwd",
            "C:/Windows/System32/config",
            "C:\\Windows\\System32\\config",
        ],
    )
    def test_path_traversal_is_rejected(self, tmp_path: Path, traversal_path: str) -> None:
        assert resolve_repository_file_path(str(tmp_path), traversal_path) is None

    def test_traversal_that_nets_back_inside_root_is_still_rejected(self, tmp_path: Path) -> None:
        """Conservative-by-design: any ``..`` component is refused, even one that would net-resolve
        back inside the root — simpler to reason about and audit than permitting some ``..`` usages."""
        (tmp_path / "real.py").write_text("ok\n", encoding="utf-8")
        assert resolve_repository_file_path(str(tmp_path), "sub/../real.py") is None

    def test_existing_indexed_repository_compatibility(self, tmp_path: Path) -> None:
        """A repository row stored (pre-fix) with Windows separators still resolves every file it indexed."""
        (tmp_path / "lib").mkdir()
        (tmp_path / "lib" / "index.js").write_text("module.exports = {};\n", encoding="utf-8")
        (tmp_path / "README.md").write_text("# cors\n", encoding="utf-8")

        legacy_local_path = str(tmp_path).replace("/", "\\")

        for relative_path, expected in (
            ("lib/index.js", "module.exports = {};\n"),
            ("README.md", "# cors\n"),
        ):
            resolved = resolve_repository_file_path(legacy_local_path, relative_path)
            assert resolved is not None, relative_path
            assert resolved.read_text(encoding="utf-8") == expected


class TestLocalCloneRoot:
    def test_normalizes_windows_style_local_path(self, tmp_path: Path) -> None:
        legacy_local_path = str(tmp_path).replace("/", "\\")
        root = local_clone_root(legacy_local_path)
        assert root == Path(tmp_path)
