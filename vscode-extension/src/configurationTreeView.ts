import { readdirSync, readFileSync } from "node:fs";
import * as vscode from "vscode";
import { parseConfigurationSupport, supportDescriptions, type SupportRule } from "./configurationSupport";
import { ConfigurationFiles, ConfigurationNode, loadConfigurationTree, ModuleKind } from "./configurationTreeModel";
import { changeMetadataMergeDriver, compositionTemplates, mergeMetadataBranch, openMetadataComparison, protectMetadataMerges } from "./managedFormComparison";
import { comparisonKind, objectMetadataKinds } from "./managedFormMerge";
import { openOrdinaryFormModule, registerOrdinaryFormModuleEditor } from "./ordinaryFormModuleEditor";
import { openOrdinaryFormPreview, registerOrdinaryFormXml } from "./ordinaryFormPreview";

import { CONFIGURATION_TREE_COMMANDS as commands } from "./extensionContract";
const viewId = "onecHbkBsl.configurationTree";
const configurationMarker = "**/Configuration.xml";
const configurationsContext = "onecHbkBsl.hasConfigurations";

interface TreeElement {
  root: vscode.Uri;
  node: ConfigurationNode;
  support?: SupportRule;
}

interface GitRepository {
  rootUri: vscode.Uri;
  state: { HEAD?: { commit?: string }; onDidChange: vscode.Event<void> };
  buffer(ref: string, filePath: string): Promise<Buffer>;
}

interface GitApi {
  repositories: readonly GitRepository[];
  onDidOpenRepository: vscode.Event<GitRepository>;
  onDidCloseRepository: vscode.Event<GitRepository>;
  getRepository(uri: vscode.Uri): GitRepository | null;
}

interface GitExtension {
  enabled: boolean;
  onDidChangeEnablement: vscode.Event<boolean>;
  getAPI(version: 1): GitApi;
}

function isMissing(error: unknown): boolean {
  return error instanceof vscode.FileSystemError && error.code === "FileNotFound";
}

function configurationFiles(root: vscode.Uri): ConfigurationFiles {
  return {
    async readText(relativePath) {
      try {
        const bytes = await vscode.workspace.fs.readFile(vscode.Uri.joinPath(root, relativePath));
        return Buffer.from(bytes).toString("utf8");
      } catch (error) {
        if (!isMissing(error)) {
          throw error;
        }
        return undefined;
      }
    },
    async readDirectory(relativePath) {
      try {
        const entries = await vscode.workspace.fs.readDirectory(vscode.Uri.joinPath(root, relativePath));
        return entries.flatMap(([name, type]) =>
          type === vscode.FileType.Directory || type === vscode.FileType.File
            ? [{ name, directory: type === vscode.FileType.Directory }] : []);
      } catch (error) {
        if (!isMissing(error)) {
          throw error;
        }
        return [];
      }
    },
  };
}

const icons = {
  configuration: "database",
  extension: "extensions",
  group: "folder",
  object: "symbol-class",
  module: "code",
  binaryForm: "file-binary",
  prettyForm: "file-code",
  namedForm: "file-code",
  file: "file",
} satisfies Record<ConfigurationNode["kind"], string>;

const ordinaryFormKinds = new Set<ConfigurationNode["kind"]>(["binaryForm", "prettyForm", "namedForm"]);

const ownershipLabels = {
  adopted: "Заимствованный объект",
  native: "Собственный объект",
  unknown: undefined,
} satisfies Record<NonNullable<ConfigurationNode["extensionOwnership"]>, string | undefined>;

