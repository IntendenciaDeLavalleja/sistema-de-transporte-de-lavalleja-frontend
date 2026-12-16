from shapely.geometry import LineString, box, mapping
from app.street_names import anchors


def test_names_follow_joined_clipped_centerlines_without_unnamed_infill():
    def road(coords, **tags):
        return {'geometry': mapping(LineString(coords)),
                'properties': {'layer': 'roads', 'highway': 'residential', **tags}}
    features = [road([(0, 10), (100, 10)], name='José Batlle y Ordóñez'),
                road([(100, 10), (200, 10)], name='José Batlle y Ordóñez'),
                road([(50, 20), (150, 20)]),
                road([(50, 30), (150, 30)], name='Obra futura', highway='construction'),
                road([(500, 10), (600, 10)], name='Fuera de cobertura')]
    result = anchors(features, box(50, 0, 150, 50))
    assert len(result) == 1
    assert result[0]['name'] == 'José Batlle y Ordóñez'
    assert result[0]['metric_points'][0] == [100, 10]
    assert all(50 <= x <= 150 and y == 10 for x, y in result[0]['metric_points'])
