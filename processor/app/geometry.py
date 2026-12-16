"""Real metric footprints -> flat-roof, Y-up glTF sectors with bounded draw calls."""
import gzip
import math
from collections import defaultdict
from uuid import uuid4
import numpy as np
import shapely
from shapely.geometry import shape, box
from shapely.ops import transform, unary_union
import trimesh
from trimesh.visual.material import PBRMaterial
from trimesh.visual.texture import TextureVisuals
from .config import (INTERMEDIATE, PROCESSED, OUTPUT, REPORTS, CRS, ORIGIN, ORIGIN_LONLAT,
 BASE_ELEVATION, TILE_SIZE, TO_METRIC, PIPELINE_VERSION)
from .download import coverage, sheets
from .footprints import repair_footprints, street_surfaces
from .raster import ElevationSampler, normalized_path, orthophoto_preview
from .state import read_json, write_json, fingerprint, logger, now
from .surfaces import CURB_LIFT_M, PARK_LIFT_M, PAVEMENT_LIFT_M, TerrainGrid

COLORS={'buildings':'#F3F4F1','terrain':'#ECEEEA','roads':'#D9DFD8','sidewalks':'#F0F1ED','green':'#C7D9C7','borders':'#9EBFA3'}

def material(mesh,layer):
 color=COLORS[layer]
 rgba=[int(color[i:i+2],16) for i in (1,3,5)]+[255]
 mesh.visual=TextureVisuals(material=PBRMaterial(name=layer,baseColorFactor=rgba,metallicFactor=0,roughnessFactor=.95,doubleSided=False))
 mesh.metadata={'layer':layer}
 return mesh

def building_mesh(feature,tile_e,tile_n,detail=0):
 props=feature['properties']; polygon=shape(feature['geometry'])
 if detail:
  simplified=polygon.simplify(.75,preserve_topology=True)
  if polygon.covers(simplified): polygon=simplified
 height=props['height_m']; ground=props['ground_elevation_m']
 mesh=trimesh.creation.extrude_polygon(polygon,height+.8,engine='earcut')
 v=mesh.vertices.copy()
 mesh.vertices=np.column_stack((v[:,0]-tile_e,v[:,2]+ground-BASE_ELEVATION-.8,tile_n-v[:,1]))
 return mesh

def sector_buildings(selection,tile_e,tile_n,detail,cached):
 if not selection: return None
 if cached and cached['buildings']==len(selection):
  path=OUTPUT/cached['lod_url' if detail else 'url']
  if path.exists():
   mesh=trimesh.load(path,force='scene',process=False).geometry.get('buildings')
   if mesh is not None and len(mesh.faces): return mesh
 buildings=[]
 for feature in selection:
  try: buildings.append(building_mesh(feature,tile_e,tile_n,detail))
  except (ValueError,RuntimeError) as error: raise RuntimeError(f'Building export {feature["properties"]["id"]}: {error}') from error
 return trimesh.util.concatenate(buildings)

def export_scene(meshes,path):
 scene=trimesh.Scene()
 triangles=0
 for layer,mesh in meshes.items():
  if mesh is None or not len(mesh.faces): continue
  mesh.vertices=np.asarray(mesh.vertices,dtype='float32').astype('float64')
  mesh.update_faces(mesh.nondegenerate_faces(height=1e-4))
  mesh.remove_unreferenced_vertices()
  if not len(mesh.faces): continue
  # Split corners to preserve flat architectural facades and roof normals.
  if layer=='buildings': mesh.unmerge_vertices()
  material(mesh,layer)
  scene.add_geometry(mesh,node_name=layer,geom_name=layer)
  triangles+=len(mesh.faces)
 data=trimesh.exchange.gltf.export_glb(scene,include_normals=True)
 temp=path.with_suffix('.part.glb'); temp.write_bytes(data); temp.replace(path)
 return {'triangles':triangles,'bytes':len(data),'draw_calls':len(scene.geometry)}

def activate_manifest(manifest):
 active=OUTPUT/'manifest.json'
 if manifest['area']=='minas' or not active.exists() or read_json(active)['area']==manifest['area']:
  if manifest.get('pavement') and not manifest.get('validation',{}).get('pavement_passed'):
   from .pavement_audit import audit
   area=manifest['area']
   report=audit(area,manifest)
   write_json(REPORTS/f'pavement-audit-{area}.json',report)
   if not report['passed']: raise RuntimeError(f'Pavement validation failed. See pavement-audit-{area}.json.')
  write_json(active,manifest)


