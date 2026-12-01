import { readdirSync } from "node:fs";
import * as vscode from "vscode";
import { ConfigurationFiles, ConfigurationNode, loadConfigurationTree, ModuleKind } from "./configurationTreeModel";
import { changeMetadataMergeDriver, compositionTemplates, mergeMetadataBranch, openMetadataComparison, protectMetadataMerges } from "./managedFormComparison";
import { comparisonKind, objectMetadataKinds } from "./managedFormMerge";
import { openOrdinaryFormModule, registerOrdinaryFormModuleEditor } from "./ordinaryFormModuleEditor";

import { CONFIGURATION_TREE_COMMANDS as commands } from "./extensionContract";
const viewId = "onecHbkBsl.configurationTree";
const configurationMarker = "**/Configuration.xml";
const configurationsContext = "onecHbkBsl.hasConfigurations";

interface TreeElement {
  root: vscode.Uri;
  node: ConfigurationNode;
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
  file: "file",
} satisfies Record<ConfigurationNode["kind"], string>;

class ConfigurationTreeProvider implements vscode.TreeDataProvider<TreeElement>, vscode.Disposable {
  private readonly change = new vscode.EventEmitter<void>();
  private watchers: vscode.Disposable[] = [];
  private roots?: Promise<TreeElement[]>;
  private mergeSetup = Promise.resolve();
  private knownRoots: TreeElement[] = [];
  private pendingRefresh?: ReturnType<typeof setTimeout>;
  private rootsChanged = false;
  readonly onDidChangeTreeData = this.change.event;

  private readonly designerIcons = new Map<string, vscode.Uri>();

  constructor(private readonly extensionUri: vscode.Uri, private readonly logError: (message: string) => void) {
    const directory = vscode.Uri.joinPath(this.extensionUri, "media", "configuration-tree");
    for (const entry of readdirSync(directory.fsPath, { withFileTypes: true })) {
      if (entry.isFile() && entry.name.endsWith(".png")) {
        this.designerIcons.set(entry.name.slice(0, -4), vscode.Uri.joinPath(directory, entry.name));
      }
    }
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
      if (!element) {
        return await this.roots ?? [];
      }
      const children = await element.node.children?.() ?? [];
      return children.map((node) => ({ root: element.root, node }));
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
    const icon = node.icon ?? node.metadataKind ?? (node.kind === "binaryForm" ? "Form" : node.kind);
    item.iconPath = this.designerIcons.get(icon) ?? new vscode.ThemeIcon(icons[node.kind]);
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
        if (node.file.endsWith("/Ext/Form.xml")) item.contextValue = "onecManagedFormXml";
        const comparison = comparisonKind(node.file);
        if (comparison && comparison !== "Form" && item.contextValue !== "onecMergeableMetadataWithModules") {
          item.contextValue = "onecMergeableMetadataXml";
        }
        item.command = node.kind === "binaryForm"
          ? { command: commands.openBinaryForm, title: "Обычная форма 1С", arguments: [element] }
          : node.kind === "module" && node.file.endsWith("/Form.bin")
          ? { command: commands.openFormModule, title: "Открыть модуль формы", arguments: [element] }
          : { command: "vscode.open", title: "Открыть файл", arguments: [item.resourceUri] };
      }
    }
    item.accessibilityInformation = {
      label: [node.label, item.description].filter(Boolean).join(", "),
    };
    return item;
  }

  dispose(): void {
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
    vscode.commands.registerCommand(commands.openBinaryForm, async (element?: TreeElement) => {
      if (element?.node.kind !== "binaryForm" || !element.node.file) {
        return;
      }
      const openFile = "Открыть Form.bin";
      const choice = await vscode.window.showInformationMessage(
        "Это двоичная форма 1С. Её содержимое можно посмотреть в Конфигураторе.",
        openFile,
      );
      if (choice === openFile) {
        await vscode.commands.executeCommand("vscode.open", vscode.Uri.joinPath(element.root, element.node.file));
      }
    }),
    vscode.commands.registerCommand(commands.compareManagedForm, compare),
    vscode.commands.registerCommand(commands.compareMetadata, compare),
    vscode.commands.registerCommand(commands.mergeMetadataBranch, () => provider.mergeBranch(context)),
    vscode.commands.registerCommand(commands.enableMetadataMergeDriver, () => provider.changeMergeDriver(true)),
    vscode.commands.registerCommand(commands.disableMetadataMergeDriver, () => provider.changeMergeDriver(false)),
  );
  provider.setVisible(view.visible);
  void refresh();
}
