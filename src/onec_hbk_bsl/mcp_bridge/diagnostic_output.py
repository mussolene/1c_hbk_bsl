"""Compact, bounded pages over MCP diagnostic results."""

from __future__ import annotations

import hashlib
import json
import os
import secrets
from collections import OrderedDict
from dataclasses import dataclass
from itertools import chain
from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from onec_hbk_bsl.analysis.diagnostic.i18n import get_rule
from onec_hbk_bsl.analysis.diagnostic.models import Diagnostic
from onec_hbk_bsl.analysis.diagnostics import resolve_rule_token_to_code


class CompactDiagnostics(BaseModel):
    model_config = ConfigDict(extra="forbid")

    page_size: int = Field(100, ge=1, le=500, description="Maximum diagnostics on this page")
    cursor: str | None = Field(
        None,
        pattern=r"^[1-9][0-9]{0,18}:[0-9a-f]{64}$",
        description="Pass the previous next_cursor with the same request options",
    )
    start_line: int | None = Field(None, ge=1, description="First included line, one-based")
    end_line: int | None = Field(None, ge=1, description="Last included line, one-based")
    severities: list[Literal["ERROR", "WARNING", "INFORMATION", "HINT"]] | None = None
    codes: list[str] | None = Field(None, description="BSL codes or BSLLS rule names")

    @field_validator("codes")
    @classmethod
    def resolve_codes(cls, codes: list[str] | None) -> list[str] | None:
        if codes is None:
            return None
        resolved = set()
        for token in codes:
            code = (
                "BSL-DEAD"
                if token.strip().upper() == "BSL-DEAD"
                else resolve_rule_token_to_code(token)
            )
            if code is None:
                raise ValueError(f"Unknown diagnostic code or rule name: {token!r}")
            resolved.add(code)
        return sorted(resolved)

    @model_validator(mode="after")
    def validate_range(self) -> Self:
        if (
            self.start_line is not None
            and self.end_line is not None
            and self.start_line > self.end_line
        ):
            raise ValueError("start_line must be less than or equal to end_line")
        return self


def filter_diagnostic_rows(
    issues: list[Diagnostic],
    unused: list[dict],
    options: CompactDiagnostics,
) -> list[dict]:
    codes = None if options.codes is None else set(options.codes)
    severities = None if options.severities is None else set(options.severities)
    rows = []
    for row in chain((issue.to_dict() for issue in issues), unused):
        if codes is not None and row["code"] not in codes:
            continue
        if severities is not None and row["severity"] not in severities:
            continue
        if options.start_line is not None and row["end_line"] < options.start_line:
            continue
        if options.end_line is not None and row["line"] > options.end_line:
            continue
        rows.append({k: v for k, v in row.items() if k not in {"file", "rule_name"}})

    return rows


def diagnostic_file_revision(path: str) -> tuple | None:
    try:
        with Path(path).open("rb") as source:
            digest = hashlib.file_digest(source, "sha256").digest()
            stat = os.fstat(source.fileno())
    except OSError:
        return None
    return stat.st_dev, stat.st_ino, stat.st_mtime_ns, stat.st_ctime_ns, digest


def _format_page(
    path: str, page: list[dict], total: int, has_errors: bool, next_cursor: str | None
) -> dict:
    rules = {}
    for code in dict.fromkeys(row["code"] for row in page):
        rule = get_rule(code)
        info = {"rule_name": rule.name}
        if code != "BSL-DEAD":
            info.update(rule_description=rule.description, rule_message=rule.message)
        rules[code] = info
    return {
        "file_path": path,
        "count": len(page),
        "total": total,
        "has_errors": has_errors,
        "has_more": next_cursor is not None,
        "next_cursor": next_cursor,
        "diagnostics": page,
        "rules": rules,
    }


@dataclass(frozen=True, slots=True)
class _CachedPages:
    request: tuple
    revision: tuple
    total: int
    has_errors: bool
    pages: tuple[bytes, ...]
    size: int


class DiagnosticPageCache:
    """App-local cache, accessed only by the MCP heavy worker."""

    def __init__(self, *, max_bytes: int = 8 * 1024 * 1024, max_entries: int = 16) -> None:
        if max_bytes < 1 or max_entries < 1:
            raise ValueError("Diagnostic page cache limits must be positive.")
        self._entries: OrderedDict[str, _CachedPages] = OrderedDict()
        self._max_bytes = max_bytes
        self._max_entries = max_entries
        self._bytes = 0

    def clear(self) -> None:
        self._entries.clear()
        self._bytes = 0

    def first_page(
        self, path: str, rows: list[dict], page_size: int, request: tuple, revision: tuple
    ) -> dict:
        total = len(rows)
        has_errors = any(row["severity"] == "ERROR" for row in rows)
        if total <= page_size:
            return _format_page(path, rows, total, has_errors, None)

        # The first page is returned directly. Retain only continuation pages as UTF-8.
        pages = []
        size = 0
        for start in range(page_size, total, page_size):
            encoded = json.dumps(
                rows[start : start + page_size], ensure_ascii=False, separators=(",", ":")
            ).encode("utf-8")
            size += len(encoded)
            if size > self._max_bytes:
                raise ValueError(
                    "Diagnostic result exceeds the page cache limit. Narrow the filters."
                )
            pages.append(encoded)
        while self._bytes + size > self._max_bytes or len(self._entries) >= self._max_entries:
            _, evicted = self._entries.popitem(last=False)
            self._bytes -= evicted.size
        token = secrets.token_hex(32)
        self._entries[token] = _CachedPages(
            request, revision, total, has_errors, tuple(pages), size
        )
        self._bytes += size
        return _format_page(path, rows[:page_size], total, has_errors, f"1:{token}")

    def next_page(self, path: str, cursor: str, request: tuple, revision: tuple) -> dict:
        number, _, token = cursor.partition(":")
        page_number = int(number)
        entry = self._entries.get(token)
        if entry is None or request != entry.request or page_number > len(entry.pages):
            raise ValueError(
                "Diagnostic cursor expired or options changed. Restart without a cursor."
            )
        if revision != entry.revision:
            self._bytes -= self._entries.pop(token).size
            raise ValueError("Diagnostic inputs changed. Restart without a cursor.")
        self._entries.move_to_end(token)
        next_cursor = f"{page_number + 1}:{token}" if page_number < len(entry.pages) else None
        return _format_page(
            path,
            json.loads(entry.pages[page_number - 1]),
            entry.total,
            entry.has_errors,
            next_cursor,
        )
