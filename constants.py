from __future__ import annotations

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".gif", ".webp"}

CATEGORY_KEYS = ("good", "doubtful", "bad")
CATEGORY_TITLES = {
    "good": "good",
    "doubtful": "doubtful",
    "bad": "bad",
}

BACKUP_DIR_NAME = "_viewer_deleted_backup"
JSON_BACKUP_DIR_NAME = "_json_backup"
CONFIG_FILE_NAME = "config.json"

# Экранный радиус захвата вершины/ребра при редактировании.
HANDLE_RADIUS_PX = 8
EDGE_RADIUS_PX = 8

# В JSON координаты будут сохраняться с указанной точностью.
POLYGON_SAVE_PRECISION = 6
