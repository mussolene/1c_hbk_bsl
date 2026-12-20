# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.8.79] - 2026-12-20

### Added

- В VS Code подсказки при наведении и дополнение после точки учитывают
  возвращаемые значения функций, повторные присваивания и цепочки
  обращений через ссылочные реквизиты метаданных.
- HBK учитывает ранние возвраты, циклы и обработчики исключений при
  анализе функций. Типы параметров выводятся по аргументам из графа
  вызовов с учётом модуля и позиции аргумента.
- Инструменты MCP `bsl_definition`, `bsl_callers` и `bsl_callees`
  принимают имя вида `Модуль.Метод`. В `bsl_callers` добавлены страницы
  прямых вызовов через `offset`, `limit` и `next_offset`.

### Fixed

- F12, иерархия вызовов и MCP учитывают модуль при поиске одноимённых
  методов. Исправлены позиции вызовов в файлах с пустыми строками в начале.
  При следующей индексации HBK обновит существующий индекс.

### Changed

- При выводе типов параметров HBK сначала определяет модуль. Вызовы
  одноимённых методов в других модулях больше не расходуют лимит
  анализируемых вызовов целевого метода.
- Предпросмотр обычных форм и преобразование PrettyData используют
  `oof 1.0.0-rc.7`. По сравнению с предыдущей поставкой HBK точнее
  сохраняются подписи разделителей, параметры окна и редакторов колонок.
- Если XML был получен старой версией, заново откройте исходную форму.
  Перед заменой отредактированных файлов сравните их с новой выгрузкой.

## [0.8.77] - 2026-12-15

### Added

- Кнопка **Открыть XML** в предпросмотре PrettyData открывает вкладку
  только для чтения рядом с формой. XML доступен и при частичном разборе.
  Файлы в проекте не создаются.

## [0.8.76] - 2026-12-14

### Fixed

- Сборочная зависимость `cross-spawn` обновлена до версии 7.1.2.
- Предпросмотр обычных форм показывает содержимое корневых и вложенных
  страниц, учитывает выбранную вкладку и загружает картинки из `PictureAssets`.
- Переход к определению, подсказки и автодополнение для вызовов общих
  модулей учитывают конфигурацию открытого файла и экспортные методы.

## [0.8.75] - 2026-12-14

Публикация остановлена до выпуска пакетов. Исправления вошли в 0.8.76.

## [0.8.74] - 2026-12-04

### Added

- Предпросмотр и открытие исходника `form.prettydata`, выгрузка обычной
  формы в редактируемый пакет XML и проверка пакета при сборке в `Form.bin`.
- Частичный предпросмотр обычной формы с предупреждением о пропущенных
  элементах и свойствах.

### Fixed

- Предпросмотр обычных форм учитывает цвет панели и кнопок, показывает
  картинки в заголовке, полях ввода и на командных панелях.
- Baseline различает одноимённые модули по относительному пути. Старый
  baseline с одними именами файлов нужно пересоздать из принятой ревизии.

## [0.8.73] - 2026-12-03

### Added

- Предпросмотр обычных форм 1С из `Form.bin` и именованного `Form.xml` в
  VS Code со встроенными стандартными картинками 1С. При открытии бинарной
  формы HBK может загрузить `oof` для текущей платформы по запросу.

## [0.8.72] - 2026-12-02

### Changed

- В дереве расширения заимствованные объекты отмечены оригинальным жёлтым
  пазлом Конфигуратора. Собственные объекты сохраняют обычные значки своих
  типов, а статус объекта доступен в подсказке и экранному диктору.

## [0.8.71] - 2026-12-02

### Added

- Настройки `format-include` и `format-exclude` в TOML ограничивают
  форматирование по папкам, файлам и шаблонам в CLI и VS Code, включая
  форматирование изменённых строк при сохранении.

## [0.8.70] - 2026-12-02

### Added

- Типизированное автодополнение BSL после точки. HBK подсказывает реквизиты
  и типы значений после присваивания, простого возврата локальной функции
  и перехода по ссылочным реквизитам.
- Индекс метаданных разделён по корням выгрузок. Для расширений в
  автодополнении видны реквизиты расширения и подходящих баз. При нескольких
  кандидатах рядом с вариантом указано название конфигурации.
- Структурное сравнение и слияние в VS Code для конфигураций, подсистем,
  прав ролей, командного интерфейса, схем компоновки данных, справочников,
  документов, перечислений, регистров, планов видов характеристик, обмена
  и счетов, подписок на события и общих реквизитов. Доступен переход
  в стандартный Merge Editor.
- Локальный Git-драйвер применяет те же правила при обычном `git merge`.
  Его можно включить на одно слияние или для клона и отключить из VS Code.
- Замки поддержки рядом с объектами и реквизитами в дереве конфигурации.
  HBK читает статус из `ParentConfigurations.bin` в Git.

### Fixed

- Форматирование всего файла сохраняет завершающий перевод строки.
  Форматирование только изменённых строк сохраняет исходное состояние конца файла.
- При недоступном LSP дерево, оглавление и сворачивание продолжают работать.
  Запрос статуса сервера имеет ограничение по времени.
- Сборочная зависимость `cross-spawn` обновлена до версии 7.1.0.

## [0.8.68] - 2026-11-30

### Added

- Из дерева конфигураций и расширений можно открыть и редактировать модуль
  обычной формы из `Form.bin`. Сохранение обновляет поток модуля и сохраняет
  поток формы. Если контейнер изменился на диске, запись отклоняется.

### Fixed

- Команда открытия модуля формы находит отдельный `Ext/module.bsl`
  в раздельных выгрузках обычных форм.

## [0.8.67] - 2026-11-30

### Added

- Из дерева конфигураций и расширений можно открыть структурное сравнение
  управляемой формы. Для всего `Form.xml` доступны четыре режима объединения
  и переход в стандартный Merge Editor VS Code.
- В доверенных Git-репозиториях с выгрузкой 1С разные правки одного
  `Ext/Form.xml` с обеих сторон требуют разрешения в редакторе слияния.

## [0.8.66] - 2026-11-30

### Fixed

- Дерево конфигураций использует оригинальные значки Конфигуратора для
  корней и типов метаданных, для которых есть соответствующий ресурс.

## [0.8.65] - 2026-11-30

### Added

- Проводник VS Code автоматически показывает дерево метаданных 1С при
  открытии выгрузки. Каждая конфигурация и каждое расширение отображаются
  отдельным корнем, включая выгрузки с одинаковыми именами.
- Дерево учитывает порядок объектов в `Configuration.xml` и открывает
  выгруженные формы, модули объекта и модули менеджера.

### Changed

- Сервер BSL запускается при работе с кодом. Дерево метаданных доступно до
  запуска сервера.
- Для обычной формы, выгруженной в `Form.bin`, дерево показывает подсказку
  об открытии в Конфигураторе.

## [0.8.64] - 2026-11-30

### Changed

- LSP запускает проверку после правки, отменяет устаревшие проверки между
  задачами правил и переиспользует снимок во время параллельных запросов.
- BSL007 использует факты неизменённых процедур между версиями. Объявления
  модуля, директивы и координаты диагностик учитываются для каждой версии.
- Диагностики переиспользуют разбор запросов SDBL из снимка документа.
  LSP использует общую конфигурацию для форматирования.
- Статус индекса согласован между CLI, MCP и VS Code. Чтение статуса не
  создаёт SQLite, а явно заданный корень MCP имеет приоритет.

### Fixed

- Повторная запись тех же символов и вызовов в SQLite не сбрасывает
  диагностики LSP.
