"""Chunking strategies — symbol-aware first, fixed-size fallback second.

Reuses Sprint 2A's already-persisted ``Symbol`` rows (name, type,
start/end line) instead of re-parsing or re-deriving structure. Two
chunking strategies:

- **Symbol-aware** (``chunk_type="symbol"``/``"symbol_split"``): one
  chunk per *top-level* symbol (``parent_symbol_id is None``). A
  top-level symbol that fits in one embedding input (``<=
  MAX_CHUNK_CHARS``) becomes exactly one chunk, covering its own
  nested children's lines too (avoids duplicate embedding work for the
  same lines in the common case). ADR-043: an *oversized* top-level
  symbol (e.g. a large class) first tries to split along its own
  nested child symbols (methods) — one chunk per child, each tagged
  with that child's own ``symbol_id`` — recursing the same gap-filling
  logic one level down, rather than falling straight to fixed-size
  windows. Fixed-size windows (``symbol_split``) remain the fallback
  for a symbol with no nested children (a leaf still too large for one
  chunk) at whatever level it's encountered.
- **Fallback** (``chunk_type="fallback"``): fixed-size line windows,
  used for any file with zero top-level symbols — unparsed languages
  (Markdown, YAML, JSON, CSS, ...) and Tree-sitter-parsed files that
  happen to have no top-level symbol (e.g. import-only files). The
  same ``chunk_type`` is also used (ADR-033) for any line range, at
  any nesting level, not covered by a symbol — module-level
  boilerplate, a class's own docstring/attributes, gaps between
  methods — never silently dropped.

Files with no recognized language are never chunked at all (checked by
the caller in ``knowledge/service.py``) — there is nothing meaningful
to embed for a binary or unrecognized-extension file.
"""
from __future__ import annotations

from collections import defaultdict
from typing import TYPE_CHECKING

from app.knowledge.utils import DraftChunk

if TYPE_CHECKING:
    import uuid

    from app.models.symbol import Symbol

# Kept small enough to comfortably fit common embedding-model context
# windows (bge-small: 512 tokens) without a tokenizer dependency —
# character count is a cheap, good-enough proxy for token count here.
MAX_CHUNK_CHARS = 3_500
SPLIT_OVERLAP_LINES = 3

FALLBACK_WINDOW_LINES = 40
FALLBACK_OVERLAP_LINES = 5


def chunk_file(source_text: str, symbols: list["Symbol"]) -> list[DraftChunk]:
    """Chunk one file's source text, symbol-aware where possible.

    Args:
        source_text: The file's decoded UTF-8 source.
        symbols: Every ``Symbol`` row already parsed for this file
            (Sprint 2A) — the full list, at every nesting level, not
            just top-level ones: ADR-043's oversized-class splitting
            needs each symbol's children (``parent_symbol_id``), found
            by filtering this same list rather than a separate query.

    Returns:
        Ordered draft chunks, each with a sequential ``chunk_index``.
    """
    lines = source_text.splitlines()
    if not lines:
        return []

    top_level = sorted(
        (s for s in symbols if s.parent_symbol_id is None), key=lambda s: s.start_line
    )
    if not top_level:
        return _chunk_fallback(lines)

    children_by_parent: dict["uuid.UUID", list["Symbol"]] = defaultdict(list)
    for symbol in symbols:
        if symbol.parent_symbol_id is not None:
            children_by_parent[symbol.parent_symbol_id].append(symbol)
    for children in children_by_parent.values():
        children.sort(key=lambda s: s.start_line)

    chunks = _chunk_by_symbols(lines, top_level, children_by_parent, 1, len(lines))
    for index, chunk in enumerate(chunks):
        chunk.chunk_index = index
    return chunks


