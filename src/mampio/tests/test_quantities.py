"""Scaling free-text ingredient quantities to another number of servings."""

from fractions import Fraction

import pytest

from mampio.quantities import scale_quantity


@pytest.mark.parametrize(
    ("quantity", "factor", "expected"),
    [
        ("200 g", Fraction(2), "400 g"),
        ("200 g", Fraction(1, 2), "100 g"),
        ("1", Fraction(3), "3"),
        ("2 Zehen", Fraction(3, 2), "3 Zehen"),
        ("150 ml", Fraction(4, 3), "200 ml"),
        ("400 g", Fraction(1, 3), "133 g"),
        ("1,5 l", Fraction(2), "3 l"),
        ("1.5 l", Fraction(3), "4,5 l"),
        ("½ TL", Fraction(2), "1 TL"),
        ("¼ TL", Fraction(3), "¾ TL"),
        ("1/2 TL", Fraction(3), "1 ½ TL"),
        ("1 ½ EL", Fraction(2), "3 EL"),
        ("1 1/2 EL", Fraction(1, 2), "¾ EL"),
        ("1 TL", Fraction(1, 3), "⅓ TL"),
        ("1 EL", Fraction(2, 3), "⅔ EL"),
        ("1 TL", Fraction(1, 5), "0,2 TL"),
        ("3 EL", Fraction(5, 4), "3 ¾ EL"),
        ("7 g", Fraction(7, 4), "12 g"),
        ("1–2 EL", Fraction(2), "2–4 EL"),
        ("130–150 g", Fraction(1, 2), "65–75 g"),
        ("¼–½ TL", Fraction(2), "½–1 TL"),
        ("1 Stück (ca. 100 g)", Fraction(2), "2 Stück (ca. 200 g)"),
        ("2 Dosen (ca. 500 g)", Fraction(3, 2), "3 Dosen (ca. 750 g)"),
        ("150 ml, bei Bedarf mehr", Fraction(2), "300 ml, bei Bedarf mehr"),
    ],
)
def test_scales_every_number_in_the_quantity(quantity, factor, expected):
    assert scale_quantity(quantity, factor) == expected


@pytest.mark.parametrize("quantity", ["Nach Geschmack", "Etwas zum Garnieren", ""])
def test_leaves_text_without_numbers_unchanged(quantity):
    assert scale_quantity(quantity, Fraction(2)) == quantity


@pytest.mark.parametrize("quantity", ["1/2 TL", "1,5 l", "1 Stück (ca. 100 g)", "½"])
def test_factor_one_keeps_the_original_text(quantity):
    assert scale_quantity(quantity, Fraction(1)) == quantity


def test_a_zero_denominator_is_left_as_text():
    assert scale_quantity("1/0 TL", Fraction(2)) == "2/0 TL"
