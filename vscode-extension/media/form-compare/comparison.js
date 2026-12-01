"use strict";

(() => {
  const host = document.getElementById("comparison");
  const data = document.querySelector('meta[name="form-versions"]').content;
  const view = JSON.parse(new TextDecoder().decode(Uint8Array.from(atob(data), (byte) => byte.charCodeAt(0))));
  const api = acquireVsCodeApi();
  let active = view.changes.find((change) => change.origin === "conflict")?.id ?? view.changes[0]?.id;
  let selectedFilter = "all";
  let pendingMode;
  let writing = false;
  const sides = view.conflict ? ["Основная", "Входящая"] : ["HEAD", "Рабочая"];
  const originLabels = { left: sides[0], right: sides[1], both: "Обе стороны",
    conflict: "Запись заблокирована" };
  const resolvedOrigin = (change) => change.origin === "conflict"
    ? view.wholeSide ?? change.resolution ?? "conflict" : change.origin;
  const externalSections = {
    CommandInterface: ["Свойства", "Видимость команд", "Размещение команд", "Порядок команд", "Порядок групп", "Порядок подсистем"],
    HomePageWorkArea: ["Макет начальной страницы", "Левая колонка", "Правая колонка"],
    PredefinedData: ["Элементы"], ExchangePlanContent: ["Состав"],
    AdditionalIndexes: ["Индексы"], JobSchedule: ["Расписание"],
    DataCompositionSchema: ["Свойства", "Параметры", "Варианты настроек", "Наборы данных"],
  };
  const sections = view.isForm ? ["Свойства формы", "Реквизиты", "Элементы", "Команды", "События", "Параметры"]
    : view.kind === "Rights" ? ["Общие настройки", "Объекты", "Шаблоны ограничений"]
    : externalSections[view.kind] ?? ["Свойства", "Дочерние объекты", "Внутренние идентификаторы"];

  function element(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function button(label, action, className) {
    const node = element("button", className, label);
    node.type = "button";
    node.addEventListener("click", action);
    return node;
  }

  const header = element("header", "review-header");
  const subject = view.isForm ? "формы" : view.kind === "Rights" ? "прав роли"
    : view.kind === "CommandInterface" ? "командного интерфейса"
    : view.kind === "DataCompositionSchema" ? "схемы компоновки данных"
    : ({ Catalog: "справочника", Document: "документа", Enum: "перечисления",
      InformationRegister: "регистра сведений", AccumulationRegister: "регистра накопления",
      ChartOfCharacteristicTypes: "плана видов характеристик", ExchangePlan: "плана обмена",
      EventSubscription: "подписки на событие", CommonAttribute: "общего реквизита",
      AccountingRegister: "регистра бухгалтерии", ChartOfAccounts: "плана счетов" })[view.kind] ?? "метаданных";
  header.append(element("h1", "", view.conflict ? `Объединение ${subject}` : `Изменения ${subject}`));
  const status = element("p", "status");
  status.setAttribute("role", "status");
  const apply = view.conflict ? button(`Применить к ${view.filename}`, () => {
    writing = true;
    renderStatus();
    api.postMessage({ type: "apply", mode: view.mode });
  }, "primary") : null;
  header.append(status);
  const modeSelect = view.conflict ? element("select", "merge-mode") : null;
  if (modeSelect) {
    modeSelect.setAttribute("aria-label", "Режим объединения файла");
    for (const [value, label] of Object.entries(view.mergeModes)) {
      const option = element("option", "", label);
      option.value = value;
      modeSelect.append(option);
    }
    modeSelect.value = view.mode;
    modeSelect.addEventListener("change", () => {
      pendingMode = modeSelect.value;
      renderStatus();
      api.postMessage({ type: "change-mode", mode: pendingMode });
    });
    const actions = element("div", "merge-actions");
    actions.append(modeSelect, button("Merge Editor VS Code", () => api.postMessage({ type: "open-merge-editor" }), "secondary"), apply);
    header.append(actions);
  }

  const layout = element("div", "review-layout");
  const navigation = element("aside", "changes-panel");
  navigation.setAttribute("aria-label", `Дерево изменений ${subject}`);
  const controls = element("div", "changes-controls");
  const search = element("input", "search");
  search.type = "search";
  search.placeholder = "Найти изменение";
  search.setAttribute("aria-label", "Найти изменение");
  search.addEventListener("input", renderTree);
  controls.append(search);
  const filters = new Map();
  if (view.conflict) {
    const filterBar = element("div", "change-filters");
    filterBar.setAttribute("aria-label", "Фильтр по стороне");
    for (const [id, label] of [["all", "Все"], ["conflict", "Расхождения"], ["left", sides[0]], ["right", sides[1]]]) {
      const filter = button(label, () => {
        selectedFilter = id;
        renderTree();
      });
      filters.set(id, { filter, label });
      filterBar.append(filter);
    }
    controls.append(filterBar);
  }
  const tree = element("div", "changes-tree");
  tree.addEventListener("keydown", (event) => {
    if (event.key !== "ArrowUp" && event.key !== "ArrowDown") return;
    const rows = [...tree.querySelectorAll("summary, .change-row")].filter((row) => row.getClientRects().length);
    const from = rows.indexOf(event.target);
    const to = from + (event.key === "ArrowDown" ? 1 : -1);
    if (from >= 0 && rows[to]) {
      event.preventDefault();
      rows[to].focus();
    }
  });
  navigation.append(controls, tree);

  const detail = element("section", "detail-panel");
  detail.setAttribute("aria-label", "Свойства изменения");
  const inspector = element("section", "inspector");
  detail.append(inspector);
  layout.append(navigation, detail);
  host.append(header, layout);

  function visiblePath(change) {
    const descriptor = ["Configuration", "Subsystem", "Catalog", "Document", "Enum",
      "InformationRegister", "AccumulationRegister", "ChartOfCharacteristicTypes", "ExchangePlan",
      "EventSubscription", "CommonAttribute", "AccountingRegister", "ChartOfAccounts"].includes(view.kind);
    const path = change.path.slice(descriptor ? 2 : 1);
    if (!path.length) return [sections[0]];
    if (!sections.includes(path[0])) {
      path.unshift(sections[0]);
    }
    return path;
  }

  function renderBranch(branch, parent, path, openStates, autoExpand) {
    const children = path.length ? branch.children : sections.filter((title) => branch.children.has(title))
      .map((title) => [title, branch.children.get(title)]);
    for (const [title, child] of children) {
      const childPath = [...path, title];
      const group = JSON.stringify(childPath);
      if (child.children.size || !path.length) {
        const section = element("details", "change-group");
        section.dataset.group = group;
        section.open = autoExpand || (openStates.get(group) ?? (!path.length || child.selected));
        const heading = element("summary", "group-heading");
        heading.append(element("span", "", title), element("span", "count", String(child.count)));
        const origin = child.origins.has("conflict") ? "conflict" : child.origins.size === 1 ? [...child.origins][0] : null;
        if (origin) {
          const badge = element("span", "group-origin origin", originLabels[origin]);
          badge.dataset.origin = origin;
          heading.append(badge);
        }
        const content = element("div", "group-children");
        section.append(heading, content);
        renderBranch(child, content, childPath, openStates, autoExpand);
        parent.append(section);
      } else {
        renderBranch(child, parent, childPath, openStates, autoExpand);
      }
    }
    for (const change of branch.changes) {
      const row = button("", () => {
        active = change.id;
        for (const other of tree.querySelectorAll(".change-row")) {
          other.setAttribute("aria-pressed", String(other === row));
        }
        renderDetail();
      }, "change-row");
      row.setAttribute("aria-pressed", String(change.id === active));
      row.title = change.path.join(" / ");
      const symbol = change.kind === "add" ? "+" : change.kind === "remove" ? "−" : "∼";
      const icon = element("span", "change-icon", symbol);
      icon.setAttribute("aria-label", change.kind === "add" ? "Добавлено" : change.kind === "remove" ? "Удалено" : "Изменено");
      row.dataset.kind = change.kind;
      const origin = resolvedOrigin(change);
      const badge = element("span", "origin", change.origin === "conflict" && origin !== "conflict" && !view.wholeSide
        ? (origin === "left" ? "Приоритет основной" : "Приоритет входящей") : originLabels[origin]);
      badge.dataset.origin = origin;
      row.append(icon, element("span", "change-path", path.at(-1)), badge);
      parent.append(row);
    }
  }

  function renderTree() {
    const query = search.value.trim().toLocaleLowerCase("ru");
    const openStates = new Map([...tree.querySelectorAll("details")].map((group) => [group.dataset.group, group.open]));
    const includes = (change, filter) => {
      if (filter === "all") return true;
      if (filter === "conflict") return change.origin === "conflict";
      return change.origin === filter || change.origin === "both" || resolvedOrigin(change) === filter;
    };
    for (const [id, { filter, label }] of filters) {
      filter.setAttribute("aria-pressed", String(id === selectedFilter));
      filter.textContent = label + " " + view.changes.filter((change) => includes(change, id)).length;
    }
    const visible = view.changes.filter((change) => {
      if (!includes(change, selectedFilter)) return false;
      if (!query) return true;
      const subject = change.subject;
      const keys = [...visiblePath(change), subject?.kind, ...(subject?.ids ?? []),
        ...(change.properties?.flatMap(({ path }) => path) ?? [])];
      return keys.join(" ").toLocaleLowerCase("ru").includes(query);
    });
    const selectionChanged = !visible.some(({ id }) => id === active);
    if (selectionChanged) active = visible[0]?.id;
    tree.replaceChildren();
    if (!visible.length) {
      tree.append(element("p", "empty", view.changes.length ? "Подходящих изменений нет." : "Различий нет."));
    } else {
      const root = { children: new Map(), changes: [], count: 0 };
      for (const change of visible) {
        let branch = root;
        for (const part of visiblePath(change)) {
          if (!branch.children.has(part)) branch.children.set(part, {
            children: new Map(), changes: [], count: 0, origins: new Set(), selected: false,
          });
          branch = branch.children.get(part);
          branch.count += 1;
          branch.origins.add(resolvedOrigin(change));
          branch.selected ||= change.id === active;
        }
        branch.changes.push(change);
      }
      renderBranch(root, tree, [], openStates, !!query || selectedFilter === "conflict");
    }
    if (selectionChanged) renderDetail();
  }

  function renderDetail() {
    const change = view.changes.find((item) => item.id === active);
    inspector.replaceChildren();
    if (view.problems.length) {
      const warnings = element("details", "problems");
      warnings.append(element("summary", "", `Результат требует проверки (${view.problems.length})`));
      const list = element("ul");
      for (const problem of view.problems) list.append(element("li", "", problem));
      warnings.append(list);
      inspector.append(warnings);
    }
    if (!change) {
      inspector.hidden = !view.problems.length;
      return;
    }
    inspector.hidden = false;
    inspector.append(element("h2", "", visiblePath(change).join(" / ")));
    const versions = ["База", ...sides].map((title, index) => ({ title, index }))
      .filter(({ index }) => index !== 0 || view.conflict);
    const subject = change.subject;
    const rows = subject ? [
      { path: ["Вид узла"], values: subject.ids.map((id, index) =>
        id !== null || subject.names[index] !== null ? subject.kind : null) },
      { path: ["Имя"], values: subject.names },
      { path: ["ID"], values: subject.ids },
    ] : [];
    if (change.properties) rows.push(...change.properties.filter(({ path }) =>
      !subject || path.length !== 1 || !["Имя", "ID"].includes(path[0])));
    const property = visiblePath(change).at(-1);
    const resultSide = view.wholeSide ?? change.resolution;
    if (!change.properties && !rows.some(({ path }) => path[0] === property)) {
      rows.push({ path: [property], values: change.values });
    }
    if (rows.length) {
      const table = element("table", "property-table");
      const heading = table.createTHead().insertRow();
      for (const title of ["Свойство", ...versions.map(({ title }) => title)]) {
        const item = element("th", "", title);
        item.scope = "col";
        heading.append(item);
      }
      const body = table.createTBody();
      for (const { path, values } of rows) {
        const row = body.insertRow();
        const title = element("th", "", path.join(" / "));
        title.scope = "row";
        row.append(title);
        for (const { index } of versions) {
          const value = row.insertCell();
          value.textContent = values[index] === null ? "Отсутствует" : values[index] || "Пусто";
          if (values[index] === null) value.className = "missing";
          if (resultSide && index === (resultSide === "left" ? 1 : 2)) value.classList.add("chosen");
        }
      }
      inspector.append(table);
    }
    if (change.properties) {
      const values = element("div", "value-columns");
      for (const { index, title } of versions) {
        const column = element("div", "value-column");
        column.append(element("div", "value-label", title), element("pre", "value", change.values[index] ?? "Отсутствует"));
        values.append(column);
      }
      const raw = element("details", "raw-values");
      raw.append(element("summary", "", "XML выбранного узла"), values);
      inspector.append(raw);
    }
    if (!view.wholeSide && resultSide) {
      const version = resultSide === "left" ? "основная" : "входящая";
      inspector.append(element("p", "merge-note", `В результате использована ${version} версия этого свойства или узла.`));
    }
  }

  function renderStatus() {
    const count = view.changes.length;
    const result = view.wholeSide
      ? `К записи подготовлена ${view.wholeSide === "left" ? "основная" : "входящая"} версия целиком.`
      : `Результат рассчитан. Изменений: ${count}.`;
    status.textContent = view.conflict
      ? pendingMode ? "Пересчёт результата…"
        : view.blocked ? "Запись заблокирована. Проверьте отмеченные отличия и ошибки структуры." : result
      : `Изменений: ${count}. Сравнение HEAD и рабочей версии.`;
    if (modeSelect) modeSelect.disabled = writing;
    if (apply) apply.disabled = writing || !!pendingMode || !view.applyAllowed || view.blocked || !view.hasResult;
  }

  window.addEventListener("message", ({ data }) => {
    if (data.type === "plan") {
      if (pendingMode && data.state.mode !== pendingMode) return;
      pendingMode = undefined;
      Object.assign(view, data.state);
      renderStatus();
      renderTree();
      renderDetail();
    } else if (data.type === "notice") {
      writing = false;
      renderStatus();
      status.textContent = data.text;
    }
  });
  renderStatus();
  renderTree();
  renderDetail();
  api.postMessage({ type: "ready" });
})();
