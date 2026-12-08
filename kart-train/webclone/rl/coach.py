"""AI 教练：把一次训练的成绩和设置交给大模型，换回一段大白话点评和下一轮训练的安排。

The coach reads what a training left behind (its settings, its timed races, its learning curve), asks a chat model
what to do next, and hands back advice the panel can show and dispatch: which saved network to continue from, for how
long, and which of the allowed settings to change. It never touches a training by itself: the panel dispatches, through
the same `continue-job` path as its buttons, and only values this module has checked against the allowed ranges.

Any service that speaks the OpenAI chat-completions format works (DeepSeek, OpenAI, relays): one POST to
<base>/chat/completions with the standard library, so the feature needs no extra package.

The API key stays on this computer in webclone/local/coach.json (a folder git ignores and the diagnostics bundle does
not collect). It is sent only to the service the user picked, and never back to the page.

What is sent to the service: map and kart names, training settings, race times and curve statistics. No file paths,
no computer name, nothing else from this machine.
"""
import json
import math
import os
import re
import statistics
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

# Model names as the services' own documentation listed them on 2026-12-04; the settings dialog reads the real
# list from the service (GET <base>/models) once a key is in, so a renamed model does not need a new release.
PROVIDERS = [
    {"id": "deepseek", "label": "DeepSeek", "baseUrl": "https://api.deepseek.com", "model": "deepseek-v4-pro",
     "models": ["deepseek-v4-pro", "deepseek-flash"], "keyUrl": "https://platform.deepseek.com/api_keys",
     "env": "DEEPSEEK_API_KEY", "note": "国内可以直接连，一般不用填代理。"},
    {"id": "openai", "label": "OpenAI", "baseUrl": "https://api.openai.com/v1", "model": "gpt-6.2-astra",
     "models": ["gpt-6.2-astra", "gpt-6.2-sol", "gpt-6.1-terra", "gpt-6-luna"],
     "keyUrl": "https://platform.openai.com/api-keys", "env": "OPENAI_API_KEY",
     "note": "在国内使用通常要填代理地址，否则连不上。"},
    {"id": "custom", "label": "其他（OpenAI 兼容接口）", "baseUrl": "", "model": "", "models": [], "keyUrl": "",
     "env": "", "note": "中转服务或其他兼容 /chat/completions 的服务：填它给你的接口地址和模型名。"},
]
DEFAULT_PROVIDER = "deepseek"
TRENDS = {"improving": "还在进步", "plateau": "进步停滞", "unstable": "忽快忽慢", "not_finishing": "还跑不完全程"}
TIMELINE = 30  # timed races sent, sampled evenly over the run
LEARNING = 12  # points of the learning curve sent
RECENT = 20  # timed races the "recent" figures look back over
MODEL_NAME = re.compile(r"[A-Za-z0-9][\w.:/@-]{0,99}")
RACE_LINE = re.compile(r"^RACE round=(\d+) hours=([\d.]+) (\w+) ([\d.]+) s \(([\d.]+) m\)(.*)$")
RACE_FIELD = re.compile(r"(\w+)=(-?[\d.]+)%?(?=\s|$)")
# log name -> name in the digest
RACE_FIELDS = {"boosters": "boosters", "mini_boosts": "miniBoosts", "exceeds": "exceeds", "drifting": "driftingPct",
               "collisions": "collisions", "end_nitro": "endNitro", "end_gauge": "endGauge",
               "final_500_s": "final500S",
               # 驾驶体检 (train.py TELEMETRY): where the race won or lost its time.
               "boost_pct": "boostPct", "wall_kmh": "wallKmh", "slow_s": "slowS", "path_ratio": "pathRatio",
               "start_s": "startS", "full_s": "fullS", "cut_s": "cutS", "avg_kmh": "avgKmh"}


class CoachError(Exception):
    """Something the user can act on, already in plain words. `status`: the HTTP status behind it, when there is one."""

    def __init__(self, text, status=None):
        super().__init__(text)
        self.status = status


