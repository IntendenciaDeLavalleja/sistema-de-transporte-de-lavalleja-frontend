"""Commands run identically inside Docker and a compatible local Python environment."""
import argparse
import importlib.metadata
import json
import os
import platform
import shutil
import sys
import time
import psutil
import requests
from .config import ROOT, RAW, OUTPUT, REPORTS, ensure_dirs
from .state import write_json, read_json, logger, Progress, now

def doctor():
 import rasterio, shapely, trimesh, pyproj
 internet={}
 for url in ('https://catalogodatos.gub.uy','https://stac.overturemaps.org/catalog.json'):
  try:
   response=requests.get(url,timeout=25); response.raise_for_status(); internet[url]=response.status_code
  except requests.RequestException as error: internet[url]=str(error)
 report={'checked_at':now(),'python':sys.version,'platform':platform.platform(),'cpu_count':os.cpu_count(),
  'ram_available_bytes':psutil.virtual_memory().available,'disk_free_bytes':shutil.disk_usage(ROOT).free,
  'gdal':rasterio.__gdal_version__,'rasterio':rasterio.__version__,'shapely':shapely.__version__,'trimesh':trimesh.__version__,
  'proj':pyproj.proj_version_str,'internet':internet,'cpu_pipeline':True,'paths':{key:str(value) for key,value in {'root':ROOT,'raw':RAW,'outputs':OUTPUT,'reports':REPORTS}.items()},
  'dependencies':{d.metadata['Name']:d.version for d in importlib.metadata.distributions()}}
 write_json(REPORTS/'doctor.json',report)
 logger().info('[OK] GIS disponible, GDAL %s, Internet %s',report['gdal'],internet)
 if any(not isinstance(status,int) for status in internet.values()): raise RuntimeError('Container Internet check failed')
 return report

def main():
 parser=argparse.ArgumentParser(description='MINAS 3D — procesamiento real y reanudable')
 parser.add_argument('command',choices=['doctor','budget','download','normalize','buildings','heights','generate','optimize','validate','build-all'])
 parser.add_argument('--area',choices=['minas','pilot'],default='minas')
 parser.add_argument('--resume',action='store_true',help='Reuse valid tasks (also the default).')
 parser.add_argument('--force',action='store_true',help='Regenerate derived outputs; keep original downloads.')
 parser.add_argument('--workers',type=int,default=int(os.environ.get('DOWNLOAD_WORKERS','2')))
 parser.add_argument('--ortho-mode',choices=['pilot','full','none'],default='pilot',help='Default: one full-resolution central orthophoto; all MDS and available MDT sheets.')
 parser.add_argument('--elevation-mode',choices=['windowed','native'],default='windowed',help='Use real native TIFF overviews at 1 m, or download full native MDS files. Existing native files are reused in either mode.')
 args=parser.parse_args(); ensure_dirs()
 if args.workers<1 or args.workers>6: parser.error('--workers must be between 1 and 6')
 from . import download as dl, vectors, raster
 if args.command=='doctor': doctor(); return
 if args.command=='budget': dl.budget(args.area,args.ortho_mode,args.workers,args.elevation_mode); return
 if args.command=='download': dl.download(args.area,args.ortho_mode,args.workers,elevation_mode=args.elevation_mode); return
 if args.command=='normalize': raster.normalize(args.area,args.force); return
 if args.command=='buildings': vectors.buildings(args.area,args.force); vectors.urban_layers(args.area); return
 if args.command=='heights': raster.heights(args.area,args.force); return
 from . import geometry, validation
 if args.command=='generate': geometry.generate(args.area,args.force); return
 if args.command=='optimize': geometry.optimize(args.area); return
 if args.command=='validate': validation.validate(args.area); return
 progress=Progress(args.area,9)
 try:
  doctor(); progress.update('Entorno GIS verificado',1)
  dl.budget(args.area,args.ortho_mode,args.workers,args.elevation_mode); progress.update('Presupuesto de datos comprobado',2)
  dl.download(args.area,args.ortho_mode,args.workers,progress,args.elevation_mode); progress.update('Datos oficiales descargados',3)
  raster.normalize(args.area,args.force); progress.update('Rásteres alineados',4)
  vectors.buildings(args.area,args.force); vectors.urban_layers(args.area); progress.update('Contornos y calles reales disponibles',5)
  raster.heights(args.area,args.force); progress.update('Alturas calculadas',6)
  raster.orthophoto_preview(args.area); geometry.generate(args.area,args.force,activate=False); progress.update('Sectores GLB exportados',7)
  geometry.optimize(args.area); progress.update('Modelos optimizados',8)
  validation.validate(args.area); progress.update('Cobertura solicitada validada',9,status='complete',pilot_only=args.area=='pilot')
 except Exception as error:
  progress.update(str(error),status='failed',resumable=True)
  logger().exception('Pipeline interrumpido; resultados persistentes conservados')
  raise

if __name__=='__main__': main()
