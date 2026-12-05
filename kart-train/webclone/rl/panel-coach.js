// AI 教练 and 下一轮训练. The panel program (webclone/rl/coach.py) asks a chat model about a finished training and
// checks what it answers; this page shows that advice and lets one click start the next round from it.
// Loaded after panel-novice.js and before panel.js; everything here is called from panel.js's click table.
const coachInfo = () => S.o?.coach || null;  // null: the panel program is older than this page
const coachReady = () => Boolean(coachInfo()?.configured);
const COACH_TRENDS = { improving: ["还在进步", "run"], plateau: ["进步停滞", "warn"], unstable: ["忽快忽慢", "warn"], not_finishing: ["还跑不完全程", "fail"] };

// The button in the top bar says whether a coach is connected.
function renderCoachTool() {
  const tool = document.getElementById("coachTool");
  if (!tool) return;
  const info = coachInfo();
  tool.textContent = info?.configured ? `AI 教练 · ${info.label}` : "AI 教练";
  tool.classList.toggle("on", Boolean(info?.configured));
}

// ---- 设置：选服务、填 Key ----
const coachProvider = () => (S.coach?.providers || []).find(row => row.id === S.coachForm?.provider) || null;

function coachSettingsHTML() {
  const data = S.coach, form = S.coachForm;
  if (!data || !form) return `<p class="dim">${esc(S.coachError || "正在读取 AI 教练设置…")}</p>`;
  const provider = coachProvider();
  const custom = form.provider === "custom";
  const services = data.providers.map(row => `<button type="button" class="nextChoice${row.id === form.provider ? " on" : ""}" role="radio" aria-checked="${row.id === form.provider}" data-coach-provider="${esc(row.id)}"><b>${esc(row.label)}</b><small>${row.hasKey ? "已保存 Key" : "还没有填 Key"}</small></button>`).join("");
  const models = [...new Set([...(S.coachModels?.[form.provider] || []), ...(provider?.models || [])])];
  const saved = provider?.hasKey;
  const keyHint = saved ? (data.provider === form.provider && data.fromEnv ? "正在使用这台电脑环境变量里的 Key；在这里填一个会改用你填的"
    : `已保存${data.provider === form.provider && data.keyTail ? `（尾号 ${esc(data.keyTail)}）` : ""}；不改就留空`) : "从服务商网站复制后粘贴到这里";
  const status = S.coachStatus ? `<p class="coachStatus ${S.coachStatus.ok ? "ok" : "bad"}" role="status">${esc(S.coachStatus.text)}</p>` : "";
  return `<div class="nextBlock"><b class="nextLabel">用哪家的 AI</b><div class="nextChoices three" role="radiogroup" aria-label="AI 服务">${services}</div>
      <p class="dim">${esc(provider?.note || "")}</p></div>
    <div class="coachFields">
      <label for="coachKey">API Key<input id="coachKey" type="password" autocomplete="off" spellcheck="false" placeholder="${esc(keyHint)}" data-coach-field="apiKey"></label>
      <label for="coachModel">模型<input id="coachModel" type="text" list="coachModelList" autocomplete="off" spellcheck="false" value="${esc(form.model)}" placeholder="${esc(provider?.models?.[0] || "模型的英文名")}" data-coach-field="model"><datalist id="coachModelList">${models.map(name => `<option value="${esc(name)}">`).join("")}</datalist></label>
    </div>
    <p class="dim">${provider?.keyUrl ? `没有 Key？到 <a href="${esc(provider.keyUrl)}" target="_blank" rel="noopener noreferrer">${esc(provider.label)} 的网站</a>注册并创建一个（按用量付费，教练每分析一次大约几分钱）。` : "Key 和模型名由你用的服务提供。"}填好后点“测试连接”，模型一栏会列出你的账户能用的模型。</p>
    <details class="coachAdvanced" ${custom || form.proxy || (provider && form.baseUrl !== provider.defaultBaseUrl) ? "open" : ""}>
      <summary>接口地址和代理${custom ? "" : "（一般不用改）"}</summary>
      <div class="coachFields">
        <label for="coachBase">接口地址<input id="coachBase" type="url" autocomplete="off" spellcheck="false" value="${esc(form.baseUrl)}" placeholder="https://…/v1" data-coach-field="baseUrl"></label>
        <label for="coachProxy">代理地址（可选）<input id="coachProxy" type="url" autocomplete="off" spellcheck="false" value="${esc(form.proxy)}" placeholder="例如 http://127.0.0.1:7890" data-coach-field="proxy"></label>
      </div>
    </details>
    ${status}
    <div class="continueActions">${saved && !(data.provider === form.provider && data.fromEnv) ? `<button type="button" class="small danger" data-act="coach-clear" title="从这台电脑上删掉这家服务的 Key">删除这个 Key</button>` : ""}<span class="coachSpacer"></span><button type="button" data-act="coach-test">保存并测试连接</button><button type="button" class="primary" data-act="coach-save">保存</button></div>
    <p class="coachPrivacy"><b>会发给 AI 服务的内容：</b>赛道和车的名字、训练设置、计时赛成绩和训练曲线的统计数字。不会发送文件、文件夹路径或电脑名。Key 只保存在这台电脑的 <code>webclone/local/coach.json</code> 里，不会出现在诊断包中。</p>`;
}

