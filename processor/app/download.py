"""HTTP cache: atomic completion, Range resume, validators, checksums, bounded concurrency."""
import hashlib
import os
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import requests
from shapely.geometry import shape, Point
from shapely.ops import unary_union
from .config import RAW, REPORTS, CATALOGS, ORIGIN_LONLAT
from .state import read_json, write_json, now, logger

HEADERS={'User-Agent':'Minas3D/1.0 local-geospatial-research (public open data)'}

def checksum(path):
 h=hashlib.sha256()
 with Path(path).open('rb') as file:
  for block in iter(lambda:file.read(4*1024*1024),b''): h.update(block)
 return h.hexdigest()

def fetch(url, path, retries=4):
 path=Path(path)
 path.parent.mkdir(parents=True,exist_ok=True)
 meta_path=path.with_suffix(path.suffix+'.http.json')
 meta=read_json(meta_path,{})
 if path.exists() and meta.get('url')==url and meta.get('size')==path.stat().st_size and meta.get('complete'):
  return path
 partial=path.with_suffix(path.suffix+'.part')
 for attempt in range(retries):
  try:
   head=requests.head(url,headers=HEADERS,timeout=(20,60),allow_redirects=True)
   head.raise_for_status()
   size=int(head.headers.get('Content-Length',0))
   etag=head.headers.get('ETag')
   if path.exists() and size and path.stat().st_size==size:
    write_json(meta_path,{'url':url,'size':size,'etag':etag,'last_modified':head.headers.get('Last-Modified'),'sha256':checksum(path),'complete':True,'verified_at':now()})
    return path
   prior=read_json(partial.with_suffix('.resume.json'),{})
   start=partial.stat().st_size if partial.exists() else 0
   if start and prior.get('etag')!=etag:
    start=0
   if start and size and start==size and prior.get('etag')==etag:
    # An interruption can happen after the final byte but before atomic promotion.
    digest=checksum(partial)
    os.replace(partial,path)
    write_json(meta_path,{'url':url,'size':size,'etag':etag,'last_modified':head.headers.get('Last-Modified'),'sha256':digest,'complete':True,'verified_at':now()})
    logger().info('[OK] Recuperado archivo completo %s; no se repitió la descarga',path)
    return path
   if size and start>size: start=0
   request_headers=dict(HEADERS)
   if start:
    request_headers['Range']=f'bytes={start}-'
    if etag: request_headers['If-Range']=etag
   write_json(partial.with_suffix('.resume.json'),{'url':url,'etag':etag,'size':size})
   with requests.get(url,headers=request_headers,stream=True,timeout=(20,180)) as response:
    response.raise_for_status()
    if start and response.status_code!=206: start=0
    if response.status_code==206 and not response.headers.get('Content-Range','').startswith(f'bytes {start}-'):
     raise ValueError('Unexpected Content-Range')
    logger().info('Descargando %s: %.1f MB; reanudar desde %.1f MB',path.name,size/1e6,start/1e6)
    last_report=time.monotonic()
    with partial.open('ab' if start else 'wb') as file:
     for block in response.iter_content(1024*1024):
      if block: file.write(block)
      if time.monotonic()-last_report>20:
       logger().info('  %s %.1f / %.1f MB',path.name,file.tell()/1e6,size/1e6)
       last_report=time.monotonic()
   actual=partial.stat().st_size
   if size and actual!=size: raise ValueError(f'Incomplete: {actual}/{size}')
   digest=checksum(partial)
   os.replace(partial,path)
   write_json(meta_path,{'url':url,'size':actual,'etag':etag,'last_modified':head.headers.get('Last-Modified'),'sha256':digest,'complete':True,'verified_at':now()})
   logger().info('[OK] %s %.1f MB SHA256 %s',path.name,actual/1e6,digest[:12])
   return path
  except (requests.RequestException,OSError,ValueError) as error:
   logger().warning('Descarga %s intento %s/%s: %s',path.name,attempt+1,retries,error)
   if attempt==retries-1: raise
   time.sleep(min(2**attempt,8))

def catalogs():
 result={}
 for key,url in CATALOGS.items():
  path=RAW/'catalogs'/f'{key}.geojson'
  if not path.exists(): fetch(url,path)
  data=read_json(path)
  if data.get('type')!='FeatureCollection' or not data.get('features'): raise ValueError(f'Invalid {key} grid')
  for feature in data['features']:
   geometry=shape(feature['geometry'])
   if geometry.is_empty or not geometry.is_valid: raise ValueError(f'Invalid grid geometry: {key}')
  result[key]=data['features']
 return result

def sheets(area='minas'):
 all_sheets=catalogs()['ide_2025']
 if area=='pilot':
  return [f for f in all_sheets if shape(f['geometry']).covers(Point(*ORIGIN_LONLAT))]
 return all_sheets

def coverage(area='minas'):
 return unary_union([shape(f['geometry']) for f in sheets(area)])

