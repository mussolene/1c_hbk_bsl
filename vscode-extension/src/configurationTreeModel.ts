import { posix as path } from "node:path";
interface XmlParser {
  ondoctype: () => void;
  onopentag: (tag: { local: string; uri: string; attributes: Record<string, { value: string }> }) => void;
  ontext: (text: string) => void;
  oncdata: (text: string) => void;
  onclosetag: () => void;
  write(xml: string): XmlParser;
  close(): void;
}

const sax = require("sax") as {
  parser(strict: boolean, options: { xmlns: boolean; strictEntities: boolean }): XmlParser;
};

export interface ConfigurationFiles {
  readText(relativePath: string): Promise<string | undefined>;
  readDirectory(relativePath: string): Promise<readonly DirectoryEntry[]>;
}

export interface DirectoryEntry {
  name: string;
  directory: boolean;
}

interface XmlElement {
  tag: string;
  uuid?: string;
  text: string;
  children: XmlElement[];
}

function metadataPayload(xml: string): XmlElement | undefined {
  const stack: XmlElement[] = [];
  let root: XmlElement | undefined;
  const parser = sax.parser(true, { xmlns: true, strictEntities: true });
  parser.ondoctype = () => { throw new Error("DTD is unsupported"); };
  parser.onopentag = ({ local, uri, attributes }) => {
    const element = { tag: local, uuid: attributes.uuid?.value.toLowerCase(), text: "", children: [] };
    const parent = stack.at(-1);
    if (parent) {
      parent.children.push(element);
    } else if (local === "MetaDataObject" && uri === "http://v8.1c.ru/8.3/MDClasses") {
      root = element;
    }
    stack.push(element);
  };
  const appendText = (text: string): void => {
    const element = stack.at(-1);
    if (element) {
      element.text += text;
    }
  };
  parser.ontext = appendText;
  parser.oncdata = appendText;
  parser.onclosetag = () => { stack.pop(); };
  try {
    parser.write(xml).close();
    return root?.children[0];
  } catch {
    return undefined;
  }
}

function child(element: XmlElement | undefined, tag: string): XmlElement | undefined {
  return element?.children.find((item) => item.tag === tag);
}

function property(element: XmlElement | undefined, tag: string): string {
  return child(child(element, "Properties"), tag)?.text.trim() ?? "";
}

interface MetadataKind {
  label: string;
  folder?: string;
}

const commonKinds = new Map<string, MetadataKind>([
  ["Subsystem", { label: "Подсистемы" }],
  ["CommonModule", { label: "Общие модули" }],
  ["SessionParameter", { label: "Параметры сеанса" }],
  ["Role", { label: "Роли" }],
  ["CommonAttribute", { label: "Общие реквизиты" }],
  ["ExchangePlan", { label: "Планы обмена" }],
  ["FilterCriterion", { label: "Критерии отбора", folder: "FilterCriteria" }],
  ["EventSubscription", { label: "Подписки на события" }],
  ["ScheduledJob", { label: "Регламентные задания" }],
  ["Bot", { label: "Боты" }],
  ["FunctionalOption", { label: "Функциональные опции" }],
  ["FunctionalOptionsParameter", { label: "Параметры функциональных опций" }],
  ["DefinedType", { label: "Определяемые типы" }],
  ["SettingsStorage", { label: "Хранилища настроек" }],
  ["CommonCommand", { label: "Общие команды" }],
  ["CommandGroup", { label: "Группы команд" }],
  ["CommonForm", { label: "Общие формы" }],
  ["CommonTemplate", { label: "Общие макеты" }],
  ["CommonPicture", { label: "Общие картинки" }],
  ["XDTOPackage", { label: "XDTO-пакеты" }],
  ["WebService", { label: "Web-сервисы" }],
  ["HTTPService", { label: "HTTP-сервисы" }],
  ["WSReference", { label: "WS-ссылки" }],
  ["WebSocketClient", { label: "WebSocket-клиенты" }],
  ["IntegrationService", { label: "Сервисы интеграции" }],
  ["PaletteColor", { label: "Цвета палитры" }],
  ["StyleItem", { label: "Элементы стиля" }],
  ["Style", { label: "Стили" }],
  ["Interface", { label: "Интерфейсы" }],
  ["Language", { label: "Языки" }],
]);

