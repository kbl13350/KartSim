// 示范复盘: the player's own recorded races (玩家示范) and their corner-by-corner comparison with an AI run.
// Loaded as a classic script before panel.js; it draws into #demosPage and listens there only.
// The server side is panel.py (demo_rows, demo_review_of) over rl/demos.py and rl/demo_review.py.
const DEMOS = { rows: null, targets: {}, folder: "", loading: false, error: "", picked: null, against: "", busy: false, review: null, reviewError: "" };

const demoTime = seconds => {
  if (seconds == null) return "—";
  const hundredths = Math.round(seconds * 100);
  return `${Math.floor(hundredths / 6000)}:${String(Math.floor(hundredths / 100) % 60).padStart(2, "0")}:${String(hundredths % 100).padStart(2, "0")}`;
};
const demoWhen = stamp => {
  const date = new Date(stamp * 1000), two = value => String(value).padStart(2, "0");
  return `${date.getMonth() + 1}-${two(date.getDate())} ${two(date.getHours())}:${two(date.getMinutes())}`;
};
const demoPicked = () => (DEMOS.rows || []).find(row => row.file === DEMOS.picked) || null;

// What a demonstration can be compared with: the finished AI jobs of its map (the server lists them, this kart's
// first), then the other demonstrations of the map. [value, label]; the value says which kind it is.
function demoTargets(demo) {
  if (!demo) return [];
  const track = demo.track.toLowerCase();
  const jobs = [...(DEMOS.targets[track] || [])]
    .sort((a, b) => (a.kart === demo.kart ? 0 : 1) - (b.kart === demo.kart ? 0 : 1) || a.best - b.best)
    .map(job => ["job:" + job.job, `AI · ${job.kartName}${job.kart === demo.kart ? "（同车）" : ""} · ${demoTime(job.best)} · ${job.frequency} · ${job.job}${job.noLink ? " · 禁止 Link" : ""}${job.oldRules ? " · 旧规则" : ""}`]);
  const others = (DEMOS.rows || []).filter(row => row.file !== demo.file && row.track.toLowerCase() === track)
    .map(row => ["demo:" + row.file, `示范 · ${row.kartName} · ${demoTime(row.seconds)} · ${demoWhen(row.saved)}`]);
  return [...jobs, ...others];
}

async function loadDemos() {
  if (DEMOS.loading) return;
  DEMOS.loading = true; DEMOS.error = ""; renderDemos();
  try {
    const result = await get("/api/demos");
    DEMOS.rows = result.demos || []; DEMOS.targets = result.targets || {}; DEMOS.folder = result.folder || "";
    if (!demoPicked()) { DEMOS.picked = DEMOS.rows[0]?.file || null; DEMOS.review = null; DEMOS.reviewError = ""; }
  } catch (error) {
    // A panel program started before this page existed has no /api/demos.
    DEMOS.error = /404|Not Found/i.test(String(error.message)) ? "面板程序还是更新之前开的那个：关掉面板窗口重新打开后，这一页才能用。" : `读取玩家示范失败：${error.message}`;
  } finally { DEMOS.loading = false; renderDemos(); }
}

async function uploadDemo(file) {
  if (!file) return;
  try {
    if (!file.size || file.size > 32 * 1024 * 1024) throw new Error("指法文件为空或超过 32 MB。");
    const response = await fetch("/api/demo-upload", { method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: file });
    const result = await response.json().catch(() => ({}));
    if (!response.ok || !result.ok) throw new Error(result.error || result.text || "导入失败");
    DEMOS.picked = result.file; DEMOS.review = null; DEMOS.reviewError = "";
    note(true, result.text);
    await loadDemos();
  } catch (error) { note(false, error.message); }
}

