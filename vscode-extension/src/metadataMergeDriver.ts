import { open, readFile, rename, unlink } from "node:fs/promises";
import { comparisonKind, planManagedForm, planMetadataXml } from "./managedFormMerge";

async function merge(): Promise<number> {
  const [basePath, currentPath, incomingPath, filename] = process.argv.slice(2);
  if (!basePath || !currentPath || !incomingPath || !filename) return 1;
  const kind = comparisonKind(filename);
  if (!kind) return 1;

  const decoder = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true });
  const [base, current, incoming] = await Promise.all([basePath, currentPath, incomingPath].map(async (file) =>
    decoder.decode(await readFile(file)) || null));
  const plan = kind === "Form" ? planManagedForm(base, current, incoming) : planMetadataXml(kind, base, current, incoming);
  if (!plan.xml || plan.problems.length || plan.changes.some((change) => change.origin === "conflict")) return 1;

  const temporary = `${currentPath}.hbk-${process.pid}`;
  const output = await open(temporary, "wx", 0o600);
  try {
    try {
      await output.writeFile(plan.xml, "utf8");
    } finally {
      await output.close();
    }
    await rename(temporary, currentPath);
  } catch (error) {
    await unlink(temporary);
    throw error;
  }
  return 0;
}

void merge().then((status) => {
  process.exitCode = status;
}, () => {
  process.exitCode = 1;
});
