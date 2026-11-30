import { execFile } from "node:child_process";
import { existsSync, realpathSync } from "node:fs";
import { lstat, mkdir, open, readFile, rename, unlink } from "node:fs/promises";
import * as path from "node:path";
import { promisify } from "node:util";
import * as vscode from "vscode";
import { planManagedForm, type FormMergeMode } from "./managedFormMerge";

const run = promisify(execFile);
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

export async function protectManagedFormMerges(
  roots: readonly vscode.Uri[], logError: (message: string) => void,
): Promise<void> {
  const repositories = new Map<string, Set<string>>();
  for (const root of new Set(roots.filter(({ scheme }) => scheme === "file").map(({ fsPath }) => fsPath))) {
    try {
      const [top, attributes] = (await git(root, "rev-parse", "--path-format=absolute", "--show-toplevel",
        "--git-path", "info/attributes")).trimEnd().split(/\r?\n/);
      if (!top || !attributes || !path.isAbsolute(attributes)) continue;
      const relative = path.relative(realpathSync(top), realpathSync(root));
      if (path.isAbsolute(relative) || relative === ".." || relative.startsWith(".." + path.sep)) continue;
      const escaped = relative.split(path.sep).join("/").replace(/[\\*?[\]]/g, "\\$&");
      const pattern = escaped ? `/${escaped}/**/Ext/Form.xml` : "**/Ext/Form.xml";
      const rules = repositories.get(attributes) ?? new Set<string>();
      rules.add(`${JSON.stringify(pattern)} -merge`);
      repositories.set(attributes, rules);
    } catch (error) {
      if ((error as { code?: unknown }).code !== 128) logError(String(error));
    }
  }
  for (const [attributes, rules] of repositories) {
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
          const bytes = existing ? await readFile(attributes) : Buffer.alloc(0);
          const current = bytes.toString("utf8");
          const lines = new Set(current.split(/\r?\n/));
          const missing = [...rules].filter((rule) => !lines.has(rule));
          if (!missing.length) continue;
          const newline = current.includes("\r\n") ? "\r\n" : "\n";
          const separator = current && !current.endsWith("\n") ? newline : "";
          if (existing) await handle.chmod(existing.mode & 0o777);
          await handle.writeFile(Buffer.concat([bytes, Buffer.from(separator +
            ["# 1C HBK BSL managed form merging", ...missing, ""].join(newline))]));
        } finally {
          await handle.close();
        }
        await rename(lock, attributes);
        replaced = true;
      } finally {
        if (!replaced) await unlink(lock);
      }
    } catch (error) {
      logError(`Не удалось настроить защиту Form.xml в ${attributes}: ${String(error)}`);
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

export async function openManagedFormComparison(
  context: vscode.ExtensionContext,
  uri: vscode.Uri | undefined,
  logError: (message: string) => void,
): Promise<void> {
  if (uri?.scheme !== "file" || path.basename(uri.fsPath) !== "Form.xml") {
    void vscode.window.showInformationMessage("Выберите файл Form.xml управляемой формы.");
    return;
  }
  if (!vscode.workspace.isTrusted) {
    void vscode.window.showInformationMessage("Для чтения версий Git требуется доверенная рабочая область.");
    return;
  }
  try {
    const files = await versions(uri);
    const conflict = files.base !== undefined;
    const base = conflict ? files.base! : files.left;
    let mode: FormMergeMode = "merge-main";
    let plan = planManagedForm(base, files.left, files.right, mode);
    const open = vscode.workspace.textDocuments.find((document) => document.uri.toString() === uri.toString());
    let applyAllowed = conflict && files.working !== null && !open?.isDirty;
    let applying = false;
    const assets = vscode.Uri.joinPath(context.extensionUri, "media", "form-compare");
    const owner = path.basename(path.dirname(path.dirname(uri.fsPath)));
    const panel = vscode.window.createWebviewPanel(
      "onecHbkBsl.managedFormComparison", `Форма 1С · ${owner}`, vscode.ViewColumn.Active,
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
    const data = Buffer.from(JSON.stringify({ ...panelState(), mergeModes })).toString("base64");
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
          plan = planManagedForm(base, files.left, files.right, nextMode);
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
        void notify(saved ? "Результат записан в Form.xml. Проверьте его и отметьте конфликт разрешённым в Git."
          : "Результат внесён в буфер Form.xml. Сохраните открытый файл.");
      } catch (error) {
        logError(String(error));
        void notify("Не удалось применить результат к Form.xml.");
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
  <main id="comparison" aria-label="Сравнение управляемой формы"></main>
  <script src="${asset("comparison.js")}"></script>
</body>
</html>`;
  } catch (error) {
    logError(String(error));
    void vscode.window.showErrorMessage("Не удалось прочитать версии формы. Проверьте, что Form.xml находится в репозитории Git.");
  }
}
