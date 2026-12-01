import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import * as path from "node:path";
import test from "node:test";
import { comparisonKind, planMetadataXml } from "../src/managedFormMerge";
import { metadataMergeAttributes, metadataMergePatterns } from "../src/metadataMergeAttributes";

test("removes all HBK blocks and legacy rules while preserving unrelated Git attributes", () => {
  const legacy = '# 1C HBK BSL metadata merging\r\n"/Project/Configuration.xml" -merge\r\n';
  const retained = '"/Project/Catalogs/*.xml" -merge\r\n"unrelated.xml" -merge\r\n';
  const original = "*.custom merge=custom\n" + legacy + retained;
  const rules = new Map([["/Project", ["/Project/Configuration.xml"]], ["/Extension", ["/Extension/Configuration.xml"]]]);
  const enabled = metadataMergeAttributes(original, rules);
  assert.equal(metadataMergeAttributes(enabled, rules), enabled);
  assert.match(enabled, /"\/Extension\/Configuration.xml" merge=onec-hbk-xml/);
  assert.equal(metadataMergeAttributes(enabled), "*.custom merge=custom\n" + retained);
  assert.throws(() => metadataMergeAttributes('# 1C HBK BSL merge driver ""\n'), /повреждён/);
});

test("ordinary git merge writes a clean schema and preserves its stages when both branches edit one query", () => {
  const root = mkdtempSync(path.join(tmpdir(), "hbk-xml-merge-"));
  const git = (...args: string[]) => spawnSync("git", args, { cwd: root, encoding: "utf8" });
  const pass = (...args: string[]): string => {
    const result = git(...args);
    assert.equal(result.status, 0, result.stderr);
    return result.stdout.trim();
  };
  const file = "Reports/Report/Templates/QA's schema/Ext/Template.xml";
  const local = path.join(root, file);
  const commonQuery = "SELECT 1\nFROM Sales\nWHERE Enabled\nORDER BY Period";
  const xml = (query = commonQuery, value = "1", variant = ""): string =>
    '<DataCompositionSchema xmlns="http://v8.1c.ru/8.1/data-composition-system/schema"' +
    ' xmlns:dcsset="http://v8.1c.ru/8.1/data-composition-system/settings">' +
    `<dataSet><name>Set</name><query>${query}</query></dataSet><parameter><name>Period</name><value>${value}</value></parameter>` +
    variant + "</DataCompositionSchema>\n";
  const save = (contents: string, branch: string): void => {
    writeFileSync(local, contents);
    pass("add", "--", file);
    pass("commit", "-qm", branch);
  };
  try {
    pass("init", "-qb", "main");
    pass("config", "user.name", "HBK QA");
    pass("config", "user.email", "hbk-qa@example.invalid");
    const driver = path.resolve(__dirname, "../src/metadataMergeDriver.js");
    const command = [process.execPath, driver].map((arg) => "'" + arg.split(path.sep).join("/").replace(/'/g, "'\\''") + "'").join(" ");
    const attributes = path.join(root, "temporary.attributes");
    const rules = metadataMergeAttributes("", new Map([["", ["**/Templates/*/Ext/Template.xml"]]]));
    const driverKey = "merge.onec-hbk-xml.driver";
    const driverCommand = command + " %O %A %B %P";
    writeFileSync(attributes, rules);
    mkdirSync(path.dirname(local), { recursive: true });

    save(xml(), "base");
    const base = pass("rev-parse", "HEAD");
    const variant = "<settingsVariant><dcsset:name>Alternative</dcsset:name></settingsVariant>";
    save(xml(undefined, "2"), "parameter");
    pass("switch", "-qc", "incoming", base);
    save(xml(undefined, undefined, variant), "variant");
    pass("switch", "-q", "main");
    pass("-c", `core.attributesFile=${attributes}`, "-c", `${driverKey}=${driverCommand}`, "merge", "--no-edit", "--", "refs/heads/incoming");
    assert.equal(readFileSync(local, "utf8"), xml(undefined, "2", variant));
    assert.equal(git("config", "--local", "--get", driverKey).status, 1);
    assert.match(pass("check-attr", "merge", "--", file), /merge: unspecified$/);
    const merged = pass("rev-parse", "HEAD");

    pass("config", driverKey, driverCommand);
    writeFileSync(path.join(root, ".git/info/attributes"), rules);
    save(xml(commonQuery.replace("SELECT 1", "SELECT 2"), "2", variant), "main query");
    pass("switch", "-qc", "incoming-query", merged);
    save(xml(commonQuery.replace("ORDER BY Period", "ORDER BY Customer"), "2", variant), "incoming query");
    pass("switch", "-q", "main");
    assert.equal(git("merge", "--no-edit", "incoming-query").status, 1);
    assert.match(readFileSync(local, "utf8"), /<query>SELECT 2\nFROM Sales\nWHERE Enabled\nORDER BY Period<\/query>/);
    assert.deepEqual(pass("ls-files", "-u", "--", file).split("\n").map((line) => / ([123])\t/.exec(line)?.[1]), ["1", "2", "3"]);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test("the configured Git driver merges object descriptors and holds duplicate names for HBK", () => {
  const root = mkdtempSync(path.join(tmpdir(), "hbk-object-merge-"));
  const git = (...args: string[]) => spawnSync("git", args, { cwd: root, encoding: "utf8" });
  const pass = (...args: string[]): string => {
    const result = git(...args);
    assert.equal(result.status, 0, result.stderr);
    return result.stdout.trim();
  };
  const driver = path.resolve(__dirname, "../src/metadataMergeDriver.js");
  const command = [process.execPath, driver].map((arg) => "'" + arg.split(path.sep).join("/").replace(/'/g, "'\\''") + "'").join(" ");
  const projects = [
    { prefix: "Configuration", directory: "Catalogs", name: "Form", kind: "Catalog", member: "Attribute" },
    { prefix: "Extension", directory: "Documents", name: "Configuration", kind: "Document", member: "Attribute" },
    { prefix: "Configuration", directory: "InformationRegisters", name: "Prices", kind: "InformationRegister", member: "Dimension" },
    { prefix: "Configuration", directory: "AccumulationRegisters", name: "Stock", kind: "AccumulationRegister", member: "Resource" },
    { prefix: "Extension", directory: "Enums", name: "State", kind: "Enum", member: "EnumValue" },
    { prefix: "Configuration", directory: "ChartsOfCharacteristicTypes", name: "Properties", kind: "ChartOfCharacteristicTypes", member: "Attribute" },
    { prefix: "Extension", directory: "ExchangePlans", name: "Content", kind: "ExchangePlan", member: "Attribute" },
  ] as const;
  const descriptor = ({ kind, member }: typeof projects[number], memberName: string, comment = "Base"): string =>
    `<MetaDataObject xmlns="http://v8.1c.ru/8.3/MDClasses"><${kind} uuid="11111111-1111-1111-1111-111111111111">`
    + '<Properties><Name>Object</Name></Properties><ChildObjects>'
    + `<${member} uuid="22222222-2222-2222-2222-222222222222">`
    + `<Properties><Name>${memberName}</Name><Comment>${comment}</Comment></Properties></${member}>`
    + `</ChildObjects></${kind}></MetaDataObject>\n`;
  try {
    pass("init", "-qb", "main");
    pass("config", "user.name", "HBK QA");
    pass("config", "user.email", "hbk-qa@example.invalid");
    pass("config", "merge.onec-hbk-xml.driver", command + " %O %A %B %P");
    const rules = new Map(projects.map(({ prefix }) => [`/${prefix}`, metadataMergePatterns(`/${prefix}`)]));
    writeFileSync(path.join(root, ".git/info/attributes"), metadataMergeAttributes("", rules));
    for (const project of projects) {
      const { prefix, directory, name, kind } = project;
      mkdirSync(path.join(root, prefix, directory), { recursive: true });
      writeFileSync(path.join(root, prefix, "Configuration.xml"), "<marker/>");
      const file = `${prefix}/${directory}/${name}.xml`;
      assert.equal(comparisonKind(path.join(root, file)), kind);
      assert.match(pass("check-attr", "merge", "--", file), /merge: onec-hbk-xml$/);
      assert.match(pass("check-attr", "merge", "--", `${prefix}/${directory}/${name}/Forms/Editor.xml`), /merge: unspecified$/);
      if (kind === "ExchangePlan") {
        const content = `${prefix}/${directory}/${name}/Ext/Content.xml`;
        assert.equal(comparisonKind(path.join(root, content)), "ExchangePlanContent");
        assert.match(pass("check-attr", "merge", "--", content), /merge: onec-hbk-xml$/);
      }
      writeFileSync(path.join(root, file), descriptor(project, "OldName"));
    }
    pass("add", ".");
    pass("commit", "-qm", "base");
    const base = pass("rev-parse", "HEAD");
    for (const [branch, memberName, comment] of [["main", "NewName", "Base"], ["incoming", "OldName", "Changed"]]) {
      if (branch === "incoming") pass("switch", "-qc", branch, base);
      for (const project of projects) {
        const { prefix, directory, name } = project;
        writeFileSync(path.join(root, prefix, directory, name + ".xml"), descriptor(project, memberName, comment));
      }
      pass("commit", "-qam", branch);
    }
    pass("switch", "-q", "main");
    pass("merge", "--no-edit", "incoming");
    for (const project of projects) {
      const { prefix, directory, name } = project;
      assert.equal(readFileSync(path.join(root, prefix, directory, name + ".xml"), "utf8"), descriptor(project, "NewName", "Changed"));
    }
    const merged = pass("rev-parse", "HEAD");
    for (const [branch, uuid, memberName] of [
      ["main", "33333333-3333-3333-3333-333333333333", "Duplicate"],
      ["duplicate", "44444444-4444-4444-4444-444444444444", "duplicate"],
    ]) {
      if (branch === "duplicate") pass("switch", "-qc", branch, merged);
      for (const project of projects) {
        const { prefix, directory, name, member } = project;
        const addition = `<${member} uuid="${uuid}"><Properties><Name>${memberName}</Name></Properties></${member}>`;
        writeFileSync(path.join(root, prefix, directory, name + ".xml"), descriptor(project, "NewName", "Changed")
          .replace("</ChildObjects>", addition + "</ChildObjects>"));
      }
      pass("commit", "-qam", branch);
    }
    pass("switch", "-q", "main");
    assert.equal(git("merge", "--no-edit", "duplicate").status, 1);
    for (const { prefix, directory, name, kind } of projects) {
      const file = `${prefix}/${directory}/${name}.xml`;
      assert.deepEqual(pass("ls-files", "-u", "--", file).split("\n").map((line) => / ([123])\t/.exec(line)?.[1]), ["1", "2", "3"]);
      const plan = planMetadataXml(kind, pass("show", `:1:${file}`), pass("show", `:2:${file}`), pass("show", `:3:${file}`));
      assert.match(plan.problems.join(), /Дублируется имя duplicate/i);
    }
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});
