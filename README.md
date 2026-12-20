# 1C HBK BSL

Инструменты для разработки на платформе **«1С:Предприятие» / BSL**: расширение
для VS Code и Cursor, CLI-линтер, форматтер, а также LSP- и MCP-серверы для
локальных интеграций.

[![CI](https://github.com/mussolene/1c_hbk_bsl/actions/workflows/ci.yml/badge.svg)](https://github.com/mussolene/1c_hbk_bsl/actions/workflows/ci.yml)
[![Security](https://github.com/mussolene/1c_hbk_bsl/actions/workflows/security.yml/badge.svg)](https://github.com/mussolene/1c_hbk_bsl/actions/workflows/security.yml)
[![Documentation](https://img.shields.io/badge/docs-Material-4051B5?logo=materialformkdocs&logoColor=white)](https://mussolene.github.io/1c_hbk_bsl/)
[![GitHub Release](https://img.shields.io/github/v/release/mussolene/1c_hbk_bsl?sort=semver)](https://github.com/mussolene/1c_hbk_bsl/releases/latest)
[![PyPI](https://img.shields.io/pypi/v/onec-hbk-bsl)](https://pypi.org/project/onec-hbk-bsl/)
[![VS Marketplace](https://img.shields.io/badge/VS%20Marketplace-install-007ACC?logo=visualstudiocode&logoColor=white)](https://marketplace.visualstudio.com/items?itemName=mussolene.1c-hbk-bsl)
[![Python](https://img.shields.io/pypi/pyversions/onec-hbk-bsl)](https://pypi.org/project/onec-hbk-bsl/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

## Что это

`onec-hbk-bsl` помогает держать BSL-код в порядке:

- показывает диагностики в редакторе и CLI;
- включает 180 публичных диагностических правил;
- форматирует `.bsl` / `.os`;
- даёт навигацию, hover, completion, rename и inlay hints через LSP;
- умеет отдавать SARIF/JSON для CI;
- предоставляет MCP-инструменты для локальных AI-ассистентов.

Проект не запускает Java-анализатор в рантайме. В репозитории выпускаются два
связанных продукта: Toolkit (`CLI`, LSP, MCP и Python API) и расширение
VS Code / Cursor со встроенным сервером.

При установке из PyPI требуется Python 3.12 или новее. Платформенные VSIX
содержат готовый бинарный файл и не требуют системного Python. Актуальное
состояние подтверждают CI, проверка безопасности и артефакты конкретного
релиза.

## Быстрый старт

### VS Code / Cursor

1. Установите расширение `mussolene.1c-hbk-bsl`.
2. Откройте каталог с исходниками 1С.
3. Дождитесь запуска сервера: диагностики появятся в Problems, а форматирование
   и навигация заработают через LSP.

Поддерживаются VS Code / Cursor с API VS Code 1.91+ и платформенные сборки для
macOS Apple Silicon, macOS Intel, Linux x64 и Windows x64.

В иерархической выгрузке Конфигуратора панель **Конфигурации 1С** показывает
отдельный корень для каждой конфигурации и каждого расширения. Из дерева
можно открывать метаданные, формы и модули. HBK сравнивает и объединяет
управляемые формы и поддерживаемые XML метаданных по версиям Git.

Настройки редактора, команды и порядок поиска сервера описаны в
[руководстве по расширению](https://mussolene.github.io/1c_hbk_bsl/extension/).

### CLI

```bash
uv tool install onec-hbk-bsl

onec-hbk-bsl check .
onec-hbk-bsl format . --check
onec-hbk-bsl check . --format sarif > bsl-results.sarif
```

Установка через `pip`:

```bash
pip install onec-hbk-bsl
```

## Конфигурация

Общие настройки анализа и индекса CLI, LSP и MCP читают из
`onec-hbk-bsl.toml`. Достаточно перечислить значения, которые нужны проекту.

```toml
ignore = ["BSL012"]
exclude = ["vendor", "build", "*.gen.bsl"]

[per-file-ignores]
"legacy/*.bsl" = ["BSL002", "BSL011"]
```

Также поддерживается секция `[tool."onec-hbk-bsl"]` в `pyproject.toml`.
Совместимый файл BSLLS называется `.bsl-language-server.json`. Поддерживаются
режимы диагностик `ON`, `OFF`, `ALL`, `ONLY`, `EXCEPT`, включение правил по
именам BSLLS и перечисленные в [руководстве](docs/public-surface.md) параметры.
В одном каталоге TOML переопределяет соответствующие ключи JSON. Неподдерживаемые
настройки диагностик сопровождаются предупреждением; полная совместимость со
всеми возможностями BSLLS не заявляется.
Основные правила разрешения настроек:

- явный параметр → переменная окружения → конфигурация проекта → встроенное
  значение по умолчанию;
- `jobs = 0` включает адаптивное выполнение, а `jobs = 1` — последовательное;
- в CLI на системах с `fork` при `jobs = 0` пул использует расчётный бюджет
  768 МиБ и рассматривает файлы от 512 КиБ. Самые крупные из подходящих файлов
  запускаются первыми, а правила в каждом процессе выполняются последовательно.
  Файл, который один превышает бюджет, выполняется отдельно. Переменная
  `BSL_DIAG_MEMORY_BUDGET_MIB` переопределяет бюджет. Значение `0` отключает
  планирование по бюджету и возвращает штатный порог 2 МиБ. Фактический RSS
  может превышать расчётный бюджет;
- `index-exclude` управляет областью навигации и по умолчанию наследует
  `exclude`;
- после изменения области индекса выполните `onec-hbk-bsl index . --force`.

Полное руководство по конфигурации и публичным интерфейсам:
[Toolkit](https://mussolene.github.io/1c_hbk_bsl/public-surface/).

## Диагностики и подавления

`BSL###` — стабильный код правила для вывода, `--select`, `--ignore`,
`onec-hbk-bsl.toml` и подавляющих комментариев `noqa`. Совместимые имена из
существующих BSL-проектов, например `LineLength`, также принимаются, но в
результатах всегда выводится код `BSL###`.

Все семейства подавляющих комментариев работают для одной строки и диапазона:
маркер после кода действует на текущую строку, а маркер на отдельной строке
открывает диапазон до `noqa-enable`, `bsl-enable` или совместимого `BSLLS:…-on`.

```bsl
Пароль = "dev_only";  // noqa: BSL012

// bsl-disable: BSL002
// код без BSL002
// bsl-enable: BSL002
```

Полный перечень с RU/EN-описаниями, примерами и исключениями:
[опубликованный справочник диагностических правил](https://mussolene.github.io/1c_hbk_bsl/diagnostic-rules/).

## Основные команды

| Задача | Команда |
|---|---|
| Проверить проект | `onec-hbk-bsl check .` |
| Получить SARIF для CI | `onec-hbk-bsl check . --format sarif > bsl-results.sarif` |
| Создать или применить baseline-файл | `onec-hbk-bsl check . --update-baseline bsl-baseline.json` / `--baseline bsl-baseline.json` |
| Проверить форматирование | `onec-hbk-bsl format . --check` |
| Запустить LSP | `onec-hbk-bsl lsp` |
| Запустить локальный MCP | `onec-hbk-bsl mcp --stdio --workspace /path/to/project` |
| Проверить состояние индекса | `onec-hbk-bsl index . --status` |
| Пересобрать индекс | `onec-hbk-bsl index . --force` |

По умолчанию используется `full`. Режим `symbols` хранит символы без индекса
вызовов, а `off` отключает постоянную индексацию. Перед `--clean` остановите
LSP и MCP.

## Типы и подсказки после точки

В VS Code наведите указатель на переменную или имя функции, чтобы увидеть
выведенный тип. HBK учитывает присваивания до позиции курсора, возвращаемые
значения локальных функций, функции общих модулей и модулей менеджеров.
Для перехода по ссылочным реквизитам нужен индекс метаданных соответствующей
конфигурации.

```bsl
Функция НовыйСчет()
    Возврат Справочники.БанковскиеСчета.СоздатьЭлемент();
КонецФункции

Процедура Проверить()
    Банк = НовыйСчет().Банк.ПолучитьОбъект();
КонецПроцедуры
```

Если у справочника БанковскиеСчета реквизит Банк имеет тип
`СправочникСсылка.Банки`, после `Банк.` будут доступны реквизиты Банков.
Для полного `Если ... Иначе` с возвратами ссылок на разные справочники
подсказка может показывать несколько типов. При неоднозначном вызове,
рекурсии или неполном наборе веток точный тип может остаться неизвестным.
На один запрос HBK разбирает до восьми внешних функций, каждая длиной
до 500 строк и 64 000 символов.

## Переход к методу и граф вызовов

Для вызова `Расчеты.Итог()` F12 и иерархия вызовов в VS Code учитывают
имя общего модуля, признак `Экспорт` и корень конфигурации. Для прямого
вызова `Справочники.Товары.Проверить()` поиск идёт в модуле менеджера.
Повторные вызовы из одного метода сгруппированы, переходы к отдельным
строкам сохраняются. Если имя модуля занято локальной переменной или
параметром, HBK не связывает такой вызов с одноимённым общим модулем.

В MCP передавайте полное имя, например `symbol_name="Расчеты.Итог"`,
в `bsl_definition`, `bsl_callers` или `bsl_callees`. Для нескольких
выгрузок в одной папке укажите `file_filter` с путём к нужному модулю.
По короткому имени граф возвращает список кандидатов при неоднозначности.

У `bsl_callers` первая страница содержит до 20 прямых вызовов.
Для следующей страницы передайте значение `next_offset` в параметр
`offset`. Значение `null` означает конец списка. Размер страницы задаётся
через `limit` от 1 до 200. Для просмотра только прямых связей укажите
`depth=1`. В `bsl_callees` у вызова без установленного адреса поле
`callee_file` остаётся пустым.

После обновления HBK один раз перестроит индекс при запуске индексации.
На больших выгрузках дождитесь завершения, прежде чем проверять граф.

## Python и пакеты

```python
from onec_hbk_bsl import check_files

diagnostics = check_files(["src/Модуль.bsl"], jobs=1)
for diagnostic in diagnostics:
    print(diagnostic.code, diagnostic.file, diagnostic.line)
```

Публикуются два PyPI-дистрибутива:

| Пакет | Назначение |
|---|---|
| `onec-hbk-bsl-core` | CLI, форматтер, диагностики, Python API и LSP без MCP-зависимостей |
| `onec-hbk-bsl` | Полный совместимый пакет поверх `onec-hbk-bsl-core[mcp]` той же версии |

## Место в экосистеме

`onec-hbk-bsl` отвечает за анализ и безопасное изменение кода в текущей рабочей
области. Централизованную справку предоставляет
[`onec-context-mcp`](https://github.com/mussolene/onec-context-mcp), контекстные
пакеты конкретной версии проекта собирает
[`onec-context-toolkit`](https://github.com/mussolene/onec-context-toolkit), а
воспроизводимой средой выполнения управляет
[`1c-develop`](https://github.com/mussolene/1c-develop).

Эти проекты дополняют друг друга, но не требуются для установки Toolkit или
расширения.

## Документация

Полная документация публикуется на
[mussolene.github.io/1c_hbk_bsl](https://mussolene.github.io/1c_hbk_bsl/).
Она поддерживает русский и английский языки, системную светлую/тёмную тему,
полнотекстовый поиск и прямые страницы всех 180 правил.

- [Toolkit](https://mussolene.github.io/1c_hbk_bsl/public-surface/) — установка,
  CLI, конфигурация, CI, LSP и MCP.
- [Расширение VS Code / Cursor](https://mussolene.github.io/1c_hbk_bsl/extension/) —
  установка, возможности, настройки и устранение проблем.
- [Диагностические правила](https://mussolene.github.io/1c_hbk_bsl/diagnostic-rules/) —
  180 карточек с описаниями, примерами и подавлениями.
- [Security policy](SECURITY.md) и
  [third-party notices](docs/THIRD_PARTY_NOTICES.md) — безопасность, лицензии и
  происхождение данных.

RU/EN-описания диагностик адаптированы из документационного корпуса
[BSL Language Server](https://github.com/1c-syntax/bsl-language-server) и
распространяются с сохранением указанной в
[сторонних уведомлениях](docs/THIRD_PARTY_NOTICES.md) лицензии.

## Разработка

```bash
git clone https://github.com/mussolene/1c_hbk_bsl
cd 1c_hbk_bsl
make install
make lint
make test
```

Для локальной сборки VSIX используйте `make vsix`.

Приоритеты оптимизации, продуктовые доработки и условия сохранения совместимости:
[карта развития](docs/product-roadmap.md).

## Лицензия

MIT © 2024 1C HBK BSL Contributors
