"""Shared, file-backed cosmetic choices for the panel and offline AI page."""
import json
import os
import tempfile
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SETTINGS = ROOT / "local" / "appearance.json"
CATEGORIES = {"character": 1, "paint": 2, "dye": 70}
DEFAULT_DRIVER_NAME = "AI车手"
KEY_STYLES = ("current", "compact", "minimal")
DEFAULTS = {**dict.fromkeys(CATEGORIES), "driverName": DEFAULT_DRIVER_NAME, "keyStyle": "current"}


@lru_cache(maxsize=4)
def catalog(api_dump=ROOT / "api"):
    items = json.loads((Path(api_dump) / "api_shop_catalog.json").read_text("utf-8"))["items"]
    return {key: [{"id": item["itemId"], "name": item["name"]} for item in items
                  if item.get("category") == category]
            for key, category in CATEGORIES.items()}


def validate(value, api_dump=ROOT / "api"):
    if not isinstance(value, dict) or not set(CATEGORIES).issubset(value) or set(value) - set(DEFAULTS):
        raise ValueError("请同时提交角色、车身喷漆和角色颜色，可选择默认。")
    driver_name = value.get("driverName", DEFAULT_DRIVER_NAME)
    if not isinstance(driver_name, str):
        raise ValueError("车手名必须是文字。")
    driver_name = driver_name.strip()
    if not 1 <= len(driver_name) <= 20 or any(ord(char) < 32 for char in driver_name):
        raise ValueError("车手名需为 1–20 个字符，且不能包含换行或控制字符。")
    key_style = value.get("keyStyle", "current")
    if key_style not in KEY_STYLES:
        raise ValueError("键位指示风格不存在，请刷新页面后重新选择。")
    choices = catalog(api_dump)
    for key in CATEGORIES:
        item_id = value[key]
        if item_id is not None and (type(item_id) is not int or
                                   item_id not in {row["id"] for row in choices[key]}):
            raise ValueError("外观选项不存在，请刷新页面后重新选择。")
    return {**DEFAULTS, **value, "driverName": driver_name, "keyStyle": key_style}


def load(path=None):
    path = Path(path) if path is not None else SETTINGS
    try:
        return validate(json.loads(path.read_text("utf-8")))
    except FileNotFoundError:
        return dict(DEFAULTS)


def save(value, path=None):
    value = validate(value)
    path = Path(path) if path is not None else SETTINGS
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temp_name = tempfile.mkstemp(dir=path.parent, prefix=".appearance-", suffix=".tmp")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(value, handle, ensure_ascii=False)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, path)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)
    return value


def unlock_inventory(payload, api_dump=ROOT / "api"):
    """Unlock cosmetics locally; keep existing quantities and all other equipment."""
    items = payload.setdefault("items", [])
    owned = {(item.get("category"), item.get("itemId")) for item in items
             if item.get("quantity", 0) > 0 and item.get("expiresAt") is None}
    for key, rows in catalog(api_dump).items():
        for row in rows:
            identity = (CATEGORIES[key], row["id"])
            if identity not in owned:
                items.append({"category": identity[0], "itemId": identity[1], "quantity": 1,
                              "expiresAt": None, "source": "offline-unlock"})
                owned.add(identity)
    return payload
