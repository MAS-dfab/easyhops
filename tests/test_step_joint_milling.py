"""StepJointStrategies.milling against compas_timber's StepJoint: each block cuts one face of the double step.

compas_timber's ``planes_from_params_and_beam`` gives a double step's three faces: the heel wall, square to
the part, the heel face in the middle, and the step face, halving the strut's angle. The heel block runs the
tool's flank along the heel wall on the standard side plane (EBENE1 on the front, EBENE3 on the back, whose x
runs against the part's); the step block runs its flank along the step face on an EBENEF square to it; the
body block mills the heel face with the tool's end, on an EBENEF lying on it.

The golden HOPS files in ``tests/golden/step_joint_milling`` hold two step joints on RS1, with the joints on
FRONT (RS4 up) and on BACK (RS2 up). After a change, rewrite them with ``python tests/test_step_joint_milling.py``,
simulate them in HOPS 8's BetterSim and export the part next to them as ``.stl``.
"""

import math
from pathlib import Path

import pytest

from compas.geometry import Frame
from compas.geometry import Plane
from compas.geometry import Point
from compas.geometry import Vector
from compas.geometry import distance_point_plane_signed
from compas.geometry import intersection_plane_plane_plane
from compas_timber.elements import Beam
from compas_timber.fabrication import StepJoint
from test_lap_milling import _ebenef
from test_lap_milling import _in_part
from test_lap_milling import _part_frame
from test_lap_milling import _stl_vertices

from easyhops.hop_core import HopsSystemVars
from easyhops.hop_job import HOPSJob
from easyhops.machining_commands import StartPoint
from easyhops.strategies import StepJointStrategies
from easyhops.strategies._work_planes import WorkPlaneError
from easyhops.work_planes import FreePlane
from easyhops.work_planes import WorkPlane

UP = {"FRONT": 3, "BACK": 1}  # the side up that puts a step joint on RS1 on that plane


def _beam(up):
    beam = Beam(Frame.worldXY(), length=1000, width=100, height=100)
    beam.attributes["ref_side_index"] = up
    HopsSystemVars.reset_all()
    HOPSJob.from_element(beam)  # seeds the part's dimensions for this side up
    return beam


def _step_joint(**params):
    params = {"orientation": "end", "start_x": 500.0, "strut_inclination": 158.0, "step_depth": 15.0, "heel_depth": 25.0, **params}
    return StepJoint(step_shape="double", ref_side_index=0, **params)


def _faces(step_joint, beam, up):
    """The heel wall, heel face and step face, in the part's frame."""
    frame = _part_frame(beam, up)[0]
    return [_in_part(frame, p) for p in step_joint.planes_from_params_and_beam(beam)]


def _cut_planes(blocks, width, depth):
    """The plane each block cuts on: (point, normal), from its work plane and start point."""
    (heel_plane, heel_start), (step_plane, step_start), (body_plane, body_start) = blocks
    heel_x = float(heel_start.x) if heel_plane == WorkPlane.FRONT else -float(heel_start.x)
    planes = [(Point(heel_x, 0.0, 0.0), Vector(1.0, 0.0, 0.0))]  # the flank runs up the heel wall, square to the part
    for plane, start, flank in ((step_plane, step_start, True), (body_plane, body_start, False)):
        origin, x, y, normal = _ebenef(plane, width, depth)
        origin = origin + x * float(start.x) + y * float(start.y) + normal * float(start.z)
        planes.append((origin, x if flank else normal))  # a flank cuts the face square to the plane's x; an end, the plane itself
    return planes


def _assert_cuts_the_faces(step_joint, beam, up, planes):
    """The heel block on the heel wall, the step block on the step face, the body block on the heel face."""
    heel, middle, step = _faces(step_joint, beam, up)
    for (point, normal), face in zip(planes, (heel, step, middle)):
        assert abs(abs(normal.unitized().dot(face.normal.unitized())) - 1.0) < 1e-6
        assert abs(distance_point_plane_signed(point, face)) < 2e-3


def _blocks_of(machinings):
    return [(m.work_plane, m.operations[0].start_point) for m in machinings]


CASES = {
    "end, as in the real parts": {},
    "start": {"orientation": "start", "strut_inclination": 144.0},
    "end, steep": {"strut_inclination": 142.0},
    "end, flat": {"strut_inclination": 161.0},
}


@pytest.mark.parametrize("plane_name", UP)
@pytest.mark.parametrize("case", CASES)
def test_each_block_cuts_its_face(case, plane_name):
    up = UP[plane_name]
    beam = _beam(up)
    step_joint = _step_joint(**CASES[case])
    machinings = StepJointStrategies.milling(step_joint, machine_ref_side_index=up)
    _assert_cuts_the_faces(step_joint, beam, up, _cut_planes(_blocks_of(machinings), *_part_frame(beam, up)[1:]))