- Обзор рабочей области MCP учитывает лимит при обходе файлов и показывает,
  к какой выборке относятся метрики.

## [0.8.63] - 2026-11-29

### Changed

- Поиск ссылок в SQLite обходит подходящие файлы в порядке путей и использует
  существующие индексы вызовов без сортировки всей выдачи.
- LSP переиспользует строки и хеш снимка документа и вычисляет URI каждого
  файла один раз за запрос поиска ссылок.

## [0.8.62] - 2026-11-29

### Changed

- SQLite-индекс хранит путь каждого исходного файла один раз. Символы и
  вызовы используют числовой идентификатор файла, поэтому индекс и журнал WAL
  занимают меньше места.
- При первом открытии существующего индекса HBK автоматически переносит
  записи в новую схему и уплотняет базу. Сохраняются символы, вызовы и
  метаданные.

## [0.8.61] - 2026-11-29

### Added

- MCP выдаёт диагностики в компактном формате с фильтрами по диапазону,
  серьёзности и коду правила. Курсор продолжает выдачу со следующей страницы.

### Changed

- MCP хранит результаты для следующих страниц в ограниченном кэше.
  Изменение файла, настроек или индекса делает прежний курсор недействительным.

### Fixed

- Рабочая область MCP управляет жизненным циклом своего SQLite-индекса.
  Сервер ограничивает параллельное выполнение тяжёлых запросов, а
  `bsl_status` показывает состояние индекса и остаётся доступным под нагрузкой.

## [0.8.60] - 2026-11-29

### Added

- BSL023 поддерживает настройку основного списка служебных тегов,
  дополнительных тегов и исключений.

### Fixed

- BSL148 учитывает настройку циклов для последнего цикла в теле функции
  и проверяет достижимые выходы через `Прервать`.
- BSL209 отмечает каждый оператор `ИЛИ` в цепочке условий соединения,
  если условия относятся к разным полям.
- BSL234 проверяет обращения к вложенным полям в выражениях запроса
  с псевдонимом.
- BSL255 выдаёт одно предупреждение на вызов `Число` во вложенной `Попытке`.
- BSL262 проверяет первое присваивание текста ошибки в обработчике исключения,
  когда этот текст передаётся в журнал регистрации.
- Компаратор BSLLS сопоставляет результаты по пути файла. Релизный CI
  запускает внешние тесты на зафиксированных исходниках BSLLS rc.10.
- Релизный CI останавливается при ошибке pytest. Тест определения версии
  явно задаёт переменные окружения ветки.

## [0.8.59] - 2026-11-29

Публикация пакетов отменена на этапе CI. Изменения вошли в 0.8.60.

## [0.8.58] - 2026-11-28

### Fixed

- BSL256 проверяет объявления переменных уровня модуля и отдаёт приоритет
  точным словарным исключениям.
- BSL234 отличает обычные квалифицированные колонки и имена источников запроса
  от разыменования ссылок.
- BSL215 находит устаревшие описания параметров у методов без параметров.
- BSL065 учитывает корректное описание возвращаемого значения с отступом
  больше четырёх пробелов.

## [0.8.57] - 2026-11-28

### Changed

- CLI при `jobs = 0` на системах с `fork` по умолчанию использует адаптивный
  пул с расчётным бюджетом 768 МиБ. `BSL_DIAG_MEMORY_BUDGET_MIB` позволяет
  задать другой бюджет, а значение `0` возвращает штатный порог 2 МиБ.

## [0.8.56] - 2026-11-28

### Added

- CLI на системах с `fork` поддерживает расчётный бюджет памяти пула через
  `BSL_DIAG_MEMORY_BUDGET_MIB`. Планировщик учитывает размеры файлов, а правила
  внутри каждого процесса выполняются последовательно. Без этой настройки
  действует штатный порог 2 МиБ.

### Fixed

- Обновлена грамматика до `tree-sitter-hbk` 0.1.13. Повторный вызов исключения
  перед `КонецПопытки` разбирается без точки с запятой.
- BSL001 обнаруживает присваивание без правой части и вычисляет диапазон
  диагностики в единицах UTF-16. Сбор ошибок пропускает корректные поддеревья.
- BSL007 проверяет `Ext/Module.bsl` неизвестного типа. BSL156 указывает
  на первую процедуру, когда код инициализации следует за процедурами
  модуля без областей.

## [0.8.55] - 2026-11-28

### Fixed

- LSP переиспользует поток для записи снимков открытых документов. Устранено
  накопление соединений SQLite при повторных правках и открытии файлов.
- CLI выполняет диагностические правила последовательно внутри каждого
  процесса межфайлового пула. Устранено зависание при вложенных пулах.

## [0.8.54] - 2026-11-02

### Fixed

- Устранена гонка при закрытии индекса: соединения SQLite закрываются только
  после завершения фоновой миграции. Ранее миграция дольше 10 секунд могла
  продолжить работу с закрытым соединением и вызвать SIGSEGV при запуске LSP.
- Обновление и удаление данных файла, а также замена метаданных выполняются
  в явных транзакциях. Устранена отдельная фиксация каждой строки, увеличивавшая
  запись на диск при обновлении индекса; ошибки больше не оставляют частично
  замененные символы, вызовы и метаданные.
- Обновлены зависимости инструмента публикации VSIX: устранена уязвимость
  высокой серьезности в цепочке `@azure/identity` и `@azure/msal-node`.

## [0.8.53] - 2026-10-08

### Fixed

- Убрана повторная регистрация структуры документа и сворачивания в расширении
  VSCode. Навигация и Outline используют один локальный провайдер, в том числе
  после перезапуска LSP-сервера; серверные методы для других клиентов сохранены.
- Удалены недостижимые внутренние функции анализатора, парсера и LSP;
  исправлена быстрая сборка сервера. `make clean` больше не удаляет базы данных
  и кэши вне исходников проекта.
- Документация правил показывает фактические настройки по умолчанию и
  поддерживаемые параметры TOML и BSLLS JSON. Уточнены границы BSL062,
  BSL175, BSL177 и BSL178; аудит BSLLS отражает текущие расхождения.

## [0.8.52] - 2026-10-08

### Fixed

- Фоновая обработка открытых документов ограничена двумя рабочими потоками;
  новые версии заменяют ожидающую устаревшую работу. Закрытие и повторное
  открытие документа больше не позволяют старым результатам обновить кэш или индекс.
- LSP обрабатывает события создания, изменения и удаления файлов от VSCode,
  объединяет пачки и обновляет затронутые файлы без полного обхода на событие.
  Сохранены проверки корня, исключений, режима индекса и несохраненного текста.
- Исправлены ложное использование локального метода в BSL042 и проверка
  параметров чужого многострочного вызова в BSL212. BSL052 и сбор процедур
  больше не падают на длинных выражениях из 500 и 1000 операндов.
- Завершены параметризованные сообщения еще 28 правил и английский каталог;
  числовые параметры проверяются и подставляются корректно. Формат внешних
  диагностик сохранен. Общий паритет с BSLLS пока не достигнут.
- Исправлены BSL011 и BSL019: учет переходов и вложенности условий,
  логические операторы в начале строки и агрегированная сложность тела модуля.
  BSL019 теперь диагностирует тело модуля также в обработке сериализуемых фактов.
- Исправлены обновление диагностик после фонового анализа больших документов
  и переиндексации, а также гонки отмененных таймеров наблюдения за файлами.
- Расчет координат известных опечаток больше не сканирует префикс файла
  для каждого совпадения; сохранены кандидаты и диапазоны диагностики.
