"""
pygls LSP server for BSL (1C Enterprise scripting language).

Capabilities implemented:
  - textDocument/definition
  - textDocument/hover
  - textDocument/documentSymbol
  - workspace/symbol
  - textDocument/publishDiagnostics  (legacy clients without pull diagnostics)
  - textDocument/diagnostic  (pull diagnostics; preferred on VS Code / Cursor — no push spam)
  - textDocument/completion  (global functions + workspace symbols + member access)
  - textDocument/references
  - textDocument/rename + textDocument/prepareRename
  - callHierarchy/prepare + callHierarchy/incomingCalls + callHierarchy/outgoingCalls
  - textDocument/formatting + textDocument/rangeFormatting + textDocument/onTypeFormatting
  - textDocument/semanticTokens/full
  - textDocument/inlayHint
  - textDocument/documentHighlight
  - textDocument/foldingRange
  - textDocument/codeAction

Run with:
    onec-hbk-bsl lsp
"""

from __future__ import annotations

import atexit
import logging
import os
import re as _re
import threading
import urllib.parse
import urllib.request
from collections import Counter
from collections.abc import Iterable
from concurrent.futures import CancelledError, Future
from dataclasses import dataclass, replace
from itertools import islice
from pathlib import Path
from typing import Any

from lsprotocol.types import (
    CALL_HIERARCHY_INCOMING_CALLS,
    CALL_HIERARCHY_OUTGOING_CALLS,
    INITIALIZE,
    TEXT_DOCUMENT_CODE_ACTION,
    TEXT_DOCUMENT_CODE_LENS,
    TEXT_DOCUMENT_COMPLETION,
    TEXT_DOCUMENT_DEFINITION,
    TEXT_DOCUMENT_DIAGNOSTIC,
    TEXT_DOCUMENT_DID_CHANGE,
    TEXT_DOCUMENT_DID_CLOSE,
    TEXT_DOCUMENT_DID_OPEN,
    TEXT_DOCUMENT_DID_SAVE,
    TEXT_DOCUMENT_DOCUMENT_HIGHLIGHT,
    TEXT_DOCUMENT_DOCUMENT_SYMBOL,
    TEXT_DOCUMENT_FOLDING_RANGE,
    TEXT_DOCUMENT_FORMATTING,
    TEXT_DOCUMENT_HOVER,
    TEXT_DOCUMENT_INLAY_HINT,
    TEXT_DOCUMENT_ON_TYPE_FORMATTING,
    TEXT_DOCUMENT_PREPARE_CALL_HIERARCHY,
    TEXT_DOCUMENT_PREPARE_RENAME,
    TEXT_DOCUMENT_RANGE_FORMATTING,
    TEXT_DOCUMENT_REFERENCES,
    TEXT_DOCUMENT_RENAME,
    TEXT_DOCUMENT_SELECTION_RANGE,
    TEXT_DOCUMENT_SEMANTIC_TOKENS_FULL,
    TEXT_DOCUMENT_SIGNATURE_HELP,
    WORKSPACE_DID_CHANGE_WATCHED_FILES,
    WORKSPACE_DID_CHANGE_WORKSPACE_FOLDERS,
    WORKSPACE_SYMBOL,
    CallHierarchyIncomingCall,
    CallHierarchyIncomingCallsParams,
    CallHierarchyItem,
    CallHierarchyOutgoingCall,
    CallHierarchyOutgoingCallsParams,
    CallHierarchyPrepareParams,
    CodeAction,
    CodeActionKind,
    CodeActionParams,
    CodeDescription,
    CodeLens,
    CodeLensParams,
    Command,
    CompletionItem,
    CompletionItemKind,
    CompletionItemLabelDetails,
    CompletionList,
    CompletionOptions,
    CompletionParams,
    DefinitionParams,
    DiagnosticOptions,
    DiagnosticRelatedInformation,
    DiagnosticSeverity,
    DiagnosticTag,
    DidChangeTextDocumentParams,
    DidChangeWatchedFilesParams,
    DidChangeWorkspaceFoldersParams,
    DidCloseTextDocumentParams,
    DidOpenTextDocumentParams,
    DidSaveTextDocumentParams,
    DocumentDiagnosticParams,
    DocumentFormattingParams,
    DocumentHighlight,
    DocumentHighlightKind,
    DocumentHighlightParams,
    DocumentOnTypeFormattingOptions,
    DocumentOnTypeFormattingParams,
    DocumentRangeFormattingParams,
    DocumentSymbol,
    DocumentSymbolParams,
    FoldingRange,
    FoldingRangeKind,
    FoldingRangeParams,
    Hover,
    HoverParams,
    InitializeParams,
    InlayHint,
    InlayHintKind,
    InlayHintParams,
    InsertTextFormat,
    Location,
    LocationLink,
    MarkupContent,
    MarkupKind,
    ParameterInformation,
    Position,
    PrepareRenameParams,
    PublishDiagnosticsParams,
    Range,
    ReferenceParams,
    RelatedFullDocumentDiagnosticReport,
    RenameParams,
    SaveOptions,
    SelectionRange,
    SelectionRangeParams,
    SemanticTokens,
    SemanticTokensLegend,
    SemanticTokensParams,
    ServerCompletionItemOptions,
    SignatureHelp,
    SignatureHelpParams,
    SignatureInformation,
    SymbolInformation,
    SymbolKind,
    TextDocumentSyncKind,
    TextEdit,
    WorkspaceEdit,
    WorkspaceSymbolParams,
)
from lsprotocol.types import (
    Diagnostic as LspDiagnostic,
)

from onec_hbk_bsl import __version__

try:
    from pygls.server import LanguageServer  # pygls < 1.2
except ImportError:
    from pygls.lsp.server import LanguageServer  # pygls >= 1.2

from onec_hbk_bsl.analysis.diagnostic.helpers.config_helpers import clear_config_caches
from onec_hbk_bsl.analysis.diagnostic.i18n import get_rule
from onec_hbk_bsl.analysis.diagnostics import (
    _BSLLS_NAME_TO_CODE,
    DiagnosticEngine,
    Severity,
    lsp_compat_severity,
)
from onec_hbk_bsl.analysis.document_snapshot import (
    DocumentSnapshot,
    ProcInfo,
    build_document_snapshot,
)
from onec_hbk_bsl.analysis.formatter import (
    _DEDENT_BEFORE,
    _get_stripped_keyword,
    default_formatter,
)
from onec_hbk_bsl.analysis.lsp_positions import utf16_len
from onec_hbk_bsl.analysis.platform_api import PlatformApi, get_platform_api
from onec_hbk_bsl.analysis.query_field_resolver import normalize_type_info
from onec_hbk_bsl.analysis.rename_plan import RenameRefused, build_rename_plan
from onec_hbk_bsl.analysis.semantic_facts import UnusedVariableScopeCache
from onec_hbk_bsl.analysis.type_inference import RETURN_TYPE_MAP as _TYPE_RETURN_MAP
from onec_hbk_bsl.analysis.type_inference import BslTypeEngine, TypeLookup, merge_types
from onec_hbk_bsl.cli.config import ResolvedConfig, load_config, resolve_config
from onec_hbk_bsl.indexer.db_path import resolve_index_db_path
from onec_hbk_bsl.indexer.incremental import IncrementalIndexer
from onec_hbk_bsl.indexer.metadata_registry import (
    ALL_COLLECTION_NAMES_RU,
    FOLDER_TO_KIND,
    KIND_TO_COLLECTION,
    META_COLLECTION_ALIASES,
    METADATA_ROOT_NAME,
    METADATA_ROOT_NAME_CF,
)
from onec_hbk_bsl.indexer.symbol_index import CallResolver, SymbolIndex
from onec_hbk_bsl.lsp.document_state import (
    DiagnosticCacheKey,
    DiagnosticRun,
    DocumentDiagnosticsState,
    WorkspaceEntry,
    WorkspaceId,
    WorkspaceRegistry,
    WorkspaceRunContext,
    WorkspaceState,
)
from onec_hbk_bsl.lsp.source_fragments import (
    parameter_name_from_declaration_fragment,
    split_commas_outside_double_quotes,
)
from onec_hbk_bsl.parser.bsl_parser import BslParser

logger = logging.getLogger(__name__)


def _resolve_workspace_config(workspace_root: str) -> ResolvedConfig:
    return resolve_config(load_config(workspace_root))


def _resolve_workspace_index_config(workspace_root: str) -> tuple[str, int]:
    config = _resolve_workspace_config(workspace_root)
    return config.index_mode, config.index_max_bytes


def _diagnostics_engine_from_config(
    config: ResolvedConfig,
    *,
    symbol_index: SymbolIndex,
) -> DiagnosticEngine:
    return DiagnosticEngine(
        symbol_index=symbol_index,
        select=set(config.select) if config.select is not None else None,
        ignore=set(config.ignore) if config.ignore is not None else None,
        **config.engine_kwargs(),
    )


def _workspace_index_mode(workspace_root: str) -> str:
    return _resolve_workspace_index_config(workspace_root)[0]


# Map BSL severity → LSP DiagnosticSeverity
_SEV_MAP = {
    Severity.ERROR: DiagnosticSeverity.Error,
    Severity.WARNING: DiagnosticSeverity.Warning,
    Severity.INFORMATION: DiagnosticSeverity.Information,
    Severity.HINT: DiagnosticSeverity.Hint,
}


# Problems panel: ``source`` = ``onec-hbk-bsl · <internal rule id>`` so VS Code
# "Group by Source" splits diagnostics by rule; ``code`` remains the BSLLS-style name.
def _lsp_diagnostic_source(internal_rule_code: str) -> str:
    return f"onec-hbk-bsl · {internal_rule_code}"


# Map symbol kind strings → LSP SymbolKind
_KIND_MAP = {
    "procedure": SymbolKind.Function,
    "function": SymbolKind.Function,
    "variable": SymbolKind.Variable,
}


def _uri_to_path(uri: str) -> str:
    """Convert a file:// URI to an absolute local path (cross-platform).

    On Windows, ``urlparse(...).path`` for ``file:///C:/project`` is ``/C:/project``;
    ``urllib.request.url2pathname`` maps that to ``C:\\project`` so ``git`` and
    filesystem walks see a valid cwd (see indexing / incremental indexer).
    """
    if not uri.startswith("file://"):
        return uri
    parsed = urllib.parse.urlparse(uri)
    if parsed.scheme != "file":
        return uri
    path = parsed.path
    if parsed.netloc and parsed.netloc.lower() != "localhost":
        path = f"//{parsed.netloc}{path}"
    return urllib.request.url2pathname(path)


def _path_to_uri(path: str) -> str:
    """Convert an absolute path to a correct file:// URI (drive letters on Windows)."""
    return Path(path).resolve().as_uri()


def _internal_rule_code_from_lsp_diagnostic(diag: LspDiagnostic) -> str:
    """Resolve stable internal id (``BSL###`` or ``BSL-DEAD``) from a published diagnostic."""
    data = getattr(diag, "data", None)
    if isinstance(data, dict) and "bsl" in data:
        return str(data["bsl"])
    c = diag.code
    if c is None:
        return ""
    if isinstance(c, int):
        return str(c)
    s = str(c).strip()
    if _re.match(r"^BSL\d{3}$", s, _re.IGNORECASE):
        return s.upper()
    if s.upper() in ("BSL-DEAD",):
        return "BSL-DEAD"
    return _BSLLS_NAME_TO_CODE.get(s, s)


def _is_bsl_identifier(text: str) -> bool:
    """Return True when *text* can be used as a BSL identifier."""
    if not text:
        return False
    first = text[0]
    return (first.isalpha() or first == "_") and all(ch.isalnum() or ch == "_" for ch in text)


def _lsp_diagnostic_code_fields(internal_code: str) -> tuple[str, CodeDescription | None]:
    """Return the canonical machine ID and its published rule documentation URL."""
    if not _re.fullmatch(r"BSL\d{3}", internal_code):
        return internal_code, None
    url = f"https://mussolene.github.io/1c_hbk_bsl/rule-contracts/{internal_code}/"
    return internal_code, CodeDescription(href=url)


def _lsp_failure_diagnostic(message: str) -> LspDiagnostic:
    """Single error shown in Problems when the engine fails (never return an empty list silently)."""
    pub, code_desc = _lsp_diagnostic_code_fields("BSL-LSP-ERR")
    return LspDiagnostic(
        range=Range(
            start=Position(line=0, character=0),
            end=Position(line=0, character=0),
        ),
        severity=DiagnosticSeverity.Error,
        code=pub,
        code_description=code_desc,
        message=message,
        source=_lsp_diagnostic_source("BSL-LSP-ERR"),
        data={"bsl": "BSL-LSP-ERR", "rule_description": "Ошибка выполнения диагностики"},
    )


class BslLanguageServer(LanguageServer):
    """Extended LanguageServer with BSL-specific state."""

    def __init__(self) -> None:
        super().__init__(
            "onec-hbk-bsl",
            __version__,
            text_document_sync_kind=TextDocumentSyncKind.Full,
        )
        self.resolved_config = _resolve_workspace_config(os.getcwd())
        self.index_mode = self.resolved_config.index_mode
        max_size_bytes = self.resolved_config.index_max_bytes
        db_path = ":memory:" if self.index_mode == "off" else resolve_index_db_path(os.getcwd())
        symbol_index = SymbolIndex(db_path=db_path, max_size_bytes=max_size_bytes)
        diagnostics_engine = _diagnostics_engine_from_config(
            self.resolved_config,
            symbol_index=symbol_index,
        )
        # quiet=True: suppress Rich progress bar that would corrupt the JSON-RPC stdio pipe.
        indexer = IncrementalIndexer(index=symbol_index, quiet=True)
        self.platform_api: PlatformApi = get_platform_api()
        # Document/diagnostics mutable state is isolated in a dedicated service.
        self.doc_state = DocumentDiagnosticsState()
        self.workspace_state = WorkspaceState(
            symbol_index=symbol_index,
            indexer=indexer,
            diagnostics_engine=diagnostics_engine,
            invalidate_caches=self._invalidate_workspace_caches,
        )
        self.workspace_registry = WorkspaceRegistry()
        initial_id = WorkspaceId.from_root(os.getcwd())
        self.workspace_registry.add(
            WorkspaceEntry(
                workspace_id=initial_id,
                state=self.workspace_state,
                config=self.resolved_config,
                index_mode=self.index_mode,
            )
        )
        self._primary_workspace_id = initial_id
        self._workspace_initialized = False
        # Backward-compat aliases used across existing tests and handlers.
        self._docs = self.doc_state.docs
        self._diag_timers = self.doc_state.diag_timers
        self._diag_last_time = self.doc_state.diag_last_time
        self._diag_result_cache = self.doc_state.diag_result_cache
        self._doc_state_lock = self.doc_state.lock
        # tree_sitter.Parser is not thread-safe — one BslParser per thread.
        self._parser_tls = threading.local()
        self._parsed_doc_cache_lock = threading.RLock()
        self._unused_variable_scope_cache = UnusedVariableScopeCache()
        self._parsed_doc_cache: dict[str, Any] = {}
        self._parsed_doc_cache_versions: dict[str, int] = {}
        self._parsed_doc_inflight: dict[tuple[str, int, str], Future[_LspDocumentContext]] = {}
        # Single-flight guard for workspace reindex.
        self._reindex_lock = threading.Lock()
        self._reindex_running = False
        self._reindex_pending = False
        self._reindex_pending_roots: dict[str, str] = {}
        self._reindex_pending_files: dict[str, set[str]] = {}
        self._shutdown_event = threading.Event()
        self._workspace_watch_stop: dict[WorkspaceId, threading.Event] = {}
        # Set in initialize from ClientCapabilities.text_document.diagnostic (LSP 3.17 pull).
        self.client_pull_diagnostics: bool = False
        self.client_diagnostic_refresh: bool = False
        atexit.register(self.close)

    @property
    def symbol_index(self) -> SymbolIndex:
        return self.workspace_state.snapshot().symbol_index

    @property
    def indexer(self) -> IncrementalIndexer:
        return self.workspace_state.snapshot().indexer

    @property
    def diagnostics_engine(self) -> DiagnosticEngine:
        return self.workspace_state.snapshot().diagnostics_engine

    def workspace_run_context(self) -> WorkspaceRunContext:
        return self.workspace_state.snapshot()

    def workspace_entry_for_path(self, path: str) -> WorkspaceEntry:
        try:
            return self.workspace_registry.owner_for_path(path)
        except ValueError:
            entries = self.workspace_registry.entries()
            if not self._workspace_initialized and len(entries) == 1:
                return entries[0]
            raise

    def workspace_state_for_path(self, path: str) -> WorkspaceState:
        return self.workspace_entry_for_path(path).state

    def workspace_run_context_for_path(self, path: str) -> WorkspaceRunContext:
        return self.workspace_state_for_path(path).snapshot()

    def workspace_state_for_context(self, context: WorkspaceRunContext) -> WorkspaceState:
        for entry in self.workspace_entries():
            snapshot = entry.state.snapshot()
            if snapshot.symbol_index is context.symbol_index:
                return entry.state
        raise ValueError("workspace context no longer belongs to an active root")

    def symbol_index_for_path(self, path: str) -> SymbolIndex:
        return self.workspace_run_context_for_path(path).symbol_index

    def workspace_entries(self) -> tuple[WorkspaceEntry, ...]:
        return self.workspace_registry.entries()

    def _build_workspace_entry(self, root: str) -> WorkspaceEntry:
        workspace_id = WorkspaceId.from_root(root)
        config = _resolve_workspace_config(workspace_id.root)
        index_mode = config.index_mode
        db_path = ":memory:" if index_mode == "off" else resolve_index_db_path(workspace_id.root)
        symbol_index = SymbolIndex(
            db_path=db_path,
            max_size_bytes=config.index_max_bytes,
        )
        state = WorkspaceState(
            symbol_index=symbol_index,
            indexer=IncrementalIndexer(index=symbol_index, quiet=True),
            diagnostics_engine=_diagnostics_engine_from_config(
                config,
                symbol_index=symbol_index,
            ),
            invalidate_caches=self._invalidate_workspace_caches,
        )
        return WorkspaceEntry(
            workspace_id=workspace_id,
            state=state,
            config=config,
            index_mode=index_mode,
        )

    def configure_workspace_roots(self, roots: list[str]) -> None:
        canonical = [WorkspaceId.from_root(root) for root in roots]
        if len(set(canonical)) != len(canonical):
            raise ValueError("duplicate or aliased workspace roots are ambiguous")
        entries = [self._build_workspace_entry(workspace_id.root) for workspace_id in canonical]
        persistent_paths = [
            entry.state.snapshot().symbol_index.db_path
            for entry in entries
            if entry.state.snapshot().symbol_index.db_path != ":memory:"
        ]
        if len(set(persistent_paths)) != len(persistent_paths):
            for entry in entries:
                entry.state.close()
            raise ValueError(
                "multiple workspace roots resolve to the same persistent index database"
            )
        self._stop_all_workspace_watchers()
        self.workspace_registry.close()
        self.workspace_registry = WorkspaceRegistry()
        for entry in entries:
            self.workspace_registry.add(entry)
        primary = entries[0]
        self._primary_workspace_id = primary.workspace_id
        self.workspace_state = primary.state
        self.resolved_config = primary.config
        self.index_mode = primary.index_mode
        self._workspace_initialized = True
        self._invalidate_workspace_caches("replace")

    def add_workspace_root(self, root: str) -> WorkspaceEntry:
        entry = self._build_workspace_entry(root)
        try:
            new_db_path = entry.state.snapshot().symbol_index.db_path
            if new_db_path != ":memory:" and any(
                current.state.snapshot().symbol_index.db_path == new_db_path
                for current in self.workspace_entries()
            ):
                raise ValueError(
                    "workspace root resolves to an index database already owned by another root"
                )
            self.workspace_registry.add(entry)
        except Exception:
            entry.state.close()
            raise
        self._workspace_initialized = True
        return entry

    def remove_workspace_root(self, root: str) -> WorkspaceEntry:
        workspace_id = WorkspaceId.from_root(root)
        stop = self._workspace_watch_stop.pop(workspace_id, None)
        if stop is not None:
            stop.set()
        removed = self.workspace_registry.remove(workspace_id)
        entries = self.workspace_registry.entries()
        if workspace_id == self._primary_workspace_id and entries:
            primary = entries[0]
            self._primary_workspace_id = primary.workspace_id
            self.workspace_state = primary.state
            self.resolved_config = primary.config
            self.index_mode = primary.index_mode
        self._invalidate_workspace_caches("replace")
        return removed

    def _stop_all_workspace_watchers(self) -> None:
        for stop in self._workspace_watch_stop.values():
            stop.set()
        self._workspace_watch_stop.clear()

    def _invalidate_workspace_caches(self, reason: str) -> None:
        self.doc_state.clear_semantic_caches(
            clear_indexed_snapshots=reason in {"replace", "metadata", "config"},
        )
        if reason in {"replace", "metadata", "config"}:
            clear_config_caches()

    def close(self) -> None:
        """Best-effort cleanup for interpreter shutdown and client disconnects."""
        self._shutdown_event.set()
        with self._reindex_lock:
            self._reindex_pending_roots.clear()
            self._reindex_pending_files.clear()
            self._reindex_pending = False
        self._stop_all_workspace_watchers()
        self.doc_state.close()
        self._unused_variable_scope_cache.close()
        with self._parsed_doc_cache_lock:
            self._parsed_doc_cache.clear()
            self._parsed_doc_cache_versions.clear()
        try:
            self.workspace_registry.close()
        except Exception:
            logger.debug("LSP: symbol index close failed", exc_info=True)

    def _thread_bsl_parser(self) -> BslParser:
        """Return a BSL parser for this thread (underlying tree-sitter Parser is not thread-safe)."""
        p: BslParser | None = getattr(self._parser_tls, "parser", None)
        if p is None:
            p = BslParser()
            self._parser_tls.parser = p
        return p

    def _doc_get(self, uri: str, default: str | None = None) -> str | None:
        """Thread-safe read of cached document text."""
        return self.doc_state.get_doc(uri, default)


server = BslLanguageServer()


# ---------------------------------------------------------------------------
# Git branch watcher — re-indexes when .git/HEAD changes (branch switch)
# ---------------------------------------------------------------------------


def _start_branch_watcher(ls: BslLanguageServer, workspace_root: str) -> None:
    """Watch .git/HEAD for branch switches and trigger incremental re-index.

    When the user runs ``git checkout``, git rewrites ``.git/HEAD`` to point
    at the new branch.  We detect this with watchfiles (already a dependency)
    and kick off an incremental re-index in the background so LSP features
    stay accurate without requiring a server restart.
    """
    git_head = Path(workspace_root) / ".git" / "HEAD"
    if not git_head.exists():
        return  # not a git repo or .git is elsewhere (worktree etc.)
    workspace_id = WorkspaceId.from_root(workspace_root)
    stop_event = threading.Event()
    previous = ls._workspace_watch_stop.get(workspace_id)
    if previous is not None:
        previous.set()
    ls._workspace_watch_stop[workspace_id] = stop_event

    def _watch() -> None:
        try:
            from watchfiles import watch  # already in requirements

            logger.info("LSP: watching %s for branch changes", git_head)
            for _ in watch(str(git_head), stop_event=stop_event):
                if stop_event.is_set() or ls._shutdown_event.is_set():
                    break
                branch = _current_branch(git_head)
                logger.warning(
                    "LSP: branch changed → %s — scheduling re-index %s", branch, workspace_root
                )
                _schedule_workspace_reindex(ls, workspace_root, reason=f"branch:{branch}")
        except Exception as exc:
            logger.error("LSP: branch watcher crashed: %s", exc)

    threading.Thread(target=_watch, daemon=True, name="bsl-branch-watcher").start()


def _current_branch(git_head: Path) -> str:
    """Read the current branch name from .git/HEAD (best-effort)."""
    try:
        content = git_head.read_text(encoding="utf-8").strip()
        if content.startswith("ref: refs/heads/"):
            return content[len("ref: refs/heads/") :]
        return content[:8]  # detached HEAD — show short hash
    except OSError:
        return "unknown"


