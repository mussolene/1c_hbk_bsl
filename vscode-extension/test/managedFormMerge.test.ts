import assert from "node:assert/strict";
import test from "node:test";
import { isDataCompositionSchema, planManagedForm, planMetadataXml, type MetadataMergeKind } from "../src/managedFormMerge";

const form = (children: string, attributes = ""): string =>
  '\uFEFF<?xml version="1.0" encoding="UTF-8"?>\r\n'
  + '<Form xmlns="http://v8.1c.ru/8.3/xcf/logform" version="2.21">\r\n'
  + `\t<ChildItems>${children}</ChildItems>\r\n`
  + `\t<Attributes>${attributes}</Attributes>\r\n</Form>\r\n`;
const field = (name: string, id: number, properties = ""): string =>
  `<InputField name="${name}" id="${id}">${properties}</InputField>`;

test("merges independent property updates and insertions in a crowded form", () => {
  const controls = Array.from({ length: 75 }, (_, index) => field(`Поле${index}`, index + 10)).join("");
  const base = form(field("Покупатель", 1, "<Width>10</Width><Visible>true</Visible>") + controls);
  const left = base.replace("<Width>10</Width>", "<Width>20</Width>")
    .replace("</ChildItems>", field("Комментарий", 2) + "</ChildItems>");
  const right = base.replace("<Visible>true</Visible>", "<Visible>false</Visible>")
    .replace("</ChildItems>", field("Склад", 3) + "</ChildItems>");
  const result = planManagedForm(base, left, right);
  assert.deepEqual(result.problems, []);
  assert.deepEqual(result.changes.map(({ origin }) => origin), ["left", "right", "left", "right"]);
  assert.equal(result.xml, left.replace("<Visible>true</Visible>", "<Visible>false</Visible>")
    .replace("</ChildItems>", field("Склад", 3) + "</ChildItems>"));
});

test("keeps the main value for a divergent property and merges independent changes", () => {
  const base = form(field("Покупатель", 1, "<Title>Покупатель</Title><Width>10</Width><Visible>true</Visible>"));
  const left = base.replace("<Title>Покупатель", "<Title>Клиент").replace("<Width>10", "<Width>20");
  const right = base.replace("<Title>Покупатель", "<Title>Контрагент").replace("<Visible>true", "<Visible>false");
  const plan = planManagedForm(base, left, right);
  const conflict = plan.changes.find(({ origin }) => origin === "conflict")!;
  assert.deepEqual(conflict.values, ["Покупатель", "Клиент", "Контрагент"]);
  assert.equal(conflict.resolution, "left");
  assert.deepEqual(plan.problems, []);
  assert.equal(plan.xml, left.replace("<Visible>true", "<Visible>false"));
  const incoming = planManagedForm(base, left, right, "merge-incoming");
  assert.equal(incoming.changes.find(({ origin }) => origin === "conflict")?.resolution, "right");
  assert.equal(incoming.xml, right.replace("<Width>10", "<Width>20"));
  assert.equal(planManagedForm(base, left, right, "take-main").xml, left);
  assert.equal(planManagedForm(base, left, right, "take-incoming").xml, right);
  assert.match(planManagedForm(base, left, null, "take-incoming").problems.join(), /не содержит Form.xml/);
});

test("reports deletion versus editing and blocks dangling data paths and duplicate element IDs", () => {
  const attribute = '<Attribute name="Адрес" id="1"/>';
  const control = field("Покупатель", 1, "<Width>10</Width>");
  const base = form(control, attribute);
  const left = form(control + field("Комментарий", 2));
  const right = form(control + field("АдресПоле", 2, "<DataPath>Адрес</DataPath><AssociatedTableElementId>2</AssociatedTableElementId>"), attribute);
  assert.match(planManagedForm(base, left, right).problems.join("\n"), /Совпадает ID 2.*удалённый реквизит Адрес/s);

  const removed = form("", attribute);
  const edited = base.replace("<Width>10", "<Width>20");
  const plan = planManagedForm(base, removed, edited);
  const conflict = plan.changes.find(({ origin }) => origin === "conflict")!;
  assert.equal(conflict.values[1], null);
  assert.equal(conflict.resolution, "left");
  assert.equal(plan.xml, removed);
});

test("allocates a fresh ID for an independently added unreferenced control", () => {
  const control = field("Покупатель", 1);
  const base = form(control);
  const left = form(control + field("Комментарий", 2));
  const right = form(control + field("Склад", 2));
  const plan = planManagedForm(base, left, right);
  assert.deepEqual(plan.problems, []);
  assert.equal(plan.xml, form(control + field("Комментарий", 2) + field("Склад", 3)));
});

test("allows the same ID across commands, controls and attributes and renumbers within each collection", () => {
  const withNodes = (side: string): string => form(
    field(`Поле${side}`, 10, `<DataPath>Реквизит${side}</DataPath>`),
    `<Attribute name="Реквизит${side}" id="10"/>`,
  ).replace("</Form>", `<Commands><Command name="Команда${side}" id="10"/></Commands></Form>`);
  const left = withNodes("Основной");
  const right = withNodes("Входящей");
  const plan = planManagedForm(form(""), left, right, "merge-incoming");
  assert.deepEqual(plan.problems, []);
  for (const prefix of ["Поле", "Реквизит", "Команда"]) {
    assert(plan.xml?.includes(`name="${prefix}Основной" id="10"`));
    assert(plan.xml?.includes(`name="${prefix}Входящей" id="1"`));
  }
  assert(plan.xml?.includes("<DataPath>РеквизитВходящей</DataPath>"));
  assert.deepEqual(planManagedForm(form(""), left, right, "take-incoming").problems, []);
});

test("aligns a renamed element by ID and keeps the independent property change", () => {
  const base = form(field("Покупатель", 1, "<Width>10</Width>"));
  const left = base.replace('name="Покупатель"', 'name="Клиент"');
  const right = base.replace("<Width>10</Width>", "<Width>20</Width>");
  const plan = planManagedForm(base, left, right);
  const rename = plan.changes.find(({ path }) => path.at(-1) === "Имя");
  assert.deepEqual(rename?.values, ["Покупатель", "Клиент", "Покупатель"]);
  assert.deepEqual(plan.problems, []);
  assert.equal(plan.xml, left.replace("<Width>10</Width>", "<Width>20</Width>"));
});

