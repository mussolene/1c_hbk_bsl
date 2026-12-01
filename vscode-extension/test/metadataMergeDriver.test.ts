import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import * as path from "node:path";
import test from "node:test";
import { metadataMergeAttributes } from "../src/metadataMergeAttributes";

test("removes all HBK blocks and legacy rules while preserving unrelated Git attributes", () => {
  const legacy = '# 1C HBK BSL metadata merging\r\n"/Project/Configuration.xml" -merge\r\n';
  const original = "*.custom merge=custom\n" + legacy + '"unrelated.xml" -merge\r\n';
  const rules = new Map([["/Project", ["/Project/Configuration.xml"]], ["/Extension", ["/Extension/Configuration.xml"]]]);
  const enabled = metadataMergeAttributes(original, rules);
  assert.equal(metadataMergeAttributes(enabled, rules), enabled);
  assert.match(enabled, /"\/Extension\/Configuration.xml" merge=onec-hbk-xml/);
  assert.equal(metadataMergeAttributes(enabled), '*.custom merge=custom\n"unrelated.xml" -merge\r\n');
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
