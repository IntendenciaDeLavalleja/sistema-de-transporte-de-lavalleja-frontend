"""Compare the HTTP-extracted central overview against its complete native TIFF."""
import math
import numpy as np
import rasterio
from .config import RAW, REPORTS
from .download import catalogs
from .elevation import resample_elevation, NODATA
from .state import now, read_json, write_json
from .stream import materialize, EXTRACTION_VERSION


def verify(sheet='G26D4O9'):
    feature = next(f for f in catalogs()['ide_2025'] if f['properties']['nombre_hoja'] == sheet)
    native_path = RAW / 'mds' / f'{sheet}.tif'
    if not native_path.exists():
        raise FileNotFoundError('This comparison requires the complete native central MDS')
    remote_path = materialize(feature)
    with rasterio.open(native_path) as native, rasterio.open(remote_path) as remote:
        factor = 1 / min(native.res)
        level = max(i for i, value in enumerate(native.overviews(1)) if value <= factor)
        with rasterio.open(native_path, overview_level=level) as overview:
            raw = overview.read(1)
            transform = native.transform * native.transform.scale(native.width / overview.width, native.height / overview.height)
        width, height = math.ceil(native.width / factor), math.ceil(native.height / factor)
        target_transform = native.transform * native.transform.scale(native.width / width, native.height / height)
        expected = resample_elevation(raw, transform, native.crs, native.nodata, target_transform, height, width)
        actual = remote.read(1)
        equal = bool(np.array_equal(actual, expected))
        valid = (expected != NODATA) & (actual != NODATA)
        report = {
            'checked_at': now(), 'sheet': sheet, 'extraction_version': EXTRACTION_VERSION,
            'matching_samples': equal,
            'matching_nodata_mask': bool(np.array_equal(actual == NODATA, expected == NODATA)),
            'maximum_difference_m': float(np.max(np.abs(actual[valid] - expected[valid]))),
            'crs': str(remote.crs), 'matching_georeference': remote.crs == native.crs and remote.transform == target_transform,
            'shape': list(actual.shape), 'valid_samples': int(valid.sum()),
            'nodata_samples': int(np.count_nonzero(expected == NODATA)),
            'native_nodata': native.nodata,
            'method': 'Same native overview and explicit original NoData, bilinear resampling to 1 m; exact sample and mask comparison',
            'http_extraction': read_json(remote_path.with_suffix('.json')),
        }
    report['passed'] = equal and report['matching_nodata_mask'] and report['matching_georeference']
    write_json(REPORTS / 'http-overview-validation.json', report)
    if not report['passed']:
        raise ValueError('HTTP overview differs from native source')
    return report


if __name__ == '__main__':
    import json
    print(json.dumps(verify(), ensure_ascii=False, indent=2))