test("treats a renamed attribute as a removal and addition despite an unchanged ID", () => {
  const base = form("", '<Attribute name="Покупатель" id="1"/>');
  const left = base.replace('name="Покупатель"', 'name="Клиент"');
  const plan = planManagedForm(base, left, base);
  assert.deepEqual(plan.changes.map(({ kind, path }) => [kind, path.at(-1)]), [
    ["add", "Клиент"], ["remove", "Покупатель"],
  ]);
});

test("lists an element removed by both sides", () => {
  const base = form(field("Покупатель", 1));
  const edited = form("");
  const plan = planManagedForm(base, edited, edited);
  assert.equal(plan.xml, edited);
  assert.deepEqual(plan.changes.map(({ kind, origin, path }) => [kind, origin, path.at(-1)]), [
    ["remove", "both", "Покупатель"],
  ]);
});

test("shows a form attribute ID and changes within a composite type, preserving its XML", () => {
  const type = '<Type xmlns:v8="http://v8.1c.ru/8.1/data/core"><v8:Type>xs:string</v8:Type>'
    + '<v8:Type>xs:boolean</v8:Type><v8:StringQualifiers><v8:Length>20</v8:Length>'
    + '<v8:AllowedLength>Variable</v8:AllowedLength></v8:StringQualifiers></Type>';
  const attribute = '<Attribute name="Номер" id="9">' + type + "<Save>true</Save></Attribute>";
  const base = form(field("НомерПоле", 42, "<DataPath>Номер</DataPath>"), attribute);
  const left = base.replace("<v8:Length>20", "<v8:Length>30");
  const right = base.replace("xs:boolean", "xs:decimal").replace("<Save>true", "<Save>false");
  const plan = planManagedForm(base, left, right);
  const typeChange = plan.changes.find(({ path }) => path.at(-1) === "Тип");
  assert.deepEqual(typeChange?.subject, { kind: "Attribute", names: ["Номер", "Номер", "Номер"], ids: ["9", "9", "9"] });
  assert.equal(typeChange?.origin, "conflict");
  assert.deepEqual(typeChange.properties?.find(({ path }) => path.at(-1) === "Длина")?.values, ["20", "30", "20"]);
  assert.deepEqual(typeChange.properties?.find(({ path }) => path.at(-1) === "Типы значения")?.values,
    ["xs:string\nxs:boolean", "xs:string\nxs:boolean", "xs:string\nxs:decimal"]);
  const save = plan.changes.find(({ path }) => path.at(-1) === "Сохранять");
  assert.deepEqual(save?.values, ["true", "true", "false"]);
  assert.equal(typeChange.resolution, "left");
  assert.equal(plan.xml, left.replace("<Save>true", "<Save>false"));
});

test("keeps a single type and its qualifiers together when both sides modify the description", () => {
  const stringType = '<Type xmlns:v8="http://v8.1c.ru/8.1/data/core"><v8:Type>xs:string</v8:Type>'
    + '<v8:StringQualifiers><v8:Length>20</v8:Length></v8:StringQualifiers></Type>';
  const base = form("", '<Attribute name="Номер" id="9">' + stringType + "</Attribute>");
  const left = base.replace("<v8:Length>20", "<v8:Length>30");
  const right = base.replace(stringType, stringType.replace("xs:string", "xs:boolean")
    .replace(/<v8:StringQualifiers>.*<\/v8:StringQualifiers>/, ""));
  const result = planManagedForm(base, left, right);
  assert.equal(result.xml, left);
  assert.deepEqual(result.changes.map(({ origin, resolution }) => [origin, resolution]), [["conflict", "left"]]);
});

test("shows a new element with its XML kind, ID and nested properties", () => {
  const child = field("НомерПоле", 42, "<DataPath>Номер</DataPath><PasswordMode>true</PasswordMode>");
  const plan = planManagedForm(form(""), form(""), form(child));
  const addition = plan.changes.find(({ path }) => path.at(-1) === "НомерПоле");
  assert.deepEqual(addition?.subject, { kind: "InputField", names: [null, null, "НомерПоле"], ids: [null, null, "42"] });
  assert.deepEqual(addition.properties?.find(({ path }) => path.at(-1) === "Режим пароля")?.values, [null, null, "true"]);
  assert.deepEqual(addition.properties?.find(({ path }) => path.at(-1) === "Путь к данным")?.values, [null, null, "Номер"]);
});

test("reports competing name and ID matches instead of applying a guessed identity", () => {
  const base = form(field("Первое", 1) + field("Второе", 2));
  const left = form(field("Первое", 2) + field("Второе", 1));
  assert.match(planManagedForm(base, left, base).problems.join("\n"), /Неоднозначное сопоставление имени и ID/);
});

test("keeps a reorder from one side and a property change from the other", () => {
  const first = field("Первое", 1, "<Title>До</Title>");
  const second = field("Второе", 2);
  const third = field("Третье", 3);
  const base = form(first + second + third);
  const left = form(third + first + second);
  const right = form(first.replace(">До<", ">После<") + second + third);
  const plan = planManagedForm(base, left, right);
  assert.equal(plan.xml, left.replace(">До<", ">После<"));
  assert.deepEqual(plan.changes.map(({ origin }) => origin).sort(), ["left", "right"]);
});

test("flags an unknown schema order for independent additions at the same position", () => {
  const base = form(field("Покупатель", 1));
  const left = base.replace("</Form>", "<Commands/></Form>");
  const right = base.replace("</Form>", "<Parameters/></Form>");
  const plan = planManagedForm(base, left, right);
  assert(plan.changes.some((change) => change.origin === "conflict" &&
    !change.resolution && change.path.includes("Порядок новых свойств")));
});

test("merges independently added elements when both sides create the form", () => {
  const left = form(field("Основное", 1));
  const right = form(field("Входящее", 1));
  const plan = planManagedForm(null, left, right);
  assert.deepEqual(plan.problems, []);
  assert.equal(plan.xml, form(field("Основное", 1) + field("Входящее", 2)));
  assert.throws(() => planManagedForm(null, "<!DOCTYPE Form><Form/>", right), /DOCTYPE/);
});

