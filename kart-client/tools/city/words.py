"""Checks what the client says about every quest of 卡丁城 against the web client's own functions.

    python3 tools/city/words.py <file>    the file of the step "city words <file>" (Online/DevCity.cs)

Set the variables of the exporters.
"""
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from physics_scene import CLIENT, GAME, NATIVE, WORK, run

SOURCE = (GAME / "src/city/city-quests.ts").read_text("utf-8")


def part(name):
    """One of the functions that the web client keeps to itself."""
    begin = SOURCE.index(f"function {name}(")
    return SOURCE[begin:SOURCE.index("\n}\n", begin) + 3]


MAIN = """
import { tr } from "@head/i18n/locale.ts";
import { cityContentName } from "@head/i18n/catalogs/city-content-names.ts";
import { QUESTS, QUEST_NPCS, QUEST_RULES, compass, failureResult, failureText, formatDuration, limitShort, limitText, npcName, progressText, questGoal, questLabel,
  questMarks, questReady, questTitle, rewardText, shortName, successResult } from "@head/city/city-quest-data.ts";
%s
const hex = (color?: string) => (color?.match(/\\d+/g) ?? ["42", "55", "80"]).slice(0, 3).map(one => (+one).toString(16).padStart(2, "0")).join("");
const rows = (of: any) => `${of.heading}|${of.rows.map((row: any) => `${row.label}=${row.value}#${hex(row.color)}`).join(";")}|${of.note ?? ""}`;
const here = { x: -600, z: 0 }, speed = 91.4 / 3.6, left = 45678;
for (const quest of QUESTS as any[]) {
  const progress = { collisions: 1, collected: (quest.stops ?? []).map((_: any, i: number) => i === 0), signal: 3, satisfaction: 64 };
  const goal = hudGoal(quest, progress, here), parts = [hudHead(quest, progress)], kmh = Math.round(speed * 3.6);
  if (goal) parts.push(`${compass(here.x, here.z, goal.x, goal.z)} ${Math.round(Math.hypot(goal.x - here.x, goal.z - here.z))} m`);
  const status = progressText(quest, progress);
  if (status) parts.push(status);
  if (quest.kind === "speed") parts.push(kmh > quest.maxKmh ? `⚠ 超速！${kmh}/${quest.maxKmh} km/h` : `车速 ${kmh}/${quest.maxKmh} km/h`);
  if (quest.kind === "collision") parts.push(`碰撞 ${progress.collisions}/${quest.maxCollisions}`);
  if (quest.kind === "time") parts.push(`剩余 ${formatDuration(left)}`);
  const done = { elapsedMs: 61234, collisions: 1, exp: quest.exp, lucci: quest.lucci, walletLucci: 12345, satisfaction: 64, tip: 12, capped: true, levelUps: [{ level: 7, lucci: 500, koin: 0, coupon: 3 }] };
  console.log([quest.id, questLabel(quest), questGoal(quest), limitShort(quest), rewardText(quest), acceptText(quest), parts.join(" · "), rows(successResult(quest, done as any)),
    ["SPEED", "COLLISION", "TIMEOUT", "TELEPORT", "UNHAPPY", "EXITED", "OTHER"].map(reason => rows(failureResult(quest, reason, 4))).join("|"),
    questMarks(quest, progress).map(mark => mark.mark + mark.label).join(";")].join("\\t"));
}
"""

with tempfile.TemporaryDirectory(dir=WORK) as folder:
    source, tool = Path(folder, "words.ts"), Path(folder, "words.mjs")
    text = MAIN % "\n".join(part(name) for name in ("hudHead", "hudGoal", "acceptText"))
    source.write_text(text.replace("quest: QuestDef", "quest: any").replace("progress: QuestProgress", "progress: any"), "utf-8")
    run(["node", NATIVE / "tools" / "bundle-head.mjs", GAME, CLIENT, source, tool])
    web = subprocess.run(["node", tool], check=True, capture_output=True, text=True).stdout.rstrip("\n").split("\n")
own = Path(sys.argv[1]).read_text("utf-8").rstrip("\n").split("\n")
wrong = [(a, b) for a, b in zip(web, own) if a != b]
for a, b in wrong[:8]:
    for one, other in zip(a.split("\t"), b.split("\t")):
        if one != other:
            print(f"{a.split(chr(9))[0]}\n  web    {one}\n  client {other}")
print(f"{sum(a == b for a, b in zip(web, own))} of {len(web)} quests said alike, {len(own)} told")
sys.exit(bool(wrong) or len(own) != len(web))