class ConfigurationTreeProvider implements vscode.TreeDataProvider<TreeElement>, vscode.Disposable {
  private readonly change = new vscode.EventEmitter<void>();
  private watchers: vscode.Disposable[] = [];
  private roots?: Promise<TreeElement[]>;
  private mergeSetup = Promise.resolve();
  private knownRoots: TreeElement[] = [];
  private pendingRefresh?: ReturnType<typeof setTimeout>;
  private rootsChanged = false;
  private disposed = false;
  private git?: GitApi;
  private gitEnablement?: vscode.Disposable;
  private gitWatchers: vscode.Disposable[] = [];
  private readonly repositoryWatchers = new Map<string, vscode.Disposable>();
  private readonly supportCache = new Map<string, {
    repository: string;
    commit: string;
    rules: Promise<ReadonlyMap<string, SupportRule> | undefined>;
  }>();
  readonly onDidChangeTreeData = this.change.event;

  private readonly designerIcons = new Map<string, vscode.Uri>();
  private readonly badgedIcons = new Map<string, vscode.Uri>();
  private readonly adoptedImage: string;
  private readonly lockImage: string;

  constructor(private readonly extensionUri: vscode.Uri, private readonly logError: (message: string) => void) {
    const directory = vscode.Uri.joinPath(this.extensionUri, "media", "configuration-tree");
    for (const entry of readdirSync(directory.fsPath, { withFileTypes: true })) {
      if (entry.isFile() && entry.name.endsWith(".png")) {
        this.designerIcons.set(entry.name.slice(0, -4), vscode.Uri.joinPath(directory, entry.name));
      }
    }
    this.lockImage = readFileSync(vscode.Uri.joinPath(directory, "SupportLocked.png").fsPath).toString("base64");
    // The 1C frntend_root.res overlay already positions the puzzle within its 16 px canvas.
    this.adoptedImage = readFileSync(vscode.Uri.joinPath(directory, "ExtensionAdopted.png").fsPath).toString("base64");
  }

  private designerIcon(name: string | undefined, adopted: boolean, locked: boolean): vscode.Uri | undefined {
    const base = this.designerIcons.get(name ?? "");
    if (!adopted && !locked) return base;
    if (!base && !adopted) return this.designerIcons.get("SupportLocked");
    const key = `${base?.toString() ?? ""}:${adopted}:${locked}`;
    const cached = this.badgedIcons.get(key);
    if (cached) return cached;

    // VS Code has one image slot. Compose the 1C badges in separate corners.
    const objectImage = base ? readFileSync(base.fsPath).toString("base64") : undefined;
    const svg = '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 16 16">'
      + (objectImage ? `<image width="16" height="16" href="data:image/png;base64,${objectImage}"/>` : "")
      + (adopted ? `<image width="16" height="16" href="data:image/png;base64,${this.adoptedImage}"/>` : "")
      + (locked ? `<image x="5" y="4" width="16" height="16" href="data:image/png;base64,${this.lockImage}"/>` : "")
      + '</svg>';
    const overlay = vscode.Uri.parse(`data:image/svg+xml;base64,${Buffer.from(svg).toString("base64")}`);
    this.badgedIcons.set(key, overlay);
    return overlay;
  }

  async initializeGitSupport(): Promise<void> {
    const extension = vscode.extensions.getExtension<GitExtension>("vscode.git");
    if (!extension) return;
    try {
      const git = await extension.activate();
      if (this.disposed) return;
      this.gitEnablement = git.onDidChangeEnablement((enabled) => this.setGitApi(enabled ? git.getAPI(1) : undefined));
      if (git.enabled) this.setGitApi(git.getAPI(1));
    } catch (error) {
      this.logError(String(error));
    }
  }

