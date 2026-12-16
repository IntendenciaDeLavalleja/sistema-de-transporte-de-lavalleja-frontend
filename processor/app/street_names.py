"""Named OSM centerlines, clipped to coverage and positioned on the local terrain."""
import math
import re
from collections import defaultdict
import numpy as np
from shapely.geometry import shape
from shapely.ops import linemerge, unary_union, transform
from .config import INTERMEDIATE, OUTPUT, RAW, REPORTS, TO_METRIC, local_xyz
from .download import coverage, sheets
from .raster import ElevationSampler, normalized_path
from .state import fingerprint, logger, now, read_json, write_json

PRIORITIES = {'motorway': 0, 'trunk': 0, 'primary': 1, 'secondary': 2,
              'tertiary': 3, 'residential': 4, 'unclassified': 4, 'living_street': 4,
              'pedestrian': 5, 'service': 6, 'track': 7, 'footway': 7, 'path': 7, 'cycleway': 7}


def lines(geometry):
    if geometry.geom_type == 'LineString':
        return [geometry]
    if hasattr(geometry, 'geoms'):
        return [line for part in geometry.geoms for line in lines(part)]
    return []


def anchors(features, extent):
    """Join adjacent ways with the same actual name; never label unnamed roads."""
    groups = defaultdict(list)
    attributes = {}
    for feature in features:
        props = feature['properties']
        name = str(props.get('name:es') or props.get('name') or '').strip()
        highway = props.get('highway')
        if props.get('layer') != 'roads' or not name or highway not in PRIORITIES:
            continue
        geometry = shape(feature['geometry'])
        if geometry.geom_type in ('Polygon', 'MultiPolygon'):
            geometry = geometry.boundary
        clipped = lines(geometry.intersection(extent))
        if not clipped:
            continue
        groups[name].extend(clipped)
        if name not in attributes or PRIORITIES[highway] < attributes[name]['priority']:
            route = re.match(r'^Ruta\s+\S+', name)
            attributes[name] = {'highway': highway, 'priority': PRIORITIES[highway],
                                'short_name': props.get('short_name') or (route.group() if route else None)}
    result = []
    for name in sorted(groups):
        union = unary_union(groups[name])
        merged = linemerge(union) if union.geom_type == 'MultiLineString' else union
        for part, line in enumerate(lines(merged)):
            if line.length < 15:
                continue
            count = max(1, math.ceil(line.length / 280))
            for index in range(count):
                distance = (index + .5) * line.length / count
                points = [line.interpolate(d) for d in
                          (distance, max(0, distance - 85), min(line.length, distance + 85))]
                result.append({'id': f'{name}:{part}:{index}', 'name': name, **attributes[name],
                               'metric_points': [[point.x, point.y] for point in points]})
    return result


def generate(area='minas', force=False):
    source = INTERMEDIATE / f'urban-{area}.geojson'
    names = [f['properties']['nombre_hoja'] for f in sheets(area)]
    signature = fingerprint([source] + [normalized_path(name) for name in names], 'street-names-v1')
    target = OUTPUT / 'labels' / f'streets-{area}.json'
    report_path = REPORTS / f'street-names-{area}.json'
    prior = read_json(report_path, {})
    if not force and target.exists() and prior.get('fingerprint') == signature:
        return prior['manifest_entry']
    extent = transform(TO_METRIC.transform, coverage(area))
    pending = anchors(read_json(source)['features'], extent)
    sampler = ElevationSampler(names)
    try:
        coordinates = [point for label in pending for point in label['metric_points']]
        elevations = sampler.sample(coordinates) if coordinates else np.array([])
    finally:
        sampler.close()
    labels = []
    for index, item in enumerate(pending):
        points = item.pop('metric_points')
        heights = elevations[index * 3:index * 3 + 3]
        if not np.isfinite(heights).all():
            continue
        local = [[round(value, 2) for value in local_xyz(*point, float(height) + .65)]
                 for point, height in zip(points, heights)]
        labels.append({**item, 'position': local[0], 'start': local[1], 'end': local[2]})
    created_at = now()
    street_count = len({item['name'] for item in labels})
    source_info = read_json(RAW / 'osm' / f'{area}.source.json', {})
    write_json(target, {'version': 1, 'generated_at': created_at, 'source': 'OpenStreetMap',
                       'license': 'ODbL 1.0; © OpenStreetMap contributors',
                       'source_downloaded_at': source_info.get('downloaded_at'),
                       'axis_convention': 'Local X east, Y elevation minus 120 m, Z south; metres',
                       'street_count': street_count, 'labels': labels})
    entry = {'url': f'labels/streets-{area}.json', 'street_count': street_count,
             'label_count': len(labels), 'generated_at': created_at}
    write_json(report_path, {'fingerprint': signature, 'manifest_entry': entry,
                            'source': str(source), 'street_count': street_count,
                            'label_count': len(labels), 'skipped_no_terrain': len(pending) - len(labels),
                            'unnamed_roads': 'No invented names; only named OSM centerlines are labeled.'})
    logger().info('[OK] Nombres de calles %s: %s nombres, %s posiciones', area, street_count, len(labels))
    return entry
