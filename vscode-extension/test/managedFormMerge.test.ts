import assert from "node:assert/strict";
import test from "node:test";
import { planManagedForm } from "../src/managedFormMerge";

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