def _schedule_workspace_reindex(
    ls: BslLanguageServer,
    workspace_root: str,
    reason: str = "manual",
    *,
    files: set[str] | None = None,
) -> None:
    """Schedule workspace reindex with single-flight semantics.

    If a reindex is already running, we only mark one pending pass and return.
    """
    requested_root = WorkspaceId.from_root(workspace_root).root
    with ls._reindex_lock:
        if getattr(ls, "_shutdown_event", threading.Event()).is_set():
            return
        if ls._reindex_running:
            ls._reindex_pending = True
            pending_roots = getattr(ls, "_reindex_pending_roots", None)
            if pending_roots is None:
                pending_roots = {}
                ls._reindex_pending_roots = pending_roots
            pending_files = getattr(ls, "_reindex_pending_files", {})
            ls._reindex_pending_files = pending_files
            if files is None:
                pending_files.pop(requested_root, None)
            elif requested_root not in pending_roots or requested_root in pending_files:
                pending_files.setdefault(requested_root, set()).update(files)
            pending_roots[requested_root] = reason
            logger.debug("LSP: re-index already running; mark pending (%s)", reason)
            return
        ls._reindex_running = True
        worker_token = object()
        ls._reindex_worker_token = worker_token
        ls._reindex_pending = False
        ls._reindex_pending_roots = {}
        ls._reindex_pending_files = {}

    def _worker() -> None:
        current_root = requested_root
        current_reason = reason
        current_files = files
        try:
            while True:
                try:
                    if getattr(ls, "_shutdown_event", threading.Event()).is_set():
                        break
                    if current_files is not None:
                        entry = ls.workspace_registry.get(WorkspaceId.from_root(current_root))
                        if entry.index_mode == "off":
                            current_files = set()
                    if hasattr(ls, "workspace_state_for_path"):
                        state = ls.workspace_state_for_path(current_root)
                        context = state.snapshot()
                    else:
                        state = ls.workspace_state
                        context = ls.workspace_run_context()
                    stats: dict[str, Any] = {}

                    def _index_current_root(
                        *,
                        run_context: WorkspaceRunContext = context,
                        root: str = current_root,
                        run_state: WorkspaceState = state,
                        run_stats: dict[str, Any] = stats,
                        run_files: set[str] | None = current_files,
                    ) -> bool:
                        if run_files is None:
                            run_context.indexer.index_workspace(root, force=False)
                        else:
                            expected_context = run_context
                            applied_count = 0
                            run_context.indexer._apply_workspace_settings(root)
                            if run_context.indexer._index_mode == "off":
                                return False
                            paths = []
                            for path in sorted(run_files):
                                try:
                                    owner = ls.workspace_registry.owner_for_path(path)
                                except ValueError:
                                    continue
                                if (
                                    owner.state is not run_state
                                    or ls.doc_state.get_doc(_path_to_uri(path)) is not None
                                    or owner.config.is_index_excluded(path)
                                ):
                                    continue
                                paths.append(path)
                            if not paths:
                                return False

                            def apply_file(path: str, parsed: dict[str, Any] | None) -> bool:
                                def commit() -> bool:
                                    nonlocal expected_context, applied_count
                                    with ls.doc_state.lock:
                                        if ls._shutdown_event.is_set():
                                            return False
                                        try:
                                            owner = ls.workspace_registry.owner_for_path(path)
                                        except ValueError:
                                            return False
                                        if (
                                            owner.state is not run_state
                                            or owner.index_mode == "off"
                                            or owner.config.is_index_excluded(path)
                                            or ls.doc_state.get_doc(_path_to_uri(path)) is not None
                                        ):
                                            return False
                                        if parsed is None:
                                            run_context.symbol_index.remove_file(path)
                                        else:
                                            run_context.symbol_index.upsert_file(
                                                path, parsed["symbols"], parsed["calls"]
                                            )
                                        run_state.mark_index_changed(
                                            expected_index=run_context.symbol_index
                                        )
                                        expected_context = run_state.snapshot()
                                        applied_count += 1
                                        run_context.indexer._enforce_size_limit()
                                        return True

                                return bool(run_state.run_if_current(expected_context, commit))

                            run_context.indexer._index_files(paths, root, apply_file=apply_file)
                            if not applied_count:
                                return False
                            current_stats = run_state.run_if_current(
                                expected_context, run_context.symbol_index.get_stats
                            )
                            if not isinstance(current_stats, dict):
                                return False
                            run_stats.update(current_stats)
                            return True
                        run_stats.update(run_context.symbol_index.get_stats())
                        revisions = run_state.mark_index_changed(
                            expected_index=run_context.symbol_index,
                            metadata_changed=run_files is None,
                        )
                        return revisions is not None

                    run_if_current = getattr(state, "run_if_current", None)
                    completed = (
                        run_if_current(context, _index_current_root)
                        if current_files is None and run_if_current is not None
                        else _index_current_root()
                    )
                    if completed:
                        _refresh_open_document_diagnostics(ls)
                        logger.info(
                            "LSP: re-index complete (%s): %d symbols in %d files",
                            current_reason,
                            stats["symbol_count"],
                            stats["file_count"],
                        )
                except Exception as exc:
                    logger.error("LSP: re-index failed (%s): %s", current_reason, exc)

                with ls._reindex_lock:
                    pending_roots = getattr(ls, "_reindex_pending_roots", {})
                    if pending_roots:
                        current_root = sorted(pending_roots)[0]
                        current_reason = pending_roots.pop(current_root)
                        current_files = ls._reindex_pending_files.pop(current_root, None)
                        ls._reindex_pending = bool(pending_roots)
                        continue
                    ls._reindex_running = False
                    ls._reindex_pending = False
                    break
        finally:
            with ls._reindex_lock:
                if ls._reindex_worker_token is worker_token and not ls._reindex_pending:
                    ls._reindex_running = False

    threading.Thread(target=_worker, daemon=True, name="bsl-workspace-reindex").start()


def _refresh_open_document_diagnostics(ls: BslLanguageServer) -> None:
    """Refresh pull diagnostics or re-publish open documents after a semantic reindex."""
    if getattr(ls, "_shutdown_event", threading.Event()).is_set() or not _diagnostics_enabled():
        return
    if ls.client_pull_diagnostics:
        if not ls.client_diagnostic_refresh:
            return
        try:
            ls.workspace_diagnostic_refresh(None)
        except Exception:
            logger.debug("LSP: workspace/diagnostic/refresh failed", exc_info=True)
        return
    for uri in ls.doc_state.open_uris():
        _, generation = ls.doc_state.get_doc_snapshot(uri)
        ls.doc_state.schedule_diagnostics(
            uri,
            lambda uri=uri, generation=generation: _publish_diagnostics(
                ls, uri, _uri_to_path(uri), expected_generation=generation
            ),
            generation=generation,
        )


def _status_payload(ls: BslLanguageServer) -> dict[str, Any]:
    """Return status-bar payload with counts, size, and reindex state."""
    context = ls.workspace_run_context()
    workspace_roots = [entry.workspace_id.root for entry in ls.workspace_entries()]
    with ls._reindex_lock:
        reindex_running = ls._reindex_running
        reindex_pending = ls._reindex_pending
    status = SymbolIndex.read_status(
        ls._primary_workspace_id.root,
        ls.resolved_config,
        context.symbol_index.db_path,
        running=reindex_running,
        pending=reindex_pending,
    )
    return {
        **status,
        "workspace_roots": workspace_roots,
        "workspace_count": len(workspace_roots),
        "index_revision": context.revisions.index,
        "metadata_revision": context.revisions.metadata,
        "config_revision": context.revisions.config,
    }


# ---------------------------------------------------------------------------
# Lifecycle
# ---------------------------------------------------------------------------


@server.feature(INITIALIZE)
def on_initialize(ls: BslLanguageServer, params: InitializeParams) -> None:
    """Handle initialize — kick off workspace indexing if workspace is set."""
    caps = params.capabilities
    td = caps.text_document if caps else None
    ls.client_pull_diagnostics = bool(td is not None and td.diagnostic is not None)
    ws = caps.workspace if caps else None
    ws_diags = getattr(ws, "diagnostics", None) if ws is not None else None
    ls.client_diagnostic_refresh = bool(getattr(ws_diags, "refresh_support", False))

    workspace_roots: list[str] = []
    if params.workspace_folders:
        workspace_roots = [_uri_to_path(folder.uri) for folder in params.workspace_folders]
    elif params.root_uri:
        workspace_roots = [_uri_to_path(params.root_uri)]
    elif params.root_path:
        workspace_roots = [params.root_path]

    valid_roots: list[str] = []
    for root in workspace_roots:
        if Path(root).is_dir():
            valid_roots.append(root)
        else:
            logger.warning(
                "LSP: ignored invalid workspace root during initialize (not a directory): %s",
                root,
            )
    if valid_roots:
        ls.configure_workspace_roots(valid_roots)
        for entry in ls.workspace_entries():
            workspace_root = entry.workspace_id.root
            if entry.index_mode == "off":
                logger.info("LSP: persistent workspace index disabled for %s", workspace_root)
                continue
            db_path = entry.state.snapshot().symbol_index.db_path
            logger.info(
                "LSP: scheduling %s background index of %s (db: %s)",
                entry.index_mode,
                workspace_root,
                db_path,
            )
            _schedule_workspace_reindex(ls, workspace_root, reason="initialize")
            _start_branch_watcher(ls, workspace_root)


@server.feature(WORKSPACE_DID_CHANGE_WORKSPACE_FOLDERS)
def on_did_change_workspace_folders(
    ls: BslLanguageServer,
    params: DidChangeWorkspaceFoldersParams,
) -> None:
    """Add and remove root-local services without restarting the server."""
    for folder in params.event.removed:
        root = _uri_to_path(folder.uri)
        try:
            ls.remove_workspace_root(root)
        except KeyError:
            logger.warning("LSP: ignored removal of unknown workspace root %s", root)
    for folder in params.event.added:
        root = _uri_to_path(folder.uri)
        if not Path(root).is_dir():
            logger.warning("LSP: ignored invalid workspace root %s", root)
            continue
        try:
            entry = ls.add_workspace_root(root)
        except ValueError as exc:
            logger.error("LSP: cannot add workspace root %s: %s", root, exc)
            continue
        if entry.index_mode == "off":
            logger.info("LSP: persistent workspace index disabled")
        else:
            db_path = entry.state.snapshot().symbol_index.db_path
            logger.info(
                "LSP: scheduling %s background index of %s (db: %s)",
                entry.index_mode,
                root,
                db_path,
            )
            _schedule_workspace_reindex(ls, root, reason="workspace-folder-added")
            _start_branch_watcher(ls, root)


# ---------------------------------------------------------------------------
# Document synchronization
# ---------------------------------------------------------------------------


@server.feature(WORKSPACE_DID_CHANGE_WATCHED_FILES)
def on_did_change_watched_files(ls: BslLanguageServer, params: DidChangeWatchedFilesParams) -> None:
    """Batch changed source paths through the existing workspace index worker."""
    batches: dict[WorkspaceId, set[str]] = {}
    metadata_changes: set[WorkspaceId] = set()
    if ls._shutdown_event.is_set():
        return
    for event in params.changes:
        file = Path(_uri_to_path(event.uri)).resolve()
        path = str(file)
        suffix = file.suffix.casefold()
        metadata = suffix == ".xml" and (
            file.name in {"Configuration.xml", "Form.xml"} or file.parent.name in FOLDER_TO_KIND
        )
        if not metadata and suffix not in {".bsl", ".os"}:
            continue
        try:
            entry = ls.workspace_registry.owner_for_path(path)
        except ValueError:
            continue
        if entry.index_mode == "off":
            continue
        if metadata:
            metadata_changes.add(entry.workspace_id)
        else:
            batches.setdefault(entry.workspace_id, set()).add(path)
    for workspace_id in metadata_changes:
        _schedule_workspace_reindex(ls, workspace_id.root, reason="watched-metadata")
    for workspace_id, paths in batches.items():
        if workspace_id not in metadata_changes:
            _schedule_workspace_reindex(ls, workspace_id.root, reason="watched-files", files=paths)


@server.feature(TEXT_DOCUMENT_DID_OPEN)
def on_did_open(ls: BslLanguageServer, params: DidOpenTextDocumentParams) -> None:
    """Cache document content on open; push diagnostics only if client has no pull support."""
    doc = params.text_document
    generation = ls.doc_state.set_doc(doc.uri, doc.text)
    ls.doc_state.clear_cache_for_uri(doc.uri)
    _schedule_local_scope_cache(ls, doc.uri, doc.text)
    logger.debug("LSP: opened %s", doc.uri)
    path = _uri_to_path(doc.uri)
    if _diagnostics_enabled() and not ls.client_pull_diagnostics:
        ls.doc_state.schedule_diagnostics(
            doc.uri,
            lambda: _publish_diagnostics(ls, doc.uri, path, expected_generation=generation),
            generation=generation,
        )


_DIAG_DEBOUNCE_SECS = 0.6  # fallback default; adaptive debounce used when timing is known
_DIAG_DEBOUNCE_MIN = 0.3
_DIAG_DEBOUNCE_MAX = 3.0
_PULL_EDIT_DEBOUNCE_SECS = 0.15
_SYNC_LOCAL_SCOPE_PARSE_MAX_BYTES = 1_000_000
_ASYNC_PULL_DIAGNOSTICS_MIN_BYTES = 1_000_000
_BACKGROUND_LOCAL_SCOPE_PARSE_MAX_BYTES = 4_000_000


def _diagnostics_enabled() -> bool:
    value = os.environ.get("BSL_DIAGNOSTICS_ENABLED", "1").strip().casefold()
    return value not in {"0", "false", "no", "off"}


def _allow_sync_local_scope_parse(content: str) -> bool:
    """Avoid blocking navigation/hover by parsing very large documents synchronously."""
    return len(content.encode("utf-8", errors="ignore")) <= _SYNC_LOCAL_SCOPE_PARSE_MAX_BYTES


def _adaptive_debounce(ls: BslLanguageServer, uri: str) -> float:
    """Return debounce delay for *uri* scaled to the last observed check duration.

    Keeps the debounce proportional to the actual cost of running diagnostics:
    fast files stay responsive; large slow files avoid cascading re-checks while
    the user is typing.  2× multiplier leaves time for a couple of edits before
    the next check fires.
    """
    last = ls.doc_state.get_last_diag_time(uri)
    if last == 0.0:
        return _DIAG_DEBOUNCE_SECS
    return min(max(last * 2.0, _DIAG_DEBOUNCE_MIN), _DIAG_DEBOUNCE_MAX)


@server.feature(TEXT_DOCUMENT_DID_CHANGE)
def on_did_change(ls: BslLanguageServer, params: DidChangeTextDocumentParams) -> None:
    """Update cached content and schedule diagnostics for the latest edit."""
    if not params.content_changes:
        return
    uri = params.text_document.uri
    for change in params.content_changes:
        ls.doc_state.set_doc(uri, change.text)
        _schedule_local_scope_cache(ls, uri, change.text)
    old_timer = ls.doc_state.pop_timer(uri)
    if old_timer is not None:
        old_timer.cancel()
    logger.debug("LSP: changed %s", uri)

    if not _diagnostics_enabled():
        return
    pull = ls.client_pull_diagnostics
    if pull and not ls.client_diagnostic_refresh:
        return

    path = _uri_to_path(uri)

    def _run() -> None:
        if ls.doc_state.pop_timer(uri, expected=timer) is not timer:
            return
        if pull:
            _maybe_start_async_pull_diagnostics(ls, uri, path, expected_generation=generation)
        else:
            ls.doc_state.schedule_diagnostics(
                uri,
                lambda: _publish_diagnostics(ls, uri, path, expected_generation=generation),
                generation=generation,
            )

    _, generation = ls.doc_state.get_doc_snapshot(uri)
    delay = _PULL_EDIT_DEBOUNCE_SECS if pull else _adaptive_debounce(ls, uri)
    timer = threading.Timer(delay, _run)
    timer.daemon = True
    ls.doc_state.set_timer(uri, timer)
    timer.start()


@server.feature(TEXT_DOCUMENT_DID_SAVE, SaveOptions(include_text=True))
def on_did_save(ls: BslLanguageServer, params: DidSaveTextDocumentParams) -> None:
    """Handle save without duplicating pull-diagnostic work for open documents."""
    uri = params.text_document.uri
    path = _uri_to_path(uri)

    saved_content, generation = ls.doc_state.get_doc_snapshot(uri)
    if params.text is not None and params.text != saved_content:
        generation = ls.doc_state.set_doc(uri, params.text)
        saved_content = params.text
        _schedule_local_scope_cache(ls, uri, saved_content)
    content_hash = hash(saved_content) if saved_content is not None else hash((path, generation))
    old_timer = ls.doc_state.pop_timer(uri)
    if old_timer is not None:
        old_timer.cancel()

    if ls.client_pull_diagnostics and _diagnostics_enabled():
        _maybe_start_async_pull_diagnostics(ls, uri, path, expected_generation=generation)
        return

    # Re-index and run diagnostics in background
    def _run() -> None:
        state = ls.workspace_state_for_path(path)
        context = state.snapshot()
        result: object | None = None

        def _index() -> None:
            nonlocal result
            result = context.indexer.index_file(path)
            state.mark_index_changed(expected_index=context.symbol_index)

        indexed = state.run_if_current(
            context,
            lambda: ls.doc_state.index_if_current(
                uri,
                generation,
                content_hash,
                _index,
            ),
        )
        if indexed:
            logger.debug("LSP: re-indexed %s: %s", path, result)
        if indexed and _diagnostics_enabled():
            _publish_diagnostics(ls, uri, path, expected_generation=generation)

    ls.doc_state.schedule_diagnostics(uri, _run, generation=generation, channel="index")


@server.feature(TEXT_DOCUMENT_DID_CLOSE)
def on_did_close(ls: BslLanguageServer, params: DidCloseTextDocumentParams) -> None:
    """Drop per-document runtime state on close to avoid unbounded URI retention."""
    uri = params.text_document.uri
    old_timer = ls.doc_state.close_document(uri)
    _clear_local_scope_cache(ls, uri)
    if old_timer is not None:
        old_timer.cancel()
    if not ls.client_pull_diagnostics:
        ls.text_document_publish_diagnostics(PublishDiagnosticsParams(uri=uri, diagnostics=[]))


def _build_lsp_diagnostics(ls: BslLanguageServer, uri: str, path: str) -> list[LspDiagnostic]:
    """Run the diagnostic engine and return LSP diagnostics (shared by push and pull)."""
    diagnostics, _generation, _cache_key, _committed = _run_lsp_diagnostics(ls, uri, path)
    return diagnostics


def _finish_lsp_diagnostic_run(
    ls: BslLanguageServer,
    uri: str,
    run: DiagnosticRun,
    workspace_context: WorkspaceRunContext,
    *,
    diagnostics: list[LspDiagnostic] | None = None,
    error: BaseException | None = None,
) -> bool:
    """Commit cache state while the workspace and document identities are both current."""
    try:
        state = ls.workspace_state_for_context(workspace_context)
        committed = state.run_if_current(
            workspace_context,
            lambda: ls.doc_state.finish_diag_run(
                uri,
                run,
                diagnostics=diagnostics,
                error=error,
            ),
        )
    except ValueError:
        committed = False
    if not run.event.is_set():
        ls.doc_state.finish_diag_run(
            uri,
            run,
            diagnostics=diagnostics,
            error=error,
            workspace_is_current=False,
        )
    return committed


def _run_lsp_diagnostics(
    ls: BslLanguageServer,
    uri: str,
    path: str,
    *,
    expected_generation: int | None = None,
    schedule_index: bool = True,
) -> tuple[list[LspDiagnostic], int, DiagnosticCacheKey | None, bool]:
    """Build diagnostics and return the generation identity and CAS outcome."""
    content_for_hash, generation = ls.doc_state.get_doc_snapshot(uri)
    if expected_generation is not None and generation != expected_generation:
        return [], generation, None, False
    if not _diagnostics_enabled():
        return [], generation, None, True
    if content_for_hash is None:
        try:
            content_for_hash = Path(path).read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            content_for_hash = None

    if content_for_hash is not None:
        content_hash = hash(content_for_hash)
        workspace_context = ls.workspace_run_context_for_path(path)
        cache_key = DiagnosticCacheKey(content_hash, workspace_context.revisions)
        action, run = ls.doc_state.begin_diag_run(uri, cache_key, generation)
        if action == "stale":
            return [], generation, cache_key, False
        if action == "cached":
            cached = ls.doc_state.get_diag_cache(uri)
            if cached is not None and cached[0] == cache_key:
                return cached[1], generation, cache_key, True
        if action == "wait" and run is not None:
            run.event.wait()
            if run.error is not None:
                return (
                    [_lsp_failure_diagnostic(f"Diagnostics failed: {run.error}")],
                    generation,
                    cache_key,
                    run.committed,
                )
            return run.diagnostics or [], generation, cache_key, run.committed
        if action == "run" and run is not None:
            try:
                diagnostics = _build_lsp_diagnostics_inner(
                    ls,
                    uri,
                    path,
                    workspace_context=workspace_context,
                    content_override=content_for_hash,
                    expected_generation=generation,
                )
            except CancelledError:
                _finish_lsp_diagnostic_run(ls, uri, run, workspace_context)
                return [], generation, cache_key, False
            except Exception as exc:
                logger.exception("LSP: diagnostics failed for %s", path)
                committed = _finish_lsp_diagnostic_run(
                    ls,
                    uri,
                    run,
                    workspace_context,
                    error=exc,
                )
                return (
                    [_lsp_failure_diagnostic(f"Diagnostics failed: {exc}")],
                    generation,
                    cache_key,
                    committed,
                )
            committed = _finish_lsp_diagnostic_run(
                ls,
                uri,
                run,
                workspace_context,
                diagnostics=diagnostics,
            )
            if committed and schedule_index:
                context_for_index = _get_lsp_document_context(
                    ls,
                    uri,
                    content_for_hash,
                    source_path=path,
                    expected_generation=generation,
                )
                if context_for_index is not None:
                    _schedule_snapshot_index(
                        ls,
                        uri,
                        path,
                        generation,
                        content_hash,
                        context_for_index.snapshot,
                        workspace_context=workspace_context,
                    )
            return diagnostics, generation, cache_key, committed

    try:
        diagnostics = _build_lsp_diagnostics_inner(ls, uri, path)
        return diagnostics, generation, None, True
    except Exception as exc:
        logger.exception("LSP: diagnostics failed for %s", path)
        return [_lsp_failure_diagnostic(f"Diagnostics failed: {exc}")], generation, None, True


