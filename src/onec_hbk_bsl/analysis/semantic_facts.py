"""Immutable, surface-neutral semantic facts derived from one document snapshot."""

from __future__ import annotations

import hashlib
import re
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, field
from threading import Lock
from typing import Any, Literal

from onec_hbk_bsl.analysis.lsp_positions import utf8_byte_offset_to_lsp_character, utf16_len
from onec_hbk_bsl.analysis.sdbl_cst import (
    QUERY_METADATA_ROOT_TO_KIND,
    QUERY_METADATA_ROOTS,
    nullable_join_field_uses_without_isnull,
    query_source_uses,
    query_temp_table_names,
    redundant_reference_nodes,
)

ResolutionState = Literal["resolved", "ambiguous", "unknown"]
MetadataResolver = Callable[[str, str], tuple[str, ...]]
ReceiverResolver = Callable[[Any, int], tuple[str | None, str | list[str] | None]]

_QUERY_METADATA_ROOT_PATTERN = "|".join(
    re.escape(root) for root in sorted(QUERY_METADATA_ROOTS, key=len, reverse=True)
)
_QUERY_METADATA_TYPE_REF_RE = re.compile(
    r"\b(?:ССЫЛКА|REFS?)\s+"
    rf"(?P<refs>({_QUERY_METADATA_ROOT_PATTERN})\.[A-Za-zА-Яа-яЁё_]\w*"
    r"(?:\.[A-Za-zА-Яа-яЁё_]\w*)*)"
    r"|"
    r"\b(?:КАК|AS)\s+"
    rf"(?P<cast>({_QUERY_METADATA_ROOT_PATTERN})\.[A-Za-zА-Яа-яЁё_]\w*"
    r"(?:\.[A-Za-zА-Яа-яЁё_]\w*)*)\s*\)",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class FactRevision:
    """Identity of every semantic input used to build a fact snapshot."""

    content_sha256: str
    index: int
    metadata: int
    config: int
    metadata_scope: tuple[tuple[str, str, float], ...] = ()

    @classmethod
    def for_content(
        cls,
        content: str,
        *,
        index: int = 0,
        metadata: int = 0,
        config: int = 0,
    ) -> FactRevision:
        return cls(
            content_sha256=hashlib.sha256(content.encode("utf-8")).hexdigest(),
            index=index,
            metadata=metadata,
            config=config,
        )


@dataclass(frozen=True, slots=True, order=True)
class SourceSpan:
    """Exact zero-based LSP source range owned by a canonical path."""

    path: str
    start_line: int
    start_character: int
    end_line: int
    end_character: int


@dataclass(frozen=True, slots=True)
class SymbolFact:
    """Declaration fact used by diagnostics and navigation surfaces."""

    name: str
    kind: str
    span: SourceSpan
    is_export: bool
    container: str | None
    signature: str
    doc_comment: str

    @property
    def file_path(self) -> str:
        return self.span.path

    @property
    def line(self) -> int:
        return self.span.start_line + 1

    @property
    def character(self) -> int:
        return self.span.start_character

    @property
    def end_line(self) -> int:
        return self.span.end_line + 1

    @property
    def end_character(self) -> int:
        return self.span.end_character


@dataclass(frozen=True, slots=True)
class ReceiverFact:
    """Conservative receiver resolution; ambiguous candidates are never guessed."""

    expression: str
    span: SourceSpan
    state: ResolutionState
    candidate_types: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class CallFact:
    """Call site with an optional explicitly resolved receiver."""

    caller_name: str | None
    callee_name: str
    span: SourceSpan
    callee_args_count: int
    receiver: ReceiverFact | None

    @property
    def caller_file(self) -> str:
        return self.span.path

    @property
    def caller_line(self) -> int:
        return self.span.start_line + 1

    @property
    def caller_character(self) -> int:
        return self.span.start_character


@dataclass(frozen=True, slots=True)
class QueryFact:
    """Embedded query text and its owning source range."""

    text: str
    span: SourceSpan
    has_errors: bool
    metadata_contexts: tuple[MetadataContextFact, ...]
    nullable_join_spans: tuple[SourceSpan, ...]
    redundant_reference_spans: tuple[SourceSpan, ...]
    temp_table_names: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class MetadataContextFact:
    """Metadata lookup context with explicit conservative resolution."""

    name: str
    collection: str | None
    span: SourceSpan
    state: ResolutionState
    candidate_names: tuple[str, ...]
    catalog_available: bool


@dataclass(frozen=True, slots=True)
class SemanticFactSnapshot:
    """Immutable fact boundary shared by diagnostics, navigation, and refactors."""

    revision: FactRevision
    symbols: tuple[SymbolFact, ...]
    calls: tuple[CallFact, ...]
    queries: tuple[QueryFact, ...]
    receivers: tuple[ReceiverFact, ...]
    metadata_contexts: tuple[MetadataContextFact, ...]


def _symbol_fact(symbol: Any, path: str) -> SymbolFact:
    start_line = max(0, int(symbol.line) - 1)
    end_line = max(start_line, int(symbol.end_line) - 1)
    return SymbolFact(
        name=str(symbol.name),
        kind=str(symbol.kind),
        span=SourceSpan(
            path=path,
            start_line=start_line,
            start_character=int(symbol.character),
            end_line=end_line,
            end_character=int(symbol.end_character),
        ),
        is_export=bool(symbol.is_export),
        container=symbol.container,
        signature=str(symbol.signature),
        doc_comment=str(symbol.doc_comment),
    )


def _call_fact(
    call: Any,
    path: str,
    receiver_resolver: ReceiverResolver | None,
) -> CallFact:
    start_line = max(0, int(call.caller_line) - 1)
    character = int(call.caller_character)
    callee_name = str(call.callee_name)
    receiver = None
    receiver_node = getattr(call, "receiver_node", None)
    receiver_expression = getattr(call, "receiver_expression", None)
    if receiver_expression and int(getattr(call, "receiver_line", 0)) > 0:
        state: ResolutionState = "unknown"
        candidates: tuple[str, ...] = ()
        if receiver_resolver is not None and receiver_node is not None:
            generic, specific = receiver_resolver(receiver_node, int(call.receiver_line) - 1)
            if isinstance(specific, list):
                candidates = tuple(sorted(set(specific), key=str.casefold))
                if len(candidates) > 1:
                    state = "ambiguous"
                elif candidates:
                    state = "resolved"
                elif generic:
                    candidates = (generic,)
                    state = "resolved"
            elif isinstance(specific, str):
                candidates = (specific,)
                state = "resolved"
            elif generic:
                candidates = (generic,)
                state = "resolved"
        receiver = ReceiverFact(
            expression=str(receiver_expression),
            span=SourceSpan(
                path=path,
                start_line=int(call.receiver_line) - 1,
                start_character=int(call.receiver_character),
                end_line=max(int(call.receiver_line), int(call.receiver_end_line)) - 1,
                end_character=int(call.receiver_end_character),
            ),
            state=state,
            candidate_types=candidates,
        )
    return CallFact(
        caller_name=call.caller_name,
        callee_name=callee_name,
        span=SourceSpan(
            path=path,
            start_line=start_line,
            start_character=character,
            end_line=start_line,
            end_character=character + utf16_len(callee_name),
        ),
        callee_args_count=int(call.callee_args_count),
        receiver=receiver,
    )


def _mapped_node_span(block: Any, node: Any, path: str) -> SourceSpan:
    start_line, start_character = block.original_lsp_position(
        node.start_point[0], node.start_point[1]
    )
    end_line, end_character = block.original_lsp_position(node.end_point[0], node.end_point[1])
    return SourceSpan(
        path=path,
        start_line=start_line,
        start_character=start_character,
        end_line=end_line,
        end_character=end_character,
    )


def _metadata_context(
    source: str,
    span: SourceSpan,
    resolver: MetadataResolver | None,
) -> MetadataContextFact | None:
    parts = source.split(".")
    if len(parts) < 2:
        return None
    collection = QUERY_METADATA_ROOT_TO_KIND.get(parts[0].casefold())
    if collection is None:
        return None
    name = parts[1]
    candidates = (
        tuple(sorted(set(resolver(collection, name)), key=str.casefold))
        if resolver is not None
        else ()
    )
    state: ResolutionState
    if len(candidates) == 1:
        state = "resolved"
    elif len(candidates) > 1:
        state = "ambiguous"
    else:
        state = "unknown"
    return MetadataContextFact(
        name=name,
        collection=collection,
        span=SourceSpan(
            path=span.path,
            start_line=span.start_line,
            start_character=span.start_character,
            end_line=span.start_line,
            end_character=span.start_character + utf16_len(".".join(parts[:2])),
        ),
        state=state,
        candidate_names=candidates,
        catalog_available=resolver is not None,
    )


def _query_metadata_contexts(
    block: Any,
    path: str,
    root: Any | None,
    resolver: MetadataResolver | None,
    temp_table_names: frozenset[str],
) -> tuple[MetadataContextFact, ...]:
    contexts: list[MetadataContextFact] = []
    if root is not None:
        for source_use in query_source_uses(root):
            if source_use.source.casefold() in temp_table_names:
                continue
            context = _metadata_context(
                source_use.source,
                _mapped_node_span(block, source_use.node, path),
                resolver,
            )
            if context is not None:
                contexts.append(context)

    for line in block.content_lines:
        head = str(line.head)
        for match in _QUERY_METADATA_TYPE_REF_RE.finditer(head):
            group_name = "refs" if match.group("refs") is not None else "cast"
            source = match.group(group_name)
            start_character = int(line.content_base) + utf16_len(head[: match.start(group_name)])
            context = _metadata_context(
                source,
                SourceSpan(
                    path=path,
                    start_line=int(line.line_no) - 1,
                    start_character=start_character,
                    end_line=int(line.line_no) - 1,
                    end_character=start_character + utf16_len(source),
                ),
                resolver,
            )
            if context is not None:
                contexts.append(context)

    unique: dict[tuple[SourceSpan, str, str | None], MetadataContextFact] = {}
    for context in contexts:
        unique[(context.span, context.name.casefold(), context.collection)] = context
    return tuple(
        sorted(
            unique.values(),
            key=lambda item: (
                item.span,
                item.collection or "",
                item.name.casefold(),
            ),
        )
    )


def _query_fact(
    block: Any,
    path: str,
    resolver: MetadataResolver | None,
) -> QueryFact:
    content_lines = tuple(block.content_lines)
    start_line = int(block.start_idx)
    if content_lines:
        last = content_lines[-1]
        end_line = max(start_line, int(last.line_no) - 1)
        end_character = int(last.content_base) + utf16_len(str(last.head))
    else:
        end_line = start_line
        end_character = 0
    root = getattr(getattr(block, "sdbl_tree", None), "root_node", None)
    temp_table_names = query_temp_table_names(root) if root is not None else frozenset()
    nullable_join_spans: list[SourceSpan] = []
    redundant_spans: list[SourceSpan] = []
    if root is not None:
        seen_join_nodes: set[int] = set()
        for usage in nullable_join_field_uses_without_isnull(root):
            join_node = usage.join_node
            key = int(getattr(join_node, "id", 0))
            if key in seen_join_nodes:
                continue
            seen_join_nodes.add(key)
            nullable_join_spans.append(_mapped_node_span(block, join_node, path))
        redundant_spans.extend(
            _mapped_node_span(block, node, path) for node in redundant_reference_nodes(root)
        )

    return QueryFact(
        text=str(block.query_text),
        span=SourceSpan(
            path=path,
            start_line=start_line,
            start_character=0,
            end_line=end_line,
            end_character=end_character,
        ),
        has_errors=bool(block.sdbl_has_errors),
        metadata_contexts=_query_metadata_contexts(
            block,
            path,
            root,
            resolver,
            temp_table_names,
        ),
        nullable_join_spans=tuple(nullable_join_spans),
        redundant_reference_spans=tuple(redundant_spans),
        temp_table_names=tuple(sorted(temp_table_names)),
    )


def build_semantic_fact_snapshot(
    snapshot: Any,
    revision: FactRevision,
    *,
    metadata_resolver: MetadataResolver | None = None,
    receiver_resolver: ReceiverResolver | None = None,
) -> SemanticFactSnapshot:
    """Normalize existing snapshot extractors without re-parsing or re-walking the CST."""
    path = str(snapshot.path)
    calls = tuple(_call_fact(call, path, receiver_resolver) for call in snapshot.calls)
    queries = tuple(
        _query_fact(block, path, metadata_resolver) for block in snapshot.query_text_blocks
    )
    return SemanticFactSnapshot(
        revision=revision,
        symbols=tuple(_symbol_fact(symbol, path) for symbol in snapshot.symbols),
        calls=calls,
        queries=queries,
        receivers=tuple(call.receiver for call in calls if call.receiver is not None),
        metadata_contexts=tuple(
            context for query in queries for context in query.metadata_contexts
        ),
    )


@dataclass(frozen=True, slots=True)
class UnusedVariableFact:
    name: str
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class _VariableDeclaration:
    name: str
    start: tuple[int, int]
    end: tuple[int, int]
    exported: bool


@dataclass(slots=True)
class _VariableScope:
    symbols: dict[str, _VariableDeclaration] = field(default_factory=dict)
    writes: list[tuple[str, _VariableDeclaration]] = field(default_factory=list)
    parameters: set[str] = field(default_factory=set)
    reads: set[str] = field(default_factory=set)
    dynamic_reads: set[str] = field(default_factory=set)


_PROCEDURE_NODES = frozenset({"procedure_definition", "function_definition"})
_READ_EXCLUDED_PARENTS = _PROCEDURE_NODES | {
    "method_call",
    "new_expression",
    "annotation",
    "preprocessor",
    "label",
    "goto_statement",
}
_ScopeScan = tuple[list[tuple[int, _VariableScope]], bool]


class UnusedVariableScopeCache:
    """Bounded LRU of procedure-local evidence, retaining no trees or document paths."""

    def __init__(self, max_bytes: int = 16 * 1024 * 1024) -> None:
        self._lock = Lock()
        self._entries: OrderedDict[tuple[bytes, int, tuple[int, ...]], tuple[_ScopeScan, int]] = (
            OrderedDict()
        )
        self._used = 0
        self._max_bytes = max_bytes

    def collect(self, node: Any, lines: list[str]) -> _ScopeScan:
        row, column = node.start_point
        # The parser's byte columns are line-relative. Also preserve the check
        # for reads on directive lines, which depends on the surrounding text.
        directive_rows = tuple(
            offset
            for offset, line in enumerate(lines[row : node.end_point[0] + 1])
            if line.lstrip().startswith("#")
        )
        text = node.text
        key = (text, column, directive_rows)
        with self._lock:
            entry = self._entries.get(key)
            if entry is not None:
                self._entries.move_to_end(key)
                return entry[0]

        facts = _scan_variable_scopes(node, lines, row)
        # Charge for both source and Python records. The estimate also caps
        # the number of tiny procedures that can stay in memory.
        weight = 768 + len(text) * 2
        for _, scope in facts[0]:
            weight += 640 + 192 * (
                len(scope.symbols)
                + len(scope.writes)
                + len(scope.parameters)
                + len(scope.reads)
                + len(scope.dynamic_reads)
            )
        with self._lock:
            if weight > self._max_bytes:
                return facts
            previous = self._entries.pop(key, None)
            if previous is not None:
                self._used -= previous[1]
            self._entries[key] = (facts, weight)
            self._used += weight
            while self._used > self._max_bytes:
                _, (_, removed) = self._entries.popitem(last=False)
                self._used -= removed
        return facts

    def close(self) -> None:
        with self._lock:
            self._max_bytes = 0
            self._entries.clear()
            self._used = 0


def _scan_variable_scopes(
    root: Any, lines: list[str], origin: int, cache: UnusedVariableScopeCache | None = None
) -> _ScopeScan:
    """Collect lexical evidence and the deletion state at the end of this subtree."""

    def declaration(node: Any, exported: bool = False) -> _VariableDeclaration:
        row, column = node.start_point
        end_row, end_column = node.end_point
        return _VariableDeclaration(
            node.text.decode("utf-8"),
            (row - origin, column),
            (end_row - origin, end_column),
            exported,
        )

    scopes = {0: _VariableScope()}
    reused: list[tuple[int, _VariableScope]] = []
    identifiers: list[tuple[int, Any]] = []
    strings: list[tuple[int, Any]] = []
    declaration_ids: set[int] = set()
    executable_scopes: set[int] = set()
    stack = [(root, 0)]
    deleting = False
    while stack:
        node, scope = stack.pop()
        node_type = node.type
        if node_type == "preprocessor":
            directive = node.text.decode("utf-8").strip().casefold()
            if directive in {"#удаление", "#delete"}:
                deleting = True
                continue
            if directive in {"#конецудаления", "#enddelete"}:
                deleting = False
                continue
        if deleting:
            continue
        if node_type in _PROCEDURE_NODES:
            if cache is not None and not node.has_error:
                proc_scopes, deleting = cache.collect(node, lines)
                start = node.start_point[0]
                reused.extend((start - origin + offset, facts) for offset, facts in proc_scopes)
                continue
            scope = node.id
            scopes[scope] = _VariableScope()
        current = scopes[scope]
        if node_type == "identifier":
            identifiers.append((scope, node))
        elif node_type == "string":
            strings.append((scope, node))
        if scope and node_type.endswith("_statement") and node_type != "var_statement":
            executable_scopes.add(scope)
        if node_type in {"var_definition", "var_statement"}:
            names = []
            for child in node.named_children:
                if child.type == "identifier":
                    names.append(child)
                elif child.type == "variable_spec":
                    names.extend(n for n in child.named_children if n.type == "identifier")
            for name in names:
                declaration_ids.add(name.id)
                if scope not in executable_scopes:
                    exported = any(child.type == "EXPORT_KEYWORD" for child in name.parent.children)
                    if name.parent.type == "variable_spec":
                        exported = exported or (
                            name == names[-1]
                            and any(child.type == "EXPORT_KEYWORD" for child in node.children)
                        )
                    declared = declaration(name, exported)
                    current.symbols.setdefault(declared.name.casefold(), declared)
        elif node_type == "parameter":
            for name in node.named_children:
                if name.type == "identifier":
                    declaration_ids.add(name.id)
                    current.parameters.add(name.text.decode("utf-8").casefold())
        elif node_type in {"assignment_statement", "for_statement", "for_each_statement"}:
            target = next(
                (child for child in node.named_children if child.type == "identifier"), None
            )
            if target is not None and (
                node_type != "assignment_statement"
                or (node.named_children[0] == target and node.children[1].type == "=")
            ):
                declaration_ids.add(target.id)
                declared = declaration(target)
                name = declared.name.casefold()
                # Some grammar versions accept a parameter modifier as a target.
                if name not in {"знач", "val"}:
                    current.writes.append((name, declared))
        stack.extend((child, scope) for child in reversed(node.named_children))

    execute_builders: dict[int, set[str]] = {}
    for scope, node in identifiers:
        if node.id in declaration_ids or lines[node.start_point[0]].lstrip().startswith("#"):
            continue
        parent = node.parent
        if parent.type in _READ_EXCLUDED_PARENTS:
            continue
        name = node.text.decode("utf-8").casefold()
        scopes[scope].reads.add(name)
        ancestor = parent
        while ancestor is not None and ancestor.type not in {
            "execute_statement",
            "procedure_definition",
            "function_definition",
            "source_file",
        }:
            ancestor = ancestor.parent
        if ancestor is not None and ancestor.type == "execute_statement":
            execute_builders.setdefault(scope, set()).add(name)

    for scope, node in strings:
        ancestor = node.parent
        while ancestor is not None and ancestor.type not in {
            "assignment_statement",
            "execute_statement",
            "procedure_definition",
            "function_definition",
            "source_file",
        }:
            ancestor = ancestor.parent
        if ancestor is None:
            continue
        is_execute = ancestor.type == "execute_statement"
        if ancestor.type == "assignment_statement":
            target = ancestor.named_children[0]
            is_execute = target.type == "identifier" and target.text.decode(
                "utf-8"
            ).casefold() in execute_builders.get(scope, set())
        if is_execute:
            scopes[scope].dynamic_reads.update(
                match.group(1).casefold()
                for match in re.finditer(r"\b(\w+)\s*\.", node.text.decode("utf-8"))
            )

    scanned = [
        (0, facts) for scope, facts in scopes.items() if scope or root.type not in _PROCEDURE_NODES
    ]
    return scanned + reused, deleting


def collect_unused_variable_facts(
    snapshot: Any, cache: UnusedVariableScopeCache | None = None
) -> tuple[UnusedVariableFact, ...]:
    """Resolve variable evidence against this version's module namespace."""
    root = snapshot.root_node
    lines = snapshot.lines
    if root is None or not isinstance(getattr(root, "text", None), bytes):
        return ()

    scopes, _ = _scan_variable_scopes(root, lines, 0, cache)
    module = scopes[0][1]
    module_names = module.symbols.keys()
    unused: list[tuple[int, _VariableDeclaration]] = []
    module_reads = module.reads | module.dynamic_reads
    for index, (origin, scope) in enumerate(scopes):
        symbols = scope.symbols.copy()
        for name, declared in sorted(scope.writes, key=lambda item: item[1].start):
            if name not in scope.parameters and (index == 0 or name not in module_names):
                symbols.setdefault(name, declared)
        if index == 0:
            module_symbols = symbols
            continue
        module_reads.update(scope.reads - symbols.keys() - scope.parameters)
        module_reads.update(scope.dynamic_reads - symbols.keys())
        used = scope.reads | scope.dynamic_reads
        unused.extend(
            (origin, declared)
            for name, declared in symbols.items()
            if not declared.exported and name not in used
        )
    unused.extend(
        (0, declared)
        for name, declared in module_symbols.items()
        if not declared.exported and name not in module_reads
    )

    facts: list[UnusedVariableFact] = []
    for origin, declared in unused:
        row, column = declared.start
        end_row, end_column = declared.end
        row += origin
        end_row += origin
        facts.append(
            UnusedVariableFact(
                name=declared.name,
                span=SourceSpan(
                    path=snapshot.path,
                    start_line=row,
                    start_character=utf8_byte_offset_to_lsp_character(lines[row], column),
                    end_line=end_row,
                    end_character=utf8_byte_offset_to_lsp_character(lines[end_row], end_column),
                ),
            )
        )
    return tuple(sorted(facts, key=lambda fact: (fact.span.start_line, fact.span.start_character)))
