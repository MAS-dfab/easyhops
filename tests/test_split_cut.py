"""A cut deeper than the saw reaches: the partial-cut warning, accepting it, and splitting it across the flip."""

import math
import re
import warnings

import pytest
from compas.geometry import Frame
from compas.geometry import Plane
from compas_timber.elements import Beam
from compas_timber.fabrication import JackRafterCut

from easyhops import plan as hp
from easyhops.hop_core import HopsSystemVars
from easyhops.machine.job import build_job
from easyhops.strategies import JackRafterCutStrategies
from easyhops.strategies import MachiningWarning

CONSOLES = [100.0, 300.0, 500.0, 700.0, 900.0, 1100.0]
SQUARE = Plane([900, 0, 0], [1, 0, 0])  # a square end cut, so blade depth is section depth


def _beam():
    beam = Beam(Frame.worldXY(), length=1000, width=100, height=200)
    beam.add_feature(JackRafterCut.from_plane_and_beam(SQUARE, beam, ref_side_index=0))
    return beam


def _plan(beam, up=0, flipped=False):
    plan = hp.default_plan(beam, name="B", machine_ref_side_index=up)
    plan = hp.flip(plan) if flipped else plan
    for index in range(len(plan.setups)):
        plan = hp.set_supports(plan, index, consoles=CONSOLES, clamps=[])
    return plan


def _saw_depths(text):
    return [float(z) for z in re.findall(r"_saege_frei_V7 \( VAL .*?EZ:=(-?[\d.]+)", text)]


def _sawing(beam, up, **kwargs):
    HopsSystemVars.reset_all()
    HopsSystemVars.Y_DIM.set(beam.get_dimensions_relative_to_side(up)[0])
    HopsSystemVars.Z_DIM.set(beam.get_dimensions_relative_to_side(up)[1])
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        JackRafterCutStrategies.sawing(beam.features[0], machine_ref_side_index=up, **kwargs)
    return [w.message for w in caught if isinstance(w.message, MachiningWarning)]


def test_sawing_warns_when_the_saw_cannot_reach_the_far_side():
    beam = _beam()
    (warning,) = _sawing(beam, up=0)  # 200 mm deep with RS1 up
    assert warning.code == "partial_cut" and "90.0 mm short" in warning.message
    assert _sawing(beam, up=1) == []  # 100 mm deep with RS2 up: the saw reaches through
    assert _sawing(beam, up=0, depth=102.0) == []  # one half of a split


def test_check_keeps_a_partial_cut_an_error_until_it_is_accepted():
    beam = _beam()
    plan = _plan(beam)
    (error,) = hp.check(beam, plan)
    assert error.level == "error" and error.code == "partial_cut" and error.step == 0
    with pytest.raises(hp.PlanError, match="short of the far side"):
        build_job(beam, plan)
    accepted = hp.accept_warning(plan, 0, "partial_cut")
    (warning,) = hp.check(beam, accepted)
    assert warning.level == "warning" and warning.accepted
    assert _saw_depths(str(build_job(beam, accepted))) == [-110.0]


def test_a_split_needs_a_flip():
    beam = _beam()
    with pytest.raises(hp.PlanError, match="needs a flip"):
        hp.split_step(_plan(beam), 0, beam)


def test_split_makes_a_half_in_each_setup_that_overlap_in_the_middle():
    beam = _beam()
    plan = hp.split_step(_plan(beam, flipped=True), 0, beam)  # the cut is in setup 2 (RS1 up) after the flip
    assert [(s.setup, s.half) for s in plan.steps] == [(0, 2), (1, 1)]
    assert hp.check(beam, plan) == []
    text = str(build_job(beam, plan))
    depths = _saw_depths(text)
    assert depths == [-(100 + hp.SPLIT_OVERLAP)] * 2  # a square cut: blade depth is section depth
    assert -sum(depths) - 200 == pytest.approx(2 * hp.SPLIT_OVERLAP)  # the halves overlap by 4 mm
    assert text.index("flip beam 180deg") > text.index("_saege_frei_V7")  # one half, the stop, the other


def test_halves_in_one_setup_are_refused_and_unflip_joins_them():
    beam = _beam()
    plan = hp.split_step(_plan(beam, flipped=True), 0, beam)
    together = hp.move_step(plan, step=0, to=1, setup=1)
    assert any("Both halves" in w.message for w in hp.check(beam, together))
    joined = hp.unflip(plan)
    assert [(s.setup, s.half) for s in joined.steps] == [(0, None)]
    assert [(s.setup, s.half) for s in hp.unsplit_step(plan, 0).steps] == [(1, None)]  # where half 1 was


def test_a_half_warns_only_when_it_cannot_reach_the_middle():
    beam = Beam(Frame.worldXY(), length=1000, width=100, height=230)  # the middle is 115 mm down
    beam.add_feature(JackRafterCut.from_plane_and_beam(SQUARE, beam, ref_side_index=0))
    plan = hp.split_step(_plan(beam, flipped=True), 0, beam)
    errors = hp.check(beam, plan)
    assert [e.code for e in errors] == ["partial_cut"] * 2
    assert "Half 2 of the split cut doesn't reach the middle" in errors[0].message and "5.0 mm short" in errors[0].message


def test_halves_are_cut_square_to_their_own_top():
    """An inclined cut: each half's blade goes half the depth and the overlap, along its tilt."""
    beam = Beam(Frame.worldXY(), length=1000, width=100, height=200)
    inclined = Plane([900, 0, 0], [math.cos(0.3), 0, math.sin(0.3)])
    beam.add_feature(JackRafterCut.from_plane_and_beam(inclined, beam, ref_side_index=0))
    plan = hp.split_step(_plan(beam, flipped=True), 0, beam)
    sine = math.sin(math.radians(beam.features[0].inclination))
    first = _saw_depths(str(build_job(beam, plan)))[1]  # setup 2's half: RS1 up, the cut's own side
    assert first == pytest.approx(-(100 + hp.SPLIT_OVERLAP) / sine, abs=1e-3)
