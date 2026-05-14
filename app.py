from __future__ import annotations

import os
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox

from PIL import Image, ImageOps, ImageTk

from annotations import (
    AnnotationTarget,
    clone_targets,
    read_annotation_document,
    save_annotation_document,
)
from config_manager import load_config, save_config
from constants import (
    BACKUP_DIR_NAME,
    CATEGORY_KEYS,
    CATEGORY_TITLES,
    CONFIG_FILE_NAME,
    EDGE_RADIUS_PX,
    HANDLE_RADIUS_PX,
    JSON_BACKUP_DIR_NAME,
)
from edit_state import EditState
from file_ops import (
    FileOperation,
    create_delete_operation,
    create_pair_operation,
    execute_delete_to_backup,
    execute_move_or_copy,
    find_image_json_pairs,
    undo_operation,
)
from geometry import nearest_edge_screen, nearest_vertex_screen, target_hit_index_screen
from path_utils import shorten_path_to_fit
from renderer import draw_targets, image_points_to_screen


class ImageViewerApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Просмотрщик и редактор контуров")
        self.root.geometry("1380x860")

        self.script_dir = Path(__file__).resolve().parent
        self.config_path = self.script_dir / CONFIG_FILE_NAME
        self.backup_root = self.script_dir / BACKUP_DIR_NAME
        self.json_backup_root = self.script_dir / JSON_BACKUP_DIR_NAME

        self.config = load_config(self.config_path)

        self.target_folder: str | None = self._valid_dir_or_none(self.config.get("target_folder"))
        self.category_folders: dict[str, str | None] = {}
        for key in CATEGORY_KEYS:
            folder = self.config.get("category_folders", {}).get(key)
            self.category_folders[key] = self._valid_dir_or_none(folder)
        self.custom_folder: str | None = self._valid_dir_or_none(self.config.get("custom_folder"))

        self.ask = tk.BooleanVar(value=bool(self.config.get("ask", True)))

        self.image_list: list[tuple[str, str]] = []
        self.current_index = 0

        self.zoom_factor = 1.0
        self.original_image: Image.Image | None = None
        self.tk_image: ImageTk.PhotoImage | None = None

        self.current_json_path: str | None = None
        self.current_json_data: dict = {}
        self.current_targets: list[AnnotationTarget] = []
        self.polygon_visible = True

        self.image_x0 = 0
        self.image_y0 = 0
        self.draw_w = 0
        self.draw_h = 0

        self.edit_state = EditState()
        self._updating_target_list = False
        self._updating_class_entry = False
        self._drag_undo_pushed = False

        self.last_category_operations: dict[str, FileOperation | None] = {key: None for key in CATEGORY_KEYS}
        self.last_custom_operation: FileOperation | None = None
        self.last_delete_operation: FileOperation | None = None

        self.folder_buttons: dict[str, tk.Button] = {}
        self.category_action_buttons: dict[tuple[str, str], tk.Button] = {}

        self.class_id_var = tk.StringVar()

        self.controls_section_collapsed = False
        self.editor_section_collapsed = False

        self._build_ui()
        self.class_id_var.trace_add("write", self.on_class_id_changed)

        self.update_folder_buttons()
        self.update_status()
        self.update_polygon_button()
        self.update_operation_buttons()
        self.update_editor_buttons()

        if self.target_folder and os.path.isdir(self.target_folder):
            self.load_images(reset_index=True)

    @staticmethod
    def _valid_dir_or_none(value) -> str | None:
        if value and isinstance(value, str) and os.path.isdir(value):
            return value
        return None

    def _build_ui(self) -> None:
        self.root.rowconfigure(0, weight=1)
        self.root.columnconfigure(0, weight=1)

        self.paned = tk.PanedWindow(self.root, orient=tk.HORIZONTAL, sashrelief=tk.RAISED, sashwidth=6)
        self.paned.grid(row=0, column=0, sticky="nsew")

        self.left_panel = tk.Frame(self.paned, padx=8, pady=8)
        self.right_panel = tk.Frame(self.paned)

        self.paned.add(self.left_panel, minsize=330, width=430)
        self.paned.add(self.right_panel, minsize=520)

        self._build_left_panel()
        self._build_canvas_panel()

    def _build_left_panel(self) -> None:
        self.left_panel.rowconfigure(0, weight=1)
        self.left_panel.columnconfigure(0, weight=1)

        # Левая панель статически разделена на две части:
        # 1) обычное управление просмотром/сортировкой;
        # 2) редактор контуров.
        # Разделитель между ними можно перемещать мышью по вертикали.
        self.left_splitter = tk.PanedWindow(
            self.left_panel,
            orient=tk.VERTICAL,
            sashrelief=tk.RAISED,
            sashwidth=6,
        )
        self.left_splitter.grid(row=0, column=0, sticky="nsew")

        self.controls_pane = tk.Frame(self.left_splitter)
        self.editor_pane = tk.Frame(self.left_splitter)

        self.left_splitter.add(self.controls_pane, minsize=34, height=520)
        self.left_splitter.add(self.editor_pane, minsize=34, height=300)

        self._build_controls_pane()
        self._build_editor_pane()

    def _build_controls_pane(self) -> None:
        self.controls_pane.rowconfigure(1, weight=1)
        self.controls_pane.columnconfigure(0, weight=1)

        header = tk.Frame(self.controls_pane)
        header.grid(row=0, column=0, sticky="ew", padx=2, pady=(0, 4))
        header.columnconfigure(0, weight=1)

        tk.Label(header, text="Управление", anchor="w", font=("Arial", 10, "bold")).grid(
            row=0, column=0, sticky="ew"
        )
        self.toggle_controls_button = tk.Button(
            header,
            text="Свернуть",
            width=12,
            command=self.toggle_controls_section,
        )
        self.toggle_controls_button.grid(row=0, column=1, sticky="e", padx=(6, 0))

        self.controls_content = tk.Frame(self.controls_pane)
        self.controls_content.grid(row=1, column=0, sticky="nsew")
        self.controls_content.rowconfigure(0, weight=1)
        self.controls_content.columnconfigure(0, weight=1)

        self.left_canvas = tk.Canvas(self.controls_content, highlightthickness=0)
        self.left_canvas.grid(row=0, column=0, sticky="nsew")

        self.left_scrollbar = tk.Scrollbar(self.controls_content, orient=tk.VERTICAL, command=self.left_canvas.yview)
        self.left_scrollbar.grid(row=0, column=1, sticky="ns")
        self.left_canvas.configure(yscrollcommand=self.left_scrollbar.set)

        self.controls_frame = tk.Frame(self.left_canvas, padx=8, pady=8)
        self.controls_window = self.left_canvas.create_window((0, 0), window=self.controls_frame, anchor="nw")

        self.controls_frame.columnconfigure(0, weight=1)
        self.controls_frame.bind("<Configure>", self._on_controls_configure, add="+")
        self.left_canvas.bind("<Configure>", self._on_left_canvas_configure, add="+")
        self.left_canvas.bind("<Enter>", self._bind_left_mousewheel, add="+")
        self.left_canvas.bind("<Leave>", self._unbind_left_mousewheel, add="+")

        self._build_folders_frame(row=0)
        self._build_info_frame(row=1)
        self._build_navigation_frame(row=2)
        self._build_categories_frame(row=3)
        self._build_delete_frame(row=4)
        self._build_custom_frame(row=5)

    def _build_editor_pane(self) -> None:
        self.editor_pane.rowconfigure(1, weight=1)
        self.editor_pane.columnconfigure(0, weight=1)

        header = tk.Frame(self.editor_pane)
        header.grid(row=0, column=0, sticky="ew", padx=2, pady=(0, 4))
        header.columnconfigure(0, weight=1)

        tk.Label(header, text="Редактор контуров", anchor="w", font=("Arial", 10, "bold")).grid(
            row=0, column=0, sticky="ew"
        )
        self.toggle_editor_button = tk.Button(
            header,
            text="Свернуть",
            width=12,
            command=self.toggle_editor_section,
        )
        self.toggle_editor_button.grid(row=0, column=1, sticky="e", padx=(6, 0))

        self.editor_content = tk.Frame(self.editor_pane)
        self.editor_content.grid(row=1, column=0, sticky="nsew")
        self.editor_content.rowconfigure(0, weight=1)
        self.editor_content.columnconfigure(0, weight=1)

        self.editor_canvas = tk.Canvas(self.editor_content, highlightthickness=0)
        self.editor_canvas.grid(row=0, column=0, sticky="nsew")

        self.editor_scrollbar = tk.Scrollbar(self.editor_content, orient=tk.VERTICAL, command=self.editor_canvas.yview)
        self.editor_scrollbar.grid(row=0, column=1, sticky="ns")
        self.editor_canvas.configure(yscrollcommand=self.editor_scrollbar.set)

        self.editor_controls_frame = tk.Frame(self.editor_canvas, padx=8, pady=8)
        self.editor_controls_window = self.editor_canvas.create_window(
            (0, 0), window=self.editor_controls_frame, anchor="nw"
        )
        self.editor_controls_frame.columnconfigure(0, weight=1)
        self.editor_controls_frame.bind("<Configure>", self._on_editor_controls_configure, add="+")
        self.editor_canvas.bind("<Configure>", self._on_editor_canvas_configure, add="+")
        self.editor_canvas.bind("<Enter>", self._bind_editor_mousewheel, add="+")
        self.editor_canvas.bind("<Leave>", self._unbind_editor_mousewheel, add="+")

        self._build_editor_frame(row=0, parent=self.editor_controls_frame)

    def _safe_paneconfig(self, pane: tk.Widget, **kwargs) -> None:
        try:
            self.left_splitter.paneconfig(pane, **kwargs)
        except tk.TclError:
            pass

    def toggle_controls_section(self) -> None:
        self.controls_section_collapsed = not self.controls_section_collapsed

        if self.controls_section_collapsed:
            self.controls_content.grid_remove()
            self.toggle_controls_button.config(text="Развернуть")
            self._safe_paneconfig(self.controls_pane, minsize=34, height=34)
        else:
            self.controls_content.grid(row=1, column=0, sticky="nsew")
            self.toggle_controls_button.config(text="Свернуть")
            self._safe_paneconfig(self.controls_pane, minsize=120, height=520)
            self.root.after_idle(self.update_folder_buttons)

    def toggle_editor_section(self) -> None:
        self.editor_section_collapsed = not self.editor_section_collapsed

        if self.editor_section_collapsed:
            self.editor_content.grid_remove()
            self.toggle_editor_button.config(text="Развернуть")
            self._safe_paneconfig(self.editor_pane, minsize=34, height=34)
        else:
            self.editor_content.grid(row=1, column=0, sticky="nsew")
            self.toggle_editor_button.config(text="Свернуть")
            self._safe_paneconfig(self.editor_pane, minsize=120, height=300)

    def _on_controls_configure(self, event=None) -> None:
        self.left_canvas.configure(scrollregion=self.left_canvas.bbox("all"))
        self.update_folder_buttons()

    def _on_left_canvas_configure(self, event=None) -> None:
        if event is not None:
            self.left_canvas.itemconfigure(self.controls_window, width=event.width)
        self.update_folder_buttons()

    def _bind_left_mousewheel(self, event=None) -> None:
        self.left_canvas.bind_all("<MouseWheel>", self._on_left_mousewheel)
        self.left_canvas.bind_all("<Button-4>", self._on_left_mousewheel)
        self.left_canvas.bind_all("<Button-5>", self._on_left_mousewheel)

    def _unbind_left_mousewheel(self, event=None) -> None:
        self.left_canvas.unbind_all("<MouseWheel>")
        self.left_canvas.unbind_all("<Button-4>")
        self.left_canvas.unbind_all("<Button-5>")

    def _on_left_mousewheel(self, event) -> None:
        if hasattr(event, "delta") and event.delta:
            self.left_canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")
            return

        if getattr(event, "num", None) == 4:
            self.left_canvas.yview_scroll(-1, "units")
        elif getattr(event, "num", None) == 5:
            self.left_canvas.yview_scroll(1, "units")

    def _on_editor_controls_configure(self, event=None) -> None:
        self.editor_canvas.configure(scrollregion=self.editor_canvas.bbox("all"))

    def _on_editor_canvas_configure(self, event=None) -> None:
        if event is not None:
            self.editor_canvas.itemconfigure(self.editor_controls_window, width=event.width)

    def _bind_editor_mousewheel(self, event=None) -> None:
        self.editor_canvas.bind_all("<MouseWheel>", self._on_editor_mousewheel)
        self.editor_canvas.bind_all("<Button-4>", self._on_editor_mousewheel)
        self.editor_canvas.bind_all("<Button-5>", self._on_editor_mousewheel)

    def _unbind_editor_mousewheel(self, event=None) -> None:
        self.editor_canvas.unbind_all("<MouseWheel>")
        self.editor_canvas.unbind_all("<Button-4>")
        self.editor_canvas.unbind_all("<Button-5>")

    def _on_editor_mousewheel(self, event) -> None:
        if hasattr(event, "delta") and event.delta:
            self.editor_canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")
            return

        if getattr(event, "num", None) == 4:
            self.editor_canvas.yview_scroll(-1, "units")
        elif getattr(event, "num", None) == 5:
            self.editor_canvas.yview_scroll(1, "units")

    def _build_folders_frame(self, row: int) -> None:
        frame = tk.LabelFrame(self.controls_frame, text="Папки")
        frame.grid(row=row, column=0, sticky="ew", pady=(0, 8))
        frame.columnconfigure(0, weight=1)

        self.folder_buttons["target"] = tk.Button(
            frame,
            text="Папка с изображениями",
            anchor="w",
            command=self.select_image_folder,
        )
        self.folder_buttons["target"].grid(row=0, column=0, sticky="ew", padx=6, pady=(6, 3))

        for i, key in enumerate(CATEGORY_KEYS, start=1):
            self.folder_buttons[key] = tk.Button(
                frame,
                text=f"Папка {key}",
                anchor="w",
                command=lambda k=key: self.select_category_folder(k),
            )
            self.folder_buttons[key].grid(row=i, column=0, sticky="ew", padx=6, pady=3)

    def _build_info_frame(self, row: int) -> None:
        frame = tk.LabelFrame(self.controls_frame, text="Информация")
        frame.grid(row=row, column=0, sticky="ew", pady=(0, 8))
        frame.columnconfigure(0, weight=1)

        self.image_name_label = tk.Label(frame, text="Текущее изображение: —", anchor="w", justify="left", wraplength=360)
        self.image_name_label.grid(row=0, column=0, sticky="ew", padx=6, pady=(6, 3))

        self.status_label = tk.Label(frame, text="Изображение 0 из 0", anchor="w")
        self.status_label.grid(row=1, column=0, sticky="ew", padx=6, pady=3)

        self.edit_status_label = tk.Label(frame, text="Редактор: выключен", anchor="w", justify="left", wraplength=360)
        self.edit_status_label.grid(row=2, column=0, sticky="ew", padx=6, pady=3)

        self.toggle_polygon_button = tk.Button(
            frame,
            text="Контур отсутствует",
            state="disabled",
            command=self.toggle_polygon_visibility,
        )
        self.toggle_polygon_button.grid(row=3, column=0, sticky="ew", padx=6, pady=(3, 6))

        self.ask_check = tk.Checkbutton(
            frame,
            text="Спрашивать",
            variable=self.ask,
            command=self.on_toggle_ask,
            anchor="w",
        )
        self.ask_check.grid(row=4, column=0, sticky="ew", padx=6, pady=(0, 6))

    def _build_editor_frame(self, row: int, parent: tk.Widget | None = None) -> None:
        if parent is None:
            parent = self.controls_frame

        frame = tk.LabelFrame(parent, text="Инструменты")
        frame.grid(row=row, column=0, sticky="ew", pady=(0, 8))
        frame.columnconfigure(0, weight=1)

        list_frame = tk.Frame(frame)
        list_frame.grid(row=0, column=0, sticky="ew", padx=6, pady=(6, 3))
        list_frame.columnconfigure(0, weight=1)

        self.targets_listbox = tk.Listbox(list_frame, height=5, exportselection=False)
        self.targets_listbox.grid(row=0, column=0, sticky="ew")
        self.targets_listbox.bind("<<ListboxSelect>>", self.on_target_selected)

        targets_scroll = tk.Scrollbar(list_frame, orient=tk.VERTICAL, command=self.targets_listbox.yview)
        targets_scroll.grid(row=0, column=1, sticky="ns")
        self.targets_listbox.configure(yscrollcommand=targets_scroll.set)

        class_frame = tk.Frame(frame)
        class_frame.grid(row=1, column=0, sticky="ew", padx=6, pady=3)
        class_frame.columnconfigure(1, weight=1)
        tk.Label(class_frame, text="class_id:").grid(row=0, column=0, sticky="w", padx=(0, 4))
        self.class_entry = tk.Entry(class_frame, textvariable=self.class_id_var, state="disabled")
        self.class_entry.grid(row=0, column=1, sticky="ew")

        row1 = tk.Frame(frame)
        row1.grid(row=2, column=0, sticky="ew", padx=6, pady=3)
        row1.columnconfigure(0, weight=1, uniform="editor")
        row1.columnconfigure(1, weight=1, uniform="editor")
        self.edit_selected_button = tk.Button(row1, text="Редактировать", command=self.start_edit_selected)
        self.edit_selected_button.grid(row=0, column=0, sticky="ew", padx=(0, 3))
        self.new_contour_button = tk.Button(row1, text="Новый контур", command=self.start_new_contour)
        self.new_contour_button.grid(row=0, column=1, sticky="ew", padx=(3, 0))

        row2 = tk.Frame(frame)
        row2.grid(row=3, column=0, sticky="ew", padx=6, pady=3)
        row2.columnconfigure(0, weight=1, uniform="editor2")
        row2.columnconfigure(1, weight=1, uniform="editor2")
        self.finish_new_button = tk.Button(row2, text="Завершить новый", command=self.finish_new_contour)
        self.finish_new_button.grid(row=0, column=0, sticky="ew", padx=(0, 3))
        self.delete_target_button = tk.Button(row2, text="Удалить объект", command=self.delete_active_target)
        self.delete_target_button.grid(row=0, column=1, sticky="ew", padx=(3, 0))

        row3 = tk.Frame(frame)
        row3.grid(row=4, column=0, sticky="ew", padx=6, pady=3)
        row3.columnconfigure(0, weight=1, uniform="editor3")
        row3.columnconfigure(1, weight=1, uniform="editor3")
        self.save_json_button = tk.Button(row3, text="Сохранить JSON", command=self.save_current_json)
        self.save_json_button.grid(row=0, column=0, sticky="ew", padx=(0, 3))
        self.cancel_edits_button = tk.Button(row3, text="Отменить правки", command=self.cancel_unsaved_edits)
        self.cancel_edits_button.grid(row=0, column=1, sticky="ew", padx=(3, 0))

        row4 = tk.Frame(frame)
        row4.grid(row=5, column=0, sticky="ew", padx=6, pady=3)
        row4.columnconfigure(0, weight=1, uniform="editor4")
        row4.columnconfigure(1, weight=1, uniform="editor4")
        self.undo_edit_button = tk.Button(row4, text="Отменить шаг", command=self.undo_edit_step)
        self.undo_edit_button.grid(row=0, column=0, sticky="ew", padx=(0, 3))
        self.redo_edit_button = tk.Button(row4, text="Повторить шаг", command=self.redo_edit_step)
        self.redo_edit_button.grid(row=0, column=1, sticky="ew", padx=(3, 0))

        self.editor_hint_label = tk.Label(
            frame,
            text="Клик внутри контура — включить редактор; клик вне контура — выйти. ЛКМ по вершине — переместить; двойной клик по ребру — добавить точку; Delete — удалить вершину.",
            anchor="w",
            justify="left",
            wraplength=360,
        )
        self.editor_hint_label.grid(row=6, column=0, sticky="ew", padx=6, pady=(3, 6))

    def _build_navigation_frame(self, row: int) -> None:
        frame = tk.LabelFrame(self.controls_frame, text="Навигация")
        frame.grid(row=row, column=0, sticky="ew", pady=(0, 8))
        frame.columnconfigure(0, weight=1, uniform="nav")
        frame.columnconfigure(1, weight=1, uniform="nav")
        frame.columnconfigure(2, weight=0)
        frame.columnconfigure(3, weight=1)

        self.prev_button = tk.Button(frame, text="Предыдущее", command=self.show_previous_image)
        self.prev_button.grid(row=0, column=0, sticky="ew", padx=(6, 3), pady=(6, 3))

        self.next_button = tk.Button(frame, text="Следующее", command=self.show_next_image)
        self.next_button.grid(row=0, column=1, sticky="ew", padx=(3, 6), pady=(6, 3))

        tk.Label(frame, text="№").grid(row=1, column=0, sticky="e", padx=(6, 3), pady=(3, 6))

        self.goto_entry = tk.Entry(frame, width=8)
        self.goto_entry.grid(row=1, column=1, sticky="ew", padx=(3, 3), pady=(3, 6))
        self.goto_entry.bind("<Return>", lambda event: self.goto_image_by_number())

        self.goto_button = tk.Button(frame, text="Перейти", command=self.goto_image_by_number)
        self.goto_button.grid(row=1, column=2, columnspan=2, sticky="ew", padx=(3, 6), pady=(3, 6))

    def _build_categories_frame(self, row: int) -> None:
        frame = tk.LabelFrame(self.controls_frame, text="Категории")
        frame.grid(row=row, column=0, sticky="nsew", pady=(0, 8))
        frame.columnconfigure(0, weight=1)

        for row_index, key in enumerate(CATEGORY_KEYS):
            category_frame = tk.Frame(frame, relief=tk.GROOVE, borderwidth=1)
            category_frame.grid(row=row_index, column=0, sticky="ew", padx=6, pady=(6 if row_index == 0 else 3, 3))
            category_frame.columnconfigure(0, weight=1)

            title = tk.Label(category_frame, text=CATEGORY_TITLES[key], anchor="w", font=("Arial", 9, "bold"))
            title.grid(row=0, column=0, sticky="ew", padx=5, pady=(4, 2))

            buttons_frame = tk.Frame(category_frame)
            buttons_frame.grid(row=1, column=0, sticky="ew", padx=5, pady=2)
            buttons_frame.columnconfigure(0, weight=1, uniform=f"cat_{key}")
            buttons_frame.columnconfigure(1, weight=1, uniform=f"cat_{key}")

            move_button = tk.Button(buttons_frame, text=f"Переместить в {key}", command=lambda k=key: self.perform_category_action(k, "move"))
            move_button.grid(row=0, column=0, sticky="ew", padx=(0, 3))

            copy_button = tk.Button(buttons_frame, text=f"Копировать в {key}", command=lambda k=key: self.perform_category_action(k, "copy"))
            copy_button.grid(row=0, column=1, sticky="ew", padx=(3, 0))

            undo_button = tk.Button(category_frame, text=f"Отменить из {key}", command=lambda k=key: self.undo_category_action(k), state="disabled")
            undo_button.grid(row=2, column=0, sticky="ew", padx=5, pady=(2, 5))

            self.category_action_buttons[(key, "move")] = move_button
            self.category_action_buttons[(key, "copy")] = copy_button
            self.category_action_buttons[(key, "undo")] = undo_button

    def _build_delete_frame(self, row: int) -> None:
        frame = tk.LabelFrame(self.controls_frame, text="Удаление")
        frame.grid(row=row, column=0, sticky="ew", pady=(0, 8))
        frame.columnconfigure(0, weight=1, uniform="delete")
        frame.columnconfigure(1, weight=1, uniform="delete")

        self.delete_button = tk.Button(frame, text="Удалить", command=self.delete_current_pair)
        self.delete_button.grid(row=0, column=0, sticky="ew", padx=(6, 3), pady=6)

        self.restore_delete_button = tk.Button(frame, text="Вернуть из Удалить", command=self.restore_deleted_pair, state="disabled")
        self.restore_delete_button.grid(row=0, column=1, sticky="ew", padx=(3, 6), pady=6)

    def _build_custom_frame(self, row: int) -> None:
        frame = tk.LabelFrame(self.controls_frame, text="Произвольная папка")
        frame.grid(row=row, column=0, sticky="ew")
        frame.columnconfigure(0, weight=1)

        self.folder_buttons["custom"] = tk.Button(frame, text="Выбрать произвольную папку", command=self.select_custom_folder, anchor="w")
        self.folder_buttons["custom"].grid(row=0, column=0, sticky="ew", padx=6, pady=(6, 3))

        buttons_frame = tk.Frame(frame)
        buttons_frame.grid(row=1, column=0, sticky="ew", padx=6, pady=3)
        buttons_frame.columnconfigure(0, weight=1, uniform="custom")
        buttons_frame.columnconfigure(1, weight=1, uniform="custom")

        self.custom_move_button = tk.Button(buttons_frame, text="Переместить в ...", command=lambda: self.perform_custom_action("move"))
        self.custom_move_button.grid(row=0, column=0, sticky="ew", padx=(0, 3))

        self.custom_copy_button = tk.Button(buttons_frame, text="Копировать в ...", command=lambda: self.perform_custom_action("copy"))
        self.custom_copy_button.grid(row=0, column=1, sticky="ew", padx=(3, 0))

        self.custom_undo_button = tk.Button(frame, text="Отменить", command=self.undo_custom_action, state="disabled")
        self.custom_undo_button.grid(row=2, column=0, sticky="ew", padx=6, pady=(3, 6))

    def _build_canvas_panel(self) -> None:
        self.right_panel.rowconfigure(0, weight=1)
        self.right_panel.columnconfigure(0, weight=1)

        self.canvas = tk.Canvas(self.right_panel, bg="#202020", highlightthickness=0)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.canvas.bind("<Configure>", self.on_canvas_resize)
        self.canvas.bind("<Enter>", self._focus_canvas)
        self.canvas.bind("<MouseWheel>", self.on_mouse_wheel)
        self.canvas.bind("<Button-4>", self.on_mouse_wheel)
        self.canvas.bind("<Button-5>", self.on_mouse_wheel)

        # События редактора контуров.
        self.canvas.bind("<ButtonPress-1>", self.on_canvas_left_press)
        self.canvas.bind("<B1-Motion>", self.on_canvas_left_drag)
        self.canvas.bind("<ButtonRelease-1>", self.on_canvas_left_release)
        self.canvas.bind("<Double-Button-1>", self.on_canvas_double_left)

        self.root.bind("<KeyPress-plus>", self.zoom_in)
        self.root.bind("<KeyPress-equal>", self.zoom_in)
        self.root.bind("<KeyPress-minus>", self.zoom_out)
        self.root.bind("<Delete>", self.delete_selected_vertex)
        self.root.bind("<Escape>", self.escape_editing)
        self.root.bind("<Control-z>", self.undo_edit_step)
        self.root.bind("<Control-y>", self.redo_edit_step)

    def _focus_canvas(self, event=None) -> None:
        self.canvas.focus_set()

    def _save_current_config(self) -> None:
        self.config["target_folder"] = self.target_folder
        self.config["category_folders"] = self.category_folders
        self.config["custom_folder"] = self.custom_folder
        self.config["ask"] = self.ask.get()
        save_config(self.config_path, self.config)

    def on_toggle_ask(self) -> None:
        self._save_current_config()

    def update_folder_buttons(self) -> None:
        if not self.folder_buttons:
            return

        if "target" in self.folder_buttons:
            self.folder_buttons["target"].config(text=shorten_path_to_fit(self.target_folder, self.folder_buttons["target"], "Изображения: "))

        for key in CATEGORY_KEYS:
            if key in self.folder_buttons:
                self.folder_buttons[key].config(text=shorten_path_to_fit(self.category_folders.get(key), self.folder_buttons[key], f"{key}: "))

        if "custom" in self.folder_buttons:
            self.folder_buttons["custom"].config(text=shorten_path_to_fit(self.custom_folder, self.folder_buttons["custom"], "Произвольная: "))

    def select_image_folder(self) -> None:
        if not self.ensure_can_leave_current_image():
            return

        initial_dir = self.target_folder if self.target_folder and os.path.isdir(self.target_folder) else str(self.script_dir)
        folder = filedialog.askdirectory(title="Выберите папку с изображениями", initialdir=initial_dir)
        if not folder:
            return

        self.target_folder = folder
        self.current_index = 0
        self.zoom_factor = 1.0
        self.original_image = None
        self.tk_image = None
        self.current_targets = []
        self.current_json_path = None
        self.current_json_data = {}
        self.edit_state.reset_for_new_image()

        self._save_current_config()
        self.update_folder_buttons()
        self.load_images(reset_index=True)

    def select_category_folder(self, key: str) -> None:
        current = self.category_folders.get(key)
        initial_dir = current if current and os.path.isdir(current) else str(self.script_dir)
        folder = filedialog.askdirectory(title=f"Выберите папку {key}", initialdir=initial_dir)
        if not folder:
            return

        self.category_folders[key] = folder
        self._save_current_config()
        self.update_folder_buttons()

    def select_custom_folder(self) -> str | None:
        initial_dir = self.custom_folder if self.custom_folder and os.path.isdir(self.custom_folder) else str(self.script_dir)
        folder = filedialog.askdirectory(title="Выберите произвольную папку", initialdir=initial_dir)
        if not folder:
            return None

        self.custom_folder = folder
        self._save_current_config()
        self.update_folder_buttons()
        return folder

    def load_images(self, reset_index: bool = False) -> None:
        self.image_list = find_image_json_pairs(self.target_folder)

        if reset_index:
            self.current_index = 0

        if not self.image_list:
            self.current_index = 0
            self.original_image = None
            self.tk_image = None
            self.current_targets = []
            self.current_json_path = None
            self.current_json_data = {}
            self.edit_state.reset_for_new_image()
            self.canvas.delete("all")
            self.refresh_target_list()
            self.update_image_info_label()
            self.update_status()
            self.update_polygon_button()
            self.update_editor_buttons()
            if self.target_folder:
                messagebox.showwarning("Предупреждение", "Нет пар: изображение + .json")
            return

        self.current_index = max(0, min(self.current_index, len(self.image_list) - 1))
        self.zoom_factor = 1.0
        self.show_image()

    def show_image(self) -> None:
        if not self.image_list or not self.target_folder:
            self.canvas.delete("all")
            self.original_image = None
            self.tk_image = None
            self.current_targets = []
            self.current_json_path = None
            self.current_json_data = {}
            self.edit_state.reset_for_new_image()
            self.refresh_target_list()
            self.update_image_info_label()
            self.update_status()
            self.update_polygon_button()
            self.update_editor_buttons()
            return

        image_file, json_file = self.image_list[self.current_index]
        image_path = os.path.join(self.target_folder, image_file)
        json_path = os.path.join(self.target_folder, json_file)

        if not os.path.exists(image_path) or not os.path.exists(json_path):
            self.load_images(reset_index=False)
            return

        try:
            with Image.open(image_path) as img:
                self.original_image = ImageOps.exif_transpose(img.copy())
        except Exception as e:
            messagebox.showerror("Ошибка", f"Не удалось открыть изображение:\n{e}")
            return

        self.current_json_path = json_path
        self.current_json_data, self.current_targets = read_annotation_document(json_path, debug=True)
        self.edit_state.reset_for_new_image()

        if self.current_targets:
            self.edit_state.active_target_index = 0

        self.refresh_target_list(selected_index=self.edit_state.active_target_index)
        self.update_class_entry_from_active()
        self.redraw_image()
        self.update_status()
        self.update_image_info_label()
        self.update_polygon_button()
        self.update_editor_buttons()

    def update_image_info_label(self) -> None:
        if not self.image_list or not self.target_folder:
            self.image_name_label.config(text="Текущее изображение: —")
            return

        image_file, _ = self.image_list[self.current_index]
        target_names = [t.class_id for t in self.current_targets if t.class_id]
        if target_names:
            text = f"Текущее изображение: {image_file}\nОбъекты: {', '.join(target_names)}"
        else:
            text = f"Текущее изображение: {image_file}\nОбъекты: —"
        self.image_name_label.config(text=text)

    def redraw_image(self) -> None:
        self.canvas.delete("all")

        if self.original_image is None:
            return

        canvas_width = max(1, self.canvas.winfo_width())
        canvas_height = max(1, self.canvas.winfo_height())

        src_w, src_h = self.original_image.size
        self.draw_w = max(1, int(src_w * self.zoom_factor))
        self.draw_h = max(1, int(src_h * self.zoom_factor))

        resized = self.original_image.resize((self.draw_w, self.draw_h), Image.Resampling.LANCZOS)
        self.tk_image = ImageTk.PhotoImage(resized)

        self.image_x0 = (canvas_width - self.draw_w) // 2
        self.image_y0 = (canvas_height - self.draw_h) // 2

        self.canvas.create_image(self.image_x0, self.image_y0, anchor=tk.NW, image=self.tk_image)

        should_draw = self.polygon_visible or self.edit_state.mode in {"edit", "create"}
        if should_draw:
            draw_targets(
                canvas=self.canvas,
                targets=self.current_targets,
                image_x0=self.image_x0,
                image_y0=self.image_y0,
                zoom_factor=self.zoom_factor,
                active_index=self.edit_state.active_target_index,
                edit_mode=self.edit_state.mode == "edit",
                selected_vertex_index=self.edit_state.selected_vertex_index,
                draft_points=self.edit_state.draft_points if self.edit_state.mode == "create" else None,
            )

    def update_status(self) -> None:
        total = len(self.image_list)
        current = self.current_index + 1 if total else 0
        self.status_label.config(text=f"Изображение {current} из {total}")

    def update_polygon_button(self) -> None:
        if self.current_targets or self.edit_state.draft_points:
            self.toggle_polygon_button.config(state="normal", text="Скрыть контур" if self.polygon_visible else "Показать контур")
        else:
            self.toggle_polygon_button.config(state="disabled", text="Контур отсутствует")

    def toggle_polygon_visibility(self) -> None:
        if not self.current_targets and not self.edit_state.draft_points:
            return
        self.polygon_visible = not self.polygon_visible
        self.update_polygon_button()
        self.redraw_image()

    def refresh_target_list(self, selected_index: int | None = None) -> None:
        if not hasattr(self, "targets_listbox"):
            return

        self._updating_target_list = True
        self.targets_listbox.delete(0, tk.END)
        for i, target in enumerate(self.current_targets):
            name = target.class_id if target.class_id else "<без class_id>"
            self.targets_listbox.insert(tk.END, f"{i}: {name} ({len(target.polygon)} точек)")

        if selected_index is not None and 0 <= selected_index < len(self.current_targets):
            self.targets_listbox.selection_set(selected_index)
            self.targets_listbox.see(selected_index)
        self._updating_target_list = False

    def on_target_selected(self, event=None) -> None:
        if self._updating_target_list:
            return

        selection = self.targets_listbox.curselection()
        if not selection:
            return

        index = int(selection[0])
        if self.edit_state.mode == "create" and self.edit_state.draft_points:
            messagebox.showwarning("Редактор", "Сначала завершите или отмените создание нового контура.")
            self.refresh_target_list(selected_index=self.edit_state.active_target_index)
            return

        self.edit_state.active_target_index = index
        self.edit_state.selected_vertex_index = None
        if self.edit_state.mode == "create":
            self.edit_state.mode = "idle"
            self.edit_state.draft_points = []
        self.update_class_entry_from_active()
        self.redraw_image()
        self.update_editor_buttons()

    def update_class_entry_from_active(self) -> None:
        self._updating_class_entry = True
        try:
            index = self.edit_state.active_target_index
            if index is not None and 0 <= index < len(self.current_targets):
                self.class_id_var.set(self.current_targets[index].class_id)
            elif self.edit_state.mode == "create":
                # Для нового контура поле оставляем доступным; пользователь вводит имя нового объекта.
                pass
            else:
                self.class_id_var.set("")
        finally:
            self._updating_class_entry = False

    def on_class_id_changed(self, *args) -> None:
        if self._updating_class_entry:
            return

        if self.edit_state.mode != "edit":
            return

        index = self.edit_state.active_target_index
        if index is None or not (0 <= index < len(self.current_targets)):
            return

        new_value = self.class_id_var.get().strip()
        if self.current_targets[index].class_id != new_value:
            self.current_targets[index].class_id = new_value
            self.edit_state.dirty = True
            self.refresh_target_list(selected_index=index)
            self.update_image_info_label()
            self.redraw_image()
            self.update_editor_buttons()

    def update_editor_buttons(self) -> None:
        mode = self.edit_state.mode
        active = self.edit_state.active_target_index is not None and 0 <= self.edit_state.active_target_index < len(self.current_targets)
        has_image = self.original_image is not None and self.current_json_path is not None

        if not hasattr(self, "edit_selected_button"):
            return

        self.edit_selected_button.config(state="normal" if has_image and active and mode != "create" else "disabled")
        self.new_contour_button.config(state="normal" if has_image and mode != "create" else "disabled")
        self.finish_new_button.config(state="normal" if mode == "create" and len(self.edit_state.draft_points) >= 3 else "disabled")
        self.delete_target_button.config(state="normal" if has_image and active and mode != "create" else "disabled")
        self.save_json_button.config(state="normal" if has_image and self.edit_state.dirty else "disabled")
        self.cancel_edits_button.config(state="normal" if has_image and (self.edit_state.dirty or mode != "idle") else "disabled")
        self.undo_edit_button.config(state="normal" if self.edit_state.undo_stack else "disabled")
        self.redo_edit_button.config(state="normal" if self.edit_state.redo_stack else "disabled")

        if mode in {"edit", "create"}:
            self.class_entry.config(state="normal")
        else:
            self.class_entry.config(state="disabled")

        dirty_text = "есть несохранённые изменения" if self.edit_state.dirty else "изменений нет"
        if mode == "idle":
            mode_text = "выключен"
        elif mode == "edit":
            mode_text = "редактирование существующего контура"
        else:
            mode_text = f"создание нового контура: {len(self.edit_state.draft_points)} точек"
        self.edit_status_label.config(text=f"Редактор: {mode_text}; {dirty_text}.")

    def start_edit_selected(self) -> None:
        index = self.edit_state.active_target_index
        if index is None or not (0 <= index < len(self.current_targets)):
            messagebox.showwarning("Редактор", "Выберите объект в списке targets.")
            return

        self.polygon_visible = True
        self.edit_state.mode = "edit"
        self.edit_state.selected_vertex_index = None
        self.edit_state.dragging = False
        self.edit_state.draft_points = []
        self.update_class_entry_from_active()
        self.update_polygon_button()
        self.redraw_image()
        self.update_editor_buttons()
        self.canvas.focus_set()

    def start_new_contour(self) -> None:
        if self.original_image is None:
            return
        if self.edit_state.dirty:
            answer = messagebox.askyesno("Редактор", "Есть несохранённые изменения. Продолжить создание нового контура без сохранения текущих правок?")
            if not answer:
                return

        self.polygon_visible = True
        self.edit_state.mode = "create"
        self.edit_state.active_target_index = None
        self.edit_state.selected_vertex_index = None
        self.edit_state.dragging = False
        self.edit_state.draft_points = []
        self._updating_class_entry = True
        try:
            self.class_id_var.set("")
        finally:
            self._updating_class_entry = False
        self.targets_listbox.selection_clear(0, tk.END)
        self.update_polygon_button()
        self.redraw_image()
        self.update_editor_buttons()
        self.canvas.focus_set()

    def finish_new_contour(self, confirm: bool = True) -> bool:
        if self.edit_state.mode != "create":
            return False
        if len(self.edit_state.draft_points) < 3:
            messagebox.showwarning("Редактор", "Для замкнутого контура нужно минимум 3 точки.")
            return False

        class_id = self.class_id_var.get().strip()
        if not class_id:
            messagebox.showwarning("Редактор", "Введите название объекта в поле class_id.")
            self.class_entry.focus_set()
            return False

        if confirm and not messagebox.askyesno("Редактор", f"Создать новый объект с class_id='{class_id}'?"):
            return False

        self.edit_state.push_undo(self.current_targets)
        new_target = AnnotationTarget(class_id=class_id, polygon=list(self.edit_state.draft_points), raw={})
        self.current_targets.append(new_target)
        self.edit_state.active_target_index = len(self.current_targets) - 1
        self.edit_state.mode = "edit"
        self.edit_state.selected_vertex_index = None
        self.edit_state.draft_points = []
        self.refresh_target_list(selected_index=self.edit_state.active_target_index)
        self.update_class_entry_from_active()
        self.update_image_info_label()
        self.redraw_image()
        self.update_polygon_button()
        self.update_editor_buttons()
        return True

    def delete_active_target(self) -> None:
        index = self.edit_state.active_target_index
        if index is None or not (0 <= index < len(self.current_targets)):
            return

        name = self.current_targets[index].class_id or f"target {index}"
        if not messagebox.askyesno("Редактор", f"Удалить объект '{name}' из текущего JSON?\nФайл изменится только после нажатия 'Сохранить JSON'."):
            return

        self.edit_state.push_undo(self.current_targets)
        self.current_targets.pop(index)
        if self.current_targets:
            self.edit_state.active_target_index = min(index, len(self.current_targets) - 1)
        else:
            self.edit_state.active_target_index = None
            self.edit_state.mode = "idle"
        self.edit_state.selected_vertex_index = None
        self.refresh_target_list(selected_index=self.edit_state.active_target_index)
        self.update_class_entry_from_active()
        self.update_image_info_label()
        self.redraw_image()
        self.update_polygon_button()
        self.update_editor_buttons()

    def save_current_json(self) -> bool:
        if not self.current_json_path:
            messagebox.showwarning("Редактор", "Нет текущего JSON-файла для сохранения.")
            return False

        if self.edit_state.mode == "create" and self.edit_state.draft_points:
            if len(self.edit_state.draft_points) < 3:
                messagebox.showwarning("Редактор", "Новый контур не завершён: нужно минимум 3 точки.")
                return False
            if not self.finish_new_contour(confirm=False):
                return False

        try:
            backup_path = save_annotation_document(
                self.current_json_path,
                self.current_json_data,
                self.current_targets,
                make_backup=True,
                backup_root=self.json_backup_root,
            )
        except Exception as e:
            messagebox.showerror("Ошибка", f"Не удалось сохранить JSON:\n{e}")
            return False

        # Перечитываем файл, чтобы raw-структуры targets соответствовали сохраненному JSON.
        self.current_json_data, self.current_targets = read_annotation_document(self.current_json_path, debug=False)
        if self.edit_state.active_target_index is not None:
            self.edit_state.active_target_index = min(self.edit_state.active_target_index, len(self.current_targets) - 1) if self.current_targets else None
        self.edit_state.dirty = False
        self.edit_state.undo_stack.clear()
        self.edit_state.redo_stack.clear()
        if self.edit_state.mode == "create":
            self.edit_state.mode = "idle"
        self.refresh_target_list(selected_index=self.edit_state.active_target_index)
        self.update_class_entry_from_active()
        self.update_image_info_label()
        self.redraw_image()
        self.update_editor_buttons()

        if backup_path:
            messagebox.showinfo("Сохранение", f"JSON сохранён.\nРезервная копия:\n{backup_path}")
        else:
            messagebox.showinfo("Сохранение", "JSON сохранён.")
        return True

    def cancel_unsaved_edits(self) -> None:
        if not self.current_json_path:
            return
        if self.edit_state.dirty and not messagebox.askyesno("Редактор", "Отменить все несохранённые правки и перечитать JSON с диска?"):
            return

        self.current_json_data, self.current_targets = read_annotation_document(self.current_json_path, debug=False)
        self.edit_state.reset_for_new_image()
        if self.current_targets:
            self.edit_state.active_target_index = 0
        self.refresh_target_list(selected_index=self.edit_state.active_target_index)
        self.update_class_entry_from_active()
        self.update_image_info_label()
        self.redraw_image()
        self.update_polygon_button()
        self.update_editor_buttons()

    def undo_edit_step(self, event=None):
        restored = self.edit_state.undo(self.current_targets)
        if restored is None:
            return "break"
        self.current_targets = restored
        if self.edit_state.active_target_index is not None and self.current_targets:
            self.edit_state.active_target_index = min(self.edit_state.active_target_index, len(self.current_targets) - 1)
        elif not self.current_targets:
            self.edit_state.active_target_index = None
        self.refresh_target_list(selected_index=self.edit_state.active_target_index)
        self.update_class_entry_from_active()
        self.update_image_info_label()
        self.redraw_image()
        self.update_editor_buttons()
        return "break"

    def redo_edit_step(self, event=None):
        restored = self.edit_state.redo(self.current_targets)
        if restored is None:
            return "break"
        self.current_targets = restored
        if self.edit_state.active_target_index is not None and self.current_targets:
            self.edit_state.active_target_index = min(self.edit_state.active_target_index, len(self.current_targets) - 1)
        elif not self.current_targets:
            self.edit_state.active_target_index = None
        self.refresh_target_list(selected_index=self.edit_state.active_target_index)
        self.update_class_entry_from_active()
        self.update_image_info_label()
        self.redraw_image()
        self.update_editor_buttons()
        return "break"

    def ensure_can_leave_current_image(self) -> bool:
        if not self.edit_state.dirty:
            return True

        answer = messagebox.askyesnocancel(
            "Несохранённые изменения",
            "Есть несохранённые изменения JSON.\n\nДа — сохранить и продолжить.\nНет — продолжить без сохранения.\nОтмена — остаться на текущем изображении.",
        )
        if answer is None:
            return False
        if answer is True:
            return self.save_current_json()
        # Нет: пользователь сознательно отбрасывает правки при переходе.
        self.edit_state.dirty = False
        return True

    def image_to_screen_points(self, points: list[tuple[float, float]]) -> list[tuple[float, float]]:
        return image_points_to_screen(points, self.image_x0, self.image_y0, self.zoom_factor)

    def target_index_at_screen_point(self, sx: float, sy: float) -> int | None:
        """
        Определяет, по какому объекту targets выполнен клик.
        Попаданием считается клик внутри полигона или рядом с его ребром.
        """
        if not self.current_targets:
            return None

        screen_polygons = [self.image_to_screen_points(target.polygon) for target in self.current_targets]
        return target_hit_index_screen(screen_polygons, (sx, sy), EDGE_RADIUS_PX)

    def activate_editor_for_target(self, index: int) -> None:
        """Включает режим редактирования для выбранного объекта."""
        if not (0 <= index < len(self.current_targets)):
            return

        self.polygon_visible = True
        self.edit_state.mode = "edit"
        self.edit_state.active_target_index = index
        self.edit_state.selected_vertex_index = None
        self.edit_state.dragging = False
        self.edit_state.draft_points = []

        self.refresh_target_list(selected_index=index)
        self.update_class_entry_from_active()
        self.update_polygon_button()
        self.redraw_image()
        self.update_editor_buttons()
        self.canvas.focus_set()

    def leave_contour_editor(self) -> None:
        """Выключает режим редактирования, не сбрасывая несохранённые изменения."""
        if self.edit_state.mode == "edit":
            self.edit_state.mode = "idle"
            self.edit_state.selected_vertex_index = None
            self.edit_state.dragging = False
            self._drag_undo_pushed = False
            self.update_class_entry_from_active()
            self.redraw_image()
            self.update_editor_buttons()

    def screen_to_image(self, sx: float, sy: float, clamp: bool = True) -> tuple[float, float]:
        x = (sx - self.image_x0) / self.zoom_factor
        y = (sy - self.image_y0) / self.zoom_factor
        if clamp and self.original_image is not None:
            w, h = self.original_image.size
            x = max(0.0, min(float(w - 1), x))
            y = max(0.0, min(float(h - 1), y))
        return x, y

    def on_canvas_left_press(self, event) -> str | None:
        if self.original_image is None:
            return None

        # Режим создания: каждый клик по изображению добавляет новую вершину.
        if self.edit_state.mode == "create":
            x, y = self.screen_to_image(event.x, event.y)
            self.edit_state.draft_points.append((x, y))
            self.edit_state.dirty = True
            self.redraw_image()
            self.update_polygon_button()
            self.update_editor_buttons()
            return "break"

        clicked_target_index = self.target_index_at_screen_point(event.x, event.y)

        # Обычный режим: клик внутри любого контура сразу включает редактор этого объекта.
        if self.edit_state.mode != "edit":
            if clicked_target_index is not None:
                self.activate_editor_for_target(clicked_target_index)
                return "break"
            return None

        # Режим редактирования: сначала проверяем захват вершины активного контура.
        index = self.edit_state.active_target_index
        if index is not None and 0 <= index < len(self.current_targets):
            screen_points = self.image_to_screen_points(self.current_targets[index].polygon)
            nearest = nearest_vertex_screen(screen_points, (event.x, event.y), HANDLE_RADIUS_PX)
            if nearest is not None:
                self.edit_state.selected_vertex_index = nearest
                self.edit_state.dragging = True
                self._drag_undo_pushed = False
                self.redraw_image()
                self.update_editor_buttons()
                return "break"

        # Клик внутри другого/того же контура оставляет редактор включённым и выбирает объект.
        if clicked_target_index is not None:
            if clicked_target_index != self.edit_state.active_target_index:
                self.activate_editor_for_target(clicked_target_index)
            else:
                self.edit_state.selected_vertex_index = None
                self.edit_state.dragging = False
                self.redraw_image()
                self.update_editor_buttons()
            return "break"

        # Клик вне всех контуров выключает редактор.
        self.leave_contour_editor()
        return "break"

    def on_canvas_left_drag(self, event) -> str | None:
        if self.edit_state.mode != "edit" or not self.edit_state.dragging:
            return None

        target_index = self.edit_state.active_target_index
        vertex_index = self.edit_state.selected_vertex_index
        if target_index is None or vertex_index is None:
            return "break"
        if not (0 <= target_index < len(self.current_targets)):
            return "break"
        if not (0 <= vertex_index < len(self.current_targets[target_index].polygon)):
            return "break"

        if not self._drag_undo_pushed:
            self.edit_state.push_undo(self.current_targets)
            self._drag_undo_pushed = True

        x, y = self.screen_to_image(event.x, event.y)
        self.current_targets[target_index].polygon[vertex_index] = (x, y)
        self.edit_state.dirty = True
        self.redraw_image()
        self.update_editor_buttons()
        return "break"

    def on_canvas_left_release(self, event) -> str | None:
        if self.edit_state.mode == "edit":
            self.edit_state.dragging = False
            self._drag_undo_pushed = False
            self.update_editor_buttons()
            return "break"
        return None

    def on_canvas_double_left(self, event) -> str | None:
        if self.edit_state.mode != "edit":
            return None

        target_index = self.edit_state.active_target_index
        if target_index is None or not (0 <= target_index < len(self.current_targets)):
            return "break"

        target = self.current_targets[target_index]
        screen_points = self.image_to_screen_points(target.polygon)
        edge_index = nearest_edge_screen(screen_points, (event.x, event.y), EDGE_RADIUS_PX)
        if edge_index is None:
            return "break"

        self.edit_state.push_undo(self.current_targets)
        x, y = self.screen_to_image(event.x, event.y)
        insert_at = edge_index + 1
        target.polygon.insert(insert_at, (x, y))
        self.edit_state.selected_vertex_index = insert_at
        self.edit_state.dirty = True
        self.refresh_target_list(selected_index=target_index)
        self.redraw_image()
        self.update_editor_buttons()
        return "break"

    def delete_selected_vertex(self, event=None):
        if self.edit_state.mode == "create":
            if self.edit_state.draft_points:
                self.edit_state.draft_points.pop()
                self.edit_state.dirty = True
                self.redraw_image()
                self.update_editor_buttons()
            return "break"

        if self.edit_state.mode != "edit":
            return None

        target_index = self.edit_state.active_target_index
        vertex_index = self.edit_state.selected_vertex_index
        if target_index is None or vertex_index is None:
            return "break"
        if not (0 <= target_index < len(self.current_targets)):
            return "break"

        target = self.current_targets[target_index]
        if len(target.polygon) <= 3:
            messagebox.showwarning("Редактор", "Нельзя удалить вершину: в контуре должно остаться минимум 3 точки.")
            return "break"
        if not (0 <= vertex_index < len(target.polygon)):
            return "break"

        self.edit_state.push_undo(self.current_targets)
        target.polygon.pop(vertex_index)
        self.edit_state.selected_vertex_index = None
        self.edit_state.dirty = True
        self.refresh_target_list(selected_index=target_index)
        self.redraw_image()
        self.update_editor_buttons()
        return "break"

    def escape_editing(self, event=None):
        if self.edit_state.mode == "create" and self.edit_state.draft_points:
            if not messagebox.askyesno("Редактор", "Отменить создание нового контура?"):
                return "break"
            self.edit_state.draft_points = []
            self.edit_state.mode = "idle"
        elif self.edit_state.mode == "edit":
            self.edit_state.mode = "idle"
            self.edit_state.selected_vertex_index = None
            self.edit_state.dragging = False

        self.update_class_entry_from_active()
        self.redraw_image()
        self.update_editor_buttons()
        return "break"

    def show_previous_image(self) -> None:
        if self.image_list and self.current_index > 0:
            if not self.ensure_can_leave_current_image():
                return
            self.current_index -= 1
            self.show_image()

    def show_next_image(self) -> None:
        if self.image_list and self.current_index < len(self.image_list) - 1:
            if not self.ensure_can_leave_current_image():
                return
            self.current_index += 1
            self.show_image()

    def goto_image_by_number(self) -> None:
        if not self.image_list:
            messagebox.showwarning("Ошибка", "Список изображений пуст.")
            return

        raw_value = self.goto_entry.get().strip()
        if not raw_value:
            return

        try:
            image_number = int(raw_value)
        except ValueError:
            messagebox.showwarning("Ошибка", "Введите целый номер изображения.")
            return

        if not (1 <= image_number <= len(self.image_list)):
            messagebox.showwarning("Ошибка", f"Номер должен быть в диапазоне от 1 до {len(self.image_list)}.")
            return

        if not self.ensure_can_leave_current_image():
            return
        self.current_index = image_number - 1
        self.show_image()

    def zoom_in(self, event=None) -> None:
        if self.original_image is None:
            return
        self.zoom_factor *= 1.1
        self.redraw_image()

    def zoom_out(self, event=None) -> None:
        if self.original_image is None:
            return
        self.zoom_factor /= 1.1
        self.redraw_image()

    def on_mouse_wheel(self, event) -> None:
        if self.original_image is None:
            return

        if hasattr(event, "delta") and event.delta:
            if event.delta > 0:
                self.zoom_in()
            else:
                self.zoom_out()
            return

        if getattr(event, "num", None) == 4:
            self.zoom_in()
        elif getattr(event, "num", None) == 5:
            self.zoom_out()

    def on_canvas_resize(self, event=None) -> None:
        if self.original_image is not None:
            self.redraw_image()

    def _current_pair(self) -> tuple[str, str] | None:
        if not self.image_list or not self.target_folder:
            messagebox.showwarning("Ошибка", "Нет текущего изображения.")
            return None
        return self.image_list[self.current_index]

    def _confirm(self, title: str, message: str) -> bool:
        if not self.ask.get():
            return True
        return bool(messagebox.askyesno(title, message))

    def perform_category_action(self, key: str, kind: str) -> None:
        if not self.ensure_can_leave_current_image():
            return

        pair = self._current_pair()
        if not pair or not self.target_folder:
            return

        destination_folder = self.category_folders.get(key)
        if not destination_folder or not os.path.isdir(destination_folder):
            messagebox.showwarning("Ошибка", f"Не выбрана папка {key}.")
            return

        image_file, json_file = pair
        action_word = "Переместить" if kind == "move" else "Копировать"
        if not self._confirm(action_word, f"{action_word} файлы\n{image_file}\n{json_file}\nв папку {key}?"):
            return

        op = create_pair_operation(kind=kind, scope="category", target_key=key, source_folder=self.target_folder, destination_folder=destination_folder, image_file=image_file, json_file=json_file, source_index=self.current_index)

        try:
            execute_move_or_copy(op)
        except Exception as e:
            messagebox.showerror("Ошибка", f"Не удалось выполнить операцию:\n{e}")
            return

        self.last_category_operations[key] = op
        self.update_operation_buttons()

        if kind == "move":
            self.finalize_current_removed()
        else:
            messagebox.showinfo("Готово", f"Файлы скопированы в {key}.")

    def undo_category_action(self, key: str) -> None:
        op = self.last_category_operations.get(key)
        if not op:
            messagebox.showinfo("Информация", f"Нет операции для отмены из {key}.")
            return

        if not self._confirm("Отмена", f"Отменить последнюю операцию для {key}?"):
            return

        try:
            undo_operation(op)
        except Exception as e:
            messagebox.showerror("Ошибка", f"Не удалось отменить операцию:\n{e}")
            return

        self.last_category_operations[key] = None
        self.update_operation_buttons()
        self.after_undo_restore_view(op)
        messagebox.showinfo("Отмена", f"Операция для {key} отменена.")

    def perform_custom_action(self, kind: str) -> None:
        if not self.ensure_can_leave_current_image():
            return

        pair = self._current_pair()
        if not pair or not self.target_folder:
            return

        if not self.custom_folder or not os.path.isdir(self.custom_folder):
            selected = self.select_custom_folder()
            if not selected:
                return

        assert self.custom_folder is not None
        image_file, json_file = pair
        action_word = "Переместить" if kind == "move" else "Копировать"
        if not self._confirm(action_word, f"{action_word} файлы\n{image_file}\n{json_file}\nв произвольную папку?"):
            return

        op = create_pair_operation(kind=kind, scope="custom", target_key="custom", source_folder=self.target_folder, destination_folder=self.custom_folder, image_file=image_file, json_file=json_file, source_index=self.current_index)

        try:
            execute_move_or_copy(op)
        except Exception as e:
            messagebox.showerror("Ошибка", f"Не удалось выполнить операцию:\n{e}")
            return

        self.last_custom_operation = op
        self.update_operation_buttons()

        if kind == "move":
            self.finalize_current_removed()
        else:
            messagebox.showinfo("Готово", "Файлы скопированы в произвольную папку.")

    def undo_custom_action(self) -> None:
        if not self.last_custom_operation:
            messagebox.showinfo("Информация", "Нет произвольной операции для отмены.")
            return

        if not self._confirm("Отмена", "Отменить последнюю операцию с произвольной папкой?"):
            return

        op = self.last_custom_operation
        try:
            undo_operation(op)
        except Exception as e:
            messagebox.showerror("Ошибка", f"Не удалось отменить операцию:\n{e}")
            return

        self.last_custom_operation = None
        self.update_operation_buttons()
        self.after_undo_restore_view(op)
        messagebox.showinfo("Отмена", "Произвольная операция отменена.")

    def delete_current_pair(self) -> None:
        if not self.ensure_can_leave_current_image():
            return

        pair = self._current_pair()
        if not pair or not self.target_folder:
            return

        image_file, json_file = pair
        if not self._confirm("Удаление", f"Удалить из рабочей папки файлы\n{image_file}\n{json_file}?"):
            return

        op = create_delete_operation(source_folder=self.target_folder, backup_root=str(self.backup_root), image_file=image_file, json_file=json_file, source_index=self.current_index)

        try:
            execute_delete_to_backup(op)
        except Exception as e:
            messagebox.showerror("Ошибка", f"Не удалось удалить файлы:\n{e}")
            return

        self.last_delete_operation = op
        self.update_operation_buttons()
        self.finalize_current_removed()

    def restore_deleted_pair(self) -> None:
        if not self.last_delete_operation:
            messagebox.showinfo("Информация", "Нет удаления для возврата.")
            return

        if not self._confirm("Возврат", "Вернуть последнюю удалённую пару файлов?"):
            return

        op = self.last_delete_operation
        try:
            undo_operation(op)
        except Exception as e:
            messagebox.showerror("Ошибка", f"Не удалось вернуть файлы:\n{e}")
            return

        self.last_delete_operation = None
        self.update_operation_buttons()
        self.after_undo_restore_view(op)
        messagebox.showinfo("Возврат", "Файлы возвращены из удаления.")

    def finalize_current_removed(self) -> None:
        if not self.image_list:
            return

        self.image_list.pop(self.current_index)

        if self.current_index >= len(self.image_list):
            self.current_index = max(0, len(self.image_list) - 1)

        if self.image_list:
            self.show_image()
        else:
            self.canvas.delete("all")
            self.original_image = None
            self.tk_image = None
            self.current_targets = []
            self.current_json_path = None
            self.current_json_data = {}
            self.edit_state.reset_for_new_image()
            self.refresh_target_list()
            self.update_image_info_label()
            self.update_status()
            self.update_polygon_button()
            self.update_editor_buttons()
            messagebox.showinfo("Информация", "В рабочей папке больше нет доступных пар изображение + JSON.")

    def after_undo_restore_view(self, op: FileOperation) -> None:
        if op.kind == "copy":
            return

        self.load_images(reset_index=False)

        found_index = None
        for i, (img_name, _) in enumerate(self.image_list):
            if img_name == op.image_file:
                found_index = i
                break

        if found_index is not None:
            self.current_index = found_index
            self.show_image()
        elif self.image_list:
            self.current_index = max(0, min(op.source_index, len(self.image_list) - 1))
            self.show_image()

    def update_operation_buttons(self) -> None:
        for key in CATEGORY_KEYS:
            undo_button = self.category_action_buttons.get((key, "undo"))
            if undo_button:
                undo_button.config(state="normal" if self.last_category_operations.get(key) else "disabled")

        if hasattr(self, "custom_undo_button"):
            self.custom_undo_button.config(state="normal" if self.last_custom_operation else "disabled")

        if hasattr(self, "restore_delete_button"):
            self.restore_delete_button.config(state="normal" if self.last_delete_operation else "disabled")