async function reviewDemo() {
  const demo = demoPicked(), targets = demoTargets(demo);
  if (!demo || DEMOS.busy) return;
  const against = targets.some(([value]) => value === DEMOS.against) ? DEMOS.against : targets[0]?.[0];
  if (!against) return;
  DEMOS.against = against; DEMOS.busy = true; DEMOS.review = null; DEMOS.reviewError = ""; renderDemos();
  const body = { action: "demo-review", demo: demo.file, [against.startsWith("job:") ? "job" : "other"]: against.slice(against.indexOf(":") + 1) };
  try {
    const result = await postJsonResult("/api/do", body);
    if (!result.ok) throw new Error(result.text || "对比没有完成");
    DEMOS.review = result.review;
  } catch (error) { DEMOS.reviewError = error.message || String(error); }
  finally { DEMOS.busy = false; renderDemos(); }
}

async function deleteDemo(file) {
  const row = (DEMOS.rows || []).find(entry => entry.file === file);
  if (!row || !confirm(`删除这份示范？\n${row.trackName} · ${row.kartName} · ${demoTime(row.seconds)}\n文件会从电脑上删掉。`)) return;
  const result = await postJsonResult("/api/do", { action: "demo-delete", demo: file });
  note(Boolean(result.ok), result.text || "删除失败");
  if (DEMOS.picked === file) { DEMOS.picked = null; DEMOS.review = null; }
  await loadDemos();
}

// The gap along the lap: above the middle line the first race is behind. Corners are the shaded bands.
function demoGapChart(review) {
  const gap = review.profile.gap, step = review.profile.step, known = gap.filter(value => value != null);
  if (known.length < 2) return "";
  const width = 1000, height = 150, pad = 18, total = (gap.length - 1) * step;
  const span = Math.max(0.1, ...known.map(Math.abs));
  const x = metres => (metres / total) * width, y = value => height / 2 - (value / span) * (height / 2 - pad);
  const bands = [];
  for (let lap = 0; lap < review.laps; lap++) for (const corner of review.corners)
    bands.push(`<rect x="${x(lap * review.lapLength + corner.from).toFixed(1)}" y="0" width="${Math.max(1, x(corner.to - corner.from)).toFixed(1)}" height="${height}" class="demoBand"></rect>`);
  const laps = Array.from({ length: review.laps - 1 }, (_, lap) => `<line x1="${x((lap + 1) * review.lapLength).toFixed(1)}" x2="${x((lap + 1) * review.lapLength).toFixed(1)}" y1="0" y2="${height}" class="demoLap"></line>`);
  const points = gap.map((value, index) => value == null ? null : `${x(index * step).toFixed(1)},${y(value).toFixed(1)}`).filter(Boolean).join(" ");
  const [first, second] = review.names;
  return `<figure class="demoChart"><svg viewBox="0 0 ${width} ${height}" preserveAspectRatio="none" role="img" aria-label="${esc(first)}相对${esc(second)}的时间差，沿赛道路程">
      ${bands.join("")}${laps.join("")}<line x1="0" x2="${width}" y1="${height / 2}" y2="${height / 2}" class="demoZero"></line><polyline points="${points}" class="demoGap"></polyline></svg>
    <figcaption>沿路程的时间差：线在中线上方表示${esc(first)}落后，最大刻度 ±${span.toFixed(2)} 秒。阴影是弯道，竖线是每圈的终点。</figcaption></figure>`;
}

