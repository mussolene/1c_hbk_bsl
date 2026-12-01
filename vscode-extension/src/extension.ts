/**
 * 1C HBK BSL — VS Code extension (LSP host).
 *
 * Launch strategy (in order):
 *   1. Path explicitly set in onecHbkBsl.serverPath (if not a bare placeholder)
 *   2. Binary bundled in extension's bin/ directory
 *   3. Installed onec-hbk-bsl found on system PATH
 *   4. Previously downloaded binary in global storage
 *   5. Prompt to download from GitHub Releases (first activation only)
 *
 * Bundled/downloaded runtime does not require Python; PATH-based installs are user-managed.
 */

import * as fs from "fs";
import * as https from "https";
import * as os from "os";
import * as path from "path";
import * as vscode from "vscode";
import {
  Executable,
  LanguageClient,
  LanguageClientOptions,
  DocumentSymbolRequest,
  FoldingRangeRequest,
  RevealOutputChannelOn,
  ServerOptions,
  State,
  TransportKind,
} from "vscode-languageclient/node";
import {
  CONFIG_SECTION,
  LANGUAGE_CLIENT_ID,
  displayName,
  msgPrefix,
  outputChannelName,
} from "./brand";
import {
  SERVER_COMMAND,
  SERVER_PATH_PLACEHOLDERS,
  findExecutableOnPath,
  isExecutable,
} from "./binaryResolution";
import { registerConfigurationTree } from "./configurationTreeView";
import { parseBslFoldingRanges, parseBslStructure, type BslStructureItem } from "./bslStructure";
import {
  COMMAND_IDS,
  buildLocalLaunch,
  buildServerEnvironment,
  dockerExecEnvArgs,
} from "./extensionContract";

/** Shared log channel (also passed to LanguageClient for stderr/LSP trace). */
let logChannel: vscode.LogOutputChannel | undefined;

let extensionContext: vscode.ExtensionContext | undefined;

// ---------------------------------------------------------------------------
// Constants
// ---------------------------------------------------------------------------

const BINARY_NAME = SERVER_COMMAND;

/**
 * Release tag on GitHub (`v` + extension version from package.json next to this build).
 * Keeps fallback download aligned with the published VSIX version.
 */
function readExtensionReleaseTag(extensionPath: string): string {
  try {
    const pkgPath = path.join(extensionPath, "package.json");
    const raw = fs.readFileSync(pkgPath, "utf8");
    const pkg = JSON.parse(raw) as { version?: string };
    if (pkg.version && /^\d+\.\d+/.test(pkg.version)) {
      return `v${pkg.version}`;
    }
  } catch {
    // ignore
  }
  return "v0.0.0";
}

/**
 * Map from Node platform+arch → asset filename in GitHub Releases.
 * Windows ARM64 uses the x64 binary: Windows 10/11 on ARM runs x64 .exe via emulation.
 */
const PLATFORM_ASSETS: Record<string, string> = {
  "darwin-arm64": "onec-hbk-bsl-darwin-arm64",
  "darwin-x64": "onec-hbk-bsl-darwin-x64",
  "linux-x64": "onec-hbk-bsl-linux-x64",
  "win32-x64": "onec-hbk-bsl-win32-x64.exe",
  "win32-arm64": "onec-hbk-bsl-win32-x64.exe",
};

// ---------------------------------------------------------------------------
// Module-level state
// ---------------------------------------------------------------------------

let client: LanguageClient | undefined;

class BslLanguageClient extends LanguageClient {
  override registerFeature(feature: Parameters<LanguageClient["registerFeature"]>[0]): void {
    // Структура и сворачивание принадлежат локальным провайдерам редактора.
    // Повторная регистрация через LSP создает второй источник в навигации.
    if (
      "registrationType" in feature &&
      (feature.registrationType.method === DocumentSymbolRequest.method ||
        feature.registrationType.method === FoldingRangeRequest.method)
    ) {
      return;
    }
    super.registerFeature(feature);
  }
}
let statusBarItem: vscode.StatusBarItem | undefined;

/** Set after a successful `resolveBinaryPath` — used by commands when falling back to CLI (no PATH). */
let resolvedBinaryPath: string | undefined;

