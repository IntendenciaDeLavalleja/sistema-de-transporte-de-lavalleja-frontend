"""Real Overture/OSM vectors, geometry repair and traceable source precedence."""
import json
import subprocess
import sys
from pathlib import Path
import requests
import shapely
from shapely.geometry import shape, mapping, Polygon, LineString, MultiPolygon
from shapely.ops import transform, unary_union, polygonize
from .config import RAW, INTERMEDIATE, REPORTS, TO_METRIC
from .download import coverage, HEADERS
from .state import read_json, write_json, logger, now

def polygons(geometry):
 if geometry.geom_type=='Polygon': return [geometry]
 if hasattr(geometry,'geoms'): return [p for g in geometry.geoms for p in polygons(g)]
 return []

def osm(area='minas'):
 path=RAW/'osm'/f'{area}.json'
 if path.exists(): return read_json(path)
 west,south,east,north=coverage(area).bounds
 bbox=f'{south},{west},{north},{east}'
 query=f'[out:json][timeout:180];(way["highway"]({bbox});way["building"]({bbox});relation["building"]({bbox});way["leisure"]({bbox});relation["leisure"]({bbox});way["landuse"~"grass|forest|recreation_ground|meadow|cemetery"]({bbox});way["natural"~"water|wood"]({bbox}););out geom;'
 errors=[]
 for endpoint in ('https://overpass-api.de/api/interpreter','https://overpass.kumi.systems/api/interpreter','https://overpass.private.coffee/api/interpreter'):
  try:
   response=requests.post(endpoint,data={'data':query},headers=HEADERS,timeout=(30,240))
   response.raise_for_status(); data=response.json()
   if 'remark' in data: raise ValueError(data['remark'])
   if 'elements' not in data: raise ValueError('Missing OSM elements')
   write_json(path,data)
   write_json(path.with_suffix('.source.json'),{'url':endpoint,'query':query,'downloaded_at':now(),'license':'ODbL 1.0; © OpenStreetMap contributors'})
   logger().info('[OK] OSM %s elementos',len(data['elements']))
   return data
  except (requests.RequestException,ValueError) as error:
   errors.append(str(error)); logger().warning('Overpass: %s',error)
 raise RuntimeError('; '.join(errors))

def overture(area='minas'):
 path=RAW/'overture'/f'{area}.geojson'
 if path.exists(): return read_json(path)['features']
 path.parent.mkdir(parents=True,exist_ok=True)
 bbox=','.join(map(str,coverage(area).bounds))
 temp=path.with_suffix('.download.geojson')
 command=['overturemaps','download',f'--bbox={bbox}','-f','geojson','--type=building','-o',str(temp)]
 logger().info('Overture: consulta acotada %s',bbox)
 result=subprocess.run(command,capture_output=True,text=True,timeout=900)
 if result.returncode: raise RuntimeError(result.stderr[-3000:])
 data=read_json(temp)
 if data.get('type')!='FeatureCollection': raise ValueError('Overture invalid')
 temp.replace(path)
 try: release=requests.get('https://stac.overturemaps.org/catalog.json',timeout=30).json().get('latest')
 except requests.RequestException: release=None
 write_json(path.with_suffix('.source.json'),{'command':command,'release':release,'downloaded_at':now(),'features':len(data['features']),'license':'Overture Buildings: ODbL 1.0; Microsoft Global ML Building Footprints ODbL, Google Open Buildings CC BY 4.0, © OpenStreetMap contributors; retain per-feature sources'})
 return data['features']

def osm_geometry(element):
 if element['type']=='way':
  coordinates=[(p['lon'],p['lat']) for p in element.get('geometry',[]) if 'lon' in p]
  if len(coordinates)<2: return None
  if coordinates[0]==coordinates[-1] and len(coordinates)>3: return Polygon(coordinates)
  return LineString(coordinates)
 outer=[]; inner=[]
 for member in element.get('members',[]):
  coordinates=[(p['lon'],p['lat']) for p in member.get('geometry',[]) if 'lon' in p]
  if len(coordinates)>1: (inner if member.get('role')=='inner' else outer).append(LineString(coordinates))
 if not outer: return None
 geom=unary_union(list(polygonize(unary_union(outer))))
 if inner: geom=geom.difference(unary_union(list(polygonize(unary_union(inner)))))
 return geom