function renderCoachSettings() {
  const body = $("#coachBody");
  if (!body) return;
  // The key box is never rebuilt while it holds text: what was typed must survive a provider or status change.
  const typed = $("#coachKey")?.value || "";
  body.innerHTML = coachSettingsHTML();
  if (typed && $("#coachKey")) $("#coachKey").value = typed;
}

async function openCoachSettings() {
  S.coach = null; S.coachForm = null; S.coachStatus = null; S.coachError = "";
  renderCoachSettings();
  $("#coachDialog").showModal();
  try {
    S.coach = await get("/api/coach");
    coachPickProvider(S.coach.provider, false);
    S.coachForm.proxy = S.coach.proxy || "";
  } catch (error) {
    S.coachError = /404/.test(error.message)
      ? "面板程序还是旧版本：关掉启动它的那个窗口，重新双击 start，再回到这个网页。" : "读取设置失败：" + error.message;
  }
  renderCoachSettings();
}

function coachPickProvider(id, render = true) {
  const row = (S.coach?.providers || []).find(item => item.id === id);
  if (!row) return;
  S.coachForm = { provider: row.id, model: row.model, baseUrl: row.baseUrl, proxy: S.coachForm?.proxy ?? S.coach.proxy ?? "" };
  S.coachStatus = null;
  if (render) {
    if ($("#coachKey")) $("#coachKey").value = "";  // a key typed for one service is not another's
    renderCoachSettings();
  }
}

// What the boxes hold right now: autofill and paste do not always announce themselves with an input event.
function coachReadForm() {
  for (const field of document.querySelectorAll("#coachBody [data-coach-field]")) {
    if (field.dataset.coachField !== "apiKey") S.coachForm[field.dataset.coachField] = field.value.trim();
  }
}

async function saveCoachSettings(button, { test = false, clearKey = false } = {}) {
  if (!S.coachForm) return;
  coachReadForm();
  const label = button.textContent;
  button.disabled = true;
  button.textContent = test ? "正在测试…" : "保存中…";
  try {
    const saved = await postJson("/api/coach", { ...S.coachForm, apiKey: clearKey ? "" : $("#coachKey")?.value || "", clearKey });
    S.coach = saved.settings;
    if ($("#coachKey")) $("#coachKey").value = "";
    S.coachStatus = { ok: true, text: clearKey ? "已删除这个 Key。" : S.coach.configured ? "已保存。" : "已保存，但还没有 Key，教练暂时用不了。" };
    if (test && S.coach.configured) {
      renderCoachSettings();
      const result = await postJsonResult("/api/do", { action: "coach-test" });
      S.coachStatus = { ok: Boolean(result.ok), text: result.text || result.error || "没有返回内容" };
      if (result.models?.length) S.coachModels = { ...(S.coachModels || {}), [S.coachForm.provider]: result.models };
    }
  } catch (error) {
    S.coachStatus = { ok: false, text: String(error.message || error) };
  }
  button.textContent = label;
  button.disabled = false;
  renderCoachSettings();
  await refresh();
  if (S.next) renderNext();  // 下一轮训练 may be open underneath, waiting for the coach to be set up
}