const objectKinds = new Map<string, MetadataKind>([
  ["Constant", { label: "Константы" }],
  ["Catalog", { label: "Справочники" }],
  ["Document", { label: "Документы" }],
  ["DocumentNumerator", { label: "Нумераторы" }],
  ["Sequence", { label: "Последовательности" }],
  ["DocumentJournal", { label: "Журналы документов" }],
  ["Enum", { label: "Перечисления" }],
  ["Report", { label: "Отчеты" }],
  ["DataProcessor", { label: "Обработки" }],
  ["ChartOfCharacteristicTypes", { label: "Планы видов характеристик", folder: "ChartsOfCharacteristicTypes" }],
  ["ChartOfAccounts", { label: "Планы счетов", folder: "ChartsOfAccounts" }],
  ["ChartOfCalculationTypes", { label: "Планы видов расчета", folder: "ChartsOfCalculationTypes" }],
  ["InformationRegister", { label: "Регистры сведений" }],
  ["AccumulationRegister", { label: "Регистры накопления" }],
  ["AccountingRegister", { label: "Регистры бухгалтерии" }],
  ["CalculationRegister", { label: "Регистры расчета" }],
  ["BusinessProcess", { label: "Бизнес-процессы", folder: "BusinessProcesses" }],
  ["Task", { label: "Задачи" }],
  ["ExternalDataSource", { label: "Внешние источники данных" }],
]);

const rootKinds = new Map([...commonKinds, ...objectKinds]);

const childKinds = new Map<string, MetadataKind>([
  ["Attribute", { label: "Реквизиты" }],
  ["TabularSection", { label: "Табличные части" }],
  ["Dimension", { label: "Измерения" }],
  ["DimensionTable", { label: "Таблицы измерений" }],
  ["AddressingAttribute", { label: "Реквизиты адресации" }],
  ["Column", { label: "Графы" }],
  ["Resource", { label: "Ресурсы" }],
  ["AccountingFlag", { label: "Признаки учета" }],
  ["ExtDimensionAccountingFlag", { label: "Признаки учета субконто" }],
  ["EnumValue", { label: "Значения" }],
  ["Recalculation", { label: "Перерасчеты" }],
  ["Form", { label: "Формы" }],
  ["Command", { label: "Команды" }],
  ["Template", { label: "Макеты" }],
  ["Operation", { label: "Операции" }],
  ["URLTemplate", { label: "Шаблоны URL" }],
  ["Method", { label: "Методы" }],
  ["Table", { label: "Таблицы" }],
  ["Field", { label: "Поля" }],
  ["Cube", { label: "Кубы" }],
  ["Function", { label: "Функции" }],
  ["Parameter", { label: "Параметры" }],
  ["Subsystem", { label: "Подсистемы" }],
]);

const editors = ["Form", "Command", "Template"];
const objectData = ["Attribute", "TabularSection", ...editors];
const registerData = ["Dimension", "Resource", "Attribute"];

const standardChildren = new Map<string, readonly string[]>([
  ["Catalog", objectData],
  ["Document", objectData],
  ["Report", objectData],
  ["DataProcessor", objectData],
  ["BusinessProcess", objectData],
  ["ChartOfCharacteristicTypes", objectData],
  ["ChartOfCalculationTypes", objectData],
  ["ChartOfAccounts", ["Attribute", "AccountingFlag", "ExtDimensionAccountingFlag", "TabularSection", ...editors]],
  ["DocumentJournal", ["Column", ...editors]],
  ["Enum", ["EnumValue", ...editors]],
  ["InformationRegister", [...registerData, ...editors]],
  ["AccumulationRegister", [...registerData, ...editors]],
  ["AccountingRegister", [...registerData, ...editors]],
  ["CalculationRegister", [...registerData, "Recalculation", ...editors]],
  ["Task", ["AddressingAttribute", ...objectData]],
]);

