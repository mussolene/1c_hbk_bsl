"""Compact, stateless pages over MCP diagnostic results."""

from __future__ import annotations

import hashlib
import json
from itertools import chain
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


def compact_diagnostic_page(
    path: str,
    issues: list[Diagnostic],
    unused: list[dict],
    options: CompactDiagnostics,
) -> dict:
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

    offset = 0
    digest = ""
    if options.cursor is not None or len(rows) > options.page_size:
        data = (path, options.model_dump(exclude={"cursor"}), rows)
        digest = hashlib.sha256(
            json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
    if options.cursor is not None:
        start, _, expected = options.cursor.partition(":")
        offset = int(start)
        if expected != digest or offset >= len(rows):
            raise ValueError("Diagnostic results or options changed. Restart without a cursor.")

    end = offset + options.page_size
    page = rows[offset:end]
    rules = {}
    for code in dict.fromkeys(row["code"] for row in page):
        rule = get_rule(code)
        info = {"rule_name": rule.name}
        if code != "BSL-DEAD":
            info.update(rule_description=rule.description, rule_message=rule.message)
        rules[code] = info
    has_more = end < len(rows)
    return {
        "file_path": path,
        "count": len(page),
        "total": len(rows),
        "has_errors": any(row["severity"] == "ERROR" for row in rows),
        "has_more": has_more,
        "next_cursor": f"{end}:{digest}" if has_more else None,
        "diagnostics": page,
        "rules": rules,
    }
