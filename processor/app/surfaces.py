"""Triangulated terrain shared by the pavement, curbs, parks and bus routes."""
from functools import lru_cache

import mapbox_earcut
import numpy as np
import shapely
from shapely.affinity import affine_transform
import trimesh

from .config import BASE_ELEVATION, ORIGIN, TILE_SIZE
from .vectors import polygons


GRID_STEPS = (10, 25)
PAVEMENT_LIFT_M = .12
CURB_LIFT_M = .16
PARK_LIFT_M = .07


def local_polygon(geometry, east, north):
    return affine_transform(geometry, [1, 0, 0, -1, -east, north])


def model_heights(sampler, metric_points):
    values = sampler.sample(metric_points)
    values = np.where(np.isfinite(values), values - BASE_ELEVATION, 0.)
    # Interpolate the heights actually stored in the GLB's Float32 vertices.
    return values.astype('float32').astype('float64')


def interpolate_faces(corners, u, v):
    """Interpolate NW, NE, SW, SE heights on the NE–SW split of a square."""
    nw, ne, sw, se = corners
    return np.where(u + v <= 1,
                    nw + u * (ne - nw) + v * (sw - nw),
                    se + (1 - u) * (sw - se) + (1 - v) * (ne - se))


def sample_city_surface(sampler, xz, step):
    """Sample the same face planes as the tile meshes, using city-local metres."""
    cells = np.floor(xz / step)
    u, v = (xz / step - cells).T
    corners = cells[:, None, :] + np.array([[0, 0], [1, 0], [0, 1], [1, 1]])
    unique, indices = np.unique(corners.reshape(-1, 2), axis=0, return_inverse=True)
    metric = np.column_stack((ORIGIN[0] + unique[:, 0] * step, ORIGIN[1] - unique[:, 1] * step))
    heights = model_heights(sampler, metric)[indices].reshape(-1, 4)
    return interpolate_faces(heights.T, u, v)


@lru_cache(maxsize=len(GRID_STEPS))
def grid_topology(step):
    axis = np.arange(0, TILE_SIZE + 1, step)
    x, z = np.meshgrid(axis, axis)
    xz = np.column_stack((x.ravel(), z.ravel()))
    width = len(axis)
    corner = np.arange(len(xz)).reshape(width, width)[:-1, :-1].ravel()
    faces = np.concatenate((np.column_stack((corner, corner + width, corner + 1)),
                            np.column_stack((corner + 1, corner + width, corner + width + 1))))
    triangles = xz[faces]
    return xz, faces, shapely.polygons(triangles), triangles.mean(axis=1)


def triangulate(polygon):
    rings = [np.asarray(ring.coords)[:-1] for ring in (polygon.exterior, *polygon.interiors)]
    coordinates = np.concatenate(rings)
    ring_ends = np.cumsum([len(ring) for ring in rings], dtype=np.uint32)
    faces = mapbox_earcut.triangulate_float64(coordinates, ring_ends).reshape(-1, 3)
    return coordinates[faces]


class TerrainGrid:
    def __init__(self, sampler, east, north, detail):
        self.east = east
        self.north = north
        self.step = GRID_STEPS[detail]
        self.xz, self.faces, self.facets, self.centers = grid_topology(self.step)
        metric = np.column_stack((east + self.xz[:, 0], north - self.xz[:, 1]))
        height = model_heights(sampler, metric)
        width = TILE_SIZE // self.step + 1
        self.heights = height.reshape(width, width)
        self.vertices = np.column_stack((self.xz[:, 0], height, self.xz[:, 1]))

    def terrain(self, region):
        local = local_polygon(region, self.east, self.north)
        inside = shapely.intersects_xy(local, *self.centers.T)
        mesh = trimesh.Trimesh(self.vertices.copy(), self.faces[inside], process=False)
        mesh.remove_unreferenced_vertices()
        return mesh

    def heights_at(self, coordinates):
        positions = coordinates / self.step
        last_cell = self.heights.shape[0] - 2
        i, j = np.clip(np.floor(positions).astype(int), 0, last_cell).T
        u, v = (positions - np.column_stack((i, j))).T
        corners = self.heights[j, i], self.heights[j, i + 1], self.heights[j + 1, i], self.heights[j + 1, i + 1]
        return interpolate_faces(corners, u, v)

    def surface(self, geometry, lift):
        """Clip the mask by the terrain facets before triangulating it.

        Every output triangle belongs to a single terrain plane. A constant
        lift therefore clears that plane across the entire triangle.
        """
        if geometry.is_empty or geometry.area == 0:
            return None
        local = local_polygon(geometry, self.east, self.north)
        shapely.prepare(local)
        hits = np.flatnonzero(shapely.intersects(local, self.facets))
        contained = shapely.covers(local, self.facets[hits])
        triangles = [self.xz[self.faces[hits[contained]]]]
        fragments = shapely.intersection(self.facets[hits[~contained]], local)
        for fragment in fragments:
            for polygon in polygons(fragment):
                if polygon.area > 0:
                    triangles.append(triangulate(polygon))

        triangles = np.concatenate(triangles).astype('float32').astype('float64')
        ab = triangles[:, 1] - triangles[:, 0]
        ac = triangles[:, 2] - triangles[:, 0]
        cross = ab[:, 0] * ac[:, 1] - ab[:, 1] * ac[:, 0]
        valid = cross != 0
        triangles = triangles[valid]
        reverse = cross[valid] > 0
        triangles[reverse] = triangles[reverse][:, [0, 2, 1]]
        coverage = np.abs(cross).sum() / 2
        if abs(coverage - local.area) > max(.001, local.length * .00006):
            raise ValueError(f'Surface triangulation covers {coverage:.6f} of {local.area:.6f} m²')
        if not len(triangles):
            return None
        coordinates, inverse = np.unique(triangles.reshape(-1, 2), axis=0, return_inverse=True)
        heights = self.heights_at(coordinates) + lift
        vertices = np.column_stack((coordinates[:, 0], heights, coordinates[:, 1]))
        return trimesh.Trimesh(vertices, inverse.reshape(-1, 3), process=False)
