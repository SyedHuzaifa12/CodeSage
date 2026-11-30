"""Unit tests for symbol-aware and fallback chunking (Sprint 3, Knowledge module).

No database, no Qdrant, no embedding model — these exercise pure
in-memory logic in ``app.knowledge.chunking``.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Optional

from app.knowledge.chunking import MAX_CHUNK_CHARS, chunk_file
from app.knowledge.utils import sha256_text


@dataclass
class FakeSymbol:
    """A minimal stand-in for ``models.Symbol`` — only the fields chunking reads."""

    id: uuid.UUID
    start_line: int
    end_line: int
    parent_symbol_id: Optional[uuid.UUID] = None


def make_symbol(start_line: int, end_line: int, parent: Optional[uuid.UUID] = None) -> FakeSymbol:
    return FakeSymbol(id=uuid.uuid4(), start_line=start_line, end_line=end_line, parent_symbol_id=parent)


class TestSymbolAwareChunking:
    def test_one_chunk_per_top_level_symbol(self) -> None:
        source = "\n".join(f"line{i}" for i in range(1, 21))
        func_symbol = make_symbol(start_line=5, end_line=10)
        class_symbol = make_symbol(start_line=12, end_line=20)

        chunks = chunk_file(source, [func_symbol, class_symbol])

        symbol_chunks = [c for c in chunks if c.chunk_type == "symbol"]
        assert len(symbol_chunks) == 2
        assert symbol_chunks[0].start_line == 5 and symbol_chunks[0].end_line == 10
        assert symbol_chunks[1].start_line == 12 and symbol_chunks[1].end_line == 20
        assert symbol_chunks[0].symbol_id == str(func_symbol.id)

    def test_methods_are_not_separately_chunked(self) -> None:
        """A method (has a parent) must not produce its own chunk — it's already inside the class chunk."""
        source = "\n".join(f"line{i}" for i in range(1, 11))
        class_symbol = make_symbol(start_line=1, end_line=10)
        method_symbol = make_symbol(start_line=2, end_line=5, parent=class_symbol.id)

        chunks = chunk_file(source, [class_symbol, method_symbol])

        assert len(chunks) == 1
        assert chunks[0].symbol_id == str(class_symbol.id)

    def test_leading_content_before_first_symbol_becomes_a_fallback_chunk(self) -> None:
        source = "import os\nimport sys\n\ndef foo():\n    pass\n"
        foo_symbol = make_symbol(start_line=4, end_line=5)

        chunks = chunk_file(source, [foo_symbol])

        assert chunks[0].chunk_type == "fallback"
        assert "import os" in chunks[0].text
        assert chunks[1].chunk_type == "symbol"

    def test_no_leading_chunk_when_first_symbol_starts_at_line_one(self) -> None:
        source = "def foo():\n    pass\n"
        foo_symbol = make_symbol(start_line=1, end_line=2)

        chunks = chunk_file(source, [foo_symbol])

        assert len(chunks) == 1
        assert chunks[0].chunk_type == "symbol"

    def test_oversized_symbol_is_split_with_overlap(self) -> None:
        # Each line is long enough that ~50 lines comfortably exceeds MAX_CHUNK_CHARS.
        long_line = "x" * 200
        lines = [long_line] * 50
        source = "\n".join(lines)
        big_symbol = make_symbol(start_line=1, end_line=50)

        chunks = chunk_file(source, [big_symbol])

        assert len(chunks) > 1
        assert all(c.chunk_type == "symbol_split" for c in chunks)
        assert all(len(c.text) <= MAX_CHUNK_CHARS for c in chunks)
        # Full line-range coverage: first chunk starts at line 1, last ends at line 50.
        assert chunks[0].start_line == 1
        assert chunks[-1].end_line == 50
        # chunk_index is sequential and starts at 0.
        assert [c.chunk_index for c in chunks] == list(range(len(chunks)))

    def test_empty_symbol_span_is_skipped(self) -> None:
        # Single-line file where that one line is both the "symbol" and
        # whitespace-only — no leading content, no symbol text either.
        source = "   "
        blank_symbol = make_symbol(start_line=1, end_line=1)

        chunks = chunk_file(source, [blank_symbol])

        assert chunks == []

    def test_trailing_content_after_last_symbol_becomes_a_fallback_chunk(self) -> None:
        """ADR-033 regression: content after the LAST top-level symbol must never be dropped.

        Reproduces the live-confirmed bug: an Express-style route file where
        ``const router = express.Router();`` is the only top-level symbol
        Tree-sitter emits, and the entire ``router.post(path, mw, handler)``
        call — including the inline handler's full body — is a bare
        module-level expression statement with no symbol of its own. Before
        this fix, every line after the declared symbol's ``end_line`` was
        silently never chunked.
        """
        lines = [
            "const router = express.Router();",  # symbol, line 1
            "",
            "router.post('/signup', async (req, res) => {",
            "  const existingUser = await User.findOne({ email });",
            "  if (existingUser) {",
            "    throw new BadRequestError('Email in use');",
            "  }",
            "});",
        ]
        source = "\n".join(lines)
        router_symbol = make_symbol(start_line=1, end_line=1)

        chunks = chunk_file(source, [router_symbol])

        symbol_chunks = [c for c in chunks if c.chunk_type == "symbol"]
        trailing_chunks = [c for c in chunks if c.chunk_type == "fallback" and c.start_line > 1]
        assert len(symbol_chunks) == 1
        assert len(trailing_chunks) == 1
        assert trailing_chunks[0].start_line == 2
        assert trailing_chunks[0].end_line == len(lines)
        assert "Email in use" in trailing_chunks[0].text
        # Every line in the file is covered by some chunk.
        covered = {ln for c in chunks for ln in range(c.start_line, c.end_line + 1)}
        assert covered == set(range(1, len(lines) + 1))

    def test_gap_between_two_symbols_becomes_a_fallback_chunk(self) -> None:
        source = "\n".join(f"line{i}" for i in range(1, 21))
        first_symbol = make_symbol(start_line=1, end_line=5)
        second_symbol = make_symbol(start_line=15, end_line=20)

        chunks = chunk_file(source, [first_symbol, second_symbol])

        gap_chunks = [c for c in chunks if c.chunk_type == "fallback" and c.start_line == 6]
        assert len(gap_chunks) == 1
        assert gap_chunks[0].end_line == 14
        covered = {ln for c in chunks for ln in range(c.start_line, c.end_line + 1)}
        assert covered == set(range(1, 21))


