"""The Plaid vs statement matcher on its own: similarity and pairing rules."""

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from apps.transactions import dedupe


def row(day, merchant, amount="-4.50", text_hash=""):
    return SimpleNamespace(
        date=date(2026, 10, day),
        amount=Decimal(amount),
        merchant_name=merchant,
        description_hash=text_hash,
    )


def test_similarity_levels():
    assert dedupe.similarity(row(1, "Starbucks"), row(1, "STARBUCKS")) == dedupe.SAME_TEXT
    assert dedupe.similarity(row(1, "A", text_hash="h"), row(1, "B", text_hash="h")) == 2
    assert dedupe.similarity(row(1, "Starbucks"), row(1, "Starbucks Coffee")) == dedupe.SIMILAR
    assert dedupe.similarity(row(1, "Bill Payment Rogers, Acct"), row(1, "Rogers")) == 1
    assert dedupe.similarity(row(1, "Tim Hortons"), row(1, "Tim Horton's")) == 1
    assert dedupe.similarity(row(1, "Tim Hortons"), row(1, "Shell")) == 0
    assert dedupe.similarity(row(1, ""), row(1, "")) == 0


def test_generic_words_alone_dont_make_merchants_similar():
    assert dedupe.similarity(row(1, "Hydro Bill Payment"), row(1, "Bell Bill Payment")) == 0


def test_matches_within_the_date_window_only():
    plaid = [row(4, "Loblaws"), row(20, "Loblaws")]
    imported = [row(1, "Loblaws"), row(16, "Loblaws")]
    pairs = dedupe.matches(plaid, imported)
    assert pairs == [(plaid[0], imported[0])]


def test_the_amount_must_be_equal():
    assert dedupe.matches([row(1, "Loblaws", "-12.34")], [row(1, "Loblaws", "-12.35")]) == []


def test_the_more_similar_then_the_closer_candidate_wins():
    plaid = row(5, "Starbucks")
    exact, fuzzy = row(3, "Starbucks"), row(5, "Starbucks Coffee")
    assert dedupe.matches([plaid], [fuzzy, exact]) == [(plaid, exact)]
    near, far = row(4, "Starbucks"), row(2, "Starbucks")
    assert dedupe.matches([plaid], [far, near]) == [(plaid, near)]


def test_a_tie_between_different_candidates_matches_nothing():
    plaid = row(5, "Starbucks")
    assert dedupe.matches([plaid], [row(4, "Starbucks"), row(6, "Starbucks")]) == []


def test_each_side_must_be_the_others_best():
    # The imported row matches the second Plaid row better, so the first gets nothing.
    first, second = row(2, "Starbucks Coffee"), row(4, "Starbucks")
    imported = row(4, "Starbucks")
    assert dedupe.matches([first, second], [imported]) == [(second, imported)]


def test_alike_rows_pair_off_one_to_one():
    plaid = [row(8, "Starbucks"), row(8, "Starbucks"), row(8, "Starbucks")]
    imported = [row(7, "Starbucks"), row(7, "Starbucks")]
    pairs = dedupe.matches(plaid, imported)
    assert len(pairs) == 2
    assert {id(b) for _, b in pairs} == {id(each) for each in imported}
    assert len({id(a) for a, _ in pairs}) == 2
