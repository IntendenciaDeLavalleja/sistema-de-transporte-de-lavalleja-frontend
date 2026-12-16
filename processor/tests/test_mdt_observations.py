import numpy as np
import rasterio
from rasterio.transform import from_origin
from shapely.geometry import Polygon, mapping
from app import raster
from app.state import write_json, read_json

def test_interpolated_terrain_is_not_a_measured_building_height(tmp_path,monkeypatch):
 """NoData in the original MDT must survive even if the visual terrain was filled."""
 for attr,folder in [('INTERMEDIATE','intermediate'),('PROCESSED','processed'),('REPORTS','reports')]:
  target=tmp_path/folder; target.mkdir(); monkeypatch.setattr(raster,attr,target)
 path=tmp_path/'normalized.tif'
 with rasterio.open(path,'w',driver='GTiff',width=10,height=10,count=3,dtype='float32',crs='EPSG:5382',transform=from_origin(0,10,1,1),nodata=raster.NODATA) as dst:
  dst.write(np.full((10,10),130,dtype='float32'),1)
  dst.write(np.full((10,10),120,dtype='float32'),2)
  dst.write(np.full((10,10),raster.NODATA,dtype='float32'),3)
  dst.update_tags(terrain_source='ide_mdt_2017_2018')
 monkeypatch.setattr(raster,'normalized_path',lambda _name:path)
 monkeypatch.setattr(raster,'sheets',lambda _area:[{'properties':{'nombre_hoja':'test'}}])
 feature={'type':'Feature','geometry':mapping(Polygon([(1,1),(9,1),(9,9),(1,9)])),
  'properties':{'id':'real_footprint','geometry_source':'overture'}}
 write_json(raster.INTERMEDIATE/'buildings-pilot.geojson',{'type':'FeatureCollection','features':[feature]})
 output=raster.heights('pilot')
 props=read_json(output)['features'][0]['properties']
 assert props['height_source']=='default_estimate'
 assert props['height_m']==3.3
 assert props['ground_elevation_m']==120