def _build_lsp_diagnostics_inner(
    ls: BslLanguageServer,
    uri: str,
    path: str,
    *,
    workspace_context: WorkspaceRunContext | None = None,
    content_override: str | None = None,
    expected_generation: int | None = None,
) -> list[LspDiagnostic]:
    """Run the diagnostic engine and unused-symbol pass (may raise)."""
    import time as _time

    def check_cancelled() -> None:
        _, generation = ls.doc_state.get_doc_snapshot(uri)
        if generation != expected_generation or ls._shutdown_event.is_set():
            raise CancelledError

    cancellation = check_cancelled if expected_generation is not None else None
    if cancellation is not None:
        cancellation()
    if workspace_context is None:
        workspace_context = ls.workspace_run_context_for_path(path)
    cached = content_override if content_override is not None else ls._doc_get(uri)

    # Resolve content string used for hashing (prefer in-memory, fall back to disk).
    if cached is not None:
        _content_for_hash: str | None = cached
    else:
        try:
            _content_for_hash = Path(path).read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            _content_for_hash = None  # will use check_file below

    _t0 = _time.perf_counter()
    if _content_for_hash is not None:
        context = _get_lsp_document_context(
            ls, uri, _content_for_hash, source_path=path, expected_generation=expected_generation
        )
        if cancellation is not None:
            cancellation()
        if context is not None:
            issues = workspace_context.diagnostics_engine.check_snapshot(
                context.snapshot,
                symbol_index=workspace_context.symbol_index,
                check_cancelled=cancellation,
            )
        else:
            issues = workspace_context.diagnostics_engine.check_content(
                path,
                _content_for_hash,
                symbol_index=workspace_context.symbol_index,
            )
    else:
        issues = workspace_context.diagnostics_engine.check_file(
            path,
            symbol_index=workspace_context.symbol_index,
        )
    if cancellation is not None:
        cancellation()
    # Record elapsed time for adaptive debounce (no lock needed — float write is atomic).
    ls.doc_state.set_last_diag_time(uri, _time.perf_counter() - _t0)

    # Group identical diagnostics to reduce Problems panel clutter without
    # merging distinct causes reported by the same rule.
    # Repeated occurrences are collapsed into a single entry with the extra
    # locations in relatedInformation (up to 50 per message).
    # This prevents the VS Code Problems panel from being truncated at ~52 k entries
    # when a large workspace has many repetitions of the same rule per file.
    _rule_buckets: dict[tuple[str, str], list] = {}
    for d in issues:
        _rule_buckets.setdefault((d.code, d.message), []).append(d)

    lsp_diags: list[LspDiagnostic] = []
    for (code, message), group in _rule_buckets.items():
        pub, code_desc = _lsp_diagnostic_code_fields(code)
        first = group[0]
        rest = group[1:]

        # Build relatedInformation for occurrences beyond the first.
        related: list[DiagnosticRelatedInformation] | None = None
        if rest:
            related = [
                DiagnosticRelatedInformation(
                    location=Location(
                        uri=uri,
                        range=Range(
                            start=Position(line=d.line - 1, character=d.character),
                            end=Position(line=d.end_line - 1, character=d.end_character),
                        ),
                    ),
                    message=d.message,
                )
                for d in rest[:50]  # LSP spec: no hard limit, but 50 is practical
            ]

        msg = message
        if rest:
            total = len(group)
            msg = f"{msg} ({total} вхождений)"
            if total > 51:
                msg += ", показаны первые 51"

        lsp_diags.append(
            LspDiagnostic(
                range=Range(
                    start=Position(line=first.line - 1, character=first.character),
                    end=Position(line=first.end_line - 1, character=first.end_character),
                ),
                severity=_SEV_MAP.get(
                    lsp_compat_severity(code, first.severity),
                    DiagnosticSeverity.Warning,
                ),
                code=pub,
                code_description=code_desc,
                message=msg,
                source=_lsp_diagnostic_source(code),
                related_information=related,
                data={"bsl": code, "rule_description": get_rule(code).description},
            )
        )

    try:
        for sym in workspace_context.symbol_index.find_unused_symbols(path):
            name = sym.get("name", "")
            sym_line = max(0, sym["line"] - 1)
            sym_char = sym.get("character", 0)
            dead_pub, dead_desc = _lsp_diagnostic_code_fields("BSL-DEAD")
            lsp_diags.append(
                LspDiagnostic(
                    range=Range(
                        start=Position(line=sym_line, character=sym_char),
                        end=Position(line=sym_line, character=sym_char + utf16_len(name)),
                    ),
                    severity=DiagnosticSeverity.Warning,
                    code=dead_pub,
                    code_description=dead_desc,
                    message=f"Неиспользуемая функция или метод: «{name}»",
                    source=_lsp_diagnostic_source("BSL-DEAD"),
                    tags=[DiagnosticTag.Unnecessary],
                    data={
                        "bsl": "BSL-DEAD",
                        "rule_description": "Неиспользуемая функция или метод",
                    },
                )
            )
    except Exception as exc:
        logger.debug("LSP: unused detection failed for %s: %s", path, exc)

    return lsp_diags


def _schedule_snapshot_index(
    ls: BslLanguageServer,
    uri: str,
    path: str,
    generation: int,
    content_hash: int,
    snapshot: DocumentSnapshot,
    *,
    workspace_context: WorkspaceRunContext | None = None,
) -> None:
    """Refresh the open-file index from an existing snapshot, without reparsing."""
    if workspace_context is None:
        workspace_context = ls.workspace_run_context_for_path(path)
    try:
        state = ls.workspace_state_for_context(workspace_context)
    except ValueError:
        return

    def _run() -> None:
        def _index() -> None:
            result = workspace_context.indexer.index_snapshot(path, snapshot)
            if result.get("changed"):
                state.mark_index_changed(
                    expected_index=workspace_context.symbol_index,
                )
            logger.debug("LSP: snapshot-indexed %s: %s", path, result)

        state.run_if_current(
            workspace_context,
            lambda: ls.doc_state.index_if_current(
                uri,
                generation,
                content_hash,
                _index,
            ),
        )

    ls.doc_state.schedule_diagnostics(uri, _run, generation=generation, channel="index")


def _publish_diagnostics(
    ls: BslLanguageServer, uri: str, path: str, *, expected_generation: int | None = None
) -> None:
    """Push diagnostics (clients without textDocument/diagnostic pull support)."""
    lsp_diags, generation, cache_key, committed = _run_lsp_diagnostics(
        ls, uri, path, expected_generation=expected_generation, schedule_index=False
    )
    if not committed:
        return
    context = ls.workspace_run_context_for_path(path)
    if cache_key is not None and cache_key.revisions != context.revisions:
        return
    try:
        state = ls.workspace_state_for_context(context)
        published = state.run_if_current(
            context,
            lambda: ls.doc_state.publish_if_current(
                uri,
                generation,
                cache_key,
                lambda: ls.text_document_publish_diagnostics(
                    PublishDiagnosticsParams(uri=uri, diagnostics=lsp_diags)
                ),
            ),
        )
    except ValueError:
        return
    if not published or cache_key is None:
        return
    content, current_generation = ls.doc_state.get_doc_snapshot(uri)
    if content is None or current_generation != generation:
        return
    document_context = _get_lsp_document_context(
        ls, uri, content, source_path=path, expected_generation=generation
    )
    if document_context is not None:
        _schedule_snapshot_index(
            ls,
            uri,
            path,
            generation,
            cache_key.content_hash,
            document_context.snapshot,
            workspace_context=context,
        )


def _content_for_lsp_diagnostics(ls: BslLanguageServer, uri: str, path: str) -> str | None:
    """Return current document content for diagnostics cache decisions."""
    content = ls._doc_get(uri)
    if content is not None:
        return content
    try:
        return Path(path).read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return None


def _maybe_start_async_pull_diagnostics(
    ls: BslLanguageServer,
    uri: str,
    path: str,
    *,
    expected_generation: int | None = None,
) -> list[LspDiagnostic] | None:
    """Debounced edits and expensive pull requests share one background analysis."""
    if not (ls.client_pull_diagnostics and ls.client_diagnostic_refresh):
        return None
    content, generation = ls.doc_state.get_doc_snapshot(uri)
    if expected_generation is not None and (generation != expected_generation or content is None):
        return None
    if content is None:
        content = _content_for_lsp_diagnostics(ls, uri, path)
    if content is None:
        return None
    if (
        expected_generation is None
        and len(content.encode("utf-8", errors="ignore")) < _ASYNC_PULL_DIAGNOSTICS_MIN_BYTES
    ):
        return None

    content_hash = hash(content)
    workspace_context = ls.workspace_run_context_for_path(path)
    cache_key = DiagnosticCacheKey(content_hash, workspace_context.revisions)
    cached = ls.doc_state.get_diag_cache(uri)
    if cached is not None and cached[0] == cache_key:
        return cached[1]

    def _run() -> None:
        workspace_context = ls.workspace_run_context_for_path(path)
        cache_key = DiagnosticCacheKey(content_hash, workspace_context.revisions)
        action, run = ls.doc_state.begin_diag_run(uri, cache_key, generation)
        if action != "run" or run is None:
            return
        try:
            diagnostics = _build_lsp_diagnostics_inner(
                ls,
                uri,
                path,
                workspace_context=workspace_context,
                content_override=content,
                expected_generation=generation,
            )
        except CancelledError:
            _finish_lsp_diagnostic_run(ls, uri, run, workspace_context)
            return
        except Exception as exc:
            logger.exception("LSP: async diagnostics failed for %s", path)
            _finish_lsp_diagnostic_run(
                ls,
                uri,
                run,
                workspace_context,
                error=exc,
            )
            return
        committed = _finish_lsp_diagnostic_run(
            ls,
            uri,
            run,
            workspace_context,
            diagnostics=diagnostics,
        )
        if not committed:
            return

        def refresh() -> None:
            try:
                ls.workspace_diagnostic_refresh(None)
            except Exception:
                logger.debug("LSP: workspace/diagnostic/refresh failed", exc_info=True)

        try:
            state = ls.workspace_state_for_context(workspace_context)
            state.run_if_current(
                workspace_context,
                lambda: ls.doc_state.publish_if_current(uri, generation, cache_key, refresh),
            )
        except ValueError:
            return

        context_for_index = _get_lsp_document_context(
            ls,
            uri,
            content,
            source_path=path,
            expected_generation=generation,
        )
        if context_for_index is not None:
            _schedule_snapshot_index(
                ls,
                uri,
                path,
                generation,
                content_hash,
                context_for_index.snapshot,
                workspace_context=workspace_context,
            )

    ls.doc_state.schedule_diagnostics(uri, _run, generation=generation)
    return []


@server.feature(
    TEXT_DOCUMENT_DIAGNOSTIC,
    DiagnosticOptions(inter_file_dependencies=True, workspace_diagnostics=False),
)
def on_document_diagnostic(
    ls: BslLanguageServer, params: DocumentDiagnosticParams
) -> RelatedFullDocumentDiagnosticReport:
    """Pull diagnostics (LSP 3.17). Used by VS Code / Cursor instead of push."""
    if not _diagnostics_enabled():
        return RelatedFullDocumentDiagnosticReport(items=[])
    uri = params.text_document.uri
    path = _uri_to_path(uri)
    async_items = _maybe_start_async_pull_diagnostics(ls, uri, path)
    if async_items is not None:
        return RelatedFullDocumentDiagnosticReport(items=async_items)
    items = _build_lsp_diagnostics(ls, uri, path)
    return RelatedFullDocumentDiagnosticReport(items=items)


# ---------------------------------------------------------------------------
# Go-to-definition
# ---------------------------------------------------------------------------


@server.feature(TEXT_DOCUMENT_DEFINITION)
def on_definition(ls: BslLanguageServer, params: DefinitionParams) -> list[LocationLink] | None:
    """
    Resolve the definition of the symbol at the cursor.

    Returns LocationLink (preferred over Location) so VSCode can:
    - highlight the origin word at the call site (originSelectionRange)
    - show the full function/procedure body in the Peek Definition widget
      (targetRange spans from the keyword line to КонецПроцедуры)
    - highlight only the name in the peek header (targetSelectionRange)

    Peek Definition:  Alt+F12
    Go to Definition: F12  (navigates when one result, shows picker otherwise)
    """
    resolved = _definition_targets(ls, params)
    if not resolved:
        return None
    origin_range, symbols = resolved
    links: list[LocationLink] = []
    for sym in symbols:
        sym_path = sym["file_path"]
        name_line = max(0, sym["line"] - 1)
        name_char = sym["character"]
        name_len = len(sym["name"])

        # targetSelectionRange — just the name (highlighted in peek header)
        target_sel = Range(
            start=Position(line=name_line, character=name_char),
            end=Position(line=name_line, character=name_char + name_len),
        )

        # targetRange — the full body of the procedure/function so the peek
        # widget shows the complete implementation in context.
        end_line = sym.get("end_line")
        end_char = sym.get("end_character", 0)
        if end_line and end_line > sym["line"]:
            target_range = Range(
                start=Position(line=name_line, character=0),
                end=Position(line=max(0, end_line - 1), character=end_char),
            )
        else:
            target_range = target_sel  # fallback: same as name range

        links.append(
            LocationLink(
                target_uri=_path_to_uri(sym_path),
                target_range=target_range,
                target_selection_range=target_sel,
                origin_selection_range=origin_range,
            )
        )
    return links


def _definition_targets(
    ls: BslLanguageServer, params: DefinitionParams | CallHierarchyPrepareParams
) -> tuple[Range, list[dict[str, Any]]] | None:
    """Share the exact same document and index resolution between F12 and hierarchy."""
    uri = params.text_document.uri
    pos = params.position

    content = ls._doc_get(uri, "")
    # Avoid allocating every line in multi-megabyte modules for a single lookup.
    lines = content.split("\n", pos.line + 1)
    word = _word_at_position(content, pos.line, pos.character, lines=lines)
    if not word:
        return None

    path = _uri_to_path(uri)
    try:
        index = ls.symbol_index_for_path(path)
    except ValueError:
        logger.debug("LSP: skipping definition outside workspace: %s", uri)
        return None

    origin_range = _word_range_at_position(content, pos.line, pos.character, lines=lines)
    receiver = None
    module_symbols = None
    document_context = _get_lsp_document_context(
        ls,
        uri,
        content,
        allow_sync_build=_allow_sync_local_scope_parse(content),
        source_path=path,
    )
    if document_context is not None:
        call_fact = _call_fact_at_position(
            _lsp_semantic_facts(ls, path, document_context),
            pos.line,
            pos.character,
            word,
            include_receiver=True,
        )
        if call_fact is not None:
            on_method = call_fact.callee_name.casefold() == word.casefold() and (
                call_fact.span.start_line == pos.line
                and call_fact.span.start_character <= pos.character < call_fact.span.end_character
            )
            module_symbols = _direct_module_call_symbols(ls, index, uri, content, call_fact)
            if on_method:
                receiver = call_fact.receiver
                if not module_symbols and receiver.state != "resolved":
                    return None

    # 1. Check local scope first (parameters, Перем, loop vars, assignments).
    #    Local variables shadow same-named globals — resolve them without index.
    #    EXCEPTION: if the cursor is on a function call (word followed by '('),
    #    skip local variable lookup so `Foo = Foo()` navigates to the function.
    line_text = lines[pos.line]
    _is_call = line_text[origin_range.end.character :].lstrip().startswith("(")
    prefix = line_text[: origin_range.start.character]
    if document_context is None and prefix.rstrip().endswith("."):
        if not _is_call:
            return None
        targets = index.resolve_indexed_call(
            path, pos.line + 1, origin_range.start.character, word, prefix
        )
        return (origin_range, targets) if targets else None
    if not _is_call and not module_symbols:
        try:
            local_vars = _cached_scope_vars(ls, uri, content, pos.line) or []
            for lv in local_vars:
                if lv.name.casefold() == word.casefold():
                    return origin_range, [
                        {
                            "kind": "variable",
                            "name": lv.name,
                            "file_path": path,
                            "line": lv.line,
                            "character": lv.character,
                        }
                    ]
        except Exception:
            pass

    # 2. Workspace symbol index (procedures, functions, exported variables)
    if module_symbols:
        symbols = module_symbols
    elif receiver is not None:
        symbols = _filter_symbols_for_receiver(index.find_symbol(word, limit=-1), receiver)
    else:
        symbols = [
            symbol
            for symbol in _open_document_method_symbols(ls, uri, content)
            if symbol["name"].casefold() == word.casefold()
        ]
        if _is_call and not symbols:
            symbols = CallResolver(index).resolve(path, word, None)
        elif not _is_call:
            indexed = index.find_symbol(word, limit=20)
            if symbols:
                indexed = [s for s in indexed if s["file_path"] != path]
            symbols.extend(indexed)
    if not symbols:
        return None

    return origin_range, symbols


# ---------------------------------------------------------------------------
# Hover
# ---------------------------------------------------------------------------


_API_KIND_RU: dict[str, str] = {
    "class": "класс",
    "enum": "перечисление",
    "global": "глобальный объект",
    "collection": "коллекция",
}


def _hover_markdown(parts: list[str]) -> Hover:
    return Hover(contents=MarkupContent(kind=MarkupKind.Markdown, value="\n\n".join(parts)))


def _workspace_symbol_hover(
    index: SymbolIndex, symbols: list[dict[str, Any]], return_type: str | None = None
) -> Hover:
    sym = symbols[0]
    sig = sym.get("signature") or sym["name"]
    parts: list[str] = [f"```bsl\n{sig}\n```"]
    if return_type:
        parts.append(f"**Возвращает:** `{return_type}`")
    doc = sym.get("doc_comment")
    if doc:
        parts.append(_format_doc_comment(doc))
    if len(symbols) == 1:
        file_name = Path(sym["file_path"]).name
        parts.append(f"*Определено в* `{file_name}`, строка {sym['line']}")
    else:
        locations = "\n".join(
            f"- `{Path(item['file_path']).name}`, строка {item['line']}" for item in symbols
        )
        parts.append(f"*Определено в {len(symbols)} местах:*\n{locations}")
    caller_count = index.find_callers_count(sym["name"])
    if caller_count:
        parts.append(f"*Вызывается в {caller_count} местах*")
    return _hover_markdown(parts)


def _metadata_fact_at_position(facts: Any, line: int, character: int) -> Any | None:
    """Return the narrowest query metadata context containing an LSP position."""
    matches = [
        context
        for context in facts.metadata_contexts
        if context.span.start_line == line == context.span.end_line
        and context.span.start_character <= character <= context.span.end_character
    ]
    if not matches:
        return None
    return min(
        matches,
        key=lambda context: context.span.end_character - context.span.start_character,
    )


def _call_fact_at_position(
    facts: Any,
    line: int,
    character: int,
    callee_name: str,
    *,
    include_receiver: bool = False,
) -> Any | None:
    """Find a qualified call by its callee or, when requested, its simple receiver."""
    name_cf = callee_name.casefold()
    for call in facts.calls:
        if call.receiver is None:
            continue
        span = call.span
        if (
            call.callee_name.casefold() == name_cf
            and span.start_line == line == span.end_line
            and span.start_character <= character < span.end_character
        ):
            return call
        if include_receiver and call.receiver.expression.casefold() == name_cf:
            span = call.receiver.span
            if span.start_line == line == span.end_line and (
                span.start_character <= character < span.end_character
            ):
                return call
    return None


def _direct_module_call_symbols(
    ls: BslLanguageServer, index: SymbolIndex, uri: str, content: str, call: Any
) -> list[dict[str, Any]]:
    """Resolve direct calls to common modules and metadata managers."""
    receiver = call.receiver
    name = receiver.expression
    if name.isidentifier():
        if receiver.state != "unknown" and not (
            receiver.state == "resolved"
            and tuple(candidate.casefold() for candidate in receiver.candidate_types)
            == (name.casefold(),)
        ):
            return []
    elif name.count(".") != 1:
        return []
    symbols = CallResolver(index).resolve(_uri_to_path(uri), call.callee_name, name)
    if symbols and _common_module_shadowed(
        ls, uri, content, receiver.span.start_line, name.partition(".")[0].strip()
    ):
        return []
    return symbols


def _common_module_shadowed(
    ls: BslLanguageServer, uri: str, content: str, line: int, name: str
) -> bool:
    """A variable in the current module takes precedence over a global module name."""
    name_cf = name.casefold()
    locals_at_call = _cached_scope_vars(ls, uri, content, line) or ()
    if any(var.name.casefold() == name_cf for var in locals_at_call):
        return True
    context = _get_lsp_document_context(ls, uri, content, allow_sync_build=False)
    root = context.snapshot.root_node if context is not None else None
    return root is not None and any(
        _ast_node_text(
            spec.child_by_field_name("name") if spec.type == "variable_spec" else spec
        ).casefold()
        == name_cf
        for node in root.named_children
        if node.type in {"var_definition", "var_statement"}
        for spec in node.named_children
        if spec.type in {"variable_spec", "identifier"}
    )


_RECEIVER_MODULE_TARGETS: dict[str, tuple[str, str]] = {
    "СправочникОбъект": ("Catalogs", "ObjectModule.bsl"),
    "СправочникМенеджер": ("Catalogs", "ManagerModule.bsl"),
    "ДокументОбъект": ("Documents", "ObjectModule.bsl"),
    "ДокументМенеджер": ("Documents", "ManagerModule.bsl"),
    "РегистрСведенийНаборЗаписей": ("InformationRegisters", "RecordSetModule.bsl"),
}


def _receiver_target_suffix(receiver: Any) -> str | None:
    """Map one proven metadata receiver identity to its module path suffix."""
    if receiver is None or receiver.state != "resolved" or len(receiver.candidate_types) != 1:
        return None
    identity = receiver.candidate_types[0]
    type_name, separator, object_name = identity.rpartition(".")
    if not separator or not object_name:
        return None
    target = _RECEIVER_MODULE_TARGETS.get(type_name)
    if target is None:
        return None
    folder, module_name = target
    return f"/{folder}/{object_name}/Ext/{module_name}".casefold()


def _filter_symbols_for_receiver(
    symbols: list[dict[str, Any]],
    receiver: Any,
) -> list[dict[str, Any]]:
    """Keep only exported symbols belonging to the proven receiver module."""
    suffix = _receiver_target_suffix(receiver)
    if suffix is None:
        return []
    return [
        symbol
        for symbol in symbols
        if symbol.get("is_export")
        and str(symbol.get("file_path", "")).replace("\\", "/").casefold().endswith(suffix)
    ]


def _query_metadata_fact_before_dot(
    facts: Any,
    line: int,
    dot_character: int,
    prefix_line: str,
) -> Any | None:
    """Resolve direct ``Kind.Object.`` completion from an immutable query fact."""
    matches = []
    for context in facts.metadata_contexts:
        span = context.span
        if span.start_line != line or span.end_line != line or span.end_character > dot_character:
            continue
        between = prefix_line[span.end_character : dot_character]
        if between.strip():
            continue
        matches.append(context)
    if not matches:
        return None
    return max(matches, key=lambda context: context.span.end_character)


def _format_doc_comment(raw: str) -> str:
    """Strip BSL ``// `` line prefixes and render the doc comment as Markdown.

    Input:  '// Описание.\\n//\\n// Параметры:\\n//   А - Тип - Описание'
    Output: 'Описание.\\n\\n**Параметры:**\\n- А - Тип - Описание'
    """
    in_section = False  # True after a section header line (Параметры: etc.)
    lines: list[str] = []
    for line in raw.splitlines():
        stripped = line.strip()
        # Strip the // prefix (and one optional space) to get the text content
        if stripped.startswith("///"):
            text = stripped[3:].lstrip()
        elif stripped.startswith("//"):
            text = stripped[2:].lstrip()  # strip ALL leading spaces after //
        else:
            text = stripped

        # Section headers
        if _re.match(r"^Параметры:\s*$", text, _re.IGNORECASE):
            lines.append("**Параметры:**")
            in_section = True
        elif _re.match(r"^Возвращаемое значение:\s*$", text, _re.IGNORECASE):
            lines.append("**Возвращаемое значение:**")
            in_section = True
        elif text == "":
            in_section = False
            lines.append("")  # blank line
        elif in_section:
            # Parameter / return-value entry — format as Markdown list item
            lines.append(f"- {text}")
        else:
            lines.append(text)

    # Collapse multiple consecutive blank lines into one
    result_lines: list[str] = []
    prev_blank = False
    for line in lines:
        if line == "":
            if not prev_blank:
                result_lines.append("")
            prev_blank = True
        else:
            result_lines.append(line)
            prev_blank = False

    return "\n".join(result_lines).strip()