- Исправлен первый пакет подтвержденных расхождений диагностик с BSLLS:
  BSL007, BSL009, BSL026, BSL029, BSL033, BSL052, BSL060, BSL062,
  BSL175, BSL176, BSL253 и BSL265. Устранены ложные срабатывания,
  пропуски, пересечения проверок устаревших API и ошибки диапазонов Unicode.
- Уточнены 116 статических сообщений, параметризованные сообщения десяти правил
  и серьезность диагностик, публикуемых через LSP. Общий аудит правил продолжается.

## [0.8.51] - 2026-10-08

### Added

- Общий загрузчик CLI, LSP и MCP читает `.bsl-language-server.json`: режимы
  выбора диагностик BSLLS и 12 параметров правил. TOML переопределяет
  соответствующие настройки JSON; неподдерживаемые параметры диагностик
  сопровождаются предупреждением.

### Fixed

- Устранены пересечения подсветки, ошибки координат Unicode и ложные подсказки
  параметров внутри строк и комментариев. Подсказки учитывают вложенные и
  многострочные вызовы.
- Исправлена обработка парных кавычек в многострочных строках.
- Координаты параметров процедуры вычисляются без повторной обработки всего
  тела для каждого параметра; преобразование координат подсветки не сканирует
  префикс строки заново для каждого токена.

### Security

- Обновлены зависимости упаковки расширения, включая `@vscode/vsce` 4,
  и устранены обнаруженные уязвимости цепочек `brace-expansion` и `braces`.

## [0.8.50] - 2026-08-26

### Fixed

- Windows workspace ownership now treats extended-length drive and UNC paths
  as equivalent to their regular forms, so Cyrillic directories no longer
  break hover or go-to-definition for files inside an open workspace.
- Hover and go-to-definition requests outside registered workspace roots now
  return no result instead of failing JSON-RPC, and rejected initialization
  roots are reported in the server log.

## [0.8.49] - 2026-08-19

### Fixed

- LSP inlay hint requests for open documents outside registered workspace roots
  now return no hints instead of failing the JSON-RPC request with an internal
  error.

## [0.8.48] - 2026-08-09

### Fixed

- Diagnostics now preserve their concrete runtime reason, including deprecated
  API names and replacements, when delivered through CLI, LSP and MCP; only
  diagnostics with the same code and reason are grouped, while distinct causes
  remain separate in the VS Code Problems panel.

### Security

- Patched transitive extension dependencies `brace-expansion`, `fast-uri`,
  `js-yaml` and `undici` to versions without their reported high-severity
  vulnerabilities.

## [0.8.47] - 2026-07-26

### Fixed

- Call graph attribution now preserves call receiver expressions in the
  SQLite index and excludes qualified calls to other same-named exported
  methods, while retaining unresolved bare calls.

### Changed

- VS Code / Cursor extension now requires VS Code API 1.91 or newer and uses
  the current language client and security-clean packaging toolchain.
- `noqa`, `bsl-disable` and compatible `BSLLS:…-off` suppressions now share a
  deterministic line/range contract: trailing markers affect one line,
  standalone markers open a range, and family-specific enable markers close it.
- Documentation is published as a searchable RU/EN Material site with
  system/light/dark themes and separate Toolkit and VS Code / Cursor guides;
  all 180 `BSL###` pages contain localized rule guidance and compatible
  suppression forms, while internal implementation dossiers are not published.
- README landing page is reorganized around installation and common tasks,
  removes duplicated reference prose, and replaces retired Visual Studio
  Marketplace Shields endpoints with stable release, security, and install
  links.

## [0.8.46] - 2026-07-24

### Changed

- Query metadata diagnostics BSL187/236/238 and query-aware LSP
  hover/completion now reuse one immutable revision-aware fact snapshot with
  exact metadata kind, conservative resolution state, and source spans.
- Qualified-call hover, definition, and references now consume exact receiver
  facts populated by the existing type engine; resolved metadata identities
  are restricted to their concrete module, while ambiguous/unknown receivers
  no longer guess a same-named workspace target.
- Deprecated API diagnostics BSL175/BSL176 now share the same immutable
  symbol/call fact snapshot in local and large-file execution paths without
  changing their severity, messages, multiplicity, or ranges.
- Product boundaries between local code intelligence, centralized help/context,
  source-first project packs, and runtime orchestration are documented with
  three deployment scenarios and explicit source-authority rules.

## [0.8.45] - 2026-07-24

### Added

- LSP и MCP используют общий immutable `RenamePlan` с точными semantic CST spans,
  детерминированной сортировкой edits и content-hash preconditions; MCP
  `bsl_rename(apply=true)` применяет многофайловый план транзакционно с полным
  rollback при ошибке записи.
- Diagnostics, LSP navigation и rename используют общий immutable,
  revision-aware semantic fact snapshot для representative symbol/call slice
  без дублирования parser/semantic engine.
- LSP поддерживает детерминированный multi-root lifecycle: отдельные workspace
  contexts, маршрутизацию документа по наиболее специфичному root и очистку
  состояния при изменении workspace folders.
- Performance observability публикует стабильные benchmark-артефакты, сравнивает
  их с versioned baseline и запускается в release preflight и nightly CI.

### Changed

- CLI, Python API, LSP и MCP используют единый immutable config resolver с
  приоритетом explicit option → environment → project config → defaults;
  явные `--format text`, `--jobs 0`, `--no-exit-zero` и
  `--no-insert-spaces` корректно перекрывают конфиг проекта.
- Неоднозначное определение, коллизия нового имени, stale index/content или
  квалифицированный receiver без доказанной identity теперь отклоняют rename
  до записи стабильным кодом ошибки.
- Каталог diagnostic contracts перенесён в канонический `docs/rule-contracts`,
  а executable gate проверяет владельца, fixture mapping и согласованность
  публичного каталога.
- BSLLS comparator сохраняет mapping и multiplicity diagnostics; semantic
  regression suite разделён по execution families и дополнен пропущенными
  parity/lifecycle сценариями.
- Публичные README, architecture, package metadata, issue/PR templates,
  security policy и карта surface ownership синхронизированы с фактическим
  продуктовым контрактом.

### Security

- Synthetic credential fixtures отслеживаются явным allowlist gitleaks после
  перемещения diagnostic tests; production paths остаются под строгой проверкой.

## [0.8.44] - 2026-07-23

### Added

- Type inference сохраняет конкретную metadata identity через manager chains,
  выборки, значения перечислений, type guards и неявные переменные object/
  record-set modules; generic hover-контракт остаётся обратимо совместимым,
  а неоднозначность возвращается детерминированным списком кандидатов.
- SDBL query field resolver связывает aliases, временные таблицы, вложенные
  запросы и цепочки полей с конкретными metadata identities; composite types
  возвращают explicit ambiguity, а unsupported/dynamic cases — `unknown`.

### Changed

- Минимальная версия `tree-sitter-hbk` поднята до `0.1.11`: SDBL parser
  поддерживает доступ к полю после `ВЫРАЗИТЬ(...)`, кортежи слева от `В`,
  `УНИЧТОЖИТЬ` внутри пакета запросов и вложенные соединения.

### Fixed

- Artifact preflight для pull request проверяет непустой раздел `Unreleased`,
  сохраняя строгую проверку датированного раздела версии для release tag.
- `DiagnosticEngine` передаёт snapshot, строки и symbol index через immutable
  request-local context без общего mutable состояния текущего документа.
