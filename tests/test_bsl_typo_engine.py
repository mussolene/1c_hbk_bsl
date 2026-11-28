from __future__ import annotations

from onec_hbk_bsl.analysis.bsl_typo import (
    contains_cyrillic_letter,
    contains_latin_letter,
    split_by_character_type_camel_case,
)
from onec_hbk_bsl.analysis.bsl_typo.candidates import (
    _collect_forced_source_token_candidates,
    collect_spell_candidates,
)
from onec_hbk_bsl.analysis.diagnostics import DiagnosticEngine
from onec_hbk_bsl.parser.bsl_parser import BslParser


def test_forced_source_candidates_keep_unicode_ranges_and_skip_negative_twins() -> None:
    name = "ПрефиксРасшифровкиФормулы"
    content = (
        "// 😀 кириллица и ё\r\n"
        f"\tПерем {name};\r\n"
        "Перем РасшифровкаФормулы;\n"
        "// Перем РасшифровкиФормулы;\n"
        f"Var {name};"
    )
    candidates = _collect_forced_source_token_candidates(content.encode())
    assert [(c.text, c.line, c.character, c.end_line, c.end_character) for c in candidates] == [
        (name, 2, 7, 2, 7 + len(name)),
        (name, 5, 4, 5, 4 + len(name)),
    ]


def test_forced_source_candidates_do_not_rescan_source_prefixes(monkeypatch) -> None:
    def reject_prefix_scan(*args, **kwargs):
        raise AssertionError("coordinates must use the line index")

    monkeypatch.setattr(
        "onec_hbk_bsl.analysis.bsl_typo.candidates._line_char_from_byte_offset",
        reject_prefix_scan,
    )
    content = "Перем РасшифровкиФормулы;\n" * 1000
    candidates = _collect_forced_source_token_candidates(content.encode())
    assert len(candidates) == 1000
    assert candidates[-1].line == 1000
    assert candidates[-1].character == 6
    assert candidates[-1].end_character == 6 + len("РасшифровкиФормулы")


def test_cyrillic_pe_is_not_latin() -> None:
    assert contains_cyrillic_letter("П")
    assert not contains_latin_letter("П")
    assert contains_latin_letter("P")


def test_camel_case_split_keeps_cyrillic_parts() -> None:
    assert split_by_character_type_camel_case("ВаринатыОплаты") == ["Варинаты", "Оплаты"]


def test_domain_vzaimoraschet_tokens_are_not_typos(tmp_path) -> None:
    path = tmp_path / "Module.bsl"
    path.write_text(
        'Процедура Тест()\n    Сообщить("Взаиморасчетами");\nКонецПроцедуры\n',
        encoding="utf-8",
    )

    diags = DiagnosticEngine(select={"BSL256"}).check_file(str(path))

    assert not any("Взаиморасчет" in diag.message for diag in diags)


def test_bslls_typo_prefers_later_bad_part_when_code_prefix_is_accepted(tmp_path) -> None:
    path = tmp_path / "Module.bsl"
    path.write_text(
        (
            "Процедура Тест()\n"
            '    ПроизвРасхСО = ПолучитьПодчиненныйЭлемент("ПроизвРасхСО");\n'
            "КонецПроцедуры\n"
        ),
        encoding="utf-8",
    )

    diags = [
        diag
        for diag in DiagnosticEngine(select={"BSL256"}).check_file(str(path))
        if diag.code == "BSL256"
    ]

    assert diags


def test_bslls_typo_reports_string_abbreviations_after_ignored_latin_homoglyph(
    tmp_path,
) -> None:
    path = tmp_path / "Module.bsl"
    path.write_text(
        (
            "Процедура Тест()\n"
            '    Сообщить("Уточните cумму страховых взносов в стр.080 подр.1");\n'
            "КонецПроцедуры\n"
        ),
        encoding="utf-8",
    )

    diags = [
        diag
        for diag in DiagnosticEngine(select={"BSL256"}).check_file(str(path))
        if diag.code == "BSL256"
    ]

    assert diags


