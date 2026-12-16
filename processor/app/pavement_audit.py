"""Check that the exported pavement covers its mask and clears the terrain."""

from collections import defaultdict

import numpy as np
import shapely
from shapely.ops import transform
import trimesh

from .config import INTERMEDIATE, OUTPUT, TILE_SIZE, TO_METRIC
from .download import coverage
from .footprints import street_surfaces
from .state import now, read_json
from .surfaces import GRID_STEPS, PAVEMENT_LIFT_M, grid_topology, local_polygon


LAYERS = ('terrain', 'roads', 'sidewalks')
# Allow for Float32 positions at the scale of the entire city and the removal
# of submillimetre degenerate faces during export.
PLANAR_TOLERANCE_M = .001
HEIGHT_TOLERANCE_M = .005
AREA_TOLERANCE_M2 = .000001


def scene_triangles(scene, layer):
    if layer not in scene.graph.nodes_geometry:
        return np.empty((0, 3, 3))
    matrix, name = scene.graph[layer]
    mesh = scene.geometry[name]
    return trimesh.transform_points(mesh.vertices, matrix)[mesh.faces]


def facet_coordinates(xz, step):
    """Identify a terrain facet by centroid and express its vertices in cell units."""
    size = TILE_SIZE // step
    cells = np.clip(np.floor(xz.mean(axis=1) / step).astype(int), 0, size - 1)
    uv = xz / step - cells[:, None, :]
    diagonal = uv.sum(axis=2) - 1
    upper = diagonal.mean(axis=1) > 0
    ids = cells[:, 1] * size + cells[:, 0] + upper * size ** 2
    return ids, uv, np.where(upper[:, None], -diagonal, diagonal)


def terrain_planes(triangles, step, region):
    xz = triangles[:, :, [0, 2]]
    ids, _, _ = facet_coordinates(xz, step)
    grid, faces, _, centers = grid_topology(step)
    expected = np.flatnonzero(shapely.intersects_xy(region, *centers.T))
    if not np.array_equal(np.sort(ids), expected):
        raise ValueError('Terrain facets missing, duplicated, or outside the expected sector')
    ordered = grid[faces[ids]]
    if not (xz[:, :, None, :] == ordered[:, None, :, :]).all(axis=3).any(axis=2).all():
        raise ValueError('Terrain vertices do not match the shared grid')
    normal = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
    if np.any(normal[:, 1] <= 0):
        raise ValueError('Terrain has a degenerate or back-facing triangle')
    gradient = -normal[:, [0, 2]] / normal[:, 1, None]
    slope = np.full((len(faces), 2), np.nan)
    intercept = np.full(len(faces), np.nan)
    slope[ids] = gradient
    intercept[ids] = triangles[:, 0, 1] - np.einsum('ij,ij->i', xz[:, 0], gradient)
    return slope, intercept


def measure_surface(triangles, mask, step, planes):
    xz = triangles[:, :, [0, 2]]
    ids, uv, diagonal = facet_coordinates(xz, step)
    tolerance = PLANAR_TOLERANCE_M / step
    outside = (uv < -tolerance).any(axis=(1, 2)) | (uv > 1 + tolerance).any(axis=(1, 2))
    outside |= (diagonal > 2 * tolerance).any(axis=1)
    slope, intercept = planes
    with_terrain = np.isfinite(intercept[ids])
    ground = (np.einsum('fpc,fc->fp', xz[with_terrain], slope[ids[with_terrain]])
              + intercept[ids[with_terrain], None])
    gaps = triangles[with_terrain, :, 1] - ground

    first, second = xz[:, 1] - xz[:, 0], xz[:, 2] - xz[:, 0]
    visible = first[:, 0] * second[:, 1] - first[:, 1] * second[:, 0] < 0
    projected = shapely.union_all(shapely.polygons(xz[visible]), grid_size=.0001)
    missing = mask.difference(projected.buffer(PLANAR_TOLERANCE_M)).area
    excess = projected.difference(mask.buffer(PLANAR_TOLERANCE_M)).area
    return {
        'triangles': len(triangles),
        'triangles_outside_facet': int(np.count_nonzero(outside)),
        'triangles_facing_down_or_degenerate': int(np.count_nonzero(~visible)),
        'triangles_at_wrong_height': int(np.count_nonzero(
            (np.abs(gaps - PAVEMENT_LIFT_M) > HEIGHT_TOLERANCE_M).any(axis=1))),
        'min_clearance_m': round(float(gaps.min()), 6) if gaps.size else None,
        'missing_m2': round(missing, 9),
        'outside_mask_m2': round(excess, 9),
    }