test("merges separately added commands when both sides add the Commands collection", () => {
  const base = form("");
  const left = base.replace("</Form>", '<Commands><Command name="Основная" id="1"/></Commands></Form>');
  const right = base.replace("</Form>", '<Commands><Command name="Дополнительная" id="2"/></Commands></Form>');
  const result = planManagedForm(base, left, right);
  assert.deepEqual(result.problems, []);
  assert.equal(result.xml, left.replace("</Commands>", '<Command name="Дополнительная" id="2"/></Commands>'));
});

const metadata = (kind: MetadataMergeKind, children: string, properties = "<Name>Тест</Name>", uuid = "11111111-1111-1111-1111-111111111111"): string =>
  '<MetaDataObject xmlns="http://v8.1c.ru/8.3/MDClasses" xmlns:xr="http://v8.1c.ru/8.3/xcf/readable">'
  + `<${kind} uuid="${uuid}"><Properties>${properties}</Properties><ChildObjects>${children}</ChildObjects></${kind}>`
  + '</MetaDataObject>';

const subscription = (source = '<v8:Type>cfg:DocumentObject.Order</v8:Type>', event = "BeforeWrite",
  handler = "CommonModule.Events.BeforeWrite", comment = "Base"): string =>
  metadata("EventSubscription", "", `<Name>Subscription</Name><Comment>${comment}</Comment>`
    + `<Source xmlns:v8="http://v8.1c.ru/8.1/data/core" xmlns:cfg="http://v8.1c.ru/8.1/data/enterprise/current-config">${source}</Source>`
    + `<Event>${event}</Event><Handler>${handler}</Handler>`);

test("event subscriptions keep the source, event and handler together", () => {
  const base = subscription();
  const sourceEdit = subscription('<v8:TypeSet>cfg:DocumentObject</v8:TypeSet>');
  const eventEdit = subscription(undefined, "OnWrite");
  const handlerEdit = subscription(undefined, undefined, "CommonModule.OtherEvents.BeforeWrite");
  const unrelated = subscription(undefined, undefined, undefined, "New comment");
  for (const [left, right] of [[sourceEdit, eventEdit], [eventEdit, handlerEdit], [sourceEdit, handlerEdit]]) {
    for (const mode of ["merge-main", "merge-incoming"] as const) {
      assert.match(planMetadataXml("EventSubscription", base, left, right, mode).problems.join(), /связку источника/);
    }
    assert.deepEqual(planMetadataXml("EventSubscription", base, left, right, "take-incoming").problems, []);
  }
  const independent = planMetadataXml("EventSubscription", base, sourceEdit, unrelated);
  assert.deepEqual(independent.problems, []);
  assert.equal(independent.xml, sourceEdit.replace(">Base<", ">New comment<"));
  const same = planMetadataXml("EventSubscription", base, sourceEdit, sourceEdit.replace(">Base<", ">New comment<"));
  assert.deepEqual(same.problems, []);
});

test("rejects repeated sources, missing subscription settings and unrelated metadata UUIDs", () => {
  const base = subscription();
  const duplicate = subscription("<v8:Type>cfg:DocumentObject.Order</v8:Type><v8:Type>cfg:DocumentObject.order</v8:Type>");
  assert.match(planMetadataXml("EventSubscription", base, duplicate, base).problems.join(), /Повтор источника/);
  assert.match(planMetadataXml("EventSubscription", base, subscription(""), base).problems.join(), /Укажите источник/);
  assert.match(planMetadataXml("EventSubscription", base, subscription(undefined, ""), base).problems.join(), /Событие/);
  const unrelated = base.replace('uuid="11111111-1111-1111-1111-111111111111"', 'uuid="22222222-2222-2222-2222-222222222222"');
  assert.match(planMetadataXml("EventSubscription", base, unrelated, base).problems.join(), /разные UUID/);
});

const commonAttributeItem = (ref: string, use = "Use", condition = ""): string =>
  `<xr:Item><xr:Metadata>${ref}</xr:Metadata><xr:Use>${use}</xr:Use><xr:ConditionalSeparation>${condition}</xr:ConditionalSeparation></xr:Item>`;

test("common attributes merge independent membership entries by reference and hold edits to the same entry", () => {
  const first = commonAttributeItem("Catalog.First");
  const second = commonAttributeItem("Catalog.Second");
  const descriptor = (items: string): string => metadata("CommonAttribute", "", `<Name>Common</Name><Content>${items}</Content>`);
  const base = descriptor(first + second);
  const firstChanged = commonAttributeItem("Catalog.First", "DontUse");
  const secondChanged = commonAttributeItem("Catalog.Second", "DontUse");
  const independent = planMetadataXml("CommonAttribute", base, descriptor(firstChanged + second), descriptor(first + secondChanged));
  assert.deepEqual(independent.problems, []);
  assert.equal(independent.xml, descriptor(firstChanged + secondChanged));
  const collision = planMetadataXml("CommonAttribute", base, descriptor(firstChanged + second),
    descriptor(commonAttributeItem("Catalog.First", "Use", "Constant.Condition") + second));
  assert.ok(collision.changes.some((change) => change.origin === "conflict" && change.resolution === undefined
    && change.path.at(-1) === "Catalog.First"));
  assert.match(planMetadataXml("CommonAttribute", base, descriptor(first + commonAttributeItem("catalog.first")), base)
    .problems.join(), /Повтор объекта в составе/);
});

test("common attributes hold divergent separation settings and changes in related membership", () => {
  const base = metadata("CommonAttribute", "", "<Name>Common</Name><Comment>Base</Comment>"
    + `<Content>${commonAttributeItem("Catalog.First")}</Content><DataSeparation>Separate</DataSeparation>`
    + "<ConditionalSeparation>Constant.Old</ConditionalSeparation><AutoUse>Use</AutoUse>");
  const separation = base.replace("Constant.Old", "Constant.New");
  const differentRule = base.replace(">Separate<", ">DontUse<");
  const membership = base.replace("<xr:Use>Use", "<xr:Use>DontUse");
  assert.match(planMetadataXml("CommonAttribute", base, separation, differentRule).problems.join(),
    /по-разному изменили настройки разделения/);
  assert.match(planMetadataXml("CommonAttribute", base, separation, membership).problems.join(),
    /пересекается с правками состава/);
  assert.deepEqual(planMetadataXml("CommonAttribute", base, separation, base.replace(">Base<", ">Comment<")).problems, []);
});

