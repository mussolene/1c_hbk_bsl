import { createHash } from "node:crypto";
import { existsSync } from "node:fs";
import * as path from "node:path";

interface Tag {
  name: string;
  local: string;
  uri: string;
  attributes: Record<string, { value: string }>;
  isSelfClosing: boolean;
}

interface Parser {
  startTagPosition: number;
  position: number;
  ondoctype: () => void;
  onopentag: (tag: Tag) => void;
  ontext: (text: string) => void;
  oncdata: (text: string) => void;
  onclosetag: () => void;
  write(xml: string): Parser;
  close(): void;
}

const sax = require("sax") as { parser(strict: boolean, options: object): Parser };
const namespace = "http://v8.1c.ru/8.3/xcf/logform";
const metadataNamespace = "http://v8.1c.ru/8.3/MDClasses";
const rightsNamespace = "http://v8.1c.ru/8.2/roles";
const externalNamespace = "http://v8.1c.ru/8.3/xcf/extrnprops";
const predefinedNamespace = "http://v8.1c.ru/8.3/xcf/predef";
const readableNamespace = "http://v8.1c.ru/8.3/xcf/readable";
const coreNamespace = "http://v8.1c.ru/8.1/data/core";
const compositionNamespace = "http://v8.1c.ru/8.1/data-composition-system/schema";
const compositionSettings = "http://v8.1c.ru/8.1/data-composition-system/settings";
const compositionRoot = "DataCompositionSchema";
const compositionOrder = [
  "dataSource", "dataSet", "dataSetLink", "calculatedField", "totalField", "parameter", "nestedSchema",
  "template", "fieldTemplate", "groupTemplate", "groupHeaderTemplate", "totalFieldsTemplate", "defaultSettings", "settingsVariant",
];
const compositionRecords = new Set(["parameter", "settingsVariant", "dataSet"]);
const formCollections = new Set(["ChildItems", "Attributes", "Commands", "Parameters", "Events"]);
export const externalMetadataFiles = {
  "CommandInterface.xml": "CommandInterface", "MainSectionCommandInterface.xml": "CommandInterface",
  "HomePageWorkArea.xml": "HomePageWorkArea", "Predefined.xml": "PredefinedData",
  "Content.xml": "ExchangePlanContent", "AdditionalIndexes.xml": "AdditionalIndexes", "Schedule.xml": "JobSchedule",
} as const;
type ExternalMetadataKind = typeof externalMetadataFiles[keyof typeof externalMetadataFiles] | typeof compositionRoot;
export const objectMetadataDirectories = {
  Catalogs: "Catalog", Documents: "Document", Enums: "Enum",
  InformationRegisters: "InformationRegister", AccumulationRegisters: "AccumulationRegister",
  ChartsOfCharacteristicTypes: "ChartOfCharacteristicTypes", ExchangePlans: "ExchangePlan",
  EventSubscriptions: "EventSubscription", CommonAttributes: "CommonAttribute",
  AccountingRegisters: "AccountingRegister", ChartsOfAccounts: "ChartOfAccounts",
} as const;
type ObjectMetadataKind = typeof objectMetadataDirectories[keyof typeof objectMetadataDirectories];
export type MetadataMergeKind = "Configuration" | "Subsystem" | "Rights" | ExternalMetadataKind | ObjectMetadataKind;
export const objectMetadataKinds: ReadonlySet<string> = new Set(Object.values(objectMetadataDirectories));
const objectFieldKinds = new Set(["Attribute", "TabularSection", "Dimension", "Resource"]);
const accountingFlagKinds = ["AccountingFlag", "ExtDimensionAccountingFlag"] as const;
const objectChildKinds = new Set([...objectFieldKinds, "Command", "EnumValue", ...accountingFlagKinds]);
const subscriptionSettings = ["Source", "Event", "Handler"];
const separationSettings = [
  "DataSeparation", "SeparatedDataUse", "DataSeparationValue", "DataSeparationUse", "ConditionalSeparation",
  "UsersSeparation", "AuthenticationSeparation", "ConfigurationExtensionsSeparation",
];
export function comparisonKind(filename: string): "Form" | MetadataMergeKind | undefined {
  const basename = path.basename(filename);
  const ext = path.dirname(filename);
  const objectDirectory = path.basename(ext);
  if (path.extname(filename) === ".xml" && Object.hasOwn(objectMetadataDirectories, objectDirectory) &&
      existsSync(path.join(ext, "..", "Configuration.xml"))) {
    return objectMetadataDirectories[objectDirectory as keyof typeof objectMetadataDirectories];
  }
  const category = path.basename(path.dirname(path.dirname(ext)));
  if (basename === "Form.xml") return "Form";
  if (basename === "Configuration.xml") return "Configuration";
  if (path.basename(ext) === "Ext") {
    if (basename === "Rights.xml" && category === "Roles") return "Rights";
    if (basename === "Template.xml" && category === "Templates") return compositionRoot;
    if (Object.hasOwn(externalMetadataFiles, basename)) {
      if (basename === "Content.xml" && category !== "ExchangePlans" ||
          basename === "Schedule.xml" && category !== "ScheduledJobs") return;
      return externalMetadataFiles[basename as keyof typeof externalMetadataFiles];
    }
  }
  if (path.extname(filename) !== ".xml") return;
  let directory = ext;
  while (path.basename(directory) === "Subsystems") {
    const parent = path.dirname(directory);
    if (existsSync(path.join(parent, "Configuration.xml"))) return "Subsystem";
    directory = path.dirname(parent);
  }
  return undefined;
}

const externalNamespaces: Record<ExternalMetadataKind, string> = {
  CommandInterface: externalNamespace, HomePageWorkArea: externalNamespace, PredefinedData: predefinedNamespace,
  ExchangePlanContent: externalNamespace, AdditionalIndexes: externalNamespace, JobSchedule: externalNamespace,
  DataCompositionSchema: compositionNamespace,
};
const commandSections = new Set(["CommandsVisibility", "CommandsPlacement", "CommandsOrder", "GroupsOrder", "SubsystemsOrder"]);
const pageColumns = new Set(["LeftColumn", "RightColumn"]);
const metadataCollections = new Set(["ChildObjects", "Content", "DefaultRoles"]);
const roleFlags = new Set(["setForNewObjects", "setForAttributesByDefault", "independentRightsOfChildObjects"]);

interface Element {
  tag: Tag;
  source: string;
  start: number;
  openEnd: number;
  closeStart: number;
  end: number;
  children: Element[];
  text: string;
  attributes: string;
  signature: string;
  gaps: string[];
  opaque?: true;
}

export function isDataCompositionSchema(xml: string): boolean | undefined {
  let matches: boolean | undefined;
  const parser = sax.parser(true, { xmlns: true, strictEntities: true });
  const done = new Error();
  parser.ondoctype = () => { throw done; };
  parser.onopentag = (tag) => {
    matches = tag.local === compositionRoot && tag.uri === compositionNamespace;
    throw done;
  };
  try {
    parser.write(xml);
  } catch {
    return matches ?? false;
  }
  return undefined;
}

function compositionBlocks(node: Element): Element[] {
  const root = node.tag.local === compositionRoot;
  const result: Element[] = [];
  let block: Element[] = [];
  const finish = (): void => {
    if (!block.length) return;
    const first = block[0];
    result.push({ ...first, opaque: true, end: block.at(-1)!.end, children: [],
      signature: JSON.stringify(block.map((item, index) => [
        item.signature, index ? item.source.slice(block[index - 1].end, item.start).trim() : "",
      ])) });
    block = [];
  };
  for (const child of node.children) {
    const structured = child.tag.uri === compositionNamespace &&
      (root ? compositionRecords.has(child.tag.local) : child.tag.local === "query" || child.tag.local === "item");
    if (structured) {
      finish();
      result.push(child);
    } else {
      if (block.length && (block[0].tag.uri !== child.tag.uri || block[0].tag.local !== child.tag.local)) finish();
      block.push(child);
    }
  }
  finish();
  return result;
}

