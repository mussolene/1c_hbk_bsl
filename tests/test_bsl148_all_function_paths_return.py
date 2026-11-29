"""BSL148 AllFunctionPathMustHaveReturn — BSLLS fixture parity (default loop option)."""

from __future__ import annotations

from pathlib import Path

import pytest

from onec_hbk_bsl.analysis.diagnostics import DiagnosticEngine, Severity
from tests.diagnostic_test_support import BSLLS_TEST_RESOURCES

_FIXTURE = BSLLS_TEST_RESOURCES / "diagnostics/AllFunctionPathMustHaveReturnDiagnostic.bsl"


@pytest.mark.external_bslls
@pytest.mark.skipif(not _FIXTURE.is_file(), reason="set BSLLS_SOURCE_ROOT to a BSLLS checkout")
def test_bsl148_matches_bslls_default_fixture() -> None:
    engine = DiagnosticEngine(select={"BSL148"})
    diags = [d for d in engine.check_file(str(_FIXTURE)) if d.code == "BSL148"]
    lines = sorted({d.line for d in diags})
    assert lines == [1, 26, 94, 103, 132]


@pytest.mark.external_bslls
@pytest.mark.skipif(not _FIXTURE.is_file(), reason="set BSLLS_SOURCE_ROOT to a BSLLS checkout")
def test_bsl148_loops_false_adds_for_loop_case() -> None:
    engine = DiagnosticEngine(
        select={"BSL148"},
        bsl148_loops_executed_at_least_once=False,
    )
    diags = [d for d in engine.check_file(str(_FIXTURE)) if d.code == "BSL148"]
    lines = sorted({d.line for d in diags})
    assert lines == [1, 26, 37, 94, 103, 132]


def test_bsl148_ignores_return_in_nested_routine(tmp_path: Path) -> None:
    content = (
        "Функция Внешняя()\n"
        "    Функция Внутренняя()\n"
        "        Возврат Истина;\n"
        "    КонецФункции\n"
        "КонецФункции\n"
    )
    path = tmp_path / "nested_return.bsl"
    path.write_text(content, encoding="utf-8")
    engine = DiagnosticEngine(select={"BSL148"})
    diags = [d for d in engine.check_file(str(path)) if d.code == "BSL148"]
    assert diags == []


def test_bsl148_nested_if_with_total_returns_is_not_reported(tmp_path: Path) -> None:
    content = (
        "Функция Внешняя(Флаг)\n"
        "    Если Флаг Тогда\n"
        "        Если Истина Тогда\n"
        "            Возврат 1;\n"
        "        Иначе\n"
        "            Возврат 2;\n"
        "        КонецЕсли;\n"
        "    Иначе\n"
        "        Возврат 3;\n"
        "    КонецЕсли;\n"
        "КонецФункции\n"
    )
    path = tmp_path / "nested_if_total_returns.bsl"
    path.write_text(content, encoding="utf-8")
    diags = [
        d for d in DiagnosticEngine(select={"BSL148"}).check_file(str(path)) if d.code == "BSL148"
    ]
    assert diags == []


def test_bsl148_anchor_points_to_function_identifier(tmp_path: Path) -> None:
    content = (
        "Функция Тест(Флаг)\n"
        "    Если Флаг Тогда\n"
        "        Возврат 1;\n"
        "    ИначеЕсли Не Флаг Тогда\n"
        "        Возврат 0;\n"
        "    КонецЕсли;\n"
        "КонецФункции\n"
    )
    path = tmp_path / "anchor_identifier.bsl"
    path.write_text(content, encoding="utf-8")
    diags = [
        d for d in DiagnosticEngine(select={"BSL148"}).check_file(str(path)) if d.code == "BSL148"
    ]
    assert len(diags) == 1
    assert diags[0].line == 1
    assert diags[0].character == 8
    assert diags[0].end_character > diags[0].character
    assert diags[0].severity == Severity.ERROR


