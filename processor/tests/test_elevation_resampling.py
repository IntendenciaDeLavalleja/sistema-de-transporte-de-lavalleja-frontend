import numpy as np
from rasterio.transform import from_origin
from app.elevation import NODATA,resample_elevation

def test_nodata_cannot_be_interpolated_into_negative_terrain():
 values=np.full((8,8),NODATA,dtype='float32'); values[:,:4]=130
 result=resample_elevation(values,from_origin(600000,6200000,.8,.8),'EPSG:5382',NODATA,from_origin(600000,6200000,1,1),7,7)
 valid=result[result!=NODATA]
 assert valid.size>0
 assert np.allclose(valid,130)
 assert np.any(result==NODATA)
