"""Offline regression tests for the refuges.info schema against live API shapes.

Canned data is trimmed from a live ``detail=complet`` response (2026-12-08). The API
only sends the ``info_comp`` entries a hut has values for: that day 839 of 1960 huts
(42 %) sent a reduced ``info_comp``, which the former all-required model rejected —
and one rejected hut invalidated the whole collection.
"""

import copy

import pytest

from hut_services.core.schema import HutSchema, HutTypeEnum
from hut_services.refuges_info.schema import (
    RefugesInfoFeature,
    RefugesInfoFeatureCollection,
    RefugesInfoHutSource,
)
from hut_services.refuges_info.service import RefugesInfoService

INFO_COMP_SHAPES: dict[str, dict] = {
    # all nine entries (1121 huts)
    "full": {
        "bois": {"nom": "Forêt à moins de 100m", "valeur": "Oui"},
        "cheminee": {"nom": "Cheminée", "valeur": "Oui"},
        "couvertures": {"nom": "Couvertures", "valeur": "Non"},
        "eau": {"nom": "Eau à moins de 100m", "valeur": "Oui"},
        "latrines": {"nom": "Latrines", "valeur": "Non"},
        "manque_un_mur": {"nom": "Manque un mur", "valeur": "Non"},
        "places": {"nom": "Places prévues pour dormir", "nb": 4, "valeur": 4},
        "places_matelas": {"nom": "Places sur Matelas", "nb": 0, "valeur": 0},
        "poele": {"nom": "Poêle", "valeur": "Non"},
    },
    # reduced shapes sent since at least 2026-12
    "eau_places": {
        "eau": {"nom": "Eau gratuite en libre accès", "valeur": "Non"},
        "places": {"nom": "Capacité d'accueil", "nb": 19, "valeur": 19},
    },
    "bois_eau": {
        "bois": {"nom": "Forêt à proximité", "valeur": "Inconnu"},
        "eau": {"nom": "Eau à proximité", "valeur": "Inconnu"},
    },
    "eau_latrines_places": {
        "eau": {"nom": "Eau gratuite en libre accès", "valeur": "Oui"},
        "latrines": {"nom": "Latrines", "valeur": "Oui"},
        "places": {"nom": "Capacité d'accueil", "nb": 60, "valeur": 60},
    },
}

#: Canned feature "Cabane de Comboursière" (refuges.info id 1266), trimmed.
FEATURE: dict = {
    "type": "Feature",
    "id": 1266,
    "geometry": {"type": "Point", "coordinates": [5.91608, 45.0005]},
    "properties": {
        "nom": "Cabane de Comboursière",
        "type": {"id": 7, "valeur": "cabane non gardée", "icone": "cabane_feu_eau"},
        "id": 1266,
        "coord": {
            "alt": 1738,
            "long": 5.91608,
            "lat": 45.0005,
            "precision": {"nom": "Coordonnées pointées", "type": 7},
        },
        "sym": "Fishing Hot Spot Facility",
        "etat": {"nom": "Etat", "valeur": "", "id": "ouverture"},
        "places": {"nom": "Places prévues pour dormir", "valeur": 4},
        "lien": "https://www.refuges.info/point/1266/cabane-non-gardee/cabane-de-Comboursiere/",
        "date": {"creation": "2006-05-28 00:00:00+02", "derniere_modif": "2025-09-24 09:42:33.660354+02"},
        "proprio": {"nom": "Auprès de qui se renseigner", "valeur": "Cabane privée, laissée ouverte"},
        "acces": {"nom": "Accès", "valeur": "Suivre le sentier du fond de vallée"},
        "remarque": {"nom": "Remarque", "valeur": "Petite cabane"},
        "article": {"demonstratif": "ce", "defini": "le", "partitif": "d'un"},
    },
}


def _feature(info_comp: dict | None, hut_id: int = 1266) -> dict:
    """Canned feature with the given ``info_comp`` (``None`` -> key absent)."""
    feature = copy.deepcopy(FEATURE)
    feature["id"] = hut_id
    feature["properties"]["id"] = hut_id
    if info_comp is not None:
        feature["properties"]["info_comp"] = info_comp
    return feature


def _convert(feature: RefugesInfoFeature) -> HutSchema:
    """The production flow of `RefugesInfoService.get_huts_from_source()` + `convert()`."""
    source = RefugesInfoHutSource(
        name=feature.get_name(),
        source_data=feature,
        source_id=feature.get_id(),
        location=feature.get_location(),
        source_properties=feature.get_properties(),
    )
    return RefugesInfoService().convert(source, include_photos=False)


