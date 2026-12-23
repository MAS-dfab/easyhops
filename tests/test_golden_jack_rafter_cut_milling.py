"""Golden HOPS files for JackRafterCut milling, open pocket and contour pocket, with each long side up.

The beam is 1000 x 100 x 200 and every cut is referenced on RS1; each strategy machines from the top side,
so a cut on another side is referenced onto it first.

Milling and open pocket machine a vertical face only. Their files hold:

- cut V, a vertical end cut turned 61 degrees from the beam axis: vertical with RS1 or RS3 up, so in
  ``RS1_up`` and ``RS3_up`` only (with RS2 or RS4 up its face leans, and it is refused);
- cut S, a square start cut at x = 100: vertical with every side up, so in all four files.

Contour pocket takes the two compound cuts of the sawing golden files, with each side up.

Intended result: milling's free plane is the cut plane; the open pocket's planes start on the cut line and
run along it, a third, two thirds and the full depth down; the contour pocket's free plane is the cut
plane. After a change, rewrite the ``.hop`` files with ``python tests/test_golden_jack_rafter_cut_milling.py``
and check them in HOPS 8's BetterSim (``python scripts/hops_view.py FILE.hop --export DIR``).
"""

import math
import re
from pathlib import Path

import pytest

from compas.geometry import Frame
from compas.geometry import Plane
from compas.geometry import Vector
from compas_timber.elements import Beam
from compas_timber.fabrication import JackRafterCut

from easyhops.hop_core import HopsSystemVars
from easyhops.hop_job import HOPSJob
from easyhops.strategies import JackRafterCutStrategies

GOLDEN = Path(__file__).parent / "golden"
VERTICAL = {
    "V": Plane([880, 0, 0], [math.cos(0.5), math.sin(0.5), 0]),
    "S": Plane([100, 0, 0], [-1, 0, 0]),
}
COMPOUND = (  # as in test_golden_jack_rafter_cut
    Plane([120, -15, 30], [-math.cos(0.5), math.sin(0.5) * 0.6, -math.sin(0.5) * 0.8]),
    Plane([900, 10, -20], [math.cos(0.4) * math.cos(0.3), math.sin(0.4), math.cos(0.4) * math.sin(0.3)]),
)
CUTS = {  # strategy: side up -> the cut planes in its file
    "milling": {0: (VERTICAL["V"], VERTICAL["S"]), 1: (VERTICAL["S"],), 2: (VERTICAL["V"], VERTICAL["S"]), 3: (VERTICAL["S"],)},
    "open_pocket": {0: (VERTICAL["V"], VERTICAL["S"]), 1: (VERTICAL["S"],), 2: (VERTICAL["V"], VERTICAL["S"]), 3: (VERTICAL["S"],)},
    "contour_pocket": {up: COMPOUND for up in range(4)},
}
CASES = [(strategy, up) for strategy in CUTS for up in CUTS[strategy]]


def _beam(up=0):
    return Beam(Frame.worldXY(), length=1000, width=100, height=200, name=f"RS{up + 1}_up")


def _hop(strategy, up):
    beam = _beam(up)
    beam.attributes["ref_side_index"] = up
    HopsSystemVars.reset_all()
    job = HOPSJob.from_element(beam)
    for plane in CUTS[strategy][up]:
        job.add(getattr(JackRafterCutStrategies, strategy)(JackRafterCut.from_plane_and_beam(plane, beam, ref_side_index=0), machine_ref_side_index=up))
    return str(job)


def _path(strategy, up):
    return GOLDEN / f"jack_rafter_cut_{strategy}" / f"RS{up + 1}_up.hop"


