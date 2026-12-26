// Stands in for node:test: runs a file's tests one after the other and tells the recorder which one is on.
import { finish } from "./recorder";

export const results: { name: string; error?: string }[] = [];
const all: { name: string; run: (context: unknown) => unknown }[] = [];
export let running = "";
export default function test(name: string, second: unknown, third?: unknown): void {
  all.push({ name, run: (typeof second === "function" ? second : third) as never });
}
export async function runAll(): Promise<void> {
  for (const { name, run } of all) {
    running = name;
    try { await run({}); results.push({ name }); }
    catch (error) { results.push({ name, error: String((error as Error)?.message ?? error) }); }
    await finish();
  }
}
