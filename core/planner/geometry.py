"""Metric geometry for plots and placements.

Coordinates increase right and down.
"""

import math
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db.models import F, Q
from django.utils.translation import gettext as _

EPSILON = 1e-8
MAX_DIMENSION = 5000
MAX_VERTICES = 64
MAX_GRID = 100_000


def rectangle(width, height):
    return {"shape": "rectangle", "points": [[0, 0], [float(width), float(height)]]}


def edges(points):
    return zip(points, points[1:] + points[:1])


def cross(a, b, point):
    return (b[0] - a[0]) * (point[1] - a[1]) - (b[1] - a[1]) * (point[0] - a[0])


def on_segment(a, b, point):
    return abs(cross(a, b, point)) < EPSILON and all(
        min(a[axis], b[axis]) - EPSILON <= point[axis] <= max(a[axis], b[axis]) + EPSILON for axis in (0, 1)
    )


def cross_each_other(a, b, c, d):
    return cross(a, b, c) * cross(a, b, d) < 0 and cross(c, d, a) * cross(c, d, b) < 0


def signed_area(points):
    return sum(a[0] * b[1] - a[1] * b[0] for a, b in edges(points)) / 2


def area(points):
    return abs(signed_area(points))


def parse_geometry(shape, coordinates):
    lines = coordinates.splitlines()
    if shape not in {"point", "rectangle", "circle", "polygon"} or not 1 <= len(lines) <= MAX_VERTICES:
        raise ValidationError(_("Перевірте кількість координат і вибрану форму."))
    points = []
    try:
        for line in lines:
            x, y = (Decimal(part.strip()) for part in line.split(";"))
            if not all(
                value.is_finite() and 0 <= value <= MAX_DIMENSION and value % Decimal(".01") == 0 for value in (x, y)
            ):
                raise ValueError
            points.append([float(x), float(y)])
    except (ValueError, InvalidOperation) as error:
        raise ValidationError(_("Кожен рядок має містити X; Y у метрах із точністю до сантиметра.")) from error
    if shape == "point" and len(points) == 1:
        return {"shape": shape, "points": points}
    if shape == "rectangle" and len(points) == 2:
        if all(points[0][i] < points[1][i] for i in (0, 1)):
            return {"shape": shape, "points": points}
    if shape == "circle" and len(points) == 2:
        if points[0] != points[1]:
            return {"shape": shape, "points": points}
    if shape == "polygon" and len(points) >= 3 and area(points) > EPSILON:
        perimeter = list(edges(points))
        if (
            len(set(map(tuple, points))) == len(points)
            and not any(
                cross_each_other(a, b, c, d)
                or any(
                    on_segment(start, end, point) for start, end, point in ((a, b, c), (a, b, d), (c, d, a), (c, d, b))
                )
                for index, (a, b) in enumerate(perimeter)
                for other, (c, d) in enumerate(perimeter)
                if index + 1 < other and (index, other) != (0, len(perimeter) - 1)
            )
            and not any(
                on_segment(points[i - 1], points[i - 2], points[i])
                or on_segment(points[i - 1], points[i], points[i - 2])
                for i in range(len(points))
            )
        ):
            return {"shape": shape, "points": points}
    raise ValidationError(_("Контур має мати додатну площу й не може перетинати сам себе."))


def polygon(geometry):
    points = geometry["points"]
    if geometry["shape"] == "rectangle":
        (x1, y1), (x2, y2) = points
        return [[x1, y1], [x2, y1], [x2, y2], [x1, y2]]
    return points


def bounds(geometry):
    points = geometry["points"]
    if geometry["shape"] == "circle":
        x, y = points[0]
        radius = math.dist(*points)
        return x - radius, y - radius, x + radius, y + radius
    xs, ys = zip(*points)
    return min(xs), min(ys), max(xs), max(ys)


def includes_point(geometry, point):
    if geometry["shape"] == "point":
        return math.dist(geometry["points"][0], point) <= EPSILON
    if geometry["shape"] == "circle":
        return math.dist(geometry["points"][0], point) <= math.dist(*geometry["points"]) + EPSILON
    x, y = point
    inside = False
    for a, b in edges(polygon(geometry)):
        if on_segment(a, b, point):
            return True
        if (a[1] > y) != (b[1] > y) and x < a[0] + (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]):
            inside = not inside
    return inside


