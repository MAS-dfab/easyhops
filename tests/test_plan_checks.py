"""The plan check's machinability checks: the tool's kind, holes drilled from below, how deep a drill reaches and how wide it is."""

import re
import warnings
from types import SimpleNamespace

import pytest
from compas.geometry import Frame
from compas_timber.elements import Beam
from compas_timber.fabrication import Drilling

from easyhops.hop_core import HopsSystemVars
from easyhops.plan import check
from easyhops.plan import default_plan
from easyhops.strategies import DrillingStrategies
from easyhops.strategies import MachiningWarning
from easyhops.tool_library import ToolCallType


@pytest.fixture(autouse=True)
def fresh_dimensions():
    yield
    HopsSystemVars.reset_all()


def library(*tools):
    """Only what the plan reads of a ToolLibrary: each tool's name, kind, HOPS number, usable length and diameter."""
    return SimpleNamespace(
        tool_data=[SimpleNamespace(name=n, tool_type=k, cutting_edges=[SimpleNamespace(id=i, usable_length=u, diameter=d)]) for n, k, i, u, d in tools]
    )


MACHINE = library(
    ("Saw blade", ToolCallType.SAW, 201, 115.0, 350.0),
    ("Castor", ToolCallType.ROUTER, 503, 150.0, 61.0),
    ("Drill 4 long", ToolCallType.ROUTER, 607, 100.0, 4.0),
)


def beam_with(drilling):
    """A 1000 x 100 x 200 mm beam: ref side 2's normal points up the world z, ref side 1 is a 200 mm high face."""
    beam = Beam(Frame.worldXY(), length=1000, width=100, height=200)
    beam.add_feature(drilling)
    return beam


def hole(side=2, angle=0.0, inclination=90.0, depth_limited=True, depth=40.0, diameter=4.0):
    return Drilling(start_x=500, start_y=50, angle=angle, inclination=inclination, depth_limited=depth_limited, depth=depth, diameter=diameter, ref_side_index=side)


def horzb_depth(machining):
    return float(re.search(r"HorzB \(([^)]*)\)", str(machining)).group(1).split(",")[4])


# ---- the tool's kind ---------------------------------------------------------------------------


def test_a_step_with_a_tool_of_another_kind_is_an_error():
    beam = beam_with(hole())
    plan = default_plan(beam, machine_ref_side_index=2)
    plan.tool_changes[0].tool = 201  # as a plan file can say: drilling with the saw blade
    (error,) = check(beam, plan, MACHINE)
    assert error.level == "error" and error.step == 0
    assert error.message == "Drilling on ref side 2: drilling needs a router tool, but tool 201 (Saw blade) is a saw. Change to a router tool before this step."
    (error,) = check(beam, plan)  # without the machine's tools, 201 is not known: the step can't be made
    assert "needs the machine's tool library" in error.message


def test_a_step_with_a_tool_the_machine_does_not_have_is_an_error():
    beam = beam_with(hole())
    plan = default_plan(beam, machine_ref_side_index=2)
    plan.tool_changes[0].tool = 999
    (error,) = check(beam, plan, MACHINE)
    assert "the machine has no tool 999" in error.message


# ---- holes drilled from below ------------------------------------------------------------------


def test_a_hole_running_upward_is_an_error_that_suggests_a_flip():
    beam = beam_with(hole(side=1, angle=270.0, inclination=60.0))  # into the 200 mm face, 30 degrees up
    (error,) = check(beam, default_plan(beam, machine_ref_side_index=2))
    assert error.level == "error"
    assert error.message.startswith("Drilling on ref side 1 runs 30° upward into the wood with ref side 2 up in setup 1")
    assert error.message.endswith("Add a flip and move this step to the new setup.")


def test_a_hole_running_downward_is_drilled():
    beam = beam_with(hole(side=1, angle=90.0, inclination=60.0))  # the same hole, 30 degrees down
    assert check(beam, default_plan(beam, machine_ref_side_index=2)) == []


# ---- how deep the drill reaches ----------------------------------------------------------------


def seed(depth):
    HopsSystemVars.X_DIM.set(1000.0)
    HopsSystemVars.Y_DIM.set(100.0)
    HopsSystemVars.Z_DIM.set(depth)


def test_drilling_drills_the_holes_own_depth_or_through():
    seed(200.0)
    (blind,) = DrillingStrategies.drilling(hole(side=0, depth=40.0), machine_ref_side_index=0)
    (through,) = DrillingStrategies.drilling(hole(side=0, depth_limited=False), machine_ref_side_index=0)
    (slanted,) = DrillingStrategies.drilling(hole(side=0, inclination=30.0, depth=40.0), machine_ref_side_index=0)
    assert horzb_depth(blind) == -40.0 and horzb_depth(through) == -200.0
    assert horzb_depth(slanted) == pytest.approx(-80.0)  # along its axis: 40 mm below the side at 30 degrees


def test_drilling_stops_where_the_drill_ends_and_says_so():
    seed(200.0)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", MachiningWarning)
        (machining,) = DrillingStrategies.drilling(hole(side=0, depth_limited=False), machine_ref_side_index=0, reach=100.0)
    assert horzb_depth(machining) == -100.0
    (warning,) = [w.message for w in caught]
    assert warning.code == "too_deep"
    assert warning.message == (
        "Drilling on ref side 0 is 200 mm long, but the drill reaches 100 mm, so 100 mm stays undrilled. "
        "Choose a longer drill, or drill the rest from the opposite side after a flip."
    )


def test_the_plan_check_holds_drilling_to_the_tools_usable_length():
    beam = beam_with(hole(depth_limited=False))  # through the 200 mm; tool 607 reaches 100 mm
    plan = default_plan(beam, machine_ref_side_index=2)
    (error,) = check(beam, plan, MACHINE)
    assert (error.level, error.code) == ("error", "too_deep")  # until the user accepts it
    assert check(beam, plan) == []  # without the machine's tools the drill has no limit


# ---- how wide the drill is ---------------------------------------------------------------------


@pytest.mark.parametrize("diameter, comes_out", [(8.0, "too small"), (3.0, "too large")])
def test_a_drill_of_another_diameter_than_the_hole_is_an_error(diameter, comes_out):
    beam = beam_with(hole(diameter=diameter))  # tool 607 is a 4 mm drill
    plan = default_plan(beam, machine_ref_side_index=2)
    (error,) = check(beam, plan, MACHINE)
    assert (error.level, error.code) == ("error", "wrong_diameter")  # until the user accepts it
    assert error.message == "Drilling on ref side 2 is {0:g} mm wide, but the drill is 4 mm: the hole comes out {1}. Choose a drill of {0:g} mm.".format(diameter, comes_out)
    assert check(beam, plan) == []  # without the machine's tools the drill's width is not known


def test_a_drill_as_wide_as_the_hole_passes():
    beam = beam_with(hole(diameter=4.0))
    assert check(beam, default_plan(beam, machine_ref_side_index=2), MACHINE) == []
