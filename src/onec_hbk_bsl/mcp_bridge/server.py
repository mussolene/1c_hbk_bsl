"""
FastMCP server exposing BSL analysis tools to Claude.

Tools
-----
bsl_status          — index health check
bsl_find_symbol     — search symbols by name
bsl_file_symbols    — list all symbols in a file
bsl_callers         — who calls a given function
bsl_callees         — what a function calls
bsl_diagnostics     — full DiagnosticEngine + optional BSL-DEAD (include_unused)
bsl_definition      — find definition location(s)
bsl_index_file      — force-reindex a single file
bsl_hover           — symbol signature + doc comment
bsl_references      — all definitions + call sites for a symbol
bsl_read_file       — read file or line range
bsl_search          — text / symbol search across workspace
bsl_format          — format a BSL file using built-in formatter
bsl_rename          — rename symbol across workspace (applies to files)
bsl_fix             — apply auto-fixes to a file (trailing ws, tabs, etc.)
bsl_workspace_scan  — list BSL files + quick metrics for a directory
bsl_meta_object     — 1C config metadata: attributes/TS/forms for an object
bsl_meta_collection — list objects in a 1C global collection (Справочники, etc.)
bsl_meta_index      — trigger metadata re-indexing from XML config export (+ kind registry snapshot)

Contract
--------
Responses are **assistant-oriented context** (summaries, snippets, navigation). They are
**not** a substitute for the tree-sitter CST used inside
the analyzer for diagnostics and formatting; do not treat MCP payloads as an alternate
“code model” for rule correctness.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import threading
from contextlib import asynccontextmanager
from functools import partial, wraps
from inspect import signature
from pathlib import Path
from typing import Annotated, Final

from mcp.server.fastmcp import FastMCP

from onec_hbk_bsl.analysis.call_graph import build_call_graph
from onec_hbk_bsl.analysis.diagnostic.i18n import get_rule
from onec_hbk_bsl.analysis.diagnostics import (
    RULE_METADATA,
    DiagnosticEngine,
    normalize_rule_code_set,
)
from onec_hbk_bsl.analysis.fix_engine import apply_fixes as _apply_fixes
from onec_hbk_bsl.analysis.formatter import default_formatter
from onec_hbk_bsl.analysis.lsp_positions import utf16_len
from onec_hbk_bsl.analysis.rename_plan import (
    RenameRefused,
    build_rename_plan,
    commit_rename_plan,
)
from onec_hbk_bsl.cli.config import ResolvedConfig, load_config, resolve_config
from onec_hbk_bsl.indexer.db_path import resolve_index_db_path
from onec_hbk_bsl.indexer.metadata_registry import defs_snapshot
from onec_hbk_bsl.indexer.symbol_index import SymbolIndex
from onec_hbk_bsl.mcp_bridge.diagnostic_output import (
    CompactDiagnostics,
    diagnostic_file_revision,
    filter_diagnostic_rows,
)
from onec_hbk_bsl.mcp_bridge.runtime import McpRuntime
from onec_hbk_bsl.parser.bsl_parser import BslParser

logger = logging.getLogger(__name__)

# MCP JSON contract version — response shape for clients.
# Tool payloads are for assistant context; lint/format correctness uses CST in analysis/.
MCP_CONTRACT_VERSION = "0.5.0"

# ---------------------------------------------------------------------------
# Shared state
# ---------------------------------------------------------------------------

_WORKSPACE = str(Path(os.environ.get("WORKSPACE_ROOT", os.getcwd())).resolve())
_ALLOWED_WORKSPACE_ROOTS: Final[tuple[Path, ...]] = (Path(_WORKSPACE),)

# tree_sitter.Parser is not thread-safe — one BslParser per thread (free-threading safe).
_parser_tls = threading.local()


class WorkspacePathError(ValueError):
    """Stable MCP error for paths outside the startup workspace allowlist."""

    code = "workspace_path_denied"

    def __init__(self, requested_path: str) -> None:
        super().__init__("Path is outside the allowed workspace")
        self.requested_path = requested_path

    def as_response(self) -> dict[str, dict[str, str]]:
        return {
            "error": {
                "code": self.code,
                "message": str(self),
                "path": self.requested_path,
            }
        }


def _is_within(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
    except ValueError:
        return False
    return True


def _resolve_existing_or_parent(path: Path) -> Path:
    if path.exists() or path.is_symlink():
        return path.resolve(strict=False)
    return path.parent.resolve(strict=False) / path.name


def _resolve_workspace_root(
    workspace_root: str | None = None, *, startup_root: str | None = None
) -> str:
    default_root = startup_root or _WORKSPACE
    allowed_roots = (Path(startup_root),) if startup_root is not None else _ALLOWED_WORKSPACE_ROOTS
    requested = workspace_root or default_root
    raw = Path(requested)
    if not raw.is_absolute():
        raw = Path(default_root) / raw

    lexical = Path(os.path.abspath(raw))
    if not any(_is_within(lexical, root) for root in allowed_roots):
        raise WorkspacePathError(str(requested))

    resolved = _resolve_existing_or_parent(lexical)
    if not any(_is_within(resolved, root) for root in allowed_roots):
        raise WorkspacePathError(str(requested))
    return str(resolved)


def _resolve_mcp_config(
    workspace_root: str | None = None,
    *,
    startup_root: str | None = None,
    select: str | None = None,
    ignore: str | None = None,
    indent_size: int | None = None,
    insert_spaces: bool | None = None,
) -> ResolvedConfig:
    """Resolve MCP tool options through the shared configuration pipeline."""
    root = _resolve_workspace_root(workspace_root, startup_root=startup_root)
    explicit: dict[str, object] = {}
    if select is not None and select.strip():
        explicit["select"] = normalize_rule_code_set(select.split(","))
    if ignore is not None and ignore.strip():
        explicit["ignore"] = normalize_rule_code_set(ignore.split(","))
    if indent_size is not None:
        explicit["indent_size"] = indent_size
    if insert_spaces is not None:
        explicit["insert_spaces"] = insert_spaces
    return resolve_config(load_config(root), **explicit)


def _get_parser() -> BslParser:
    p: BslParser | None = getattr(_parser_tls, "parser", None)
    if p is None:
        p = BslParser()
        _parser_tls.parser = p
    return p


def _mcp_diagnostic_list(issues: list[object]) -> list[dict]:
    """JSON diagnostics aligned with LSP: internal ``code`` + ``rule_name`` (BSLLS-style)."""
    return [d.to_dict(include_rule_name=True) for d in issues]


def _mcp_unused_diagnostics(file_path: str, idx: SymbolIndex) -> list[dict]:
    """
    Optional BSL-DEAD items (non-export symbols with no callers), same semantics as LSP.

    Requires a populated index; empty list if nothing unused.
    """
    out: list[dict] = []
    try:
        for sym in idx.find_unused_symbols(file_path):
            name = sym.get("name", "")
            line = int(sym.get("line", 1))
            char = int(sym.get("character", 0))
            end_char = char + utf16_len(name)
            msg = f"Неиспользуемая функция или метод: «{name}»"
            out.append(
                {
                    "file": file_path,
                    "line": line,
                    "character": char,
                    "end_line": line,
                    "end_character": end_char,
                    "severity": "INFORMATION",
                    "code": "BSL-DEAD",
                    "message": msg,
                    "rule_name": get_rule("BSL-DEAD").name,
                    "source": "onec-hbk-bsl · BSL-DEAD",
                }
            )
    except Exception:
        logger.debug("MCP: unused diagnostics failed for %s", file_path, exc_info=True)
    return out


# ---------------------------------------------------------------------------
# MCP app factory
# ---------------------------------------------------------------------------


class _McpApp(FastMCP):
    def __init__(self, runtime: McpRuntime, **kwargs):
        super().__init__(**kwargs)
        self._runtime = runtime

    async def run_stdio_async(self) -> None:
        try:
            await super().run_stdio_async()
        finally:
            await asyncio.to_thread(self._runtime.close)

    def streamable_http_app(self):
        app = super().streamable_http_app()
        sdk_lifespan = app.router.lifespan_context

        @asynccontextmanager
        async def lifespan(asgi_app):
            try:
                async with sdk_lifespan(asgi_app) as state:
                    yield state
            finally:
                await asyncio.to_thread(self._runtime.close)

        # The SDK's low-level lifespan is per HTTP session. The pools belong to the ASGI app.
        app.router.lifespan_context = lifespan
        return app


def create_mcp_app(
    *, host: str = "127.0.0.1", port: int = 8000, workspace: str | None = None
) -> FastMCP:
    """Create and return the FastMCP application with all BSL tools registered."""
    runtime = McpRuntime(int(os.environ.get("MCP_INDEX_CACHE_LIMIT", "4")))
    diagnostic_pages = runtime.diagnostic_pages
    startup_root = str(Path(workspace).resolve()) if workspace is not None else None
    resolve_workspace = partial(_resolve_workspace_root, startup_root=startup_root)
    resolve_workspace_config = partial(_resolve_mcp_config, startup_root=startup_root)
    resolve_path = partial(_resolve_path, startup_root=startup_root)
    autoindex_task: asyncio.Task | None = None

    def workspace_db_path(workspace_root: str | None) -> str:
        if resolve_workspace_config(workspace_root).index_mode == "off":
            return ":memory:"
        path = resolve_index_db_path(resolve_workspace(workspace_root))
        return path if path == ":memory:" else str(Path(path).resolve())

    def get_workspace(workspace_root: str | None):
        return runtime.workspace(
            workspace_db_path(workspace_root),
            lambda: resolve_workspace_config(workspace_root).index_max_bytes,
        )

    def check_diagnostics(
        file_path: str,
        workspace_root: str | None,
        include_unused: bool,
        compact: CompactDiagnostics | None,
        *,
        select: str | None = None,
        ignore: str | None = None,
    ) -> dict:
        path = resolve_path(file_path, workspace_root=workspace_root)
        config = resolve_workspace_config(workspace_root, select=select, ignore=ignore)
        index = get_workspace(workspace_root).index

        def revision(settings: ResolvedConfig) -> tuple:
            return (
                diagnostic_file_revision(path),
                settings.select,
                settings.ignore,
                tuple(sorted(settings.engine_kwargs().items())),
                index.cache_revision(),
            )

        if compact is not None:
            index.wait_for_background_migration()
            request = (
                resolve_workspace(workspace_root),
                path,
                include_unused,
                compact.model_dump_json(exclude={"cursor"}),
            )
            before = revision(config)
            if compact.cursor is not None:
                return diagnostic_pages.next_page(path, compact.cursor, request, before)

        engine = DiagnosticEngine(
            parser=_get_parser(),
            symbol_index=index,
            select=set(config.select) if config.select is not None else None,
            ignore=set(config.ignore) if config.ignore is not None else None,
            **config.engine_kwargs(),
        )
        issues = engine.check_file(path)
        unused = _mcp_unused_diagnostics(path, index) if include_unused else []
        if compact is not None:
            rows = filter_diagnostic_rows(issues, unused, compact)
            if len(rows) > compact.page_size and before != revision(
                resolve_workspace_config(workspace_root, select=select, ignore=ignore)
            ):
                raise ValueError(
                    "Diagnostic inputs changed during analysis. Restart without a cursor."
                )
            return diagnostic_pages.first_page(path, rows, compact.page_size, request, before)

        diags = _mcp_diagnostic_list(issues)
        diags.extend(unused)
        return {
            "file_path": path,
            "count": len(diags),
            "has_errors": any(d.severity.name == "ERROR" for d in issues),
            "diagnostics": diags,
        }

    async def autoindex_workspace() -> None:
        assert startup_root is not None
        try:
            config = resolve_workspace_config()
            if config.index_mode == "off":
                return
            db_path = workspace_db_path(None)

            def index_empty_workspace() -> None:
                status = SymbolIndex.read_status(startup_root, config, db_path)
                if not status["ready"]:
                    get_workspace(None).get_indexer().index_workspace(startup_root)

            await runtime.run(index_empty_workspace, heavy=True, write_db=db_path)
        except Exception:
            logger.exception("MCP background indexing failed for %s", startup_root)

    def workspace_tool(
        *, heavy: bool = False, writes_index: bool = False, starts_index: bool = True
    ):
        def decorate(fn):
            bind = signature(fn).bind

            @wraps(fn)
            async def invoke(*args, **kwargs):
                nonlocal autoindex_task
                try:
                    write_db = None
                    if writes_index:
                        arguments = bind(*args, **kwargs).arguments
                        workspace = arguments.get("workspace_root") or arguments.get("workspace")
                        write_db = workspace_db_path(workspace)
                    if starts_index and startup_root is not None and autoindex_task is None:
                        autoindex_task = asyncio.create_task(autoindex_workspace())
                    return await runtime.run(
                        partial(fn, *args, **kwargs), heavy=heavy, write_db=write_db
                    )
                except WorkspacePathError as exc:
                    return exc.as_response()

            return invoke

        return decorate

    mcp = _McpApp(
        runtime,
        name="onec-hbk-bsl",
        instructions=(
            "BSL (1C Enterprise) static analysis server. "
            "Use bsl_status to inspect index readiness. "
            "On a fresh CLI server, the first workspace operation starts indexing. "
            "Use bsl_find_symbol, bsl_callers, bsl_callees, etc. "
            "to explore the codebase."
        ),
        host=host,
        port=port,
    )

    # ------------------------------------------------------------------
    # bsl_contract_version — contract & versioning
    # ------------------------------------------------------------------
    @mcp.tool(description="Return MCP JSON response contract version for onec-hbk-bsl tools.")
    def bsl_contract_version() -> dict:
        return {
            "schema_version": MCP_CONTRACT_VERSION,
            "server": "onec-hbk-bsl",
            "tool_modes": {
                "bsl_rename": {
                    "mode": "transactional_write",
                    "span_policy": "exact_semantic",
                }
            },
            "tools": [
                "bsl_status",
                "bsl_find_symbol",
                "bsl_file_symbols",
                "bsl_callers",
                "bsl_callees",
                "bsl_diagnostics",
                "bsl_definition",
                "bsl_check_file",
                "bsl_list_rules",
                "bsl_index_file",
                "bsl_hover",
                "bsl_references",
                "bsl_read_file",
                "bsl_search",
                "bsl_format",
                "bsl_rename",
                "bsl_fix",
                "bsl_workspace_scan",
                "bsl_meta_object",
                "bsl_meta_collection",
                "bsl_meta_index",
            ],
        }

    # ------------------------------------------------------------------
    # bsl_status
    # ------------------------------------------------------------------

    @mcp.tool(
        description="Return current indexing status: counts, size, ready state, and indexing state."
    )
    @workspace_tool(starts_index=False)
    def bsl_status(
        workspace_root: Annotated[
            str | None, "Workspace root for the index (defaults to server WORKSPACE_ROOT)"
        ] = None,
    ) -> dict:
        """
        Check the health of the BSL symbol index.

        Returns stats: symbol count, file count, index size, last indexed git commit, workspace root.
        Call this first to confirm the index is populated before searching.
        """
        ws = resolve_workspace(workspace_root)
        config = resolve_workspace_config(workspace_root)
        db_path = workspace_db_path(workspace_root)
        running, pending = runtime.index_activity(db_path)
        return SymbolIndex.read_status(ws, config, db_path, running=running, pending=pending)

    # ------------------------------------------------------------------
    # bsl_find_symbol
    # ------------------------------------------------------------------

    @mcp.tool(
        description=(
            "Find BSL symbols (procedures/functions/variables) by name. "
            "Returns file path, line, signature, and export status."
        )
    )
    @workspace_tool()
    def bsl_find_symbol(
        name: Annotated[
            str, "Symbol name to search for (case-insensitive, prefix match supported)"
        ],
        file_filter: Annotated[
            str | None, "Optional: restrict results to files matching this substring"
        ] = None,
        limit: Annotated[int, "Maximum results to return (default 20)"] = 20,
        fuzzy: Annotated[bool, "Use FTS prefix match instead of exact name match"] = False,
        workspace_root: Annotated[
            str | None, "Workspace root for index (defaults to server WORKSPACE_ROOT)"
        ] = None,
    ) -> dict:
        """
        Search the symbol index for procedures, functions, or variables matching *name*.

        Args:
            name:        Symbol name (exact or prefix with fuzzy=True).
            file_filter: Restrict to files whose path contains this string.
            limit:       Maximum number of results (default 20).
            fuzzy:       Enable FTS prefix search for partial name matching.

        Returns:
            Dict with ``count`` and ``symbols`` list, each having:
            name, kind, file_path, line, signature, is_export, doc_comment.
        """
        rows = get_workspace(workspace_root).index.find_symbol(
            name, file_filter=file_filter, limit=limit, fuzzy=fuzzy
        )
        return {
            "count": len(rows),
            "symbols": [
                {
                    "name": r["name"],
                    "kind": r["kind"],
                    "file_path": r["file_path"],
                    "line": r["line"],
                    "signature": r.get("signature"),
                    "is_export": bool(r["is_export"]),
                    "doc_comment": r.get("doc_comment"),
                }
                for r in rows
            ],
        }

    # ------------------------------------------------------------------
    # bsl_file_symbols
    # ------------------------------------------------------------------

    @mcp.tool(
        description=(
            "List all symbols (procedures, functions, variables) defined in a single BSL file."
        )
    )
    @workspace_tool()
    def bsl_file_symbols(
        file_path: Annotated[str, "Absolute or workspace-relative path to the .bsl file"],
        workspace_root: Annotated[
            str | None, "Workspace root for resolving workspace-relative paths"
        ] = None,
    ) -> dict:
        """
        Return every symbol defined in *file_path*, ordered by line.

        Useful for building a quick outline of a module.
        """
        path = resolve_path(file_path, workspace_root=workspace_root)
        rows = get_workspace(workspace_root).index.get_file_symbols(path)
        return {
            "file_path": path,
            "count": len(rows),
            "symbols": [
                {
                    "name": r["name"],
                    "kind": r["kind"],
                    "line": r["line"],
                    "end_line": r["end_line"],
                    "signature": r.get("signature"),
                    "is_export": bool(r["is_export"]),
                }
                for r in rows
            ],
        }

    # ------------------------------------------------------------------
    # bsl_callers
    # ------------------------------------------------------------------

    @mcp.tool(
        description=(
            "Find all call sites that call a given BSL procedure/function. "
            "Returns caller file, line, and enclosing procedure name. "
            "If symbol_name matches definitions in multiple modules (common for "
            "same-named event handlers declared independently per object), the "
            "result is `{ambiguous: true, candidates: [...]}` instead of a graph — "
            "candidate_count and candidates_truncated describe the stable result page; "
            "pass file_filter to pick one."
        )
    )
    @workspace_tool(heavy=True)
    def bsl_callers(
        symbol_name: Annotated[str, "Procedure or function name, optionally Module.Method"],
        depth: Annotated[int, "How many levels of callers to traverse (default 3)"] = 3,
        file_filter: Annotated[
            str | None,
            "Optional: restrict definition resolution to files matching this substring "
            "(disambiguates when multiple objects define the same name; same convention "
            "as bsl_find_symbol's file_filter)",
        ] = None,
        workspace_root: Annotated[
            str | None, "Workspace root for resolving index DB and relative file paths"
        ] = None,
        offset: Annotated[int, "Skip this many direct call sites"] = 0,
        limit: Annotated[int, "Direct call sites per page (1 to 200)"] = 20,
    ) -> dict:
        """
        Return a tree of callers for *symbol_name* up to *depth* levels deep.

        Args:
            symbol_name: The procedure/function whose callers you want.
            depth:       Recursion depth for the callers tree (default 3).
            file_filter: Restrict definition resolution to a specific owner file.
        """
        if offset < 0 or not 1 <= limit <= 200:
            raise ValueError("Expected offset >= 0 and limit between 1 and 200")
        graph = build_call_graph(
            get_workspace(workspace_root).index,
            symbol_name,
            depth=depth,
            file_filter=file_filter,
            caller_offset=offset,
            caller_limit=limit,
            include_callees=False,
        )
        result = {
            "symbol_name": symbol_name,
            "definition": graph["definition"],
            "callers": graph["callers"],
            "next_offset": graph.get("next_offset"),
        }
        if graph.get("ambiguous"):
            result["ambiguous"] = True
            result["candidate_count"] = graph["candidate_count"]
            result["candidates_truncated"] = graph["candidates_truncated"]
            result["candidates"] = graph["candidates"]
        return result

    # ------------------------------------------------------------------
    # bsl_callees
    # ------------------------------------------------------------------

    @mcp.tool(
        description=(
            "Find all procedures/functions called from within a given BSL symbol. "
            "Returns callee name, call line, and resolved definition location. "
            "If symbol_name matches definitions in multiple modules (common for "
            "same-named event handlers declared independently per object), the "
            "result is `{ambiguous: true, candidates: [...]}` instead of a graph — "
            "candidate_count and candidates_truncated describe the stable result page; "
            "pass file_filter to pick one."
        )
    )
    @workspace_tool(heavy=True)
    def bsl_callees(
        symbol_name: Annotated[str, "Procedure or function name, optionally Module.Method"],
        depth: Annotated[int, "Reserved for compatibility. Returns direct callees."] = 3,
        file_filter: Annotated[
            str | None,
            "Optional: restrict definition resolution to files matching this substring "
            "(disambiguates when multiple objects define the same name; same convention "
            "as bsl_find_symbol's file_filter)",
        ] = None,
        workspace_root: Annotated[
            str | None, "Workspace root for resolving index DB and relative file paths"
        ] = None,
    ) -> dict:
        """
        Return the list of symbols called by *symbol_name*.

        Args:
            symbol_name: The procedure/function to inspect.
            depth:       Reserved for compatibility. Only direct callees are returned.
            file_filter: Restrict definition resolution to a specific owner file.
        """
        graph = build_call_graph(
            get_workspace(workspace_root).index, symbol_name, depth=0, file_filter=file_filter
        )
        result = {
            "symbol_name": symbol_name,
            "definition": graph["definition"],
            "callees": graph["callees"],
        }
        if graph.get("ambiguous"):
            result["ambiguous"] = True
            result["candidate_count"] = graph["candidate_count"]
            result["candidates_truncated"] = graph["candidates_truncated"]
            result["candidates"] = graph["candidates"]
        return result

    # ------------------------------------------------------------------
    # bsl_diagnostics
    # ------------------------------------------------------------------

    @mcp.tool(
        description=(
            "Run the full BSL DiagnosticEngine on a file (BSLLS-compatible public registry, "
            "respects BSL_SELECT/BSL_IGNORE env and workspace metadata-aware rules). "
            "Set include_unused=true to also emit BSL-DEAD (unused non-export procedures/functions) "
            "when the symbol index is populated."
        )
    )
    @workspace_tool(heavy=True)
    def bsl_diagnostics(
        file_path: Annotated[str, "Absolute or workspace-relative path to the .bsl file"],
        workspace_root: Annotated[
            str | None, "Workspace root for resolving workspace-relative file paths"
        ] = None,
        include_unused: Annotated[
            bool,
            "If true, append BSL-DEAD diagnostics for unused private symbols (requires index).",
        ] = False,
        compact: Annotated[
            CompactDiagnostics | None,
            "Pass {} for compact pages or pass page filters and next_cursor as cursor.",
        ] = None,
    ) -> dict:
        """
        Run the DiagnosticEngine on *file_path* and return all issues.

        Uses the same rule selection as LSP: environment ``BSL_SELECT`` /
        ``BSL_IGNORE``, the workspace index for metadata-aware rules,
        and includes ``rule_name`` (BSLLS-style) next to internal ``code``.

        Returns:
            Dict with ``count``, ``has_errors``, and ``diagnostics`` list.
            Each diagnostic has: file, line, character, severity, code, rule_name, message.
            Optional BSL-DEAD entries include ``source``: ``onec-hbk-bsl · BSL-DEAD``.
        """
        return check_diagnostics(file_path, workspace_root, include_unused, compact)

    # ------------------------------------------------------------------
    # bsl_definition
    # ------------------------------------------------------------------

    @mcp.tool(
        description="Find the definition location(s) of a BSL symbol by name.",
    )
    @workspace_tool()
    def bsl_definition(
        symbol_name: Annotated[str, "Exact symbol name or Module.Method"],
        file_filter: Annotated[
            str | None, "Optional: restrict to files whose path contains this string"
        ] = None,
        workspace_root: Annotated[
            str | None, "Workspace root for resolving index DB and relative paths"
        ] = None,
    ) -> dict:
        """
        Look up where *symbol_name* is defined in the index.

        Returns a list of definition locations (file, line, signature).
        Multiple results possible if the name is defined in multiple files.
        """
        rows, _ = get_workspace(workspace_root).index.find_symbol_candidates(
            symbol_name, file_filter=file_filter, limit=10
        )
        return {
            "symbol_name": symbol_name,
            "count": len(rows),
            "definitions": [
                {
                    "file_path": r["file_path"],
                    "line": r["line"],
                    "character": r["character"],
                    "signature": r.get("signature"),
                    "is_export": bool(r["is_export"]),
                    "doc_comment": r.get("doc_comment"),
                }
                for r in rows
            ],
        }

    # ------------------------------------------------------------------
    # bsl_check_file
    # ------------------------------------------------------------------

    @mcp.tool(
        description=(
            "Run BSL lint rules on a file with optional rule selection/ignore. "
            "Empty select/ignore falls back to BSL_SELECT/BSL_IGNORE env (same as LSP). "
            "Accepts BSL### or BSLLS names. Diagnostics include rule_name + code."
        )
    )
    @workspace_tool(heavy=True)
    def bsl_check_file(
        file_path: Annotated[str, "Absolute or workspace-relative path to the .bsl file"],
        workspace_root: Annotated[
            str | None, "Workspace root for resolving workspace-relative file paths"
        ] = None,
        select: Annotated[
            str | None,
            "Comma-separated rules (BSL### or BSLLS names). "
            "If omitted, uses BSL_SELECT env (same as LSP).",
        ] = None,
        ignore: Annotated[
            str | None,
            "Comma-separated rules to skip. If omitted, uses BSL_IGNORE env (same as LSP).",
        ] = None,
        include_unused: Annotated[
            bool,
            "If true, append BSL-DEAD diagnostics for unused private symbols (requires index).",
        ] = False,
        compact: Annotated[
            CompactDiagnostics | None,
            "Pass {} for compact pages or pass page filters and next_cursor as cursor.",
        ] = None,
    ) -> dict:
        """
        Lint *file_path* using the BSL DiagnosticEngine.

        Supports inline suppression comments in the source::

            А = А;  // noqa: BSL009
            Пароль = "123";  // bsl-disable: BSL012

        Args:
            file_path: Path to the .bsl source file.
            select:    Whitelist; empty → ``BSL_SELECT`` env (LSP parity).
            ignore:    Blacklist; empty → ``BSL_IGNORE`` env (LSP parity).

        Returns:
            Dict with ``count``, ``has_errors``, and ``diagnostics`` list.
        """
        return check_diagnostics(
            file_path, workspace_root, include_unused, compact, select=select, ignore=ignore
        )

    # ------------------------------------------------------------------
    # bsl_list_rules
    # ------------------------------------------------------------------

    @mcp.tool(
        description="Return metadata for public BSL lint rules.",
    )
    def bsl_list_rules(
        tag_filter: Annotated[
            str | None, "Optional: only return rules that have this tag (e.g. 'security')"
        ] = None,
    ) -> dict:
        """
        List all available BSL diagnostic rules with descriptions.

        Returns:
            Dict with ``count`` and ``rules`` list, each having:
            code, name, description, severity, tags.
        """
        rules = []
        for code, meta in sorted(RULE_METADATA.items()):
            if tag_filter and tag_filter.lower() not in [t.lower() for t in meta.get("tags", [])]:
                continue
            rules.append(
                {
                    "code": code,
                    "name": get_rule(code).name,
                    "description": get_rule(code).description,
                    "severity": get_rule(code).severity,
                    "tags": list(get_rule(code).tags),
                }
            )
        return {"count": len(rules), "rules": rules}

    # ------------------------------------------------------------------
    # bsl_index_file  (mutating tool)
    # ------------------------------------------------------------------

    @mcp.tool(
        description=(
            "Force re-index a single BSL file. "
            "Use this after editing a file to update the symbol index immediately."
        ),
    )
    @workspace_tool(heavy=True, writes_index=True)
    def bsl_index_file(
        file_path: Annotated[str, "Absolute or workspace-relative path to the .bsl file"],
        workspace_root: Annotated[
            str | None, "Workspace root for resolving workspace-relative paths"
        ] = None,
    ) -> dict:
        """
        Parse *file_path* and update the symbol index.

        Returns the number of symbols and call edges indexed.
        This is a mutating operation — it modifies the SQLite database.
        """
        path = resolve_path(file_path, workspace_root=workspace_root)
        ws = resolve_workspace(workspace_root)
        result = get_workspace(ws).get_indexer(ws).index_file(path)
        return {
            "file_path": path,
            "symbols_indexed": result.get("symbols", 0),
            "calls_indexed": result.get("calls", 0),
            "error": result.get("error"),
        }

    # ------------------------------------------------------------------
    # bsl_hover
    # ------------------------------------------------------------------

    @mcp.tool(
        description=(
            "Return signature and documentation for a BSL symbol. "
            "Searches workspace index first, then built-in platform API."
        )
    )
    @workspace_tool()
    def bsl_hover(
        symbol_name: Annotated[str, "Symbol name to look up"],
        workspace_root: Annotated[
            str | None, "Workspace root for resolving the workspace index"
        ] = None,
    ) -> dict:
        """
        Return hover-style documentation for *symbol_name*.

        Resolution order:
        1. Workspace symbol index (user-defined procedures/functions)
        2. Built-in platform API (global functions and types)
        """
        from onec_hbk_bsl.analysis.platform_api import get_platform_api

        index = get_workspace(workspace_root).index
        syms = index.find_symbol(symbol_name, limit=1)
        if syms:
            s = syms[0]
            return {
                "found": True,
                "source": "workspace",
                "name": s["name"],
                "kind": s["kind"],
                "signature": s.get("signature"),
                "doc_comment": s.get("doc_comment"),
                "file_path": s["file_path"],
                "line": s["line"],
                "is_export": bool(s["is_export"]),
            }

        api = get_platform_api()
        fn = api.find_global(symbol_name)
        if fn:
            return {
                "found": True,
                "source": "platform_api",
                "name": fn.name,
                "kind": "function",
                "signature": fn.signature,
                "description": fn.description,
                "returns": fn.returns,
            }

        tp = api.find_type(symbol_name)
        if tp:
            return {
                "found": True,
                "source": "platform_api",
                "name": tp.name,
                "kind": tp.kind,
                "description": tp.description,
                "methods": [m.name for m in tp.methods[:10]],
            }

        return {"found": False, "symbol_name": symbol_name}

    # ------------------------------------------------------------------
    # bsl_references
    # ------------------------------------------------------------------

    @mcp.tool(
        description=(
            "Find all references to a BSL symbol: its definitions and all call sites. "
            "Combines bsl_definition + bsl_callers into one result."
        )
    )
    @workspace_tool()
    def bsl_references(
        symbol_name: Annotated[str, "Symbol name to find all references for"],
        include_definitions: Annotated[bool, "Include definition locations (default True)"] = True,
        limit: Annotated[int, "Max call sites to return (default 100)"] = 100,
        workspace_root: Annotated[
            str | None, "Workspace root for resolving the workspace index"
        ] = None,
    ) -> dict:
        """
        Return all locations where *symbol_name* appears in the codebase:
        its definition(s) and every call site.
        """
        index = get_workspace(workspace_root).index
        definitions = index.find_symbol(symbol_name, limit=10) if include_definitions else []
        callers = index.find_callers(symbol_name, limit=limit)
        return {
            "symbol_name": symbol_name,
            "definition_count": len(definitions),
            "reference_count": len(callers),
            "definitions": [
                {
                    "file_path": d["file_path"],
                    "line": d["line"],
                    "signature": d.get("signature"),
                }
                for d in definitions
            ],
            "references": [
                {
                    "file_path": c["caller_file"],
                    "line": c["caller_line"],
                    "caller_name": c.get("caller_name"),
                }
                for c in callers
            ],
        }

    # ------------------------------------------------------------------
    # bsl_read_file
    # ------------------------------------------------------------------

    @mcp.tool(
        description=(
            "Read the contents of a BSL file, optionally restricting to a line range. "
            "Equivalent to get_range_content in mcp-bsl-lsp-bridge."
        )
    )
    @workspace_tool(heavy=True)
    def bsl_read_file(
        file_path: Annotated[str, "Absolute or workspace-relative path to the .bsl file"],
        start_line: Annotated[int | None, "First line to return (1-based, inclusive)"] = None,
        end_line: Annotated[int | None, "Last line to return (1-based, inclusive)"] = None,
        workspace_root: Annotated[
            str | None, "Workspace root for resolving workspace-relative paths"
        ] = None,
    ) -> dict:
        """
        Read *file_path* and return its content (or a line slice).

        Args:
            file_path:  Path to the .bsl file.
            start_line: First line (1-based). If omitted, starts at line 1.
            end_line:   Last line (1-based). If omitted, reads to EOF.

        Returns:
            Dict with ``content``, ``total_lines``, ``start_line``, ``end_line``.
        """
        path = resolve_path(file_path, workspace_root=workspace_root)
        try:
            text = Path(path).read_text(encoding="utf-8")
        except OSError as exc:
            return {"error": str(exc), "file_path": path}

        all_lines = text.splitlines()
        total = len(all_lines)
        s = (start_line or 1) - 1
        e = end_line or total
        selected = all_lines[max(0, s) : e]
        return {
            "file_path": path,
            "total_lines": total,
            "start_line": s + 1,
            "end_line": min(e, total),
            "content": "\n".join(selected),
        }

    # ------------------------------------------------------------------
    # bsl_search
    # ------------------------------------------------------------------

    @mcp.tool(
        description=(
            "Search for a text pattern or symbol name across all BSL files in the workspace. "
            "Combines symbol index search with optional filesystem text scan."
        )
    )
    @workspace_tool(heavy=True)
    def bsl_search(
        query: Annotated[str, "Text or regex pattern to search for"],
        search_type: Annotated[
            str,
            "One of: 'symbol' (index lookup), 'text' (grep in files), 'both' (default)",
        ] = "both",
        file_filter: Annotated[
            str | None, "Restrict to files whose path contains this string"
        ] = None,
        case_sensitive: Annotated[bool, "Case-sensitive text search (default False)"] = False,
        limit: Annotated[int, "Max results per search type (default 20)"] = 20,
        workspace_root: Annotated[
            str | None, "Workspace root for resolving index DB and scanning files"
        ] = None,
    ) -> dict:
        """
        Search the workspace for *query*.

        search_type='symbol'  — FTS prefix search in symbol index.
        search_type='text'    — regex grep over file contents.
        search_type='both'    — runs both and merges results.
        """
        results: dict = {"query": query, "search_type": search_type}
        ws = resolve_workspace(workspace_root)

        if search_type in ("symbol", "both"):
            rows = get_workspace(workspace_root).index.find_symbol(
                query, file_filter=file_filter, limit=limit, fuzzy=True
            )
            results["symbols"] = [
                {
                    "name": r["name"],
                    "kind": r["kind"],
                    "file_path": r["file_path"],
                    "line": r["line"],
                    "signature": r.get("signature"),
                }
                for r in rows
            ]

        if search_type in ("text", "both"):
            flags = 0 if case_sensitive else re.IGNORECASE
            try:
                pattern = re.compile(query, flags)
            except re.error as exc:
                results["text_error"] = f"Invalid regex: {exc}"
                return results

            workspace = Path(ws)
            bsl_files = (
                [
                    Path(resolve_path(str(path), workspace_root=ws))
                    for path in workspace.rglob("*.bsl")
                ]
                if workspace.is_dir()
                else []
            )
            if file_filter:
                bsl_files = [f for f in bsl_files if file_filter in str(f)]

            matches: list[dict] = []
            for bsl_file in bsl_files:
                if len(matches) >= limit:
                    break
                try:
                    content = bsl_file.read_text(encoding="utf-8", errors="ignore")
                except OSError:
                    continue
                for line_idx, line_text in enumerate(content.splitlines(), start=1):
                    if pattern.search(line_text):
                        matches.append(
                            {
                                "file_path": str(bsl_file),
                                "line": line_idx,
                                "text": line_text.strip(),
                            }
                        )
                        if len(matches) >= limit:
                            break
            results["text_matches"] = matches
            results["text_match_count"] = len(matches)

        return results

    # ------------------------------------------------------------------
    # bsl_format
    # ------------------------------------------------------------------

    @mcp.tool(
        description=(
            "Format a BSL file using the built-in formatter. "
            "Normalises keyword casing, indentation, and operator spacing. "
            "Returns the formatted text and optionally writes the file."
        )
    )
    @workspace_tool(heavy=True)
    def bsl_format(
        file_path: Annotated[str, "Absolute or workspace-relative path to the .bsl file"],
        write: Annotated[bool, "If True, write the formatted content back to the file"] = False,
        indent_size: Annotated[
            int | None,
            "Spaces per indent level (default: project config or 4)",
        ] = None,
        insert_spaces: Annotated[
            bool | None,
            "Whether indentation uses spaces (default: project config or false)",
        ] = None,
        workspace_root: Annotated[
            str | None, "Workspace root for resolving workspace-relative file paths"
        ] = None,
    ) -> dict:
        """
        Format *file_path* with the BSL formatter.

        Args:
            file_path:   Path to the .bsl file.
            write:       If True, overwrite the file with formatted content.
            indent_size: Indentation width (default: project config or 4).
            insert_spaces: Whether indentation uses spaces.

        Returns:
            Dict with ``formatted`` text, ``changed`` flag, and (if write=True) ``written``.
        """
        path = resolve_path(file_path, workspace_root=workspace_root)
        try:
            with Path(path).open(encoding="utf-8", newline="") as source:
                original = source.read()
        except OSError as exc:
            return {"error": str(exc), "file_path": path}

        config = resolve_workspace_config(
            workspace_root,
            indent_size=indent_size,
            insert_spaces=insert_spaces,
        )
        formatted = default_formatter.format(
            original,
            indent_size=config.indent_size,
            insert_spaces=config.insert_spaces,
        )
        changed = formatted != original

        result: dict = {
            "file_path": path,
            "changed": changed,
            "formatted": formatted,
        }

        if write and changed:
            try:
                Path(path).write_text(formatted, encoding="utf-8", newline="")
                result["written"] = True
            except OSError as exc:
                result["write_error"] = str(exc)
                result["written"] = False
        else:
            result["written"] = False

        return result

    # ------------------------------------------------------------------
    # bsl_rename
    # ------------------------------------------------------------------

    @mcp.tool(
        description=(
            "Build an exact-span semantic BSL RenamePlan across the workspace. "
            "Optionally commit the complete plan transactionally."
        )
    )
    @workspace_tool(heavy=True)
    def bsl_rename(
        old_name: Annotated[str, "Current symbol name"],
        new_name: Annotated[str, "New symbol name"],
        apply: Annotated[bool, "Commit the complete plan transactionally"] = False,
        workspace_root: Annotated[
            str | None, "Workspace root for resolving the index DB and file edits"
        ] = None,
    ) -> dict:
        """
        Plan renaming *old_name* to *new_name* across the workspace.

        ``apply=False`` (default) returns the immutable exact-span plan without
        touching disk. ``apply=True`` validates every content hash, stages every
        replacement, and rolls back the complete transaction on a write failure.

        Args:
            old_name: Symbol to rename.
            new_name: Replacement name (must be a valid BSL identifier).
            apply:    Commit the complete plan transactionally.
        """
        index = get_workspace(workspace_root).index
        try:
            plan = build_rename_plan(
                index,
                old_name,
                new_name,
                path_validator=lambda path: resolve_path(path, workspace_root=workspace_root),
            )
            result = plan.as_dict()
            result["dry_run"] = not apply
            result["applied"] = False
            if apply:
                commit_rename_plan(plan)
                result["applied"] = True
            return result
        except RenameRefused as exc:
            return exc.as_dict()

    # ------------------------------------------------------------------
    # bsl_fix
    # ------------------------------------------------------------------

    @mcp.tool(
        description=(
            "Apply automatic fixes to a BSL file (trailing whitespace, tab indentation, "
            "missing newline at EOF). Optionally writes the fixed content to disk."
        )
    )
    @workspace_tool(heavy=True)
    def bsl_fix(
        file_path: Annotated[str, "Absolute or workspace-relative path to the .bsl file"],
        write: Annotated[
            bool, "Write fixed content back to file (default False — dry run)"
        ] = False,
        rules: Annotated[
            str | None,
            "Comma-separated rules to fix (BSL### or BSLLS names). Default: all fixable.",
        ] = None,
        workspace_root: Annotated[
            str | None, "Workspace root for resolving workspace-relative file paths"
        ] = None,
    ) -> dict:
        """
        Run the FixEngine on *file_path* and return fixed content.

        Fixable rules: BSL009, BSL055, BSL060.
        """
        path = resolve_path(file_path, workspace_root=workspace_root)
        if not Path(path).exists():
            return {"error": f"File not found: {path}", "file_path": path}

        fixable_codes = {"BSL009", "BSL055", "BSL060"}
        select_set = normalize_rule_code_set(rules.split(",")) if rules else None
        run_codes = (select_set & fixable_codes) if select_set else fixable_codes

        engine = DiagnosticEngine(
            parser=_get_parser(),
            symbol_index=get_workspace(workspace_root).index,
            select=run_codes,
            ignore=None,
        )
        issues = engine.check_file(path)
        fixable = [d for d in issues if d.code in fixable_codes]

        if not fixable:
            return {
                "file_path": path,
                "changed": False,
                "fixes_applied": 0,
                "fixed_rules": [],
                "written": False,
            }

        if write:
            fix_result = _apply_fixes(path, fixable)
            applied = fix_result.applied or []
            return {
                "file_path": path,
                "changed": bool(applied),
                "fixes_applied": len(applied),
                "fixed_rules": sorted(set(applied)),
                "written": bool(applied),
                "error": fix_result.error,
            }
        else:
            return {
                "file_path": path,
                "changed": True,
                "fixes_applied": len(fixable),
                "fixed_rules": sorted({d.code for d in fixable}),
                "written": False,
                "note": "Dry run — set write=True to apply fixes",
            }

    # ------------------------------------------------------------------
    # bsl_workspace_scan
    # ------------------------------------------------------------------

    @mcp.tool(
        description=(
            "Scan a directory for BSL files and return a summary: "
            "file list, line counts, and quick module metrics."
        )
    )
    @workspace_tool(heavy=True)
    def bsl_workspace_scan(
        directory: Annotated[str | None, "Directory to scan (default: WORKSPACE_ROOT)"] = None,
        max_files: Annotated[int, "Maximum files to include in result (default 200)"] = 200,
        include_metrics: Annotated[
            bool, "Include line/symbol counts per file (default True)"
        ] = True,
        workspace_root: Annotated[str | None, "Workspace root for resolving relative paths"] = None,
    ) -> dict:
        """
        Walk *directory* and list all .bsl files with optional per-file metrics.

        Returns:
            Dict with ``file_count``, ``total_lines``, and ``files`` list.
            Each file entry has: path, size_bytes, line_count, symbol_count (if indexed).
        """
        ws = resolve_workspace(workspace_root)
        root = (
            Path(resolve_path(directory, workspace_root=workspace_root)) if directory else Path(ws)
        )
        if not root.is_dir():
            return {"error": f"Not a directory: {root}"}

        bsl_files = sorted(
            Path(resolve_path(str(path), workspace_root=ws)) for path in root.rglob("*.bsl")
        )
        total_lines = 0
        files_info: list[dict] = []

        index = get_workspace(workspace_root).index

        for bsl_file in bsl_files[:max_files]:
            entry: dict = {
                "path": str(bsl_file),
                "size_bytes": bsl_file.stat().st_size,
            }
            if include_metrics:
                try:
                    content = bsl_file.read_text(encoding="utf-8", errors="ignore")
                    lc = len(content.splitlines())
                    entry["line_count"] = lc
                    total_lines += lc
                except OSError:
                    entry["line_count"] = 0

                syms = index.get_file_symbols(str(bsl_file))
                entry["symbol_count"] = len(syms)
                entry["procedure_count"] = sum(
                    1 for s in syms if s["kind"] in ("procedure", "function")
                )

            files_info.append(entry)

        return {
            "directory": str(root),
            "file_count": len(bsl_files),
            "shown_count": len(files_info),
            "total_lines": total_lines,
            "files": files_info,
        }

    # ------------------------------------------------------------------
    # bsl_meta_object — metadata object info
    # ------------------------------------------------------------------

    @mcp.tool(
        description=(
            "Get 1C configuration metadata for an object: attributes (requisites), "
            "tabular sections, and form attributes. Works only when a 1C configuration "
            "export (with Configuration.xml) is present in the workspace."
        )
    )
    @workspace_tool()
    def bsl_meta_object(
        name: Annotated[str, "Technical name of the 1C metadata object (e.g. 'Контрагенты')"],
        kind_filter: Annotated[
            str | None,
            "Optional: filter members by kind: 'attribute', 'tabular_section', "
            "'ts_attribute', 'form_attribute', 'form_command'",
        ] = None,
        workspace_root: Annotated[
            str | None, "Workspace root for selecting the metadata index DB"
        ] = None,
    ) -> dict:
        """
        Return metadata members (attributes, tabular sections, form data) for a 1C config object.

        Args:
            name: Technical name of the object (e.g. 'Контрагенты', 'РасходнаяНакладная').
            kind_filter: Filter by member kind (attribute, tabular_section, etc.).

        Returns:
            Dict with object info and list of members.
        """
        index = get_workspace(workspace_root).index
        obj_info = index.find_meta_object(name)
        if obj_info is None:
            return {"error": f"Metadata object '{name}' not found. Is 1C config indexed?"}

        members = index.get_meta_members(name)
        if kind_filter:
            members = [m for m in members if m.get("kind") == kind_filter]

        # Group by kind for readability
        attributes = [m for m in members if m["kind"] == "attribute"]
        tabular_sections = [m for m in members if m["kind"] == "tabular_section"]
        ts_attributes = [m for m in members if m["kind"] == "ts_attribute"]
        form_attributes = [m for m in members if m["kind"] == "form_attribute"]
        form_commands = [m for m in members if m["kind"] == "form_command"]

        return {
            "name": obj_info["name"],
            "kind": obj_info["kind"],
            "synonym_ru": obj_info.get("synonym_ru", ""),
            "collection": obj_info.get("collection", ""),
            "attributes": [{"name": m["name"], "type": m.get("type_info", "")} for m in attributes],
            "tabular_sections": [m["name"] for m in tabular_sections],
            "ts_attributes": [
                {"name": m["name"], "type": m.get("type_info", "")} for m in ts_attributes
            ],
            "form_attributes": [m["name"] for m in form_attributes],
            "form_commands": [m["name"] for m in form_commands],
            "total_members": len(members),
        }

    # ------------------------------------------------------------------
    # bsl_meta_collection — list objects in a 1C global collection
    # ------------------------------------------------------------------

    @mcp.tool(
        description=(
            "List all objects in a 1C global metadata collection "
            "(e.g. 'Справочники', 'Документы', 'РегистрыСведений'). "
            "Returns object names, kinds, and synonyms."
        )
    )
    @workspace_tool()
    def bsl_meta_collection(
        collection: Annotated[
            str, "Russian name of the collection (e.g. 'Справочники', 'Документы')"
        ],
        prefix: Annotated[str, "Optional name prefix to filter results"] = "",
        limit: Annotated[int, "Maximum results (default 100)"] = 100,
        workspace_root: Annotated[
            str | None, "Workspace root for selecting the metadata index DB"
        ] = None,
    ) -> dict:
        """
        List metadata objects in a 1C global collection.

        Args:
            collection: Russian collection name (e.g. 'Справочники', 'Документы').
            prefix: Filter objects whose name starts with this prefix.
            limit: Maximum number of results.

        Returns:
            Dict with collection name and list of objects.
        """
        index = get_workspace(workspace_root).index
        if not index.has_metadata():
            return {
                "error": "No metadata indexed. Is a 1C configuration export present in workspace?"
            }
        objects = index.find_meta_objects_by_collection(collection, prefix)[:limit]
        return {
            "collection": collection,
            "count": len(objects),
            "objects": [
                {
                    "name": o["name"],
                    "kind": o["kind"],
                    "synonym_ru": o.get("synonym_ru", ""),
                }
                for o in objects
            ],
        }

    # ------------------------------------------------------------------
    # bsl_meta_index — trigger metadata re-indexing
    # ------------------------------------------------------------------

    @mcp.tool(
        description=(
            "Trigger re-indexing of 1C configuration metadata (XML export). "
            "Searches for Configuration.xml within the workspace and parses all objects."
        )
    )
    @workspace_tool(heavy=True, writes_index=True)
    def bsl_meta_index(
        workspace: Annotated[
            str | None, "Workspace path to index (defaults to server WORKSPACE_ROOT)"
        ] = None,
        workspace_root: Annotated[str | None, "Workspace root alias for multi-project MCP"] = None,
        config_root: Annotated[
            str | None, "Explicit 1C config root (Configuration.xml folder) override"
        ] = None,
    ) -> dict:
        """
        Re-index 1C configuration metadata from XML export.

        Args:
            workspace: Path to workspace containing the 1C config export.
                       Defaults to the server's WORKSPACE_ROOT.

        Returns:
            Dict with objects count, members count, or error.
        """
        ws = resolve_workspace(workspace_root or workspace)
        resolved_config_root = (
            resolve_path(config_root, workspace_root=ws) if config_root is not None else None
        )
        indexer = get_workspace(ws).get_indexer(ws)
        result = indexer.index_metadata(ws, config_root=resolved_config_root)
        if isinstance(result, dict):
            result["metadata_kind_registry"] = defs_snapshot()
        return result

    return mcp


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _resolve_path(
    file_path: str, workspace_root: str | None = None, *, startup_root: str | None = None
) -> str:
    """
    Resolve *file_path* to an absolute path.

    If *file_path* is relative, it is joined against WORKSPACE_ROOT.
    """
    workspace = Path(_resolve_workspace_root(workspace_root, startup_root=startup_root))
    requested = Path(file_path)
    raw = requested if requested.is_absolute() else workspace / requested
    lexical = Path(os.path.abspath(raw))
    if not _is_within(lexical, workspace):
        raise WorkspacePathError(file_path)

    resolved = _resolve_existing_or_parent(lexical)
    if not _is_within(resolved, workspace):
        raise WorkspacePathError(file_path)
    return str(resolved)