def _chunk_by_symbols(
    lines: list[str],
    level_symbols: list["Symbol"],
    children_by_parent: dict["uuid.UUID", list["Symbol"]],
    range_start: int,
    range_end: int,
) -> list[DraftChunk]:
    """Build one chunk per symbol at this level, splitting oversized ones.

    Recursive (ADR-043): called once for a file's top-level symbols
    (``range_start``/``range_end`` spanning the whole file), and again,
    one level down, for the nested children of any top-level symbol
    too large to fit in one chunk (``range_start``/``range_end``
    narrowed to that symbol's own span). Each level reuses the exact
    same gap-filling rule (ADR-033) at its own scope: a top-level call
    fills gaps between top-level symbols (and before/after all of
    them); a nested call fills gaps between a class's own methods
    (its docstring, class-level attributes, blank lines between
    methods) — never silently dropping content at either level.

    ADR-033 (top-level case): this also emits a ``fallback`` chunk for
    any line range NOT covered by a symbol at this level — not just
    the leading lines before the first one. Top-level symbols only
    cover *declarations* (functions, classes, consts, etc.); a bare
    module-level expression statement (e.g. Express-style
    ``router.post(path, mw, handler)``, where ``handler`` is an inline
    arrow function passed as a call argument, never its own declared
    symbol) produces no top-level symbol at all. Before this fix,
    every line after the last top-level symbol's ``end_line`` — and
    any gap between two symbols — was silently dropped: never chunked,
    never embedded, never lexically indexed, regardless of how much
    real logic it contained. Live-confirmed on
    ``nodejs-microservices-example``: every
    ``auth|orders|tickets|payments/src/routes/*.ts`` file chunked to
    only "imports" + "``const router = express.Router();``", with the
    entire route-handler body (validation, business logic, thrown
    errors) never becoming a chunk — not a ranking/retrieval problem,
    the content was simply never indexed.

    ADR-043 (oversized-symbol case): a symbol whose own text exceeds
    ``MAX_CHUNK_CHARS`` first tries recursing into its own nested
    children (e.g. a class's methods) via this same function, one
    chunk per child, each tagged with that child's own ``symbol_id`` —
    only falling back to fixed-size windows (``_split_oversized``) for
    a symbol with no nested children of its own (a leaf method still
    too large for one chunk, or a class with no children at all).
    Live-confirmed on ``pallets/flask``'s ``src/flask/config.py``: the
    ``Config`` class (lines 50-367) previously produced four
    ``symbol_split`` chunks, each spanning 2-3 unrelated methods and
    tagged only with the *class's* ``symbol_id`` — ``from_envvar``
    (102-124) and ``from_prefixed_env`` (126-185), Flask's actual
    environment-variable config-loading methods, had zero chunks of
    their own and did not appear in the top 50 raw retrieval
    candidates for a question specifically about them, despite being
    correctly parsed as symbols all along.

    Args:
        lines: The file's source, split into lines.
        level_symbols: Symbols at this level (siblings), already
            sorted by ``start_line``.
        children_by_parent: Every symbol in the file, indexed by
            ``parent_symbol_id`` and pre-sorted by ``start_line`` —
            looked up one level down when a symbol here is oversized.
        range_start: The first line (1-indexed, inclusive) this level
            is responsible for covering (1 at top level; an oversized
            parent symbol's own ``start_line`` when nested).
        range_end: The last line (1-indexed, inclusive) this level is
            responsible for covering (the file's last line at top
            level; the oversized parent symbol's own ``end_line`` when
            nested).

    Returns:
        Draft chunks covering the *entire* ``[range_start, range_end]``
        span, not just the sub-spans symbols at this level happen to
        declare. ``chunk_index`` is left at 0 on every chunk — the
        caller (``chunk_file``, or the parent recursive call) assigns
        final sequential indices once the whole tree is built.
    """
    chunks: list[DraftChunk] = []
    # 1-indexed, inclusive: the next line not yet covered by any chunk.
    cursor = range_start

    def _emit_gap(start: int, end: int) -> None:
        if start > end:
            return
        text = "\n".join(lines[start - 1 : end]).strip()
        if text:
            chunks.append(DraftChunk(text=text, chunk_index=0, chunk_type="fallback", start_line=start, end_line=end))

    for symbol in level_symbols:
        start, end = symbol.start_line, symbol.end_line
        if start > cursor:
            _emit_gap(cursor, start - 1)

        text = "\n".join(lines[start - 1 : end])
        if text.strip():
            if len(text) <= MAX_CHUNK_CHARS:
                chunks.append(
                    DraftChunk(
                        text=text, chunk_index=0, chunk_type="symbol",
                        start_line=start, end_line=end, symbol_id=str(symbol.id),
                    )
                )
            else:
                chunks.extend(_split_symbol(lines, symbol, children_by_parent))

        # A symbol's own span may itself overlap/precede the running
        # cursor (observed with some parsers' decorator/annotation
        # handling) — never move the cursor backwards.
        cursor = max(cursor, end + 1)

    if cursor <= range_end:
        _emit_gap(cursor, range_end)

    return chunks


