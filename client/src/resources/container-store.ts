import { browserFetch, type ContainerSpec, type ResourceFetch, type ResourceManifest } from "./manifest";
import { Sha256, sha256Blob } from "./sha256";

/**
 * "partial" reports range requests for reads from containers that are not
 * cached (they stay uncached): `file` is the container of the latest
 * bytes, the byte counts cover all range requests in flight together (they
 * start from zero again once none is). "failed" ends a whole download that
 * threw (or was paused), so progress displays drop it.
 */
export type DownloadPhase = "checking" | "downloading" | "ready" | "partial" | "failed";

export interface ContainerProgress {
  readonly phase: DownloadPhase;
  readonly file: string;
  readonly loadedBytes: number;
  readonly totalBytes: number;
  /** A whole-container download nobody waits for (the resource manager's low-priority jobs). */
  readonly background?: boolean;
}

// Small structural interfaces let tests substitute in-memory OPFS handles.
/** Suffix of the OPFS marker holding the SHA-256 a container copy was downloaded for. */
const VERSION_SUFFIX = ".sha256";

export interface WritableHandle {
  write(chunk: Uint8Array): Promise<void>;
  /** Moves the write position (OPFS); without it paused downloads start over. */
  seek?(position: number): Promise<void>;
  close(): Promise<void>;
  abort(): Promise<void>;
}

export interface FileHandle {
  getFile(): Promise<Blob>;
  createWritable?(options?: { keepExistingData?: boolean }): Promise<WritableHandle>;
}

/**
 * A background download stopped by pauseBackground(). The bytes it wrote
 * stay in OPFS (shorter than the container, so it does not count as
 * cached), and the next download of the container resumes after them.
 */
export class DownloadPausedError extends Error {
  override readonly name = "DownloadPausedError";
}

/**
 * The server holds another version of a container than the manifest names
 * (its size differs): the server's resources and the page are out of step.
 * Downloading again cannot help; a reload (the page out of date) or an
 * update of the server's resources can.
 */
export class ContainerMismatchError extends Error {
  override readonly name = "ContainerMismatchError";

  constructor(readonly file: string, readonly expectedBytes: number, readonly servedBytes: number) {
    super(`服务器上的 ${file} 与资源清单版本不一致：清单 ${expectedBytes} 字节，服务器 ${servedBytes} 字节。`);
  }
}

/** The ContainerMismatchError behind an error (its cause chain), if any. */
export function containerMismatch(error: unknown): ContainerMismatchError | undefined {
  for (let current = error, depth = 0; current instanceof Error && depth < 8;
    current = current.cause, depth++) {
    if (current instanceof ContainerMismatchError) return current;
  }
  return undefined;
}

export interface DirectoryHandle {
  getDirectoryHandle(name: string, options?: { create?: boolean }): Promise<DirectoryHandle>;
  getFileHandle(name: string, options?: { create?: boolean }): Promise<FileHandle>;
  removeEntry?(name: string): Promise<void>;
  /** OPFS lists its entries; stores without it check each container instead. */
  keys?(): AsyncIterable<string>;
}

export interface OpfsStorage {
  getDirectory(): Promise<DirectoryHandle>;
  estimate?(): Promise<{ quota?: number; usage?: number }>;
  persist?(): Promise<boolean>;
}

export interface ArchiveSource {
  readonly name: string;
  readonly size: number;
  arrayBuffer(): Promise<ArrayBuffer>;
  slice(start?: number, end?: number): { arrayBuffer(): Promise<ArrayBuffer> };
}

export interface ContainerStoreOptions {
  readonly manifest: ResourceManifest;
  readonly dataBaseUrl?: string;
  readonly fetcher?: ResourceFetch;
  readonly storage?: OpfsStorage;
  /** Optional user-selected Data directory; files must match size and SHA-256. */
  readonly localDirectory?: DirectoryHandle;
  readonly onProgress?: (progress: ContainerProgress) => void;
  /** A browser-specific writer can handle OPFS implementations without createWritable(). */
  readonly fallbackWriter?: (file: ContainerSpec, url: string, progress: (bytes: number) => void) => Promise<void>;
  /**
   * Read containers that are not cached with HTTP Range requests (only the
   * bytes a read needs) instead of downloading them whole first. Default
   * true; a server that answers a Range request with the whole file turns it
   * off for the session.
   */
  readonly rangeReads?: boolean;
  /** Disk for the blocks range reads keep in OPFS (default KEPT_BLOCK_BYTES). */
  readonly keptBlockBytes?: number;
}

/**
 * Range reads fetch aligned blocks of this size; the reads of one moment on
 * one container are planned together, and their missing blocks closer than
 * RANGE_MERGE_GAP blocks share a request. 32 KiB blocks bring the startup
 * reads (about 33 MiB of the 870 MiB of containers they touch) to about 40
 * MiB in 260 requests.
 */
const RANGE_BLOCK = 32 * 1024;
const RANGE_MERGE_GAP = 4;
/** Memory kept for fetched blocks (the startup prefetch is about 40 MiB); the least recently used go first. */
const RANGE_CACHE_BYTES = 96 * 1024 * 1024;
/** Containers this small download whole on the first read (one request, kept in OPFS). */
const WHOLE_CONTAINER_BYTES = 1024 * 1024;
/**
 * The blocks range reads fetch are kept in OPFS too, so the next visit (and
 * the reload after an update) reads them from disk: one file per request,
 * in this subdirectory, named `<container>.<sha256[:16]>.<first>-<last>.<written>`.
 * A container of another version keeps none of its old blocks.
 */
const KEPT_BLOCK_DIRECTORY = "blocks";
/** Disk for kept blocks (the startup reads are about 40 MiB, a race about 4 MiB of its track); the oldest written go first. */
const KEPT_BLOCK_BYTES = 256 * 1024 * 1024;
const KEPT_RUN_NAME = /^(.+)\.([\da-f]{16}|-)\.(\d+)-(\d+)\.([\da-z]+)$/;

