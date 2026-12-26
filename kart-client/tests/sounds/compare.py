"""What each step of the same walk lets be heard in the web client and in this one: compare.py <web list> <own list>

Both lists are written by page.js (__heard()) and by -dev-sound; a step begins with a mark. A song that goes round has ~, a song that is stopped /.
Set aside, and counted in the last line: which of a theme's songs a race takes, that a song which plays once is over by itself (only the web client's
list tells it), and the sounds of the race itself (countdown, laps, engine), which are not this part.
"""
import json
import re
import sys

RACE = {"countdown", "? 1.76 s 1", "? 0.49 s 1"}
aside = 0


def read(path):
    global aside
    rows, steps, now, seen = [], {"(before)": []}, "(before)", {}
    for line in open(path, encoding="utf-8"):
        if line.lstrip().startswith("[["):
            rows += json.loads(line)
    for _, kind, *rest in sorted(rows, key=lambda row: row[0]):
        name = re.sub(r"^\? ([\d.]+)", lambda length: f"? {float(length[1]):.2f}", re.sub(r"^(village)\d?-.*", r"\1*", str(rest[0])))
        if kind == "mark":
            if name.startswith("recording"):
                continue
            seen[name] = seen.get(name, 0) + 1
            now = name if seen[name] == 1 else f"{name} {seen[name]}"
            steps[now] = []
        elif name in RACE or kind == "end" and name.startswith("main-game_") or kind == "start" and name == "hover" and "loop" in rest:
            aside += 1
        elif kind == "start":
            steps[now].append(name + ("~" if "loop" in rest else ""))
        elif kind in ("stop", "end") and re.search(r"[-*]", name):
            steps[now].append("/" + name)
    return steps


web, own = read(sys.argv[1]), read(sys.argv[2])
same = 0
for step, heard in web.items():
    heard, here = " ".join(heard), " ".join(own[step]) if step in own else "(no such step)"
    same += heard == here
    print(f"{'  ' if heard == here else '* '}{step:36s} {heard}" + ("" if heard == here else f"\n{'':38s} {here}"))
print(f"{same} of {len(web)} steps equal, {aside} lines set aside")