interface BslStatus {
  index_mode?: "off" | "symbols" | "full";
  index_state?: "disabled" | "not_built" | "indexing" | "ready" | "unavailable";
  config_path?: string | null;
  config_overrides?: Record<string, string>;
  ready: boolean;
  indexing?: boolean;
  reindex_running?: boolean;
  reindex_pending?: boolean;
  symbol_count: number;
  file_count: number;
  call_count?: number;
  meta_object_count?: number;
  index_revision?: number;
  metadata_revision?: number;
  config_revision?: number;
  index_size_bytes?: number;
  db_size_bytes?: number;
  wal_size_bytes?: number;
  shm_size_bytes?: number;
  max_size_bytes?: number;
  over_size_limit?: boolean;
  last_commit?: string | null;
  indexed_at?: number | null;
  workspace_root?: string | null;
  db_path?: string;
}

function formatBytes(bytes: number | undefined): string {
  if (bytes === undefined || Number.isNaN(bytes)) {
    return "unknown size";
  }
  if (bytes < 1024) {
    return `${bytes} B`;
  }
  const units = ["KB", "MB", "GB", "TB"];
  let value = bytes / 1024;
  let unit = units[0];
  for (let i = 1; i < units.length && value >= 1024; i += 1) {
    value /= 1024;
    unit = units[i];
  }
  return `${value.toFixed(value >= 10 ? 0 : 1)} ${unit}`;
}

function formatStatusSummary(status: BslStatus): string {
  const state = status.index_state
    ? { disabled: "disabled", not_built: "not built", indexing: "indexing", ready: "ready", unavailable: "unavailable" }[status.index_state]
    : status.indexing ? "indexing" : status.ready ? "ready" : "not built";
  const parts = [
    `${status.index_mode ?? "full"} · ${state} · ${status.symbol_count} symbols in ${status.file_count} files`,
  ];
  if (typeof status.index_size_bytes === "number") {
    parts.push(`${formatBytes(status.index_size_bytes)} on disk`);
  }
  if (status.max_size_bytes !== undefined) {
    parts.push(status.max_size_bytes === 0
      ? "no size limit"
      : `${status.over_size_limit ? "over " : ""}${formatBytes(status.max_size_bytes)} limit`);
  }
  return parts.join(" · ");
}

// ---------------------------------------------------------------------------
// Activation
// ---------------------------------------------------------------------------

export function activate(context: vscode.ExtensionContext): void {
  extensionContext = context;
  const channel = vscode.window.createOutputChannel(outputChannelName(context), { log: true });
  logChannel = channel;
  context.subscriptions.push(channel);
  logLine("Extension activating…");

  registerBslStructureProviders(context);
  registerConfigurationTree(context, (message) => channel.warn(message));

  let serverStart: Promise<void> | undefined;
  const ensureServer = (): Promise<void> => serverStart ??= startLanguageServer(context, channel).catch((error) => {
    logLine(`Language server setup failed: ${String(error)}`);
    statusBarItem?.hide();
  });
  const isBslDocument = (document: vscode.TextDocument): boolean =>
    document.languageId === "bsl" || vscode.languages.match(VSCODE_BSL_DOCUMENT_SELECTOR, document) > 0;
  context.subscriptions.push(
    vscode.workspace.onDidOpenTextDocument((document) => {
      if (isBslDocument(document)) {
        void ensureServer();
      }
    }),
    vscode.commands.registerCommand(COMMAND_IDS[0], async () => {
      await ensureServer();
      await reindexWorkspace();
    }),
    vscode.commands.registerCommand(COMMAND_IDS[1], async () => {
      await ensureServer();
      await reindexCurrentFile();
    }),
    vscode.commands.registerCommand(COMMAND_IDS[2], async () => {
      await ensureServer();
      await showStatus();
    }),
    vscode.commands.registerCommand(COMMAND_IDS[3], () => channel.show(true)),
  );
  if (vscode.workspace.textDocuments.some(isBslDocument)) {
    void ensureServer();
  }
}