  private setGitApi(git: GitApi | undefined): void {
    for (const watcher of [...this.gitWatchers, ...this.repositoryWatchers.values()]) watcher.dispose();
    this.gitWatchers = [];
    this.repositoryWatchers.clear();
    this.supportCache.clear();
    this.git = git;
    if (git) {
      const watch = (repository: GitRepository): void => {
        const key = repository.rootUri.toString();
        if (this.repositoryWatchers.has(key)) return;
        let commit = repository.state.HEAD?.commit;
        this.repositoryWatchers.set(key, repository.state.onDidChange(() => {
          const current = repository.state.HEAD?.commit;
          if (current !== commit) {
            commit = current;
            if (this.knownRoots.some(({ root }) => git.getRepository(root)?.rootUri.toString() === key)) this.scheduleRefresh(false);
          }
        }));
      };
      git.repositories.forEach(watch);
      this.gitWatchers = [
        git.onDidOpenRepository((repository) => {
          watch(repository);
          this.scheduleRefresh(false);
        }),
        git.onDidCloseRepository((repository) => {
          const repositoryKey = repository.rootUri.toString();
          this.repositoryWatchers.get(repositoryKey)?.dispose();
          this.repositoryWatchers.delete(repositoryKey);
          for (const [key, cached] of this.supportCache) {
            if (cached.repository === repositoryKey) this.supportCache.delete(key);
          }
          this.scheduleRefresh(false);
        }),
      ];
    }
    if (!this.disposed) this.scheduleRefresh(false);
  }

  private supportRules(root: vscode.Uri): Promise<ReadonlyMap<string, SupportRule> | undefined> | undefined {
    if (!vscode.workspace.isTrusted || root.scheme !== "file") return;
    const repository = this.git?.getRepository(root);
    const commit = repository?.state.HEAD?.commit;
    if (!repository || !commit) return;
    const key = root.toString();
    const repositoryKey = repository.rootUri.toString();
    const cached = this.supportCache.get(key);
    if (cached?.repository === repositoryKey && cached.commit === commit) return cached.rules;
    const file = vscode.Uri.joinPath(root, "Ext", "ParentConfigurations.bin");
    const rules = repository.buffer(commit, file.fsPath).then((bytes) => parseConfigurationSupport(bytes), () => undefined);
    this.supportCache.set(key, { repository: repositoryKey, commit, rules });
    return rules;
  }

  setVisible(visible: boolean): void {
    this.stopWatching();
    if (!visible) {
      return;
    }

    const xml = vscode.workspace.createFileSystemWatcher("**/*.xml");
    const sources = vscode.workspace.createFileSystemWatcher("**/Ext/**", false, true, false);
    const schedule = (uri: vscode.Uri): void => {
      if (!uri.path.endsWith("/Configuration.xml") &&
        this.knownRoots.some(({ root }) => uri.toString().startsWith(`${root.toString()}/`))) {
        this.scheduleRefresh(false);
      }
    };
    this.watchers = [
      xml, sources,
      xml.onDidCreate(schedule),
      xml.onDidChange(schedule),
      xml.onDidDelete(schedule),
      sources.onDidCreate(schedule),
      sources.onDidDelete(schedule),
    ];
    this.change.fire();
  }

  scheduleRefresh(rediscover: boolean): void {
    this.rootsChanged ||= rediscover;
    clearTimeout(this.pendingRefresh);
    this.pendingRefresh = setTimeout(() => {
      if (this.rootsChanged) {
        void this.refresh().catch((error) => this.logError(String(error)));
      } else {
        this.change.fire();
      }
    }, 200);
  }

  async refresh(): Promise<void> {
    clearTimeout(this.pendingRefresh);
    this.pendingRefresh = undefined;
    this.rootsChanged = false;
    const roots = this.roots = this.findRoots().catch((error) => {
      this.logError(String(error));
      return [];
    });
    const found = await roots;
    if (this.roots !== roots) {
      return;
    }

    this.knownRoots = found;
    const currentRoots = new Set(found.map(({ root }) => root.toString()));
    for (const key of this.supportCache.keys()) {
      if (!currentRoots.has(key)) this.supportCache.delete(key);
    }
    if (vscode.workspace.isTrusted) {
      this.mergeSetup = this.mergeSetup.then(async () => {
        if (this.roots !== roots) return;
        await protectMetadataMerges(found.map(({ root }) => root),
          vscode.Uri.joinPath(this.extensionUri, "out", "xml-merge-driver.js").fsPath, this.logError);
      }).catch((error) => this.logError(String(error)));
      await this.mergeSetup;
    }
    if (this.roots !== roots) return;
    await vscode.commands.executeCommand("setContext", configurationsContext, found.length > 0);
    if (this.roots === roots) {
      this.change.fire();
    }
  }