def test_typo_candidates_from_materialized_nodes_match_tree_walk() -> None:
    content = (
        "Процедура Тест()\n"
        "    ВаринатыОплаты = Объект.ВаринатыОплаты;\n"
        '    Сообщить("Варинаты оплаты");\n'
        "КонецПроцедуры\n"
    )
    tree = BslParser().parse_content(content, file_path="Module.bsl")
    root = tree.root_node
    nodes_by_type = {"identifier": [], "property": [], "string": []}
    stack = [root]
    while stack:
        node = stack.pop()
        node_type = getattr(node, "type", None)
        if node_type in nodes_by_type:
            nodes_by_type[node_type].append(node)
        stack.extend(reversed(getattr(node, "children", ()) or ()))

    walked = collect_spell_candidates(tree=tree)
    materialized = collect_spell_candidates(tree=tree, nodes_by_type=nodes_by_type)

    assert materialized == walked


def test_typo_reports_each_module_variable_in_a_shared_declaration(tmp_path) -> None:
    path = tmp_path / "Module.bsl"
    path.write_text(
        "Перем ПоздниееПодтверждение, ВаринатыОплаты;\n"
        "Перем ПравильныйВариант;\n"
        "Процедура Тест()\n"
        "    Перем ПоздниееПодтверждение;\n"
        '    Сообщить("Поздниее");\n'
        "КонецПроцедуры\n",
        encoding="utf-8",
    )

    diagnostics = DiagnosticEngine(select={"BSL256"}).check_file(str(path))
    assert [(d.line, d.character, d.end_character, d.message) for d in diagnostics] == [
        (1, 6, 27, 'Возможная опечатка в "Поздниее"'),
        (1, 29, 43, 'Возможная опечатка в "Варинаты"'),
        (4, 10, 31, 'Возможная опечатка в "Поздниее"'),
        (5, 13, 23, 'Возможная опечатка в "Поздниее"'),
    ]


def test_repeated_typo_fragment_emits_one_diagnostic(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(
        "onec_hbk_bsl.analysis.bslls_typo.default_spell_fn",
        lambda word: word == "Атмена",
    )
    path = tmp_path / "Module.bsl"
    path.write_text(
        'Процедура Тест()\n    Сообщить("Атмена Атмена");\nКонецПроцедуры\n',
        encoding="utf-8",
    )

    diagnostics = DiagnosticEngine(select={"BSL256"}).check_file(str(path))

    assert len(diagnostics) == 1
    assert diagnostics[0].code == "BSL256"


def test_typo_respects_dictionary_exceptions_before_forced_tokens(tmp_path) -> None:
    path = tmp_path / "Module.bsl"
    path.write_text(
        "Процедура Перезаполнить()\n"
        '    Сообщить("Перезаполнить документ");\n'
        '    Сообщить("Перезаполнить многострочность");\n'
        '    Сообщить("Многострочность");\n'
        '    Сообщить("Перезаполнить Варинаты");\n'
        "КонецПроцедуры\n",
        encoding="utf-8",
    )

    diagnostics = DiagnosticEngine(select={"BSL256"}).check_file(str(path))
    assert [(d.line, d.message) for d in diagnostics] == [
        (3, 'Возможная опечатка в "многострочность"'),
        (5, 'Возможная опечатка в "Варинаты"'),
    ]


def test_distinct_typo_fragments_in_one_candidate_emit_one_diagnostic(
    tmp_path, monkeypatch
) -> None:
    monkeypatch.setattr(
        "onec_hbk_bsl.analysis.bslls_typo.default_spell_fn",
        lambda word: word in {"Атмена", "Варинаты"},
    )
    path = tmp_path / "Module.bsl"
    path.write_text(
        'Процедура Тест()\n    Сообщить("Атмена Варинаты");\nКонецПроцедуры\n',
        encoding="utf-8",
    )

    diagnostics = DiagnosticEngine(select={"BSL256"}).check_file(str(path))

    assert len(diagnostics) == 1
    assert diagnostics[0].code == "BSL256"


def test_typo_worker_preserves_occurrence_word_and_range(monkeypatch) -> None:
    from onec_hbk_bsl.analysis.bsl_typo.models import SpellCandidate
    from onec_hbk_bsl.analysis.diagnostic.diagnostic_runtime.runner import (
        _run_bsl256_typo_candidates,
    )

    monkeypatch.setattr(
        "onec_hbk_bsl.analysis.bsl_typo.engine.default_spell_fn",
        lambda word: word == "Поздниее",
    )
    candidate = SpellCandidate("Поздниее", 2, 7, 2, 15, "string")
    diagnostics = _run_bsl256_typo_candidates("m.bsl", [candidate])
    assert [(d.line, d.character, d.end_line, d.end_character, d.message) for d in diagnostics] == [
        (2, 7, 2, 15, 'Возможная опечатка в "Поздниее"')
    ]
