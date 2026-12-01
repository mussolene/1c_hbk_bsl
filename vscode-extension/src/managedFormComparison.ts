import { execFile } from "node:child_process";
import { existsSync, realpathSync } from "node:fs";
import { lstat, mkdir, open, readFile, rename, unlink } from "node:fs/promises";
import * as path from "node:path";
import { StringDecoder } from "node:string_decoder";
import { promisify } from "node:util";
import * as vscode from "vscode";
import { comparisonKind, externalMetadataFiles, isDataCompositionSchema, planManagedForm, planMetadataXml, type FormMergeMode, type FormMergePlan } from "./managedFormMerge";

const run = promisify(execFile);
const driverName = "onec-hbk-xml";
export const compositionTemplates = "**/Templates/*/Ext/Template.xml";
const mergeModes: Record<FormMergeMode, string> = {
  "merge-main": "Объединить с приоритетом основной",
  "merge-incoming": "Объединить с приоритетом входящей",
  "take-main": "Оставить основную целиком",
  "take-incoming": "Взять входящую целиком",
};

async function git(cwd: string, ...args: string[]): Promise<string> {
  const { stdout } = await run("git", ["--literal-pathspecs", ...args], {
    cwd, encoding: "utf8", maxBuffer: 16 * 1024 * 1024,
  });
  return stdout;
}

async function compositionTemplate(file: string): Promise<boolean> {
  const handle = await open(file, "r");
  try {
    const header = Buffer.alloc(4096);
    const { bytesRead } = await handle.read(header, 0, header.length, 0);
    const matches = isDataCompositionSchema(new StringDecoder("utf8").write(header.subarray(0, bytesRead)));
    if (matches !== undefined || bytesRead < header.length) return matches ?? false;
    return isDataCompositionSchema(await handle.readFile("utf8")) ?? false;
  } finally {
    await handle.close();
  }
}