@server.feature(TEXT_DOCUMENT_HOVER)
def on_hover(ls: BslLanguageServer, params: HoverParams) -> Hover | None:
    """
    Показывает сигнатуру и документацию символа при наведении.

    Порядок поиска:
    1. Символы рабочего пространства (пользовательские процедуры/функции)
    2. Глобальные функции платформы 1С
    3. Типы платформы (по имени типа или по имени метода/свойства)
    """
    uri = params.text_document.uri
    pos = params.position
    content = ls._doc_get(uri, "")
    word = _word_at_position(content, pos.line, pos.character)
    if not word:
        return None

    left_word = _left_word_at_position(content, pos.line, pos.character)
    path = _uri_to_path(uri)
    try:
        index = ls.symbol_index_for_path(path)
    except ValueError:
        logger.debug("LSP: skipping hover outside workspace: %s", uri)
        return None

    def describe_method(symbols: list[dict[str, Any]]) -> Hover:
        result_types = set()
        if len(symbols) == 1 and symbols[0]["kind"] == "function":
            target = symbols[0]
            for source in _completion_metadata_sources(index, path) or [index]:
                lookup = _workspace_type_lookup(ls, source)
                if (
                    target["file_path"] == path
                    and document_context
                    and document_context.type_engine
                ):
                    kind, names = document_context.type_engine.function_return(
                        target["name"], lookup
                    )
                elif lookup.function:
                    kind, names = lookup.function(target["file_path"], None, target["name"])
                else:
                    continue
                if kind and names:
                    result_types.update(f"{kind}.{obj}" for obj in names)
                elif kind:
                    result_types.add(kind)
        return _workspace_symbol_hover(index, symbols, " | ".join(sorted(result_types)))

    receiver_call = None
    document_context = _get_lsp_document_context(
        ls,
        uri,
        content,
        allow_sync_build=_allow_sync_local_scope_parse(content),
        source_path=path,
    )
    if document_context is not None:
        semantic_facts = _lsp_semantic_facts(ls, path, document_context)
        metadata_context = _metadata_fact_at_position(
            semantic_facts,
            pos.line,
            pos.character,
        )
        if metadata_context is not None and metadata_context.catalog_available:
            identity = (
                f"{metadata_context.collection}.{metadata_context.name}"
                if metadata_context.collection
                else metadata_context.name
            )
            if metadata_context.state == "resolved":
                return _hover_markdown(
                    [
                        f"**{identity}** *(источник метаданных запроса)*",
                        f"Разрешено как `{metadata_context.candidate_names[0]}`.",
                    ]
                )
            if metadata_context.state == "ambiguous":
                candidates = ", ".join(
                    f"`{candidate}`" for candidate in metadata_context.candidate_names
                )
                return _hover_markdown(
                    [
                        f"**{identity}** *(неоднозначный источник метаданных)*",
                        f"Кандидаты: {candidates}.",
                    ]
                )
            return _hover_markdown(
                [
                    f"**{identity}** *(неизвестный источник метаданных)*",
                    "Объект не найден в активном индексе конфигурации.",
                ]
            )
        receiver_call = _call_fact_at_position(
            semantic_facts,
            pos.line,
            pos.character,
            word,
        )
        if receiver_call is not None:
            module_symbols = _direct_module_call_symbols(ls, index, uri, content, receiver_call)
            if module_symbols:
                return describe_method(module_symbols)
            if receiver_call.receiver.state == "ambiguous":
                candidates = ", ".join(
                    f"`{candidate}`" for candidate in receiver_call.receiver.candidate_types
                )
                return _hover_markdown(
                    [
                        f"**{word}** *(неоднозначный receiver)*",
                        f"Кандидаты: {candidates}.",
                    ]
                )
            if receiver_call.receiver.state == "unknown":
                return None

    # Detect `Новый TypeName` context: check word immediately before cursor on same line.
    lines = content.splitlines()
    _cur_line = lines[pos.line] if pos.line < len(lines) else ""
    _before_word = _cur_line[: pos.character - len(word)].rstrip()
    _after_new = (
        _re.search(r"(?:Новый|New)\s*$", _before_word, _re.IGNORECASE | _re.UNICODE) is not None
    )

    # 0. Local variable scope (parameters, Перем, loop vars, assignments).
    #    Check before workspace index — locals shadow global names.
    #    Skip when cursor is on the right side of a dot (member access)
    #    and skip when we are in `Новый TypeName` context.
    if not left_word and not _after_new:
        try:
            _engine = _cached_type_engine(ls, uri, content)
            _local_vars = _cached_scope_vars(ls, uri, content, pos.line) or []
            for _lv in _local_vars:
                if _lv.name.casefold() == word.casefold():
                    _kind_map = {
                        "parameter": "параметр",
                        "val_parameter": "параметр (Знач)",
                        "var_decl": "локальная переменная",
                        "loop_var": "переменная цикла",
                        "assignment": "локальная переменная",
                    }
                    _lv_kind = _kind_map.get(_lv.kind, "переменная")
                    _parts: list[str] = [f"```bsl\n{_lv.name}\n```"]
                    _parts.append(f"*{_lv_kind}*, объявлена на строке {_lv.line}")
                    _type = _lv.type_hint
                    if _engine is not None:
                        sources = _completion_metadata_sources(index, path) or [index]
                        types = {
                            _engine.variable_type(
                                word,
                                pos.line,
                                len(_cur_line[: pos.character].encode("utf-8")),
                                _workspace_type_lookup(ls, source),
                            )
                            for source in sources
                        }
                        _type = " | ".join(sorted(t for t in types if t))
                    if _type:
                        _parts.append(f"**Тип:** `{_type}`")
                    return _hover_markdown(_parts)
        except Exception:
            pass

    if not left_word and not _after_new and document_context is not None:
        local_methods = _document_method_symbols(semantic_facts, path, name=word)
        if local_methods:
            return describe_method(local_methods)

    # 1. Символы рабочего пространства
    # Skip workspace/global lookup when:
    #   - cursor is on a member (Obj.Word) — FTS irrelevant for dot-access
    #   - cursor is in `Новый TypeName` context — always a platform type
    #   - word is a known platform TYPE name — type info takes priority
    _is_platform_type = ls.platform_api.find_type(word) is not None
    symbols = (
        index.find_symbol(word, limit=5)
        if not left_word and not _after_new and not _is_platform_type
        else []
    )
    if symbols:
        return describe_method(symbols)

    # 2. Глобальная функция платформы 1С (не применимо к вызовам через точку)
    global_fn = ls.platform_api.find_global(word) if not left_word else None
    if global_fn:
        parts = [f"```bsl\n{global_fn.signature or global_fn.name}\n```"]
        if global_fn.description:
            parts.append(global_fn.description)
        if global_fn.returns:
            parts.append(f"**Возвращает:** `{global_fn.returns}`")
        parts.append("*Встроенная функция платформы 1С*")
        return _hover_markdown(parts)

    # 3. Тип платформы (по имени типа)
    api_type = ls.platform_api.find_type(word)
    if api_type:
        kind_ru = _API_KIND_RU.get(api_type.kind, api_type.kind)
        parts = [f"**{api_type.name}** *({kind_ru} платформы 1С)*"]
        if api_type.description:
            parts.append(api_type.description)
        # Show constructor signatures when in `Новый TypeName` context or hovering the type name
        if api_type.constructors:
            ctors = "\n".join(f"```bsl\n{c}\n```" for c in api_type.constructors)
            parts.append(f"**Конструкторы:**\n{ctors}")
        if api_type.methods:
            method_names = ", ".join(m.name for m in api_type.methods[:8])
            suffix = f"... (+{len(api_type.methods) - 8})" if len(api_type.methods) > 8 else ""
            parts.append(f"*Методы:* {method_names}{suffix}")
        if api_type.properties:
            prop_names = ", ".join(p.name for p in api_type.properties[:4])
            suffix = "..." if len(api_type.properties) > 4 else ""
            parts.append(f"*Свойства:* {prop_names}{suffix}")
        return _hover_markdown(parts)

    # 4. Метод/свойство типа платформы (через точку или по имени)
    #    Сначала уточняем тип по левому слову (если есть точка)
    type_methods = []
    if receiver_call is not None or left_word:
        parent_type_name = left_word
        if receiver_call is not None and receiver_call.receiver.state == "resolved":
            identity = receiver_call.receiver.candidate_types[0]
            inferred_type, separator, _object_name = identity.rpartition(".")
            parent_type_name = inferred_type if separator else identity
        parent_type = ls.platform_api.find_type(parent_type_name)
        if parent_type:
            # Ищем конкретный метод в конкретном типе
            word_lo = word.lower()
            for m in parent_type.methods:
                if m.name.lower() == word_lo or (m.name_en and m.name_en.lower() == word_lo):
                    type_methods = [(parent_type, m)]
                    break
            if not type_methods:
                for p in parent_type.properties:
                    if p.name.lower() == word_lo or (p.name_en and p.name_en.lower() == word_lo):
                        parts = [f"**{p.name}** *(свойство {parent_type.name})*"]
                        if p.description:
                            parts.append(p.description)
                        if p.read_only:
                            parts.append("*Только для чтения*")
                        return _hover_markdown(parts)

    if not type_methods and receiver_call is None and not left_word:
        type_methods = ls.platform_api.find_type_method(word)

    if type_methods:
        # Берём первый результат для сигнатуры/описания
        first_type, first_method = type_methods[0]
        sig = first_method.signature or f"{first_method.name}()"
        parts = [f"```bsl\n{sig}\n```"]
        if first_method.description:
            parts.append(first_method.description)
        if first_method.returns:
            parts.append(f"**Возвращает:** `{first_method.returns}`")
        if len(type_methods) == 1:
            parts.append(f"*Метод типа* **{first_type.name}**")
        else:
            type_names = ", ".join(f"**{t.name}**" for t, _ in type_methods)
            parts.append(f"*Метод типов:* {type_names}")
        parts.append("*Встроенный метод платформы 1С*")
        return _hover_markdown(parts)

    # 4b. Exported workspace functions may also be called as object members.
    # Platform methods stay authoritative because their lookup runs first.
    if receiver_call is not None:
        member_symbols = _filter_symbols_for_receiver(
            index.find_symbol(word, limit=20),
            receiver_call.receiver,
        )
        if member_symbols:
            return describe_method(member_symbols)

    # 5. Метаданные конфигурации 1С
    if index.has_metadata():
        # 5a0. Root property Метаданные
        if not left_word and word.casefold() == METADATA_ROOT_NAME_CF:
            return _hover_markdown(
                [
                    f"**{METADATA_ROOT_NAME}** *(глобальное свойство)*",
                    "Доступ к метаданным текущей конфигурации: коллекции объектов "
                    "(`Справочники`, `Документы`, `РегистрыСведений`, …).",
                ]
            )
        # 5a0b. Named collection (Справочники, Документы, …)
        if not left_word and word in ALL_COLLECTION_NAMES_RU:
            return _hover_markdown(
                [
                    f"**{word}** *(коллекция метаданных)*",
                    f"Соответствует `Метаданные.{word}` — перечисление объектов этой коллекции.",
                ]
            )
        # 5a. Hovering over a metadata object name (e.g. 'Контрагенты')
        if not left_word:
            meta_obj = index.find_meta_object(word)
            if meta_obj:
                kind_str = meta_obj.get("kind", "")
                synonym = meta_obj.get("synonym_ru", "")
                collection = meta_obj.get("collection", "")
                parts = [f"**{meta_obj['name']}** *({kind_str})*"]
                if synonym and synonym != meta_obj["name"]:
                    parts.append(f"*Синоним:* {synonym}")
                if collection:
                    parts.append(f"*Коллекция:* `{collection}`")
                parts.append("*Объект метаданных конфигурации*")
                return _hover_markdown(parts)

        # 5b. Hovering over a metadata member (e.g. 'Контрагенты.НаименованиеПолное')
        if left_word:
            meta_obj_name = _metadata_object_name_from_chain(index, _before_word) or left_word
            members = index.get_meta_members(meta_obj_name, word)
            word_lo = word.casefold()
            for m in members:
                if m["name"].casefold() == word_lo:
                    kind_str = m["kind"]
                    kind_ru = {
                        "attribute": "Реквизит",
                        "tabular_section": "Табличная часть",
                        "ts_attribute": "Реквизит ТЧ",
                        "form_attribute": "Реквизит формы",
                        "form_command": "Команда формы",
                    }.get(kind_str, kind_str)
                    parts = [f"**{m['name']}** *({kind_ru} {m['object_kind']}.{m['object_name']})*"]
                    if m.get("type_info"):
                        parts.append(f"*Тип:* `{m['type_info']}`")
                    if m.get("synonym_ru") and m["synonym_ru"] != m["name"]:
                        parts.append(f"*Синоним:* {m['synonym_ru']}")
                    return _hover_markdown(parts)

    return None


# ---------------------------------------------------------------------------
# Document symbols
# ---------------------------------------------------------------------------


@server.feature(TEXT_DOCUMENT_DOCUMENT_SYMBOL)
def on_document_symbol(ls: BslLanguageServer, params: DocumentSymbolParams) -> list[DocumentSymbol]:
    """Return all symbols defined in the current file."""
    path = _uri_to_path(params.text_document.uri)
    content = ls._doc_get(params.text_document.uri)
    if content is not None:
        symbols = _open_document_symbols(ls, params.text_document.uri, path, content)
        if symbols is not None:
            return symbols

    rows = ls.symbol_index_for_path(path).get_file_symbols(path)
    return [_document_symbol_from_row(row) for row in rows]


def _open_document_symbols(
    ls: BslLanguageServer,
    uri: str,
    path: str,
    content: str,
) -> list[DocumentSymbol] | None:
    """Return symbols for the current in-memory document version.

    VS Code asks ``textDocument/documentSymbol`` for Outline, breadcrumbs, and
    "Go to Symbol in Editor".  Those views must reflect unsaved edits, so the
    open document is authoritative; the SQLite index is only a fallback for
    unopened files or a still-warming large-document cache.
    """
    context = _get_lsp_document_context(
        ls,
        uri,
        content,
        allow_sync_build=_allow_sync_local_scope_parse(content),
        source_path=path,
    )
    if context is None:
        return None
    return [
        _document_symbol_from_row(symbol)
        for symbol in _lsp_semantic_facts(ls, path, context).symbols
    ]


def _document_symbol_from_row(row: Any) -> DocumentSymbol:
    """Convert an indexed row or Symbol dataclass to an LSP DocumentSymbol."""
    get = (
        row.get if isinstance(row, dict) else lambda name, default=None: getattr(row, name, default)
    )
    line = max(0, int(get("line", 1)) - 1)
    end_line = max(line, int(get("end_line", line + 1)) - 1)
    character = int(get("character", 0))
    end_character = int(get("end_character", character + len(str(get("name", "")))))
    sym_range = Range(
        start=Position(line=line, character=character),
        end=Position(line=end_line, character=end_character),
    )
    return DocumentSymbol(
        name=str(get("name", "")),
        kind=_KIND_MAP.get(str(get("kind", "")), SymbolKind.Function),
        range=sym_range,
        selection_range=sym_range,
        detail=str(get("signature", "") or ""),
    )


# ---------------------------------------------------------------------------
# Workspace symbol search
# ---------------------------------------------------------------------------


@server.feature(WORKSPACE_SYMBOL)
def on_workspace_symbol(
    ls: BslLanguageServer, params: WorkspaceSymbolParams
) -> list[SymbolInformation]:
    """Search symbols across the whole workspace."""
    query = params.query.strip()
    if not query:
        return []

    rows_with_root: list[tuple[str, dict[str, Any]]] = []
    for entry in ls.workspace_entries():
        rows_with_root.extend(
            (entry.workspace_id.root, row)
            for row in entry.state.snapshot().symbol_index.find_symbol(
                query,
                limit=30,
                fuzzy=True,
            )
        )
    rows_with_root.sort(
        key=lambda item: (
            item[1]["name"].casefold(),
            str(item[1]["file_path"]).casefold(),
            int(item[1]["line"]),
            int(item[1]["character"]),
            item[0],
        )
    )
    rows = [row for _root, row in rows_with_root[:30]]

    result: list[SymbolInformation] = []
    for row in rows:
        line = max(0, row["line"] - 1)
        result.append(
            SymbolInformation(
                name=row["name"],
                kind=_KIND_MAP.get(row["kind"], SymbolKind.Function),
                location=Location(
                    uri=_path_to_uri(row["file_path"]),
                    range=Range(
                        start=Position(line=line, character=row["character"]),
                        end=Position(line=line, character=row["character"] + len(row["name"])),
                    ),
                ),
                container_name=row.get("container") or "",
            )
        )
    return result


# ---------------------------------------------------------------------------
# Find all references
# ---------------------------------------------------------------------------


@server.feature(TEXT_DOCUMENT_REFERENCES)
def on_references(ls: BslLanguageServer, params: ReferenceParams) -> list[Location] | None:
    """
    Return all locations where the symbol under the cursor is called/referenced.

    Uses the call-graph index to find every call site of the function/procedure.
    Also includes the definition itself if ``includeDeclaration`` is True.
    """
    uri = params.text_document.uri
    pos = params.position
    content = ls._doc_get(uri, "")
    path = _uri_to_path(uri)
    index = ls.symbol_index_for_path(path)
    document_context = _get_lsp_document_context(
        ls, uri, content, allow_sync_build=False, source_path=path
    )
    lines = (
        document_context.snapshot.lines if document_context is not None else content.splitlines()
    )
    word = _word_at_position(content, pos.line, pos.character, lines=lines)
    if not word:
        return None
    receiver = None
    if document_context is None:
        document_context = _get_lsp_document_context(
            ls,
            uri,
            content,
            allow_sync_build=_allow_sync_local_scope_parse(content),
            source_path=path,
        )
    facts = None
    if document_context is not None:
        facts = _lsp_semantic_facts(ls, path, document_context)
        call_fact = _call_fact_at_position(facts, pos.line, pos.character, word)
        if call_fact is not None and call_fact.receiver.state != "resolved":
            return None
        receiver = call_fact.receiver if call_fact is not None else None

    locations: list[Location] = []

    # Include declaration if requested
    if params.context and params.context.include_declaration:
        defs = [
            symbol
            for symbol in _document_method_symbols(facts, path)
            if symbol["name"].casefold() == word.casefold()
        ]
        if not defs:
            defs = index.find_symbol(word, limit=5)
        if receiver is not None:
            defs = _filter_symbols_for_receiver(defs, receiver)
        for sym in defs:
            line = max(0, sym["line"] - 1)
            locations.append(
                Location(
                    uri=_path_to_uri(sym["file_path"]),
                    range=Range(
                        start=Position(line=line, character=sym["character"]),
                        end=Position(line=line, character=sym["character"] + len(sym["name"])),
                    ),
                )
            )

    # All call sites
    if receiver is not None:
        locations.append(
            Location(
                uri=uri,
                range=_word_range_at_position(content, pos.line, pos.character, lines=lines),
            )
        )
    else:
        callers = index.find_callers(word, limit=200)
        caller_uris: dict[str, str] = {}
        for c in callers:
            caller_path = c["caller_file"]
            caller_uri = caller_uris.get(caller_path)
            if caller_uri is None:
                caller_uris[caller_path] = caller_uri = _path_to_uri(caller_path)
            line = max(0, c["caller_line"] - 1)
            ch = _call_char_from_row(c)
            locations.append(
                Location(
                    uri=caller_uri,
                    range=Range(
                        start=Position(line=line, character=ch),
                        end=Position(line=line, character=ch + len(word)),
                    ),
                )
            )

    return locations if locations else None


# ---------------------------------------------------------------------------
# Rename
# ---------------------------------------------------------------------------


def _open_document_method_symbols(
    ls: BslLanguageServer,
    uri: str,
    content: str,
) -> list[dict[str, Any]]:
    path = _uri_to_path(uri)
    context = _get_lsp_document_context(
        ls,
        uri,
        content,
        allow_sync_build=_allow_sync_local_scope_parse(content),
        source_path=path,
    )
    facts = _lsp_semantic_facts(ls, path, context) if context is not None else None
    return _document_method_symbols(facts, path)


def _document_method_symbols(
    facts: Any, path: str, *, name: str | None = None
) -> list[dict[str, Any]]:
    if facts is None:
        return []
    return [
        {
            "name": symbol.name,
            "kind": symbol.kind,
            "file_path": path,
            "line": symbol.line,
            "character": symbol.character,
            "end_line": symbol.end_line,
            "end_character": symbol.end_character,
            "signature": symbol.signature,
            "doc_comment": symbol.doc_comment,
        }
        for symbol in facts.symbols
        if symbol.kind in ("procedure", "function")
        and (name is None or symbol.name.casefold() == name.casefold())
    ]


@server.feature(TEXT_DOCUMENT_PREPARE_RENAME)
def on_prepare_rename(ls: BslLanguageServer, params: PrepareRenameParams) -> Range | None:
    """Check whether the symbol under the cursor can be renamed."""
    uri = params.text_document.uri
    pos = params.position
    content = ls._doc_get(uri, "")
    index = ls.symbol_index_for_path(_uri_to_path(uri))
    word = _word_at_position(content, pos.line, pos.character)
    if not _is_bsl_identifier(word):
        return None

    open_symbols = _open_document_method_symbols(ls, uri, content) if content else []
    symbols = [s for s in open_symbols if s["name"].casefold() == word.casefold()]
    if not symbols:
        symbols = [
            s
            for s in index.find_symbol(word, limit=1)
            if s.get("kind") in ("procedure", "function")
        ]
    if not symbols:
        return None

    return _word_range_at_position(content, pos.line, pos.character)


@server.feature(TEXT_DOCUMENT_RENAME)
def on_rename(ls: BslLanguageServer, params: RenameParams) -> WorkspaceEdit | None:
    """Return the shared exact-span rename plan as an LSP workspace edit."""
    uri = params.text_document.uri
    pos = params.position
    new_name = params.new_name
    content = ls._doc_get(uri, "")
    index = ls.symbol_index_for_path(_uri_to_path(uri))
    word = _word_at_position(content, pos.line, pos.character)
    if not _is_bsl_identifier(word) or not _is_bsl_identifier(new_name):
        return None

    overrides = {_uri_to_path(open_uri): text for open_uri, text in ls._docs.items()}
    try:
        plan = build_rename_plan(
            index,
            word,
            new_name,
            content_overrides=overrides,
        )
    except RenameRefused:
        return None

    if not plan.files:
        return None

    changes: dict[str, list[TextEdit]] = {}
    for file_plan in plan.files:
        changes[_path_to_uri(file_plan.file_path)] = [
            TextEdit(
                range=Range(
                    start=Position(
                        line=edit.start_line,
                        character=edit.start_character,
                    ),
                    end=Position(
                        line=edit.end_line,
                        character=edit.end_character,
                    ),
                ),
                new_text=edit.new_text,
            )
            for edit in file_plan.edits
        ]
    return WorkspaceEdit(changes=changes)


# ---------------------------------------------------------------------------
# Call Hierarchy
# ---------------------------------------------------------------------------


def _sym_to_call_hierarchy_item(sym: dict, ls: BslLanguageServer) -> CallHierarchyItem:
    """Convert a symbol dict from the index into a CallHierarchyItem."""
    line = max(0, sym["line"] - 1)
    end_line = max(line, sym.get("end_line", sym["line"]) - 1)
    r = Range(
        start=Position(line=line, character=sym["character"]),
        end=Position(line=end_line, character=sym.get("end_character", 0)),
    )
    return CallHierarchyItem(
        name=sym["name"],
        kind=_KIND_MAP.get(sym["kind"], SymbolKind.Function),
        uri=_path_to_uri(sym["file_path"]),
        range=r,
        selection_range=Range(
            start=r.start, end=Position(line=line, character=sym["character"] + len(sym["name"]))
        ),
        detail=sym.get("signature") or "",
    )


def _call_char_from_row(call_row: dict[str, Any]) -> int:
    """Return best-effort call-site column from index row."""
    char = int(call_row.get("caller_character", 0) or 0)
    return char if char >= 0 else 0


@server.feature(TEXT_DOCUMENT_PREPARE_CALL_HIERARCHY)
def on_prepare_call_hierarchy(
    ls: BslLanguageServer, params: CallHierarchyPrepareParams
) -> list[CallHierarchyItem] | None:
    """Prepare call hierarchy for the symbol under the cursor."""
    resolved = _definition_targets(ls, params)
    if not resolved:
        return None
    return [
        _sym_to_call_hierarchy_item(sym, ls)
        for sym in resolved[1]
        if sym["kind"] in ("procedure", "function")
    ] or None