def http(url, *, method="GET", headers=None, body=None, proxy="", timeout=300):
    """(status, text) of one request. A proxy given in the settings wins over the system's."""
    request = urllib.request.Request(url, data=body, method=method, headers=headers or {})
    opener = (urllib.request.build_opener(urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
              if proxy else urllib.request.build_opener())
    try:
        with opener.open(request, timeout=timeout) as response:
            return response.status, response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode("utf-8", "replace")


def provider_of(key):
    return next((row for row in PROVIDERS if row["id"] == key), None)


def race_rows(log_lines):
    """Every timed race of a training log, with the driving figures train.py prints beside the time."""
    rows = []
    for line in log_lines:
        match = RACE_LINE.match(line)
        if not match:
            continue
        row = {"h": float(match[2]), "outcome": match[3], "s": float(match[4]), "m": round(float(match[5]))}
        for name, value in RACE_FIELD.findall(match[6].split("|")[0]):
            if name in RACE_FIELDS:
                row[RACE_FIELDS[name]] = float(value) if "." in value else int(value)
        rows.append(row)
    return rows


def _sample(rows, count):
    """`count` rows spread evenly over `rows`, the first and the last always among them."""
    if len(rows) <= count:
        return list(rows)
    return [rows[round(index * (len(rows) - 1) / (count - 1))] for index in range(count)]


def _median(values, digits=2):
    values = [value for value in values if value is not None]
    return round(statistics.median(values), digits) if values else None


def learning_rows(progress_lines):
    """The learning curve of progress.csv as a few averaged points."""
    if len(progress_lines) < 2:
        return []
    header = progress_lines[0].split(",")
    wanted = {"hours": "h", "entropy": "entropy", "kl": "kl", "value_loss": "valueLoss", "fell": "fell",
              "stalled": "stalled", "episode_m_per_s": "episodeMps"}
    rows = []
    for line in progress_lines[1:]:
        values = line.split(",")
        if len(values) < len(header):
            continue
        entry = dict(zip(header, values))
        try:
            rows.append({short: float(entry[name]) for name, short in wanted.items()})
        except (KeyError, ValueError):
            continue
    if not rows:
        return []
    size = max(1, math.ceil(len(rows) / LEARNING))
    points = []
    for start in range(0, len(rows), size):
        chunk = rows[start:start + size]
        point = {"h": round(chunk[-1]["h"], 2)}
        for name, digits in (("entropy", 3), ("kl", 4), ("valueLoss", 4), ("fell", 3), ("stalled", 3), ("episodeMps", 1)):
            point[name] = round(sum(row[name] for row in chunk) / len(chunk), digits)
        points.append(point)
    return points


def digest(task, settings, switches_on, log_lines, progress_lines, *, history=(), previous=None):
    """What the coach is told about one training.

    task: plain facts for the reader (job, map, kart, stage, status, hours…), already free of paths and host names.
    settings: {flag: value} of the allowed settings the training ran with. switches_on: flags that were on.
    """
    races = race_rows(log_lines)
    finished = [row for row in races if row["outcome"] == "finished"]
    outcomes = {}
    for row in races:
        outcomes[row["outcome"]] = outcomes.get(row["outcome"], 0) + 1
    best = min(finished, key=lambda row: row["s"], default=None)
    recent = races[-RECENT:]
    recent_done = [row["s"] for row in recent if row["outcome"] == "finished"]
    quarter = max(1, len(finished) // 4)
    result = {
        "evaluations": len(races), "finished": len(finished), "outcomes": outcomes,
        "bestS": best["s"] if best else None, "bestAtHours": best["h"] if best else None,
        "firstQuarterMedianS": _median([row["s"] for row in finished[:quarter]]),
        "lastQuarterMedianS": _median([row["s"] for row in finished[-quarter:]]),
        "recentMedianS": _median(recent_done),
        "recentFastestS": min(recent_done, default=None), "recentSlowestS": max(recent_done, default=None),
        "recentFinished": f"{len(recent_done)}/{len(recent)}",
    }
    if not finished and races:
        result["farthestM"] = max(row["m"] for row in races)
    averages = {}
    for name in RACE_FIELDS.values():
        values = [row[name] for row in recent if name in row]
        if values:
            averages[name] = round(sum(values) / len(values), 2)
    return {
        "task": task, "settings": settings, "switchesOn": list(switches_on), "result": result,
        "bestRace": best, "recentAverages": averages, "timeline": _sample(races, TIMELINE),
        "learning": learning_rows(progress_lines),
        "rollbacks": sum(1 for line in log_lines if line.startswith("ROLLBACK")),
        "history": list(history), "previousAdvice": previous,
    }


def basis(log_lines, status):
    """What an advice was based on: asked again with nothing new, the saved answer is the answer."""
    races = race_rows(log_lines)
    return {"races": len(races), "status": status, "hours": races[-1]["h"] if races else 0.0}


def system_prompt(knobs, switches):
    def number(value):
        return f"{value:g}"
    knob_lines = "\n".join(f"- {flag}（{label}）：范围 {number(low)}–{number(high)}，标准值 {number(default)}"
                           f"{'，只能是整数' if kind is int else ''}。{text}"
                           for flag, label, kind, default, low, high, text in knobs)
    switch_lines = "\n".join(f"- {flag}（{label}）：{text}" for flag, label, text in switches)
    return f"""你是一位强化学习训练教练。学员是一个用 PPO 算法学开《跑跑卡丁车》赛道的神经网络，在模拟器里训练；看你建议的人不懂编程。你会收到一次训练的记录（JSON），请判断它练得怎么样，并安排下一轮训练。

训练是怎么回事：
- 奖励的单位是“沿赛道前进的米数”，下面各项奖励和扣分都折算成米。
- 标准做法分两步：第一步从零开始，带“攻气奖励”（--gauge-reward 100）学会跑完全程和漂移攒气；第二步从已有模型接着练，攻气奖励为 0，专心压圈速。
- 训练中每隔若干轮做一次正式计时赛：从正式起点跑完规定圈数。outcome 为 finished 才算完赛，fell 是掉出赛道，noProgress 是卡住不前进。
- 每一轮新训练都从上一轮存下的网络接着练：best 是计时赛最快那一刻的网络，last 是训练结束时的网络。
- 训练自带回滚保护：连续几次计时明显变差会自动回到 best；打开探索模式会关掉这个保护。

记录里的字段：
- task：这次训练的基本情况。settings：它用的设置。switchesOn：打开的开关。
- result：计时赛汇总（秒）。firstQuarterMedianS 和 lastQuarterMedianS 是前四分之一和后四分之一完赛成绩的中位数，两者接近说明后半程没有进步。
- timeline：按时间抽样的计时赛。h 训练到第几小时，s 用时秒，m 跑了多少米，boosters 用氮气次数，miniBoosts 小喷次数，exceeds 三段加速成功次数，driftingPct 漂移时间占比，collisions 碰墙的拍数（一拍 0.032 秒），endNitro 和 endGauge 是过线时剩下的氮气瓶数和气槽（剩得多说明最后一段浪费了），final500S 是最后 500 米用时。较新的训练还有“驾驶体检”：boostPct 全场处于氮气加速的时间占比（%），wallKmh 全场撞墙掉的车速总和（km/h，一次撞停大约掉 130，约等于丢 1.2 秒），slowS 低于本场中位车速六成的秒数，pathRatio 实际行驶路程÷赛道路程（越小走线越短，好的走线会小于 1），startS 从发车到跑出 200 米的用时，fullS 氮气瓶存满的秒数（存满时再集的气是白集的），cutS 被提前断掉的氮气秒数，avgKmh 平均车速。
- recentAverages：最近 {RECENT} 场计时赛这些数字的平均。bestRace：最快那一场。
- learning：训练过程抽样。entropy 是策略熵（越低动作越固定，降得很低说明它不再尝试新跑法），kl 是每轮策略的变化量，fell 和 stalled 是练习局里掉出赛道和卡住的比例，episodeMps 是练习局平均速度（米/秒）。
- rollbacks：触发了几次回滚。
- history：这张图、这辆车以前的训练，从旧到新。previousAdvice：你上一次给的建议和照做以后的结果。

你能调整的设置（只能用下面这些，名字原样填写）：
{knob_lines}

你能开关的选项：
{switch_lines}

你还要决定：从 best 还是 last 接着练；下一轮练多久（0.05 到 24 小时）。

怎么给建议：
- 只改有依据的设置，一次尽量少改（通常 0 到 3 项），每项说清楚依据。设置已经合适就不要改；成绩还在稳定进步时，“设置不动、接着练”往往就是最好的建议。
- 进步已经停滞时照实说，并挑一个最值得试的方向，不要把能改的都改一遍。
- previousAdvice 显示上次的改动让成绩变差时，换一个思路，不要在同一个方向上加码。
- 时长要和预期收益相称：还在快速进步可以多练，接近瓶颈时用短一些的时长先验证改动有没有用。
- 用大白话中文写，不用英文缩写；用到专业词时顺带解释它是什么意思。

只输出一个 JSON 对象，不要输出任何别的文字。格式如下：
{{
  "headline": "一句话总评，30 个字以内",
  "trend": "improving、plateau、unstable、not_finishing 四选一",
  "findings": ["你看到的现象和依据，2 到 4 条，每条一句话，带上具体数字"],
  "start": "best 或 last",
  "hours": 2,
  "settings": [{{"flag": "--entropy", "value": 0.005, "reason": "为什么这样改"}}],
  "switches": [{{"flag": "--explore", "on": true, "reason": "为什么"}}],
  "expect": "照这个安排练完，预期会怎样，一句话",
  "stop": false
}}
settings 和 switches 没有要改的就给空数组。stop 为 true 表示你判断成绩已经到了这套训练方法的瓶颈，再练意义不大。"""


def _text(value, limit):
    return re.sub(r"\s+", " ", str(value or "")).strip()[:limit]


def clean(raw, knobs, switches, current_settings, current_switches):
    """The model's answer, reduced to what the panel may show and dispatch: known settings inside their ranges."""
    if not isinstance(raw, dict):
        raise CoachError("AI 的回答不是约定的格式，再试一次。")
    kinds = {flag: (label, kind, low, high) for flag, label, kind, _, low, high, _ in knobs}
    defaults = {flag: default for flag, _, _, default, *_ in knobs}
    switch_names = {flag: label for flag, label, _ in switches}
    settings, seen = [], set()
    for entry in raw.get("settings") if isinstance(raw.get("settings"), list) else []:
        if not isinstance(entry, dict) or entry.get("flag") not in kinds or entry["flag"] in seen:
            continue
        flag, value = entry["flag"], entry.get("value")
        label, kind, low, high = kinds[flag]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            continue
        value = min(max(value, low), high)
        value = int(round(value)) if kind is int else float(f"{value:.6g}")
        before = current_settings.get(flag, defaults[flag])
        if math.isclose(value, before, rel_tol=1e-9, abs_tol=1e-12):
            continue  # "change" to the value it already has
        seen.add(flag)
        settings.append({"flag": flag, "label": label, "value": value, "before": before,
                         "reason": _text(entry.get("reason"), 300)})
    toggles, seen = [], set()
    for entry in raw.get("switches") if isinstance(raw.get("switches"), list) else []:
        if not isinstance(entry, dict) or entry.get("flag") not in switch_names or entry["flag"] in seen:
            continue
        on = entry.get("on")
        if not isinstance(on, bool) or on == (entry["flag"] in current_switches):
            continue
        seen.add(entry["flag"])
        toggles.append({"flag": entry["flag"], "label": switch_names[entry["flag"]], "on": on,
                        "reason": _text(entry.get("reason"), 300)})
    hours = raw.get("hours")
    if isinstance(hours, bool) or not isinstance(hours, (int, float)) or not math.isfinite(hours):
        hours = 1.0
    hours = min(max(round(hours * 20) / 20, 0.05), 24.0)
    findings = [_text(item, 300) for item in raw.get("findings") if isinstance(item, str)][:6] \
        if isinstance(raw.get("findings"), list) else []
    headline = _text(raw.get("headline"), 120)
    if not headline:
        raise CoachError("AI 的回答里没有内容，再试一次。")
    return {"headline": headline, "trend": raw.get("trend") if raw.get("trend") in TRENDS else "",
            "findings": [item for item in findings if item], "start": "last" if raw.get("start") == "last" else "best",
            "hours": hours, "settings": settings[:6], "switches": toggles[:4],
            "expect": _text(raw.get("expect"), 300), "stop": raw.get("stop") is True}


def apply(advice, settings, switches):
    """(settings, switches) of the next training: the old training's own, with the advice on top."""
    settings = {**settings, **{entry["flag"]: entry["value"] for entry in advice.get("settings", [])}}
    switches = set(switches)
    for entry in advice.get("switches", []):
        (switches.add if entry["on"] else switches.discard)(entry["flag"])
    return settings, sorted(switches)


def parse_json(text):
    """The JSON object in a model's reply, with or without a code fence or a sentence around it."""
    text = (text or "").strip()
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise CoachError("AI 没有按约定的格式回答，再试一次；总是这样就换一个模型。")
    try:
        return json.loads(text[start:end + 1])
    except ValueError:
        raise CoachError("AI 没有按约定的格式回答，再试一次；总是这样就换一个模型。") from None


class Coach:
    def __init__(self, folder, knobs, switches, *, transport=http, environ=os.environ, now=time.time):
        """
        folder: webclone/local. knobs: newmap.KNOBS rows the coach may set. switches: (flag, label, help) it may flip.
        transport: `http`, replaced in tests.
        """
        self.path = Path(folder) / "coach.json"
        self.cache = Path(folder) / "coach"
        self.knobs, self.switches = list(knobs), list(switches)
        self._transport, self._environ, self._now = transport, environ, now
        self._lock = threading.RLock()
        self._running, self._failed = {}, {}

    # ---- settings ----
    def _stored(self):
        try:
            data = json.loads(self.path.read_text("utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def settings(self):
        """The settings a request runs with, key included. Never sent to the page."""
        stored = self._stored()
        row = provider_of(stored.get("provider")) or provider_of(DEFAULT_PROVIDER)
        keys = stored.get("keys") if isinstance(stored.get("keys"), dict) else {}
        key = str(keys.get(row["id"]) or "")
        from_env = False
        if not key and row["env"] and self._environ.get(row["env"]):
            key, from_env = self._environ[row["env"]].strip(), True
        own = stored.get("providers", {}).get(row["id"], {}) if isinstance(stored.get("providers"), dict) else {}
        return {"provider": row["id"], "label": row["label"], "apiKey": key, "fromEnv": from_env,
                "model": str(own.get("model") or row["model"]),
                "baseUrl": str(own.get("baseUrl") or row["baseUrl"]).rstrip("/"),
                "proxy": str(stored.get("proxy") or "")}

    def configured(self):
        settings = self.settings()
        return bool(settings["apiKey"] and settings["model"] and settings["baseUrl"])

    def public(self):
        """What the page may know: everything but the key, of which it gets the last four characters."""
        settings = self.settings()
        key = settings.pop("apiKey")
        stored = self._stored()
        own = stored.get("providers") if isinstance(stored.get("providers"), dict) else {}
        keys = stored.get("keys") if isinstance(stored.get("keys"), dict) else {}
        providers = []
        for row in PROVIDERS:
            saved = own.get(row["id"], {}) if isinstance(own.get(row["id"]), dict) else {}
            has = bool(keys.get(row["id"])) or bool(row["env"] and self._environ.get(row["env"]))
            providers.append({**{name: row[name] for name in ("id", "label", "models", "keyUrl", "note")},
                              "model": str(saved.get("model") or row["model"]),
                              "baseUrl": str(saved.get("baseUrl") or row["baseUrl"]),
                              "defaultBaseUrl": row["baseUrl"], "hasKey": has})
        return {**settings, "hasKey": bool(key), "keyTail": key[-4:] if len(key) >= 12 else "",
                "configured": self.configured(), "providers": providers}

    def save(self, body):
        """Store what the settings dialog sent; an empty key keeps the one already saved for that service."""
        if not isinstance(body, dict):
            raise ValueError("设置内容无效。")
        row = provider_of(body.get("provider"))
        if not row:
            raise ValueError("不认识这个 AI 服务，刷新网页再选一次。")
        stored = self._stored()
        own = stored.get("providers", {}).get(row["id"], {}) if isinstance(stored.get("providers"), dict) else {}
        # A field the request leaves out keeps what was saved; one sent empty goes back to the service's default.
        model = str((body["model"] if "model" in body else own.get("model")) or row["model"]).strip()
        if not MODEL_NAME.fullmatch(model):
            raise ValueError("模型名要填服务商文档里的英文名，例如 " + (row["model"] or "deepseek-v4-pro") + "。")
        base = str((body["baseUrl"] if "baseUrl" in body else own.get("baseUrl")) or row["baseUrl"]).strip().rstrip("/")
        if base.endswith("/chat/completions"):
            base = base[:-len("/chat/completions")]
        address = urlparse(base)
        if address.scheme not in ("http", "https") or not address.hostname or len(base) > 300:
            raise ValueError("接口地址要以 https:// 开头，例如 https://api.deepseek.com 。")
        if address.username or address.password:
            raise ValueError("接口地址里不要带账号密码。")
        proxy = str((body["proxy"] if "proxy" in body else stored.get("proxy")) or "").strip()
        if proxy:
            address = urlparse(proxy)
            if address.scheme not in ("http", "https") or not address.hostname or len(proxy) > 200:
                raise ValueError("代理地址要写成 http://127.0.0.1:7890 这样（只支持 HTTP 代理）。")
        key = str(body.get("apiKey") or "").strip()
        if key and (len(key) < 8 or len(key) > 400 or re.search(r"\s|[^\x21-\x7e]", key)):
            raise ValueError("API Key 看起来不对：它是一串不带空格的英文和数字，从服务商网站原样复制过来。")
        with self._lock:
            stored = self._stored()
            keys = stored.get("keys") if isinstance(stored.get("keys"), dict) else {}
            providers = stored.get("providers") if isinstance(stored.get("providers"), dict) else {}
            if body.get("clearKey"):
                keys.pop(row["id"], None)
            elif key:
                keys[row["id"]] = key
            providers[row["id"]] = {"model": model, "baseUrl": base}
            self._write({"version": 1, "provider": row["id"], "keys": keys, "providers": providers, "proxy": proxy})
        return self.public()

    def _write(self, data):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        # The key is a password: only this user may read the file.
        with os.fdopen(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as file:
            json.dump(data, file, ensure_ascii=False, indent=1)
        try:
            os.chmod(temporary, 0o600)
        except OSError:
            pass
        temporary.replace(self.path)

    # ---- talking to the service ----
    def _call(self, path, payload=None, timeout=300):
        settings = self.settings()
        if not settings["apiKey"]:
            raise CoachError("还没有填 API Key：先在“AI 教练设置”里填好。")
        host = urlparse(settings["baseUrl"]).hostname or settings["baseUrl"]
        headers = {"Authorization": f"Bearer {settings['apiKey']}", "Accept": "application/json",
                   "User-Agent": "kart-train-panel"}
        body = None
        if payload is not None:
            headers["Content-Type"] = "application/json"
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        try:
            status, text = self._transport(settings["baseUrl"] + path, method="POST" if payload is not None else "GET",
                                           headers=headers, body=body, proxy=settings["proxy"], timeout=timeout)
        except (OSError, ValueError) as error:  # URLError, timeouts and refused connections are all OSError
            reason = getattr(error, "reason", None) or error
            raise CoachError(f"连不上 {host}（{type(reason).__name__}: {reason}）。检查网络"
                             + ("；OpenAI 在国内一般要在设置里填代理地址。" if "openai" in host else "，或在设置里填代理地址。")
                             ) from None
        if status >= 400:
            raise CoachError(self._problem(status, text, settings, host), status)
        try:
            return json.loads(text)
        except ValueError:
            raise CoachError(f"{host} 回的不是预期的内容：接口地址可能填错了（应该是 OpenAI 兼容接口的地址）。", 404) from None

    @staticmethod
    def _problem(status, text, settings, host):
        try:
            detail = json.loads(text).get("error")
            detail = detail.get("message") if isinstance(detail, dict) else detail
        except (ValueError, AttributeError):
            detail = ""
        detail = _text(detail, 200).replace(settings["apiKey"], "…")
        said = f" 服务商的原话：{detail}" if detail else ""
        if status in (401, 403):
            return f"API Key 不对或已经失效（{host} 返回 {status}）。到“AI 教练设置”里重新填一次。" + said
        if status == 402:
            return f"{settings['label']} 账户余额不足（402）：充值以后再试。" + said
        if status == 404:
            return f"模型名“{settings['model']}”或接口地址不对（404）：在设置里点“测试连接”，从列表里重新选模型。" + said
        if status == 429:
            return "请求太频繁，或者额度用完了（429）：过一会儿再试，或到服务商网站看余额。" + said
        if status >= 500:
            return f"{settings['label']} 那边暂时出错了（{status}）：过几分钟再试。" + said
        return f"{settings['label']} 没有接受这次请求（{status}）。" + said

    def models(self):
        """Model names the key may use, as the service lists them."""
        data = self._call("/models", timeout=30)
        rows = data.get("data") if isinstance(data, dict) else None
        names = sorted({str(row.get("id")) for row in rows or [] if isinstance(row, dict) and row.get("id")})
        return [name for name in names if MODEL_NAME.fullmatch(name)][:300]

    def chat(self, system, user, timeout=300):
        """The model's reply to one question, asked for as a JSON object."""
        settings = self.settings()
        payload = {"model": settings["model"], "response_format": {"type": "json_object"},
                   "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        try:
            data = self._call("/chat/completions", payload, timeout)
        except CoachError as error:
            # Some models and relays know no JSON mode; the prompt alone asks for JSON too.
            if error.status != 400:
                raise
            payload.pop("response_format")
            data = self._call("/chat/completions", payload, timeout)
        try:
            choice = data["choices"][0]
            content = choice["message"].get("content") or ""
        except (KeyError, IndexError, TypeError, AttributeError):
            raise CoachError("AI 服务回的内容读不懂：接口地址可能不是 OpenAI 兼容接口。") from None
        if not content.strip():
            if choice.get("finish_reason") == "length":
                raise CoachError("AI 的回答太长被截断了，再试一次；总是这样就换一个模型。")
            raise CoachError("AI 这次没有给出内容，再试一次。")
        return content

    def test(self):
        """Check the key and the model without spending more than a few tokens."""
        settings = self.settings()
        try:
            names = self.models()
        except CoachError as error:
            # A wrong key or no network is the answer; a relay without a model list is asked a real question instead.
            if error.status != 404:
                raise
            names = []
        if names and settings["model"] in names:
            return {"ok": True, "models": names, "text": f"连接正常，{settings['label']} 的模型 {settings['model']} 可以用。"}
        if names:
            return {"ok": False, "models": names,
                    "text": f"Key 是对的，但你的账户里没有叫“{settings['model']}”的模型：从列表里选一个再保存。"}
        self.chat("只用 JSON 回答。", '回复 {"ok": true} 这个 JSON。', timeout=60)
        return {"ok": True, "models": [], "text": f"连接正常，模型 {settings['model']} 有回应。"}

    def advise(self, facts, current_settings, current_switches):
        """Ask the model about one training: `facts` is digest()'s result."""
        if not self.configured():
            raise CoachError("还没有设置 AI 教练：先填 API Key。")
        reply = self.chat(system_prompt(self.knobs, self.switches), json.dumps(facts, ensure_ascii=False))
        return clean(parse_json(reply), self.knobs, self.switches, current_settings, current_switches)

    # ---- one advice per training, kept on disk ----
    def _file(self, job):
        if not re.fullmatch(r"[\w.-]{1,120}", job or ""):
            raise CoachError("任务名不对，刷新网页再试一次。")
        return self.cache / f"{job}.json"

    def record(self, job):
        try:
            data = json.loads(self._file(job).read_text("utf-8"))
        except (OSError, ValueError, CoachError):
            return None
        return data if isinstance(data, dict) and isinstance(data.get("advice"), dict) else None

    def _store(self, job, record):
        path = self._file(job)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(record, ensure_ascii=False, indent=1), "utf-8")
        temporary.replace(path)

    def request(self, job, gather, force=False):
        """Start an analysis in the background unless a current one exists. `gather()` -> (facts, basis, settings, switches)."""
        self._file(job)
        with self._lock:
            if job in self._running:
                return {"ok": True, "state": "running", "text": "教练正在看这次训练，稍等。"}
            self._failed.pop(job, None)
            self._running[job] = self._now()
        threading.Thread(target=self._work, args=(job, gather, force), daemon=True).start()
        return {"ok": True, "state": "running", "text": "已经把这次训练交给教练，通常一分钟内有回音。"}

    def _work(self, job, gather, force):
        try:
            self.analyse(job, gather, force)
        except CoachError as error:
            with self._lock:
                self._failed[job] = {"text": str(error), "at": self._now()}
        except Exception as error:  # a broken log or an unexpected reply must not kill the thread silently
            with self._lock:
                self._failed[job] = {"text": f"分析时出错：{type(error).__name__}: {error}", "at": self._now()}
        finally:
            with self._lock:
                self._running.pop(job, None)

    def analyse(self, job, gather, force=False):
        """The advice for a training, from disk when nothing changed since it was given."""
        facts, based_on, settings, switches = gather()
        saved = self.record(job)
        if saved and not force and saved.get("basis") == based_on:
            return saved
        if not based_on["races"]:
            raise CoachError("这次训练还没有做过计时赛，教练没有东西可看：等它练一会儿再问。")
        advice = self.advise(facts, settings, switches)
        used = self.settings()
        record = {"job": job, "at": self._now(), "provider": used["label"], "model": used["model"],
                  "basis": based_on, "advice": advice, "applied": (saved or {}).get("applied", []) if not force else []}
        self._store(job, record)
        return record

    def state(self, job, based_on=None):
        """What the page shows for a training: running, failed, or the saved advice (stale when races were added)."""
        with self._lock:
            running, failed = job in self._running, self._failed.get(job)
        saved = self.record(job)
        result = {"state": "running" if running else "failed" if failed else "done" if saved else "none",
                  "error": failed["text"] if failed and not running else "", "record": saved}
        if saved and based_on is not None:
            result["stale"] = saved.get("basis") != based_on
        return result

    def mark_applied(self, job, new_job):
        """Remember which training followed an advice, so the next advice can be told how it turned out."""
        with self._lock:
            saved = self.record(job)
            if not saved:
                return
            saved.setdefault("applied", []).append({"job": new_job, "at": self._now()})
            self._store(job, saved)

    def applied_to(self, new_job):
        """The advice a training was started from: (the analysed job, its record), or None."""
        try:
            files = sorted(self.cache.glob("*.json"))
        except OSError:
            return None
        for path in files:
            saved = self.record(path.stem)
            if saved and any(entry.get("job") == new_job for entry in saved.get("applied", [])):
                return path.stem, saved
        return None
