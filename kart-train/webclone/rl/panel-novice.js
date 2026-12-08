// 新手模式（一键训练）: pick a map, pick a kart, press one button. The panel program runs the 学习链 (打基础, then the
// later stages of newmap.py CHAIN; the two classic steps when it sends no chain) by itself (webclone/rl/autopilot.py)
// and this page only says, in plain words, where that plan stands.
// Loaded before panel.js; everything here is called from its render loop and click table.
const NOVICE_PRESETS = [  // shown until the first overview arrives, and by a panel program older than this page
  { id: "quick", label: "体验一下", note: "先看看效果，成绩比较粗", hours: [0.4, 0.6] },
  { id: "standard", label: "推荐", note: "大多数赛道够用", hours: [1, 2], default: true },
  { id: "long", label: "冲成绩", note: "适合睡前挂机", hours: [2, 6] },
];
const novicePresets = () => S.o?.autopilot?.presets?.length ? S.o.autopilot.presets : NOVICE_PRESETS;
const novicePreset = () => {
  const rows = novicePresets();
  return rows.find(row => row.id === S.novicePreset) || rows.find(row => row.default) || rows[0];
};
const novicePlans = () => S.o?.autopilot?.plans || [];
// "40 分钟", "3 小时", "2.5 小时"
function noviceDuration(hours) {
  const value = Math.max(0, Number(hours) || 0);
  if (value < 0.995) return `${Math.max(1, Math.round(value * 60))} 分钟`;
  return `${Number(value.toFixed(1))} 小时`;
}
// When a training that still needs `hours` will be over, as a wall-clock time a person plans around.
function noviceFinishTime(hours, now = Date.now()) {
  const end = new Date(now + Math.max(0, hours) * 3600e3), today = new Date(now);
  const clock = `${String(end.getHours()).padStart(2, "0")}:${String(end.getMinutes()).padStart(2, "0")}`;
  const days = Math.round((new Date(end.getFullYear(), end.getMonth(), end.getDate())
    - new Date(today.getFullYear(), today.getMonth(), today.getDate())) / 86400e3);
  return days <= 0 ? clock : days === 1 ? `明天 ${clock}` : `${end.getMonth() + 1} 月 ${end.getDate()} 日 ${clock}`;
}
// This kart already finished a race on this map: one click only continues from that model.
const noviceHasModel = () => Boolean(S.d?.jobs?.some(job => jobAtSelection(job) && job.model && job.best != null));
const noviceSamePlan = plan => plan.track?.toLowerCase() === String(S.track).toLowerCase() && plan.kart === S.kart
  && plan.repeat === taskRepeatNow() && (plan.race || []).join("|") === Object.values(taskRaceNow()).join("|");

// Whether this computer can take a training right now, and what to do when it cannot.
function noviceReadiness() {
  const o = S.o;
  if (!o) return { tone: "warn", ready: false, text: "正在连接训练程序…" };
  if (!o.autopilot) return { tone: "bad", ready: false, text: "面板程序还是旧版本：关掉启动它的那个窗口，重新双击 start，再回到这个网页。" };
  if (o.serviceStartup?.state === "starting") return { tone: "warn", ready: false, text: "训练程序正在启动，通常十几秒就好，请稍等。" };
  const online = panelMachines(o).filter(machine => machine.approved && machine.online);
  if (!online.length) return { tone: "bad", ready: false, fix: "services-start", fixLabel: "启动训练程序",
    text: "训练程序没有在运行，点右边的按钮启动它。" };
  if (!online.some(machine => freeSlots(machine) > 0)) {
    const slots = Math.max(...online.map(machine => machine.slots || 1));
    return { tone: "warn", ready: false, text: `这台电脑同时最多练 ${slots} 个，现在都占着。等一个练完，或者到“当前任务”页停掉一个。` };
  }
  if (o.autopilot.watching === false) return { tone: "warn", ready: true,
    text: "这是一个临时面板：能开始训练，但第一段练完后不会自动接第二段。请用 start 启动的正式面板。" };
  return { tone: "ok", ready: true, text: "这台电脑已经准备好。训练时电脑会比较忙、风扇会转，属于正常；可以照常做别的事。" };
}