- LSP публикует `SymbolIndex`, indexer и diagnostics engine через единый
  workspace lifecycle с монотонными revisions и revision-aware caches.
- LSP diagnostic scheduler не запускает process pool из фоновых потоков,
  не использует fork-global context и выполняет worker fallback ровно один раз.
- Incremental index учитывает committed, staged, unstaged, untracked, deleted
  и renamed worktree paths даже при неизменном `HEAD`.
- LSP защищает cache, snapshot index и Problems от устаревших diagnostic runs
  монотонными document generations и CAS-публикацией; workspace reindex
  инициирует diagnostic refresh.
- `bsl_callers` и `bsl_callees` ограничивают callers файлом выбранного
  непубличного определения и не смешивают одноимённые локальные обработчики.

### Security

- MCP filesystem, index and metadata tools reject workspace roots, path traversal
  and symlink escapes outside the immutable startup workspace allowlist with a
  stable `workspace_path_denied` response.
- `bsl_rename` сохраняет read-only preview, но отклоняет `apply=True` стабильной
  ошибкой `write_disabled` до появления semantic RenamePlan.

## [0.8.43] - 2026-07-23

### Added

- `bsl_callers` и `bsl_callees` принимают `file_filter` и возвращают явный
  ambiguity contract вместо выбора произвольного определения.
- VS Code extension проверяется поведенческими тестами регистрации команд,
  разрешения binary path и передачи настроек в LSP.
- Единый release preflight собирает и проверяет wheel/sdist, четыре standalone
  binary и четыре platform VSIX до первой внешней публикации; релиз содержит
  детерминированный `SHA256SUMS`.

### Changed

- Designer metadata type tokens сохраняются из реальной XML-структуры без
  усечения, включая composite-типы и form attributes.
- Type inference корректно обрабатывает вложенные access chains и учитывает
  затенение platform manager collections локальными переменными.
- Coverage ratchet поднят до 80% и дополнен reviewable floors для parser, LSP,
  MCP и index, diff coverage и сохраняемыми CI evidence artifacts.
- Диагностические `BSL###` стали canonical machine IDs на CLI, LSP и MCP;
  implementation state выводится из runtime registry, а версия LSP — из
  package version.

### Fixed

- Hover и переход к определению для пользовательских функций в цепочках вызовов
  используют workspace symbol index; `index-exclude` позволяет индексировать
  библиотеки независимо от диагностического `exclude`.
- Core wheel и PyInstaller binary теперь содержат полный каталог platform API,
  загружаемый через `importlib.resources`.
- Обновлён frozen npm dependency tree; runtime и полный dev audit проходят без
  high/critical advisories.
- Каталог диагностик не публикует нераскрытые `%s` placeholders.

## [0.8.42] - 2026-07-16

### Changed

- Диагностический runtime переиспользует CST cursor traversal, call facts,
  function nodes и лениво вычисленные parameter-usage facts между правилами,
  сохраняя прежние diagnostic contracts.
- CLI планирует большие файлы по process workers без повторной передачи одного
  документа и сохраняет детерминированный порядок результатов.

### Fixed

- BSL062 и BSL148 используют уже построенные структурные факты и не выполняют
  повторные обходы процедур и функций.

## [0.8.41] - 2026-07-13

### Added

- Конфигурация `index-exclude` отделяет область workspace navigation от
  диагностического `exclude`, по умолчанию наследуя его для совместимости.
- Frozen Python lock и синхронизированные release/build instructions закрепляют
  воспроизводимую сборку дистрибутивов.

### Fixed

- Hover и переход к определению пользовательских функций работают внутри
  цепочек вызовов через workspace symbol index.
- Typo diagnostics не дублируют один structural candidate, даже если несколько
  нормализованных частей приводят к одному сообщению.

## [0.8.40] - 2026-07-13

### Added

- Режимы workspace-индекса `off`, `symbols` и `full`, ограничение размера
  индекса и команды `index --status`, `--compact` и `--clean`.

### Changed

- Обнаружение файлов индекса учитывает tracked и untracked non-ignored файлы
  Git, а затем применяет проектные `exclude`.
- Соединения SQLite, writer lock, WAL checkpoint и очистка повреждённого кэша
  получили ограниченный и явно управляемый жизненный цикл.

## [0.8.39] - 2026-07-10

### Fixed

- `onecHbkBsl.diagnostics.enabled` теперь действительно отключает выполнение
  диагностических правил, не отключая save-time индексацию документа.
- Публичная документация и настройки расширения приведены к проверенной
  продуктовой поверхности без неработающих дублирующих параметров.

## [0.8.38] - 2026-07-09

### Added

- Полный публичный runtime-реестр из 180 диагностических правил и структурные
  contract/audit-проверки для всех семи групп правил.
- Структурированный snapshot метаданных конфигурации для metadata-aware
  диагностик, навигации и проверок устаревшего API.
- Инструменты профилирования общего diagnostic task graph, snapshot facts и
  больших локальных корпусов.

### Changed

- Диагностический pipeline переиспользует один `DocumentSnapshot`, CST-группы
  и рассчитанные факты между правилами; большие файлы выполняются единым task
  graph без повторной передачи полного документа между процессами.
- Query, control-flow, typo и security правила переведены на структурные CST / SDBL
  факты там, где grammar предоставляет соответствующий узел.
- Python runtime теперь зависит от опубликованного `tree-sitter-hbk>=0.1.10`;
  релизный meta wheel пинит `onec-hbk-bsl-core` той же версии.
- Расширение запускает LSP только для `.bsl` / `.os` и выпускается отдельными
  VSIX для macOS arm64/x64, Linux x64 и Windows x64.

### Fixed

- Форматтер сохраняет keyword-like имена членов (`.And`, `.Or`, `.to`) без
  канонизации как операторов языка.
- Устранены повторные CST-обходы и холодные snapshot facts, доминировавшие во
  времени полного набора диагностик.
- Обновлены npm transitive dependencies; release gate проходит с нулём известных
  npm audit vulnerabilities.

## [0.8.18] - 2026-06-18

### Fixed

- `CompilationDirectiveLost` (`BSL169`) больше не требует директивы компиляции
  в модулях обычных форм, включая layout `Forms/<form>/Ext/Module.bsl`.
- `ServerSideExportFormMethod` (`BSL245`) больше не диагностирует экспортные
  методы в модулях обычных форм и сохраняет проверку для управляемых форм.

## [0.8.17] - 2026-06-16

### Fixed

- `ServerCallsInFormEvents` (`BSL244`) больше не диагностирует серверный
  обработчик формы, который вызывает серверную вспомогательную процедуру.
- `UnusedLocalVariable` (`BSL007`) учитывает использование переменной-приемника
  в динамическом вызове через `Выполнить` / `Execute`, но обычные строковые
  упоминания по-прежнему не считаются чтением переменной.

## [0.8.16] - 2026-06-16

### Changed

- Разделены PyPI-дистрибутивы: `onec-hbk-bsl-core` содержит slim-реализацию
  без MCP-зависимостей по умолчанию, а `onec-hbk-bsl` стал полным
  backwards-compatible метапакетом поверх `onec-hbk-bsl-core[mcp]`.
- `onec-hbk-bsl mcp` без MCP-зависимостей теперь завершается понятной
  подсказкой по установке вместо низкоуровневого `ModuleNotFoundError`.
- Пользовательская документация, README расширения и публичная surface-документация
  сжаты до продуктового вида без локальных parity-артефактов и внутренних путей.
- Публичные описания совместимых диагностических alias больше не используют
  `BSLLS key` / `BSLLS diagnostic names` как пользовательскую терминологию.

