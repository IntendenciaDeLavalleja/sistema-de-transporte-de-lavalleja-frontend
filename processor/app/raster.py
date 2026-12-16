"""Window-safe raster alignment, height inference and low-resolution control images."""
import math
from pathlib import Path
from collections import Counter, OrderedDict
import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.warp import reproject
from rasterio.transform import from_origin
from rasterio.features import geometry_mask
from rasterio.windows import from_bounds
from scipy.ndimage import distance_transform_edt, minimum_filter, gaussian_filter
from shapely.geometry import shape, mapping
from shapely.ops import transform
from PIL import Image, ImageDraw
from .config import RAW, INTERMEDIATE, PROCESSED, REPORTS, OUTPUT, CRS, TO_METRIC
from .download import sheets
from .state import read_json, write_json, fingerprint, logger, now
from .elevation import resample_elevation

NODATA=-9999.

def fill_nearest(values):
 good=np.isfinite(values)&(values!=NODATA)
 if not good.any(): raise ValueError('Raster has no valid samples')
 if good.all(): return values
 indices=distance_transform_edt(~good,return_distances=False,return_indices=True)
 return values[tuple(indices)]

def normalized_path(name): return INTERMEDIATE/'rasters'/f'{name}.tif'

def source_mds_path(name):
 native=RAW/'mds'/f'{name}.tif'
 if native.exists(): return native
 from .stream import cached_path
 return cached_path(name)

def normalize(area='minas',force=False):
 reports=[]
 for feature in sheets(area):
  name=feature['properties']['nombre_hoja']
  source=source_mds_path(name); mdt=RAW/'mdt'/f'{name}.tif'
  if not source.exists(): raise FileNotFoundError(source)
  target=normalized_path(name); report_path=target.with_suffix('.json')
  signature=fingerprint([source,mdt],extra='aligned-1m-v5-nodata-safe')
  prior=read_json(report_path,{})
  if target.exists() and prior.get('fingerprint')==signature and not force:
   reports.append(prior); continue
  geom=transform(TO_METRIC.transform,shape(feature['geometry']))
  left,bottom,right,top=geom.bounds
  left,bottom=math.floor(left)-2,math.floor(bottom)-2
  right,top=math.ceil(right)+2,math.ceil(top)+2
  width,height=right-left,top-bottom
  affine=from_origin(left,top,1,1)
  layers=[]; metadata=[]
  for path in (source,mdt):
   if not path.exists(): continue
   values=np.full((height,width),NODATA,dtype='float32')
   with rasterio.open(path) as src:
    if not src.crs: raise ValueError(f'{path}: missing CRS')
    raster_source=rasterio.band(src,1); source_transform=src.transform
    if path==source and min(src.res)<.5 and src.overviews(1):
     factor=1/min(src.res); target_width=math.ceil(src.width/factor); target_height=math.ceil(src.height/factor)
     level=max((i for i,value in enumerate(src.overviews(1)) if value<=factor),default=0)
     with rasterio.open(path,overview_level=level) as overview:
      raw_values=overview.read(1)
      overview_transform=src.transform*src.transform.scale(src.width/overview.width,src.height/overview.height)
     source_transform=src.transform*src.transform.scale(src.width/target_width,src.height/target_height)
     raster_source=resample_elevation(raw_values,overview_transform,src.crs,src.nodata,source_transform,target_height,target_width)
    reproject(source=raster_source,destination=values,src_transform=source_transform,src_crs=src.crs,
     src_nodata=src.nodata,dst_transform=affine,dst_crs=CRS,dst_nodata=NODATA,resampling=Resampling.bilinear,num_threads=2,warp_mem_limit=96)
    metadata.append({'path':str(path),'crs':str(src.crs),'resolution':list(src.res),'width':src.width,'height':src.height,
     'bounds':list(src.bounds),'nodata':src.nodata,'valid_fraction':float(np.mean(values!=NODATA)), 'tags':src.tags()})
   layers.append(values)
  roi_mask=geometry_mask([mapping(geom)],(height,width),affine,invert=True)
  layers[0][~roi_mask]=NODATA
  mds_valid=(layers[0]!=NODATA)&np.isfinite(layers[0])
  # Fill only for terrain interpolation; leave invalid MDS pixels excluded from height measurements.
  surface=fill_nearest(layers[0])
  raw_ground=layers[1] if len(layers)==2 else np.full_like(surface,NODATA)
  raw_ground[~roi_mask]=NODATA
  if np.any(np.isfinite(raw_ground)&(raw_ground!=NODATA)):
   ground=fill_nearest(layers[1]); terrain_source='ide_mdt_2017_2018'
  else:
   ground=gaussian_filter(minimum_filter(surface,size=35),sigma=8).astype('float32')
   terrain_source='mds_lower_envelope_estimate'
  profile={'driver':'GTiff','height':height,'width':width,'count':3,'dtype':'float32','crs':CRS,'transform':affine,
   'nodata':NODATA,'compress':'deflate','predictor':3,'tiled':True,'blockxsize':256,'blockysize':256}
  target.parent.mkdir(parents=True,exist_ok=True)
  temp=target.with_suffix('.part.tif')
  with rasterio.open(temp,'w',**profile) as dst:
   dst.write(layers[0],1); dst.write(ground,2); dst.write(raw_ground,3)
   dst.set_band_description(1,'MDS 2025 elevation in metres')
   dst.set_band_description(2,terrain_source)
   dst.set_band_description(3,'MDT valid observations only; no extrapolated pixels for building heights')
   dst.update_tags(terrain_source=terrain_source)
  temp.replace(target)
  report={'sheet':name,'fingerprint':signature,'path':str(target),'crs':CRS,'resolution_m':1,'terrain_source':terrain_source,
   'mds_valid_fraction':float(mds_valid.mean()),'mdt_valid_fraction':float(np.mean(raw_ground!=NODATA)),
   'ground_min_m':float(ground.min()),'ground_max_m':float(ground.max()),'inputs':metadata,
   'vertical_note':'Both IDE metadata records confirm orthometric EGM2008 elevations. Inter-epoch changes and measurement errors remain.', 'created_at':now()}
  write_json(report_path,report); reports.append(report)
  logger().info('[OK] Alineada %s %sx%s, terreno %s',name,width,height,terrain_source)
 write_json(REPORTS/f'normalization-{area}.json',{'sheets':reports,'metric_crs':CRS,'resolution_m':1})
 return reports