def generate(area='minas',force=False,activate=True):
 from .street_names import generate as generate_street_names
 street_names=generate_street_names(area,force)
 urban_path=INTERMEDIATE/f'urban-{area}.geojson'
 names=[f['properties']['nombre_hoja'] for f in sheets(area)]
 sources=[PROCESSED/f'buildings-{area}.geojson',urban_path]+[normalized_path(n) for n in names]
 signature=fingerprint(sources,f'geometry-v7-pavement-{area}')
 previous=read_json(OUTPUT/f'manifest-{area}.json',{})

 if not force and previous.get('fingerprint')==signature and (OUTPUT/previous['overview']['url']).exists() and all((OUTPUT/tile['url']).exists() and (OUTPUT/tile['lod_url']).exists() and (OUTPUT/tile['metadata_url']).exists() for tile in previous['tiles']):
  if area=='minas':
   from .transit import export
   export(previous)
  if previous.pop('transit_url', None) or previous.get('street_names')!=street_names:
   previous['street_names']=street_names
   write_json(OUTPUT/f'manifest-{area}.json',previous)
  if activate: activate_manifest(previous)
  logger().info('[OK] Maqueta %s vigente; no se regeneran sectores',area)
  return previous
 extent=transform(TO_METRIC.transform,coverage(area))
 urban=read_json(urban_path)['features']
 centerlines,roadway,corridor=street_surfaces(urban)
 footprint_path,clearance=repair_footprints(area,extent,centerlines,corridor,force)
 building_signature=f'flat-prisms-v1-{clearance["fingerprint"]}'
 cached_buildings={}
 if not force:
  legacy_signature=fingerprint(sources,f'geometry-v6-clearance-{area}')
  for candidate in (previous,read_json(OUTPUT/'manifest.json',{})):
   if candidate.get('area')!=area: continue
   legacy_match=(candidate.get('fingerprint')==legacy_signature
                 and candidate.get('footprint_clearance',{}).get('fingerprint')==clearance['fingerprint'])
   if candidate.get('building_signature')==building_signature or legacy_match:
    cached_buildings={tile['id']:tile for tile in candidate['tiles']}
    break
 features=read_json(footprint_path)['features']
 sidewalks=corridor.difference(roadway)
 bounds=extent.bounds
 min_x=math.floor((bounds[0]-ORIGIN[0])/TILE_SIZE)
 max_x=math.floor((bounds[2]-ORIGIN[0])/TILE_SIZE)
 min_z=math.floor((ORIGIN[1]-bounds[3])/TILE_SIZE)
 max_z=math.floor((ORIGIN[1]-bounds[1])/TILE_SIZE)
 assigned=defaultdict(list)
 for feature in features:
  polygon=shape(feature['geometry'])
  point=polygon.centroid
  if not extent.covers(point): point=polygon.intersection(extent).representative_point()
  assigned[(math.floor((point.x-ORIGIN[0])/TILE_SIZE),math.floor((ORIGIN[1]-point.y)/TILE_SIZE))].append(feature)
 parks=[]
 for feature in urban:
  props=feature['properties']
  if props['layer']=='roads': continue
  geom=shape(feature['geometry'])
  if geom.geom_type in ('Polygon','MultiPolygon'):
   if props.get('leisure') in ('park','garden','recreation_ground','playground','pitch','nature_reserve') or props.get('landuse') or props.get('natural') in ('wood','water'): parks.append(geom)
 park_tree=shapely.STRtree(parks) if parks else None
 footprints=[shape(f['geometry']) for f in features]
 footprint_tree=shapely.STRtree(footprints)
 sampler=ElevationSampler(names)
 initial_target=[0.,10.,0.]
 plaza=next((shape(feature['geometry']) for feature in urban if feature['properties'].get('name')=='Plaza Libertad'),None)
 if plaza is not None:
  center=plaza.centroid
  elevation=float(sampler.sample([[center.x,center.y]])[0])
  initial_target=[center.x-ORIGIN[0],elevation-BASE_ELEVATION if math.isfinite(elevation) else 10.,ORIGIN[1]-center.y]
 revision=signature[:12]
 if force: revision=f'{revision}-{uuid4().hex[:8]}'
 tile_folder=OUTPUT/'models'/area/revision; tile_folder.mkdir(parents=True,exist_ok=True)
 metadata_folder=OUTPUT/'metadata'/area/revision; metadata_folder.mkdir(parents=True,exist_ok=True)
 entries=[]; overview_layers=defaultdict(list); total_tiles=(max_x-min_x+1)*(max_z-min_z+1); processed=0
 try:
  for iz in range(min_z,max_z+1):
   for ix in range(min_x,max_x+1):
    tile_e=ORIGIN[0]+ix*TILE_SIZE; tile_n=ORIGIN[1]-iz*TILE_SIZE
    tile_box=box(tile_e,tile_n-TILE_SIZE,tile_e+TILE_SIZE,tile_n)
    roi=tile_box.intersection(extent)
    if roi.is_empty or roi.area<50: continue
    key=f'{ix}_{iz}'; path=tile_folder/f'{key}.glb'; lod_path=tile_folder/f'{key}.lod.glb'; meta_path=metadata_folder/f'{key}.json'
    prior=read_json(meta_path,{})
    if path.exists() and lod_path.exists() and prior.get('fingerprint')==signature and not force:
     entry=prior['tile']
     lod_scene=trimesh.load(lod_path,force='scene')
     for name,mesh in lod_scene.geometry.items():
      layer=mesh.metadata.get('layer',name)
      if layer not in COLORS: layer=name.split('_')[0]
      if layer in COLORS:
       mesh.apply_translation([ix*TILE_SIZE,0,iz*TILE_SIZE]); overview_layers[layer].append(mesh)
     entries.append(entry); continue
    selection=assigned.get((ix,iz),[])
    obstacle_indices=footprint_tree.query(tile_box.buffer(25),predicate='intersects')
    obstacles=unary_union([footprints[int(i)].buffer(.3) for i in obstacle_indices])
    road_geom=roadway.intersection(roi)
    walk_geom=sidewalks.intersection(roi)
    border_geom=walk_geom.boundary.buffer(.11).intersection(roi).difference(road_geom) if not walk_geom.is_empty else walk_geom
    park_indices=park_tree.query(tile_box,predicate='intersects') if park_tree is not None else []
    park_geom=unary_union([parks[int(i)] for i in park_indices]).intersection(roi).difference(corridor).difference(obstacles)
    details={}
    for detail in (0,1):
     grid=TerrainGrid(sampler,tile_e,tile_n,detail)
     meshes={
      'terrain':grid.terrain(roi),
      'buildings':sector_buildings(selection,tile_e,tile_n,detail,cached_buildings.get(key)),
      'roads':grid.surface(road_geom,PAVEMENT_LIFT_M),
      'sidewalks':grid.surface(walk_geom,PAVEMENT_LIFT_M),
      'green':grid.surface(park_geom,PARK_LIFT_M),
     }
     if detail==0: meshes['borders']=grid.surface(border_geom,CURB_LIFT_M)
     details[detail]=export_scene(meshes,path if detail==0 else lod_path)
     if detail==1:
      for layer,mesh in meshes.items():
       if mesh is not None and len(mesh.faces):
        mesh.apply_translation([ix*TILE_SIZE,0,iz*TILE_SIZE]); overview_layers[layer].append(mesh)
    entry={'id':key,'position':[ix*TILE_SIZE,0,iz*TILE_SIZE],
     'bounds':[ix*TILE_SIZE,iz*TILE_SIZE,(ix+1)*TILE_SIZE,(iz+1)*TILE_SIZE],
     'url':path.relative_to(OUTPUT).as_posix(),'lod_url':lod_path.relative_to(OUTPUT).as_posix(),
     'metadata_url':meta_path.relative_to(OUTPUT).as_posix(),'buildings':len(selection),'lod':0,**details[0]}
    metadata=[]
    for feature in selection:
     props={k:v for k,v in feature['properties'].items() if k!='source_properties'}
     polygon=shape(feature['geometry'])
     props['footprint']=[[round(x-ORIGIN[0],2),round(ORIGIN[1]-y,2)] for x,y in polygon.exterior.coords]
     props['holes']=[[[round(x-ORIGIN[0],2),round(ORIGIN[1]-y,2)] for x,y in ring.coords] for ring in polygon.interiors]
     props['centroid']=[polygon.centroid.x-ORIGIN[0],polygon.centroid.y-ORIGIN[1]]
     metadata.append(props)
    write_json(meta_path,{'fingerprint':signature,'tile':entry,'buildings':metadata})
    entries.append(entry); processed+=1
    logger().info('[OK] Sector %s %s edificios, %s triángulos, %.2f MB (%s/%s cuadrículas)',key,len(selection),details[0]['triangles'],details[0]['bytes']/1e6,processed,total_tiles)
  overview={layer:trimesh.util.concatenate(meshes) for layer,meshes in overview_layers.items() if meshes}
  overview_path=tile_folder/'overview.glb'
  overview_stats=export_scene(overview,overview_path)
 finally: sampler.close()
 height_report=read_json(REPORTS/f'heights-{area}.json',{})
 ortho=orthophoto_preview(area)
 manifest={'version':PIPELINE_VERSION,'fingerprint':signature,'generated_at':now(),'area':area,'coverage_complete':False,
  'crs':CRS,'origin':{'lon':ORIGIN_LONLAT[0],'lat':ORIGIN_LONLAT[1],'east':ORIGIN[0],'north':ORIGIN[1],'base_elevation_m':BASE_ELEVATION},
  'axis_convention':'X=east-originE; Y=elevation-120; Z=originN-north; units=metres',
  'bounds':[bounds[0]-ORIGIN[0],ORIGIN[1]-bounds[3],bounds[2]-ORIGIN[0],ORIGIN[1]-bounds[1]],
  'initial_target':initial_target,'street_names':street_names,'footprint_clearance':clearance,
  'building_signature':building_signature,'pavement':{'method':'shared-terrain-facets','lift_m':PAVEMENT_LIFT_M},
  'sheets':names,'sheet_count':len(names),'coverage_km2':round(extent.area/1e6,3),'building_count':len(features),
  'height_sources':height_report.get('height_sources',{}),'tiles':entries,'tile_size_m':TILE_SIZE,
  'overview':{'url':overview_path.relative_to(OUTPUT).as_posix(),**overview_stats},'orthophotos':ortho,
  'attributions':[{'label':'IDE Uruguay · vuelos 2025 / 2017–2018','url':'https://catalogodatos.gub.uy/dataset/ide-vuelo-fotogrametrico-minas-diciembre-2025'},
   {'label':'Overture Maps · fuentes por edificio','url':'https://docs.overturemaps.org/attribution/'},
   {'label':'Microsoft · Global ML Building Footprints · ODbL','url':'https://github.com/microsoft/GlobalMLBuildingFootprints'},
   {'label':'Google Research · Open Buildings · CC BY 4.0','url':'https://sites.research.google/gr/open-buildings/'},
   {'label':'© OpenStreetMap contributors · ODbL','url':'https://www.openstreetmap.org/copyright'}],
  'limitations':['Alturas aproximadas; MDS 2025 y MDT 2017–2018 tienen fechas diferentes.',
   'En hojas sin MDT urbano el relieve procede de una envolvente inferior del MDS y las alturas se infieren de atributos o valores por defecto.',
   'La ortofoto de comparación se descargó para el sector central; el resto de la maqueta usa datos de elevación y vectores.',
   'Las manzanas se delimitan con calles y aceras modeladas a partir de OpenStreetMap. Las anchuras son aproximadas.']}
 if area=='minas':
  from .transit import export
  export(manifest)
 write_json(OUTPUT/f'manifest-{area}.json',manifest)
 if activate: activate_manifest(manifest)
 logger().info('[OK] Manifiesto %s: %s sectores, %s edificios, %.2f km²',area,len(entries),len(features),extent.area/1e6)
 return manifest

