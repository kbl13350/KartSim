#!/usr/bin/env python3
"""After webui.py and webui_rooms.py, export the desktop UI in English and Korean.

The native UI shares its control identities, layout and hit boxes in all languages.
Only changed textures go in webui/en and webui/ko. The Chinese source is read-only.
Files from independent exports (such as event and social screens) are preserved.
"""
import base64
import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory

import web_export
import webui_captions

WEBUI = web_export.WORK.parent / "Unity/DesktopOnly/webui"
LOCALES = ("en", "ko")
# A copied resource retains its original filename in these parts of the desktop UI.
DIRECT = {
    "dialog/itemDictionary": ("myroom",),
    "stage_/garageX": ("garage",),
    "stage_/gachaUse": ("lottery",),
    "stage_/treasureHunt": ("lottery",),
    "stage_/mainMenu/riderSchool": ("school",),
    "stage_/mainMenu": ("school",),
    "stage_/mqReady": ("school",),
    "stage_/common": ("school",),
    "zeta_/cn/stage/mainMenu": ("school", "garage/ta"),
}
# The room and pause buttons have shorter names in Unity.
ROOM = {"btn_exit_": "leave", "btn_teamChange_": "team", "btn_set_": "settings",
        "btn_start_": "start", "btn_ready_": "ready", "btn_cancel_": "unready",
        "btn_gameStart": "count", "btn_Autostart_": "uncount"}
PAUSE = {"btn_singleAgain_": "again", "btn_menu_": "menu"}
SETTINGS_BUTTONS = ("ok", "cancel", "defaultGraphic", "defaultSound", "defaultKeyMap",
                    "openResources", "tab0", "tab1", "tab2", "tab3")


def destinations(root, path):
    folder, name = path.rsplit("/", 1)
    stem = re.sub(r"[^\w@-]", lambda m: f"~{ord(m[0]):x}", name.removesuffix(".png"), flags=re.ASCII)
    for group in DIRECT.get(folder, ()):
        for tag in ("", "@zz", "@cn"):
            candidate = f"{group}/{stem}{tag}.png"
            if (root / candidate).is_file():
                yield candidate
    if folder == "stage_/mqReady" and stem == "slotReady":
        yield "ui/room-tag-ready.png"
    if folder not in ("stage_/mqReady", "stage_/common") or stem[-1] not in "1234":
        return
    prefix, state = stem[:-1], int(stem[-1]) - 1
    if prefix == "btn_start_":
        # Practice, license and battle all use the same F5 action in three button sizes.
        for candidate in (f"school/battle-{stem}@zz.png", f"school/btn_singleStart_{state + 1}@zz.png",
                          f"solo/ready-start{state}.png"):
            if (root / candidate).is_file():
                yield candidate
    if prefix in ROOM:
        target = f"ui/room-{ROOM[prefix]}-{('up', 'over', 'down', 'off')[state]}.png"
        if (root / target).is_file():
            yield target
    if prefix in PAUSE and state < 3:
        yield f"solo/pause-{PAUSE[prefix]}{state}.png"


def templates(root, script, result):
    # Expose only these fixed desktop templates to the offline renderer. No user
    # photos, accounts or live lobby data are involved.
    stems = ("ui/home-board?-blank", "ui/home-pop-ok*", "ui/home-quickset", "ui/home-account",
             "ui/home-acc-*", "ui/home-quick-*", "ui/room-items-*", "ui/room-tracks-*", "ui/room-mode-*",
             "ui/room-tag-*", "ui/room-level", "ui/room-mix-*", "solo/ready-items?", "solo/ready-tracks?",
             "solo/picker-difficulty", "solo/ready-random")
    images = {path.relative_to(root).with_suffix("").as_posix(): base64.b64encode(path.read_bytes()).decode("ascii")
              for pattern in stems for path in root.glob(pattern + ".png")}
    result.write_text(f"globalThis.languageFolders={json.dumps(list(DIRECT))};\n"
                      f"globalThis.languagePlates={json.dumps(images)};\n" + script.read_text("utf-8"), "utf-8")
    return result


