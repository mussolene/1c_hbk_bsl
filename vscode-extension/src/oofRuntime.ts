import { createHash } from "node:crypto";
import { createWriteStream } from "node:fs";
import { chmod, mkdir, mkdtemp, rename, rm, stat } from "node:fs/promises";
import * as path from "node:path";
import type { Readable } from "node:stream";
import { pipeline } from "node:stream/promises";
import { isExecutable } from "./binaryResolution";

export const oofVersion = "1.0.0-rc.3";

interface OofRelease {
  name: string;
  size: number;
  sha256: string;
}

// Digests from the versioned release's SHA256SUMS-oof-portable.
const releases: Record<string, OofRelease> = {
  "linux-x64": { name: "linux-x86_64", size: 4983775, sha256: "fff8db4f1823720939c71f93fd8b06eec27f2275bfc5176af0bad4b120cd1747" },
  "darwin-arm64": { name: "macos-arm64", size: 4057203, sha256: "d970134110442010066c33584fd26601fd8228a55c0dc2a29c24035690fcd9eb" },
  "darwin-x64": { name: "macos-x86_64", size: 4183392, sha256: "47ef5725c1a00f5e620e33d42feb8bdcc43fc8a6c18a7f2c97ebdc7f9f9c4007" },
  "win32-x64": { name: "windows-x86_64", size: 17308654, sha256: "39471bb62986fbca88c56c9af85e254f279fbcb12279a11f9dc3cebeac9596fe" },
};

interface ZipEntry {
  fileName: string;
  uncompressedSize: number;
  externalFileAttributes: number;
}

const yauzl = require("yauzl") as {
  fromBufferPromise(bytes: Buffer, options: { lazyEntries: true; strictFileNames: true }): Promise<{
    eachEntry(): AsyncIterable<ZipEntry>;
    openReadStreamPromise(entry: ZipEntry): Promise<Readable>;
    close(): void;
  }>;
};

export function oofRelease(platform: string = process.platform, arch: string = process.arch) {
  const release = releases[`${platform}-${arch}`];
  if (!release) return undefined;
  const bundle = `oof-${oofVersion}-${release.name}`;
  return {
    ...release,
    bundle,
    executable: platform === "win32" ? "oof.exe" : "oof",
    url: `https://github.com/mussolene/onec-ordinary-forms/releases/download/v${oofVersion}/${bundle}.zip`,
  };
}

type PortableRelease = NonNullable<ReturnType<typeof oofRelease>>;

export async function usableOof(file: string): Promise<boolean> {
  const info = await stat(file).catch(() => undefined);
  return !!info?.isFile() && isExecutable(file);
}

async function downloadArchive(
  release: PortableRelease, signal: AbortSignal, progress: (fraction: number) => void,
): Promise<Buffer> {
  const response = await fetch(release.url, { signal });
  if (!response.ok || !response.body) throw new Error(`GitHub вернул HTTP ${response.status}.`);
  const reader = response.body.getReader();
  const chunks: Uint8Array[] = [];
  let size = 0;
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      size += value.byteLength;
      if (size > release.size) throw new Error("Архив oof больше опубликованного размера.");
      chunks.push(value);
      progress(size / release.size);
    }
    return Buffer.concat(chunks, size);
  } finally {
    await reader.cancel().catch(() => undefined);
    reader.releaseLock();
  }
}

export async function installOofArchive(
  release: PortableRelease, bytes: Buffer, destination: string, signal?: AbortSignal,
): Promise<void> {
  if (bytes.length !== release.size || createHash("sha256").update(bytes).digest("hex") !== release.sha256) {
    throw new Error("Архив oof не совпадает с опубликованной контрольной суммой SHA-256.");
  }
  signal?.throwIfAborted();
  const parent = path.dirname(destination);
  await mkdir(parent, { recursive: true });
  const staging = await mkdtemp(path.join(parent, ".install-"));
  const executable = path.join(staging, release.executable);
  try {
    const zip = await yauzl.fromBufferPromise(bytes, { lazyEntries: true, strictFileNames: true });
    try {
      let uncompressed = 0;
      for await (const entry of zip.eachEntry()) {
        signal?.throwIfAborted();
        const prefix = `${release.bundle}/`;
        const name = entry.fileName.startsWith(prefix) ? entry.fileName.slice(prefix.length) : "";
        const allowed = name === release.executable || name === "LICENSE" || name === "DEPENDENCIES.json" ||
          /^licenses\/[A-Za-z0-9._+-]+\.txt$/.test(name);
        uncompressed += entry.uncompressedSize;
        if (!allowed || (entry.externalFileAttributes >>> 16 & 0xf000) === 0xa000 || uncompressed > 96 * 1024 * 1024) {
          throw new Error("Неподдерживаемое содержимое архива oof.");
        }
        const file = path.join(staging, name);
        await mkdir(path.dirname(file), { recursive: true });
        const stream = await zip.openReadStreamPromise(entry);
        await pipeline(stream, createWriteStream(file, { flags: "wx" }), { signal });
      }
    } finally {
      zip.close();
    }
    await chmod(executable, 0o755);
    signal?.throwIfAborted();
    try {
      await rename(staging, destination);
    } catch (error) {
      // Another VS Code window may have installed the same version first.
      if (!await usableOof(path.join(destination, release.executable))) throw error;
    }
  } finally {
    await rm(staging, { recursive: true, force: true });
  }
}

export async function downloadOof(
  release: PortableRelease, destination: string, signal: AbortSignal, progress: (fraction: number) => void,
): Promise<void> {
  const deadline = AbortSignal.any([signal, AbortSignal.timeout(120_000)]);
  const bytes = await downloadArchive(release, deadline, progress);
  await installOofArchive(release, bytes, destination, deadline);
}
