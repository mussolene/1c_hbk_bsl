import { TextDecoder } from "node:util";

const endMarker = 0x7fffffff;
const containerHeaderSize = 16;
const documentBlockSize = 0xa000;
const blockHeaderSize = 31;
const tocBlockSize = 0x200;
const tocEntrySize = 12;
const descriptorNameOffset = 20;
const utf8 = new TextDecoder("utf-8", { fatal: true });

interface FormStream {
  descriptor: Buffer;
  payload: Buffer;
}

function invalidContainer(): never {
  throw new Error("Некорректный контейнер Form.bin или неподдерживаемая структура обычной формы.");
}

// The block layout and stream names are verified against onec-ordinary-forms.
function readContainer(bytes: Uint8Array) {
  const data = Buffer.from(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  if (data.length < containerHeaderSize || data.readUInt32LE(0) !== endMarker ||
      data.readInt32LE(4) <= 0 || data.readUInt32LE(8) !== 2 || data.readUInt32LE(12) !== 0) {
    invalidContainer();
  }

  const ranges: Array<[number, number]> = [[0, containerHeaderSize]];
  const visited = new Set<number>();
  let storageBudget = data.length - containerHeaderSize;

  const readDocument = (start: number): Buffer => {
    const chunks: Buffer[] = [];
    let offset = start;
    let remaining: number | undefined;
    do {
      if (offset < containerHeaderSize || offset >= data.length || visited.has(offset) ||
          visited.size >= 1024 * 1024) {
        invalidContainer();
      }
      visited.add(offset);
      const header = /^\r\n([0-9a-f]{1,8})[ \t]+([0-9a-f]{1,8})[ \t]+([0-9a-f]{1,8})[ \t]*\r\n/i
        .exec(data.toString("latin1", offset, Math.min(offset + 64, data.length)));
      if (!header) invalidContainer();
      const totalSize = Number.parseInt(header[1], 16);
      const blockSize = Number.parseInt(header[2], 16);
      const next = Number.parseInt(header[3], 16);
      const payload = offset + header[0].length;
      if (payload + blockSize > data.length) invalidContainer();
      if (remaining === undefined) {
        if (totalSize > storageBudget) invalidContainer();
        storageBudget -= totalSize;
        remaining = totalSize;
      }
      ranges.push([offset, payload + blockSize]);
      const length = Math.min(blockSize, remaining);
      chunks.push(data.subarray(payload, payload + length));
      remaining -= length;
      offset = next;
    } while (offset !== endMarker);
    if (remaining !== 0) invalidContainer();
    return Buffer.concat(chunks);
  };

  const toc = readDocument(containerHeaderSize);
  if (toc.length !== 2 * tocEntrySize) invalidContainer();

  const entries = [0, tocEntrySize].map((offset) => {
    if (toc.readUInt32LE(offset + 8) !== endMarker) invalidContainer();
    const descriptor = readDocument(toc.readUInt32LE(offset));
    if (descriptor.length < 24 || descriptor.length % 2 !== 0 || descriptor.readUInt32LE(16) !== 0) {
      invalidContainer();
    }
    const name = descriptor.toString("utf16le", descriptorNameOffset).split("\0", 1)[0];
    const payload = readDocument(toc.readUInt32LE(offset + 4));
    return { name, descriptor, payload };
  });
  if (!entries.some(({ name }) => name === "form") || !entries.some(({ name }) => name === "module")) {
    invalidContainer();
  }
  ranges.sort(([left], [right]) => left - right);
  for (let i = 1; i < ranges.length; i++) {
    if (ranges[i][0] < ranges[i - 1][1]) invalidContainer();
  }
  return { header: data.subarray(0, containerHeaderSize), entries };
}

function moduleText(bytes: Uint8Array): string {
  return utf8.decode(bytes).replace(/^\uFEFF+/, "").replace(/\r\n|\r/g, "\n");
}

export function readOrdinaryFormModule(bytes: Uint8Array): string {
  const { entries } = readContainer(bytes);
  return moduleText(entries.find(({ name }) => name === "module")!.payload);
}

export function replaceOrdinaryFormModule(bytes: Uint8Array, contents: Uint8Array): Uint8Array {
  const { header, entries } = readContainer(bytes);
  const module = entries.find(({ name }) => name === "module")!;
  const text = moduleText(contents);
  if (moduleText(module.payload) === text) return bytes;
  module.payload = Buffer.from(`\uFEFF${text.replace(/\n/g, "\r\n")}`, "utf8");
  return writeContainer(header, entries);
}

export function packPrettyDataForm(form: Uint8Array, module: Uint8Array): Buffer {
  const source = utf8.decode(form).trim();
  if (!source.startsWith("{") || !source.endsWith("}")) {
    throw new Error("PrettyData должен содержать скобочный поток обычной формы.");
  }
  const header = Buffer.alloc(containerHeaderSize);
  header.writeUInt32LE(endMarker, 0);
  header.writeUInt32LE(tocBlockSize, 4);
  header.writeUInt32LE(2, 8);
  const streams = [["form", form], ["module", module]] as const;
  return writeContainer(header, streams.map(([name, payload]) => ({
    descriptor: Buffer.concat([Buffer.alloc(descriptorNameOffset), Buffer.from(`${name}\0\0`, "utf16le")]),
    payload: Buffer.from(payload),
  })));
}

function writeContainer(header: Buffer, entries: FormStream[]): Buffer {
  const parts: Buffer[] = [header];
  let offset = header.length;
  const appendBlock = (payload: Buffer, size: number, capacity: number, next: number): void => {
    const fields = [size, capacity, next].map((value) => value.toString(16).padStart(8, "0"));
    parts.push(Buffer.from(`\r\n${fields.join(" ")} \r\n`, "ascii"), payload);
    if (capacity > payload.length) parts.push(Buffer.alloc(capacity - payload.length));
    offset += blockHeaderSize + capacity;
    if (offset > endMarker) invalidContainer();
  };
  const appendDocument = (payload: Buffer): number => {
    const start = offset;
    for (let index = 0; index === 0 || index < payload.length; index += documentBlockSize) {
      const chunk = payload.subarray(index, index + documentBlockSize);
      const last = index + chunk.length === payload.length;
      const next = last ? endMarker : offset + blockHeaderSize + chunk.length;
      appendBlock(chunk, index === 0 ? payload.length : chunk.length, chunk.length, next);
    }
    return start;
  };

  const toc = Buffer.alloc(entries.length * tocEntrySize);
  appendBlock(toc, toc.length, tocBlockSize, endMarker);
  entries.forEach(({ descriptor }, index) => {
    toc.writeUInt32LE(appendDocument(descriptor), index * tocEntrySize);
    toc.writeUInt32LE(endMarker, index * tocEntrySize + 8);
  });
  // Match the platform layout with descriptors first and payloads in reverse table order.
  for (let index = entries.length - 1; index >= 0; index--) {
    toc.writeUInt32LE(appendDocument(entries[index].payload), index * tocEntrySize + 4);
  }
  return Buffer.concat(parts, offset);
}