/** Blocks first..last of a container, kept in one OPFS file. */
interface KeptRun {
  readonly name: string;
  readonly key: string;
  readonly first: number;
  readonly last: number;
  readonly bytes: number;
  readonly written: number;
  file?: Promise<Blob>;
}

const versionTag = (file: ContainerSpec) => file.sha256.slice(0, 16) || "-";
const runBytes = (file: ContainerSpec, first: number, last: number) =>
  Math.min(file.size, (last + 1) * RANGE_BLOCK) - first * RANGE_BLOCK;

/** The server sent the whole container for a Range request. */
class RangeUnsupportedError extends Error {}

class CacheUnavailableError extends Error {}

const mountFile = (file: ContainerSpec) => file.name.toLowerCase() === "aaa.pk";

interface Deferred<T> {
  readonly promise: Promise<T>;
  resolve(value: T): void;
  reject(error: unknown): void;
}

function deferred<T>(): Deferred<T> {
  let resolve!: (value: T) => void;
  let reject!: (error: unknown) => void;
  const promise = new Promise<T>((ok, fail) => { resolve = ok; reject = fail; });
  // A batch whose other block failed first has nobody left to see this one fail.
  promise.catch(() => undefined);
  return { promise, resolve, reject };
}

function defaultStorage(): OpfsStorage {
  const storage = globalThis.navigator?.storage;
  if (!storage || typeof storage.getDirectory !== "function") {
    return { async getDirectory() { throw new CacheUnavailableError("当前浏览器不支持 OPFS，无法保存游戏资源容器。"); } };
  }
  return storage as OpfsStorage;
}

function safeRange(start: number, end: number, size: number): void {
  if (!Number.isSafeInteger(start) || !Number.isSafeInteger(end) ||
      start < 0 || end < start || end > size) {
    throw new RangeError(`资源读取范围无效：${start}–${end}，容器大小 ${size}。`);
  }
}

/** Revision-isolated, lazy OPFS cache for the physical archive containers. */
export class ContainerStore {
  readonly manifest: ResourceManifest;
  private readonly baseUrl: string;
  private readonly fetcher: ResourceFetch;
  private readonly storage: OpfsStorage;
  private readonly localDirectory?: DirectoryHandle;
  private readonly onProgress?: (progress: ContainerProgress) => void;
  private readonly fallbackWriter?: ContainerStoreOptions["fallbackWriter"];
  private readonly byName: Map<string, ContainerSpec>;
  private readonly inFlight = new Map<string, Promise<Blob>>();
  /** In-flight whole downloads that nobody waits for (their progress says background). */
  private readonly backgroundLoads = new Set<string>();
  /** Stops an in-flight whole download (pauseBackground). */
  private readonly loadControllers = new Map<string, AbortController>();
  private readonly listeners = new Set<(progress: ContainerProgress) => void>();
  private directoryPromise?: Promise<DirectoryHandle>;
  private readOnly = false;
  private rangeReads: boolean;
  /** Containers known to be whole in OPFS, and the first OPFS look of the others. */
  private readonly complete = new Set<string>();
  private readonly presence = new Map<string, Promise<boolean>>();
  /** Fetched and in-flight blocks by "container#index"; the sizes of fetched ones in LRU order. */
  private readonly blocks = new Map<string, Promise<Uint8Array>>();
  private readonly blockBytes = new Map<string, number>();
  private cachedBlockBytes = 0;
  private readonly planned = new Map<string, { file: ContainerSpec; blocks: Map<number, Deferred<Uint8Array>> }>();
  private flushTimer?: ReturnType<typeof setTimeout>;
  /** The blocks kept in OPFS by container (listed once), their total size and the writes in flight. */
  private keptRuns?: Promise<Map<string, KeptRun[]>>;
  private keptIndex?: Map<string, KeptRun[]>;
  private keptBytes = 0;
  private readonly keptLimit: number;
  private readonly keptWrites = new Set<Promise<void>>();
  /** Containers whose kept blocks this visit read or wrote: the last to go beyond the limit. */
  private readonly keptUsed = new Set<string>();
  /** Range requests in flight and their bytes requested and received (the "partial" progress). */
  private rangeRequests = 0;
  private rangeRequested = 0;
  private rangeReceived = 0;

  constructor(options: ContainerStoreOptions) {
    this.manifest = options.manifest;
    this.baseUrl = (options.dataBaseUrl ?? `/${options.manifest.version}`).replace(/\/$/, "");
    this.fetcher = options.fetcher ?? browserFetch;
    this.storage = options.storage ?? defaultStorage();
    this.localDirectory = options.localDirectory;
    this.onProgress = options.onProgress;
    this.fallbackWriter = options.fallbackWriter;
    this.rangeReads = options.rangeReads ?? true;
    this.keptLimit = options.keptBlockBytes ?? KEPT_BLOCK_BYTES;
    this.byName = new Map(options.manifest.files.map(file => [file.name.toLowerCase(), file]));
  }

  list(): readonly ContainerSpec[] { return this.manifest.files; }

  /** Set to false when this session can only read resources on demand. */
  get canPersist(): boolean { return !this.readOnly; }

  spec(name: string): ContainerSpec {
    const file = this.byName.get(name.toLowerCase());
    if (!file) throw new Error(`资源清单内找不到容器 ${name}。`);
    return file;
  }

  /** Exposes the Blob-like API expected by the archive codecs. */
  source(name: string): ArchiveSource {
    const file = this.spec(name);
    return {
      name: file.name,
      size: file.size,
      arrayBuffer: () => this.readRange(file.name, 0, file.size),
      slice: (start = 0, end = file.size) => ({
        arrayBuffer: () => this.readRange(file.name, start, end),
      }),
    };
  }

