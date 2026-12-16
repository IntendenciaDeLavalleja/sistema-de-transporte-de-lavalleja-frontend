import numpy as np
import pytest
from shapely.geometry import LineString, box
import trimesh

from app.config import BASE_ELEVATION, ORIGIN, TILE_SIZE
from app.geometry import export_scene
from app.pavement_audit import LAYERS, inspect_sector, scene_triangles
from app.surfaces import GRID_STEPS, PAVEMENT_LIFT_M, TerrainGrid, local_polygon, sample_city_surface
from app.transit import split_at_terrain_edges


class UnevenTerrain:
    def sample(self, metric):
        east, north = np.asarray(metric).T
        x, z = east - ORIGIN[0], ORIGIN[1] - north
        return BASE_ELEVATION + 6 * np.sin(x / 8) + 5 * np.cos(z / 11) + 4 * np.sin((x - z) / 7)


@pytest.mark.parametrize('detail', range(len(GRID_STEPS)))
def test_exported_pavement_follows_terrain_and_preserves_an_island(tmp_path, detail):
    east, north = ORIGIN
    region = box(east, north - 95, east + TILE_SIZE, north)
    centerline = LineString([(east + 2, north - 12), (east + 38, north - 35), (east + 84, north - 24)])
    island = box(east + 36, north - 36, east + 39, north - 34)
    road = centerline.buffer(4).difference(island).intersection(region)
    sidewalk = centerline.buffer(5.6).difference(centerline.buffer(4)).intersection(region)
    grid = TerrainGrid(UnevenTerrain(), east, north, detail)
    path = tmp_path / 'sector.glb'
    export_scene({'terrain': grid.terrain(region),
                  'roads': grid.surface(road, PAVEMENT_LIFT_M),
                  'sidewalks': grid.surface(sidewalk, PAVEMENT_LIFT_M)}, path)

    scene = trimesh.load(path, force='scene', process=False)
    triangles = {name: scene_triangles(scene, name) for name in LAYERS}
    local_region = local_polygon(region, east, north)
    masks = {name: local_polygon(mask, east, north) for name, mask in [('roads', road), ('sidewalks', sidewalk)]}
    measures = inspect_sector(triangles, local_region, masks, grid.step)
    for stats in measures.values():
        assert stats['min_clearance_m'] == pytest.approx(PAVEMENT_LIFT_M, abs=.0001)
        assert stats['missing_m2'] == stats['outside_mask_m2'] == 0
        assert stats['triangles_outside_facet'] == stats['triangles_at_wrong_height'] == 0

    triangles['roads'] = triangles['roads'][triangles['roads'][:, :, 0].mean(axis=1) > 20]
    triangles['sidewalks'][:, :, 1] -= 1
    damaged = inspect_sector(triangles, local_region, masks, grid.step)
    assert damaged['roads']['missing_m2'] > 1
    assert damaged['sidewalks']['triangles_at_wrong_height'] > 0


def test_bus_segments_interpolate_along_both_terrain_grids():
    start, end = (-34.2, 8.7), (58.7, -31.4)
    points = np.array([start, *split_at_terrain_edges(start, end)])
    for step in GRID_STEPS:
        y = sample_city_surface(UnevenTerrain(), points, step)
        midpoints = (points[:-1] + points[1:]) / 2
        assert sample_city_surface(UnevenTerrain(), midpoints, step) == pytest.approx(
            (y[:-1] + y[1:]) / 2, abs=1e-7)