function parse(xml: string | null, metadata?: MetadataMergeKind): Element | undefined {
  if (xml === null) return;
  if (!xml.trim()) throw new Error("Пустая версия XML.");
  const parser = sax.parser(true, { xmlns: true, strictEntities: true });
  const stack: Element[] = [];
  let root: Element | undefined;
  const external = metadata && Object.hasOwn(externalNamespaces, metadata);
  const expected = external ? [metadata, externalNamespaces[metadata as ExternalMetadataKind]]
    : metadata === "Rights" ? ["Rights", rightsNamespace]
    : metadata ? ["MetaDataObject", metadataNamespace] : ["Form", namespace];
  parser.ondoctype = () => { throw new Error("DOCTYPE в XML 1С не поддерживается."); };
  parser.onopentag = (tag) => {
    const node: Element = {
      tag, source: xml, start: parser.startTagPosition - 1, openEnd: parser.position,
      closeStart: parser.position, end: parser.position, children: [], text: "", signature: "", gaps: [],
      attributes: JSON.stringify(Object.entries(tag.attributes).map(([key, attr]) => [key, attr.value]).sort()),
    };
    if (stack.length) {
      stack.at(-1)!.children.push(node);
    } else {
      if (root || tag.local !== expected[0] || tag.uri !== expected[1]) {
        throw new Error(metadata ? "Ожидается XML метаданных 1С." : "Ожидается XML управляемой формы 1С.");
      }
      root = node;
    }
    stack.push(node);
  };
  parser.ontext = parser.oncdata = (value) => {
    if (stack.length) stack.at(-1)!.text += value;
  };
  parser.onclosetag = () => {
    const node = stack.pop()!;
    node.closeStart = node.tag.isSelfClosing ? node.openEnd : parser.startTagPosition - 1;
    node.end = parser.position;
    if (metadata === compositionRoot && node.tag.uri === compositionNamespace &&
        (node === root || (node.tag.local === "dataSet" || node.tag.local === "item") &&
          (stack.at(-1) === root || stack.at(-1)?.tag.local === "dataSet" || stack.at(-1)?.tag.local === "item"))) {
      node.children = compositionBlocks(node);
    }
    let offset = node.openEnd;
    for (const child of node.children) {
      node.gaps.push(xml.slice(offset, child.start));
      offset = child.end;
    }
    node.gaps.push(xml.slice(offset, node.closeStart));
    node.signature = createHash("sha256").update(JSON.stringify([
      node.tag.name, node.tag.uri, node.attributes,
      node.gaps.some((gap) => gap.trim()) ? node.gaps : undefined,
      node.children.map((child) => child.signature),
    ])).digest("hex");
  };
  parser.write(xml).close();
  if (!root) throw new Error("В файле отсутствует корневой элемент XML.");
  if (metadata && !external && metadata !== "Rights" && (root.children.length !== 1 || root.children[0].tag.local !== metadata ||
      root.children[0].tag.uri !== metadataNamespace)) {
    throw new Error(`В файле ожидается объект метаданных ${metadata}.`);
  }
  return root;
}

type Side = "left" | "right";
type Origin = Side | "both" | "conflict";
type Versions<T> = [T, T, T];
export type FormMergeMode = "merge-main" | "merge-incoming" | "take-main" | "take-incoming";

interface FormProperty {
  path: string[];
  values: Versions<string | null>;
}

interface FormSubject {
  kind: string;
  names: Versions<string | null>;
  ids: Versions<string | null>;
}

export interface FormChange {
  id: string;
  path: string[];
  origin: Origin;
  kind: "add" | "remove" | "edit";
  values: Versions<string | null>;
  subject?: FormSubject;
  properties?: FormProperty[];
  resolution?: Side;
}

export interface FormMergePlan {
  xml: string | null;
  changes: FormChange[];
  problems: string[];
}

const name = (node: Element): string => node.tag.attributes.name?.value ?? "";
const controlIdentity = (node: Element): string | undefined => {
  const id = node.tag.attributes.id?.value;
  if (node.tag.uri === namespace && name(node) && id && /^\d+$/.test(id)) {
    return JSON.stringify([node.tag.name, id]);
  }
  return undefined;
};
const key = (node: Element): string => JSON.stringify([
  node.tag.name, node.tag.uri, name(node) || (node.tag.local === "item"
    ? node.children.find((child) => child.tag.local === "lang")?.text : undefined),
]);
function metadataMember(node: Element, parent: string): string | undefined {
  const local = node.tag.local;
  if (node.tag.uri === compositionNamespace && !node.opaque && (parent === compositionRoot && compositionRecords.has(local) ||
      local === "item" && ["dataSet", "item"].includes(parent))) {
    const uri = local === "settingsVariant" ? compositionSettings : compositionNamespace;
    return node.children.find((child) => child.tag.local === "name" && child.tag.uri === uri)?.text.trim() || undefined;
  }
  if (node.tag.uri === externalNamespace) {
    if (local === "Command" && commandSections.has(parent)) {
      const command = name(node);
      if (command) return parent === "CommandsOrder" ? JSON.stringify([command, childText(node, "CommandGroup")]) : command;
    }
    if ((local === "Group" && parent === "GroupsOrder") || (local === "Subsystem" && parent === "SubsystemsOrder") ||
        (local === "Field" && ["IndexedFields", "AdditionalFields"].includes(parent))) return node.text.trim() || undefined;
    if (local === "Item" && pageColumns.has(parent)) return childText(node, "Form");
    if (local === "Item" && parent === "ExchangePlanContent") return childText(node, "Metadata");
    if (local === "AdditionalIndex" && parent === "AdditionalIndexes") return node.tag.attributes.id?.value;
  }
  if (node.tag.uri === readableNamespace && local === "Value" && parent === "Visibility") return name(node) || undefined;
  if (node.tag.uri === readableNamespace && local === "Item" && parent === "Content" && node.children.length) {
    return childText(node, "Metadata");
  }
  if (node.tag.uri === coreNamespace && parent === "Source" && (local === "Type" || local === "TypeSet")) {
    return node.text.trim() || undefined;
  }
  if (node.tag.uri === predefinedNamespace && local === "Item" && ["PredefinedData", "ChildItems"].includes(parent)) {
    return node.tag.attributes.id?.value;
  }
  if (node.tag.uri === rightsNamespace && local === "restrictionByCondition" && parent === "right") {
    return JSON.stringify([...new Set(restrictionFields(node).map((field) => field.toLowerCase()))].sort());
  }
  if (node.tag.uri === rightsNamespace &&
      ((parent === "Rights" && ["object", "restrictionTemplate"].includes(node.tag.local)) ||
        (parent === "object" && node.tag.local === "right"))) {
    return node.children.find((child) => child.tag.uri === rightsNamespace && child.tag.local === "name")?.text.trim() || undefined;
  }
  if (node.children.length || !node.text.trim()) return;
  if ((parent === "ChildObjects" && node.tag.uri === metadataNamespace) ||
      ((parent === "Content" || parent === "DefaultRoles") && node.tag.local === "Item" &&
        node.tag.uri === readableNamespace)) {
    return node.text.trim();
  }
  return undefined;
}

function childText(node: Element, local: string): string | undefined {
  return node.children.find((child) => child.tag.local === local && child.tag.uri === node.tag.uri)?.text.trim() || undefined;
}

function objectChild(node: Element, parent: string): boolean {
  return parent === "ChildObjects" && node.tag.uri === metadataNamespace && objectChildKinds.has(node.tag.local);
}

function objectChildName(node: Element): string | undefined {
  const properties = node.children.find((child) => child.tag.local === "Properties" && child.tag.uri === metadataNamespace);
  return properties && childText(properties, "Name");
}

function restrictionFields(node: Element): string[] {
  const fields = node.children.filter(({ tag }) => tag.uri === rightsNamespace && tag.local === "field")
    .map(({ text }) => text.trim());
  return fields.includes("") ? [] : fields;
}