const objectMember = (kind: "Attribute" | "TabularSection" | "EnumValue" | "Dimension" | "Resource" |
  "AccountingFlag" | "ExtDimensionAccountingFlag",
  id: number, name: string, properties = "", children = ""): string =>
  `<${kind} uuid="00000000-0000-0000-0000-${String(id).padStart(12, "0")}">`
  + `<Properties><Name>${name}</Name>${properties}</Properties>`
  + (kind === "TabularSection" ? `<ChildObjects>${children}</ChildObjects>` : "")
  + `</${kind}>`;

test("chart of accounts aligns both families of flag by UUID and validates each name scope", () => {
  const flag = objectMember("AccountingFlag", 1, "Количественный", "<Comment>Описание</Comment>");
  const extra = objectMember("ExtDimensionAccountingFlag", 2, "Количественный");
  const version = (items: string): string => metadata("ChartOfAccounts", items, "<Name>Основной</Name>");
  const base = version(flag + extra);
  const renamed = version(flag.replace("Количественный", "Количество") + extra);
  const comment = version(flag.replace("Описание", "Комментарий") + extra);
  const plan = planMetadataXml("ChartOfAccounts", base, renamed, comment);
  assert.deepEqual(plan.problems, []);
  assert.equal(plan.xml, renamed.replace("Описание", "Комментарий"));
  const duplicate = version(flag + objectMember("AccountingFlag", 3, "количественный") + extra);
  assert.match(planMetadataXml("ChartOfAccounts", base, duplicate, base).problems.join(), /Дублируется имя/);
  assert.match(planMetadataXml("ChartOfAccounts", base, version(flag + extra.replace("000000000002", "000000000001")), base)
    .problems.join(), /Повтор UUID/);
});

test("accounting registers validate chart and flag family and reject mixed field bindings", () => {
  const amount = objectMember("Resource", 1, "Сумма", "<Type>Number</Type><Balance>false</Balance>"
    + "<AccountingFlag>ChartOfAccounts.Main.AccountingFlag.Old</AccountingFlag>"
    + "<ExtDimensionAccountingFlag>ChartOfAccounts.Main.ExtDimensionAccountingFlag.Amount</ExtDimensionAccountingFlag>");
  const base = metadata("AccountingRegister", amount,
    "<Name>Register</Name><ChartOfAccounts>ChartOfAccounts.Main</ChartOfAccounts><Correspondence>true</Correspondence>");
  const newFlag = base.replace("AccountingFlag.Old", "AccountingFlag.New");
  const newType = base.replace(">Number<", ">Decimal<");
  const newExtra = base.replace("ExtDimensionAccountingFlag.Amount", "ExtDimensionAccountingFlag.Volume");
  assert.deepEqual(planMetadataXml("AccountingRegister", base, newFlag, base.replace(">Register<", ">Renamed<")).problems, []);
  const balanced = base.replace("<Balance>false", "<Balance>true");
  assert.deepEqual(planMetadataXml("AccountingRegister", base, balanced, base).problems, []);
  for (const other of [newType, newExtra, balanced]) {
    assert.match(planMetadataXml("AccountingRegister", base, newFlag, other).problems.join(),
      /сочетание типа, балансового признака и признаков учёта поля Сумма/);
  }
  const wrongKind = base.replace("Main.AccountingFlag.Old", "Main.ExtDimensionAccountingFlag.Old");
  const wrongChart = base.replace("Main.AccountingFlag.Old", "Other.AccountingFlag.Old");
  for (const version of [wrongKind, wrongChart]) {
    assert.match(planMetadataXml("AccountingRegister", base, version, base).problems.join(), /должна указывать на признак учёта плана/);
  }
  const mode = base.replace("<Correspondence>true", "<Correspondence>false");
  assert.match(planMetadataXml("AccountingRegister", base, newFlag, mode).problems.join(), /корреспонденции пересекается/);
  assert.deepEqual(planMetadataXml("AccountingRegister", base, newFlag, mode, "take-incoming").problems, []);
});

test("chart flags for extra dimensions are linked to extra-dimension settings", () => {
  const flag = objectMember("ExtDimensionAccountingFlag", 1, "Количественный");
  const descriptor = (member: string, count: number): string => metadata("ChartOfAccounts", member,
    `<Name>Main</Name><ExtDimensionTypes>ChartOfCharacteristicTypes.Main</ExtDimensionTypes><MaxExtDimensionCount>${count}</MaxExtDimensionCount>`);
  const base = descriptor(flag, 3);
  const changedFlag = descriptor(flag.replace("Количественный", "Количество"), 3);
  const changedCount = descriptor(flag, 2);
  assert.match(planMetadataXml("ChartOfAccounts", base, changedFlag, changedCount).problems.join(), /настроек субконто/);
});

test("information registers merge independent changes and hold a new combined record key", () => {
  const dimension = objectMember("Dimension", 1, "Товар", "<Comment>Описание</Comment><Type>Ref</Type>");
  const resource = objectMember("Resource", 2, "Цена");
  const base = metadata("InformationRegister", dimension + resource,
    "<Name>Тест</Name><InformationRegisterPeriodicity>Nonperiodical</InformationRegisterPeriodicity><WriteMode>Independent</WriteMode>");
  const renamed = base.replace("Товар", "Номенклатура");
  const comment = base.replace("Описание", "Новое описание");
  const changedPeriod = base.replace("Nonperiodical", "Day");
  const changedMode = base.replace("Independent", "RecorderSubordinate");
  const independent = planMetadataXml("InformationRegister", base, renamed, comment);
  assert.deepEqual(independent.problems, []);
  assert.equal(independent.xml, renamed.replace("Описание", "Новое описание"));

  const leftDimension = base.replace(dimension, dimension + objectMember("Dimension", 3, "Склад"));
  const rightDimension = base.replace(dimension, dimension + objectMember("Dimension", 4, "Организация"));
  for (const [left, right] of [[leftDimension, rightDimension], [changedPeriod, rightDimension], [changedPeriod, changedMode]]) {
    for (const mode of ["merge-main", "merge-incoming"] as const) {
      assert.match(planMetadataXml("InformationRegister", base, left, right, mode).problems.join(), /структуру ключа записи/);
    }
    assert.deepEqual(planMetadataXml("InformationRegister", base, left, right, "take-incoming").problems, []);
  }
  const withSameChange = planMetadataXml("InformationRegister", base, leftDimension,
    leftDimension.replace("Описание", "Другой комментарий"));
  assert.deepEqual(withSameChange.problems, []);
  const duplicate = base.replace(resource, objectMember("Resource", 2, "товар"));
  assert.match(planMetadataXml("InformationRegister", base, duplicate, base).problems.join(), /Дублируется имя товар/);
});

