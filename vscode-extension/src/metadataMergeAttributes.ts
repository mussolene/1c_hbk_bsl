import { externalMetadataFiles, objectMetadataDirectories } from "./managedFormMerge";

export const mergeDriverName = "onec-hbk-xml";
export const mergeDriverSetting = "onec-hbk.xmlMergeDriver";
const marker = "# 1C HBK BSL merge driver ";
const legacyMarker = "# 1C HBK BSL metadata merging";
const objectMetadataPatterns = Object.keys(objectMetadataDirectories).map((directory) => `/${directory}/*.xml`);

export function metadataMergePatterns(prefix: string): string[] {
  return [prefix ? `${prefix}/**/Ext/Form.xml` : "**/Ext/Form.xml",
    `${prefix}/Configuration.xml`, `${prefix}/Subsystems/*.xml`, `${prefix}/Subsystems/**/Subsystems/*.xml`,
    ...objectMetadataPatterns.map((pattern) => prefix + pattern),
    `${prefix}/Roles/*/Ext/Rights.xml`, ...Object.keys(externalMetadataFiles).map((file) =>
      file === "Content.xml" ? `${prefix}/ExchangePlans/*/Ext/${file}`
        : file === "Schedule.xml" ? `${prefix}/ScheduledJobs/*/Ext/${file}`
          : `${prefix}/**/Ext/${file}`)];
}

const legacyPatterns = metadataMergePatterns("").filter((pattern) => !objectMetadataPatterns.includes(pattern));

function isLegacyRule(line: string): boolean {
  const quoted = /^("(?:[^"\\]|\\.)*") -merge$/.exec(line)?.[1];
  if (!quoted) return false;
  try {
    const pattern: string = JSON.parse(quoted);
    return legacyPatterns.some((suffix) => pattern === suffix ||
      pattern.startsWith("/") && pattern.endsWith(suffix.startsWith("/") ? suffix : "/" + suffix));
  } catch {
    return false;
  }
}

export function metadataMergeAttributes(original: string, rules?: ReadonlyMap<string, readonly string[]>): string {
  const newline = original.includes("\r\n") ? "\r\n" : "\n";
  const lines = original.match(/[^\n]*\n|[^\n]+$/g) ?? [];
  const text = lines.map((line) => line.replace(/\r?\n$/, ""));
  const pending = new Map([...rules ?? []].map(([prefix, patterns]) => [marker + JSON.stringify(prefix), patterns]));
  const block = (start: string, patterns: readonly string[]): string =>
    [start, ...patterns.map((pattern) => `${JSON.stringify(pattern)} merge=${mergeDriverName}`), start + " end", ""].join(newline);
  const result: string[] = [];

  for (let index = 0; index < lines.length; index++) {
    const line = text[index];
    if (line.startsWith(marker) && !line.endsWith(" end")) {
      const end = text.indexOf(line + " end", index + 1);
      if (end < 0 || text.slice(index + 1, end).some((entry) => entry.startsWith(marker))) {
        throw new Error("Блок настроек Git для HBK повреждён.");
      }
      const replacement = pending.get(line);
      if (replacement) {
        result.push(block(line, replacement));
        pending.delete(line);
      } else if (rules) {
        result.push(...lines.slice(index, end + 1));
      }
      index = end;
      continue;
    }
    if (!rules && line === legacyMarker) {
      while (index + 1 < lines.length && isLegacyRule(text[index + 1])) index++;
      continue;
    }
    result.push(lines[index]);
  }

  let updated = result.join("");
  for (const [start, patterns] of pending) {
    if (updated && !updated.endsWith("\n")) updated += newline;
    updated += block(start, patterns);
  }
  return updated;
}
