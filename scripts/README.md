# `scripts/`

## Версия (автоматизация по git-тегу)

**Источник правды — аннотированный тег** вида `vMAJOR.MINOR.PATCH` (например `v0.7.2`).

- **Python-пакеты:** версия берётся через **setuptools-scm** при сборке и попадает в wheel/sdist и в `importlib.metadata` после `pip install`. Release workflow публикует slim-пакет `onec-hbk-bsl-core` и полный backwards-compatible метапакет `onec-hbk-bsl`. Метапакет собирается только через **`scripts/build_python_dist.sh`**, который временно пинит зависимости `onec-hbk-bsl-core[mcp]` / `onec-hbk-bsl-core[all]` к той же release-версии и проверяет `Requires-Dist` в wheel metadata.
- **Committed metadata:** в `src/onec_hbk_bsl/_version.py`, `vscode-extension/package.json` и корне `vscode-extension/package-lock.json` хранится placeholder `0.0.0`. Это не релизная версия и ее не нужно менять руками.
- **Расширение VS Code:** `vsce` требует literal `version` в **`vscode-extension/package.json`**; release workflow перед VSIX-сборкой генерирует build-time metadata скриптом **`scripts/sync_version.py`** из `GITHUB_REF_NAME`. Эти изменения живут только в рабочей директории CI и не коммитятся.
- **Локальная сборка VSIX:** цель **`make vsix`** вызывает **`sync-version`** перед сборкой, затем собирает бинарник, копирует его в `vscode-extension/bin/`, запускает webpack и `vsce package`.
- Если собираете VSIX **не** через Makefile, сначала выполните **`make sync-version`** и **`make sync-extension-bin`** (или **`make extension-bin`**), чтобы manifests и вложенный бинарник соответствовали собираемой версии. После локальной упаковки не коммитьте generated version metadata.

Типичный релиз:

1. Закоммитить изменения на `main`.
2. `./scripts/release.sh X.Y.Z "release: vX.Y.Z"`. Не создавайте release tag вручную без локального release script: он вызывает `scripts/verify_release.py`, проверяет coverage/contracts/npm policy и запускает тот же Python distribution builder, что и CI.
3. GitHub Actions **Release preflight** из frozen `uv.lock`/`package-lock.json`
   сначала строит полный набор wheel/sdist, standalone binaries и VSIX, выполняет
   их contracts и только затем открывает publish jobs для PyPI, GitHub Release и
   VS Marketplace. Проверенный набор публикуется вместе с `SHA256SUMS`.

Для PyPI в настройках проекта PyPI должен быть добавлен Trusted Publisher:
репозиторий `mussolene/1c_hbk_bsl`, workflow `.github/workflows/release.yml`,
environment `pypi`. API-токен в GitHub secrets для этого пути не нужен.

Локально без тега на коммите после последнего тега setuptools-scm может выдать версию вида `X.Y.Z.devN+gHASH` — это нормально для Python-разработки. В публикуемые release artifacts такая строка не записывается: `scripts/sync_version.py` генерирует metadata по стабильному release tag.

## Dev-only корпус

Для большого внешнего корпуса, который не должен попадать в `tests/fixtures`, используйте **`dev_corpus_bench.py`**.

Примеры:

```bash
./.venv/bin/python scripts/dev_corpus_bench.py /path/to/1c/config --limit=200
./.venv/bin/python scripts/dev_corpus_bench.py /path/to/1c/config --sample=500
```

Скрипт считает:
- суммарное время диагностик
- суммарное время форматирования
- сколько файлов меняет форматтер
- throughput по файлам, строкам и мегабайтам

Это именно исследовательский / development-only прогон, не тестовый fixture pipeline.

## Замеры LSP

`lsp_soak_profile.py` сохраняет прежний режим прямого вызова обработчиков для
длительных прогонов и предоставляет отдельный режим настоящего stdio транспорта:

```bash
./.venv/bin/python scripts/lsp_soak_profile.py --transport --transport-runs 10 --output-dir .tmp/transport
./.venv/bin/python scripts/lsp_soak_profile.py --transport --transport-padding-bytes 1000000 --output-dir .tmp/transport-async
```

