import assert from "node:assert/strict";
import test from "node:test";

import { ConfigurationFiles, ConfigurationNode, loadConfigurationTree } from "../src/configurationTreeModel";

const ns = "http://v8.1c.ru/8.3/MDClasses";

function xml(kind: string, properties: string, children = ""): string {
  return `\ufeff<?xml version="1.0"?><md:MetaDataObject xmlns:md="${ns}">
    <md:${kind}><Properties>${properties}</Properties><ChildObjects>${children}</ChildObjects></md:${kind}>
  </md:MetaDataObject>\n`;
}

test("retains configuration and inline UUIDs and reads a file object's UUID lazily", async () => {
  const configId = "a0000000-0000-0000-0000-000000000001";
  const catalogId = "b0000000-0000-0000-0000-000000000002";
  const attributeId = "c0000000-0000-0000-0000-000000000003";
  const { files, reads } = exportFiles({
    "Configuration.xml": xml("Configuration", "<Name>Тест</Name>", "<Catalog>Номенклатура</Catalog>")
      .replace("<md:Configuration>", `<md:Configuration uuid="${configId}">`),
    "Catalogs/Номенклатура.xml": xml("Catalog", "<Name>Номенклатура</Name>",
      `<Attribute uuid="${attributeId}"><Properties><Name>Код</Name></Properties></Attribute>`)
      .replace("<md:Catalog>", `<md:Catalog uuid="${catalogId.toUpperCase()}">`),
  });
  const root = await loadConfigurationTree(files, "test");
  assert.ok(root);
  assert.equal(root.uuid, configId);
  const catalog = await branch(await branch(root, "Справочники"), "Номенклатура");
  assert.deepEqual(reads, ["Configuration.xml"]);
  assert.equal(await catalog.readUuid?.(), catalogId);
  const attribute = await branch(await branch(catalog, "Реквизиты"), "Код");
  assert.equal(attribute.uuid, attributeId);
});

function exportFiles(texts: Record<string, string>, paths: string[] = []) {
  const reads: string[] = [];
  const files: ConfigurationFiles = {
    async readText(path) {
      reads.push(path);
      return texts[path];
    },
    async readDirectory(path) {
      const entries = new Map<string, boolean>();
      for (const entry of paths) {
        const prefix = `${path}/`;
        if (entry.startsWith(prefix)) {
          const [name, child] = entry.slice(prefix.length).split("/");
          entries.set(name, child !== undefined);
        }
      }
      return Array.from(entries, ([name, directory]) => ({ name, directory }));
    },
  };
  return { files, reads };
}

async function branch(node: ConfigurationNode, label: string): Promise<ConfigurationNode> {
  const result = (await node.children?.())?.find((item) => item.label === label);
  assert.ok(result, `Expected ${label} under ${node.label}`);
  return result;
}

