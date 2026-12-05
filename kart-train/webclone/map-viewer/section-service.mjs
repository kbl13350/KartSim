// Host-independent resource and scene lifecycle contracts. No DOM or game imports.
const clone = value => structuredClone(value);
export const abortError = () => Object.assign(new Error('Map operation superseded or disposed'), { name: 'AbortError' });
function waitForResources(promise, signal) {
  return new Promise((resolve, reject) => {
    const abort = () => reject(abortError());
    signal.addEventListener('abort', abort, { once: true });
    if (signal.aborted) abort();
    promise.then(resolve, reject).finally(() => signal.removeEventListener('abort', abort));
  });
}

export function createEventHub(onListenerError = error => console.warn('Map viewer subscriber failed', error)) {
  const subscribers = new Map();
  const on = (type, listener, { signal } = {}) => {
    if (signal?.aborted) return () => {};
    if (typeof listener !== 'function') throw new TypeError('Event listener must be a function');
    const entries = subscribers.get(type) ?? new Set();
    subscribers.set(type, entries);
    const entry = { listener, off: null };
    const off = () => {
      entries.delete(entry);
      if (!entries.size) subscribers.delete(type);
      signal?.removeEventListener('abort', off);
    };
    entry.off = off; entries.add(entry);
    signal?.addEventListener('abort', off, { once: true });
    return off;
  };
  return {
    on,
    emit(type, detail = {}) {
      for (const entry of [...(subscribers.get(type) ?? []), ...(subscribers.get('*') ?? [])]) {
        try { entry.listener(clone({ ...detail, type })); }
        catch (error) { try { onListenerError(error); } catch { /* Subscribers cannot break the scene. */ } }
      }
    },
    clear() { for (const entries of [...subscribers.values()]) for (const entry of [...entries]) entry.off(); },
  };
}

export function createSharedResourceService(loadResources) {
  const entries = new Map();
  return {
    prepare({ version = 'p3553', onProgress } = {}) {
      let entry = entries.get(version);
      if (!entry) {
        entry = { state: 'loading', listeners: new Set(), progress: null, promise: null };
        entries.set(version, entry);
        const publish = event => {
          entry.progress = clone(event);
          for (const listener of entry.listeners) { try { listener(clone(event)); } catch { /* Consumer-owned callback. */ } }
        };
        entry.promise = Promise.resolve().then(() => loadResources(version, publish)).then(value => {
          entry.state = 'ready'; return value;
        }).catch(error => {
          // Failed work is retryable. A scene's cancellation never cancels shared preparation.
          entries.delete(version); throw error;
        });
      }
      if (onProgress) {
        entry.listeners.add(onProgress);
        if (entry.progress) { try { onProgress(clone(entry.progress)); } catch { /* Consumer-owned callback. */ } }
      }
      return entry.promise.finally(() => { if (onProgress) entry.listeners.delete(onProgress); });
    },
    state(version = 'p3553') { return entries.get(version)?.state ?? 'idle'; },
  };
}

export function createMapController({ resources, createSession, root, version = 'p3553', onListenerError }) {
  const events = createEventHub(onListenerError);
  let phase = 'waiting', track = null, active = null, generation = 0;
  let task, tail = Promise.resolve(), closing = false, disposePromise;
  let lastReport = { track: null, stage: 'waiting', issues: [] };
  const emit = (type, detail = {}) => events.emit(type, { track, version, ...detail });
  const unload = () => {
    if (!active) return;
    const previous = active; active = null;
    const previousTrack = previous.report().track;
    previous.dispose();
    emit('unload', { track: previousTrack });
  };
  const assertCurrent = own => {
    if (closing || own.id !== generation || own.abort.signal.aborted) throw abortError();
  };
  const api = {
    on: events.on,
    load(id) {
      if (closing) return Promise.reject(new Error('Map viewer is disposed'));
      if (typeof id !== 'string' || !id) return Promise.reject(new TypeError('A track ID is required'));
      if (phase === 'ready' && track === id) return Promise.resolve(api);
      task?.abort.abort();
      const own = task = { id: ++generation, abort: new AbortController() };
      phase = 'loading'; track = id;
      const run = tail.then(async () => {
        let session;
        try {
          assertCurrent(own); unload(); emit('loadstart');
          const shared = await waitForResources(resources.prepare({ version, onProgress: progress => {
            if (!closing && own.id === generation) emit('progress', { stage: 'resources', progress });
          } }), own.abort.signal);
          assertCurrent(own);
          session = await createSession({ root, signal: own.abort.signal,
            emit: (type, detail) => {
              // Cleanup belongs to its original scene, even after cancellation.
              if (type === 'cleanupwarning') events.emit(type, { track: id, version, ...detail });
              else if (!closing && own.id === generation) emit(type, detail);
            } });
          assertCurrent(own);
          active = session;
          await session.load({ ...shared, track: id });
          assertCurrent(own);
          phase = 'ready'; track = session.state().track ?? id; lastReport = session.report();
          emit('loadend', { sectionCount: session.state().sectionCount });
          return api;
        } catch (error) {
          const cancelled = closing || own.id !== generation || own.abort.signal.aborted;
          const report = session?.report();
          if (active === session) active = null;
          session?.dispose();
          if (cancelled) { emit('loadcancel', { track: id }); throw abortError(); }
          phase = 'error';
          lastReport = report?.issues?.length ? report : { track: id, stage: 'load', issues: [
            { code: 'MAP_LOAD_FAILED', severity: 'fatal', message: error.message, sections: [] },
          ] };
          emit('error', { message: error.message, stage: lastReport.stage ?? 'load' });
          throw error;
        }
      });
      tail = run.catch(() => {});
      return run;
    },
    clear() {
      if (closing) return disposePromise ?? Promise.resolve();
      task?.abort.abort();
      const token = ++generation;
      phase = 'clearing';
      const run = tail.then(() => {
        unload();
        if (token === generation) {
          phase = 'waiting'; track = null; lastReport = { track: null, stage: 'waiting', issues: [] };
          emit('clear');
        }
      });
      tail = run.catch(() => {});
      return run;
    },
    dispose() {
      if (disposePromise) return disposePromise;
      closing = true; ++generation; task?.abort.abort();
      disposePromise = tail.then(() => {
        unload(); phase = 'disposed'; track = null;
        lastReport = { track: null, stage: 'disposed', issues: [] };
        emit('dispose'); events.clear();
      });
      return disposePromise;
    },
    selectSection(id, options) {
      if (phase !== 'ready') return false;
      return active.selectSection(id, options);
    },
    overview(options) { if (phase === 'ready') active.overview(options); },
    focus() { if (phase === 'ready') active.focus(); },
    state() { return clone({ phase, track, version, ...(phase === 'ready' ? active.state() : { ready: false }) }); },
    snapshot(options) { return phase === 'ready' ? active.snapshot(options) : null; },
    report() { return clone(active?.report() ?? lastReport); },
    collisionSource(index) { return phase === 'ready' ? active.collisionSource(index) : null; },
  };
  return api;
}