  /**
   * A cached container is read from OPFS. Of one that is not, a large one
   * fetches only the blocks the read needs (HTTP Range; the blocks are kept
   * in OPFS for the next visit) and stays uncached (the resource manager
   * downloads containers whole); a small one, or a read of half a
   * container or more, downloads the container whole first.
   */
  async readRange(name: string, start: number, end: number): Promise<ArrayBuffer> {
    const file = this.spec(name);
    safeRange(start, end, file.size);
    const log = (globalThis as { __KART_READ_LOG__?: unknown }).__KART_READ_LOG__;
    if (Array.isArray(log)) log.push([file.name, start, end, performance.now()]);
    // The kept blocks are listed (and the useless ones removed) with the first read.
    if (!this.keptRuns && this.rangeReads && !this.localDirectory) void this.kept();
    if (this.readsByRange(file, start, end) && !(await this.isComplete(file))) {
      for (let attempt = 0; ; attempt++) {
        try {
          return await this.readBlocks(file, start, end);
        } catch (error) {
          if (error instanceof RangeUnsupportedError) break;
          if (attempt > 0 || error instanceof ContainerMismatchError) throw error;
        }
      }
    }
    try {
      return await this.readAvailable(file, start, end);
    } catch (error) {
      // Retry a failed mount directly once. The rest of the library cannot
      // resolve canonical paths without this small directory.
      if (!mountFile(file) || error instanceof ContainerMismatchError) throw error;
      return this.readOnline(file, start, end);
    }
  }

  private async readAvailable(file: ContainerSpec, start: number, end: number): Promise<ArrayBuffer> {
    if (this.blocks.has(file.name.toLowerCase() + "#whole") ||
        (this.readOnly && !this.localDirectory && !(await this.isComplete(file)))) {
      return this.readOnline(file, start, end);
    }
    try {
      return await this.readStored(file, start, end);
    } catch (error) {
      if (!(error instanceof CacheUnavailableError)) throw error;
      return this.readOnline(file, start, end);
    }
  }

  private async readStored(file: ContainerSpec, start: number, end: number): Promise<ArrayBuffer> {
    const blob = await this.ensure(file.name);
    try {
      return await blob.slice(start, end).arrayBuffer();
    } catch (error) {
      // A browser may evict or clear an OPFS file after getFile().
      if (!(error instanceof DOMException) || (error.name !== "NotReadableError" && error.name !== "NotFoundError"))
        throw error;
      this.forget(file.name.toLowerCase());
      try { await (await this.directory()).removeEntry?.(file.name); } catch { /* Already gone. */ }
      return (await this.ensure(file.name)).slice(start, end).arrayBuffer().catch(this.cacheFailure);
    }
  }

  /** A read can succeed without a writable cache. Share the block LRU and
   * never report a memory-only read as an offline download. */
  private async readOnline(file: ContainerSpec, start: number, end: number): Promise<ArrayBuffer> {
    if (file.size > WHOLE_CONTAINER_BYTES && !mountFile(file)) {
      if (this.rangeReads) {
        try { return await this.readBlocks(file, start, end); }
        catch (error) { if (!(error instanceof RangeUnsupportedError)) throw error; }
      }
      // A server without Range support may send hundreds of MiB. Stream
      // through it, keeping only the requested slice.
      return (await this.fetchBytes(file, start, end, true)).buffer;
    }
    const key = file.name.toLowerCase();
    const id = key + "#whole";
    let pending = this.memoryBlock(id);
    if (!pending) {
      pending = this.fetchBytes(file, 0, file.size, true).then(bytes => {
        this.keepInMemory(key, "whole", bytes.length);
        return bytes;
      }).catch(error => {
        this.blocks.delete(id);
        throw error;
      });
      this.blocks.set(id, pending);
    }
    const bytes = await pending;
    return bytes.slice(start, end).buffer;
  }

  /**
   * Fetches byte ranges ahead of their reads, all at once (the startup read
   * list, resources/startup-reads.ts): the blocks of containers read by
   * range go to the block cache; a small or mostly-read container downloads
   * whole. Cached containers are skipped; failures are left to the reads.
   */
  async prefetch(ranges: Readonly<Record<string, ReadonlyArray<readonly [number, number]>>>): Promise<void> {
    if (!this.rangeReads) return;
    const pending: Promise<unknown>[] = [];
    await Promise.all(Object.entries(ranges).map(async ([name, list]) => {
      const file = this.byName.get(name.toLowerCase());
      if (!file || !list.length || await this.isComplete(file)) return;
      const bytes = list.reduce((sum, [start, end]) => sum + Math.max(0, end - start), 0);
      if (!this.readsByRange(file, 0, bytes)) {
        if (!this.readOnly) pending.push(this.ensure(file.name));
        return;
      }
      const key = file.name.toLowerCase();
      for (const [start, end] of list) {
        if (!Number.isSafeInteger(start) || !Number.isSafeInteger(end) || start < 0 || end > file.size ||
            start >= end) continue;
        for (let index = Math.floor(start / RANGE_BLOCK); index <= Math.floor((end - 1) / RANGE_BLOCK); index++)
          pending.push(this.block(file, key, index));
      }
    }));
    await Promise.allSettled(pending);
  }

  async preload(names: Iterable<string>, concurrency = 3): Promise<void> {
    if (!Number.isSafeInteger(concurrency) || concurrency < 1) {
      throw new RangeError("预加载并发数必须是正整数。");
    }
    const files = [...new Map([...names].map(name => {
      const file = this.spec(name);
      return [file.name.toLowerCase(), file] as const;
    })).values()];
    let next = 0;
    const worker = async () => {
      while (next < files.length) {
        const file = files[next++];
        if (file) await this.ensure(file.name);
      }
    };
    await Promise.all(Array.from({ length: Math.min(concurrency, files.length) }, worker));
  }

