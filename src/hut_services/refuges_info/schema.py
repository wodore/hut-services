import logging
import re
from enum import Enum
from typing import Literal, cast

from geojson_pydantic import Feature, FeatureCollection, Point
from pydantic import BaseModel, Field, computed_field

from hut_services import (
    AuthorSchema,
    BaseHutConverterSchema,
    BaseHutSourceSchema,
    CapacitySchema,
    HutTypeEnum,
    HutTypeSchema,
    LicenseSchema,
    OwnerSchema,
    PhotosMode,
    SourceDataSchema,
    SourcePropertiesSchema,
    SourceSchema,
)
from hut_services.core.guess import guess_hut_type
from hut_services.core.schema._photo import PhotoSchema
from hut_services.core.schema.geo import LocationEleSchema
from hut_services.core.schema.locale import TranslationSchema

from .coordinates import CORRECTIONS
from .utils import get_original_images, refuges_lic

logger = logging.getLogger(__name__)


class HutTypeRefugesEnum(str, Enum):
    missing = "missing"
    cabane_non_gardee = "cabane-non-gardee"
    refuge_garde = "refuge-garde"
    gite_d_etape = "gite-d-etape"
    batiment_en_montagne = "batiment-en-montagne"


REFUGES_HUT_TYPES: dict[int, HutTypeRefugesEnum] = {
    7: HutTypeRefugesEnum.cabane_non_gardee,
    10: HutTypeRefugesEnum.refuge_garde,
    9: HutTypeRefugesEnum.gite_d_etape,
    28: HutTypeRefugesEnum.batiment_en_montagne,
}
WODORE_HUT_TYPES: dict[int, HutTypeEnum] = {
    7: HutTypeEnum.selfhut,
    10: HutTypeEnum.hut,
    9: HutTypeEnum.hut,
    28: HutTypeEnum.bhotel,
}

# An editor's explicit « Site officiel: <url> » line. refuges.info delivers no structured website
# any more (not in any export format, 2026-12): the official site is written into the free-text
# owner/access field — next to other links (club pages, route blogs) that are *not* the hut's site,
# which is why the label is required.
_URL = r"(?:https?://|www\.)[^\s<>()\[\]\"']+"
_OFFICIAL_SITE = re.compile(
    rf"""(?ix)
    \b site \s* (?: officiel | internet | web )
    [*_]* \s* (?: \] \s* )? [:=\-\u2013\u2014]? \s*    # emphasis, or the label ending a link text « … site internet](url) »
    (?: \( (?P<text> {_URL}) \)
    | \[ [^\]]* \] \( (?P<link> {_URL}) \)
    | < (?P<angle> {_URL}) >
    | (?P<bare> {_URL}) )
    """
)


def _official_site(*texts: str | None) -> str:
    """The hut's official website as stated in the given texts ("" if none)."""
    for text in texts:
        if not text:
            continue
        for match in _OFFICIAL_SITE.finditer(text):
            url = match.group("text") or match.group("link") or match.group("angle") or match.group("bare") or ""
            url = url.rstrip(".,;:!?")
            if url:
                return url
    return ""


class RefugesInfoProperties(SourcePropertiesSchema):
    """Properties save together with the source data."""

    slug: str = Field(..., description="hut slug by refuges.info")
    hut_type: HutTypeRefugesEnum = Field(..., description="hut type by refuges.info.")


class _Coord(BaseModel):
    alt: float
    long: float
    lat: float
    precision: dict[str, str | int]


class _ValeurNom(BaseModel):
    nom: str
    valeur: str | None


class _ValeurID(BaseModel):
    ident: int = Field(..., alias="id")
    valeur: str | None


class _NomID(BaseModel):
    ident: int = Field(..., alias="id")
    nom: str | None


class _Type(_ValeurID):
    icone: str


class _Etat(_ValeurID):
    ident: Literal["ouverture", "fermeture", "cle_a_recuperer", "detruit", "NULL", "null"] | None = Field(
        ..., alias="id"
    )  # type: ignore[assignment]


class _Date(BaseModel):
    derniere_modif: str | None
    creation: str


class _Article(BaseModel):
    """Grammar article data - the API sends mixed shapes
    ({demonstratif, defini, partitif} or reduced {nom, partitif})."""

    demonstratif: str = ""
    defini: str = ""
    partitif: str = ""
    nom: str | None = None


class _SiteOfficiel(_ValeurNom):
    url: str | None


class _PlacesMatelas(BaseModel):
    """Mattress places. `valeur` is a number in current API responses;
    `nb` is omitted when unknown (`valeur` == '**Inconnu**')."""

    nom: str
    valeur: int | str | None
    nb: int | None = None


class _Places(BaseModel):
    """Sleeping places. `valeur` is a number in current API responses."""

    nom: str
    valeur: int | str | None


class _InfoComp(BaseModel):
    """Comfort details. The API only sends the entries a hut has values for (2026-12:
    42 % of the huts lacked one or more of the former "required" keys, which invalidated
    the whole collection), so every entry is optional."""

    site_officiel: _SiteOfficiel | None = None
    manque_un_mur: _ValeurNom | None = None
    cheminee: _ValeurNom | None = None
    poele: _ValeurNom | None = None
    couvertures: _ValeurNom | None = None
    places_matelas: _PlacesMatelas | None = None
    latrines: _ValeurNom | None = None
    bois: _ValeurNom | None = None
    eau: _ValeurNom | None = None


class _Description(BaseModel):
    valeur: str