def _split_symbol(
    lines: list[str],
    symbol: "Symbol",
    children_by_parent: dict["uuid.UUID", list["Symbol"]],
) -> list[DraftChunk]:
    """Split one oversized symbol: by nested children first, fixed windows otherwise.

    Args:
        lines: The file's source, split into lines.
        symbol: The oversized symbol (its own text exceeds
            ``MAX_CHUNK_CHARS``).
        children_by_parent: Every symbol in the file, indexed by
            ``parent_symbol_id``.

    Returns:
        Draft chunks covering ``symbol``'s full ``[start_line,
        end_line]`` span.
    """
    children = children_by_parent.get(symbol.id)
    if children:
        nested = _chunk_by_symbols(lines, children, children_by_parent, symbol.start_line, symbol.end_line)
        if nested:
            return nested

    # Leaf symbol (no nested children) still too large for one chunk —
    # or, defensively, a parent whose nested recursion produced nothing
    # (should not happen: gap-filling guarantees full coverage) — fall
    # back to fixed-size windows, tagged with this symbol's own id.
    return [
        DraftChunk(
            text=sub_text, chunk_index=0, chunk_type="symbol_split",
            start_line=sub_start, end_line=sub_end, symbol_id=str(symbol.id),
        )
        for sub_start, sub_end, sub_text in _split_oversized(lines, symbol.start_line, symbol.end_line)
    ]


def _split_oversized(lines: list[str], start: int, end: int) -> list[tuple[int, int, str]]:
    """Split one symbol's line range into overlapping, size-bounded windows.

    Args:
        lines: The file's source, split into lines.
        start: The symbol's 1-indexed start line (inclusive).
        end: The symbol's 1-indexed end line (inclusive).

    Returns:
        ``(window_start_line, window_end_line, window_text)`` tuples.
    """
    windows: list[tuple[int, int, str]] = []
    cursor = start
    while cursor <= end:
        window_end = cursor
        text = lines[cursor - 1]
        next_line = cursor + 1
        while next_line <= end and len(text) + len(lines[next_line - 1]) + 1 <= MAX_CHUNK_CHARS:
            text += "\n" + lines[next_line - 1]
            window_end = next_line
            next_line += 1
        windows.append((cursor, window_end, text))
        if window_end >= end:
            break
        cursor = max(window_end - SPLIT_OVERLAP_LINES + 1, cursor + 1)
    return windows


def _chunk_fallback(lines: list[str]) -> list[DraftChunk]:
    """Fixed-size, overlapping line-window chunking for files with no symbols.

    Args:
        lines: The file's source, split into lines.

    Returns:
        Ordered draft chunks.
    """
    chunks: list[DraftChunk] = []
    index = 0
    cursor = 1
    total = len(lines)

    while cursor <= total:
        window_end = min(cursor + FALLBACK_WINDOW_LINES - 1, total)
        text = "\n".join(lines[cursor - 1 : window_end]).strip()
        if text:
            chunks.append(
                DraftChunk(text=text, chunk_index=index, chunk_type="fallback", start_line=cursor, end_line=window_end)
            )
            index += 1
        if window_end >= total:
            break
        cursor = max(window_end - FALLBACK_OVERLAP_LINES + 1, cursor + 1)

    return chunks
