"""Own the MCP app's worker pools and index lifetimes."""

from __future__ import annotations

import asyncio
import threading
from collections import Counter, OrderedDict
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from functools import partial
from typing import Any

from onec_hbk_bsl.indexer.incremental import IncrementalIndexer
from onec_hbk_bsl.indexer.symbol_index import SymbolIndex
from onec_hbk_bsl.mcp_bridge.diagnostic_output import DiagnosticPageCache


@dataclass
class WorkspaceIndex:
    index: SymbolIndex
    indexer: IncrementalIndexer | None = None
    users: int = 0

    def get_indexer(self, workspace: str | None = None) -> IncrementalIndexer:
        # Index-writing tools share one worker.
        if self.indexer is None:
            self.indexer = IncrementalIndexer(index=self.index, quiet=True)
        if workspace is not None:
            self.indexer._apply_workspace_settings(workspace)
        return self.indexer


class McpRuntime:
    def __init__(self, cache_limit: int) -> None:
        self.diagnostic_pages = DiagnosticPageCache()
        self._limit = max(0, cache_limit)
        self._workspaces: OrderedDict[str, WorkspaceIndex] = OrderedDict()
        self._lock = threading.RLock()
        self._memory_lock = threading.RLock()
        self._request = threading.local()
        self._pending_writes: Counter[str] = Counter()
        self._running_writes: Counter[str] = Counter()
        self._fast = ThreadPoolExecutor(max_workers=2, thread_name_prefix="hbk-mcp-read")
        self._heavy = ThreadPoolExecutor(max_workers=1, thread_name_prefix="hbk-mcp-work")
        self._fast_slots = asyncio.Semaphore(2)
        self._heavy_slots = asyncio.Semaphore(1)

    def _trim_cache(self, limit: int) -> None:
        while len(self._workspaces) > limit:
            idle_key = next((k for k, entry in self._workspaces.items() if not entry.users), None)
            if idle_key is None:
                break
            self._workspaces.pop(idle_key).index.close()

    @contextmanager
    def lease(self, db_path: str, max_size: Callable[[], int]) -> Iterator[WorkspaceIndex]:
        with self._lock:
            entry = self._workspaces.get(db_path)
            if entry is None:
                self._trim_cache(max(0, self._limit - 1))
                entry = WorkspaceIndex(SymbolIndex(db_path=db_path, max_size_bytes=max_size()))
                self._workspaces[db_path] = entry
            entry.users += 1
            self._workspaces.move_to_end(db_path)
        try:
            yield entry
        finally:
            with self._lock:
                entry.users -= 1
                self._trim_cache(self._limit)

    def workspace(self, db_path: str, max_size: Callable[[], int]) -> WorkspaceIndex:
        leases = self._request.leases
        # An in-memory index has one connection. Fast reads must not share its
        # write transaction. Heavy reads already run on the sole writer's worker.
        if db_path == ":memory:" and self._request.guard_memory:
            leases.enter_context(self._memory_lock)
        return leases.enter_context(self.lease(db_path, max_size))

    def index_activity(self, db_path: str) -> tuple[bool, bool]:
        with self._lock:
            return bool(self._running_writes[db_path]), bool(self._pending_writes[db_path])

    def _work(self, call: Callable[[], Any], guard_memory: bool) -> Any:
        with ExitStack() as leases:
            self._request.leases = leases
            self._request.guard_memory = guard_memory
            try:
                return call()
            finally:
                del self._request.leases
                del self._request.guard_memory

    @staticmethod
    def _decrement(counts: Counter[str], path: str) -> None:
        counts[path] -= 1
        if counts[path] == 0:
            del counts[path]

    async def run(self, call: Callable[[], Any], *, heavy: bool, write_db: str | None) -> Any:
        slots, pool = (self._heavy_slots, self._heavy) if heavy else (self._fast_slots, self._fast)
        if write_db is not None:
            with self._lock:
                self._pending_writes[write_db] += 1
        try:
            await slots.acquire()
        except BaseException:
            if write_db is not None:
                with self._lock:
                    self._decrement(self._pending_writes, write_db)
            raise
        if write_db is not None:
            with self._lock:
                self._decrement(self._pending_writes, write_db)
                self._running_writes[write_db] += 1

        def finished(future: asyncio.Future | None = None) -> None:
            if write_db is not None:
                with self._lock:
                    self._decrement(self._running_writes, write_db)
            slots.release()
            if future is not None and not future.cancelled():
                future.exception()

        try:
            future = asyncio.get_running_loop().run_in_executor(
                pool, partial(self._work, call, not heavy or write_db is not None)
            )
        except BaseException:
            finished()
            raise
        future.add_done_callback(finished)
        # Cancellation must keep the slot and index lease alive until the worker exits.
        return await asyncio.shield(future)

    def close(self) -> None:
        self._heavy.shutdown(wait=True)
        self._fast.shutdown(wait=True)
        self.diagnostic_pages.clear()
        with self._lock:
            self._trim_cache(0)