test("accumulation register keeps independent fields but holds register-type and structure changes", () => {
  const dim = objectMember("Dimension", 1, "Склад", "<UseInTotals>true</UseInTotals>");
  const resource = objectMember("Resource", 2, "Количество", "<Type>Number</Type>");
  const base = metadata("AccumulationRegister", dim + resource, "<Name>Тест</Name><RegisterType>Balance</RegisterType>");
  const changedType = base.replace(">Balance<", ">Turnovers<");
  const changedResource = base.replace(">Number<", ">Decimal<");
  const changedTotals = base.replace(">true<", ">false<");
  assert.deepEqual(planMetadataXml("AccumulationRegister", base, changedResource, changedTotals).problems, []);
  for (const version of [changedResource, changedTotals]) {
    assert.match(planMetadataXml("AccumulationRegister", base, changedType, version).problems.join(), /Изменение вида регистра/);
  }
  assert.deepEqual(planMetadataXml("AccumulationRegister", base, changedType, base.replace("Тест", "ИноеИмя")).problems, []);
});

test("enum values merge by UUID and hold duplicates and incompatible order", () => {
  const a = objectMember("EnumValue", 1, "Первое", "<Comment>Описание</Comment>");
  const b = objectMember("EnumValue", 2, "Второе");
  const c = objectMember("EnumValue", 3, "Третье");
  const base = metadata("Enum", a + b + c);
  const renamed = base.replace("Первое", "Новое");
  const edited = base.replace("Описание", "Комментарий");
  const plan = planMetadataXml("Enum", base, renamed, edited);
  assert.deepEqual(plan.problems, []);
  assert.equal(plan.xml, renamed.replace("Описание", "Комментарий"));
  const added = metadata("Enum", a + b + c + objectMember("EnumValue", 4, "новое"));
  assert.match(planMetadataXml("Enum", base, renamed, added).problems.join(), /Дублируется имя новое/);
  const reordered = planMetadataXml("Enum", base, metadata("Enum", b + a + c), metadata("Enum", a + c + b));
  assert.ok(reordered.changes.some(({ origin, path, resolution }) =>
    origin === "conflict" && path.at(-1) === "Порядок элементов" && resolution === undefined));
});

test("object descriptors merge renamed attributes, tabular sections and columns by UUID", () => {
  for (const kind of ["Catalog", "Document", "ChartOfCharacteristicTypes", "ExchangePlan"] as const) {
    const column = objectMember("Attribute", 3, "Сумма", "<Comment>Колонка</Comment>");
    const otherTable = objectMember("TabularSection", 4, "Другая", "",
      objectMember("Attribute", 5, "Сумма"));
    const base = metadata(kind, objectMember("Attribute", 1, "Покупатель", "<Comment>Реквизит</Comment>")
      + objectMember("TabularSection", 2, "Строки", "", column) + otherTable + "<Form>Основная</Form>");
    const left = base.replace("Покупатель", "Клиент").replace("Строки", "Товары").replace("Сумма", "Всего");
    const right = base.replace("Реквизит", "Комментарий реквизита").replace("Колонка", "Комментарий колонки");
    const plan = planMetadataXml(kind, base, left, right);
    assert.deepEqual(plan.problems, []);
    assert.equal(plan.xml, left.replace("Реквизит", "Комментарий реквизита").replace("Колонка", "Комментарий колонки"));
    assert.equal(plan.changes.length, 5);
    assert.ok(plan.changes.every(({ kind }) => kind === "edit"));
    assert.ok(plan.changes.some(({ path, values }) => path.includes("Табличная часть Товары") &&
      path.includes("Реквизит Всего") && values[0] === "Колонка" && values[2] === "Комментарий колонки"));
  }
});

test("characteristic plans hold a new combination of value type and additional values catalog", () => {
  const member = objectMember("Attribute", 1, "Реквизит", "<Comment>Описание</Comment>");
  const base = metadata("ChartOfCharacteristicTypes", member,
    "<Name>Тест</Name><Type><Type>String</Type></Type><CharacteristicExtValues>Catalog.Старый</CharacteristicExtValues>");
  const changedType = base.replace(">String<", ">Number<");
  const changedCatalog = base.replace("Catalog.Старый", "Catalog.Новый");
  const changedComment = base.replace("Описание", "Комментарий");
  const independent = planMetadataXml("ChartOfCharacteristicTypes", base, changedType, changedComment);
  assert.deepEqual(independent.problems, []);
  assert.equal(independent.xml, changedType.replace("Описание", "Комментарий"));
  for (const mode of ["merge-main", "merge-incoming"] as const) {
    assert.match(planMetadataXml("ChartOfCharacteristicTypes", base, changedType, changedCatalog, mode).problems.join(),
      /сочетание типа и справочника/);
  }
  assert.deepEqual(planMetadataXml("ChartOfCharacteristicTypes", base, changedType, changedCatalog, "take-incoming").problems, []);
});

test("exchange plan cannot include extensions outside a distributed infobase", () => {
  const member = objectMember("Attribute", 1, "Реквизит", "<Comment>Описание</Comment>");
  const base = metadata("ExchangePlan", member,
    "<Name>Тест</Name><DistributedInfoBase>true</DistributedInfoBase><IncludeConfigurationExtensions>false</IncludeConfigurationExtensions>");
  const disabledDistribution = base.replace("<DistributedInfoBase>true", "<DistributedInfoBase>false");
  const includedExtensions = base.replace("<IncludeConfigurationExtensions>false", "<IncludeConfigurationExtensions>1");
  assert.match(planMetadataXml("ExchangePlan", base, disabledDistribution, includedExtensions).problems.join(),
    /требует распределённой информационной базы/);
  const independent = planMetadataXml("ExchangePlan", base, includedExtensions, base.replace("Описание", "Комментарий"));
  assert.deepEqual(independent.problems, []);
  assert.equal(independent.xml, includedExtensions.replace("Описание", "Комментарий"));
  assert.deepEqual(planMetadataXml("ExchangePlan", base, disabledDistribution, includedExtensions, "take-incoming").problems, []);
});