def optimize(area='minas'):
 """Lossless transport compression; merged spatial meshes and two LODs are generated upstream."""
 results=[]
 manifest=read_json(OUTPUT/f'manifest-{area}.json')
 urls=[manifest['overview']['url']]+[tile[key] for tile in manifest['tiles'] for key in ('url','lod_url')]
 for path in sorted(OUTPUT/url for url in urls):
  target=path.with_suffix('.glb.gz')
  if not target.exists() or target.stat().st_mtime<path.stat().st_mtime:
   temp=target.with_suffix('.tmp')
   with path.open('rb') as source,gzip.open(temp,'wb',compresslevel=6) as output:
    import shutil
    shutil.copyfileobj(source,output,1024*1024)
   temp.replace(target)
  results.append({'file':str(path.relative_to(OUTPUT)),'bytes':path.stat().st_size,'gzip_bytes':target.stat().st_size})
 write_json(REPORTS/f'optimization-{area}.json',{'files':results,'strategy':'Merged by material and 500 m sector; simplified LOD1; overview; gzip transport. Meshopt can be applied with scripts/optimize-models.mjs.',
  'original_bytes':sum(r['bytes'] for r in results),'gzip_bytes':sum(r['gzip_bytes'] for r in results)})
 logger().info('[OK] %s GLB optimizados para transporte',len(results))
