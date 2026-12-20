# <span class="doc-lang doc-lang-ru">Расширение VS Code / Cursor</span><span class="doc-lang doc-lang-en">VS Code / Cursor extension</span>

<div class="doc-lang doc-lang-ru" markdown="1">

Расширение `mussolene.1c-hbk-bsl` добавляет в VS Code и Cursor полноценную
поддержку BSL. В платформенные VSIX уже включён сервер, поэтому отдельная
установка Python или Toolkit обычно не нужна.

[Установить из VS Marketplace](https://marketplace.visualstudio.com/items?itemName=mussolene.1c-hbk-bsl){ .md-button .md-button--primary }
[Скачать VSIX](https://github.com/mussolene/1c_hbk_bsl/releases){ .md-button }

## Требования и первый запуск

1. Используйте VS Code или Cursor с API VS Code 1.91+.
2. Установите расширение.
3. Откройте каталог с файлами `.bsl`, `.os` или выгрузкой Конфигуратора.
4. При работе с кодом запускается сервер. Найденные нарушения появятся в Problems.

Публикуются отдельные сборки для macOS Apple Silicon, macOS Intel, Linux x64 и
Windows x64.

## Возможности

| Область | Возможности |
|---|---|
| Код | подсветка синтаксиса и семантическая подсветка |
| Диагностика | 180 правил, панель Problems и быстрые исправления |
| Форматирование | документ, выделенный диапазон и отступ при вводе |
| Навигация | определения, ссылки, символы workspace и иерархия вызовов |
| Подсказки | описание при наведении, автодополнение, сигнатуры и inlay hints |
| Рефакторинг | переименование и быстрые действия |

## Навигация и типы

Для вызова `Расчеты.Итог()` переход по F12 и иерархия вызовов учитывают
модуль и конфигурацию. Наведите указатель на функцию или переменную,
чтобы увидеть выведенный тип. После точки HBK предлагает доступные
реквизиты, в том числе при переходе через ссылку.

После индексации HBK проверяет аргументы в местах вызова метода.
В `Заполнить(, Банк)` переменная Банк соответствует второму параметру.
Одноимённые методы других модулей не расходуют лимит в 12 вызовов.
При превышении лимита или несовместимых типах аргументов подсказка
может не содержать тип.

## Дерево конфигураций и расширений

Откройте иерархическую выгрузку Конфигуратора. В Проводнике появится панель
**Конфигурации 1С**. Каждая выгрузка отображается отдельным корнем с типом
**Конфигурация** или **Расширение**. Если выгрузок несколько, рядом с названиями
видны пути. Порядок объектов берётся из `Configuration.xml`, а состав веток
зависит от типа объекта. Из дерева можно открыть XML метаданных, форму,
модуль объекта, модуль менеджера или модуль формы. У обычной формы команда
**Открыть модуль формы** открывает отдельный `Ext/module.bsl`, если он есть.
В выгрузке с `Form.bin` редактор открывает встроенный BSL и при сохранении
записывает его в контейнер. Если `Form.bin` изменился после открытия, редактор
отклоняет сохранение. Дерево работает до запуска сервера BSL.

Узел **Обычная форма** открывает визуальный предпросмотр `Form.bin` при
сохранённом размере. Если `oof` ещё не установлен, при первом открытии HBK
предложит скачать проверенную сборку `oof 1.0.0-rc.7` для Windows x64,
Linux x64 или macOS 26 и новее (Intel и Apple Silicon). HBK хранит каждую
версию отдельно. Если в кеше только старая версия, HBK предложит загрузить новую.
Для своей сборки можно указать полный путь в пользовательской настройке
`onecHbkBsl.ordinaryFormsOofPath` либо добавить `oof` в PATH. Двоичная
форма открывается в доверенной рабочей области VS Code. Для именованного
`Form.xml`, уже полученного через `oof dump`, доступна команда
**Предпросмотр обычной формы 1С** в контекстном меню файлов.

Для раздельной выгрузки HBK распознаёт `form.prettydata` рядом с
`module.bsl`. Узел **Обычная форма** открывает предпросмотр, а команда
**Открыть исходник** показывает текст PrettyData в редакторе. Для просмотра
HBK передаёт `oof` временный двухпоточный контейнер. Если отдельного модуля
нет, для предпросмотра используется пустой поток модуля.
В предпросмотре PrettyData кнопка **Открыть XML** открывает рядом с формой
вкладку только для чтения. В ней виден XML текущего предпросмотра, даже
при частичном разборе. Файлы в проекте не создаются.

Если `oof` может разобрать форму частично, HBK показывает доступные элементы
с предупреждением. Выгрузка редактируемого XML и сборка `Form.bin` доступны
для полных форм. Исходный PrettyData можно открыть при любом результате.

В предпросмотре `Form.bin` и PrettyData кнопка **Выгрузить XML для
редактирования…** создаёт новый каталог `<имя формы>.oof` с именованным XML,
модулем и доступными ресурсами. Из предпросмотра именованного XML можно
открыть его в редакторе и выполнить **Проверить и собрать Form.bin…**.
Сборка проверяет сохранённый пакет через `oof` и создаёт новый файл.
Если ранее форма открывалась только частично, заново откройте исходный
`form.prettydata` или `Form.bin` и выгрузите пакет в новую папку. Уже
выгруженный частичный XML не содержит пропущенных данных.

Предпросмотр использует светлую палитру образца 1С и выводит сохранённые в XML
цвета панелей, кнопок и таблиц, а также шрифты. Показывает вкладки, колонки
таблиц, явные кнопки командной панели, изображения из пакета и стандартные
картинки по идентификаторам 1С. В расширение включены
294 оригинальные картинки из библиотеки платформы 8.5.1.1343.
Обработчики BSL не запускаются.
Для неподдерживаемых контролов отображается рамка с названием.

В ветках расширения жёлтый пазл на значке отмечает заимствованный объект.
Собственные объекты сохраняют обычные значки своих типов. Статус можно
посмотреть в подсказке при наведении.

В доверенном Git-проекте HBK показывает рядом с объектом правило поддержки
из `Ext/ParentConfigurations.bin` в текущем коммите. Файл читается в память
через встроенный Git VS Code, а записи сопоставляются с UUID метаданных.
Закрытые объекты и реквизиты отмечены штатным значком замка 1С.
Если поставщики задают разные правила, дерево сообщает об этом. При отсутствии
записи или распознанного формата подпись о поддержке скрыта. Замок отражает
правило редактирования. Слияние Git выполняется независимо от этой индикации.
Совпадение содержимого с поставщиком проверяется отдельно.

### Сравнение и объединение управляемых форм

Выберите **Сравнить управляемую форму 1С** у `Form.xml` в дереве или редакторе.
В списке Git-конфликтов доступна команда **Сравнить XML метаданных 1С**.
В дереве изменений видны различия по реквизитам,
элементам, командам и свойствам. В инспекторе можно сравнить значения по
версиям, посмотреть ID узлов и просмотреть исходные фрагменты XML.

Для всей формы выберите один из четырёх режимов: объединить с приоритетом
основной или входящей версии, оставить основную целиком или взять входящую
целиком. При структурном объединении сохраняются независимые правки обеих
сторон. Приоритет помогает выбрать значение при конфликте свойства.
Неоднозначные ссылки и ошибки структуры требуют исправления. **Применить к
Form.xml** записывает проверенный результат. Отметка о разрешении конфликта
в Git делается отдельно. Для перехода в стандартный редактор используйте
кнопку **Merge Editor VS Code**.

ID реквизитов, команд, элементов и параметров проверяются по отдельным
группам. При коллизии HBK может перенумеровать новый входящий реквизит,
команду или элемент, если входящий XML не содержит возможной ссылки на
старый ID. Неоднозначные коллизии остаются конфликтами.

### Сравнение и объединение XML конфигурации и подсистем

Выберите **Сравнить XML метаданных 1С** для `Configuration.xml` или XML
подсистемы. Дерево показывает свойства, дочерние объекты и состав подсистемы.
HBK сопоставляет дочерние объекты по типу и имени, а состав подсистемы по
ссылке на объект. Кнопка **Merge Editor VS Code** открывает тот же конфликт
в стандартном редакторе.

Локальный драйвер Git также обрабатывает `Configuration.xml` и XML
подсистем, включая вложенные. Конфликт можно открыть в HBK командой
**Сравнить XML метаданных 1С**. После ручного применения результата
отметьте конфликт разрешённым в Git.

### Слияние XML справочников и документов

Откройте `Catalogs/<Имя>.xml` или `Documents/<Имя>.xml` из дерева конфигурации,
редактора или списка конфликтов Git и выберите **Сравнить XML метаданных 1С**.
HBK сопоставляет по UUID реквизиты, табличные части, их колонки и команды.
Независимые изменения объединяются, в том числе переименование и правка
свойства одного реквизита. Если внутри одной коллекции появляются дубли имён,
HBK блокирует применение объединённого результата. Регистр букв не учитывается.

Драйвер в режиме **Для этого клона** применяет те же правила при обычном
`git merge`. Конфликт можно открыть в HBK или в **Merge Editor VS Code**.
Драйвер проверяет один файл за вызов. Ссылки на переименованные формы и
макеты нужно сверять с итоговым деревом файлов.

### Слияние XML перечислений и регистров

Та же команда и локальный Git-драйвер работают с `Enums/<Имя>.xml`,
`InformationRegisters/<Имя>.xml` и `AccumulationRegisters/<Имя>.xml`.
HBK сопоставляет по UUID значения перечислений, измерения, ресурсы и
реквизиты. Дубли имён без учёта регистра букв и несовместимые перестановки
оставляют конфликт.

Для регистра сведений HBK блокирует результат, если правки обеих веток
вместе создают новую комбинацию измерений, периодичности и режима записи.
Для регистра накопления HBK требует проверки, если смена вида регистра
пересекается со структурными изменениями измерений или ресурсов.

### Слияние XML планов видов характеристик и планов обмена

HBK и локальный Git-драйвер обрабатывают
`ChartsOfCharacteristicTypes/<Имя>.xml` и `ExchangePlans/<Имя>.xml`.
Реквизиты, табличные части, их колонки и команды сопоставляются по UUID.
При слиянии плана видов характеристик новая комбинация типа значения и
справочника дополнительных значений из двух веток требует проверки.
Для плана обмена включение расширений конфигурации требует режима
распределённой информационной базы. Состав обмена по-прежнему
сравнивается отдельно в `ExchangePlans/<Имя>/Ext/Content.xml`.

### Слияние XML подписок на события и общих реквизитов

HBK и локальный Git-драйвер обрабатывают `EventSubscriptions/<Имя>.xml` и
`CommonAttributes/<Имя>.xml`. Источник, событие и обработчик подписки
связаны. Если ветки по-разному изменили эту связку, результат требует
разрешения. Повторяющиеся ссылки на источники также блокируют слияние.

Записи состава общего реквизита сопоставляются по ссылке на объект
метаданных. Независимые записи объединяются, повтор ссылки и разные правки
одной записи требуют проверки. Разные настройки разделения данных и
пересечение их правок с изменениями состава, типа или автоиспользования
также оставляют конфликт.

### Слияние XML регистров бухгалтерии и планов счетов

HBK и локальный Git-драйвер обрабатывают `AccountingRegisters/<Имя>.xml` и
`ChartsOfAccounts/<Имя>.xml`. Измерения, ресурсы, реквизиты, признаки учёта
и признаки учёта субконто сопоставляются по UUID. Два вида признаков могут
иметь одинаковое имя. Дубли внутри одного вида требуют разрешения.

В регистре HBK проверяет, что ссылка на признак имеет нужный вид и указывает
на связанный план счетов. Пересекающиеся правки типа, балансового признака и
привязки одного поля оставляют конфликт. Смена плана счетов, корреспонденции
или настроек субконто требует проверки, если она пересекается со структурными
изменениями другой ветки.

Git-драйвер получает один XML за вызов. Для проверки наличия признака по
указанной ссылке потребуется итоговый план счетов после слияния.

### Командный интерфейс и другие XML метаданных

В `CommandInterface.xml` и `MainSectionCommandInterface.xml` команда
**Сравнить XML метаданных 1С** показывает общую видимость и видимость по
ролям, размещение, порядок команд, групп и подсистем. Запись порядка
сопоставляется по команде и группе, поэтому одна команда может входить
в несколько групп. При расходящихся перестановках HBK требует проверки.
Кнопка **Merge Editor VS Code** открывает конфликт в стандартном редакторе.

Та же команда и локальная защита при `git merge` действуют для следующих файлов.

| Файл | Как HBK сопоставляет данные |
| --- | --- |
| `HomePageWorkArea.xml` | Формы по ссылке, с учётом колонок и порядка |
| `Predefined.xml` | Предопределённые элементы по ID, включая вложенные. Совпадающие имена требуют проверки |
| `ExchangePlans/*/Ext/Content.xml` | Объекты состава по полной ссылке |
| `AdditionalIndexes.xml` | Индексы по ID. Изменения одного индекса с двух сторон требуют проверки |
| `ScheduledJobs/*/Ext/Schedule.xml` | Расписание целиком. Изменения с двух сторон требуют проверки |

Структурное слияние рассчитано на перечисленные файлы иерархической
выгрузки. Для XML-описаний регистров расчёта,
табличных макетов, `ClientApplicationInterface.xml`,
`Flowchart.xml`, `Help.xml`, `Picture.xml` и `WSDefinition.xml` действуют
обычные правила Git. Они же действуют для `Form.bin` и линейной выгрузки.
`ConfigDumpInfo.xml` формируется Конфигуратором при выгрузке.

### Сравнение прав роли

Команда **Сравнить XML метаданных 1С** открывает `Roles/<Роль>/Ext/Rights.xml`.
HBK группирует изменения по объекту и операции. При неизменном значении
права независимые ограничения доступа по разным полям сливаются отдельно.
Разные условия для одного поля, пересекающиеся наборы полей и изменение
значения права одновременно с правкой его ограничения требуют проверки.
То же относится к сочетанию изменений общих настроек роли и прав другой
стороны. Результат можно проверить в **Merge Editor VS Code** или явно
взять одну версию целиком.

Локальный драйвер Git оставляет неоднозначные правки прав в состоянии
конфликта со всеми версиями.

### Схемы компоновки данных

Откройте `Templates/<Имя>/Ext/Template.xml` с корнем
`DataCompositionSchema` командой **Сравнить XML метаданных 1С**. HBK
сопоставляет параметры и варианты настроек по имени. Независимые правки
сохраняются. Если обе ветки по-разному изменили один запрос, изменение
видно в ветке его набора данных, а запись требует разрешения конфликта.

### Драйвер слияния Git

В доверенной выгрузке с `Configuration.xml` откройте команду
**HBK: Объединить ветку с правилами 1С**, выберите ветку и режим.

- **Только сейчас** включает драйвер на один вызов Git. Правила из
  `.gitattributes` и `info/attributes` сохраняют приоритет.
- **Для этого клона** регистрирует `onec-hbk-xml` в локальной конфигурации
  Git и привязывает его к поддерживаемым файлам через `info/attributes`.
  Последующие вызовы `git merge` используют драйвер и при закрытом окне
  VS Code. Ему нужны установленные VS Code и HBK.
- **Отмена** закрывает диалог до запуска слияния и сохраняет текущие настройки клона.

Git вызывает драйвер для файлов, которые требуют слияния содержимого.
Драйвер записывает однозначный результат. При конфликте или ошибке структуры
Git сохраняет версии для редакторов слияния HBK и VS Code. Односторонние
правки и слияние в режиме fast-forward могут применяться без вызова драйвера.

Из палитры команд VS Code выберите **1C HBK BSL: Включить драйвер слияния XML 1С**
или **1C HBK BSL: Отключить драйвер слияния XML 1С**. Настройка выбранного
клона применяется сразу.

Чтобы отключить постоянный режим через терминал, выполните:

```sh
git config --local onec-hbk.xmlMergeDriver false
```

Затем запустите **Обновить дерево конфигураций** или заново откройте
доверенную выгрузку. HBK удалит свои локальные правила и регистрацию
драйвера. Другие правила Git сохранятся. Для повторного включения используйте
команду включения или выберите **Для этого клона** при следующем слиянии.

Для ручной очистки при закрытом VS Code узнайте путь командой
`git rev-parse --git-path info/attributes`. Удалите блоки между парными
комментариями `# 1C HBK BSL merge driver …` и `# 1C HBK BSL merge driver … end`.
Если есть правила старой версии под `# 1C HBK BSL metadata merging`, удалите
сгенерированные строки `-merge` в этом блоке. Затем удалите локальные
ключи `merge.onec-hbk-xml.driver` и `merge.onec-hbk-xml.recursive`
командой `git config --local --unset-all <ключ>`. Флаг `false` сохранит
выбор при следующем открытии выгрузки.

## Рекомендуемые настройки

```json
{
  "[bsl]": {
    "editor.defaultFormatter": "mussolene.1c-hbk-bsl",
    "editor.formatOnSave": true,
    "editor.formatOnType": true,
    "editor.tabSize": 4,
    "editor.insertSpaces": false
  }
}
```

## Настройки расширения

| Ключ | Назначение |
|---|---|
| `onecHbkBsl.serverPath` | Явный путь к `onec-hbk-bsl`; обычно оставьте значение по умолчанию |
| `onecHbkBsl.indexDbPath` | Пользовательский путь к SQLite-индексу |
| `onecHbkBsl.indexMode` | `project`, `off`, `symbols` или `full` |
| `onecHbkBsl.indexMaxBytes` | Максимальный размер индекса; `-1` читает конфигурацию проекта |
| `onecHbkBsl.logLevel` | `debug`, `info`, `warning` или `error` |
| `onecHbkBsl.diagnostics.enabled` | Включает диагностики при наборе |
| `onecHbkBsl.diagnostics.select` | Оставляет только перечисленные правила |
| `onecHbkBsl.diagnostics.ignore` | Исключает перечисленные правила |
| `onecHbkBsl.useDocker` | Запускает LSP в уже работающем Docker-контейнере |
| `onecHbkBsl.dockerContainer` | Имя Docker-контейнера |

Коды правил и совместимые псевдонимы перечислены в
[каталоге диагностик](diagnostic-rules.md). Храните общие настройки анализа
и индекса в [`onec-hbk-bsl.toml`](public-surface.md).
Оставьте `indexMode = project`, `indexMaxBytes = -1` и пустые списки
`diagnostics.select` и `diagnostics.ignore`. При этих значениях расширение
сохраняет настройки проекта и унаследованное окружение. Явные значения в
настройках расширения передаются серверу через `BSL_*` и имеют приоритет над TOML.

Отступы при форматировании в VS Code задаёт редактор через `editor.tabSize`
и `editor.insertSpaces`. Для одинакового форматирования в CLI и редакторе
согласуйте эти значения с `indent-size` и `insert-spaces` в TOML.
При форматировании всего документа HBK оставляет один перевод строки в
конце файла с кодом или комментариями, сохраняя стиль LF или CRLF.
Форматирование выделения и режим `editor.formatOnSaveMode: "modifications"`
сохраняют наличие или отсутствие перевода строки в конце файла.

Чтобы ограничить форматирование BSL по файлам и папкам, задайте
[`format-include` и `format-exclude`](public-surface.md) в `onec-hbk-bsl.toml`.
Они действуют при сохранении, форматировании документа и выделения и на
отступ по Enter, который вычисляет HBK.

Сообщение в панели Problems содержит конкретную причину срабатывания, например
имя устаревшего метода и рекомендуемую замену. Повторения с одинаковыми кодом и
причиной объединяются в одно сообщение с дополнительными расположениями.
Разные причины одного правила показываются отдельно.

После изменения пути к серверу или настроек диагностик выполните
`Developer: Reload Window`.

## Команды

Палитра команд содержит:

- `1C HBK BSL: Reindex Workspace`;
- `1C HBK BSL: Reindex Current File`;
- `1C HBK BSL: Show Index Status`;
- `1C HBK BSL: Show Server Log`.

## Как выбирается сервер

Расширение проверяет источники в следующем порядке:

1. явный `onecHbkBsl.serverPath`;
2. бинарник, включённый в VSIX;
3. `onec-hbk-bsl` из `PATH`;
4. ранее загруженный бинарник в storage расширения;
5. подходящий бинарник из GitHub Release.

В обычной установке используется включённый в VSIX бинарник.

## Устранение проблем

- Откройте `1C HBK BSL: Show Server Log`.
- Проверьте, что workspace содержит `.bsl` или `.os`.
- Проверьте `onec-hbk-bsl.toml`, `diagnostics.select` и `diagnostics.ignore`.
- После крупных изменений выполните `1C HBK BSL: Reindex Workspace`.
- Для собственного сервера укажите полный путь в `onecHbkBsl.serverPath`.

</div>

<div class="doc-lang doc-lang-en" markdown="1">

The `mussolene.1c-hbk-bsl` extension adds complete BSL support to VS Code and
Cursor. Platform-specific VSIX packages already include the server, so a
separate Python or Toolkit installation is normally unnecessary.

[Install from VS Marketplace](https://marketplace.visualstudio.com/items?itemName=mussolene.1c-hbk-bsl){ .md-button .md-button--primary }
[Download a VSIX](https://github.com/mussolene/1c_hbk_bsl/releases){ .md-button }

## Requirements and first run

1. Use VS Code or Cursor with VS Code API 1.91+.
2. Install the extension.
3. Open a folder containing `.bsl` or `.os` files or a Designer export.
4. The server starts when you work with code. Findings appear in Problems.

Separate builds are published for macOS Apple Silicon, macOS Intel, Linux x64,
and Windows x64.

## Features

| Area | Features |
|---|---|
| Code | syntax highlighting and semantic tokens |
| Diagnostics | 180 rules, Problems, and quick fixes |
| Formatting | document, range, and on-type indentation |
| Navigation | definition, references, workspace symbols, and call hierarchy |
| Assistance | hover, completion, signature help, and inlay hints |
| Refactoring | rename and code actions |

## Navigation and types

F12 and the call hierarchy resolve qualified calls within the relevant
module and configuration. Hover over a variable or function to see its
inferred type. Member completion follows metadata references.

After indexing, HBK matches arguments to parameters by position.
Only calls to the target method count toward the limit of 12. If the
limit is exceeded or argument types disagree, HBK may omit the type.

## Configuration and extension tree

Open a hierarchical Designer export to see **Конфигурации 1С** in Explorer.
Each configuration or extension appears as a separate root. Paths are shown
when there are several exports. Objects follow the order in
`Configuration.xml`, and branches depend on the object type. Open metadata
XML, forms, object modules, manager modules, and form modules from the tree.
For ordinary forms, **Открыть модуль формы** opens an existing `Ext/module.bsl`
directly. For a `Form.bin` export, it opens the embedded BSL and writes it back
to the container on save. Saving is rejected if the container changed since
opening. The tree is available before the BSL server starts.

The **Обычная форма** node opens a read-only preview of `Form.bin` at its
saved size. If `oof` is missing, HBK offers to download a verified build on
first use. The pinned release is `oof 1.0.0-rc.7` for Windows x64, Linux x64,
and macOS 26 or later (Intel and Apple Silicon). HBK caches each version
separately and offers to download the new one if only an older version is cached.
To use your own build, set the absolute path in
`onecHbkBsl.ordinaryFormsOofPath` or put `oof` on PATH. Previewing a binary
requires a trusted workspace.
For a named `Form.xml` produced by `oof dump`, use
**Предпросмотр обычной формы 1С** from the file's context menu.

HBK recognizes `form.prettydata` next to `module.bsl`. The ordinary form
node opens the preview. Use **Открыть исходник** to open the PrettyData text
in the editor. The preview uses a temporary two-stream container and an
empty module stream when the separate module is absent.
In the PrettyData preview, **Открыть XML** opens the current XML snapshot
in a read-only tab beside the form, even for partially decoded forms. This
does not create files in the project.

If `oof` can decode only part of the form, HBK shows the available controls
with a warning. Editable XML export and `Form.bin` build require a complete
form. The PrettyData source remains available in the editor.

Use **Выгрузить XML для редактирования…** in a binary or PrettyData preview
to create a new `<form name>.oof` directory with named XML, its module, and
available resources. From the named XML preview, open the XML in the editor
or use **Проверить и собрать Form.bin…** to validate the saved package with
`oof` and create a new binary file. If an earlier preview was incomplete,
reopen the original `form.prettydata` or `Form.bin` and export to a new folder.
An existing partial XML file lacks the omitted data.

The preview uses a reference 1C light palette and applies panel, button and
table colors and fonts from XML. It displays tabs, table columns, explicit
command bar buttons, package images, and standard pictures by their 1C
identifiers. The extension includes 294
original pictures from the 1C:Enterprise 8.5.1.1343 picture library. Unsupported
controls are shown as labeled placeholders.

A yellow puzzle badge marks adopted objects in extension branches. Native
objects keep their usual type icons. Hover over an object to see its status.

In a trusted Git workspace, HBK shows each object's support rule from the
current commit's `Ext/ParentConfigurations.bin` next to its name. It reads
the file into memory through VS Code's built-in Git extension and matches
rules by metadata UUID. Conflicting supplier rules have a distinct status.
Locked objects and attributes show the original 1C padlock icon.
Missing or unrecognized support data leaves the label hidden. The lock
shows the editing rule. Git merges proceed independently of the indicator.
Vendor content comparison is separate.

### Comparing and merging managed forms

Use **Сравнить управляемую форму 1С** on `Form.xml` from the tree or editor.
Use **Сравнить XML метаданных 1С** from the Git conflicts list.
The changes tree groups differences by attribute,
control, command, and property. The inspector shows values, node IDs,
and XML fragments.

Choose one mode for the whole form: merge with priority for either side
or take either side in full. A structural merge keeps independent changes
from both sides and uses the selected priority for eligible property conflicts.
Ambiguous references and structural errors require correction.
**Применить к Form.xml** writes the validated result. Mark the conflict
resolved separately in Git. **Merge Editor VS Code** opens the standard
merge editor.

HBK checks attribute, command, control, and parameter IDs in separate
scopes. It can assign a free ID to a new incoming attribute, command, or
control if the incoming XML has no potential reference to its original ID.
Ambiguous ID collisions remain conflicts.

### Comparing and merging configuration and subsystem XML

Use **Сравнить XML метаданных 1С** for `Configuration.xml` or subsystem XML.
HBK matches child entries by type and name and subsystem membership by
metadata reference. **Merge Editor VS Code** opens the same Git conflict
in the standard editor.

The local driver covers configuration and subsystem XML. Open unresolved
files from Git's conflicts list with the HBK command. Mark a conflict
resolved in Git after applying its resolution manually.

### Merging catalog and document XML

Use **Сравнить XML метаданных 1С** for `Catalogs/<Name>.xml` or
`Documents/<Name>.xml` from the configuration tree, editor, or Git conflicts
list. HBK matches attributes, tabular sections, their columns, and commands by
UUID. Independent changes can merge even when one side renames the item.
Duplicate names in the same collection block the merged result. Name checks
are case-insensitive.

With the driver enabled for the clone, ordinary `git merge` follows the same
rules. Open remaining conflicts in HBK or **Merge Editor VS Code**. The driver
checks each file on its own. Check references to renamed forms and templates
against the resulting file tree.

### Merging enumeration and register XML

The same command and local driver support `Enums/<Name>.xml`,
`InformationRegisters/<Name>.xml`, and `AccumulationRegisters/<Name>.xml`.
HBK matches enumeration values, dimensions, resources, and attributes by
UUID. Case-insensitive duplicate names and incompatible reordering remain
conflicts.

For information registers, HBK blocks combined changes that create a new
combination of dimensions, periodicity, and write mode. For accumulation
registers, changing the register type in parallel with structural changes
to dimensions or resources requires review.

### Merging characteristic type charts and exchange plans

HBK and its local driver support `ChartsOfCharacteristicTypes/<Name>.xml`
and `ExchangePlans/<Name>.xml`. Attributes, tabular sections, their columns,
and commands match by UUID. Combining a changed characteristic value type
with a changed additional-values catalog requires review. Including
configuration extensions requires a distributed infobase. Exchange plan
membership is compared separately in `ExchangePlans/<Name>/Ext/Content.xml`.

### Merging event subscriptions and common attributes

HBK and the local Git driver handle `EventSubscriptions/<Name>.xml` and
`CommonAttributes/<Name>.xml`. An event subscription's source, event, and
handler are linked. Divergent changes to the combination or duplicate
sources require resolution.

Common attribute membership matches entries by metadata reference.
Independent entries merge, while duplicate references and competing edits
to one entry require review. Divergent data separation settings or changes
that intersect with membership, type, or automatic use also require review.

### Merging accounting registers and charts of accounts

HBK and its local driver handle `AccountingRegisters/<Name>.xml` and
`ChartsOfAccounts/<Name>.xml`. Dimensions, resources, attributes, and both
kinds of accounting flags match by UUID. Each flag kind has its own name scope.

The register's flag references must identify the linked chart and the
expected kind of flag. Changes in both branches that combine a field type,
balance setting, and flag binding in a new way require review. The same
applies when linked register or extra-dimension settings intersect with
structural edits. To verify that a named flag exists, compare the resulting
register and chart together. The Git driver receives one XML file per call.

### Command interface and other metadata XML

For `CommandInterface.xml` and `MainSectionCommandInterface.xml`, HBK shows
global and per-role visibility, placement, and the order of commands,
groups, and subsystems. Order entries are matched by command and group.
Competing reorderings require review. Use **Merge Editor VS Code** to open
the same conflict in the standard editor.

The HBK command and local merge protection also cover
`HomePageWorkArea.xml`, `Predefined.xml`, exchange plan `Ext/Content.xml`,
`AdditionalIndexes.xml`, and scheduled job `Ext/Schedule.xml`.

Structural merging is limited to the supported files in hierarchical
exports. Regular Git rules apply to unsupported metadata descriptors such as
calculation registers, spreadsheet templates,
`ClientApplicationInterface.xml`, `Flowchart.xml`,
`Help.xml`, `Picture.xml`, `WSDefinition.xml`, `Form.bin`, and linear exports.
Designer generates `ConfigDumpInfo.xml` during export.

### Comparing role rights

Use **Сравнить XML метаданных 1С** on `Roles/<Role>/Ext/Rights.xml`. HBK groups
changes by object and permission. Independent restrictions on different
fields merge when the permission value stays the same. Conflicting conditions,
overlapping field sets, or a permission value change combined with restriction
edits require review. The same applies to global role settings changed in
parallel with permissions. Use **Merge Editor VS Code** or explicitly take
one complete version.

The local driver leaves ambiguous permission changes as Git conflicts.

### Data composition schemas and the Git driver

For `Template.xml` with a `DataCompositionSchema` root, HBK matches
parameters and settings variants by name. Divergent edits to the same
query require review under its data set.

In a trusted Designer export, use **HBK: Объединить ветку с правилами 1С**
to choose a branch and enable the driver once or for the local clone.
**Отмена** closes the dialog before the merge starts.
The per-clone mode also applies to ordinary terminal `git merge` with
VS Code closed while VS Code and HBK remain installed. Git calls the driver
for files that require a content merge. One-sided changes and fast-forward
merges may bypass it. To disable the driver,
use **1C HBK BSL: Отключить драйвер слияния XML 1С** in the Command Palette,
or run `git config --local onec-hbk.xmlMergeDriver false` and refresh the
configuration tree. Use **1C HBK BSL: Включить драйвер слияния XML 1С** to
enable it again. HBK preserves your other Git settings.

## Recommended settings

```json
{
  "[bsl]": {
    "editor.defaultFormatter": "mussolene.1c-hbk-bsl",
    "editor.formatOnSave": true,
    "editor.formatOnType": true,
    "editor.tabSize": 4,
    "editor.insertSpaces": false
  }
}
```

## Extension settings

| Key | Purpose |
|---|---|
| `onecHbkBsl.serverPath` | Explicit `onec-hbk-bsl` path; normally keep the default |
| `onecHbkBsl.indexDbPath` | Custom SQLite index path |
| `onecHbkBsl.indexMode` | `project`, `off`, `symbols`, or `full` |
| `onecHbkBsl.indexMaxBytes` | Index size limit; `-1` reads project configuration |
| `onecHbkBsl.logLevel` | `debug`, `info`, `warning`, or `error` |
| `onecHbkBsl.diagnostics.enabled` | Enables diagnostics while editing |
| `onecHbkBsl.diagnostics.select` | Runs only the listed rules |
| `onecHbkBsl.diagnostics.ignore` | Excludes the listed rules |
| `onecHbkBsl.useDocker` | Starts LSP in an existing Docker container |
| `onecHbkBsl.dockerContainer` | Docker container name |

Rule codes and compatible aliases are listed in the
[diagnostic catalog](diagnostic-rules.md). Keep shared analysis and index
settings in [`onec-hbk-bsl.toml`](public-surface.md).
Leave `indexMode` at `project`, `indexMaxBytes` at `-1`, and the
`diagnostics.select` and `diagnostics.ignore` lists empty to use the project
and inherited environment settings. Explicit extension overrides reach the
server through `BSL_*` variables, which take precedence over TOML.

VS Code supplies `editor.tabSize` and `editor.insertSpaces` when formatting.
Match them with TOML's `indent-size` and `insert-spaces` for consistent
formatting across the CLI and editor.
Formatting the entire document leaves one final line ending in the existing
LF or CRLF style when the file contains code or comments. Formatting a selection
or using `editor.formatOnSaveMode: "modifications"` preserves whether the file
already has a final line ending.

Use [`format-include` and `format-exclude`](public-surface.md) in
`onec-hbk-bsl.toml` to limit BSL formatting by file or folder. These settings
apply on save, to document and selection formatting, and to indentation that
HBK computes when you press Enter.

After changing the server path or diagnostic settings, run
`Developer: Reload Window`.

## Commands

The Command Palette provides:

- `1C HBK BSL: Reindex Workspace`;
- `1C HBK BSL: Reindex Current File`;
- `1C HBK BSL: Show Index Status`;
- `1C HBK BSL: Show Server Log`.

## Server resolution

The extension checks these sources in order:

1. explicit `onecHbkBsl.serverPath`;
2. the binary bundled in the VSIX;
3. `onec-hbk-bsl` from `PATH`;
4. a previously downloaded binary in extension storage;
5. a matching binary from a GitHub Release.

A normal installation uses the binary bundled in the VSIX.

## Troubleshooting

- Open `1C HBK BSL: Show Server Log`.
- Confirm that the workspace contains `.bsl` or `.os` files.
- Check `onec-hbk-bsl.toml`, `diagnostics.select`, and `diagnostics.ignore`.
- Run `1C HBK BSL: Reindex Workspace` after large project changes.
- Set an absolute `onecHbkBsl.serverPath` when using a custom server.

</div>
