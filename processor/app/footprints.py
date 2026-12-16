"""Keep building footprints inside the blocks formed by modeled streets."""
from collections import Counter
import math

import shapely
from shapely.geometry import mapping, shape
from shapely.ops import unary_union

from .config import CRS, INTERMEDIATE, PROCESSED, REPORTS
from .frontage import FrontageAligner
from .state import fingerprint, logger, now, read_json, write_json
from .vectors import polygons

WIDTHS = {'motorway': 18, 'trunk': 14, 'primary': 12, 'secondary': 10, 'tertiary': 9,
          'residential': 7.5, 'unclassified': 7, 'service': 4, 'living_street': 5,
          'pedestrian': 5, 'footway': 1.8, 'path': 1.8, 'cycleway': 2.2, 'track': 3.5, 'steps': 2}
SIDEWALK_M = 1.6
CLEARANCE_M = .40
FRONTAGE_TYPES = {'motorway', 'trunk', 'primary', 'secondary', 'tertiary', 'residential',
                  'unclassified', 'living_street', 'pedestrian'}


def street_surfaces(urban_features):
    """Build street and sidewalk areas from the same OSM widths used for clearance."""
    centerlines, roadways, corridors = [], [], []
    for feature in urban_features:
        props = feature['properties']
        if props['layer'] != 'roads':
            continue
        line = shape(feature['geometry'])
        if line.geom_type in ('Polygon', 'MultiPolygon'):
            line = line.boundary
        highway = props.get('highway')
        default = WIDTHS.get(highway, 6)
        try:
            width = float(str(props.get('width', default)).removesuffix('m').strip())
        except (TypeError, ValueError):
            width = default
        if not math.isfinite(width) or not .8 <= width <= 60:
            width = default
        roadways.append(line.buffer(width / 2, cap_style='flat', join_style='mitre'))
        corridors.append(line.buffer(width / 2 + SIDEWALK_M, cap_style='flat', join_style='mitre'))
        if highway in FRONTAGE_TYPES:
            centerlines.append((line, width))
    return centerlines, unary_union(roadways), unary_union(corridors)


def corrected_path(area):
    return PROCESSED / f'buildings-corrected-{area}.geojson'


def largest_piece(footprint, block):
    if block.covers(footprint):
        return footprint
    return max(polygons(footprint.intersection(block)), key=lambda polygon: polygon.area, default=None)


def fit_to_block(footprint, blocks, index):
    """Assign the original footprint to the block containing most of its area."""
    best, selected_block = None, None
    for i in index.query(footprint, predicate='intersects'):
        block = blocks[i]
        piece = largest_piece(footprint, block)
        if piece is footprint:
            return piece, block
        if piece is not None and (best is None or piece.area > best.area):
            best, selected_block = piece, block
    return best, selected_block


def usable_remainder(piece, original):
    return piece is not None and (piece is original or (
        piece.area >= max(3, original.area * .12) and not piece.buffer(-.60).is_empty))


def repair_footprints(area, extent, centerlines, corridor, force=False):
    source = PROCESSED / f'buildings-{area}.geojson'
    target = corrected_path(area)
    report_path = REPORTS / f'footprint-clearance-{area}.json'
    signature = fingerprint([source, INTERMEDIATE / f'urban-{area}.geojson'], 'footprint-clearance-v1')
    cached = read_json(report_path, {})
    if target.exists() and not force and cached.get('fingerprint') == signature:
        return target, cached

    features = read_json(source)['features']
    shapely.prepare(corridor)
    street_blocks = polygons(extent.difference(corridor.buffer(CLEARANCE_M, join_style='mitre')))
    shapely.prepare(street_blocks)
    blocks_index = shapely.STRtree(street_blocks)
    frontage = FrontageAligner(centerlines)
    originals = [shape(feature['geometry']) for feature in features]
    counts = Counter()
    baseline = []
    candidates = []
    angles = []
    corridor_overlap = 0.
    for original in originals:
        if corridor.intersects(original):
            intrusion = original.intersection(corridor).area
            if intrusion > .01:
                counts['conflicts_before'] += 1
                corridor_overlap += intrusion
        fitted, block = fit_to_block(original, street_blocks, blocks_index)
        if not usable_remainder(fitted, original):
            counts['omitted'] += 1
            baseline.append(None)
            candidates.append(None)
            angles.append(0.)
            continue
        rotated, angle = frontage.align(original)
        candidate = largest_piece(rotated, block) if angle else fitted
        # Keep the preferred block and reject a rotation that would substantially shrink the house.
        if candidate is None or candidate.area < fitted.area * .90:
            candidate, angle = fitted, 0.
        baseline.append(fitted)
        candidates.append(candidate)
        angles.append(angle)

    # Check against both the original clipped neighbors and the already accepted rotations.
    # The index contains both positions, so newly introduced collisions cannot go unnoticed.
    envelopes = [before.union(after).envelope if before is not None else None
                 for before, after in zip(baseline, candidates)]
    neighbors = shapely.STRtree(envelopes)
    final = baseline.copy()
    for i, candidate in enumerate(candidates):
        if not angles[i]:
            continue
        for j in neighbors.query(candidate):
            if i == j or final[j] is None or not candidate.intersects(final[j]):
                continue
            prior = baseline[i].intersection(baseline[j]).area
            if candidate.intersection(final[j]).area > prior + .10:
                angles[i] = 0.
                counts['rotations_rejected_for_neighbors'] += 1
                break
        if angles[i]:
            final[i] = candidate

    result = []
    for feature, original, fitted, polygon, angle in zip(features, originals, baseline, final, angles):
        if polygon is None:
            continue
        if not polygon.is_valid or (corridor.intersects(polygon) and polygon.intersection(corridor).area > 1e-5):
            raise ValueError(f'Footprint violates street clearance: {feature["properties"]["id"]}')
        clipped = fitted is not original or polygon.area < original.area * .999
        counts['clipped'] += int(clipped)
        counts['aligned'] += int(bool(angle))
        if clipped or angle:
            props = {**feature['properties'], 'footprint_adjustment': {
                'street_clipped': clipped, 'rotation_deg': round(angle, 2),
                'retained_area_ratio': round(polygon.area / original.area, 4)}}
            feature = {**feature, 'properties': props, 'geometry': mapping(polygon)}
        result.append(feature)
    write_json(target, {'type': 'FeatureCollection', 'crs': {'type': 'name', 'properties': {'name': CRS}},
                        'features': result})
    report = {'area': area, 'checked_at': now(), 'fingerprint': signature, 'source_buildings': len(features),
              'retained_buildings': len(result), 'blocks': len(street_blocks),
              'sidewalk_m': SIDEWALK_M, 'additional_clearance_m': CLEARANCE_M,
              'before_overlap_m2': round(corridor_overlap, 3), 'after_overlap_m2': 0.,
              **dict(counts)}
    write_json(report_path, report)
    logger().info('[OK] Huellas: %s recortadas, %s alineadas, %s sin porción edificable; %s solapamientos viales corregidos',
                  counts['clipped'], counts['aligned'], counts['omitted'], counts['conflicts_before'])
    return target, report