const metadataLabels: Record<string, string> = {
  MetaDataObject: "Метаданные", Configuration: "Конфигурация", Subsystem: "Подсистема",
  Catalog: "Справочник", Document: "Документ", Attribute: "Реквизит", TabularSection: "Табличная часть", Command: "Команда",
  Enum: "Перечисление", EnumValue: "Значение", InformationRegister: "Регистр сведений",
  AccumulationRegister: "Регистр накопления", Dimension: "Измерение", Resource: "Ресурс",
  InformationRegisterPeriodicity: "Периодичность", WriteMode: "Режим записи", RegisterType: "Вид регистра",
  ChartOfCharacteristicTypes: "План видов характеристик", CharacteristicExtValues: "Дополнительные значения характеристик",
  ExchangePlan: "План обмена", DistributedInfoBase: "Распределённая информационная база",
  IncludeConfigurationExtensions: "Включать расширения конфигурации",
  EventSubscription: "Подписка на событие", CommonAttribute: "Общий реквизит",
  AccountingRegister: "Регистр бухгалтерии", ChartOfAccounts: "План счетов",
  AccountingFlag: "Признак учёта", ExtDimensionAccountingFlag: "Признак учёта субконто",
  Balance: "Балансовый", Correspondence: "Корреспонденция", ExtDimensionTypes: "Виды субконто",
  MaxExtDimensionCount: "Максимальное количество субконто",
  Source: "Источник", Event: "Событие", Handler: "Обработчик",
  AutoUse: "Автоиспользование", DataSeparation: "Разделение данных",
  Use: "Использование", ConditionalSeparation: "Условное разделение",
  Properties: "Свойства", ChildObjects: "Дочерние объекты", Content: "Состав подсистемы",
  DefaultRoles: "Роли по умолчанию", InternalInfo: "Внутренние идентификаторы",
  Name: "Имя", Synonym: "Синоним", Comment: "Комментарий",
  Rights: "Права роли", name: "Имя", value: "Значение права",
  restrictionByCondition: "Ограничение доступа", condition: "Условие",
  restrictionTemplate: "Шаблон ограничения",
  setForNewObjects: "Права новых объектов", setForAttributesByDefault: "Права реквизитов по умолчанию",
  independentRightsOfChildObjects: "Независимые права дочерних объектов",
  CommandInterface: "Командный интерфейс", CommandsVisibility: "Видимость команд",
  CommandsPlacement: "Размещение команд", CommandsOrder: "Порядок команд",
  GroupsOrder: "Порядок групп", SubsystemsOrder: "Порядок подсистем", Visibility: "Видимость",
  Common: "Общая видимость", CommandGroup: "Группа команд", Placement: "Размещение",
  HomePageWorkArea: "Начальная страница", LeftColumn: "Левая колонка", RightColumn: "Правая колонка",
  WorkingAreaTemplate: "Макет начальной страницы", Height: "Высота", PredefinedData: "Предопределённые данные",
  ChildItems: "Элементы", ExchangePlanContent: "Состав плана обмена", AutoRecord: "Авторегистрация",
  AdditionalIndexes: "Дополнительные индексы", IndexedFields: "Поля индекса", AdditionalFields: "Дополнительные поля",
  JobSchedule: "Расписание задания", Schedule: "Расписание",
  DataCompositionSchema: "Схема компоновки данных", query: "Запрос", dataSet: "Набор данных",
  parameter: "Параметр", settingsVariant: "Вариант настроек",
};
const label = (node: Element): string => {
  const labels: Record<string, string> = {
    Form: "Форма", ChildItems: "Элементы", Attributes: "Реквизиты", Events: "События",
    Parameters: "Параметры", Commands: "Команды", Title: "Заголовок", DataPath: "Путь к данным",
    Visible: "Видимость", Width: "Ширина", Height: "Высота", CommandName: "Команда",
    Type: node.tag.uri === coreNamespace ? "Тип значения" : "Тип",
    StringQualifiers: "Параметры строки", NumberQualifiers: "Параметры числа", DateQualifiers: "Параметры даты",
    Length: "Длина", AllowedLength: "Допустимая длина", Digits: "Разрядность",
    FractionDigits: "Точность", DateFractions: "Состав даты", UseAlways: "Использовать всегда",
    Save: "Сохранять", PasswordMode: "Режим пароля", InputHint: "Подсказка ввода",
  };
  if (node.tag.uri === coreNamespace && node.tag.local === "item") {
    return node.children.find((child) => child.tag.local === "lang")?.text || node.tag.local;
  }
  if (node.tag.uri === coreNamespace && node.tag.local === "content") return "Текст";
  if (node.tag.uri === coreNamespace && node.tag.local === "lang") return "Язык";
  return name(node) || labels[node.tag.local] || node.tag.local;
};
const raw = (node: Element | undefined): string => node?.source.slice(node.start, node.end) ?? "";
const summary = (node: Element | undefined): string | null =>
  node ? (!node.children.length && node.text.trim() && !Object.keys(node.tag.attributes).length
    ? node.text : raw(node)).slice(0, 2500) : null;
const same = (a: Element | undefined, b: Element | undefined): boolean => a?.signature === b?.signature;
const sameOrder = (a: string[], b: string[]): boolean => a.length === b.length && a.every((key, index) => key === b[index]);

function overlappingRestrictionChanges(base: Element, left: Element, right: Element): boolean {
  const restrictions = (node: Element): Map<string, Element> => new Map(node.children
    .filter(({ tag }) => tag.uri === rightsNamespace && tag.local === "restrictionByCondition")
    .map((item) => [metadataMember(item, "right")!, item]));
  const original = restrictions(base);
  const changed = (node: Element): [string, string[]][] => {
    const current = restrictions(node);
    return [...new Set([...original.keys(), ...current.keys()])].filter((key) => !same(original.get(key), current.get(key)))
      .map((key) => [key, restrictionFields((current.get(key) ?? original.get(key))!).map((field) => field.toLowerCase())]);
  };
  const leftChanges = changed(left);
  return changed(right).some(([rightKey, rightFields]) => leftChanges.some(([leftKey, leftFields]) =>
    leftKey !== rightKey && (!leftFields.length || !rightFields.length || leftFields.some((field) => rightFields.includes(field)))));
}

function attributeChanges(nodes: Versions<Element | undefined>, path: string[]): FormProperty[] {
  const keys = new Set(nodes.flatMap((node) => Object.keys(node?.tag.attributes ?? {})));
  const labels: Record<string, string> = { name: "Имя", id: "ID" };
  const changes: FormProperty[] = [];
  for (const key of keys) {
    if (key === "xmlns" || key.startsWith("xmlns:")) continue;
    const values = nodes.map((node) => node?.tag.attributes[key]?.value ?? null) as Versions<string | null>;
    if (values.some((value) => value !== values[0])) changes.push({ path: [...path, labels[key] ?? "@" + key], values });
  }
  return changes;
}

function describeProperties(nodes: Versions<Element | undefined>, path: string[], properties: FormProperty[],
  getLabel = label): void {
  const [base, left, right] = nodes;
  if (same(base, left) && same(base, right)) return;
  properties.push(...attributeChanges(nodes, path));
  const values = nodes.map((node) => {
    if (!node || node.children.length) return null;
    return node.text || (Object.keys(node.tag.attributes).length ? null : "");
  }) as Versions<string | null>;
  if (values.some((value) => value !== values[0])) {
    properties.push({ path: path.length ? path : ["Значение"], values: values.map((value) => value?.slice(0, 2500) ?? null) as Versions<string | null> });
  }
  const types = nodes.map((node) => node?.children.filter((child) =>
    child.tag.uri === coreNamespace && child.tag.local === "Type" && child.children.length === 0 &&
    Object.keys(child.tag.attributes).length === 0) ?? []);
  const typeValues = types.map((version) => version.map((type) => type.text).join("\n") || null) as Versions<string | null>;
  if (typeValues.some((value) => value !== typeValues[0])) {
    properties.push({ path: [...path, "Типы значения"], values: typeValues });
  }
  const children = nodes.map((node, index) => {
    const byKey = new Map<string, Element>();
    const counts = new Map<string, number>();
    const displayedTypes = new Set(types[index]);
    for (const child of node?.children ?? []) {
      if (displayedTypes.has(child)) continue;
      const identity = key(child);
      const occurrence = (counts.get(identity) ?? 0) + 1;
      counts.set(identity, occurrence);
      byKey.set(JSON.stringify([identity, occurrence]), child);
    }
    return byKey;
  }) as Versions<Map<string, Element>>;
  const keys = new Set(children.flatMap((version) => [...version.keys()]));
  const totals = new Map<string, number>();
  const rows: { label: string; versions: Versions<Element | undefined> }[] = [];
  for (const key of keys) {
    const versions = children.map((version) => version.get(key)) as Versions<Element | undefined>;
    const title = getLabel((versions[1] ?? versions[2] ?? versions[0])!);
    totals.set(title, (totals.get(title) ?? 0) + 1);
    rows.push({ label: title, versions });
  }
  const indices = new Map<string, number>();
  for (const row of rows) {
    const index = (indices.get(row.label) ?? 0) + 1;
    indices.set(row.label, index);
    const title = totals.get(row.label)! > 1 ? `${row.label} ${index}` : row.label;
    describeProperties(row.versions, [...path, title], properties, getLabel);
  }
}

interface Location {
  keys: string[];
  labels: string[];
  parent: string;
  subject?: FormSubject;
}

class Merge {
  readonly changes: FormChange[] = [];
  readonly problems = new Set<string>();

  constructor(private readonly priority: Side, private readonly metadata?: MetadataMergeKind) {}

  private get objectMetadata(): boolean {
    return this.metadata !== undefined && objectMetadataKinds.has(this.metadata);
  }

  private memberKey(node: Element, parent: string): string {
    if (node.opaque) return JSON.stringify([node.tag.uri, node.tag.local, "block"]);
    if (this.objectMetadata && objectChild(node, parent)) {
      return JSON.stringify([node.tag.uri, node.tag.local, node.tag.attributes.uuid?.value.toLowerCase()]);
    }
    const member = this.metadata ? metadataMember(node, parent) : undefined;
    return member === undefined ? key(node) : JSON.stringify([node.tag.uri, node.tag.local, member.toLowerCase()]);
  }

