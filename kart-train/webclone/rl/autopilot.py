"""一键训练：把“第一步从零学”和“第二步接着练”连成一个计划，面板自己接力，不用人回来点第二下。

A plan is what a beginner asks for: this map, this kart, about this long. The panel dispatches step one and, once it
has ended with a finished race, step two by itself. A first step that never finished a race gets another go from its
last network before the plan gives up, with advice in plain words.

Plans are kept in webclone/local/autopilot.json, so a panel that was closed and opened again carries on (on macOS
and Linux the training itself keeps running while the panel is closed).

A plan may be led by the AI coach (教练带练, webclone/rl/coach.py): its second step is then split into rounds of the
same total length, and before each round the coach reads the training that just ended and sets the next one up.
A coach that cannot be reached never strands a plan: that round runs with the settings it had.

A plan without a coach follows the 学习链 (newmap.py CHAIN) when the panel hands one in: its second step is the
chain's later stages one after another, each started from the plan's fastest model so far with that stage's own
rewards, penalties and practice starts. Without a chain a plan is the two classic steps.

This module only decides. Every dispatch goes through the panel's own `act`, the same path as its buttons, and all
the facts it needs about the hub are handed in, so the rules can be tested without a hub, a worker or a model.
"""
import json
import re
import threading
import time
from pathlib import Path

# (hours of step one, hours of step two). 推荐 is the recipe the two standard steps were tuned with.
PRESETS = {
    "quick": {"label": "体验一下", "hours": (0.4, 0.6), "note": "先看看效果，成绩比较粗"},
    "standard": {"label": "推荐", "hours": (1.0, 2.0), "note": "大多数赛道够用"},
    "long": {"label": "冲成绩", "hours": (2.0, 6.0), "note": "适合睡前挂机"},
}
DEFAULT_PRESET = "standard"
ACTIVE = ("queued", "running", "stopping")
EXTRA_FIRST_STEPS = 2  # more goes at step one for a kart that has not finished a race yet
MIN_HOURS = 0.05  # the shortest training the panel accepts
KEEP = 20  # plans remembered
COACH_ROUNDS = {"quick": 2, "standard": 2, "long": 3}  # trainings the second step is split into when the coach leads
COACH_NOTES = 8  # coach decisions a plan keeps for its card
THINKING = "这一轮练完了，AI 教练正在看成绩、安排下一轮，通常一分钟内就好。"
THINKING_FIRST = "AI 教练正在看这辆车现有的成绩，马上安排这一轮怎么练，通常一分钟内就好。"
DISPATCHED = re.compile(r"任务 ([^\s（]+)（")
FULL = "占满"  # newmap.py's wording when every training slot of the computer is taken


def plain_error(text):
    """The last line that says something, without the packing list a dispatch prints first."""
    lines = [line.strip() for line in str(text or "").splitlines()
             if line.strip() and not line.startswith("RESULT packed ")]
    return lines[-1] if lines else "没有返回原因。"