  /** Also report progress to listener (the resource download panel); returns the removal. */
  addProgressListener(listener: (progress: ContainerProgress) => void): () => void {
    this.listeners.add(listener);
    return () => { this.listeners.delete(listener); };
  }

  /**
   * The containers whose OPFS copy is complete (length as in the manifest).
   * Containers read from the local Data directory are not in OPFS and are
   * not listed.
   */
  async cachedNames(): Promise<Set<string>> {
    const cached = new Set<string>();
    const directory = await this.directory().catch(error => {
      if (!(error instanceof CacheUnavailableError)) throw error;
      return undefined;
    });
    if (!directory) return cached;
    const check = async (file: ContainerSpec) => {
      if (await this.cachedCopy(directory, file)) cached.add(file.name);
    };
    if (directory.keys) {
      const present = new Set<string>();
      for await (const key of directory.keys()) present.add(key.toLowerCase());
      await Promise.all(this.manifest.files.filter(file => present.has(file.name.toLowerCase())).map(check));
    } else {
      await Promise.all(this.manifest.files.map(check));
    }
    return cached;
  }

  /**
   * Deletes the OPFS copy of a container (to free space); the next read
   * downloads it again. Returns whether a copy was removed.
   */
  async remove(name: string): Promise<boolean> {
    const file = this.spec(name);
    const directory = await this.directory();
    this.forget(file.name.toLowerCase());
    if (!(await this.existing(directory, file.name))) return false;
    await directory.removeEntry?.(file.name);
    await directory.removeEntry?.(file.name + VERSION_SUFFIX).catch(() => {});
    return true;
  }

  /**
   * Downloads a container whole into OPFS (or finds it there). A background
   * download reports its progress with `background` until a foreground
   * caller wants the same container.
   */
  async ensure(name: string, options: { background?: boolean } = {}): Promise<Blob> {
    const file = this.spec(name);
    const key = file.name.toLowerCase();
    let pending = this.inFlight.get(key);
    if (!pending) {
      if (options.background) this.backgroundLoads.add(key);
      this.progress("checking", file, 0);
      const controller = new AbortController();
      this.loadControllers.set(key, controller);
      pending = this.load(file, controller.signal).finally(() => {
        if (this.loadControllers.get(key) === controller) this.loadControllers.delete(key);
      });
      this.inFlight.set(key, pending);
    } else if (!options.background) {
      this.backgroundLoads.delete(key);
    }
    try {
      const blob = await pending;
      // A background load stays marked (its "ready" too) until a foreground caller asks.
      if (!this.complete.has(key)) {
        this.complete.add(key);
        this.dropBlocks(key);
        this.dropKept(key);
      }
      this.progress("ready", file, file.size);
      return blob;
    } catch (error) {
      // One "failed" per load, from the first caller to see it (still marked background or not).
      if (this.inFlight.get(key) === pending) this.progress("failed", file, 0);
      this.backgroundLoads.delete(key);
      this.inFlight.delete(key);
      throw error;
    }
  }

  /**
   * Stops the whole downloads only background callers wait for: they reject
   * with DownloadPausedError and keep what they wrote, for a later resume.
   */
  pauseBackground(): void {
    for (const key of this.backgroundLoads) this.loadControllers.get(key)?.abort();
  }

  /** Whether reads of this part of the container go by HTTP Range. */
  private readsByRange(file: ContainerSpec, start: number, end: number): boolean {
    return this.rangeReads && !this.localDirectory && file.size > WHOLE_CONTAINER_BYTES &&
      (end - start) * 2 < file.size;
  }

  /** Whether OPFS holds the whole container (looked up once, then known from downloads). */
  private isComplete(file: ContainerSpec): Promise<boolean> {
    const key = file.name.toLowerCase();
    if (this.complete.has(key)) return Promise.resolve(true);
    let check = this.presence.get(key);
    if (!check) {
      check = this.directory()
        .then(directory => this.cachedCopy(directory, file))
        .then(blob => blob !== undefined, () => false);
      this.presence.set(key, check);
    }
    return check;
  }

  /** The container is gone from OPFS (removed or cleared by the browser). */
  private forget(key: string): void {
    this.inFlight.delete(key);
    this.complete.delete(key);
    this.presence.delete(key);
  }

  private async readBlocks(file: ContainerSpec, start: number, end: number): Promise<ArrayBuffer> {
    const out = new Uint8Array(end - start);
    if (end === start) return out.buffer;
    const key = file.name.toLowerCase();
    const first = Math.floor(start / RANGE_BLOCK);
    const last = Math.floor((end - 1) / RANGE_BLOCK);
    const pending: Promise<Uint8Array>[] = [];
    for (let index = first; index <= last; index++) pending.push(this.block(file, key, index));
    const blocks = await Promise.all(pending);
    blocks.forEach((block, offset) => {
      const blockStart = (first + offset) * RANGE_BLOCK;
      const from = Math.max(start, blockStart);
      const to = Math.min(end, blockStart + block.length);
      out.set(block.subarray(from - blockStart, to - blockStart), from - start);
    });
    return out.buffer;
  }

  private memoryBlock(id: string): Promise<Uint8Array> | undefined {
    const known = this.blocks.get(id);
    if (known) {
      const bytes = this.blockBytes.get(id);
      if (bytes !== undefined) {
        this.blockBytes.delete(id);
        this.blockBytes.set(id, bytes);
      }
    }
    return known;
  }

