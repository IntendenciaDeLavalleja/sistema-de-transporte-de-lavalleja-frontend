"""Check the horizontal projection of the exported building triangles."""

import numpy as np
import shapely
import trimesh

from .config import INTERMEDIATE, OUTPUT
from .state import read_json


# Permit only centimetric boundary contact from Float32 mesh coordinates.
BOUNDARY_TOLERANCE_M = 0.01
AREA_TOLERANCE_M2 = 0.0001
TRIANGLE_BATCH_SIZE = 20_000


def _building_meshes(scene):
    for node in scene.graph.nodes_geometry:
        transform, geometry_name = scene.graph[node]
        mesh = scene.geometry[geometry_name]
        if 'buildings' in (node, geometry_name, mesh.metadata.get('layer')):
            yield mesh, transform


def _measure_model(path, origin, offset, expected_buildings, corridor, protected_interior):
    scene = trimesh.load(path, force='scene', process=False)
    overlaps = []
    projected_triangles = 0
    touching_triangles = 0
    for mesh, transform in _building_meshes(scene):
        if not len(mesh.faces):
            continue
        vertices = trimesh.transform_points(mesh.vertices, transform)
        if not np.isfinite(vertices).all():
            raise ValueError('Vértices de edificios no finitos')
        projected = vertices[:, [0, 2]].copy()
        projected[:, 0] += origin['east'] + offset[0]
        projected[:, 1] = origin['north'] - (projected[:, 1] + offset[2])
        minimum = projected.min(axis=0)
        maximum = projected.max(axis=0)
        bounds = shapely.box(*minimum, *maximum)
        local_corridor = corridor.intersection(bounds)
        shapely.prepare(local_corridor)
        local_protected = None
        for start in range(0, len(mesh.faces), TRIANGLE_BATCH_SIZE):
            triangles = projected[mesh.faces[start:start + TRIANGLE_BATCH_SIZE]]
            first = triangles[:, 1] - triangles[:, 0]
            second = triangles[:, 2] - triangles[:, 0]
            twice_area = first[:, 0] * second[:, 1] - first[:, 1] * second[:, 0]
            triangles = triangles[np.abs(twice_area) > 1e-10]
            projected_triangles += len(triangles)
            if not len(triangles) or local_corridor.is_empty:
                continue
            polygons = shapely.polygons(triangles)
            hits = polygons[shapely.intersects(local_corridor, polygons)]
            if not len(hits):
                continue
            # Union the candidate faces before clipping them. This both
            # deduplicates roof/floor projections and avoids thousands of
            # overlays against the large street polygon in the overview.
            overlaps.append(local_corridor.intersection(shapely.union_all(hits)))
            if local_protected is None:
                local_protected = protected_interior.intersection(bounds)
                shapely.prepare(local_protected)
            touching_triangles += int(np.count_nonzero(shapely.intersects(local_protected, hits)))
    if expected_buildings and not projected_triangles:
        raise ValueError('El archivo debería contener edificios y no se encontraron caras proyectables')
    overlap = shapely.union_all(overlaps)
    area = float(overlap.area)
    strict_area = float(overlap.intersection(protected_interior).area) if area else 0.0
    return {
        'projected_triangles': projected_triangles,
        'triangles_touching_protected_interior': touching_triangles,
        'overlap_m2': round(area, 9),
        'overlap_beyond_tolerance_m2': round(strict_area, 9),
        'conflict': strict_area > AREA_TOLERANCE_M2,
    }


def audit(area, manifest):
    """Inspect both tile LODs and the overview without changing the outputs."""
    from .footprints import street_surfaces

    urban = read_json(INTERMEDIATE / f'urban-{area}.geojson')['features']
    _, _, corridor = street_surfaces(urban)
    if corridor.is_empty:
        raise ValueError('No hay una envolvente vial contra la cual validar los edificios')
    protected_interior = corridor.buffer(-BOUNDARY_TOLERANCE_M)
    origin = manifest['origin']
    models = []
    errors = []
    levels = ('detail', 'lod', 'overview')
    jobs = [
        (tile[key], level, tile['position'], tile['buildings'])
        for tile in manifest['tiles']
        for key, level in zip(('url', 'lod_url'), levels[:2])
    ]
    jobs.append((manifest['overview']['url'], 'overview', (0, 0, 0), manifest['building_count']))
    for url, level, offset, expected in jobs:
        try:
            measure = _measure_model(OUTPUT / url, origin, offset, expected, corridor, protected_interior)
            models.append({'file': url, 'level': level, **measure})
            if measure['conflict']:
                errors.append(f'{url}: {measure["overlap_beyond_tolerance_m2"]:.4f} m² de edificios sobre calles o aceras')
        except Exception as error:
            errors.append(f'{url}: {error}')

    summaries = {}
    for level in levels:
        checked = [record for record in models if record['level'] == level]
        summaries[level] = {
            'models_checked': len(checked),
            'models_with_buildings': sum(record['projected_triangles'] > 0 for record in checked),
            'models_with_conflicts': sum(record['conflict'] for record in checked),
            'triangles_touching_protected_interior': sum(record['triangles_touching_protected_interior'] for record in checked),
            'overlap_m2': round(sum(record['overlap_m2'] for record in checked), 9),
            'overlap_beyond_tolerance_m2': round(sum(record['overlap_beyond_tolerance_m2'] for record in checked), 9),
        }
    return {
        'passed': not errors,
        'models_expected': len(jobs),
        'models_checked': len(models),
        'models_with_conflicts': sum(record['conflict'] for record in models),
        'boundary_tolerance_m': BOUNDARY_TOLERANCE_M,
        'area_tolerance_m2_per_model': AREA_TOLERANCE_M2,
        'by_level': summaries,
        'conflicts': [record for record in models if record['conflict']],
        'errors': errors,
    }
