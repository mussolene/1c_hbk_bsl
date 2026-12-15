import { execFile } from "node:child_process";
import { randomBytes } from "node:crypto";
import { constants } from "node:fs";
import { copyFile, mkdir, mkdtemp, readFile, readdir, realpath, rm, stat, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import * as path from "node:path";
import { promisify } from "node:util";
import * as vscode from "vscode";
import { findExecutableOnPath } from "./binaryResolution";
import { downloadOof, oofRelease, oofVersion, usableOof } from "./oofRuntime";
import { packPrettyDataForm } from "./ordinaryFormContainer";
import { isIncompleteOrdinaryForm, renderOrdinaryForm, type PreviewActions } from "./ordinaryFormPreviewModel";
import { parseXmlTree } from "./xmlTree";

const run = promisify(execFile);
const pictureTypes = new Map([
  [".png", "image/png"], [".jpeg", "image/jpeg"], [".jpg", "image/jpeg"],
  [".gif", "image/gif"], [".webp", "image/webp"], [".bmp", "image/bmp"],
  [".ico", "image/x-icon"],
]);
let pendingInstall: Promise<string | undefined> | undefined;

async function resolveOof(context: vscode.ExtensionContext): Promise<string | undefined> {
  const configured = vscode.workspace.getConfiguration("onecHbkBsl").get<string>("ordinaryFormsOofPath", "").trim();
  if (configured) {
    if (!path.isAbsolute(configured) || !await usableOof(configured)) {
      throw new Error("В onecHbkBsl.ordinaryFormsOofPath укажите полный путь к исполняемому oof.");
    }
    return configured;
  }
  const installed = findExecutableOnPath(process.platform === "win32" ? "oof.exe" : "oof");
  if (installed && await usableOof(installed)) return path.resolve(installed);

  const release = oofRelease();
  if (!release) {
    throw new Error("Для этой платформы нет сборки oof. Укажите установленный oof в onecHbkBsl.ordinaryFormsOofPath.");
  }
  const destination = path.join(context.globalStorageUri.fsPath, "oof", release.bundle);
  const executable = path.join(destination, release.executable);
  if (await usableOof(executable)) return executable;

  pendingInstall ??= (async () => {
    const download = "Скачать oof";
    const size = (release.size / (1024 * 1024)).toFixed(2).replace(".", ",");
    const choice = await vscode.window.showInformationMessage(
      `Для преобразования обычной формы нужен oof ${oofVersion} (${size} МиБ).`, download,
    );
    if (choice !== download) return undefined;
    return vscode.window.withProgress({
      location: vscode.ProgressLocation.Notification, title: `Загрузка oof ${oofVersion}`, cancellable: true,
    }, async (progress, token) => {
      const controller = new AbortController();
      const subscription = token.onCancellationRequested(() => controller.abort());
      if (token.isCancellationRequested) controller.abort();
      let previous = 0;
      try {
        await downloadOof(release, destination, controller.signal, (fraction) => {
          const current = Math.floor(fraction * 100);
          if (current > previous) {
            progress.report({ increment: current - previous });
            previous = current;
          }
        });
        return executable;
      } catch (error) {
        if (controller.signal.aborted) return undefined;
        throw new Error(`Установка oof не удалась. ${error instanceof Error ? error.message : String(error)}`, { cause: error });
      } finally {
        subscription.dispose();
      }
    });
  })().finally(() => { pendingInstall = undefined; });
  return pendingInstall;
}

const xmlScheme = "hbk-form-xml";
const snapshots = new Map<string, string>();

export function registerOrdinaryFormXml(context: vscode.ExtensionContext): void {
  context.subscriptions.push(vscode.workspace.registerTextDocumentContentProvider(xmlScheme, {
    provideTextDocumentContent(uri) {
      return snapshots.get(uri.toString());
    },
  }));
}

async function renderFile(xmlPath: string, bundledPictures: string, actions: PreviewActions) {
  const sizeLimit = 8 * 1024 * 1024;
  if ((await stat(xmlPath)).size > sizeLimit) throw new Error("XML формы превышает 8 МБ.");
  const root = await realpath(path.dirname(xmlPath));
  let remaining = sizeLimit;
  let standardFiles: Promise<Map<string, string>> | undefined;
  const readPicture = async (directory: string, resource: string, bundled = false) => {
    try {
      const decoded = decodeURIComponent(resource);
      // A package resource is a relative path, never a URL or an absolute path.
      if (decoded.startsWith("/") || /[:\\]/.test(decoded)) return;
      const base = await realpath(directory);
      const file = await realpath(path.resolve(base, decoded));
      const relative = path.relative(base, file);
      if (!relative || relative === ".." || relative.startsWith(`..${path.sep}`) || path.isAbsolute(relative)) return;
      const suffix = path.extname(file).toLowerCase();
      const mime = bundled && suffix === ".svg" ? "image/svg+xml" : pictureTypes.get(suffix);
      if (!mime) return;
      const info = await stat(file);
      if (!info.isFile() || info.size > remaining) return;
      remaining -= info.size;
      return { mime, bytes: await readFile(file) };
    } catch {
      return undefined;
    }
  };
  const xml = await readFile(xmlPath, "utf8");
  const html = await renderOrdinaryForm(xml,
    (resource, packageRelative) => readPicture(root,
      packageRelative ? `${encodeURIComponent(path.parse(xmlPath).name)}/${resource}` : resource),
    async (name) => {
      standardFiles ??= readdir(bundledPictures, { withFileTypes: true })
        .then((entries) => new Map(entries.filter((entry) => entry.isFile() && /\.(png|svg)$/.test(entry.name))
          .map(({ name: file }) => [path.parse(file).name, file])));
      const file = (await standardFiles).get(name);
      return file ? readPicture(bundledPictures, file, true) : undefined;
    }, actions);
  return { html, xml };
}

type InputKind = "bin" | "pretty" | "xml";
type OofDiagnostic = { code?: string; message?: string; severity?: string };

async function metadataArgs(uri: vscode.Uri): Promise<string[]> {
  const workspace = vscode.workspace.getWorkspaceFolder(uri)?.uri.fsPath;
  if (!workspace) return [];
  let directory = path.dirname(uri.fsPath);
  while (true) {
    const marker = await stat(path.join(directory, "Configuration.xml")).catch(() => undefined);
    if (marker?.isFile()) return ["--metadata", directory];
    const parent = path.dirname(directory);
    if (directory === workspace || parent === directory) return [];
    directory = parent;
  }
}

async function runOof(executable: string, operation: "dump" | "build", source: string, output: string,
  metadata: string[], mode: "strict" | "preview" | "draft" = "strict"): Promise<void> {
  const args = [operation, source, output, "--json", ...metadata];
  if (mode === "draft") args.push("--draft");
  try {
    await run(executable, args, {
      cwd: path.dirname(output), timeout: 15000, maxBuffer: 1024 * 1024, windowsHide: true,
    });
  } catch (error) {
    const failure = error as NodeJS.ErrnoException & { stdout?: string; killed?: boolean };
    if (failure.code === "ENOENT") {
      throw new Error("Не найден oof. Укажите полный путь к нему в onecHbkBsl.ordinaryFormsOofPath.", { cause: error });
    }
    if (failure.killed) throw new Error("oof не завершил преобразование за 15 секунд.", { cause: error });
    let diagnostic: OofDiagnostic | undefined;
    try {
      const result = JSON.parse(failure.stdout ?? "") as { diagnostics?: OofDiagnostic[] };
      const diagnostics = result.diagnostics ?? [];
      diagnostic = diagnostics.find((item) => item.severity === "error") ?? diagnostics[0];
    } catch {
      // The executable may fail before producing a JSON report.
    }
    if (operation === "dump" && mode === "preview" && (diagnostic?.code === "OOF1140" || diagnostic?.code === "OOF1122")) {
      return runOof(executable, operation, source, output, metadata, "draft");
    }
    const action = operation === "dump" ? "прочитать форму" : "собрать Form.bin";
    const detail = diagnostic?.message?.slice(0, 400);
    throw new Error(`oof не смог ${action}.${detail ? ` ${detail}` : ""}`, { cause: error });
  }
}

async function dumpForm(executable: string, uri: vscode.Uri, kind: InputKind, output: string,
  mode: "strict" | "preview" = "strict"): Promise<void> {
  if (kind === "bin") {
    await runOof(executable, "dump", uri.fsPath, output, [], mode);
    return;
  }
  const scratch = await mkdtemp(path.join(tmpdir(), "hbk-pretty-form-"));
  try {
    const directory = path.dirname(uri.fsPath);
    const entries = await readdir(directory, { withFileTypes: true });
    const module = entries.find((entry) => entry.isFile() && entry.name.toLowerCase() === "module.bsl");
    const [formBytes, moduleBytes, metadata] = await Promise.all([
      readFile(uri.fsPath), module ? readFile(path.join(directory, module.name)) : Buffer.alloc(0), metadataArgs(uri),
    ]);
    const binary = path.join(scratch, "Form.bin");
    await writeFile(binary, packPrettyDataForm(formBytes, moduleBytes));
    await runOof(executable, "dump", binary, output, metadata, mode);
  } finally {
    await rm(scratch, { recursive: true, force: true });
  }
}

async function exportNamedForm(executable: string, uri: vscode.Uri, kind: InputKind, owner: string): Promise<void> {
  const chosen = await vscode.window.showOpenDialog({
    defaultUri: vscode.Uri.joinPath(uri, ".."),
    canSelectFiles: false, canSelectFolders: true, canSelectMany: false,
    openLabel: "Выбрать папку для пакета формы",
  });
  const parent = chosen?.[0];
  if (!parent || parent.scheme !== "file") return;
  const target = path.join(parent.fsPath, `${owner}.oof`);
  await mkdir(target);
  const output = path.join(target, "Form.xml");
  try {
    await dumpForm(executable, uri, kind, output);
  } catch (error) {
    await rm(target, { recursive: true, force: true });
    throw error;
  }
  await vscode.window.showTextDocument(await vscode.workspace.openTextDocument(output), { preview: false });
}

async function buildNamedForm(uri: vscode.Uri, context: vscode.ExtensionContext): Promise<void> {
  if (!vscode.workspace.isTrusted) throw new Error("Для сборки Form.bin нужна доверенная рабочая область.");
  const module = vscode.Uri.joinPath(uri, "..", path.parse(uri.fsPath).name, "Module.bsl");
  if (vscode.workspace.textDocuments.some((document) => document.isDirty &&
      [uri.toString(), module.toString()].includes(document.uri.toString()))) {
    throw new Error("Сохраните XML и модуль формы перед сборкой.");
  }
  const output = await vscode.window.showSaveDialog({
    defaultUri: vscode.Uri.joinPath(uri, "..", "Form.bin"), filters: { "Форма 1С": ["bin"] },
  });
  if (!output || output.scheme !== "file") return;
  const executable = await resolveOof(context);
  if (!executable) return;
  const scratch = await mkdtemp(path.join(tmpdir(), "hbk-build-form-"));
  try {
    if (isIncompleteOrdinaryForm(parseXmlTree(await readFile(uri.fsPath, "utf8")))) {
      throw new Error("Для сборки Form.bin нужен полный XML формы.");
    }
    const built = path.join(scratch, "Form.bin");
    await runOof(executable, "build", uri.fsPath, built, await metadataArgs(uri));
    await copyFile(built, output.fsPath, constants.COPYFILE_EXCL);
    void vscode.window.showInformationMessage(`Form.bin собран: ${output.fsPath}`);
  } finally {
    await rm(scratch, { recursive: true, force: true });
  }
}

function showFormError(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

export async function openOrdinaryFormPreview(uri: vscode.Uri, context: vscode.ExtensionContext): Promise<void> {
  const name = path.basename(uri.fsPath).toLowerCase();
  const kind: InputKind = name === "form.bin" ? "bin" : name === "form.prettydata" ? "pretty" : "xml";
  try {
    if (uri.scheme !== "file") throw new Error("Откройте форму в папке файловой системы.");
    if (kind !== "xml" && !vscode.workspace.isTrusted) {
      throw new Error("Для запуска oof откройте форму в доверенной рабочей области VS Code.");
    }
    const executable = kind === "xml" ? undefined : await resolveOof(context);
    if (kind !== "xml" && !executable) return;
    const pictures = vscode.Uri.joinPath(context.extensionUri, "media", "ordinary-form").fsPath;
    const actions = { nonce: randomBytes(18).toString("base64"), source: kind };
    const { html, xml } = await vscode.window.withProgress({
      location: vscode.ProgressLocation.Window, title: "Загрузка обычной формы 1С",
    }, async () => {
      if (!executable) return renderFile(uri.fsPath, pictures, actions);
      const scratch = await mkdtemp(path.join(tmpdir(), "hbk-ordinary-form-"));
      try {
        const output = path.join(scratch, "Form.xml");
        await dumpForm(executable, uri, kind, output, "preview");
        return await renderFile(output, pictures, actions);
      } finally {
        await rm(scratch, { recursive: true, force: true });
      }
    });
    const directory = path.dirname(uri.fsPath);
    const owner = path.basename(path.basename(directory) === "Ext" ? path.dirname(directory) : directory);
    const panel = vscode.window.createWebviewPanel(
      "onecHbkBsl.ordinaryFormPreview", `Форма 1С: ${owner}`, vscode.ViewColumn.Active,
      { enableScripts: true, localResourceRoots: [] },
    );
    const xmlUri = kind === "pretty" ? vscode.Uri.from({
      scheme: xmlScheme, path: `/${randomBytes(12).toString("hex")}/${owner}.xml`,
    }) : undefined;
    if (xmlUri) snapshots.set(xmlUri.toString(), xml);
    panel.webview.html = html;
    let running = false;
    const messages = panel.webview.onDidReceiveMessage(async (message: unknown) => {
      if (running) return;
      running = true;
      try {
        if (message === "xml" && xmlUri) {
          const document = await vscode.workspace.openTextDocument(xmlUri);
          const existing = vscode.window.visibleTextEditors.find((editor) => editor.document === document);
          await vscode.window.showTextDocument(document, {
            viewColumn: existing?.viewColumn ?? vscode.ViewColumn.Beside, preview: false,
          });
        } else if ((message === "raw" && kind === "pretty") || (message === "edit" && kind === "xml")) {
          await vscode.window.showTextDocument(await vscode.workspace.openTextDocument(uri), { preview: false });
        } else if (message === "edit" && executable) {
          await exportNamedForm(executable, uri, kind, owner);
        } else if (message === "build" && kind === "xml") {
          await buildNamedForm(uri, context);
        }
      } catch (error) {
        await vscode.window.showErrorMessage(showFormError(error));
      } finally {
        running = false;
      }
    });
    panel.onDidDispose(() => {
      messages.dispose();
      if (xmlUri) snapshots.delete(xmlUri.toString());
    });
  } catch (error) {
    const open = "Открыть PrettyData";
    const choice = await vscode.window.showErrorMessage(showFormError(error), ...(kind === "pretty" ? [open] : []));
    if (choice === open) await vscode.window.showTextDocument(await vscode.workspace.openTextDocument(uri));
  }
}
