"""Golden HOPS files for JackRafterCut sawing split across the flip: the 200 mm deep cuts of
`test_golden_jack_rafter_cut`, which the saw (110 mm) can't make from one side.

Intended result. The beam is 1000 x 100 x 200 with RS1 and RS3, the 100 mm faces, up in turn: a plan with
a flip, both cuts split (`split_step`). Each setup saws each cut from its own top to half the depth and
`SPLIT_OVERLAP` more, 102 mm, so the halves overlap by 4 mm in the middle and the cut goes through. The
first cut is tilted 22.6 degrees: its 110 mm blade reaches 101.6 mm down, so its halves overlap by 3.2 mm.

BetterSim doesn't know the flip, so each setup is written as a ``.hop`` of its own (the export writes them
as one, with the stop between) and simulated separately: ``RS3_up_half.hop`` is setup 1, RS3 up;
``RS1_up_half.hop`` setup 2, RS1 up. Each part is checked against its half: cut from the top down to
z = 98 (98.4 for the tilted cut) along the cut plane, the material below that left. After a change, rewrite the ``.hop`` files with
``python tests/test_golden_jack_rafter_cut_split.py`` and export them from BetterSim again
(``python scripts/hops_view.py FILE.hop --export``).
"""

import math

import pytest
from compas.geometry import Line
from compas.geometry import Plane
from compas.geometry import Vector
from compas.geometry import intersection_line_plane
from compas_timber.fabrication import JackRafterCut
from test_golden_jack_rafter_cut import CUTS
from test_golden_jack_rafter_cut import GOLDEN as FULL
from test_golden_jack_rafter_cut import _beam
from test_golden_jack_rafter_cut import _stl_vertices

from easyhops import plan as hp
from easyhops.hop_core import HopsSystemVars
from easyhops.hop_job import HOPSJob
from easyhops.tool_library import SaegeD350

GOLDEN = FULL.parent / "jack_rafter_cut_split"
SETUPS = {2: "RS3_up_half", 0: "RS1_up_half"}  # machine_ref_side_index: file, in setup order


def _split_plan():
    beam = _beam(0)
    for plane in CUTS:
        beam.add_feature(JackRafterCut.from_plane_and_beam(plane, beam, ref_side_index=0))
    plan = hp.flip(hp.default_plan(beam, name="B", machine_ref_side_index=0))  # setup 1 RS3 up, setup 2 RS1 up
    while any(s.half is None for s in plan.steps):
        plan = hp.split_step(plan, next(i for i, s in enumerate(plan.steps) if s.half is None), beam)
    return beam, plan


def _hop(up):
    """Setup ``up``'s steps as a job of their own, as `build_job` makes them in one."""
    beam, plan = _split_plan()
    setup = next(i for i, s in enumerate(plan.setups) if s.machine_ref_side_index == up)
    beam.attributes["ref_side_index"] = up
    HopsSystemVars.reset_all()
    job = HOPSJob.from_element(beam)
    for index, step in enumerate(plan.steps):
        if step.setup == setup:
            job.add(hp.run_step(beam, plan, index)[0])
    return str(job)


def test_the_split_plan_has_no_errors():
    assert hp.check(*_split_plan()) == []


@pytest.mark.parametrize("up", SETUPS)
def test_golden(up):
    assert _hop(up) == (GOLDEN / f"{SETUPS[up]}.hop").read_text(encoding="utf-8")


@pytest.mark.parametrize("up", SETUPS)
def test_golden_bettersim_cuts_each_half_from_its_top_to_past_the_middle(up):
    """BetterSim's part has each cut's corners where the cut plane meets the long edges at the top and
    at the half's bottom, 102 mm down; the kerf's far face too, a blade width into the waste.
    2 mm: BetterSim's grid and bevels, as in test_golden_jack_rafter_cut."""
    path = GOLDEN / f"{SETUPS[up]}.stl"
    if not path.exists():
        pytest.skip("not simulated in BetterSim yet")
    beam = _beam(up)
    side = beam.ref_sides[up]
    width, depth = beam.get_dimensions_relative_to_side(up)
    vertices = _stl_vertices(path)
    saw = SaegeD350()
    for cut in CUTS:
        tilt = Vector(*cut.normal).unitized().dot(side.zaxis)  # the blade's depth per mm of it
        bottom = depth - min(depth / 2 + hp.SPLIT_OVERLAP, saw.max_depth * math.sqrt(1 - tilt**2))
        for plane in (cut, Plane(cut.point + cut.normal.unitized() * saw.width, cut.normal)):
            for y, z in ((0.0, depth), (width, depth), (0.0, bottom), (width, bottom)):
                edge = side.point + side.yaxis * y - side.zaxis * (depth - z)
                x = Vector.from_start_end(edge, intersection_line_plane(Line(edge, edge + side.xaxis), plane)).dot(side.xaxis)
                assert min(math.dist((x, y, z), vertex) for vertex in vertices) < 2.0


if __name__ == "__main__":
    GOLDEN.mkdir(parents=True, exist_ok=True)
    for up, name in SETUPS.items():
        (GOLDEN / f"{name}.hop").write_text(_hop(up), encoding="utf-8", newline="")
