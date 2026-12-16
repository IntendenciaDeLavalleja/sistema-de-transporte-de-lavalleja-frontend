"""Export just the two elevation grids needed by the transport API."""
import math
import numpy as np

import shapely
from .config import ORIGIN, OUTPUT, INTERMEDIATE, TO_WGS84
from .download import sheets
from .raster import ElevationSampler
from .state import read_json, write_json
from .surfaces import GRID_STEPS, PAVEMENT_LIFT_M, model_heights


def split_at_terrain_edges(start, end):
    """Split local segments at the tile meshes' edges and diagonals."""
    fractions = {1.0}
    for a, b in zip((*start, sum(start)), (*end, sum(end))):
        low, high = sorted((a, b))
        for step in GRID_STEPS:
            for index in range(math.floor(low / step) + 1, math.ceil(high / step)):
                fractions.add((index * step - a) / (b - a))
    for fraction in sorted(fractions):
        yield tuple(a + (b - a) * fraction for a, b in zip(start, end))


def export(manifest):
    folder = OUTPUT / 'terrain'
    folder.mkdir(parents=True, exist_ok=True)
    ways = []
    for feature in read_json(INTERMEDIATE / 'urban-minas.geojson')['features']:
        if feature['properties'].get('layer') != 'roads' or feature['geometry']['type'] != 'LineString':
            continue
        line = shapely.geometry.shape(feature['geometry']).simplify(3)
        lon,lat = TO_WGS84.transform(*line.xy)
        ways.append(np.round(np.column_stack((lon,lat)),5).tolist())
    write_json(folder / 'streets.json', ways)
    target = folder / 'minas.npz'
    if target.exists():
        with np.load(target) as data:
            if str(data['fingerprint']) == manifest['fingerprint']:
                return
    sampler = ElevationSampler([f['properties']['nombre_hoja'] for f in sheets('minas')])
    try:
        x0,z0,x1,z1 = manifest['bounds']
        payload = dict(fingerprint=manifest['fingerprint'], origin=ORIGIN, lift=PAVEMENT_LIFT_M)
        for step in GRID_STEPS:
            left, top = math.floor(x0/step)-1, math.floor(z0/step)-1
            x,z = np.meshgrid(np.arange(left,math.ceil(x1/step)+2),np.arange(top,math.ceil(z1/step)+2))
            metric = np.column_stack((ORIGIN[0]+x.ravel()*step, ORIGIN[1]-z.ravel()*step))
            payload[f'offset{step}'] = [left,top]
            payload[f'grid{step}'] = model_heights(sampler,metric).reshape(x.shape).astype('float32')
        temp = target.with_suffix('.tmp.npz')
        np.savez_compressed(temp, **payload)
        temp.replace(target)
    finally:
        sampler.close()


if __name__ == '__main__':
    export(read_json(OUTPUT/'manifest-minas.json'))