  async getChildren(element?: TreeElement): Promise<TreeElement[]> {
    try {
      const items = element
        ? (await element.node.children?.() ?? []).map((node) => ({ root: element.root, node }))
        : await this.roots ?? [];
      const parentRules = element && items.some(({ node }) => node.uuid || node.readUuid)
        ? this.supportRules(element.root) : undefined;
      const result: TreeElement[] = [];
      for (let offset = 0; offset < items.length; offset += 24) {
        const batch = await Promise.all(items.slice(offset, offset + 24).map(async (item) => {
          if (!item.node.uuid && !item.node.readUuid) return item;
          const rules = await (element ? parentRules : this.supportRules(item.root));
          if (!rules?.size) return item;
          const uuid = item.node.uuid ?? await item.node.readUuid?.().catch((error: unknown) => {
            this.logError(String(error));
            return undefined;
          });
          return uuid ? { ...item, support: rules.get(uuid) } : item;
        }));
        result.push(...batch);
      }
      return result;
    } catch (error) {
      this.logError(String(error));
      return [];
    }
  }

  async mergeBranch(context: vscode.ExtensionContext): Promise<void> {
    await this.mergeSetup;
    await mergeMetadataBranch(context, this.knownRoots.map(({ root }) => root), this.logError);
  }

  async changeMergeDriver(enabled: boolean): Promise<void> {
    this.mergeSetup = this.mergeSetup.then(() => changeMetadataMergeDriver(this.knownRoots.map(({ root }) => root),
      vscode.Uri.joinPath(this.extensionUri, "out", "xml-merge-driver.js").fsPath, enabled, this.logError))
      .catch((error) => this.logError(String(error)));
    await this.mergeSetup;
  }

  getTreeItem(element: TreeElement): vscode.TreeItem {
    const { node, root } = element;
    const item = new vscode.TreeItem(node.label, node.children
      ? vscode.TreeItemCollapsibleState.Collapsed
      : vscode.TreeItemCollapsibleState.None);
    item.id = `${root.toString()}#${node.key}`;
    item.description = node.description;
    const ordinary = ordinaryFormKinds.has(node.kind);
    const icon = node.icon ?? node.metadataKind ?? (ordinary ? "Form" : node.kind);
    const ownership = node.extensionOwnership && ownershipLabels[node.extensionOwnership];
    item.iconPath = this.designerIcon(icon, node.extensionOwnership === "adopted", element.support === "locked")
      ?? new vscode.ThemeIcon(icons[node.kind]);
    if ((node.kind === "configuration" || node.kind === "extension") && this.knownRoots.length > 1) {
      item.description = `${node.description} · ${vscode.workspace.asRelativePath(root, true) || "/"}`;
    }
    if (node.file) {
      item.resourceUri = vscode.Uri.joinPath(root, node.file);
      item.tooltip = item.resourceUri.path;
      if (node.kind === "object" || node.kind === "configuration" || node.kind === "extension") {
        const isForm = node.metadataKind === "Form" || node.metadataKind === "CommonForm";
        const mergeable = node.file === "Configuration.xml" || node.metadataKind === "Subsystem" ||
          (node.metadataKind !== undefined && objectMetadataKinds.has(node.metadataKind));
        if (mergeable) {
          item.contextValue = node.moduleFile ? "onecMergeableMetadataWithModules" : "onecMergeableMetadataXml";
        } else {
          item.contextValue = isForm ? "onecMetadataForm" : node.moduleFile ? "onecMetadataWithModules" : "onecMetadataSource";
        }
      }
      if (!node.children) {
        if (ordinary) item.contextValue = "onecOrdinaryFormSource";
        else if (node.file.endsWith("/Ext/Form.xml")) item.contextValue = "onecManagedFormXml";
        const comparison = comparisonKind(node.file);
        if (comparison && comparison !== "Form" && item.contextValue !== "onecMergeableMetadataWithModules") {
          item.contextValue = "onecMergeableMetadataXml";
        }
        item.command = ordinary
          ? { command: commands.openBinaryForm, title: "Предпросмотр обычной формы 1С", arguments: [element] }
          : node.kind === "module" && node.file.endsWith("/Form.bin")
          ? { command: commands.openFormModule, title: "Открыть модуль формы", arguments: [element] }
          : { command: "vscode.open", title: "Открыть файл", arguments: [item.resourceUri] };
      }
    }
    if (ownership) {
      item.tooltip = [item.tooltip, ownership].filter(Boolean).join("\n");
    }
    if (element.support) {
      const status = supportDescriptions[element.support];
      if (element.support !== "locked") {
        item.description = [item.description, status].filter(Boolean).join(" · ");
      }
      item.tooltip = [item.tooltip, `Правило поддержки из HEAD: ${status}`].filter(Boolean).join("\n");
    }
    item.accessibilityInformation = {
      label: [node.label, item.description, ownership, element.support === "locked" ? supportDescriptions.locked : undefined]
        .filter(Boolean).join(", "),
    };
    return item;
  }