### Fixed

- `ServerSideExportMethodsInForm` (`BSL245`) корректнее определяет split-модули
  форм и не стреляет по object-module split-файлам.
- `SelectTopWithoutOrderBy` (`BSL077`) проверяется через SDBL/CST и корректно
  диагностирует `ВЫБРАТЬ ПЕРВЫЕ` без `УПОРЯДОЧИТЬ ПО`.
- Диагностический pipeline переиспользует рассчитанный контекст правил, чтобы
  снизить лишнюю работу при прогоне связанных metadata/query правил.

## [0.8.3] - 2026-06-13

### Fixed

- `SemicolonPresence` (`BSL030`) теперь проверяет statement-узлы CST,
  и больше не даёт ложные срабатывания на многострочных выражениях с переносом
  перед оператором сравнения.

## [0.7.55] - 2026-06-12

### Changed

- Re-formatted the diagnostic message compatibility changes with the repository Ruff
  formatter so the CI format gate passes for the published fix.

## [0.7.54] - 2026-06-12

### Changed

- Structured diagnostic output now includes canonical `rule_message`
  alongside occurrence-specific `message`, so agents and report consumers can
  distinguish the rule wording from local details.
- `CommonModuleInvalidType` (`BSL159`) now reports the canonical message
  `Общий модуль недопустимого типа` instead of the misleading local wording
  about a missing execution context.

## [0.7.53] - 2026-06-12

### Added

- Быстрый advisory-режим CLI для changed files: `--paths-from`,
  `--paths-from0`, `--diff --since`, `--changed-lines-only` и
  `--split-fragment` для точечного подавления split-only шума.
- Публичный Python API `onec_hbk_bsl.check_files(...)` для диагностики
  явного списка `.bsl/.os` файлов без обращения к приватному `_run_checks`.

### Changed

- JSON diagnostic output теперь включает `rule_name` рядом с `file`, `line`,
  `code`, `severity` и `message`.
- Git diff helpers читают пути как UTF-8 с `core.quotepath=false`, чтобы
  корректно работать с кириллическими путями.
- `StyleElementConstructors` (`BSL249`) выровнен как `ERROR`.

## [0.7.48] - 2026-06-02

### Fixed

- Исправлен сбой LSP-диагностик в PyInstaller onefile-сборке на Linux:
  multiprocessing child process теперь обслуживается через
  `multiprocessing.freeze_support()` до разбора CLI-аргументов, поэтому
  служебные аргументы forkserver больше не попадают в обычный `argparse`.

### Changed

- Описания диагностических правил в публичных UI/JSON surfaces теперь
  локализуются на русский: LSP `Diagnostic.data.rule_description`, `--list-rules`,
  SARIF `shortDescription` и MCP `bsl_list_rules`.
- Дефолтный набор диагностик теперь включает совместимые `CodeOutOfRegion` (`BSL156`)
  и `QueryToMissingMetadata` (`BSL236`) по результатам локальных regression checks
  на больших реальных корпусах.
- LSP для больших файлов в VS Code теперь отвечает на первый pull diagnostics быстро:
  полный анализ выполняется в фоне и обновляет Problems через `workspace/diagnostic/refresh`.
- Индекс открытого файла в LSP обновляется из уже построенного `DocumentSnapshot`,
  без повторного чтения и парсинга текущего файла на сохранении.

## [0.7.29] - 2026-05-14

### Changed

- Синхронизированы релизные версии Python runtime и VS Code extension.
- Обновлена metadata лицензии Python-пакета на SPDX-строку `MIT` для актуального setuptools.
- Локальный релизный скрипт теперь обновляет extension manifest, lockfile и runtime `_version.py` согласованно.

## [0.7.27] - 2026-05-06

### Changed

- Сокращен PyInstaller onefile: bundle теперь использует metadata `mcp` вместо legacy `fastmcp` и исключает неиспользуемые в наших режимах `cryptography` и `pygments`.
- Проверены onefile smoke-сценарии для CLI diagnostics, formatter, LSP и MCP после сокращения графа.

## [0.7.26] - 2026-05-06

### Changed

- Убрана прямая зависимость от внешнего `fastmcp`: MCP bridge использует `mcp.server.fastmcp.FastMCP` из официального Python MCP SDK.
- Полная установка остается одним пакетом без extras-разделения; CLI-режимы по-прежнему выбираются ключами `--mcp`, `--stdio`, `--port`, `--workspace`.
- MCP HTTP запуск перенес `host`/`port` в создание приложения, как требует официальный SDK.
- Диагностики и форматирование доведены до стабильного compatibility-профиля на целевых больших корпусах: без message, severity и anchor mismatch.
- Счетчики `MethodSize`, `CognitiveComplexity` и `CyclomaticComplexity` выровнены для многострочных сигнатур, comment-only границ тела, вложенных boolean-expression и многострочных строк.
- Пользовательская документация и README расширения описывают единый compatibility-профиль без legacy/compat режимов.

## [0.7.23] - 2026-05-05

### Changed

- Выравнены диагностики и форматирование `strict-bslls` по локальным compatibility fixtures.
- Синхронизирована версия VS Code extension с runtime package.

## [0.7.22] - 2026-04-16

### Added

- `scripts/lsp_soak_profile.py` и [docs/lsp-soak-runbook.md](docs/lsp-soak-runbook.md) для длительного soak-профилирования LSP (30–60 минут) с метриками drift по памяти, потокам и кэшам.
- `tests/test_bench_scripts.py` для проверки режимов `--cache-mode` в `bench_timing.py` и `bench_profile.py`.
- Новый сервис состояния документов LSP: `src/onec_hbk_bsl/lsp/document_state.py` для явной декомпозиции серверного состояния.

### Changed

- Производительность и потребление ресурсов:
  - `DocumentSnapshot`: оптимизирован regex-fallback и расчёт строк/смещений.
  - `DiagnosticEngine`: heavy-prep структуры строятся лениво по активным семействам правил.
  - `formatter`: снижена повторная токенизация в hot-path.
  - `SymbolIndex`: адаптивные SQLite-профили (`interactive`/`batch`) и env-overrides.
  - MCP help-cache: TTL + eviction по лимиту элементов и байт.
- Бенч-скрипты: `--cache-mode=miss|hit` для корректных и сопоставимых lane-метрик.

## [0.7.13] - 2026-04-09

### Added

- **BSL210** (`LogicalOrInTheWhereSectionOfQuery`): эвристика для встроенных запросов (продолжения `|…`, литералы); стабильная обработка типичных многострочных `ГДЕ` + `ИЛИ`.

### Changed

- **BSL256 (Typo):** вместо LanguageTool — `pyspellchecker` + `pymorphy3` и исключения из `TypoDiagnostic_ru.properties`; зависимость `language-tool-python` убрана.
- **BSL254:** включён compatibility-режим через индекс вызовов клиент/сервер.
- **Форматтер (`strict-bslls`):** табы по умолчанию, пробел после `,` в коде, пустые строки с отступом; профиль `compat` по-прежнему с пробелами при явном выборе.
- **LSP / MCP:** `insertSpaces` из запроса форматирования или профиль по умолчанию (для `[bsl]` в расширении — табы); убран принудительный режим «только пробелы» в code action и MCP.

### Docs

- README: пример `editor.insertSpaces` для `[bsl]`; описание `onecHbkBsl.format.indentSize` в `vscode-extension/package.json`.

## [0.7.12] - 2026-03-29

### Added