function novicePlanTip(plan) {
  if (plan.message) return plan.message;
  if (plan.jobStatus === "queued") return "正在排队，轮到它就会自动开始。";
  // A plan that continues an earlier model has no race of its own yet, but the kart can already finish.
  if (plan.best == null && plan.continued) return "正在已有成绩的基础上接着练，新的成绩过几分钟就会出来。";
  if (plan.best == null) {
    return plan.doneHours < 0.25
      ? "刚开始的十几分钟，它还在学怎么不撞墙、怎么跑完全程，暂时没有成绩是正常的。"
      : "它还在学习完整跑完这张图。难一点的图要更久，耐心等一等。";
  }
  if (plan.phase === "step1") return plan.chain
    ? `它已经能完整跑完全程了！这一段练完，会自动进入学习链的下一段“${plan.chain.labels[0]}”。`
    : "它已经能完整跑完全程了！这一段练完，会自动进入“提成绩”。";
  return "正在专心压时间，成绩会一点一点变快。越往后进步越慢，这是正常的。";
}

// 学习链: 打基础 and then the chain's later stages, each one ticked off as the plan gets past it.
function noviceChainPhases(plan) {
  const second = plan.phase === "step2", ended = plan.state === "done", round = Number(plan.chain.round) || 0;
  const mark = (label, number, done, on) => `<span class="novicePhase ${done ? "done" : on ? "on" : ""}"><i>${done ? "✓" : number}</i>${esc(label)}</span>`;
  const first = plan.continued ? '<span class="novicePhase on"><i>✓</i>已有基础</span>' : mark("打基础", 1, second || ended, !second);
  return first + plan.chain.labels.map((label, index) =>
    `<em></em>${mark(label, index + 2, ended || (second && round > index + 1), second && round === index + 1)}`).join("");
}

function novicePlanHTML(plan) {
  const running = plan.state === "running";
  const total = Math.max(Number(plan.totalHours) || 0, 0.01), done = Math.min(Number(plan.doneHours) || 0, total);
  const percent = Math.round(done / total * 100);
  const tone = { running: "run", done: "run", failed: "fail", stopped: "warn", interrupted: "warn" }[plan.state] || "warn";
  const label = { running: plan.waiting ? "等空位" : "训练中", done: "练好了", failed: "没练成", stopped: "已停止", interrupted: "被打断" }[plan.state] || plan.state;
  const second = plan.phase === "step2";
  const phases = plan.chain?.labels?.length ? noviceChainPhases(plan) : plan.continued
    ? '<span class="novicePhase on"><i>✓</i>已有基础</span><em></em><span class="novicePhase on"><i>2</i>提成绩</span>'
    : `<span class="novicePhase ${second || plan.state === "done" ? "done" : "on"}"><i>${second || plan.state === "done" ? "✓" : "1"}</i>打基础</span><em></em><span class="novicePhase ${plan.state === "done" ? "done" : second ? "on" : ""}"><i>${plan.state === "done" ? "✓" : "2"}</i>提成绩</span>`;
  const active = running && plan.jobStatus === "running";
  const facts = [
    `${done >= 1 / 60 ? `已练 ${noviceDuration(done)}` : running ? "刚刚开始" : "还没来得及练"}${running ? ` / 共约 ${noviceDuration(total)}` : ""}`,
    active ? `大约 ${noviceFinishTime(total - done)} 练完` : "",
    plan.best != null ? `${running ? "目前" : ""}最好成绩 <b class="noviceBest">${raceTime(Number(plan.best))}</b>`
      : plan.continued ? "这一轮的成绩还没出来" : "还没有完整跑完过一场",
  ].filter(Boolean).join(" · ");
  const watchJob = plan.bestJob || plan.job;
  const coach = plan.coach;
  const coached = coach ? `<p class="novicePlanCoach"><i>AI</i>教练带练 · ${running && coach.thinking ? "教练正在分析成绩" : `第 ${Math.min(Math.max(coach.round, 1), coach.rounds)} / ${coach.rounds} 轮`}${coach.notes?.length ? ` · 已调整 ${coach.notes.filter(note => note.changes?.length).length} 次设置` : ""}</p>` : "";
  // A training that left a model can be built upon: pick its best or last network, with or without the coach.
  const further = !running && plan.canWatch && watchJob
    ? `<button type="button" data-act="continue-open" data-job="${esc(watchJob)}" data-mode="${typeof coachReady === "function" && coachReady() ? "coach" : "same"}" title="选这次的最好成绩或最后的状态当起点，沿用设置或让 AI 教练调整，再练一轮">下一轮训练…</button>` : "";
  const watch = plan.canWatch || plan.best != null
    ? `<button type="button" class="${plan.state === "done" ? "primary" : ""}" data-act="novice-watch" data-job="${esc(watchJob)}" title="用它现在的本事单独跑一场，生成回放给你看（要等一小会儿）">${running ? "看它现在怎么跑" : "看 AI 跑一圈"}</button>` : "";
  const actions = running
    ? `${watch}<button type="button" class="danger" data-act="novice-stop" data-plan="${esc(plan.id)}">停止训练</button>`
    : plan.state === "done"
      ? `${watch}<button type="button" data-act="novice-again" data-plan="${esc(plan.id)}" title="在现在的成绩上接着练，通常还能再快一些">再练一会儿</button>${further}<button type="button" class="small" data-act="novice-dismiss" data-plan="${esc(plan.id)}">知道了</button>`
      : `<button type="button" class="primary" data-act="novice-resume" data-plan="${esc(plan.id)}">继续训练</button>${watch}${further}<button type="button" class="small" data-act="novice-dismiss" data-plan="${esc(plan.id)}">不练了</button>`;
  const tip = plan.state === "done"
    ? "想更快：点“下一轮训练…”，选这次的最好成绩当起点再练一轮。想亲眼看它在游戏里开：点右上角“游戏本体 / AI 司机 → 启动”，进游戏后驾驶模式选“AI 开”。"
    : running ? novicePlanTip(plan) : plan.message;
  return `<article class="novicePlan ${esc(plan.state)}" data-plan-card="${esc(plan.id)}">
    <div class="novicePlanArt"><span><img src="/img/${encodeURIComponent(plan.track)}" alt="" loading="lazy" draggable="false" onerror="this.style.display='none'"></span><span class="kart"><img src="/kart-img/${encodeURIComponent(plan.kart)}.webp" alt="" loading="lazy" draggable="false" onerror="this.style.display='none'"></span></div>
    <div class="novicePlanBody">
      <div class="novicePlanTitle"><span class="state ${tone}">${esc(label)}</span><b>${esc(plan.trackName)} · ${esc(plan.kartName)}</b></div>
      <div class="novicePhases" aria-label="训练阶段">${phases}</div>
      ${coached}
      <div class="noviceBar" role="progressbar" aria-label="训练进度" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${percent}"><em style="width:${plan.state === "done" ? 100 : percent}%"></em></div>
      <p class="novicePlanFacts">${facts}</p>
      ${tip ? `<p class="novicePlanTip">${esc(tip)}</p>` : ""}
    </div>
    <div class="novicePlanActions">${actions}</div>
  </article>`;
}