  /** A block of a container: in memory, in flight, kept in OPFS, or planned for the next request batch. */
  private block(file: ContainerSpec, key: string, index: number): Promise<Uint8Array> {
    const id = `${key}#${index}`;
    const known = this.memoryBlock(id);
    if (known) return known;
    const wanted = deferred<Uint8Array>();
    this.blocks.set(id, wanted.promise);
    // Listed once; the reads that wait for the list still plan together (microtasks before the flush).
    if (this.keptIndex) this.keptOrPlanned(file, key, index, wanted, this.keptIndex);
    else void this.kept().then(runs => this.keptOrPlanned(file, key, index, wanted, runs));
    return wanted.promise;
  }

  private keptOrPlanned(file: ContainerSpec, key: string, index: number, wanted: Deferred<Uint8Array>,
    runs: Map<string, KeptRun[]>): void {
    const run = runs.get(key)?.find(item => item.first <= index && index <= item.last);
    if (!run) return this.plan(file, key, index, wanted);
    this.keptUsed.add(key);
    this.readKept(file, run, index).then(block => {
      wanted.resolve(block);
      this.keepInMemory(key, index, block.length);
    }, () => {
      // Gone or damaged (cleared by the browser, a write cut short): fetch it again.
      this.dropRun(run);
      this.plan(file, key, index, wanted);
    });
  }

  private plan(file: ContainerSpec, key: string, index: number, wanted: Deferred<Uint8Array>): void {
    let plan = this.planned.get(key);
    if (!plan) this.planned.set(key, plan = { file, blocks: new Map() });
    plan.blocks.set(index, wanted);
    // A macrotask gathers the reads a decoder starts together (a stage's panels and textures).
    this.flushTimer ??= setTimeout(() => this.requestPlanned(), 0);
  }

  /** Counts a block in the memory cache; the least recently used go beyond RANGE_CACHE_BYTES. */
  private keepInMemory(key: string, index: number | "whole", length: number): void {
    const id = `${key}#${index}`;
    // A container that finished downloading meanwhile keeps no blocks.
    if (this.blocks.has(id) && !this.complete.has(key)) {
      this.blockBytes.set(id, length);
      this.cachedBlockBytes += length;
    } else {
      this.blocks.delete(id);
    }
    for (const [id, size] of this.blockBytes) {
      if (this.cachedBlockBytes <= RANGE_CACHE_BYTES) break;
      this.blockBytes.delete(id);
      this.blocks.delete(id);
      this.cachedBlockBytes -= size;
    }
  }

  private requestPlanned(): void {
    this.flushTimer = undefined;
    const plans = [...this.planned.values()];
    this.planned.clear();
    for (const { file, blocks } of plans) {
      const indexes = [...blocks.keys()].sort((a, b) => a - b);
      let runStart = 0;
      for (let next = 1; next <= indexes.length; next++) {
        if (next < indexes.length && indexes[next]! - indexes[next - 1]! <= RANGE_MERGE_GAP + 1) continue;
        void this.fetchBlocks(file, indexes[runStart]!, indexes[next - 1]!, blocks);
        runStart = next;
      }
    }
  }

  /** One Range request for blocks first..last; blocks between wanted ones are kept too. */
  private async fetchBlocks(file: ContainerSpec, first: number, last: number,
    wanted: Map<number, Deferred<Uint8Array>>): Promise<void> {
    const key = file.name.toLowerCase();
    const start = first * RANGE_BLOCK;
    try {
      const bytes = await this.fetchBytes(file, start, Math.min(file.size, (last + 1) * RANGE_BLOCK));
      this.track(this.keepRun(file, key, first, last, bytes));
      for (let index = first; index <= last; index++) {
        const id = `${key}#${index}`;
        const offset = (index - first) * RANGE_BLOCK;
        const block = bytes.subarray(offset, Math.min(bytes.length, offset + RANGE_BLOCK));
        const request = wanted.get(index);
        if (request) request.resolve(block);
        else if (!this.blocks.has(id)) this.blocks.set(id, Promise.resolve(block));
        else continue;
        this.keepInMemory(key, index, block.length);
      }
    } catch (error) {
      for (let index = first; index <= last; index++) {
        const request = wanted.get(index);
        if (!request) continue;
        this.blocks.delete(`${key}#${index}`);
        request.reject(error);
      }
    }
  }

  private dropBlocks(key: string): void {
    const prefix = `${key}#`;
    for (const [id, size] of this.blockBytes) {
      if (!id.startsWith(prefix)) continue;
      this.blockBytes.delete(id);
      this.blocks.delete(id);
      this.cachedBlockBytes -= size;
    }
  }

  private async keptDirectory(): Promise<DirectoryHandle> {
    return (await this.directory()).getDirectoryHandle(KEPT_BLOCK_DIRECTORY, { create: true });
  }

  /**
   * The runs of blocks kept in OPFS, listed on the first block read. Runs
   * of a container's other version, of containers no longer listed and of
   * containers now whole in OPFS are removed.
   */
  private kept(): Promise<Map<string, KeptRun[]>> {
    return this.keptRuns ??= (async () => {
      const runs = new Map<string, KeptRun[]>();
      try {
        const directory = await this.keptDirectory();
        const stale: string[] = [];
        for await (const name of directory.keys?.() ?? []) {
          const match = KEPT_RUN_NAME.exec(name);
          const file = match ? this.byName.get(match[1]!.toLowerCase()) : undefined;
          const first = Number(match?.[3]), last = Number(match?.[4]);
          if (!match || !file || match[2] !== versionTag(file) || !(first <= last) ||
              last * RANGE_BLOCK >= file.size) {
            stale.push(name);
            continue;
          }
          const key = file.name.toLowerCase();
          let list = runs.get(key);
          if (!list) runs.set(key, list = []);
          list.push({ name, key, first, last, bytes: runBytes(file, first, last), written: parseInt(match[5]!, 36) });
          this.keptBytes += list.at(-1)!.bytes;
        }
        for (const name of stale) this.track(Promise.resolve(directory.removeEntry?.(name)));
      } catch {
        // No OPFS listing: blocks come from the network as before.
      }
      this.keptIndex = runs;
      for (const key of runs.keys()) {
        this.track(this.isComplete(this.byName.get(key)!).then(complete => { if (complete) this.dropKept(key); }));
      }
      this.trimKept();
      return runs;
    })();
  }