test("builds lazy branches in Designer order, with module actions and both form formats", async () => {
  const managerPath = "Catalogs/Тест/Ext/ManagerModule.bsl";
  const objectPath = "Catalogs/Тест/Ext/ObjectModule.bsl";
  const ordinaryPath = "Catalogs/Тест/Forms/Обычная/Ext/Form.bin";
  const splitPath = "Catalogs/Тест/Forms/Раздельная/Ext/module.bsl";
  const splitBinary = "Catalogs/Тест/Forms/Раздельная/Ext/Form.bin";
  const prettyPath = "Catalogs/Тест/Forms/Pretty/Ext/form.prettydata";
  const prettyModule = "Catalogs/Тест/Forms/Pretty/Ext/module.bsl";
  const namedPath = "Catalogs/Тест/Forms/Named/Ext/Form.xml";
  const managedPath = "Catalogs/Тест/Forms/Управляемая/Ext/Form.xml";
  const formModule = "Catalogs/Тест/Forms/Управляемая/Ext/Form/Module.bsl";
  const { files, reads } = exportFiles({
    "Configuration.xml": xml("Configuration", "<Name>Основа</Name><ConfigurationExtensionCompatibilityMode>Version8_5_1</ConfigurationExtensionCompatibilityMode>",
      "<Sequence>Отгрузка</Sequence><Document>Продажа</Document><CommonModule>Сервер</CommonModule><Catalog>Тест</Catalog><Catalog>А</Catalog>"),
    "Catalogs/Тест.xml": xml("Catalog", "<Name>Тест</Name>", `
      <Form>Обычная</Form><Form>Раздельная</Form><Form>Управляемая</Form><Form>Pretty</Form><Form>Named</Form>
      <TabularSection><Properties><Name>Товары</Name></Properties><ChildObjects>
        <Attribute><Properties><Name>Код</Name></Properties></Attribute>
      </ChildObjects></TabularSection>`),
    [namedPath]: '<Form ordinaryFormVersion="2.1"/>',
  }, [managerPath, objectPath, ordinaryPath, splitPath, splitBinary, managedPath, formModule, prettyPath, prettyModule, namedPath]);

  const root = await loadConfigurationTree(files, "base");
  assert.ok(root);
  assert.equal(root.label, "Основа");
  assert.equal(root.kind, "configuration");
  assert.deepEqual((await root.children?.())?.slice(0, 4).map(({ label }) => label), [
    "Общие", "Константы", "Справочники", "Документы",
  ]);
  assert.equal((await branch(root, "Константы")).children, undefined);
  const documents = await branch(root, "Документы");
  assert.deepEqual((await documents.children?.())?.map(({ label }) => label), ["Нумераторы", "Последовательности", "Продажа"]);
  const catalogs = await branch(root, "Справочники");
  assert.deepEqual((await catalogs.children?.())?.map(({ label }) => label), ["Тест", "А"]);
  const catalog = await branch(catalogs, "Тест");
  assert.deepEqual(reads, ["Configuration.xml"]);
  assert.equal(await catalog.moduleFile?.("ObjectModule"), objectPath);
  assert.equal(await catalog.moduleFile?.("ManagerModule"), managerPath);
  assert.equal((await branch(catalog, "Модуль менеджера")).file, managerPath);
  assert.equal((await branch(catalog, "Макеты")).children, undefined);
  const forms = await branch(catalog, "Формы");
  const ordinary = await branch(forms, "Обычная");
  const binary = await branch(ordinary, "Обычная форма");
  assert.equal(binary.file, ordinaryPath);
  assert.equal(binary.kind, "binaryForm");
  assert.equal(await ordinary.moduleFile?.("FormModule"), ordinaryPath);
  assert.equal((await branch(ordinary, "Модуль формы")).file, ordinaryPath);
  const split = await branch(forms, "Раздельная");
  assert.equal(await split.moduleFile?.("FormModule"), splitPath);
  assert.deepEqual((await split.children?.())?.filter(({ kind }) => kind === "module").map(({ file }) => file), [splitPath]);
  const managed = await branch(forms, "Управляемая");
  assert.equal((await branch(managed, "Form.xml")).file, managedPath);
  assert.equal((await branch(managed, "Модуль формы")).file, formModule);
  assert.equal(await managed.moduleFile?.("FormModule"), formModule);
  const pretty = await branch(forms, "Pretty");
  assert.equal((await branch(pretty, "Обычная форма")).kind, "prettyForm");
  assert.equal(await pretty.moduleFile?.("FormModule"), prettyModule);
  assert.equal((await branch(await branch(forms, "Named"), "Обычная форма")).kind, "namedForm");
  const lines = await branch(await branch(catalog, "Табличные части"), "Товары");
  assert.equal((await branch(lines, "Код")).kind, "object");
});

