"""Golden HOPS files for LongitudinalCut contouring: one through cut on RS1, with each declared plane.

The beam is 1000 x 100 x 200, the cut 60 mm across RS1 (the 200 mm deep face) and inclined -80 degrees,
over the whole length. With RS2 or RS4 up the part is 200 mm wide and 100 mm deep (DY, DZ).

- ``RS2_up`` (cut on BACK): the cut plane meets the rear face 40 mm above the bottom and the front face
  at 4.7 mm; its normal points down, so the wedge below it is cut off.
- ``RS4_up`` (cut on FRONT): the cut plane meets the front face 60 mm above the bottom and the rear face
  at 95.3 mm; its normal points up, so the wedge above it is cut off.

The strategy writes the same free plane for both. After a change, rewrite the ``.hop`` files with
``python tests/test_golden_longitudinal_cut.py`` and check them in HOPS 8's BetterSim
(``python scripts/hops_view.py FILE.hop --export DIR``).
"""

import math
import re
from pathlib import Path

import pytest

from compas.geometry import Frame
from compas_timber.elements import Beam
from compas_timber.fabrication import LongitudinalCut

from easyhops.hop_core import HopsSystemVars
from easyhops.hop_job import HOPSJob
from easyhops.strategies import LongitudinalCutStrategies
from easyhops.strategies import WorkPlaneError

GOLDEN = Path(__file__).parent / "golden" / "longitudinal_cut_contouring"
UPS = (1, 3)  # RS1 is on BACK with RS2 up, on FRONT with RS4 up


def _beam(up):
    return Beam(Frame.worldXY(), length=1000, width=100, height=200, name=f"RS{up + 1}_up")


def _cut():
    return LongitudinalCut(start_x=0.0, start_y=60.0, inclination=-80.0, length=1000.0, ref_side_index=0)


def _hop(up):
    beam = _beam(up)
    beam.attributes["ref_side_index"] = up
    HopsSystemVars.reset_all()
    job = HOPSJob.from_element(beam)
    job.add(LongitudinalCutStrategies.contouring(_cut(), machine_ref_side_index=up))
    return str(job)


@pytest.mark.parametrize("up", UPS)
def test_golden(up):
    assert _hop(up) == (GOLDEN / f"RS{up + 1}_up.hop").read_text(encoding="utf-8")


@pytest.mark.parametrize("up", UPS)
def test_golden_tool_axis_lies_in_the_cut_plane(up):
    """The tool's flank makes the cut, so the free plane's normal (the tool axis) lies in the cut plane."""
    beam = _beam(up)
    side = beam.ref_sides[up]  # HOPS's frame: x along the beam, y from the front, z up
    text = (GOLDEN / f"RS{up + 1}_up.hop").read_text(encoding="utf-8")
    tilt, rotation = (math.radians(float(v)) for v in re.search(r"EBENEF\([-\d.]+,[-\d.]+,[-\d.]+,([-\d.]+),([-\d.]+)", text).groups())
    tool_axis = (math.sin(rotation) * math.sin(tilt), -math.cos(rotation) * math.sin(tilt), math.cos(tilt))
    normal = _cut().plane_from_params_and_beam(beam).normal.unitized()
    cut_normal = (normal.dot(side.xaxis), normal.dot(side.yaxis), normal.dot(side.zaxis))
    assert sum(a * b for a, b in zip(tool_axis, cut_normal)) == pytest.approx(0.0, abs=1e-4)


@pytest.mark.parametrize("up, where", [(0, "is on TOP"), (2, "faces the consoles")])
def test_contouring_refuses_the_top_and_the_clamped_side(up, where):
    with pytest.raises(WorkPlaneError, match=f"ref side 0 {where} with ref side {up} up; .* machines on FRONT, BACK only"):
        LongitudinalCutStrategies.contouring(_cut(), machine_ref_side_index=up)


if __name__ == "__main__":
    GOLDEN.mkdir(parents=True, exist_ok=True)
    for up in UPS:
        (GOLDEN / f"RS{up + 1}_up.hop").write_text(_hop(up), encoding="utf-8", newline="")
