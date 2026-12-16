import numpy as np
import pytest
from app.raster import robust_height, fallback_height, fill_nearest, NODATA

def test_rooftop_percentile_rejects_tree_and_nodata():
 result=robust_height([6,6.1,6.2,6.3,6.1,6.2,6.1,6.2,35,np.nan])
 assert result is not None
 height,confidence,stats=result
 assert 6.1<=height<=6.3
 assert confidence>.6
 assert stats['retained']==8

def test_tall_real_roof_is_not_capped():
 assert robust_height(np.repeat(95.,50))[0]==pytest.approx(95)

def test_invalid_heights_fall_back_to_attributed_values():
 assert robust_height([0,.3,.4,.1,.5]) is None
 assert fallback_height({'source_levels':'3'})[:2]==(9.899999999999999,'building_levels')
 assert fallback_height({'source_height':'17 m'})[:2]==(17,'source_height')

def test_nodata_fill_retains_known_elevations():
 array=np.array([[10,NODATA],[12,14]],dtype='float32')
 filled=fill_nearest(array)
 assert filled[0,0]==10 and filled[1,1]==14
 assert np.isfinite(filled).all() and (filled!=NODATA).all()