  dispose(): void {
    this.disposed = true;
    this.gitEnablement?.dispose();
    this.setGitApi(undefined);
    this.stopWatching();
    clearTimeout(this.pendingRefresh);
    this.roots = undefined;
    this.change.dispose();
  }

  private stopWatching(): void {
    this.watchers.forEach((watcher) => watcher.dispose());
    this.watchers = [];
  }

  private async findRoots(): Promise<TreeElement[]> {
    if (!vscode.workspace.workspaceFolders?.length) {
      return [];
    }
    const matches = await vscode.workspace.findFiles(configurationMarker);
    const markers = [...new Map(matches.map((uri) => [uri.toString(), uri])).values()];
    const roots: TreeElement[] = [];
    // Keep workspace-provided file reads bounded when a repository has many export fixtures.
    for (let offset = 0; offset < markers.length; offset += 16) {
      const batch = await Promise.all(markers.slice(offset, offset + 16).map(async (marker) => {
        const root = vscode.Uri.joinPath(marker, "..");
        try {
          const node = await loadConfigurationTree(configurationFiles(root), root.path.split("/").at(-1) ?? "");
          return node ? { root, node } : undefined;
        } catch (error) {
          this.logError(String(error));
          return undefined;
        }
      }));
      roots.push(...batch.filter((entry) => entry !== undefined));
    }
    return roots.sort((left, right) =>
      Number(left.node.kind === "extension") - Number(right.node.kind === "extension") ||
      left.node.label.localeCompare(right.node.label, "ru") ||
      left.root.toString().localeCompare(right.root.toString()));
  }
}

