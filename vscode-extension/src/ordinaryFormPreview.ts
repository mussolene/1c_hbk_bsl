import { execFile } from "node:child_process";
import { mkdtemp, readFile, readdir, realpath, rm, stat } from "node:fs/promises";
import { tmpdir } from "node:os";
import * as path from "node:path";
import { promisify } from "node:util";
import * as vscode from "vscode";
import { findExecutableOnPath } from "./binaryResolution";
import { downloadOof, oofRelease, oofVersion, usableOof } from "./oofRuntime";
import { renderOrdinaryForm } from "./ordinaryFormPreviewModel";

const run = promisify(execFile);
const pictureTypes = new Map([
  [".png", "image/png"], [".jpeg", "image/jpeg"], [".jpg", "image/jpeg"],
  [".gif", "image/gif"], [".webp", "image/webp"], [".bmp", "image/bmp"],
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
      `Для просмотра двоичной обычной формы нужен oof ${oofVersion} (${size} МиБ).`, download,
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

async function renderFile(xmlPath: string, bundledPictures: string): Promise<string> {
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
  return renderOrdinaryForm(await readFile(xmlPath, "utf8"),
    (resource) => readPicture(root, resource),
    async (name) => {
      standardFiles ??= readdir(bundledPictures, { withFileTypes: true })
        .then((entries) => new Map(entries.filter((entry) => entry.isFile() && /\.(png|svg)$/.test(entry.name))
          .map(({ name: file }) => [path.parse(file).name, file])));
      const file = (await standardFiles).get(name);
      return file ? readPicture(bundledPictures, file, true) : undefined;
    });
}

async function convert(executable: string, source: string, bundledPictures: string): Promise<string> {
  const scratch = await mkdtemp(path.join(tmpdir(), "hbk-ordinary-form-"));
  try {
    const output = path.join(scratch, "Form.xml");
    try {
      await run(executable, ["dump", source, output, "--json"], {
        cwd: scratch, timeout: 15000, maxBuffer: 1024 * 1024, windowsHide: true,
      });
    } catch (error) {
      const failure = error as NodeJS.ErrnoException & { stdout?: string; killed?: boolean };
      if (failure.code === "ENOENT") {
        throw new Error("Не найден oof. Укажите полный путь к нему в onecHbkBsl.ordinaryFormsOofPath.", { cause: error });
      }
      if (failure.killed) throw new Error("oof не успел прочитать форму за 15 секунд.", { cause: error });
      let detail = "";
      try {
        const result = JSON.parse(failure.stdout ?? "") as { diagnostics?: { message?: string }[] };
        detail = result.diagnostics?.[0]?.message?.slice(0, 400) ?? "";
      } catch {
        // The executable may fail before producing a JSON report.
      }
      throw new Error(`oof не смог прочитать форму.${detail ? ` ${detail}` : ""}`, { cause: error });
    }
    return await renderFile(output, bundledPictures);
  } finally {
    await rm(scratch, { recursive: true, force: true });
  }
}

export async function openOrdinaryFormPreview(uri: vscode.Uri, context: vscode.ExtensionContext): Promise<void> {
  const binary = path.basename(uri.fsPath).toLowerCase() === "form.bin";
  try {
    if (uri.scheme !== "file") throw new Error("Откройте форму в папке файловой системы.");
    if (binary && !vscode.workspace.isTrusted) {
      throw new Error("Для запуска oof откройте форму в доверенной рабочей области VS Code.");
    }
    const executable = binary ? await resolveOof(context) : undefined;
    if (binary && !executable) return;
    const pictures = vscode.Uri.joinPath(context.extensionUri, "media", "ordinary-form").fsPath;
    const html = await vscode.window.withProgress({
      location: vscode.ProgressLocation.Window, title: "Загрузка обычной формы 1С",
    }, () => executable ? convert(executable, uri.fsPath, pictures) : renderFile(uri.fsPath, pictures));
    const owner = path.basename(path.dirname(path.dirname(uri.fsPath)));
    const panel = vscode.window.createWebviewPanel(
      "onecHbkBsl.ordinaryFormPreview", `Форма 1С: ${owner}`, vscode.ViewColumn.Active,
      { localResourceRoots: [] },
    );
    panel.webview.html = html;
  } catch (error) {
    await vscode.window.showErrorMessage(error instanceof Error ? error.message : String(error));
  }
}