@server.feature(CALL_HIERARCHY_INCOMING_CALLS)
def on_call_hierarchy_incoming(
    ls: BslLanguageServer, params: CallHierarchyIncomingCallsParams
) -> list[CallHierarchyIncomingCall] | None:
    """Return all callers of the given symbol (incoming calls)."""
    item_name = params.item.name
    target = _uri_to_path(params.item.uri)
    index = ls.symbol_index_for_path(target)
    callers = index.find_callers(item_name, limit=None, target_file=target)
    groups: dict[tuple[str, str | None], CallHierarchyIncomingCall] = {}
    for c in callers:
        caller_line = max(0, c["caller_line"] - 1)
        caller_char = _call_char_from_row(c)
        call_range = Range(
            start=Position(line=caller_line, character=caller_char),
            end=Position(line=caller_line, character=caller_char + len(item_name)),
        )
        key = (c["caller_file"], c["caller_name"])
        if key in groups:
            groups[key].from_ranges.append(call_range)
            continue
        if c["definition_line"] is not None:
            from_item = _sym_to_call_hierarchy_item(
                {
                    "name": c["caller_name"],
                    "file_path": c["caller_file"],
                    "kind": c["definition_kind"],
                    "line": c["definition_line"],
                    "character": c["definition_character"],
                    "end_line": c["definition_end_line"],
                    "end_character": c["definition_end_character"],
                    "signature": c["caller_signature"],
                },
                ls,
            )
        else:
            # Caller not in symbol index — build a stub item
            from_item = CallHierarchyItem(
                name=c["caller_name"] or "<unknown>",
                kind=SymbolKind.Function,
                uri=_path_to_uri(c["caller_file"]),
                range=call_range,
                selection_range=call_range,
            )
        groups[key] = CallHierarchyIncomingCall(from_=from_item, from_ranges=[call_range])
    return list(groups.values()) or None


@server.feature(CALL_HIERARCHY_OUTGOING_CALLS)
def on_call_hierarchy_outgoing(
    ls: BslLanguageServer, params: CallHierarchyOutgoingCallsParams
) -> list[CallHierarchyOutgoingCall] | None:
    """Return all callees of the given symbol (outgoing calls)."""
    caller_uri = params.item.uri
    caller_file = _uri_to_path(caller_uri)
    caller_name = params.item.name
    index = ls.symbol_index_for_path(caller_file)

    callees = index.find_callees(caller_file, caller_name=caller_name)
    if not callees:
        return None

    groups: dict[tuple[str, int], CallHierarchyOutgoingCall] = {}
    for c in callees:
        call_line = max(0, c["caller_line"] - 1)
        call_char = _call_char_from_row(c)
        call_range = Range(
            start=Position(line=call_line, character=call_char),
            end=Position(line=call_line, character=call_char + len(c["callee_name"])),
        )
        definition = c["definition"]
        if definition is None:
            continue
        key = (definition["file_path"], definition["line"])
        if key in groups:
            groups[key].from_ranges.append(call_range)
        else:
            groups[key] = CallHierarchyOutgoingCall(
                to=_sym_to_call_hierarchy_item(definition, ls), from_ranges=[call_range]
            )
    return list(groups.values()) or None


# ---------------------------------------------------------------------------
# Completion
# ---------------------------------------------------------------------------

# Map platform kind strings → LSP CompletionItemKind
_COMPLETION_KIND_MAP = {
    "function": CompletionItemKind.Function,
    "method": CompletionItemKind.Method,
    "property": CompletionItemKind.Property,
    "class": CompletionItemKind.Class,
    "enum": CompletionItemKind.Enum,
    "procedure": CompletionItemKind.Function,
    "variable": CompletionItemKind.Variable,
}


@server.feature(
    TEXT_DOCUMENT_COMPLETION,
    CompletionOptions(
        trigger_characters=["."],
        completion_item=ServerCompletionItemOptions(label_details_support=True),
    ),
)
def on_completion(ls: BslLanguageServer, params: CompletionParams) -> CompletionList | None:
    uri = params.text_document.uri
    path = _uri_to_path(uri)
    index = ls.symbol_index_for_path(path)
    content = ls._doc_get(uri, "")
    document_context = _get_lsp_document_context(ls, uri, content, allow_sync_build=False)
    lines = document_context.snapshot.lines if document_context else content.splitlines()
    if params.position.line >= len(lines):
        return None
    prefix_line = (
        lines[params.position.line]
        .encode("utf-16-le")[: params.position.character * 2]
        .decode("utf-16-le", errors="ignore")
    )
    sources = _completion_metadata_sources(index, path) if "." in prefix_line else []
    if not sources:
        return _complete_in_configuration(
            ls, params, index, index, content, prefix_line, document_context
        )
    matches: list[CompletionItem] = []
    seen: set[tuple[str, str | None, str]] = set()
    for group, source in enumerate(sources):
        result = _complete_in_configuration(
            ls, params, index, source, content, prefix_line, document_context
        )
        for item in result.items:
            description = item.label_details.description if item.label_details else None
            key = (item.label, item.detail, description or "")
            if key in seen:
                continue
            seen.add(key)
            if description is not None and len(sources) > 1:
                item.sort_text = f"{group:03d}:{item.sort_text or item.label.casefold()}"
            matches.append(item)
    return CompletionList(is_incomplete=False, items=matches)


@dataclass(frozen=True)
class _CompletionMetadata:
    """One base candidate, optionally overlaid with the active extension."""

    index: SymbolIndex
    roots: tuple[tuple[str, str, float], ...]

    def has_metadata(self) -> bool:
        return bool(self.roots)

    def get_meta_members(
        self,
        name: str,
        prefix: str = "",
        *,
        object_kind: str | None = None,
    ) -> list[dict[str, Any]]:
        return self._overlay(
            (
                self.index.get_meta_members(name, prefix, object_kind=object_kind, config_root=root)
                for root, _, _ in self.roots
            ),
        )

    def find_meta_objects_by_collection(
        self, collection: str, prefix: str = ""
    ) -> list[dict[str, Any]]:
        return self._overlay(
            (
                self.index.find_meta_objects_by_collection(collection, prefix, config_root=root)
                for root, _, _ in self.roots
            ),
        )

    def find_meta_object_candidates(
        self,
        name: str,
        *,
        object_kind: str | None = None,
    ) -> list[dict[str, Any]]:
        return self._overlay(
            (
                self.index.find_meta_object_candidates(
                    name, object_kind=object_kind, config_root=root
                )
                for root, _, _ in self.roots
            ),
        )

    def find_meta_object(self, name: str) -> dict[str, Any] | None:
        return next(iter(self.find_meta_object_candidates(name)), None)

    def _overlay(self, rows: Iterable[list[dict[str, Any]]]) -> list[dict[str, Any]]:
        merged: dict[tuple[str, str], dict[str, Any]] = {}
        for (_, name, _), partition in zip(self.roots, rows, strict=True):
            for row in partition:
                key = (row["name"].casefold(), row["kind"])
                previous = merged.get(key)
                if previous is not None and (previous.get("type_info") or not row.get("type_info")):
                    continue
                merged[key] = {**row, "configuration_name": name}
        return list(merged.values())


def _completion_metadata_sources(index: SymbolIndex, path: str) -> list[_CompletionMetadata]:
    roots = index.metadata_roots()
    if not roots:
        return []
    path = Path(path).resolve()
    owners = [row for row in roots if path.is_relative_to(Path(row["config_root"]))]
    bases = [row for row in roots if not row["is_extension"]]
    same_names = Counter(row["name"] for row in roots)

    def info(row: dict[str, Any]) -> tuple[str, str, float]:
        root = row["config_root"]
        name = row["name"] or Path(root).name
        if same_names[row["name"]] > 1:
            name = f"{name} ({root})"
        return root, name, row["indexed_at"]

    if not owners:
        return [_CompletionMetadata(index, (info(row),)) for row in bases or roots]
    owner = max(owners, key=lambda row: len(Path(row["config_root"]).parts))
    owned = info(owner)
    if owner["is_extension"]:
        compatible = index.metadata_base_roots(owner["config_root"])
        choices = [
            _CompletionMetadata(index, (owned, info(row)))
            for row in bases
            if row["config_root"] in compatible
        ]
        if choices:
            return choices
    return [_CompletionMetadata(index, (owned,))]


def _common_module_exports(
    index: SymbolIndex,
    path: str,
    name: str,
    prefix: str,
    *,
    metadata: SymbolIndex | _CompletionMetadata | None = None,
) -> list[dict[str, Any]]:
    """Keep qualified module exports within the active configuration or its bases."""
    symbols = index.get_module_exports(name, member_prefix=prefix)
    if not symbols:
        return []
    sources = (
        [metadata]
        if isinstance(metadata, _CompletionMetadata)
        else (_completion_metadata_sources(index, path))
    )
    roots = {Path(root) for source in sources for root, _, _ in source.roots}
    if not roots:
        owner = next(
            (parent for parent in Path(path).parents if (parent / "Configuration.xml").is_file()),
            None,
        )
        if owner is None:
            return symbols
        roots.add(owner)
    suffix = f"/commonmodules/{name.casefold()}/ext/module.bsl"
    return [
        symbol
        for symbol in symbols
        if (
            Path(symbol["file_path"]).parents[3] in roots
            if str(symbol["file_path"]).replace("\\", "/").casefold().endswith(suffix)
            else Path(symbol["file_path"]).parent in roots
        )
    ]


def _complete_in_configuration(
    ls: BslLanguageServer,
    params: CompletionParams,
    index: SymbolIndex,
    metadata: SymbolIndex | _CompletionMetadata,
    content: str,
    prefix_line: str,
    document_context: _LspDocumentContext | None,
) -> CompletionList:
    """
    Provide completion suggestions at the cursor position.

    Strategy:
    1. If the cursor follows a ``.`` (member access), resolve the preceding
       identifier as a type name and offer its methods/properties.
    2. Otherwise offer global platform functions + workspace-level symbols
       filtered by the current word prefix.
    """
    uri = params.text_document.uri
    path = _uri_to_path(uri)
    pos = params.position
    items: list[CompletionItem] = []

    # ---- member access: Obj.Prefix ----------------------------------------
    dot_idx = prefix_line.rfind(".")
    if dot_idx != -1:
        # Extract the identifier before the dot
        before_dot = prefix_line[:dot_idx]
        obj_name = _last_identifier(before_dot)
        member_prefix = prefix_line[dot_idx + 1 :]

        typed_items = _typed_member_completions(
            ls, metadata, uri, content, pos.line, before_dot, member_prefix, document_context
        )
        if typed_items is not None:
            return CompletionList(is_incomplete=False, items=typed_items)

        # Try to resolve obj_name as a known type (direct type name reference)
        type_completions = ls.platform_api.get_method_completions(obj_name)
        _snippet_kinds = {"function", "procedure", "method"}
        for c in type_completions:
            label = c["label"]
            if member_prefix and not label.lower().startswith(member_prefix.lower()):
                continue
            kind_str = c.get("kind", "")
            if kind_str in _snippet_kinds:
                insert, fmt = _make_snippet(label, c.get("signature"))
            else:
                insert, fmt = label, InsertTextFormat.PlainText
            items.append(
                CompletionItem(
                    label=label,
                    kind=_COMPLETION_KIND_MAP.get(kind_str, CompletionItemKind.Method),
                    detail=c.get("signature", ""),
                    documentation=c.get("description", ""),
                    insert_text=insert,
                    insert_text_format=fmt,
                )
            )

        # ---- common module dot-completion: ОбщийМодуль. → exported symbols --
        simple_receiver = obj_name.isidentifier() and not before_dot.rstrip()[
            : -len(obj_name)
        ].rstrip().endswith(".")
        if not items and simple_receiver:
            module_exports = _common_module_exports(
                index, path, obj_name, member_prefix, metadata=metadata
            )
            if module_exports and _common_module_shadowed(ls, uri, content, pos.line, obj_name):
                module_exports = []
            for sym in module_exports:
                label = sym["name"]
                kind_str = sym.get("kind", "")
                if kind_str in _snippet_kinds:
                    insert, fmt = _make_snippet(label, sym.get("signature"))
                else:
                    insert, fmt = label, InsertTextFormat.PlainText
                items.append(
                    CompletionItem(
                        label=label,
                        kind=_COMPLETION_KIND_MAP.get(kind_str, CompletionItemKind.Function),
                        detail=sym.get("signature") or "",
                        documentation=sym.get("doc_comment") or "",
                        insert_text=insert,
                        insert_text_format=fmt,
                    )
                )

        # ---- type inference: Зап = Новый Запрос() → Зап. → методы Запрос ---
        if not items:
            try:
                _inf_engine = _cached_type_engine(ls, uri, content)
                inferred = (
                    _inf_engine.scope_at_line(pos.line).get(obj_name)
                    if _inf_engine is not None
                    else None
                )
            except Exception:
                inferred = None
            if inferred:
                for c in ls.platform_api.get_method_completions(inferred):
                    label = c["label"]
                    if member_prefix and not label.lower().startswith(member_prefix.lower()):
                        continue
                    kind_str = c.get("kind", "")
                    if kind_str in _snippet_kinds:
                        insert, fmt = _make_snippet(label, c.get("signature"))
                    else:
                        insert, fmt = label, InsertTextFormat.PlainText
                    items.append(
                        CompletionItem(
                            label=label,
                            kind=_COMPLETION_KIND_MAP.get(kind_str, CompletionItemKind.Method),
                            detail=c.get("signature", ""),
                            documentation=c.get("description", ""),
                            insert_text=insert,
                            insert_text_format=fmt,
                        )
                    )

        # ---- metadata: Контрагенты. → attributes/TS; Справочники. → names ---
        if not items:
            metadata_kind = None
            document_context = document_context or _get_lsp_document_context(
                ls,
                uri,
                content,
                allow_sync_build=_allow_sync_local_scope_parse(content),
                source_path=path,
            )
            query_context = (
                _query_metadata_fact_before_dot(
                    _lsp_semantic_facts(ls, path, document_context, metadata=metadata),
                    pos.line,
                    dot_idx,
                    prefix_line,
                )
                if document_context is not None
                else None
            )
            if query_context is not None:
                if not query_context.catalog_available or query_context.state != "resolved":
                    return CompletionList(is_incomplete=False, items=[])
                meta_obj_name = query_context.name
                metadata_kind = query_context.collection
            else:
                meta_obj_name = _metadata_object_name_from_chain(metadata, before_dot) or obj_name
            items = _meta_dot_completions(
                metadata,
                meta_obj_name,
                member_prefix,
                object_kind=metadata_kind,
            )

        # Return member completions even if empty (no global pollution on `.`)
        return CompletionList(is_incomplete=False, items=items)

    # ---- global scope: prefix match ----------------------------------------
    prefix = _last_identifier(prefix_line)

    _snippet_kinds = {"function", "procedure", "method"}

    # Platform global functions
    for c in ls.platform_api.get_global_completions(prefix):
        label = c["label"]
        kind_str = c.get("kind", "function")
        if kind_str in _snippet_kinds:
            insert, fmt = _make_snippet(label, c.get("signature"))
        else:
            insert, fmt = label, InsertTextFormat.PlainText
        items.append(
            CompletionItem(
                label=label,
                kind=CompletionItemKind.Function,
                detail=c.get("signature", ""),
                documentation=c.get("description", ""),
                insert_text=insert,
                insert_text_format=fmt,
            )
        )

    # Workspace symbols (procedures/functions from the index)
    if prefix:
        try:
            ws_symbols = index.find_symbol(prefix, limit=30, fuzzy=True)
        except Exception:  # noqa: BLE001
            logger.debug("Completion workspace symbol lookup failed", exc_info=True)
            ws_symbols = []
        seen: set[str] = {c.label for c in items}  # type: ignore[attr-defined]
        for sym in ws_symbols:
            if sym["name"] in seen:
                continue
            seen.add(sym["name"])
            kind_str = sym.get("kind", "")
            if kind_str in _snippet_kinds:
                insert, fmt = _make_snippet(sym["name"], sym.get("signature"))
            else:
                insert, fmt = sym["name"], InsertTextFormat.PlainText
            items.append(
                CompletionItem(
                    label=sym["name"],
                    kind=_COMPLETION_KIND_MAP.get(kind_str, CompletionItemKind.Function),
                    detail=sym.get("signature") or "",
                    documentation=(
                        sym.get("doc_comment")
                        or "" + f"\n*{Path(sym['file_path']).name}:{sym['line']}*"
                    ),
                    insert_text=insert,
                    insert_text_format=fmt,
                )
            )

    return CompletionList(is_incomplete=len(items) >= 30, items=items)


# ---------------------------------------------------------------------------
# Utilities
# ---------------------------------------------------------------------------


def _last_identifier(text: str) -> str:
    """Extract the last BSL identifier from *text* (for prefix completion)."""
    import re

    m = re.search(r"[А-ЯЁа-яёA-Za-z_]\w*$", text)
    return m.group(0) if m else ""


def _generate_doc_comment_for_proc(proc: ProcInfo, all_lines: list[str]) -> str | None:
    """Generate a documentation comment block for a CST procedure/function model."""
    if proc.start_idx > 0 and all_lines[proc.start_idx - 1].strip().startswith("//"):
        return None  # already documented
    header_line = all_lines[proc.start_idx] if proc.start_idx < len(all_lines) else ""
    prefix = header_line[: len(header_line) - len(header_line.lstrip())]
    lines = [f"{prefix}// Описание {proc.name}."]
    if proc.params:
        lines += [f"{prefix}//", f"{prefix}// Параметры:"]
        for name in proc.params:
            lines.append(f"{prefix}//   {name} - Тип - Описание")
    if proc.kind == "function":
        lines += [f"{prefix}//", f"{prefix}// Возвращаемое значение:"]
        lines.append(f"{prefix}//   Тип - Описание")
    lines.append(f"{prefix}//")
    return "\n".join(lines) + "\n"


def _generate_doc_comment_at_line(
    ls: BslLanguageServer,
    uri: str,
    content: str,
    line_idx: int,
) -> str | None:
    context = _get_lsp_document_context(
        ls,
        uri,
        content,
        allow_sync_build=_allow_sync_local_scope_parse(content),
    )
    if context is None:
        return None
    for proc in context.snapshot.procedures:
        if proc.start_idx == line_idx:
            return _generate_doc_comment_for_proc(proc, content.splitlines(keepends=True))
    return None


def _metadata_object_name_from_chain(
    index: SymbolIndex | _CompletionMetadata,
    chain_expr: str,
) -> str | None:
    """Resolve a metadata object name from a dotted expression.

    Examples:
    - ``Справочники.Контрагенты`` -> ``Контрагенты``
    - ``Справочники.Контрагенты.Товары`` -> ``Контрагенты``
    - ``Контрагенты.Товары`` -> ``Контрагенты`` (if object exists)
    """
    if not chain_expr or not index.has_metadata():
        return None

    tokens = _re.findall(r"[А-ЯЁа-яёA-Za-z_]\w*", chain_expr)
    if not tokens:
        return None

    # Case 0: Метаданные.Коллекция.Объект
    if len(tokens) >= 3 and tokens[0].casefold() == METADATA_ROOT_NAME_CF:
        if META_COLLECTION_ALIASES.get(tokens[1].casefold()) and index.find_meta_object(tokens[2]):
            return tokens[2]

    # Case 1: known global metadata collection path.
    if len(tokens) >= 2 and META_COLLECTION_ALIASES.get(tokens[0].casefold()):
        second = tokens[1]
        if index.find_meta_object(second):
            return second

    # Case 2: fallback — pick first token in the chain that is a known metadata object.
    for tok in tokens:
        if index.find_meta_object(tok):
            return tok

    return None


_METADATA_VALUE_TYPES = {
    f"{kind}{suffix}": (kind, form)
    for kind in KIND_TO_COLLECTION
    for suffix, form in (("Ref", "Ссылка"), ("Object", "Объект"), ("RecordSet", "НаборЗаписей"))
}
_METADATA_VALUE_TYPES.update(
    {
        f"{root}{form}".casefold(): (kind, form)
        for kind, root in (
            ("Catalog", "Справочник"),
            ("Document", "Документ"),
            ("Enum", "Перечисление"),
            ("ExchangePlan", "ПланОбмена"),
            ("ChartOfAccounts", "ПланСчетов"),
            ("ChartOfCharacteristicTypes", "ПланВидовХарактеристик"),
            ("ChartOfCalculationTypes", "ПланВидовРасчета"),
            ("BusinessProcess", "БизнесПроцесс"),
            ("Task", "Задача"),
            ("Report", "Отчет"),
            ("DataProcessor", "Обработка"),
            ("InformationRegister", "РегистрСведений"),
            ("AccumulationRegister", "РегистрНакопления"),
            ("AccountingRegister", "РегистрБухгалтерии"),
            ("CalculationRegister", "РегистрРасчета"),
        )
        for form in ("Ссылка", "Объект", "НаборЗаписей")
    }
)
_METADATA_VALUE_TYPES = {name.casefold(): target for name, target in _METADATA_VALUE_TYPES.items()}
_OBJECT_MEMBER_KINDS = frozenset({"attribute", "tabular_section", "enum_value"})


def _workspace_type_lookup(
    ls: BslLanguageServer, index: SymbolIndex | _CompletionMetadata
) -> TypeLookup:
    """Follow just the requested expression, without loading every module in a document."""
    symbols = index.index if isinstance(index, _CompletionMetadata) else index
    resolver = None
    returns: dict[tuple[str, str], tuple[str, frozenset[str] | None]] = {}

    def resolve_member(
        owner_type: str, owner_names: frozenset[str], member_name: str
    ) -> tuple[str, frozenset[str] | None]:
        target = _METADATA_VALUE_TYPES.get(owner_type.casefold())
        if target is None:
            return "", None
        tokens = set()
        for owner in owner_names:
            fields = [
                member
                for member in index.get_meta_members(owner, member_name, object_kind=target[0])
                if member["name"].casefold() == member_name.casefold()
                and member["kind"] in _OBJECT_MEMBER_KINDS
            ]
            if len(fields) != 1:
                return "", None
            if fields[0]["kind"] == "tabular_section":
                return "ТабличнаяЧасть", None
            types = normalize_type_info(fields[0]["type_info"])
            if not types:
                return "", None
            tokens.update(types)
        if len(tokens) == 1 and not next(iter(tokens)).is_ref:
            return next(iter(tokens)).display, None
        kinds = {token.kind for token in tokens}
        if len(kinds) == 1 and "" not in kinds:
            return next(iter(tokens)).display.partition(".")[0] + "Ссылка", frozenset(
                token.name for token in tokens
            )
        return "", None

    def resolve_function(
        caller: str, receiver: str | None, name: str
    ) -> tuple[str, frozenset[str] | None]:
        nonlocal resolver
        if resolver is None:
            resolver = CallResolver(symbols)
        candidates = resolver.resolve(caller, name, receiver)
        if receiver is None:
            candidates = [s for s in candidates if s["file_path"] == caller]
        if len(candidates) != 1 or candidates[0]["kind"] != "function":
            return "", None
        symbol = candidates[0]
        path = symbol["file_path"]
        key = (path, name.casefold())
        if key in returns:
            return returns[key]
        returns[key] = "", None
        engine = read_method(path, symbol["line"], symbol["end_line"])
        if engine is not None:
            returns[key] = engine.function_return(name, lookup)
        return returns[key]

    methods: dict[tuple[str, int, int], BslTypeEngine | None] = {}
    parameters: dict[tuple[str, str, int], tuple[str, frozenset[str] | None]] = {}

    def read_method(path: str, line: int, end: int) -> BslTypeEngine | None:
        key = path, line, end
        if key in methods:
            return methods[key]
        start = line - 1
        if start < 0 or end <= start or end - start > 500 or len(methods) >= 8:
            return None
        methods[key] = None
        try:
            if ls.symbol_index_for_path(path) is not symbols:
                return None
            opened = ls._doc_get(_path_to_uri(path))
            if opened is not None:
                source = "".join(opened.splitlines(keepends=True)[start:end])
            else:
                with Path(path).open(encoding="utf-8-sig") as stream:
                    source = "".join(islice(stream, start, end))
        except (OSError, ValueError):
            return None
        if not source or len(source) > 64000:
            return None
        tree = ls._thread_bsl_parser().parse_content(source, file_path=path)
        root = getattr(tree, "root_node", None)
        if root is None or root.has_error:
            return None
        methods[key] = BslTypeEngine(tree, module_path=path)
        return methods[key]

    def resolve_parameter(
        owner: BslTypeEngine, name: str, position: int
    ) -> tuple[str, frozenset[str] | None]:
        nonlocal resolver
        path = owner.module_path
        if not path:
            return "", None
        key = path, name.casefold(), position
        if key in parameters:
            return parameters[key]
        parameters[key] = "", None
        if resolver is None:
            resolver = CallResolver(symbols)
        values = []
        for site in resolver.argument_sites(path, name):
            caller = site["caller_file"]
            line = site["caller_line"] - 1
            if caller == path and owner not in methods.values():
                engine = owner
            else:
                start, end = site["definition_line"], site["definition_end_line"]
                if start is None or end is None:
                    return "", None
                engine = read_method(caller, start, end)
                if engine is None:
                    return "", None
                line -= start - 1
            result = engine.argument_type(
                line, site["caller_character"], name, site["receiver_expression"], position, lookup
            )
            if not result[0]:
                return "", None
            values.append(result)
        parameters[key] = merge_types(values)
        return parameters[key]

    lookup = TypeLookup(
        member=resolve_member, function=resolve_function, parameter=resolve_parameter
    )
    return lookup


