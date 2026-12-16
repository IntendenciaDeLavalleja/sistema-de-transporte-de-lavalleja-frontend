import logging

import pytest
from shapely.affinity import rotate
from shapely.geometry import LineString, box, mapping, shape

from app import footprints
from app.state import read_json, write_json


def _road(centerline):
    return {'geometry': mapping(centerline),
            'properties': {'layer': 'roads', 'highway': 'residential', 'width': '10 m'}}


def _repair(tmp_path, monkeypatch, original_buildings, centerline):
    for folder in ('PROCESSED', 'INTERMEDIATE', 'REPORTS'):
        monkeypatch.setattr(footprints, folder, tmp_path / folder.lower())
    monkeypatch.setattr(footprints, 'logger', lambda: logging.getLogger(__name__))
    features = [{'geometry': mapping(polygon), 'properties': {'id': building_id}}
                for building_id, polygon in original_buildings.items()]
    write_json(footprints.PROCESSED / 'buildings-pilot.geojson', {'features': features})
    centerlines, roadway, corridor = footprints.street_surfaces([_road(centerline)])
    corrected_path, report = footprints.repair_footprints(
        'pilot', box(-35, -35, 35, 35), centerlines, corridor)
    corrected = {feature['properties']['id']: shape(feature['geometry'])
                 for feature in read_json(corrected_path)['features']}
    return corrected, roadway, corridor, report


def test_street_and_sidewalk_stay_clear_across_both_blocks(tmp_path, monkeypatch):
    buildings = {
        'across_both_blocks': box(-4, -11, 4, 16),
        'sidewalk_only': box(-15, 5.5, -10, 13),
        'fully_in_road': box(8, -3, 13, 3),
        'south_block': box(12, -22, 19, -12),
    }
    corrected, road, corridor, report = _repair(
        tmp_path, monkeypatch, buildings, LineString([(-50, 0), (50, 0)]))

    assert not buildings['sidewalk_only'].intersects(road)
    assert buildings['sidewalk_only'].intersection(corridor).area > 0
    assert set(corrected) == {'across_both_blocks', 'sidewalk_only', 'south_block'}
    assert corrected['across_both_blocks'].bounds == pytest.approx((-4, 7, 4, 16))
    assert corrected['sidewalk_only'].bounds == pytest.approx((-15, 7, -10, 13))
    assert corrected['south_block'].equals(buildings['south_block'])
    assert all(polygon.is_valid and polygon.disjoint(corridor) for polygon in corrected.values())
    assert report['conflicts_before'] == 3
    assert report['after_overlap_m2'] == 0


def test_rectangular_house_aligns_to_diagonal_street(tmp_path, monkeypatch):
    centerline = rotate(LineString([(-100, 0), (100, 0)]), 30, origin=(0, 0))
    aligned = rotate(box(-4, 10, 4, 16), 30, origin=(0, 0))
    crooked = rotate(aligned, 12, origin='centroid')
    corrected, _, _, report = _repair(tmp_path, monkeypatch, {'house': crooked}, centerline)

    assert corrected['house'].hausdorff_distance(aligned) < 1e-6
    assert corrected['house'].area == pytest.approx(crooked.area)
    assert report['aligned'] == 1


def test_alignment_does_not_push_a_house_into_its_neighbor(tmp_path, monkeypatch):
    house = rotate(box(-5, 10, 5, 16), 14, origin='centroid')
    neighbor = box(4.7, 15.3, 10, 20)
    assert house.disjoint(neighbor)
    corrected, _, _, report = _repair(
        tmp_path, monkeypatch, {'house': house, 'neighbor': neighbor},
        LineString([(-50, 0), (50, 0)]))

    assert corrected['house'].equals(house)
    assert corrected['house'].disjoint(corrected['neighbor'])
    assert report['rotations_rejected_for_neighbors'] == 1
