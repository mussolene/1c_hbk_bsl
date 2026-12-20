"""
BSL type inference engine — pure AST walk, no regex on source text.

Grammar node types (tree-sitter-hbk), verified against the compiled
tree_sitter_hbk grammar rather than assumed from syntax alone:
  source_file
  procedure_definition / function_definition
    identifier          — name
    parameters
      parameter
        VAL_KEYWORD?
        identifier      — param name
    <body nodes>
    ENDPROCEDURE_KEYWORD / ENDFUNCTION_KEYWORD
  assignment_statement
    identifier | property_access   — LHS
    =
    expression                     — RHS
    ;
  expression
    new_expression                 — Новый Тип(...)
      NEW_KEYWORD
      identifier                   — type name
      arguments
    call_expression                — chain ending in a method call
      access                       — possibly nested, see below
      .
      method_call
        identifier                 — method name
        arguments
    property_access                — chain ending in a bare property (no call)
      access                       — base or nested access, same shape as
                                      call_expression's leading segment
      .
      property
    identifier                     — variable reference
    binary_expression               — <expr> <operator> <expr>, e.g. `=`/`ИЛИ`
      expression
      operator
      expression
    method_call                    — a *bare* function call with no object
                                      base, e.g. `Тип(...)`/`ТипЗнч(...)`
                                      (not wrapped in access/call_expression)
      identifier
      arguments
        (
        expression
        )
    const_expression
      string
        "
        string_content
        "
  access                           — a chain segment; nests for multi-hop
                                      chains, e.g. `Запрос.Выполнить().Выгрузить()`
                                      is access(access(access(id)."."method_call)
                                      "."method_call) — an *intermediate* hop's
                                      method_call/property lives INSIDE the
                                      access subtree, not just at the top.
    access | identifier            — base or nested access
    . method_call | . property
  var_statement
    VAR_KEYWORD
    identifier+
    ;
  for_each_statement
    FOR_KEYWORD / EACH_KEYWORD
    identifier                     — iterator variable
    IN_KEYWORD
    expression                     — collection
    DO_KEYWORD
    <body>
    ENDDO_KEYWORD
  for_statement
    FOR_KEYWORD
    identifier
    = / BY_KEYWORD / TO_KEYWORD
    expression
    DO_KEYWORD / CYCLE_KEYWORD
    <body>
    ENDDO_KEYWORD / ENDCYCLE_KEYWORD
  if_statement
    IF_KEYWORD
    expression                     — condition
    THEN_KEYWORD
    <Тогда-branch body nodes as direct children>
    elseif_clause*
      ELSIF_KEYWORD
      expression
      THEN_KEYWORD
      <body nodes>
    else_clause?
      ELSE_KEYWORD
      <body nodes>
    ENDIF_KEYWORD
    ;
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from onec_hbk_bsl.analysis.diagnostic.helpers.config_helpers import (
    current_module_xml_context,
)
from onec_hbk_bsl.analysis.lsp_positions import root_source_lines
from onec_hbk_bsl.indexer.metadata_registry import collection_for_alias

# ---------------------------------------------------------------------------
# Return-type table  (object_type.method_name → return_type, all lower-case)
# ---------------------------------------------------------------------------

RETURN_TYPE_MAP: dict[str, str] = {
    # Запрос
    "запрос.выполнить": "РезультатЗапроса",
    "query.execute": "РезультатЗапроса",
    # РезультатЗапроса
    "результатзапроса.выбрать": "ВыборкаИзРезультатаЗапроса",
    "queryresult.choose": "ВыборкаИзРезультатаЗапроса",
    "результатзапроса.выгрузить": "ТаблицаЗначений",
    "queryresult.unload": "ТаблицаЗначений",
    # ТаблицаЗначений
    "таблицазначений.найти": "СтрокаТаблицыЗначений",
    "valuetable.find": "СтрокаТаблицыЗначений",
    "таблицазначений.добавить": "СтрокаТаблицыЗначений",
    "valuetable.add": "СтрокаТаблицыЗначений",
    "таблицазначений.вставить": "СтрокаТаблицыЗначений",
    "valuetable.insert": "СтрокаТаблицыЗначений",
    "таблицазначений.скопировать": "ТаблицаЗначений",
    "valuetable.copy": "ТаблицаЗначений",
    # Дерево значений
    "деревозначений.строки": "КоллекцияСтрокДереваЗначений",
    # Список значений
    "списокзначений.найтипозначению": "ЭлементСпискаЗначений",
    "valuelist.findbyvalue": "ЭлементСпискаЗначений",
    "списокзначений.добавить": "ЭлементСпискаЗначений",
    "valuelist.add": "ЭлементСпискаЗначений",
    # Справочники
    "справочникобъект.ссылка": "СправочникСсылка",
    "документобъект.ссылка": "ДокументСсылка",
    "справочникменеджер.получитьссылку": "СправочникСсылка",
    "документменеджер.получитьссылку": "ДокументСсылка",
    "справочникменеджер.создатьгруппу": "СправочникОбъект",
    "справочникменеджер.создатьэлемент": "СправочникОбъект",
    "catalogmanager.createnewitem": "СправочникОбъект",
    "справочникменеджер.найти": "СправочникСсылка",
    "catalogmanager.find": "СправочникСсылка",
    "справочникменеджер.найтипокоду": "СправочникСсылка",
    "catalogmanager.findbycode": "СправочникСсылка",
    "справочникменеджер.найтипонаименованию": "СправочникСсылка",
    "catalogmanager.findbydescription": "СправочникСсылка",
    "справочникменеджер.пустаяссылка": "СправочникСсылка",
    "catalogmanager.emptyref": "СправочникСсылка",
    "справочникменеджер.выбрать": "СправочникВыборка",
    "catalogmanager.select": "CatalogSelection",
    "справочниквыборка.ссылка": "СправочникСсылка",
    "catalogselection.ref": "CatalogRef",
    "справочникссылка.получитьобъект": "СправочникОбъект",
    "catalogref.getobject": "СправочникОбъект",
    # Документы
    "документменеджер.создатьдокумент": "ДокументОбъект",
    "documentmanager.createnewdocument": "ДокументОбъект",
    "документменеджер.пустаяссылка": "ДокументСсылка",
    "documentmanager.emptyref": "DocumentRef",
    "документменеджер.выбрать": "ДокументВыборка",
    "documentmanager.select": "DocumentSelection",
    "документвыборка.ссылка": "ДокументСсылка",
    "documentselection.ref": "DocumentRef",
    "документссылка.получитьобъект": "ДокументОбъект",
    "documentref.getobject": "ДокументОбъект",
    # РегистрыСведений
    "регистрсведенийменеджер.создатьзапись": "РегистрСведенийЗапись",
    "informationregistermanager.createrecordset": "РегистрСведенийЗапись",
    "регистрсведенийменеджер.создатьнаборзаписей": "РегистрСведенийНаборЗаписей",
    # Перечисления
    "перечислениеменеджер.ссылка": "ПеречислениеСсылка",
    "перечислениеменеджер.пустаяссылка": "ПеречислениеСсылка",
    # HTTP
    "httpsоединение.получить": "HTTPОтвет",
    "httpconnection.get": "HTTPОтвет",
    "httpсоединение.отправить": "HTTPОтвет",
    "httpconnection.post": "HTTPОтвет",
    "httpсоединение.вызватьhttp": "HTTPОтвет",
    "httpconnection.callhttp": "HTTPОтвет",
    # XML
    "чтениеxml.прочитать": "ЧтениеXML",
    "чтениеfastinfoset.прочитать": "ЧтениеFastInfoset",
    # Структура
    "структура.скопировать": "Структура",
    # МенеджерВременныхТаблиц
    "запрос.менеджертаблиц": "МенеджерВременныхТаблиц",
    # ТаблицаФормы
    "таблицаформы.найти": "СтрокаТаблицыФормы",
    # ОбластьЯчеекТабличногоДокумента
    "табличныйдокумент.получитьобласть": "ОбластьЯчеекТабличногоДокумента",
    "spreadsheetdocument.getarea": "ОбластьЯчеекТабличногоДокумента",
    # ЗапросHTTP
    "httpsзапрос": "HTTPЗапрос",
}


# ---------------------------------------------------------------------------
# Global manager collections (Справочники, Документы, ...) → manager type
# ---------------------------------------------------------------------------

# The base identifier of a multi-segment access chain (e.g. "Справочники" in
# "Справочники.Организации.НайтиПоКоду(...)") is a built-in global collection,
# not a local variable — it never appears in TypeScope. It always denotes the
# same manager type regardless of which specific catalog/document the next
# segment names, so it maps directly to a RETURN_TYPE_MAP key prefix.
_GLOBAL_MANAGER_TYPES: dict[str, str] = {
    "справочники": "СправочникМенеджер",
    "catalogs": "CatalogManager",
    "документы": "ДокументМенеджер",
    "documents": "DocumentManager",
    "регистрысведений": "РегистрСведенийМенеджер",
    "informationregisters": "InformationRegisterManager",
    "перечисления": "ПеречислениеМенеджер",
    "enums": "EnumManager",
    "регистрынакопления": "РегистрНакопленияМенеджер",
    "accumulationregisters": "AccumulationRegisterManager",
    "регистрырасчета": "РегистрРасчетаМенеджер",
    "calculationregisters": "CalculationRegisterManager",
    "планывидовхарактеристик": "ПланВидовХарактеристикМенеджер",
    "chartsofcharacteristictypes": "ChartOfCharacteristicTypesManager",
    "планывидоврасчета": "ПланВидовРасчетаМенеджер",
    "chartsofcalculationtypes": "ChartOfCalculationTypesManager",
    "планыобмена": "ПланОбменаМенеджер",
    "exchangeplans": "ExchangePlanManager",
    "журналыдокументов": "ЖурналДокументовМенеджер",
    "documentjournals": "DocumentJournalManager",
    "константы": "КонстантаМенеджер",
    "constants": "ConstantManager",
    "бизнеспроцессы": "БизнесПроцессМенеджер",
    "businessprocesses": "BusinessProcessManager",
    "задачи": "ЗадачаМенеджер",
    "tasks": "TaskManager",
    "обработки": "ОбработкаМенеджер",
    "dataprocessors": "DataProcessorManager",
    "отчеты": "ОтчетМенеджер",
    "reports": "ReportManager",
}

# Перечисления.<Имя>.<Значение> — the value segment is one of an unbounded
# set of names (not a method), so it can never live in RETURN_TYPE_MAP.
# Recognized structurally: current_type is still the raw manager type from
# _GLOBAL_MANAGER_TYPES (i.e. the very first hop after it), the next step is
# a bare `.property` (values have no call syntax) — any name is valid.
_ENUM_MANAGER_TYPES = frozenset({"перечислениеменеджер", "enummanager"})

# Модули объектов/наборов записей: суффикс, на который заменяется "Менеджер"
# в generic-типе из _GLOBAL_MANAGER_TYPES, чтобы получить тип ЭтотОбъект.
_OBJECT_MODULE_SUFFIX = "Объект"
_RECORDSET_MODULE_SUFFIX = "НаборЗаписей"

_TYPEOF_NAMES = frozenset({"типзнч", "typeof"})
_TYPE_FN_NAMES = frozenset({"тип", "type"})
_OR_OPERATOR_NAMES = frozenset({"или", "or"})

_FLOW_STATEMENTS = frozenset(
    {"if_statement", "try_statement", "for_statement", "for_each_statement", "while_statement"}
)
_InferredType = tuple[str, frozenset[str] | None]
MemberTypeResolver = Callable[[str, frozenset[str], str], _InferredType]


def merge_types(values: list[_InferredType]) -> _InferredType:
    """Preserve concrete alternatives only when every path supplies them."""
    if not values or not values[0][0] or len({kind.casefold() for kind, _ in values}) != 1:
        return "", None
    if all(names for _, names in values):
        return values[0][0], frozenset(n for _, names in values for n in names or ())
    return values[0][0], None


@dataclass
class TypeLookup:
    """Request-local dependencies and budget for following unresolved assignments."""

    member: MemberTypeResolver | None = None
    function: Callable[[str, str | None, str], _InferredType] | None = None
    parameter: Callable[[BslTypeEngine, str, int], _InferredType] | None = None
    remaining: int = 48
    active: set[tuple[str | None, str]] = field(default_factory=set)


# ---------------------------------------------------------------------------
# Scope
# ---------------------------------------------------------------------------


@dataclass
class TypeScope:
    """
    Lexical scope mapping lower-cased variable names → (generic type,
    specific metadata names) pairs.

    The generic type (e.g. "СправочникСсылка") is always a plain type name,
    used for hover/completion regardless of whether a specific metadata
    identity is known. The specific names (e.g. {"Организации"} for a
    `СправочникСсылка`) are known when the variable was resolved from a
    global manager collection access (`Справочники.Организации...`), from a
    `Если ТипЗнч(Х) = Тип("Kind.Name") Тогда` type guard, or from an implicit
    object-module variable (`Ссылка`/`ЭтотОбъект`); it is `None` when no
    specific identity is known, and may hold more than one name when a
    type-guard narrows an `ИЛИ`-chain of same-kind checks. See `infer`'s
    `metadata_only` parameter for how the two are combined on read.

    Scopes are chained: look-up walks the parent chain until a match is found.
    """

    _vars: dict[str, tuple[str, frozenset[str] | None]] = field(default_factory=dict)
    parent: TypeScope | None = None
    _parameters: dict[tuple[str, tuple[int, int]], tuple[str, int]] = field(default_factory=dict)
    _pending: dict[tuple[str, tuple[int, int]], Any] = field(default_factory=dict)
    _assignments: dict[str, list[tuple[tuple[int, int], _InferredType]]] = field(
        default_factory=dict
    )

    def set(
        self,
        name: str,
        type_name: str,
        specific: frozenset[str] | None = None,
        *,
        at: tuple[int, int] = (-1, -1),
        expression: Any = None,
    ) -> None:
        key = name.casefold()
        value = (type_name, specific)
        if type_name or at[0] >= 0:
            self._vars[key] = value
            self._assignments.setdefault(key, []).append((at, value))
            if not type_name and expression is not None:
                self._pending[key, at] = expression

    def get_full(
        self, name: str, *, before: tuple[int, int] | None = None
    ) -> tuple[str | None, frozenset[str] | None]:
        name_lo = name.casefold()
        scope: TypeScope | None = self
        while scope is not None:
            if before is not None:
                for at, value in reversed(scope._assignments.get(name_lo, [])):
                    if at <= before:
                        return value
            elif name_lo in scope._vars:
                return scope._vars[name_lo]
            scope = scope.parent
        return None, None

    def get(self, name: str) -> str | None:
        return self.get_full(name)[0] or None

    def all_vars(self) -> dict[str, str]:
        """Merge all visible variables (inner scope wins), generic type only."""
        merged: dict[str, str] = {}
        scope: TypeScope | None = self
        while scope is not None:
            for k, (type_name, _specific) in scope._vars.items():
                merged.setdefault(k, type_name)
            scope = scope.parent
        return {name: kind for name, kind in merged.items() if kind}


# ---------------------------------------------------------------------------
# Engine
# ---------------------------------------------------------------------------


class BslTypeEngine:
    """
    Pure-AST type inference engine for a BSL source file.

    Usage::

        engine = BslTypeEngine(tree, return_type_map=RETURN_TYPE_MAP)
        scope  = engine.scope_at_line(pos_line0, tree)
        type_  = scope.get("зап")          # → "Запрос"

    The engine never touches the raw source string — all information comes
    from tree-sitter node types and node text (plus, optionally, the file's
    position in the config tree — see `module_path`).
    """

    def __init__(
        self,
        tree: Any,
        *,
        return_type_map: dict[str, str] | None = None,
        module_path: str | None = None,
    ) -> None:
        self.module_path = module_path
        self._source_lines: list[str] | None = None
        self._root = getattr(tree, "root_node", None)
        self._rtm = return_type_map if return_type_map is not None else RETURN_TYPE_MAP
        self._module_scope = TypeScope()
        # Maps 0-based (start_line, end_line) → TypeScope for each procedure/
        # function and each narrowed if/elseif branch (see scope_at_line).
        self._proc_scopes: list[tuple[int, int, TypeScope]] = []  # (start, end, scope)
        self._local_functions: dict[str, Any] = {}
        self._local_returns: dict[str, _InferredType] = {}
        self._return_depth = 0

        if module_path is not None:
            self._seed_implicit_module_vars(module_path)

        root = self._root
        if root is not None and isinstance(getattr(root, "text", None), (bytes, type(None))):
            # Only process real tree-sitter trees (bytes text, not regex fallback)
            for child in root.named_children:
                if child.type == "function_definition":
                    name = child.child_by_field_name("name")
                    if name is not None:
                        self._local_functions[_node_text(name).casefold()] = child
            self._walk(root, self._module_scope)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def scope_at_line(self, line0: int, _tree: Any = None) -> TypeScope:
        """Return the innermost TypeScope visible at *line0* (0-based).

        Ranges can nest (a narrowed if/elseif branch inside its enclosing
        procedure), so the smallest containing range wins, not the first
        one found.
        """
        best: TypeScope | None = None
        best_size: int | None = None
        for start, end, scope in self._proc_scopes:
            if start <= line0 <= end:
                size = end - start
                if best_size is None or size < best_size:
                    best = scope
                    best_size = size
        return best if best is not None else self._module_scope

    def infer(
        self, var_name: str, line0: int, metadata_only: bool = False
    ) -> str | list[str] | None:
        """
        Infer the type of *var_name* visible at *line0*.

        With ``metadata_only=False`` (default), returns the generic type
        string exactly as before — safe for existing consumers (e.g. LSP
        hover), including chains with no specific metadata identity.

        With ``metadata_only=True``, returns the composed
        ``"Kind.Name"`` string when exactly one specific metadata identity
        is known, a sorted list of such strings when a type-guard narrowed
        to several same-kind candidates, or ``None`` when no specific
        identity is known at all.
        """
        type_name, specific = self.scope_at_line(line0).get_full(var_name)
        if not metadata_only:
            return type_name or None
        if not specific:
            return None
        if len(specific) == 1:
            return f"{type_name}.{next(iter(specific))}"
        return sorted(f"{type_name}.{name}" for name in specific)

    def _binding_type(
        self,
        scope: TypeScope,
        name: str,
        before: tuple[int, int] | None,
        lookup: TypeLookup | None,
    ) -> tuple[str | None, frozenset[str] | None]:
        if lookup is None:
            return scope.get_full(name, before=before)
        key = name.casefold()
        current: TypeScope | None = scope
        while current is not None:
            for at, value in reversed(current._assignments.get(key, [])):
                if before is not None and at > before:
                    continue
                parameter = current._parameters.get((key, at))
                if parameter and lookup.parameter and lookup.remaining > 0:
                    lookup.remaining -= 1
                    return lookup.parameter(self, *parameter)
                expr = current._pending.get((key, at))
                if expr is None or lookup.remaining <= 0:
                    return value
                lookup.remaining -= 1
                return self._resolve_expr(expr, current, lookup)
            current = current.parent
        return None, None

    def argument_type(
        self,
        line: int,
        character: int,
        name: str,
        receiver: str | None,
        position: int,
        lookup: TypeLookup,
    ) -> _InferredType:
        """Check the indexed location against the live CST, preserving omitted slots."""
        if self._source_lines is None:
            self._source_lines = root_source_lines(self._root)
        if not 0 <= line < len(self._source_lines):
            return "", None
        prefix = self._source_lines[line].encode("utf-16-le")[: 2 * character]
        point = (line, len(prefix.decode("utf-16-le", errors="replace").encode()))
        ident = self._root.descendant_for_point_range(point, point)
        if (
            not ident
            or tuple(ident.start_point) != point
            or _node_text(ident).casefold() != name.casefold()
        ):
            return "", None
        call = ident.parent
        if not call or call.type != "method_call":
            return "", None
        parent = call.parent
        actual = None
        if parent and parent.type in {"call_expression", "access", "property_access"}:
            actual = _node_text(parent.named_children[0])
        if (actual or "").casefold() != (receiver or "").casefold():
            return "", None
        args = call.child_by_field_name("arguments")
        if args is None:
            return "", None
        values = [a for a in args.named_children if a.type in {"expression", "omitted_argument"}]
        if position >= len(values) or values[position].type != "expression":
            return "", None
        # A linear assignment list alone would choose the last textual branch
        # even when another branch assigns a different argument type.
        scope = self.scope_at_line(line)
        statement = call
        while statement.parent and statement.parent.type not in {
            "procedure_definition",
            "function_definition",
            "source_file",
        }:
            statement = statement.parent
        method = statement.parent
        if method and method.type != "source_file":
            prefix_nodes = []
            for item in method.named_children:
                if item == statement:
                    break
                prefix_nodes.append(item)
            if (
                any(item.type in _FLOW_STATEMENTS for item in prefix_nodes)
                and statement.type not in _FLOW_STATEMENTS
            ):
                joined = self._return_block(
                    prefix_nodes, TypeScope(parent=self._module_scope), lookup, []
                )
                if joined is None:
                    return "", None
                scope = joined
        return self._resolve_expr(values[position], scope, lookup)

    def variable_type(
        self, name: str, line: int, byte_column: int, lookup: TypeLookup
    ) -> str | None:
        """Describe the binding visible at the cursor, before later assignments."""
        point = (line, byte_column)
        if hasattr(self._root, "descendant_for_point_range"):
            node = self._root.descendant_for_point_range(point, point)
            parent = node.parent if node else None
            if (
                parent
                and parent.type == "assignment_statement"
                and parent.child_by_field_name("left") == node
            ):
                point = tuple(parent.end_point)
        kind, names = self._binding_type(self.scope_at_line(line), name, point, lookup)
        if kind and names:
            return " | ".join(f"{kind}.{obj}" for obj in sorted(names))
        return kind or None

    def infer_node(
        self,
        node: Any,
        line0: int,
        metadata_only: bool = False,
    ) -> str | list[str] | None:
        """Resolve an existing CST expression/access node without adding heuristics."""
        generic, specific = self.infer_node_types(node, line0)
        return specific if metadata_only else generic

    def infer_node_types(
        self,
        node: Any,
        line0: int,
        *,
        member_resolver: MemberTypeResolver | None = None,
        lookup: TypeLookup | None = None,
    ) -> tuple[str | None, str | list[str] | None]:
        """Return generic and metadata-specific types from one existing CST resolution."""
        scope = self.scope_at_line(line0)
        if getattr(node, "type", None) in {"access", "call_expression", "property_access"}:
            type_name, specific = self._resolve_access_chain(
                node,
                scope,
                lookup=lookup or TypeLookup(member=member_resolver),
                before=tuple(node.start_point),
            )
        else:
            type_name, specific = self._resolve_expr(node, scope, lookup)
        generic = type_name or None
        if not specific or not type_name:
            return generic, None
        if len(specific) == 1:
            return generic, f"{type_name}.{next(iter(specific))}"
        return generic, sorted(f"{type_name}.{name}" for name in specific)

    # ------------------------------------------------------------------
    # Implicit object/record-set module variables (Ссылка / ЭтотОбъект)
    # ------------------------------------------------------------------

    def _seed_implicit_module_vars(self, module_path: str) -> None:
        basename = Path(module_path).name.casefold()
        if basename == "objectmodule.bsl":
            obj_suffix, has_ref = _OBJECT_MODULE_SUFFIX, True
        elif basename == "recordsetmodule.bsl":
            obj_suffix, has_ref = _RECORDSET_MODULE_SUFFIX, False
        else:
            return

        ctx = current_module_xml_context(module_path)
        folder = ctx.get("folder")
        object_name = ctx.get("object_name")
        if not folder or not object_name:
            return

        collection_ru = collection_for_alias(folder.casefold())
        generic = _GLOBAL_MANAGER_TYPES.get((collection_ru or "").casefold())
        if not generic or "Менеджер" not in generic:
            return

        specific = frozenset({object_name})
        if has_ref:
            self._module_scope.set("Ссылка", generic.replace("Менеджер", "Ссылка"), specific)
        self._module_scope.set("ЭтотОбъект", generic.replace("Менеджер", obj_suffix), specific)

    # ------------------------------------------------------------------
    # AST walk
    # ------------------------------------------------------------------

    def _walk(self, node: Any, scope: TypeScope) -> None:
        ntype = node.type if hasattr(node, "type") else ""

        if ntype in ("procedure_definition", "function_definition"):
            self._handle_proc(node, scope)
            return

        if ntype == "assignment_statement":
            self._handle_assignment(node, scope)
            # Don't recurse deeper — assignments are flat

        elif ntype == "var_statement":
            # Перем Имя; — declare without type
            for child in node.children:
                if child.type == "identifier":
                    scope.set(_node_text(child), "", at=tuple(child.end_point))

        elif ntype == "for_each_statement":
            self._handle_for_each(node, scope)
            return  # recursion handled inside

        elif ntype == "for_statement":
            self._handle_for(node, scope)
            return

        elif ntype == "if_statement":
            self._handle_if(node, scope)
            return  # recursion handled inside

        else:
            for child in node.children:
                self._walk(child, scope)

    def _handle_proc(self, node: Any, parent_scope: TypeScope) -> None:
        proc_scope = TypeScope(parent=parent_scope)
        start = node.start_point[0]
        end = node.end_point[0]
        self._proc_scopes.append((start, end, proc_scope))

        for child in node.children:
            if child.type == "parameters":
                self._collect_params(child, proc_scope)
            else:
                self._walk(child, proc_scope)

    def _collect_params(self, params_node: Any, scope: TypeScope) -> None:
        method = params_node.parent.child_by_field_name("name") if params_node.parent else None
        position = 0
        for child in params_node.children:
            if child.type == "parameter":
                pc = child.child_by_field_name("name")
                if pc is not None:
                    name = _node_text(pc)
                    at = tuple(pc.end_point)
                    scope.set(name, "", at=at)
                    if method is not None:
                        scope._parameters[name.casefold(), at] = (_node_text(method), position)
                position += 1

    def _handle_assignment(self, node: Any, scope: TypeScope) -> None:
        lhs_name = ""
        rhs_node = None

        for child in node.children:
            ct = child.type
            if ct == "identifier" and not lhs_name:
                lhs_name = _node_text(child)
            elif ct == "expression":
                rhs_node = child
            # property_access on LHS (Obj.Prop = ...) → no type capture for LHS

        if lhs_name and rhs_node is not None:
            type_name, specific = self._resolve_expr(rhs_node, scope)
            scope.set(lhs_name, type_name, specific, at=tuple(node.end_point), expression=rhs_node)

    def function_return(self, name: str, lookup: TypeLookup | None = None) -> _InferredType:
        """Resolve a local function, keeping workspace-dependent results request-local."""
        key = name.casefold()
        cached = self._local_returns.get(key)
        if cached is not None and (cached[0] or lookup is None):
            return cached
        function = self._local_functions.get(key)
        if function is None:
            if lookup and lookup.function and self.module_path:
                return lookup.function(self.module_path, None, name)
            return "", None
        identity = (self.module_path, key)
        if self._return_depth >= 24 or (
            lookup and (lookup.remaining <= 0 or identity in lookup.active)
        ):
            return "", None
        if lookup:
            lookup.remaining -= 1
            lookup.active.add(identity)
        else:
            self._local_returns[key] = "", None
        scope = TypeScope(parent=self._module_scope)
        self._return_depth += 1
        try:
            results: list[_InferredType] = []
            end = self._return_block(function.named_children, scope, lookup, results)
            result = merge_types(results) if end is None else ("", None)
            if lookup is None:
                self._local_returns[key] = result
            return result
        finally:
            if lookup:
                lookup.active.remove(identity)
            self._return_depth -= 1

    def _join_paths(
        self, parent: TypeScope, paths: list[TypeScope], lookup: TypeLookup | None
    ) -> TypeScope | None:
        """Join only paths that reach the next statement."""
        if not paths:
            return None
        if len(paths) == 1:
            return paths[0]
        changed: set[str] = set()
        for path in paths:
            cursor: TypeScope | None = path
            while cursor is not None and cursor is not parent:
                changed.update(cursor._vars)
                cursor = cursor.parent
        merged = TypeScope(parent=parent)
        for key in changed:
            values = []
            for path in paths:
                kind, names = self._binding_type(path, key, None, lookup)
                values.append((kind or "", names))
            merged.set(key, *merge_types(values), at=(0, 0))
        return merged

    def _loop_or_try_paths(
        self,
        node: Any,
        scope: TypeScope,
        lookup: TypeLookup | None,
        results: list[_InferredType],
        loop_exits: list[TypeScope] | None,
    ) -> list[TypeScope]:
        tag = node.type
        parts = node.named_children
        paths: list[TypeScope] = []
        # An exception can interrupt an assignment. A loop can run zero
        # times or enter a new iteration with previously changed values.
        nested = TypeScope(parent=scope)
        if tag == "try_statement":
            split = next(
                (i for i, c in enumerate(parts) if c.type == "EXCEPT_KEYWORD"),
                len(parts),
            )
            body = parts[:split]
            end = self._return_block(body, TypeScope(parent=scope), lookup, results, loop_exits)
            if end is not None:
                paths.append(end)
            tail = parts[split + 1 :]
            exits = loop_exits
        else:
            paths.append(scope)
            body = tail = parts
            exits = paths
        stack = list(body)
        while stack:
            item = stack.pop()
            if item.type == "assignment_statement":
                lhs = item.child_by_field_name("left")
                if lhs is not None and lhs.type == "identifier":
                    nested.set(_node_text(lhs), "", at=(0, 0))
            elif item.type.endswith(("_statement", "_clause")):
                stack.extend(item.named_children)
        if tag in {"for_each_statement", "for_statement"}:
            iterator = next((c for c in parts if c.type == "identifier"), None)
            if iterator is not None:
                kind = "Число"
                if tag == "for_each_statement":
                    collection = next((c for c in parts if c.type == "expression"), None)
                    owner = self._resolve_expr(collection, scope, lookup)[0] if collection else ""
                    kind = _COLLECTION_ELEM_TYPE.get((owner or "").casefold(), "")
                nested.set(_node_text(iterator), kind, at=(0, 0))
        end = self._return_block(tail, nested, lookup, results, exits)
        if end is not None:
            paths.append(end)
        return paths

    def _return_block(
        self,
        children: list[Any],
        scope: TypeScope,
        lookup: TypeLookup | None,
        results: list[_InferredType],
        loop_exits: list[TypeScope] | None = None,
    ) -> TypeScope | None:
        """Collect reachable returns and propagate the state of continuing paths."""
        for child in children:
            tag = child.type
            if tag == "parameters":
                self._collect_params(child, scope)
            elif tag in {"assignment_statement", "var_statement"}:
                self._walk(child, scope)
            elif tag == "return_statement":
                expr = child.child_by_field_name("result")
                results.append(
                    self._resolve_expr(expr, scope, lookup) if expr is not None else ("", None)
                )
                return None
            elif tag == "rise_error_statement":
                return None
            elif tag in {"break_statement", "continue_statement"}:
                if loop_exits is None:
                    results.append(("", None))
                else:
                    loop_exits.append(scope)
                return None
            elif tag in _FLOW_STATEMENTS:
                if tag == "if_statement":
                    parts = child.named_children
                    paths: list[TypeScope] = []
                    clauses = [c for c in parts if c.type in {"elseif_clause", "else_clause"}]
                    if not clauses or clauses[-1].type != "else_clause":
                        paths.append(scope)
                    branches = [
                        parts[: parts.index(clauses[0])] if clauses else parts,
                        *(c.named_children for c in clauses),
                    ]
                    for branch in branches:
                        nested = TypeScope(parent=scope)
                        condition = next((c for c in branch if c.type == "expression"), None)
                        narrowing = (
                            self._extract_narrowing(condition) if condition is not None else None
                        )
                        if narrowing:
                            nested.set(*narrowing)
                        end = self._return_block(branch, nested, lookup, results, loop_exits)
                        if end is not None:
                            paths.append(end)
                else:
                    paths = self._loop_or_try_paths(child, scope, lookup, results, loop_exits)
                joined = self._join_paths(scope, paths, lookup)
                if joined is None:
                    return None
                scope = joined
            elif tag not in {
                "identifier",
                "expression",
                "line_comment",
                "comment",
                "call_statement",
                "FUNCTION_KEYWORD",
                "PROCEDURE_KEYWORD",
                "EXPORT_KEYWORD",
                "ENDFUNCTION_KEYWORD",
                "IF_KEYWORD",
                "THEN_KEYWORD",
                "ELSE_KEYWORD",
                "ELSIF_KEYWORD",
                "ELSEIF_KEYWORD",
                "ENDIF_KEYWORD",
                "TRY_KEYWORD",
                "ENDTRY_KEYWORD",
                "FOR_KEYWORD",
                "EACH_KEYWORD",
                "IN_KEYWORD",
                "WHILE_KEYWORD",
                "DO_KEYWORD",
                "ENDDO_KEYWORD",
                "TO_KEYWORD",
            }:
                results.append(("", None))
                return None
        return scope

    def _handle_for_each(self, node: Any, scope: TypeScope) -> None:
        # Для Каждого <iter> Из <collection> Цикл <body> КонецЦикла
        iter_name = ""
        saw_each = False
        for child in node.children:
            ct = child.type
            if ct == "EACH_KEYWORD":
                saw_each = True
            elif saw_each and ct == "identifier" and not iter_name:
                iter_name = _node_text(child)
                # Try to get element type from collection's type
            elif ct == "expression" and iter_name:
                col_type, _specific = self._resolve_expr(child, scope)
                elem_type = _COLLECTION_ELEM_TYPE.get(col_type.casefold(), "")
                scope.set(iter_name, elem_type)
            elif ct not in (
                "FOR_KEYWORD",
                "EACH_KEYWORD",
                "IN_KEYWORD",
                "DO_KEYWORD",
                "ENDDO_KEYWORD",
                "identifier",
                ".",
            ):
                self._walk(child, scope)

    def _handle_for(self, node: Any, scope: TypeScope) -> None:
        # Для <var> = <start> По <end> Цикл
        got_var = False
        for child in node.children:
            ct = child.type
            if ct == "identifier" and not got_var:
                scope.set(_node_text(child), "Число")
                got_var = True
            elif ct not in ("FOR_KEYWORD", "=", ".", ";"):
                self._walk(child, scope)

    # ------------------------------------------------------------------
    # if/elseif/else — type-guard narrowing
    # ------------------------------------------------------------------

    def _handle_if(self, node: Any, scope: TypeScope) -> None:
        children = list(node.children)
        n = len(children)
        i = 0

        condition = None
        while i < n:
            if children[i].type == "expression":
                condition = children[i]
                i += 1
                break
            i += 1
        while i < n and children[i].type != "THEN_KEYWORD":
            i += 1
        i += 1  # past THEN_KEYWORD

        then_body = []
        while i < n and children[i].type not in ("elseif_clause", "else_clause", "ENDIF_KEYWORD"):
            then_body.append(children[i])
            i += 1
        self._walk_branch(condition, then_body, scope)

        while i < n and children[i].type == "elseif_clause":
            self._handle_elseif(children[i], scope)
            i += 1

        if i < n and children[i].type == "else_clause":
            # Иначе gives no positive narrowing (we only know what Х is NOT).
            for c in children[i].children:
                if c.type != "ELSE_KEYWORD":
                    self._walk(c, scope)

    def _handle_elseif(self, node: Any, scope: TypeScope) -> None:
        children = list(node.children)
        n = len(children)
        i = 0

        condition = None
        while i < n:
            if children[i].type == "expression":
                condition = children[i]
                i += 1
                break
            i += 1
        while i < n and children[i].type != "THEN_KEYWORD":
            i += 1
        i += 1  # past THEN_KEYWORD

        self._walk_branch(condition, children[i:], scope)

    def _walk_branch(self, condition: Any, body_nodes: list[Any], parent_scope: TypeScope) -> None:
        narrowing = self._extract_narrowing(condition) if condition is not None else None
        branch_scope = parent_scope
        if narrowing is not None:
            var_name, kind, names = narrowing
            branch_scope = TypeScope(parent=parent_scope)
            branch_scope.set(var_name, kind, names)
            if body_nodes:
                start = min(c.start_point[0] for c in body_nodes)
                end = max(c.end_point[0] for c in body_nodes)
                self._proc_scopes.append((start, end, branch_scope))

        for c in body_nodes:
            self._walk(c, branch_scope)

    def _extract_narrowing(self, condition: Any) -> tuple[str, str, frozenset[str]] | None:
        """
        Match `ТипЗнч(Х) = Тип("Kind.Name")`, optionally `ИЛИ`-chained with
        more checks against the *same* variable and the *same* Kind (e.g.
        `ТипЗнч(Х) = Тип("A.Б") ИЛИ ТипЗнч(Х) = Тип("A.В")`). Any other form
        (parentheses, `И`, `ТипЗнч` of a non-identifier, differing variable
        or Kind across disjuncts) yields no narrowing at all — conservative,
        all-or-nothing, matching current (no-narrowing) behavior.
        """
        disjuncts = self._collect_or_disjuncts(condition)
        if not disjuncts:
            return None
        matches = [self._match_type_guard(d) for d in disjuncts]
        if any(m is None for m in matches):
            return None
        var_names = {m[0].casefold() for m in matches}
        if len(var_names) != 1:
            return None
        kinds = {m[1] for m in matches}
        if len(kinds) != 1:
            return None
        var_name = matches[0][0]
        kind = matches[0][1]
        names = frozenset(m[2] for m in matches)
        return var_name, kind, names

    def _collect_or_disjuncts(self, node: Any) -> list[Any]:
        node = self._unwrap_expr(node)
        if node is None:
            return []
        if node.type == "binary_expression":
            kids = node.children
            if (
                len(kids) == 3
                and kids[1].type == "operator"
                and _node_text(kids[1]).casefold() in _OR_OPERATOR_NAMES
            ):
                return self._collect_or_disjuncts(kids[0]) + self._collect_or_disjuncts(kids[2])
        return [node]

    def _match_type_guard(self, condition: Any) -> tuple[str, str, str] | None:
        """Match a single `ТипЗнч(Х) = Тип("Kind.Name")` (either operand order)."""
        node = self._unwrap_expr(condition)
        if node is None or node.type != "binary_expression":
            return None
        kids = node.children
        if len(kids) != 3:
            return None
        lhs, op, rhs = kids
        if op.type != "operator" or _node_text(op) != "=":
            return None

        var_name = self._match_typeof_var(lhs)
        literal = self._match_type_literal(rhs)
        if var_name is None or literal is None:
            var_name = self._match_typeof_var(rhs)
            literal = self._match_type_literal(lhs)
        if var_name is None or literal is None or "." not in literal:
            return None
        kind, name = literal.split(".", 1)
        return var_name, kind, name

    def _unwrap_expr(self, node: Any) -> Any:
        while node is not None and node.type == "expression" and len(node.children) == 1:
            node = node.children[0]
        return node

    def _match_typeof_var(self, node: Any) -> str | None:
        node = self._unwrap_expr(node)
        if node is None or node.type != "method_call":
            return None
        ident, args = self._method_call_parts(node)
        if ident is None or ident.casefold() not in _TYPEOF_NAMES or args is None:
            return None
        for c in args.children:
            if c.type == "expression":
                inner = self._unwrap_expr(c)
                if inner is not None and inner.type == "identifier":
                    return _node_text(inner)
        return None

    def _match_type_literal(self, node: Any) -> str | None:
        node = self._unwrap_expr(node)
        if node is None or node.type != "method_call":
            return None
        ident, args = self._method_call_parts(node)
        if ident is None or ident.casefold() not in _TYPE_FN_NAMES or args is None:
            return None
        for c in args.children:
            if c.type != "expression":
                continue
            inner = self._unwrap_expr(c)
            if inner is None or inner.type != "const_expression":
                continue
            for cc in inner.children:
                if cc.type == "string":
                    for sc in cc.children:
                        if sc.type == "string_content":
                            return _node_text(sc)
        return None

    def _method_call_parts(self, node: Any) -> tuple[str | None, Any]:
        ident = None
        args = None
        for c in node.children:
            if c.type == "identifier" and ident is None:
                ident = _node_text(c)
            elif c.type == "arguments":
                args = c
        return ident, args

    # ------------------------------------------------------------------
    # Expression type resolution
    # ------------------------------------------------------------------

    def _resolve_expr(
        self, expr_node: Any, scope: TypeScope, lookup: TypeLookup | None = None
    ) -> tuple[str, frozenset[str] | None]:
        """Recursively determine the (type, specific-names) of an expression."""
        for child in expr_node.children:
            ct = child.type
            if ct == "const_expression":
                literals = {
                    "number": "Число",
                    "string": "Строка",
                    "boolean": "Булево",
                    "date": "Дата",
                }
                return next(
                    (literals[c.type] for c in child.named_children if c.type in literals), ""
                ), None
            if ct == "ternary_expression":
                branches = [
                    child.child_by_field_name(field) for field in ("consequence", "alternative")
                ]
                if any(branch is None for branch in branches):
                    return "", None
                return merge_types(
                    [self._resolve_expr(branch, scope, lookup) for branch in branches]
                )
            if ct == "new_expression":
                return self._resolve_new(child), None
            elif ct == "method_call":
                return self.function_return(_node_text(child.child_by_field_name("name")), lookup)
            elif ct in ("call_expression", "property_access"):
                return self._resolve_access_chain(
                    child, scope, lookup=lookup, before=tuple(child.start_point)
                )
            elif ct == "identifier":
                # Variable reference
                type_name, specific = self._binding_type(
                    scope, _node_text(child), tuple(child.start_point), lookup
                )
                return type_name or "", specific
            elif ct == "expression":
                # Nested expression wrapper
                result = self._resolve_expr(child, scope, lookup)
                if result[0]:
                    return result
        return "", None

    def _resolve_new(self, node: Any) -> str:
        """new_expression → TypeName from the identifier child."""
        for child in node.children:
            if child.type == "identifier":
                return _node_text(child)
        return ""

    def _resolve_access_chain(
        self,
        node: Any,
        scope: TypeScope,
        *,
        lookup: TypeLookup | None = None,
        before: tuple[int, int] | None = None,
    ) -> tuple[str, frozenset[str] | None]:
        """
        Resolve the type produced by a `call_expression`/`property_access`
        node — an ordered chain of `.property` / `.method(...)` hops applied
        to a base identifier (a local variable, or a global manager
        collection such as `Справочники`).

        Chained calls (`Запрос.Выполнить().Выгрузить()`) nest the earlier
        hops *inside* the `access` subtree as embedded `method_call` /
        `property` children, with only the last hop attached directly to
        the outer node — so the type must be threaded sequentially through
        every hop, not just derived from the base name and the final method
        alone. The specific metadata name(s) (e.g. "Организации" for
        `Справочники.Организации...`), when known, are threaded alongside
        the generic type and cleared as soon as a hop fails to resolve.
        """
        steps = self._flatten_chain(node)
        if not steps or steps[0][0] not in {"id", "call"}:
            return "", None

        base_name = steps[0][1]
        scoped_type, scoped_specific = self._binding_type(scope, base_name, before, lookup)
        global_type = _GLOBAL_MANAGER_TYPES.get(base_name.casefold())
        if steps[0][0] == "call":
            current_type, specific = self.function_return(base_name, lookup)
            remaining = steps[1:]
        elif scoped_type is not None:
            # A local value shadows a same-named platform collection.
            current_type = scoped_type
            specific = scoped_specific
            remaining = steps[1:]
        elif global_type and len(steps) > 1 and steps[1][0] == "prop":
            # Справочники.Организации... — the specific catalog/document
            # name doesn't change the manager's type (see class docstring).
            current_type = global_type
            specific: frozenset[str] | None = frozenset({steps[1][1]})
            remaining = steps[2:]
            if (
                lookup
                and lookup.function
                and self.module_path
                and remaining
                and remaining[0][0] == "call"
                and f"{current_type}.{remaining[0][1]}".casefold() not in self._rtm
            ):
                current_type, specific = lookup.function(
                    self.module_path, f"{base_name}.{steps[1][1]}", remaining[0][1]
                )
                remaining = remaining[1:]
        elif (
            lookup
            and lookup.function
            and self.module_path
            and len(steps) > 1
            and steps[1][0] == "call"
            and f"{base_name}.{steps[1][1]}".casefold() not in self._rtm
        ):
            current_type, specific = lookup.function(self.module_path, base_name, steps[1][1])
            remaining = steps[2:]
        else:
            current_type, specific = base_name, None
            remaining = steps[1:]

        for kind, name in remaining:
            if kind == "prop" and specific and current_type.casefold() in _ENUM_MANAGER_TYPES:
                # Перечисления.<Имя>.<Значение> — the value name is
                # unbounded, not looked up in RETURN_TYPE_MAP; any bare
                # property access here is a valid value reference.
                current_type = "ПеречислениеСсылка"
                continue
            if kind in ("call", "prop") and current_type:
                # RETURN_TYPE_MAP keys are "type.member" regardless of
                # whether the member is a method or a read-only property
                # (e.g. "деревозначений.строки" — ДеревоЗначений.Строки is
                # a property, not a method) — the platform help doesn't
                # distinguish them for chaining purposes, so neither do we.
                key = f"{current_type.casefold()}.{name.casefold()}"
                result_type = self._rtm.get(key)
                if result_type is not None:
                    current_type = result_type
                elif kind == "prop" and specific and lookup and lookup.member:
                    current_type, specific = lookup.member(current_type, specific, name)
                else:
                    current_type = ""
            else:
                current_type = ""
            if not current_type:
                specific = None

        return current_type, specific

    def _flatten_chain(self, node: Any) -> list[tuple[str, str]]:
        """
        Flatten an `access` / `call_expression` / `property_access` node
        into an ordered list of chain steps:

          ("id", name)    — the leading base identifier
          ("prop", name)  — a `.property` hop
          ("call", name)  — a `.method(...)` hop (name = method identifier)
        """
        steps: list[tuple[str, str]] = []
        for child in node.children:
            ct = child.type
            if ct == "access":
                steps.extend(self._flatten_chain(child))
            elif ct == "identifier":
                steps.append(("id", _node_text(child)))
            elif ct == "property":
                steps.append(("prop", _node_text(child)))
            elif ct == "method_call":
                method_name = ""
                for mc in child.children:
                    if mc.type == "identifier":
                        method_name = _node_text(mc)
                        break
                steps.append(("call", method_name))
        return steps


# ---------------------------------------------------------------------------
# Collection element types (for For-Each loops)
# ---------------------------------------------------------------------------

_COLLECTION_ELEM_TYPE: dict[str, str] = {
    "таблицазначений": "СтрокаТаблицыЗначений",
    "valuetable": "СтрокаТаблицыЗначений",
    "выборкаизрезультатазапроса": "СтрокаВыборкиЗапроса",
    "массив": "",
    "array": "",
    "списокзначений": "ЭлементСпискаЗначений",
    "valuelist": "ЭлементСпискаЗначений",
    "деревозначений": "СтрокаДереваЗначений",
}


# ---------------------------------------------------------------------------
# Utilities
# ---------------------------------------------------------------------------


def _node_text(node: Any) -> str:
    """Return the source text of a tree-sitter node as a plain string."""
    if node.text is None:
        return ""
    if isinstance(node.text, bytes):
        return node.text.decode("utf-8", errors="replace")
    return str(node.text)
