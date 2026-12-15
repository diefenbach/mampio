"""Ingredients per cooking step: which ingredients a step's text mentions, with the quantity the step gives, as the
cooking mode shows them under each step card and the recipe page under each step."""

import pytest

from mampio.services import match_step_ingredients


def chips(names, step):
    """Return (name, quantity) for each ingredient the one step mentions, in ingredient order."""
    [found] = match_step_ingredients(names, [step])
    return [(names[match["index"]], match["quantity"]) for match in found]


def mentioned(names, step):
    return [name for name, _quantity in chips(names, step)]


def test_each_step_gets_the_ingredients_its_text_names_with_the_steps_quantity():
    names = ["Naturtofu", "Sojasoße", "Brokkoli"]

    found = match_step_ingredients(
        names, ["400 g Tofu in Würfel schneiden. Mit ½ EL Sojasoße mischen.", "250 g Brokkoli in Röschen teilen."]
    )

    assert found == [
        [{"index": 0, "quantity": "400 g"}, {"index": 1, "quantity": "½ EL"}],
        [{"index": 2, "quantity": "250 g"}],
    ]


def test_an_ingredient_named_without_a_quantity_has_none():
    assert chips(["Zwiebel"], "Zwiebel glasig anschwitzen.") == [("Zwiebel", None)]


@pytest.mark.parametrize(
    ("names", "step", "expected"),
    [
        (["Cherrytomaten"], "Die Tomaten halbieren.", ["Cherrytomaten"]),
        (["Tomaten"], "150 g Cherrytomaten halbieren.", ["Tomaten"]),
        (["Basmatireis (trocken)"], "60 g Reis garen.", ["Basmatireis (trocken)"]),
        (["Knoblauchzehen"], "Den Knoblauch hacken.", ["Knoblauchzehen"]),
        (["Knoblauch"], "1 Knoblauchzehe hacken.", ["Knoblauch"]),
        (["Naturtofu"], "Den Tofu abtropfen lassen.", ["Naturtofu"]),
        (["Tofu"], "Die Tofuwürfel knusprig backen.", ["Tofu"]),
        (["Salatgurke"], "1 Gurke in Scheiben schneiden.", ["Salatgurke"]),
        (["Gemüsebrühe"], "100 ml Brühe angießen.", ["Gemüsebrühe"]),
        (["Chiliflocken"], "1 TL Chili mitbraten.", ["Chiliflocken"]),
    ],
)
def test_plural_and_compound_forms_of_the_same_ingredient_match(names, step, expected):
    assert mentioned(names, step) == expected


@pytest.mark.parametrize(
    ("names", "step", "expected"),
    [
        (["Paprika, rot", "Paprikapulver, edelsüß"], "1 Paprika in Stücke schneiden.", ["Paprika, rot"]),
        (["Gelbe Paprika", "Paprikapulver, edelsüß"], "2 TL Paprikapulver unterrühren.", ["Paprikapulver, edelsüß"]),
        (["Tomaten", "Tomatenmark"], "200 g passierte Tomaten dazugeben.", ["Tomaten"]),
        (["Passierte Tomaten", "Tomatenmark"], "1 EL Tomatenmark mitrösten.", ["Tomatenmark"]),
        (["Sojasoße", "Gemüsebrühe"], "Die Soße einkochen lassen.", []),
        (["Sojasauce"], "Mit der Sauce servieren.", []),
        (["Rote Currypaste", "Currypulver"], "Das Curry auf zwei Teller verteilen.", []),
        (["Rote Currypaste", "Currypulver"], "1 EL rote Currypaste anrösten.", ["Rote Currypaste"]),
        (["Salatgurke"], "Den Salat ziehen lassen.", []),
        (["Zitronensaft"], "Mit dem Saft von ½ Limette abschmecken.", []),
        (["Chipotle-Pulver"], "2 TL Paprikapulver unterrühren.", []),
        (["Schwarze Bohnen"], "Mit Salz und schwarzem Pfeffer abschmecken.", []),
    ],
)
def test_a_compound_does_not_match_its_shorter_base_word_or_the_other_way_round(names, step, expected):
    assert mentioned(names, step) == expected