test("duplicate object names after independent additions or renames block both merge priorities", () => {
  const left = metadata("Catalog", objectMember("Attribute", 1, "Клиент"));
  const right = metadata("Catalog", objectMember("Attribute", 2, "клиент"));
  const base = metadata("Catalog", "");
  for (const mode of ["merge-main", "merge-incoming"] as const) {
    assert.match(planMetadataXml("Catalog", base, left, right, mode).problems.join(), /Дублируется имя клиент/i);
  }
  assert.deepEqual(planMetadataXml("Catalog", base, left, right, "take-incoming").problems, []);

  const starting = metadata("Document", objectMember("TabularSection", 3, "Товары", "",
    objectMember("Attribute", 1, "Было")));
  const renamed = starting.replace("Было", "Сумма");
  const added = starting.replace("</Attribute>", "</Attribute>" + objectMember("Attribute", 2, "сумма"));
  assert.match(planMetadataXml("Document", starting, renamed, added).problems.join(), /Дублируется имя сумма.*Товары/i);
});

test("object merge rejects invalid identities and exposes repeated tabular-section names and competing orders", () => {
  const a = objectMember("TabularSection", 1, "Товары");
  const b = objectMember("TabularSection", 2, "Услуги");
  const c = objectMember("TabularSection", 3, "Оплата");
  const base = metadata("Document", a + b + c);
  const duplicate = metadata("Document", a + b.replace("Услуги", "товары") + c);
  assert.match(planMetadataXml("Document", base, duplicate, base).problems.join(), /Дублируется имя товары/);
  assert.match(planMetadataXml("Document", base, base.replace(' uuid="00000000-0000-0000-0000-000000000001"', ""), base)
    .problems.join(), /Отсутствует корректный UUID/);
  assert.match(planMetadataXml("Document", base, base.replace("000000000002", "000000000001"), base)
    .problems.join(), /Повтор UUID/);
  const reordered = planMetadataXml("Document", base, metadata("Document", b + a + c), metadata("Document", a + c + b));
  assert.ok(reordered.changes.some(({ origin, path, resolution }) =>
    origin === "conflict" && path.at(-1) === "Порядок элементов" && resolution === undefined));
});

test("configuration merge deduplicates objectively identical additions and retains distinct types and existing order", () => {
  const branch = (members: string) => metadata("Configuration", members);
  const a = "<CommonModule>А</CommonModule>";
  const b = "<CommonModule>Б</CommonModule>";
  const module = "<CommonModule>Новое</CommonModule>";
  const role = "<Role>Новое</Role>";
  const plan = planMetadataXml("Configuration", branch(a + b), branch(a + module + b), branch(a + b + module + role));
  assert.deepEqual(plan.problems, []);
  assert.equal(plan.xml, branch(a + module + b + role));
  assert.deepEqual(plan.changes.map(({ path, origin }) => [path.at(-1), origin]), [
    ["CommonModule.Новое", "both"], ["Role.Новое", "right"],
  ]);
});

test("subsystem merges membership references and nested subsystem entries separately", () => {
  const ref = (name: string) => `<xr:Item>Catalog.${name}</xr:Item>`;
  const child = (name: string) => `<Subsystem>${name}</Subsystem>`;
  const branch = (refs: string, children = "") => metadata("Subsystem", children, `<Name>Тест</Name><Content>${refs}</Content>`);
  const base = branch(ref("А") + ref("Б"));
  const ours = branch(ref("Б"), child("Вложенная"));
  const theirs = branch(ref("А") + ref("Б") + ref("В"));
  const plan = planMetadataXml("Subsystem", base, ours, theirs);
  assert.deepEqual(plan.problems, []);
  assert.equal(plan.xml, branch(ref("Б") + ref("В"), child("Вложенная")));
  assert.ok(plan.changes.some(({ path, kind }) => path.at(-1) === "Catalog.А" && kind === "remove"));
  assert.ok(plan.changes.some(({ path, kind }) => path.at(-1) === "Subsystem.Вложенная" && kind === "add"));
});

test("metadata merge reports competing reorderings and rejects duplicate entries and unrelated UUIDs", () => {
  const branch = (...names: string[]) => metadata("Configuration", names.map((name) =>
    `<Catalog>${name}</Catalog>`).join(""));
  const base = branch("А", "Б", "В");
  const plan = planMetadataXml("Configuration", base, branch("Б", "А", "В"), branch("А", "В", "Б"));
  assert.ok(plan.changes.some(({ path, origin }) => path.at(-1) === "Порядок элементов" && origin === "conflict"));
  assert.match(planMetadataXml("Configuration", base, branch("А", "а"), base).problems.join(), /Повтор записи/);
  const unrelated = base.replace("11111111-", "22222222-");
  assert.match(planMetadataXml("Configuration", base, unrelated, base).problems.join(), /разные UUID/);
  assert.throws(() => planMetadataXml("Subsystem", base, base, base), /ожидается объект метаданных Subsystem/);
});

const role = (body: string): string => `<Rights xmlns="http://v8.1c.ru/8.2/roles">${body}</Rights>`;
const roleObject = (name: string, rights: string): string => `<object><name>${name}</name>${rights}</object>`;
const right = (name: string, value: boolean, restriction = ""): string =>
  `<right><name>${name}</name><value>${value}</value>${restriction}</right>`;
const restrict = (condition: string): string =>
  `<restrictionByCondition><condition>${condition}</condition></restrictionByCondition>`;

