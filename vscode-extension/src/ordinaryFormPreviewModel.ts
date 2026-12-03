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

// Standard references whose colors are represented in the reference light palette.
const styleColors = new Map([
  ["StyleColors.FormBackColor", "var(--form-surface)"],
  ["StyleColors.FormTextColor", "var(--form-ink)"],
  ["StyleColors.FieldBackColor", "var(--field-surface)"],
  ["StyleColors.FieldTextColor", "var(--field-ink)"],
]);

function color(node: XmlElement | undefined): string | undefined {
  const attributes = node?.attributes;
  if (attributes?.kind?.value === "styleReference") {
    return styleColors.get(attributes.styleName?.value ?? "");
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
  if (background) declarations.push(`background:${background}`);
  if (foreground) declarations.push(`color:${foreground}`);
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
  picture: (resource: string) => Promise<Picture | undefined>,
  standardPicture?: (name: string) => Promise<Picture | undefined>,
): Promise<string> {
  const form = parseXmlTree(xml);
  if (form?.tag !== "Form" || form.uri || !form.attributes.ordinaryFormVersion?.value) {
    throw new Error("Ожидается XML обычной формы в формате oof.");
  }

  let sequence = 0;
  let unsupported = 0;
  async function imageTag(node: XmlElement, label: string, property = "Picture"): Promise<string> {
    const attributes = child(node, property)?.attributes;
    const resource = attributes?.resourceUri?.value;
    const standard = attributes?.standardName?.value;
    const image = resource ? await picture(resource) : standard ? await standardPicture?.(standard) : undefined;
    return image ? `<img alt="${label}" src="data:${image.mime};base64,${image.bytes.toString("base64")}">` : "";
  }
  async function draw(node: XmlElement, depth: number): Promise<string> {
    if (++sequence > 4000 || depth > 64) throw new Error("Форма слишком сложна для предпросмотра.");
    const id = sequence;
    const label = escape(caption(node));
    const pos = child(node, "Position");
    const geometry = `left:${number(value(pos, "Left"))}px;top:${number(value(pos, "Top"))}px;width:${Math.max(1, number(value(pos, "Width"), 80))}px;height:${Math.max(1, number(value(pos, "Height"), 22))}px`;
    const box = (kind: string, content: string) =>
      `<div class="control ${kind}" style="${geometry};${escape(appearance(node))}">${content}</div>`;
    switch (node.tag) {
      case "LabelDecoration":
        return box("label", label);
      case "Button":
        return box("button", `<button type="button" disabled style="${escape(appearance(node))}">${await imageTag(node, "")}${label}</button>`);
      case "InputField":
        return box("input", `<input aria-label="${label}" style="${escape(appearance(node))}" readonly>`);
      case "CheckBox":
        return box("check", `<label><input type="checkbox" aria-label="${label}" disabled>${escape(value(node, "Caption") || value(node, "Title"))}</label>`);
      case "PictureDecoration": {
        const image = await imageTag(node, label);
        const standard = child(node, "Picture")?.attributes.standardName?.value;
        return box("picture", image || `<span title="Изображение недоступно">${escape(standard ?? caption(node)) || "Изображение"}</span>`);
      }
      case "Table": {
        const headings = (child(node, "Columns")?.children ?? []).filter(visible)
          .map((column) => `<th style="width:${Math.max(24, number(value(column, "Width"), 100))}px;${escape(appearance(column, "Header", "HeaderFont"))}">${escape(value(column, "Header") || caption(column))}</th>`).join("");
        return box("table", `<div class="table-field" style="${escape(appearance(node, "Field", "TextFont"))}"><table><thead><tr>${headings}</tr></thead></table></div>`);
      }
      case "Panel":
      case "GroupBox": {
        const items = controls(node);
        const pages = items.filter((item) => item.tag === "Page");
        let body = "";
        for (const [index, page] of pages.entries()) {
          const content = await drawChildren(controls(page), depth + 1);
          const tab = `tab-${id}-${index}`;
          const pos = child(page, "Position");
          const left = number(value(pos, "Left"));
          const top = 24 + number(value(pos, "Top"));
          body += `<div class="tab"><input type="radio" name="panel-${id}" id="${tab}" ${index ? "" : "checked"}><label for="${tab}">${escape(caption(page))}</label><section class="page" style="left:${left}px;top:${top}px">${content}</section></div>`;
        }
        const direct = await drawChildren(items.filter((item) => item.tag !== "Page"), depth + 1);
        return box("panel", body + direct);
      }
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

  const items = controls(form);
  const body = await drawChildren(items, 0);
  const measure = (extent: string, offset: string, minimum: number) => Math.max(minimum, ...items.map((item) => {
    const pos = child(item, "Position");
    return number(value(pos, extent), 80) + number(value(pos, offset)) + 12;
  }));
  const width = Math.max(1, number(value(form, "Width"), measure("Width", "Left", 160)));
  const height = Math.max(1, number(value(form, "Height"), measure("Height", "Top", 80)));
  return `<!doctype html><html lang="ru"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src data:">
<style>
body{padding:16px;color:var(--vscode-editor-foreground);font:13px var(--vscode-font-family)}
h1{font-size:16px;margin:0 0 6px}p{margin:0 0 12px;color:var(--vscode-descriptionForeground)}
.form{--form-surface:#fcfaeb;--form-ink:#594815;--field-surface:#fff;--field-ink:#242927;--edge:#b3ac86;position:relative;background:var(--form-surface);color:var(--form-ink);font:11px Arial,sans-serif;overflow:hidden}
.control{position:absolute;box-sizing:border-box;overflow:hidden;font:inherit;color:inherit}
.label,.button,.check,.picture{display:flex;align-items:center}
img{max-width:100%;max-height:100%;object-fit:contain;vertical-align:middle}
button,.input input{box-sizing:border-box;width:100%;height:100%;padding:0 4px;font:inherit;color:inherit;border:1px solid var(--edge);border-radius:3px}
.input input{background:var(--field-surface);color:var(--field-ink)}
button:disabled{opacity:1;background:linear-gradient(#fff,#f8f6ea 24%,#f5f2dd 63%,#eee9ce)}
.check label{display:flex;align-items:center;gap:3px}
.check input{appearance:none;box-sizing:border-box;width:12px;height:12px;margin:0;background:#fff;border:1px solid #9a946b;border-radius:3px}
.table,.panel,.unknown{border:1px solid var(--edge)}
.table-field{height:100%;background:var(--field-surface);color:var(--field-ink)}
table{border-collapse:collapse;min-width:100%;table-layout:fixed}
th{text-align:left;font-weight:normal;padding:3px 5px;border:1px solid #c9c4a4;background:linear-gradient(#fafaf0,#ede8cc);white-space:nowrap}
.tab{display:inline-block;height:24px}.tab>input{position:absolute;opacity:0}
.tab>label{display:inline-block;padding:3px 8px;cursor:pointer;border:1px solid #c9c1a0;border-radius:5px 5px 0 0;background:#ebe6cc}
.tab>input:focus-visible+label{outline:1px solid var(--vscode-focusBorder);outline-offset:-1px}
.tab>input:checked+label{border-color:var(--edge);border-bottom-color:var(--form-surface);background:linear-gradient(#e9dbc0,#fff 20%,var(--form-surface))}
.page{display:none;position:absolute;inset:24px 0 0;overflow:hidden}.tab>input:checked~.page{display:block}
.unknown{color:var(--vscode-descriptionForeground);border-style:dashed}
</style></head><body><main>
<h1>${escape(caption(form) || "Обычная форма 1С")}</h1>
<p>Предпросмотр при сохранённом размере. Только чтение.${unsupported ? ` Упрощённо показано элементов: ${unsupported}.` : ""}</p>
<div class="form" style="width:${width}px;height:${height}px;${escape(appearance(form) || appearance(child(form, "Panel") ?? form, "Field"))}">${body}</div>
</main></body></html>`;
}