class Autopilot:
    def __init__(self, path, *, hub_data, act, has_finished_model, has_saved_model, pick_machine, job_hours,
                 status_of=lambda job: job.get("status", ""), now=time.time, settle=3.0,
                 best_job=None, job_best=None, coach_ready=None, coach_ask=None, coach_state=None,
                 chain=None, chain_hours=None):
        """
        hub_data()                                   the hub's {"jobs": ..., "workers": ...}
        act(body)                                    the panel's action entry: {"ok": bool, "text": str}
        has_finished_model(track, kart, repeat, race, data)   this kart has a model that finished a race here
        has_saved_model(job)                         the job saved any network to continue from
        pick_machine(data)                           (the local training computer or None, why not)
        job_hours(job)                               hours a job has trained so far
        For 教练带练 (all optional; without them a plan is never coach-led):
        best_job(track, kart, repeat, race, data)    the job whose model is this kart's fastest here, or None
        job_best(job)                                a job's best race in seconds, or None
        coach_ready()                                the AI coach has a key and a model
        coach_ask(job)                               start the coach's analysis of a training (returns at once)
        coach_state(job)                             {"state": "none" | "running" | "done" | "failed", "advice": …,
                                                      "error": …, "stale": the training raced again since}
        For the 学习链 (both optional; without them a plan is the two classic steps):
        chain                                        the stages after the first, in order: [{"key", "label", "goal"}]
        chain_hours(total)                           hours of each of those stages when they share `total` hours
        """
        self.path = Path(path)
        self._hub_data, self._act = hub_data, act
        self._has_finished_model, self._has_saved_model = has_finished_model, has_saved_model
        self._pick_machine, self._job_hours, self._status_of = pick_machine, job_hours, status_of
        self._now, self._settle = now, settle
        self._best_job, self._job_best = best_job, job_best
        self._coach_ready, self._coach_ask, self._coach_state = coach_ready, coach_ask, coach_state
        self._chain, self._chain_hours = list(chain or []), chain_hours
        self._lock = threading.RLock()
        self._plans = self._load()

    # ---- storage ----
    def _load(self):
        try:
            plans = json.loads(self.path.read_text("utf-8")).get("plans", [])
        except (OSError, ValueError, AttributeError):
            return []
        return [plan for plan in plans if isinstance(plan, dict) and plan.get("id") and plan.get("track")]

    def _save(self):
        ended = [plan for plan in self._plans if plan["state"] != "running"]
        for plan in ended[:max(0, len(self._plans) - KEEP)]:
            self._plans.remove(plan)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps({"version": 1, "plans": self._plans}, ensure_ascii=False, indent=1), "utf-8")
        temporary.replace(self.path)

    def _find(self, plan_id):
        return next((plan for plan in self._plans if plan["id"] == plan_id), None)

    def _end(self, plan, state, message):
        plan.update(state=state, message=message, waiting=None, updated=self._now())
        return True

    # ---- dispatching ----
    def _new_job(self, before, plan, text):
        """The name of the job a dispatch just created: what newmap.py printed, checked against the hub."""
        named = DISPATCHED.search(text or "")
        deadline = time.monotonic() + self._settle
        while True:
            jobs = self._hub_data().get("jobs", {})
            if named and named[1] in jobs:
                return named[1]
            added = [name for name, job in jobs.items() if name not in before and job.get("worker") == plan["machine"]]
            if added:
                return max(added, key=lambda name: jobs[name].get("submitted", 0))
            if time.monotonic() >= deadline:
                return named[1] if named else None
            time.sleep(0.2)

    def _dispatch(self, plan, kind, hours, job=None, model=None, stage=None):
        """Start one training of the plan: (worked, why not, the new job)."""
        before = set(self._hub_data().get("jobs", {}))
        body = {"machine": plan["machine"], "hours": round(float(hours), 3)}
        if kind == "continue":
            body.update(action="continue-job", job=job)
        elif kind == "chain":  # a stage of the 学习链: its settings on top of `job`'s, starting from `model`
            body.update(action="continue-job", job=job, stage=stage, **({"model": model} if model else {}))
        elif kind == "coach":  # the settings of `job` with the coach's advice on top, starting from `model`
            body.update(action="continue-job", job=job, coach=True, model=model)
        else:
            # A plan for a built kart carries the build code as the fourth value of its race.
            mode, version, tier, *built = plan["race"]
            body.update(action=kind, track=plan["track"], kart=plan["kart"], repeat=plan["repeat"],
                        mode=mode, speedVersion=version, speedTier=tier, **({"build": built[0]} if built else {}))
        try:
            result = self._act(body)
        except Exception as error:  # a dispatch must never take the watcher down with it
            return False, f"{type(error).__name__}: {error}", None
        if not result.get("ok"):
            return False, plain_error(result.get("text") or result.get("error")), None
        name = self._new_job(before, plan, result.get("text", ""))
        if not name:
            return False, "任务已经派出，但面板没认出是哪一个；到“当前任务”页看一下。", None
        return True, "", name

    def _follow(self, plan, kind, hours, phase, message, job=None, model=None, stage=None):
        """Dispatch the plan's next training; a full computer is waited for, anything else ends the plan."""
        ok, why, name = self._dispatch(plan, kind, hours, job, model, stage)
        if ok:
            plan.update(job=name, jobs=[*plan["jobs"], name], phase=phase, message=message, waiting=None,
                        updated=self._now())
            return True
        if FULL in why:
            waiting = {"kind": kind, "hours": hours, "phase": phase, "message": message, "job": job, "model": model,
                       **({"stage": stage} if stage else {})}
            changed = plan.get("waiting") != waiting
            plan.update(waiting=waiting, message="这台电脑的训练位都在忙，空出来以后会自动接着练。", updated=self._now())
            return changed
        return self._end(plan, "failed", f"没能自动开始下一段训练：{why}")

    # ---- what the page asks for ----
    def start(self, track, kart, preset, repeat, race, names=None, coach=False, chain=False):
        if preset not in PRESETS:
            return {"ok": False, "text": "训练时长选项不认识，刷新网页再试一次。"}
        race = list(race)
        if coach and not (self._coach_ready and self._coach_ready()):
            return {"ok": False, "text": "AI 教练还没有设置好：先在右上角“AI 教练”里填 API Key，或者取消“教练带练”。"}
        with self._lock:
            if any(plan["state"] == "running" and self._same(plan, track, kart, repeat, race) for plan in self._plans):
                return {"ok": False, "text": "这张图、这辆车已经在一键训练里了：等它练完，或者先点“停止训练”。"}
            data = self._hub_data()
            machine, why = self._pick_machine(data)
            if not machine:
                return {"ok": False, "text": why}
            first, second = PRESETS[preset]["hours"]
            continuing = bool(self._has_finished_model(track, kart, repeat, tuple(race), data))
            now = self._now()
            plan = {"id": f"ap-{int(now * 1000)}", "track": track, "kart": kart, "repeat": repeat, "race": race,
                    "machine": machine, "preset": preset, "hours": [first, second],
                    "phase": "step2" if continuing else "step1", "continued": continuing,
                    "state": "running", "job": None, "jobs": [], "extra": 0, "message": "", "waiting": None,
                    "trackName": (names or {}).get("track", ""), "kartName": (names or {}).get("kart", ""),
                    "created": now, "updated": now}
            total = second if continuing else first + second
            origin = None
            if coach:
                rounds = COACH_ROUNDS[preset]
                plan["coach"] = {"hours": [round(second / rounds, 3)] * rounds, "round": 0, "asked": None, "notes": []}
                # A kart that already has a model: the coach reads that training first and sets up round one itself.
                origin = self._best_job(track, kart, repeat, tuple(race), data) if continuing and self._best_job else None
            staged = None
            if chain and not coach and self._chain and self._chain_hours:
                staged = {"stages": [stage["key"] for stage in self._chain],
                          "labels": [stage["label"] for stage in self._chain],
                          "goals": [stage.get("goal", "") for stage in self._chain],
                          "hours": list(self._chain_hours(second)), "round": 0}
                # A kart that already has a model goes straight to the chain's second stage, from that model.
                source = self._best_job(track, kart, repeat, tuple(race), data) if continuing and self._best_job else None
                if continuing and not source:
                    staged = None  # nothing to name as the start: the classic second step finds the model itself
            if origin:
                plan.update(origin=origin, message=THINKING_FIRST)
                plan["coach"]["asked"] = origin
                self._coach_ask(origin)
                job = None
            else:
                if staged:
                    plan["chain"] = staged
                if staged and continuing:
                    plan.update(origin=source, message=self._stage_message(staged, 0))
                    staged["round"] = 1
                    ok, why, job = self._dispatch(plan, "chain", staged["hours"][0], source, source, staged["stages"][0])
                else:
                    hours = first if not continuing else plan["coach"]["hours"][0] if coach else second
                    ok, why, job = self._dispatch(plan, "next" if continuing else "start", hours)
                if not ok:
                    return {"ok": False, "text": ("这台电脑同时能练的数量已经满了：等一个练完，或者到“当前任务”页停掉一个。"
                                                  if FULL in why else f"没能开始训练：{why}")}
                plan.update(job=job, jobs=[job])
                if coach and continuing:
                    plan["coach"]["round"] = 1
            # A newer plan for the same map and kart replaces the old result card.
            for old in self._plans:
                if old["state"] != "running" and self._same(old, track, kart, repeat, race):
                    old["dismissed"] = True
            self._plans.append(plan)
            self._save()
            led = "每练完一轮，AI 教练会看成绩并调整下一轮的设置。" if coach else ""
            later = "、".join(f"“{label}”" for label in staged["labels"]) if staged else ""
            return {"ok": True, "plan": plan["id"], "job": job,
                    "text": (f"开始了：AI 教练先看一下现有的成绩，再安排接下来约 {total:g} 小时怎么练。" if origin else
                             f"开始了：在已有成绩的基础上按学习链依次练{later}，共约 {total:g} 小时，中途不用管。"
                             if continuing and staged else
                             f"开始了：先打基础约 {first:g} 小时，再按学习链依次练{later}共约 {second:g} 小时，中途不用管。"
                             if staged else
                             f"开始了：在已有成绩的基础上再练约 {total:g} 小时。{led}" if continuing else
                             f"开始了：先打基础约 {first:g} 小时，再自动提成绩约 {second:g} 小时，中途不用管。{led}")}

    def stop(self, plan_id):
        with self._lock:
            plan = self._find(plan_id)
            if not plan:
                return {"ok": False, "text": "面板不认识这次训练，刷新网页再试一次。"}
            if plan["state"] != "running":
                return {"ok": True, "text": "这次训练已经结束了。"}
            job = self._hub_data().get("jobs", {}).get(plan["job"])
            if job and self._status_of(job) in ACTIVE:
                result = self._act({"action": "stop", "job": plan["job"]})
                if not result.get("ok"):
                    return {"ok": False, "text": f"没能停下来：{plain_error(result.get('text'))}"}
            self._end(plan, "stopped", "已停止。已经练出来的成绩和模型都还在，想继续时再点“继续训练”。")
            self._save()
            return {"ok": True, "text": "已停止训练，练出来的成绩和模型都保留着。"}

    def note_stopped(self, job):
        """The ordinary 停止 button was used on a job: its plan must not start the next step behind the user's back."""
        with self._lock:
            for plan in self._plans:
                if plan["state"] == "running" and plan["job"] == job:
                    self._end(plan, "stopped", "已停止。已经练出来的成绩和模型都还在，想继续时再点“继续训练”。")
                    self._save()

    def resume(self, plan_id):
        with self._lock:
            plan = self._find(plan_id)
            if not plan:
                return {"ok": False, "text": "面板不认识这次训练，刷新网页再试一次。"}
            if plan["state"] == "running":
                return {"ok": True, "text": "这次训练正在进行。"}
            if plan["state"] == "done":
                return {"ok": False, "text": "这次训练已经练完了；想更快就再点一次“开始训练”。"}
            data = self._hub_data()
            machine, why = self._pick_machine(data)
            if not machine:
                return {"ok": False, "text": why}
            plan["machine"] = machine
            first = plan["phase"] == "step1"
            coach = plan.get("coach")
            planned = plan["hours"][0 if first else 1]
            last = plan["job"]
            if coach and not first:
                planned = coach["hours"][max(coach["round"], 1) - 1]
                ended = last in data.get("jobs", {}) and self._status_of(data["jobs"][last]) == "done" if last else True
                if ended and coach["round"] < len(coach["hours"]):
                    # Stopped between two rounds: nothing to continue, the coach sets up the next round.
                    plan.update(state="running", message="", waiting=None, dismissed=False, updated=self._now())
                    self._save()
                    return {"ok": True, "text": "已继续：AI 教练接着安排下一轮。", "plan": plan["id"], "job": last}
            staged = plan.get("chain")
            if staged and not first:
                planned = staged["hours"][max(staged["round"], 1) - 1]
                ended = last in data.get("jobs", {}) and self._status_of(data["jobs"][last]) == "done" if last else False
                if ended and staged["round"] < len(staged["stages"]):
                    # Stopped between two stages: nothing to continue, the next tick starts the next stage.
                    plan.update(state="running", message="", waiting=None, dismissed=False, updated=self._now())
                    self._save()
                    return {"ok": True, "text": "已继续：接着练学习链的下一段。", "plan": plan["id"], "job": last}
            if last and last in data.get("jobs", {}) and self._has_saved_model(last):
                left = max(MIN_HOURS, round(planned - (self._job_hours(last) or 0.0), 2))
                if staged and not first and staged["round"] >= 1:
                    # The interrupted stage goes on as that stage (its settings, its name), not as a plain repeat.
                    ok, why, job = self._dispatch(plan, "chain", left, last, None, staged["stages"][staged["round"] - 1])
                else:
                    ok, why, job = self._dispatch(plan, "continue", left, last)
            elif not first and not self._has_finished_model(plan["track"], plan["kart"], plan["repeat"],
                                                             tuple(plan["race"]), data):
                return {"ok": False, "text": "没有找到可以接着练的模型：请重新点一次“开始训练”。"}
            else:
                ok, why, job = self._dispatch(plan, "start" if first else "next", planned)
            if not ok:
                return {"ok": False, "text": ("这台电脑同时能练的数量已经满了：等一个练完再点“继续训练”。"
                                              if FULL in why else f"没能继续训练：{why}")}
            plan.update(state="running", job=job, jobs=[*plan["jobs"], job], message="", waiting=None,
                        dismissed=False, updated=self._now())
            self._save()
            return {"ok": True, "text": "已接着上次的进度继续训练。", "plan": plan["id"], "job": job}

    def dismiss(self, plan_id):
        with self._lock:
            plan = self._find(plan_id)
            if plan and plan["state"] != "running":
                plan["dismissed"] = True
                self._save()
            return {"ok": True, "text": ""}

    @staticmethod
    def _same(plan, track, kart, repeat, race):
        return (plan["track"].lower() == str(track).lower() and plan["kart"] == kart and plan["repeat"] == repeat
                and list(plan["race"]) == list(race))

    # ---- following the hub ----
    def tick(self):
        """Look at every running plan once and take its next step when its training has ended."""
        with self._lock:
            running = [plan for plan in self._plans if plan["state"] == "running"]
            if not running:
                return False
            data = self._hub_data()
            changed = [self._advance(plan, data) for plan in running]
            if any(changed):
                self._save()
            return any(changed)

    def _advance(self, plan, data):
        waiting = plan.get("waiting")
        if waiting:
            return self._follow(plan, waiting["kind"], waiting["hours"], waiting["phase"], waiting["message"],
                                waiting.get("job"), waiting.get("model"), waiting.get("stage"))
        coach = plan.get("coach")
        if coach and plan.get("origin") and not plan["jobs"]:
            return self._coach_step(plan, plan["origin"])  # round one waits for the coach's reading of the old model
        job = data.get("jobs", {}).get(plan["job"])
        if job is None:
            return self._end(plan, "failed", "这次训练的记录找不到了。重新点一次“开始训练”就行。")
        status = self._status_of(job)
        if status in ACTIVE:
            return False
        if status == "failed":
            reason = str(job.get("error") or "").strip()
            return self._end(plan, "failed", "训练程序出错停下了" + (f"：{reason}" if reason else "。")
                             + " 可以点“继续训练”再试一次；还不行就在“服务诊断”里导出诊断包找人帮忙。")
        if status != "done":
            # stopped or killed without the plan's own stop: the background services or the computer went down
            return self._end(plan, "interrupted",
                             "训练中途被打断了（后台服务被关掉，或者电脑睡眠/重启了）。点“继续训练”接着练，已经学到的不会丢。")
        staged = plan.get("chain")
        if plan["phase"] == "step2":
            if coach and coach["round"] < len(coach["hours"]):
                return self._coach_step(plan, plan["job"])
            if staged and staged["round"] < len(staged["stages"]):
                return self._chain_step(plan)
            return self._end(plan, "done", "")
        first, second = plan["hours"]
        if self._has_finished_model(plan["track"], plan["kart"], plan["repeat"], tuple(plan["race"]), data):
            if coach:
                coach["round"] = 1
                return self._follow(plan, "next", coach["hours"][0], "step2", "")
            if staged:
                return self._chain_step(plan)
            return self._follow(plan, "next", second, "step2", "")
        if plan.get("extra", 0) < EXTRA_FIRST_STEPS and self._has_saved_model(plan["job"]):
            plan["extra"] = plan.get("extra", 0) + 1
            return self._follow(plan, "continue", first, "step1",
                                f"它还没学会完整跑完这张图，已自动加练第 {plan['extra']} 轮（约 {first:g} 小时）。", plan["job"])
        return self._end(plan, "failed",
                         "练了这么久，它还是没能完整跑完这张图。这张图对新手 AI 偏难："
                         "建议先换一张简单的图（比如“城镇 高速公路”）练练手，或者选“冲成绩”档给它更多时间。")

    # ---- 学习链 ----
    @staticmethod
    def _stage_message(staged, index):
        goal = staged.get("goals", [""] * len(staged["stages"]))[index]
        return f"学习链第 {index + 2} 段“{staged['labels'][index]}”" + (f"：{goal}。" if goal else "。")

    def _chain_step(self, plan):
        """Start the chain's next stage from the plan's fastest model so far."""
        staged = plan["chain"]
        index = staged["round"]
        source = self._fastest(plan, plan["job"] or plan.get("origin"))
        staged["round"] = index + 1
        return self._follow(plan, "chain", staged["hours"][index], "step2", self._stage_message(staged, index),
                            source, source, staged["stages"][index])

    # ---- 教练带练 ----
    def _say(self, plan, message):
        if plan.get("message") == message:
            return False
        plan.update(message=message, updated=self._now())
        return True

    def _fastest(self, plan, fallback):
        """The plan's training with the fastest race so far: a round that got slower is not built upon."""
        timed = [(self._job_best(name), name) for name in [*plan["jobs"], plan.get("origin")] if name] if self._job_best else []
        timed = [entry for entry in timed if entry[0] is not None]
        return min(timed)[1] if timed else fallback

    def _coach_step(self, plan, analysed):
        """Have the coach read `analysed` and start the plan's next round from what it says."""
        coach = plan["coach"]
        hours = coach["hours"][coach["round"]]
        number = coach["round"] + 1
        state = self._coach_state(analysed) if self._coach_state else {"state": "failed", "error": "面板没有接上 AI 教练。"}
        kind = state.get("state")
        if kind == "running":
            return self._say(plan, THINKING if plan["jobs"] else THINKING_FIRST)
        if kind == "done" and not state.get("stale"):
            advice = state.get("advice") or {}
            model = f"{analysed}:last" if advice.get("start") == "last" else self._fastest(plan, analysed)
            changes = [f"{entry['label']} {entry['before']:g} → {entry['value']:g}" for entry in advice.get("settings", [])] \
                + [f"{'打开' if entry['on'] else '关闭'}{entry['label']}" for entry in advice.get("switches", [])]
            coach.update(round=number, asked=None)
            coach["notes"] = [*coach["notes"], {"round": number, "headline": advice.get("headline", ""), "changes": changes,
                                                "from": model, "at": self._now()}][-COACH_NOTES:]
            message = f"第 {number} 轮按 AI 教练的安排在练：{advice.get('headline', '')}" \
                + (f"（改动：{'；'.join(changes)}）" if changes else "（设置没有改动）")
            return self._follow(plan, "coach", hours, "step2", message, analysed, model)
        if kind == "failed" and coach.get("asked") == analysed:
            # Asked and no answer: the plan goes on as if there were no coach for this round.
            why = str(state.get("error") or "没有回音").rstrip("。")
            coach.update(round=number, asked=None)
            coach["notes"] = [*coach["notes"], {"round": number, "headline": "", "changes": [], "failed": why,
                                                "at": self._now()}][-COACH_NOTES:]
            message = f"AI 教练这次没联系上（{why}）。第 {number} 轮先按原来的设置接着练，不耽误训练。"
            if plan["jobs"]:
                return self._follow(plan, "continue", hours, "step2", message, plan["job"])
            return self._follow(plan, "next", hours, "step2", message)
        # Not asked yet, the panel was restarted while it was thinking, or its answer is older than the last races.
        coach["asked"] = analysed
        if self._coach_ask:
            self._coach_ask(analysed)
        self._say(plan, THINKING if plan["jobs"] else THINKING_FIRST)
        return True

    @staticmethod
    def _unstarted(plan):
        """Hours of the plan's trainings that have not been dispatched yet."""
        coach, staged = plan.get("coach"), plan.get("chain")
        if plan["phase"] == "step1":
            return plan["hours"][1]
        if staged:
            return sum(staged["hours"][staged["round"]:])
        return sum(coach["hours"][coach["round"]:]) if coach else 0.0

    def run_forever(self, interval=10.0):
        while True:
            time.sleep(interval)
            try:
                self.tick()
            except Exception as error:  # keep watching: one bad read of the hub must not strand every plan
                print(f"一键训练检查失败：{type(error).__name__}: {error}", flush=True)

    # ---- what the page shows ----
    def view(self, rows):
        """Plans for the overview. `rows` are the panel's job rows by name (hours, planned, best, status…)."""
        with self._lock:
            plans = [dict(plan) for plan in self._plans if not plan.get("dismissed")]
        shown = []
        for plan in plans:
            mine = [rows[name] for name in plan["jobs"] if name in rows]
            current = rows.get(plan["job"]) or {}
            done = sum(float(row.get("hours") or 0) for row in mine)
            # A training that is over counts for what it trained, not for what was planned: one that was
            # stopped or interrupted early must not push the finish time out by the hours it never ran.
            total = sum(float(row.get("planned" if row.get("active") else "hours") or 0) for row in mine)
            if plan["state"] == "running":
                total += self._unstarted(plan)
            coach, staged = plan.get("coach"), plan.get("chain")
            timed = [row for row in mine if row.get("best") is not None]
            best = min((row["best"] for row in timed), default=None)
            best_job = min(timed, key=lambda row: row["best"]).get("name") if timed else None
            shown.append({
                "id": plan["id"], "track": plan["track"], "kart": plan["kart"], "repeat": plan["repeat"],
                "race": plan["race"], "trackName": plan.get("trackName") or plan["track"],
                "kartName": plan.get("kartName") or f"车型 {plan['kart']}",
                "preset": plan["preset"], "state": plan["state"], "phase": plan["phase"],
                "continued": bool(plan.get("continued")), "extra": plan.get("extra", 0),
                "waiting": bool(plan.get("waiting")), "message": plan.get("message", ""),
                "job": plan["job"], "jobs": plan["jobs"], "bestJob": best_job or plan["job"],
                "created": plan["created"], "updated": plan["updated"],
                "doneHours": round(done, 3), "totalHours": round(max(total, done), 3), "best": best,
                "jobHours": current.get("hours"), "jobPlanned": current.get("planned"),
                "jobStatus": current.get("status"), "finishedRace": best is not None,
                "canWatch": bool(timed or current.get("model") or current.get("last")),
                "coach": {"round": coach["round"], "rounds": len(coach["hours"]), "notes": coach["notes"],
                          "thinking": plan["state"] == "running" and bool(coach.get("asked"))} if coach else None,
                # 学习链: the stages after the first and how many of them have been started.
                "chain": {"round": staged["round"], "labels": staged["labels"], "stages": staged["stages"],
                          "hours": staged["hours"]} if staged else None,
            })
        return shown


def presets():
    return [{"id": key, "label": value["label"], "note": value["note"], "hours": list(value["hours"]),
             "total": sum(value["hours"]), "default": key == DEFAULT_PRESET} for key, value in PRESETS.items()]