async function startLanguageServer(
  context: vscode.ExtensionContext,
  channel: vscode.LogOutputChannel,
): Promise<void> {
  const brand = displayName(context);
  // Status bar
  statusBarItem = vscode.window.createStatusBarItem(vscode.StatusBarAlignment.Right, 100);
  statusBarItem.command = COMMAND_IDS[2];
  statusBarItem.text = "$(loading~spin) BSL";
  statusBarItem.tooltip = `${brand} — click to show index status`;
  statusBarItem.show();
  context.subscriptions.push(statusBarItem);

  // Resolve binary path (download if needed)
  const binaryPath = await resolveBinaryPath(context);
  if (extensionContext !== context) {
    return;
  }
  if (!binaryPath) {
    statusBarItem.hide();
    const msg =
      `${msgPrefix(context)} could not find or download the server binary. ` +
      `Set ${CONFIG_SECTION}.serverPath manually in settings.`;
    logLine(msg);
    channel.show(true);
    vscode.window.showErrorMessage(msg);
    return;
  }
  resolvedBinaryPath = binaryPath;
  logLine(`binary: ${binaryPath}`);
  logLine(
    `workspaceFolders: ${vscode.workspace.workspaceFolders?.map((f) => f.uri.fsPath).join(", ") ?? "(none)"}`,
  );

  const config = vscode.workspace.getConfiguration(CONFIG_SECTION);
  const serverOptions = buildServerOptions(binaryPath, config);
  const clientOptions = buildClientOptions(channel, context);

  client = new BslLanguageClient(LANGUAGE_CLIENT_ID, brand, serverOptions, clientOptions);
  context.subscriptions.push(client.onDidChangeState(({ newState }) => {
    if (extensionContext !== context || !statusBarItem) { return; }
    if (newState === State.Running) {
      statusBarItem.show();
      void updateStatusBar();
    } else {
      statusBarItem.text = newState === State.Starting ? "$(loading~spin) BSL" : "$(warning) BSL";
      statusBarItem.tooltip = newState === State.Starting
        ? `${brand}: starting language server`
        : `${brand}: language server stopped`;
    }
  }));

  try {
    logLine("Starting language client…");
    await client.start();
    logLine("Language client started.");
  } catch (err) {
    if (extensionContext !== context) {
      return;
    }
    client = undefined;
    statusBarItem.hide();
    const detail = err instanceof Error ? err.stack ?? err.message : String(err);
    logLine(`client.start() failed:\n${detail}`);
    logChannel?.show(true);
    vscode.window.showErrorMessage(
      `${msgPrefix(context)} server failed to start. See Output → "${brand}". ${err instanceof Error ? err.message : err}`,
      "Open Log",
    ).then((choice) => {
      if (choice === "Open Log") { logChannel?.show(true); }
    });
    return;
  }

  if (extensionContext !== context) {
    return;
  }
  const interval = setInterval(updateStatusBar, 30_000);
  context.subscriptions.push({ dispose: () => clearInterval(interval) });
}

// ---------------------------------------------------------------------------
// Fast editor-local structure providers
// ---------------------------------------------------------------------------

const VSCODE_BSL_DOCUMENT_SELECTOR: vscode.DocumentFilter[] = [
  { scheme: "file", pattern: "**/*.bsl" },
  { scheme: "file", pattern: "**/*.os" },
];

const LSP_BSL_DOCUMENT_SELECTOR: LanguageClientOptions["documentSelector"] = [
  { scheme: "file", pattern: "**/*.bsl" },
  { scheme: "file", pattern: "**/*.os" },
];

function registerBslStructureProviders(context: vscode.ExtensionContext): void {
  context.subscriptions.push(
    vscode.languages.registerDocumentSymbolProvider(VSCODE_BSL_DOCUMENT_SELECTOR, {
      provideDocumentSymbols(document) {
        return provideFastBslDocumentSymbols(document);
      },
    }),
    vscode.languages.registerFoldingRangeProvider(VSCODE_BSL_DOCUMENT_SELECTOR, {
      provideFoldingRanges(document) {
        return provideFastBslFoldingRanges(document);
      },
    }),
  );
}

function provideFastBslDocumentSymbols(document: vscode.TextDocument): vscode.DocumentSymbol[] {
  return parseBslStructure(document.getText()).map(toDocumentSymbol);
}

