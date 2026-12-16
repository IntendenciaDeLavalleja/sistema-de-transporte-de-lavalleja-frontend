import numpy as np
import pytest
from shapely.geometry import Polygon, mapping
from app.geometry import building_mesh
from app.config import BASE_ELEVATION

def test_extrusion_preserves_hole_and_vertical_walls():
 polygon=Polygon([(0,0),(20,0),(20,20),(0,20)],holes=[[(5,5),(5,15),(15,15),(15,5)]])
 feature={'geometry':mapping(polygon),'properties':{'height_m':6,'ground_elevation_m':BASE_ELEVATION}}
 mesh=building_mesh(feature,0,20)
 assert mesh.is_watertight
 assert abs(mesh.volume)==pytest.approx(polygon.area*6.8,rel=.001)
 assert set(np.round(mesh.vertices[:,1],2))=={-.8,6}
 assert np.isfinite(mesh.vertex_normals).all()