def _typed_member_completions(
    ls: BslLanguageServer,
    index: SymbolIndex | _CompletionMetadata,
    uri: str,
    content: str,
    line: int,
    before_dot: str,
    prefix: str,
    context: _LspDocumentContext | None,
) -> list[CompletionItem] | None:
    if prefix and not _is_bsl_identifier(prefix):
        return None
    dot_col = len(before_dot.encode("utf-8"))
    if not dot_col:
        return None
    context = context or _get_lsp_document_context(
        ls,
        uri,
        content,
        allow_sync_build=_allow_sync_local_scope_parse(content),
    )
    if context is None:
        return None
    root = getattr(context.tree, "root_node", None)
    if root is None or not hasattr(root, "descendant_for_point_range"):
        return None
    node = root.descendant_for_point_range((line, dot_col - 1), (line, dot_col))
    receiver = None
    while node is not None and node.end_point <= (line, dot_col):
        if node.type in {"access", "property_access", "call_expression"}:
            receiver = node
        node = node.parent
    if receiver is None:
        return None
    if context.type_engine is None:
        context.type_engine = BslTypeEngine(context.tree, module_path=_uri_to_path(uri))
    engine = context.type_engine

    generic, specific = engine.infer_node_types(
        receiver, line, lookup=_workspace_type_lookup(ls, index)
    )
    target = _METADATA_VALUE_TYPES.get((generic or "").casefold())
    if generic is None or (specific and target is None):
        return None
    identities = [specific] if isinstance(specific, str) else specific or []
    prefix_folded = prefix.casefold()
    items = []
    by_label: dict[str, list[tuple[str, CompletionItem]]] = {}
    if target:
        for identity in identities:
            owner = identity.rpartition(".")[2]
            for item in _meta_dot_completions(
                index,
                owner,
                prefix,
                object_kind=target[0],
                member_kinds=_OBJECT_MEMBER_KINDS,
            ):
                by_label.setdefault(item.label.casefold(), []).append((owner, item))
    for label, variants in by_label.items():
        sources = {owner for owner, _ in variants}
        item = variants[0][1]
        if len(identities) > 1:
            item.detail = " / ".join(f"{owner}: {option.detail}" for owner, option in variants)
        item.sort_text = f"{0 if len(sources) == len(identities) else 1}:{label}"
        items.append(item)
    for entry in ls.platform_api.get_method_completions(generic):
        label = entry["label"]
        if not label.casefold().startswith(prefix_folded) or label.casefold() in by_label:
            continue
        kind = entry.get("kind", "")
        insert, fmt = (
            _make_snippet(label, entry.get("signature"))
            if kind in {"function", "procedure", "method"}
            else (label, InsertTextFormat.PlainText)
        )
        items.append(
            CompletionItem(
                label=label,
                kind=_COMPLETION_KIND_MAP.get(kind, CompletionItemKind.Method),
                detail=entry.get("signature", ""),
                documentation=entry.get("description", ""),
                insert_text=insert,
                insert_text_format=fmt,
                sort_text=f"0:{label.casefold()}",
            )
        )
    return items if items or identities else None


def _meta_dot_completions(
    index: SymbolIndex | _CompletionMetadata,
    obj_name: str,
    member_prefix: str,
    *,
    object_kind: str | None = None,
    member_kinds: frozenset[str] | None = None,
) -> list[CompletionItem]:
    """
    Return metadata-based completion items for ``obj_name.member_prefix``.

    Handles two cases:
    1. ``obj_name`` is a 1C global collection (e.g. 'Справочники') →
       returns object names in that collection.
    2. ``obj_name`` is a metadata object name (e.g. 'Контрагенты') →
       returns attributes, TS, form attributes.
    """
    from lsprotocol.types import CompletionItem, CompletionItemKind  # noqa: PLC0415

    if not index.has_metadata():
        return []

    items: list[CompletionItem] = []
    obj_lo = obj_name.casefold()

    # Case 0: Метаданные. → canonical collection names
    if obj_lo == METADATA_ROOT_NAME_CF:
        for coll in ALL_COLLECTION_NAMES_RU:
            if member_prefix and not coll.casefold().startswith(member_prefix.casefold()):
                continue
            items.append(
                CompletionItem(
                    label=coll,
                    kind=CompletionItemKind.Module,
                    detail="Коллекция метаданных",
                    documentation=f"Глобальная коллекция (`{METADATA_ROOT_NAME}.{coll}`)",
                    insert_text=coll,
                )
            )
        return items

    # Case 1: global collection name
    collection = META_COLLECTION_ALIASES.get(obj_lo)
    if collection:
        for meta_obj in index.find_meta_objects_by_collection(collection, member_prefix):
            label = meta_obj["name"]
            kind = meta_obj.get("kind", "")
            synonym = meta_obj.get("synonym_ru", "")
            detail_parts = [kind] if kind else []
            if synonym and synonym != label:
                detail_parts.append(f"Синоним: {synonym}")
            items.append(
                CompletionItem(
                    label=label,
                    kind=CompletionItemKind.Module,
                    detail=" | ".join(detail_parts),
                    label_details=_completion_origin(meta_obj),
                    documentation=f"Объект метаданных коллекции `{collection}`",
                    insert_text=label,
                )
            )
        return items

    # Case 2: direct object name → members
    members = (
        index.get_meta_members(obj_name, member_prefix, object_kind=object_kind)
        if object_kind is not None
        else index.get_meta_members(obj_name, member_prefix)
    )
    for member in members:
        label = member["name"]
        kind_str = member["kind"]
        if member_kinds is not None and kind_str not in member_kinds:
            continue
        if kind_str == "tabular_section":
            ck = CompletionItemKind.Class
        elif kind_str == "form_command":
            ck = CompletionItemKind.Event
        else:
            ck = CompletionItemKind.Field
        kind_ru = {
            "attribute": "Реквизит",
            "tabular_section": "Табличная часть",
            "ts_attribute": "Реквизит ТЧ",
            "form_attribute": "Реквизит формы",
            "form_command": "Команда формы",
        }.get(kind_str, kind_str)
        detail_parts = [kind_ru]
        if member.get("type_info"):
            types = " | ".join(
                f"{token.display.replace('.', 'Ссылка.', 1)}" if token.is_ref else token.display
                for token in normalize_type_info(member["type_info"])
            )
            detail_parts.append(f"Тип: {types}")
        if member.get("synonym_ru") and member["synonym_ru"] != label:
            detail_parts.append(member["synonym_ru"])
        items.append(
            CompletionItem(
                label=label,
                kind=ck,
                detail=" | ".join(detail_parts),
                label_details=_completion_origin(member),
                documentation=(
                    f"{kind_ru} объекта `{member.get('object_kind', '')}.{member.get('object_name', obj_name)}`"
                ),
                insert_text=label,
            )
        )
    return items


def _completion_origin(row: dict[str, Any]) -> CompletionItemLabelDetails | None:
    source = row.get("configuration_name")
    return CompletionItemLabelDetails(description=source) if source else None


# ---------------------------------------------------------------------------
# Local scope variable tracking (AST-based)
# ---------------------------------------------------------------------------


@dataclass
class _LocalVar:
    """A local variable visible at a given cursor position."""

    name: str
    kind: str  # 'parameter' | 'val_parameter' | 'var_decl' | 'loop_var' | 'assignment'
    line: int  # 1-based declaration line
    character: int  # 0-based column of the name token
    type_hint: str = ""  # e.g. "Массив" from «МойМассив = Новый Массив»


@dataclass
class _LocalScopeProc:
    """Cached local scope declarations for one procedure/function."""

    start_line0: int
    end_line0: int
    vars: list[_LocalVar]


@dataclass
class _CodeLensMetric:
    """Precomputed code lens values for one procedure/function."""

    line0: int
    cognitive: int
    mccabe: int


@dataclass
class _LspDocumentContext:
    """Lazy semantic context for one open LSP document version."""

    content_hash: int
    snapshot: DocumentSnapshot
    local_scopes: list[_LocalScopeProc]
    type_engine: BslTypeEngine | None = None
    code_lens_metrics: list[_CodeLensMetric] | None = None
    folding_ranges: list[FoldingRange] | None = None

    @property
    def tree(self) -> Any:
        return self.snapshot.tree


def _lsp_semantic_facts(
    ls: BslLanguageServer,
    path: str,
    context: _LspDocumentContext,
    *,
    metadata: SymbolIndex | _CompletionMetadata | None = None,
) -> Any:
    """Bind open-document facts to the owning workspace semantic revisions."""
    revisions = ls.workspace_run_context_for_path(path).revisions
    revision = replace(
        context.snapshot.content_revision,
        index=revisions.index,
        metadata=revisions.metadata,
        config=revisions.config,
        metadata_scope=metadata.roots if isinstance(metadata, _CompletionMetadata) else (),
    )
    index = metadata if metadata is not None else ls.symbol_index_for_path(path)
    metadata_resolver = None
    if getattr(index, "has_metadata", lambda: False)():

        def _resolve_metadata(kind: str, name: str) -> tuple[str, ...]:
            find_candidates = getattr(index, "find_meta_object_candidates", None)
            if callable(find_candidates):
                candidates = find_candidates(name, object_kind=kind)
            else:
                candidate = index.find_meta_object(name)
                candidates = (
                    [candidate]
                    if candidate is not None and str(candidate.get("kind", "")) == kind
                    else []
                )
            return tuple(f"{candidate['kind']}.{candidate['name']}" for candidate in candidates)

        metadata_resolver = _resolve_metadata
    engine = context.type_engine
    if engine is None:
        engine = BslTypeEngine(context.tree, module_path=path)
        context.type_engine = engine

    def _resolve_receiver(node: Any, line0: int) -> tuple[str | None, str | list[str] | None]:
        return engine.infer_node_types(node, line0)

    return context.snapshot.semantic_facts(
        revision,
        metadata_resolver=metadata_resolver,
        receiver_resolver=_resolve_receiver,
    )


def _ast_node_text(node: Any) -> str:
    t = getattr(node, "text", None)
    if t is None:
        return ""
    return t.decode("utf-8", errors="replace") if isinstance(t, bytes) else str(t)


def _find_proc_at_line(node: Any, line0: int) -> Any | None:
    """Return the innermost procedure/function AST node that contains line0."""
    if node.type in ("procedure_definition", "function_definition"):
        if node.start_point[0] <= line0 <= node.end_point[0]:
            for child in node.children:
                inner = _find_proc_at_line(child, line0)
                if inner:
                    return inner
            return node
    for child in node.children:
        r = _find_proc_at_line(child, line0)
        if r:
            return r
    return None


def _collect_local_vars(node: Any, up_to_line0: int, result: list[_LocalVar]) -> None:
    """Walk an AST subtree collecting local variable declarations up to up_to_line0."""
    if node.start_point[0] > up_to_line0:
        return

    if node.type == "var_statement":
        # Перем ИмяПерем; — may declare multiple names
        for child in node.children:
            if child.type == "identifier":
                result.append(
                    _LocalVar(
                        name=_ast_node_text(child),
                        kind="var_decl",
                        line=node.start_point[0] + 1,
                        character=child.start_point[1],
                    )
                )

    elif node.type == "for_each_statement":
        # Для Каждого <iterator> Из <collection> Цикл
        # The first identifier child (after FOR/EACH keywords) is the iterator
        saw_each = False
        for child in node.children:
            if child.type == "EACH_KEYWORD":
                saw_each = True
            elif saw_each and child.type == "identifier":
                result.append(
                    _LocalVar(
                        name=_ast_node_text(child),
                        kind="loop_var",
                        line=node.start_point[0] + 1,
                        character=child.start_point[1],
                    )
                )
                break
        # Recurse into loop body
        for child in node.children:
            _collect_local_vars(child, up_to_line0, result)

    elif node.type == "for_statement":
        # Для <var> = <start> По <end> Цикл
        for child in node.children:
            if child.type == "identifier":
                result.append(
                    _LocalVar(
                        name=_ast_node_text(child),
                        kind="loop_var",
                        line=node.start_point[0] + 1,
                        character=child.start_point[1],
                    )
                )
                break
        for child in node.children:
            _collect_local_vars(child, up_to_line0, result)

    elif node.type == "assignment_statement":
        # <target> = <expr>  — first identifier is the assignment target
        target_node = None
        type_hint = ""
        for child in node.children:
            if child.type == "identifier" and target_node is None:
                target_node = child
            elif child.type == "expression":
                for ec in child.children:
                    if ec.type == "new_expression":
                        # Новый TypeName() → type_hint = TypeName
                        for nc in ec.children:
                            if nc.type == "identifier":
                                type_hint = _ast_node_text(nc)
                                break
                    elif ec.type == "call_expression":
                        # Object.Method() → look up return type via AST structure
                        _obj_n = ""
                        _meth_n = ""
                        for mc in ec.children:
                            if mc.type == "access":
                                for ac in mc.children:
                                    if ac.type == "identifier":
                                        _obj_n = _ast_node_text(ac)
                            elif mc.type == "method_call":
                                for mm in mc.children:
                                    if mm.type == "identifier":
                                        _meth_n = _ast_node_text(mm)
                                        break
                        if _obj_n and _meth_n:
                            _obj_type = next(
                                (
                                    v.type_hint
                                    for v in result
                                    if v.name.casefold() == _obj_n.casefold() and v.type_hint
                                ),
                                _obj_n,
                            )
                            _key = f"{_obj_type.casefold()}.{_meth_n.casefold()}"
                            type_hint = _TYPE_RETURN_MAP.get(_key, "")
        if target_node is not None:
            result.append(
                _LocalVar(
                    name=_ast_node_text(target_node),
                    kind="assignment",
                    line=node.start_point[0] + 1,
                    character=target_node.start_point[1],
                    type_hint=type_hint,
                )
            )

    else:
        for child in node.children:
            _collect_local_vars(child, up_to_line0, result)


def _extract_scope_vars_from_proc(proc_node: Any, cursor_line0: int) -> list[_LocalVar]:
    """Extract visible local variables from an already selected procedure/function node."""
    vars: list[_LocalVar] = []

    # 1. Parameters from the procedure/function signature
    for child in proc_node.children:
        if child.type == "parameters":
            for param in child.children:
                if param.type != "parameter":
                    continue
                is_val = any(pc.type == "VAL_KEYWORD" for pc in param.children)
                for pc in param.children:
                    if pc.type == "identifier":
                        vars.append(
                            _LocalVar(
                                name=_ast_node_text(pc),
                                kind="val_parameter" if is_val else "parameter",
                                line=proc_node.start_point[0] + 1,
                                character=pc.start_point[1],
                            )
                        )
                        break

    # 2. Body: Перем, loop vars, assignments up to cursor
    skip_types = frozenset(
        {
            "PROCEDURE_KEYWORD",
            "FUNCTION_KEYWORD",
            "ENDPROCEDURE_KEYWORD",
            "ENDFUNCTION_KEYWORD",
            "EXPORT_KEYWORD",
            "identifier",
            "parameters",
        }
    )
    for child in proc_node.children:
        if child.type not in skip_types:
            _collect_local_vars(child, cursor_line0, vars)

    # Deduplicate: first declaration wins (for Go-to-Definition)
    seen: dict[str, _LocalVar] = {}
    for v in vars:
        if v.line - 1 > cursor_line0:
            continue
        key = v.name.casefold()
        if key not in seen:
            seen[key] = v
    return list(seen.values())


def _iter_proc_nodes(node: Any) -> list[Any]:
    """Return all procedure/function nodes under *node* without descending into nested routines."""
    out: list[Any] = []
    node_type = getattr(node, "type", None)
    if node_type in ("procedure_definition", "function_definition"):
        out.append(node)
        return out
    for child in getattr(node, "children", []) or []:
        out.extend(_iter_proc_nodes(child))
    return out


def _content_cache_key(content: str) -> int:
    """Return the in-process cache key for an open document snapshot."""
    return hash(content)


def _build_lsp_document_context(
    content: str,
    uri: str,
    *,
    parser: BslParser | None = None,
    source_path: str | None = None,
    unused_variable_scope_cache: UnusedVariableScopeCache | None = None,
) -> _LspDocumentContext:
    """Parse a document once and materialise reusable LSP semantic state."""
    snapshot = build_document_snapshot(
        path=source_path or uri,
        content=content,
        parser=parser or BslParser(),
        unused_variable_scope_cache=unused_variable_scope_cache,
    )
    root = snapshot.root_node
    scopes: list[_LocalScopeProc] = []
    if root is not None:
        for proc_node in _iter_proc_nodes(root):
            end_line0 = proc_node.end_point[0]
            scopes.append(
                _LocalScopeProc(
                    start_line0=proc_node.start_point[0],
                    end_line0=end_line0,
                    vars=_extract_scope_vars_from_proc(proc_node, end_line0),
                )
            )
    return _LspDocumentContext(
        content_hash=_content_cache_key(content),
        snapshot=snapshot,
        local_scopes=scopes,
    )


def _get_lsp_document_context(
    ls: BslLanguageServer,
    uri: str,
    content: str,
    *,
    allow_sync_build: bool = True,
    source_path: str | None = None,
    expected_generation: int | None = None,
) -> _LspDocumentContext | None:
    """Build once per document version, without holding the cache lock during parsing."""
    with ls._parsed_doc_cache_lock:
        if ls._shutdown_event.is_set():
            return None
        generation = None
        if expected_generation is not None:
            _, generation = ls.doc_state.get_doc_snapshot(uri)
            if generation != expected_generation:
                return None
        cached = ls._parsed_doc_cache.get(uri)
        if isinstance(cached, _LspDocumentContext) and cached.snapshot.content == content:
            return cached
        if not allow_sync_build:
            return None

        if generation is None:
            _, generation = ls.doc_state.get_doc_snapshot(uri)
        key = (uri, generation, content)
        flight = ls._parsed_doc_inflight.get(key)
        owner = flight is None
        if flight is None:
            flight = Future()
            ls._parsed_doc_inflight[key] = flight

    if not owner:
        return flight.result()

    try:
        context = _build_lsp_document_context(
            content,
            uri,
            parser=ls._thread_bsl_parser(),
            source_path=source_path or _uri_to_path(uri),
            unused_variable_scope_cache=ls._unused_variable_scope_cache,
        )
        with ls._parsed_doc_cache_lock:
            if not ls._shutdown_event.is_set() and ls.doc_state.get_doc_snapshot(uri) == (
                content,
                generation,
            ):
                ls._parsed_doc_cache[uri] = context
            flight.set_result(context)
    except BaseException as exc:
        flight.set_exception(exc)
        raise
    finally:
        with ls._parsed_doc_cache_lock:
            ls._parsed_doc_inflight.pop(key, None)
    return context


def _clear_local_scope_cache(ls: BslLanguageServer, uri: str) -> None:
    """Drop cached local scopes for a closed or small document."""
    with ls._parsed_doc_cache_lock:
        ls._parsed_doc_cache.pop(uri, None)
        ls._parsed_doc_cache_versions.pop(uri, None)


def _schedule_local_scope_cache(ls: BslLanguageServer, uri: str, content: str) -> None:
    """Build local scope data in the background for large documents only."""
    if ls._shutdown_event.is_set():
        return
    current_content, generation = ls.doc_state.get_doc_snapshot(uri)
    if current_content != content:
        return
    background = (
        not _allow_sync_local_scope_parse(content)
        and len(content.encode("utf-8", errors="ignore")) <= _BACKGROUND_LOCAL_SCOPE_PARSE_MAX_BYTES
    )
    with ls._parsed_doc_cache_lock:
        if ls.doc_state.get_doc_snapshot(uri) != (content, generation):
            return
        cached = ls._parsed_doc_cache.get(uri)
        if isinstance(cached, _LspDocumentContext) and cached.snapshot.content != content:
            ls._parsed_doc_cache.pop(uri, None)
        if not background:
            ls._parsed_doc_cache_versions.pop(uri, None)
            return
        version = ls._parsed_doc_cache_versions.get(uri, 0) + 1
        ls._parsed_doc_cache_versions[uri] = version

    def _worker() -> None:
        try:
            cache = _get_lsp_document_context(ls, uri, content, expected_generation=generation)
        except Exception:
            logger.debug("LSP: parsed document cache build failed for %s", uri, exc_info=True)
            return
        if cache is not None:
            _compute_cached_code_lens_metrics(ls, uri, content, version)

    ls.doc_state.schedule_diagnostics(uri, _worker, generation=generation, channel="local_scope")


def _cached_scope_vars(
    ls: BslLanguageServer,
    uri: str,
    content: str,
    cursor_line0: int,
) -> list[_LocalVar] | None:
    """Return cached visible locals for a large document, or None while cache is not ready."""
    cache = _get_lsp_document_context(
        ls,
        uri,
        content,
        allow_sync_build=_allow_sync_local_scope_parse(content),
    )
    if cache is None or cache.content_hash != _content_cache_key(content):
        return None
    for scope in cache.local_scopes:
        if scope.start_line0 <= cursor_line0 <= scope.end_line0:
            seen: dict[str, _LocalVar] = {}
            for var in scope.vars:
                if var.line - 1 > cursor_line0:
                    continue
                key = var.name.casefold()
                if key not in seen:
                    seen[key] = var
            return list(seen.values())
    return []


def _cached_type_engine(
    ls: BslLanguageServer,
    uri: str,
    content: str,
) -> BslTypeEngine | None:
    """Return a cached type engine for the current document context."""
    cache = _get_lsp_document_context(
        ls,
        uri,
        content,
        allow_sync_build=_allow_sync_local_scope_parse(content),
    )
    if cache is None:
        return None
    if cache.type_engine is not None:
        return cache.type_engine
    engine = BslTypeEngine(cache.tree, module_path=_uri_to_path(uri))
    with ls._parsed_doc_cache_lock:
        latest = ls._parsed_doc_cache.get(uri)
        if isinstance(latest, _LspDocumentContext) and latest.content_hash == cache.content_hash:
            latest.type_engine = engine
            return engine
    return engine


def _compute_cached_code_lens_metrics(
    ls: BslLanguageServer,
    uri: str,
    content: str,
    version: int | None = None,
) -> list[_CodeLensMetric] | None:
    """Compute and store code-lens complexity metrics for a cached large document."""
    with ls._parsed_doc_cache_lock:
        cache = ls._parsed_doc_cache.get(uri)
        current_version = ls._parsed_doc_cache_versions.get(uri)
    if not isinstance(cache, _LspDocumentContext) or cache.content_hash != _content_cache_key(
        content
    ):
        return None
    if version is not None and current_version != version:
        return None
    if cache.code_lens_metrics is not None:
        return cache.code_lens_metrics

    snapshot = cache.snapshot
    procs = snapshot.procedures
    complexity_metrics = snapshot.complexity_metrics_for_procs(procs)
    metrics = [
        _CodeLensMetric(line0=proc.start_idx, cognitive=cognitive, mccabe=mccabe)
        for proc, (cognitive, mccabe) in zip(procs, complexity_metrics, strict=False)
    ]

    with ls._parsed_doc_cache_lock:
        latest = ls._parsed_doc_cache.get(uri)
        if (
            isinstance(latest, _LspDocumentContext)
            and latest.content_hash == _content_cache_key(content)
            and (version is None or ls._parsed_doc_cache_versions.get(uri) == version)
        ):
            latest.code_lens_metrics = metrics
            return metrics
    return None