def test_bsl148_reuses_indexed_function_nodes(tmp_path: Path, monkeypatch) -> None:
    from onec_hbk_bsl.analysis import diagnostics as diagnostics_module

    original = diagnostics_module.bsl148_function_name_spans
    observed_counts: list[int] = []

    def wrapped(*args, **kwargs):
        function_nodes = kwargs.get("function_nodes")
        observed_counts.append(len(function_nodes) if function_nodes is not None else -1)
        return original(*args, **kwargs)

    monkeypatch.setattr(diagnostics_module, "bsl148_function_name_spans", wrapped)
    path = tmp_path / "indexed_functions.bsl"
    path.write_text(
        "Функция Тест(Флаг)\n"
        "    Если Флаг Тогда\n"
        "        Возврат 1;\n"
        "    ИначеЕсли Не Флаг Тогда\n"
        "        Возврат 0;\n"
        "    КонецЕсли;\n"
        "КонецФункции\n",
        encoding="utf-8",
    )

    DiagnosticEngine(select={"BSL148"}).check_file(str(path))

    assert observed_counts == [1]


def test_bsl148_simple_trailing_if_without_else_is_not_reported(tmp_path: Path) -> None:
    content = (
        "Функция Тест(Флаг)\n"
        "    Если Флаг Тогда\n"
        "        Возврат 1;\n"
        "    КонецЕсли;\n"
        "КонецФункции\n"
    )
    path = tmp_path / "simple_trailing_if.bsl"
    path.write_text(content, encoding="utf-8")
    diags = [
        d for d in DiagnosticEngine(select={"BSL148"}).check_file(str(path)) if d.code == "BSL148"
    ]
    assert diags == []


def test_bsl148_try_except_with_guaranteed_returns_is_not_reported(tmp_path: Path) -> None:
    content = (
        "Функция Тест(Флаг)\n"
        "    Попытка\n"
        "        Если Флаг Тогда\n"
        "            Возврат 1;\n"
        "        Иначе\n"
        "            Возврат 2;\n"
        "        КонецЕсли;\n"
        "    Исключение\n"
        "        Возврат 0;\n"
        "    КонецПопытки;\n"
        "КонецФункции\n"
    )
    path = tmp_path / "try_except_returns.bsl"
    path.write_text(content, encoding="utf-8")
    diags = [
        d for d in DiagnosticEngine(select={"BSL148"}).check_file(str(path)) if d.code == "BSL148"
    ]
    assert diags == []


def test_bsl148_try_except_missing_except_return_is_reported(tmp_path: Path) -> None:
    content = (
        "Функция Тест()\n"
        "    Попытка\n"
        "        Возврат 1;\n"
        "    Исключение\n"
        "        Сообщить(ОписаниеОшибки());\n"
        "    КонецПопытки;\n"
        "КонецФункции\n"
    )
    path = tmp_path / "try_except_missing_except_return.bsl"
    path.write_text(content, encoding="utf-8")
    diags = [
        d for d in DiagnosticEngine(select={"BSL148"}).check_file(str(path)) if d.code == "BSL148"
    ]
    assert [d.line for d in diags] == [1]


def test_bsl148_try_except_followed_by_return_is_not_reported(tmp_path: Path) -> None:
    content = (
        "Функция Тест()\n"
        "    Попытка\n"
        "        Значение = ПолучитьЗначение();\n"
        "    Исключение\n"
        "        ВызватьИсключение;\n"
        "    КонецПопытки;\n"
        "    Возврат Значение;\n"
        "КонецФункции\n"
    )
    path = tmp_path / "try_except_then_return.bsl"
    path.write_text(content, encoding="utf-8")
    diags = [
        d for d in DiagnosticEngine(select={"BSL148"}).check_file(str(path)) if d.code == "BSL148"
    ]
    assert diags == []


def test_bsl148_branch_with_statements_before_return_is_not_reported(tmp_path: Path) -> None:
    content = (
        "Функция Тест(Флаг)\n"
        "    Если Флаг Тогда\n"
        "        Значение = 1;\n"
        "        Подготовить(Значение);\n"
        "        Возврат Значение;\n"
        "    Иначе\n"
        "        Возврат 0;\n"
        "    КонецЕсли;\n"
        "КонецФункции\n"
    )
    path = tmp_path / "branch_statements_before_return.bsl"
    path.write_text(content, encoding="utf-8")
    diags = [
        d for d in DiagnosticEngine(select={"BSL148"}).check_file(str(path)) if d.code == "BSL148"
    ]
    assert diags == []