@pytest.mark.parametrize(
    ("step", "quantity"),
    [
        ("2 EL Olivenöl erhitzen.", "2 EL"),
        ("2 EL gutes Olivenöl erhitzen.", "2 EL"),
        ("Das Olivenöl (2 EL) erhitzen.", "2 EL"),
        ("1/2 TL Olivenöl dazugeben.", "1/2 TL"),
        ("¼–½ TL Olivenöl dazugeben.", "¼–½ TL"),
        ("1–2 EL Olivenöl dazugeben.", "1–2 EL"),
        ("½–1 Olivenöl", "½–1"),
        ("1 ½ EL Olivenöl", "1 ½ EL"),
        ("Ein Olivenöl", "1"),
        ("den Saft einer halben Olivenöl", "½"),
        ("Die Hälfte des Olivenöls erhitzen.", "½"),
        ("1 Stange Olivenöl", "1 Stange"),
        ("2 Stangen Olivenöl", "2 Stangen"),
        ("Bei 200 °C mit Olivenöl backen.", None),
        ("Tomaten, 150 ml Brühe und Olivenöl dazugeben.", None),
    ],
)
def test_the_quantity_is_the_one_the_step_writes_next_to_the_ingredient(step, quantity):
    assert chips(["Olivenöl"], step) == [("Olivenöl", quantity)]


@pytest.mark.parametrize(
    ("names", "step", "expected"),
    [
        (["Limette"], "Mit dem Saft von ½–1 Limette abschmecken.", [("Limette", "½–1")]),
        (["Limette"], "Den Saft einer halben Limette dazugeben.", [("Limette", "½")]),
        (["Lauch"], "1 Stange Lauch in Ringe schneiden.", [("Lauch", "1 Stange")]),
        (["Chiliflocken"], "¼–½ TL Chiliflocken dazugeben.", [("Chiliflocken", "¼–½ TL")]),
    ],
)
def test_quantities_from_real_recipe_steps(names, step, expected):
    assert chips(names, step) == expected


@pytest.mark.parametrize(("step", "expected"), [("½ TL Kümmel", ["Kümmel"]), ("1 TL Kreuzkümmel", ["Kreuzkümmel"])])
def test_a_word_that_names_one_ingredient_exactly_goes_only_to_that_one(step, expected):
    assert mentioned(["Kümmel", "Kreuzkümmel"], step) == expected


def test_salt_and_pepper_are_left_out():
    names = ["Salz und Pfeffer", "Salz", "Schwarzer Pfeffer", "Zwiebel"]

    assert mentioned(names, "Zwiebel anbraten, mit Salz und Pfeffer abschmecken.") == ["Zwiebel"]


def test_names_without_a_word_or_only_fillers_and_steps_without_text_match_nothing():
    assert match_step_ingredients(["", "123", "Prise", "Tofu"], ["", "1 Prise", "Tofu braten."]) == [
        [], [], [{"index": 3, "quantity": None}],
    ]


def test_no_ingredients_or_no_steps():
    assert match_step_ingredients([], ["Tofu braten."]) == [[]]
    assert match_step_ingredients(["Tofu"], []) == []


def test_same_named_ingredients_are_told_apart_by_quantity_and_qualifier():
    """Two broths and two paprika powders: each step shows only the one it means."""
    names = [
        "Gemüsebrühe, heiß (zum Einweichen)",
        "Gemüsebrühe (für die Soße)",
        "Paprikapulver, edelsüß",
        "Paprikapulver, geräuchert",
    ]
    quantities_of = {0: "500 ml", 1: "300–400 ml", 2: "2 TL", 3: "½ TL"}
    steps = [
        "120 g Sojaschnetzel in 500 ml heißer Gemüsebrühe einweichen.",
        "2 TL Paprikapulver edelsüß und ½ TL geräuchertes Paprikapulver unterrühren, mit 300 ml Gemüsebrühe ablöschen.",
        "Bei Bedarf bis zu 100 ml weitere Gemüsebrühe zugeben.",
        "Etwas Gemüsebrühe angießen.",
    ]

    found = match_step_ingredients(names, steps, [quantities_of[i] for i in range(4)])

    assert found == [
        [{"index": 0, "quantity": "500 ml"}],
        [{"index": 1, "quantity": "300 ml"}, {"index": 2, "quantity": "2 TL"}, {"index": 3, "quantity": "½ TL"}],
        [{"index": 1, "quantity": "100 ml"}],
        [{"index": 1, "quantity": None}],
    ]


def test_same_named_ingredients_without_any_hint_show_the_first_one():
    assert match_step_ingredients(["Gemüsebrühe", "Gemüsebrühe"], ["Gemüsebrühe angießen."]) == [
        [{"index": 0, "quantity": None}],
    ]