  private async readKept(file: ContainerSpec, run: KeptRun, index: number): Promise<Uint8Array> {
    run.file ??= this.keptDirectory().then(directory => directory.getFileHandle(run.name)).then(handle => handle.getFile());
    const blob = await run.file;
    if (blob.size !== runBytes(file, run.first, run.last)) throw new Error(`${run.name} 长度不符。`);
    const offset = (index - run.first) * RANGE_BLOCK;
    return new Uint8Array(await blob.slice(offset, Math.min(blob.size, offset + RANGE_BLOCK)).arrayBuffer());
  }

  /** Writes the blocks of one Range response to OPFS (best effort: a failed write only costs a request later). */
  private async keepRun(file: ContainerSpec, key: string, first: number, last: number, bytes: Uint8Array): Promise<void> {
    if (this.readOnly || this.keptLimit <= 0 || bytes.length !== runBytes(file, first, last)) return;
    const runs = await this.kept();
    if (this.complete.has(key)) return;
    const written = Date.now();
    const name = `${file.name}.${versionTag(file)}.${first}-${last}.${written.toString(36)}`;
    let directory: DirectoryHandle | undefined;
    try {
      directory = await this.keptDirectory();
      const handle = await directory.getFileHandle(name, { create: true });
      if (!handle.createWritable) throw new Error("no createWritable");
      const writable = await handle.createWritable();
      try {
        await writable.write(bytes);
        await writable.close();
      } catch (error) {
        await writable.abort().catch(() => {});
        throw error;
      }
    } catch {
      await directory?.removeEntry?.(name).catch(() => {});
      return;
    }
    let list = runs.get(key);
    if (!list) runs.set(key, list = []);
    list.push({ name, key, first, last, bytes: bytes.length, written });
    this.keptBytes += bytes.length;
    this.keptUsed.add(key);
    // Finished downloading whole while this was written.
    if (this.complete.has(key)) this.dropKept(key);
    this.trimKept();
  }

  private dropRun(run: KeptRun): void {
    const list = this.keptIndex?.get(run.key);
    const at = list?.indexOf(run) ?? -1;
    if (at < 0) return;
    list!.splice(at, 1);
    if (!list!.length) this.keptIndex!.delete(run.key);
    this.keptBytes -= run.bytes;
    this.track(this.keptDirectory().then(directory => directory.removeEntry?.(run.name)));
  }

  /** A container now whole in OPFS needs none of its kept blocks. */
  private dropKept(key: string): void {
    for (const run of [...this.keptIndex?.get(key) ?? []]) this.dropRun(run);
  }

  /**
   * Beyond the limit runs go until a quarter of the limit is free: first
   * those of containers this visit has not read (a track raced long ago),
   * oldest written first; the startup's, read on every visit, go last.
   */
  private trimKept(limit = this.keptLimit): void {
    if (!this.keptIndex || this.keptBytes <= limit) return;
    const used = (run: KeptRun) => this.keptUsed.has(run.key) ? 1 : 0;
    const order = [...this.keptIndex.values()].flat().sort((a, b) => used(a) - used(b) || a.written - b.written);
    for (const run of order) {
      if (this.keptBytes <= limit * 0.75) break;
      this.dropRun(run);
    }
  }

  private track(work: Promise<unknown>): void {
    const done = work.then(() => {}, () => {});
    this.keptWrites.add(done);
    void done.then(() => this.keptWrites.delete(done));
  }

  /** Resolves when the kept-block writes and removals started so far are done. */
  async keptBlocksSettled(): Promise<void> {
    while (this.keptWrites.size) await Promise.allSettled([...this.keptWrites]);
  }

