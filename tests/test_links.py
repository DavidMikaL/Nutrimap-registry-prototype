"""A link moves between guess, confirmed and rejected without a value going missing or
coming back by accident, and a source switched off leaves no trace in the values."""

import pytest

from nutrimap_registry_prototype import catalog, link_quality, links, resolution
from nutrimap_registry_prototype.errors import Refused
from tests.helpers import food, ingredient, link


@pytest.fixture
def garlic(conn):
    """Garlic guessed onto a BLS and a USDA record that overlap on protein."""
    ing = ingredient(conn, "Garlic", "raw")
    bls = food(conn, "bls_4_0", "G111000", "Knoblauch roh", "Garlic raw", preparation="raw",
               protein=6.0, min_iodine=2.0)
    usda = food(conn, "usda_sr_legacy", "11215", "Garlic, raw", preparation="raw",
                protein=6.4, min_zinc=1.2)
    link(conn, ing, bls, priority=1)
    link(conn, ing, usda, priority=2)
    return ing, bls, usda


def test_a_guess_already_supplies_values_and_source_priority_decides(conn, garlic):
    ing, bls, usda = garlic
    values = resolution.resolved(conn, ing)
    assert values["protein"] == (6.0, bls), "BLS outranks USDA"
    assert values["min_zinc"] == (1.2, usda), "the next source fills what BLS lacks"


def test_a_below_detection_value_loses_to_a_real_one(conn, garlic):
    ing, bls, usda = garlic
    conn.execute("UPDATE food_nutrients SET amount = 0, value_kind = 'below_detection' "
                 "WHERE food_id = ? AND nutrient_key = 'protein'", (bls,))
    assert resolution.resolved(conn, ing)["protein"] == (6.4, usda)


def test_a_zero_where_no_food_has_zero_loses(conn, garlic):
    ing, bls, usda = garlic
    conn.execute("INSERT INTO food_nutrients (food_id, nutrient_key, amount) VALUES "
                 "(?, 'min_iron', 0), (?, 'min_iron', 1.7)", (bls, usda))
    assert resolution.resolved(conn, ing)["min_iron"] == (1.7, usda)


def test_disabling_a_source_drops_its_values_and_enabling_restores_them(conn, garlic):
    ing, bls, usda = garlic
    impact = catalog.source_impact(conn, "bls_4_0")
    assert impact["switching_to"] is False
    assert impact["counts"]["removed"] == 1 and impact["counts"]["changed"] == 1
    assert resolution.resolved(conn, ing)["protein"] == (6.0, bls), "impact changed nothing"

    catalog.set_source_enabled(conn, "bls_4_0", False)
    values = resolution.resolved(conn, ing)
    assert values["protein"] == (6.4, usda) and "min_iodine" not in values
    assert conn.execute("SELECT count(*) FROM ingredient_foods").fetchone()[0] == 2
    catalog.set_source_enabled(conn, "bls_4_0", True)
    assert resolution.resolved(conn, ing)["protein"] == (6.0, bls)


def test_the_ladder_is_one_rung_per_source_in_priority_order(conn, garlic):
    ing, bls, usda = garlic
    ladder = links.ingredient_ladder(conn, ing)
    assert [r["source_key"] for r in ladder["rungs"]] == ["bls_4_0", "usda_foundation",
                                                          "usda_sr_legacy"]
    bls_rung = ladder["rungs"][0]
    assert [r["id"] for r in bls_rung["records"]] == [bls]
    assert bls_rung["records"][0]["state"] == "guess"
    assert bls_rung["records"][0]["wins"] == 2
    assert ladder["known_nutrients"] == 3 and ladder["tracked_total"] == 22
    assert ladder["concept"] == "garlic"
    assert links.ingredient_ladder(conn, 999) is None


