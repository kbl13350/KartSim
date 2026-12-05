// Global offline appearance controls.
let appearanceBusy = false;
function appearanceLock(locked) {
  for (const field of document.querySelectorAll("[data-appearance], [data-appearance-text]")) field.disabled = locked;
  $("#appearanceReload").disabled = locked;
  $("#appearanceRetry").disabled = locked;
}
async function loadAppearance() {
  if (appearanceBusy) return;
  appearanceBusy = true; appearanceLock(true);
  $("#appearanceStatus").textContent = "正在读取外观选项…";
  $("#appearanceRetry").hidden = true;
  try {
    const data = await get("/api/appearance");
    for (const select of document.querySelectorAll("[data-appearance]")) {
      const key = select.dataset.appearance;
      select.replaceChildren(select.options[0]);
      for (const row of data.catalog[key]) select.add(new Option(`${row.name} · #${row.id}`, String(row.id)));
      select.value = data.settings[key] == null ? "" : String(data.settings[key]);
    }
    for (const field of document.querySelectorAll("[data-appearance-text]"))
      field.value = data.settings[field.dataset.appearanceText] ?? "";
    appearanceLock(false);
    $("#appearanceStatus").textContent = "已读取全局设置 · 离线外观已解锁 · 外观在下次发车时应用，车手名在下次登录后生效";
  } catch (error) {
    $("#appearanceStatus").textContent = `读取失败：${error.message}。可点击刷新重试；更新面板代码后需重启面板。`;
    $("#appearanceReload").disabled = false;
  } finally { appearanceBusy = false; }
}
async function saveAppearance() {
  if (appearanceBusy) return;
  appearanceBusy = true; appearanceLock(true);
  $("#appearanceStatus").textContent = "正在保存…";
  $("#appearanceRetry").hidden = true;
  const driverName = $("#appearanceDriverName").value.trim();
  if (!driverName) {
    $("#appearanceStatus").textContent = "车手名不能为空。";
    appearanceBusy = false; appearanceLock(false);
    $("#appearanceDriverName").focus();
    return;
  }
  const settings = Object.fromEntries([
    ...[...document.querySelectorAll("[data-appearance]")].map(select =>
      [select.dataset.appearance, select.value === "" ? null : Number(select.value)]),
    ...[...document.querySelectorAll("[data-appearance-text]")].map(field =>
      [field.dataset.appearanceText, field.value.trim()]),
  ]);
  try {
    const saved = await postJson("/api/appearance", settings);
    $("#appearanceDriverName").value = saved.settings.driverName;
    $("#appearanceStatus").textContent = "已保存到本机 · 外观在下次发车时应用，车手名在下次登录后生效";
  } catch (error) {
    $("#appearanceStatus").textContent = `保存失败：${error.message}。当前选择尚未保存，请重试。`;
    $("#appearanceRetry").hidden = false;
  } finally { appearanceBusy = false; appearanceLock(false); }
}
for (const select of document.querySelectorAll("[data-appearance]")) select.addEventListener("change", saveAppearance);
for (const field of document.querySelectorAll("[data-appearance-text]")) field.addEventListener("change", saveAppearance);
$("#appearanceReload").addEventListener("click", loadAppearance);
$("#appearanceRetry").addEventListener("click", saveAppearance);
loadAppearance();
