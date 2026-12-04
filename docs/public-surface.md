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
| Проверить форматирование | `onec-hbk-bsl format . --check` |
| Показать правила | `onec-hbk-bsl rules` |
| Создать конфигурацию | `onec-hbk-bsl init` |
| Запустить Language Server | `onec-hbk-bsl lsp` |
| Запустить локальный MCP-сервер | `onec-hbk-bsl mcp --stdio --workspace /path/to/project` |
| Управлять индексом | `onec-hbk-bsl index --status` |

Используйте `onec-hbk-bsl <команда> --help` для полного списка параметров.

`format --check` показывает, какие файлы изменил бы форматтер. Обычный
`format` записывает результат и оставляет один перевод строки в конце
файла с кодом или комментариями. `check --diff` запускает диагностику
изменённых файлов.

При первом открытии индекса со старой схемой HBK автоматически переносит пути
файлов в единую таблицу и уплотняет базу. Символы, вызовы и метаданные сохраняются.
Уплотнение временно требует дополнительного места на диске.

`onec-hbk-bsl index . --status`, MCP `bsl_status` и команда редактора
[Show Index Status](extension.md) показывают корень, файл конфигурации, источники
активных переопределений, режим, размер и лимит индекса. Статус не создаёт базу
и не запускает миграцию. Состояние `disabled` означает, что постоянная
индексация отключена, `not_built` означает, что база ещё не построена,
`indexing` означает, что индексация запущена или ожидает выполнения.
Состояния `ready` и `unavailable` обозначают готовую базу и базу, которую
сейчас нельзя прочитать соответственно.
`--compact` выполняет контрольную точку WAL и `VACUUM`. Перед `--clean`
остановите LSP и MCP. Для навигации по символам без индекса вызовов можно задать
`index-mode = "symbols"` в TOML. По умолчанию используется `full`.

## Конфигурация проекта

CLI, LSP и MCP используют общий загрузчик. Храните `select`, `ignore`,
`exclude` и настройки индекса в `onec-hbk-bsl.toml`. Для разовой проверки
задайте параметры команды CLI или вызова MCP. Для поддерживаемых ключей
явные параметры имеют высший приоритет. За ними идут окружение, файл проекта
и встроенные значения.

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

### Файлы для форматирования

Добавьте в `onec-hbk-bsl.toml` ключи форматтера:

```toml
format-include = ["Extensions/МоёРасширение", "ОсобыйМодуль.bsl"]
format-exclude = ["Extensions/МоёРасширение/Vendor", "*.gen.bsl"]
```

Для каждого файла CLI и VS Code берут ближайшую конфигурацию проекта.
Пути с `/` отсчитываются от её каталога. Имена и шаблоны без `/` совпадают
с именами файлов и папок на любой глубине. Совпадение с папкой охватывает всё
её содержимое. Пустой или отсутствующий `format-include` допускает все файлы.
`format-exclude` имеет приоритет, в том числе для путей, явно переданных в CLI.
Оба ключа относятся только к форматированию. CLI также учитывает общий
`exclude`, как и до добавления этих ключей.

## Отчёты и CI

```bash
onec-hbk-bsl check . --format sarif > onec-hbk-bsl.sarif
onec-hbk-bsl check . --jobs 4
onec-hbk-bsl check . --baseline baseline.json
onec-hbk-bsl check . --diff --since origin/main
```

Доступны форматы `text`, `json` и `sarif`. Для постепенного внедрения можно
использовать baseline, проверку diff и `--exit-zero`.

Baseline сопоставляет замечания по относительному пути, коду правила и строке.
Пути отсчитываются от корня Git-репозитория, в котором лежит baseline. Вне Git
точкой отсчёта служит каталог файла baseline. Если в старом файле сохранены
только имена модулей, пересоздайте его из принятой ревизии командой
`onec-hbk-bsl check . --update-baseline baseline.json`.

## Language Server и MCP

Language Server предоставляет диагностики, форматирование, definition,
references, rename, hover, completion, signature help, folding, code actions,
inlay hints и semantic tokens. Обычно его запускает
[расширение VS Code / Cursor](extension.md).