class _RefugesInfoFeatureProperties(BaseModel):
    ident: int = Field(..., alias="id")
    lien: str  # link
    nom: str
    sym: str
    coord: _Coord
    hut_type: _Type = Field(..., alias="type")
    places: _Places
    etat: _Etat
    date: _Date
    remarque: _ValeurNom
    acces: _ValeurNom
    proprio: _ValeurNom
    createur: _NomID | None = None  # absent from current API responses
    article: _Article
    info_comp: _InfoComp | None = None  # not sent for every hut


class RefugesInfoFeature(Feature, SourceDataSchema):
    """RefugesInfo Feature Model with required properties and geometry."""

    geometry: Point
    properties: _RefugesInfoFeatureProperties

    def get_id(self) -> str:
        return str(self.properties.ident)

    def get_name(self) -> str:
        return str(self.properties.nom).strip().strip('"').strip()

    def get_location(self) -> LocationEleSchema:
        # coords = self.geometry.coordinates
        lat: float | None
        lon: float | None
        lat, lon = CORRECTIONS.get(self.properties.ident, (self.properties.coord.lat, self.properties.coord.long))
        return LocationEleSchema(lat=lat, lon=lon, ele=self.properties.coord.alt)

    def get_properties(self) -> RefugesInfoProperties:
        slug = self.properties.lien.split("/")[-2]
        return RefugesInfoProperties(
            hut_type=REFUGES_HUT_TYPES.get(self.properties.hut_type.ident, HutTypeRefugesEnum.missing), slug=slug
        )


class RefugesInfoFeatureCollection(FeatureCollection):
    """Used to get FeatureCollection, not returned by the service."""

    generator: str
    copyright_by: str = Field(..., alias="copyright")
    timestamp: str
    size: int | str
    features: list[RefugesInfoFeature]


class RefugesInfoHutSource(BaseHutSourceSchema[RefugesInfoFeature, RefugesInfoProperties]):
    """Data from refuges.info database."""

    source_name: str = "refuges"


class RefugesInfoHut0Convert(BaseHutConverterSchema[RefugesInfoFeature]):
    @property
    def _props(self) -> _RefugesInfoFeatureProperties:
        return self.source_data.properties

    ## implemented in base
    # @computed_field  # type: ignore[prop-decorator]
    # @property
    # def slug(self) -> str:
    #    return f"refuges-{self.source.get_id()}"

    @computed_field  # type: ignore[prop-decorator]
    @property
    def name(self) -> TranslationSchema:
        return TranslationSchema(fr=self.source_data.get_name(), de=self.source_data.get_name())

    @computed_field  # type: ignore[prop-decorator]
    @property
    def source_name(self) -> str:
        return "refuges"

    @computed_field  # type: ignore[prop-decorator]
    @property
    def description(self) -> TranslationSchema:
        # return TranslationSchema(fr=self._props.description.valeur or "")
        return TranslationSchema(fr=self._props.remarque.valeur or "")

    @computed_field  # type: ignore[prop-decorator]
    @property
    def author(self) -> AuthorSchema | None:
        if self.description.fr:
            return AuthorSchema(name="Les refuges.info contributors", url="https://www.refuges.info")
        else:
            return None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def source(self) -> SourceSchema | None:
        return SourceSchema(
            name=self.source_name,
            ident=self.source_data.get_id(),
            url=self._props.lien,
        )

    @computed_field  # type: ignore[prop-decorator]
    @property
    def license(self) -> LicenseSchema | None:
        return refuges_lic

    @computed_field  # type: ignore[prop-decorator]
    @property
    def notes(self) -> list[TranslationSchema]:
        _note_fr = self._props.remarque.valeur or ""
        _note_de = ""
        if self._props.etat == "cle_a_recuperer":
            _note_fr = f"Clés nécessaires \n\n{_note_fr}".strip()
            _note_de = "Schlüssel erforderlich"
        if _note_fr:
            return [TranslationSchema(fr=_note_fr, de=_note_de)]
        return []

    @computed_field  # type: ignore[prop-decorator]
    @property
    def owner(self) -> OwnerSchema | None:
        return None

    @computed_field()  # type: ignore[prop-decorator]
    @property
    def photos(self) -> list[PhotoSchema]:
        # scraping the hut page needs one additional request -> only for ALL
        if self.include_photos is not PhotosMode.ALL:
            return []
        return cast(list[PhotoSchema], get_original_images(self.source_data.get_id()))

    @computed_field  # type: ignore[prop-decorator]
    @property
    def url(self) -> str:
        info_comp = self._props.info_comp
        official_site = info_comp.site_officiel if info_comp is not None else None
        if official_site is not None and official_site.url:
            return official_site.url
        return _official_site(self._props.proprio.valeur, self._props.remarque.valeur)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def capacity(self) -> CapacitySchema:
        try:
            return CapacitySchema(open=int(self._props.places.valeur), closed=None)  # type: ignore  # noqa: PGH003
        except TypeError:
            return CapacitySchema(open=None, closed=None)

    @computed_field(alias="type")  # type: ignore[prop-decorator]
    @property
    def hut_type(self) -> HutTypeSchema:
        info_comp = self._props.info_comp
        # « manque un mur »: "Oui" / "Non" / "Inconnu" — interpreted by `guess_hut_type`
        missing_walls = (
            info_comp.manque_un_mur.valeur if info_comp is not None and info_comp.manque_un_mur is not None else None
        )
        return guess_hut_type(
            name=self.name.i18n or "",
            default=WODORE_HUT_TYPES.get(self._props.hut_type.ident, HutTypeEnum.unknown),
            capacity=self.capacity,
            elevation=self.location.ele,
            operator=None,
            missing_walls=missing_walls,
        )

    @computed_field  # type: ignore[prop-decorator]
    @property
    def is_public(self) -> bool:
        return self._props.etat.ident in ["ouverture", "cle_a_recuperer"] or self._props.etat.ident is None