def _cached_folding_ranges(
    ls: BslLanguageServer,
    uri: str,
    content: str,
) -> list[FoldingRange] | None:
    """Return AST folding ranges cached on the shared document context."""
    cache = _get_lsp_document_context(
        ls,
        uri,
        content,
        allow_sync_build=_allow_sync_local_scope_parse(content),
    )
    if cache is None:
        return None
    if cache.folding_ranges is not None:
        return list(cache.folding_ranges)

    ranges: list[FoldingRange] = []
    try:
        _collect_ast_fold_ranges(cache.snapshot.root_node, ranges)
    except Exception:
        return None
    with ls._parsed_doc_cache_lock:
        latest = ls._parsed_doc_cache.get(uri)
        if isinstance(latest, _LspDocumentContext) and latest.content_hash == cache.content_hash:
            latest.folding_ranges = ranges
    return list(ranges)


def _make_snippet(label: str, signature: str | None) -> tuple[str, InsertTextFormat]:
    """Build a snippet insert text for function/procedure/method items.

    E.g. 'Найти(Знач, Кол?)' → 'Найти(${1:Знач}, ${2:Кол?})$0'
    """
    import re

    if not signature:
        return label, InsertTextFormat.PlainText
    m = re.search(r"\(([^)]*)\)", signature)
    if not m or not m.group(1).strip():
        return f"{label}()$0", InsertTextFormat.Snippet
    params = [p.strip() for p in split_commas_outside_double_quotes(m.group(1))]
    snippet_params = ", ".join(f"${{{i + 1}:{p}}}" for i, p in enumerate(params))
    return f"{label}({snippet_params})$0", InsertTextFormat.Snippet


def _word_at_position(
    content: str, line: int, character: int, *, lines: list[str] | None = None
) -> str:
    """Extract the word (identifier) at a given position in the content."""
    if lines is None:
        lines = content.splitlines()
    if line >= len(lines):
        return ""
    text = lines[line]
    if character > len(text):
        return ""

    # Expand left and right from cursor
    start = character
    while start > 0 and (text[start - 1].isalnum() or text[start - 1] == "_"):
        start -= 1
    end = character
    while end < len(text) and (text[end].isalnum() or text[end] == "_"):
        end += 1

    return text[start:end]


def _left_word_at_position(content: str, line: int, character: int) -> str:
    """Extract the identifier immediately to the LEFT of the dot before `character`.

    For `Объект.Метод(` with cursor on «Метод», returns «Объект».
    Returns empty string if there is no dot-separated left-hand identifier.
    """
    lines = content.splitlines()
    if line >= len(lines):
        return ""
    text = lines[line]

    # Find start of the current word
    start = character
    while start > 0 and (text[start - 1].isalnum() or text[start - 1] == "_"):
        start -= 1

    # Check that the character right before start is a dot
    if start == 0 or text[start - 1] != ".":
        return ""

    # Walk left past the dot to extract the previous identifier
    dot_pos = start - 1
    lend = dot_pos
    lstart = lend
    while lstart > 0 and (text[lstart - 1].isalnum() or text[lstart - 1] == "_"):
        lstart -= 1

    return text[lstart:lend]


def _word_range_at_position(
    content: str, line: int, character: int, *, lines: list[str] | None = None
) -> Range:
    """Return the LSP Range that covers the identifier at the given position.

    Used as ``originSelectionRange`` in LocationLink so VSCode highlights the
    call-site word when the user invokes Go-to-Definition / Peek Definition.
    """
    if lines is None:
        lines = content.splitlines()
    if line >= len(lines):
        return Range(
            start=Position(line=line, character=character),
            end=Position(line=line, character=character),
        )
    text = lines[line]
    start = character
    while start > 0 and (text[start - 1].isalnum() or text[start - 1] == "_"):
        start -= 1
    end = character
    while end < len(text) and (text[end].isalnum() or text[end] == "_"):
        end += 1
    return Range(start=Position(line=line, character=start), end=Position(line=line, character=end))


# ---------------------------------------------------------------------------
# Code Formatting
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Code Lens — cognitive / cyclomatic complexity above each procedure
# ---------------------------------------------------------------------------


@server.feature(TEXT_DOCUMENT_CODE_LENS)
def on_code_lens(ls: BslLanguageServer, params: CodeLensParams) -> list[CodeLens] | None:
    """Return code lenses showing cognitive and cyclomatic complexity above each method."""
    uri = params.text_document.uri
    content = ls._doc_get(uri, "")
    if not content:
        return None
    cached_metrics = _compute_cached_code_lens_metrics(ls, uri, content)
    if cached_metrics is not None:
        result: list[CodeLens] = []
        for metric in cached_metrics:
            r = Range(
                start=Position(line=metric.line0, character=0),
                end=Position(line=metric.line0, character=0),
            )
            result.append(
                CodeLens(
                    range=r,
                    command=Command(title=f"Когнитивная сложность: {metric.cognitive}", command=""),
                )
            )
            result.append(
                CodeLens(
                    range=r,
                    command=Command(
                        title=f"Цикломатическая сложность: {metric.mccabe}", command=""
                    ),
                )
            )
        return result or None

    try:
        cache = _get_lsp_document_context(
            ls,
            uri,
            content,
            allow_sync_build=_allow_sync_local_scope_parse(content),
        )
        if cache is None:
            return None
        snapshot = cache.snapshot
        procs = snapshot.procedures
        complexity_metrics = snapshot.complexity_metrics_for_procs(procs)
    except Exception:
        return None

    result: list[CodeLens] = []
    for proc, (cc, mc) in zip(procs, complexity_metrics, strict=False):
        line = proc.start_idx  # 0-based header line
        r = Range(start=Position(line=line, character=0), end=Position(line=line, character=0))
        # Cognitive complexity lens
        cc_label = f"Когнитивная сложность: {cc}"
        result.append(CodeLens(range=r, command=Command(title=cc_label, command="")))
        # Cyclomatic complexity lens
        mc_label = f"Цикломатическая сложность: {mc}"
        result.append(CodeLens(range=r, command=Command(title=mc_label, command="")))
    return result or None


# ---------------------------------------------------------------------------
# Code Formatting
# ---------------------------------------------------------------------------


def _document_formatting_edit(content: str, formatted: str) -> TextEdit:
    lines = _re.split(r"\r\n|\r|\n", content)
    end = Position(line=len(lines) - 1, character=utf16_len(lines[-1]))
    if formatted.startswith(content) and formatted[len(content) :] in {"\n", "\r\n"}:
        return TextEdit(range=Range(start=end, end=end), new_text=formatted[len(content) :])
    return TextEdit(range=Range(start=Position(line=0, character=0), end=end), new_text=formatted)


def _formatting_allowed(uri: str) -> bool:
    if not uri.startswith("file://"):
        return True
    path = Path(_uri_to_path(uri)).resolve()
    return load_config(str(path.parent)).allows_formatting(path)


@server.feature(TEXT_DOCUMENT_FORMATTING)
def on_formatting(ls: BslLanguageServer, params: DocumentFormattingParams) -> list[TextEdit] | None:
    """Format the entire document."""
    uri = params.text_document.uri
    content = ls._doc_get(uri, "")
    if not content:
        return None
    if not _formatting_allowed(uri):
        return []
    indent_size, insert_spaces = _resolve_lsp_format_options(ls, params.options)
    try:
        formatted = default_formatter.format(
            content,
            indent_size=indent_size,
            insert_spaces=insert_spaces,
        )
    except Exception as exc:
        logger.error("LSP: formatting failed for %s: %s", uri, exc)
        return None
    if formatted == content:
        return []
    return [_document_formatting_edit(content, formatted)]


@server.feature(TEXT_DOCUMENT_RANGE_FORMATTING)
def on_range_formatting(
    ls: BslLanguageServer, params: DocumentRangeFormattingParams
) -> list[TextEdit] | None:
    """Format the selected range."""
    uri = params.text_document.uri
    content = ls._doc_get(uri, "")
    if not content:
        return None
    if not _formatting_allowed(uri):
        return []
    indent_size, insert_spaces = _resolve_lsp_format_options(ls, params.options)
    r = params.range
    start_line = max(0, int(r.start.line))
    end_line = max(0, int(r.end.line))
    # LSP range end is exclusive. For line-based replacement this means:
    # if end is at column 0 on a later line, that line is not part of selection.
    if end_line > start_line and int(r.end.character) == 0:
        end_line -= 1
    if end_line < start_line:
        return []

    original_lines = content.splitlines(keepends=True)
    if start_line >= len(original_lines):
        return []
    end_line = min(end_line, len(original_lines) - 1)
    original_slice = "".join(original_lines[start_line : end_line + 1])
    try:
        formatted_range = default_formatter.format_range(
            content,
            start_line=start_line,
            end_line=end_line,
            indent_size=indent_size,
            insert_spaces=insert_spaces,
        )
    except Exception as exc:
        logger.error("LSP: range formatting failed for %s: %s", uri, exc)
        return None
    last_line = original_lines[end_line]
    if last_line.endswith(("\r", "\n")):
        end = Position(line=end_line + 1, character=0)
    else:
        formatted_range = formatted_range.removesuffix("\n")
        end = Position(line=end_line, character=utf16_len(last_line))
    line_ending = _re.search(r"\r\n|\r|\n", original_slice)
    if line_ending and line_ending[0] != "\n":
        formatted_range = formatted_range.replace("\n", line_ending[0])
    if formatted_range == original_slice:
        return []
    return [
        TextEdit(
            range=Range(
                start=Position(line=start_line, character=0),
                end=end,
            ),
            new_text=formatted_range,
        )
    ]


# ---------------------------------------------------------------------------
# On-type formatting (auto-indent on Enter)
# ---------------------------------------------------------------------------


@server.feature(
    TEXT_DOCUMENT_ON_TYPE_FORMATTING,
    DocumentOnTypeFormattingOptions(first_trigger_character="\n"),
)
def on_type_formatting(
    ls: BslLanguageServer, params: DocumentOnTypeFormattingParams
) -> list[TextEdit] | None:
    """Auto-indent the new line when the user presses Enter.

    Computes the correct BSL indent level using the formatter's internal
    ``_indent_at`` logic (respects Процедура/КонецПроцедуры, Если/КонецЕсли, etc.)
    and returns a single TextEdit that replaces the line's leading whitespace.
    """
    uri = params.text_document.uri
    content = ls._doc_get(uri, "")
    if not content:
        return None
    if not _formatting_allowed(uri):
        return []

    indent_size, insert_spaces = _resolve_lsp_format_options(ls, params.options)
    lines = content.splitlines()

    # position.line is the newly-created line (where the cursor landed after Enter).
    new_line_idx = params.position.line
    if new_line_idx <= 0 or new_line_idx > len(lines):
        return None

    # Compute expected indent level for the new line (full document AST + continuation)
    effective_insert = (
        insert_spaces
        if insert_spaces is not None
        else default_formatter._default_insert_spaces(None)
    )
    indent_level = default_formatter._indent_at(
        lines,
        new_line_idx,
        indent_size,
        insert_spaces=effective_insert,
        full_text=content,
    )

    # If the new line already contains a keyword that dedents (КонецЕсли, Иначе, …),
    # reduce the indent level by one so the keyword aligns with its opener
    current_line = lines[new_line_idx] if new_line_idx < len(lines) else ""
    stripped = current_line.lstrip()
    if stripped:
        first_kw = _get_stripped_keyword(stripped)
        if first_kw in _DEDENT_BEFORE:
            indent_level = max(0, indent_level - 1)

    wanted = (" " * (indent_level * indent_size)) if effective_insert else ("\t" * indent_level)

    # Current leading whitespace on the new line
    current_indent_len = len(current_line) - len(stripped) if stripped else len(current_line)
    current_indent = current_line[:current_indent_len]

    if current_indent == wanted:
        return []  # already correct — nothing to do

    return [
        TextEdit(
            range=Range(
                start=Position(line=new_line_idx, character=0),
                end=Position(line=new_line_idx, character=current_indent_len),
            ),
            new_text=wanted,
        )
    ]


def _resolve_insert_spaces(options: Any) -> bool | None:
    """Return ``textDocument/formatting`` insertSpaces when the client sent it.

    ``None`` means: let :class:`~onec_hbk_bsl.analysis.formatter.BslFormatter`
    pick the default for the BSLLS-compatible formatter (tabs, same as BSLLS CLI
    and :file:`vscode-extension/package.json` ``[bsl].editor.insertSpaces`` false).
    """
    if options is None:
        return None
    value = getattr(options, "insert_spaces", None)
    if isinstance(value, bool):
        return value
    return None


def _resolve_lsp_format_options(
    ls: BslLanguageServer,
    options: Any,
) -> tuple[int, bool]:
    """Resolve LSP formatting options through the canonical config pipeline."""
    explicit: dict[str, Any] = {}
    tab_size = getattr(options, "tab_size", None) if options is not None else None
    if isinstance(tab_size, int):
        explicit["indent_size"] = tab_size
    insert_spaces = _resolve_insert_spaces(options)
    if insert_spaces is not None:
        explicit["insert_spaces"] = insert_spaces
    resolved = resolve_config(ls.resolved_config, **explicit)
    return resolved.indent_size, resolved.insert_spaces


# ---------------------------------------------------------------------------
# Document Highlight (highlight all occurrences of symbol under cursor)
# ---------------------------------------------------------------------------


@server.feature(TEXT_DOCUMENT_DOCUMENT_HIGHLIGHT)
def on_document_highlight(
    ls: BslLanguageServer, params: DocumentHighlightParams
) -> list[DocumentHighlight] | None:
    """Highlight all occurrences of the symbol under the cursor in the document."""
    uri = params.text_document.uri
    pos = params.position
    content = ls._doc_get(uri, "")
    if not content:
        return None
    word = _word_at_position(content, pos.line, pos.character)
    if not word:
        return None

    highlights: list[DocumentHighlight] = []
    import re

    pattern = re.compile(
        r"(?<![А-ЯЁа-яёA-Za-z_\d])" + re.escape(word) + r"(?![А-ЯЁа-яёA-Za-z_\d])",
        re.IGNORECASE | re.UNICODE,
    )
    for line_idx, line_text in enumerate(content.splitlines()):
        for m in pattern.finditer(line_text):
            highlights.append(
                DocumentHighlight(
                    range=Range(
                        start=Position(line=line_idx, character=m.start()),
                        end=Position(line=line_idx, character=m.end()),
                    ),
                    kind=DocumentHighlightKind.Text,
                )
            )
    return highlights if highlights else None


# ---------------------------------------------------------------------------
# Folding Ranges (#Область / Процедура / Если / Для / Попытка)
# ---------------------------------------------------------------------------
#
# Uses tree-sitter AST so multi-line conditions like
#   Если А = 1
#       Или Б = 2 Тогда          ← Тогда on different line than Если
# are correctly folded. Regex-based approach fails for these.
#
# #Область / #КонецОбласти are separate preprocessor nodes in the AST
# (not parent-child), so they are matched with a regex stack pass.

_REGION_PREPROC_OPEN_RE = _re.compile(r"^\s*#(?:Область|Region)\b", _re.IGNORECASE)
_REGION_PREPROC_CLOSE_RE = _re.compile(r"^\s*#(?:КонецОбласти|EndRegion)\b", _re.IGNORECASE)

# AST node types that map to code-fold ranges (start_point → end_point)
_FOLD_AST_TYPES = frozenset(
    {
        "procedure_definition",
        "function_definition",
        "if_statement",
        "while_statement",
        "for_statement",
        "for_each_statement",
        "try_statement",
    }
)


def _collect_ast_fold_ranges(node: Any, ranges: list[FoldingRange]) -> None:
    """Walk tree-sitter AST and collect folding ranges for block nodes."""
    if node.type in _FOLD_AST_TYPES:
        start = node.start_point[0]  # 0-based row
        end = node.end_point[0]
        if end > start:
            ranges.append(FoldingRange(start_line=start, end_line=end, kind=None))
    for child in node.children:
        _collect_ast_fold_ranges(child, ranges)


@server.feature(TEXT_DOCUMENT_FOLDING_RANGE)
def on_folding_range(
    ls: BslLanguageServer, params: FoldingRangeParams
) -> list[FoldingRange] | None:
    """Return folding ranges for BSL block structures using the AST."""
    uri = params.text_document.uri
    content = ls._doc_get(uri, "")
    if not content:
        return None

    # 1. AST-based ranges (handles multi-line conditions correctly)
    ranges = _cached_folding_ranges(ls, uri, content) or []

    # 2. #Область / #КонецОбласти — preprocessor nodes are siblings in AST,
    #    so match them with a line-by-line stack pass (faster than AST walk).
    lines = content.splitlines()
    region_stack: list[int] = []
    for idx, line in enumerate(lines):
        if _REGION_PREPROC_OPEN_RE.match(line):
            region_stack.append(idx)
        elif _REGION_PREPROC_CLOSE_RE.match(line) and region_stack:
            start = region_stack.pop()
            if idx > start:
                ranges.append(
                    FoldingRange(
                        start_line=start,
                        end_line=idx,
                        kind=FoldingRangeKind.Region,
                    )
                )

    return ranges if ranges else None


# ---------------------------------------------------------------------------
# Semantic Tokens (syntax highlighting via LSP)
# ---------------------------------------------------------------------------

# Token types (indices must match the legend order)
_ST_KEYWORD = 0
_ST_FUNCTION = 1
_ST_VARIABLE = 2
_ST_STRING = 3
_ST_NUMBER = 4
_ST_COMMENT = 5
_ST_OPERATOR = 6

_SEMANTIC_LEGEND = SemanticTokensLegend(
    token_types=["keyword", "function", "variable", "string", "number", "comment", "operator"],
    token_modifiers=["declaration", "definition", "readonly", "static", "deprecated"],
)

# Line-start preprocessor (same scope as TextMate keyword.other.preprocessor.bsl)
_ST_PREPROCESSOR_LINE_RE = _re.compile(
    r"^\s*#("
    r"Если|If|ИначеЕсли|ElsIf|Иначе|Else|КонецЕсли|EndIf|"
    r"Область|Region|КонецОбласти|EndRegion|"
    r"Использовать|Use|Удаление|Delete|КонецУдаления|EndDelete|"
    r"Вставка|Insert|КонецВставки|EndInsert"
    r")\b",
    _re.IGNORECASE | _re.UNICODE,
)


@server.feature(
    TEXT_DOCUMENT_SEMANTIC_TOKENS_FULL,
    SemanticTokensLegend(
        token_types=_SEMANTIC_LEGEND.token_types,
        token_modifiers=_SEMANTIC_LEGEND.token_modifiers,
    ),
)
def on_semantic_tokens_full(
    ls: BslLanguageServer, params: SemanticTokensParams
) -> SemanticTokens | None:
    """Return semantic tokens for the entire document."""
    uri = params.text_document.uri
    content = ls._doc_get(uri, "")
    if not content:
        return None

    from onec_hbk_bsl.analysis.formatter_tokens import FormatToken, format_tokens  # noqa: PLC0415

    codec = ls.workspace.position_codec
    lines = content.splitlines()
    lexical_tokens: list[FormatToken] = []
    for token in format_tokens(content):
        if token.type != "PREPROCESSOR":
            lexical_tokens.append(token)
            continue
        directive = _ST_PREPROCESSOR_LINE_RE.match(token.text)
        if directive is None:
            continue
        lexical_tokens.append(
            FormatToken("PREPROCESSOR_KEYWORD", directive.group(), token.line, token.column)
        )
        lexical_tokens.extend(
            FormatToken(
                part.type, part.text, token.line, token.column + directive.end() + part.column
            )
            for part in format_tokens(token.text[directive.end() :])
        )
    data: list[int] = []
    prev_line = 0
    prev_start = 0

    prev_source_start = 0

    def _emit(line: int, start: int, text: str, token_type: int) -> None:
        nonlocal prev_line, prev_start, prev_source_start
        # Tokens are ordered and disjoint. Convert only the new span, so a long
        # line does not require rescanning its growing prefix for every token.
        source_start = prev_source_start if line == prev_line else 0
        client_start = (prev_start if line == prev_line else 0) + codec.client_num_units(
            lines[line][source_start:start]
        )
        delta_line = line - prev_line
        delta_start = client_start if delta_line > 0 else client_start - prev_start
        data.extend([delta_line, delta_start, codec.client_num_units(text), token_type, 0])
        prev_line = line
        prev_start = client_start
        prev_source_start = start

    # The existing scanner owns strings, escaped quotes, multiline continuations
    # and comments, so each lexical span can have only one semantic token.
    for offset, token in enumerate(lexical_tokens):
        line = token.line - 1
        token_type = None
        if token.type.endswith("_KEYWORD"):
            token_type = _ST_KEYWORD
        elif token.type in {'"', "string_content", "|", "DATETIME"}:
            token_type = _ST_STRING
        elif token.type == "LINE_COMMENT":
            token_type = _ST_COMMENT
        elif token.type == "number":
            token_type = _ST_NUMBER
        elif (
            token.type == "identifier"
            and offset + 1 < len(lexical_tokens)
            and lexical_tokens[offset + 1].type == "("
        ):
            token_type = _ST_FUNCTION
        if token_type is not None:
            _emit(line, token.column, token.text, token_type)

    if not data:
        return None
    return SemanticTokens(data=data)


# ---------------------------------------------------------------------------
# Inlay Hints (parameter name hints at call sites)
# ---------------------------------------------------------------------------


@server.feature(TEXT_DOCUMENT_INLAY_HINT)
def on_inlay_hint(ls: BslLanguageServer, params: InlayHintParams) -> list[InlayHint] | None:
    """Show parameter name hints at function call sites."""
    uri = params.text_document.uri
    content = ls._doc_get(uri, "")
    if not content:
        return None
    try:
        index = ls.symbol_index_for_path(_uri_to_path(uri))
    except ValueError:
        logger.debug("LSP: skipping inlay hints outside workspace: %s", uri)
        return None

    context = _get_lsp_document_context(ls, uri, content)
    if context is None or context.snapshot.root_node is None:
        return None

    requested_range = params.range
    lines = content.splitlines()
    codec = ls.workspace.position_codec
    hints: list[InlayHint] = []
    pending = [context.snapshot.root_node]
    while pending:
        node = pending.pop()
        if (
            node.end_point[0] < requested_range.start.line
            or node.start_point[0] > requested_range.end.line
        ):
            continue
        pending.extend(reversed(node.named_children))
        if node.type != "method_call":
            continue
        name = node.child_by_field_name("name")
        arguments = node.child_by_field_name("arguments")
        if name is None or arguments is None:
            continue
        syms = index.find_symbol(name.text.decode("utf-8"), limit=1)
        if not syms:
            continue
        signature = syms[0].get("signature") or ""
        param_match = _re.search(r"\(([^)]*)\)", signature)
        if param_match is None:
            continue
        param_names = [
            parameter_name_from_declaration_fragment(fragment)
            for fragment in split_commas_outside_double_quotes(param_match.group(1))
            if fragment.strip()
        ]
        call_arguments = (
            child
            for child in arguments.named_children
            if child.type in {"expression", "omitted_argument"}
        )
        for param_name, argument in zip(param_names, call_arguments, strict=False):
            if argument.type == "omitted_argument" or not param_name:
                continue
            if param_name.casefold() == argument.text.decode("utf-8").strip().casefold():
                continue
            line, byte_column = argument.start_point
            character = codec.client_num_units(
                lines[line].encode("utf-8")[:byte_column].decode("utf-8")
            )
            position_key = (line, character)
            if not (
                (requested_range.start.line, requested_range.start.character)
                <= position_key
                <= (requested_range.end.line, requested_range.end.character)
            ):
                continue
            hints.append(
                InlayHint(
                    position=Position(line=line, character=character),
                    label=f"{param_name}:",
                    kind=InlayHintKind.Parameter,
                    padding_right=True,
                )
            )

    return hints if hints else None


# ---------------------------------------------------------------------------
# Signature Help (parameter list on call sites)
# ---------------------------------------------------------------------------


def _count_commas_outside_strings(text: str) -> int:
    """Count commas not inside double-quoted string literals."""
    in_string = False
    commas = 0
    i = 0
    while i < len(text):
        ch = text[i]
        if in_string:
            if ch == '"':
                in_string = False
            i += 1
            continue
        if ch == '"':
            in_string = True
        elif ch == ",":
            commas += 1
        i += 1
    return commas


