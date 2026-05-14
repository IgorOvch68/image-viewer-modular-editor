from __future__ import annotations

from dataclasses import dataclass, field

from annotations import AnnotationTarget, clone_targets, Point


@dataclass
class EditState:
    mode: str = "idle"  # idle | edit | create
    active_target_index: int | None = None
    selected_vertex_index: int | None = None
    dragging: bool = False
    draft_points: list[Point] = field(default_factory=list)
    dirty: bool = False
    undo_stack: list[list[AnnotationTarget]] = field(default_factory=list)
    redo_stack: list[list[AnnotationTarget]] = field(default_factory=list)

    def reset_for_new_image(self) -> None:
        self.mode = "idle"
        self.active_target_index = None
        self.selected_vertex_index = None
        self.dragging = False
        self.draft_points = []
        self.dirty = False
        self.undo_stack = []
        self.redo_stack = []

    def push_undo(self, targets: list[AnnotationTarget]) -> None:
        self.undo_stack.append(clone_targets(targets))
        self.redo_stack.clear()
        self.dirty = True

    def undo(self, targets: list[AnnotationTarget]) -> list[AnnotationTarget] | None:
        if not self.undo_stack:
            return None
        self.redo_stack.append(clone_targets(targets))
        restored = self.undo_stack.pop()
        self.dirty = True
        self.selected_vertex_index = None
        self.dragging = False
        return restored

    def redo(self, targets: list[AnnotationTarget]) -> list[AnnotationTarget] | None:
        if not self.redo_stack:
            return None
        self.undo_stack.append(clone_targets(targets))
        restored = self.redo_stack.pop()
        self.dirty = True
        self.selected_vertex_index = None
        self.dragging = False
        return restored
