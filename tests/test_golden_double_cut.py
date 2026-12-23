"""Golden HOPS files for DoubleCut pocketing and milling, with the cut on the top side and referenced onto it.

The beam is 1000 x 100 x 200. Two compound cuts at the end, numbered as BTLx numbers them (angle_1 < angle_2):

- cut A on RS1, whose ridge runs through to RS3;
- cut C on RS2, whose ridge cuts the corner between RS2 and RS3.

Each strategy machines from the top side, so each file holds the cuts whose ridge reaches the side up:

- ``RS1_up``: A on its own side (TOP);
- ``RS2_up``: C on its own side (TOP);
- ``RS3_up``: A referenced from the opposite side, and C from the adjacent side.

Intended result in each file: every free plane starts on one of its cut's faces, and the two faces cut the
wedge off the end. Pocketing's free plane is that face (its normal against compas_timber's); milling's is
not, which BetterSim has to settle (strict xfail). After a change, rewrite the ``.hop`` files with
``python tests/test_golden_double_cut.py`` and check them in HOPS 8's BetterSim
(``python scripts/hops_view.py FILE.hop --export DIR``).
"""

import math
import re
from pathlib import Path

import pytest

from compas.geometry import Frame
from compas.geometry import Plane
from compas.geometry import Vector
from compas_timber.elements import Beam
from compas_timber.fabrication import DoubleCut

from easyhops.hop_core import HopsSystemVars
from easyhops.hop_job import HOPSJob
from easyhops.strategies import DoubleCutStrategies

GOLDEN = Path(__file__).parent
STRATEGIES = {"pocketing": {}, "milling": {"step_depth": 15.0}}


def _unit(*v):
    return Vector(*v).unitized()


CUTS = {
    "A": ((Plane([900, 30, 0], _unit(1, 0.4, 0.3)), Plane([900, 30, 0], _unit(0.5, -1, 0.2))), 0),
    "C": ((Plane([850, 40, 90], _unit(0.5, 0.4, 0.5)), Plane([850, 40, 90], _unit(1, -0.1, 0.1))), 1),
}
_CONTOUR_NAME = re.compile(r"(\b(?:KB|KonturFraesen) \(')([0-9a-f]{4})(')")
FILES = {0: ("A",), 1: ("C",), 2: ("A", "C")}  # side up: the cuts whose ridge reaches it


def _beam(up=0):
    return Beam(Frame.worldXY(), length=1000, width=100, height=200, name=f"RS{up + 1}_up")


def _cut(name):
    planes, own = CUTS[name]
    double_cut = DoubleCut.from_planes_and_beam(planes, _beam(), ref_side_index=own)
    assert double_cut.ref_side_index == own and double_cut.angle_1 < double_cut.angle_2
    return double_cut


def _hop(strategy, up):
    beam = _beam(up)
    beam.attributes["ref_side_index"] = up
    HopsSystemVars.reset_all()
    job = HOPSJob.from_element(beam)
    for name in FILES[up]:
        job.add(getattr(DoubleCutStrategies, strategy)(_cut(name), machine_ref_side_index=up, **STRATEGIES[strategy]))
    # a pocket's contour is named after the cut's guid, new each run: numbered in order instead
    names = {}
    return _CONTOUR_NAME.sub(lambda m: m.group(1) + names.setdefault(m.group(2), f"k{len(names) + 1:03}") + m.group(3), str(job))


def _path(strategy, up):
    return GOLDEN / "golden" / f"double_cut_{strategy}" / f"RS{up + 1}_up.hop"


@pytest.mark.parametrize("up", FILES)
@pytest.mark.parametrize("strategy", STRATEGIES)
def test_golden(strategy, up):
    assert _hop(strategy, up) == _path(strategy, up).read_text(encoding="utf-8")


def _free_planes(strategy, up):
    """Each EBENEF's origin and normal: x from the start, y from the front (FRONT_LEFT), z = 0 on top."""
    side = _beam(up).ref_sides[up]
    text = _path(strategy, up).read_text(encoding="utf-8")
    for x, y, z, tilt, rotation in re.findall(r"EBENEF\(([-\d.]+),([-\d.]+),([-\d.]+),([-\d.]+),([-\d.]+),1,", text):
        tilt, rotation = math.radians(float(tilt)), math.radians(float(rotation))
        normal = side.xaxis * (math.sin(rotation) * math.sin(tilt)) - side.yaxis * (math.cos(rotation) * math.sin(tilt)) + side.zaxis * math.cos(tilt)
        yield side.point + side.xaxis * float(x) + side.yaxis * float(y) + side.zaxis * float(z), normal


def _faces(up):
    return [face for name in FILES[up] for face in _cut(name).planes_from_params_and_beam(_beam(up))]


@pytest.mark.parametrize("up", FILES)
@pytest.mark.parametrize("strategy", STRATEGIES)
def test_golden_free_planes_start_on_a_face(strategy, up):
    """Each free plane's origin, the cut's start point on the top side, lies on a face of the file's cuts."""
    planes = list(_free_planes(strategy, up))
    assert len(planes) >= len(FILES[up])
    for origin, _ in planes:
        assert any(abs(Vector.from_start_end(face.point, origin).dot(face.normal.unitized())) < 1e-2 for face in _faces(up))


# milling tilts its free plane by the face's inclination, where pocketing tilts by 180 - inclination
_MILLING_TILT = pytest.mark.xfail(strict=True, reason="milling's free plane is not a face's plane: to be settled in BetterSim")


@pytest.mark.parametrize("up", FILES)
@pytest.mark.parametrize("strategy", ["pocketing", pytest.param("milling", marks=_MILLING_TILT)])
def test_golden_free_planes_are_a_face(strategy, up):
    """Each free plane is a face of the file's cuts: on it, its normal against compas_timber's."""
    for origin, normal in _free_planes(strategy, up):
        assert any(
            normal.dot(face.normal.unitized()) == pytest.approx(-1.0, abs=1e-4) and abs(Vector.from_start_end(face.point, origin).dot(face.normal.unitized())) < 1e-2
            for face in _faces(up)
        )


if __name__ == "__main__":
    for strategy in STRATEGIES:
        for up in FILES:
            _path(strategy, up).parent.mkdir(parents=True, exist_ok=True)
            _path(strategy, up).write_text(_hop(strategy, up), encoding="utf-8", newline="")