def _parse_signature_params(sig: str | None) -> list[str]:
    if not sig:
        return []
    m = _re.search(r"\(([^)]*)\)", sig)
    if not m:
        return []
    inside = m.group(1).strip()
    if not inside:
        return []
    return [p.strip() for p in split_commas_outside_double_quotes(inside) if p.strip()]


def _param_label(param: str) -> str:
    return parameter_name_from_declaration_fragment(param)


@server.feature(TEXT_DOCUMENT_SIGNATURE_HELP)
def on_signature_help(ls: BslLanguageServer, params: SignatureHelpParams) -> SignatureHelp | None:
    """Show signature and active parameter for the call under the cursor."""
    uri = params.text_document.uri
    index = ls.symbol_index_for_path(_uri_to_path(uri))
    content = ls._doc_get(uri, "")
    if not content:
        return None

    pos = params.position
    lines = content.splitlines()
    if pos.line >= len(lines):
        return None

    line_text = lines[pos.line]
    cursor_char = min(pos.character, len(line_text))
    before_cursor = line_text[:cursor_char]

    # Find the last simple call name directly before the cursor on the same line.
    call_re = _re.compile(r"([А-ЯЁа-яёA-Za-z_]\w*)\s*\(")
    matches = list(call_re.finditer(before_cursor))
    if not matches:
        return None
    m = matches[-1]
    func_name = m.group(1)
    open_paren_idx = m.end() - 1  # points to '('

    args_before = line_text[open_paren_idx + 1 : cursor_char]
    comma_count = _count_commas_outside_strings(args_before)
    active_param = comma_count

    # Resolve signature (workspace first, then platform API).
    sym = index.find_symbol(func_name, limit=1)
    signature_text: str | None = None
    doc: str | None = None
    if sym:
        signature_text = sym[0].get("signature") or ""
        doc = sym[0].get("doc_comment") or None
    else:
        api_method = ls.platform_api.find_global(func_name)
        if api_method:
            signature_text = getattr(api_method, "signature", None) or ""
            doc = getattr(api_method, "description", None) or None

    param_defs = _parse_signature_params(signature_text)
    param_labels = [_param_label(p) for p in param_defs]
    param_labels = [pl for pl in param_labels if pl]
    param_infos = [ParameterInformation(label=pl) for pl in param_labels]

    if param_infos:
        active_param = min(max(active_param, 0), len(param_infos) - 1)
    else:
        active_param = 0

    signature_info = SignatureInformation(
        label=f"{func_name}",
        documentation=doc or None,
        parameters=param_infos or None,
        active_parameter=active_param,
    )

    return SignatureHelp(
        signatures=[signature_info],
        active_signature=0,
        active_parameter=active_param,
    )


# ---------------------------------------------------------------------------
# Code Actions (quick fixes from diagnostics)
# ---------------------------------------------------------------------------

# Map diagnostic code → fix description
# ---------------------------------------------------------------------------
# Reverse BSLLS name map: BSL code → BSLLS name (for suppression comments)
# ---------------------------------------------------------------------------


def _build_code_to_bslls() -> dict[str, str]:
    try:
        from onec_hbk_bsl.analysis.diagnostics import _BSLLS_NAME_TO_CODE

        result: dict[str, str] = {}
        for name, code in _BSLLS_NAME_TO_CODE.items():
            if code not in result:
                result[code] = name
        return result
    except Exception:
        return {}


_CODE_TO_BSLLS_NAME: dict[str, str] = _build_code_to_bslls()


def _fix_bsl024_space_after_double_slash(line: str) -> str | None:
    """
    Insert a space after ``//`` when BSL024 would fire (same conditions as the rule).

    Returns the full replacement line, or None if no fix applies.
    """
    from onec_hbk_bsl.analysis.diagnostic.diagnostic_runtime.rules import (
        bsl024_find_report_comment_col,
    )

    col = bsl024_find_report_comment_col(line)
    if col is None:
        return None
    return line[: col + 2] + " " + line[col + 2 :]


def _selection_range_is_empty(rng: Range) -> bool:
    return rng.start.line == rng.end.line and rng.start.character == rng.end.character


def _line_indent(line: str) -> str:
    return line[: len(line) - len(line.lstrip())]


def _selected_text_from_range(lines: list[str], rng: Range) -> str:
    start_line = int(rng.start.line)
    end_line = int(rng.end.line)
    start_char = int(rng.start.character)
    end_char = int(rng.end.character)
    if start_line < 0 or start_line >= len(lines) or end_line < start_line:
        return ""
    if end_line >= len(lines):
        end_line = len(lines) - 1
        end_char = len(lines[end_line])
    if start_line == end_line:
        return lines[start_line][start_char:end_char]
    selected = [lines[start_line][start_char:]]
    selected.extend(lines[start_line + 1 : end_line])
    if end_char > 0:
        selected.append(lines[end_line][:end_char])
    return "\n".join(selected)


def _build_extract_procedure_action(
    ls: BslLanguageServer,
    uri: str,
    content: str,
    rng: Range,
) -> CodeAction | None:
    if not content or _selection_range_is_empty(rng):
        return None
    lines = content.splitlines()
    selected = _selected_text_from_range(lines, rng).strip("\n")
    if not selected.strip():
        return None

    start_line = int(rng.start.line)
    context = _get_lsp_document_context(
        ls,
        uri,
        content,
        allow_sync_build=_allow_sync_local_scope_parse(content),
        source_path=_uri_to_path(uri),
    )
    if context is None or getattr(context.tree, "root_node", None) is None:
        return None
    proc_node = _find_proc_at_line(context.tree.root_node, start_line)
    if proc_node is None:
        return None

    insert_line = min(proc_node.end_point[0] + 1, len(lines))
    call_indent = _line_indent(lines[start_line]) if 0 <= start_line < len(lines) else ""
    body_lines = selected.splitlines()
    body_indent = _line_indent(body_lines[0]) if body_lines else ""
    if body_indent and all(
        (not line.strip()) or line.startswith(body_indent) for line in body_lines
    ):
        body_lines = [
            line[len(body_indent) :] if line.startswith(body_indent) else line
            for line in body_lines
        ]
    body = "\n".join(f"\t{line}" if line.strip() else "" for line in body_lines)
    procedure_name = "ИзвлеченныйФрагмент"
    procedure_text = f"\nПроцедура {procedure_name}()\n{body}\nКонецПроцедуры\n"

    return CodeAction(
        title="Извлечь в процедуру",
        kind=CodeActionKind.RefactorExtract,
        edit=WorkspaceEdit(
            changes={
                uri: [
                    TextEdit(range=rng, new_text=f"{call_indent}{procedure_name}();"),
                    TextEdit(
                        range=Range(
                            start=Position(line=insert_line, character=0),
                            end=Position(line=insert_line, character=0),
                        ),
                        new_text=procedure_text,
                    ),
                ]
            }
        ),
    )


def _build_extract_function_action(
    ls: BslLanguageServer,
    uri: str,
    content: str,
    rng: Range,
) -> CodeAction | None:
    if not content or _selection_range_is_empty(rng):
        return None
    lines = content.splitlines()
    selected = _selected_text_from_range(lines, rng).strip()
    if not selected or "\n" in selected or selected.endswith(";"):
        return None

    start_line = int(rng.start.line)
    context = _get_lsp_document_context(
        ls,
        uri,
        content,
        allow_sync_build=_allow_sync_local_scope_parse(content),
        source_path=_uri_to_path(uri),
    )
    if context is None or getattr(context.tree, "root_node", None) is None:
        return None
    proc_node = _find_proc_at_line(context.tree.root_node, start_line)
    if proc_node is None:
        return None

    insert_line = min(proc_node.end_point[0] + 1, len(lines))
    function_name = "ИзвлеченнаяФункция"
    function_text = f"\nФункция {function_name}()\n\tВозврат {selected};\nКонецФункции\n"
    return CodeAction(
        title="Извлечь в функцию",
        kind=CodeActionKind.RefactorExtract,
        edit=WorkspaceEdit(
            changes={
                uri: [
                    TextEdit(range=rng, new_text=f"{function_name}()"),
                    TextEdit(
                        range=Range(
                            start=Position(line=insert_line, character=0),
                            end=Position(line=insert_line, character=0),
                        ),
                        new_text=function_text,
                    ),
                ]
            }
        ),
    )


@server.feature(TEXT_DOCUMENT_CODE_ACTION)
def on_code_action(ls: BslLanguageServer, params: CodeActionParams) -> list[CodeAction] | None:
    """
    Возвращает действия быстрого исправления для диагностик в указанном диапазоне.

    Для каждой диагностики предлагается:
    1. Игнорировать строку — добавляет // noqa: BSLxxx в конец строки
    2. Игнорировать правило в блоке — оборачивает строку // BSLLS:Name-off / -on
    3. Игнорировать правило во всём файле — добавляет // BSLLS:Name-off в начало файла
    Дополнительно: Переформатировать документ (если он не в нормальной форме)
    """
    actions: list[CodeAction] = []
    uri = params.text_document.uri
    content = ls._doc_get(uri, "")
    doc_lines = content.splitlines()

    if content and isinstance(params.range, Range):
        extract_action = _build_extract_procedure_action(ls, uri, content, params.range)
        if extract_action is not None:
            actions.append(extract_action)
        extract_function_action = _build_extract_function_action(ls, uri, content, params.range)
        if extract_function_action is not None:
            actions.append(extract_function_action)

    for diag in params.context.diagnostics:
        code = _internal_rule_code_from_lsp_diagnostic(diag)
        try:
            diag_line = int(diag.range.start.line)
        except (TypeError, ValueError):
            continue

        if 0 <= diag_line < len(doc_lines):
            line_text = doc_lines[diag_line]
            line_end_char = len(line_text)
            # Match diagnostic line indent (tabs/spaces as in source), not N spaces.
            pad = line_text[: len(line_text) - len(line_text.lstrip())]
            rule = get_rule(code)
            display_name = rule.description or rule.name or code

            # ── 1. Игнорировать строку (noqa) ──────────────────────────────
            # If the line already has a noqa comment, append the code to it.
            _noqa_existing = _re.search(r"//\s*noqa:\s*([\w,\s]+?)\s*$", line_text, _re.IGNORECASE)
            if _noqa_existing and code:
                _existing_codes = [c.strip() for c in _noqa_existing.group(1).split(",")]
                if code not in _existing_codes:
                    _new_comment = f"  // noqa: {', '.join(_existing_codes + [code])}"
                    actions.append(
                        CodeAction(
                            title=f"Добавить {code} к noqa-комментарию",
                            kind=CodeActionKind.QuickFix,
                            diagnostics=[diag],
                            edit=WorkspaceEdit(
                                changes={
                                    uri: [
                                        TextEdit(
                                            range=Range(
                                                start=Position(
                                                    line=diag_line, character=_noqa_existing.start()
                                                ),
                                                end=Position(
                                                    line=diag_line, character=line_end_char
                                                ),
                                            ),
                                            new_text=_new_comment,
                                        )
                                    ]
                                }
                            ),
                        )
                    )
            else:
                noqa_suffix = f"  // noqa: {code}" if code else "  // noqa"
                noqa_title = (
                    f"Игнорировать строку — {display_name}"
                    if display_name != code
                    else f"Игнорировать строку ({code})"
                )
                actions.append(
                    CodeAction(
                        title=noqa_title,
                        kind=CodeActionKind.QuickFix,
                        diagnostics=[diag],
                        edit=WorkspaceEdit(
                            changes={
                                uri: [
                                    TextEdit(
                                        range=Range(
                                            start=Position(line=diag_line, character=line_end_char),
                                            end=Position(line=diag_line, character=line_end_char),
                                        ),
                                        new_text=noqa_suffix,
                                    )
                                ]
                            }
                        ),
                    )
                )

            # ── 2. Обернуть правило BSLLS-off / -on ────────────────────────
            bslls_name = _CODE_TO_BSLLS_NAME.get(code)
            if bslls_name:
                insert_before = Position(line=diag_line, character=0)
                # For the last line of the file, append to the current line
                if diag_line + 1 >= len(doc_lines):
                    after_range = Range(
                        start=Position(line=diag_line, character=line_end_char),
                        end=Position(line=diag_line, character=line_end_char),
                    )
                    after_new_text = f"\n{pad}// BSLLS:{bslls_name}-on"
                else:
                    after_range = Range(
                        start=Position(line=diag_line + 1, character=0),
                        end=Position(line=diag_line + 1, character=0),
                    )
                    after_new_text = f"{pad}// BSLLS:{bslls_name}-on\n"
                actions.append(
                    CodeAction(
                        title=f"Отключить «{display_name}» для этой строки (BSLLS-off/on)",
                        kind=CodeActionKind.QuickFix,
                        diagnostics=[diag],
                        edit=WorkspaceEdit(
                            changes={
                                uri: [
                                    TextEdit(
                                        range=Range(start=insert_before, end=insert_before),
                                        new_text=f"{pad}// BSLLS:{bslls_name}-off\n",
                                    ),
                                    TextEdit(range=after_range, new_text=after_new_text),
                                ]
                            }
                        ),
                    )
                )

                # ── 3. Отключить правило во всём файле ─────────────────────
                actions.append(
                    CodeAction(
                        title=f"Отключить «{display_name}» в этом файле (BSLLS-off)",
                        kind=CodeActionKind.QuickFix,
                        diagnostics=[diag],
                        edit=WorkspaceEdit(
                            changes={
                                uri: [
                                    TextEdit(
                                        range=Range(
                                            start=Position(line=0, character=0),
                                            end=Position(line=0, character=0),
                                        ),
                                        new_text=f"// BSLLS:{bslls_name}-off\n",
                                    )
                                ]
                            }
                        ),
                    )
                )

            # ── BSL065: вставить блок описания экспортного метода ─────────────
            if code == "BSL065":
                doc_fix = _generate_doc_comment_at_line(ls, uri, content, diag_line)
                if doc_fix:
                    actions.append(
                        CodeAction(
                            title="Вставить описание экспортного метода (// …)",
                            kind=CodeActionKind.QuickFix,
                            diagnostics=[diag],
                            edit=WorkspaceEdit(
                                changes={
                                    uri: [
                                        TextEdit(
                                            range=Range(
                                                start=Position(line=diag_line, character=0),
                                                end=Position(line=diag_line, character=0),
                                            ),
                                            new_text=doc_fix,
                                        )
                                    ]
                                }
                            ),
                        )
                    )

            # ── BSL024: пробел после // (как в правиле SpaceAtStartComment) ──
            if code == "BSL024":
                fixed_line = _fix_bsl024_space_after_double_slash(line_text)
                if fixed_line is not None and fixed_line != line_text:
                    actions.append(
                        CodeAction(
                            title="Вставить пробел после «//» (BSL024)",
                            kind=CodeActionKind.QuickFix,
                            diagnostics=[diag],
                            edit=WorkspaceEdit(
                                changes={
                                    uri: [
                                        TextEdit(
                                            range=Range(
                                                start=Position(line=diag_line, character=0),
                                                end=Position(
                                                    line=diag_line, character=line_end_char
                                                ),
                                            ),
                                            new_text=fixed_line,
                                        )
                                    ]
                                }
                            ),
                        )
                    )

    # ── 4. Сгенерировать комментарий к методу ──────────────────────────────
    try:
        cursor_line = int(params.range.start.line)
    except (TypeError, ValueError, AttributeError):
        cursor_line = -1
    if 0 <= cursor_line < len(doc_lines):
        doc_block = _generate_doc_comment_at_line(ls, uri, content, cursor_line)
        if doc_block:
            actions.append(
                CodeAction(
                    title="Сгенерировать комментарий к методу",
                    kind=CodeActionKind.RefactorRewrite,
                    edit=WorkspaceEdit(
                        changes={
                            uri: [
                                TextEdit(
                                    range=Range(
                                        start=Position(line=cursor_line, character=0),
                                        end=Position(line=cursor_line, character=0),
                                    ),
                                    new_text=doc_block,
                                )
                            ]
                        }
                    ),
                )
            )

    # ── 5. Переформатировать документ (если есть что форматировать) ────────
    if content:
        try:
            from onec_hbk_bsl.analysis.formatter import default_formatter

            if (
                _formatting_allowed(uri)
                and (formatted := default_formatter.format(content)) != content
            ):
                actions.append(
                    CodeAction(
                        title="Переформатировать документ",
                        kind=CodeActionKind.SourceFixAll,
                        edit=WorkspaceEdit(
                            changes={uri: [_document_formatting_edit(content, formatted)]}
                        ),
                    )
                )
        except Exception:
            pass

    return actions if actions else None


# ---------------------------------------------------------------------------
# Selection Range (Shift+Alt+→ smart expand)
# ---------------------------------------------------------------------------

# BSL block openers → their matching closers (lowercase)
_BLOCK_PAIRS: dict[str, str] = {
    "процедура": "конецпроцедуры",
    "функция": "конецфункции",
    "если": "конецесли",
    "для": "конеццикла",
    "пока": "конеццикла",
    "попытка": "конецпопытки",
    "procedure": "endprocedure",
    "function": "endfunction",
    "if": "endif",
    "for": "enddo",
    "while": "enddo",
    "try": "endtry",
}
_BLOCK_OPENERS = frozenset(_BLOCK_PAIRS)
_BLOCK_CLOSERS = frozenset(_BLOCK_PAIRS.values())


def _first_word(line: str) -> str:
    """Return first identifier on the line, lowercased."""
    m = _re.match(r"[^\S\n]*([А-ЯЁа-яёA-Za-z_][А-ЯЁа-яёA-Za-z0-9_]*)", line)
    return m.group(1).lower() if m else ""


def _build_selection_range(lines: list[str], cursor_line: int) -> SelectionRange | None:
    """
    Return a chain of SelectionRange nodes for the cursor position:
      word → current line → enclosing block → outer block → …
    """
    n = len(lines)
    if cursor_line >= n:
        return None

    ranges: list[tuple[int, int]] = []

    # 1. Current line (inner-most range)
    ranges.append((cursor_line, cursor_line))

    # 2. Walk outward: find enclosing blocks using a stack
    #    We scan from line 0 upward to cursor to build nesting stack,
    #    then from cursor downward to find matching closers.
    stack: list[int] = []  # line numbers of openers above cursor
    for i in range(cursor_line):
        fw = _first_word(lines[i])
        if fw in _BLOCK_OPENERS:
            stack.append(i)
        elif fw in _BLOCK_CLOSERS and stack:
            stack.pop()

    # stack now contains unmatched openers (innermost last)
    for opener_line in reversed(stack):
        opener_fw = _first_word(lines[opener_line])
        closer_kw = _BLOCK_PAIRS.get(opener_fw, "")
        # Find the matching closer after cursor
        depth = 0
        closer_line = None
        for j in range(opener_line + 1, n):
            fw = _first_word(lines[j])
            if fw == opener_fw:
                depth += 1
            elif fw == closer_kw:
                if depth == 0:
                    closer_line = j
                    break
                depth -= 1
        if closer_line is not None:
            ranges.append((opener_line, closer_line))

    if not ranges:
        return None

    # Build chain from innermost → outermost
    result: SelectionRange | None = None
    for start_l, end_l in reversed(ranges):
        end_char = len(lines[end_l]) if end_l < n else 0
        r = Range(
            start=Position(line=start_l, character=0),
            end=Position(line=end_l, character=end_char),
        )
        result = SelectionRange(range=r, parent=result)

    return result


@server.feature(TEXT_DOCUMENT_SELECTION_RANGE)
def on_selection_range(
    ls: BslLanguageServer, params: SelectionRangeParams
) -> list[SelectionRange] | None:
    """Return BSL-aware selection ranges for each requested position."""
    doc = ls.workspace.get_text_document(params.text_document.uri)
    lines = doc.source.splitlines() if doc.source else []
    if not lines:
        return None

    result: list[SelectionRange] = []
    for pos in params.positions:
        sr = _build_selection_range(lines, pos.line)
        if sr:
            result.append(sr)

    return result if result else None


# ---------------------------------------------------------------------------
# Custom BSL requests (used by VSCode extension commands)
# ---------------------------------------------------------------------------


def _node_to_dict(node: object, depth: int = 0, max_depth: int = 12) -> dict:
    """Recursively convert a tree-sitter node to a JSON-serialisable dict."""
    text = getattr(node, "text", "") or ""
    if isinstance(text, bytes):
        text = text.decode("utf-8", errors="replace")
    result: dict = {
        "type": getattr(node, "type", "unknown"),
        "text": text[:200],
        "start": list(getattr(node, "start_point", (0, 0))),
        "end": list(getattr(node, "end_point", (0, 0))),
    }
    children = list(getattr(node, "children", []))
    if depth < max_depth:
        if children:
            result["children"] = [_node_to_dict(c, depth + 1, max_depth) for c in children]
    else:
        if children:
            result["children_truncated"] = len(children)
    return result


@server.feature("bsl/parseTree")
def on_bsl_parse_tree(ls: BslLanguageServer, params: dict) -> dict:  # type: ignore[type-arg]
    """Return the AST of a document as a JSON-serialisable dict."""
    uri = params.get("uri", "")
    content = ls._doc_get(uri)
    if content is None:
        try:
            content = Path(_uri_to_path(uri)).read_text(encoding="utf-8-sig", errors="replace")
        except Exception as exc:
            return {"uri": uri, "tree": None, "error": str(exc)}
    try:
        context = _get_lsp_document_context(ls, uri, content)
        root = context.snapshot.root_node if context is not None else None
        return {"uri": uri, "tree": _node_to_dict(root), "error": None}
    except Exception as exc:
        return {"uri": uri, "tree": None, "error": str(exc)}


@server.feature("bsl/status")
def on_bsl_status(ls: BslLanguageServer, params: object) -> dict:  # type: ignore[type-arg]
    """Return index statistics for the status bar."""
    return _status_payload(ls)


@server.feature("bsl/reindexWorkspace")
def on_bsl_reindex_workspace(ls: BslLanguageServer, params: dict) -> dict:  # type: ignore[type-arg]
    """Re-index the entire workspace (triggered from VSCode command)."""
    root = params.get("root", "")
    if not root or not Path(root).is_dir():
        return {"success": False, "error": f"Invalid root: {root}"}
    try:
        entry = ls.workspace_entry_for_path(root)
    except ValueError as exc:
        return {"success": False, "error": str(exc)}
    if entry.index_mode == "off" or (not ls._workspace_initialized and ls.index_mode == "off"):
        return {"success": False, "error": "Workspace index is disabled (index-mode=off)"}

    import threading

    def _do() -> None:
        try:
            state = entry.state
            context = state.snapshot()
            context.indexer.index_workspace(root, force=True)
            revisions = state.mark_index_changed(
                expected_index=context.symbol_index,
                metadata_changed=True,
            )
            if revisions is not None:
                _refresh_open_document_diagnostics(ls)
            logger.info("LSP: reindex complete for %s", root)
        except Exception as exc:
            logger.error("LSP: reindex failed: %s", exc)

    threading.Thread(target=_do, daemon=True).start()
    return {"success": True, "started": True, "indexing": True}


@server.feature("bsl/reindexFile")
def on_bsl_reindex_file(ls: BslLanguageServer, params: dict) -> dict:  # type: ignore[type-arg]
    """Re-index a single file (triggered from VSCode command)."""
    file_path = params.get("filePath", "")
    if not file_path or not Path(file_path).is_file():
        return {"success": False, "error": f"File not found: {file_path}"}
    try:
        state = ls.workspace_state_for_path(file_path)
        context = state.snapshot()
        context.indexer.index_file(file_path)
        state.mark_index_changed(expected_index=context.symbol_index)
        return {"success": True}
    except Exception as exc:
        return {"success": False, "error": str(exc)}


# ---------------------------------------------------------------------------
# Server startup
# ---------------------------------------------------------------------------


def start_lsp_server() -> None:
    """Start the BSL LSP server on stdio (called from __main__)."""
    logger.info("Starting BSL LSP server (pygls) on stdio")
    server.start_io()