function novicePlansHTML() {
  const plans = [...novicePlans()].sort((a, b) => (a.state === "running" ? 0 : 1) - (b.state === "running" ? 0 : 1) || b.created - a.created);
  return plans.map(novicePlanHTML).join("");
}

function noviceSideHTML() {
  const chosen = novicePreset(), continuing = noviceHasModel(), ready = noviceReadiness();
  const planned = novicePlans().some(plan => plan.state === "running" && noviceSamePlan(plan));
  // A training of this map and kart started by hand (简单 / 进阶) is running: a second one would only fight it.
  const manual = planned ? null : S.d?.jobs?.find(job => jobAtSelection(job) && job.active) || null;
  const busy = planned || Boolean(manual);
  const length = row => continuing ? row.hours[1] : row.hours[0] + row.hours[1];
  const presets = novicePresets().map(row => `<button type="button" class="novicePreset${row.id === chosen.id ? " on" : ""}" role="radio" aria-checked="${row.id === chosen.id}" data-novice-preset="${esc(row.id)}"><b>${esc(row.label)}</b><strong>约 ${noviceDuration(length(row))}</strong><span>${esc(row.note || "")}</span></button>`).join("");
  const label = !S.d ? "正在读取…"
    : busy ? "这张图正在训练中"
    : continuing ? `在现有成绩上再练 · 约 ${noviceDuration(length(chosen))}`
    : `开始训练 · 约 ${noviceDuration(length(chosen))}`;
  // 学习链 (the panel sends it with the plans): what a plan without the AI coach does after 打基础.
  const chain = typeof noviceCoachOn === "function" && noviceCoachOn() ? [] : (S.o?.autopilot?.chain || []).slice(1);
  const later = chain.map(stage => `“${stage.label}”（${stage.goal}）`).join("，再");
  const plan = manual
    ? `这张图、这辆车有一个手动开始的训练正在进行（${manual.name}）。到上面的“当前任务”页看它的进度；等它练完，再回来接着练。`
    : continuing
    ? (chain.length ? `这辆车在这张图已经有成绩了：这次从它最快的模型出发，按学习链依次练${later}。`
      : "这辆车在这张图已经有成绩了：这次直接在它的基础上接着提成绩。")
    : chain.length
    ? `电脑会自己按学习链连着练：先“打基础”约 ${noviceDuration(chosen.hours[0])}（学会跑完全程和漂移集气），再用约 ${noviceDuration(chosen.hours[1])}依次练${later}。每一段都从目前最快的模型接着练；中途不用管，也可以随时停。`
    : `电脑会自己连着做两件事：先“打基础”约 ${noviceDuration(chosen.hours[0])}（学会跑完全程和漂移），再“提成绩”约 ${noviceDuration(chosen.hours[1])}。中途不用管，也可以随时停。`;
  return `<div class="noviceStepHead"><i>3</i><div><b>想练多久？</b><span>练得越久成绩越好；中途随时能停，已经练出来的不会丢。</span></div></div>
    <div class="novicePresets" role="radiogroup" aria-label="训练时长">${presets}</div>
    ${typeof noviceCoachHTML === "function" ? noviceCoachHTML() : ""}
    <button type="button" class="noviceStart" id="noviceStartButton" data-act="novice-start" ${!S.d || busy || !ready.ready ? "disabled" : ""}>${esc(label)}</button>
    <p class="novicePlanLine">${esc(plan)}</p>
    ${typeof taskEngine === "object" && taskEngine.value === "native" ? '<p class="novicePlanLine">物理引擎：C++ 原生（更快，结果和 JS 相同；在“简单”或“进阶”页可以改）</p>' : ""}
    <p class="noviceReady ${ready.tone}" role="status"><i></i><span>${esc(ready.text)}</span>${ready.fix ? `<button type="button" class="small primary" data-act="${ready.fix}">${esc(ready.fixLabel)}</button>` : ""}</p>`;
}

