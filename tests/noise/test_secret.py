import pickle

import pytest

from musectl.adapters.noise.secret import Secret


def test_secret_redacts_all_display_forms_and_reveals_explicitly():
    value = Secret("private")
    assert repr(value) == str(value) == f"{value}" == format(value) == "Secret(****)"
    assert format(value, ">14") == "Secret(****)"
    assert value.reveal() == "private"


def test_secret_equality_and_hash_are_by_value():
    assert Secret("same") == Secret("same")
    assert Secret("same") != Secret("other")
    assert hash(Secret("same")) == hash(Secret("same"))


def test_secret_cannot_be_pickled():
    with pytest.raises(TypeError):
        pickle.dumps(Secret("private"))
