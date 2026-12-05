// Adapted from the read-only rl/panel.html map picker: themed cards, draft
// selection, filters and one viewport per page. No training actions or state.
const TRACK_NAME_ALIASES = {
  xyy_i01: '喜羊羊 青青草原', xyy_r01: '喜羊羊 狼堡', xyy_r02: '喜羊羊 羊村',
  transformer_i01: '变形金刚 博派基地', transformer_r01: '变形金刚 惊破天逆袭',
  transformer_r02: '变形金刚 赛博坦星球之谜',
};
const TRACK_THEME_LABELS = {
  forest: '森林', desert: '沙漠', village: '城镇', ice: '冰河', tomb: '墓地', mine: '矿山', northeu: '太空',
  factory: '工厂', pirate: '海盗', fairy: '童话世界', moonhill: '月光之城', gold: '黄金文明', china: '龙行华夏',
  castle: '大城堡', nymph: '精灵', mechanic: '机械', wkc: 'WKC', brodi: '未来工厂', park: '跑跑游乐场',
  beach: '滨海大道', steam: '1920', jurassic: '侏罗纪', world: '环游世界', nemo: '像素世界', sword: '刀剑',
  god: '神之国度', abyss: '深渊之都', camelot: '亚瑟传说', olympos: '奥林匹斯', mabi: '洛奇', maple: '冒险岛',
  fengshen: '封神传说', transformer: '变形金刚', xyy: '喜羊羊', korea: '韩国',
};
const baseId = track => track.id.toLowerCase().replace(/_rvs$/, '');
const isReverse = track => track.reverse || /_rvs$/i.test(track.id);
function trackName(track) {
  const title = track.title?.trim();
  return (!title || title.toLowerCase() === track.id.toLowerCase())
    ? TRACK_NAME_ALIASES[baseId(track)] || track.id : title;
}
export function trackDisplayName(track) {
  const name = trackName(track);
  return isReverse(track) ? `[反]${name.replace(/^\[反\]\s*|[\s·]*反向\s*$/g, '').trim()}` : name;
}
export function trackCategory(track) {
  const key = baseId(track);
  const theme = /^tw_(?:facelift_)?([a-z]+)_/.exec(key)?.[1] || key.split('_')[0];
  return TRACK_THEME_LABELS[theme] || TRACK_THEME_LABELS[track.theme?.toLowerCase()] ||
    trackName(track).split(/[\s·]+/)[0] || '其他';
}
export function filterPickerTracks(tracks, { category = '全部赛道', query = '', item = true, speed = true } = {}) {
  const text = query.trim().toLowerCase();
  return tracks.filter(track => (category === '全部赛道' || trackCategory(track) === category) &&
    (track.gameType !== 'item' || item) && (track.gameType !== 'speed' || speed) &&
    (!text || `${trackName(track)} ${trackDisplayName(track)} ${track.id}`.toLowerCase().includes(text)));
}
export function pickerPageMetrics({ width, height, count, page = 0 }) {
  const mobile = width <= 700, pad = mobile ? 8 : 12, gap = mobile ? 6 : 9;
  const columns = mobile ? 2 : 4, chrome = 43, minImage = 112;
  const pageHeight = Math.max(1, height);
  const rows = Math.max(1, Math.floor((pageHeight - pad * 2 + gap) / (minImage + chrome + gap)));
  // Short windows may need smaller images so every card on the page stays reachable.
  const imageHeight = Math.max(24, Math.min(168,
    Math.floor((pageHeight - pad * 2 - (rows - 1) * gap) / rows) - chrome));
  const perPage = rows * columns, pages = Math.max(1, Math.ceil(count / perPage));
  return { page: Math.max(0, Math.min(pages - 1, page)), pages, perPage, pageHeight, imageHeight };
}