def distance_to_segment(point, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    ratio = ((point[0] - a[0]) * dx + (point[1] - a[1]) * dy) / (dx * dx + dy * dy)
    ratio = min(1, max(0, ratio))
    return math.dist(point, (a[0] + ratio * dx, a[1] + ratio * dy))


def segment_midpoints(container, a, b):
    cuts = {0, 1}
    dx, dy = b[0] - a[0], b[1] - a[1]
    axis = 0 if abs(dx) >= abs(dy) else 1
    for c, d in edges(polygon(container)):
        first, second = cross(c, d, a), cross(c, d, b)
        if first * second < 0:
            ratio = first / (first - second)
            point = (a[0] + ratio * dx, a[1] + ratio * dy)
            if on_segment(c, d, point):
                cuts.add(ratio)
        for point in (c, d):
            if on_segment(a, b, point):
                cuts.add((point[axis] - a[axis]) / (b[axis] - a[axis]))
    ordered = sorted(cuts)
    for left, right in zip(ordered, ordered[1:]):
        middle = (left + right) / 2
        yield a[0] + middle * dx, a[1] + middle * dy


def segment_within(container, a, b):
    return all(includes_point(container, point) for point in segment_midpoints(container, a, b))


def contains(container, item):
    if item["shape"] == "point":
        return includes_point(container, item["points"][0])
    if item["shape"] == "circle":
        center = item["points"][0]
        radius = math.dist(*item["points"])
        if container["shape"] == "circle":
            return math.dist(center, container["points"][0]) + radius <= math.dist(*container["points"]) + EPSILON
        return includes_point(container, center) and all(
            distance_to_segment(center, a, b) + EPSILON >= radius for a, b in edges(polygon(container))
        )
    vertices = polygon(item)
    return all(includes_point(container, point) for point in vertices) and (
        container["shape"] != "polygon" or all(segment_within(container, a, b) for a, b in edges(vertices))
    )


def grid_capacity(geometry, mode, spacing_x, spacing_y):
    if mode == "free":
        return None
    if mode == "single":
        return 1
    if spacing_x is None or spacing_y is None or spacing_x <= 0 or spacing_y <= 0:
        raise ValidationError(_("Вкажіть обидва додатні кроки розміщення."))
    step_x, step_y = float(spacing_x), float(spacing_y)
    x1, y1, x2, y2 = bounds(geometry)
    columns = math.floor((x2 - x1) / step_x + 0.5 + EPSILON)
    rows = math.floor((y2 - y1) / step_y + 0.5 + EPSILON)
    if not columns or not rows:
        return 0
    if columns * rows > MAX_GRID:
        raise ValidationError(_("Зменште площу розміщення або збільште крок."))
    return sum(
        includes_point(geometry, (x1 + (column + 0.5) * step_x, y1 + (row + 0.5) * step_y))
        for row in range(rows)
        for column in range(columns)
    )


def shared_interior_edge(a, b, c, d, same_winding):
    if abs(cross(a, b, c)) >= EPSILON or abs(cross(a, b, d)) >= EPSILON:
        return False
    axis = 0 if abs(b[0] - a[0]) >= abs(b[1] - a[1]) else 1
    lower = max(min(a[axis], b[axis]), min(c[axis], d[axis]))
    upper = min(max(a[axis], b[axis]), max(c[axis], d[axis]))
    same_direction = (b[axis] - a[axis]) * (d[axis] - c[axis]) > 0
    return upper - lower > EPSILON and same_direction == same_winding


def has_interior_boundary(item, other):
    perimeter = list(edges(polygon(other)))

    def inside(point):
        return includes_point(other, point) and not any(on_segment(a, b, point) for a, b in perimeter)

    vertices = polygon(item)
    return any(inside(point) for point in vertices) or any(
        inside(middle) for a, b in edges(vertices) for middle in segment_midpoints(other, a, b)
    )


def overlaps(left, right):
    if left["shape"] == "point":
        return includes_point(right, left["points"][0])
    if right["shape"] == "point":
        return includes_point(left, right["points"][0])
    if left["shape"] == right["shape"] == "rectangle":
        ax1, ay1, ax2, ay2 = bounds(left)
        bx1, by1, bx2, by2 = bounds(right)
        return min(ax2, bx2) - max(ax1, bx1) > EPSILON and min(ay2, by2) - max(ay1, by1) > EPSILON
    if left["shape"] == "circle":
        if right["shape"] == "circle":
            return math.dist(left["points"][0], right["points"][0]) < (
                math.dist(*left["points"]) + math.dist(*right["points"]) - EPSILON
            )
        center = left["points"][0]
        return includes_point(right, center) or any(
            distance_to_segment(center, a, b) < math.dist(*left["points"]) - EPSILON for a, b in edges(polygon(right))
        )
    if right["shape"] == "circle":
        return overlaps(right, left)

    ax1, ay1, ax2, ay2 = bounds(left)
    bx1, by1, bx2, by2 = bounds(right)
    if min(ax2, bx2) - max(ax1, bx1) <= EPSILON or min(ay2, by2) - max(ay1, by1) <= EPSILON:
        return False
    left_vertices, right_vertices = polygon(left), polygon(right)
    same_winding = signed_area(left_vertices) * signed_area(right_vertices) > 0
    return (
        contains(left, right)
        or contains(right, left)
        or any(
            cross_each_other(a, b, c, d) or shared_interior_edge(a, b, c, d, same_winding)
            for a, b in edges(left_vertices)
            for c, d in edges(right_vertices)
        )
        or has_interior_boundary(left, right)
        or has_interior_boundary(right, left)
    )


def occupancy_after(day):
    """Intervals that may still occupy space from the given date onward."""
    return Q(ends_on__isnull=True) | (Q(ends_on__gt=day) & Q(ends_on__gt=F("starts_on")))


def placement_conflicts(plot, planting, outline, start, end=None):
    """Check another planting's occupancy on the half-open placement
    interval."""
    candidates = plot.placements.filter(
        occupancy_after(start),
        Q(part__isnull=False) | Q(planting__status__in=["planned", "active"]),
    ).exclude(planting=planting)
    if end:
        candidates = candidates.filter(starts_on__lt=end)
    return any(overlaps(outline, other) for other in candidates.values_list("geometry", flat=True).iterator())