function provideFastBslFoldingRanges(document: vscode.TextDocument): vscode.FoldingRange[] {
  return parseBslFoldingRanges(document.getText()).map(
    (item) =>
      new vscode.FoldingRange(
        item.startLine,
        item.endLine,
        item.kind === "region" ? vscode.FoldingRangeKind.Region : undefined,
      ),
  );
}

function toDocumentSymbol(item: BslStructureItem): vscode.DocumentSymbol {
  const range = new vscode.Range(
    item.startLine,
    item.startCharacter,
    item.endLine,
    item.endCharacter,
  );
  const selectionEnd = item.selectionStartCharacter + item.name.length;
  const selectionRange = new vscode.Range(
    item.startLine,
    item.selectionStartCharacter,
    item.startLine,
    selectionEnd,
  );
  const symbol = new vscode.DocumentSymbol(
    item.name,
    item.detail,
    toSymbolKind(item.kind),
    range,
    selectionRange,
  );
  symbol.children.push(...item.children.map(toDocumentSymbol));
  return symbol;
}

function toSymbolKind(kind: BslStructureItem["kind"]): vscode.SymbolKind {
  if (kind === "function") {
    return vscode.SymbolKind.Function;
  }
  if (kind === "region") {
    return vscode.SymbolKind.Namespace;
  }
  return vscode.SymbolKind.Method;
}

// ---------------------------------------------------------------------------
// Deactivation
// ---------------------------------------------------------------------------

export async function deactivate(): Promise<void> {
  extensionContext = undefined;
  const activeClient = client;
  client = undefined;
  resolvedBinaryPath = undefined;
  await activeClient?.stop();
}

// ---------------------------------------------------------------------------
// Binary resolution
// ---------------------------------------------------------------------------

/**
 * Resolve path to the onec-hbk-bsl binary using the priority chain:
 *   settings → bundled → PATH → cached download → prompt to download.
 */
async function resolveBinaryPath(ctx: vscode.ExtensionContext): Promise<string | null> {
  const releaseTag = readExtensionReleaseTag(ctx.extensionPath);
  const config = vscode.workspace.getConfiguration(CONFIG_SECTION);

  // 1. Explicit settings override (highest priority)
  const configured = (config.get<string>("serverPath", "") ?? "").trim();
  if (!SERVER_PATH_PLACEHOLDERS.has(configured)) {
    if (fs.existsSync(configured) && isExecutable(configured)) {
      return configured;
    }
    vscode.window.showWarningMessage(
      `${msgPrefix(ctx)} configured serverPath "${configured}" not found, falling back.`
    );
  }

  // 2. Bundled binary alongside the extension. Platform VSIX builds should be
  // self-contained and must not accidentally pick up an older PATH install.
  const bundled = path.join(ctx.extensionPath, "bin", BINARY_NAME);
  if (fs.existsSync(bundled) && isExecutable(bundled)) {
    return bundled;
  }

  // 3. Installed executable on PATH (pipx/uv tool/brew/local install).
  const fromPath = findExecutableOnPath(SERVER_COMMAND);
  if (fromPath) {
    return fromPath;
  }

  // 4. Previously downloaded into global storage
  const downloaded = path.join(ctx.globalStorageUri.fsPath, "bin", BINARY_NAME);
  if (fs.existsSync(downloaded) && isExecutable(downloaded)) {
    return downloaded;
  }

  // 5. Offer to download
  const choice = await vscode.window.showInformationMessage(
    `${msgPrefix(ctx)} server binary not found. Download ${releaseTag} automatically?`,
    "Download",
    "Set Path Manually",
  );

  if (choice === "Download") {
    return downloadBinary(downloaded, releaseTag);
  }

  if (choice === "Set Path Manually") {
    const result = await vscode.window.showOpenDialog({
      canSelectMany: false,
      openLabel: "Select onec-hbk-bsl binary",
      filters: process.platform === "win32" ? { Executable: ["exe"] } : {},
    });
    if (result && result[0]) {
      await config.update("serverPath", result[0].fsPath, vscode.ConfigurationTarget.Global);
      return result[0].fsPath;
    }
  }

  return null;
}