test("recognizes extension purpose and marks adopted and native objects separately", async () => {
  const { files } = exportFiles({
    "Configuration.xml": xml("Configuration", "<Name>Интеграция</Name><ConfigurationExtensionPurpose>AddOn</ConfigurationExtensionPurpose>",
      "<Document>Продажа</Document><Document>Загрузка</Document><Document>../escape</Document>"),
    "Documents/Продажа.xml": xml("Document", "<Name>Продажа</Name><ObjectBelonging>Adopted</ObjectBelonging>",
      "<Attribute><Properties><Name>Родитель</Name><ObjectBelonging>Adopted</ObjectBelonging></Properties></Attribute>"),
    "Documents/Загрузка.xml": xml("Document", "<Name>Загрузка</Name><ObjectBelonging>Native</ObjectBelonging>"),
  });
  const root = await loadConfigurationTree(files, "extension");
  assert.ok(root);
  assert.equal(root.kind, "extension");
  assert.equal(root.description, "Расширение · Дополнение");
  const documents = await branch(root, "Документы");
  assert.deepEqual((await documents.children?.())?.slice(2).map(({ label, extensionOwnership, description }) =>
    [label, extensionOwnership, description]), [
    ["Продажа", "adopted", undefined],
    ["Загрузка", "native", undefined],
  ]);
  const sales = await branch(documents, "Продажа");
  assert.equal(await sales.moduleFile?.("ObjectModule"), undefined);
  const attributes = await branch(sales, "Реквизиты");
  assert.equal((await branch(attributes, "Родитель")).extensionOwnership, "adopted");
});

test("uses different Designer branches for registers, enums, charts of accounts and tasks", async () => {
  const { files } = exportFiles({
    "Configuration.xml": xml("Configuration", "<Name>Основа</Name>", [
      "<CalculationRegister>Пример</CalculationRegister>", "<Enum>Пример</Enum>",
      "<ChartOfAccounts>Пример</ChartOfAccounts>", "<Task>Пример</Task>",
    ].join("")),
    "CalculationRegisters/Пример.xml": xml("CalculationRegister", "<Name>Пример</Name>", [
      "<Resource><Properties><Name>Сумма</Name></Properties></Resource>",
      "<Dimension><Properties><Name>Сотрудник</Name></Properties></Dimension>",
      "<Resource><Properties><Name>Период</Name></Properties></Resource>",
    ].join("")),
    "Enums/Пример.xml": xml("Enum", "<Name>Пример</Name>"),
    "ChartsOfAccounts/Пример.xml": xml("ChartOfAccounts", "<Name>Пример</Name>"),
    "Tasks/Пример.xml": xml("Task", "<Name>Пример</Name>"),
  });
  const root = await loadConfigurationTree(files, "base");
  assert.ok(root);
  const inGroup = async (group: string) => branch(await branch(root, group), "Пример");
  const labels = async (node: ConfigurationNode) => (await node.children?.())?.map(({ label }) => label);
  const register = await inGroup("Регистры расчета");
  assert.deepEqual(await labels(register), [
    "Измерения", "Ресурсы", "Реквизиты", "Перерасчеты", "Формы", "Команды", "Макеты",
  ]);
  const dimensions = await branch(register, "Измерения");
  assert.equal(dimensions.icon, "CalculationRegisterDimension");
  assert.equal((await branch(dimensions, "Сотрудник")).icon, "CalculationRegisterDimension");
  assert.deepEqual(await labels(await branch(register, "Ресурсы")), ["Сумма", "Период"]);
  assert.deepEqual(await labels(await inGroup("Перечисления")), ["Значения", "Формы", "Команды", "Макеты"]);
  assert.deepEqual(await labels(await inGroup("Планы счетов")), [
    "Реквизиты", "Признаки учета", "Признаки учета субконто", "Табличные части", "Формы", "Команды", "Макеты",
  ]);
  assert.equal((await labels(await inGroup("Задачи")))?.[0], "Реквизиты адресации");
});

test("skips invalid or unrelated Configuration.xml without using DTDs", async () => {
  for (const source of ["<Configuration/>", "<broken>", `<!DOCTYPE md:MetaDataObject>${xml("Configuration", "")}`]) {
    const { files } = exportFiles({ "Configuration.xml": source });
    assert.equal(await loadConfigurationTree(files, "invalid"), undefined);
  }
});
