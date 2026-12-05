// Local replay library and its simplified in-panel player.
function replayTrackName(item) {
  return item?.track?.name || item?.track?.id || item?.name || "未知赛道";
}

function replayKartName(item) {
  return item?.kart?.name || (item?.kart?.id != null ? `车型 ${item.kart.id}` : "未知车型");
}

function replayResultText(item) {
  const finish = Number(item.raceMs);
  const duration = Number(item.durationSeconds ?? item.seconds);
  const distance = Number(item.distance);
  if (item.finished !== false && Number.isFinite(finish)) return `完赛 ${raceTime(finish / 1000)}`;
  if (item.finished !== false && !item.outcome && Number.isFinite(duration)) return `完赛 ${raceTime(duration)}`;
  return `未完赛${Number.isFinite(duration) ? ` · 录制 ${raceTime(duration)}` : ""}${Number.isFinite(distance) ? ` · 最远 ${Math.round(distance)} 米` : ""}`;
}

function renderReplayList() {
  const list = $("#replayList");
  if (!list) return;
  if (S.replaysLoading && !S.replaysLoaded) {
    put("replayList", '<p class="dim" role="status">正在读取本机回放…</p>');
    return;
  }
  if (S.replayError) {
    put("replayList", `<div class="replayEmpty"><b>无法读取回放列表</b><p>${esc(S.replayError)}</p><button type="button" class="small" data-act="replays-refresh">重试</button></div>`);
    return;
  }
  if (!S.replays.length) {
    put("replayList", '<div class="replayEmpty"><b>还没有回放</b><p>把 kart-race 格式的 JSON 文件放进项目的 <code>webclone/local/replays</code> 文件夹，再点刷新。</p></div>');
    return;
  }
  put("replayList", S.replays.map(item => {
    const name = esc(item.name);
    if (item.error) {
      return `<article class="replayItem bad"><div class="replayText"><b>${name}</b><span>文件无法播放：${esc(item.error)}</span></div><div class="replayActions"><span class="dim">请检查文件</span><button type="button" class="small danger" data-act="replay-delete" data-replay="${esc(item.id)}">删除</button></div></article>`;
    }
    const track = replayTrackName(item), kart = replayKartName(item);
    return `<article class="replayItem">
      <div class="replayText">
        <b>${name}</b>
        <span>${esc(track)} · ${esc(kart)} · ${Number(item.participants) || 0} 位车手 · ${Number(item.laps) || 0} 圈 · ${replayResultText(item)}</span>
      </div>
      <div class="replayActions">
        <button type="button" class="small primary" data-act="replay-open" data-replay="${esc(item.id)}">观看</button>
        <button type="button" class="small danger" data-act="replay-delete" data-replay="${esc(item.id)}">删除</button>
      </div>
    </article>`;
  }).join(""));
}

async function loadReplays(force = false) {
  if (S.replaysLoading) return;
  if (S.replaysLoaded && !force) {
    renderReplayList();
    return;
  }
  S.replaysLoading = true;
  S.replayError = "";
  renderReplayList();
  try {
    const data = await get("/api/replays");
    S.replays = Array.isArray(data.replays) ? data.replays : [];
    S.replaysLoaded = true;
  } catch (error) {
    S.replayError = error.message || String(error);
  } finally {
    S.replaysLoading = false;
    renderReplayList();
  }
}

function openReplay(id) {
  const item = S.replays.find(row => row.id === id);
  if (!item || item.error) return;
  S.replayOpen = id;
  $("#replayDialogTitle").textContent = `${replayTrackName(item)} · ${replayResultText(item)}`;
  const distance = Number(item.distance);
  $("#replayDialogMeta").textContent = `${item.name} · ${replayKartName(item)} · ${Number(item.participants) || 0} 位车手 · ${Number(item.laps) || 0} 圈${item.finished === false && Number.isFinite(distance) ? ` · 最远 ${Math.round(distance)} 米` : ""}`;
  $("#replayFullLink").href = `/race/?id=${encodeURIComponent(id)}`;
  $("#replayFrame").src = `/race/?id=${encodeURIComponent(id)}&embed=1`;
  $("#replayDialog").showModal();
}

async function deleteReplay(id) {
  const item = S.replays.find(row => row.id === id);
  if (!item) return;
  const merged = item.source === "dual-ksv" ? "\n对应的合并 KSV 副本也会一并删除。" : "";
  if (!confirm(`确定删除录像“${item.name}”吗？删除后不能恢复。${merged}`)) return;
  try {
    const result = await postJson("/api/replay-delete", { id });
    if (S.replayOpen === id) closeReplay();
    S.replays = S.replays.filter(row => row.id !== id);
    S.replayError = "";
    if (S.spectateResult?.replay?.id === id) {
      S.spectateResult = null;
      renderSpectatePage();
    }
    renderReplayList();
    note(true, `已删除录像：${result.name || item.name}${result.mergedKsvDeleted ? "，合并 KSV 副本也已清理。" : ""}`);
  } catch (error) {
    note(false, "删除录像失败：" + (error.message || String(error)));
  }
}

function closeReplay() {
  const dialog = $("#replayDialog");
  if (!dialog?.open) return;
  $("#replayFrame").src = "about:blank";
  dialog.close();
  S.replayOpen = null;
}

function openMaps() {
  window.open("/maps/", "_blank", "noopener");
}

$("#replayDialog").addEventListener("cancel", event => {
  event.preventDefault();
  closeReplay();
});
