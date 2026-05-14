from __future__ import annotations

import math

Point = tuple[float, float]


def distance(a: Point, b: Point) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def distance_point_to_segment(p: Point, a: Point, b: Point) -> float:
    px, py = p
    ax, ay = a
    bx, by = b
    dx = bx - ax
    dy = by - ay

    if dx == 0 and dy == 0:
        return distance(p, a)

    t = ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)
    t = max(0.0, min(1.0, t))
    nearest = (ax + t * dx, ay + t * dy)
    return distance(p, nearest)


def nearest_vertex_screen(
    screen_points: list[Point],
    cursor: Point,
    radius_px: float,
) -> int | None:
    best_index: int | None = None
    best_dist = float("inf")

    for i, point in enumerate(screen_points):
        dist = distance(point, cursor)
        if dist <= radius_px and dist < best_dist:
            best_dist = dist
            best_index = i

    return best_index


def nearest_edge_screen(
    screen_points: list[Point],
    cursor: Point,
    radius_px: float,
) -> int | None:
    if len(screen_points) < 2:
        return None

    best_index: int | None = None
    best_dist = float("inf")
    n = len(screen_points)

    for i in range(n):
        a = screen_points[i]
        b = screen_points[(i + 1) % n]
        dist = distance_point_to_segment(cursor, a, b)
        if dist <= radius_px and dist < best_dist:
            best_dist = dist
            best_index = i

    return best_index



def point_in_polygon(point: Point, polygon: list[Point]) -> bool:
    """
    Проверяет, находится ли точка внутри замкнутого полигона.
    Алгоритм ray casting. Работает в экранных координатах или координатах изображения.
    """
    if len(polygon) < 3:
        return False

    x, y = point
    inside = False
    j = len(polygon) - 1

    for i in range(len(polygon)):
        xi, yi = polygon[i]
        xj, yj = polygon[j]

        intersects = ((yi > y) != (yj > y)) and (
            x < (xj - xi) * (y - yi) / ((yj - yi) if (yj - yi) != 0 else 1e-12) + xi
        )
        if intersects:
            inside = not inside
        j = i

    return inside


def polygon_area_abs(points: list[Point]) -> float:
    """Абсолютная площадь полигона. Используется для выбора меньшего объекта при перекрытии."""
    if len(points) < 3:
        return 0.0

    area = 0.0
    n = len(points)
    for i in range(n):
        x1, y1 = points[i]
        x2, y2 = points[(i + 1) % n]
        area += x1 * y2 - x2 * y1
    return abs(area) / 2.0


def target_hit_index_screen(
    screen_polygons: list[list[Point]],
    cursor: Point,
    edge_radius_px: float = 8.0,
) -> int | None:
    """
    Возвращает индекс полигона, по которому кликнули.
    Попаданием считается клик внутри полигона или рядом с его ребром.
    Если объектов несколько и они перекрываются, выбирается полигон меньшей площади.
    """
    candidates: list[tuple[float, int]] = []

    for index, points in enumerate(screen_polygons):
        if len(points) < 3:
            continue

        near_edge = nearest_edge_screen(points, cursor, edge_radius_px) is not None
        inside = point_in_polygon(cursor, points)

        if inside or near_edge:
            candidates.append((polygon_area_abs(points), index))

    if not candidates:
        return None

    candidates.sort(key=lambda item: item[0])
    return candidates[0][1]