def test_bsl148_branch_with_comments_before_return_is_not_reported(tmp_path: Path) -> None:
    content = (
        "Функция Тест(Флаг)\n"
        "    Если Флаг Тогда\n"
        "        // пояснение перед возвратом\n"
        "        Возврат 1;\n"
        "    Иначе\n"
        "        Возврат 0;\n"
        "    КонецЕсли;\n"
        "КонецФункции\n"
    )
    path = tmp_path / "branch_comments_before_return.bsl"
    path.write_text(content, encoding="utf-8")
    diags = [
        d for d in DiagnosticEngine(select={"BSL148"}).check_file(str(path)) if d.code == "BSL148"
    ]
    assert diags == []


def test_bsl148_terminal_loop_branch_reports_when_body_can_continue(
    tmp_path: Path,
) -> None:
    content = (
        "Функция Найти(Коллекция, Поиск)\n"
        '    Если ТипЗнч(Поиск) = Тип("Число") Тогда\n'
        "        Возврат Неопределено;\n"
        "    Иначе\n"
        "        Для Каждого Элемент Из Коллекция Цикл\n"
        "            Если Элемент = Поиск Тогда\n"
        "                Возврат Элемент;\n"
        "            КонецЕсли;\n"
        "        КонецЦикла;\n"
        "    КонецЕсли;\n"
        "КонецФункции\n"
    )
    path = tmp_path / "terminal_loop_branch_default.bsl"
    path.write_text(content, encoding="utf-8")
    diags = [
        d for d in DiagnosticEngine(select={"BSL148"}).check_file(str(path)) if d.code == "BSL148"
    ]
    assert [d.line for d in diags] == [1]


def test_bsl148_terminal_loop_branch_can_report_when_loop_assumption_is_disabled(
    tmp_path: Path,
) -> None:
    content = (
        "Функция Найти(Коллекция, Поиск)\n"
        '    Если ТипЗнч(Поиск) = Тип("Число") Тогда\n'
        "        Возврат Неопределено;\n"
        "    Иначе\n"
        "        Для Каждого Элемент Из Коллекция Цикл\n"
        "            Если Элемент = Поиск Тогда\n"
        "                Возврат Элемент;\n"
        "            КонецЕсли;\n"
        "        КонецЦикла;\n"
        "    КонецЕсли;\n"
        "КонецФункции\n"
    )
    path = tmp_path / "terminal_loop_branch_strict.bsl"
    path.write_text(content, encoding="utf-8")
    engine = DiagnosticEngine(
        select={"BSL148"},
        bsl148_loops_executed_at_least_once=False,
    )
    diags = [d for d in engine.check_file(str(path)) if d.code == "BSL148"]
    assert [d.line for d in diags] == [1]


def test_bsl148_terminal_loop_with_guaranteed_body_return_is_not_reported(
    tmp_path: Path,
) -> None:
    content = (
        "Функция Первый(Коллекция)\n"
        "    Для Каждого Элемент Из Коллекция Цикл\n"
        "        Возврат Элемент;\n"
        "    КонецЦикла;\n"
        "КонецФункции\n"
    )
    path = tmp_path / "terminal_loop_body_returns.bsl"
    path.write_text(content, encoding="utf-8")
    diags = [
        d for d in DiagnosticEngine(select={"BSL148"}).check_file(str(path)) if d.code == "BSL148"
    ]
    assert diags == []


@pytest.mark.parametrize(
    ("loop_tail", "function_tail", "reported_by_default"),
    [
        ("", "", False),
        ("", "    // Конец поиска\n", False),
        ("        Прервать;\n", "", True),
        ("", "    ЗавершитьПоиск();\n", True),
        ("        Пока Проверить() Цикл\n            Прервать;\n        КонецЦикла;\n", "", False),
    ],
)
def test_bsl148_terminal_top_level_loop_respects_loop_assumption(
    tmp_path: Path, loop_tail: str, function_tail: str, reported_by_default: bool
) -> None:
    path = tmp_path / "terminal_loop.bsl"
    path.write_text(
        "Функция Найти(Коллекция, Поиск)\n"
        "    Для Каждого Элемент Из Коллекция Цикл\n"
        "        Если Элемент = Поиск Тогда\n"
        "            Возврат Элемент;\n"
        "        КонецЕсли;\n"
        f"{loop_tail}"
        "    КонецЦикла;\n"
        f"{function_tail}"
        "КонецФункции\n",
        encoding="utf-8",
    )

    for assume_executed, reported in ((True, reported_by_default), (False, True)):
        engine = DiagnosticEngine(
            select={"BSL148"},
            bsl148_loops_executed_at_least_once=assume_executed,
        )
        diags = engine.check_file(str(path))
        assert [(d.line, d.character, d.end_character) for d in diags] == (
            [(1, 8, 13)] if reported else []
        )