@pytest.mark.parametrize(("shape", "info_comp"), list(INFO_COMP_SHAPES.items()))
def test_info_comp_shapes_validate(shape: str, info_comp: dict) -> None:
    """Every `info_comp` shape seen in a full live response validates."""
    hut = RefugesInfoFeature.model_validate(_feature(info_comp))
    assert hut.properties.info_comp is not None
    assert hut.properties.info_comp.eau is not None
    # entries the hut has no value for are simply absent
    assert (hut.properties.info_comp.manque_un_mur is None) == ("manque_un_mur" not in info_comp)


def test_info_comp_absent_validates() -> None:
    """`info_comp` as a whole is optional (was already)."""
    hut = RefugesInfoFeature.model_validate(_feature(None))
    assert hut.properties.info_comp is None


def test_collection_with_mixed_shapes() -> None:
    """A single drifted hut used to invalidate the whole collection."""
    fc = RefugesInfoFeatureCollection(
        type="FeatureCollection",
        generator="canned",
        copyright="canned",
        timestamp="2026-12-08",
        size=len(INFO_COMP_SHAPES),
        features=[_feature(info_comp, hut_id=100 + i) for i, info_comp in enumerate(INFO_COMP_SHAPES.values())],
    )
    assert len(fc.features) == len(INFO_COMP_SHAPES)


def test_reduced_info_comp_converts() -> None:
    """The `hut_type` computation reads `manque_un_mur`; a missing entry behaves like a missing block."""
    without_entry = _convert(RefugesInfoFeature.model_validate(_feature(INFO_COMP_SHAPES["eau_places"])))
    without_block = _convert(RefugesInfoFeature.model_validate(_feature(None)))
    assert isinstance(without_entry, HutSchema)
    assert without_entry.hut_type == without_block.hut_type


@pytest.mark.parametrize("info_comp", list(INFO_COMP_SHAPES.values()))
def test_all_shapes_convert(info_comp: dict) -> None:
    """Every shape goes through the production conversion."""
    assert isinstance(_convert(RefugesInfoFeature.model_validate(_feature(info_comp))), HutSchema)


VALSOREY_OWNER = (  # real owner text of Cabane de Valsorey (1511), trimmed
    "Club Alpin Suisse, section La-Chaux-de-Fonds dont on peut consulter le [Site ]"
    "(http://www.cas-chauxdefonds.ch/index.php?option=com_content) pour les coordonnées.\n"
    "Site officiel: http://valsorey.ch/page/rwi-pgs-page-lg-friso-num-friso_indx.html"
)


@pytest.mark.parametrize(
    ("proprio", "remarque", "expected"),
    [
        # the club link is not the hut's site, the labelled line is
        (VALSOREY_OWNER, None, "http://valsorey.ch/page/rwi-pgs-page-lg-friso-num-friso_indx.html"),
        ("Site officiel: <https://www.fluhsee.ch/>", None, "https://www.fluhsee.ch/"),  # autolink, the most common form
        ("**Site officiel**: https://www.x.ch/a", None, "https://www.x.ch/a"),
        ("Site officiel: [Cabane](https://example.org/cabane)", None, "https://example.org/cabane"),
        ("voir leur [site internet](https://www.sac-bluemlisalp.ch/de/H)", None, "https://www.sac-bluemlisalp.ch/de/H"),
        ("SITE OFFICIEL https://example.org/x.", None, "https://example.org/x"),  # no colon, trailing dot
        (None, "Site officiel: http://refugeplanlombardie.com", "http://refugeplanlombardie.com"),
        # links without the label are not the hut's site
        ("Renseignements: http://www.club-foo.fr/", None, ""),
        ("Site officiel du CAS: https://www.club.ch/cabane", None, ""),
        ("Le site du parc a changé : http://www.vanoise-parcnationale.fr", None, ""),
        ("Site officiel :", None, ""),
        (None, None, ""),
    ],
)
def test_official_site_from_text(proprio: str | None, remarque: str | None, expected: str) -> None:
    """refuges.info delivers no structured website: editors write « Site officiel: <url> » into the owner field."""
    feature = _feature(None)
    feature["properties"]["proprio"]["valeur"] = proprio
    feature["properties"]["remarque"]["valeur"] = remarque
    assert _convert(RefugesInfoFeature.model_validate(feature)).url == expected


@pytest.mark.parametrize(
    ("answer", "expected"),
    [("Oui", HutTypeEnum.shelter), ("Non", HutTypeEnum.selfhut), ("Inconnu", HutTypeEnum.selfhut)],
)
def test_missing_wall_answer_drives_hut_type(answer: str, expected: HutTypeEnum) -> None:
    """« manque un mur »: `Oui` makes the hut a shelter. The answer never counted before."""
    info_comp = {**INFO_COMP_SHAPES["full"], "manque_un_mur": {"nom": "Manque un mur", "valeur": answer}}
    assert _convert(RefugesInfoFeature.model_validate(_feature(info_comp))).hut_type.if_open == expected
