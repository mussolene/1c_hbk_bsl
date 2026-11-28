from __future__ import annotations

import logging
import ntpath
import os
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from typing import Any


@dataclass(frozen=True, order=True, slots=True)
class WorkspaceId:
    """Canonical identity of one workspace root."""

    root: str

    @classmethod
    def from_root(cls, root: str) -> WorkspaceId:
        return cls(str(Path(root).resolve()))


@dataclass(frozen=True, slots=True)
class WorkspaceRevisions:
    """Monotonic semantic-input revisions for one workspace."""

    index: int
    metadata: int
    config: int


@dataclass(frozen=True, slots=True)
class WorkspaceRunContext:
    """Immutable view of services and revisions used by one LSP operation."""

    symbol_index: Any
    indexer: Any
    diagnostics_engine: Any
    revisions: WorkspaceRevisions


@dataclass(frozen=True, slots=True)
class DiagnosticCacheKey:
    """Document content plus every workspace input that can affect diagnostics."""

    content_hash: int
    revisions: WorkspaceRevisions


class DiagnosticRun:
    """Single-flight state for one diagnostics computation."""

    def __init__(self, cache_key: Any, generation: int) -> None:
        self.cache_key = cache_key
        self.generation = generation
        self.event = threading.Event()
        self.diagnostics: list[Any] | None = None
        self.error: BaseException | None = None
        self.committed = False


class WorkspaceState:
    """Own the current workspace services and their semantic revisions."""

    def __init__(
        self,
        *,
        symbol_index: Any,
        indexer: Any,
        diagnostics_engine: Any,
        invalidate_caches: Callable[[str], None],
    ) -> None:
        self._lock = threading.RLock()
        self._symbol_index = symbol_index
        self._indexer = indexer
        self._diagnostics_engine = diagnostics_engine
        self._revisions = WorkspaceRevisions(index=1, metadata=1, config=1)
        self._invalidate_caches = invalidate_caches
        self._closed_indexes: list[Any] = []
        self._retired = False

    def snapshot(self) -> WorkspaceRunContext:
        with self._lock:
            return WorkspaceRunContext(
                symbol_index=self._symbol_index,
                indexer=self._indexer,
                diagnostics_engine=self._diagnostics_engine,
                revisions=self._revisions,
            )

    def is_current(self, context: WorkspaceRunContext) -> bool:
        with self._lock:
            return (
                not self._retired
                and context.symbol_index is self._symbol_index
                and context.revisions == self._revisions
            )

    def run_if_current(
        self,
        context: WorkspaceRunContext,
        action: Callable[[], bool],
    ) -> bool:
        """Run an update while the complete workspace context is still current."""
        with self._lock:
            if (
                self._retired
                or context.symbol_index is not self._symbol_index
                or context.revisions != self._revisions
            ):
                return False
            return action()

    def replace_index(self, *, symbol_index: Any, indexer: Any) -> WorkspaceRunContext:
        """Atomically publish a new index and retire the old instance once."""
        old_index: Any | None = None
        with self._lock:
            if symbol_index is self._symbol_index:
                self._indexer = indexer
                self._diagnostics_engine._symbol_index = symbol_index
                return self.snapshot()
            old_index = self._symbol_index
            self._symbol_index = symbol_index
            self._indexer = indexer
            self._diagnostics_engine._symbol_index = symbol_index
            self._revisions = WorkspaceRevisions(
                index=self._revisions.index + 1,
                metadata=self._revisions.metadata + 1,
                config=self._revisions.config,
            )
            context = self.snapshot()
        try:
            self._invalidate_caches("replace")
        finally:
            self._close_index_once(old_index)
        return context

    def mark_index_changed(
        self,
        *,
        expected_index: Any,
        metadata_changed: bool = False,
    ) -> WorkspaceRevisions | None:
        """Advance revisions only when the writer still targets the current index."""
        with self._lock:
            if self._retired or expected_index is not self._symbol_index:
                return None
            self._revisions = WorkspaceRevisions(
                index=self._revisions.index + 1,
                metadata=self._revisions.metadata + int(metadata_changed),
                config=self._revisions.config,
            )
            revisions = self._revisions
        self._invalidate_caches("metadata" if metadata_changed else "index")
        return revisions

    def mark_config_changed(self) -> WorkspaceRevisions:
        with self._lock:
            self._revisions = WorkspaceRevisions(
                index=self._revisions.index,
                metadata=self._revisions.metadata,
                config=self._revisions.config + 1,
            )
            revisions = self._revisions
        self._invalidate_caches("config")
        return revisions

    def replace_diagnostics_engine(self, diagnostics_engine: Any) -> WorkspaceRunContext:
        """Atomically publish diagnostics configured for the current workspace."""
        with self._lock:
            diagnostics_engine._symbol_index = self._symbol_index
            self._diagnostics_engine = diagnostics_engine
            self._revisions = WorkspaceRevisions(
                index=self._revisions.index,
                metadata=self._revisions.metadata,
                config=self._revisions.config + 1,
            )
            context = self.snapshot()
        self._invalidate_caches("config")
        return context

    def close(self) -> None:
        with self._lock:
            self._retired = True
            current = self._symbol_index
        self._close_index_once(current)

    def _close_index_once(self, index: Any) -> None:
        with self._lock:
            if any(closed is index for closed in self._closed_indexes):
                return
            self._closed_indexes.append(index)
        index.close()