def robust_height(values):
 values=np.asarray(values,dtype=float)
 values=values[np.isfinite(values)]
 if values.size<4: return None
 median=float(np.median(values)); mad=float(np.median(np.abs(values-median)))
 trimmed=values[np.abs(values-median)<=max(1.5,3.5*mad)]
 if trimmed.size<4: return None
 height=float(np.percentile(trimmed,60))
 if height<1.8: return None
 iqr=float(np.percentile(trimmed,75)-np.percentile(trimmed,25))
 confidence=float(np.clip(.92-iqr/max(height,1)*.5-(1-trimmed.size/values.size)*.3,.15,.94))
 return height,confidence,{'samples':int(values.size),'retained':int(trimmed.size),'median':median,'iqr':iqr,'mad':mad}

def fallback_height(props,default=3.3):
 def number(value):
  try: return float(str(value).replace('m','').strip().split(';')[0])
  except (ValueError,TypeError): return None
 height=number(props.get('source_height'))
 if height and height>0: return height,'source_height',.65
 floors=number(props.get('source_levels'))
 if floors and floors>0: return floors*3.3,'building_levels',.45
 return default,'default_estimate',.2

class ElevationSampler:
 def __init__(self,names):
  self.datasets=[rasterio.open(normalized_path(name)) for name in names if normalized_path(name).exists()]
  self.ground_cache={}
 def close(self):
  for dataset in self.datasets: dataset.close()
 def sample(self,coords,band=2):
  coords=np.asarray(coords,dtype=float)
  result=np.full(len(coords),np.nan,dtype=float)
  for dataset in self.datasets:
   b=dataset.bounds
   mask=(coords[:,0]>=b.left)&(coords[:,0]<=b.right)&(coords[:,1]>=b.bottom)&(coords[:,1]<=b.top)&~np.isfinite(result)
   indices=np.flatnonzero(mask)
   if not len(indices): continue
   if band==2:
    if dataset.name not in self.ground_cache: self.ground_cache[dataset.name]=dataset.read(2)
    array=self.ground_cache[dataset.name]
    columns=(coords[indices,0]-dataset.transform.c)/dataset.transform.a-.5
    rows=(coords[indices,1]-dataset.transform.f)/dataset.transform.e-.5
    from scipy.ndimage import map_coordinates
    values=map_coordinates(array,[rows,columns],order=1,mode='nearest').astype(float)
   else:
    values=np.array(list(dataset.sample(coords[indices],indexes=band,masked=True))).reshape(-1)
    values=np.asarray(np.ma.filled(values,np.nan))
   values[values==NODATA]=np.nan
   result[indices]=values
  return result
 def dataset_for(self,geometry):
  p=geometry.representative_point()
  for dataset in self.datasets:
   b=dataset.bounds
   if b.left<=p.x<=b.right and b.bottom<=p.y<=b.top: return dataset
  return None

