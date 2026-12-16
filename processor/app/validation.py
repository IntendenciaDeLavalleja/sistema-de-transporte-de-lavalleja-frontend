import math
from collections import Counter
from pathlib import Path
import numpy as np
import rasterio
import shapely
from shapely.geometry import shape
import trimesh
from .config import RAW, PROCESSED, OUTPUT, REPORTS, CRS
from .download import sheets
from .raster import normalized_path
from .state import read_json, write_json, now, logger

def validate(area='minas', activate=True):
 manifest=read_json(OUTPUT/f'manifest-{area}.json')
 if not manifest: raise FileNotFoundError(f'manifest-{area}.json')
 errors=[]; warnings=[]; models=[]; rasters=[]
 footprint_report=manifest.get('footprint_clearance')
 footprint_file=PROCESSED/f'buildings-{area}.geojson'
 if footprint_report:
  from .footprints import corrected_path
  footprint_file=corrected_path(area)
 features=read_json(footprint_file)['features']
 height_counts=Counter(); sources=Counter(); metadata_count=0
 for feature in features:
  geometry=shape(feature['geometry']); props=feature['properties']
  if geometry.is_empty or not geometry.is_valid: errors.append(f'Invalid footprint {props["id"]}')
  if not math.isfinite(props['height_m']) or props['height_m']<=0: errors.append(f'Invalid height {props["id"]}')
  if not math.isfinite(props['ground_elevation_m']): errors.append(f'Invalid ground {props["id"]}')
  height_counts[props['height_source']]+=1; sources[props['geometry_source']]+=1
 for feature in sheets(area):
  name=feature['properties']['nombre_hoja']; path=normalized_path(name)
  try:
   with rasterio.open(path) as dataset:
    if str(dataset.crs)!=CRS or dataset.count!=3: errors.append(f'{name}: invalid normalized grid')
    sample=dataset.read(1,out_shape=(32,32),masked=True)
    if not sample.count(): warnings.append(f'{name}: no valid MDS at coarse sample')
    rasters.append({'sheet':name,'width':dataset.width,'height':dataset.height,'crs':str(dataset.crs),'terrain_source':dataset.tags().get('terrain_source')})
  except Exception as error: errors.append(f'{name}: {error}')
 for tile in manifest['tiles']:
  meta=read_json(OUTPUT/tile['metadata_url'])
  if meta is None: errors.append(f'Missing metadata {tile["id"]}')
  else: metadata_count+=len(meta['buildings'])
  for key in ('url','lod_url'):
   path=OUTPUT/tile[key]
   try:
    scene=trimesh.load(path,force='scene')
    triangles=0
    for mesh in scene.geometry.values():
     triangles+=len(mesh.faces)
     if not np.isfinite(mesh.vertices).all(): errors.append(f'{path.name}: nonfinite vertex')
     if not mesh.nondegenerate_faces().all(): errors.append(f'{path.name}: degenerate triangles')
     if mesh.vertices.size and np.abs(mesh.vertices).max()>10000: errors.append(f'{path.name}: nonlocal coordinates')
    models.append({'file':tile[key],'bytes':path.stat().st_size,'triangles':triangles,'meshes':len(scene.geometry)})
   except Exception as error: errors.append(f'{path}: {error}')
 if metadata_count!=len(features): errors.append(f'Export count mismatch {metadata_count}/{len(features)}')
 clearance=None
 if footprint_report:
  from .clearance_audit import audit
  clearance=audit(area,manifest)
  write_json(REPORTS/f'glb-clearance-{area}.json',clearance)
  if not clearance['passed']:
   errors.append(f'Building geometry intrudes into the road or sidewalk corridor, or could not be checked. See glb-clearance-{area}.json.')
 pavement=None
 if manifest.get('pavement'):
  from .pavement_audit import audit as audit_pavement
  pavement=audit_pavement(area,manifest)
  write_json(REPORTS/f'pavement-audit-{area}.json',pavement)
  if not pavement['passed']:
   errors.append(f'Pavement has gaps or does not follow the terrain. See pavement-audit-{area}.json.')
 normal=read_json(REPORTS/f'normalization-{area}.json',{'sheets':[]})
 terrain_counts=Counter(record['terrain_source'] for record in normal['sheets'])
 mds_native=sum('/raw/mds/' in record['inputs'][0]['path'].replace('\\','/') for record in normal['sheets'])
 surveyed=sum(record['mds_valid_fraction']*r['width']*r['height'] for record,r in zip(normal['sheets'],rasters))/1e6
 summary={'updated_at':now(),'area':area,'pilot_only':area=='pilot','complete_requested_coverage':not errors,
  'complete_city':area=='minas' and len(rasters)==47 and not errors,'sheets_processed':len(rasters),'sheets_available':47,
  'sheets_pending':[f['properties']['nombre_hoja'] for f in sheets(area) if not normalized_path(f['properties']['nombre_hoja']).exists()],
  'grid_coverage_km2':manifest['coverage_km2'],'valid_mds_area_km2':round(surveyed,3),
  'buildings':len(features),'geometry_sources':dict(sources),'height_sources':dict(height_counts),
  'buildings_with_mds_height':height_counts['mds_minus_mdt'],'buildings_with_inferred_or_default_height':len(features)-height_counts['mds_minus_mdt'],
  'terrain_sheet_sources':dict(terrain_counts),'sectors':len(manifest['tiles']),'glb_files':len(models)+1,
  'mds_native_files_used':mds_native,'mds_http_overview_extractions_used':len(normal['sheets'])-mds_native,
  'working_elevation_resolution_m':1,
  'model_bytes':sum(m['bytes'] for m in models)+(OUTPUT/manifest['overview']['url']).stat().st_size,
  'roads_source':'OpenStreetMap / Overpass, cached raw response; widths approximated by road category.',
  'errors':errors,'warnings':warnings,'limitations':manifest['limitations']}
 validation={'checked_at':now(),'area':area,'passed':not errors,'errors':errors,'warnings':warnings,'rasters':rasters,'models':models,
  'vector_geometries_valid':not any('footprint' in e for e in errors),'exported_buildings':metadata_count,'source_buildings':len(features)}
 if footprint_report:
  summary['footprint_clearance']=footprint_report
  validation['road_clearance_passed']=clearance['passed']
 if pavement:
  summary['pavement']={key:pavement[key] for key in ('passed','models_checked','pavement_triangles_checked','min_clearance_m','missing_m2')}
  validation['pavement_passed']=pavement['passed']
 write_json(REPORTS/f'validation-{area}.json',validation); write_json(REPORTS/f'summary-{area}.json',summary)
 write_json(REPORTS/'validation.json',validation); write_json(REPORTS/'summary.json',summary)
 manifest['coverage_complete']=summary['complete_city']
 manifest['validation']={'passed':not errors,'checked_at':validation['checked_at']}
 if pavement: manifest['validation']['pavement_passed']=pavement['passed']
 write_json(OUTPUT/f'manifest-{area}.json',manifest)
 if activate and not errors:
  from .geometry import activate_manifest
  activate_manifest(manifest)
 logger().info('[%s] Validación: %s hojas, %s edificios, %s sectores, %s errores', 'OK' if not errors else 'ERROR',len(rasters),len(features),len(manifest['tiles']),len(errors))
 if errors: raise RuntimeError(f'{len(errors)} validation errors; reports/validation.json')
 return validation
