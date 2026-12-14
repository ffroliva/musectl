from collections.abc import MutableMapping
from typing import cast

import pytest

from musectl.domain.problem import MuseProblem
from musectl.domain.transport import (
    CAPABILITY_TABLE,
    Capability,
    Engine,
    Transport,
    engines_for,
)


def test_every_capability_has_a_row_and_table_is_immutable():
    assert set(CAPABILITY_TABLE) == set(Capability)
    with pytest.raises(TypeError):
        cast(MutableMapping, CAPABILITY_TABLE)[Capability.SIGN_IN] = ()


def test_auto_routes_match_capability_table():
    for capability, engines in CAPABILITY_TABLE.items():
        if engines:
            assert engines_for(capability, Transport.AUTO) == engines
        else:
            with pytest.raises(MuseProblem):
                engines_for(capability, Transport.AUTO)


def test_forced_engine_supported_and_unsupported():
    assert engines_for(Capability.SESSION_STATUS, Transport.NOISE) == (Engine.NOISE,)
    with pytest.raises(MuseProblem, match="does not support --transport browser"):
        engines_for(Capability.READ_FILE, Transport.BROWSER)
    with pytest.raises(MuseProblem):
        engines_for(Capability.WRITE_WORKSPACE, Transport.NOISE)