@pytest.mark.parametrize(
    ("loop_header", "loop_body"),
    [
        (
            "Для Каждого Элемент Из Коллекция Цикл",
            "Если Флаг Тогда\n            Прервать;\n        КонецЕсли;\n        Возврат Элемент;",
        ),
        (
            "Пока Истина Цикл",
            "Если Флаг Тогда\n            Возврат 1;\n        КонецЕсли;\n        Прервать;",
        ),
    ],
)
def test_bsl148_break_exits_loop_with_return(tmp_path: Path, loop_header: str, loop_body: str):
    path = tmp_path / "break_with_return.bsl"
    path.write_text(
        "Функция Найти(Коллекция, Флаг)\n"
        f"    {loop_header}\n"
        f"        {loop_body}\n"
        "    КонецЦикла;\n"
        "КонецФункции\n",
        encoding="utf-8",
    )

    for assume_executed in (True, False):
        engine = DiagnosticEngine(
            select={"BSL148"},
            bsl148_loops_executed_at_least_once=assume_executed,
        )
        assert [d.line for d in engine.check_file(str(path))] == [1]


@pytest.mark.parametrize(
    "body",
    [
        "Возврат 1;\nПрервать;",
        "Если Флаг Тогда\nВозврат 1;\nПрервать;\nКонецЕсли;",
    ],
)
def test_bsl148_ignores_break_after_return_in_same_block(tmp_path: Path, body: str) -> None:
    path = tmp_path / "unreachable_break.bsl"
    content = f"Функция Найти(Флаг)\nПока Истина Цикл\n{body}\nКонецЦикла;\nКонецФункции"

    assert DiagnosticEngine(select={"BSL148"}).check_content(str(path), content) == []


def test_bsl148_preprocessor_branches_with_total_returns_are_not_reported(
    tmp_path: Path,
) -> None:
    content = (
        "Функция ТестВсеПутиСВозвратом()\n"
        "    Если Условие1 Тогда\n"
        "        #Если Сервер Тогда\n"
        "            Если Условие2 Тогда\n"
        "                Возврат 1;\n"
        "            Иначе\n"
        "                Возврат 2;\n"
        "            КонецЕсли;\n"
        "        #Иначе\n"
        "            Возврат 4;\n"
        "        #КонецЕсли\n"
        "    Иначе\n"
        "        Возврат 5;\n"
        "    КонецЕсли;\n"
        "КонецФункции\n"
    )
    path = tmp_path / "preprocessor_all_paths_return.bsl"
    path.write_text(content, encoding="utf-8")
    diags = [
        d for d in DiagnosticEngine(select={"BSL148"}).check_file(str(path)) if d.code == "BSL148"
    ]
    assert diags == []


def test_bsl148_loop_followed_by_return_is_not_reported_when_loop_can_be_skipped(
    tmp_path: Path,
) -> None:
    content = (
        "Функция ПроверкаПрерыванийИПродолжений()\n"
        "    Пока Выборка.Следующий() Цикл\n"
        "        Если РезультатыОтбора.Количество() >= МаксКоличествоВыбранных Тогда\n"
        "            Прервать;\n"
        "        КонецЕсли;\n"
        "    КонецЦикла;\n"
        "    Возврат 1;\n"
        "КонецФункции\n"
    )
    path = tmp_path / "loop_then_return_strict.bsl"
    path.write_text(content, encoding="utf-8")
    engine = DiagnosticEngine(
        select={"BSL148"},
        bsl148_loops_executed_at_least_once=False,
    )
    diags = [d for d in engine.check_file(str(path)) if d.code == "BSL148"]
    assert diags == []
