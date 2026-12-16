"""Extract real 1 m elevation data from native TIFF overviews using HTTP byte ranges."""
import math
import time
import requests
import numpy as np
import rasterio
from rasterio.enums import Resampling
from .config import RAW, CACHE, REPORTS
from .download import catalogs, checksum
from .state import write_json, read_json, logger, now
from .elevation import resample_elevation, NODATA

EXTRACTION_VERSION='2-nodata-safe'

def cached_path(name): return CACHE/'remote_mds_1m'/f'{name}.tif'

def materialize(feature):
 for attempt in range(3):
  try: return _materialize(feature)
  except (requests.RequestException,rasterio.errors.RasterioIOError,OSError,ValueError) as error:
   logger().warning('Extracción %s intento %s/3: %s',feature['properties']['nombre_hoja'],attempt+1,error)
   if attempt==2: raise
   time.sleep(2**attempt)

def _materialize(feature):
 props=feature['properties']; name=props['nombre_hoja']; url=props['mds_geotiff']
 path=cached_path(name); meta_path=path.with_suffix('.json')
 cached=read_json(meta_path,{})
 if path.exists() and cached.get('extraction_version')==EXTRACTION_VERSION and cached.get('complete') and path.stat().st_size==cached.get('size') and checksum(path)==cached.get('sha256'):
  with rasterio.open(path) as src:
   if src.crs and src.width and src.height: return path
 path.parent.mkdir(parents=True,exist_ok=True)
 start=time.time()
 temp=path.with_suffix('.part.tif')
 with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN='EMPTY_DIR',CPL_VSIL_CURL_ALLOWED_EXTENSIONS='.tif',
   GDAL_HTTP_TIMEOUT='90',GDAL_HTTP_MAX_RETRY='3',GDAL_HTTP_RETRY_DELAY='2',
   CPL_VSIL_CURL_CHUNK_SIZE=1024*1024,CPL_VSIL_CURL_CACHE_SIZE=32*1024*1024):
  with rasterio.open(url) as src:
   factor=max(1.,1/min(abs(src.res[0]),abs(src.res[1])))
   width=math.ceil(src.width/factor); height=math.ceil(src.height/factor)
   logger().info('HTTP Range %s: %sx%s nativos -> %sx%s, overviews=%s',name,src.width,src.height,width,height,src.overviews(1))
   if not src.overviews(1): raise ValueError('Native TIFF has no overview; use the resumable native downloader instead')
   overviews=src.overviews(1)
   overview_index=max((i for i,value in enumerate(overviews) if value<=factor),default=0)
   from .tiff_overview import extract_overview
   encoded,transfer=extract_overview(url,overview_index)
   affine=src.transform*src.transform.scale(src.width/width,src.height/height)
   with rasterio.io.MemoryFile(encoded) as memory:
    with memory.open() as overview:
     raw_values=overview.read(1)
     overview_transform=src.transform*src.transform.scale(src.width/overview.width,src.height/overview.height)
     values=resample_elevation(raw_values,overview_transform,src.crs,src.nodata,affine,height,width)
   profile=src.profile.copy(); profile.update(driver='GTiff',width=width,height=height,transform=affine,count=1,nodata=NODATA,compress='deflate',predictor=3,tiled=True,blockxsize=256,blockysize=256)
   profile.pop('photometric',None)
   with rasterio.open(temp,'w',**profile) as dst:
    dst.write(values,1); dst.update_tags(source_url=url,extraction='HTTP Range; native source overviews; bilinear 1m')
   meta={'sheet':name,'url':url,'complete':True,'native_dimensions':[src.width,src.height],'native_resolution':list(src.res),
    'overviews':src.overviews(1),'crs':str(src.crs),'resolution':list(affine)[:6],'elevation_resampling':'bilinear from native TIFF overview closest to 1m',
    'downloaded_full_native':False,'extraction_version':EXTRACTION_VERSION,'native_nodata':src.nodata,'created_at':now(),**transfer}
 temp.replace(path)
 meta.update(size=path.stat().st_size,sha256=checksum(path),elapsed_seconds=round(time.time()-start,2))
 write_json(meta_path,meta)
 logger().info('[OK] MDS por ventanas %s %.2f MB %.1f segundos',name,path.stat().st_size/1e6,time.time()-start)
 return path

if __name__=='__main__':
 feature=next(f for f in catalogs()['ide_2025'] if not (RAW/'mds'/f'{f["properties"]["nombre_hoja"]}.tif').exists())
 print(materialize(feature))