function renderNovice() {
  const on = S.taskLevel === "novice" && isTaskSetupView();
  for (const id of ["novicePlans", "noviceSide", "noviceHelp"]) {
    const block = document.getElementById(id);
    if (block) block.hidden = !on;
  }
  if (!on) return;
  put("novicePlans", novicePlansHTML());
  put("noviceSide", noviceSideHTML());
}

function setNovicePreset(id) {
  if (!novicePresets().some(row => row.id === id)) return;
  S.novicePreset = id;
  localStorage.setItem("panel.novicePreset", id);
  renderNovice();
}

// One click: the selected map and kart, or the same map and kart as a plan that has ended (再练一会儿).
function noviceStart(button, planId = null) {
  const plan = planId ? novicePlans().find(row => row.id === planId) : null;
  if (planId && !plan) return;
  // A plan of a built kart keeps the build code as the fourth value of its race.
  const [mode, speedVersion, speedTier, build] = plan ? plan.race : Object.values(taskRaceNow());
  localStorage.setItem("panel.noviceHelpSeen", "1");
  const help = document.getElementById("noviceHelp");
  if (help) help.open = false;
  return act(button, { action: "autopilot-start", track: plan ? plan.track : S.track, kart: plan ? plan.kart : S.kart,
    preset: plan ? plan.preset : novicePreset().id, repeat: plan ? plan.repeat : taskRepeatNow(), mode, speedVersion, speedTier,
    ...(build ? { build } : {}),
    ...(typeof noviceCoachOn === "function" && noviceCoachOn() ? { coach: true } : {}) });
}

async function novicePlanAction(button, action, planId) {
  if (action === "autopilot-dismiss") {  // putting a card away needs no toast
    await postJsonResult("/api/do", { action, plan: planId }).catch(() => ({}));
    return refresh();
  }
  const questions = { "autopilot-stop": "停止这次训练？已经练出来的成绩和模型都会保留，之后还能继续。" };
  return act(button, { action, plan: planId }, questions[action]);
}

// Opens the score dialog and starts the most useful replay straight away: the best race, else how far it gets.
async function noviceWatch(job) {
  if (!job) return;
  await openAnalysis(job);
  const data = S.analysis?.data;
  if (!data || S.analysis.job !== job) return;
  if (data.replay || data.canReplay) return startAnalysisReplay();
  if (data.farthestReplay || data.canFarthestReplay) return startPartialReplay("farthest");
  if (data.lastReplay || data.canLastReplay) return startPartialReplay("last");
}

// The first visit opens the short explanation; after the first training it stays folded.
function initNoviceHelp() {
  const help = document.getElementById("noviceHelp");
  if (help && !localStorage.getItem("panel.noviceHelpSeen")) help.open = true;
}