MCP предоставляет агентам диагностику, навигацию и план переименования в
рабочей области. Для локального клиента укажите команду `onec-hbk-bsl` и
аргументы `mcp --stdio --workspace /path/to/project`. Это работает без
переменных окружения. Явный `--workspace` имеет приоритет над `WORKSPACE_ROOT`.
Первый рабочий запрос запускает автоматическую индексацию. Вызов `bsl_status`
сам по себе её не запускает. Без `--stdio` CLI слушает HTTP на всех интерфейсах.
Используйте HTTP только в доверенной среде.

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
| Check formatting | `onec-hbk-bsl format . --check` |
| List rules | `onec-hbk-bsl rules` |
| Create a configuration | `onec-hbk-bsl init` |
| Start the Language Server | `onec-hbk-bsl lsp` |
| Start the local MCP server | `onec-hbk-bsl mcp --stdio --workspace /path/to/project` |
| Inspect the index | `onec-hbk-bsl index --status` |

Run `onec-hbk-bsl <command> --help` for the complete option list.

`format --check` reports which files formatting would change. Running
`format` writes the result and leaves one final line ending in files with
code or comments. `check --diff` runs diagnostics on changed files.

When HBK first opens an index with the old schema, it automatically moves
source paths into one table and compacts the database. Symbols, calls, and
metadata are preserved. Compaction temporarily requires extra disk space.

`onec-hbk-bsl index . --status`, MCP `bsl_status`, and the editor's
[Show Index Status](extension.md) report the workspace root, configuration
file, active override sources, index mode, disk usage, and budget. Status
does not create or migrate the database. The states are `disabled` (indexing
is off), `not_built`, `indexing` (running or queued), `ready`, and
`unavailable` (cannot read the database right now).
`--compact` runs a WAL checkpoint and `VACUUM`. Stop LSP and MCP before running
`--clean`. Set `index-mode = "symbols"` in TOML if you need symbol navigation
without the call index. The default is `full`.

## Project configuration

Create `onec-hbk-bsl.toml` in the project root. CLI, LSP, and MCP share the
same loader. For supported keys, explicit arguments take precedence, followed
by environment variables, project settings, and built-in defaults.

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

### Formatter paths

```toml
format-include = ["Extensions/MyExtension", "SpecialModule.bsl"]
format-exclude = ["Extensions/MyExtension/Vendor", "*.gen.bsl"]
```

The CLI and VS Code use the nearest project configuration for each file.
Patterns with `/` are relative to its directory. Bare names and patterns
match file and folder names at any depth. A matching folder includes all
its contents. An empty or omitted `format-include` allows all files.
`format-exclude` takes precedence, including for paths explicitly passed
to the CLI. Both keys apply only to formatting. The CLI continues to apply
the general `exclude` setting.

## Reports and CI

```bash
onec-hbk-bsl check . --format sarif > onec-hbk-bsl.sarif
onec-hbk-bsl check . --jobs 4
onec-hbk-bsl check . --baseline baseline.json
onec-hbk-bsl check . --diff --since origin/main
```

The supported formats are `text`, `json`, and `sarif`. Baselines, diff checks,
and `--exit-zero` help with gradual adoption.

The baseline matches diagnostics by relative path, rule code, and line.
Paths are relative to the Git root containing the baseline, or to the
baseline's directory outside Git. For an older baseline that stores only
filenames, regenerate it from an accepted revision with
`onec-hbk-bsl check . --update-baseline baseline.json`.

## Language Server and MCP

The Language Server provides diagnostics, formatting, definition, references,
rename, hover, completion, signature help, folding, code actions, inlay hints,
and semantic tokens. It is normally started by the
[VS Code / Cursor extension](extension.md).

MCP provides diagnostics, navigation, and rename previews within the workspace.
For a local client, set the command to `onec-hbk-bsl` and pass
`mcp --stdio --workspace /path/to/project`. This requires no environment
variables. An explicit `--workspace` takes precedence over `WORKSPACE_ROOT`.
The first workspace operation starts automatic indexing. `bsl_status` alone
does not start it. Without `--stdio`, the CLI listens for HTTP on all interfaces.
Use HTTP only in a trusted environment.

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
