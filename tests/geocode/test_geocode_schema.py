"""Offline tests for the geocode (Nominatim) schema."""

from hut_services.geocode.schema import GeocodeHutSchema


def _place(**kwargs: object) -> GeocodeHutSchema:
    data: dict = {"place_id": 1, "name": "Cabane de Valsorey", "lat": 45.9304, "lon": 7.27176}
    data.update(kwargs)
    return GeocodeHutSchema(**data)  # type: ignore[arg-type]


def test_extratags_elevation_is_parsed() -> None:
    """Nominatim passes OSM `ele` tags through verbatim: `1,214` is 1214 m.

    Used to be dropped by a bare `float()` (elevation unknown).
    """
    assert _place(extratags={"ele": "1,214"}).get_location().ele == 1214.0
    assert _place(extratags={"ele": "1613"}).get_location().ele == 1613.0


def test_unparsable_elevation_is_unknown() -> None:
    assert _place(extratags={"ele": "n/a"}).get_location().ele is None


def test_without_extratags() -> None:
    assert _place().get_location().ele is None
    assert _place(extratags=None).get_location().ele is None