async function downloadBinary(destPath: string, releaseTag: string): Promise<string | null> {
  const ctx = extensionContext;
  if (!ctx) { return null; }
  const platformKey = `${process.platform}-${os.arch()}`;
  const assetName = PLATFORM_ASSETS[platformKey];

  if (!assetName) {
    vscode.window.showErrorMessage(
      `${msgPrefix(ctx)} no pre-built binary for platform "${platformKey}". ` +
      `Install manually and set ${CONFIG_SECTION}.serverPath.`
    );
    return null;
  }

  const repoOwner = "mussolene";
  const repoName = "1c_hbk_bsl";
  const url = `https://github.com/${repoOwner}/${repoName}/releases/download/${releaseTag}/${assetName}`;

  return vscode.window.withProgress(
    {
      location: vscode.ProgressLocation.Notification,
      title: `${msgPrefix(ctx)} Downloading server binary (${releaseTag})…`,
      cancellable: false,
    },
    async (progress) => {
      try {
        fs.mkdirSync(path.dirname(destPath), { recursive: true });
        await httpDownload(url, destPath, (pct) => {
          progress.report({ increment: pct, message: `${pct}%` });
        });
        fs.chmodSync(destPath, 0o755);
        vscode.window.showInformationMessage(`${msgPrefix(ctx)} binary downloaded successfully.`);
        return destPath;
      } catch (err) {
        vscode.window.showErrorMessage(`${msgPrefix(ctx)} download failed: ${err}`);
        return null;
      }
    }
  );
}

function httpDownload(
  url: string,
  dest: string,
  onProgress: (pct: number) => void,
): Promise<void> {
  return new Promise((resolve, reject) => {
    const follow = (u: string) => {
      https.get(u, (res) => {
        // Follow redirects (GitHub releases redirect to cdn)
        if (res.statusCode === 301 || res.statusCode === 302) {
          follow(res.headers.location!);
          return;
        }
        if (res.statusCode !== 200) {
          reject(new Error(`HTTP ${res.statusCode}`));
          return;
        }
        const total = parseInt(res.headers["content-length"] ?? "0", 10);
        let received = 0;
        const out = fs.createWriteStream(dest);
        res.on("data", (chunk: Buffer) => {
          received += chunk.length;
          if (total > 0) {
            onProgress(Math.round((received / total) * 100));
          }
          out.write(chunk);
        });
        res.on("end", () => { out.end(); resolve(); });
        res.on("error", reject);
        out.on("error", reject);
      }).on("error", reject);
    };
    follow(url);
  });
}

// ---------------------------------------------------------------------------
// Server options
// ---------------------------------------------------------------------------

function buildServerOptions(
  binaryPath: string,
  config: vscode.WorkspaceConfiguration,
): ServerOptions {
  const useDocker = config.get<boolean>("useDocker", false);
  const containerName = config.get<string>("dockerContainer", "onec-hbk-bsl-default");
  const indexDb = resolveIndexDbPath(config);
  logLine(
    indexDb.trim()
      ? `INDEX_DB_PATH (env): ${indexDb}`
      : "INDEX_DB_PATH: (unset — server uses .git/onec-hbk-bsl_index.sqlite or ~/.cache/onec-hbk-bsl/…)",
  );

  const env = buildServerEnvironment(config);

  if (useDocker) {
    const envArgs = dockerExecEnvArgs(env);
    const runArgs = ["exec", "-i", ...envArgs, containerName, "onec-hbk-bsl", "lsp"];
    const debugArgs = [
      "exec",
      "-i",
      ...envArgs,
      containerName,
      "onec-hbk-bsl",
      "lsp",
      "--log-level",
      "debug",
    ];
    const srv: Executable = {
      command: "docker",
      args: runArgs,
      transport: TransportKind.stdio,
    };
    const debugSrv: Executable = {
      command: "docker",
      args: debugArgs,
      transport: TransportKind.stdio,
    };
    return { run: srv, debug: debugSrv };
  }

  const workspaceRoot = vscode.workspace.workspaceFolders?.[0]?.uri.fsPath;
  const srv: Executable = {
    ...buildLocalLaunch(binaryPath, workspaceRoot, env),
    transport: TransportKind.stdio,
  };
  return {
    run: srv,
    debug: {
      ...buildLocalLaunch(binaryPath, workspaceRoot, env, true),
      transport: TransportKind.stdio,
    },
  };
}