export function mountTrackPicker({ document = globalThis.document, root = document, tracks, currentTrack = '', onConfirm, bindOpener = true }) {
  document = root.ownerDocument ?? root;
  const $ = id => root.querySelector(`#${id}`);
  const cleanups = [];
  let disposed = false;
  const listen = (target, type, listener, options) => {
    target.addEventListener(type, listener, options);
    cleanups.push(() => target.removeEventListener(type, listener, options));
  };
  const dialog = $('mapPickerDialog'), list = $('mapPickerList'), opener = $('mapPickerOpen');
  const all = [...tracks].sort((a, b) => Number(isReverse(a)) - Number(isReverse(b)));
  const categories = ['全部赛道', ...new Set(all.map(trackCategory))];
  let category = '全部赛道', draft = currentTrack, page = 0, metrics;
  const element = (tag, className, text) => {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  };
  for (const name of categories) {
    const button = element('button', '', undefined);
    button.type = 'button'; button.dataset.mapCategory = name;
    button.append(element('i', '', name === '全部赛道' ? '全' : name.slice(0, 1)), name);
    button.addEventListener('click', () => { category = name; page = 0; render(); });
    $('mapPickerCategories').append(button);
  }
  let current;
  function setCurrent(id = '') {
    if (disposed) return;
    currentTrack = id;
    current = tracks.find(t => t.id.toLowerCase() === id.toLowerCase());
    $('mapCurrentName').textContent = current ? trackDisplayName(current) : id || '选择赛道';
    $('mapCurrentMeta').textContent = id ? `${current?.id || id} · 选择赛道 ▾` : '尚未加载地图 · 点击选择 ▾';
    opener.dataset.track = current?.id || id;
    opener.title = `发现 ${tracks.length} 个目录 ID，按需加载；不代表全部逐图验证。`;
    $('mapCurrentImage').hidden = !current;
    if (current) $('mapCurrentImage').src = `img/${encodeURIComponent(current.id)}`;
  }
  setCurrent(currentTrack);
  opener.disabled = !tracks.length;

  function render() {
    if (!dialog.open) return;
    const focusedTrack = list.contains(document.activeElement) ? document.activeElement.dataset.pickerTrack : null;
    const rows = filterPickerTracks(all, { category, query: $('mapPickerSearch').value,
      item: $('mapPickerItem').checked, speed: $('mapPickerSpeed').checked });
    metrics = pickerPageMetrics({ width: document.defaultView.innerWidth, height: list.clientHeight,
      count: rows.length, page });
    page = metrics.page;
    for (const button of $('mapPickerCategories').children)
      button.setAttribute('aria-pressed', String(button.dataset.mapCategory === category));
    $('mapPickerPage').textContent = `第 ${page + 1} / ${metrics.pages} 页 · ${rows.length} 条`;
    $('mapPickerConfirm').disabled = !tracks.some(t => t.id === draft);
    list.style.setProperty('--map-image-height', `${metrics.imageHeight}px`);
    const pages = element('div', 'pickerPages'), grid = element('div', 'pickerPageGrid');
    pages.style.height = `${metrics.pages * metrics.pageHeight}px`;
    grid.style.top = `${page * metrics.pageHeight}px`;
    for (const track of rows.slice(page * metrics.perPage, (page + 1) * metrics.perPage)) {
      const button = element('button', 'mapTile');
      button.type = 'button'; button.dataset.pickerTrack = track.id;
      button.setAttribute('aria-pressed', String(track.id === draft));
      button.title = `${trackDisplayName(track)}\n${track.id}\n${track.path}`;
      const art = element('span', 'mapTileImage'), image = element('img');
      image.src = `img/${encodeURIComponent(track.id)}`;
      image.alt = ''; image.loading = 'lazy'; image.draggable = false;
      image.addEventListener('error', () => { image.hidden = true; });
      art.append(image, element('span', 'mapTileKind',
        track.gameType === 'item' ? '道具' : track.gameType === 'speed' ? '竞速' : '赛道'));
      if (isReverse(track)) {
        const reverse = element('i', 'reverseMark'); reverse.setAttribute('aria-label', '反向地图'); art.append(reverse);
      }
      if (track.id === draft) {
        const check = element('span', 'mapTileSelected', '✓'); check.setAttribute('aria-hidden', 'true'); art.append(check);
      }
      const caption = element('span', 'mapTileCaption');
      caption.append(element('span', 'mapTileCode', track.id), element('span', 'mapTileName', trackDisplayName(track)));
      button.append(art, caption);
      button.addEventListener('click', () => { draft = track.id; render(); });
      grid.append(button);
    }
    if (!rows.length) grid.append(element('p', 'pickerEmpty', '没有符合的赛道，试试其他分类或关键词。'));
    pages.append(grid); list.replaceChildren(pages);
    const top = page * metrics.pageHeight;
    if (Math.abs(list.scrollTop - top) > .5) list.scrollTop = top;
    if (focusedTrack) {
      const target = [...grid.children].find(n => n.dataset.pickerTrack === focusedTrack);
      (target || list).focus({ preventScroll: true });
    }
  }
  function close() { dialog.close(); opener.focus({ preventScroll: true }); }
  function setPage(value) {
    if (!metrics) return;
    const next = Math.max(0, Math.min(metrics.pages - 1, value));
    if (next !== page) { page = next; render(); }
  }
  function open() {
    if (disposed || dialog.open) return;
    category = '全部赛道'; draft = current?.id || currentTrack; page = 0;
    $('mapPickerSearch').value = '';
    $('mapPickerItem').checked = $('mapPickerSpeed').checked = true;
    dialog.showModal(); render(); $('mapPickerSearch').focus({ preventScroll: true });
  }
  if (bindOpener) listen(opener, 'click', open);
  for (const id of ['mapPickerClose', 'mapPickerCancel']) listen($(id), 'click', close);
  listen(dialog, 'cancel', event => { event.preventDefault(); close(); });
  listen($('mapPickerConfirm'), 'click', () => {
    const choice = tracks.find(t => t.id === draft);
    if (!choice) return;
    close();
    onConfirm(choice.id);
  });
  listen($('mapPickerSearch'), 'input', () => { page = 0; render(); });
  for (const id of ['mapPickerItem', 'mapPickerSpeed'])
    listen($(id), 'change', () => { page = 0; render(); });
  listen(list, 'wheel', event => {
    if (event.ctrlKey || !event.deltaY) return;
    event.preventDefault(); setPage(page + Math.sign(event.deltaY));
  }, { passive: false });
  listen(list, 'keydown', event => {
    if (!['PageDown', 'PageUp', 'Home', 'End'].includes(event.key) || !metrics) return;
    event.preventDefault();
    setPage(event.key === 'Home' ? 0 : event.key === 'End' ? metrics.pages - 1 :
      page + (event.key === 'PageDown' ? 1 : -1));
  });
  listen(list, 'scroll', () => {
    if (dialog.open && metrics) setPage(Math.round(list.scrollTop / metrics.pageHeight));
  });
  const observer = new document.defaultView.ResizeObserver(() => { if (dialog.open) render(); });
  observer.observe(list);
  return { open, setCurrent, dispose() {
    if (disposed) return;
    disposed = true;
    if (dialog.open) dialog.close();
    for (const cleanup of cleanups.splice(0)) cleanup();
    observer.disconnect();
    list.replaceChildren(); $('mapPickerCategories').replaceChildren(); opener.disabled = true;
  } };
}