const fileLabels = new Map([
  ["Module", "Модуль"],
  ["ObjectModule", "Модуль объекта"],
  ["ManagerModule", "Модуль менеджера"],
  ["RecordSetModule", "Модуль набора записей"],
  ["ValueManagerModule", "Модуль менеджера значения"],
  ["CommandModule", "Модуль команды"],
  ["SessionModule", "Модуль сеанса"],
  ["ManagedApplicationModule", "Модуль управляемого приложения"],
  ["OrdinaryApplicationModule", "Модуль обычного приложения"],
  ["ExternalConnectionModule", "Модуль внешнего соединения"],
  ["FormModule", "Модуль формы"],
  ["CommandInterface", "Командный интерфейс"],
  ["MainSectionCommandInterface", "Командный интерфейс главного раздела"],
  ["HomePageWorkArea", "Рабочая область начальной страницы"],
  ["Predefined", "Предопределенные данные"],
  ["Rights", "Права"],
  ["Help", "Справка"],
]);

export type ModuleKind = "ObjectModule" | "ManagerModule" | "FormModule";

export interface ConfigurationNode {
  key: string;
  label: string;
  kind: "configuration" | "extension" | "group" | "object" | "module" | "binaryForm" | "file";
  description?: string;
  extensionOwnership?: "adopted" | "native" | "unknown";
  metadataKind?: string;
  icon?: string;
  file?: string;
  uuid?: string;
  readUuid?: () => Promise<string | undefined>;
  moduleFile?: (kind: ModuleKind) => Promise<string | undefined>;
  children?: () => Promise<ConfigurationNode[]>;
}

function group(key: string, label: string, children: ConfigurationNode[]): ConfigurationNode {
  return { key, label, kind: "group", children: children.length ? async () => children : undefined };
}

function file(relativePath: string, label: string, isModule = false): ConfigurationNode {
  return { key: relativePath, label, kind: isModule ? "module" : "file", file: relativePath };
}

function safeSegment(name: string): boolean {
  return name !== "" && name !== "." && name !== ".." &&
    !/[/\\:]/u.test(name) && !name.includes("\0");
}

function belongsToBase(payload: XmlElement | undefined): boolean {
  return property(payload, "ObjectBelonging") === "Adopted" ||
    property(payload, "ExtendedConfigurationObject") !== "";
}

class ConfigurationTree {
  constructor(private readonly files: ConfigurationFiles, private readonly extension: boolean) {}

