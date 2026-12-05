// Operation toasts and the persistent note list.
function note(ok, text, tone) {
  S.notes.unshift({ ok, text, at: new Date().toTimeString().slice(0, 8) });
  S.notes.length = Math.min(S.notes.length, 12);
  const toast = document.createElement("div");
  toast.className = "toast" + (ok ? "" : " bad") + (tone ? " " + tone : "");
  toast.textContent = text;
  $("#toasts").append(toast);
  setTimeout(() => toast.remove(), ok ? 7000 : 15000);
  renderNotes();
}

function renderNotes() {
  put("notes", `<h2>操作记录</h2>` + (S.notes.map(item => `<div class="note ${item.ok ? "" : "bad"}"><time>${item.at}</time><pre>${esc(item.text)}</pre></div>`).join("")
    || `<p class="dim">你点过的按钮和它们的结果会记在这里。</p>`));
}

// A task the page was watching stopped being active: say 报错 / 终止 in the corner.
function notifyJobChanges(jobs) {
  const first = S.jobStatus === null;
  if (first) S.jobStatus = {};
  const now = Date.now() / 1000;
  for (const job of jobs) {
    const before = S.jobStatus[job.name];
    S.jobStatus[job.name] = job.status;
    if (job.active) continue;
    const changed = before !== undefined && before !== job.status;
    const arrived = first && now - (job.ended || 0) < 60;
    if (!changed && !arrived) continue;
    if (job.status === "failed") {
      note(false, `任务 ${job.name} 报错退出。${job.error ? "原因：" + job.error : "打开历史任务的“...”可以看到详情。"}`);
    } else if (job.status === "stopped") {
      note(true, `任务 ${job.name} 已被停止，已经保存的模型和成绩都还在。`, "warn");
    }
  }
}