def inspect_sector(triangles, region, masks, step):
    planes = terrain_planes(triangles['terrain'], step, region)
    return {name: measure_surface(triangles[name], mask, step, planes) for name, mask in masks.items()}


def split_overview(scene):
    """Group the merged overview by tile so each local mask can be checked."""
    sectors = defaultdict(dict)
    for layer in LAYERS:
        triangles = scene_triangles(scene, layer)
        if not len(triangles):
            continue
        cells = np.floor(triangles.mean(axis=1)[:, [0, 2]] / TILE_SIZE).astype(int)
        order = np.lexsort(cells.T)
        breaks = np.flatnonzero(np.any(np.diff(cells[order], axis=0), axis=1)) + 1
        for indices in np.split(order, breaks):
            ix, iz = cells[indices[0]]
            sectors[f'{ix}_{iz}'][layer] = triangles[indices] - [ix * TILE_SIZE, 0, iz * TILE_SIZE]
    return sectors


def audit(area, manifest):
    """Validate both levels and the actual merged overview before activation."""
    extent = transform(TO_METRIC.transform, coverage(area))
    urban = read_json(INTERMEDIATE / f'urban-{area}.geojson')['features']
    _, road, corridor = street_surfaces(urban)
    sidewalk = corridor.difference(road)
    models, errors, overview_results = [], [], []
    overview_url = manifest['overview']['url']
    overview = split_overview(trimesh.load(OUTPUT / overview_url, force='scene', process=False))
    empty = np.empty((0, 3, 3))
    origin = manifest['origin']

    def inspect(url, tile_id, triangles, region, masks, step):
        try:
            measures = inspect_sector(triangles, region, masks, step)
            for layer, stats in measures.items():
                if (stats['missing_m2'] > AREA_TOLERANCE_M2 or stats['outside_mask_m2'] > AREA_TOLERANCE_M2
                        or stats['triangles_outside_facet'] or stats['triangles_facing_down_or_degenerate']
                        or stats['triangles_at_wrong_height']):
                    errors.append(f'{url} ({tile_id}/{layer}): {stats}')
            return measures
        except (ValueError, shapely.GEOSException) as error:
            errors.append(f'{url} ({tile_id}): {error}')
            return {}

    for tile in manifest['tiles']:
        tile_id = tile['id']
        x, _, z = tile['position']
        east, north = origin['east'] + x, origin['north'] - z
        roi = extent.intersection(shapely.box(east, north - TILE_SIZE, east + TILE_SIZE, north))
        region = local_polygon(roi, east, north)
        masks = {'roads': local_polygon(road.intersection(roi), east, north),
                 'sidewalks': local_polygon(sidewalk.intersection(roi), east, north)}
        for key, step in zip(('url', 'lod_url'), GRID_STEPS):
            url = tile[key]
            scene = trimesh.load(OUTPUT / url, force='scene', process=False)
            triangles = {layer: scene_triangles(scene, layer) for layer in LAYERS}
            measures = inspect(url, tile_id, triangles, region, masks, step)
            models.append({'file': url, 'step_m': step, **measures})
        merged = overview.pop(tile_id, {})
        triangles = {layer: merged.get(layer, empty) for layer in LAYERS}
        measures = inspect(overview_url, tile_id, triangles, region, masks, GRID_STEPS[1])
        overview_results.append({'id': tile_id, **measures})
    if overview:
        errors.append(f'Unexpected terrain or pavement sectors in the overview: {sorted(overview)}')

    surface_stats = [record[layer] for record in models + overview_results
                     for layer in LAYERS[1:] if layer in record]
    return {
        'fingerprint': manifest['fingerprint'],
        'checked_at': now(),
        'passed': not errors,
        'models_checked': len(models) + 1,
        'sectors_checked': len(manifest['tiles']),
        'pavement_triangles_checked': sum(stats['triangles'] for stats in surface_stats),
        'min_clearance_m': min((stats['min_clearance_m'] for stats in surface_stats
                                if stats['min_clearance_m'] is not None), default=None),
        'missing_m2': round(sum(stats['missing_m2'] for stats in surface_stats), 9),
        'planar_tolerance_m': PLANAR_TOLERANCE_M,
        'height_tolerance_m': HEIGHT_TOLERANCE_M,
        'models': models,
        'overview': {'file': overview_url, 'sectors': overview_results},
        'errors': errors,
    }
