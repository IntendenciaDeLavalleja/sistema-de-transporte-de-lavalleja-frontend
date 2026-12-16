"""Source coverage and spatial QA independent of GLB generation."""
from collections import Counter
from shapely.geometry import shape
from shapely.ops import transform
import numpy as np
from .config import INTERMEDIATE, REPORTS, TO_METRIC, ORIGIN
from .download import coverage
from .state import read_json, write_json

def audit(area='minas'):
 extent=transform(TO_METRIC.transform,coverage(area))
 features=read_json(INTERMEDIATE/f'buildings-{area}.geojson')['features']
 outside=[]; providers=Counter()
 for feature in features:
  polygon=shape(feature['geometry'])
  if not extent.covers(polygon.centroid): outside.append(feature['properties']['id'])
  for source in feature['properties'].get('source_properties',{}).get('sources',[]): providers[source.get('dataset','unknown')]+=1
 result={'area':area,'buildings':len(features),'centroids_outside_grid':outside,'provider_counts':dict(providers)}
 write_json(REPORTS/f'spatial-audit-{area}.json',result)
 print(result)

if __name__=='__main__': audit()
