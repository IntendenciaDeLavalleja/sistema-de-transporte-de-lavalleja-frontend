import os
from pathlib import Path
from pyproj import Transformer

ROOT = Path(os.environ.get('MINAS_ROOT', Path(__file__).resolve().parents[2]))
RAW = ROOT / 'data/raw'
CACHE = ROOT / 'data/cache'
INTERMEDIATE = ROOT / 'data/intermediate'
PROCESSED = ROOT / 'data/processed'
OUTPUT = ROOT / 'outputs'
REPORTS = ROOT / 'reports'
CRS = 'EPSG:5382'
ORIGIN_LONLAT = (-55.2377, -34.3758)
TO_METRIC = Transformer.from_crs('EPSG:4326', CRS, always_xy=True)
TO_WGS84 = Transformer.from_crs(CRS, 'EPSG:4326', always_xy=True)
ORIGIN = TO_METRIC.transform(*ORIGIN_LONLAT)
BASE_ELEVATION = 120.0
TILE_SIZE = 500
PIPELINE_VERSION = '1.0.0'
CATALOGS = {
 'ide_2025': 'https://catalogodatos.gub.uy/dataset/96fc1e7a-d557-4713-b112-600496269f33/resource/7b0e1853-f327-4550-ad19-67c93c0b35d2/download/ortofotos_mds_minas.geojson',
 'mdt_2018': 'https://catalogodatos.gub.uy/dataset/e5e7ef3d-569d-4a86-98bb-4b2b7a037d35/resource/c3267e79-10b7-4c69-80be-060aa851dd10/download/mdt_urbana_grilla.geojson',
 'tls': 'https://catalogodatos.gub.uy/dataset/96fc1e7a-d557-4713-b112-600496269f33/resource/55df73b0-3411-4c28-8436-d229e756392e/download/lidar_modelo3d_minas.geojson',
}

def ensure_dirs():
 for path in (RAW, CACHE, INTERMEDIATE, PROCESSED, OUTPUT/'models', OUTPUT/'metadata', OUTPUT/'tiles', REPORTS):
  path.mkdir(parents=True, exist_ok=True)

def local_xyz(east, north, elevation):
 return (east-ORIGIN[0], elevation-BASE_ELEVATION, ORIGIN[1]-north)