// ---- 下一轮训练：选起点、选怎么练、选时长 ----
const nextJob = () => S.next ? knownJob(S.next.job) : null;

function coachAdviceHTML(found) {
  const advice = found.advice;
  const [trend, tone] = COACH_TRENDS[advice.trend] || ["", ""];
  const changes = [
    ...advice.settings.map(item => `<li><b>${esc(item.label)}</b> <span class="coachFromTo">${Number(item.before)} → ${Number(item.value)}</span>${item.reason ? `<small>${esc(item.reason)}</small>` : ""}</li>`),
    ...advice.switches.map(item => `<li><b>${item.on ? "打开" : "关闭"}${esc(item.label)}</b>${item.reason ? `<small>${esc(item.reason)}</small>` : ""}</li>`),
  ];
  const when = found.at ? new Date(found.at * 1000).toLocaleString("zh-CN", { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" }) : "";
  return `<div class="coachAdvice">
    <p class="coachHeadline">${trend ? `<span class="state ${tone}">${trend}</span>` : ""}<b>${esc(advice.headline)}</b></p>
    ${advice.findings.length ? `<ul class="coachFindings">${advice.findings.map(text => `<li>${esc(text)}</li>`).join("")}</ul>` : ""}
    <div class="coachPlan"><b>教练对下一轮的安排</b>
      <ul class="coachChanges">
        <li><b>起点</b> <span class="coachFromTo">${advice.start === "last" ? "这次最后的状态" : "这次的最好成绩"}</span></li>
        <li><b>时长</b> <span class="coachFromTo">${esc(hoursText(advice.hours))}</span></li>
        ${changes.length ? changes.join("") : `<li><b>设置</b> <span class="coachFromTo">不用改</span><small>现在的设置合适，接着练就行。</small></li>`}
      </ul>
      ${advice.expect ? `<p class="coachExpect">预期：${esc(advice.expect)}</p>` : ""}
      ${advice.stop ? `<p class="coachStop">教练判断成绩已经接近这套练法的上限，再练提升有限。想继续也可以，下面照常能开始。</p>` : ""}
    </div>
    <p class="coachMeta">${esc([found.provider, found.model, when].filter(Boolean).join(" · "))}${found.stale ? " · 这条建议给出以后，这个任务又练过，可能已经过时" : ""}
      <button type="button" class="small" data-act="coach-ask" data-force="1" title="重新问一次（会再花一次费用）">重新分析</button></p>
  </div>`;
}

function coachPanelHTML() {
  const next = S.next, info = coachInfo();
  if (!info) return `<p class="coachStatus bad">面板程序还是旧版本，没有 AI 教练：关掉启动它的那个窗口，重新双击 start，再回到这个网页。</p>`;
  if (!info.configured) return `<p class="dim">还没有接入 AI 教练。填一个 DeepSeek 或 OpenAI 的 API Key，教练就能读这次训练的成绩，告诉你下一轮该怎么练。</p><p><button type="button" class="primary" data-act="coach-open">设置 AI 教练</button></p>`;
  const found = next.advice;
  if (next.asking || found?.state === "running") {
    const waited = Math.max(0, Math.round((Date.now() - (next.askedAt || Date.now())) / 1000));
    return `<p class="coachThinking" role="status"><i></i>教练正在看这次训练的成绩…${waited >= 5 ? `（已等 ${waited} 秒，通常一分钟内）` : ""}</p>`;
  }
  if (found?.state === "failed") return `<p class="coachStatus bad" role="status">${esc(found.error || "教练没有回应。")}</p><p><button type="button" data-act="coach-ask">再试一次</button> <button type="button" class="small" data-act="coach-open">检查设置</button></p>`;
  if (found?.state === "done" && found.advice) return coachAdviceHTML(found);
  return `<p class="dim">${esc(info.label)}（${esc(info.model)}）会读这次训练的设置、每场计时赛的成绩和训练曲线，然后给出下一轮的起点、时长和要改的设置。</p>
    <p><button type="button" class="primary" data-act="coach-ask">让教练分析这次训练</button> <span class="dim">通常一分钟内，费用大约几分钱</span></p>`;
}

function renderNext() {
  const next = S.next, job = nextJob();
  if (!next || !job) return;
  const last = job.lastRace, lastText = !last ? "" : last[1] === "finished" ? `最后一场 ${raceTime(Number(last[2]))}` : "最后一场没跑完";
  const from = [
    { id: "best", title: `这次的最好成绩${job.best != null ? ` · ${raceTime(Number(job.best))}` : ""}`, text: job.model ? "计时赛跑出最快成绩那一刻的模型（一般选这个）" : "这次训练没有跑完过整场，没有这个模型", off: !job.model },
    { id: "last", title: "这次最后的状态", text: job.last ? `训练结束那一刻的模型${lastText ? `，${lastText}` : ""}` : "没有存下最后的模型", off: !job.last },
  ];
  put("continueFrom", from.map(row => `<button type="button" class="nextChoice${next.from === row.id ? " on" : ""}" role="radio" aria-checked="${next.from === row.id}" data-next-from="${row.id}" ${row.off ? "disabled" : ""}><b>${esc(row.title)}</b><small>${esc(row.text)}</small></button>`).join(""));
  const info = coachInfo();
  const modes = [
    { id: "same", title: "沿用原来的设置", text: "训练参数和这次完全一样" },
    { id: "coach", title: "按 AI 教练的建议", text: info?.configured ? `${info.label} 分析这次训练，调整下一轮的设置` : "让 AI 分析成绩、调整设置（要先填 API Key）" },
  ];
  put("continueMode", modes.map(row => `<button type="button" class="nextChoice${next.mode === row.id ? " on" : ""}" role="radio" aria-checked="${next.mode === row.id}" data-next-mode="${row.id}"><b>${esc(row.title)}</b><small>${esc(row.text)}</small></button>`).join(""));
  const panel = $("#continueCoach");
  panel.hidden = next.mode !== "coach";
  put("continueCoach", next.mode === "coach" ? coachPanelHTML() : "");
  const ready = next.mode !== "coach" || (next.advice?.state === "done" && Boolean(next.advice.advice));
  const confirm = $("#continueConfirm");
  confirm.disabled = !ready || !(next.from === "best" ? job.model : job.last);
  confirm.textContent = next.mode === "coach" ? (ready ? "按教练的安排开始" : "先让教练分析") : "开始这一轮";
}

// What the coach said about the open training; its start and length become the dialog's choice the first time it is seen.
function nextTakeAdvice(found) {
  const next = S.next, job = nextJob();
  if (!next || !job) return;
  const fresh = found?.state === "done" && found.advice && next.adopted !== found.at;
  next.advice = found;
  if (fresh && next.mode === "coach") {
    next.adopted = found.at;
    if (found.advice.start === "last" ? job.last : job.model) next.from = found.advice.start === "last" ? "last" : "best";
    $("#continueHours").value = found.advice.hours;
    $("#continueHoursOut").textContent = hoursText(found.advice.hours);
  }
  renderNext();
}

async function nextLoadAdvice(poll = false) {
  const next = S.next;
  if (!next || !coachReady()) return;
  const job = next.job;
  try {
    const found = await get(`/api/coach-advice?job=${encodeURIComponent(job)}`);
    if (S.next !== next || !$("#continueDialog").open) return;
    next.asking = false;
    nextTakeAdvice(found);
    if (found.state === "running") {
      next.askedAt ??= Date.now();
      next.timer = setTimeout(() => nextLoadAdvice(true), 2000);
    }
  } catch (error) {
    if (S.next !== next) return;
    next.asking = false;
    if (poll) next.timer = setTimeout(() => nextLoadAdvice(true), 4000);  // one missed poll is not a failed analysis
    else nextTakeAdvice({ state: "failed", error: /404/.test(error.message) ? "面板程序还是旧版本，重新双击 start 再试。" : error.message });
  }
}

async function nextAskCoach(force = false) {
  const next = S.next;
  if (!next || next.asking) return;
  if (force && !confirm("重新问一次 AI 教练？会再花一次分析的费用。")) return;
  clearTimeout(next.timer);
  next.asking = true; next.askedAt = Date.now(); next.adopted = null;
  renderNext();
  const result = await postJsonResult("/api/do", { action: "coach-advise", job: next.job, force }).catch(error => ({ ok: false, text: error.message }));
  if (S.next !== next) return;
  if (!result.ok) { next.asking = false; return nextTakeAdvice({ state: "failed", error: result.text || result.error || "没有返回内容" }); }
  next.timer = setTimeout(() => nextLoadAdvice(true), 1500);
}

function nextChoose(kind, value) {
  const next = S.next;
  if (!next) return;
  next[kind] = value;
  if (kind === "mode" && value === "coach" && !next.advice) nextLoadAdvice();
  else if (kind === "mode" && value === "coach") nextTakeAdvice(next.advice);
  renderNext();
}

// 接着练 / 下一轮训练: a finished training's best or last model, with its own settings or the coach's.
function openContinue(name, mode = "same") {
  for (const menu of document.querySelectorAll(".jobMore[open]")) menu.open = false;
  const job = knownJob(name);
  if (!job || job.active || !(job.model || job.last)) return;
  clearTimeout(S.next?.timer);
  S.continueJob = job.name;
  S.next = { job: job.name, from: job.model ? "best" : "last", mode: mode === "coach" ? "coach" : "same", advice: null, asking: false };
  const hours = Math.max(0.05, Math.min(24, Number(job.planned) || 2));
  $("#continueTitle").textContent = `下一轮训练 · ${job.name}`;
  $("#continueMeta").textContent = `${job.mapName || job.map} · ${job.kartName || jobKartName(job)} · ${job.speed || "个人 · 国服 · 标准"}${job.best != null ? ` · 这次最好 ${raceTime(Number(job.best))}` : ""}`;
  $("#continueHours").value = hours;
  $("#continueHoursOut").textContent = hoursText(hours);
  renderNext();
  $("#continueDialog").showModal();
  if (coachReady()) nextLoadAdvice();  // an advice given earlier costs nothing to show again
}

function closeContinue() {
  clearTimeout(S.next?.timer);
  S.next = null;
  $("#continueDialog").close();
}

async function submitContinue(button) {
  const next = S.next, job = knownJob(S.continueJob);
  const hours = Math.max(0.05, Math.min(24, Number($("#continueHours").value)));
  if (!job || !next) return closeContinue();
  const body = { action: "continue-job", job: job.name, hours, machine: job.machine, from: next.from };
  if (next.mode === "coach") body.coach = true;
  closeContinue();
  await act(button, body);
}

// ---- 新手模式：教练带练 ----
const noviceCoachOn = () => coachReady() && localStorage.getItem("panel.noviceCoach") === "1";

function noviceCoachHTML() {
  const info = coachInfo();
  if (!info) return "";  // a panel program older than this page: nothing to offer
  if (!info.configured) return `<button type="button" class="noviceCoach" data-act="coach-open"><i>AI</i><span><b>接入 AI 教练（可选）</b><small>填一个 DeepSeek 或 OpenAI 的 API Key，让 AI 在每一轮之间看成绩、调整训练设置。</small></span></button>`;
  const on = noviceCoachOn();
  return `<button type="button" class="noviceCoach${on ? " on" : ""}" role="switch" aria-checked="${on}" data-act="novice-coach-toggle"><i>AI</i><span><b>AI 教练带练${on ? " · 已开启" : ""}</b><small>${on ? `提成绩阶段分成几轮，每练完一轮，${esc(info.label)} 会看成绩并调整下一轮的设置；总时长不变。` : "打开后，每练完一轮由 AI 看成绩并调整下一轮的设置；总时长不变。"}</small></span><em>${on ? "开" : "关"}</em></button>`;
}

function toggleNoviceCoach() {
  localStorage.setItem("panel.noviceCoach", noviceCoachOn() ? "0" : "1");
  renderNovice();
}
