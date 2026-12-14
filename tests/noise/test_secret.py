import pickle

import pytest

from musectl.adapters.noise.secret import Secret


def test_secret_redacts_all_display_forms_and_reveals_explicitly():
    value = Secret("private")
    assert repr(value) == str(value) == f"{value}" == format(value) == "Secret(****)"
    assert format(value, ">14") == "Secret(****)"
    assert value.reveal() == "private"


def test_secret_equality_and_hash_are_by_value():
    first = Secret("same")
    second = Secret("same")
    assert first == second
    assert first != Secret("other")
    assert hash(first) == hash(second)


def test_secret_cannot_be_pickled():
    secret_arg = Secret("private")
    with pytest.raises(TypeError):
        pickle.dumps(secret_arg)