  private async fetchBytes(file: ContainerSpec, start: number, end: number, whole = false): Promise<Uint8Array<ArrayBuffer>> {
    const response = await this.fetcher(this.url(file), {
      cache: "no-store",
      headers: whole ? undefined : { Range: `bytes=${start}-${end - 1}` },
    });
    if (!whole && response.status === 200) {
      // The server ignores Range: read containers whole from now on.
      this.rangeReads = false;
      await response.body?.cancel().catch(() => undefined);
      throw new RangeUnsupportedError(`${file.name} 不支持分段读取。`);
    }
    if (response.status !== (whole ? 200 : 206) || !response.body) {
      await response.body?.cancel().catch(() => undefined);
      throw new Error(`${file.name} ${whole ? "完整" : "分段"}读取失败：HTTP ${response.status}。`);
    }
    if (whole && !response.headers.has("content-encoding")) {
      const length = Number(response.headers.get("content-length") ?? file.size);
      if (length !== file.size) {
        await response.body.cancel().catch(() => undefined);
        throw new ContainerMismatchError(file.name, file.size, length);
      }
    }
    // Cross-origin servers may not expose Content-Range; the length check below still holds.
    const range = whole ? null : response.headers.get("content-range");
    const parts = range === null ? undefined : /^bytes (\d+)-(\d+)\/(\d+|\*)$/i.exec(range.trim());
    if (parts && parts[3] !== "*" && Number(parts[3]) !== file.size) {
      await response.body.cancel().catch(() => undefined);
      throw new ContainerMismatchError(file.name, file.size, Number(parts[3]));
    }
    if (range !== null && (!parts || Number(parts[1]) !== start || Number(parts[2]) !== end - 1)) {
      await response.body.cancel().catch(() => undefined);
      throw new Error(`${file.name} 分段读取范围不符：请求 ${start}-${end - 1}/${file.size}，响应 ${range}。`);
    }
    const bytes = new Uint8Array(end - start);
    const expected = whole ? file.size : bytes.length;
    const skip = whole ? start : 0;
    const hash = whole && file.sha256 ? new Sha256() : undefined;
    const reader = response.body.getReader();
    let loaded = 0;
    this.rangeRequests++;
    this.rangeRequested += expected;
    this.partial(file);
    try {
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        if (loaded + value.byteLength > expected) {
          await reader.cancel().catch(() => undefined);
          throw new Error(`${file.name} 响应长度超过请求范围。`);
        }
        hash?.update(value);
        if (expected === bytes.length) bytes.set(value, loaded);
        else {
          const from = Math.max(loaded, skip);
          const to = Math.min(loaded + value.byteLength, skip + bytes.length);
          if (to > from) bytes.set(value.subarray(from - loaded, to - loaded), from - skip);
        }
        loaded += value.byteLength;
        this.rangeReceived += value.byteLength;
        this.partial(file);
      }
    } finally {
      reader.releaseLock();
      // A failed request leaves the totals; the last one to finish starts them over.
      this.rangeRequested -= expected - loaded;
      if (--this.rangeRequests === 0) {
        this.partial(file);
        this.rangeRequested = 0;
        this.rangeReceived = 0;
      }
    }
    if (loaded !== expected) {
      throw new Error(`${file.name} 读取长度不匹配：请求 ${expected}，收到 ${loaded}。`);
    }
    if (hash && hash.hex() !== file.sha256) throw new Error(`${file.name} 内容校验失败。`);
    return bytes;
  }

  /**
   * The container's URL names its version, so a cache between here and the
   * server (a CDN, a proxy) never answers with the copy of an older build.
   */
  private url(file: ContainerSpec): string {
    return `${this.baseUrl}/${encodeURIComponent(file.name)}?v=${file.sha256.slice(0, 16)}`;
  }

  /** Translate storage failures only at OPFS boundaries. Network and
   * version errors must still surface as such. */
  private readonly cacheFailure = (error: unknown): never => {
    if (!(error instanceof DOMException && error.name === "QuotaExceededError")) this.readOnly = true;
    throw new CacheUnavailableError("浏览器无法使用游戏资源缓存。", { cause: error });
  };

  private async directory(): Promise<DirectoryHandle> {
    if (!this.directoryPromise) {
      this.directoryPromise = (async () => {
        try { await this.storage.persist?.(); } catch { /* Best effort. */ }
        const root = await this.storage.getDirectory();
        return root.getDirectoryHandle(`${this.manifest.version}-${this.manifest.revision}`, { create: true });
      })().catch(this.cacheFailure);
    }
    return this.directoryPromise;
  }

  private async load(file: ContainerSpec, signal?: AbortSignal): Promise<Blob> {
    const directory = await this.directory().catch(error => {
      if (!this.localDirectory) throw error;
      return undefined;
    });
    const cached = directory && await this.cachedCopy(directory, file).catch(this.cacheFailure);
    if (cached) return cached;
    const local = await this.validLocalFile(file);
    if (local) return local;

    if (!directory || this.readOnly) throw new CacheUnavailableError("浏览器无法写入游戏资源缓存。");
    await this.checkSpace(file.size);
    const url = this.url(file);
    if (this.fallbackWriter) {
      const handle = await directory.getFileHandle(file.name, { create: true }).catch(this.cacheFailure);
      if (!handle.createWritable) {
        await this.fallbackWriter(file, url, bytes => this.progress("downloading", file, bytes));
        await this.writeVersion(directory, file).catch(this.cacheFailure);
      } else {
        await this.download(directory, file, url, signal);
      }
    } else {
      await this.download(directory, file, url, signal);
    }
    const written = await this.existing(directory, file.name).catch(this.cacheFailure);
    if (written?.size !== file.size) {
      throw new Error(`${file.name} OPFS 长度不匹配。`);
    }
    if (mountFile(file) && file.sha256 && await sha256Blob(written) !== file.sha256)
      throw new Error(`${file.name} 内容校验失败。`);
    return written;
  }

  private async existing(directory: DirectoryHandle, name: string): Promise<Blob | undefined> {
    try { return await (await directory.getFileHandle(name)).getFile(); }
    catch (error) {
      if (error instanceof DOMException && error.name === "NotFoundError") return undefined;
      throw error;
    }
  }

  /**
   * The OPFS copy of a container when it is whole and of this manifest's
   * version. Its `<name>.sha256` marker names the hash it was downloaded for:
   * a container replaced in the mirror under the same revision (a generated
   * track rebuilt) is downloaded again instead of being trusted by length.
   * A copy without a marker (cached before markers existed) goes by length.
   */
  private async cachedCopy(directory: DirectoryHandle, file: ContainerSpec): Promise<Blob | undefined> {
    const blob = await this.existing(directory, file.name);
    if (blob?.size !== file.size) return undefined;
    const version = await this.version(directory, file.name);
    if (version !== undefined && version !== file.sha256) return undefined;
    // A matching marker only records the expected version, not the bytes on disk.
    if (mountFile(file) && file.sha256 && await sha256Blob(blob) !== file.sha256) return undefined;
    return blob;
  }

  private async version(directory: DirectoryHandle, name: string): Promise<string | undefined> {
    const marker = await this.existing(directory, name + VERSION_SUFFIX).catch(() => undefined);
    return marker ? (await marker.text()).trim() : undefined;
  }

  private async writeVersion(directory: DirectoryHandle, file: ContainerSpec): Promise<void> {
    const handle = await directory.getFileHandle(file.name + VERSION_SUFFIX, { create: true });
    if (!handle.createWritable) return;
    const writable = await handle.createWritable();
    await writable.write(new TextEncoder().encode(file.sha256));
    await writable.close();
  }

  private async validLocalFile(file: ContainerSpec): Promise<Blob | undefined> {
    if (!this.localDirectory) return undefined;
    try {
      const blob = await (await this.localDirectory.getFileHandle(file.name)).getFile();
      if (blob.size !== file.size) return undefined;
      return (await sha256Blob(blob)) === file.sha256 ? blob : undefined;
    } catch {
      // Missing files and lost directory permissions both fall back to OPFS.
      return undefined;
    }
  }

  private async checkSpace(requiredBytes: number): Promise<void> {
    if (!this.storage.estimate) return;
    const { quota, usage } = await this.storage.estimate().catch(this.cacheFailure);
    if (typeof quota !== "number" || typeof usage !== "number" ||
        !Number.isFinite(quota) || !Number.isFinite(usage)) {
      throw new CacheUnavailableError("浏览器未提供有效存储配额，无法确认容器可写入 OPFS。");
    }
    if (Math.max(0, quota - usage) < requiredBytes && this.keptBytes > 0) {
      // Whole containers come before kept blocks: free their space and look again.
      this.trimKept(0);
      await this.keptBlocksSettled();
      return this.checkSpace(requiredBytes);
    }
    if (Math.max(0, quota - usage) < requiredBytes) {
      throw new CacheUnavailableError(`OPFS 空间不足：需要 ${requiredBytes} 字节，可用 ${Math.max(0, quota - usage)} 字节。`);
    }
  }

  private async download(directory: DirectoryHandle, file: ContainerSpec, url: string,
    signal?: AbortSignal): Promise<void> {
    const handle = await directory.getFileHandle(file.name, { create: true }).catch(this.cacheFailure);
    if (!handle.createWritable) {
      this.readOnly = true;
      throw new CacheUnavailableError("当前浏览器不支持写入游戏资源缓存。");
    }
    // A paused download (a shorter copy) resumes after the bytes it kept,
    // when it was paused on this very version of the container.
    const kept = this.rangeReads ? (await handle.getFile().catch(this.cacheFailure)).size : 0;
    const resume = kept > 0 && kept < file.size &&
      await this.version(directory, file.name).catch(this.cacheFailure) === file.sha256;
    let response: Response;
    try {
      response = await this.fetcher(url, {
        cache: "no-store", signal,
        ...(resume ? { headers: { Range: `bytes=${kept}-` } } : {}),
        // A background download yields the connection to the reads pages wait for.
        ...(this.backgroundLoads.has(file.name.toLowerCase()) ? { priority: "low" as const } : {}),
      });
    } catch (error) {
      if (signal?.aborted) throw new DownloadPausedError(`${file.name} 后台下载已暂停。`);
      throw error;
    }
    const range = response.headers.get("content-range");
    const served = response.status === 206 ? Number(/\/(\d+)\s*$/.exec(range ?? "")?.[1] ?? file.size)
      : response.status === 200 && !response.headers.get("content-encoding")
        ? Number(response.headers.get("content-length") ?? file.size) : file.size;
    if (served !== file.size) {
      await response.body?.cancel().catch(() => undefined);
      throw new ContainerMismatchError(file.name, file.size, served);
    }
    const appending = resume && response.status === 206 &&
      (range === null || range.trim() === `bytes ${kept}-${file.size - 1}/${file.size}`);
    if ((response.status !== 200 && !appending) || !response.body) {
      await response.body?.cancel().catch(() => undefined);
      throw new Error(`${file.name} 完整读取失败：HTTP ${response.status}。`);
    }
    let writable: WritableHandle;
    try {
      if (!appending) await this.writeVersion(directory, file);
      writable = await handle.createWritable(appending ? { keepExistingData: true } : undefined);
    } catch (error) {
      await response.body.cancel().catch(() => undefined);
      return this.cacheFailure(error);
    }
    if (appending && !writable.seek) {
      // This OPFS cannot append: drop the partial copy and download it whole.
      await writable.abort().catch(() => {});
      await response.body.cancel().catch(() => undefined);
      await directory.removeEntry?.(file.name).catch(() => {});
      return this.download(directory, file, url, signal);
    }
    const reader = response.body.getReader();
    let bytes = appending ? kept : 0;
    try {
      if (appending) await writable.seek!(kept).catch(this.cacheFailure);
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        if (bytes + value.byteLength > file.size) {
          throw new Error(`${file.name} 响应长度超过资源清单。`);
        }
        await writable.write(value).catch(this.cacheFailure);
        bytes += value.byteLength;
        this.progress("downloading", file, bytes);
      }
      if (bytes !== file.size) {
        throw new Error(`${file.name} 完整读取长度不匹配：manifest=${file.size}，response=${bytes}。`);
      }
      await writable.close().catch(this.cacheFailure);
    } catch (error) {
      if (signal?.aborted) {
        // Paused: keep what arrived for the resume.
        await writable.close().catch(() => {});
        throw new DownloadPausedError(`${file.name} 后台下载已暂停。`);
      }
      await reader.cancel().catch(() => {});
      await writable.abort().catch(() => {});
      await directory.removeEntry?.(file.name).catch(() => {});
      throw error;
    } finally {
      reader.releaseLock();
    }
  }

  private progress(phase: DownloadPhase, file: ContainerSpec, loadedBytes: number): void {
    const background = this.backgroundLoads.has(file.name.toLowerCase());
    this.emit({ phase, file: file.name, loadedBytes, totalBytes: file.size, ...(background ? { background } : {}) });
  }

  private partial(file: ContainerSpec): void {
    this.emit({ phase: "partial", file: file.name, loadedBytes: this.rangeReceived, totalBytes: this.rangeRequested });
  }

  private emit(progress: ContainerProgress): void {
    this.onProgress?.(progress);
    for (const listener of this.listeners) {
      try { listener(progress); } catch (error) { console.warn(error); }
    }
  }
}
