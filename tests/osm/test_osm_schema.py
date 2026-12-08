"""Offline tests for the OSM hut schema: `ele` is free text in OSM."""

import logging

import pytest

from hut_services.core.schema.geo import parse_elevation
from hut_services.osm.schema import OsmHutSchema, OSMTagsOptional


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        # plain meters, ints/floats
        ("1613", 1613.0),
        ("1613.5", 1613.5),
        ("1613.", 1613.0),
        (" 1613 ", 1613.0),
        ("+1613", 1613.0),
        (1613, 1613.0),
        (1613.7, 1613.7),
        # group separators
        ("1,214", 1214.0),  # found on a Swiss alpine hut (2026-12); aborted the whole import
        ("1 613", 1613.0),
        ("1\u00a0613", 1613.0),
        ("1'613", 1613.0),
        ("1.214.000", 1214.0),
        # decimal commas
        ("1613,5", 1613.5),
        ("0,5", 0.5),
        ("1.613,5", 1613.5),
        ("1,613.5", 1613.5),
        # units
        ("1613 m", 1613.0),
        ("1613m", 1613.0),
        ("1613 m ü. M.", 1613.0),
        # a lone dot stays a decimal mark (unchanged behaviour)
        ("1.613", 1.613),
        # negative parses; the field decides about the range
        ("-5", -5.0),
        # unparsable
        (None, None),
        (True, None),
        ("", None),
        (" ", None),
        ("m", None),
        ("abc", None),
        ("n/a", None),
        ("ca. 1613", None),
        ("~1613", None),
        ("1600-1650", None),
        ("1,214,5", None),  # ambiguous: several commas
        (float("nan"), None),
        (float("inf"), None),
        ([], None),
    ],
)
def test_parse_elevation(value: object, expected: float | None) -> None:
    assert parse_elevation(value) == expected


def _hut(ele: object) -> OsmHutSchema:
    return OsmHutSchema.model_validate(
        {"id": 1, "lat": 46.5, "lon": 7.9, "tags": {"tourism": "alpine_hut", "name": "X", "ele": ele}},
        from_attributes=True,
    )


@pytest.mark.parametrize(
    ("ele", "expected"), [("1,214", 1214.0), ("1613,5", 1613.5), ("1613", 1613.0), (2000, 2000.0), (None, None)]
)
def test_osm_ele_is_parsed(ele: object, expected: float | None) -> None:
    """`ele` spellings beyond plain numbers are parsed instead of invalidating the hut."""
    assert _hut(ele).tags.ele == expected
    assert _hut(ele).get_location().ele == expected


@pytest.mark.parametrize("ele", ["n/a", "", "1600-1650", "12345", "-5"])
def test_unusable_ele_means_unknown_elevation(ele: str) -> None:
    """Junk and out-of-range elevations become `None` — one odd tag used to abort a whole import."""
    assert _hut(ele).tags.ele is None


def test_out_of_range_ele_warns(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING, logger="hut_services.osm.schema"):
        assert _hut("12345").tags.ele is None
    assert "out of range" in caplog.text
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="hut_services.osm.schema"):
        _hut("n/a")
    assert "out of range" not in caplog.text


def test_optional_tags_share_the_ele_field() -> None:
    """`OSMTagsOptional` (Nominatim extratags) inherits the parsed field."""
    assert OSMTagsOptional().ele is None
    assert OSMTagsOptional(ele="1,214").ele == 1214.0