def test_the_preview_says_what_would_change_and_changes_nothing(conn, garlic):
    ing, _bls, _usda = garlic
    extra = food(conn, "usda_foundation", "1104647", "Garlic, raw", protein=6.2, vit_c=31.2)
    preview = links.link_preview(conn, extra, ing)
    assert [r["nutrient_key"] for r in preview["added"]] == ["vit_c"]
    assert preview["counts"]["changed"] == 0, "USDA Foundation does not outrank BLS"
    assert preview["agreement"].shared == 1
    assert conn.execute("SELECT count(*) FROM ingredient_foods WHERE food_id = ?",
                        (extra,)).fetchone()[0] == 0


def test_the_preview_and_link_refuse_a_record_another_ingredient_holds(conn, garlic):
    _ing, bls, _usda = garlic
    other = ingredient(conn, "Onion")
    with pytest.raises(Refused, match="already backs 'Garlic'"):
        links.link_preview(conn, bls, other)
    with pytest.raises(Refused):
        links.link_food(conn, bls, other)


def test_a_link_by_hand_is_confirmed_and_clears_an_old_rejection(conn, garlic):
    ing, _bls, _usda = garlic
    extra = food(conn, "usda_foundation", "1104647", "Garlic, raw", vit_c=31.2)
    links.reject_match(conn, extra, ing)
    delta = links.link_food(conn, extra, ing)
    assert [r["nutrient_key"] for r in delta["added"]] == ["vit_c"]
    state = conn.execute("SELECT state, origin FROM ingredient_foods WHERE food_id = ?",
                         (extra,)).fetchone()
    assert tuple(state) == ("confirmed", "manual")
    assert conn.execute("SELECT count(*) FROM match_decisions").fetchone()[0] == 0


def test_confirming_a_guess_moves_no_value(conn, garlic):
    ing, bls, _usda = garlic
    before = resolution.resolved(conn, ing)
    assert links.set_link_state(conn, bls, "confirmed")["state"] == "confirmed"
    assert resolution.resolved(conn, ing) == before
    with pytest.raises(Refused):
        links.set_link_state(conn, bls, "rejected")


def test_unlinking_is_a_rejection_that_can_be_restored_as_a_guess(conn, garlic):
    ing, bls, usda = garlic
    links.set_link_state(conn, bls, "confirmed")
    delta = links.unlink_food(conn, bls)
    assert delta["ingredient_id"] == ing
    assert resolution.resolved(conn, ing)["protein"] == (6.4, usda)
    rejected = links.ingredient_ladder(conn, ing)["rungs"][0]["rejected"]
    assert [r["food_id"] for r in rejected] == [bls]
    assert rejected[0]["origin"] == "llm", "who proposed it is kept"

    assert links.unreject_match(conn, bls, ing, relink=True) == 1
    row = conn.execute("SELECT state, origin FROM ingredient_foods WHERE food_id = ?",
                       (bls,)).fetchone()
    assert tuple(row) == ("guess", "llm")


def test_rejecting_a_linked_record_must_go_through_unlink(conn, garlic):
    ing, bls, _usda = garlic
    with pytest.raises(Refused, match="unlink it instead"):
        links.reject_match(conn, bls, ing)


def test_create_ingredient_from_a_record_links_it_confirmed(conn):
    record = food(conn, "bls_4_0", "F503100", "Banane roh", "Banana raw", protein=1.1)
    ing = links.create_ingredient(conn, "  Banana ", "raw", food_id=record)
    name = conn.execute("SELECT name FROM ingredients WHERE id = ?", (ing,)).fetchone()[0]
    assert name == "Banana"
    assert conn.execute("SELECT state FROM ingredient_foods").fetchone()[0] == "confirmed"
    with pytest.raises(Refused, match="already exists"):
        links.create_ingredient(conn, "banana", "raw")
    links.create_ingredient(conn, "Banana", "dried")
    with pytest.raises(Refused):
        links.create_ingredient(conn, "Banana", "mashed")
    with pytest.raises(Refused):
        links.create_ingredient(conn, "   ")


