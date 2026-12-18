"""Pure unit tests for deterministic synthetic GIS coordinate generation.

These tests do not connect to PostgreSQL or modify any database.
"""
import pytest

from scripts.seed_database import (
    AREAS,
    POLE_BOUNDARY_BUFFER_DEGREES,
    POLE_CLUSTER_RADIUS_DEGREES,
    SCALES,
    SUBSTATION_AREA_ASSIGNMENTS,
    generate_area_grid_coordinate,
    generate_pole_cluster_coordinate,
    validate_coordinate_in_area,
)


AREA_BY_ID = {area["area_id"]: area for area in AREAS}


def test_substation_assignments_use_four_distinct_localities_and_valid_divisions():
    assert SUBSTATION_AREA_ASSIGNMENTS == [
        ("VISAKHAPATNAM-CENTRAL", "AREA-VSP-SIRIPURAM"),
        ("VISAKHAPATNAM-NORTH", "AREA-VSP-MADHURAWADA"),
        ("VISAKHAPATNAM-SOUTH", "AREA-VSP-GAJUWAKA"),
        ("VISAKHAPATNAM-SOUTH", "AREA-VSP-KURMANNAPALEM"),
    ]
    area_ids = [area_id for _, area_id in SUBSTATION_AREA_ASSIGNMENTS]
    assert len(area_ids) == len(set(area_ids))

    for division_id, area_id in SUBSTATION_AREA_ASSIGNMENTS:
        assert AREA_BY_ID[area_id]["division_id"] == division_id


@pytest.mark.parametrize("scale_name", ["test", "demo"])
def test_transformer_grid_points_stay_inside_assigned_localities(scale_name):
    scale = SCALES[scale_name]
    transformers_per_area = scale.feeders_per_sub * scale.transformers_per_feeder

    for _, area_id in SUBSTATION_AREA_ASSIGNMENTS[: scale.num_substations]:
        area = AREA_BY_ID[area_id]
        points = [
            generate_area_grid_coordinate(area, index, transformers_per_area)
            for index in range(transformers_per_area)
        ]

        assert len(points) == transformers_per_area
        assert len(points) == len(set(points))
        for latitude, longitude in points:
            validate_coordinate_in_area(latitude, longitude, area, "unit-test transformer")
            assert latitude >= area["min_lat"] + POLE_BOUNDARY_BUFFER_DEGREES
            assert latitude <= area["max_lat"] - POLE_BOUNDARY_BUFFER_DEGREES
            assert longitude >= area["min_lon"] + POLE_BOUNDARY_BUFFER_DEGREES
            assert longitude <= area["max_lon"] - POLE_BOUNDARY_BUFFER_DEGREES


@pytest.mark.parametrize("pole_count", [10, 15])
def test_pole_clusters_are_unique_and_remain_inside_area(pole_count):
    for _, area_id in SUBSTATION_AREA_ASSIGNMENTS:
        area = AREA_BY_ID[area_id]
        transformer_latitude, transformer_longitude = generate_area_grid_coordinate(
            area, 0, 40
        )
        poles = [
            generate_pole_cluster_coordinate(
                transformer_latitude, transformer_longitude, index, pole_count
            )
            for index in range(pole_count)
        ]

        assert len(poles) == len(set(poles))
        for latitude, longitude in poles:
            validate_coordinate_in_area(latitude, longitude, area, "unit-test pole")
            assert round(abs(latitude - transformer_latitude), 6) <= POLE_CLUSTER_RADIUS_DEGREES
            assert round(abs(longitude - transformer_longitude), 6) <= POLE_CLUSTER_RADIUS_DEGREES


def test_coordinate_validator_rejects_point_outside_locality():
    area = AREA_BY_ID["AREA-VSP-SIRIPURAM"]
    with pytest.raises(ValueError, match="falls outside area"):
        validate_coordinate_in_area(17.750000, 83.318000, area, "bad synthetic asset")


@pytest.mark.parametrize(
    "index,count",
    [(-1, 5), (5, 5), (0, 0)],
)
def test_grid_generator_rejects_invalid_indices_and_counts(index, count):
    area = AREA_BY_ID["AREA-VSP-SIRIPURAM"]
    with pytest.raises(ValueError):
        generate_area_grid_coordinate(area, index, count)


@pytest.mark.parametrize(
    "index,count",
    [(-1, 5), (5, 5), (0, 0)],
)
def test_pole_generator_rejects_invalid_indices_and_counts(index, count):
    with pytest.raises(ValueError):
        generate_pole_cluster_coordinate(17.723, 83.318, index, count)
