import pytest

from musectl.domain.problem import MuseProblem
from musectl.domain.profile import DEFAULT_PROFILE, check_name, choose_profile


@pytest.mark.parametrize(
    "name", ["default", "ffroliva", "denon82", "work_2", "a-b", "x" * 128]
)
def test_valid_names_are_kept(name: str) -> None:
    assert check_name(name) == name


@pytest.mark.parametrize(
    "name", ["", "a b", "../x", "a/b", "a\\b", "é", "x" * 129, ".", "-"[:0]]
)
def test_invalid_names_are_refused(name: str) -> None:
    with pytest.raises(MuseProblem) as exc:
        check_name(name)
    assert exc.value.problem.type.endswith("#invalid-input")
    assert exc.value.problem.exit_code == 2


def test_a_chosen_name_wins_over_the_folders() -> None:
    assert choose_profile("denon82", ["ffroliva"]) == "denon82"


def test_the_only_profile_is_used_when_none_is_chosen() -> None:
    assert choose_profile(None, ["ffroliva"]) == "ffroliva"


def test_no_profile_at_all_is_the_default_one() -> None:
    assert choose_profile(None, []) == DEFAULT_PROFILE == "default"


def test_several_profiles_and_no_choice_are_refused_with_their_names() -> None:
    with pytest.raises(MuseProblem) as exc:
        choose_profile(None, ["work", "denon82"])
    detail = exc.value.problem.detail
    assert exc.value.problem.type.endswith("#invalid-input")
    assert "denon82, work" in detail
    assert "--profile" in detail
    assert "auth use" in detail


def test_a_bad_chosen_name_is_refused() -> None:
    with pytest.raises(MuseProblem):
        choose_profile("a/b", [])


def test_an_empty_chosen_name_is_refused_rather_than_ignored() -> None:
    with pytest.raises(MuseProblem):
        choose_profile("", ["work"])


def test_a_name_that_differs_only_in_case_is_refused() -> None:
    # On Windows and macOS both names are the same folder.
    with pytest.raises(MuseProblem) as exc:
        choose_profile("Work", ["work"])
    assert "work" in exc.value.problem.detail
    assert choose_profile("Work", ["Work", "work"]) == "Work"