  groups(payload: XmlElement, directory: string, key: string, topLevel = false): ConfigurationNode[] {
    const definitions = topLevel ? rootKinds : childKinds;
    const byKind = new Map<string, ConfigurationNode[]>();
    const iconFor = (kind: string): string | undefined =>
      payload.tag === "CalculationRegister" && kind === "Dimension" ? "CalculationRegisterDimension" : undefined;
    for (const entry of child(payload, "ChildObjects")?.children ?? []) {
      const name = property(entry, "Name") || entry.text.trim();
      if (!safeSegment(name)) {
        continue;
      }
      const folder = definitions.get(entry.tag)?.folder ?? `${entry.tag}s`;
      if (!safeSegment(folder)) {
        continue;
      }
      const entryKey = `${key}/${entry.tag}.${name}`;
      const node = entry.children.length
        ? this.inlineNode(entryKey, name, entry, directory)
        : this.objectNode(entryKey, name, entry.tag, path.join(directory, folder, name));
      node.icon = iconFor(entry.tag);
      const nodes = byKind.get(entry.tag);
      if (nodes) {
        nodes.push(node);
      } else {
        byKind.set(entry.tag, [node]);
      }
    }

    const common: ConfigurationNode[] = [];
    const documentGroups: ConfigurationNode[] = [];
    const result: ConfigurationNode[] = [];
    if (topLevel) {
      for (const kind of ["DocumentNumerator", "Sequence"]) {
        documentGroups.push(this.category(key, kind, rootKinds.get(kind)!.label, byKind.get(kind) ?? []));
      }
    }
    const standard = topLevel ? [...rootKinds.keys()].filter((kind) => kind !== "Interface" || byKind.has(kind))
      : standardChildren.get(payload.tag) ?? [];
    for (const kind of new Set([...standard, ...byKind.keys()])) {
      if (topLevel && (kind === "DocumentNumerator" || kind === "Sequence")) {
        continue;
      }
      const nodes = byKind.get(kind) ?? [];
      const prefix = topLevel && kind === "Document" ? documentGroups : [];
      const category = this.category(key, kind, definitions.get(kind)?.label ?? kind, nodes, prefix);
      category.icon = iconFor(kind);
      (topLevel && commonKinds.has(kind) ? common : result).push(category);
    }
    return topLevel ? [{ ...group(`${key}/common`, "Общие", common), metadataKind: "Common" }, ...result] : result;
  }

  private category(
    key: string, kind: string, label: string, nodes: ConfigurationNode[], prefix: ConfigurationNode[] = [],
  ): ConfigurationNode {
    const category = group(`${key}/${kind}`, label, [...prefix, ...nodes]);
    category.metadataKind = kind;
    if (this.extension && nodes.length) {
      category.children = async () => {
        // Resolve ownership when the group is opened, with bounded I/O.
        for (let offset = 0; offset < nodes.length; offset += 24) {
          await Promise.all(nodes.slice(offset, offset + 24).map(async (node) => {
            if (node.extensionOwnership === undefined && node.file) {
              const source = await this.readMetadata(node.file);
              node.extensionOwnership = source?.tag === kind
                ? (belongsToBase(source) ? "adopted" : "native")
                : "unknown";
            }
          }));
        }
        return [...prefix, ...nodes];
      };
    }
    return category;
  }

  private inlineNode(key: string, name: string, payload: XmlElement, directory: string): ConfigurationNode {
    const children = this.groups(payload, directory, key);
    return {
      key, label: name, kind: "object", metadataKind: payload.tag,
      uuid: payload.uuid,
      extensionOwnership: this.extension ? (belongsToBase(payload) ? "adopted" : "native") : undefined,
      children: children.length ? async () => {
        if (payload.tag === "TabularSection") {
          const attributes = children.find((node) => node.metadataKind === "Attribute");
          return [...await attributes?.children?.() ?? [], ...children.filter((node) => node !== attributes)];
        }
        return children;
      } : undefined,
    };
  }

  private objectNode(key: string, name: string, kind: string, directory: string): ConfigurationNode {
    const xmlPath = `${directory}.xml`;
    const ext = path.join(directory, "Ext");
    const isForm = kind === "Form" || kind === "CommonForm";
    return {
      key, label: name, kind: "object", metadataKind: kind, file: xmlPath,
      readUuid: async () => {
        const payload = await this.readMetadata(xmlPath);
        return payload?.tag === kind ? payload.uuid : undefined;
      },
      moduleFile: isForm || objectKinds.has(kind) || kind === "ExchangePlan" || kind === "SettingsStorage"
        ? async (moduleKind) => {
          if (isForm !== (moduleKind === "FormModule")) {
            return undefined;
          }
          const entries = await this.files.readDirectory(ext);
          if (!isForm) {
            const name = `${moduleKind}.bsl`;
            return entries.some((entry) => !entry.directory && entry.name === name) ? path.join(ext, name) : undefined;
          }
          const split = entries.find(({ name, directory }) => !directory && name.toLowerCase() === "module.bsl");
          if (split) return path.join(ext, split.name);
          const formDirectory = path.join(ext, "Form");
          if (entries.some(({ name, directory }) => directory && name === "Form")) {
            const nested = (await this.files.readDirectory(formDirectory))
              .find(({ name, directory }) => !directory && name.toLowerCase() === "module.bsl");
            if (nested) return path.join(formDirectory, nested.name);
          }
          return entries.some(({ name, directory }) => !directory && name === "Form.bin")
            ? path.join(ext, "Form.bin") : undefined;
        } : undefined,
      children: async () => {
        const [payload, resources] = await Promise.all([
          this.readMetadata(xmlPath),
          this.resources(ext, kind),
        ]);
        const binary = resources.find(({ file }) => file === path.join(ext, "Form.bin"));
        const hasSourceModule = resources.some(({ file, kind }) =>
          kind === "module" && file && path.basename(file).toLowerCase() === "module.bsl");
        if (isForm && binary?.file && !hasSourceModule) {
          resources.unshift({ ...file(binary.file, "Модуль формы", true), key: `${binary.key}/module` });
        }
        return [
          ...(payload?.tag === kind ? this.groups(payload, directory, key) : []),
          ...resources,
        ];
      },
    };
  }