// ---------------------------------------------------------------------------
// Client options
// ---------------------------------------------------------------------------

function buildClientOptions(
  outputChannel: vscode.LogOutputChannel,
  ctx: vscode.ExtensionContext,
): LanguageClientOptions {
  return {
    // Include common 1C extension language ids so LSP binds even if another ext. set the mode.
    documentSelector: LSP_BSL_DOCUMENT_SELECTOR,
    outputChannel,
    revealOutputChannelOn: RevealOutputChannelOn.Error,
    initializationFailedHandler: (error) => {
      const text = error instanceof Error ? error.stack ?? error.message : String(error);
      logLine(`LSP initialization failed:\n${text}`);
      outputChannel.show(true);
      vscode.window.showErrorMessage(
        `${msgPrefix(ctx)} LSP init failed — ${error instanceof Error ? error.message : error}`,
        "Open Log",
      ).then((c) => { if (c === "Open Log") { outputChannel.show(true); } });
      return false;
    },
    ...(vscode.workspace.workspaceFolders?.length
      ? {
          synchronize: {
            fileEvents: vscode.workspace.createFileSystemWatcher("**/*.{bsl,os,xml}"),
          },
        }
      : {}),
  };
}

// ---------------------------------------------------------------------------
// Commands
// ---------------------------------------------------------------------------

async function reindexWorkspace(): Promise<void> {
  const ctx = extensionContext;
  if (!ctx) { return; }
  const folders = vscode.workspace.workspaceFolders;
  if (!folders || folders.length === 0) {
    vscode.window.showWarningMessage("No workspace folder open.");
    return;
  }
  const root = folders[0].uri.fsPath;

  const runCliIndex = async (hint: string): Promise<void> => {
    const bin = resolvedBinaryPath ?? (await resolveBinaryPath(ctx));
    if (!bin) {
      vscode.window.showErrorMessage(
        `${msgPrefix(ctx)} Cannot index workspace (${hint}). Set ${CONFIG_SECTION}.serverPath to the onec-hbk-bsl binary.`,
      );
      return;
    }
    const terminal = vscode.window.createTerminal(`${displayName(ctx)} Reindex`);
    terminal.sendText(`${shellQuotePath(bin)} index ${shellQuotePath(root)} --force`);
    terminal.show();
    vscode.window.showInformationMessage(
      `${msgPrefix(ctx)} Started in terminal — full path to binary (not system PATH).`,
    );
  };

  await vscode.window.withProgress(
    { location: vscode.ProgressLocation.Notification, title: `${msgPrefix(ctx)} Reindexing…`, cancellable: false },
    async () => {
      if (!client?.isRunning()) {
        await runCliIndex("LSP client not running");
        return;
      }
      try {
        const result = await client.sendRequest<{ success?: boolean; started?: boolean; indexing?: boolean }>(
          "bsl/reindexWorkspace",
          { root },
        );
        const status = await updateStatusBar();
        const active = result.indexing ?? status?.indexing ?? false;
        vscode.window.showInformationMessage(
          active
            ? `${msgPrefix(ctx)} Workspace reindex started; indexing continues in the background.`
            : `${msgPrefix(ctx)} Workspace reindex started.`
        );
      } catch {
        await runCliIndex("LSP request failed");
      }
    }
  );
}

async function reindexCurrentFile(): Promise<void> {
  const ctx = extensionContext;
  if (!ctx) { return; }
  const editor = vscode.window.activeTextEditor;
  if (!editor) { vscode.window.showWarningMessage("No active editor."); return; }
  if (!client?.isRunning()) {
    vscode.window.showWarningMessage(`${displayName(ctx)} is not running.`);
    return;
  }
  try {
    await client.sendRequest("bsl/reindexFile", { filePath: editor.document.uri.fsPath });
    vscode.window.showInformationMessage(
      `${msgPrefix(ctx)} Reindexed ${path.basename(editor.document.uri.fsPath)}.`
    );
  } catch (err) {
    vscode.window.showErrorMessage(`${msgPrefix(ctx)} Reindex failed: ${err}`);
  }
}