def heights(area='minas',force=False):
 source=INTERMEDIATE/f'buildings-{area}.geojson'
 target=PROCESSED/f'buildings-{area}.geojson'
 names=[f['properties']['nombre_hoja'] for f in sheets(area)]
 dependencies=[source]+[normalized_path(n) for n in names]
 signature=fingerprint(dependencies,'heights-v3-valid-mdt')
 report_path=REPORTS/f'heights-{area}.json'
 prior=read_json(report_path,{})
 if target.exists() and prior.get('fingerprint')==signature and not force: return target
 features=read_json(source)['features']; sampler=ElevationSampler(names)
 stats=Counter(); confidence=[]
 raster_cache=OrderedDict()
 try:
  for feature in features:
   props=feature['properties']; geom=shape(feature['geometry'])
   dataset=sampler.dataset_for(geom)
   h,method,certainty=fallback_height(props)
   ground=120.; provenance='unavailable'; measured=None
   if dataset:
    provenance=dataset.tags().get('terrain_source')
    # Work only within this footprint's window, never load a whole high-resolution sheet.
    window=from_bounds(*geom.bounds,transform=dataset.transform).round_offsets().round_lengths()
    window=window.intersection(rasterio.windows.Window(0,0,dataset.width,dataset.height))
    if window.width>=1 and window.height>=1:
     if dataset.name not in raster_cache:
      raster_cache[dataset.name]=dataset.read()
      # At most ~450 MB for all 47 normalized 1 m grids; native rasters are never cached here.
      if len(raster_cache)>48: raster_cache.popitem(last=False)
     raster_cache.move_to_end(dataset.name)
     row,col=int(window.row_off),int(window.col_off)
     window_data=raster_cache[dataset.name][:,row:row+int(window.height),col:col+int(window.width)]
     values=window_data[[0,2]]
     inner=geom.buffer(-.6)
     if inner.is_empty: inner=geom
     mask=geometry_mask([mapping(inner)],values.shape[1:],dataset.window_transform(window),invert=True)
     valid=mask&(values[0]!=NODATA)&(values[1]!=NODATA)&np.isfinite(values).all(axis=0)
     ground_values=values[1][mask&(values[1]!=NODATA)]
     if ground_values.size: ground=float(np.percentile(ground_values,35))
     else:
      filled_ground=window_data[1]
      if np.any(mask): ground=float(np.percentile(filled_ground[mask],35))
      provenance=provenance+'_extrapolated'
     if provenance=='ide_mdt_2017_2018' and valid.sum()>=4:
      measured=robust_height(values[0][valid]-values[1][valid])
      if measured: h,certainty,details=measured; method='mds_minus_mdt'; props['height_statistics']=details
   props.update(height_m=round(h,2),ground_elevation_m=round(ground,2),height_source=method,
    height_class='derived' if method=='mds_minus_mdt' else 'inferred' if method in ('source_height','building_levels') else 'estimated',
    confidence=round(certainty,3),estimated=True,terrain_source=provenance)
   stats[method]+=1; confidence.append(certainty)
 finally: sampler.close()
 write_json(target,{'type':'FeatureCollection','crs':{'type':'name','properties':{'name':CRS}},'features':features})
 report={'area':area,'fingerprint':signature,'buildings':len(features),'height_sources':dict(stats),'mean_confidence':float(np.mean(confidence)) if confidence else 0,
  'method':'60th percentile after median/MAD rejection inside an eroded footprint; MDS 2025 minus MDT 2017–2018 at 1 m; no maximum height cap.',
  'estimated':True,'vertical_uncertainty':'No survey-grade vertical registration; capture-date differences and vegetation may affect individual heights.', 'created_at':now()}
 write_json(report_path,report)
 logger().info('[OK] Alturas %s',dict(stats))
 return target

