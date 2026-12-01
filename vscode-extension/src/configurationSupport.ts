export type SupportRule = "locked" | "editable" | "cancelled" | "unsupported" | "unknown" | "mixed";

export const supportDescriptions: Record<SupportRule, string> = {
  locked: "Под замком",
  editable: "Редактируется с поддержкой",
  cancelled: "Снят с поддержки",
  unsupported: "Без поддержки",
  unknown: "Правило поддержки неизвестно",
  mixed: "Разные правила поддержки",
};

const ruleCodes: readonly SupportRule[] = ["locked", "editable", "cancelled", "unsupported", "unknown"];
const uuid = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;

/** Read the version 6 support export. Return no rules for an incomplete or unrecognized file. */
export function parseConfigurationSupport(bytes: Uint8Array): ReadonlyMap<string, SupportRule> | undefined {
  try {
    const source = new TextDecoder("utf-8", { fatal: true }).decode(bytes).trim();
    if (!source.startsWith("{") || !source.endsWith("}")) return;
    const data = source.slice(1, -1).trimEnd();
    const lexer = /\s*(?:"((?:[^"]|"")*)"|([^{}\s,"]+))\s*(,|$)/y;
    const token = (): string => {
      const match = lexer.exec(data);
      if (!match) throw new Error("Invalid support token");
      return match[1]?.replace(/""/g, '"') ?? match[2];
    };
    const count = (maximum: number): number => {
      const value = token();
      const number = Number(value);
      if (!/^\d+$/.test(value) || !Number.isSafeInteger(number) || number > maximum) {
        throw new Error("Invalid support count");
      }
      return number;
    };

    if (token() !== "6" || !/^[01]$/.test(token())) return;
    const suppliers = count(data.length);
    const rules = new Map<string, SupportRule>();
    for (let section = 0; section < suppliers; section++) {
      // Additional sections have two flags before their headers.
      if (section && (!/^[01]$/.test(token()) || !/^[01]$/.test(token()))) return;
      if (!uuid.test(token()) || !/^[01]$/.test(token()) || !uuid.test(token())) return;
      const version = token();
      const vendor = token();
      const name = token();
      if (!version || !vendor || !name) return;
      const entries = count(Math.floor((data.length - lexer.lastIndex) / 77));
      for (let index = 0; index < entries; index++) {
        const code = token();
        const mode = token();
        const localId = token().toLowerCase();
        const vendorId = token();
        if (!/^[0-4]$/.test(code) || !/^(?:-1|[012])$/.test(mode) || !uuid.test(localId) || !uuid.test(vendorId)) return;
        const rule = ruleCodes[Number(code)];
        const previous = rules.get(localId);
        rules.set(localId, previous && previous !== rule ? "mixed" : rule);
      }
    }

    while (lexer.lastIndex < data.length) {
      if (!/^[01]$/.test(token())) return;
    }
    return rules;
  } catch {
    return undefined;
  }
}