async function showStatus(): Promise<void> {
  const ctx = extensionContext;
  if (!ctx) { return; }
  if (!client?.isRunning()) { vscode.window.showWarningMessage(`${displayName(ctx)} is not running.`); return; }
  try {
    const status = await requestStatus(client);
    const overrides = Object.entries(status.config_overrides ?? {})
      .map(([key, source]) => `${key} (${source})`).join(", ");
    const details = [
      formatStatusSummary(status),
      status.workspace_root && `Workspace: ${status.workspace_root}`,
      status.db_path && status.db_path !== ":memory:" && `Index: ${status.db_path}`,
      status.config_path !== undefined && `Config: ${status.config_path ?? "built-in defaults"}`,
      overrides && `Overrides: ${overrides}`,
    ].filter(Boolean).join("\n");
    logLine(details);
    vscode.window.showInformationMessage(`BSL Index: ${details}`);
    if (statusBarItem) {
      statusBarItem.text = status.indexing
        ? `$(sync~spin) BSL: ${status.symbol_count}`
        : `$(database) BSL: ${status.symbol_count}`;
      statusBarItem.tooltip = `${displayName(ctx)}: ${formatStatusSummary(status)}`;
    }
  } catch (err) {
    vscode.window.showErrorMessage(`${msgPrefix(ctx)} Status request failed: ${err}`);
  }
}

// ---------------------------------------------------------------------------
// Status bar
// ---------------------------------------------------------------------------

async function requestStatus(active: LanguageClient): Promise<BslStatus> {
  const cancellation = new vscode.CancellationTokenSource();
  let timeout: ReturnType<typeof setTimeout> | undefined;
  try {
    const deadline = new Promise<never>((_, reject) => {
      timeout = setTimeout(() => {
        cancellation.cancel();
        reject(new Error("Language server status request timed out."));
      }, 5000);
    });
    return await Promise.race([
      active.sendRequest<BslStatus>("bsl/status", {}, cancellation.token),
      deadline,
    ]);
  } finally {
    clearTimeout(timeout);
    cancellation.dispose();
  }
}

async function updateStatusBar(): Promise<BslStatus | undefined> {
  const ctx = extensionContext;
  const active = client;
  const item = statusBarItem;
  if (!active?.isRunning() || !item || !ctx) { return; }
  try {
    const status = await requestStatus(active);
    if (client !== active || statusBarItem !== item || !active.isRunning()) { return; }
    item.text = status.indexing
      ? `$(sync~spin) BSL: ${status.symbol_count}`
      : `$(database) BSL: ${status.symbol_count}`;
    item.tooltip = `${displayName(ctx)}: ${formatStatusSummary(status)}`;
    return status;
  } catch {
    if (client === active && statusBarItem === item && active.isRunning()) {
      item.text = "$(warning) BSL";
      item.tooltip = `${displayName(ctx)}: server not responding`;
    }
    return undefined;
  }
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

/**
 * Quote a filesystem path for use in the integrated terminal.
 * Uses POSIX single-quoted form (works in zsh/bash); Windows cmd-style double quotes otherwise.
 */
function shellQuotePath(fsPath: string): string {
  // PowerShell (VS Code default on Windows): single-quoted literal; `'` → `''`
  if (process.platform === "win32") {
    return `'${fsPath.replace(/'/g, "''")}'`;
  }
  // POSIX sh/zsh/bash
  return `'${fsPath.replace(/'/g, `'\\''`)}'`;
}

function logLine(message: string): void {
  const line = `[${new Date().toISOString()}] ${message}`;
  logChannel?.appendLine(line);
  console.log(line);
}

function resolveIndexDbPath(config: vscode.WorkspaceConfiguration): string {
  const configured = (config.get<string>("indexDbPath", "") ?? "").trim();
  if (configured) {
    return configured;
  }
  // Empty: do not set INDEX_DB_PATH — Python resolves to `.git/onec-hbk-bsl_index.sqlite`
  // (inside a git repo) or `~/.cache/onec-hbk-bsl/<hash>/onec-hbk-bsl_index.sqlite`.
  return "";
}
