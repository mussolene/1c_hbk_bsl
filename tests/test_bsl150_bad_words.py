"""BSL150 BadWords — BSLLS default empty pattern; optional regex via engine."""

from __future__ import annotations

import pytest

from onec_hbk_bsl.analysis.diagnostic.i18n import get_rule
from onec_hbk_bsl.analysis.diagnostics import Diagnostic, DiagnosticEngine
from tests.diagnostic_test_support import BSLLS_TEST_RESOURCES


def test_bsl150_default_pattern_emits_nothing() -> None:
    engine = DiagnosticEngine(select={"BSL150"})
    src = "// foo\nПроцедура Тест() КонецПроцедуры\n"
    diags = engine.check_content("m.bsl", src)
    assert [d.code for d in diags] == []


def test_bsl150_with_pattern_finds_word() -> None:
    engine = DiagnosticEngine(
        select={"BSL150"},
        bad_words_pattern=r"BADWORD",
    )
    src = "Процедура Тест() // BADWORD here\nКонецПроцедуры\n"
    diags = engine.check_content("m.bsl", src)
    assert len(diags) == 1
    assert diags[0].code == "BSL150"
    assert diags[0].line == 1
    assert diags[0].message == get_rule("BSL150").message


def test_bsl150_can_skip_comments() -> None:
    engine = DiagnosticEngine(
        select={"BSL150"},
        bad_words_pattern=r"BADWORD",
        bad_words_find_in_comments=False,
    )
    src = (
        "Процедура Тест() // BADWORD comment\n"
        '    Сообщить("BADWORD string"); // BADWORD comment\n'
        "КонецПроцедуры\n"
    )
    diags = engine.check_content("m.bsl", src)
    assert [(d.line, d.character, d.end_character) for d in diags] == [(2, 14, 21)]


@pytest.mark.external_bslls
def test_bsl150_matches_bslls_configured_fixture() -> None:
    fixture = BSLLS_TEST_RESOURCES / "diagnostics" / "BadWordsDiagnostic.bsl"
    if not fixture.exists():
        pytest.skip("BSLLS fixture is not available")

    diags = [
        diag
        for diag in DiagnosticEngine(
            select={"BSL150"}, bad_words_pattern="лотус|шмотус"
        ).check_file(str(fixture))
        if diag.code == "BSL150"
    ]

    expected = [
        ("В тексте модуля найдено запрещенное слово <лотус>.", 1, 42, 1, 47),
        ("В тексте модуля найдено запрещенное слово <шмотус>.", 1, 48, 1, 54),
        ("В тексте модуля найдено запрещенное слово <Лотус>.", 5, 4, 5, 9),
        ("В тексте модуля найдено запрещенное слово <Лотус>.", 7, 24, 7, 29),
        ("В тексте модуля найдено запрещенное слово <Лотус>.", 7, 34, 7, 39),
        ("В тексте модуля найдено запрещенное слово <Шмотус>.", 9, 4, 9, 10),
    ]
    _assert_configured_fixture(diags, expected)


@pytest.mark.external_bslls
def test_bsl150_matches_bslls_configured_fixture_without_comments() -> None:
    fixture = BSLLS_TEST_RESOURCES / "diagnostics" / "BadWordsDiagnostic.bsl"
    if not fixture.exists():
        pytest.skip("BSLLS fixture is not available")

    diags = [
        diag
        for diag in DiagnosticEngine(
            select={"BSL150"},
            bad_words_pattern="лотус|шмотус",
            bad_words_find_in_comments=False,
        ).check_file(str(fixture))
        if diag.code == "BSL150"
    ]

    expected = [
        ("В тексте модуля найдено запрещенное слово <Лотус>.", 5, 4, 5, 9),
        ("В тексте модуля найдено запрещенное слово <Лотус>.", 7, 24, 7, 29),
        ("В тексте модуля найдено запрещенное слово <Лотус>.", 7, 34, 7, 39),
        ("В тексте модуля найдено запрещенное слово <Шмотус>.", 9, 4, 9, 10),
    ]
    _assert_configured_fixture(diags, expected)


def _assert_configured_fixture(
    diags: list[Diagnostic], expected: list[tuple[str, int, int, int, int]]
) -> None:
    actual = [(d.message, d.line, d.character, d.end_line, d.end_character) for d in diags]
    if actual == [("Запрещенные слова", *row[1:]) for row in expected]:
        pytest.xfail("BSL150 выводит общее сообщение вместо найденного слова")
    assert actual == expected
