"""The fused own index: tokenising, AND/prefix matching, scopes, learning, deletions."""
import os

import pytest

from pcassistant.core.everything import Hit
from pcassistant.core.ownindex import OwnIndex, query_words


@pytest.fixture
def idx(tmp_path):
    return OwnIndex(tmp_path / "index.db")


@pytest.fixture
def docs(tmp_path):
    d = tmp_path / "Documents"
    d.mkdir()
    (d / "Portugal_Itinerary.docx").write_text("x")
    (d / "Portugal_notes.md").write_text("x")
    (d / "Sub").mkdir()
    (d / "Sub" / "itinerary-old.txt").write_text("x")
    return d


def names(hits):
    return [os.path.basename(h.path) for h in hits]


def test_query_words_splits_globs_and_quotes_the_way_fts_does():
    assert query_words("port itin") == ["port", "itin"]
    assert query_words("report*.docx") == ["report", "docx"], "a glob term must still match by word"
    assert query_words('"tax return"') == ["tax", "return"]
    assert query_words("!!!") == [], "punctuation alone is not a query"


def test_every_word_must_match_and_each_matches_as_a_prefix(idx, docs):
    assert idx.ensure(str(docs)) >= 4
    assert set(names(idx.search("portugal", 5, str(docs)))) == {"Portugal_Itinerary.docx", "Portugal_notes.md"}
    assert names(idx.search("port itin", 5, str(docs))) == ["Portugal_Itinerary.docx"]
    assert idx.search("portugal lisbon", 5, str(docs)) == [], "AND, not OR: one missing word means no hit"


def test_the_scope_and_the_filters_narrow_the_answer(idx, docs):
    idx.ensure(str(docs))
    assert names(idx.search("itinerary", 5, str(docs / "Sub"))) == ["itinerary-old.txt"]
    assert names(idx.search("", 5, str(docs), exts=["docx"])) == ["Portugal_Itinerary.docx"]
    assert names(idx.search("", 5, str(docs), folders_only=True)) == ["Sub"]


def test_opening_a_file_lifts_it_and_absorbing_a_live_hit_adds_it(idx, docs, tmp_path):
    idx.ensure(str(docs))
    first = names(idx.search("portugal", 5, str(docs)))[0]
    other = "Portugal_notes.md" if first == "Portugal_Itinerary.docx" else "Portugal_Itinerary.docx"
    for _ in range(5):                                    # the file the operator keeps opening
        idx.note_open(str(docs / other))
    assert names(idx.search("portugal", 5, str(docs)))[0] == other, "usage outranks bm25's reading order"

    outside = tmp_path / "elsewhere.txt"
    idx.absorb([Hit(str(outside), False, 3, 0.0)])
    assert names(idx.search("elsewhere", 5)) == ["elsewhere.txt"], "a backend's answer joins the store"


def test_a_rescan_drops_what_left_the_disk(idx, docs):
    idx.ensure(str(docs))
    assert names(idx.search("itinerary", 5, str(docs))) == ["Portugal_Itinerary.docx", "itinerary-old.txt"]
    (docs / "Sub" / "itinerary-old.txt").unlink()
    idx.ensure(str(docs), ttl=0)
    assert names(idx.search("itinerary", 5, str(docs))) == ["Portugal_Itinerary.docx"]


def test_an_empty_or_missing_root_never_walks(idx, tmp_path):
    assert idx.ensure("") == 0
    assert idx.ensure(str(tmp_path / "nope")) == 0
    assert idx.search("anything", 5) == [] and idx.count() == 0