- **BSL149 (AssignAliasFieldsInQuery):** проверка списка полей `ВЫБРАТЬ`/`SELECT` во встроенных запросах (продолжения `|…` и однострочные литералы до ключевого слова секции); по умолчанию включено; список правил доступен через `onec-hbk-bsl --list-rules`.

### Fixed

- **`__version__`:** в рабочей копии (`src/onec_hbk_bsl` + `.git`) сначала **setuptools-scm** по корню репозитория, чтобы `pytest` и локальный запуск с `PYTHONPATH=src` не подхватывали устаревшую версию из чужой установки в site-packages.

### Changed
- Документация: объединены гайды CST в [docs/cst_policy.md](docs/cst_policy.md); baseline notes перенесены в текущие task reports и CLI tooling; объединены дублирующие CST-документы в docs/cst_policy.md; убраны битые ссылки на локальные пути вне репозитория; CI без загрузки отчёта в Codecov.

### Changed
- **LSP semantic tokens (подсветка):** логические операторы **И** / **ИЛИ** / **НЕ** учитываются в **любом регистре** (`и`, `ИЛИ`, `нЕ` и т.д.); исправлено написание **ИЛИ** (раньше в шаблоне ошибочно фигурировало «Или» без совпадения с ключевым словом в модуле).
- **BSL001 (ParseError):** подавление ложных узлов `(` / `)` от грамматики tree-sitter-bsl не только внутри ``Если (…)``, но и в **присваиваниях** с многострочными скобками и в конструкциях вроде ``Новый("…")`` — ближе к допустимому BSL (см. `BslParser._should_suppress_lone_paren_error`).
- **BSL065 (Missing export comment):** в модулях форм EDT (`path_is_likely_form_module_bsl`) правило не выполняется для `…/Forms/…/Ext/Module.bsl`.
- **BSL153 (CanonicalSpellingKeywords):** в модулях форм EDT (`path_is_likely_form_module_bsl`) правило не выполняется для типичных `Module.bsl` форм.
- **BSL011 (CognitiveComplexity):** в метрику добавлен учёт логических операторов `И`/`ИЛИ`/`And`/`Or`, чтобы совместно с BSL019 корректнее оценивать длинные условия.
- **BSL046 / BSL199:** при включённом BSL199 цепочка «Если/ИначеЕсли без Иначе» даёт только **BSL199** (строка **КонецЕсли**), без дубля BSL046; при отключённом BSL199 по-прежнему срабатывает BSL046 на строке `Если`.
- **BSL036 (IfConditionComplexity):** подсчёт операторов `И`/`ИЛИ` по **всему** условию до `Тогда` (многострочные `Если`/`ИначеЕсли`); **BSL153** не выдаётся на строках этого условия, если с первой строки срабатывает BSL036.
- **BSL024 (SpaceAtStartComment):** дополнительно не помечаются только строки `//&…` (директивы компилятора); `//{`/`//}` и декоративные `//****…` снова проверяются на эталонных модулях.
- **BSL055 (ConsecutiveEmptyLines):** порог — не более **одной** пустой строки подряд между фрагментами кода (`MAX_BLANK_LINES=1`); quick-fix в [fix_engine.py](src/onec_hbk_bsl/analysis/fix_engine.py) согласован.
- **BSL256 (Typo) / BSL208 (LatinAndCyrillicSymbolInWord):** включено по умолчанию правило **BSL256** для идентификаторов, где кириллица состоит только из букв-омоглифов латиницы; намеренное смешение алфавитов по-прежнему даёт **BSL208**. Общая реализация: `_rule_bsl208_bsl256_latin_cyrillic_and_typo`.
- **BSL219 (MissingVariablesDescription):** реализовано для `Перем … Экспорт` / `Var … Export` на уровне модуля без непустой строки описания `//` или `///` непосредственно выше; часто вместе с BSL054 на той же строке.
- **BSL040 (UsingThisForm):** модули форм определяются по пути EDT (`…/Forms/…/Ext/Module.bsl`) и по имени файла (`*форма*`, окончание `form`) — для них **ЭтаФорма** не помечается как ошибочное использование вне обработчика.
- **BSL024 (SpaceAtStartComment):** строгий «допустимый» комментарий: аннотации `//@` / `//(c)` / `//©`, пропуск строк с закомментированным кодом, `///`, `//|`, `//!`; общая функция `bsl024_should_report_line` для движка и LSP quick-fix.
- **BSL004 (EmptyCodeBlock):** пустая ветка после «Тогда» / «Then» даёт то же предупреждение, что и пустой `Исключение`; **BSL059** не дублирует это на той же строке. На сложных условиях **BSL036** подавляет **BSL153**, если оба правила включены.
- Сборка standalone-бинарника: **PyInstaller** (spec [`packaging/onec-hbk-bsl.spec`](packaging/onec-hbk-bsl.spec)) вместо Nuitka; уменьшение графа зависимостей через `excludes` в spec; в CI добавлен smoke-job сборки бинарника на Linux; релизные бинарники и CI — **Python 3.14** (`requires-python >=3.14`).

## [0.7.3] - 2026-03-23

### Changed

- **Версионирование:** номер релиза берётся из **git-тегов** (`v*`) через **setuptools-scm** (`dynamic` в `pyproject.toml`); `onec_hbk_bsl.__version__` — из установленного пакета или `setuptools_scm.get_version` в дереве исходников.
- **Расширение VS Code:** в git в `package.json` и в корне `package-lock.json` зафиксирован плейсхолдер **`0.0.0`**; реальная версия подставляется **`scripts/sync_version.py`**; после локальной **`make vsix`** автоматически вызывается **`scripts/reset_extension_placeholder.py`**.
- **CI / Release:** `actions/checkout` с **`fetch-depth: 0`**; перед сборкой VSIX в релизе — синхронизация версии расширения из git; в тексте релиза для **pip** указана версия без префикса **`v`**.
- **PyInstaller:** в spec добавлено **`copy_metadata("onec-hbk-bsl")`** для корректной **`--version`** в onefile.

### Added

- Скрипты **`scripts/sync_version.py`**, **`scripts/reset_extension_placeholder.py`**; цели **`make sync-version`**, **`make reset-extension-placeholder`**; тест **`tests/test_version.py`**.

## [0.7.2] - 2026-03-23

### Fixed

- **Диагностики — производительность на больших файлах:** при отсечении предупреждений, попадающих внутрь строковых литералов ` "…" `, таблица начал строк (`line_start_offsets`) строится **один раз** на файл и переиспользуется; раньше каждый вызов `line_col_to_offset` заново сканировал весь текст (на тысячах диагностик — доминирующая стоимость).

### Added

- Реестр вызова правил (`diagnostics_rule_registry`): фазы (`RulePhase`), `infer_rule_invoke`, `build_enabled_invoke_snapshot`; метрика `last_metrics["rule_invoke"]` в движке.
- Документация классификации вызовов правил; тесты [tests/test_diagnostics_rule_registry.py](tests/test_diagnostics_rule_registry.py).

### Changed

- **Диагностики:** правила выполняются последовательно через список задач (без параллельного `ThreadPoolExecutor` внутри одного файла — tree-sitter/SQLite не для воркер-потоков).

## [0.7.0] - 2026-03-22

### Fixed

- **Индексатор (большие воркспейсы, десятки тысяч файлов):** у каждого потока парсинга свой `BslParser` (tree-sitter Parser не потокобезопасен); очередь результатов перед записью в SQLite ограничена по размеру (backpressure), чтобы не копить гигабайты RAM при опережении парсинга над коммитами; `BSL_INDEX_PARSE_WORKERS` ограничен сверху (32), дефолт без переменной — `min(4, число CPU)`.

