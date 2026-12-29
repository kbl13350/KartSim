import type { AIRunResult } from "./ai-runs-api";

export interface PendingAIResult { key: string; owner: string; id: number; result: AIRunResult; replay?: Uint8Array }
const memory = new Map<string, PendingAIResult>();
let database: Promise<IDBDatabase> | undefined;
function db(): Promise<IDBDatabase> {
  return database ??= new Promise((resolve, reject) => {
    const open = indexedDB.open("kartsim-ai-results", 1);
    open.onupgradeneeded = () => open.result.createObjectStore("pending", { keyPath: "key" });
    open.onerror = () => { database = undefined; reject(open.error); };
    open.onsuccess = () => resolve(open.result);
  });
}
async function transaction<T>(mode: IDBTransactionMode, operation: (store: IDBObjectStore) => IDBRequest<T>): Promise<T> {
  const database = await db();
  return new Promise((resolve, reject) => {
    const tx = database.transaction("pending", mode), request = operation(tx.objectStore("pending"));
    tx.oncomplete = () => resolve(request.result);
    tx.onabort = tx.onerror = () => reject(tx.error ?? new Error("本地录像缓存失败。"));
  });
}
export async function retainAIResult(entry: PendingAIResult): Promise<void> {
  memory.set(entry.key, entry);
  await transaction("readwrite", store => store.put(entry));
}
export async function pendingAIResults(owner: string): Promise<PendingAIResult[]> {
  try {
    const entries = await transaction("readonly", store => store.getAll()) as PendingAIResult[];
    for (const entry of entries) if (!memory.has(entry.key)) memory.set(entry.key, entry);
  } catch { /* A disabled IndexedDB still retains this page's finished run. */ }
  return [...memory.values()].filter(entry => entry.owner === owner);
}
export async function forgetAIResult(key: string): Promise<void> {
  try { await transaction("readwrite", store => store.delete(key)); } catch { /* Retry is idempotent. */ }
  // A pending list read started before the delete can still return this run. Clear memory after it completes.
  memory.delete(key);
}