@pytest.mark.parametrize("up, where", [(0, "is on TOP"), (2, "faces the consoles")])
def test_a_step_joint_on_top_or_facing_the_consoles_is_refused(up, where):
    _beam(up)
    with pytest.raises(WorkPlaneError, match=where):
        StepJointStrategies.milling(_step_joint(), machine_ref_side_index=up)


def test_a_step_joint_that_is_not_double_is_refused():
    _beam(3)
    step_joint = StepJoint(orientation="end", start_x=500.0, strut_inclination=158.0, step_depth=0.0, heel_depth=25.0, step_shape="heel", ref_side_index=0)
    with pytest.raises(NotImplementedError, match="Only 'double'"):
        StepJointStrategies.milling(step_joint, machine_ref_side_index=3)


GOLDEN = Path(__file__).parent / "golden" / "step_joint_milling"
GOLDEN_STEP_JOINTS = ({"start_x": 300.0, "strut_inclination": 158.0}, {"start_x": 700.0, "orientation": "start", "strut_inclination": 144.0})


def _golden_file(plane_name):
    return GOLDEN / f"RS{UP[plane_name] + 1}_up.hop"


def _golden_hop(plane_name):
    up = UP[plane_name]
    beam = _beam(up)
    beam.name = f"RS{up + 1}_up"
    job = HOPSJob.from_element(beam)
    for params in GOLDEN_STEP_JOINTS:
        job.add(StepJointStrategies.milling(_step_joint(**params), machine_ref_side_index=up))
    return str(job)


@pytest.mark.parametrize("plane_name", UP)
def test_golden(plane_name):
    assert _golden_hop(plane_name) == _golden_file(plane_name).read_text(encoding="utf-8")


@pytest.mark.parametrize("plane_name", UP)
def test_golden_cuts_both_step_joints(plane_name):
    """Intended result: two double step joints on RS1 of a 100 by 100 part, 15 mm step and 25 mm heel. The first
    at x 300 for a strut at 158 degrees, opening to the end; the second at x 700 for a strut at 144 degrees,
    opening to the start. The file is read back, and each block checked against compas_timber's faces.
    """
    up = UP[plane_name]
    beam = _beam(up)
    blocks, plane = [], None
    for line in _golden_file(plane_name).read_text(encoding="utf-8").splitlines():
        if line in ("EBENE1()", "EBENE3()"):
            plane = WorkPlane(line)
        elif line.startswith("EBENEF("):
            plane = FreePlane.from_hop_line(line)
        elif line.startswith("SP("):
            blocks.append((plane, StartPoint.from_hop_line(line)))
    assert len(blocks) == 3 * len(GOLDEN_STEP_JOINTS)
    for index, params in enumerate(GOLDEN_STEP_JOINTS):
        planes = _cut_planes(blocks[3 * index : 3 * index + 3], *_part_frame(beam, up)[1:])
        _assert_cuts_the_faces(_step_joint(**params), beam, up, planes)


def _notch_corners(step_joint, beam, up):
    """Where the faces meet each other and RS1, at both long faces next to RS1."""
    heel, middle, step = _faces(step_joint, beam, up)
    frame = _part_frame(beam, up)[0]
    ref_side = _in_part(frame, Plane.from_frame(beam.ref_sides[0]))
    corners = []
    for index in (1, 3):
        side = _in_part(frame, Plane.from_frame(beam.ref_sides[index]))
        for a, b in ((ref_side, heel), (heel, middle), (middle, step), (step, ref_side)):
            corners.append(Point(*intersection_plane_plane_plane(a, b, side)))
    return corners


@pytest.mark.parametrize("plane_name", UP)
def test_golden_bettersim_cuts_both_step_joints(plane_name):
    """BetterSim's part has a vertex at each corner of each step joint, to 2 mm (BetterSim's grid is about 1.25 mm)."""
    up = UP[plane_name]
    beam = _beam(up)
    vertices = _stl_vertices(_golden_file(plane_name).with_suffix(".stl"))
    for params in GOLDEN_STEP_JOINTS:
        for corner in _notch_corners(_step_joint(**params), beam, up):
            assert min(math.dist(corner, vertex) for vertex in vertices) < 2.0


if __name__ == "__main__":
    GOLDEN.mkdir(parents=True, exist_ok=True)
    for name in UP:
        _golden_file(name).write_text(_golden_hop(name), encoding="utf-8", newline="")
