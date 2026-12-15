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
