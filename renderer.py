from __future__ import annotations

import tkinter as tk

from annotations import AnnotationTarget, Point


def image_points_to_screen(
    points: list[Point],
    image_x0: int,
    image_y0: int,
    zoom_factor: float,
) -> list[Point]:
    return [(image_x0 + x * zoom_factor, image_y0 + y * zoom_factor) for x, y in points]


def draw_targets(
    *,
    canvas: tk.Canvas,
    targets: list[AnnotationTarget],
    image_x0: int,
    image_y0: int,
    zoom_factor: float,
    active_index: int | None = None,
    edit_mode: bool = False,
    selected_vertex_index: int | None = None,
    draft_points: list[Point] | None = None,
) -> None:
    for i, target in enumerate(targets):
        is_active = active_index == i
        point_pairs = draw_single_polygon(
            canvas=canvas,
            points=target.polygon,
            image_x0=image_x0,
            image_y0=image_y0,
            zoom_factor=zoom_factor,
            closed=True,
            active=is_active and edit_mode,
        )
        if point_pairs and target.class_id:
            draw_class_label_near_polygon(
                canvas=canvas,
                point_pairs=point_pairs,
                class_id=target.class_id,
                zoom_factor=zoom_factor,
                active=is_active and edit_mode,
            )
        if edit_mode and is_active:
            draw_vertices(
                canvas=canvas,
                point_pairs=point_pairs,
                zoom_factor=zoom_factor,
                selected_vertex_index=selected_vertex_index,
            )

    if draft_points:
        draft_screen = draw_single_polygon(
            canvas=canvas,
            points=draft_points,
            image_x0=image_x0,
            image_y0=image_y0,
            zoom_factor=zoom_factor,
            closed=False,
            active=True,
            draft=True,
        )
        draw_vertices(
            canvas=canvas,
            point_pairs=draft_screen,
            zoom_factor=zoom_factor,
            selected_vertex_index=None,
        )


def draw_single_polygon(
    *,
    canvas: tk.Canvas,
    points: list[Point],
    image_x0: int,
    image_y0: int,
    zoom_factor: float,
    closed: bool = True,
    active: bool = False,
    draft: bool = False,
) -> list[Point]:
    if not points:
        return []

    point_pairs = image_points_to_screen(points, image_x0, image_y0, zoom_factor)

    if len(point_pairs) < 2:
        return point_pairs

    screen_points: list[float] = []
    for sx, sy in point_pairs:
        screen_points.extend([sx, sy])

    if closed and len(point_pairs) >= 3:
        first_x, first_y = screen_points[0], screen_points[1]
        last_x, last_y = screen_points[-2], screen_points[-1]
        if first_x != last_x or first_y != last_y:
            screen_points.extend([first_x, first_y])

    line_width = max(1, int(round(zoom_factor * (1.1 if active else 0.75))))
    color = "yellow"
    dash = (4, 3) if draft else None

    canvas.create_line(
        screen_points,
        fill=color,
        width=line_width,
        joinstyle=tk.ROUND,
        dash=dash,
    )

    return point_pairs


def draw_vertices(
    *,
    canvas: tk.Canvas,
    point_pairs: list[Point],
    zoom_factor: float,
    selected_vertex_index: int | None = None,
) -> None:
    if not point_pairs:
        return

    radius = max(2, min(5, int(round(3 * max(1.0, zoom_factor)))))

    for i, (x, y) in enumerate(point_pairs):
        selected = selected_vertex_index == i
        r = radius + 1 if selected else radius
        fill = "red" if selected else "white"
        outline = "yellow"
        canvas.create_oval(
            x - r,
            y - r,
            x + r,
            y + r,
            fill=fill,
            outline=outline,
            width=1,
        )


def draw_class_label_near_polygon(
    *,
    canvas: tk.Canvas,
    point_pairs: list[Point],
    class_id: str,
    zoom_factor: float,
    active: bool = False,
) -> None:
    if not point_pairs or not class_id:
        return

    min_x = min(x for x, _ in point_pairs)
    min_y = min(y for _, y in point_pairs)
    max_y = max(y for _, y in point_pairs)

    canvas_width = max(1, canvas.winfo_width())
    canvas_height = max(1, canvas.winfo_height())

    text_x = min_x + 6
    text_y = min_y - 22
    if text_y < 4:
        text_y = max_y + 8

    text_x = max(4, min(text_x, canvas_width - 4))
    text_y = max(4, min(text_y, canvas_height - 4))

    # Шрифт уменьшен относительно ранних вариантов.
    font_size = max(5, min(9, int(round(6 * zoom_factor))))
    if active:
        font_size = max(font_size, 8)
    font = ("Arial", font_size, "bold")

    text_id = canvas.create_text(
        text_x,
        text_y,
        text=str(class_id),
        fill="yellow",
        anchor=tk.NW,
        font=font,
    )

    bbox = canvas.bbox(text_id)
    if bbox:
        pad = 2
        rect_id = canvas.create_rectangle(
            bbox[0] - pad,
            bbox[1] - pad,
            bbox[2] + pad,
            bbox[3] + pad,
            fill="#202020",
            outline="yellow",
        )
        canvas.tag_lower(rect_id, text_id)