def test_bases_group_variants_and_put_the_worst_guess_first(conn, garlic):
    links.create_ingredient(conn, "Garlic", "cooked")
    confirmed = ingredient(conn, "Apple", "raw")
    record = food(conn, "bls_4_0", "F110100", "Apfel roh", "Apple raw", protein=0.3)
    link(conn, confirmed, record, origin="manual", state="confirmed")
    items = links.bases(conn)
    assert [b["name"] for b in items] == ["Garlic", "Apple"]
    garlic_base = items[0]
    assert [v["status"] for v in garlic_base["variants"]] == ["raw", "cooked"]
    assert [v["state"] for v in garlic_base["variants"]] == ["guess", "unlinked"]
    assert [b["name"] for b in links.bases(conn, unconfirmed_only=True)] == ["Garlic"]
    assert [b["name"] for b in links.bases(conn, q="Knoblauch")] == ["Garlic"]


def test_a_variant_is_scored_by_its_main_link_not_its_worst_guess(conn, garlic):
    ing, bls, _usda = garlic
    wrong = food(conn, "usda_foundation", "999", "Chocolate, dark", protein=60.0,
                 min_calcium=500.0)
    link(conn, ing, wrong, priority=3)
    quality = link_quality.qualities(conn)
    assert quality[wrong].score > quality[bls].score, "the stray guess is the worse one"
    variant = links.bases(conn)[0]["variants"][0]
    assert variant["main_food_id"] == bls, "BLS supplies two values, the others one each"
    assert variant["score"] == round(quality[bls].score, 3)

    links.set_link_state(conn, bls, "confirmed")
    variant = links.bases(conn)[0]["variants"][0]
    assert variant["state"] == "guess" and variant["score"] is None, \
        "a confirmed main link is not what needs review"


def test_record_values_sit_beside_the_resolved_ones(conn, garlic):
    ing, _bls, usda = garlic
    rows = {r["nutrient_key"]: r for r in links.record_values(conn, usda, ing)}
    assert rows["protein"]["record_amount"] == 6.4 and rows["protein"]["resolved_amount"] == 6.0
    assert rows["min_iodine"]["record_amount"] is None


def test_auto_link_skips_and_a_rejection_outlives_new_guesses(conn, garlic):
    ing, _bls, _usda = garlic
    extra = food(conn, "usda_foundation", "1104647", "Garlic, raw")
    links.reject_match(conn, extra, ing)
    result = links.auto_link(conn, [
        {"ingredient_id": ing, "source_key": "usda_foundation", "source_food_id": "1104647"},
        {"ingredient_id": ing, "source_key": "usda_sr_legacy", "source_food_id": "11215"},
        {"ingredient_id": ing, "source_key": "usda_sr_legacy", "source_food_id": "nope"},
    ])
    assert result["linked"] == []
    assert [s["reason"].split(" ")[0] for s in result["skipped"]] == ["rejected", "this", "no"]


def test_catalog_lists_sources_with_counts_and_filters_records(conn, garlic):
    ing, _bls, _usda = garlic
    food(conn, "usda_sr_legacy", "11216", "Garlic, powder")
    rows = {s["key"]: s for s in catalog.list_sources(conn)}
    assert rows["usda_sr_legacy"]["records"] == 2 and rows["usda_sr_legacy"]["linked"] == 1
    assert rows["bls_4_0"]["licence"] == "CC BY 4.0" and "Max Rubner" in rows["bls_4_0"]["citation"]
    page = catalog.source_records(conn, "usda_sr_legacy", which="unclaimed")
    assert [r["source_food_id"] for r in page["items"]] == ["11216"] and page["total"] == 1
    linked = catalog.source_records(conn, "usda_sr_legacy", which="linked")["items"]
    assert linked[0]["ingredient_name"] == "Garlic" and linked[0]["known_nutrients"] == 2
    with pytest.raises(Refused):
        catalog.source_records(conn, "usda_sr_legacy", which="odd")
    with pytest.raises(Refused):
        catalog.set_source_enabled(conn, "nope", False)