class TestNestedSymbolSplitting:
    """ADR-043: an oversized symbol splits along its own nested children first.

    Reproduces the live-confirmed ``pallets/flask`` ``src/flask/config.py``
    case: a large ``Config`` class whose child methods (already parsed
    as ``Symbol`` rows with ``parent_symbol_id`` set) were previously
    invisible to chunking — the class was blindly split into fixed-size
    windows, each spanning 2-3 unrelated methods, none individually
    retrievable by their own ``symbol_id``.
    """

    def _oversized_body(self, n_lines: int) -> str:
        # Long enough lines that a handful of them alone exceed MAX_CHUNK_CHARS.
        long_line = "x" * 200
        return "\n".join([long_line] * n_lines)

    def test_oversized_class_splits_by_child_methods(self) -> None:
        # Class spans lines 1-50: a docstring/attrs preamble (1-4), then
        # three methods, each individually small, but the class's own
        # combined text exceeds MAX_CHUNK_CHARS.
        lines: list[str] = []
        lines += ["class Config:", "    \"\"\"docstring\"\"\"", "    DEBUG = False", ""]
        method_spans: list[tuple[int, int]] = []
        for _ in range(3):
            start = len(lines) + 1
            lines += [f"    def method_{start}(self):"] + [f"        x = {i}" for i in range(80)]
            method_spans.append((start, len(lines)))
        source = "\n".join(lines)

        class_symbol = make_symbol(start_line=1, end_line=len(lines))
        assert len(source) > MAX_CHUNK_CHARS  # the class itself is oversized
        method_symbols = [make_symbol(start_line=s, end_line=e, parent=class_symbol.id) for s, e in method_spans]

        chunks = chunk_file(source, [class_symbol, *method_symbols])

        symbol_chunks = [c for c in chunks if c.chunk_type == "symbol"]
        assert len(symbol_chunks) == 3
        assert {c.symbol_id for c in symbol_chunks} == {str(m.id) for m in method_symbols}
        for chunk, (start, end) in zip(symbol_chunks, method_spans):
            assert chunk.start_line == start and chunk.end_line == end
        # No chunk is tagged with the class's own symbol_id anymore —
        # the class itself was too large and had children to split by.
        assert all(c.symbol_id != str(class_symbol.id) for c in chunks)
        # The preamble (docstring + class attribute, lines 1-4) is
        # never silently dropped — same "never drop content" principle
        # as ADR-033, one level deeper.
        gap_chunks = [c for c in chunks if c.chunk_type == "fallback"]
        assert any(c.start_line == 1 for c in gap_chunks)
        # Full line coverage across the whole class span.
        covered = {ln for c in chunks for ln in range(c.start_line, c.end_line + 1)}
        assert covered == set(range(1, len(lines) + 1))

    def test_oversized_leaf_child_still_falls_back_to_fixed_windows(self) -> None:
        """One of the class's own methods is itself too large for a single chunk."""
        lines = ["class Config:", "    \"\"\"doc\"\"\""]
        small_start = len(lines) + 1
        lines += ["    def small(self):", "        return 1"]
        small_end = len(lines)

        big_start = len(lines) + 1
        lines += ["    def huge(self):"] + [f"        {'x' * 200}" for _ in range(30)]
        big_end = len(lines)
        source = "\n".join(lines)

        class_symbol = make_symbol(start_line=1, end_line=len(lines))
        assert len(source) > MAX_CHUNK_CHARS
        small_symbol = make_symbol(start_line=small_start, end_line=small_end, parent=class_symbol.id)
        huge_symbol = make_symbol(start_line=big_start, end_line=big_end, parent=class_symbol.id)
        # The huge method's own text alone must exceed the cap, so it
        # recurses into _split_symbol with no children of its own.
        huge_text = "\n".join(lines[big_start - 1 : big_end])
        assert len(huge_text) > MAX_CHUNK_CHARS

        chunks = chunk_file(source, [class_symbol, small_symbol, huge_symbol])

        small_chunks = [c for c in chunks if c.symbol_id == str(small_symbol.id)]
        huge_chunks = [c for c in chunks if c.symbol_id == str(huge_symbol.id)]
        assert len(small_chunks) == 1 and small_chunks[0].chunk_type == "symbol"
        assert len(huge_chunks) > 1
        assert all(c.chunk_type == "symbol_split" for c in huge_chunks)
        assert all(len(c.text) <= MAX_CHUNK_CHARS for c in huge_chunks)
        covered = {ln for c in chunks for ln in range(c.start_line, c.end_line + 1)}
        assert covered == set(range(1, len(lines) + 1))

    def test_oversized_class_with_no_children_falls_back_to_fixed_windows(self) -> None:
        """A class with no nested symbols at all (parser found none) still gets split, not dropped."""
        source = self._oversized_body(60)
        class_symbol = make_symbol(start_line=1, end_line=60)
        assert len(source) > MAX_CHUNK_CHARS

        chunks = chunk_file(source, [class_symbol])

        assert len(chunks) > 1
        assert all(c.chunk_type == "symbol_split" for c in chunks)
        assert all(c.symbol_id == str(class_symbol.id) for c in chunks)
        covered = {ln for c in chunks for ln in range(c.start_line, c.end_line + 1)}
        assert covered == set(range(1, 61))

    def test_chunk_index_is_sequential_across_recursion(self) -> None:
        lines = ["class Config:", "    \"\"\"doc\"\"\""]
        method_spans: list[tuple[int, int]] = []
        for _ in range(2):
            start = len(lines) + 1
            lines += [f"    def method_{start}(self):"] + [f"        x = {i}" for i in range(80)]
            method_spans.append((start, len(lines)))
        source = "\n".join(lines)
        class_symbol = make_symbol(start_line=1, end_line=len(lines))
        method_symbols = [make_symbol(start_line=s, end_line=e, parent=class_symbol.id) for s, e in method_spans]

        chunks = chunk_file(source, [class_symbol, *method_symbols])

        assert [c.chunk_index for c in chunks] == list(range(len(chunks)))

    def test_gap_between_sibling_methods_becomes_a_fallback_chunk(self) -> None:
        """ADR-033's gap-fill rule, one recursion level down: content BETWEEN two methods."""
        lines = ["class Config:", "    \"\"\"doc\"\"\""]
        first_start = len(lines) + 1
        lines += ["    def first(self):"] + [f"        x = {i}" for i in range(150)]
        first_end = len(lines)

        lines += ["    # a comment between methods, not its own symbol", "    SOME_ATTR = 1"]

        second_start = len(lines) + 1
        lines += ["    def second(self):"] + [f"        y = {i}" for i in range(150)]
        second_end = len(lines)
        source = "\n".join(lines)

        class_symbol = make_symbol(start_line=1, end_line=len(lines))
        assert len(source) > MAX_CHUNK_CHARS
        first_symbol = make_symbol(start_line=first_start, end_line=first_end, parent=class_symbol.id)
        second_symbol = make_symbol(start_line=second_start, end_line=second_end, parent=class_symbol.id)

        chunks = chunk_file(source, [class_symbol, first_symbol, second_symbol])

        gap_chunks = [c for c in chunks if c.chunk_type == "fallback" and c.start_line == first_end + 1]
        assert len(gap_chunks) == 1
        assert "SOME_ATTR" in gap_chunks[0].text
        covered = {ln for c in chunks for ln in range(c.start_line, c.end_line + 1)}
        assert covered == set(range(1, len(lines) + 1))


