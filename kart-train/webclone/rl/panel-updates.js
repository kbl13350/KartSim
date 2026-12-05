// Version notice and update-guide controls.
let updatePolls = 0;
async function loadUpdateStatus(save = false) {
  const notice = $("#updateNotice");
  try {
    if (save) updatePolls = 0;
    if (save) await postJson("/api/updates", {version_url:$("#updateUrl").value.trim()});
    const data = await get("/api/updates");
    $("#updateUrl").value = data.settings?.version_url || "";
    if (data.newer && data.status === "ready") {
      notice.innerHTML = `当前版本 ${esc(data.current)} · 最新版本 ${esc(data.latest)} · <button type="button" data-act="update-guide">查看更新步骤</button>`;
      notice.hidden = false;
    } else notice.hidden = true;
    if (data.status === "checking" && updatePolls < 10) { updatePolls += 1; setTimeout(() => loadUpdateStatus(), 1500); }
  } catch { notice.hidden = true; }
}
async function openUpdateGuide() {
  const dialog = $("#updateGuideDialog"), body = $("#updateGuideBody");
  body.textContent = "正在读取更新步骤…";
  dialog.showModal();
  try { body.textContent = (await get("/api/update-guide")).content || "暂时没有更新步骤。"; }
  catch { body.textContent = "暂时无法读取更新步骤。"; }
}
$("#updateForm").addEventListener("submit", event => { event.preventDefault(); loadUpdateStatus(true); });
loadUpdateStatus();
