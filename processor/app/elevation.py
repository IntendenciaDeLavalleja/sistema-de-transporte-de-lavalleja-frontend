"""Elevation resampling with an explicit NoData mask, including unreferenced TIFF IFDs."""
import numpy as np
from rasterio.warp import reproject
from rasterio.enums import Resampling

NODATA=-9999.

def resample_elevation(values,source_transform,crs,source_nodata,target_transform,height,width):
 valid=np.isfinite(values)
 if source_nodata is not None: valid &= values!=source_nodata
 source=np.where(valid,values,NODATA).astype('float32')
 result=np.full((height,width),NODATA,dtype='float32')
 reproject(source,result,src_transform=source_transform,src_crs=crs,src_nodata=NODATA,
  dst_transform=target_transform,dst_crs=crs,dst_nodata=NODATA,resampling=Resampling.bilinear,warp_mem_limit=64)
 return result
