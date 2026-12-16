import pytest
from app.config import TO_METRIC, TO_WGS84, ORIGIN, BASE_ELEVATION, local_xyz

def test_round_trip_and_local_axes():
 east,north=TO_METRIC.transform(-55.2377,-34.3758)
 assert TO_WGS84.transform(east,north)==pytest.approx((-55.2377,-34.3758),abs=1e-7)
 assert local_xyz(*ORIGIN,BASE_ELEVATION)==pytest.approx((0,0,0))
 assert local_xyz(east+10,north+20,BASE_ELEVATION+3)==pytest.approx((10,3,-20))