  private title(node: Element, parent: string): string {
    if (!this.metadata) return label(node);
    if (this.objectMetadata && objectChild(node, parent)) {
      return [metadataLabels[node.tag.local], objectChildName(node)].filter(Boolean).join(" ");
    }
    const member = metadataMember(node, parent);
    if (member && parent === "CommandsOrder") return [name(node), childText(node, "CommandGroup")].filter(Boolean).join(" · ");
    if (member && node.tag.uri === predefinedNamespace) return childText(node, "Name") ?? member;
    if (member && node.tag.local === "AdditionalIndex") return childText(node, "Name") ?? member;
    if (this.metadata === "CommonAttribute" && parent === "Properties" && node.tag.local === "Content") return "Состав объектов";
    if (member && node.tag.uri === rightsNamespace && node.tag.local === "restrictionByCondition") {
      const fields = restrictionFields(node);
      return fields.length ? `Ограничение доступа (${fields.join(", ")})` : metadataLabels.restrictionByCondition;
    }
    if (member !== undefined) return parent === "ChildObjects" ? `${node.tag.local}.${member}` : member;
    return metadataLabels[node.tag.local] ?? label(node);
  }

  private collection(local: string): boolean {
    if (this.metadata === compositionRoot) return [compositionRoot, "dataSet", "item"].includes(local);
    if (this.metadata === "Rights") return local === "Rights" || local === "object" || local === "right";
    if (this.metadata === "CommandInterface") return commandSections.has(local) || local === "Visibility";
    if (this.metadata === "HomePageWorkArea") return pageColumns.has(local) || local === "Visibility";
    if (this.metadata === "PredefinedData") return ["PredefinedData", "ChildItems"].includes(local);
    if (this.metadata === "ExchangePlanContent" || this.metadata === "AdditionalIndexes") return local === this.metadata;
    return this.metadata ? metadataCollections.has(local) : formCollections.has(local);
  }

  private select<T>(
    values: Versions<T>, equal: (a: T, b: T) => boolean, display: (value: T) => string | null,
    location: Location, kind: FormChange["kind"], properties?: FormProperty[], manual = false,
  ): T {
    const [base, left, right] = values;
    const leftChanged = !equal(base, left);
    const rightChanged = !equal(base, right);
    if (!leftChanged && !rightChanged) return left;
    const origin = !leftChanged ? "right" : !rightChanged ? "left" : equal(left, right) ? "both" : "conflict";
    const id = JSON.stringify(location.keys);
    const resolution = origin === "conflict" && !manual ? this.priority : undefined;
    this.changes.push({
      id, path: location.labels, origin, kind,
      values: [display(base), display(left), display(right)], resolution,
      subject: location.subject, properties: properties?.length ? properties : undefined,
    });
    return (resolution ?? (origin === "conflict" ? this.priority : origin)) === "right" ? right : left;
  }

  private alignControls(base: Map<string, Element>, side: Map<string, Element>, location: Location): Map<string, Element> {
    const byId = new Map<string, string | null>();
    for (const [part, child] of base) {
      const id = controlIdentity(child);
      if (id) byId.set(id, byId.has(id) ? null : part);
    }
    const aligned = new Map<string, Element>();
    for (const [part, child] of side) {
      const id = controlIdentity(child);
      const match = id && byId.get(id);
      if (match && match !== part && (base.has(part) || side.has(match) || aligned.has(match))) {
        this.problems.add(`Неоднозначное сопоставление имени и ID (${location.labels.join(" / ")} / ${name(child)}).`);
      }
      const canRename = match && !base.has(part) && !side.has(match) && !aligned.has(match);
      aligned.set(canRename ? match : part, child);
    }
    return aligned;
  }

  element(
    base: Element | undefined, left: Element | undefined, right: Element | undefined,
    parent?: Location, alignedKey?: string,
  ): string {
    const node = left ?? right ?? base;
    if (!node || (same(base, left) && same(base, right))) return raw(left);
    const roles = this.metadata === "Rights";
    const external = this.metadata && Object.hasOwn(externalNamespaces, this.metadata);
    const canCreateCollection = roles ? node.tag.local === "object" && parent?.parent === "Rights" &&
      !!metadataMember(node, "Rights") : this.collection(node.tag.local) || (!this.metadata && !parent);
    if (!base && left && right && (left.children.length || right.children.length) &&
        node.tag.uri === (external ? externalNamespaces[this.metadata as ExternalMetadataKind]
          : roles ? rightsNamespace : this.metadata ? metadataNamespace : namespace) &&
        left.attributes === right.attributes &&
        left.tag.name === right.tag.name && left.tag.uri === right.tag.uri &&
        canCreateCollection &&
        !left.gaps.some((gap) => gap.trim()) && !right.gaps.some((gap) => gap.trim())) {
      // Both sides created the same container. Its members have no common version.
      base = { ...left, children: [], gaps: [""], signature: "" };
    }
    const part = alignedKey ?? this.memberKey(node, parent?.parent ?? "");
    const nodes: Versions<Element | undefined> = [base, left, right];
    const subject = node.tag.uri === namespace && nodes.some((item) => item?.tag.attributes.id)
      ? {
        kind: node.tag.local,
        names: nodes.map((item) => item?.tag.attributes.name?.value ?? null) as Versions<string | null>,
        ids: nodes.map((item) => item?.tag.attributes.id?.value ?? null) as Versions<string | null>,
      } : parent?.subject;
    const section = roles && parent?.parent === "Rights"
      ? node.tag.local === "object" ? ["Объекты"]
        : node.tag.local === "restrictionTemplate" ? ["Шаблоны ограничений"] : []
      : this.metadata === compositionRoot && parent?.parent === compositionRoot ?
        [({ parameter: "Параметры", settingsVariant: "Варианты настроек", dataSet: "Наборы данных" } as Record<string, string>)[node.tag.local] ?? "Свойства"] : [];
    const location: Location = {
      keys: [...parent?.keys ?? [], part],
      labels: [...parent?.labels ?? [], ...section, this.title(node, parent?.parent ?? "")],
      parent: node.tag.local,
      subject,
    };
    const namedChildren = nodes.map((version) =>
      new Map(version?.children.map((child) => [this.memberKey(child, node.tag.local), child] as const)));
    const kind = !base ? "add" : !left || !right ? "remove" : "edit";
    const typeDescription = node.tag.uri === namespace && node.tag.local === "Type" &&
      (parent?.parent === "Attribute" || parent?.parent === "Parameter");
    const atomicRight = roles && node.tag.uri === rightsNamespace &&
      (["restrictionByCondition", "restrictionTemplate"].includes(node.tag.local) || node.tag.local === "right" &&
        (!base || !left || !right || childText(base, "value") !== childText(left, "value") ||
          childText(base, "value") !== childText(right, "value") || overlappingRestrictionChanges(base, left, right)));
    const atomicExternal = external && node.tag.uri === externalNamespace &&
      (node.tag.local === "Schedule" || node.tag.local === "AdditionalIndex" ||
        (node.tag.local === "Command" && parent?.parent === "CommandsPlacement") ||
        (node.tag.local === "Item" && parent?.parent === "ExchangePlanContent"));
    const atomicComposition = this.metadata === compositionRoot && parent?.parent === compositionRoot &&
      ["parameter", "settingsVariant"].includes(node.tag.local);
    const atomicObject = this.objectMetadata && node.tag.uri === metadataNamespace &&
      (node.tag.local === "InternalInfo" || parent?.parent === "Properties" &&
        (node.tag.local === "Type" || this.metadata === "EventSubscription" && node.tag.local === "Source"));
    const atomicMembership = this.metadata === "CommonAttribute" && node.tag.uri === readableNamespace &&
      node.tag.local === "Item" && parent?.parent === "Content";
    if (!base || !left || !right || typeDescription || atomicRight || atomicExternal || atomicComposition || atomicObject ||
        atomicMembership || node.opaque || !nodes.some((item) => item?.children.length) ||
        nodes.some((item, index) => item && (item.tag.name !== node.tag.name || item.tag.uri !== node.tag.uri ||
          item.gaps.some((gap) => gap.trim()) ||
          namedChildren[index].size !== item.children.length))) {
      const properties: FormProperty[] = [];
      if (nodes.some((item) => item?.children.length || Object.keys(item?.tag.attributes ?? {}).length)) {
        describeProperties(nodes, [], properties, (child) => this.title(child, node.tag.local));
      }
      return raw(this.select(nodes, same, summary, location, kind, properties, roles || !!external || atomicObject || atomicMembership));
    }

    const headerFields = attributeChanges(nodes, []);
    const singleField = headerFields.length === 1 ? headerFields[0] : undefined;
    const metadata: Location = {
      ...location, keys: [...location.keys, "@attributes"], labels: [...location.labels, singleField?.path[0] ?? "Атрибуты XML"],
    };
    const header = this.select([base, left, right], (a, b) => a.attributes === b.attributes,
      (item) => singleField ? singleField.values[nodes.indexOf(item)] : item.source.slice(item.start, item.openEnd),
      metadata, "edit", singleField ? undefined : headerFields);
    const [original, leftChildren, rightChildren] = namedChildren;
    const controls = node.tag.local === "ChildItems" && node.tag.uri === namespace;
    const current = controls ? this.alignControls(original, leftChildren, location) : leftChildren;
    const incoming = controls ? this.alignControls(original, rightChildren, location) : rightChildren;
    const keys = new Set([...current.keys(), ...incoming.keys(), ...original.keys()]);
    const merged = new Map<string, string>();
    for (const part of keys) {
      const value = this.element(original.get(part), current.get(part), incoming.get(part), location, part);
      if (value) merged.set(part, value);
    }
    const order = this.order(original, current, incoming, merged, location);
    if (same(base, right) || same(left, right)) return raw(left);
    if (same(base, left)) return raw(right);
    const namespaceBindings = (item: Element): string => JSON.stringify(Object.entries(item.tag.attributes)
      .filter(([attribute]) => attribute === "xmlns" || attribute.startsWith("xmlns:"))
      .map(([attribute, binding]) => [attribute, binding.value]).sort());
    if (namespaceBindings(left) !== namespaceBindings(right)) {
      this.changes.push({
        id: JSON.stringify([...location.keys, "@namespaces"]), path: [...location.labels, "Пространства имён"],
        origin: "conflict", kind: "edit", values: [namespaceBindings(base), namespaceBindings(left), namespaceBindings(right)],
      });
    }

    const leading = new Map([...current.keys()].map((part, index) => [part, left.gaps[index]]));
    const spacing = left.children.length ? left.gaps[0] : right.children.length ? right.gaps[0] : "";
    const open = header.source.slice(header.start, header.openEnd);
    if (!order.length && header.tag.isSelfClosing) return open;
    return open.replace(/\s*\/>$/, ">")
      + order.map((part) => (leading.get(part) ?? spacing) + merged.get(part)).join("")
      + (left.gaps.at(-1) ?? "")
      + (header.tag.isSelfClosing ? `</${header.tag.name}>` : header.source.slice(header.closeStart, header.end));
  }