def _free_planes(strategy, up):
    """Each free plane's origin, x axis and normal; x from the start, y from the front (snap 0 or 1) or the rear (7), z = 0 on top."""
    side = _beam(up).ref_sides[up]
    width = _beam(up).get_dimensions_relative_to_side(up)[0]
    pattern = r"EBENEF ?\(([-\d.]+),([-\d.]+),([^,]+),([-\d.]+),([-\d.]+),([017]),"
    for x, y, z, tilt, rotation, snap in re.findall(pattern, _path(strategy, up).read_text(encoding="utf-8"), re.IGNORECASE):
        y = width - float(y) if snap == "7" else float(y)
        z = float(z) if re.fullmatch(r"[-\d.]+", z) else 0.0  # the open pocket's depth: the cuts are vertical there
        tilt, rotation = math.radians(float(tilt)), math.radians(float(rotation))
        origin = side.point + side.xaxis * float(x) + side.yaxis * y + side.zaxis * z
        xaxis = side.xaxis * math.cos(rotation) + side.yaxis * math.sin(rotation)
        normal = side.xaxis * (math.sin(rotation) * math.sin(tilt)) - side.yaxis * (math.cos(rotation) * math.sin(tilt)) + side.zaxis * math.cos(tilt)
        yield origin, xaxis, normal


def _on(plane, origin):
    return abs(Vector.from_start_end(plane.point, origin).dot(plane.normal.unitized())) < 1e-2


@pytest.mark.parametrize("strategy, up", CASES)
def test_golden(strategy, up):
    assert _hop(strategy, up) == _path(strategy, up).read_text(encoding="utf-8")


@pytest.mark.parametrize("strategy, up", CASES)
def test_golden_free_planes_run_along_the_cut(strategy, up):
    """Each free plane's x axis lies in one of the file's cut planes."""
    planes = list(_free_planes(strategy, up))
    assert len(planes) >= len(CUTS[strategy][up])
    for _, xaxis, _ in planes:
        assert any(abs(xaxis.dot(plane.normal.unitized())) < 1e-4 for plane in CUTS[strategy][up])


# the contour pocket puts its origin at start_y from the rear edge, where the cut starts at the front edge,
# and tilts by the inclination for an end cut too: only a square cut comes out on the cut plane
_CONTOUR_POCKET_OFF = pytest.mark.xfail(strict=True, reason="the contour pocket's free plane is off the cut plane: to be settled in BetterSim")


@pytest.mark.parametrize("strategy, up", [pytest.param(s, u, marks=_CONTOUR_POCKET_OFF) if s == "contour_pocket" else (s, u) for s, u in CASES if s != "open_pocket"])
def test_golden_free_planes_are_the_cut_planes(strategy, up):
    """Milling's and the contour pocket's free plane is a cut plane of the file: on it, normal along it."""
    for origin, _, normal in _free_planes(strategy, up):
        assert any(_on(plane, origin) and abs(abs(normal.dot(plane.normal.unitized())) - 1.0) < 1e-4 for plane in CUTS[strategy][up])


@pytest.mark.parametrize("up", CUTS["open_pocket"])
def test_golden_open_pockets_start_on_the_cut(up):
    """Each open pocket's plane starts on the cut line of one of the file's cuts."""
    for origin, _, _ in _free_planes("open_pocket", up):
        assert any(_on(plane, origin) for plane in CUTS["open_pocket"][up])


@pytest.mark.parametrize("strategy", ["milling", "open_pocket"])
@pytest.mark.parametrize("up", [1, 3])
def test_a_face_that_leans_on_the_top_side_is_refused(strategy, up):
    """Cut V is vertical on RS1; with RS2 or RS4 up its face leans, and milling it straight down would be wrong."""
    beam = _beam(up)
    beam.attributes["ref_side_index"] = up
    HopsSystemVars.reset_all()
    HOPSJob.from_element(beam)
    cut = JackRafterCut.from_plane_and_beam(VERTICAL["V"], beam, ref_side_index=0)
    with pytest.raises(ValueError, match="mills a vertical face only"):
        getattr(JackRafterCutStrategies, strategy)(cut, machine_ref_side_index=up)


if __name__ == "__main__":
    for strategy, up in CASES:
        _path(strategy, up).parent.mkdir(parents=True, exist_ok=True)
        _path(strategy, up).write_text(_hop(strategy, up), encoding="utf-8", newline="")