test("merges independent rights within one object and the same new object only once", () => {
  const target = "Catalog.Товары";
  const base = role(roleObject(target, right("Read", true)));
  const ours = role(roleObject(target, right("Read", true) + right("View", true)) +
    roleObject("Catalog.Новый", right("Read", true)));
  const theirs = role(roleObject(target, right("Read", true) + right("Edit", false)) +
    roleObject("Catalog.Новый", right("View", true)));
  const plan = planMetadataXml("Rights", base, ours, theirs);
  assert.deepEqual(plan.problems, []);
  assert.equal(plan.xml, role(roleObject(target, right("Read", true) + right("View", true) + right("Edit", false)) +
    roleObject("Catalog.Новый", right("Read", true) + right("View", true))));
  assert.ok(plan.changes.some(({ path, origin }) => path.join("/") === "Права роли/Объекты/Catalog.Товары/Edit" && origin === "right"));
});

test("treats a right and its access condition as one record requiring review", () => {
  const branch = (value: boolean, condition: string) => role(roleObject("Catalog.Товары", right("Read", value, restrict(condition))));
  const base = branch(true, "База");
  const ours = branch(false, "База");
  const theirs = branch(true, "Входящая");
  const plan = planMetadataXml("Rights", base, ours, theirs, "merge-incoming");
  const conflict = plan.changes.find(({ origin }) => origin === "conflict");
  assert.equal(conflict?.path.at(-1), "Read");
  assert.equal(conflict?.resolution, undefined);
  assert.ok(conflict?.properties?.some(({ path }) => path.includes("Ограничение доступа")));
  assert.equal(planMetadataXml("Rights", base, ours, theirs, "take-incoming").xml, theirs);
});

test("merges restrictions on separate fields of one permission and holds competing conditions", () => {
  const field = (names: string[], condition: string): string => "<restrictionByCondition>" +
    names.map((name) => `<field>${name}</field>`).join("") + `<condition>${condition}</condition></restrictionByCondition>`;
  const version = (...restrictions: string[]): string => role(roleObject("Catalog.Товары", right("Read", true, restrictions.join(""))));
  const common = field(["Code"], "База");
  const description = field(["Description"], "Слева");
  const reference = field(["Ref"], "Справа");
  const independent = planMetadataXml("Rights", version(common), version(common, description), version(common, reference));
  assert.deepEqual(independent.problems, []);
  assert.equal(independent.xml, version(common, description, reference));
  assert.ok(independent.changes.some(({ path, origin }) =>
    path.at(-1) === "Ограничение доступа (Description)" && origin === "left"));

  const sameField = planMetadataXml("Rights", version(common), version(field(["Code"], "Слева")),
    version(field(["code"], "Справа")), "merge-incoming");
  assert.ok(sameField.changes.some(({ path, origin, resolution }) =>
    path.at(-1) === "Ограничение доступа (Code)" && origin === "conflict" && resolution === undefined));

  for (const related of [field(["Code", "Description"], "Группа"), field([], "Все поля")]) {
    const overlapping = planMetadataXml("Rights", version(), version(related), version(common));
    assert.ok(overlapping.changes.some(({ path, origin, resolution }) =>
      path.at(-1) === "Read" && origin === "conflict" && resolution === undefined));
  }
});

test("validates duplicate rights and flags concurrent access and role-default changes", () => {
  const body = roleObject("Catalog.Товары", right("Read", true));
  const base = role("<setForNewObjects>false</setForNewObjects>" + body);
  const ours = base.replace("false", "true");
  const theirs = base.replace(body, roleObject("Catalog.Товары", right("Read", true) + right("Edit", false)));
  assert.match(planMetadataXml("Rights", base, ours, theirs).problems.join(), /изменила общие настройки роли/);
  const duplicates = role(roleObject("Catalog.Товары", right("Read", true) + right("read", false)));
  assert.match(planMetadataXml("Rights", base, duplicates, base).problems.join(), /Повтор записи/);
  const template = (condition: string) => role(`<restrictionTemplate><name>Test</name><condition>${condition}</condition></restrictionTemplate>`);
  assert.equal(planMetadataXml("Rights", template("A"), template("B"), template("C")).changes.find(
    ({ origin, path }) => origin === "conflict" && path.includes("Шаблоны ограничений"),
  )?.resolution, undefined);
});

const externalXml = (kind: MetadataMergeKind, body: string): string => {
  const namespace = kind === "PredefinedData" ? "predef" : "extrnprops";
  return `<${kind} xmlns="http://v8.1c.ru/8.3/xcf/${namespace}" xmlns:xr="http://v8.1c.ru/8.3/xcf/readable">${body}</${kind}>`;
};

test("command visibility merges by role and commands can have order entries in multiple groups", () => {
  const command = "Catalog.Товары.StandardCommand.OpenList";
  const order = (name: string, group: string) => `<Command name="${name}"><CommandGroup>${group}</CommandGroup></Command>`;
  const a = order(command, "NavigationPanelOrdinary");
  const b = order(command, "ActionsPanelImportant");
  const version = (visibility: string, commands: string) => externalXml("CommandInterface",
    `<CommandsVisibility><Command name="${command}"><Visibility>${visibility}</Visibility></Command></CommandsVisibility>` +
    `<CommandsOrder>${commands}</CommandsOrder>`);
  const old = '<xr:Common>true</xr:Common><xr:Value name="Role.Просмотр">true</xr:Value>';
  const ours = old.replace("<xr:Common>true", "<xr:Common>false");
  const theirs = old.replace(">true</xr:Value>", ">false</xr:Value>");
  const plan = planMetadataXml("CommandInterface", version(old, a + b), version(ours, a + b), version(theirs, b + a));
  assert.deepEqual(plan.problems, []);
  assert.equal(plan.xml, version(ours.replace(">true</xr:Value>", ">false</xr:Value>"), b + a));
  assert.match(planMetadataXml("CommandInterface", version(old, a), version(old, a + a), version(old, b))
    .problems.join(), /Повтор записи/);
});

test("competing command placement or ordering is not resolved silently", () => {
  const version = (group: string, groups: string[]) => externalXml("CommandInterface",
    '<CommandsPlacement><Command name="CommonCommand.Печать">' +
    `<CommandGroup>${group}</CommandGroup><Placement>Manual</Placement></Command></CommandsPlacement>` +
    `<GroupsOrder>${groups.map((item) => `<Group>${item}</Group>`).join("")}</GroupsOrder>`);
  const base = version("А", ["А", "Б", "В"]);
  const left = version("Б", ["Б", "А", "В"]);
  const right = version("В", ["А", "В", "Б"]);
  const conflicts = planMetadataXml("CommandInterface", base, left, right).changes.filter(({ origin }) => origin === "conflict");
  assert.deepEqual(conflicts.map(({ path, resolution }) => [path.at(-1), resolution]),
    [["CommonCommand.Печать", undefined], ["Порядок элементов", undefined]]);
});

