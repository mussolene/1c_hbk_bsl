# <span class="doc-lang doc-lang-ru">Toolkit</span><span class="doc-lang doc-lang-en">Toolkit</span>

<div class="doc-lang doc-lang-ru" markdown="1">

Toolkit — это Python-пакет и автономный исполняемый файл `onec-hbk-bsl`.
Он подходит для локальных проверок, CI, интеграции с редакторами и агентами.

## Установка

Для CLI, форматтера и Language Server:

```bash
pip install onec-hbk-bsl-core
```

Для полного набора, включая MCP:

```bash
pip install onec-hbk-bsl
```

Требуется Python 3.12+. В [GitHub Releases](https://github.com/mussolene/1c_hbk_bsl/releases)
также публикуются автономные бинарники для macOS, Linux и Windows.

## Основные команды

| Задача | Команда |
|---|---|
| Проверить проект | `onec-hbk-bsl check .` |
| Исправить безопасные нарушения | `onec-hbk-bsl check . --fix` |
| Отформатировать файлы | `onec-hbk-bsl format .` |
| Показать правила | `onec-hbk-bsl rules` |
| Создать конфигурацию | `onec-hbk-bsl init` |
| Запустить Language Server | `onec-hbk-bsl lsp` |
| Запустить локальный MCP-сервер | `onec-hbk-bsl mcp` |
| Управлять индексом | `onec-hbk-bsl index --status` |

Используйте `onec-hbk-bsl <команда> --help` для полного списка параметров.

При первом открытии существующего SQLite-индекса HBK переносит пути исходных
файлов в единую таблицу и уплотняет базу. Символы, вызовы и метаданные
сохраняются. Длительность первого запуска и временный расход диска зависят
от размера индекса.

## Конфигурация проекта

Файл `.bsl-language-server.json` также читается общим загрузчиком CLI, LSP и MCP.
Поиск идет от файла или каталога вверх. Используется ближайший каталог с
конфигурацией; в нем `onec-hbk-bsl.toml` имеет приоритет над секцией
`[tool."onec-hbk-bsl"]` в `pyproject.toml`, а соответствующие ключи выбранного
TOML переопределяют JSON. Настройки из разных каталогов не объединяются.

```json
{
  "diagnostics": {
    "mode": "ONLY",
    "parameters": {
      "LineLength": {"maxLineLength": 100},
      "NumberOfOptionalParams": {"maxOptionalParamsCount": 2}
    }
  }
}
```

Режимы следуют BSLLS: `ON` учитывает включение по умолчанию и явные значения;
`ONLY` включает только значения `true` и объекты параметров; `EXCEPT` исключает
все перечисленные правила, включая значения `false`; `ALL` включает все
реализованные правила независимо от значений; `OFF` отключает все правила.
Пустой `ONLY` также отключает все правила. Значения включения по умолчанию
зафиксированы по BSLLS v1.0.7; они применяются при наличии JSON, собственные
значения без JSON сохраняются.

Поддерживаемые параметры JSON:

| Диагностика | Параметры |
| --- | --- |
| MethodSize | maxMethodSize |
| TooManyReturns | maxReturnsCount |
| CognitiveComplexity | complexityThreshold |
| LineLength | maxLineLength |
| NumberOfOptionalParams | maxOptionalParamsCount |
| NestedStatements | maxAllowedLevel |
| UsingServiceTag | serviceTags, additionalServiceTags, excludedServiceTags |
| NumberOfParams | maxParamsCount |
| IfConditionComplexity | maxIfConditionComplexity |
| AllFunctionPathMustHaveReturn | loopsExecutedAtLeastOnce |
| BadWords | badWords, findInComments |
| ReservedParameterNames | reservedWords |

Неизвестные правила, остальные параметры правил и остальные ключи `diagnostics`
вызывают предупреждение. В частности, пока не перенесены настройки severity,
metadata, skipSupport и computeTrigger. Остальные разделы файла относятся к
функциям BSLLS и не управляют нашим сервером. Поврежденный JSON и неверные типы
поддерживаемых значений вызывают ошибку. После изменения JSON перезапустите LSP.


Создайте `onec-hbk-bsl.toml` в корне проекта:

```toml
select = ["BSL012", "BSL236"]
ignore = ["BSL002"]
exclude = ["vendor", "*.gen.bsl"]

[per-file-ignores]
"legacy/*.bsl" = ["BSL011"]
```

В `select` и `ignore` принимаются коды `BSL###` и совместимые псевдонимы.
Форматы подавления для конкретного правила приведены в
[каталоге диагностик](diagnostic-rules.md).

## Отчёты и CI

```bash
onec-hbk-bsl check . --format sarif > onec-hbk-bsl.sarif
onec-hbk-bsl check . --jobs 4
onec-hbk-bsl check . --baseline baseline.json
onec-hbk-bsl check . --diff --since origin/main
```

Доступны форматы `text`, `json` и `sarif`. Для постепенного внедрения можно
использовать baseline, проверку diff и `--exit-zero`.

## Language Server и MCP

Language Server предоставляет диагностики, форматирование, definition,
references, rename, hover, completion, signature help, folding, code actions,
inlay hints и semantic tokens. Обычно его запускает
[расширение VS Code / Cursor](extension.md).

Локальный MCP-сервер открывает агентам диагностику, навигацию и безопасный
план переименования в пределах указанного workspace. Запускайте его только для
доверенных локальных клиентов.

`bsl_status` показывает выполняющиеся и ожидающие операции индексации этого
MCP-сервера. Тяжёлые операции выполняются по одной, с отдельной очередью для
быстрых запросов. `MCP_INDEX_CACHE_LIMIT` задаёт число индексов, которые сервер
держит в кэше между запросами (по умолчанию 4).

Для компактной диагностики передайте `compact: {}` в `bsl_check_file` или
`bsl_diagnostics`. Поля `start_line` и `end_line` ограничивают диапазон
включительно (нумерация с 1). В результат попадают диагностики, пересекающие
этот диапазон. `severities` принимает массив уровней, например
`["ERROR", "WARNING"]`, а `codes` принимает коды BSL или имена BSLLS.

`page_size` задаёт от 1 до 500 записей (по умолчанию 100). `count` относится
к странице, а `total` и `has_errors` ко всем результатам после фильтрации.
Путь указан один раз в `file_path`, сведения о правилах находятся в `rules`
по коду. При `has_more: true` повторите запрос с теми же параметрами и
передайте `next_cursor` как `compact.cursor`. Следующие страницы берутся из
кэша MCP (до 16 результатов и суммарно до 8 МиБ сериализованных страниц).
Если изменились файл, эффективные настройки диагностики или состояние
индекса SQLite, начните с запроса без курсора. Тот же шаг нужен после вытеснения
записи из кэша или перезапуска MCP. Если результат не помещается в кэш,
сузьте фильтры. Для полной выгрузки используйте вызов без параметра `compact`.

## Поддерживаемые входы

- исходные файлы `.bsl` и `.os`;
- выгрузка конфигурации из Конфигуратора в файлы;
- проекты с `onec-hbk-bsl.toml`;
- Python 3.12, 3.13 и 3.14.

</div>

<div class="doc-lang doc-lang-en" markdown="1">

The Toolkit is distributed as Python packages and the standalone
`onec-hbk-bsl` executable. It supports local checks, CI, editor integrations,
and local agents.

## Installation

For the CLI, formatter, and Language Server:

```bash
pip install onec-hbk-bsl-core
```

For the complete package including MCP:

```bash
pip install onec-hbk-bsl
```

Python 3.12+ is required. Standalone macOS, Linux, and Windows binaries are also
published in [GitHub Releases](https://github.com/mussolene/1c_hbk_bsl/releases).

## Main commands

| Task | Command |
|---|---|
| Check a project | `onec-hbk-bsl check .` |
| Apply safe fixes | `onec-hbk-bsl check . --fix` |
| Format files | `onec-hbk-bsl format .` |
| List rules | `onec-hbk-bsl rules` |
| Create a configuration | `onec-hbk-bsl init` |
| Start the Language Server | `onec-hbk-bsl lsp` |
| Start the local MCP server | `onec-hbk-bsl mcp` |
| Inspect the index | `onec-hbk-bsl index --status` |

Run `onec-hbk-bsl <command> --help` for the complete option list.

When HBK first opens an existing SQLite index, it moves source paths into one
table and compacts the database. Symbols, calls, and metadata are preserved.
First startup time and temporary disk use depend on the index size.

## Project configuration

Create `onec-hbk-bsl.toml` in the project root:

```toml
select = ["BSL012", "BSL236"]
ignore = ["BSL002"]
exclude = ["vendor", "*.gen.bsl"]

[per-file-ignores]
"legacy/*.bsl" = ["BSL011"]
```

Both `BSL###` codes and compatible aliases are accepted by `select` and
`ignore`. Rule-specific suppression forms are documented in the
[diagnostic catalog](diagnostic-rules.md).

## Reports and CI

```bash
onec-hbk-bsl check . --format sarif > onec-hbk-bsl.sarif
onec-hbk-bsl check . --jobs 4
onec-hbk-bsl check . --baseline baseline.json
onec-hbk-bsl check . --diff --since origin/main
```

The supported formats are `text`, `json`, and `sarif`. Baselines, diff checks,
and `--exit-zero` help with gradual adoption.

## Language Server and MCP

The Language Server provides diagnostics, formatting, definition, references,
rename, hover, completion, signature help, folding, code actions, inlay hints,
and semantic tokens. It is normally started by the
[VS Code / Cursor extension](extension.md).

The local MCP server exposes diagnostics, navigation, and safe rename plans to
agents within the configured workspace. Use it only with trusted local clients.

`bsl_status` reports running and queued indexing operations on this MCP server.
Expensive operations run one at a time, with a separate queue for short requests.
`MCP_INDEX_CACHE_LIMIT` sets how many indexes the server keeps cached between
requests (default 4).

Pass `compact: {}` to `bsl_check_file` or `bsl_diagnostics` for compact pages.
`start_line` and `end_line` select diagnostics that overlap the inclusive,
one-based line interval. `severities` takes an array such as
`["ERROR", "WARNING"]`, and `codes` takes BSL codes or BSLLS rule names.

`page_size` accepts 1 to 500 rows (default 100). `count` covers the page, and
`total` and `has_errors` cover all filtered results. The path is given once
as `file_path`, and `rules` contains rule metadata keyed by code. When
`has_more` is true, repeat the same request with `next_cursor` as
`compact.cursor`. The MCP cache retains up to 16 results and 8 MiB of
serialized continuation pages. Restart without a cursor after a source file,
effective diagnostic settings or the SQLite index changes, or after cache
eviction or server restart. Narrow the filters if a result does not fit in
the cache. Omit `compact` to request the full response.

## Supported inputs

- `.bsl` and `.os` source files;
- Designer configuration exports;
- projects configured with `onec-hbk-bsl.toml`;
- Python 3.12, 3.13, and 3.14.

</div>
