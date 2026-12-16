"""Audit and retain unchanged sectors when correcting raster-derived geometry."""
import hashlib
import sys
import rasterio
from shapely.geometry import box
from .config import OUTPUT, REPORTS, PROCESSED, INTERMEDIATE, ORIGIN, TILE_SIZE
from .download import sheets
from .raster import normalized_path
from .state import read_json, write_json, fingerprint, now

def ground_state():
 result={}
 for feature in sheets('minas'):
  name=feature['properties']['nombre_hoja']
  with rasterio.open(normalized_path(name)) as dataset:
   result[name]={'sha256':hashlib.sha256(dataset.read(2).tobytes()).hexdigest(),'bounds':list(dataset.bounds)}
 return result

def baseline():
 write_json(REPORTS/'repair-baseline.json',{'created_at':now(),'ground':ground_state()})
 print('Ground baseline recorded; existing sector metadata retains original building values.')

def prepare():
 before=read_json(REPORTS/'repair-baseline.json')['ground']; after=ground_state()
 changed=[name for name in after if after[name]['sha256']!=before[name]['sha256']]
 boxes=[box(*after[name]['bounds']).buffer(40) for name in changed]
 names=[f['properties']['nombre_hoja'] for f in sheets('minas')]
 signature=fingerprint([PROCESSED/'buildings-minas.geojson',INTERMEDIATE/'urban-minas.geojson']+[normalized_path(name) for name in names],'geometry-v5-minas')
 properties={f['properties']['id']:f['properties'] for f in read_json(PROCESSED/'buildings-minas.geojson')['features']}
 rebuilt=[]; reused=[]
 for path in (OUTPUT/'metadata/minas').glob('*.json'):
  meta=read_json(path); tile=meta['tile']; x,_,z=tile['position']
  region=box(ORIGIN[0]+x,ORIGIN[1]-z-TILE_SIZE,ORIGIN[0]+x+TILE_SIZE,ORIGIN[1]-z)
  dirty=tile['id']=='4_1' or any(region.intersects(bounds) for bounds in boxes)
  for building in meta['buildings']:
   props=properties[building['id']]
   if any(props[key]!=building[key] for key in ('height_m','ground_elevation_m')): dirty=True
   preserved={key:building[key] for key in ('footprint','holes','centroid')}
   building.clear(); building.update({key:value for key,value in props.items() if key!='source_properties'}); building.update(preserved)
  meta['fingerprint']='requires_rebuild' if dirty else signature
  write_json(path,meta)
  (rebuilt if dirty else reused).append(tile['id'])
 report={'created_at':now(),'changed_ground_sheets':changed,'sectors_to_rebuild':rebuilt,'sectors_reused':reused,
  'rule':'Reuse only when terrain raster hashes and all exported building heights/base elevations are unchanged; include a 40 m raster-border margin. Sector 4_1 also re-exports float32-safe triangles.'}
 write_json(REPORTS/'repair-plan.json',report)
 print({'changed_ground_sheets':len(changed),'rebuild':len(rebuilt),'reuse':len(reused)})

if __name__=='__main__':
 {'baseline':baseline,'prepare':prepare}[sys.argv[1]]()