def buildings(area='minas',force=False):
 target=INTERMEDIATE/f'buildings-{area}.geojson'
 if target.exists() and not force: return target
 extent=transform(TO_METRIC.transform,coverage(area))
 over=[]; warnings=[]
 try: over=overture(area)
 except Exception as error:
  warnings.append(f'Overture: {error}'); logger().warning(warnings[-1])
 osm_data=osm(area)
 records=[]; invalid=0; duplicates=0
 def add(geom,properties,source,identifier):
  nonlocal invalid
  if geom is None: return
  metric=transform(TO_METRIC.transform,geom)
  if not metric.is_valid: invalid+=1; metric=shapely.make_valid(metric)
  for i,polygon in enumerate(polygons(metric)):
   if polygon.area<8 or not extent.intersects(polygon): continue
   polygon=polygon.simplify(.18,preserve_topology=True)
   records.append({'type':'Feature','geometry':mapping(polygon),'properties':{
    'id':f'{source}_{identifier}_{i}','geometry_source':source,'source_properties':properties,
    'source_height':properties.get('height'),'source_levels':properties.get('building:levels',properties.get('num_floors'))}})
 for feature in over: add(shape(feature['geometry']),feature['properties'],'overture',feature.get('id',feature['properties'].get('id',len(records))))
 initial=len(records)
 existing=[shape(f['geometry']) for f in records]
 tree=shapely.STRtree(existing) if existing else None
 for element in osm_data['elements']:
  if not element.get('tags',{}).get('building'): continue
  geom=osm_geometry(element)
  if geom is None: continue
  metric=transform(TO_METRIC.transform,geom)
  if tree is not None:
   candidates=tree.query(metric,predicate='intersects')
   overlap=sum(metric.intersection(existing[i]).area for i in candidates)
   if overlap>metric.area*.18:
    duplicates+=1; continue
  add(geom,element.get('tags',{}),'osm',element['id'])
 # Eliminate overlapping duplicates within both sources. Keep larger/earlier footprint.
 clean=[]; accepted=[]; removed=0
 geometries=[shape(f['geometry']) for f in records]
 index=shapely.STRtree(geometries) if geometries else None
 excluded=set()
 for i,feature in enumerate(records):
  if i in excluded: continue
  geometry=geometries[i]
  for j in index.query(geometry,predicate='intersects'):
   j=int(j)
   if j<=i: continue
   other=geometries[j]
   if geometry.intersection(other).area/min(geometry.area,other.area)>.65: excluded.add(j)
  clean.append(feature)
 removed=len(excluded)
 write_json(target,{'type':'FeatureCollection','crs':{'type':'name','properties':{'name':'EPSG:5382'}},'features':clean})
 report={'area':area,'overture_features':len(over),'overture_accepted':initial,'osm_supplements':len(records)-initial,
  'invalid_repaired':invalid,'osm_overlaps_skipped':duplicates,'duplicate_polygons_removed':removed,
  'buildings':len(clean),'footprint_area_m2':sum(shape(f['geometry']).area for f in clean),'warnings':warnings,
  'coverage_method':'Observed vector footprints clipped by intersection with official grid; no random infill.',
  'limitations':['Footprints combine different capture dates; completeness is not inferred from feature count.'], 'created_at':now()}
 write_json(REPORTS/f'buildings-{area}.json',report)
 if not clean: raise RuntimeError('No building footprints acquired')
 logger().info('[OK] %s edificios reales (%s Overture, %s suplementos OSM)',len(clean),initial,len(records)-initial)
 return target

def urban_layers(area='minas'):
 target=INTERMEDIATE/f'urban-{area}.geojson'
 if target.exists(): return target
 features=[]
 for element in osm(area)['elements']:
  tags=element.get('tags',{})
  kind='roads' if 'highway' in tags else 'green' if ('leisure' in tags or 'landuse' in tags or 'natural' in tags) else None
  if kind is None: continue
  geometry=osm_geometry(element)
  if geometry is None or geometry.is_empty: continue
  geometry=shapely.make_valid(transform(TO_METRIC.transform,geometry))
  features.append({'type':'Feature','geometry':mapping(geometry),'properties':{'id':str(element['id']),'layer':kind,**tags}})
 write_json(target,{'type':'FeatureCollection','features':features})
 return target
