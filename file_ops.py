from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import shutil
import time
import uuid

from constants import IMAGE_EXTENSIONS


@dataclass
class FileOperation:
    kind: str  # move | copy | delete
    scope: str  # category | custom | delete
    target_key: str
    image_file: str
    json_file: str
    src_image: str
    src_json: str
    dst_image: str
    dst_json: str
    source_index: int
    backup_dir: str | None = None


def find_image_json_pairs(folder: str | None) -> list[tuple[str, str]]:
    if not folder or not os.path.isdir(folder):
        return []

    pairs: list[tuple[str, str]] = []
    for file_name in sorted(os.listdir(folder), key=str.lower):
        file_path = os.path.join(folder, file_name)
        if not os.path.isfile(file_path):
            continue

        ext = Path(file_name).suffix.lower()
        if ext not in IMAGE_EXTENSIONS:
            continue

        json_name = Path(file_name).with_suffix(".json").name
        json_path = os.path.join(folder, json_name)
        if os.path.exists(json_path):
            pairs.append((file_name, json_name))

    return pairs


def _require_destination_free(dst_image: str, dst_json: str) -> None:
    if os.path.exists(dst_image) or os.path.exists(dst_json):
        raise FileExistsError("В папке назначения уже есть файл с таким именем.")


def _require_source_pair(src_image: str, src_json: str) -> None:
    if not os.path.exists(src_image) or not os.path.exists(src_json):
        raise FileNotFoundError("Не найдена полная исходная пара файлов: изображение + JSON.")


def create_pair_operation(
    *,
    kind: str,
    scope: str,
    target_key: str,
    source_folder: str,
    destination_folder: str,
    image_file: str,
    json_file: str,
    source_index: int,
) -> FileOperation:
    src_image = os.path.join(source_folder, image_file)
    src_json = os.path.join(source_folder, json_file)
    dst_image = os.path.join(destination_folder, image_file)
    dst_json = os.path.join(destination_folder, json_file)

    return FileOperation(
        kind=kind,
        scope=scope,
        target_key=target_key,
        image_file=image_file,
        json_file=json_file,
        src_image=src_image,
        src_json=src_json,
        dst_image=dst_image,
        dst_json=dst_json,
        source_index=source_index,
    )


def execute_move_or_copy(op: FileOperation) -> None:
    destination = Path(op.dst_image).parent
    destination.mkdir(parents=True, exist_ok=True)

    _require_source_pair(op.src_image, op.src_json)
    _require_destination_free(op.dst_image, op.dst_json)

    if op.kind == "move":
        moved_image = False
        try:
            shutil.move(op.src_image, op.dst_image)
            moved_image = True
            shutil.move(op.src_json, op.dst_json)
        except Exception:
            # Откат частично выполненного перемещения.
            if moved_image and os.path.exists(op.dst_image) and not os.path.exists(op.src_image):
                shutil.move(op.dst_image, op.src_image)
            raise

    elif op.kind == "copy":
        copied_image = False
        try:
            shutil.copy2(op.src_image, op.dst_image)
            copied_image = True
            shutil.copy2(op.src_json, op.dst_json)
        except Exception:
            # Удаляем частично созданную копию.
            if copied_image and os.path.exists(op.dst_image):
                os.remove(op.dst_image)
            if os.path.exists(op.dst_json):
                os.remove(op.dst_json)
            raise
    else:
        raise ValueError(f"Неподдерживаемый тип операции: {op.kind}")


def create_delete_operation(
    *,
    source_folder: str,
    backup_root: str,
    image_file: str,
    json_file: str,
    source_index: int,
) -> FileOperation:
    src_image = os.path.join(source_folder, image_file)
    src_json = os.path.join(source_folder, json_file)

    stamp = time.strftime("%Y%m%d_%H%M%S")
    unique = uuid.uuid4().hex[:8]
    safe_stem = Path(image_file).stem[:60]
    backup_dir = os.path.join(backup_root, f"{safe_stem}_{stamp}_{unique}")

    dst_image = os.path.join(backup_dir, image_file)
    dst_json = os.path.join(backup_dir, json_file)

    return FileOperation(
        kind="delete",
        scope="delete",
        target_key="delete",
        image_file=image_file,
        json_file=json_file,
        src_image=src_image,
        src_json=src_json,
        dst_image=dst_image,
        dst_json=dst_json,
        source_index=source_index,
        backup_dir=backup_dir,
    )


def execute_delete_to_backup(op: FileOperation) -> None:
    if op.kind != "delete":
        raise ValueError("Операция не является удалением.")

    _require_source_pair(op.src_image, op.src_json)
    Path(op.backup_dir or Path(op.dst_image).parent).mkdir(parents=True, exist_ok=True)
    _require_destination_free(op.dst_image, op.dst_json)

    moved_image = False
    try:
        shutil.move(op.src_image, op.dst_image)
        moved_image = True
        shutil.move(op.src_json, op.dst_json)
    except Exception:
        if moved_image and os.path.exists(op.dst_image) and not os.path.exists(op.src_image):
            shutil.move(op.dst_image, op.src_image)
        raise


def undo_operation(op: FileOperation) -> None:
    if op.kind in {"move", "delete"}:
        if os.path.exists(op.src_image) or os.path.exists(op.src_json):
            raise FileExistsError("Нельзя отменить операцию: в исходной папке уже есть файл с таким именем.")
        if not os.path.exists(op.dst_image) or not os.path.exists(op.dst_json):
            raise FileNotFoundError("Нельзя отменить операцию: не найдена полная пара файлов назначения.")

        moved_image = False
        try:
            shutil.move(op.dst_image, op.src_image)
            moved_image = True
            shutil.move(op.dst_json, op.src_json)
        except Exception:
            if moved_image and os.path.exists(op.src_image) and not os.path.exists(op.dst_image):
                shutil.move(op.src_image, op.dst_image)
            raise

        if op.kind == "delete" and op.backup_dir:
            try:
                Path(op.backup_dir).rmdir()
            except OSError:
                pass

    elif op.kind == "copy":
        if not os.path.exists(op.dst_image) and not os.path.exists(op.dst_json):
            raise FileNotFoundError("Нельзя отменить копирование: копии уже отсутствуют.")

        if os.path.exists(op.dst_image):
            os.remove(op.dst_image)
        if os.path.exists(op.dst_json):
            os.remove(op.dst_json)
    else:
        raise ValueError(f"Неподдерживаемый тип операции: {op.kind}")