export async function protectMetadataMerges(
  roots: readonly vscode.Uri[], driverPath: string, logError: (message: string) => void,
): Promise<void> {
  if (!roots.length) return;
  if (!existsSync(driverPath)) {
    logError("В составе HBK отсутствует драйвер слияния XML для Git.");
    return;
  }
  const repositories = new Map<string, { top: string; blocks: Map<string, string[]> }>();
  const escapeGlob = (name: string): string => name.split(path.sep).join("/").replace(/[\\*?[\]]/g, "\\$&");
  for (const root of roots.filter(({ scheme }) => scheme === "file")) {
    try {
      const [top, attributes] = (await git(root.fsPath, "rev-parse", "--path-format=absolute", "--show-toplevel",
        "--git-path", "info/attributes")).trimEnd().split(/\r?\n/);
      if (!top || !attributes || !path.isAbsolute(attributes)) continue;
      const relative = path.relative(realpathSync(top), realpathSync(root.fsPath));
      if (path.isAbsolute(relative) || relative === ".." || relative.startsWith(".." + path.sep)) continue;
      const current = repositories.get(attributes) ?? { top, blocks: new Map<string, string[]>() };
      const prefix = relative ? `/${escapeGlob(relative)}` : "";
      const patterns = [relative ? `${prefix}/**/Ext/Form.xml` : "**/Ext/Form.xml",
        `${prefix}/Configuration.xml`, `${prefix}/Subsystems/*.xml`, `${prefix}/Subsystems/**/Subsystems/*.xml`,
        `${prefix}/Roles/*/Ext/Rights.xml`, ...Object.keys(externalMetadataFiles).map((file) =>
          file === "Content.xml" ? `${prefix}/ExchangePlans/*/Ext/${file}`
            : file === "Schedule.xml" ? `${prefix}/ScheduledJobs/*/Ext/${file}`
            : `${prefix}/**/Ext/${file}`)];
      const templates = await vscode.workspace.findFiles(new vscode.RelativePattern(root, compositionTemplates), null);
      for (let index = 0; index < templates.length; index += 24) {
        const batch = await Promise.all(templates.slice(index, index + 24).map(async (uri) => {
          const matches = await compositionTemplate(uri.fsPath).catch((error: NodeJS.ErrnoException) => {
            if (error.code === "ENOENT") return false;
            throw error;
          });
          return matches ? path.join(relative, path.relative(root.fsPath, uri.fsPath)) : null;
        }));
        patterns.push(...batch.filter((file): file is string => !!file).map((file) => `/${escapeGlob(file)}`));
      }
      current.blocks.set(`# 1C HBK BSL merge driver ${JSON.stringify(prefix)}`, patterns.sort().map((pattern) =>
        `${JSON.stringify(pattern)} merge=${driverName}`));
      repositories.set(attributes, current);
    } catch (error) {
      if ((error as { code?: unknown }).code !== 128) logError(String(error));
    }
  }
  const quote = (arg: string): string => "'" + arg.split(path.sep).join("/").replace(/'/g, "'\\''").replace(/%/g, "%%") + "'";
  const command = `ELECTRON_RUN_AS_NODE=1 ${quote(process.execPath)} ${quote(driverPath)} %O %A %B %P`;
  for (const [attributes, { top, blocks }] of repositories) {
    const lock = attributes + ".lock";
    try {
      await mkdir(path.dirname(attributes), { recursive: true });
      const handle = await open(lock, "wx");
      let replaced = false;
      try {
        try {
          const existing = await lstat(attributes).catch((error: NodeJS.ErrnoException) => {
            if (error.code === "ENOENT") return undefined;
            throw error;
          });
          if (existing && !existing.isFile()) throw new Error("info/attributes должен быть обычным файлом.");
          const original = existing ? await readFile(attributes, "utf8") : "";
          const newline = original.includes("\r\n") ? "\r\n" : "\n";
          let current = original;
          for (const [marker, rules] of blocks) {
            const begin = marker + newline;
            const end = marker + " end";
            const block = [marker, ...rules, end, ""].join(newline);
            const position = current.indexOf(newline + begin);
            const start = current.startsWith(begin) ? 0 : position < 0 ? -1 : position + newline.length;
            if (start < 0) {
              current += (current && !current.endsWith("\n") ? newline : "") + block;
              continue;
            }
            const finish = current.indexOf(newline + end, start + begin.length - newline.length);
            if (finish < 0) throw new Error("Блок настроек Git для HBK повреждён.");
            const after = finish + newline.length + end.length;
            current = current.slice(0, start) + block + current.slice(after).replace(/^\r?\n/, "");
          }
          for (const [key, value] of [[`merge.${driverName}.driver`, command], [`merge.${driverName}.recursive`, "binary"]]) {
            const configured = await git(top, "config", "--local", "--get-all", key).catch((error: { code?: unknown }) => {
              if (error.code === 1) return "";
              throw error;
            });
            if (configured !== value + "\n") await git(top, "config", "--local", "--replace-all", key, value);
          }
          if (current === original) continue;
          if (existing) await handle.chmod(existing.mode & 0o777);
          await handle.writeFile(current, "utf8");
        } finally {
          await handle.close();
        }
        await rename(lock, attributes);
        replaced = true;
      } finally {
        if (!replaced) await unlink(lock);
      }
    } catch (error) {
      logError(`Не удалось настроить защиту XML метаданных в ${attributes}: ${String(error)}`);
    }
  }
}

interface FormVersions {
  left: string | null;
  right: string | null;
  base?: string | null;
  working: string | null;
}

async function workingCopy(uri: vscode.Uri): Promise<string | null> {
  const open = vscode.workspace.textDocuments.find((item) => item.uri.toString() === uri.toString());
  if (open) return open.getText();
  return readWorkingFile(uri);
}

async function readWorkingFile(uri: vscode.Uri): Promise<string | null> {
  try {
    const bytes = await vscode.workspace.fs.readFile(uri);
    return Buffer.from(bytes).toString("utf8").replace(/^\uFEFF/, "");
  } catch (error) {
    if (error instanceof vscode.FileSystemError && error.code === "FileNotFound") return null;
    throw error;
  }
}

async function versions(uri: vscode.Uri): Promise<FormVersions> {
  let directory = path.dirname(uri.fsPath);
  while (!existsSync(directory) && directory !== path.dirname(directory)) {
    directory = path.dirname(directory);
  }
  const root = (await git(directory, "rev-parse", "--show-toplevel")).replace(/\r?\n$/, "");
  const canonical = path.join(realpathSync(directory), path.relative(directory, uri.fsPath));
  const relative = path.relative(root, canonical).split(path.sep).join("/");
  const conflicts = await git(root, "ls-files", "--unmerged", "-z", "--", relative);
  const stages = new Map<string, string>();
  for (const row of conflicts.split("\0")) {
    const stage = /^[0-7]+ ([a-f0-9]+) ([123])\t/.exec(row);
    if (stage) stages.set(stage[2], stage[1]);
  }
  const readBlob = (id?: string): Promise<string | null> =>
    id ? git(root, "cat-file", "blob", id) : Promise.resolve(null);
  if (stages.size) {
    const [base, left, right, working] = await Promise.all([
      readBlob(stages.get("1")), readBlob(stages.get("2")), readBlob(stages.get("3")), workingCopy(uri),
    ]);
    return { base, left, right, working };
  }

  const head = await git(root, "rev-parse", "--verify", "--quiet", "HEAD").catch((error: unknown) => {
    if ((error as { code?: unknown }).code === 1) return "";
    throw error;
  });
  const entry = head ? await git(root, "ls-tree", "-z", "HEAD", "--", relative) : "";
  const blob = /^[0-7]+ blob ([a-f0-9]+)\t/.exec(entry)?.[1];
  const [left, right] = await Promise.all([readBlob(blob), workingCopy(uri)]);
  return { left, right, working: right };
}

export async function openMetadataComparison(
  context: vscode.ExtensionContext,
  uri: vscode.Uri | undefined,
  logError: (message: string) => void,
): Promise<void> {
  const kind = uri?.scheme === "file" ? comparisonKind(uri.fsPath) : undefined;
  if (!uri || !kind) {
    void vscode.window.showInformationMessage("Выберите поддерживаемый XML из иерархической выгрузки 1С.");
    return;
  }
  if (!vscode.workspace.isTrusted) {
    void vscode.window.showInformationMessage("Для чтения версий Git требуется доверенная рабочая область.");
    return;
  }
  const filename = path.basename(uri.fsPath);
  const isForm = kind === "Form";
  try {
    const files = await versions(uri);
    const conflict = files.base !== undefined;
    const base = conflict ? files.base! : files.left;
    if (kind === "DataCompositionSchema" && ![base, files.left, files.right].some((xml) => xml && isDataCompositionSchema(xml))) {
      void vscode.window.showInformationMessage("Выбранный макет не содержит схему компоновки данных.");
      return;
    }
    let mode: FormMergeMode = "merge-main";
    const calculate = (mode: FormMergeMode): FormMergePlan => {
      try {
        return isForm ? planManagedForm(base, files.left, files.right, mode)
          : planMetadataXml(kind, base, files.left, files.right, mode);
      } catch (error) {
        logError(String(error));
        return { xml: null, changes: [], problems: ["Не удалось разобрать структуру одной из версий XML."] };
      }
    };
    let plan = calculate(mode);
    const open = vscode.workspace.textDocuments.find((document) => document.uri.toString() === uri.toString());
    let applyAllowed = conflict && files.working !== null && !open?.isDirty;
    let applying = false;
    const assets = vscode.Uri.joinPath(context.extensionUri, "media", "form-compare");
    const owner = path.basename(path.dirname(uri.fsPath)) === "Ext"
      ? path.basename(path.dirname(path.dirname(uri.fsPath))) : filename;
    const title = isForm ? "Форма 1С" : kind === "Rights" ? "Права роли"
      : kind === "CommandInterface" ? "Командный интерфейс"
      : kind === "DataCompositionSchema" ? "Схема компоновки данных" : "Метаданные 1С";
    const panel = vscode.window.createWebviewPanel(
      "onecHbkBsl.managedFormComparison", `${title} · ${owner}`, vscode.ViewColumn.Active,
      { enableScripts: true, localResourceRoots: [assets] },
    );
    const asset = (...segments: string[]): string =>
      panel.webview.asWebviewUri(vscode.Uri.joinPath(assets, ...segments)).toString();
    const source = panel.webview.cspSource;
    const panelState = () => {
      const wholeSide = mode === "take-main" ? "left" : mode === "take-incoming" ? "right" : null;
      const blocked = !!plan.problems.length || (!wholeSide &&
        plan.changes.some(({ origin, resolution }) => origin === "conflict" && !resolution));
      return {
        conflict, applyAllowed, hasResult: plan.xml !== null, blocked, wholeSide, mode,
        changes: plan.changes, problems: plan.problems,
      };
    };
    const data = Buffer.from(JSON.stringify({ ...panelState(), mergeModes, isForm, kind, filename })).toString("base64");
    panel.webview.onDidReceiveMessage(async (message: unknown) => {
      if (!message || typeof message !== "object" || !("type" in message) || applying) return;
      const notify = (text: string): Thenable<boolean> => panel.webview.postMessage({ type: "notice", text });
      if (message.type === "ready") {
        void panel.webview.postMessage({ type: "plan", state: panelState() });
        return;
      }
      if (conflict && message.type === "open-merge-editor") {
        try {
          await vscode.commands.executeCommand("git.openMergeEditor", uri);
        } catch (error) {
          logError(String(error));
          void notify("Не удалось открыть стандартный редактор слияния VS Code.");
        }
        return;
      }
      if (conflict && message.type === "change-mode" && "mode" in message && typeof message.mode === "string" &&
          Object.hasOwn(mergeModes, message.mode)) {
        const nextMode = message.mode as FormMergeMode;
        if (nextMode !== mode) {
          plan = calculate(nextMode);
          mode = nextMode;
        }
        void panel.webview.postMessage({ type: "plan", state: panelState() });
        return;
      }
      if (message.type !== "apply" || !("mode" in message) || message.mode !== mode ||
          !applyAllowed || plan.xml === null || panelState().blocked) return;
      applying = true;
      try {
        if (JSON.stringify(await versions(uri)) !== JSON.stringify(files)) {
          void notify("Файл или индекс Git изменился. Откройте сравнение заново.");
          return;
        }
        const document = await vscode.workspace.openTextDocument(uri);
        const disk = await readWorkingFile(uri);
        const current = document.getText();
        if (document.isDirty || current !== files.working || disk !== files.working) {
          void notify("Рабочий файл изменился. Откройте сравнение заново.");
          return;
        }
        const edit = new vscode.WorkspaceEdit();
        const range = new vscode.Range(document.positionAt(0), document.positionAt(current.length));
        edit.replace(uri, range, plan.xml.replace(/^\uFEFF/, ""));
        if (!(await vscode.workspace.applyEdit(edit))) {
          void notify("VS Code не смог применить результат.");
          return;
        }
        applyAllowed = false;
        const saved = await document.save();
        void panel.webview.postMessage({ type: "plan", state: panelState() });
        void notify(saved ? `Результат записан в ${filename}. Проверьте его и отметьте конфликт разрешённым в Git.`
          : `Результат внесён в буфер ${filename}. Сохраните открытый файл.`);
      } catch (error) {
        logError(String(error));
        void notify(`Не удалось применить результат к ${filename}.`);
      } finally {
        applying = false;
      }
    });
    panel.webview.html = `<!doctype html>
<html lang="ru">
<head>
  <meta charset="utf-8">
  <meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src ${source}; style-src ${source}">
  <meta name="form-versions" content="${data}">
  <link rel="stylesheet" href="${asset("comparison.css")}">
</head>
<body>
  <main id="comparison" aria-label="${isForm ? "Сравнение управляемой формы" : "Сравнение XML метаданных"}"></main>
  <script src="${asset("comparison.js")}"></script>
</body>
</html>`;
  } catch (error) {
    logError(String(error));
    void vscode.window.showErrorMessage(`Не удалось прочитать версии ${filename}. Проверьте XML и репозиторий Git.`);
  }
}