  private async readMetadata(xmlPath: string): Promise<XmlElement | undefined> {
    const xml = await this.files.readText(xmlPath);
    return xml === undefined ? undefined : metadataPayload(xml);
  }

  async resources(directory: string, owner: string): Promise<ConfigurationNode[]> {
    const entries = await this.files.readDirectory(directory);
    const nodes = await Promise.all(entries.filter(({ name }) => safeSegment(name)).map(async (entry): Promise<ConfigurationNode[]> => {
      const resource = path.join(directory, entry.name);
      if (entry.directory) {
        if (entry.name === "Form" && (owner === "Form" || owner === "CommonForm")) {
          return this.resources(resource, owner);
        }
        return [{ ...group(resource, entry.name, []), children: () => this.resources(resource, owner) }];
      }

      const { name, ext } = path.parse(entry.name);
      const isModule = ext === ".bsl" || (ext === ".txt" && fileLabels.has(name) && name.endsWith("Module"));
      const inForm = owner === "Form" || owner === "CommonForm";
      if (inForm && entry.name === "Form.bin") {
        return [{ ...file(resource, "Обычная форма"), description: entry.name, kind: "binaryForm" }];
      }
      const label = name.toLowerCase() === "module" && ext === ".bsl" && inForm ? fileLabels.get("FormModule")
        : (name === "Form" || name === "Template") ? entry.name
        : fileLabels.get(name);
      return [file(resource, label ?? entry.name, isModule)];
    }));
    return nodes.flat().sort((a, b) =>
      Number(b.kind === "module") - Number(a.kind === "module") || a.label.localeCompare(b.label, "ru"));
  }
}

const extensionPurposes = new Map([
  ["Patch", "Исправление"],
  ["Customization", "Адаптация"],
  ["AddOn", "Дополнение"],
]);

export async function loadConfigurationTree(
  files: ConfigurationFiles, directoryName: string,
): Promise<ConfigurationNode | undefined> {
  const xml = await files.readText("Configuration.xml");
  const payload = xml === undefined ? undefined : metadataPayload(xml);
  if (payload?.tag !== "Configuration") {
    return undefined;
  }

  const purpose = property(payload, "ConfigurationExtensionPurpose");
  const extension = purpose !== "" || belongsToBase(payload);
  const model = new ConfigurationTree(files, extension);
  return {
    key: "configuration",
    label: property(payload, "Name") || directoryName,
    kind: extension ? "extension" : "configuration",
    description: extension ? ["Расширение", extensionPurposes.get(purpose)].filter(Boolean).join(" · ") : "Конфигурация",
    file: "Configuration.xml",
    uuid: payload.uuid,
    children: async () => [
      ...model.groups(payload, "", "configuration", true),
      ...await model.resources("Ext", "Configuration"),
    ],
  };
}
