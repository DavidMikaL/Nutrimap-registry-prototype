import pytest

from nutrimap_registry_prototype import matching
from tests.helpers import food, ingredient, link

BROCCOLI = dict(protein=3.0, water=89.0, min_iron=0.7, fiber=2.6, energy=34.0,
                min_calcium=47.0, vit_c=89.0)


@pytest.fixture
def broccoli(conn):
    """One linked ingredient, one unclaimed record that fits it, one that does not."""
    ing = ingredient(conn, "Broccoli", preparation="raw")
    attached = food(conn, "bls_4_0", "G230000", "Brokkoli roh", "Broccoli raw",
                    category="Vegetables", preparation="raw", **BROCCOLI)
    link(conn, ing, attached)
    good = food(conn, "usda_sr_legacy", "11090", "Broccoli, raw", "Broccoli, raw",
                category="Vegetables and Vegetable Products", preparation="raw",
                protein=2.8, water=89.3, min_iron=0.73, fiber=2.6, energy=34.0,
                min_calcium=47.0, min_zinc=0.41)
    # same word, nothing like the same food: what the nutrient comparison is for
    bad = food(conn, "usda_sr_legacy", "11091", "Broccoli, frozen, cheese sauce",
               "Broccoli, frozen, cheese sauce", category="Vegetables and Vegetable Products",
               protein=0.3, water=20.0, min_iron=9.0, fiber=0.1, energy=400.0,
               min_calcium=900.0, min_zinc=12.0)
    return ing, attached, good, bad


def ids(items):
    return [c.food_id for c in items]


def test_a_candidate_whose_numbers_disagree_ranks_below_one_whose_agree(conn, broccoli):
    ing, _attached, good, bad = broccoli
    items = matching.candidates(conn, ingredient_id=ing, source_key="usda_sr_legacy")
    assert ids(items).index(good) < ids(items).index(bad)
    assert all(c.full for c in items)
    by_id = {c.food_id: c for c in items}
    assert by_id[good].agreement.verdict == matching.CORROBORATED
    assert by_id[bad].agreement.verdict == matching.DISAGREES
    assert by_id[bad].agreement.worst[0]
    assert "disagrees on" in by_id[bad].agreement.summary()


def test_linked_records_are_left_out_unless_asked_for(conn, broccoli):
    ing, attached, _good, _bad = broccoli
    assert attached not in ids(matching.candidates(conn, ingredient_id=ing))
    assert attached not in ids(matching.candidates(conn, ingredient_id=ing,
                                                   include_claimed=True)), "already on its ladder"
    other = ingredient(conn, "Broccoli florets")
    claimed = matching.candidates(conn, ingredient_id=other, include_claimed=True)
    assert next(c for c in claimed if c.food_id == attached).claimed_by_name == "Broccoli · raw"


def test_a_rejected_candidate_is_never_proposed_again(conn, broccoli):
    ing, _attached, good, bad = broccoli
    conn.execute("INSERT INTO match_decisions (ingredient_id, source_key, source_food_id, "
                 "decision) VALUES (?, 'usda_sr_legacy', '11091', 'rejected')", (ing,))
    found = ids(matching.candidates(conn, ingredient_id=ing))
    assert bad not in found and good in found


def test_without_records_text_alone_still_proposes(conn, broccoli):
    other = ingredient(conn, "Broccoli wanted")
    items = matching.candidates(conn, ingredient_id=other)
    assert items
    assert all(c.agreement.verdict == matching.NOTHING for c in items)


def test_a_german_search_finds_an_english_record(conn, broccoli):
    ing, _attached, good, _bad = broccoli
    assert good in ids(matching.candidates(conn, ingredient_id=ing, q="Brokkoli"))


def test_hidden_usda_categories_are_never_proposed(conn, broccoli):
    ing = broccoli[0]
    fast = food(conn, "usda_sr_legacy", "21000", "Broccoli, fast food", category="Fast Foods")
    assert fast not in ids(matching.candidates(conn, ingredient_id=ing))


def test_a_disabled_source_does_not_feed_the_comparison(conn, broccoli):
    ing, _attached, good, _bad = broccoli
    conn.execute("UPDATE sources SET enabled = 0 WHERE key = 'bls_4_0'")
    by_id = {c.food_id: c for c in matching.candidates(conn, ingredient_id=ing)}
    assert by_id[good].agreement.verdict == matching.NOTHING


def test_preparation_comes_from_the_ingredient_or_its_agreeing_records(conn):
    ing = ingredient(conn, "Rice")
    assert matching.ingredient_preparation(conn, ing) is None
    link(conn, ing, food(conn, "bls_4_0", "C1", "Reis roh", preparation="raw"))
    assert matching.ingredient_preparation(conn, ing) == "raw"
    link(conn, ing, food(conn, "usda_sr_legacy", "2", "Rice, cooked", preparation="cooked"))
    assert matching.ingredient_preparation(conn, ing) is None, "disagreement is not an answer"
    conn.execute("UPDATE ingredients SET preparation = 'cooked' WHERE id = ?", (ing,))
    assert matching.ingredient_preparation(conn, ing) == "cooked"


@pytest.mark.parametrize("rows, verdict", [
    ([], matching.NOTHING),
    ([("protein", 1.0, 1.1)] * 4, matching.THIN),
    ([("protein", 1.0, 1.1)] * 5, matching.CORROBORATED),
    ([("protein", 1.0, 5.0)] * 5, matching.DISAGREES),
])
def test_compare_verdicts(rows, verdict):
    assert matching.compare(rows).verdict == verdict


def test_distance_is_the_median_log_ratio():
    rows = [("a", 1, 3), ("b", 1, 3), ("c", 1, 100)]
    assert matching.distance(rows) == pytest.approx(1.0986, 1e-3)
    assert matching.distance([]) is None