function demoReviewHTML(review) {
  const [first, second] = review.names, [one, two] = review.seconds;
  const pair = (a, b, unit = "") => `${a ?? "—"} / ${b ?? "—"}${unit}`;
  const driftAt = row => row?.drifts ? (row.driftAt < 0 ? `前 ${-row.driftAt}` : `后 ${row.driftAt}`) + " m" : "不漂";
  const list = (title, rows, word) => rows.length ? `<div class="demoFindings"><h4>${esc(title)}</h4><ol>${rows.map(row =>
    `<li><b>${esc(row.name)}</b>：${word} ${Math.abs(row.delta).toFixed(2)} 秒${row.findings.length ? `<ul>${row.findings.map(text => `<li>${esc(text)}</li>`).join("")}</ul>` : ""}</li>`).join("")}</ol></div>` : "";
  const rows = review.segments.map(row => {
    if (!row.a || !row.b) return `<tr class="dim"><td>${esc(row.name)}</td><td colspan="8">有一场没有跑到这一段</td></tr>`;
    const tone = row.delta >= 0.05 ? "demoSlow" : row.delta <= -0.05 ? "demoFast" : "";
    return `<tr class="${row.kind === "corner" ? "demoCorner" : ""}"><td>${esc(row.name)}</td>
      <td class="num">${row.a.time.toFixed(2)} / ${row.b.time.toFixed(2)}</td><td class="num ${tone}">${row.delta > 0 ? "+" : ""}${row.delta.toFixed(2)}</td>
      <td class="num">${pair(row.a.entryKmh, row.b.entryKmh)}</td><td class="num">${pair(row.a.minKmh, row.b.minKmh)}</td><td class="num">${pair(row.a.exitKmh, row.b.exitKmh)}</td>
      <td class="num">${row.kind === "corner" ? `${driftAt(row.a)} / ${driftAt(row.b)}` : "—"}</td>
      <td class="num">${pair(row.a.gauge, row.b.gauge)}</td><td class="num">${pair(row.a.boosts.length, row.b.boosts.length)}${row.a.hits || row.b.hits ? `<small class="warnText">撞 ${row.a.hits} / ${row.b.hits}</small>` : ""}</td></tr>`;
  }).join("");
  return `<div class="demoSummary"><b>${esc(first)} ${demoTime(one)}（${one.toFixed(3)} 秒） · ${esc(second)} ${demoTime(two)}（${two.toFixed(3)} 秒）</b>
      <span>一圈 ${review.lapLength} 米 · ${review.corners.length} 个弯 · 弯道里${esc(first)}合计${review.totals.corners > 0 ? "慢" : "快"} ${Math.abs(review.totals.corners).toFixed(2)} 秒，直道上合计${review.totals.straights > 0 ? "慢" : "快"} ${Math.abs(review.totals.straights).toFixed(2)} 秒
        · 漂移键按住 ${review.totals.driftS[0]} / ${review.totals.driftS[1]} 秒 · 喷气 ${review.totals.boosts[0]} / ${review.totals.boosts[1]} 次 · 重撞 ${review.totals.hits[0]} / ${review.totals.hits[1]} 次</span></div>
    ${(review.notes || []).map(text => `<p class="warnText">${esc(text)}</p>`).join("")}
    ${demoGapChart(review)}
    <div class="demoColumns">${list(`${first}比${second}慢得最多的地方`, review.slower, "慢")}${list(`${first}比${second}快的地方`, review.faster, "快")}</div>
    <details class="demoTable"><summary>每一段的数字（${review.segments.length} 段，每格是 ${esc(first)} / ${esc(second)}）</summary>
      <div class="tableWrap"><table class="jobTable"><thead><tr><th>路段</th><th>用时（秒）</th><th>差</th><th>进入速度</th><th>最低速度</th><th>离开速度</th><th title="相对入弯点：前 = 入弯前，后 = 入弯后">开始漂移</th><th title="这一段攒了几管气">集气（管）</th><th>喷气（次）</th></tr></thead><tbody>${rows}</tbody></table></div>
      <p class="dim">弯道是按两场比赛实际行驶方向的变化找出来的，不是游戏里的官方编号；速度单位 km/h。差为正表示${esc(first)}慢。</p></details>`;
}