export function registerConfigurationTree(context: vscode.ExtensionContext, logError: (message: string) => void): void {
  registerOrdinaryFormModuleEditor(context);
  registerOrdinaryFormXml(context);
  const provider = new ConfigurationTreeProvider(context.extensionUri, logError);
  const view = vscode.window.createTreeView(viewId, { treeDataProvider: provider });
  const markers = vscode.workspace.createFileSystemWatcher(configurationMarker);
  const templates = vscode.workspace.createFileSystemWatcher(compositionTemplates);
  const refresh = (): Promise<void> => provider.refresh().catch((error) => logError(String(error)));
  const onMarkerChange = (): void => provider.scheduleRefresh(true);
  const compare = (source?: vscode.Uri | TreeElement | { resourceUri: vscode.Uri }): Promise<void> => {
    const uri = source instanceof vscode.Uri ? source
      : source && "resourceUri" in source ? source.resourceUri
      : source?.node.file ? vscode.Uri.joinPath(source.root, source.node.file)
      : vscode.window.activeTextEditor?.document.uri;
    return openMetadataComparison(context, uri, logError);
  };

  const openModule = async (kind: ModuleKind, element?: TreeElement): Promise<void> => {
    if (!element) {
      return;
    }
    try {
      const { node, root } = element;
      const file = kind === "FormModule" && node.kind === "module" && node.file?.endsWith("/Form.bin")
        ? node.file : await node.moduleFile?.(kind);
      if (kind === "FormModule" && file?.endsWith("/Form.bin")) {
        await openOrdinaryFormModule(vscode.Uri.joinPath(root, file));
      } else if (file) {
        await vscode.commands.executeCommand("vscode.open", vscode.Uri.joinPath(root, file));
      } else if (kind === "FormModule") {
        await vscode.window.showInformationMessage("Модуль формы отсутствует в выгрузке.");
      } else {
        const label = kind === "ObjectModule" ? "Модуль объекта" : "Модуль менеджера";
        await vscode.window.showInformationMessage(`${label} отсутствует в выгрузке ${element.node.label}.`);
      }
    } catch (error) {
      logError(String(error));
      await vscode.window.showErrorMessage(`Не удалось открыть модуль ${element.node.label}.`);
    }
  };
  context.subscriptions.push(
    provider,
    view,
    markers,
    markers.onDidCreate(onMarkerChange),
    markers.onDidChange(onMarkerChange),
    markers.onDidDelete(onMarkerChange),
    templates,
    templates.onDidCreate(onMarkerChange),
    templates.onDidChange(onMarkerChange),
    templates.onDidDelete(onMarkerChange),
    vscode.workspace.onDidChangeWorkspaceFolders(onMarkerChange),
    vscode.workspace.onDidGrantWorkspaceTrust(onMarkerChange),
    view.onDidChangeVisibility(({ visible }) => provider.setVisible(visible)),
    vscode.commands.registerCommand(commands.refresh, refresh),
    vscode.commands.registerCommand(commands.openSource, async (element?: TreeElement) => {
      if (element?.node.file) {
        await vscode.commands.executeCommand("vscode.open", vscode.Uri.joinPath(element.root, element.node.file));
      }
    }),
    vscode.commands.registerCommand(commands.openObjectModule, (element?: TreeElement) =>
      openModule("ObjectModule", element)),
    vscode.commands.registerCommand(commands.openManagerModule, (element?: TreeElement) =>
      openModule("ManagerModule", element)),
    vscode.commands.registerCommand(commands.openFormModule, (element?: TreeElement) =>
      openModule("FormModule", element)),
    vscode.commands.registerCommand(commands.openBinaryForm, async (element?: TreeElement | vscode.Uri) => {
      if (element instanceof vscode.Uri) return openOrdinaryFormPreview(element, context);
      if (element?.node.file && ordinaryFormKinds.has(element.node.kind)) {
        await openOrdinaryFormPreview(vscode.Uri.joinPath(element.root, element.node.file), context);
      }
    }),
    vscode.commands.registerCommand(commands.compareManagedForm, compare),
    vscode.commands.registerCommand(commands.compareMetadata, compare),
    vscode.commands.registerCommand(commands.mergeMetadataBranch, () => provider.mergeBranch(context)),
    vscode.commands.registerCommand(commands.enableMetadataMergeDriver, () => provider.changeMergeDriver(true)),
    vscode.commands.registerCommand(commands.disableMetadataMergeDriver, () => provider.changeMergeDriver(false)),
  );
  provider.setVisible(view.visible);
  void provider.initializeGitSupport();
  void refresh();
}