### Changed

- **LSP:** `textDocument/diagnostic` (pull) для клиентов с LSP 3.17; при поддержке pull не шлём `publishDiagnostics` на каждое изменение; группировка Problems: `source` = `onec-hbk-bsl · <код правила>`; MCP: `source` для BSL-DEAD выровнен с LSP.
- Документация по индексации и параллелизму.

## [0.6.9] - 2026-03-22

### Fixed

- **LSP:** преобразование `file://` → локальный путь на Windows через `urllib.request.url2pathname` (корректные пути вида `C:\…` вместо `/C:/…`), чтобы корень воркспейса, `cwd` для `git` и индексатор работали; обратное преобразование путь → URI через `Path.resolve().as_uri()`.
- **Расширение VS Code:** на Windows проверка исполняемости бинарника без `fs.constants.X_OK` (ненадёжно для `.exe`); платформа `win32-arm64` использует тот же релизный артефакт `onec-hbk-bsl-win32-x64.exe` (x64 на ARM Windows).

## [0.6.8] - 2026-03-22

### Changed

- Релиз **0.6.8**: синхронизированы версии пакета `onec-hbk-bsl` (PyPI) и расширения VS Code.

## [0.6.7] - 2026-03-21

### Changed
- Имя файла индекса по умолчанию: **`onec-hbk-bsl_index.sqlite`** (в `.git/` и в `~/.cache/onec-hbk-bsl/…`) вместо `bsl_index.sqlite`; существующий `bsl_index.sqlite` в том же каталоге по-прежнему используется, чтобы не пересоздавать индекс.
- Расширение VS Code: для `[bsl]` по умолчанию включён **`editor.formatOnType`**, чтобы при нажатии Enter LSP выставлял только отступ новой строки (без форматирования всего модуля).
- Makefile: цели **`sync-extension-bin`**, **`extension-bin`**, **`vsix`** — копирование свежего `dist/onec-hbk-bsl*` в `vscode-extension/bin/` и сборка VSIX одной командой, чтобы не попадал устаревший бинарник в пакет.

### Fixed
- BSL062: ложное срабатывание на «неиспользуемый параметр» из-за запятой внутри строки по умолчанию (например `Разделитель = ","`) — имена параметров берутся из AST, а разбор текстовых фрагментов сигнатур не режет список по запятым внутри литералов.
- Разбор списков параметров и аргументов не режет фрагменты по запятым внутри строковых литералов; это используется в BSL142/BSL240 и LSP-сценариях со строками сигнатур.
- Расширение VS Code: команда **Reindex Workspace** при откате на CLI больше не вызывает голый `onec-hbk-bsl` из `PATH` — подставляется тот же полный путь к бинарнику, что и для LSP; если LSP не запущен, индексация через терминал всё равно возможна при известном бинарнике.
- LSP (stdio): исправлена длина заголовка `Content-Length` для JSON-RPC с не-ASCII (кириллица в hover/символах и т.д.): pygls считал `len(str)` вместо длины UTF-8 в байтах, из‑за чего VS Code терял синхронизацию потока (`Header must provide a Content-Length property`).
- BSL035: повторы строковых литералов учитываются **в пределах одной процедуры/функции** (и отдельно на уровне модуля), а не по всему файлу — убраны ложные срабатывания на одинаковых ключах `Вставить("…")` в разных методах.

### Added
- Документация безопасности и происхождения данных: `SECURITY.md`,
  `docs/THIRD_PARTY_NOTICES.md`, `docs/DATA_SOURCES.md`.
- `.gitleaks.toml` и workflow **Security** (Gitleaks в CI).

### Changed
- **Ребренд продукта:** PyPI-пакет и CLI — `onec-hbk-bsl`, Python-модуль — `onec_hbk_bsl`, кеш — `~/.cache/onec-hbk-bsl/`, VS Code — id `mussolene.1c-hbk-bsl`, настройки/команды — `onecHbkBsl.*`; конфиг-проект: `onec-hbk-bsl.toml` / `[tool."onec-hbk-bsl"]` в `pyproject.toml`.
- Расширение VS Code: тег GitHub-релиза для fallback-скачивания бинарника берётся как `v` + `version` из `package.json` (согласовано с публикуемой версией расширения).

## [0.6.6] - 2026-03-20

### Changed
- Расширение VS Code: поиск бинарника **не** выполняется по системному `PATH` — используйте явный `onecHbkBsl.serverPath`, бинарник из VSIX (`bin/`) или скачанный в хранилище расширения.

## [0.6.5] - 2026-03-20

### Changed
- Расширение VS Code: активация по `onLanguage:bsl` и `onCommand:*` вместо `*` (производительность).
- Сборка VSIX: убран флаг `--allow-star-activation` у `vsce` (больше не нужен).

### Fixed
- Синхронизированы версии Python-пакета (`pyproject.toml`, `__version__`) и расширения (`package.json`).

## [0.3.0] - 2026-03-19

### Added
- `vscode-extension/README.md`, `vscode-extension/LICENSE` (MIT) — документация и лицензия внутри VSIX; сборка расширения через **webpack** (`npm run compile`), в CI добавлены `npm run typecheck` и `--no-dependencies` / `--allow-star-activation` для `vsce package`.
- `diagnostics_ru.py` — полная русская локализация 147 диагностических правил в панели Problems:
  - Заголовок на русском (`title`) + рекомендация что делать (`hint` со значком 💡)
  - Поддержка 50+ правил BSL001–BSL147
  - Извлечение конкретных значений из английских сообщений (имена переменных, счётчики)
- Hover-карточки полностью на русском: «Определено в», «Возвращает», «Вызывается в N местах»
- Поддержка методов через точку (`Объект.Метод()`): поиск в типах платформы
- Quick-fix действия (`Cmd+.`): BSLLS-off/on вокруг строки, noqa-комментарий, для всего файла
- `DiagnosticEngine.DEFAULT_DISABLED` — правила отключённые по умолчанию (аналогично BSL LS):
  - `BSL121` (TabIndentation) — табуляция не ошибка, стилистика

### Changed
- **BSL018** (RaiseWithLiteral): отключено по умолчанию; подсказки ссылаются на расширенный синтаксис `ВызватьИсключение` (8.3.21+), без `НовоеИсключение()`; включение — через `select`/настройки движка.
- **RULE_METADATA[`name`]**: приведены к совместимым diagnostic aliases (`*Diagnostic` без суффикса); прямая карта `_BSLLS_NAME_TO_CODE` только для подавлений `// BSLLS:…` и внешних отчётов — без лишних синонимов-ключей.

### Fixed
- Критическая ошибка производительности: `find_symbol` не использовал B-tree индекс из-за `LOWER()` —
  добавлена предвычисленная колонка `name_lower`, запрос ускорен с 5 с до <5 мс
- `idx_calls_callee` указывал на неверную колонку → `find_callers` занимал 32 с; исправлено до 13 мс
- `ORDER BY` в `find_symbol` вызывал создание временного B-tree на 3000+ строках (484 мс → 3 мс)
- `publish_diagnostics` pygls 2.0: `ls.publish_diagnostics()` → `ls.text_document_publish_diagnostics()`
- Форматтер: операторы препроцессора `#Если/#КонецЕсли` не влияют на отступы основного модуля
- Форматтер: при выделении фрагмента форматируется только он (range formatting с контекстом)
- Форматтер: добавлена поддержка `Выбор/Когда/КонецВыбора`
- Подавлены лишние предупреждения `Cancel notification for unknown message id` в Output
- Исправлены 6 неверных маппингов в `diagnostics_ru.py`:
  - BSL018, BSL021, BSL028, BSL034, BSL047, BSL054 теперь соответствуют реальным правилам
