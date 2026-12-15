import { parseXmlTree, type XmlElement } from "./xmlTree";

const child = (node: XmlElement | undefined, tag: string) => node?.children.find((item) => item.tag === tag);
const text = (node: XmlElement | undefined): string => {
  if (!node) return "";
  return node.text.trim() || node.children.map(text).find(Boolean) || "";
};
const value = (node: XmlElement | undefined, tag: string) => text(child(node, tag));
const visible = (node: XmlElement) => !["false", "0"].includes(
  value(child(node, "Position"), "Visible") || value(node, "Visible"),
);
const number = (raw: string, fallback = 0): number => {
  const parsed = Number(raw || fallback);
  return Number.isFinite(parsed) ? Math.min(16384, Math.max(-16384, parsed)) : fallback;
};
const caption = (node: XmlElement) => value(node, "Caption") || value(node, "Title") || node.attributes.name?.value || "";

const escape = (raw: string) => raw.replace(/[&<>"']/g, (char) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[char]!);
const controls = (node: XmlElement) => child(node, "ChildItems")?.children.filter(visible) ?? [];
type Picture = { mime: string; bytes: Buffer };

export function isNamedOrdinaryForm(root: XmlElement | undefined): root is XmlElement {
  return root?.tag === "Form" && root.uri === "" && !!root.attributes.ordinaryFormVersion?.value;
}

export function isIncompleteOrdinaryForm(form: XmlElement | undefined): boolean {
  return ["false", "0"].includes(form?.attributes.reconstructionComplete?.value.trim() ?? "");
}

export interface PreviewActions {
  nonce: string;
  source: "bin" | "pretty" | "xml";
}

// Standard references whose colors are represented in the reference light palette.
const styleColors = new Map([
  ["StyleColors.FormBackColor", "var(--form-surface)"],
  ["StyleColors.FormTextColor", "var(--form-ink)"],
  ["StyleColors.FieldBackColor", "var(--field-surface)"],
  ["StyleColors.FieldTextColor", "var(--field-ink)"],
  ["StyleColors.ButtonBackColor", "var(--button-surface)"],
  ["StyleColors.ButtonTextColor", "var(--button-ink)"],
  ["StyleColors.ButtonBorderColor", "var(--edge)"],
  ["StyleColors.BorderColor", "var(--edge)"],
  ["StyleColors.TableHeaderBackColor", "var(--header-surface)"],
  ["StyleColors.TableHeaderTextColor", "var(--form-ink)"],
]);
const standardCommandLabels = new Map([["SaveValues", "Сохранить значения"], ["RestoreValues", "Восстановить значения"]]);

function color(node: XmlElement | undefined): string | undefined {
  const attributes = node?.attributes;
  if (attributes?.kind?.value === "styleReference") {
    const name = attributes.styleName?.value ?? "";
    const webColor = /^WebColors\.([A-Za-z]+)$/.exec(name)?.[1];
    return styleColors.get(name) ?? webColor?.toLowerCase();
  }
  if (attributes?.kind?.value !== "absolute") return;
  const rgb = ["red", "green", "blue"].map((key) => Number(attributes[key]?.value));
  const alpha = Number(attributes.alpha?.value ?? 255);
  if ([...rgb, alpha].some((component) => !Number.isInteger(component) || component < 0 || component > 255)) return;
  return `rgba(${rgb.join(",")},${alpha / 255})`;
}

function appearance(node: XmlElement, prefix = "", fontTag = "Font"): string {
  const declarations: string[] = [];
  const background = color(child(node, `${prefix}BackColor`));
  const foreground = color(child(node, `${prefix}TextColor`));
  const border = color(child(node, `${prefix}BorderColor`) ?? child(node, "BorderColor"));
  if (background) declarations.push(`background:${background}`);
  if (foreground) declarations.push(`color:${foreground}`);
  if (border) declarations.push(`border-color:${border}`);
  const font = child(node, fontTag)?.attributes;
  if (font?.kind?.value === "absolute") {
    const face = font.faceName?.value;
    if (face && font.faceNameExplicit?.value !== "false" && /^[\p{L}\p{N} _.-]{1,100}$/u.test(face)) {
      declarations.push(`font-family:'${face}',sans-serif`);
    }
    const height = Number(font.height?.value);
    if (height > 0 && height <= 144 && font.heightExplicit?.value !== "false") declarations.push(`font-size:${height}pt`);
    if (font.bold?.value === "true") declarations.push("font-weight:bold");
    if (font.italic?.value === "true") declarations.push("font-style:italic");
  }
  return declarations.join(";");
}

export async function renderOrdinaryForm(
  xml: string,
  picture: (resource: string, packageRelative?: boolean) => Promise<Picture | undefined>,
  standardPicture?: (name: string) => Promise<Picture | undefined>,
  actions?: PreviewActions,
): Promise<string> {
  const form = parseXmlTree(xml);
  if (!isNamedOrdinaryForm(form)) {
    throw new Error("Ожидается XML обычной формы в формате oof.");
  }

  let sequence = 0;
  let unsupported = 0;
  const picturePaths = new Map<string, string>();
  for (const asset of child(form, "PictureAssets")?.children ?? []) {
    const id = asset.attributes.id?.value;
    const relativePath = asset.attributes.relativePath?.value;
    if (asset.tag === "PictureAsset" && id && relativePath) picturePaths.set(id, relativePath);
  }
  async function imageTag(node: XmlElement, label: string, property = "Picture", defaultPicture?: string): Promise<string> {
    const reference = child(node, property);
    const attributes = reference?.attributes;
    const resource = attributes?.resourceUri?.value;
    const asset = picturePaths.get(reference?.text.trim() ?? "");
    const standard = attributes?.standardName?.value ?? defaultPicture;
    const image = resource ? await picture(resource) : asset ? await picture(asset, true) :
      standard ? await standardPicture?.(standard) : undefined;
    return image ? `<img alt="${label}" src="data:${image.mime};base64,${image.bytes.toString("base64")}">` : "";
  }
  async function draw(node: XmlElement, depth: number): Promise<string> {
    if (++sequence > 4000 || depth > 64) throw new Error("Форма слишком сложна для предпросмотра.");
    const label = escape(caption(node));
    const pos = child(node, "Position");
    const geometry = `left:${number(value(pos, "Left"))}px;top:${number(value(pos, "Top"))}px;width:${Math.max(1, number(value(pos, "Width"), 80))}px;height:${Math.max(1, number(value(pos, "Height"), 22))}px`;
    const box = (kind: string, content: string) =>
      `<div class="control ${kind}" style="${geometry};${escape(appearance(node))}">${content}</div>`;
    switch (node.tag) {
      case "LabelDecoration":
        return box("label", label);
      case "Button": {
        const picture = await imageTag(node, "");
        const direction = child(node, "PictureLocation")?.attributes.member?.value;
        const pictureLayout = direction === "Right" ? "row-reverse" : direction === "Top" ? "column" :
          direction === "Bottom" ? "column-reverse" : "row";
        const title = picture ? escape(value(node, "Caption") || value(node, "Title")) : label;
        return box("button", `<button type="button" aria-label="${label}" disabled style="flex-direction:${pictureLayout};${escape(appearance(node, "Button"))}">${picture}<span>${title}</span></button>`);
      }
      case "InputField": {
        const icons = await Promise.all([["ChoiceButton", "InputFieldSelect"], ["OpenButton", "InputFieldOpen"],
          ["ClearButton", "InputFieldClear"]].map(async ([flag, asset]) => {
          if (!["true", "1"].includes(value(node, flag))) return "";
          const icon = await imageTag(node, "", flag, asset);
          return icon ? `<span class="input-tool">${icon}</span>` : "";
        }));
        return box("input", `<input aria-label="${label}" style="${escape(appearance(node))}" readonly>${icons.join("")}`);
      }
      case "CheckBox":
        return box("check", `<label><input type="checkbox" aria-label="${label}" disabled>${escape(value(node, "Caption") || value(node, "Title"))}</label>`);
      case "PictureDecoration": {
        const image = await imageTag(node, label);
        const standard = child(node, "Picture")?.attributes.standardName?.value;
        return box("picture", image || `<span title="Изображение недоступно">${escape(standard ?? caption(node)) || "Изображение"}</span>`);
      }
      case "SpreadsheetDocumentField":
        return box("document", `<div class="document-sheet" role="img" aria-label="${label}"></div><div class="document-scroll vertical" aria-hidden="true"></div><div class="document-scroll horizontal" aria-hidden="true"></div>`);
      case "TextDocumentField":
        return box("document", `<div class="document-sheet" role="img" aria-label="${label}"></div>`);
      case "Table": {
        const headings = (child(node, "Columns")?.children ?? []).filter(visible)
          .map((column) => `<th style="width:${Math.max(24, number(value(column, "Width"), 100))}px;${escape(appearance(column, "Header", "HeaderFont"))}">${escape(value(column, "Header") || caption(column))}</th>`).join("");
        return box("table", `<div class="table-field" style="${escape(appearance(node, "Field", "TextFont"))}"><table><thead style="${escape(appearance(node, "Header", "HeaderFont"))}"><tr>${headings}</tr></thead></table></div>`);
      }
      case "CommandBar": {
        const buttons = child(node, "Buttons")?.children.filter((button) => button.tag === "CommandBarButton") ?? [];
        const items = await Promise.all(buttons.map(async (button) => {
          if (button.attributes.type?.value === "Separator") return '<span class="command-separator"></span>';
          const command = child(button, "StandardAction")?.attributes.command?.value ?? "";
          const standardLabel = standardCommandLabels.get(command);
          const title = escape(value(button, "Text") || value(button, "AutomaticText") || standardLabel || caption(button));
          const representation = child(button, "Representation")?.attributes.member?.value || value(button, "Representation");
          const picture = representation === "Text" ? "" : await imageTag(button, "", "Picture", standardLabel ? command : undefined);
          const label = picture && representation !== "PictureText" ? "" : title;
          const submenu = button.attributes.type?.value === "Submenu" ? '<span aria-hidden="true">▾</span>' : "";
          return `<span class="command" title="${title}">${picture}${label}${submenu}</span>`;
        }));
        if (child(child(node, "Buttons"), "AutomaticButtons")) unsupported++;
        return box("command-bar", items.join(""));
      }
      case "Panel":
      case "GroupBox":
        return box("panel", await drawPanelContents(controls(node), node, depth + 1));
      default:
        unsupported++;
        return box("unknown", `<span title="${escape(node.tag)}">${label || escape(node.tag)}</span>`);
    }
  }

  async function drawChildren(items: XmlElement[], depth: number): Promise<string> {
    let output = "";
    for (const item of items) output += await draw(item, depth);
    return output;
  }

  async function drawPanelContents(items: XmlElement[], settings: XmlElement | undefined, depth: number): Promise<string> {
    const pages = items.filter((item) => item.tag === "Page");
    const direct = await drawChildren(items.filter((item) => item.tag !== "Page"), depth);
    if (!pages.length) return direct;
    const selected = Math.max(0, pages.findIndex((page) => ["true", "1"].includes(value(page, "IsOpen"))));
    const tabPlacement = child(settings, "ShowTabs")?.attributes.member?.value;
    if (tabPlacement === "DontUse" || (pages.length === 1 && !tabPlacement)) {
      return direct + await drawChildren(controls(pages[selected]), depth);
    }

    const panelId = sequence++;
    let tabs = "";
    for (const [index, page] of pages.entries()) {
      // The serialized control positions are relative to their panel, including for tab pages.
      const tabId = `tab-${panelId}-${index}`;
      const icon = await imageTag(page, "", "TitlePicture");
      const content = await drawChildren(controls(page), depth);
      tabs += `<div class="tab"><input type="radio" name="panel-${panelId}" id="${tabId}" ${index === selected ? "checked" : ""}><label for="${tabId}">${icon}${escape(caption(page))}</label><section class="page">${content}</section></div>`;
    }
    return direct + `<div class="tabs${tabPlacement === "Bottom" ? " tabs-bottom" : ""}">${tabs}</div>`;
  }

  const panel = child(form, "Panel");
  const captionPicture = await imageTag(form, "", "CaptionPicture");
  const fieldSurface = color(child(panel, "FieldBackColor"));
  const fieldInk = color(child(panel, "FieldTextColor"));
  const surfaceStyle = [panel ? appearance(panel) : "", appearance(form),
    fieldSurface && fieldSurface !== "var(--field-surface)" ? `--field-surface:${fieldSurface}` : "",
    fieldInk && fieldInk !== "var(--field-ink)" ? `--field-ink:${fieldInk}` : ""].filter(Boolean).join(";");
  const items = controls(form);
  const body = await drawPanelContents(items, panel, 0);
  const measure = (extent: string, offset: string, minimum: number) => Math.max(minimum, ...items.map((item) => {
    const pos = child(item, "Position");
    return number(value(pos, extent), 80) + number(value(pos, offset)) + 12;
  }));
  const width = Math.max(1, number(value(form, "Width"), measure("Width", "Left", 160)));
  const height = Math.max(1, number(value(form, "Height"), measure("Height", "Top", 80)));
  const incomplete = isIncompleteOrdinaryForm(form);
  const nonce = actions ? escape(actions.nonce) : "";
  const buttons = actions ? [
    actions.source === "pretty" ? '<button data-action="xml">Открыть XML</button>' : "",
    actions.source === "xml" ? '<button data-action="edit">Открыть XML</button>' :
      !incomplete ? '<button data-action="edit">Выгрузить XML для редактирования…</button>' : "",
    actions.source === "pretty" ? '<button data-action="raw">Открыть PrettyData</button>' : "",
    actions.source === "xml" && !incomplete ? '<button data-action="build">Проверить и собрать Form.bin…</button>' : "",
  ].filter(Boolean) : [];
  const toolbar = buttons.length ? `<nav aria-label="Действия формы">${buttons.join("\n")}</nav>` : "";
  const script = toolbar ? `<script nonce="${nonce}">const host = acquireVsCodeApi();
    for (const button of document.querySelectorAll("nav button[data-action]")) {
      button.addEventListener("click", () => host.postMessage(button.dataset.action));
    }</script>` : "";
  return `<!doctype html><html lang="ru"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src data:${script ? `; script-src 'nonce-${nonce}'` : ""}">
<style>
body{padding:16px;color:var(--vscode-editor-foreground);font:13px var(--vscode-font-family)}
h1{display:flex;align-items:center;gap:6px;font-size:16px;margin:0 0 6px}h1 img{width:16px;height:16px;object-fit:contain}p{margin:0 0 12px;color:var(--vscode-descriptionForeground)}
.notice{padding:8px 10px;color:var(--vscode-editorWarning-foreground);background:var(--vscode-editorWidget-background);border-inline-start:3px solid currentColor}
nav{display:flex;flex-wrap:wrap;gap:8px;margin-bottom:12px}
nav button{width:auto;height:auto;padding:5px 10px;color:var(--vscode-button-foreground);background:var(--vscode-button-background);border:0;cursor:pointer}
.form{--form-surface:#fdfbef;--form-ink:#6d5402;--field-surface:#fff;--field-ink:#000;--edge:#c0b998;--button-surface:#f7f4e4;--button-ink:#6d5402;--header-surface:#f7f4e4;position:relative;background:var(--form-surface);color:var(--form-ink);font:11px Arial,sans-serif;overflow:hidden}
.control{position:absolute;box-sizing:border-box;overflow:hidden;font:inherit;color:inherit}
.label,.button,.check,.picture,.input,.command-bar{display:flex;align-items:center}
img{max-width:100%;max-height:100%;object-fit:contain;vertical-align:middle}
.form button,.input input{box-sizing:border-box;width:100%;height:100%;padding:0 4px;font:inherit;color:inherit;border:1px solid var(--edge);border-radius:3px}
.input{border:1px solid var(--edge);border-radius:3px;background:var(--field-surface)}
.input input{min-width:0;border:0;background:transparent;color:var(--field-ink)}
.input-tool{display:grid;place-items:center;flex:0 0 16px;height:100%;border-inline-start:1px solid var(--edge);background:var(--button-surface)}
.input-tool img,.command img{max-width:16px;max-height:16px}
.button button{display:flex;align-items:center;justify-content:center;gap:4px;opacity:1;background:var(--button-surface);color:var(--button-ink)}
.button img{flex:none}
.command-bar{gap:2px;background:var(--button-surface);padding:0 2px}
.command{display:flex;align-items:center;gap:3px;padding:0 2px;white-space:nowrap}
.command-separator{height:65%;border-inline-start:1px solid var(--edge);margin:0 2px}
.check label{display:flex;align-items:center;gap:3px}
.check input{appearance:none;box-sizing:border-box;width:12px;height:12px;margin:0;background:#fff;border:1px solid #9a946b;border-radius:3px}
.table,.panel,.unknown,.document{border:1px solid var(--edge)}
.document{display:grid;grid-template-columns:1fr auto;grid-template-rows:1fr auto;background:var(--button-surface)}
.document-sheet{background:var(--field-surface)}
.document-scroll{background:var(--button-surface);position:relative}
.document-scroll.vertical{width:15px;border-inline-start:1px solid var(--edge)}
.document-scroll.horizontal{height:15px;border-block-start:1px solid var(--edge)}
.document-scroll::before,.document-scroll::after{position:absolute;color:var(--edge);text-align:center;line-height:15px;width:15px}
.document-scroll.vertical::before{content:'▴';top:0}.document-scroll.vertical::after{content:'▾';bottom:0}
.document-scroll.horizontal::before{content:'◂';left:0}.document-scroll.horizontal::after{content:'▸';right:0}
.table-field{height:100%;background:var(--field-surface);color:var(--field-ink)}
table{border-collapse:collapse;min-width:100%;table-layout:fixed}
thead{background:var(--header-surface);color:var(--form-ink)}
th{text-align:left;font-weight:normal;padding:3px 5px;border:1px solid var(--edge);white-space:nowrap}
.tabs{position:absolute;inset:0;pointer-events:none}
.tabs-bottom{display:flex;align-items:flex-end}
.tab{display:inline-block;height:24px}.tab>input{position:absolute;opacity:0}
.tab>label{position:relative;z-index:1;pointer-events:auto;display:inline-block;padding:3px 8px;cursor:pointer;border:1px solid #c9c1a0;border-radius:5px 5px 0 0;background:#ebe6cc}
.tab>label img{max-width:16px;max-height:16px;margin-inline-end:4px}
.tab>input:focus-visible+label{outline:1px solid var(--vscode-focusBorder);outline-offset:-1px}
.tab>input:checked+label{border-color:var(--edge);border-bottom-color:var(--form-surface);background:linear-gradient(#e9dbc0,#fff 20%,var(--form-surface))}
.page{display:none;position:absolute;inset:0;overflow:hidden}.page>.control{pointer-events:auto}.tab>input:checked~.page{display:block}
.unknown{color:var(--vscode-descriptionForeground);border-style:dashed}
</style></head><body><main>
<h1>${captionPicture}${escape(caption(form) || "Обычная форма 1С")}</h1>
<p>Предпросмотр при сохранённом размере. Только чтение.${unsupported ? ` Упрощённо показано элементов: ${unsupported}.` : ""}</p>
${incomplete ? '<p class="notice" role="status">Частичный предпросмотр. Некоторые элементы или свойства формы пропущены.</p>' : ""}
${toolbar}
<div class="form" style="width:${width}px;height:${height}px;${escape(surfaceStyle)}">${body}</div>
</main>${script}</body></html>`;
}
