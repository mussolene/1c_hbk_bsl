import assert from "node:assert/strict";
import { mkdtemp, readdir, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import * as path from "node:path";
import test from "node:test";

import { installOofArchive, oofRelease, oofVersion } from "../src/oofRuntime";

test("selects only the four supported portable builds", () => {
  for (const [platform, arch, target] of [
    ["win32", "x64", "windows-x86_64"],
    ["linux", "x64", "linux-x86_64"],
    ["darwin", "arm64", "macos-arm64"],
    ["darwin", "x64", "macos-x86_64"],
  ]) {
    const release = oofRelease(platform, arch);
    assert.ok(release);
    assert.equal(release.bundle, `oof-${oofVersion}-${target}`);
    assert.equal(release.executable, platform === "win32" ? "oof.exe" : "oof");
    assert.match(release.sha256, /^[a-f0-9]{64}$/);
    assert.ok(release.url.endsWith(`/v${oofVersion}/${release.bundle}.zip`));
  }
  assert.equal(oofRelease("linux", "arm64"), undefined);
});

test("rejects a wrong digest and cancellation without publishing a cache directory", async () => {
  const root = await mkdtemp(path.join(tmpdir(), "hbk-oof-test-"));
  const bytes = Buffer.from("invalid ZIP");
  const release = oofRelease("linux", "x64")!;
  try {
    await assert.rejects(installOofArchive({ ...release, size: bytes.length }, bytes, path.join(root, "bad")), /SHA-256/);
    const { createHash } = await import("node:crypto");
    await assert.rejects(installOofArchive({
      ...release, size: bytes.length, sha256: createHash("sha256").update(bytes).digest("hex"),
    }, bytes, path.join(root, "cancelled"), AbortSignal.abort()), { name: "AbortError" });
    assert.deepEqual(await readdir(root), []);
  } finally {
    await rm(root, { recursive: true, force: true });
  }
});
