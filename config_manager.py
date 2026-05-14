from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from constants import CATEGORY_KEYS


def default_config() -> dict[str, Any]:
    return {
        "target_folder": None,
        "category_folders": {key: None for key in CATEGORY_KEYS},
        "custom_folder": None,
        "ask": True,
    }


def load_config(config_path: Path) -> dict[str, Any]:
    config = default_config()

    if not config_path.exists():
        return config

    try:
        with open(config_path, "r", encoding="utf-8-sig") as f:
            loaded = json.load(f)
    except Exception:
        return config

    if not isinstance(loaded, dict):
        return config

    config["target_folder"] = loaded.get("target_folder")
    config["custom_folder"] = loaded.get("custom_folder")
    config["ask"] = bool(loaded.get("ask", True))

    old_destination = loaded.get("destination_folder")
    category_folders = loaded.get("category_folders")

    if isinstance(category_folders, dict):
        for key in CATEGORY_KEYS:
            config["category_folders"][key] = category_folders.get(key)
    elif old_destination:
        # Совместимость со старыми config.json, где была одна папка назначения.
        config["category_folders"]["bad"] = old_destination

    return config


def save_config(config_path: Path, config: dict[str, Any]) -> None:
    config_path.parent.mkdir(parents=True, exist_ok=True)
    with open(config_path, "w", encoding="utf-8") as f:
        json.dump(config, f, ensure_ascii=False, indent=2)
