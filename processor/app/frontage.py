"""Regularize footprint orientation against a nearby street frontage, in metres."""

import math
from collections.abc import Iterable

import shapely
from shapely.affinity import rotate, scale
from shapely.geometry import LineString, Polygon, box
from shapely.geometry.base import BaseGeometry


def _angular_difference(target: float, current: float, period: float) -> float:
    """Smallest signed change when headings are equivalent modulo a period."""
    return (target - current + period / 2) % period - period / 2


def _bearing(start, end) -> float:
    return math.degrees(math.atan2(end.y - start.y, end.x - start.x))


def _line_parts(geometry: BaseGeometry):
    if geometry.geom_type == 'LineString':
        yield geometry
    elif geometry.geom_type == 'LinearRing':
        yield LineString(geometry.coords)
    elif hasattr(geometry, 'geoms'):
        for part in geometry.geoms:
            yield from _line_parts(part)


def _wall_axis(polygon: Polygon) -> float | None:
    """Estimate the common pair of perpendicular axes from exterior wall length."""
    coordinates = list(polygon.exterior.coords)
    cosine = sine = total_length = 0.0
    for (ax, ay), (bx, by) in zip(coordinates, coordinates[1:]):
        length = math.hypot(bx - ax, by - ay)
        if length < 0.9:
            continue
        angle = 4 * math.atan2(by - ay, bx - ax)
        cosine += length * math.cos(angle)
        sine += length * math.sin(angle)
        total_length += length
    if total_length == 0 or math.hypot(cosine, sine) / total_length < 0.90:
        return None
    return math.degrees(math.atan2(sine, cosine)) / 4


def _tangent(line: LineString, point) -> float | None:
    """Read the local tangent without extrapolating a long curved road."""
    station = line.project(point)
    start = line.interpolate(max(0, station - 12))
    end = line.interpolate(min(line.length, station + 12))
    if start.distance(end) < 8:
        return None
    midpoint = line.interpolate((max(0, station - 12) + min(line.length, station + 12)) / 2)
    bend = abs(_angular_difference(_bearing(midpoint, end), _bearing(start, midpoint), 180))
    if bend > 13:
        return None
    return _bearing(start, end)


class FrontageAligner:
    """Align coherent walls to unambiguous nearby street axes.

    Input centerlines and footprints must use the same metric CRS. Centerline
    entries may include the carriageway width, e.g. ``(line, 7.5)``.
    """

    def __init__(self, centerlines: Iterable[BaseGeometry | tuple[BaseGeometry, float]]):
        self.lines = []
        self.half_widths = []
        for entry in centerlines:
            geometry, width = entry if isinstance(entry, tuple) else (entry, 7.5)
            for line in _line_parts(geometry):
                if line.length >= 10:
                    self.lines.append(line)
                    self.half_widths.append(width / 2)
        self.index = shapely.STRtree(self.lines)

    def _frontage(self, footprint: Polygon, axis: float) -> float | None:
        centroid = footprint.centroid
        candidates = []
        for index in self.index.query(footprint, predicate='dwithin', distance=28):
            line = self.lines[index]
            clearance = max(0, line.distance(footprint) - self.half_widths[index])
            if clearance > 20:
                continue
            bearing = _tangent(line, centroid)
            if bearing is not None:
                # Center-distance breaks ties where a long wall crosses the end
                # of two ways at the same apparent setback.
                score = clearance + 0.08 * line.distance(centroid)
                candidates.append((score, bearing))
        if not candidates:
            return None
        candidates.sort()
        score, bearing = candidates[0]
        for alternative_score, alternative in candidates[1:]:
            if alternative_score - score > 3:
                break
            if abs(_angular_difference(alternative, bearing, 90)) > 12:
                # A junction with two distinct axes needs stronger evidence.
                # Retain a façade that already fits one of the nearby streets.
                if abs(_angular_difference(alternative, axis, 90)) <= 3:
                    return alternative
                return None
        return bearing

    def align(self, footprint: Polygon) -> tuple[Polygon, float]:
        """Return a corrected footprint and its signed rotation in degrees."""
        if footprint.area < 8 or not footprint.is_valid:
            return footprint, 0.0
        classification = footprint.simplify(0.25, preserve_topology=True)
        axis = _wall_axis(classification)
        if axis is None:
            return footprint, 0.0
        frontage = self._frontage(footprint, axis)
        if frontage is None:
            return footprint, 0.0
        correction = _angular_difference(frontage, axis, 90)
        if abs(correction) < 1.5 or abs(correction) > 25:
            return footprint, 0.0

        centroid = footprint.centroid
        candidate = rotate(footprint, correction, origin=centroid)
        if not classification.interiors and len(classification.exterior.coords) == 5:
            # Square a near-rectangular house while keeping area and centroid.
            local = rotate(candidate, -frontage, origin=centroid)
            left, bottom, right, top = local.bounds
            half_width = (right - left) / 2
            half_height = (top - bottom) / 2
            rectangle = box(centroid.x - half_width, centroid.y - half_height,
                            centroid.x + half_width, centroid.y + half_height)
            if footprint.area / rectangle.area >= 0.89:
                factor = math.sqrt(footprint.area / rectangle.area)
                rectangle = scale(rectangle, factor, factor, origin=centroid)
                candidate = rotate(rectangle, frontage, origin=centroid)

        max_shift = min(3.0, 0.24 * math.sqrt(footprint.area))
        if not candidate.is_valid or footprint.hausdorff_distance(candidate) > max_shift:
            return footprint, 0.0
        return candidate, correction
