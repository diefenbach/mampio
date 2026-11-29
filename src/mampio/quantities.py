"""Scale free-text ingredient quantities such as "1–2 EL" or "1 Stück (ca. 100 g)" to other servings.

Every number in the text is multiplied; the words around it stay as they are. Whole numbers and fractions
come out as kitchen fractions where one fits ("1 ½ TL"), decimals stay decimals with a comma ("4,5 l"), and
amounts of ten or more are rounded to whole numbers ("133 g").
"""

import re
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction

_UNICODE_FRACTIONS = {
    "¼": Fraction(1, 4),
    "⅓": Fraction(1, 3),
    "½": Fraction(1, 2),
    "⅔": Fraction(2, 3),
    "¾": Fraction(3, 4),
}
_SYMBOLS = "".join(_UNICODE_FRACTIONS)

# Order matters: the longer forms ("1 1/2", "1 ½", "1/2") must win over plain numbers.
_NUMBER = re.compile(
    rf"(?P<mixed>\d+)\s+(?P<mixed_num>\d+)/(?P<mixed_den>[1-9]\d*)"
    rf"|(?P<whole>\d+)\s*(?P<whole_symbol>[{_SYMBOLS}])"
    rf"|(?P<num>\d+)/(?P<den>[1-9]\d*)"
    rf"|(?P<symbol>[{_SYMBOLS}])"
    rf"|(?P<decimal>\d+[.,]\d+)"
    rf"|(?P<integer>\d+)"
)
_ROUND_TO_WHOLE_FROM = 10
_SNAP = Fraction(1, 50)


def scale_quantity(quantity: str, factor: Fraction) -> str:
    """Return `quantity` with every number multiplied by `factor`; a factor of 1 keeps the text as it is."""
    if factor == 1:
        return quantity
    return _NUMBER.sub(lambda match: _scaled(match, factor), quantity)


def _scaled(match: re.Match[str], factor: Fraction) -> str:
    """Return the matched number multiplied by `factor`, formatted like its kind of input."""
    groups = match.groupdict()
    if groups["mixed"] is not None:
        value = int(groups["mixed"]) + Fraction(int(groups["mixed_num"]), int(groups["mixed_den"]))
    elif groups["whole"] is not None:
        value = int(groups["whole"]) + _UNICODE_FRACTIONS[groups["whole_symbol"]]
    elif groups["num"] is not None:
        value = Fraction(int(groups["num"]), int(groups["den"]))
    elif groups["symbol"] is not None:
        value = _UNICODE_FRACTIONS[groups["symbol"]]
    elif groups["decimal"] is not None:
        return _format_decimal(Fraction(groups["decimal"].replace(",", ".")) * factor)
    else:
        value = Fraction(int(groups["integer"]))
    return _format_fraction(value * factor)


def _rounded(value: Fraction, places: int) -> Decimal:
    """Round half up to `places` decimal places."""
    exponent = Decimal(1).scaleb(-places)
    return (Decimal(value.numerator) / Decimal(value.denominator)).quantize(exponent, ROUND_HALF_UP)


def _format_decimal(value: Fraction) -> str:
    """Whole numbers from ten up, otherwise one decimal place with a comma ("4,5")."""
    places = 0 if value >= _ROUND_TO_WHOLE_FROM else 1
    number = _rounded(value, places)
    if number == number.to_integral_value():
        return str(number.to_integral_value())
    return str(number).replace(".", ",")


def _format_fraction(value: Fraction) -> str:
    """Whole numbers from ten up; below that the nearest kitchen fraction ("1 ½") or one decimal place."""
    if value >= _ROUND_TO_WHOLE_FROM:
        return str(_rounded(value, 0))
    whole, rest = divmod(value, 1)
    whole = int(whole)
    if rest < _SNAP:
        return str(whole)
    if 1 - rest < _SNAP:
        return str(whole + 1)
    for symbol, fraction in _UNICODE_FRACTIONS.items():
        if abs(rest - fraction) < _SNAP:
            return f"{whole} {symbol}" if whole else symbol
    return _format_decimal(value)
