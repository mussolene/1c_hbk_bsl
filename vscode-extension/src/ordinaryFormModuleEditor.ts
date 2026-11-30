import { createHash, randomUUID } from "node:crypto";
import { chmod, rename, stat } from "node:fs/promises";
import * as vscode from "vscode";
import { readOrdinaryFormModule, replaceOrdinaryFormModule } from "./ordinaryFormContainer";

const scheme = "onec-hbk-form-module";

function sourceUri(uri: vscode.Uri, allowParent = false): vscode.Uri {
  if (uri.scheme !== scheme || !uri.query || uri.fragment) {
    throw vscode.FileSystemError.FileNotFound(uri);
  }
  const source = vscode.Uri.parse(uri.query, true);
  const path = `${source.path}/Module.bsl`;
  const parentPrefix = uri.path.endsWith("/") ? uri.path : `${uri.path}/`;
  if (source.scheme === scheme || uri.authority !== source.authority ||
      !source.path.endsWith("/Form.bin") || (uri.path !== path && !(allowParent && path.startsWith(parentPrefix))) ||
      !vscode.workspace.getWorkspaceFolder(source)) {
    throw vscode.FileSystemError.FileNotFound(uri);
  }
  return source;
}

function fingerprint(bytes: Uint8Array): string {
  return createHash("sha256").update(bytes).digest("hex");
}

function changedSource(): vscode.FileSystemError {
  return vscode.FileSystemError.Unavailable(
    "Form.bin изменился после открытия. Скопируйте свои правки, заново откройте модуль и перенесите их.",
  );
}

class OrdinaryFormModuleProvider implements vscode.FileSystemProvider, vscode.Disposable {
  private readonly changed = new vscode.EventEmitter<vscode.FileChangeEvent[]>();
  readonly onDidChangeFile = this.changed.event;
  private readonly revisions = new Map<string, string>();
  private readonly saves = new Set<string>();
  private readonly close = vscode.workspace.onDidCloseTextDocument(({ uri }) => {
    if (uri.scheme === scheme) this.revisions.delete(uri.toString());
  });

  dispose(): void {
    this.close.dispose();
    this.changed.dispose();
    this.revisions.clear();
  }

  watch(uri: vscode.Uri): vscode.Disposable {
    let source: vscode.Uri;
    try {
      source = sourceUri(uri);
    } catch {
      return new vscode.Disposable(() => {});
    }
    const directory = vscode.Uri.joinPath(source, "..");
    const watcher = vscode.workspace.createFileSystemWatcher(new vscode.RelativePattern(directory, "Form.bin"));
    const event = (type: vscode.FileChangeType) => (): void => this.changed.fire([{ type, uri }]);
    return vscode.Disposable.from(watcher, watcher.onDidChange(event(vscode.FileChangeType.Changed)),
      watcher.onDidCreate(event(vscode.FileChangeType.Created)), watcher.onDidDelete(event(vscode.FileChangeType.Deleted)));
  }

  async stat(uri: vscode.Uri): Promise<vscode.FileStat> {
    const source = sourceUri(uri, true);
    if (uri.path !== `${source.path}/Module.bsl`) {
      return { type: vscode.FileType.Directory, ctime: 0, mtime: 0, size: 0 };
    }
    const fs = vscode.workspace.fs;
    const [info, bytes] = await Promise.all([fs.stat(source), fs.readFile(source)]);
    return { ...info, type: vscode.FileType.File, size: Buffer.byteLength(readOrdinaryFormModule(bytes)) };
  }

  async readFile(uri: vscode.Uri): Promise<Uint8Array> {
    const bytes = await vscode.workspace.fs.readFile(sourceUri(uri));
    const module = Buffer.from(readOrdinaryFormModule(bytes), "utf8");
    const key = uri.toString();
    if (!vscode.workspace.textDocuments.some((document) => document.uri.toString() === key && document.isDirty)) {
      this.revisions.set(key, fingerprint(bytes));
    }
    return module;
  }

  async writeFile(uri: vscode.Uri, contents: Uint8Array): Promise<void> {
    const source = sourceUri(uri);
    const key = uri.toString();
    const expected = this.revisions.get(key);
    if (expected === undefined) throw changedSource();
    if (this.saves.has(key)) throw vscode.FileSystemError.Unavailable("Модуль уже сохраняется.");
    this.saves.add(key);
    try {
      const fs = vscode.workspace.fs;
      const original = await fs.readFile(source);
      if (fingerprint(original) !== expected) throw changedSource();
      const updated = replaceOrdinaryFormModule(original, contents);
      if (updated === original) return;
      const temp = vscode.Uri.joinPath(source, "..", `.Form.bin.${randomUUID()}.tmp`);
      try {
        await fs.writeFile(temp, updated);
        if (source.scheme === "file") {
          const info = await fs.stat(source);
          if (info.type !== vscode.FileType.File) {
            throw vscode.FileSystemError.NoPermissions("Form.bin должен быть обычным файлом.");
          }
          await chmod(temp.fsPath, (await stat(source.fsPath)).mode & 0o777);
        }
        if (fingerprint(await fs.readFile(source)) !== expected) throw changedSource();
        if (source.scheme === "file") {
          await rename(temp.fsPath, source.fsPath);
        } else {
          await fs.rename(temp, source, { overwrite: true });
        }
        this.revisions.set(key, fingerprint(updated));
      } catch (error) {
        await Promise.resolve(fs.delete(temp)).catch(() => {});
        throw error;
      }
      this.changed.fire([{ type: vscode.FileChangeType.Changed, uri }]);
    } finally {
      this.saves.delete(key);
    }
  }

  readDirectory(uri: vscode.Uri): [string, vscode.FileType][] {
    const source = sourceUri(uri, true);
    const path = `${source.path}/Module.bsl`;
    if (uri.path === path) throw vscode.FileSystemError.FileNotADirectory(uri);
    const prefix = uri.path.endsWith("/") ? uri.path : `${uri.path}/`;
    const [next, descendant] = path.slice(prefix.length).split("/");
    return [[next, descendant ? vscode.FileType.Directory : vscode.FileType.File]];
  }
  createDirectory(uri: vscode.Uri): never { throw vscode.FileSystemError.NoPermissions(uri); }
  delete(uri: vscode.Uri): never { throw vscode.FileSystemError.NoPermissions(uri); }
  rename(uri: vscode.Uri): never { throw vscode.FileSystemError.NoPermissions(uri); }
}

export function registerOrdinaryFormModuleEditor(context: vscode.ExtensionContext): void {
  const provider = new OrdinaryFormModuleProvider();
  context.subscriptions.push(provider, vscode.workspace.registerFileSystemProvider(scheme, provider, { isCaseSensitive: true }));
}

export async function openOrdinaryFormModule(source: vscode.Uri): Promise<void> {
  const uri = source.with({ scheme, path: `${source.path}/Module.bsl`, query: source.toString(), fragment: "" });
  const document = await vscode.workspace.openTextDocument(uri);
  await vscode.window.showTextDocument(document);
}
