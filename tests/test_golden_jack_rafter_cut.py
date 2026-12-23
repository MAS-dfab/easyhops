"""Golden HOPS files for JackRafterCut sawing: two cuts on RS1, sawn with each long side up.

Each ``.hop`` was simulated in HOPS 8's BetterSim, and the part it cut exported next to it as ``.stl``
(``python scripts/hops_view.py FILE.hop --export DIR``). After a change, rewrite the ``.hop`` files with
``python tests/test_golden_jack_rafter_cut.py`` and export them from BetterSim again.
"""

import math
import re
import struct
from pathlib import Path

import pytest

from compas.geometry import Frame
from compas.geometry import Line
from compas.geometry import Plane
from compas.geometry import Vector
from compas.geometry import intersection_line_plane
from compas_timber.elements import Beam
from compas_timber.fabrication import JackRafterCut

from easyhops.hop_core import EasySnapXY
from easyhops.hop_core import HopsSystemVars
from easyhops.hop_job import HOPSJob
from easyhops.strategies import JackRafterCutStrategies
from easyhops.tool_library import SaegeD350

GOLDEN = Path(__file__).parent / "golden" / "jack_rafter_cut_sawing"
CUTS = (
    Plane([120, -15, 30], [-math.cos(0.5), math.sin(0.5) * 0.6, -math.sin(0.5) * 0.8]),
    Plane([900, 10, -20], [math.cos(0.4) * math.cos(0.3), math.sin(0.4), math.cos(0.4) * math.sin(0.3)]),
)


def _beam(up):
    return Beam(Frame.worldXY(), length=1000, width=100, height=200, name=f"RS{up + 1}_up")


def _hop(up):
    beam = _beam(up)
    beam.attributes["ref_side_index"] = up
    HopsSystemVars.reset_all()
    job = HOPSJob.from_element(beam)
    for plane in CUTS:
        job.add(JackRafterCutStrategies.sawing(JackRafterCut.from_plane_and_beam(plane, beam, ref_side_index=0), machine_ref_side_index=up))
    return str(job)


@pytest.mark.parametrize("up", range(4))
def test_golden(up):
    assert _hop(up) == (GOLDEN / f"RS{up + 1}_up.hop").read_text(encoding="utf-8")


@pytest.mark.parametrize("up", range(4))
def test_golden_saw_lines_meet_the_cut_on_the_top_side(up):
    """Each saw line runs where its cut plane crosses the side facing up, edge to edge."""
    side = _beam(up).ref_sides[up]
    width = _beam(up).get_dimensions_relative_to_side(up)[0]
    text = (GOLDEN / f"RS{up + 1}_up.hop").read_text(encoding="utf-8")
    saws = re.findall(r"SX:=([-\d.]+),SY:=([-\d.]+),SZ:=[-\d.]+,EX:=([-\d.]+),EY:=([-\d.]+).*?ESXY1:=(\d+)", text)
    assert len(saws) == len(CUTS)
    for plane, (sx, sy, ex, ey, snap) in zip(CUTS, saws):
        rear = int(snap) == EasySnapXY.REAR_LEFT  # y measured from the rear edge, inwards
        ends = {(float(x), width - float(y) if rear else float(y)) for x, y in ((sx, sy), (ex, ey))}
        for y in (0.0, width):
            edge = side.point + side.yaxis * y
            x = Vector.from_start_end(edge, intersection_line_plane(Line(edge, edge + side.xaxis), plane)).dot(side.xaxis)
            assert any(abs(x - end[0]) < 2e-3 and abs(y - end[1]) < 1e-6 for end in ends)


def _stl_vertices(path):
    data = path.read_bytes()
    count = struct.unpack_from("<I", data, 80)[0]
    return {struct.unpack_from("<3f", data, 84 + 50 * i + 12 + 12 * corner) for i in range(count) for corner in range(3)}


# the saw reaches 110 mm (EZ:=-110) and the strategy caps the cut there without a word
_TOO_DEEP = pytest.mark.xfail(strict=True, reason="the beam is 200 mm deep with this side up; the saw stops at 110 mm")


@pytest.mark.parametrize("up", [pytest.param(0, marks=_TOO_DEEP), 1, pytest.param(2, marks=_TOO_DEEP), 3])
def test_golden_bettersim_cuts_the_beam_at_the_cut_planes(up):
    """BetterSim's part has each cut's corners where the cut plane meets the beam's long edges.

    The export holds the offcuts too, so the kerf's far face is checked as well: one blade width into the
    waste, which also says the blade ran on the waste side of the line. BetterSim works on a grid (about 1.25 mm here, ``SampleCount`` in HOPS's BetterSimIntegrated.ini) and
    bevels corners by up to 1.6 mm, hence the 2 mm. That catches a cut on the wrong side, turned the
    wrong way or not through, not a fraction of a degree: test_jack_rafter_cut_sides checks the numbers.
    """
    beam = _beam(up)
    side = beam.ref_sides[up]
    width, depth = beam.get_dimensions_relative_to_side(up)
    vertices = _stl_vertices(GOLDEN / f"RS{up + 1}_up.stl")  # HOPS's frame: y from the front, z from the bottom
    kerf = SaegeD350().width
    for cut in CUTS:
        for plane in (cut, Plane(cut.point + cut.normal.unitized() * kerf, cut.normal)):  # the normal points into the waste
            for y, z in ((0.0, depth), (width, depth), (0.0, 0.0), (width, 0.0)):
                edge = side.point + side.yaxis * y - side.zaxis * (depth - z)
                x = Vector.from_start_end(edge, intersection_line_plane(Line(edge, edge + side.xaxis), plane)).dot(side.xaxis)
                assert min(math.dist((x, y, z), vertex) for vertex in vertices) < 2.0

if __name__ == "__main__":
    GOLDEN.mkdir(parents=True, exist_ok=True)
    for up in range(4):
        (GOLDEN / f"RS{up + 1}_up.hop").write_text(_hop(up), encoding="utf-8", newline="")
