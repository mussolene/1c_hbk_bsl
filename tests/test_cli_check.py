"""
Tests for CLI check module: format output, rule listing, file collection.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from concurrent.futures import Future
from importlib import import_module
from pathlib import Path

import pytest

from onec_hbk_bsl.analysis.diagnostics import Diagnostic, Severity
from onec_hbk_bsl.cli.check import (
    BSL_EXTENSIONS,
    _auto_check_workers,
    _collect_files,
    _print_json,
    _print_sarif,
    _run_checks,
    check,
    check_files,
    list_rules,
    read_paths_from_file,
)
from onec_hbk_bsl.cli.config import BslConfig

check_module = import_module("onec_hbk_bsl.cli.check")

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _write_bsl(tmp_path: Path, name: str, content: str) -> Path:
    p = tmp_path / name
    p.write_text(content, encoding="utf-8")
    return p


def _make_diag(
    file: str,
    line: int = 1,
    code: str = "BSL009",
    message: str = "test",
    severity: Severity = Severity.WARNING,
) -> Diagnostic:
    return Diagnostic(
        file=file,
        line=line,
        character=0,
        end_line=line,
        end_character=10,
        severity=severity,
        code=code,
        message=message,
    )


# ---------------------------------------------------------------------------
# _collect_files
# ---------------------------------------------------------------------------


class TestCollectFiles:
    def test_collects_bsl_files(self, tmp_path: Path) -> None:
        _write_bsl(tmp_path, "a.bsl", "")
        _write_bsl(tmp_path, "b.bsl", "")
        (tmp_path / "c.txt").write_text("ignored")
        files = _collect_files([str(tmp_path)])
        names = {Path(f).name for f in files}
        assert "a.bsl" in names
        assert "b.bsl" in names
        assert "c.txt" not in names

    def test_collects_os_extension(self, tmp_path: Path) -> None:
        (tmp_path / "m.os").write_text("А = 1;")
        files = _collect_files([str(tmp_path)])
        assert any(f.endswith(".os") for f in files)

    def test_single_file_path(self, tmp_path: Path) -> None:
        f = _write_bsl(tmp_path, "test.bsl", "")
        files = _collect_files([str(f)])
        assert str(f) in files

    def test_nonexistent_path_ignored(self) -> None:
        files = _collect_files(["/no/such/path/ever"])
        assert files == []

    def test_extensions_constant(self) -> None:
        assert ".bsl" in BSL_EXTENSIONS
        assert ".os" in BSL_EXTENSIONS


# ---------------------------------------------------------------------------
# _run_checks
# ---------------------------------------------------------------------------


class TestRunChecks:
    def test_auto_jobs_defaults_to_serial_worker(self) -> None:
        assert _auto_check_workers() == 1

    def test_finds_issues_serial(self, tmp_path: Path) -> None:
        f = _write_bsl(tmp_path, "t.bsl", 'Пароль = "секрет123";\n')
        diags, err = _run_checks([str(f)], select={"BSL012"}, ignore=None, jobs=1)
        assert not err
        assert any(d.code == "BSL012" for d in diags)

    def test_finds_issues_parallel(self, tmp_path: Path) -> None:
        files = []
        for i in range(4):
            files.append(str(_write_bsl(tmp_path, f"t{i}.bsl", 'Пароль = "с123";\n')))
        diags, err = _run_checks(files, select={"BSL012"}, ignore=None, jobs=2)
        assert not err
        assert len(diags) >= 4

    def test_parallel_jobs_keep_large_files_serial(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        files = [
            str(_write_bsl(tmp_path, f"large{i}.bsl", 'Пароль = "секрет123";\n')) for i in range(2)
        ]
        monkeypatch.setenv("BSL_DIAG_LARGE_FILE_SERIAL_BYTES", "1")

        def fail_thread_pool(*args, **kwargs):  # noqa: ANN002, ANN003
            raise AssertionError("large files must not enter file-level ThreadPoolExecutor")

        monkeypatch.setattr(check_module, "ThreadPoolExecutor", fail_thread_pool)

        diags, err = _run_checks(files, select={"BSL012"}, ignore=None, jobs=2)

        assert not err
        assert len(diags) == 2

    def test_auto_jobs_parallelize_files_with_sequential_rules(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        if "fork" not in check_module.mp.get_all_start_methods():
            pytest.skip("The large-file process pool requires fork")

        from onec_hbk_bsl.analysis.diagnostic.execution import _parallel_enabled

        parent_pid = os.getpid()
        original_check = check_module.DiagnosticEngine.check_file

        def check_without_rule_pool(engine, path):
            assert os.getpid() != parent_pid
            assert not _parallel_enabled()
            return original_check(engine, path)

        monkeypatch.setattr(check_module.DiagnosticEngine, "check_file", check_without_rule_pool)
        monkeypatch.setenv("BSL_DIAG_PARALLEL_RULES", "1")
        monkeypatch.delenv("BSL_DIAG_LARGE_FILE_SERIAL_BYTES", raising=False)
        assert check_module._large_file_serial_bytes() == 2 * 1024 * 1024

        files = [
            str(_write_bsl(tmp_path, f"large{i}.bsl", 'Пароль = "секрет123";\n')) for i in range(2)
        ]
        monkeypatch.setenv("BSL_DIAG_LARGE_FILE_SERIAL_BYTES", "1")
        monkeypatch.setenv("BSL_DIAG_PARALLEL_WORKERS", "4")

        diags, err = _run_checks(files, select={"BSL012"}, ignore=None, jobs=0)

        assert not err
        assert [(Path(diag.file).name, diag.code) for diag in diags] == [
            ("large0.bsl", "BSL012"),
            ("large1.bsl", "BSL012"),
        ]

    def test_file_pool_retries_after_shutdown(self, tmp_path: Path, monkeypatch) -> None:
        if "fork" not in check_module.mp.get_all_start_methods():
            pytest.skip("The large-file process pool requires fork")

        files = [str(_write_bsl(tmp_path, f"large{i}.bsl", "А = 1;")) for i in range(2)]
        monkeypatch.setenv("BSL_DIAG_LARGE_FILE_SERIAL_BYTES", "1")
        monkeypatch.setenv("BSL_DIAG_PARALLEL_WORKERS", "4")
        pool_closed = False

        class FailingPool:
            def __init__(self, **kwargs):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *args):
                nonlocal pool_closed
                pool_closed = True

            def submit(self, *args, **kwargs):
                future = Future()
                future.set_exception(RuntimeError("worker failed"))
                return future

        def check_after_shutdown(engine, path):
            assert pool_closed
            return [_make_diag(path)]

        monkeypatch.setattr(check_module, "ProcessPoolExecutor", FailingPool)
        monkeypatch.setattr(check_module.DiagnosticEngine, "check_file", check_after_shutdown)

        diags, err = _run_checks(files, select=None, ignore=None, jobs=0)

        assert not err
        assert [diag.file for diag in diags] == files

    @pytest.mark.parametrize(
        ("budget_override", "expected_batches"),
        [
            (None, [{"large", "small-a"}, {"medium", "small-b"}]),
            ("512", [{"large"}, {"medium", "small-a"}, {"small-b"}]),
        ],
    )
    def test_cli_adaptive_file_pool_admits_files_by_memory_budget(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
        budget_override: str | None,
        expected_batches: list[set[str]],
    ) -> None:
        if "fork" not in check_module.mp.get_all_start_methods():
            pytest.skip("The large-file process pool requires fork")

        sizes_mib = {"small-a": 1, "large": 5, "small-b": 1, "medium": 2}
        files = []
        for name, size in sizes_mib.items():
            path = tmp_path / f"{name}.bsl"
            with path.open("wb") as stream:
                stream.truncate(size * 1024 * 1024)
            files.append(str(path))

        if budget_override is None:
            monkeypatch.delenv("BSL_DIAG_MEMORY_BUDGET_MIB", raising=False)
        else:
            monkeypatch.setenv("BSL_DIAG_MEMORY_BUDGET_MIB", budget_override)
        monkeypatch.setenv("BSL_DIAG_PARALLEL_WORKERS", "3")
        monkeypatch.delenv("BSL_DIAG_LARGE_FILE_SERIAL_BYTES", raising=False)
        batches = []

        class RecordingPool:
            def __init__(self, *, max_workers, mp_context):
                assert max_workers == 3

            def __enter__(self):
                return self

            def __exit__(self, *args):
                pass

            def submit(self, worker, fp, **kwargs):
                future = Future()
                future.set_result([_make_diag(fp)])
                return future

        def wait_for_batch(futures, *, return_when):
            batches.append({Path(future.result()[0].file).stem for future in futures})
            return set(futures), set()

        monkeypatch.setattr(check_module, "ProcessPoolExecutor", RecordingPool)
        monkeypatch.setattr(check_module, "wait", wait_for_batch)

        assert check(files, format="json", exit_zero=True, config=BslConfig({})) == 0
        assert batches == expected_batches
        diagnostics = json.loads(capsys.readouterr().out)
        assert {diag["file"] for diag in diagnostics} == set(files)

    def test_no_files_returns_empty(self) -> None:
        diags, err = _run_checks([], select=None, ignore=None, jobs=1)
        assert diags == []
        assert not err

    def test_select_limits_rules(self, tmp_path: Path) -> None:
        f = _write_bsl(tmp_path, "t.bsl", "А = А;\n")
        diags, _ = _run_checks([str(f)], select={"BSL009"}, ignore=None, jobs=1)
        assert all(d.code == "BSL009" for d in diags)

    def test_syntax_error_uses_character_range_after_cyrillic_identifier(
        self, tmp_path: Path
    ) -> None:
        f = _write_bsl(tmp_path, "t.bsl", "Сумма = ;\n")
        diags, err = _run_checks([str(f)], select={"BSL001"}, ignore=None, jobs=1)

        assert not err
        assert [(d.code, d.line, d.character, d.end_character) for d in diags] == [
            ("BSL001", 1, 6, 7)
        ]

    def test_ignore_suppresses_rule(self, tmp_path: Path) -> None:
        f = _write_bsl(tmp_path, "t.bsl", 'Пароль = "с123";\n')
        diags, _ = _run_checks([str(f)], select=None, ignore={"BSL012"}, jobs=1)
        assert not any(d.code == "BSL012" for d in diags)

    def test_check_files_uses_config_select_and_ignore(self, tmp_path: Path) -> None:
        f = _write_bsl(tmp_path, "t.bsl", 'Пароль = "секрет123";\n')
        cfg = BslConfig({"select": ["BSL012"], "ignore": ["BSL012"]})

        diags = check_files([str(f)], config=cfg)

        assert diags == []

    def test_check_files_explicit_select_overrides_config_select(self, tmp_path: Path) -> None:
        f = _write_bsl(tmp_path, "t.bsl", 'Пароль = "секрет123";\n')
        cfg = BslConfig({"select": ["BSL012"]})

        diags = check_files([str(f)], select={"BSL001"}, config=cfg)

        assert diags == []

    def test_check_files_auto_loads_project_config(self, tmp_path: Path) -> None:
        f = _write_bsl(tmp_path, "t.bsl", 'Пароль = "секрет123";\n')
        (tmp_path / "onec-hbk-bsl.toml").write_text(
            'select = ["BSL012"]\nignore = ["BSL012"]\n',
            encoding="utf-8",
        )

        diags = check_files([str(f)])

        assert diags == []


# ---------------------------------------------------------------------------
# _print_json
# ---------------------------------------------------------------------------


class TestPrintJson:
    def test_outputs_valid_json(self, tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
        diag = _make_diag(str(tmp_path / "a.bsl"))
        _print_json([diag])
        captured = capsys.readouterr()
        data = json.loads(captured.out)
        assert isinstance(data, list)
        assert len(data) == 1
        assert data[0]["code"] == "BSL009"

    def test_empty_list_outputs_empty_array(self, capsys: pytest.CaptureFixture) -> None:
        _print_json([])
        captured = capsys.readouterr()
        assert json.loads(captured.out) == []

    def test_json_fields(self, capsys: pytest.CaptureFixture) -> None:
        diag = _make_diag("/some/file.bsl", line=5)
        _print_json([diag])
        captured = capsys.readouterr()
        item = json.loads(captured.out)[0]
        assert "file" in item
        assert "line" in item
        assert item["line"] == 5
        assert item["rule_name"] == "SelfAssign"
        assert item["message"] == "test"


# ---------------------------------------------------------------------------
# check() integration
# ---------------------------------------------------------------------------


class TestCheckIntegration:
    def test_clean_file_returns_0(self, tmp_path: Path) -> None:
        _write_bsl(tmp_path, "clean.bsl", "Процедура Тест()\nКонецПроцедуры\n")
        rc = check([str(tmp_path)], format="text", select={"BSL001"})
        assert rc == 0

    def test_dirty_file_returns_1(self, tmp_path: Path) -> None:
        _write_bsl(tmp_path, "dirty.bsl", 'Пароль = "секрет123";\n')
        rc = check([str(tmp_path)], format="text", select={"BSL012"})
        assert rc == 1

    def test_no_files_returns_0(self, tmp_path: Path) -> None:
        (tmp_path / "readme.txt").write_text("nothing")
        rc = check([str(tmp_path)])
        assert rc == 0

    def test_json_format(self, tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
        _write_bsl(tmp_path, "f.bsl", 'Пароль = "секрет123";\n')
        rc = check([str(tmp_path)], format="json", select={"BSL012"})
        captured = capsys.readouterr()
        data = json.loads(captured.out)
        assert isinstance(data, list)
        assert rc == 1

    def test_sonarqube_format_is_not_public_check_format(self, tmp_path: Path) -> None:
        _write_bsl(tmp_path, "f.bsl", 'Пароль = "секрет123";\n')
        with pytest.raises(ValueError, match="Unsupported output format"):
            check([str(tmp_path)], format="sonarqube", select={"BSL012"})


# ---------------------------------------------------------------------------
# _print_sarif
# ---------------------------------------------------------------------------


class TestPrintSarif:
    def test_valid_sarif_structure(self, tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
        diag = _make_diag(str(tmp_path / "a.bsl"))
        _print_sarif([diag])
        captured = capsys.readouterr()
        data = json.loads(captured.out)
        assert data["version"] == "2.1.0"
        assert "runs" in data
        assert len(data["runs"]) == 1
        run = data["runs"][0]
        assert "tool" in run
        assert "results" in run

    def test_sarif_result_fields(self, tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
        diag = _make_diag(str(tmp_path / "b.bsl"), line=3)
        _print_sarif([diag])
        captured = capsys.readouterr()
        data = json.loads(captured.out)
        result = data["runs"][0]["results"][0]
        assert result["ruleId"] == "BSL009"
        assert result["message"]["text"] == "test"
        assert "locations" in result
        loc = result["locations"][0]["physicalLocation"]
        assert loc["region"]["startLine"] == 3

    def test_sarif_empty_list(self, capsys: pytest.CaptureFixture) -> None:
        _print_sarif([])
        captured = capsys.readouterr()
        data = json.loads(captured.out)
        assert data["runs"][0]["results"] == []

    def test_sarif_relative_path(self, tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
        src = tmp_path / "src"
        src.mkdir()
        diag = _make_diag(str(src / "module.bsl"))
        _print_sarif([diag], project_root=str(tmp_path))
        captured = capsys.readouterr()
        data = json.loads(captured.out)
        uri = data["runs"][0]["results"][0]["locations"][0]["physicalLocation"]["artifactLocation"][
            "uri"
        ]
        assert "module.bsl" in uri
        assert not uri.startswith("/")

    def test_sarif_rule_descriptors(self, tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
        diag = _make_diag(str(tmp_path / "a.bsl"))
        _print_sarif([diag])
        captured = capsys.readouterr()
        data = json.loads(captured.out)
        rules = data["runs"][0]["tool"]["driver"]["rules"]
        assert any(r["id"] == "BSL009" for r in rules)


# ---------------------------------------------------------------------------
# check() — new features
# ---------------------------------------------------------------------------


class TestCheckNewFeatures:
    def test_check_files_public_api_accepts_file_list(self, tmp_path: Path) -> None:
        f = _write_bsl(tmp_path, "модуль.bsl", "А = А;\n")
        diags = check_files([str(f)], select={"BSL009"}, jobs=1)
        assert [d.code for d in diags] == ["BSL009"]

    def test_check_files_does_not_open_symbol_index_by_default(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        f = _write_bsl(tmp_path, "модуль.bsl", "А = А;\n")

        def fail_symbol_index(*args: object, **kwargs: object) -> object:
            raise AssertionError("default check_files must not open SymbolIndex")

        check_module = import_module("onec_hbk_bsl.cli.check")
        monkeypatch.setattr(check_module, "SymbolIndex", fail_symbol_index)
        diags = check_files([str(f)], select={"BSL009"}, jobs=1)
        assert [d.code for d in diags] == ["BSL009"]

    def test_read_paths_from_file_utf8(self, tmp_path: Path) -> None:
        p = tmp_path / "files.txt"
        p.write_text("src/ОбщийМодуль.bsl\n", encoding="utf-8")
        assert read_paths_from_file(str(p)) == ["src/ОбщийМодуль.bsl"]

    def test_exit_zero_suppresses_exit_1(self, tmp_path: Path) -> None:
        _write_bsl(tmp_path, "dirty.bsl", 'Пароль = "секрет123";\n')
        rc = check([str(tmp_path)], format="text", select={"BSL012"}, exit_zero=True)
        assert rc == 0

    def test_sarif_format(self, tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
        _write_bsl(tmp_path, "f.bsl", 'Пароль = "секрет123";\n')
        rc = check([str(tmp_path)], format="sarif", select={"BSL012"})
        captured = capsys.readouterr()
        data = json.loads(captured.out)
        assert "runs" in data
        assert rc == 1

    def test_update_baseline_writes_file_and_exits_0(self, tmp_path: Path) -> None:
        _write_bsl(tmp_path, "f.bsl", 'Пароль = "секрет123";\n')
        baseline_path = str(tmp_path / "b.json")
        rc = check(
            [str(tmp_path)],
            format="text",
            select={"BSL012"},
            update_baseline=baseline_path,
        )
        assert rc == 0
        import json as _json

        with open(baseline_path, encoding="utf-8") as f:
            data = _json.load(f)
        assert isinstance(data, list)
        assert any(item["code"] == "BSL012" for item in data)

    def test_baseline_suppresses_known_issues(self, tmp_path: Path) -> None:
        _write_bsl(tmp_path, "f.bsl", 'Пароль = "секрет123";\n')
        baseline_path = str(tmp_path / "b.json")
        # Create baseline
        check(
            [str(tmp_path)],
            format="text",
            select={"BSL012"},
            update_baseline=baseline_path,
        )
        # Now run with baseline — should be clean
        rc = check(
            [str(tmp_path)],
            format="text",
            select={"BSL012"},
            baseline=baseline_path,
        )
        assert rc == 0

    @pytest.mark.parametrize("in_git", [False, True])
    def test_baseline_distinguishes_modules_with_same_filename(
        self, tmp_path: Path, capsys: pytest.CaptureFixture, in_git: bool
    ) -> None:
        baseline_dir = tmp_path
        if in_git:
            git = shutil.which("git")
            if git is None:
                pytest.skip("Git is unavailable")
            subprocess.run([git, "init", "--quiet", str(tmp_path)], check=True)
            baseline_dir = tmp_path / "ci"
            baseline_dir.mkdir()

        module_a = tmp_path / "CommonModules/A/Ext/Module.bsl"
        module_b = tmp_path / "CommonModules/B/Ext/Module.bsl"
        for module in (module_a, module_b):
            module.parent.mkdir(parents=True)
            module.write_text("Значение = Значение;\n", encoding="utf-8")

        baseline = baseline_dir / "baseline.json"
        assert check([str(module_a)], select={"BSL009"}, update_baseline=str(baseline)) == 0
        assert json.loads(baseline.read_text(encoding="utf-8")) == [
            {"path": "CommonModules/A/Ext/Module.bsl", "code": "BSL009", "line": 1}
        ]
        assert check([str(tmp_path)], format="json", select={"BSL009"}, baseline=str(baseline)) == 1
        diagnostics = json.loads(capsys.readouterr().out)
        assert [(d["file"], d["code"], d["line"]) for d in diagnostics] == [
            (str(module_b.resolve()), "BSL009", 1)
        ]

    def test_legacy_baseline_requests_regeneration(self, tmp_path: Path) -> None:
        source = _write_bsl(tmp_path, "Module.bsl", "Значение = Значение;\n")
        baseline = tmp_path / "baseline.json"
        baseline.write_text(
            '[{"file": "Module.bsl", "code": "BSL009", "line": 1}]', encoding="utf-8"
        )

        with pytest.raises(ValueError, match="--update-baseline"):
            check([str(source)], select={"BSL009"}, baseline=str(baseline))

    def test_config_exclude_removes_file(self, tmp_path: Path) -> None:
        _write_bsl(tmp_path, "skip.bsl", 'Пароль = "секрет123";\n')
        cfg = BslConfig({"exclude": ["skip.bsl"]})
        rc = check([str(tmp_path)], format="text", select={"BSL012"}, config=cfg)
        assert rc == 0

    def test_config_per_file_ignores(self, tmp_path: Path) -> None:
        _write_bsl(tmp_path, "legacy.bsl", 'Пароль = "секрет123";\n')
        cfg = BslConfig({"per-file-ignores": {"legacy.bsl": ["BSL012"]}})
        rc = check([str(tmp_path)], format="text", select={"BSL012"}, config=cfg)
        assert rc == 0

    def test_config_select_is_used_when_cli_select_is_absent(self, tmp_path: Path) -> None:
        _write_bsl(tmp_path, "t.bsl", 'Пароль = "секрет123";\n')
        cfg = BslConfig({"select": ["BSL012"]})
        rc = check([str(tmp_path)], format="text", config=cfg)
        assert rc == 1

    def test_explicit_text_overrides_json_config(
        self,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        _write_bsl(tmp_path, "t.bsl", 'Пароль = "секрет123";\n')
        cfg = BslConfig({"format": "json", "select": ["BSL012"]})

        rc = check([str(tmp_path)], format="text", config=cfg)

        assert rc == 1
        assert "BSL012" in capsys.readouterr().err

    def test_explicit_jobs_zero_overrides_config(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        _write_bsl(tmp_path, "t.bsl", "А = 1;\n")
        cfg = BslConfig({"jobs": 8})
        captured: dict[str, int] = {}

        def fake_run_checks(_files, *, jobs, **_kwargs):
            captured["jobs"] = jobs
            return [], False

        monkeypatch.setattr(check_module, "_run_checks", fake_run_checks)
        assert check([str(tmp_path)], jobs=0, config=cfg) == 0
        assert captured["jobs"] == 0

    def test_explicit_false_overrides_exit_zero_config(self, tmp_path: Path) -> None:
        _write_bsl(tmp_path, "t.bsl", 'Пароль = "секрет123";\n')
        cfg = BslConfig({"exit-zero": True})

        rc = check(
            [str(tmp_path)],
            format="text",
            select={"BSL012"},
            exit_zero=False,
            config=cfg,
        )

        assert rc == 1

    def test_config_ignore_is_used_when_cli_ignore_is_absent(self, tmp_path: Path) -> None:
        _write_bsl(tmp_path, "t.bsl", 'Пароль = "секрет123";\n')
        cfg = BslConfig({"ignore": ["BSL012"]})
        rc = check([str(tmp_path)], format="text", select={"BSL012"}, config=cfg)
        assert rc == 0

    def test_cli_select_overrides_config_select(self, tmp_path: Path) -> None:
        _write_bsl(tmp_path, "t.bsl", 'Пароль = "секрет123";\n')
        cfg = BslConfig({"select": ["BSL012"]})
        rc = check([str(tmp_path)], format="text", select={"BSL001"}, config=cfg)
        assert rc == 0

    def test_config_threshold_applied(self, tmp_path: Path) -> None:
        # Very short max line length — should trigger BSL001
        long_line = "А" * 50 + ";\n"
        _write_bsl(tmp_path, "t.bsl", long_line)
        cfg = BslConfig({"max-line-length": 10})
        rc = check([str(tmp_path)], format="text", select={"BSL001"}, config=cfg)
        assert rc == 1


# ---------------------------------------------------------------------------
# list_rules
# ---------------------------------------------------------------------------


class TestListRules:
    def test_list_rules_does_not_raise(self) -> None:
        # Just ensure it runs without error
        list_rules()

    def test_list_rules_with_tag_filter(self) -> None:
        # Tag filter should not raise
        list_rules(tag="security")

    def test_list_rules_unknown_tag_shows_nothing(self) -> None:
        # Unknown tag returns 0 results, but doesn't raise
        list_rules(tag="nonexistent_tag_xyz")