def render(scripts, locale, stage):
    def receive(name, data):
        kind, _, item = name.partition("/")
        if kind in ("picture", "file"):
            path = stage / (item if kind == "picture" else name)
            path = path.with_suffix(".png")
            if not path.resolve().is_relative_to(stage.resolve()):
                raise ValueError(name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        if name in ("home", "about"):
            if failures := json.loads(data).get("failed"):
                raise RuntimeError("\n".join(failures))
            (stage / f"{name}.json").write_bytes(data)

    for script, query, last in (("solo.js", {"parts": "menus,settings"}, "about"),
                                ("lobby.js", {"do": "localized"}, "done")):
        web_export.session(script, scripts[script], {**query, "locale": locale}, last, receive, 300)


def pack(root, stage, out):
    from PIL import Image

    solo = json.loads((root / "solo/solo.json").read_text("utf-8"))
    home = json.loads((stage / "home.json").read_text("utf-8"))
    bar = json.loads((root / "webui.json").read_text("utf-8"))["home"]["bar"]
    if [(b["name"], b["at"]) for b in bar] != [(b["name"], b["at"]) for b in home["bar"]]:
        raise ValueError("taskbar buttons no longer match the original layout")

    def keep(name, texture, fit=False):
        with Image.open(root / name) as original:
            # The two large cards can round one stage pixel wider. The pressed
            # pause state was photographed at 2x instead of its native 1x.
            if texture.size != original.size:
                if name.startswith("solo/menu-") or name.startswith("solo/1/menu-"):
                    if texture.height != original.height or abs(texture.width - original.width) > 2:
                        raise ValueError(f"{name}: unexpected menu dimensions")
                elif not fit and not (name.startswith("solo/pause-") and original.size == tuple(2 * n for n in texture.size)):
                    raise ValueError(f"{name}: {texture.size} != {original.size}")
                texture = texture.resize(original.size, Image.Resampling.LANCZOS)
            if texture.convert("RGBA") == original.convert("RGBA"):
                return
            if not texture.getbbox():
                raise ValueError(f"{name}: empty image")
            path = out / name
            path.parent.mkdir(parents=True, exist_ok=True)
            texture.save(path)

    for name, at in solo["plates"].items():
        if not name.startswith("settings"):
            continue
        source = name.replace("settings", "settings-page") if name[-1].isdigit() else name
        with Image.open(stage / f"{source}.png") as page:
            x, y, w, h = (round(2 * n) for n in at)
            box = (x, y, x + w, y + h)
            if page.getbbox() != box:
                raise ValueError(f"{name}: unexpected window bounds {page.getbbox()}, expected {box}")
            if name == "settings2":
                # Key names scroll independently. Clear the full label column, including long translations.
                left, top, _, height, _ = (round(2 * n) for n in solo["settings"]["keyView"])
                right = round(2 * solo["settings"]["places"]["2"]["drawKeyEdit:orgKey0"][0])
                page.paste(page.getpixel((right, top)), (left, top, right, top + height))
            keep(f"solo/{name}.png", page.crop(box))

    for pattern in ("menu-*.png", "1/menu-*.png", "settings-*.png", "home-*.png"):
        for file in stage.glob(pattern):
            name = ("ui/" if file.name.startswith("home-") else "solo/") + file.relative_to(stage).as_posix()
            if (root / name).is_file() and not file.name.startswith("settings-refused-"):
                with Image.open(file) as image:
                    keep(name, image)
    for file in (stage / "controls").rglob("*.png"):
        with Image.open(file) as image:
            keep(file.relative_to(stage / "controls").as_posix(), image)
    for i, source in enumerate(home["files"]):
        for name in destinations(root, source):
            with Image.open(stage / f"file/{i}.png") as image:
                keep(name, image, fit=source.startswith("stage_/mqReady/btn_start_"))

    buttons = [f"solo/settings-{button}{state}.png" for button in SETTINGS_BUTTONS for state in ("", "-over", "-down")]
    for name in ("ui/home-bar.png", "solo/settings0.png", "solo/settings1.png", "solo/settings2.png",
                 "solo/settings3.png", "solo/settings-refused-invalidKey.png", "solo/settings-refused-alreadyUsedKey.png",
                 *buttons):
        if not (out / name).is_file():
            raise ValueError(f"no translated image for {name}")


def install(stage, output):
    """Publish only the files from this run. Keep separately exported textures in both locales."""
    for locale in LOCALES:
        for source in (stage / locale).rglob("*"):
            if source.is_file():
                target = output / source.relative_to(stage)
                target.parent.mkdir(parents=True, exist_ok=True)
                source.replace(target)


def main():
    import locale_pictures

    scripts = {name: web_export.bundle(name) for name in ("solo.js", "lobby.js")}
    with TemporaryDirectory(dir=web_export.WORK) as temp:
        scripts["lobby.js"] = templates(WEBUI, scripts["lobby.js"], Path(temp) / "lobby.js")
        for locale in LOCALES:
            stage, out = Path(temp) / "src" / locale, Path(temp) / locale
            render(scripts, locale, stage)
            pack(WEBUI, stage, out)
        webui_captions.render(json.loads(webui_captions.MAPPING.read_text("utf-8")), output=Path(temp))
        for locale in LOCALES:
            files = [path for path in (Path(temp) / locale).rglob("*") if path.is_file()]
            print(f"{locale}: {len(files)} pictures, {sum(f.stat().st_size for f in files) / 1e6:.1f} MB")
        install(Path(temp), WEBUI)
    locale_pictures.build()


if __name__ == "__main__":
    main()