  private order(
    base: Map<string, Element>, left: Map<string, Element>, right: Map<string, Element>,
    merged: Map<string, string>, location: Location,
  ): string[] {
    const common = [...base.keys()].filter((key) => left.has(key) && right.has(key) && merged.has(key));
    const retained = new Set(common);
    const l = [...left.keys()].filter((key) => retained.has(key));
    const r = [...right.keys()].filter((key) => retained.has(key));
    const orderLocation = { ...location, keys: [...location.keys, "@order"], labels: [...location.labels, "Порядок элементов"] };
    const renderOrder = (keys: string[]): string => keys.map((key) =>
      this.title((left.get(key) ?? right.get(key))!, location.parent)).join(", ");
    const requireOrderReview = this.metadata === "CommandInterface" &&
      ["CommandsOrder", "GroupsOrder", "SubsystemsOrder"].includes(location.parent) ||
      this.metadata === "HomePageWorkArea" && pageColumns.has(location.parent) ||
      this.metadata === "PredefinedData" && ["PredefinedData", "ChildItems"].includes(location.parent) ||
      this.objectMetadata && location.parent === "ChildObjects";
    const chosen = this.select([common, l, r], sameOrder, renderOrder, orderLocation, "edit", undefined, requireOrderReview);
    if (!this.collection(location.parent)) {
      const positions = new Set<string | undefined>();
      let anchor: string | undefined;
      for (const part of left.keys()) {
        if (retained.has(part)) anchor = part;
        else if (!base.has(part) && !right.has(part)) positions.add(anchor);
      }
      anchor = undefined;
      for (const part of right.keys()) {
        if (retained.has(part)) anchor = part;
        else if (!base.has(part) && !left.has(part) && positions.has(anchor)) {
          this.changes.push({
            id: JSON.stringify([...location.keys, "@schema-order"]),
            path: [...location.labels, "Порядок новых свойств"],
            origin: "conflict", kind: "edit",
            values: [null, renderOrder([...left.keys()]), renderOrder([...right.keys()])],
          });
          break;
        }
      }
    }
    const first = chosen === r ? right : left;
    const second = chosen === r ? left : right;
    const result = [...first.keys()].filter((key) => merged.has(key));
    const other = [...second.keys()].filter((key) => merged.has(key));
    const placed = new Set(result);
    const nextAnchor = new Array<string | undefined>(other.length);
    let upcoming: string | undefined;
    for (let index = other.length - 1; index >= 0; index--) {
      nextAnchor[index] = upcoming;
      if (placed.has(other[index])) upcoming = other[index];
    }
    let previous: string | undefined;
    let ambiguous = false;
    for (const [index, part] of other.entries()) {
      if (!placed.has(part)) {
        const next = nextAnchor[index];
        const from = previous ? result.indexOf(previous) + 1 : 0;
        const to = next ? result.indexOf(next) : result.length;
        if (from > to) ambiguous = true;
        result.splice(from > to ? from : to, 0, part);
        placed.add(part);
      }
      previous = part;
    }
    if (ambiguous) {
      this.changes.push({
        id: JSON.stringify([...location.keys, "@placement"]), path: [...location.labels, "Позиция добавленных элементов"],
        origin: "conflict", kind: "edit", values: [null, renderOrder([...left.keys()]), renderOrder([...right.keys()])],
      });
    }
    if (this.metadata === compositionRoot && location.parent === compositionRoot) {
      const rank = (key: string): number => compositionOrder.indexOf((left.get(key) ?? right.get(key))!.tag.local);
      if (result.every((key) => rank(key) >= 0)) result.sort((a, b) => rank(a) - rank(b));
    }
    return result;
  }
}

function visit(node: Element | undefined, callback: (node: Element, parent?: Element) => void, parent?: Element): void {
  if (!node) return;
  callback(node, parent);
  for (const child of node.children) visit(child, callback, node);
}

function isControl(node: Element, parent?: Element): boolean {
  return node.tag.uri === namespace && (
    parent?.tag.local === "ChildItems" ||
    /^(AutoCommandBar|ContextMenu|ExtendedTooltip|SearchControlAddition|SearchStringAddition|ViewStatusAddition)$/.test(node.tag.local)
  );
}

function idScope(node: Element, parent?: Element): string | undefined {
  if (node.tag.uri !== namespace) return undefined;
  if (isControl(node, parent)) return "элементы";
  if (parent?.tag.uri !== namespace) return undefined;
  if (parent.tag.local === "Attributes" && node.tag.local === "Attribute") return "реквизиты";
  if (parent.tag.local === "Commands" && node.tag.local === "Command") return "команды";
  if (parent.tag.local === "Parameters" && node.tag.local === "Parameter") return "параметры";
  return undefined;
}