def orthophoto_preview(area='pilot'):
 results=[]
 for feature in sheets(area):
  name=feature['properties']['nombre_hoja']; path=RAW/'ortho'/f'{name}.tif'
  if not path.exists(): continue
  output=OUTPUT/'tiles'/f'ortho-{name}.jpg'
  meta_path=OUTPUT/'metadata'/f'ortho-{name}.json'
  if output.exists() and meta_path.exists():
   meta=read_json(meta_path)
   orthophoto_model(meta)
   write_json(meta_path,meta)
   results.append(meta)
   continue
  with rasterio.open(path) as src:
   # Rectify into the same metric system so the textured control mesh matches buildings exactly.
   metric_geom=transform(TO_METRIC.transform,shape(feature['geometry']))
   left,bottom,right,top=metric_geom.bounds
   size=1800; res=max(right-left,top-bottom)/size
   width=math.ceil((right-left)/res); height=math.ceil((top-bottom)/res)
   affine=from_origin(left,top,res,res)
   rgb=np.zeros((3,height,width),dtype='uint8')
   for band in range(3):
    reproject(rasterio.band(src,band+1),rgb[band],src_transform=src.transform,src_crs=src.crs,
     dst_transform=affine,dst_crs=CRS,resampling=Resampling.bilinear,warp_mem_limit=96)
   Image.fromarray(rgb.transpose(1,2,0)).save(output,quality=88)
   meta={'sheet':name,'url':f'tiles/{output.name}','bounds_metric':[left,bottom,right,top],'crs':CRS,'original_resolution_m':list(src.res),
    'original_dimensions':[src.width,src.height],'preview_dimensions':[width,height],'source':feature['properties']['ortimagen_geotiff']}
   orthophoto_model(meta)
   write_json(meta_path,meta); results.append(meta)
   # Side-by-side QA image: actual orthophoto and source vector outlines on it.
   buildings_path=PROCESSED/f'buildings-{area}.geojson'
   if buildings_path.exists():
    image=Image.open(output).convert('RGB'); draw=ImageDraw.Draw(image)
    for building in read_json(buildings_path)['features']:
     polygon=shape(building['geometry'])
     if polygon.intersects(metric_geom):
      coords=[((x-left)/res,(top-y)/res) for x,y in polygon.exterior.coords]
      draw.line(coords,fill=(108,242,154),width=2)
    (REPORTS/'screenshots').mkdir(exist_ok=True)
    image.save(REPORTS/'screenshots'/f'alignment-{name}.jpg',quality=93)
 return results

def orthophoto_model(meta):
 """A comparison texture draped on actual terrain; the main city remains solid geometry."""
 import trimesh
 from trimesh.visual.texture import TextureVisuals
 from trimesh.visual.material import PBRMaterial
 from .config import ORIGIN, BASE_ELEVATION
 target=OUTPUT/'models'/f'ortho-{meta["sheet"]}.glb'
 meta['model_url']=f'models/{target.name}'
 if target.exists(): return
 left,bottom,right,top=meta['bounds_metric']
 nx=math.ceil((right-left)/10)+1; nz=math.ceil((top-bottom)/10)+1
 east,north=np.meshgrid(np.linspace(left,right,nx),np.linspace(top,bottom,nz))
 coordinates=np.column_stack((east.ravel(),north.ravel()))
 sampler=ElevationSampler([meta['sheet']])
 try: elevations=sampler.sample(coordinates)
 finally: sampler.close()
 elevations=np.where(np.isfinite(elevations),elevations,BASE_ELEVATION)
 vertices=np.column_stack((coordinates[:,0]-ORIGIN[0],elevations-BASE_ELEVATION+.55,ORIGIN[1]-coordinates[:,1]))
 j,i=np.indices((nz-1,nx-1)); a=(j*nx+i).ravel()
 faces=np.concatenate((np.column_stack((a,a+nx,a+1)),np.column_stack((a+1,a+nx,a+nx+1))))
 uv=np.column_stack(((coordinates[:,0]-left)/(right-left),(coordinates[:,1]-bottom)/(top-bottom)))
 image=Image.open(OUTPUT/meta['url'])
 mesh=trimesh.Trimesh(vertices,faces,process=False)
 mesh.visual=TextureVisuals(uv=uv,material=PBRMaterial(name='orthophoto',baseColorTexture=image,roughnessFactor=1,metallicFactor=0))
 scene=trimesh.Scene(mesh)
 target.write_bytes(trimesh.exchange.gltf.export_glb(scene,include_normals=True))
