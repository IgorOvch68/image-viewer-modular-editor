from __future__ import annotations

from dataclasses import dataclass, field
from copy import deepcopy
import json
import re
from pathlib import Path
from typing import Any
import shutil
import time

from constants import JSON_BACKUP_DIR_NAME, POLYGON_SAVE_PRECISION


Point = tuple[float, float]


@dataclass
class AnnotationTarget:
    class_id: str
    polygon: list[Point]
    raw: dict[str, Any] = field(default_factory=dict)

    def clone(self) -> "AnnotationTarget":
        return AnnotationTarget(
            class_id=str(self.class_id),
            polygon=[(float(x), float(y)) for x, y in self.polygon],
            raw=deepcopy(self.raw),
        )


def clone_targets(targets: list[AnnotationTarget]) -> list[AnnotationTarget]:
    return [target.clone() for target in targets]


def parse_polygon(polygon_raw: Any) -> list[Point]:
    points: list[Point] = []

    if polygon_raw is None:
        return points

    # Основной формат ваших JSON:
    # "{(461.856;441.329);(457.34;422.034);...}"
    if isinstance(polygon_raw, str):
        text = polygon_raw.strip()
        if not text:
            return points

        pattern = r"\(\s*(-?\d+(?:[.,]\d+)?)\s*;\s*(-?\d+(?:[.,]\d+)?)\s*\)"
        for x_str, y_str in re.findall(pattern, text):
            try:
                points.append((float(x_str.replace(",", ".")), float(y_str.replace(",", "."))))
            except ValueError:
                continue
        return points

    # Формат: [x1, y1, x2, y2, ...]
    if isinstance(polygon_raw, list) and polygon_raw and all(isinstance(v, (int, float)) for v in polygon_raw):
        if len(polygon_raw) >= 6 and len(polygon_raw) % 2 == 0:
            for i in range(0, len(polygon_raw), 2):
                points.append((float(polygon_raw[i]), float(polygon_raw[i + 1])))
            return points

    # Формат: [[x, y], [x, y], ...]
    if isinstance(polygon_raw, list):
        nested_points: list[Point] = []
        ok_nested = True
        for item in polygon_raw:
            if isinstance(item, (list, tuple)) and len(item) >= 2:
                x, y = item[0], item[1]
                if isinstance(x, (int, float)) and isinstance(y, (int, float)):
                    nested_points.append((float(x), float(y)))
                else:
                    ok_nested = False
                    break
            else:
                ok_nested = False
                break
        if ok_nested and nested_points:
            return nested_points

    # Формат: [{"x": x1, "y": y1}, ...]
    if isinstance(polygon_raw, list):
        dict_points: list[Point] = []
        ok_dict = True
        for item in polygon_raw:
            if not isinstance(item, dict):
                ok_dict = False
                break
            if "x" in item and "y" in item:
                x, y = item["x"], item["y"]
            elif "X" in item and "Y" in item:
                x, y = item["X"], item["Y"]
            else:
                ok_dict = False
                break
            if isinstance(x, (int, float)) and isinstance(y, (int, float)):
                dict_points.append((float(x), float(y)))
            else:
                ok_dict = False
                break
        if ok_dict and dict_points:
            return dict_points

    return []


def _format_number(value: float, precision: int = POLYGON_SAVE_PRECISION) -> str:
    text = f"{float(value):.{precision}f}"
    text = text.rstrip("0").rstrip(".")
    if text == "-0":
        text = "0"
    return text


def format_polygon(points: list[Point], precision: int = POLYGON_SAVE_PRECISION) -> str:
    pairs = []
    for x, y in points:
        pairs.append(f"({_format_number(x, precision)}; {_format_number(y, precision)})")
    return "{" + "; ".join(pairs) + "}"


def read_annotation_document(json_path: str | Path, debug: bool = True) -> tuple[dict[str, Any], list[AnnotationTarget]]:
    json_path = Path(json_path)
    targets_out: list[AnnotationTarget] = []

    try:
        with open(json_path, "r", encoding="utf-8-sig") as f:
            data = json.load(f)
    except Exception as e:
        if debug:
            print(f"Не удалось прочитать JSON {json_path}: {e}")
        return {}, targets_out

    if not isinstance(data, dict):
        data = {}

    raw_targets: list[Any] = []
    if isinstance(data.get("targets"), list):
        raw_targets = data["targets"]
    elif "polygon" in data:
        # Совместимость с упрощенным JSON, где polygon находится в корне.
        raw_targets = [data]

    for raw_target in raw_targets:
        if not isinstance(raw_target, dict):
            continue

        class_id_raw = raw_target.get("class_id", "")
        polygon_raw = raw_target.get("polygon")
        polygon = parse_polygon(polygon_raw)

        if polygon:
            targets_out.append(
                AnnotationTarget(
                    class_id=str(class_id_raw) if class_id_raw is not None else "",
                    polygon=polygon,
                    raw=deepcopy(raw_target),
                )
            )

    if debug:
        print(f"JSON: {json_path}")
        print(f"targets with polygons: {len(targets_out)}")
        for i, target in enumerate(targets_out, start=1):
            print(f"  target {i}: class_id='{target.class_id}', points={len(target.polygon)}")

    return data, targets_out


def read_annotation_targets(json_path: str | Path, debug: bool = True) -> list[AnnotationTarget]:
    _, targets = read_annotation_document(json_path, debug=debug)
    return targets


def build_data_with_targets(original_data: dict[str, Any], targets: list[AnnotationTarget]) -> dict[str, Any]:
    data = deepcopy(original_data) if isinstance(original_data, dict) else {}

    new_targets: list[dict[str, Any]] = []
    for target in targets:
        raw = deepcopy(target.raw) if isinstance(target.raw, dict) else {}
        raw["class_id"] = str(target.class_id)
        raw["polygon"] = format_polygon(target.polygon)
        new_targets.append(raw)

    # Сохраняем служебные targets без polygon, если такие были в исходном JSON.
    # Контурные targets управляются редактором, а объекты без polygon не должны
    # случайно исчезать при сохранении файла.
    preserved_targets_without_polygon: list[dict[str, Any]] = []
    original_targets = data.get("targets")
    if isinstance(original_targets, list):
        for raw_target in original_targets:
            if isinstance(raw_target, dict) and not parse_polygon(raw_target.get("polygon")):
                preserved_targets_without_polygon.append(deepcopy(raw_target))

    data["targets"] = new_targets + preserved_targets_without_polygon
    return data


def backup_json(json_path: str | Path, backup_root: str | Path | None = None) -> Path:
    json_path = Path(json_path)
    if backup_root is None:
        backup_dir = json_path.parent / JSON_BACKUP_DIR_NAME
    else:
        backup_dir = Path(backup_root)
    backup_dir.mkdir(parents=True, exist_ok=True)

    stamp = time.strftime("%Y%m%d_%H%M%S")
    backup_path = backup_dir / f"{json_path.stem}_{stamp}{json_path.suffix}"
    shutil.copy2(json_path, backup_path)
    return backup_path


def save_annotation_document(
    json_path: str | Path,
    original_data: dict[str, Any],
    targets: list[AnnotationTarget],
    *,
    make_backup: bool = True,
    backup_root: str | Path | None = None,
) -> Path | None:
    json_path = Path(json_path)
    json_path.parent.mkdir(parents=True, exist_ok=True)

    backup_path: Path | None = None
    if make_backup and json_path.exists():
        backup_path = backup_json(json_path, backup_root=backup_root)

    data = build_data_with_targets(original_data, targets)
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=4)

    return backup_path
