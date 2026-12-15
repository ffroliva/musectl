import pytest

from musectl.domain.problem import MuseProblem
from musectl.domain.search import SearchQuery


def test_query_is_stripped():
    assert SearchQuery.parse("  red fox ").text == "red fox"


@pytest.mark.parametrize("text", ["", "   ", "x" * 201])
def test_empty_or_long_query_is_refused(text):
    with pytest.raises(MuseProblem, match="1 to 200 characters"):
        SearchQuery.parse(text)


def test_each_word_becomes_a_quoted_fts_string():
    assert SearchQuery.parse('say "hi" -x').fts() == '"say" """hi""" "-x"'


@pytest.mark.parametrize("text", ["fox\x00", "a\x1bb", "fox\ud800", "x\x7f"])
def test_control_characters_and_lone_surrogates_are_refused(text):
    with pytest.raises(MuseProblem, match="control characters"):
        SearchQuery.parse(text)


def test_tabs_and_newlines_are_word_breaks():
    assert SearchQuery.parse("red\tfox\n").fts() == '"red" "fox"'


def test_punctuation_only_words_are_ignored():
    assert SearchQuery.parse("fox ! *").fts() == '"fox"'
    assert SearchQuery.parse("! *").fts() == ""