- Миграция БД переведена в фоновый поток — LSP сервер не блокируется при старте

## [0.2.0] - 2026-03-19

### Added
- Branded icons for VSCode extension, LSP server and MCP server
- Extension icon registered in package.json for VS Marketplace

### Fixed
- Removed unused `defusedxml` dependency
- Fixed ruff I001/E402/F401 import errors in tests (CI now passes)

## [0.1.0] - 2024-03-19

### Added
- LSP server with full IntelliSense for BSL (1C Enterprise)
  - Go to definition (`F12`)
  - Find all references (`Shift+F12`)
  - Call hierarchy (`Shift+Alt+H`) — incoming and outgoing calls
  - Hover documentation with signature and doc-comment
  - Completions: 500+ platform functions + workspace symbols
  - Rename symbol (`F2`)
  - Document and range formatting
  - Semantic tokens
  - Inlay hints (parameter names at call sites)
  - Smart selection (`Shift+Alt+→`)
  - Folding ranges (`#Область` / `#КонецОбласти`)
  - Code actions (quick fixes)
  - Real-time diagnostics with 0.6s debounce
- VSCode extension
  - Official TextMate grammar from 1c-syntax/vsc-language-1c-bsl
  - 219 snippets (RU + EN) for all 1C metadata types
  - Bundled native binary (no Python required)
  - Auto-download from GitHub Releases if binary not found
  - Status bar showing symbol count
  - Commands: Reindex Workspace, Reindex File, Show Status
- MCP server with tools: `bsl_find_symbol`, `bsl_callers`, `bsl_callees`,
  `bsl_diagnostics`, `bsl_definition`, `bsl_file_symbols`, `bsl_status`
- CLI linter: `onec-hbk-bsl --check` with SARIF / SonarQube / JSON output
- Incremental SQLite index (FTS5), ~600 files/sec
- 30+ diagnostic rules (BSL001–BSL055)
- Standalone native binary (no system Python required)

[Unreleased]: https://github.com/mussolene/1c_hbk_bsl/compare/v0.8.79...HEAD
[0.8.79]: https://github.com/mussolene/1c_hbk_bsl/compare/v0.8.77...v0.8.79
[0.8.77]: https://github.com/mussolene/1c_hbk_bsl/compare/v0.8.76...v0.8.77
[0.8.76]: https://github.com/mussolene/1c_hbk_bsl/compare/v0.8.74...v0.8.76
[0.8.75]: https://github.com/mussolene/1c_hbk_bsl/compare/v0.8.74...v0.8.75
[0.8.74]: https://github.com/mussolene/1c_hbk_bsl/compare/v0.8.73...v0.8.74
[0.8.73]: https://github.com/mussolene/1c_hbk_bsl/compare/v0.8.72...v0.8.73
[0.8.72]: https://github.com/mussolene/1c_hbk_bsl/compare/v0.8.71...v0.8.72
[0.8.71]: https://github.com/mussolene/1c_hbk_bsl/compare/v0.8.70...v0.8.71
[0.8.70]: https://github.com/mussolene/1c_hbk_bsl/compare/v0.8.68...v0.8.70
[0.8.68]: https://github.com/mussolene/1c_hbk_bsl/compare/v0.8.67...v0.8.68
[0.8.67]: https://github.com/mussolene/1c_hbk_bsl/compare/v0.8.66...v0.8.67
[0.8.66]: https://github.com/mussolene/1c_hbk_bsl/compare/v0.8.65...v0.8.66
[0.8.65]: https://github.com/mussolene/1c_hbk_bsl/compare/v0.8.64...v0.8.65
[0.8.64]: https://github.com/mussolene/1c_hbk_bsl/compare/v0.8.63...v0.8.64
[0.8.63]: https://github.com/mussolene/1c_hbk_bsl/compare/v0.8.62...v0.8.63
[0.8.62]: https://github.com/mussolene/1c_hbk_bsl/compare/v0.8.61...v0.8.62
[0.8.61]: https://github.com/mussolene/1c_hbk_bsl/compare/v0.8.60...v0.8.61
[0.8.60]: https://github.com/mussolene/1c_hbk_bsl/compare/v0.8.58...v0.8.60
[0.8.59]: https://github.com/mussolene/1c_hbk_bsl/compare/v0.8.58...v0.8.59
[0.8.58]: https://github.com/mussolene/1c_hbk_bsl/compare/v0.8.57...v0.8.58
[0.8.57]: https://github.com/mussolene/1c_hbk_bsl/compare/v0.8.56...v0.8.57
[0.8.56]: https://github.com/mussolene/1c_hbk_bsl/compare/v0.8.55...v0.8.56
[0.8.55]: https://github.com/mussolene/1c_hbk_bsl/compare/v0.8.54...v0.8.55
[0.8.54]: https://github.com/mussolene/1c_hbk_bsl/compare/v0.8.53...v0.8.54
[0.8.53]: https://github.com/mussolene/1c_hbk_bsl/compare/v0.8.52...v0.8.53
[0.8.52]: https://github.com/mussolene/1c_hbk_bsl/compare/v0.8.51...v0.8.52
[0.8.51]: https://github.com/mussolene/1c_hbk_bsl/compare/v0.8.50...v0.8.51
[0.8.50]: https://github.com/mussolene/1c_hbk_bsl/compare/v0.8.49...v0.8.50
[0.8.49]: https://github.com/mussolene/1c_hbk_bsl/compare/v0.8.48...v0.8.49
[0.8.48]: https://github.com/mussolene/1c_hbk_bsl/compare/v0.8.47...v0.8.48
[0.8.47]: https://github.com/mussolene/1c_hbk_bsl/compare/v0.8.46...v0.8.47
[0.8.46]: https://github.com/mussolene/1c_hbk_bsl/compare/v0.8.45...v0.8.46
[0.8.45]: https://github.com/mussolene/1c_hbk_bsl/compare/v0.8.44...v0.8.45
[0.8.44]: https://github.com/mussolene/1c_hbk_bsl/compare/v0.8.43...v0.8.44
[0.8.43]: https://github.com/mussolene/1c_hbk_bsl/compare/v0.8.42...v0.8.43
[0.8.42]: https://github.com/mussolene/1c_hbk_bsl/compare/v0.8.41...v0.8.42
[0.8.41]: https://github.com/mussolene/1c_hbk_bsl/compare/v0.8.40...v0.8.41
[0.8.40]: https://github.com/mussolene/1c_hbk_bsl/compare/v0.8.39...v0.8.40
[0.8.39]: https://github.com/mussolene/1c_hbk_bsl/compare/v0.8.38...v0.8.39
[0.8.38]: https://github.com/mussolene/1c_hbk_bsl/compare/v0.8.18...v0.8.38
[0.8.18]: https://github.com/mussolene/1c_hbk_bsl/compare/v0.8.17...v0.8.18
[0.8.17]: https://github.com/mussolene/1c_hbk_bsl/compare/v0.8.16...v0.8.17
[0.8.16]: https://github.com/mussolene/1c_hbk_bsl/compare/v0.8.15...v0.8.16
[0.3.0]: https://github.com/mussolene/1c_hbk_bsl/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/mussolene/1c_hbk_bsl/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/mussolene/1c_hbk_bsl/releases/tag/v0.1.0