Transport использует временный синтетический документ, BSL001 и индекс off.
Измеряются initialize, hover, completion и серия правок до окончательной
диагностики. Для большого документа требуется запрос refresh и маркер последней
версии; первоначальный пустой отчет не считается завершением. Есть ограничение
времени и завершение дочернего процесса. Отчет содержит samples, p50/p95 и
статусы, без исходников, URI и абсолютного пути рабочей области. Cancellation
считается подтвержденным только при ответе RequestCancelled, иначе UNKNOWN.
Режим рассчитан на POSIX, как и исходный инструмент с модулем resource.

Это не измерение отрисовки VS Code или всего набора правил. Прямой режим и
dev_corpus_bench выводят частные пути, поэтому сырые отчеты хранить локально.
Приоритеты развития и границы измерений: [карта продукта](../docs/product-roadmap.md).

## Матрица диагностических правил

**`diagnostic_rule_matrix.py`** строит development-only карту правил по текущей
топологии исполнения:

```bash
./.venv/bin/python scripts/diagnostic_rule_matrix.py --format summary
./.venv/bin/python scripts/diagnostic_rule_matrix.py --format csv > /tmp/rules.csv
```

Матрица связывает `BSL###` с `registry phase`, фактической группой в
`diagnostic_runtime.runner`, используемыми `DocumentSnapshot`-фактами,
режимом исполнения и рекомендуемой пачкой доработки. Ее нужно использовать
перед изменением семейства правил, чтобы планировать работу по shared runtime
facts, а не по красивым, но неисполнительным фазам.

`registry phase` (`line`, `cst`, `proc`, `region`, `index`, `hybrid`, `module`,
`other`) — классификация для метрик и бенчмарков. Она строится из явных
переопределений и метаданных правил и попадает в
`DiagnosticEngine.last_metrics["rule_invoke"]`, но не управляет исполнением.
Источник фактического плана — `analysis/diagnostic/diagnostic_runtime/runner.py`.

## BSLLS parity для диагностик

**`compare_diag_bslls.py`** сравнивает выбранные правила onec-hbk-bsl и BSLLS:

```bash
BSLLS_JAR=/path/to/bsl-language-server-*-exec.jar \
  ./.venv/bin/python scripts/compare_diag_bslls.py \
  --workspace /path/to/workspace \
  --preserve-source-root \
  --select BSL216,CommentedCode \
  /path/to/workspace/src
```

Правило для audit-итераций: всегда задавайте `--select`. Скрипт запускает наш
CLI как `onec-hbk-bsl check --no-config --format json --select ...`,
генерирует для BSLLS конфигурацию `diagnostics.mode=ONLY` с совместимыми
именами правил, запускает BSLLS `analyze`, нормализует BSLLS diagnostics
обратно в `BSL###`, затем сравнивает выбранные правила по
`file,line,column,end,code`.

Для path-sensitive правил, завязанных на EDT layout/metadata, используйте
`--preserve-source-root`, чтобы BSLLS анализировал исходный workspace, а не
временную копию `.bsl` файлов. Для небольших синтетических наборов можно
оставить режим временной копии: входные файлы копируются с сохранением
относительного пути от `--workspace`.

Скрипт ищет jar в `--jar`, `BSLLS_JAR`, `.nosync/bsl-language-server/**`,
затем в локальном пользовательском cache.

Тесты диагностик и форматирования читают фикстуры из одной копии исходников
BSLLS. Задайте путь к корню репозитория через `BSLLS_SOURCE_ROOT`. По умолчанию
используется `.tmp/external-fixtures/bsl-language-server`.
Релизный CI использует исходники из коммита `b14ef86843e8af6e2607c34941be827e0ce9ff19`
(`v1.1.0-rc.10`). Известные расхождения показаны как `XFAIL` только при
совпадении с результатом, зафиксированным в тесте. Если явно заданный checkout
не содержит нужной фикстуры, тест завершается ошибкой.

```bash
BSLLS_SOURCE_ROOT=/path/to/bsl-language-server \
  ./.venv/bin/python -m pytest -q -rx --no-cov -m external_bslls
```