function renderDemos() {
  if (!$("#demosBody")) return;
  const rows = DEMOS.rows, demo = demoPicked(), targets = demoTargets(demo);
  if (demo && !targets.some(([value]) => value === DEMOS.against)) DEMOS.against = targets[0]?.[0] || "";
  const table = !rows ? `<div class="taskLoading" role="status">${DEMOS.error ? esc(DEMOS.error) : "正在读取玩家示范…"}</div>`
    : !rows.length ? `<div class="jobsEmpty">还没有示范。打开右上角“游戏本体 / AI 司机”的“AI 驾驶”页，在“驾驶模式”里选“录制示范”，自己跑完一场计时赛，它就会出现在这里；也可以导入一份带车辆状态的指法 JSON。</div>`
    : `<div class="tableWrap"><table class="jobTable demoList"><thead><tr><th></th><th>地图</th><th>车型</th><th>用时</th><th>录制时间</th><th>按键</th><th style="text-align:right">操作</th></tr></thead><tbody>${rows.map(row => `
        <tr class="${row.file === DEMOS.picked ? "demoPicked" : ""}"><td><input type="radio" name="demoPick" data-demo-pick="${esc(row.file)}" ${row.file === DEMOS.picked ? "checked" : ""} aria-label="选择这份示范"></td>
          <td><b>${esc(row.trackName)}</b><small class="dim">${esc(row.track)} · ${row.laps} 圈</small></td><td>${esc(row.kartName)}<small class="dim">#${row.kart}${row.build ? " · 改装" : ""}</small></td>
          <td class="num"><b>${demoTime(row.seconds)}</b><small class="dim">${row.seconds.toFixed(3)} 秒</small></td><td>${demoWhen(row.saved)}${row.player ? "" : `<small class="dim">导入的文件</small>`}</td>
          <td class="num">${row.presses} 次${row.notes.length ? `<small class="warnText" title="${esc(row.notes.join("；"))}">有 ${row.notes.length} 条说明</small>` : ""}</td>
          <td><div class="jobActions"><a class="small buttonLink" href="/api/demo-download?demo=${encodeURIComponent(row.file)}" title="下载这份指法 JSON：可以在游戏页“指法重放”里重放">下载</a><button class="small" data-demo-delete="${esc(row.file)}">删除</button></div></td></tr>`).join("")}</tbody></table></div>`;
  const compare = !demo ? "" : `<div class="demoCompare"><label for="demoAgainst"><b>和谁逐弯对比</b></label>
      <select id="demoAgainst" ${DEMOS.busy ? "disabled" : ""}>${targets.map(([value, label]) => `<option value="${esc(value)}" ${value === DEMOS.against ? "selected" : ""}>${esc(label)}</option>`).join("") || `<option value="">这张图还没有跑完整场的 AI 任务，也没有别的示范</option>`}</select>
      <button id="demoReviewButton" ${DEMOS.busy || !targets.length ? "disabled" : ""}>${DEMOS.busy ? "正在对比…" : "逐弯对比"}</button>
      <span class="dim">选 AI 任务时，面板会让它的最好模型现跑一场（十几秒），再和你的这场按路程对齐。</span></div>`;
  const result = DEMOS.reviewError ? `<p class="warnText" role="alert">${esc(DEMOS.reviewError)}</p>` : DEMOS.review ? demoReviewHTML(DEMOS.review) : "";
  put("demosBody", `${table}${compare}<div id="demoReview">${result}</div>`);
}

function bindDemos() {
  const page = $("#demosPage");
  if (!page || page.dataset.bound) return;
  page.dataset.bound = "1";
  page.addEventListener("click", event => {
    const target = event.target;
    if (target.closest?.("#demosRefresh")) void loadDemos();
    else if (target.closest?.("#demosUpload")) $("#demosFile")?.click();
    else if (target.closest?.("#demoReviewButton")) void reviewDemo();
    else if (target.closest?.("[data-demo-delete]")) void deleteDemo(target.closest("[data-demo-delete]").dataset.demoDelete);
  });
  page.addEventListener("change", event => {
    const target = event.target;
    if (target.dataset?.demoPick) { DEMOS.picked = target.dataset.demoPick; DEMOS.review = null; DEMOS.reviewError = ""; renderDemos(); }
    else if (target.id === "demoAgainst") { DEMOS.against = target.value; DEMOS.review = null; DEMOS.reviewError = ""; renderDemos(); }
    else if (target.id === "demosFile") { const file = target.files?.[0]; target.value = ""; void uploadDemo(file); }
  });
}
bindDemos();