function assignIncomingIds(
  xml: string, result: Element, base: Element | undefined, left: Element, right: Element,
): string {
  const priorNames = new Set<string>();
  const incomingIds = new Set<string>();
  const usedByScope = new Map<string, Set<number>>();
  for (const source of [base, left, right]) visit(source, (node, parent) => {
    const scope = idScope(node, parent);
    if (!scope) return;
    const id = node.tag.attributes.id?.value;
    if (id && /^\d+$/.test(id)) {
      const ids = usedByScope.get(scope) ?? new Set<number>();
      ids.add(Number(id));
      usedByScope.set(scope, ids);
    }
    const nodeName = name(node);
    if (!nodeName) return;
    const identity = JSON.stringify([scope, nodeName]);
    if (source !== right) {
      priorNames.add(identity);
    } else if (scope !== "параметры" && !priorNames.has(identity)) {
      incomingIds.add(JSON.stringify([scope, nodeName, id]));
    }
  });
  const grouped = new Map<string, { scope: string; id: string; nodes: Element[] }>();
  const nextByScope = new Map<string, number>();
  visit(result, (node, parent) => {
    const id = node.tag.attributes.id?.value;
    const scope = idScope(node, parent);
    if (!scope || !id || !/^\d+$/.test(id)) return;
    const key = JSON.stringify([scope, id]);
    const group = grouped.get(key) ?? { scope, id, nodes: [] };
    group.nodes.push(node);
    grouped.set(key, group);
  });
  const edits: { start: number; end: number; replacement: string }[] = [];
  for (const { scope, id, nodes } of grouped.values()) {
    if (nodes.length < 2) continue;
    const additions = nodes.filter((node) => incomingIds.has(JSON.stringify([scope, name(node), id])));
    let next = nextByScope.get(scope) ?? 1;
    const used = usedByScope.get(scope)!;
    if (!additions.length || nodes.length - additions.length !== 1) continue;

    // Leave a collision alone if the incoming XML can refer to that numeric ID.
    // Scope includes arbitrary embedded properties that a form parser may not know.
    const token = new RegExp(`(?:^|[^\\p{L}\\p{N}_])${id}(?:$|[^\\p{L}\\p{N}_])`, "u");
    let referenced = false;
    visit(right, (node, parent) => {
      if (referenced) return;
      referenced = token.test(node.text) || Object.entries(node.tag.attributes).some(([key, attr]) =>
        key !== "name" && key !== "version" && key !== "xmlns" && !key.startsWith("xmlns:") &&
        (key !== "id" || !idScope(node, parent)) && token.test(attr.value));
    });
    if (referenced) continue;
    for (const node of additions) {
      while (used.has(next)) next++;
      if (next > 0x7fffffff) break;
      const assigned = String(next++);
      const replacement = xml.slice(node.start, node.openEnd).replace(
        /(\s)([^\s=]+)(\s*=\s*)(["'])([\s\S]*?)\4/g,
        (match, space: string, key: string, equals: string, quote: string) =>
          key === "id" ? `${space}id${equals}${quote}${assigned}${quote}` : match,
      );
      edits.push({ start: node.start, end: node.openEnd, replacement });
    }
    nextByScope.set(scope, next);
  }
  for (const { start, end, replacement } of edits.sort((a, b) => b.start - a.start)) {
    xml = xml.slice(0, start) + replacement + xml.slice(end);
  }
  return xml;
}

function validate(result: Element, sources: Element[]): string[] {
  const problems: string[] = [];
  const identifiers = new Map<string, string>();
  const knownAttributes = new Set<string>();
  const knownCommands = new Set<string>();
  const attributes = new Set<string>();
  const commands = new Set<string>();
  const controls = new Set<string>();
  const references: Element[] = [];
  for (const source of sources) {
    const rootAttributes = source.children.find((child) => child.tag.local === "Attributes");
    for (const attribute of rootAttributes?.children ?? []) knownAttributes.add(name(attribute));
    const rootCommands = source.children.find((child) => child.tag.local === "Commands");
    for (const command of rootCommands?.children ?? []) knownCommands.add(name(command));
  }
  visit(result, (node, parent) => {
    if (node.tag.uri !== namespace) return;
    if (node.tag.local === "Attribute" && parent?.tag.local === "Attributes" && result.children.includes(parent)) attributes.add(name(node));
    if (node.tag.local === "Command" && parent?.tag.local === "Commands" && result.children.includes(parent)) commands.add(name(node));
    if (node.tag.local === "DataPath" || node.tag.local === "CommandName") references.push(node);
    if (name(node) && isControl(node, parent)) {
      if (controls.has(name(node))) problems.push(`В форме несколько элементов с именем ${name(node)}.`);
      controls.add(name(node));
    }
    const id = node.tag.attributes.id?.value;
    if (!id || !/^\d+$/.test(id) || !name(node)) return;
    const scope = idScope(node, parent);
    if (!scope) return;
    const key = `${scope}:${id}`;
    const previous = identifiers.get(key);
    if (previous) problems.push(`Совпадает ID ${id} (${scope}): ${previous} и ${name(node)}.`);
    identifiers.set(key, name(node));
  });
  for (const reference of references) {
    const target = reference.text.trim();
    const attribute = target.split(".")[0];
    if (reference.tag.local === "DataPath" && knownAttributes.has(attribute) && !attributes.has(attribute)) {
      problems.push(`Путь к данным ${target} ссылается на удалённый реквизит ${attribute}.`);
    }
    const command = target.startsWith("Form.Command.") ? target.slice("Form.Command.".length) : undefined;
    if (reference.tag.local === "CommandName" && command && !commands.has(command) &&
        (knownCommands.has(command) || !result.children.some((node) => node.tag.local === "BaseForm"))) {
      problems.push(`Отсутствует команда формы ${target}.`);
    }
  }
  return [...new Set(problems)];
}

function validateRights(root: Element): string[] {
  const problems: string[] = [];
  const objects = root.children.filter((node) => node.tag.uri === rightsNamespace && node.tag.local === "object");
  for (const section of [root, ...objects]) {
    const keys = new Set<string>();
    for (const node of section.children) {
      if (node.tag.uri !== rightsNamespace) continue;
      const local = node.tag.local;
      const member = metadataMember(node, section.tag.local);
      if ((section === root && ["object", "restrictionTemplate"].includes(local) ||
          section !== root && local === "right") && (!member ||
            node.children.filter((child) => child.tag.uri === rightsNamespace && child.tag.local === "name").length !== 1)) {
        problems.push(`Нет однозначного имени записи ${local} в правах роли.`);
      }
      if (section !== root && local === "right") {
        const values = node.children.filter((child) => child.tag.uri === rightsNamespace && child.tag.local === "value");
        if (values.length !== 1 || !/^(?:true|false|0|1)$/.test(values[0].text.trim())) {
          problems.push(`Нет однозначного значения права ${member ?? local}.`);
        }
      }
      if (member === undefined && !(section === root && roleFlags.has(local))) continue;
      const key = `${local}:${member?.toLowerCase() ?? ""}`;
      if (keys.has(key)) problems.push(`Повтор записи ${member ?? metadataLabels[local]} в правах роли.`);
      keys.add(key);
    }
  }
  return problems;
}

function rolePolicyProblems(base: Element | undefined, left: Element | undefined, right: Element | undefined): string[] {
  if (!base || !left || !right) return [];
  const entries = (root: Element, types: Set<string>): string[] => root.children
    .filter((child) => child.tag.uri === rightsNamespace && types.has(child.tag.local))
    .map((child) => child.signature).sort();
  if (sameOrder(entries(left, roleFlags), entries(right, roleFlags))) return [];
  const altered = (side: Element, types: Set<string>): boolean => !sameOrder(entries(base, types), entries(side, types));
  const assignments = new Set(["object", "restrictionTemplate"]);
  if ((altered(left, roleFlags) && altered(right, assignments)) ||
      (altered(right, roleFlags) && altered(left, assignments))) {
    return ["Одна сторона изменила общие настройки роли, другая изменила права или ограничения. Проверьте совместное действие правок."];
  }
  return [];
}

function registerPolicyProblem(
  kind: "InformationRegister" | "AccumulationRegister", base: Element, left: Element, right: Element, result: Element,
): string | undefined {
  const information = kind === "InformationRegister";
  const modeNames = information ? ["InformationRegisterPeriodicity", "WriteMode"] : ["RegisterType"];
  const structure = (root: Element): [modes: string, fields: string] => {
    const object = root.children[0];
    const properties = object.children.find((child) => child.tag.uri === metadataNamespace && child.tag.local === "Properties");
    const members = object.children.find((child) => child.tag.uri === metadataNamespace && child.tag.local === "ChildObjects");
    const modes = modeNames.map((name) => properties && childText(properties, name));
    const fields = members?.children.filter((child) => child.tag.uri === metadataNamespace &&
      (child.tag.local === "Dimension" || (!information && child.tag.local === "Resource"))).map((child) => {
      const properties = child.children.find((entry) => entry.tag.uri === metadataNamespace && entry.tag.local === "Properties");
      const type = properties?.children.find((entry) => entry.tag.uri === metadataNamespace && entry.tag.local === "Type");
      return [child.tag.local, child.tag.attributes.uuid?.value.toLowerCase(), properties && childText(properties, "Name"),
        type?.signature, !information && properties && childText(properties, "UseInTotals")];
    });
    return [JSON.stringify(modes), JSON.stringify(fields ?? [])];
  };
  const [original, main, incoming, merged] = [base, left, right, result].map(structure);
  if (sameOrder(original, main) || sameOrder(original, incoming) ||
      sameOrder(merged, main) || sameOrder(merged, incoming)) return;
  if (information) {
    return "Обе стороны изменили структуру ключа записи. Проверьте сочетание измерений, периодичности и режима записи.";
  }
  if ((main[0] !== original[0] && incoming[1] !== original[1]) ||
      (incoming[0] !== original[0] && main[1] !== original[1])) {
    return "Изменение вида регистра пересекается с правками измерений или ресурсов. Проверьте их совместное действие.";
  }
  return undefined;
}

function combinedCharacteristicSettings(base: Element, left: Element, right: Element, result: Element): boolean {
  const settings = (root: Element): string => {
    const properties = root.children[0].children.find((child) =>
      child.tag.uri === metadataNamespace && child.tag.local === "Properties");
    const type = properties?.children.find((child) => child.tag.uri === metadataNamespace && child.tag.local === "Type");
    return JSON.stringify([type?.signature, properties && childText(properties, "CharacteristicExtValues")]);
  };
  const [original, main, incoming, merged] = [base, left, right, result].map(settings);
  return original !== main && original !== incoming && merged !== main && merged !== incoming;
}

function mergeSettings(root: Element, fields: readonly string[]): string[] {
  const properties = root.children[0].children.find((node) =>
    node.tag.uri === metadataNamespace && node.tag.local === "Properties");
  return fields.map((field) => properties?.children.find((node) =>
    node.tag.uri === metadataNamespace && node.tag.local === field)?.signature ?? "");
}

function linkedMetadataProblem(
  kind: "EventSubscription" | "CommonAttribute", base: Element, left: Element, right: Element, result: Element,
): string | undefined {
  const event = kind === "EventSubscription";
  const fields = event ? subscriptionSettings : separationSettings;
  const [original, main, incoming] = [base, left, right].map((root) => mergeSettings(root, fields));
  const mainChanged = !sameOrder(original, main);
  const incomingChanged = !sameOrder(original, incoming);
  if (event) {
    return mainChanged && incomingChanged && !sameOrder(main, incoming)
      ? "Обе стороны по-разному изменили связку источника, события и обработчика подписки." : undefined;
  }
  if (mainChanged && incomingChanged && !sameOrder(main, incoming)) {
    return "Обе стороны по-разному изменили настройки разделения данных общего реквизита.";
  }
  if (mainChanged || incomingChanged) {
    const dependencies = ["Content", "AutoUse", "Type"];
    const baseline = mergeSettings(base, dependencies);
    if ((mainChanged && !sameOrder(baseline, mergeSettings(right, dependencies))) ||
        (incomingChanged && !sameOrder(baseline, mergeSettings(left, dependencies)))) {
      const combined = [...fields, ...dependencies];
      const merged = mergeSettings(result, combined);
      if (!sameOrder(merged, mergeSettings(left, combined)) && !sameOrder(merged, mergeSettings(right, combined))) {
        return "Изменение разделения данных пересекается с правками состава, типа или автоиспользования общего реквизита.";
      }
    }
  }
  return undefined;
}

function accountingMembers(object: Element, kinds: readonly string[]): Element[] {
  const children = object.children.find((node) => node.tag.uri === metadataNamespace && node.tag.local === "ChildObjects");
  return children?.children.filter((item) => item.tag.uri === metadataNamespace && kinds.includes(item.tag.local)) ?? [];
}

function accountingMergeProblems(
  kind: "AccountingRegister" | "ChartOfAccounts", base: Element, left: Element, right: Element, result: Element,
): string[] {
  const register = kind === "AccountingRegister";
  const bindings = register ? ["Type", "Balance", ...accountingFlagKinds] : ["Type"];
  const settings = register ? ["ChartOfAccounts", "Correspondence"] : ["ExtDimensionTypes", "MaxExtDimensionCount"];
  const kinds = register ? ["Dimension", "Resource"] : ["ExtDimensionAccountingFlag"];
  const versions = [base, left, right, result].map((root) => {
    const members = accountingMembers(root.children[0], kinds);
    const fields = new Map(members.map((item) => {
      const properties = item.children.find((node) => node.tag.uri === metadataNamespace && node.tag.local === "Properties");
      const key = JSON.stringify([item.tag.local, item.tag.attributes.uuid?.value.toLowerCase()]);
      const values = bindings.map((name) => properties?.children.find((node) =>
        node.tag.uri === metadataNamespace && node.tag.local === name)?.signature ?? "");
      return [key, { values, name: objectChildName(item) }];
    }));
    return { settings: mergeSettings(root, settings), fields, structure: JSON.stringify([...fields]) };
  });
  const [original, main, incoming, merged] = versions;
  const mainSettings = !sameOrder(original.settings, main.settings);
  const incomingSettings = !sameOrder(original.settings, incoming.settings);
  const novel = (side: typeof main): boolean =>
    !sameOrder(side.settings, merged.settings) || side.structure !== merged.structure;
  const conflictingSettings = mainSettings && incomingSettings && !sameOrder(main.settings, incoming.settings);
  const linkedChanges = mainSettings && original.structure !== incoming.structure ||
    incomingSettings && original.structure !== main.structure;
  const problems: string[] = [];
  if ((conflictingSettings || linkedChanges) && novel(main) && novel(incoming)) {
    problems.push(register
      ? "Смена плана счетов или корреспонденции пересекается с правками настроек регистра, измерений или ресурсов."
      : "Изменения настроек субконто пересекаются с правками другого участника слияния.");
  }
  if (register) {
    for (const [key, field] of merged.fields) {
      const before = original.fields.get(key)?.values;
      const ours = main.fields.get(key)?.values;
      const theirs = incoming.fields.get(key)?.values;
      if (before && ours && theirs && !sameOrder(before, ours) && !sameOrder(before, theirs) &&
          !sameOrder(field.values, ours) && !sameOrder(field.values, theirs)) {
        problems.push(`Проверьте сочетание типа, балансового признака и признаков учёта поля ${field.name ?? ""}.`.trim());
      }
    }
  }
  return problems;
}

function validateMetadata(root: Element): string[] {
  if (root.tag.uri === rightsNamespace) return validateRights(root);
  if (root.tag.uri === compositionNamespace) return validateDataComposition(root);
  if (root.tag.uri !== metadataNamespace) return validateExternal(root);
  const problems: string[] = [];
  const object = root.children[0];
  const properties = object.children.find((child) => child.tag.uri === metadataNamespace && child.tag.local === "Properties");
  if (objectMetadataKinds.has(object.tag.local)) {
    if (object.tag.local === "AccountingRegister") {
      const chart = properties && childText(properties, "ChartOfAccounts");
      if (!chart || !/^ChartOfAccounts\.[\p{L}\p{N}_]+$/iu.test(chart)) {
        problems.push("Укажите план счетов регистра бухгалтерии.");
      } else {
        for (const field of accountingMembers(object, ["Dimension", "Resource"])) {
          const props = field.children.find((node) => node.tag.uri === metadataNamespace && node.tag.local === "Properties");
          if (!props) continue;
          for (const kind of accountingFlagKinds) {
            const reference = childText(props, kind);
            if (!reference) continue;
            const prefix = `${chart}.${kind}.`.toLowerCase();
            if (!reference.toLowerCase().startsWith(prefix) || !/^[\p{L}\p{N}_]+$/u.test(reference.slice(prefix.length))) {
              problems.push(`Ссылка ${reference} должна указывать на ${metadataLabels[kind].toLowerCase()} плана ${chart}.`);
            }
          }
        }
      }
    }
    if (object.tag.local === "ExchangePlan" && properties && ["true", "1"].includes(childText(properties, "IncludeConfigurationExtensions") ?? "") &&
        !["true", "1"].includes(childText(properties, "DistributedInfoBase") ?? "")) {
      problems.push("Включение расширений конфигурации требует распределённой информационной базы.");
    }
    const uuidPattern = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;
    if (!uuidPattern.test(object.tag.attributes.uuid?.value ?? "")) problems.push("У объекта отсутствует корректный UUID.");
    if (object.tag.local === "EventSubscription" || object.tag.local === "CommonAttribute") {
      const event = object.tag.local === "EventSubscription";
      const sectionName = event ? "Source" : "Content";
      const fields = properties?.children.filter((field) => field.tag.uri === metadataNamespace) ?? [];
      const sections = fields.filter((field) => field.tag.local === sectionName);
      if (event) {
        for (const field of subscriptionSettings.slice(1)) {
          if (fields.filter((node) => node.tag.local === field).length !== 1 || !properties || !childText(properties, field)) {
            problems.push(`Укажите одно значение свойства «${metadataLabels[field]}» подписки.`);
          }
        }
        if (sections.length !== 1 || !sections[0].children.length) problems.push("Укажите источник подписки.");
      } else if (sections.length > 1) {
        problems.push("Повтор раздела состава общего реквизита.");
      }
      const seen = new Set<string>();
      for (const member of sections.flatMap((section) => section.children)) {
        const valid = event ? member.tag.uri === coreNamespace && ["Type", "TypeSet"].includes(member.tag.local)
          : member.tag.uri === readableNamespace && member.tag.local === "Item" &&
            member.children.filter((field) => field.tag.uri === readableNamespace && field.tag.local === "Metadata").length === 1;
        const reference = valid ? metadataMember(member, sectionName) : undefined;
        if (!reference) {
          problems.push(event ? "Некорректная ссылка в источнике подписки." : "Некорректная ссылка в составе общего реквизита.");
          continue;
        }
        const identity = `${member.tag.local}:${reference.toLowerCase()}`;
        if (seen.has(identity)) {
          problems.push(event ? `Повтор источника подписки ${reference}.` : `Повтор объекта в составе общего реквизита ${reference}.`);
        }
        seen.add(identity);
      }
    }
    const visitMembers = (owner: Element, ownerPath: string): void => {
      const members = owner.children.find((child) => child.tag.local === "ChildObjects" && child.tag.uri === metadataNamespace);
      const names = new Set<string>();
      const ids = new Set<string>();
      for (const member of members?.children ?? []) {
        if (member.tag.uri !== metadataNamespace) continue;
        const kind = member.tag.local;
        const inline = objectChild(member, "ChildObjects");
        const memberName = inline ? objectChildName(member) : metadataMember(member, "ChildObjects");
        const location = `${ownerPath} / ${memberName ?? kind}`;
        if (inline) {
          const uuid = member.tag.attributes.uuid?.value.toLowerCase() ?? "";
          if (!uuidPattern.test(uuid)) problems.push(`Отсутствует корректный UUID (${location}).`);
          else if (ids.has(uuid)) problems.push(`Повтор UUID ${uuid} (${location}).`);
          ids.add(uuid);
          if (!memberName) problems.push(`Отсутствует имя (${location}).`);
        }
        if (memberName) {
          // Record fields share a property namespace across kinds.
          const scope = objectFieldKinds.has(kind) ? "Attribute" : kind;
          const key = `${scope}:${memberName.toLowerCase()}`;
          if (names.has(key)) problems.push(`Дублируется имя ${memberName} (${ownerPath}).`);
          names.add(key);
        }
        if (kind === "TabularSection") visitMembers(member, location);
      }
    };
    visitMembers(object, metadataLabels[object.tag.local]);
    return problems;
  }
  for (const section of [...object.children, ...properties?.children ?? []]) {
    const parent = section.tag.local;
    if (section.tag.uri !== metadataNamespace || !metadataCollections.has(parent)) continue;
    const keys = new Set<string>();
    for (const node of section.children) {
      const member = metadataMember(node, parent);
      if (member === undefined) continue;
      const key = `${node.tag.uri}:${node.tag.local}:${member.toLowerCase()}`;
      if (keys.has(key)) problems.push(`Повтор записи ${member} (${metadataLabels[parent]}).`);
      keys.add(key);
    }
  }
  return problems;
}

function validateDataComposition(root: Element): string[] {
  const problems: string[] = [];
  const walk = (section: Element): void => {
    const keys = new Set<string>();
    for (const child of section.children) {
      if (child.tag.uri !== compositionNamespace || child.opaque) continue;
      const local = child.tag.local;
      if (compositionRecords.has(local) || local === "item") {
        const member = metadataMember(child, section.tag.local);
        const key = JSON.stringify([local, member?.toLowerCase()]);
        if (!member) problems.push(`Отсутствует имя записи СКД (${metadataLabels[local] ?? local}).`);
        else if (keys.has(key)) problems.push(`Повтор записи СКД ${member} (${metadataLabels[local] ?? local}).`);
        keys.add(key);
      }
      if (local === "dataSet" || local === "item") walk(child);
    }
  };
  walk(root);
  return problems;
}

function validateExternal(root: Element): string[] {
  const problems: string[] = [];
  const predefinedIds = new Set<string>();
  const predefinedNames = new Set<string>();
  const pageForms = new Set<string>();
  const walk = (section: Element): void => {
    const keys = new Set<string>();
    for (const child of section.children) {
      const member = metadataMember(child, section.tag.local);
      const predefined = child.tag.uri === predefinedNamespace && child.tag.local === "Item";
      const sharedKeys = predefined ? predefinedIds
        : root.tag.local === "HomePageWorkArea" && pageColumns.has(section.tag.local) ? pageForms : keys;
      if (member !== undefined) {
        const key = `${child.tag.uri}:${child.tag.local}:${member.toLowerCase()}`;
        if (sharedKeys.has(key)) problems.push(`Повтор записи ${name(child) || member} (${metadataLabels[section.tag.local] ?? section.tag.local}).`);
        sharedKeys.add(key);
      }
      const predefinedName = predefined ? childText(child, "Name") : undefined;
      if (predefinedName) {
        const key = predefinedName.toLowerCase();
        if (predefinedNames.has(key)) problems.push(`Повтор имени предопределённого элемента ${predefinedName}.`);
        predefinedNames.add(key);
      }
      walk(child);
    }
  };
  walk(root);
  return problems;
}

export function planManagedForm(
  baseXml: string | null, leftXml: string | null, rightXml: string | null,
  mode: FormMergeMode = "merge-main",
): FormMergePlan {
  return planXml(baseXml, leftXml, rightXml, mode);
}

export function planMetadataXml(
  kind: MetadataMergeKind, baseXml: string | null, leftXml: string | null, rightXml: string | null,
  mode: FormMergeMode = "merge-main",
): FormMergePlan {
  return planXml(baseXml, leftXml, rightXml, mode, kind);
}

function planXml(
  baseXml: string | null, leftXml: string | null, rightXml: string | null, mode: FormMergeMode,
  metadata?: MetadataMergeKind,
): FormMergePlan {
  const base = parse(baseXml, metadata);
  const left = parse(leftXml, metadata);
  const right = parse(rightXml, metadata);
  const priority = mode === "merge-incoming" || mode === "take-incoming" ? "right" : "left";
  const merge = new Merge(priority, metadata);
  const value = merge.element(base, left, right);
  const missing = metadata ? "Выбранная версия не содержит XML метаданных." : "Выбранная версия не содержит Form.xml.";
  if (mode === "take-main" || mode === "take-incoming") {
    const source = priority === "left" ? left : right;
    return {
      xml: source?.source ?? null,
      changes: merge.changes,
      problems: source ? (metadata ? validateMetadata(source) : validate(source, [source])) : [missing],
    };
  }
  const envelope = left ?? right ?? base;
  let xml = value && envelope ? envelope.source.slice(0, envelope.start) + value + envelope.source.slice(envelope.end) : null;
  const candidates = [base, left, right].filter((source): source is Element => !!source);
  try {
    let result = parse(xml, metadata);
    if (!metadata && xml && result && left && right) {
      const renumbered = assignIncomingIds(xml, result, base, left, right);
      if (xml !== renumbered) {
        xml = renumbered;
        result = parse(xml);
      }
    }
    const problems = metadata ? candidates.flatMap(validateMetadata) : [];
    if (metadata === "Rights") problems.push(...rolePolicyProblems(base, left, right));
    else if (metadata && candidates[0]?.tag.uri === metadataNamespace &&
        new Set(candidates.map((source) => source.children[0].tag.attributes.uuid?.value.toLowerCase()).filter(Boolean)).size > 1) {
      problems.push("Версии содержат разные UUID объекта. Проверьте соответствие объектов.");
    }
    if (result) {
      problems.push(...(metadata ? validateMetadata(result) : validate(result, candidates)));
      if ((metadata === "InformationRegister" || metadata === "AccumulationRegister") && base && left && right) {
        const problem = registerPolicyProblem(metadata, base, left, right, result);
        if (problem) problems.push(problem);
      }
      if (metadata === "ChartOfCharacteristicTypes" && base && left && right &&
          combinedCharacteristicSettings(base, left, right, result)) {
        problems.push("Обе стороны изменили настройки значений характеристик. Проверьте сочетание типа и справочника дополнительных значений.");
      }
      if ((metadata === "EventSubscription" || metadata === "CommonAttribute") && base && left && right) {
        const problem = linkedMetadataProblem(metadata, base, left, right, result);
        if (problem) problems.push(problem);
      }
      if ((metadata === "AccountingRegister" || metadata === "ChartOfAccounts") && base && left && right) {
        problems.push(...accountingMergeProblems(metadata, base, left, right, result));
      }
    }
    else problems.push(metadata ? "Результат удаляет XML метаданных." : "Результат удаляет файл формы.");
    return { xml, changes: merge.changes, problems: [...new Set([...merge.problems, ...problems])] };
  } catch {
    const structure = metadata ? "структуру метаданных" : "структуру формы";
    return { xml: null, changes: merge.changes, problems: [`Объединённый XML нарушает ${structure} или пространства имён.`] };
  }
}
