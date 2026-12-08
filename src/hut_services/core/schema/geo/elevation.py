"""Parse elevation values as they occur in OpenStreetMap data.

The OSM ``ele`` tag is free text. Most mappers write plain meters (``1613``),
but real data also contains group separators (``1,214``, ``1 613``, ``1'613``),
decimal commas (``1613,5``), units (``1613 m``) and unparsable leftovers. A
bare ``float()`` understands only the first form, which is how a single odd tag
used to invalidate a whole import.
"""

import math
import re

__all__ = ["parse_elevation"]

# Digits with optional separators; optional whitespace; an optional unit starting with "m"
# ("m", "m ü. M." …). SEPARATORS: comma, dot, space, NBSP, narrow NBSP, apostrophe.
_SEPARATORS = r",. \u00a0\u202f'"
_NUMBER = re.compile(rf"^\s*(?P<num>[+-]?\d[\d{_SEPARATORS}]*?)\s*(?i:m[a-zäöü.\s]*)?$")
# Characters that only ever group thousands: space, NBSP, narrow NBSP, apostrophe.
_GROUP = str.maketrans("", "", " \u00a0\u202f'")


def parse_elevation(value: object) -> float | None:
    """Parse an elevation in meters from an OSM tag value.

    Handles group separators and decimal commas:

    - both ``.`` and ``,`` present: the rightmost one is the decimal mark;
    - a single ``,`` followed by exactly three digits is a group separator
      (``1,214`` -> ``1214.0``), any other single comma a decimal mark
      (``1613,5`` -> ``1613.5``);
    - a lone ``.`` stays a decimal mark (``1.613`` -> ``1.613``, as before).

    Returns ``None`` for anything that is not a finite number (``None``, booleans,
    ranges like ``1600-1650``, text). Out-of-range results are passed through:
    the ``Elevation`` field decides about them.
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        ele = float(value)
        return ele if math.isfinite(ele) else None
    if not isinstance(value, str):
        return None
    match = _NUMBER.match(value)
    if match is None:
        return None
    num: str = match.group("num").translate(_GROUP)
    dots, commas = num.count("."), num.count(",")
    if dots and commas:
        # "1,613.5" / "1.613,5": the rightmost separator is the decimal mark
        dot_is_decimal = num.rfind(".") > num.rfind(",")
        num = num.replace(",", "") if dot_is_decimal else num.replace(".", "").replace(",", ".")
    elif commas == 1 and len(num.partition(",")[2]) == 3:
        num = num.replace(",", "")  # group separator
    elif commas:
        num = num.replace(",", ".")  # decimal comma; several commas cannot parse -> None
    elif dots > 1:
        head, _, tail = num.rpartition(".")
        num = f"{head.replace('.', '')}.{tail}"
    try:
        ele = float(num)
    except ValueError:
        return None
    return ele if math.isfinite(ele) else None
