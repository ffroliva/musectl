import pytest

from musectl.domain.terminal import terminal_safe


@pytest.mark.parametrize(
    "unsafe",
    ["\x00", "\x1b", "\x7f", "\x80", "\x9f", "\u202a", "\u202e", "\u2066", "\u2069"],
)
def test_removes_controls_esc_and_bidi(unsafe):
    assert unsafe not in terminal_safe("a" + unsafe + "b")


def test_removes_ansi_csi_osc_and_lone_escape():
    assert terminal_safe("a\x1b[31mred\x1b[0mz") == "aredz"
    assert terminal_safe("a\x1b]0;title\x07z") == "az"
    assert terminal_safe("a\x1b]0;title\ncontinued\x07z") == "az"
    assert terminal_safe("a\x1b]0;title\x1b\\z") == "az"
    assert terminal_safe("a\x1bqz") == "aqz"


def test_preserves_tab_newline_and_single_line_removes_newline():
    assert terminal_safe("a\tb\nc") == "a\tb\nc"
    assert terminal_safe("a\nb", single_line=True) == "ab"


def test_truncates_with_ellipsis():
    assert terminal_safe("abcdef", max_len=4) == "abc…"
    assert terminal_safe("abcdef", max_len=0) == ""


def test_replaces_lone_surrogates():
    assert terminal_safe("ab\ud83d") == "ab�"
