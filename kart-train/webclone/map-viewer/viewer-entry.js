// Small page shell. Shared discovery starts at idle; scene code starts on selection.
import { mountTrackPicker, mapResources, createMapViewer } from './map-viewer.mjs';

const $ = id => document.getElementById(id);
const requestedTrack = new URLSearchParams(location.search).get('track') || '';
// An explicit trial link can opt in; ordinary entry retains the original mode.
$('walls').checked = new URLSearchParams(location.search).get('walls') === '1';
$('walls').addEventListener('change', () => {
  const url = new URL(location.href);
  if ($('walls').checked) url.searchParams.set('walls', '1'); else url.searchParams.delete('walls');
  history.replaceState(null, '', url);
});
let sharedPromise, shared, picker, controller, request = 0, viewerStarted = false;
let phase = 'waiting', resourceState = 'idle', selectedTrack = null, startupError = null;
window.__sectionViewerStartup = () => ({ phase, resources: resourceState, track: selectedTrack,
  catalogReady: !!shared, catalogCount: shared?.catalog.tracks.length ?? 0, viewerStarted, error: startupError });

function prepareShared() {
  if (sharedPromise) return sharedPromise;
  resourceState = 'loading'; startupError = null;
  $('load-detail').textContent = '正在准备公共资源和地图目录，尚未加载地图…';
  $('diagnostics-summary').textContent = '公共资源 · 正在准备地图目录…';
  sharedPromise = mapResources.prepare({ onProgress: event => {
    if (!event.background && !viewerStarted)
      $('load-detail').textContent = `准备公共资源：${event.file} · ${(event.loadedBytes / 1048576).toFixed(1)} MB`;
  } }).then(result => {
    shared = result; resourceState = 'ready';
    picker = mountTrackPicker({ document, tracks: shared.catalog.tracks, currentTrack: requestedTrack,
      bindOpener: false, onConfirm: selectTrack });
    $('diagnostics-summary').textContent = `地图目录 · ${shared.catalog.tracks.length} 个可选 ID · 尚未加载地图`;
    if (!viewerStarted) {
      phase = 'waiting';
      $('load-title').textContent = '请选择要查看的赛道';
      $('load-detail').textContent = '地图目录已就绪。确认选图后再加载场景、路线分段和拓扑。';
      $('choose-map').textContent = '选择赛道';
    }
    return shared;
  }).catch(error => {
    sharedPromise = null; resourceState = 'error'; startupError = error.message;
    if (!viewerStarted) {
      $('load-title').textContent = '地图目录准备失败';
      $('load-detail').textContent = `${error.message}；点击选择赛道可重试。`;
      $('diagnostics-summary').textContent = '公共资源准备失败 · 可重试';
      $('choose-map').textContent = '重试并选择赛道';
    }
    throw error;
  });
  return sharedPromise;
}

async function openPicker() {
  try { await prepareShared(); picker.open(); }
  catch { /* The page already displays the preparation error and retry action. */ }
}

async function selectTrack(id) {
  if (controller?.state().phase === 'ready' && controller.state().track === id) return;
  const own = ++request;
  viewerStarted = true; selectedTrack = id; phase = 'loading'; startupError = null;
  delete window.__sectionViewer;
  delete window.__sectionViewerError;
  picker.setCurrent(id);
  const url = new URL(location.href);
  url.searchParams.set('track', id);
  history.replaceState(null, '', url);
  $('loading').classList.remove('waiting', 'error');
  $('choose-map').hidden = true;
  $('load-title').textContent = `正在准备 ${id}`;
  $('load-detail').textContent = '加载 3D 查看代码与所选地图…';
  try {
    if (!controller) {
      controller = createMapViewer();
      window.__sectionViewerReport = () => controller.report();
      controller.on('loadstart', event => {
        $('loading').hidden = false;
        $('loading').classList.remove('waiting', 'error');
        $('choose-map').hidden = true;
        $('load-title').textContent = `正在准备 ${event.track}`;
      });
    }
    await controller.load(id);
    if (own !== request) return;
    phase = 'ready';
    document.title = `${id} · 3D 分段查看器`;
    window.__sectionViewer = Object.freeze({
      state: () => controller.state(), snapshot: options => controller.snapshot(options),
      report: () => controller.report(), collisionSource: index => controller.collisionSource(index),
      catalog: () => structuredClone(shared.catalog),
    });
  } catch (error) {
    if (own !== request || error.name === 'AbortError') return;
    phase = 'error'; startupError = error.message;
    window.__sectionViewerError = error.message;
    $('loading').hidden = false;
    $('loading').classList.add('error');
    $('load-title').textContent = '3D 赛道载入失败';
    $('load-detail').textContent = error.message;
    $('choose-map').hidden = false;
    $('choose-map').textContent = '选择其他赛道';
    const report = controller?.report();
    $('diagnostics-summary').textContent = '加载诊断 · 载入错误';
    $('diagnostics-list').replaceChildren(...(report?.issues ?? []).map(issue => {
      const item = document.createElement('li'); item.textContent = `[${issue.code}] ${issue.message}`; return item;
    }));
  }
}

window.addEventListener('pagehide', event => {
  if (event.persisted) return; // A back/forward-cache entry resumes this same host.
  ++request; picker?.dispose(); controller?.dispose();
});

$('mapPickerOpen').disabled = false;
$('mapPickerOpen').addEventListener('click', openPicker);
$('choose-map').addEventListener('click', openPicker);
if (requestedTrack) {
  // A URL naming a track is an explicit selection; bare / never uses the API default.
  phase = 'preparing';
  $('loading').classList.remove('waiting');
  $('load-title').textContent = `正在准备 ${requestedTrack}`;
  prepareShared().then(() => selectTrack(requestedTrack)).catch(() => {
    phase = 'error'; $('loading').classList.add('waiting');
  });
} else if ('requestIdleCallback' in window) {
  window.requestIdleCallback(() => { prepareShared().catch(() => {}); }, { timeout: 2000 });
} else {
  // Fallback for browsers without requestIdleCallback, after the shell can paint.
  setTimeout(() => { prepareShared().catch(() => {}); }, 250);
}
