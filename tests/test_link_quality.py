from nutrimap_registry_prototype import link_quality as lq
from nutrimap_registry_prototype import matching
from tests.helpers import food, ingredient, link

RAW_RICE = dict(water=12.0, energy=360.0, protein=7.0, carbs=79.0, min_iron=0.8,
                min_magnesium=25.0, min_potassium=115.0)
COOKED_RICE = {key: value / 3 for key, value in RAW_RICE.items()} | {"water": 68.0}


def rice(conn):
    raw, cooked = ingredient(conn, "White rice", "raw"), ingredient(conn, "White rice", "cooked")
    link(conn, raw, food(conn, "bls_4_0", "C1", "Reis poliert, roh", "Rice polished, raw",
                         preparation="raw", **RAW_RICE))
    link(conn, cooked, food(conn, "bls_4_0", "C2", "Reis poliert, gekocht",
                            "Rice polished, boiled", preparation="cooked", **COOKED_RICE))
    return raw, cooked


def test_a_record_of_the_same_food_and_status_scores_well(conn):
    raw, _cooked = rice(conn)
    usda = food(conn, "usda_sr_legacy", "20044", "Rice, white, long-grain, raw",
                preparation="raw", **{k: v * 1.05 for k, v in RAW_RICE.items()})
    link(conn, raw, usda)
    quality = lq.link_quality(conn, raw, usda)
    assert quality.agreement.verdict == matching.CORROBORATED
    assert quality.status == lq.STATUS_MATCH and quality.better_fit is None
    assert quality.score < 0.2


def test_the_wrong_status_is_caught_by_the_numbers_even_when_the_record_does_not_say(conn):
    """Cooked rice differs from raw about 3x on everything, under the 4x gate for a
    different food, so the verdict is still 'corroborated'. The sibling comparison sees it."""
    raw, _cooked = rice(conn)
    usda = food(conn, "usda_sr_legacy", "20045", "Rice, white, long-grain, regular",
                **COOKED_RICE)
    link(conn, raw, usda)
    quality = lq.link_quality(conn, raw, usda)
    assert quality.agreement.verdict == matching.CORROBORATED
    assert quality.better_fit == "cooked"
    assert quality.score >= lq.BETTER_FIT_SCORE
    assert "cooked" in quality.status_summary("raw")


def test_a_stated_status_mismatch_counts_without_any_numbers(conn):
    raw, _cooked = rice(conn)
    wrong = food(conn, "usda_sr_legacy", "20046", "Rice, white, cooked", preparation="cooked")
    right = food(conn, "usda_sr_legacy", "20047", "Rice, white, raw", preparation="raw")
    link(conn, raw, wrong)
    link(conn, raw, right)
    quality = lq.link_quality(conn, raw, wrong)
    assert quality.status == lq.STATUS_MISMATCH
    assert quality.agreement.verdict == matching.NOTHING
    assert quality.score > lq.link_quality(conn, raw, right).score


def test_a_different_food_under_a_similar_name_scores_badly(conn):
    oats = ingredient(conn, "Oats", "raw")
    link(conn, oats, food(conn, "bls_4_0", "C3", "Hafer ganzes Korn, roh", "Oat whole grain, raw",
                          preparation="raw", water=10.0, energy=370.0, protein=13.0,
                          carbs=60.0, min_iron=5.0, min_magnesium=130.0, min_potassium=400.0))
    milk = food(conn, "usda_sr_legacy", "14091", "Oat milk, unsweetened, plain",
                water=90.0, energy=48.0, protein=0.8, carbs=5.1, min_iron=0.2,
                min_magnesium=6.0, min_potassium=40.0)
    link(conn, oats, milk)
    quality = lq.link_quality(conn, oats, milk)
    assert quality.agreement.verdict == matching.DISAGREES
    assert quality.text < 1.0, "the surplus word 'milk' costs something"
    assert quality.score > 0.5


def test_the_reference_is_the_base_source_and_confirmed_links_never_the_link_itself(conn):
    garlic = ingredient(conn, "Garlic", "raw")
    values = dict(water=59.0, energy=149.0, protein=6.4, carbs=33.0, min_iron=1.7)
    first = food(conn, "usda_sr_legacy", "1", "Garlic, raw", preparation="raw", **values)
    second = food(conn, "usda_foundation", "2", "Garlic, raw", preparation="raw", **values)
    link(conn, garlic, first)
    link(conn, garlic, second)
    # two guesses and no BLS record: neither is a reference for the other
    assert lq.link_quality(conn, garlic, first).agreement.verdict == matching.NOTHING
    conn.execute("UPDATE ingredient_foods SET state = 'confirmed' WHERE food_id = ?", (second,))
    assert lq.link_quality(conn, garlic, first).agreement.verdict == matching.CORROBORATED
    assert lq.link_quality(conn, garlic, second).agreement.verdict == matching.NOTHING


def test_quality_of_an_unlinked_record_is_none(conn):
    garlic = ingredient(conn, "Garlic")
    loose = food(conn, "usda_sr_legacy", "3", "Garlic, raw")
    assert lq.link_quality(conn, garlic, loose) is None
