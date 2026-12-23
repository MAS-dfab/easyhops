import math

import pytest

from compas.geometry import Frame
from compas.geometry import Plane
from compas_timber.elements import Beam
from compas_timber.fabrication import JackRafterCut

from easyhops.strategies.jack_rafter_cut import _referenced_on

BEAM = Beam(Frame.worldXY(), length=1000, width=100, height=200)
CUTS = {
    "end, compound": Plane([900, 10, -20], [math.cos(0.4) * math.cos(0.3), math.sin(0.4), math.cos(0.4) * math.sin(0.3)]),
    "start, compound": Plane([120, -15, 30], [-math.cos(0.5), math.sin(0.5) * 0.6, -math.sin(0.5) * 0.8]),
    "end, square": Plane([700, 0, 0], [1, 0, 0]),
}


@pytest.mark.parametrize("cut", CUTS)
@pytest.mark.parametrize("own", range(4))
@pytest.mark.parametrize("side", range(4))
def test_referenced_on_matches_compas_timber(cut, own, side):
    """The quarter-turn formula against compas_timber's geometric referencing of the same plane."""
    jrc = JackRafterCut.from_plane_and_beam(CUTS[cut], BEAM, ref_side_index=own)
    expected = JackRafterCut.from_plane_and_beam(CUTS[cut], BEAM, ref_side_index=side)

    moved = _referenced_on(jrc, side, *BEAM.get_dimensions_relative_to_side(own))

    assert moved.ref_side_index == side
    assert moved.orientation == expected.orientation
    assert moved.start_x == pytest.approx(expected.start_x, abs=1e-6)
    assert moved.angle == pytest.approx(expected.angle, abs=1e-6)
    assert moved.inclination == pytest.approx(expected.inclination, abs=1e-6)
