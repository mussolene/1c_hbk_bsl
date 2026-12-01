import assert from "node:assert/strict";
import test from "node:test";
import { parseConfigurationSupport } from "../src/configurationSupport";

const supplierId = "10000000-0000-0000-0000-000000000001";
const secondId = "10000000-0000-0000-0000-000000000002";
const catalog = "a0000000-0000-0000-0000-000000000003";
const document = "b0000000-0000-0000-0000-000000000004";
const foreign = "c0000000-0000-0000-0000-000000000005";
const header = `${supplierId},0,${secondId},"10.3.88.3","Фирма ""1С"", тест","Конфигурация"`;
const oneVendor = `\uFEFF{6,0,1,${header},2,\n0,0,${catalog.toUpperCase()},${catalog},\n1,-1,${document},${foreign},0,1}`;

test("indexes the local UUID and leaves the other side of a supplier mapping out", () => {
  const rules = parseConfigurationSupport(Buffer.from(oneVendor));
  assert.deepEqual([...rules ?? []], [[catalog, "locked"], [document, "editable"]]);
  assert.equal(rules?.get(foreign), undefined);
});

test("keeps conflicting supplier rules visible and recognizes the remaining status codes", () => {
  const input = `{6,0,2,${header},2,0,0,${catalog},${catalog},2,0,${document},${document},\n`
    + `0,0,${header},3,1,0,${catalog},${catalog},3,0,${foreign},${foreign},4,0,${secondId},${secondId},0,1}`;
  assert.deepEqual([...parseConfigurationSupport(Buffer.from(input)) ?? []], [
    [catalog, "mixed"], [document, "cancelled"], [foreign, "unsupported"], [secondId, "unknown"],
  ]);
});

test("rejects unknown format, invalid records, and partial multi-supplier data", () => {
  for (const input of [
    oneVendor.replace("{6", "{5"),
    oneVendor.slice(0, -1),
    oneVendor.replace("6,0,1", "6,0,2"),
    oneVendor.replace("2,\n0,0", "999999,\n0,0"),
    oneVendor.replace(document, "not-a-uuid"),
    oneVendor.replace("1,-1", "8,-1"),
  ]) {
    assert.equal(parseConfigurationSupport(Buffer.from(input)), undefined);
  }
  assert.equal(parseConfigurationSupport(Uint8Array.of(0xff, 0xff)), undefined);
});
