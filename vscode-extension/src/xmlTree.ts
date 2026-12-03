interface XmlParser {
  ondoctype: () => void;
  onopentag: (tag: { local: string; uri: string; attributes: Record<string, { value: string }> }) => void;
  ontext: (text: string) => void;
  oncdata: (text: string) => void;
  onclosetag: () => void;
  write(xml: string): XmlParser;
  close(): void;
}

const sax = require("sax") as {
  parser(strict: boolean, options: { xmlns: boolean; strictEntities: boolean }): XmlParser;
};

export interface XmlElement {
  tag: string;
  uri: string;
  attributes: Record<string, { value: string }>;
  uuid?: string;
  text: string;
  children: XmlElement[];
}

export function parseXmlTree(xml: string): XmlElement | undefined {
  const stack: XmlElement[] = [];
  let root: XmlElement | undefined;
  const parser = sax.parser(true, { xmlns: true, strictEntities: true });
  parser.ondoctype = () => { throw new Error("DTD is unsupported"); };
  parser.onopentag = ({ local, uri, attributes }) => {
    const element = { tag: local, uri, attributes, uuid: attributes.uuid?.value.toLowerCase(), text: "", children: [] };
    const parent = stack.at(-1);
    if (parent) {
      parent.children.push(element);
    } else if (!root) {
      root = element;
    }
    stack.push(element);
  };
  const appendText = (text: string): void => {
    const element = stack.at(-1);
    if (element) {
      element.text += text;
    }
  };
  parser.ontext = appendText;
  parser.oncdata = appendText;
  parser.onclosetag = () => { stack.pop(); };
  try {
    parser.write(xml).close();
    return root;
  } catch {
    return undefined;
  }
}