class TestFallbackChunking:
    def test_file_with_no_symbols_uses_fixed_size_windows(self) -> None:
        source = "\n".join(f"line{i}" for i in range(1, 101))

        chunks = chunk_file(source, [])

        assert len(chunks) > 1
        assert all(c.chunk_type == "fallback" for c in chunks)
        # Windows overlap, so consecutive chunks' start/end lines advance monotonically.
        for previous, current in zip(chunks, chunks[1:]):
            assert current.start_line > previous.start_line

    def test_empty_file_produces_no_chunks(self) -> None:
        assert chunk_file("", []) == []

    def test_whitespace_only_file_produces_no_chunks(self) -> None:
        assert chunk_file("   \n\n   \n", []) == []


class TestContentHashing:
    def test_identical_text_hashes_identically(self) -> None:
        assert sha256_text("def foo(): pass") == sha256_text("def foo(): pass")

    def test_different_text_hashes_differently(self) -> None:
        assert sha256_text("def foo(): pass") != sha256_text("def bar(): pass")

    def test_draft_chunk_auto_computes_content_hash(self) -> None:
        source = "def foo():\n    return 1\n"
        symbol = make_symbol(start_line=1, end_line=2)
        chunks = chunk_file(source, [symbol])
        assert chunks[0].content_hash == sha256_text(chunks[0].text)