test("predefined data aligns nested records by ID across a rename and a value change", () => {
  const item = (id: string, contents: string) => `<Item id="${id}">${contents}</Item>`;
  const source = (name: string, code: string) => externalXml("PredefinedData", item("f0000000-0000-0000-0000-000000000001",
    `<Name>Группа</Name><ChildItems>${item("f0000000-0000-0000-0000-000000000002",
      `<Name>${name}</Name><Code>${code}</Code>`)}</ChildItems>`));
  const plan = planMetadataXml("PredefinedData", source("Старое", "001"), source("Новое", "001"), source("Старое", "002"));
  assert.deepEqual(plan.problems, []);
  assert.equal(plan.xml, source("Новое", "002"));
  const duplicate = item("f0000000-0000-0000-0000-000000000003", "<Name>Новое</Name>");
  const incoming = source("Старое", "001").replace("</PredefinedData>", duplicate + "</PredefinedData>");
  assert.match(planMetadataXml("PredefinedData", source("Старое", "001"), source("Новое", "001"), incoming)
    .problems.join(), /Повтор имени предопределённого элемента/);
});

test("home page guards against duplicate placement and exchange items merge by metadata reference", () => {
  const formItem = '<Item><Form>Catalog.Товары.Form.Список</Form><Height>200</Height></Item>';
  const home = (left: string, right: string) => externalXml("HomePageWorkArea",
    `<LeftColumn>${left}</LeftColumn><RightColumn>${right}</RightColumn>`);
  assert.match(planMetadataXml("HomePageWorkArea", home("", ""), home(formItem, ""), home("", formItem))
    .problems.join(), /Повтор записи/);
  const item = (name: string, auto: boolean) => `<Item><Metadata>Catalog.${name}</Metadata><AutoRecord>${auto}</AutoRecord></Item>`;
  const exchange = (...items: string[]) => externalXml("ExchangePlanContent", items.join(""));
  const plan = planMetadataXml("ExchangePlanContent", exchange(item("А", false)),
    exchange(item("А", true)), exchange(item("А", false), item("Б", true)));
  assert.deepEqual(plan.problems, []);
  assert.equal(plan.xml, exchange(item("А", true), item("Б", true)));
});

test("index definitions and schedules require review when both branches change the record", () => {
  const index = (name: string, field: string) => externalXml("AdditionalIndexes",
    '<AdditionalIndex id="f0000000-0000-0000-0000-000000000001">' +
    `<Name>${name}</Name><IndexedFields><Field>${field}</Field></IndexedFields></AdditionalIndex>`);
  const schedule = (months: string, days: string) => externalXml("JobSchedule",
    `<Schedule><Months>${months}</Months><WeekDays>${days}</WeekDays></Schedule>`);
  const plans = [
    planMetadataXml("AdditionalIndexes", index("Старый", "Код"), index("Новый", "Код"), index("Старый", "Имя")),
    planMetadataXml("JobSchedule", schedule("1", "2"), schedule("3", "2"), schedule("1", "4")),
  ];
  assert.ok(plans.every(({ changes }) => changes.some(({ origin, resolution }) => origin === "conflict" && resolution === undefined)));
});

const composition = (body: string): string => '\uFEFF<?xml version="1.0" encoding="UTF-8"?>\r\n'
  + '<DataCompositionSchema xmlns="http://v8.1c.ru/8.1/data-composition-system/schema"' +
  ' xmlns:dcsset="http://v8.1c.ru/8.1/data-composition-system/settings">' + body + "</DataCompositionSchema>\r\n";

test("merges schema parameters and named variants without losing repeated opaque sections", () => {
  const preserved = "<calculatedField><dataPath>Сумма</dataPath></calculatedField>" +
    "<calculatedField><dataPath>Цена</dataPath></calculatedField>";
  const parameter = "<parameter><name>Период</name><value>1</value></parameter>";
  const variant = "<settingsVariant><dcsset:name>Основной</dcsset:name></settingsVariant>";
  const base = composition(preserved + parameter);
  const left = base.replace(">1</value>", ">2</value>");
  const right = composition(preserved + parameter + variant);
  const plan = planMetadataXml("DataCompositionSchema", base, left, right);
  assert.ok(isDataCompositionSchema(base));
  assert.ok(!isDataCompositionSchema('<document xmlns="http://v8.1c.ru/8.2/data/spreadsheet"/>'));
  assert.deepEqual(plan.problems, []);
  assert.equal(plan.xml, composition(preserved + parameter.replace(">1</value>", ">2</value>") + variant));
  assert.deepEqual(plan.changes.map(({ path }) => path.slice(1)), [["Параметры", "Период"], ["Варианты настроек", "Основной"]]);
  assert.match(planMetadataXml("DataCompositionSchema", base, composition(parameter + parameter), base).problems.join(), /Повтор записи СКД/);
});

test("orders independent schema additions correctly and holds two edits to one named query", () => {
  const parameter = "<parameter><name>Период</name></parameter>";
  const variant = "<settingsVariant><dcsset:name>Основной</dcsset:name></settingsVariant>";
  const independent = planMetadataXml("DataCompositionSchema", composition(""), composition(variant), composition(parameter));
  assert.equal(independent.xml, composition(parameter + variant));
  assert.ok(independent.changes.every(({ origin }) => origin !== "conflict"));

  const variantOf = (query: string): string => composition("<dataSet><name>Объединение</name><item><name>Продажи</name>" +
    "<field>А</field><field>Б</field><query>" + query + "</query></item></dataSet>");
  const plan = planMetadataXml("DataCompositionSchema", variantOf("SELECT A\nFROM B"),
    variantOf("SELECT C\nFROM B"), variantOf("SELECT A\nFROM D"), "merge-incoming");
  assert.deepEqual(plan.problems, []);
  assert.ok(plan.changes.some(({ path, origin, resolution }) =>
    path.at(-1) === "Запрос" && path.includes("Продажи") && origin === "conflict" && resolution === undefined));
});
