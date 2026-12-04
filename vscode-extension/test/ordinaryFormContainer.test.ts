import assert from "node:assert/strict";
import test from "node:test";
import { packPrettyDataForm, readOrdinaryFormModule, replaceOrdinaryFormModule } from "../src/ordinaryFormContainer";

const end = 0x7fffffff;
const form = Buffer.from([1, 0, 0xff, 0x17, 0x0a]);

// A minimal platform container with an opaque form stream and a UTF-8 module.
function fixture(module: Buffer): Buffer {
  const header = Buffer.alloc(16);
  [end, 512, 2, 0].forEach((value, index) => header.writeUInt32LE(value, 4 * index));
  const block = (payload: Buffer): Buffer => {
    const size = payload.length.toString(16).padStart(8, "0");
    return Buffer.concat([Buffer.from(`\r\n${size} ${size} 7fffffff \r\n`), payload]);
  };
  const descriptor = (name: string): Buffer =>
    block(Buffer.concat([Buffer.alloc(20, 0), Buffer.from(`${name}\0\u1e29`, "utf16le")]));
  const descriptors = [descriptor("form"), descriptor("module")];
  const payloads = [block(form), block(module)];
  const toc = Buffer.alloc(24);
  let offset = header.length + block(toc).length;
  descriptors.forEach((value, index) => {
    toc.writeUInt32LE(offset, index * 12);
    toc.writeUInt32LE(end, index * 12 + 8);
    offset += value.length;
  });
  payloads.forEach((value, index) => {
    toc.writeUInt32LE(offset, index * 12 + 4);
    offset += value.length;
  });
  return Buffer.concat([header, block(toc), ...descriptors, ...payloads]);
}

test("opens the BSL stream and leaves the container unchanged on a no-op save", () => {
  const bytes = fixture(Buffer.from("\ufeff// Модуль\r\n"));
  assert.equal(readOrdinaryFormModule(bytes), "// Модуль\n");
  assert.equal(replaceOrdinaryFormModule(bytes, Buffer.from("// Модуль\n")), bytes);
});

test("normalizes mixed newlines to the lines shown by the editor", () => {
  const bytes = fixture(Buffer.from("// First\r\r\n// Second\r// Third"));
  assert.equal(readOrdinaryFormModule(bytes), "// First\n\n// Second\n// Third");
  const edited = "// Edited\n" + readOrdinaryFormModule(bytes);
  assert.equal(readOrdinaryFormModule(replaceOrdinaryFormModule(bytes, Buffer.from(edited))), edited);
});

test("writes growing, shrinking and empty modules while preserving the raw form stream", () => {
  let bytes: Uint8Array = fixture(Buffer.from("// old"));
  for (const module of ["// Комментарий\n".repeat(5000), "// А\n", ""]) {
    bytes = replaceOrdinaryFormModule(bytes, Buffer.from(module));
    assert.equal(readOrdinaryFormModule(bytes), module);
    const container = Buffer.from(bytes);
    const formBlock = container.readUInt32LE(16 + 31 + 4);
    assert.deepEqual(container.subarray(formBlock + 31, formBlock + 31 + form.length), form);
    assert.equal(container.includes(Buffer.from("// old")), false);
  }
});

test("rejects malformed containers, non-UTF-8 code and aliased streams", () => {
  const valid = fixture(Buffer.from("// module"));
  const aliased = Buffer.from(valid);
  aliased.writeUInt32LE(aliased.readUInt32LE(16 + 31 + 4), 16 + 31 + 16);
  assert.throws(() => readOrdinaryFormModule(aliased));
  assert.throws(() => readOrdinaryFormModule(valid.subarray(0, -1)));
  const invalid = fixture(Buffer.from([0xff]));
  assert.throws(() => readOrdinaryFormModule(invalid));
  assert.throws(() => replaceOrdinaryFormModule(invalid, Buffer.from("")));
});

test("packs the original PrettyData bytes and an optional module into two streams", () => {
  const raw = Buffer.from('\uFEFF{\r\n\t"Текст с { и }",\r\n\t1\r\n}');
  const binary = packPrettyDataForm(raw, Buffer.from("\uFEFF// test\r\n"));
  const formBlock = binary.readUInt32LE(16 + 31 + 4);
  assert.deepEqual(binary.subarray(formBlock + 31, formBlock + 31 + raw.length), raw);
  assert.equal(readOrdinaryFormModule(binary), "// test\n");
  assert.equal(readOrdinaryFormModule(packPrettyDataForm(raw, Buffer.alloc(0))), "");
  assert.throws(() => packPrettyDataForm(Buffer.from("not a form"), Buffer.alloc(0)), /PrettyData/);
});