@dataclass(frozen=True, slots=True)
class WorkspaceEntry:
    """Services and root-local configuration owned by one workspace."""

    workspace_id: WorkspaceId
    state: WorkspaceState
    config: Any
    index_mode: str


class WorkspaceRegistry:
    """Thread-safe multi-root ownership and lifecycle registry."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._entries: dict[WorkspaceId, WorkspaceEntry] = {}

    def add(self, entry: WorkspaceEntry) -> None:
        with self._lock:
            if entry.workspace_id in self._entries:
                raise ValueError(f"workspace root already registered: {entry.workspace_id.root}")
            self._entries[entry.workspace_id] = entry

    def remove(self, workspace_id: WorkspaceId) -> WorkspaceEntry:
        with self._lock:
            try:
                entry = self._entries.pop(workspace_id)
            except KeyError as exc:
                raise KeyError(f"workspace root is not registered: {workspace_id.root}") from exc
        entry.state.close()
        return entry

    def get(self, workspace_id: WorkspaceId) -> WorkspaceEntry:
        with self._lock:
            try:
                return self._entries[workspace_id]
            except KeyError as exc:
                raise KeyError(f"workspace root is not registered: {workspace_id.root}") from exc

    def entries(self) -> tuple[WorkspaceEntry, ...]:
        with self._lock:
            return tuple(self._entries[workspace_id] for workspace_id in sorted(self._entries))

    def owner_for_path(self, path: str) -> WorkspaceEntry:
        """Return the deepest containing root; reject missing or ambiguous owners."""
        candidate_parts, candidate_path = _workspace_path_parts(path)
        with self._lock:
            roots = [
                (entry, _workspace_path_parts(entry.workspace_id.root)[0])
                for entry in self._entries.values()
            ]
            matches = [
                (entry, root_parts)
                for entry, root_parts in roots
                if candidate_parts[: len(root_parts)] == root_parts
            ]
        if not matches:
            raise ValueError(f"path is outside registered workspace roots: {candidate_path}")
        depth = max(len(root_parts) for _entry, root_parts in matches)
        owners = [entry for entry, root_parts in matches if len(root_parts) == depth]
        if len(owners) != 1:
            roots = ", ".join(sorted(entry.workspace_id.root for entry in owners))
            raise ValueError(f"ambiguous workspace ownership for {candidate_path}: {roots}")
        return owners[0]

    def close(self) -> None:
        with self._lock:
            entries = tuple(self._entries.values())
            self._entries.clear()
        for entry in entries:
            entry.state.close()


def _workspace_path_parts(path: str) -> tuple[tuple[str, ...], str]:
    """Return comparable lexical parts for native and extended Windows paths."""
    windows_path = PureWindowsPath(path)
    if windows_path.drive:
        normalized = ntpath.normpath(path)
        if normalized.startswith("\\\\?\\UNC\\"):
            normalized = "\\\\" + normalized[8:]
        elif normalized.startswith("\\\\?\\"):
            normalized = normalized[4:]
        normalized = ntpath.normcase(ntpath.normpath(normalized))
        return PureWindowsPath(normalized).parts, normalized

    resolved = str(Path(path).resolve())
    normalized = os.path.normcase(os.path.normpath(resolved))
    return Path(normalized).parts, normalized


class DocumentDiagnosticsState:
    """Owns mutable per-document LSP state with thread-safe accessors."""

    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.docs: dict[str, str] = {}
        self.doc_generations: dict[str, int] = {}
        self.diag_timers: dict[str, threading.Timer] = {}
        self.diag_last_time: dict[str, float] = {}
        self.diag_result_cache: dict[str, tuple[Any, list[Any]]] = {}
        self.diag_inflight: dict[str, DiagnosticRun] = {}
        self.indexed_snapshot_cache: dict[str, tuple[int, int]] = {}
        self.published_diagnostics: dict[str, tuple[int, Any]] = {}
        self._generation = 0
        self._closed = False
        self.diag_workers: dict[tuple[str, str], object] = {}
        self.diag_pending: dict[tuple[str, str], tuple[int, Callable[[], None]]] = {}
        self._jobs_ready = threading.Condition(self.lock)
        self._index_worker: threading.Thread | None = None
        self._diagnostics_worker: threading.Thread | None = None

    def get_doc(self, uri: str, default: str | None = None) -> str | None:
        with self.lock:
            if default is None:
                return self.docs.get(uri)
            return self.docs.get(uri, default)

    def get_doc_snapshot(self, uri: str) -> tuple[str | None, int]:
        """Return document text and its generation from one locked snapshot."""
        with self.lock:
            return self.docs.get(uri), self.doc_generations.get(uri, 0)

    def set_doc(self, uri: str, text: str) -> int:
        """Store text and advance the monotonic generation for this URI."""
        with self.lock:
            if self._closed:
                return 0
            self.docs[uri] = text
            self._generation += 1
            generation = self._generation
            self.doc_generations[uri] = generation
            return generation

    def open_uris(self) -> tuple[str, ...]:
        with self.lock:
            return tuple(self.docs)

    def pop_timer(
        self, uri: str, expected: threading.Timer | None = None
    ) -> threading.Timer | None:
        with self.lock:
            if expected is not None and self.diag_timers.get(uri) is not expected:
                return None
            return self.diag_timers.pop(uri, None)

    def set_timer(self, uri: str, timer: threading.Timer) -> None:
        with self.lock:
            if self._closed:
                timer.cancel()
                return
            self.diag_timers[uri] = timer

    def schedule_diagnostics(
        self,
        uri: str,
        action: Callable[[], None],
        *,
        generation: int | None = None,
        channel: str = "diagnostics",
    ) -> None:
        """Keep the latest job per URI and channel, with one owner for index writes."""
        with self._jobs_ready:
            current_generation = self.doc_generations.get(uri, 0)
            if self._closed or (generation is not None and current_generation != generation):
                return
            self.diag_pending[(uri, channel)] = (current_generation, action)
            if self._index_worker is None:
                self._index_worker = threading.Thread(
                    target=self._run_jobs,
                    kwargs={"can_write_index": True},
                    daemon=True,
                    name="bsl-lsp-index",
                )
                self._index_worker.start()
            if channel != "index" and self._diagnostics_worker is None:
                self._diagnostics_worker = threading.Thread(
                    target=self._run_jobs,
                    kwargs={"can_write_index": False},
                    daemon=True,
                    name="bsl-lsp-diagnostics",
                )
                self._diagnostics_worker.start()
            self._jobs_ready.notify_all()

    def _run_jobs(self, *, can_write_index: bool) -> None:
        while True:
            with self._jobs_ready:
                while not self._closed:
                    key = next(
                        (
                            key
                            for key in self.diag_pending
                            if key not in self.diag_workers
                            and (can_write_index or key[1] != "index")
                        ),
                        None,
                    )
                    if key is not None:
                        break
                    self._jobs_ready.wait()
                else:
                    return

                generation, action = self.diag_pending.pop(key)
                if self.doc_generations.get(key[0], 0) != generation:
                    del action
                    continue
                token = object()
                self.diag_workers[key] = token
            try:
                action()
            except Exception:
                logging.getLogger(__name__).exception(
                    "LSP: diagnostics worker failed for %s", key[0]
                )
            finally:
                # A sleeping worker must not retain the document snapshot captured by the job.
                del action
                with self._jobs_ready:
                    if self.diag_workers.get(key) is token:
                        self.diag_workers.pop(key, None)
                    self._jobs_ready.notify_all()

    def close(self) -> None:
        """Release document jobs and wake waiters without joining expensive work."""
        with self._jobs_ready:
            self._closed = True
            self._jobs_ready.notify_all()
            for uri in tuple(
                set(self.docs)
                | {key[0] for key in self.diag_workers}
                | set(self.diag_inflight)
                | set(self.diag_timers)
                | set(self.diag_result_cache)
                | set(self.doc_generations)
                | set(self.diag_last_time)
                | set(self.indexed_snapshot_cache)
                | set(self.published_diagnostics)
                | {key[0] for key in self.diag_pending}
            ):
                timer = self.close_document(uri)
                if timer is not None:
                    timer.cancel()

    def clear_cache_for_uri(self, uri: str) -> None:
        with self.lock:
            self.diag_result_cache.pop(uri, None)
            self.indexed_snapshot_cache.pop(uri, None)

    def get_last_diag_time(self, uri: str) -> float:
        with self.lock:
            return self.diag_last_time.get(uri, 0.0)

    def set_last_diag_time(self, uri: str, seconds: float) -> None:
        with self.lock:
            if not self._closed and uri in self.docs:
                self.diag_last_time[uri] = seconds

    def get_diag_cache(self, uri: str) -> tuple[Any, list[Any]] | None:
        with self.lock:
            return self.diag_result_cache.get(uri)

    def set_diag_cache(self, uri: str, cache_key: Any, diagnostics: list[Any]) -> None:
        with self.lock:
            self.diag_result_cache[uri] = (cache_key, diagnostics)

    def begin_diag_run(
        self,
        uri: str,
        cache_key: Any,
        generation: int | None = None,
    ) -> tuple[str, DiagnosticRun | None]:
        """Return whether caller should run, wait, use cache, or discard stale work."""
        with self.lock:
            current_generation = self.doc_generations.get(uri, 0)
            if generation is None:
                generation = current_generation
            if self._closed or generation != current_generation:
                return "stale", None
            cached = self.diag_result_cache.get(uri)
            if cached is not None and cached[0] == cache_key:
                return "cached", None
            current = self.diag_inflight.get(uri)
            if (
                current is not None
                and current.cache_key == cache_key
                and current.generation == generation
            ):
                return "wait", current
            if current is not None:
                current.event.set()
            run = DiagnosticRun(cache_key, generation)
            self.diag_inflight[uri] = run
            return "run", run

    def finish_diag_run(
        self,
        uri: str,
        run: DiagnosticRun,
        diagnostics: list[Any] | None = None,
        error: BaseException | None = None,
        *,
        workspace_is_current: bool = True,
    ) -> bool:
        """CAS-complete a diagnostics run and wake waiters."""
        with self.lock:
            committed = (
                not self._closed
                and self.diag_inflight.get(uri) is run
                and self.doc_generations.get(uri, 0) == run.generation
                and workspace_is_current
            )
            if self.diag_inflight.get(uri) is run:
                self.diag_inflight.pop(uri, None)
            run.diagnostics = diagnostics
            run.error = error
            run.committed = committed
            if committed and diagnostics is not None and error is None:
                self.diag_result_cache[uri] = (run.cache_key, diagnostics)
            run.event.set()
            return committed

    def clear_semantic_caches(self, *, clear_indexed_snapshots: bool = False) -> None:
        """Invalidate results derived from workspace index, metadata, or config."""
        with self.lock:
            self.diag_result_cache.clear()
            if clear_indexed_snapshots:
                self.indexed_snapshot_cache.clear()

    def index_if_current(
        self,
        uri: str,
        generation: int,
        content_hash: int,
        action: Callable[[], None],
    ) -> bool:
        """Run one index update only while its document generation is current."""
        with self.lock:
            if self._closed or self.doc_generations.get(uri, 0) != generation:
                return False
            current = self.docs.get(uri)
            if current is not None and hash(current) != content_hash:
                return False
            identity = (generation, content_hash)
            if self.indexed_snapshot_cache.get(uri) == identity:
                return False
            action()
            self.indexed_snapshot_cache[uri] = identity
            return True

    def publish_if_current(
        self,
        uri: str,
        generation: int,
        cache_key: Any,
        action: Callable[[], None],
    ) -> bool:
        """Publish a diagnostic identity once while its generation is current."""
        with self.lock:
            if self._closed or self.doc_generations.get(uri, 0) != generation:
                return False
            identity = (generation, cache_key)
            if self.published_diagnostics.get(uri) == identity:
                return False
            action()
            self.published_diagnostics[uri] = identity
            return True

    def close_document(self, uri: str) -> threading.Timer | None:
        with self.lock:
            timer = self.diag_timers.pop(uri, None)
            self.docs.pop(uri, None)
            self.doc_generations.pop(uri, None)
            self.diag_last_time.pop(uri, None)
            self.diag_result_cache.pop(uri, None)
            run = self.diag_inflight.pop(uri, None)
            if run is not None:
                run.event.set()
            for key in tuple(self.diag_workers):
                if key[0] == uri:
                    self.diag_workers.pop(key, None)
            for key in tuple(self.diag_pending):
                if key[0] == uri:
                    self.diag_pending.pop(key, None)
            self.indexed_snapshot_cache.pop(uri, None)
            self.published_diagnostics.pop(uri, None)
            return timer
