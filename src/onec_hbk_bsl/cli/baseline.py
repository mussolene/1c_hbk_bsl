"""
Baseline support for onec-hbk-bsl.

A baseline records known issues so that only *new* issues cause a non-zero
exit code.  This is useful for gradual adoption on legacy codebases.

Workflow
--------
1. Create initial baseline (records all current issues as "known"):

   .. code-block:: bash

       onec-hbk-bsl check . --update-baseline bsl-baseline.json

2. On subsequent runs, only issues *not* in the baseline are reported:

   .. code-block:: bash

       onec-hbk-bsl check . --baseline bsl-baseline.json

3. After fixing issues, update the baseline to shrink it:

   .. code-block:: bash

       onec-hbk-bsl check . --update-baseline bsl-baseline.json

Baseline key
------------
A diagnostic is identified by ``(relative path, code, line)``. Paths are
relative to the Git root containing the baseline, or to the baseline's
directory outside Git. Moving the whole project preserves these paths.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from onec_hbk_bsl.analysis.diagnostics import Diagnostic
from onec_hbk_bsl.cli.git_utils import git_root


def _baseline_root(path: str) -> Path:
    directory = Path(path).absolute().parent
    root = git_root(str(directory))
    return Path(root) if root is not None else directory.resolve()


def _key(diagnostic: Diagnostic, root: Path) -> tuple[str, str, int]:
    path = Path(os.path.relpath(diagnostic.file, root)).as_posix()
    return path, diagnostic.code, diagnostic.line


def load_baseline(path: str) -> set[tuple[str, str, int]]:
    """
    Load a baseline JSON file.

    Returns an empty set if the file does not exist or is malformed.
    """
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if any(
            isinstance(item, dict)
            and {"file", "code", "line"} <= item.keys()
            and "path" not in item
            for item in data
        ):
            raise ValueError(
                f"Baseline {path} stores filenames without paths. "
                "Regenerate it from a known-good revision with --update-baseline."
            )
        return {(item["path"], item["code"], item["line"]) for item in data}
    except (FileNotFoundError, json.JSONDecodeError, KeyError, TypeError):
        return set()


def save_baseline(diagnostics: list[Diagnostic], path: str) -> int:
    """
    Write *diagnostics* to *path* as a baseline JSON file.

    Returns the number of entries written.
    """
    root = _baseline_root(path)
    keys = (_key(diagnostic, root) for diagnostic in diagnostics)
    data = [
        {"path": relative_path, "code": code, "line": line} for relative_path, code, line in keys
    ]
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    return len(data)


def filter_baseline(
    diagnostics: list[Diagnostic],
    baseline: set[tuple[str, str, int]],
    path: str,
) -> list[Diagnostic]:
    """Remove diagnostics whose key is present in *baseline*."""
    if not baseline:
        return diagnostics
    root = _baseline_root(path)
    return [diagnostic for diagnostic in diagnostics if _key(diagnostic, root) not in baseline]