def jobs(area='minas',ortho_mode='pilot',elevation_mode='windowed'):
 grids=catalogs()
 terrain={f['properties']['nombre_hoja']:f['properties']['mdt_geotiff'] for f in grids['mdt_2018'] if f['properties'].get('localidad')=='MIN'}
 pilot_names={f['properties']['nombre_hoja'] for f in sheets('pilot')}
 result=[]
 for feature in sheets(area):
  props=feature['properties']; name=props['nombre_hoja']
  native=RAW/'mds'/f'{name}.tif'
  partial=native.with_suffix('.tif.part')
  resume=read_json(partial.with_suffix('.resume.json'),{})
  native_available=native.exists() or (partial.exists() and partial.stat().st_size==resume.get('size'))
  if elevation_mode=='windowed' and not native_available:
   from .stream import cached_path
   result.append((props['mds_geotiff'],cached_path(name),name,'mds_windowed'))
  else: result.append((props['mds_geotiff'],native,name,'mds'))
  if name in terrain: result.append((terrain[name],RAW/'mdt'/f'{name}.tif',name,'mdt'))
  if ortho_mode=='full' or (ortho_mode=='pilot' and name in pilot_names):
   result.append((props['ortimagen_geotiff'],RAW/'ortho'/f'{name}.tif',name,'ortho'))
 return result

def budget(area='minas',ortho_mode='pilot',workers=2,elevation_mode='windowed'):
 selected=jobs(area,ortho_mode,elevation_mode)
 def inspect(job):
  url,path,name,kind=job
  sidecar=read_json(path.with_suffix('.tif.http.json'),{})
  try:
   response=requests.head(url,headers=HEADERS,timeout=(15,40),allow_redirects=True); response.raise_for_status()
   size=int(response.headers.get('Content-Length',0))
   if kind=='mds_windowed':
    from .stream import EXTRACTION_VERSION
    cache_meta=read_json(path.with_suffix('.json'),{})
    planned=path.stat().st_size if path.exists() else int(size*.025)+262144
    return {'sheet':name,'kind':kind,'url':url,'bytes':planned,'native_http_bytes':size,'estimated':not path.exists(),'cached':path.exists() and cache_meta.get('complete',False) and cache_meta.get('extraction_version')==EXTRACTION_VERSION}
   return {'sheet':name,'kind':kind,'url':url,'bytes':size,'native_http_bytes':size,'cached':path.exists() and path.stat().st_size==size}
  except requests.RequestException as error:
   return {'sheet':name,'kind':kind,'url':url,'bytes':sidecar.get('size',0),'error':str(error)}
 with ThreadPoolExecutor(max_workers=workers) as pool: entries=list(pool.map(inspect,selected))
 total=sum(x['bytes'] for x in entries)
 result={'area':area,'sheets':len(sheets(area)),'files':len(entries),'download_bytes':total,'remaining_bytes':sum(x['bytes'] for x in entries if not x.get('cached')),
  'estimated_working_disk_bytes':total+3_000_000_000,'raster_ram_budget_mb':1024,'container_memory_limit_mb':3072,
  'ortho_policy':ortho_mode,'elevation_mode':elevation_mode,'native_http_total_bytes':sum(x.get('native_http_bytes',x['bytes']) for x in entries),
  'network_budget_note':'Windowed MDS estimates include selected overview strips and metadata; actual transfers are recorded per extraction.',
  'entries':entries,'created_at':now()}
 write_json(REPORTS/f'budget-{area}.json',result)
 logger().info('Presupuesto: %s hojas, %.2f GB descarga, %.2f GB con derivados, memoria ráster <1 GB',result['sheets'],total/1e9,(total+3e9)/1e9)
 return result

def download(area='minas',ortho_mode='pilot',workers=2,progress=None,elevation_mode='windowed'):
 selected=jobs(area,ortho_mode,elevation_mode)
 features={f['properties']['nombre_hoja']:f for f in sheets(area)}
 errors=[]; complete=0
 with ThreadPoolExecutor(max_workers=workers) as pool:
  pending={}
  for url,path,name,kind in selected:
   if kind=='mds_windowed':
    from .stream import materialize
    future=pool.submit(materialize,features[name])
   else: future=pool.submit(fetch,url,path)
   pending[future]=(name,kind)
  for future in as_completed(pending):
   name,kind=pending[future]
   try: future.result(); complete+=1
   except Exception as error: errors.append({'sheet':name,'kind':kind,'error':str(error)})
   write_json(REPORTS/f'downloads-{area}.json',{'area':area,'elevation_mode':elevation_mode,'completed_files':complete,'total_files':len(selected),'errors':errors,'updated_at':now()})
   if progress: progress.update(f'Descargas {complete}/{len(selected)}',download_completed=complete,download_total=len(selected),errors=errors)
 if errors: raise RuntimeError(f'{len(errors)} descargas pendientes; ver reports/downloads-{area}.json')
 return selected
