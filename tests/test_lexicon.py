import pytest

from nutrimap_registry_prototype import lexicon_seed, matching
from nutrimap_registry_prototype.lexicon import (
    Lexicon,
    concept_for,
    get_terms,
    seed_rows,
    set_terms,
    stem,
)

ROWS = [
    ("pineapple", "en", "pineapple"), ("pineapple", "de", "ananas"),
    ("pasta", "en", "pasta"), ("pasta", "en", "noodle"), ("pasta", "de", "nudel"),
    ("sweet_potato", "en", "sweet potato"), ("sweet_potato", "en", "yam"),
    ("sweet_potato", "de", "süßkartoffel"),
    ("potato", "en", "potato"), ("potato", "de", "kartoffel"),
    ("wholegrain", "en", "whole grain"), ("wholegrain", "de", "vollkorn"),
    ("apple", "en", "apple"), ("apple", "de", "apfel"),
    ("juice", "en", "juice"), ("juice", "de", "saft"),
    ("egg", "de", "ei"),
]


@pytest.fixture
def lexicon():
    return Lexicon(ROWS)


@pytest.mark.parametrize("left, right", [
    ("Pineapples", "Ananas roh"),
    ("Pasta", "noodles, cooked"),
    ("Pasta", "Nudeln gekocht"),
    ("Yams", "Süßkartoffeln"),
    ("sweet potato", "yam"),
    ("Pasta whole grain", "Vollkornnudeln"),
    ("Apple juice", "Apfelsaft"),
    ("Apples", "Äpfel"),
])
def test_two_names_for_one_food_become_the_same_tokens(lexicon, left, right):
    assert matching.tokens(left, lexicon) == matching.tokens(right, lexicon)


def test_a_phrase_wins_over_its_words(lexicon):
    """A sweet potato is not also a potato, or every yam would propose every potato."""
    assert lexicon.concept_ids("sweet potato, raw") == {"sweet_potato"}
    assert lexicon.concept_ids("potato, raw") == {"potato"}


def test_a_short_word_is_not_read_into_a_compound(lexicon):
    assert lexicon.concept_ids("Brei") == set()
    assert lexicon.concept_ids("Ei") == {"egg"}


def test_unknown_words_survive_as_themselves(lexicon):
    assert matching.tokens("Quinoa, raw", lexicon) == {stem("quinoa")}
    assert matching.tokens("Quinoa", Lexicon()) == {stem("quinoa")}


def test_a_search_expands_to_every_name_even_half_typed(lexicon):
    assert lexicon.expand("Ananas") == ["Ananas", "pineapple"]
    assert lexicon.expand("noodles") == ["noodles", "pasta", "noodle", "nudel"]
    assert "pineapple" in lexicon.expand("anan")
    assert lexicon.expand("an") == ["an"]
    assert lexicon.expand("") == []


def test_terms_are_stored_per_concept_and_a_base_finds_its_own(conn):
    set_terms(conn, "tofu", {"en": ["tofu", "Bean  Curd"], "de": ["Tofu"]})
    assert get_terms(conn, "tofu") == {"en": ["tofu", "bean curd"], "de": ["tofu"]}
    assert concept_for(conn, "Bean curd") == "tofu"
    assert concept_for(conn, "Lions mane") == "lions_mane", "an unknown base gets its own slug"
    assert Lexicon.load(conn).concept_ids("Tofu, bean curd") == {"tofu"}


def test_a_new_project_carries_the_seed(conn):
    stored = conn.execute("SELECT count(*) FROM food_terms").fetchone()[0]
    assert stored == len(seed_rows(lexicon_seed.TERMS)) > 400
    assert "apple" in Lexicon.load(conn).concept_ids("Äpfel")
